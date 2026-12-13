"""
命令方块每刻执行器
====================================================================
执行模型（对齐基岩版）：

    1. 推进延时队列：TickDelay > 0 的命令方块被激活后先进入队列，等若干刻再跑；
    2. 扫描主世界常加载命令方块区块（Constants.COMMAND_BLOCK_LOAD_CHUNK）里
       的方块实体表（Chunk.BlockEntities）—— 只有带 minecraft:command 组件的
       方块才会出现在表里，因此不需要遍历 16×16×384 的 BlockIndex 数组；
    3. 依次执行本刻要跑的命令方块，并顺着 facing_direction 把链式方块串起来跑；
    4. 把本刻的激活状态记到内存，脉冲方块靠它做「上升沿触发」。

与模拟器其它部分的约定：

    * 命令通过 MinecraftSimulator.CommandManager.run_command 执行，执行上下文是
      CommandContext("CommandBlock", 维度, 方块坐标+0.5, 朝向yaw)；
    * 执行成功与否写回 BlockCommandComponent.SuccessCount（0/1），
      执行时刻写回 BlockCommandComponent.LastExecution（当前世界刻）；
    * 受 gamerule commandblocksenabled / maxcommandchainlength 约束；
    * 命令产生的结果会在调试终端（测试模式）里登记，和其它命令反馈一致。
====================================================================
"""

import traceback
from typing import Dict, List, Tuple, Optional, Set

from .. import Constants
from .dimension import Dimension
from .block import CommandBlockID, Block, BlockCommandComponent

# facing_direction -> 相对位移（0下 1上 2北 3南 4西 5东）
FACING_OFFSET: Dict[int, Tuple[int, int, int]] = {
    0: (0, -1, 0), 1: (0, 1, 0),
    2: (0, 0, -1), 3: (0, 0, 1),
    4: (-1, 0, 0), 5: (1, 0, 0),
}
FACING_OPPOSITE = {0: 1, 1: 0, 2: 3, 3: 2, 4: 5, 5: 4}
# 执行上下文里的朝向（yaw，度）：南=0 西=90 北=180 东=270
FACING_YAW = {2: 180.0, 3: 0.0, 4: 90.0, 5: 270.0}

REDSTONE_BLOCK = "minecraft:redstone_block"
CB_PULSE = "minecraft:command_block"
CB_CHAIN = "minecraft:chain_command_block"
CB_REPEATING = "minecraft:repeating_command_block"

# 输出前缀用的可读名称
CB_TYPE_NAME = {
    CB_PULSE: "脉冲",
    CB_CHAIN: "连锁",
    CB_REPEATING: "循环",
}
FACING_LABEL = {0: "y-", 1: "y+", 2: "z-", 3: "z+", 4: "x-", 5: "x+"}

Position = Tuple[int, int, int]


