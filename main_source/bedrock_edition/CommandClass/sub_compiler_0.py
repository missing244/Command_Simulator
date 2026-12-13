from .compiler import CommandPerProcess
from .__private import *
from . import CompileError
import functools, string, random, math, itertools, json, copy
from typing import Dict,Union,List,Tuple,Literal,Callable,Generator,Iterator
from .. import MathFunction
DIMENSION_LIST = tuple(Constants.DIMENSION_INFO)
SCORE_COMPARE = {"=":lambda a,b : a == b, ">":lambda a,b : a > b, 
    "<":lambda a,b : a < b, "<=":lambda a,b : a <= b, ">=":lambda a,b : a >= b}


class function :
    """
    /function <函数名>

    函数体取自 GameSource.MCFUNCTIONS[name][2]：执行 #reload 之后，那里放的就是已经编译好的
    执行对象（DebugUtility.terminal.Function_Checker 逐行编译），空行与 # 注释在重载时已被剔除；
    还没重载过时才是原始文本，这里会补一次编译。

    函数栈（frames）、命令计数、结果收集表都是 run 内的局部变量，不占用 Python 调用栈：
        - 函数体里的 function 调用直接压栈展开；
        - 函数体里的 execute ... function 会先把 execute 前缀求值成若干上下文，
          再把函数调用解包压栈（不让 execute 那层回调 function.run），
          所以函数链再深也只是一层层 frames，不会触发 Python 递归上限；
        - 执行命令总数受 functioncommandlimit 游戏规则限制，达到上限整条链中止。

    CommandResult.child_results 记录函数内执行的每条命令的 CommandResult（函数调用被展开到同一层）；
    顶层 output 只报告执行了多少条命令。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        name = Quotation_String_Transfor(pre_process.args["Function"][0])
        token_index = pre_process.args_token_index["Function"][0]

        registry = _game.GameSource.MCFUNCTIONS
        if name not in registry : raise CompileError("不存在的函数：%s" % (name, ), token_index[0], token_index[0])

        return functools.partial(cls.run, s=command, name=name)

    @staticmethod
    def __is_function_call__(command) -> bool :
        """该执行对象是不是一条纯 function 调用。"""
        return isinstance(command, functools.partial) and command.func is function.run

    @staticmethod
    def __expand_execute_function__(game:MinecraftSimulator, command, context:CommandContext) :
        """
        如果 command 是 execute ... function 的编译结果，返回 (函数名, 上下文生成器, 失败列表)，否则 None。

        上下文生成器就是对应 execute 类的 __walk__（和 /execute 用的是同一套深度优先遍历）：
        调用方每取到一个上下文就把函数体压栈执行完，再回来取下一个，
        所以 execute 前缀的后续分支能看到前面函数体造成的改动。
        """
        if not isinstance(command, functools.partial) : return None
        if command.func is execute_1_19.run : execute_class = execute_1_19
        elif command.func is execute_1_19_50.run : execute_class = execute_1_19_50
        else : return None

        sub_callback = command.keywords.get("sub_callback")
        if not isinstance(sub_callback, functools.partial) or sub_callback.func is not function.run : return None

        failures:List[CommandResult] = []
        walk = execute_class.__walk__(context, game, command.keywords["stages"], failures)
        return sub_callback.keywords.get("name"), walk, failures

    @staticmethod
    def __lines__(entry) :
        """
        取函数体的命令行列表。

        GameSource.MCFUNCTIONS 的条目有两种形态：
            1) (绝对路径, 版本, 内容)        —— 还没 #reload，[2] 是原始文本
            2) (绝对路径, 版本, 已编译列表)   —— #reload 之后，[2] 是编译好的执行对象
        早期版本的 Function_Checker 会把条目直接替换成裸列表，这里一并兼容，
        避免 entry[2] 在函数体不足 3 行时抛 IndexError。
        """
        return entry[2] if isinstance(entry, tuple) else entry

    def run(context:CommandContext, game:MinecraftSimulator, s:str, name:str) :
        registry = game.GameSource.MCFUNCTIONS
        entry = registry.get(name)
        if entry is None : return CommandResult(False, s, "不存在的函数：%s" % (name, ), [context])

        limit = max(0, int(getattr(game.MinecraftWorld.GameRule, "functioncommandlimit", 10000)))
        count = 0
        aborted = ""
        results:List[CommandResult] = []          # 根函数的结果收集表（子函数展开后也并在这里）

        # 执行帧 dict：
        #   kind="run"   name/lines/index/context  当前在执行哪个函数、第几行、上下文
        #                sink                      这条命令的结果往哪个列表里塞
        #                start                     进入这一帧时的命令计数（算"共执行 N 条命令"用）
        #                owner                     若是 execute...function 的某个上下文，指向那个展开帧
        #   kind="walk"  walk                       execute 前缀的上下文生成器（execute.__walk__）
        #                failures/drained           生成器收集到的失败结果 + 已经收走的条数
        #                children                   这一行 execute 的 child_results（失败 + 每上下文的函数结果）
        #                sink / command / start     结果往哪塞、这一行的命令原文、计数起点
        frames:List[dict] = [{"kind" : "run", "name" : name, "lines" : function.__lines__(entry), "index" : 0,
            "context" : context, "sink" : results, "start" : 0, "owner" : None}]

        def drain(frame:dict) -> None :
            """把生成器新产生的失败结果收进这一行 execute 的 children。"""
            delta = frame["failures"][frame["drained"]:]
            if delta :
                frame["children"].extend(delta)
                frame["drained"] = len(frame["failures"])

        def function_result(frame:dict) -> CommandResult :
            """把一个函数帧的结果包成一条 CommandResult（"函数执行完成：共执行 N 条命令"）。"""
            children = frame["sink"]
            result = CommandResult(True, "function %s" % (frame["name"], ), "", [frame["context"]])
            result.child_results = children
            result.output = "函数执行完成：共执行 %d 条命令" % (count - frame["start"], )
            return result

        def execute_result(frame:dict) -> CommandResult :
            """把一行 execute ... function 的结果包成 CommandResult（"成功 x 次，失败 y 次"）。"""
            children = frame["children"]
            success_count = sum(1 for item in children if item.success)
            result = CommandResult(True, frame["command"], "", [context])
            result.child_results = children
            result.output = "命令执行完成：\n成功 %d 次，失败 %d 次" % (success_count, len(children) - success_count)
            return result

        while frames :
            frame = frames[-1]

            # 展开帧：从 execute 前缀的遍历里取下一个上下文
            if frame["kind"] == "walk" :
                try : run_context = next(frame["walk"])[0]
                except StopIteration :
                    drain(frame)
                    frame["sink"].append(execute_result(frame))
                    frames.pop()
                    continue
                drain(frame)
                # 这个上下文的函数结果单独收集，函数体跑完后包成一条挂到 execute 下面
                frames.append({"kind" : "run", "name" : frame["name"], "lines" : frame["lines"],
                    "index" : 0, "context" : run_context, "sink" : [], "start" : count, "owner" : frame})
                continue

            # 执行帧：函数体跑完了
            if frame["index"] >= len(frame["lines"]) :
                frames.pop()
                owner = frame["owner"]
                if owner is not None :
                    wrapped = function_result(frame)
                    if owner["kind"] == "walk" : owner["children"].append(wrapped)
                    else : owner["sink"].append(wrapped)
                continue

            frame["index"] += 1
            command = frame["lines"][frame["index"] - 1]

            # 没经过 #reload 的函数体还是原始文本，这里补一次编译
            if not callable(command) : raise RuntimeError("command不是可执行对象")

            # 1) 上限取自 functioncommandlimit：每条函数命令都计数，达到上限就中止整条链
            if count >= limit :
                aborted = "达到 functioncommandlimit=%d 的限制" % (limit, )
                break
            count += 1

            # 2) 纯 function 调用：压栈展开，跑完后包成一条"函数执行完成"挂到调用方
            if function.__is_function_call__(command) :
                nested_name = command.keywords["name"]
                frames.append({"kind" : "run", "name" : nested_name, "lines" : function.__lines__(registry[nested_name]),
                    "index" : 0, "context" : frame["context"], "sink" : [],
                    "start" : count, "owner" : frame})
                continue

            # 3) execute ... function：挂成展开帧，每个上下文跑一遍函数体后再回来取下一个
            expanded = function.__expand_execute_function__(game, command, frame["context"])
            if expanded is not None :
                expanded_name, walk, failures = expanded
                frames.append({"kind" : "walk", "name" : expanded_name,
                    "lines" : function.__lines__(registry[expanded_name]), "walk" : walk,
                    "failures" : failures, "drained" : 0, "children" : [],
                    "sink" : frame["sink"], "command" : command.keywords.get("s", "execute"),
                    "start" : count})
                continue

            # 4) 其余命令：直接调用编译好的执行对象
            result = command(frame["context"], game)
            if result.__class__ is not CommandResult : raise RuntimeError("result不是CommandResult类")
            frame["sink"].append(result)

        result = CommandResult(True, s, "", [context])
        result.child_results = results
        result.output = "函数执行完成：共执行 %d 条命令" % (count, )
        if aborted : result.output += "（%s，已中止）" % (aborted, )

        return result

class execute_1_19 :
    """
    /execute <来源: 目标> <坐标> [detect <坐标> <方块> [数据值]] <命令>

    1.19.50 之前的旧语法：
        - 来源选择器匹配到的每个实体依次成为子命令的执行者（@s、^ 局部坐标都指向它）；
        - 坐标以该实体自身为基准解析（~ 相对它自身的位置、^ 相对它自身的朝向），
          解析出的位置即为子命令的执行位置；
        - detect 在解析出的位置上检测方块，不匹配就跳过该实体。

    子命令仍然是 execute 时不在编译期递归编译：整条链在编译期被拆成一条平铺的阶段表
    (来源选择器, 坐标, detect坐标, detect方块条件)，运行期用显式栈按深度优先沿这张表逐层下钻
    （不用 Python 递归）：匹配到一个目标就立刻往下一层走，走到最内层执行子命令，然后回退到下一个目标
    （与基岩版一致：前一次执行的改动会影响后续分支的选择器与 detect 判定）。
    最内层命令只编译一次，每次执行直接调用编译好的回调。

    CommandResult.child_results 按执行顺序记录每次最内层命令的 CommandResult；
    顶层的 context_history 只记录根 execute 收到的那个上下文；
    execute 逐层产生的上下文链记在各自 child 的 context_history 里（最后一项即该次的执行上下文）。
    子命令造成的方块/实体/粒子改动记录在各自的 child 里，外层不再重复记录。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        version = pre_process.parser_result.version

        # 逐层拆 execute 链，直到子命令不再是 execute 为止
        stages:List[Tuple] = []
        parser_result = pre_process.parser_result
        parser_process = pre_process
        while True :
            stage, sub_command, sub_index = cls.__split_stage__(parser_process, parser_result)
            stages.append(stage)
            tokens = parser_result.tokens
            nested = MCCommandParser.Start_Tokenizer_V2(sub_command, version)
            if not nested.success or nested.tokens[0]["token"] != "execute" : break
            parser_result = nested
            parser_process = CommandPerProcess(_game, nested)

        # 最内层命令只编译一次，运行期直接调用这个回调
        sub_callback = _game.CommandManager.compile(sub_command, version)
        if not callable(sub_callback) and isinstance(sub_callback, CompileError) : raise CompileError(
            "execute 的最终命令语法/编译错误：\n%s" % (sub_callback.message, ), sub_index, len(tokens) - 1)

        return functools.partial(cls.run, s=command, stages=tuple(stages),
            sub_command=sub_command, sub_callback=sub_callback)

    @classmethod
    def __split_stage__(cls, pre_process:CommandPerProcess, parser_result) :
        """
        拆出一层 execute 前缀。
        :return: ((来源选择器, 坐标, detect坐标, detect方块条件, 该层命令文本), 子命令文本, 子命令 token 下标)
        """
        command = parser_result.command
        tokens = parser_result.tokens

        # 子命令从 execute 之后的第一个 Command token 开始，其后的所有 token 都归子命令
        sub_index = next((index for index, token in enumerate(tokens) if index and token["type"] == "Command"), None)
        if sub_index is None : raise CompileError("execute 缺少要执行的命令", 0, len(tokens) - 1)
        sub_command = command[ tokens[sub_index]["start"] : ].strip()

        if not pre_process.selectors : raise CompileError("execute 缺少目标选择器", 1, sub_index - 1)
        if not pre_process.positions : raise CompileError("execute 缺少执行坐标", 1, sub_index - 1)

        # detect：坐标紧跟主坐标，方块条件交给 Condition_Block_Compiler 编译成判定函数
        has_detect = any(token["type"] == "Block_Test" for token in tokens[:sub_index])
        stage = (pre_process.selectors[0], pre_process.positions[0],
            pre_process.positions[1] if has_detect else None,
            pre_process.blocks[0] if has_detect else None, command)
        return stage, sub_command, sub_index

    @classmethod
    def __walk__(cls, context:CommandContext, game:MinecraftSimulator, stages:Tuple,
            failures:List[CommandResult], stats:Dict[str, int] = None) :
        """
        深度优先遍历阶段表（显式栈，不用 Python 递归），按执行顺序 yield (最内层上下文, 上下文链)。

        选择器为空 / detect 不通过的分支不产出上下文，而是往 failures 里追加一条失败结果；
        stats["matched"] 记录选择器累计匹配到的实体数（run 用它判断"一个都没匹配到"）。
        execute 与 function 共用这一套遍历。
        """
        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError

        # 栈项 (层号, 上下文, 上下文链, 实体)：
        #   实体为 None —— 展开这一层，把该层选择器匹配到的实体逆序压栈（左起先弹）；
        #   实体不为 None —— 该实体已被这一层选中，弹出时才解析坐标、做 detect 并钻进下一层，
        #   所以前一个实体执行出的改动对后一个实体的 detect 是可见的。
        work:List[Tuple[int, CommandContext, List[CommandContext], object]] = [(0, context, [], None)]
        while work :
            level, parent_context, chain, entity = work.pop()

            # 最内层：产出一个上下文
            if level == len(stages) :
                yield parent_context, chain
                continue

            origin_get, pos_get, detect_pos_get, block_test, stage_command = stages[level]

            # 还没选实体：展开这一层
            if entity is None :
                entity_list = origin_get(parent_context, game)
                if not entity_list :
                    failures.append(CommandResult(False, stage_command,
                        "没有与目标选择器匹配的目标", list(chain) if chain else [parent_context]))
                    continue
                if stats is not None : stats["matched"] = stats.get("matched", 0) + len(entity_list)
                for _entity in reversed(entity_list) : work.append((level, parent_context, chain, _entity))
                continue

            # 已选实体：解析坐标 + detect，然后钻进下一层
            # 1) 换执行者：@s 与 ^ 局部坐标都以该实体为准
            executer_context = CommandContext(entity, entity.Dimension,
                [float(i) for i in entity.Pos], [float(i) for i in entity.Rotation])
            # 2) 解析坐标：~ / ^ 以该实体自身的位置、朝向为基准
            run_context = executer_context.with_position([float(i) for i in pos_get(executer_context)])
            # 3) detect：在解析出的位置检测方块，不匹配就跳过该实体
            if detect_pos_get is not None :
                detect_pos = [math.floor(i) for i in detect_pos_get(run_context)]
                try : permutation = run_context.dimension.get_block_permutation(detect_pos)
                except (UnloadedChunksError, IllegalPositionError) :
                    failures.append(CommandResult(False, stage_command,
                        "detect 的坐标%s处于世界之外或所在区块未加载" % (tuple(detect_pos), ),
                        chain + [run_context]))
                    continue
                if not block_test(permutation) :
                    failures.append(CommandResult(False, stage_command,
                        "detect 的坐标%s未匹配到指定方块" % (tuple(detect_pos), ),
                        chain + [run_context]))
                    continue
            work.append((level + 1, run_context, chain + [run_context], None))

    def run(context:CommandContext, game:MinecraftSimulator, s:str, stages:Tuple,
            sub_command:str, sub_callback:Callable) :
        child_results:List[CommandResult] = []
        failures:List[CommandResult] = []
        stats:Dict[str, int] = {"matched" : 0}

        # 遍历交给 __walk__，这里只负责把每个上下文交给子命令并收集结果
        for run_context, chain in execute_1_19.__walk__(context, game, stages, failures, stats) :
            child_results.extend(failures) ; failures.clear()
            child = sub_callback(run_context, game)
            if not isinstance(child, CommandResult) :       # 运行期仍可能拿到解析/编译错误对象
                child = CommandResult(False, sub_command, "%s: %s" % (
                    type(child).__name__, getattr(child, "message", child)), [run_context])
            # 链的最后一项就是子命令自己的执行上下文，子命令已记录过，这里只补前面的部分
            child.context_history = chain[:-1] + child.context_history if child.context_history else (chain or [run_context])
            child_results.append(child)
        child_results.extend(failures)

        if stats["matched"] == 0 :
            result = CommandResult(False, s, "没有与目标选择器匹配的目标", [context])
            result.child_results = child_results
            return result

        success_count = sum(1 for child in child_results if child.success)
        result = CommandResult(bool(success_count), s, "", [context])
        result.child_results = child_results

        result.output = "命令执行完成：\n成功 %d 次，失败 %d 次" % (success_count, len(child_results) - success_count)

        return result