class CommandBlockRunner :
    """
    命令方块执行器，挂在 MinecraftSimulator 上，由主世界的 Dimension.__tick__ 每刻驱动。

    可观察状态：
        Schedules        —— {坐标: 剩余刻数}，TickDelay 延时队列
        LastActivated    —— {坐标: 上一刻是否激活}，脉冲方块用它判断上升沿
        ExecutedCount    —— 本刻已经执行了几条命令（和 maxcommandchainlength 比较）
    """


    def __init__(self, main_thread) :
        from .thread import MinecraftSimulator
        self.MainThread:MinecraftSimulator = main_thread
        self.Schedules:Dict[Position, int] = {}
        self.LastActivated:Dict[Position, bool] = {}
        self.LastActivatedSource:Dict[Position, object] = {}     # 上次判定用的命令组件对象
        self.ExecutedCount:int = 0

        # 每刻临时状态
        self.CurrentTick:int = 0
        self.ToRun:List[Position] = []
        self.Pending:Set[Position] = set()          # 本刻已排队（去重）
        self.ActivatedUpdate:Dict[Position, bool] = {}

    # ───────────────────────── 每刻入口 ─────────────────────────
    def __tick__(self) :
        game = self.MainThread
        if game.DebugTerminal.DebugManager.TestTime <= 0 : return

        world = game.MinecraftWorld
        if not world.GameRule.commandblocksenabled : return
        dimension = game.DimensionManager.get_dimension("overworld")
        if dimension is None : return

        self.CurrentTick = int(world.CurrentTick)
        self.ExecutedCount = 0
        self.ToRun = []
        self.Pending = set()
        self.ActivatedUpdate = {}
        max_chain = int(world.GameRule.maxcommandchainlength)

        # 1) 延时队列
        for pos, remain in list(self.Schedules.items()) :
            got = self.__get_cb__(dimension, pos)
            if got is None :                                    # 方块已经不存在
                del self.Schedules[pos] ; continue
            _, comp = got
            if not self.__can_activate__(dimension, pos, comp.Auto) :
                del self.Schedules[pos] ; continue              # 失去激活条件，计划作废
            remain -= 1
            if remain > 0 :
                self.Schedules[pos] = remain ; continue
            del self.Schedules[pos]
            if pos in self.Pending : continue
            self.Pending.add(pos)
            self.ToRun.append(pos)

        # 2) 扫描常加载命令方块区块里的方块实体表（只有带方块实体的方块才会出现在表里，
        #    所以这里拿到的是「候选坐标」，真正的方块对象统一走 Dimension.get_block）
        for chunk_pos in Constants.COMMAND_BLOCK_LOAD_CHUNK :
            try : chunk = dimension.__get_chunk__(chunk_pos, False)
            except Exception : continue                       # 区块没载入内存
            entities = chunk.BlockEntities
            if not entities : continue
            for pos in [(block.x, block.y, block.z) for block in entities.values()] :
                got = self.__get_cb__(dimension, pos)
                if got is None : continue
                block, _ = got
                if block.Permutation.name == CB_CHAIN : continue      # 链式方块只能被前一个方块触发
                ret = self.__load__(dimension, block, pos)
                if ret is True : self.ToRun.append(pos)
                elif ret is not False : self.Schedules[pos] = ret

        # 3) 执行（链式方块在这里被串起来）
        for pos in self.ToRun :
            self.__run__(dimension, pos, max_chain)

        # 4) 回写本刻的激活状态（脉冲方块下一刻据此判断上升沿）
        self.LastActivated.update(self.ActivatedUpdate)

    # ───────────────────────── 激活判定 ─────────────────────────
    def __load__(self, dimension:Dimension, block:Block, pos:Position):
        """
        判断一个命令方块本刻能不能跑。

        返回 True 表示本刻执行；返回整数表示需要延时这么多刻（已写入 Schedules）；
        返回 False 表示本刻不执行。
        """
        if pos in self.Pending : return False
        comp = block.get_component("minecraft:command")
        if comp is None : return False
        name = block.Permutation.name
        if name == CB_REPEATING and pos in self.Schedules : return False   # 已在延时队列里

        activate = self.__can_activate__(dimension, pos, comp.Auto)
        if name == CB_PULSE :
            # 与基岩版一致：脉冲方块「设置完毕」后立即激活一次，此后只有方块实体被重建
            # （/clone、/structure 放置带 NBT 的方块、重新放置等）才会再次激活。
            # 判断依据：命令组件对象换了新的，就当作一块全新的方块。
            if self.LastActivatedSource.get(pos) is not comp :
                self.LastActivatedSource[pos] = comp
                self.LastActivated[pos] = False
            can_run = activate and not self.LastActivated.get(pos, False)
            self.ActivatedUpdate[pos] = activate
        else :
            can_run = activate
        if not can_run : return False

        self.Pending.add(pos)
        delay = int(comp.TickDelay)
        return True if delay <= 0 else delay

    def __can_activate__(self, dimension:Dimension, pos:Position, auto:bool) -> bool :
        """常开的方块始终激活；否则要求六个相邻方块里有红石块"""
        if auto : return True
        for offset in FACING_OFFSET.values() :
            check_pos = (pos[0] + offset[0], pos[1] + offset[1], pos[2] + offset[2])
            try : permutation = dimension.get_block_permutation(check_pos)
            except Exception : continue
            if permutation.name == REDSTONE_BLOCK : return True
        return False

    def __get_cb__(self, dimension:Dimension, pos:Position) :
        """取坐标处的命令方块与组件；不是命令方块（或区块没载入）返回 None"""
        try : block = dimension.get_block(pos)
        except Exception : return None
        if block.Permutation.name not in CommandBlockID : return None
        comp = block.get_component("minecraft:command")
        return None if comp is None else (block, comp)

    # ───────────────────────── 执行与链式传递 ─────────────────────────
    def __run__(self, dimension:Dimension, start_pos:Position, max_chain:int) :
        cur = start_pos
        load_successful = True
        while True :
            if self.ExecutedCount >= max_chain : return

            got = self.__get_cb__(dimension, cur)
            if got is None : return
            block, comp = got
            if int(comp.LastExecution) == self.CurrentTick : return       # 本刻跑过了（防回环）

            facing = int(block.Permutation.states.get("facing_direction", 0))
            if load_successful :
                if block.Permutation.states.get("conditional_bit", False) :
                    condition_ok = self.__check_condition__(dimension, cur, facing)
                else : condition_ok = True
            else : condition_ok = False

            if condition_ok and comp.Command.strip() :
                self.__execute__(dimension, cur, block, comp)
                if self.ExecutedCount >= max_chain : return
            elif not condition_ok :
                # 这一拍没有执行（条件不满足，或被前面的方块带停）：把成功次数清零。
                # 否则下游的有条件方块会读到上一次留下的 success=1，导致条件已经失效也放行。
                comp.SuccessCount = 0

            # 沿当前方块朝向找下一个链式方块
            offset = FACING_OFFSET.get(facing, (0, 0, 0))
            next_pos = (cur[0] + offset[0], cur[1] + offset[1], cur[2] + offset[2])
            got = self.__get_cb__(dimension, next_pos)
            if got is None : return
            next_block, _ = got
            if next_block.Permutation.name != CB_CHAIN : return

            ret = self.__load__(dimension, next_block, next_pos)
            if ret is True :
                cur = next_pos
                load_successful = True
            elif ret is not False :
                self.Schedules[next_pos] = ret                             # 延时的链式方块，链到此为止
                return
            else :
                cur = next_pos
                load_successful = False

    def __check_condition__(self, dimension:Dimension, pos:Position, facing:int) -> bool :
        """有条件方块：要求指向它的那个方块本刻执行过，且执行成功"""
        opposite = FACING_OPPOSITE.get(facing, 0)
        offset = FACING_OFFSET[opposite]
        back_pos = (pos[0] + offset[0], pos[1] + offset[1], pos[2] + offset[2])
        got = self.__get_cb__(dimension, back_pos)
        if got is None : return False
        _, comp = got
        return comp.SuccessCount > 0

    def __execute__(self, dimension:Dimension, pos:Position, block:Block, comp:BlockCommandComponent) :
        from ..CommandClass import CommandContext, CommandResult, CompileError

        game = self.MainThread
        context = CommandContext("CommandBlock", dimension,
            [pos[0] + 0.5, pos[1] + 0.5, pos[2] + 0.5],
            [0.0, 0.0])

        success = False
        result = game.CommandManager.run_command(context, comp.Command, game.GameVersion)
        if isinstance(result, CommandResult) : pass
        elif isinstance(result, CompileError) : result = CommandResult(False, 
            result.parser_result.command, "命令编译失败：\n" + result.message, [context])
        else : result = CommandResult(False, result.command, "命令编译失败：\n" + str(result.error), [context])

        success = bool(result.success)
        test_mode = game.DebugTerminal.DebugManager.__get_feedback__()
        result.output = self.__describe_block__(block, pos) + "\n" + result.output
        if test_mode : test_mode.set_result(result)
        comp.SuccessCount = 1 if success else 0
        comp.LastExecution = self.CurrentTick
        self.ExecutedCount += 1

    @staticmethod
    def __describe_block__(block:Block, pos:Position) -> str :
        """命令方块输出前缀：类型、坐标、是否条件约束、朝向"""
        type_name = block.Permutation.name
        states = block.Permutation.states
        facing = int(states.get("facing_direction", 0))
        conditional = bool(states.get("conditional_bit", False))
        return "[%s命令方块 (%d,%d,%d) 条件=%s 朝向=%s] " % (
            CB_TYPE_NAME.get(type_name, type_name), pos[0], pos[1], pos[2],
            "是" if conditional else "否", FACING_LABEL.get(facing, "?"))