class execute_1_19_50 :
    """
    /execute <子命令> [<子命令> ...] [run <命令>]

    1.19.50 之后的新语法，子命令按书写顺序逐个改变上下文，每个子命令都可能把一条分支裂成多条：
        as <目标>                换执行者（@s、^ 局部坐标都以该实体为准）
        at <目标>                换位置 / 朝向 / 维度（位置受 anchored 影响）
        positioned <坐标>        换位置（~ 相对当前位置、^ 相对当前朝向）
        positioned as <目标>     换位置为目标实体的位置（同时换维度）
        rotated <yaw> <pitch>    换朝向
        rotated as <目标>        换朝向为目标实体的朝向
        facing <坐标>            朝向指向该坐标
        facing entity <目标> [eyes|feet]  朝向指向目标的眼/脚位置
        align <xyz>              把指定轴上的坐标向下取整
        anchored <eyes|feet>     直接把执行位置换成执行者的眼/脚位置（同时决定后面 at 取目标位置时用哪个锚点）
        in <维度>                换维度（坐标不做换算）
        if|unless block|blocks|entity|score ...  条件分支，不通过就不执行后面的命令
        run <命令>               真正执行的命令；省略时只判定条件（上下文走完即算一次成功）

    子命令 run 之后若还是 execute，编译期继续把链展平成一张阶段表（不递归编译），
    运行期用显式栈按深度优先沿这张表逐层下钻（不用 Python 递归）：
    每个新分支立刻走到最内层执行 run 的命令，然后回退到下一个分支。

    CommandResult.child_results 按执行顺序记录每次执行的 CommandResult（含选择器/条件失败的分支）；
    顶层的 context_history 只记录根 execute 收到的那个上下文，
    每个 child 的 context_history 记录 execute 逐层产生的上下文链。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        version = pre_process.parser_result.version

        # 逐层展平 execute 链
        stages:List[Tuple] = []
        parser_result = pre_process.parser_result
        parser_process = pre_process
        while True :
            chain_stages, sub_command, sub_index = cls.__split_chain__(parser_process, parser_result)
            stages.extend(chain_stages)
            tokens = parser_result.tokens
            nested = MCCommandParser.Start_Tokenizer_V2(sub_command, version) if sub_command else None
            if nested is None or not nested.success or nested.tokens[0]["token"] != "execute" : break
            parser_result = nested
            parser_process = CommandPerProcess(_game, nested)

        # 没有 run：只走上下文/条件，不执行命令
        if not sub_command :
            if not stages : raise CompileError("execute 缺少子命令", 0, len(tokens) - 1)
            return functools.partial(cls.run, s=command, stages=tuple(stages), sub_command="", sub_callback=None)

        # 最内层命令只编译一次
        sub_callback = _game.CommandManager.compile(sub_command, version)
        if not callable(sub_callback) and isinstance(sub_callback, CompileError) : raise CompileError(
            "execute 的最终命令语法/编译错误：\n%s" % (sub_callback.message, ), sub_index, len(tokens) - 1)

        return functools.partial(cls.run, s=command, stages=tuple(stages),
            sub_command=sub_command, sub_callback=sub_callback)

    @classmethod
    def __split_chain__(cls, pre_process:CommandPerProcess, parser_result) :
        """
        拆出一层 execute 的子命令链。
        :return: (阶段列表, run 之后的子命令文本, run 之后的子命令 token 下标)
        """
        from .selector import is_single_entity_selector

        command = parser_result.command
        tokens = parser_result.tokens

        # 链在 run 处结束，run 之后的所有 token 都归子命令
        run_index = next((index for index, token in enumerate(tokens)
            if index and token["type"] == "Sub_Command" and token["token"] == "run"), None)
        chain_end = run_index if run_index is not None else len(tokens)
        sub_index = (run_index + 1) if run_index is not None else None
        sub_command = command[ tokens[sub_index]["start"] : ].strip() if sub_index is not None and sub_index < len(tokens) else ""

        # pre_process 已按 token 顺序编译好选择器/坐标/方块条件/旋转，按各子命令的 token 数量依次取用
        selectors = pre_process.selectors
        selector_index = 0
        position_iter, block_iter, rotation_iter = iter(pre_process.positions), \
            iter(pre_process.blocks), iter(pre_process.rotations)

        stages = []
        index = 1
        while index < chain_end :
            token = tokens[index]
            if token["type"] != "Sub_Command" : index += 1 ; continue

            keyword = token["token"]
            next_index = next((i for i in range(index + 1, chain_end) if tokens[i]["type"] == "Sub_Command"), chain_end)
            window = tokens[index + 1 : next_index]
            types = [item["type"] for item in window]

            # 注意：玩家名字（Player_Name）也会被编译成选择器，必须一起计数，
            # 否则 `execute if score a abc matches …` 这类写法会取不到目标。
            selector_count = types.count("Selector") + types.count("Player_Name")
            position_count = sum(types.count(name) for name in ("Absolute_Pos", "Relative_Pos", "Local_Pos")) // 3
            rotation_count = sum(types.count(name) for name in ("Absolute_Rotation", "Relative_Rotation")) // 2
            block_count = types.count("Block_ID(Condition)") + types.count("Block_ID")

            stage_selectors = selectors[selector_index : selector_index + selector_count]
            selector_index += selector_count
            stage_positions = [next(position_iter) for _ in range(position_count)]
            stage_rotations = [next(rotation_iter) for _ in range(rotation_count)]
            stage_blocks = [next(block_iter) for _ in range(block_count)]

            if keyword == "align" :
                stages.append(("align", window[0]["token"], command))
            elif keyword == "anchored" :
                stages.append(("anchored", window[0]["token"], command))
            elif keyword == "in" :
                stages.append(("in", window[0]["token"], command))

            elif keyword == "as" :
                if not stage_selectors : raise CompileError("execute as 缺少目标选择器", index, next_index - 1)
                stages.append(("as", stage_selectors[0], command))
            elif keyword == "at" :
                if not stage_selectors : raise CompileError("execute at 缺少目标选择器", index, next_index - 1)
                stages.append(("at", stage_selectors[0], command))

            elif keyword == "positioned" :
                if types and types[0] == "PositionedEntity" :
                    if not stage_selectors : raise CompileError("execute positioned as 缺少目标选择器", index, next_index - 1)
                    stages.append(("positioned_as", stage_selectors[0], command))
                else :
                    if not stage_positions : raise CompileError("execute positioned 缺少坐标", index, next_index - 1)
                    stages.append(("positioned_pos", stage_positions[0], command))

            elif keyword == "rotated" :
                if types and types[0] == "RotatedEntity" :
                    if not stage_selectors : raise CompileError("execute rotated as 缺少目标选择器", index, next_index - 1)
                    stages.append(("rotated_as", stage_selectors[0], command))
                else :
                    if not stage_rotations : raise CompileError("execute rotated 缺少旋转角", index, next_index - 1)
                    stages.append(("rotated_angle", stage_rotations[0], command))

            elif keyword == "facing" :
                if types and types[0] == "FacingArgument" :
                    if not stage_selectors : raise CompileError("execute facing entity 缺少目标选择器", index, next_index - 1)
                    target_anchor = window[-1]["token"] if types[-1] == "FacingAnchor" else "feet"
                    stages.append(("facing_entity", (stage_selectors[0], target_anchor), command))
                else :
                    if not stage_positions : raise CompileError("execute facing 缺少坐标", index, next_index - 1)
                    stages.append(("facing_pos", stage_positions[0], command))

            elif keyword in ("if", "unless") :
                invert = (keyword == "unless")
                if not window : raise CompileError("execute %s 缺少测试条件" % (keyword, ), index, next_index - 1)
                test_type = window[0]["token"]

                if test_type == "block" :
                    if not stage_positions or not stage_blocks :
                        raise CompileError("execute %s block 缺少坐标或方块条件" % (keyword, ), index, next_index - 1)
                    stages.append(("if_block", (stage_positions[0], stage_blocks[0], invert), command))

                elif test_type == "blocks" :
                    if len(stage_positions) < 3 :
                        raise CompileError("execute %s blocks 缺少区域坐标" % (keyword, ), index, next_index - 1)
                    mode = window[-1]["token"] if types[-1] == "Scan_Mode" else "all"
                    stages.append(("if_blocks", (stage_positions[0], stage_positions[1], stage_positions[2],
                        mode, invert), command))

                elif test_type == "entity" :
                    if not stage_selectors :
                        raise CompileError("execute %s entity 缺少目标选择器" % (keyword, ), index, next_index - 1)
                    stages.append(("if_entity", (stage_selectors[0], invert), command))

                elif test_type == "score" :
                    objective_list = [item["token"] for item in window if item["type"] == "Scoreboard_Name"]
                    operation = next((item["token"] for item in window if item["type"] == "Operation"), None)
                    if not stage_selectors or not objective_list or operation is None :
                        raise CompileError("execute %s score 缺少计分项或比较符" % (keyword, ), index, next_index - 1)
                    # 计分项只能挂在一个目标上：左边（以及比较时的右边）必须是单目标选择器
                    for selector_cursor, stage_selector in enumerate(stage_selectors) :
                        if is_single_entity_selector(stage_selector) : continue
                        token_range = pre_process.selectors_token_index[selector_index - selector_count + selector_cursor]
                        raise CompileError("execute %s score 的目标选择器必须是单目标类型"
                            % (keyword, ), token_range[0], token_range[1])
                    if operation == "matches" :
                        range_min = next((item["token"] for item in window if item["type"] == "Range_Min"), None)
                        range_max = next((item["token"] for item in window if item["type"] == "Range_Max"), None)
                        stages.append(("if_score", (stage_selectors[0], objective_list[0], operation,
                            None, None, range_min, range_max, invert), command))
                    else :
                        if len(stage_selectors) < 2 or len(objective_list) < 2 :
                            raise CompileError("execute %s score 缺少另一侧的计分项" % (keyword, ), index, next_index - 1)
                        stages.append(("if_score", (stage_selectors[0], objective_list[0], operation,
                            stage_selectors[1], objective_list[1], None, None, invert), command))

            index = next_index

        return stages, sub_command, sub_index

    @staticmethod
    def __anchor_pos__(entity:Entity, anchor:str) -> List[float] :
        """取实体的脚部 / 眼部位坐标（模拟器没有眼高数据，按碰撞箱高度 × 0.9 近似）。"""
        if anchor != "eyes" : return [float(i) for i in entity.Pos]

        from ..GameClass.entity import EntityAABBComponent, EntityScaleComponent
        aabb_comp = entity.get_component(EntityAABBComponent, bottom=True)
        scale_comp = entity.get_component(EntityScaleComponent, bottom=True)
        scale = float(scale_comp.Value) if scale_comp else 1.0
        height = (float(aabb_comp.Height) if aabb_comp else 1.8) * scale
        return [float(entity.Pos[0]), float(entity.Pos[1]) + height * 0.9, float(entity.Pos[2])]

    @staticmethod
    def __score_identities__(getter, context:CommandContext, game:MinecraftSimulator) :
        """
        把选择器的匹配结果转成计分板参与者（ScoreboardIdentity）。

        计分板本身不要求有实体：`/scoreboard players set a abc 2500` 可以给"假玩家 a"记分。
        所以当选择器是玩家名字、且世界里没有这个实体时，直接用名字构造假玩家身份，
        否则 `execute if score a abc matches 2500..` 对假玩家永远判不通过。
        """
        from ..GameClass.world import ScoreboardIdentity

        entities = getter(context, game)
        if entities : return [entity.ScoreboardIdentity for entity in entities]

        keywords = getattr(getter, "keywords", None)
        name = keywords.get("name") if isinstance(keywords, dict) else None
        if isinstance(name, str) :
            return [ScoreboardIdentity(name, ScoreboardIdentity.TypeFakePlayer)]
        return []

    @classmethod
    def __walk__(cls, context:CommandContext, game:MinecraftSimulator, stages:Tuple,
            failures:List[CommandResult]) :
        """
        深度优先遍历阶段表（显式栈，不用 Python 递归），按执行顺序 yield (最内层上下文, 上下文链)。

        选择器为空 / 条件不通过的分支不产出上下文，而是往 failures 里追加一条失败结果。
        execute 与 function 共用这一套遍历。
        """
        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError
        from .sub_compiler_3 import testforblocks

        # 栈项 (层号, 上下文, 上下文链, 锚点, 实体)：
        #   实体为 None —— 展开这一层（选择器只查一次、条件只判一次）；
        #   实体不为 None —— 该实体已被这一层选中，弹出时才读它的位置/朝向并钻进下一层，
        #   所以前一个分支执行出的改动对后一个分支的选择器、条件与实体状态都是可见的。
        work:List[Tuple[int, CommandContext, List[CommandContext], str, object]] = [(0, context, [], "feet", None)]
        while work :
            level, parent_context, chain, anchor, entity = work.pop()

            # 最内层：产出一个上下文
            if level == len(stages) :
                yield parent_context, chain
                continue

            kind, payload, stage_command = stages[level]
            fail_chain = list(chain) if chain else [parent_context]

            # 上一层选中的实体：现在才读它的状态，然后钻进下一层
            if entity is not None :
                if kind == "as" :
                    new_context = parent_context.with_executor(entity)
                elif kind == "at" :
                    new_context = CommandContext(parent_context.executer, entity.Dimension,
                        execute_1_19_50.__anchor_pos__(entity, anchor),
                        [float(entity.Rotation[0]), float(entity.Rotation[1])])
                elif kind == "positioned_as" :
                    new_context = CommandContext(parent_context.executer, entity.Dimension,
                        execute_1_19_50.__anchor_pos__(entity, anchor),
                        [float(i) for i in parent_context.rotation])
                elif kind == "rotated_as" :
                    new_context = CommandContext(parent_context.executer, parent_context.dimension,
                        [float(i) for i in parent_context.location],
                        [float(entity.Rotation[0]), float(entity.Rotation[1])])
                else :                                          # facing_entity
                    origin = [float(i) for i in parent_context.location]
                    target = execute_1_19_50.__anchor_pos__(entity, payload[1])
                    yaw, pitch = MathFunction.Vector3(target[0] - origin[0], target[1] - origin[1],
                        target[2] - origin[2]).to_minecraft_rotation()
                    new_context = CommandContext(parent_context.executer, parent_context.dimension,
                        origin, [float(yaw), float(pitch)])
                work.append((level + 1, new_context, chain + [new_context], anchor, None))
                continue

            # 需要逐个目标展开的子命令：选择器查一次，目标逆序压栈（左起先弹）
            if kind == "as" or kind == "at" or kind == "positioned_as" or \
            kind == "rotated_as" or kind == "facing_entity" :
                selector = payload[0] if kind == "facing_entity" else payload
                entity_list = selector(parent_context, game)
                if not entity_list :
                    failures.append(CommandResult(False, stage_command, "没有与目标选择器匹配的目标", fail_chain))
                    continue
                for _entity in reversed(entity_list) : work.append((level, parent_context, chain, anchor, _entity))

            elif kind == "anchored" :
                # 基岩版里 anchored 直接改执行位置：eyes/feet 把当前位置换成该实体的眼/脚位置。
                # 这里复制一份上下文，历史链里保留进入 anchored 之前的位置；也不算新的一层。
                if isinstance(parent_context.executer, Entity) :
                    parent_context = parent_context.with_position(
                        execute_1_19_50.__anchor_pos__(parent_context.executer, payload))
                work.append((level + 1, parent_context, chain, payload, None))

            elif kind == "align" :
                location = [float(i) for i in parent_context.location]
                for axis_index, axis in enumerate("xyz") :
                    if axis in payload : location[axis_index] = math.floor(location[axis_index])
                new_context = parent_context.with_position(location)
                work.append((level + 1, new_context, chain + [new_context], anchor, None))

            elif kind == "in" :
                pos_scale = Constants.DIMENSION_INFO[payload]["scale"]
                dimension = game.DimensionManager.get_dimension(payload)
                context_pos = [float(j/pos_scale) if i != 1 else float(j) for i,j in enumerate(parent_context.location)]
                new_context = CommandContext(parent_context.executer, dimension,
                    context_pos, [float(i) for i in parent_context.rotation])
                work.append((level + 1, new_context, chain + [new_context], anchor, None))

            elif kind == "positioned_pos" :
                new_context = parent_context.with_position([float(i) for i in payload(parent_context)])
                work.append((level + 1, new_context, chain + [new_context], anchor, None))

            elif kind == "rotated_angle" :
                new_context = parent_context.with_rotation([float(i) for i in payload(parent_context)])
                work.append((level + 1, new_context, chain + [new_context], anchor, None))

            elif kind == "facing_pos" :
                origin = [float(i) for i in parent_context.location]
                target = [float(i) for i in payload(parent_context)]
                yaw, pitch = MathFunction.Vector3(target[0] - origin[0], target[1] - origin[1],
                    target[2] - origin[2]).to_minecraft_rotation()
                new_context = CommandContext(parent_context.executer, parent_context.dimension,
                    origin, [float(yaw), float(pitch)])
                work.append((level + 1, new_context, chain + [new_context], anchor, None))

            elif kind == "if_block" :
                pos_get, block_test, invert = payload
                test_pos = [math.floor(i) for i in pos_get(parent_context)]
                try : permutation = parent_context.dimension.get_block_permutation(test_pos)
                except (UnloadedChunksError, IllegalPositionError) : passed = False
                else : passed = bool(block_test(permutation))
                if invert : passed = not passed
                if not passed :
                    failures.append(CommandResult(False, stage_command,
                        "条件不通过：%s 处的方块不匹配" % (tuple(test_pos), ), fail_chain))
                    continue
                work.append((level + 1, parent_context, chain, anchor, None))

            elif kind == "if_blocks" :
                start_a_get, end_a_get, start_b_get, mode, invert = payload
                passed = True
                try :
                    start_a = [math.floor(i) for i in start_a_get(parent_context)]
                    end_a = [math.floor(i) for i in end_a_get(parent_context)]
                    start_b = [math.floor(i) for i in start_b_get(parent_context)]
                    low = [min(start_a[i], end_a[i]) for i in range(3)]
                    high = [max(start_a[i], end_a[i]) for i in range(3)]
                    size = [high[i] - low[i] + 1 for i in range(3)]
                    if size[0] * size[1] * size[2] > 524288 : passed = False
                    else :
                        for dx, dy, dz in itertools.product(range(size[0]), range(size[1]), range(size[2])) :
                            pos_a = (low[0] + dx, low[1] + dy, low[2] + dz)
                            if mode == "masked" and parent_context.dimension.get_block_permutation(pos_a).name == "minecraft:air" : continue
                            if not testforblocks.__same_block__(parent_context.dimension, pos_a,
                                    (start_b[0] + dx, start_b[1] + dy, start_b[2] + dz)) : passed = False ; break
                except (UnloadedChunksError, IllegalPositionError) : passed = False
                if invert : passed = not passed
                if not passed :
                    failures.append(CommandResult(False, stage_command, "条件不通过：两个区域不相同", fail_chain))
                    continue
                work.append((level + 1, parent_context, chain, anchor, None))

            elif kind == "if_entity" :
                selector, invert = payload
                passed = bool(selector(parent_context, game))
                if invert : passed = not passed
                if not passed :
                    failures.append(CommandResult(False, stage_command, "条件不通过：没有匹配到目标", fail_chain))
                    continue
                work.append((level + 1, parent_context, chain, anchor, None))

            elif kind == "if_score" :
                left_get, left_name, operation, right_get, right_name, range_min, range_max, invert = payload
                passed = False
                objective = game.MinecraftWorld.Scoreboard.get_objective(left_name)
                if objective is not None :
                    left_list = execute_1_19_50.__score_identities__(left_get, parent_context, game)
                    if operation == "matches" :
                        for identity in left_list :
                            score = objective.get_score(identity)
                            if score is None : continue
                            if (range_min is None or int(score) >= range_min) and \
                                    (range_max is None or int(score) <= range_max) : passed = True ; break
                    else :
                        right_objective = game.MinecraftWorld.Scoreboard.get_objective(right_name)
                        if right_objective is not None :
                            right_list = execute_1_19_50.__score_identities__(right_get, parent_context, game)
                            for left_identity in left_list :
                                left_score = objective.get_score(left_identity)
                                if left_score is None : continue
                                for right_identity in right_list :
                                    right_score = right_objective.get_score(right_identity)
                                    if right_score is None : continue
                                    if SCORE_COMPARE[operation](int(left_score), int(right_score)) : passed = True ; break
                                if passed : break
                if invert : passed = not passed
                if not passed :
                    failures.append(CommandResult(False, stage_command, "条件不通过：计分项 %s 比较失败" % (left_name, ), fail_chain))
                    continue
                work.append((level + 1, parent_context, chain, anchor, None))

    def run(context:CommandContext, game:MinecraftSimulator, s:str, stages:Tuple,
            sub_command:str, sub_callback:Callable) :
        child_results:List[CommandResult] = []
        failures:List[CommandResult] = []

        # 遍历交给 __walk__，这里只负责把每个上下文交给子命令并收集结果
        for run_context, chain in execute_1_19_50.__walk__(context, game, stages, failures) :
            child_results.extend(failures) ; failures.clear()
            # 没有 run：只走上下文，走到最内层即算一次成功
            if sub_callback is None :
                child_results.append(CommandResult(True, s, "", chain if chain else [run_context]))
                continue
            child = sub_callback(run_context, game)
            if not isinstance(child, CommandResult) :       # 运行期仍可能拿到解析/编译错误对象
                child = CommandResult(False, sub_command, "%s: %s" % (
                    type(child).__name__, getattr(child, "message", child)), [run_context])
            # 链的最后一项就是子命令自己的执行上下文，子命令已记录过，这里只补前面的部分
            child.context_history = chain[:-1] + child.context_history if child.context_history else (chain or [run_context])
            child_results.append(child)
        child_results.extend(failures)

        success_count = sum(1 for child in child_results if child.success)
        result = CommandResult(bool(success_count), s, "", [context])
        result.child_results = child_results
        result.output = "命令执行完成：\n成功 %d 次，失败 %d 次" % (success_count, len(child_results) - success_count)

        return result


