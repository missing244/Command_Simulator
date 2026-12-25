# DebugUtility（调试、反馈与命令方块部署工具）

> 所属：`main_source/bedrock_edition/DebugUtility/`；文档范围：`__init__.py`、`terminal.py`、`feedback.py`、`cb_depoly.py`、`HtmlClass/__init__.py` 及 `HtmlClass/` 下四个 HTML 模板。
> 本文只做静态源码说明，未执行项目代码；示例标为“用法示例”，不保证在未初始化的存档上可运行。

相关文档：[simulator.md](simulator.md)（GameClass/thread、world、cb_run、loot）、[command_core.md](command_core.md)（CommandClass）、[MCCommandParser](../package/MCCommandParser.md)、[MCStructureManage](../package/MCStructureManage.md)、[MCStructureManage_formats](../package/MCStructureManage_formats.md)、[support.md](support.md)（Constants 等）。

## 1. 功能概述

`DebugUtility` 是模拟器运行时使用的“调试工具箱”，它不负责游戏规则本身，而是围绕 **调试终端**、**测试记录与网页反馈**、**命令方块部署脚本** 三件事，把开发者编写/修改命令世界的流程串起来。模块公开入口在 `main_source/bedrock_edition/DebugUtility/__init__.py:1-5`：

```text
CBDeployCompiler   cb_depoly.py   命令方块部署脚本编译器
Terminal_Compiler  terminal.py    调试终端指令编译器（#reload / #testing / #command）
DebugManager       feedback.py    测试记录管理、HTML 调试页、二进制导出
build_result_nodes feedback.py    把 CommandResult 树展平成节点列表
HtmlClass          HtmlClass/     四个 HTML 模板与 setTimeOut 辅助
```

入口 `__init__.py` 还重新导出了上游的 `MCCommandParser`、`CommandClass`、`GameClass`，三个子模块内部都通过 `from . import MCCommandParser, GameClass, CommandClass` 引用它们（`terminal.py:1`、`feedback.py:1`、`cb_depoly.py:3`）。

它在项目中的角色：

- **调试终端**：`MinecraftSimulator.DebugTerminal` 是一个 `TerminalManager`（定义在 `GameClass/thread.py:972-1062`），它持有 `DebugManager`，每个游戏刻在 `DebugTerminal.__tick__()` 中执行终端文本，并通过 `Terminal_Compiler` 解析以 `#` 开头的调试指令。
- **命令方块脚本**：`#reload` 会重新加载 BP 的 `.mcfunction` 并编译 `<WorldPath>/command_blocks/*.txt` 命令方块脚本，把方块写入世界（`terminal.py:106-132`）。
- **测试反馈**：`#testing set_area` / `#testing set_test` 设定测试区域与测试时长，测试期间命令方块、`/schedule` 得到的函数执行结果以及终端注册的循环/延时命令结果会按游戏刻写入 `DebugManager.DebugRecords`，测试结束后渲染 `CommandDebug.html` 并在浏览器打开（`feedback.py:120-135, 222-243`）。

依赖关系：

- 依赖 `GameClass.MinecraftSimulator`（游戏运行时、维度管理器、TickScheduler、StructureManage、CommandManager）与 `CommandClass`（`CommandResult`、`CommandContext`、`CompileError`、`MCCommandCall`）。
- 依赖 `MCCommandParser` 构造终端指令解析器 `TerminalCommandParser`。
- `feedback.py` 还依赖 `MCStructureManage`（测试区域快照按 mcstructure 编码）与 `package.python_nbt`（目前 import 但未在可见逻辑中使用）。
- 主窗口通过 `MinecraftSimulator.WebsiteRegister` 注入“临时网页注册”能力（`display_ui.py:2093` 赋值为 `http_server.register_tempfile`，实现见 `main_window/windows.py:187-199`），`DebugUtility` 所有网页都通过这个回调获得 URL。

典型调用链（测试反馈）：

1. 用户在终端输入 `#testing set_area ...`、`#testing set_test <时间> true`。
2. `TerminalManager.__tick__()` 执行终端文本 → `Terminal_Compiler` → `start_test` 配置 `DebugManager`。
3. 下一拍起，`DebugManager.set_testCallback` 注册的两个每拍回调分别在 tick 开始创建 `TestDataSave`（并抓取测试区域结构快照）和在 tick 结束倒计时。
4. 游戏刻期间 `CommandBlockRunner.__execute__`、`FunctionScheduledManager.__run`、终端循环/延时回调把 `CommandResult` 记入当前刻的 `TestDataSave`。
5. 测试时间结束时 `__open_website__()` 渲染 `CommandDebug.html`、注册临时网页并延时 2 秒打开浏览器。

## 2. 代码结构

```text
DebugUtility/
├─ __init__.py              公共导出
├─ terminal.py              终端指令解析器与 #reload/#testing/#command 编译/运行时函数
├─ feedback.py              build_result_nodes、TestDataSave、DebugManager、二进制格式
├─ cb_depoly.py             CBProps/CB_Command/CBDeployCompiler 与状态文件
└─ HtmlClass/
   ├─ __init__.py           导入时读取 4 个模板，提供 setTimeOut
   ├─ CommandDebug.html     测试结果调用树页面
   ├─ CommandLoad.html      #reload 失败时的函数/CB 编译错误页面
   ├─ CommandList.html      题库校验结果页面（REMARK + NODES）
   └─ WorldLoad.html        存档加载阶段 RP/BP 加载/读取错误页面
```

### 2.1 terminal.py

#### 2.1.1 终端指令语法

`TerminalCommandParser`（`terminal.py:15-59`）基于 `MCCommandParser.ParserSystem.Command_Parser` 构造，根关键字是 `#`，随后只接受四类分支：

| 指令 | 语法 | 说明 |
|---|---|---|
| 重载 | `#reload` | 重新加载函数并编译/部署命令方块脚本 |
| 重置测试环境 | `#testing reset all_load_chunk` / `all_scoreboard` / `all_ticking_area` | 分别卸载全部已加载区块、清空计分板、清空所有常加载区域 |
| 设置测试区域 | `#testing set_area <DimensionID> <x1> <y1> <z1> <x2> <y2> <z2>` | `DimensionID` 为 `Constants.DIMENSION_INFO` 的键：`overworld`、`nether`、`the_end`（`Constants.py:5-9`）；六个整数坐标，每轴自动把起点/终点排序 |
| 开始测试 | `#testing set_test <TestTime> <OpenWeb>` | `<TestTime>` 为 ≥1 的整数；`OpenWeb` 只能是字符串 `true`/`false` |
| 终端脚本命令 | `#command <tick_start_loop\|tick_end_loop\|tick_start_delay\|tick_end_delay> <时间> <MC命令…>` | 注册在 tick 开始/结束执行“循环”或“延时”的普通 MC 命令 |
| 其他 `#` 文本 | `#任意注释` | 解析树用 `AnyMsg("Note")` 兜底；`Terminal_Compiler` 在映射表查不到命令名时返回 `None` |

解析器细节：

- `#` 使用 `KeyWord("Command_Start", "#")`，匹配时本身不进入 token 列表（`parser_system.py:215,232`），因此 `tokens[0]["token"]` 是 `reload` / `testing` / `command` 或兜底文本。
- 分支中是字面量 `Char("Command", "reload")` 等，分隔符由 `Command_Parser` 的 `separator` 处理，指令词与参数之间需要一个空格分隔；`#testing set_test 100 true` 的 token 依次为 `testing`、`set_test`、`100`（int）、`true`（str）。
- 语法不完整或多余参数会返回失败的 `ParserResult`；`Int`/`Enum`/`Char` 的 `Not_Match` 错误包含位置信息（`base_match.py`）。
- `#reload` 使用 `re.compile(r'^#reload$')` 在 `TerminalManager.__execute` 中做“优先执行”预扫描（`thread.py:1000-1011`）：终端文本中任意一行的首个 `#reload` 会先于其它行执行，其余 `#reload` 行被跳过。

#### 2.1.2 Terminal_Compiler 与分派流程

`Terminal_Compiler(_game, s)`（`terminal.py:61-71`）：

1. 调用 `TerminalCommandParser.parser_v2(s, _game.GameVersion)` 得到 `ParserResult`。
2. 解析失败直接返回该 `ParserResult`（由调用方作为语法错误反馈）。
3. 用 `tokens[0]["token"]` 在 `{"reload", "testing", "command"}` 中查表；查不到返回 `None`；查到则把 `parser_result` 交给对应处理函数。
4. `command_reload`、`command_testing`、`command_command` 都返回 `functools.partial(...)`，其调用签名统一为 `(context: CommandContext, _game: MinecraftSimulator)`，执行后返回 `CommandResult`（`command_command` 在参数非法时可能返回 `CompileError`）。

调用入口是 `TerminalManager.run_command`（`thread.py:1049-1055`）：`call_obj is None` 返回 `None`；`isinstance(call_obj, ParserResult)` 返回解析结果；否则调用 `call_obj(self.DefaultContext, self.MainThread)`。默认上下文是“Server 执行者、overworld 维度、坐标 (0,0,0)、朝向 (0,0)”（`thread.py:984`）。

#### 2.1.3 #reload 编译流程

`reload_doing(context, _game, s)`（`terminal.py:106-132`）按以下顺序执行：

1. `_game.GameSource.MCFUNCTIONS.clear()`，然后 `_game.GameSource.update_BP_mcfunction()` 重新扫描各 BP 的 `functions/*.mcfunction`（实现见 `thread.py:555-569`）。
2. 对 overworld 调用 `Dimension.__reload_CB_chunk__()`（`dimension.py:679-682`）重建命令方块常加载区块（`Constants.COMMAND_BLOCK_LOAD_CHUNK`）。
3. `Function_Checker(_game)`（`terminal.py:77-104`）逐行编译 mcfunction：
   - 跳过空行与以 `#` 开头的注释行（正则 `MCFUNCTION_NONE_COMMAND`，`terminal.py:12`）；
   - 行内出现 `/` 前缀时报错“mcfunction命令不能以/开头”，不编译该行；
   - 调用 `_game.CommandManager.compile(command, version)`，`ParserResult` 与 `CompileError` 分别取错误位置并记录为 `(行号, 字符偏移, 命令, 错误信息)`；
   - 成功的行收集成可调用列表，最后写回 `MCFUNCTIONS[sub_path] = (abs_path, version, function_calls)`。
   - 返回值是 `Dict[abs_path, List[(line_no, char_idx, command, message)]]`。
4. 新建 `CBDeployCompiler(_game).compile()` 编译全部命令方块脚本（见 2.3）。
5. 只要函数错误、CB 文件打开错误或 CB 编译错误任一非空：
   - 再清空一次 `MCFUNCTIONS`（本地函数注册表变为空，等待下一次成功的 `#reload`）；
   - 以 `HtmlClass.CommandLoadHTML` 为模板，用 `json.dumps(...)` 对占位符
     `/*__FUNC_COMPILE_ERRORS__*/{}`、`/*__CB_FILES__*/{}`、`/*__CB_COMPILE_ERRORS__*/{}` 各替换一次；
   - 若 `_game.WebsiteRegister` 存在，注册页面并用 `HtmlClass.setTimeOut(2, webbrowser.open_new, url)` 延时 2 秒打开；返回失败 `CommandResult`（不写世界）；
   - 若 `WebsiteRegister` 为空，同样返回失败结果，只是不打开网页。
6. 无错误时调用 `cb_compiler.write_in_world()` 把命令方块写入世界，返回成功 `CommandResult(True, s, "已成功重载函数和命令方块", [context])`。

注意错误分支中“函数编译成功但 CB 编译失败”时函数注册表也会被清空；修好后需要再次 `#reload`。

#### 2.1.4 #testing reset / set_area / set_test

- `reset_test_data`（`terminal.py:160-184`）：
  - `all_load_chunk`：对所有维度的 `Dimension.__unload_all_chunk__()` 求和，返回卸载区块数量；实现会先保存普通区块、丢弃命令方块临时区块、解除实体引用（`dimension.py:684-709`）。
  - `all_scoreboard`：遍历 `MinecraftWorld.Scoreboard` 调用 `remove_objective`，返回移除计分项数量。
  - `all_ticking_area`：遍历所有维度，累加 `TickingArea.AreaCount` 后 `remove_all()`。
- `set_test_area`（`terminal.py:186-194`）：`DIMENSION_INFO` 枚举保证维度名有效，仍会调用 `get_dimension` 并处理 `None`。调用 `DebugManager.set_testArea(dim, start_pos, end_pos)`，保存的是 `(Dimension 对象, start 元组, end 元组)`。返回带区域文本的 `CommandResult`。
- `start_test`（`terminal.py:196-210`）：
  1. `DebugManager.set_testTime(time)`（≤0 会抛 `ValueError`，但解析器已经限制 ≥1）；
  2. `DebugManager.set_testCallback()`：清空 `Entities`/`DebugRecords`（保留 `AreaSetting`），注册两个 `TickScheduler` 每拍回调；
  3. `DebugManager.set_testWebview(web_view)`。
  
  返回的文本同时会提示当前是否已设置测试区域。`OpenWeb` 只在测试结束时用于决定是否打开网页。

`set_testCallback()` 的两个回调（`feedback.py:222-243`）：

- tick 开始回调（`register_interval(1, test_create_feedback)`）：为当前 tick 创建 `TestDataSave`；如果设置了 `AreaSetting`，则用 `MainThread.StructureManage.create_structure(*AreaSetting, unload_ok=True)` 抓取结构与实体快照写入 `TestSave.TestArea`；当 `TestTime <= 1` 时返回 `"break"` 停止自身的 interval。
- tick 结束回调（`register_interval(1, test_tickEnd_things, end_of_tick=True)`）：`TestTime -= 1`；当 `TestTime <= 0` 时若 `Webview` 为真调用 `__open_website__()`，并返回 `"break"` 停止自身。
- 因为 `#testing set_test` 是在 `DebugTerminal.__tick__()` 中执行的，而这两个 interval 注册的是下一拍（`register_interval` 以 `__global_tick + tick` 为首次执行时刻，`thread.py:675-681`），所以第一份记录从下一个游戏刻开始，当前终端所在的刻不记录。
- `TickEventScheduler` 会捕获回调返回 `"break"` 停止重复注册（`thread.py:683-706`）；回调抛出的异常不会被它捕获，会冒泡到主循环并导致模拟线程停止。

#### 2.1.5 #command 循环/延时命令

`command_command`（`terminal.py:213-224`）：

1. 取 `tokens[2]["token"]` 作为时间（int）；若 ≤0 返回 `CompileError("时间只能为正数", 2, 2)`（该异常的 `parser_result` 为 `None`）。
2. 用 `_game.CommandManager.compile(tokens[3]["token"], _game.GameVersion)` 编译后面的 MC 命令；结果若不是 callable（即 `ParserResult` 或 `CompileError`），直接返回。
3. 根据 `tokens[1]["token"]` 选择 `command_loop_start` / `command_loop_end` / `command_delay_start` / `command_delay_end`，返回 `functools.partial(func, s=tokens[3]["token"].strip(), time=time, command_obj=command_object)`。

四个执行函数（`terminal.py:226-272`）构造一个 Server 上下文（overworld、(0,0,0)、(0,0)），定义一个局部 `callback` 并注册到 `TickScheduler`：

| 指令 | 注册方式 | 结束时 | 输出前缀 |
|---|---|---|---|
| `tick_start_loop` | `register_interval(time, callback)` | 每 `time` 刻重复 | `[StartTick循环]` |
| `tick_end_loop` | `register_interval(time, callback, end_of_tick=True)` | 每 `time` 刻重复 | `[EndTick循环]` |
| `tick_start_delay` | `register_delay(time, callback)` | 一次 | `[StartTick延时]` |
| `tick_end_delay` | `register_delay(time, callback, end_of_tick=True)` | 一次 | `[EndTick延时]` |

`callback` 每次取出当前刻的 `TestDataSave`，执行 `command_obj(_context, _game)`，把结果前缀拼接到 `result.output` 前面，然后 `TestSave.Results.append(result)`。注册前会调用对应的 `unregister_interval(..., all=True)` / `unregister_delay(..., all=True)`；`TickEventScheduler` 按回调函数的 `__code__` 对象识别旧事件（`thread.py:639-665`），因此再次执行**同一个** `#command` 子命令会替换掉此前由同一处理函数注册的回调。

返回值文本分别为：“已设置tick开始循环函数/结束循环函数/开始延时函数/开始结束函数: 时间=N”。（最后一条的文案是源码原样。）

#### 2.1.6 TerminalManager 与 MinecraftSimulator 主循环

`TerminalManager` 不属于 `DebugUtility` 文件，但它是终端指令的实际宿主，位置 `main_source/bedrock_edition/GameClass/thread.py:972-1062`：

- 属性：`MainThread`、`TerminalSending: bool`、`TerminalCommand: str`、`TerminalRunCallback`、`DefaultContext`、`DebugManager`。
- `set_command(s)` 设置文本并把 `TerminalSending=True`；`set_run_callback(cb)` 设置结果回调。主窗口“发送”按钮走这两个方法（`display_ui.py:2325-2333`）。
- `__tick__()` 只有在 `TerminalSending` 为真时执行一次 `__execute()`，随后清空文本并复位标志；反馈传给 `TerminalRunCallback`（GUI 中为 `display_ui.py:2571-2600` 的 `feedback_callback`）。
- `__execute()` 的脚本规则（`thread.py:995-1046`）：
  1. 预扫描并优先执行第一条 `#reload`（及第一行 `#reload` 对应的反馈）；
  2. 逐行处理：空行跳过；`#` 开头行一律走 `run_command`（不受 `pass` 影响）；`end` 立即中断；`pass N` 使后面 N 个普通命令被跳过；其余行用 `CommandManager.run_command(self.DefaultContext, raw_line, version)` 执行普通命令；
  3. 返回 `List[(行下标, ParserResult|CompileError|CommandResult|None)]`。GUI 只渲染三种已知结果类型，`None` 会被静默忽略。
- 单拍 tick 顺序（`MinecraftSimulator.__tick__`，`thread.py:1317-1328`；由 `__game_looping__` 在 `thread.py:1400-1412` 中调用）：

```text
MinecraftWorld.__tick__()
DimensionManager.__tick__()
每个在线 Player.__tick__()
TickScheduler.__tick_start__()
CommandBlockRunner.__tick__()
FunctionScheduledManager.__tick__()
DebugTerminal.__tick__()          ← 终端指令在此执行
TickScheduler.__tick_end__()      ← 测试倒计时/打开网页在此发生
```

这个顺序决定了：终端指令在命令方块执行之后才运行；`#testing set_test` 设置的回调从下一拍开始；`#reload` 也不会影响当前拍已经跑过的命令方块。模拟器默认每轮 `time.sleep(0.1)`。

### 2.2 feedback.py

#### 2.2.1 build_result_nodes

`build_result_nodes(results)`（`feedback.py:16-35`）把一组 `CommandResult` 以及它们的 `child_results` 子树展平成列表：

- 返回 `List[Dict]`，每个节点是 `{"id": int, "parent": int, "result": CommandResult}`；
- 前序遍历：先父后子，`id` 就是节点在列表中的下标；
- 根节点 `parent == -1`；
- 使用显式栈，`children` 逆序压栈保证输出顺序与执行顺序一致；任意深度都不依赖 Python 递归。

`CommandResult.child_results` 由 `CommandClass` 的 `execute`/`function` 等编译器填充（见 [command_core.md](command_core.md)），函数调用、`execute` 展开等产生的子结果都挂在父结果的 `child_results` 上。

#### 2.2.2 测试数据的收集

测试记录按“游戏刻”组织在 `DebugManager.DebugRecords: Dict[int, TestDataSave]` 中，键是 `MinecraftWorld.CurrentTick.value`（`feedback.py:156-158`）。当前刻的反馈对象通过 `__get_feedback__()` 按该键查找（`feedback.py:160-162`）；若当前刻没有创建记录（例如测试未开始或已结束）会返回 `None`。

写入结果的三处主要来源：

1. 命令方块执行：`CommandBlockRunner.__execute__`（`cb_run.py:244-262`）把命令结果加上 `[循环/脉冲/连锁命令方块 (x,y,z) 条件=是/否 朝向=...]` 前缀后调用 `test_mode.set_result(result)`。`CommandBlockRunner.__tick__` 在 `TestTime <= 0` 时直接返回（`cb_run.py:83-85`）。
2. `/schedule` 命中的函数：`FunctionScheduledManager.__run`（`thread.py:1201-1215`）给结果加上 `"[/schedule达成条件]"` 前缀后调用 `set_result`。
3. 终端循环/延时回调：直接 `TestSave.Results.append(result)`（见 2.1.5），绕过了 `set_result`。

`TestDataSave.set_result`（`feedback.py:64-74`）除了 `Results.append`，还会遍历 `command_result.affected_entities`（每项是 `(op, [Entity...], ...)` 的 `EntityOP` 元组）中的实体，将尚未收集过的实体按 `UniqueID` 存入 `DebugManager.Entities`，值是 `Entity.serialization_dict()` 的 JSON 可序列化字典（`GameClass/entity.py:1295-1316`：`uid/type/pos/rotation/tags/valid/passengers` 递归）。传入非 `CommandResult` 会 `TypeError("command_result 传入了非命令反馈对象")`。

#### 2.2.3 测试区域快照

`AreaSetting` 在 `#testing set_area` 时设置，是 `(Dimension, start_pos, end_pos)`；`set_testCallback` 在每次测试期间创建 tick 记录时抓取一次快照，所以是**每刻一份**（测试时间越长、区域越大，开销越大）。快照对象类型为 `MCStructureManage.CommonStructure`（`StructureManager.create_structure`，`thread.py:751-...`），结构原点写入世界坐标，加载时实体的相对坐标可还原。

当区域内区块未加载时，`create_structure` 默认可能抛 `UnloadedChunksError`，但这里传入 `unload_ok=True`；具体行为以 `StructureManager` 文档为准。`#testing reset all_load_chunk` 会卸载所有区块，测试区域快照是否仍可抓取取决于该参数。

#### 2.2.4 二进制记录格式

以下均为小端无符号整数（源码见 `feedback.py:37-106, 110-212`）。没有现成的反序列化器在仓库内被调用，外部读取需按下面格式自行解析。

`TestDataSave` 两套格式（`RESULTS_MAGIC = b"TDS1"`、`ALL_MAGIC = b"TDS2"`）：

```text
TDS1（只有命令结果）
  bytes  b"TDS1"
  u32    Results 条数
  repeat:
    u32  单条 CommandResult.serialization() 的字节长度
    bytes CommandResult.serialization()  # 以 b"CRS1" 开头，见 CommandClass

TDS2（命令结果 + 测试区域快照）
  bytes  b"TDS2"
  （紧接与 TDS1 中魔数之后相同的 Results 段：u32 条数 + 每条长度+结果；不重复 TDS1 魔数）
  u8     是否存在 TestArea（0/1）
  若为 1：
    u32   结构数据长度
    bytes CommonStructure.save_as(buf, Codecs.MCSTRUCTURE) 的结果
```

`DebugManager` 的整体记录格式（`RECORDS_MAGIC = b"TDR1"`）：

```text
TDR1
  bytes  b"TDR1"
  u32    记录条数
  repeat（按刻号 int 升序）:
    u32  游戏刻号
    u32  数据长度
    bytes TestDataSave.serialization_all()（include_area=True 时的 TDS2）
          或 TestDataSave.serialization_results()（include_area=False 时的 TDS1）
```

实体单独导出：`serialization_entities()` 返回 UTF-8 JSON 字节串，形如
`{"<UniqueID>": {"uid": ..., "type": ..., "pos": [...], "rotation": [...], "tags": [...], "valid": true, "passengers": [...]}}`（`ensure_ascii=False`、无空格分隔符）。

`serialization_records(include_area: bool = True)` 与 `serialization_entities()` 在仓库中未发现被调用，属于对外提供的数据导出能力。

#### 2.2.5 HTML 调试页的生成与注册

`DebugManager.__open_website__()`（`feedback.py:120-135`）：

1. 若 `Webview` 为假、`MainThread.WebsiteRegister` 为空，或所有记录都没有 `Results`，直接返回，不生成页面。
2. `__webview_records__()`（`feedback.py:137-153`）把 `DebugRecords` 按 `int(tick)` 升序排列；每刻用 `build_result_nodes(record.Results)` 展平，再对每个节点执行 `node.pop("result")` 并把 `CommandResult.serialization_lightweight()` 的字段并入节点。最终每个刻的数据是 `{"tick": int, "nodes": [...]}`，节点字段为 `id`、`parent`、`success`、`command`、`output`、`contexts`、`affect_entities`。
3. `json.dumps(..., ensure_ascii=False)` 后把 `"</"` 替换为 `"<\\/"`，避免输出中夹带 `</script>` 截断脚本；用 `HtmlClass.CommandDebugHTML.replace("/*__DEBUG_RECORDS__*/[]", payload, 1)` 注入。
4. 调用 `WebsiteRegister(html_content)` 得到 URL，`setTimeOut(2, webbrowser.open_new, url)` 在后台线程延时 2 秒打开。

`serialization_lightweight()` 的单条结果字段（`CommandClass/__private.py:307-323`）：

| 字段 | 类型 | 来源 |
|---|---|---|
| `success` | bool | `CommandResult.success` |
| `command` | str | 执行到的命令文本 |
| `output` | str | 命令输出（可能含命令方块/调度/循环前缀） |
| `contexts` | list | 上下文历史，每项 `{executer, dimension, pos, rotation}`；`dimension` 是翻译名（主世界/下界/末地），`pos`/`rotation` 保留 5 位小数 |
| `affect_entities` | list[str] | 每个受影响实体的 `repr(entity)` 字符串 |

### 2.3 cb_depoly.py

#### 2.3.1 部署脚本语法

`CBDeployCompiler` 的 docstring（`cb_depoly.py:93-103`）给出的方言：

```text
① start <x> <y> <z>
② [方向,属性, ...] <MC命令>
   <MC命令>                  （沿用上次方向与属性）
③ [方向,属性, ...] empty
④ #注释
```

逐行规则：

- **注释**：`#` 必须是该行第一个非空格字符（`line.startswith("#", start_index)`），不支持行尾注释。
- **start**：先由大小写敏感的 `START_HEAD = start[ ]{1,}|start$` 判定该行是 start（`cb_depoly.py:104,140`），再用 `start\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s*$` 取坐标；必须正好三个整数。设置局部起点 `start_pos`，并把 `props` 重置为 `DEFAULT_PROPS`。坐标必须满足 `0 <= x < 96`、`0 <= y < 384`、`0 <= z < 96`（`LOCAL_X_RANGE/LOCAL_Y_RANGE/LOCAL_Z_RANGE`，`cb_depoly.py:19-21,118-125`）。写入世界时加上偏移 `WORLD_OFFSET = (1600, -64, 1600)`，即世界坐标范围 x∈[1600,1695]、y∈[-64,319]、z∈[1600,1695]。
- **命令方块行**：形如 `[属性列表] 命令`；方括号头必须位于行首（命令部分前不允许再出现其他前导内容），属性用 `,`、`;`、`，`、`；` 分隔，各项去空格。命令部分是 `]` 之后的全部文本（可含空格、选择器等）。没有方括号头则整行都是命令，方向/类型/条件/红绿石/延迟沿用上一次的值。
- **empty**：属性头之后（或整行）文本 `.strip().lower() == "empty"` 时，该行不编译命令但会放置一个命令为空字符串的命令方块，并推进光标。
- **光标推进**：每放置一个方块（包括 empty），光标按该行生效的 `direction` 的 `DIRECTION_VECTOR` 移动一格；`注释`、空行不移动。`start` 只设置起点，不放置方块。
- **大小写**：`start` 行检测大小写敏感（`START_RE` 的 `IGNORECASE` 实际上到不了大写的 `START` 行）；`empty` 比较时 `lower()`；方向别名 `y-`/`y+`/`z-`/`z+`/`x-`/`x+`、中文属性关键字必须完全匹配。

约定的属性表（`cb_depoly.py:9-50`）：

| 属性组 | 合法 token | 映射 | 默认值 |
|---|---|---|---|
| 类型 | `循环` / `连锁` / `脉冲` | `repeating_command_block` / `chain_command_block` / `command_block` | `repeating_command_block` |
| 朝向 | `y-` / `y+` / `z-` / `z+` / `x-` / `x+` | `direction` = 0 / 1 / 2 / 3 / 4 / 5 | `1`（y+） |
| 条件 | `有条件` / `无条件` | `conditional` = True / False | False |
| 红石 | `红石` / `常开` | `auto` = False / True | True（常开） |
| 延迟 | 一个或多个数字 | `delay` = int（tick） | 0 |

`DEFAULT_PROPS` 为：重复命令方块、朝 y+、无条件、常开、延迟 0。属性列表为空（如 `[]`）或含未知属性会抛 `CBDeployError`；同一属性重复出现时后写的覆盖前面的。数字延迟只接受纯数字（不接受负号）。

属性头解析在 `_parse_head`（`cb_depoly.py:163-173`），方向别名表 `DIRECTION_ALIAS`、类型表 `TYPE_KEYWORDS`、条件表 `CONDITIONAL_KEYWORDS`、红石表 `REDSTONE_KEYWORDS`（`cb_depoly.py:24-42`）。光标位移表 `DIRECTION_VECTOR` 与 Minecraft 方向索引一致：0=y-、1=y+、2=z-、3=z+、4=x-、5=x+。

#### 2.3.2 compile 读取与编译流程

`compile()`（`cb_depoly.py:184-229`）：

1. `self.commands.clear()`、`self.errors.clear()`（**不清空 `open_errors`**）。
2. 目录固定为 `<WorldPath>/command_blocks`，用 `Path.glob("*.txt")` **非递归**读取；文件顺序由文件系统决定。
3. 读取 `disabled_cb_files(WorldPath)`（读取同目录 `_cb_editor.json`），文件名在禁用集合中的跳过。
4. 每个文件按 `\n` 拆行（保留原始行文本），用行号从 1 开始计数：
   - 计算 `start_index`（跳过行首空格）、并记录方括号头命令部分的起始偏移 `except_head_index_start`；
   - 调用 `_parse_line(props, raw, start_index)`：
     - `#` 注释返回 `None`；
     - `start` 行返回坐标列表；
     - 命令方块行返回字符串（`empty` 返回 `""`）；
   - 列表返回值：作为新的起点并置 `_started=True`；
   - 字符串返回值：若尚未见过 `start` 则报 `CBDeployError("命令写入前需定义 start 命令")`；否则校验光标局部范围，生成 `CB_Command(world_pos=..., direction=..., type=..., conditional=..., auto=..., delay=..., command=_m)`，用当前属性推进光标；若不是空命令，调用 `_parser_command(_m)` 做 MC 命令编译检查；最后把 `CB_Command` 加入 `commands`。
   - 解析或编译错误写入 `errors[path]`。
5. 错误记录格式统一为 `(line_no, char_index, line_text, message)`：
   - `CBDeployError`：`char_index = 0`；
   - `SyntaxError`：`except_head_index_start + e.pos[0]`（`e` 来自命令解析器的语法异常）；
   - `CompileError`：`except_head_index_start + e.parser_result.tokens[e.start_index]["start"]`；
   - 其他异常：`char_index = 0`，消息为 `repr(e)`。
6. 文件打开失败（`PermissionError` 或其他异常）把字符串写入 `self.open_errors`，例如 `"<路径> 打开失败(权限不足)"` / `"打开失败(编码错误)"`。
7. 出错的行不会中断后续行的解析，但整个脚本不会通过 `#reload` 的写入检查（任何 error/open_error 都会让 `reload_doing` 走错误分支）。

`_parser_command`（`cb_depoly.py:176-180`）：调用 `main_thread.CommandManager.compile(command, main_thread.GameVersion)`，成功结果被丢弃（只用来验证），`ParserResult` 抛其 `.error`，`CompileError` 直接抛出。

#### 2.3.3 write_in_world

`write_in_world()`（`cb_depoly.py:231-248`）只在 `reload_doing` 确认无错误时调用：

1. 对 overworld 调用 `__reload_CB_chunk__()`，清空该维度命令方块临时区块。
2. 预生成 `BlockPermutation` 表：对 `TYPE_KEYWORDS` 的三个方块类型、`facing_direction` 0~5、`conditional_bit` False/True 的笛卡尔积构建置换；列表下标为 `direction * 2 + conditional`（因为 itertools.product 中 conditional 在最内层先 False 后 True）。
3. 遍历 `self.commands`：先 `Overworld.set_block_permutation(cb.world_pos, 置换)`，再 `get_block(cb.world_pos).get_component(BlockCommandComponent)` 并把组件字段设为 `Command = cb.command`、`Auto = cb.auto`、`TickDelay = cb.delay`。
4. 交付：`write_in_world` 不写其它维度；空的命令方块 `command == ""` 仍然会放置并清空命令组件；`Auto` 为 True（常开）的方块由 `CommandBlockRunner` 视为始终可激活（除非 `commandblocksenabled` 为假）。

#### 2.3.4 编辑器启用状态文件

`cb_depoly.py:52-75` 提供三个模块级函数（`DebugUtility.__init__` **没有**重新导出它们，主窗口编辑器直接 `from ..bedrock_edition.DebugUtility.cb_depoly import CB_STATE_FILE, disabled_cb_files, save_cb_editor_state`，见 `main_window/cb_editor.py:6-7`）：

- 文件名常量 `CB_STATE_FILE = "_cb_editor.json"`，位置 `<WorldPath>/command_blocks/_cb_editor.json`。
- 结构：`{"disabled": ["a.txt", "b.txt", ...]}`，保存被取消勾选、不参与编译的 CB 文件。
- `load_cb_editor_state(world_path) -> Dict`：文件缺失、JSON 损坏或内容不是 dict 时返回 `{}`。
- `save_cb_editor_state(world_path, state) -> None`：创建目录并以 UTF-8 写入，`ensure_ascii=False, indent=2`。
- `disabled_cb_files(world_path) -> set`：返回 `disabled` 列表的集合。

编辑器勾选状态立即落盘（`main_window/cb_editor.py:246-254`）；`#reload` 时 `compile()` 才读取。

### 2.4 HtmlClass 与模板

`HtmlClass/__init__.py` 在**导入时**读取四个模板为模块级字符串（`HtmlClass/__init__.py:3-7`）：

```python
WorldLoadHTML, CommandLoadHTML, CommandDebugHTML, CommandListHTML
```

如果模板文件被改动，需要重启 Python 进程重新导入才生效。`setTimeOut(sleep_time, func, *args1)`（`HtmlClass/__init__.py:9-13`）启动一个后台 `threading.Thread`，`time.sleep(sleep_time)` 后调用 `func(*args1)`，用于延迟打开浏览器。

四个模板与注入点：

| 模板（导出常量） | 精确占位符 | 注入方 | 页面用途与数据形状 |
|---|---|---|---|
| `CommandDebug.html`（`CommandDebugHTML`） | `/*__DEBUG_RECORDS__*/[]` | `feedback.py:132-133`（`DebugManager.__open_website__`） | 测试结果页；注入 `List[{"tick": int, "nodes": [{"id","parent","success","command","output","contexts","affect_entities",...}]}]`，JSON 已转义 `</` |
| `CommandLoad.html`（`CommandLoadHTML`） | `/*__FUNC_COMPILE_ERRORS__*/{}`、`/*__CB_FILES__*/{}`、`/*__CB_COMPILE_ERRORS__*/{}` | `terminal.py:118-123`（`reload_doing`） | 函数/CB 编译错误报告；前两项/第三项为 `{path: [(line, char_idx, cmd, msg), ...]}`，`CB_FILES` 实际注入 `cb_compiler.open_errors`（`List[str]`） |
| `WorldLoad.html`（`WorldLoadHTML`） | `/*__RP_LOAD_ERRORS__*/{}`、`/*__RP_READ_ERRORS__*/{}`、`/*__BP_LOAD_ERRORS__*/{}`、`/*__BP_READ_ERRORS__*/{}` | `thread.py:582-590`（`StartupGameSource.deserialization`） | 存档加载错误页；每项为 `{path: List[str]}`，内容非空的 dict 才被替换，空项保留 `{}` |
| `CommandList.html`（`CommandListHTML`） | `/*__DEBUG_REMARK__*/""`、`/*__DEBUG_NODES__*/[]` | `main_window/commandQB.py:309-313`（`build_command_list_html`） | 题库校验结果页；`REMARK` 为字符串，`NODES` 为与 CommandDebug 相同结构的扁平节点列表（来自 `build_result_nodes` + `serialization_lightweight`），JSON 已转义 `</` |

注意：`CommandDebug.html` 与 `CommandList.html` 都把节点/数据注入到 `<script>` 内的字符串常量，所有页面渲染时前端都用 `esc()` 转义 HTML；`terminal.py` 与 `thread.py` 的 JSON 注入没有转义 `</`（见第 5 节）。

模板前端能力（按模板）：

- **CommandDebug.html**：顶部统计（刻数、结果数、失败数、最大深度）、刻号条（点击切换刻）、搜索命令/输出、只看失败（只显示失败节点及其祖先链）、展开失败、折叠全部；调用树用“扁平行 + 缩进上限 `MAX_INDENT=3`”渲染，深层嵌套只在 meta 中显示 `L<层>`，避免行宽被挤窄，子节点按需展开。详情抽屉展示成功/失败、类型/坐标/条件/朝向（从输出前缀 `[循环命令方块 (x,y,z) 条件=否 朝向=y+]` 解析）、调用路径、完整命令、完整输出、受影响实体 chip、执行上下文链表格、复制命令和“在树中定位”。输出前缀解析依赖 `splitOutput` 的正则；`execute` 子结果与父命令文本相同时，子行只显示末尾 `if/unless` 或 `run` 子句（`childCommand`）。
- **CommandLoad.html**：顶部 Tab 为“函数编译 / CB文件 / CB编译”，每个错误按文件路径折叠，条目格式为“第 N 行[:列] 消息 + 出错命令”；兼容错误项为纯字符串的兜底；`CB文件` 面板是文件/字符串列表。
- **WorldLoad.html**：四个 Tab（RP 加载 / BP 加载 / RP 读取 / BP 读取），按路径折叠，每项为一行字符串错误。
- **CommandList.html**：与调试页同一套扁平树渲染，但没有“刻”的概念，支持顶部备注（`REMARK` 非空才显示）、展开全部/折叠、详情抽屉；数据由题库校验结果生成，不是 `DebugManager` 测试记录。

### 2.5 DebugManager / WebsiteRegister 的注册链路

1. `MinecraftSimulator.__init__` 创建 `self.WebsiteRegister: Callable[[Union[bytes, str]], str] = None`（`thread.py:1291`），并在 `self.DebugTerminal = TerminalManager(self)`（`thread.py:1301`）中创建 `DebugManager`。
2. 主窗口进入世界后把 `WebsiteRegister` 绑定为 `self.main_win.http_server.register_tempfile`（`display_ui.py:2093`）；`register_tempfile`（`windows.py:187-199`）把字符串内容以 UTF-8 编码存入内存字典（UUID 为键），最多保留 15 份（超出按插入顺序删除最早的一份），返回 `http://localhost:32323/?tempfile=<uuid>`。页面不会被写盘，属于临时 URL。
3. `DebugManager.__open_website__`、`reload_doing`、`StartupGameSource.deserialization` 都通过这个可调用对象注册页面；未设置 `WebsiteRegister` 时页面不生成/不打开（`CommandLoad` 的错误结果仍会返回给终端，只是没有网页链接；`CommandDebug` 直接静默跳过；`WorldLoad` 也不显示）。
4. 浏览器打开动作统一被延迟 2 秒（`HtmlClass.setTimeOut`），由后台线程执行 `webbrowser.open_new(url)`。

## 3. 核心对象与属性

### 3.1 CBProps（`cb_depoly.py:9-15`，TypedDict）

| 字段 | 类型 | 默认（`DEFAULT_PROPS`） | 含义 |
|---|---|---|---|
| `type` | `Literal["command_block", "chain_command_block", "repeating_command_block"]` | `"repeating_command_block"` | 方块类型 |
| `direction` | `Literal[0,1,2,3,4,5]` | `1`（y+） | 朝向（与 Minecraft `facing_direction` 一致） |
| `conditional` | bool | `False` | 是否有条件 |
| `auto` | bool | `True` | 是否常开（True=常开，False=红石激活） |
| `delay` | int | `0` | 延迟 tick |

属性是解析过程中的可变工作字典，`start` 时会 `props.update(DEFAULT_PROPS)` 重置。

### 3.2 CB_Command（`cb_depoly.py:78-87`，dataclass）

| 字段 | 类型 | 默认 | 含义 |
|---|---|---|---|
| `world_pos` | `Tuple[int, int, int]` | 无（必填） | 全局（世界）坐标，已含 `WORLD_OFFSET` |
| `direction` | int（0~5） | 无 | 朝向，`writing` 时映射为 `facing_direction` |
| `type` | str | 无 | 方块类型 id |
| `conditional` | bool | 无 | 有条件标志 |
| `auto` | bool | 无 | 常开标志 |
| `delay` | int | 无 | TickDelay |
| `command` | str | 无 | MC 命令文本；`empty` 行结果为 `""`（源码注释写“None 表示 empty”，见第 5 节） |

`CB_Command` 是纯数据类，可直接 JSON 序列化原始字段（如果外部需要）。

### 3.3 CBDeployCompiler（`cb_depoly.py:93-248`）

构造：`CBDeployCompiler(main_thread)`；若 `main_thread` 不是 `GameClass.MinecraftSimulator` 实例会抛 `TypeError("main_thread 需要传入 MinecraftSimulator 对象")`（`cb_depoly.py:108-111`）。

实例属性：

| 属性 | 类型 | 初值 | 说明 |
|---|---|---|---|
| `commands` | `List[CB_Command]` | `[]` | 最近一次 `compile()` 解析出的部署列表（含出错的脚本中成功的行） |
| `open_errors` | `List[str]` | `[]` | 文件打开失败信息（`compile()` 不清空） |
| `errors` | `Dict[str, List[Tuple[int,int,str,str]]]` | `{}` | 按文件路径分组的编译错误 |
| `_CBDeployCompiler__main_thread` | `MinecraftSimulator` | 构造参数 | 私有引用 |

公开方法：

| 方法 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `compile` | `compile(self)` | `None` | 清空 `commands`/`errors`，重新读取并编译；错误存入 `errors`/`open_errors` |
| `write_in_world` | `write_in_world(self)` | `None` | 重载 overworld 命令方块区块并写入全部 `commands`；应在无错误时调用 |

内部辅助：

- `_validate_local(x,y,z)`（staticmethod）：越界抛 `CBDeployError`。
- `_cursor_move(pos, direction)`（staticmethod）：就地修改坐标列表。
- `_parse_line(props, line, start_index)`：返回坐标列表、命令字符串或 `None`；接受注释/start/命令/empty。
- `_parse_head(props, content)`：解析方括号属性。
- `_parser_command(command)`：调用 `CommandManager.compile` 验证 MC 命令，失败抛异常。

模块常量：`WORLD_OFFSET = (1600, -64, 1600)`、`LOCAL_X_RANGE = (0, 96)`、`LOCAL_Y_RANGE = (0, 384)`、`LOCAL_Z_RANGE = (0, 96)`、`DIRECTION_ALIAS`、`DIRECTION_VECTOR`、`TYPE_KEYWORDS`、`CONDITIONAL_KEYWORDS`、`REDSTONE_KEYWORDS`、`DEFAULT_PROPS`、`CB_STATE_FILE = "_cb_editor.json"`（`cb_depoly.py:18-53`）。异常类 `CBDeployError(Exception)`（`cb_depoly.py:89`）不作为公共入口导出，但会出现在 `errors` 的消息文本里。

### 3.4 TestDataSave（`feedback.py:37-106`）

构造：`TestDataSave(debug_manager)`，由 `DebugManager` 在创建 tick 记录时传入自身。

| 属性 | 类型 | 初值 | 说明 |
|---|---|---|---|
| `RESULTS_MAGIC`（类属性） | bytes | `b"TDS1"` | 只含结果的格式魔数 |
| `ALL_MAGIC`（类属性） | bytes | `b"TDS2"` | 含区域快照的格式魔数 |
| `TestArea` | `Optional[CommonStructure]` | `None` | 该刻的测试区域结构快照 |
| `Results` | `List[CommandResult]` | `[]` | 该刻收集到的顶层命令结果（子结果在各自 `child_results` 中） |
| `_TestDataSave__manager` | `DebugManager` | 构造参数 | 用于收集 `Entities` 的引用 |

方法：

| 方法 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `set_result` | `set_result(command_result)` | `None` | 校验类型，收集 `affected_entities` 中的实体，再 `Results.append` |
| `serialization_results` | `serialization_results()` | `bytes` | TDS1 格式 |
| `serialization_all` | `serialization_all()` | `bytes` | TDS2 格式；`TestArea` 为 `None` 时写 u8 0 |
| `__write_results__` | `__write_results__(buf)` | `None` | 内部：写 Results 段 |

### 3.5 DebugManager（`feedback.py:108-246`）

构造：`DebugManager(main_thread: MinecraftSimulator)`；在 `TerminalManager.__init__` 中创建，可通过 `sim.DebugTerminal.DebugManager` 访问。

实例属性：

| 属性 | 类型 | 初值 | 说明 |
|---|---|---|---|
| `MainThread` | `MinecraftSimulator` | 构造参数 | 宿主模拟器 |
| `TestTime` | int | `0` | 剩余测试刻数；`<=0` 表示未在测试（`CommandBlockRunner` 据此早退） |
| `Webview` | bool | `False` | 测试结束是否打开 HTML 页面（`#testing set_test` 的 `OpenWeb`） |
| `AreaSetting` | `Optional[Tuple[Dimension, Tuple, Tuple]]` | `None` | `(维度对象, 起点, 终点)`；`set_test` 会保留它 |
| `Entities` | `Dict[int, dict]` | `{}` | 测试期间收集到的实体 `UniqueID -> serialization_dict()` |
| `DebugRecords` | `Dict[int, TestDataSave]` | `{}` | 刻号 -> 该刻记录 |
| `RECORDS_MAGIC`（类属性） | bytes | `b"TDR1"` | 记录流魔数 |

公开方法：

| 方法 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `set_testTime` | `set_testTime(time: int)` | `None` | `time <= 0` 抛 `ValueError("time 参数需要大于0的正数")` |
| `set_testArea` | `set_testArea(dimension, start, end)` | `None` | 只保存区域，不抓快照；`start`/`end` 为三元组 |
| `set_testCallback` | `set_testCallback()` | `None` | 清空 `Entities`、`DebugRecords`（保留 `AreaSetting`），注册测试期间的两个每拍回调 |
| `set_testWebview` | `set_testWebview(open: bool)` | `None` | 设置 `Webview` |
| `serialization_entities` | `serialization_entities()` | `bytes` | 导出实体 JSON（UTF-8） |
| `serialization_records` | `serialization_records(include_area=True)` | `bytes` | 导出 TDR1 记录流，按刻升序 |

内部/双下划线方法（`__x__` 形式，Python 不做名字改写，跨模块可直接按原名调用）：

| 方法 | 说明 |
|---|---|
| `__open_website__()` | 渲染并注册 `CommandDebug.html`；受 `Webview`/`WebsiteRegister`/是否有结果三重条件约束 |
| `__webview_records__()` | 组织 `[{"tick": int, "nodes": [...]}]` |
| `__create_feedback__()` | `DebugRecords.setdefault(CurrentTick, TestDataSave(self))` |
| `__get_feedback__()` | 按当前刻号取记录，取不到返回 `None`；被 `cb_run`、`thread.py` 的 schedule 与终端循环回调使用 |
| `__clear_all_feedback__()` | 清空 `Webview`、`AreaSetting`、`Entities`、`DebugRecords`；当前仓库中未被调用 |

### 3.6 模块级函数与常量

`terminal.py`：

| 名称 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `TerminalCommandParser` | 模块全局 `Command_Parser` 实例 | — | 终端指令解析树，见 2.1.1 |
| `Terminal_Compiler` | `Terminal_Compiler(_game, s)` | `None \| ParserResult \| functools.partial \| CompileError` | 对外入口；`#command` 失败时可能返回 `CompileError` |
| `Function_Checker` | `Function_Checker(_game)` | `Dict[str, List[Tuple[int,int,str,str]]]` | 逐行编译当前 `MCFUNCTIONS`，返回错误表 |
| 处理函数 | `command_reload/command_testing/command_command` | partial | 内部编译阶段；`reset_test_data/set_test_area/start_test/command_loop_*/command_delay_*` 为运行时执行函数 |

`feedback.py`：`build_result_nodes(results)`，以及 section 3.4/3.5 的两个类。

`cb_depoly.py`：`load_cb_editor_state(world_path)`、`save_cb_editor_state(world_path, state)`、`disabled_cb_files(world_path)`、`CBDeployError`。

`HtmlClass/__init__.py`：`BasePath`、四个模板字符串、`setTimeOut(sleep_time, func, *args1)`。

## 4. API 调用方法

### 4.1 推荐导入

```python
# 从项目根目录导入，'main_source' 与 'package' 需在 sys.path
from main_source.bedrock_edition import DebugUtility
from main_source.bedrock_edition.DebugUtility import (
    CBDeployCompiler, Terminal_Compiler, DebugManager,
    build_result_nodes, HtmlClass,
)

# 编辑器状态辅助函数不在 DebugUtility 顶层导出，需要直接引用子模块
from main_source.bedrock_edition.DebugUtility.cb_depoly import (
    CB_STATE_FILE, disabled_cb_files, save_cb_editor_state,
)
```

### 4.2 通过调试终端发起测试（GUI 内外通用）

在游戏运行后向终端发送多行文本（GUI 的“发送”按钮最终调用 `sim.DebugTerminal.set_command(text)` + `set_run_callback(...)`）：

```text
#testing reset all_load_chunk
#testing set_area overworld 1600 -64 1600 1660 0 1660
#testing set_test 100 true
```

终端文本在下一次 `DebugTerminal.__tick__` 执行；`#reload` 行优先执行。`set_area` 的坐标按各轴自动排序，测试期间每刻按该区域抓取一次结构快照，因此 100 刻 = 100 份快照，区域不宜过大。若不需要区域快照，可省略 `#testing set_area`（`start_test` 会给出“未设置测试区域”的提示，记录中 `TestArea` 全为 `None`）。

### 4.3 注册终端循环/延时命令

```text
#command tick_start_loop 20 say test loop
#command tick_end_delay 5 setblock 1600 -64 1600 stone
```

- 命令行里的“MC 命令”由 `CommandManager.compile` 编译，时间单位为游戏刻。
- 循环/延时结果会追加到测试期间当前刻的 `TestDataSave.Results`，并在输出前加 `[StartTick循环]` 等前缀。
- 这些回调在测试结束后**不会**被自动注销；再次发送同类型的 `#command` 会替换旧的同处理函数回调（见第 5 节风险）。

### 4.4 写入一份命令方块脚本

在存档的 `<WorldPath>/command_blocks/` 目录下建立 `.txt` 文件，例如：

```text
# demo.txt
start 0 0 0
[循环,y+,常开,20] say tick
[连锁,无条件,1] setblock ~ ~ ~ stone
empty
[脉冲,红石] setblock 1600 -60 1600 diamond_block
```

含义：

1. `start 0 0 0` 把局部光标指向 (0,0,0)，并重置为默认属性；
2. 第一条放在世界 (1600,-64,1600)，类型重复方块，朝 y+，常开，延迟 20，光标移到 (0,1,0)；
3. 第二条放在 (1600,-63,1600)，连锁方块，条件覆盖为无条件，延迟 1，命令为 `setblock ~ ~ ~ stone`，光标移到 (0,2,0)；
4. `empty` 在 (1600,-62,1600) 放一个空命令方块，光标移到 (0,3,0)；
5. 最后一条放在 (1600,-61,1600)，脉冲方块，需红石激活，光标沿 y+ 继续移动。

然后发送 `#reload`：函数编译 + CB 脚本编译；若任一错误，终端返回失败并（在 GUI 中）打开 `CommandLoad.html` 错误报告。同样也可以直接走 Python API（需在已加载存档的模拟器实例上，`write_in_world` 依赖 overworld 维度与方块实现）：

```python
from main_source.bedrock_edition.DebugUtility import CBDeployCompiler

sim = ...  # 已初始化的 GameClass.MinecraftSimulator 实例
compiler = CBDeployCompiler(sim)
compiler.compile()

if compiler.open_errors or compiler.errors:
    print("打开错误:", compiler.open_errors)
    for path, errs in compiler.errors.items():
        for line_no, col, command, msg in errs:
            print(f"{path}:{line_no}:{col} {msg}  | {command}")
else:
    compiler.write_in_world()   # 写入 overworld 命令方块区块
```

注意：若文件被 `_cb_editor.json` 的 `disabled` 列表禁用，`compile()` 会跳过它。

### 4.5 读取测试记录（二进制导出）

测试结束前（或期间）可以调用：

```python
from main_source.bedrock_edition.DebugUtility import DebugManager

dm: DebugManager = sim.DebugTerminal.DebugManager
records_bytes = dm.serialization_records(include_area=True)   # 以 b"TDR1" 开头
entities_bytes = dm.serialization_entities()                  # UTF-8 JSON

assert records_bytes[:4] == b"TDR1"
count = int.from_bytes(records_bytes[4:8], "little")
```

自己解析时按 2.2.4 的格式逐层读取：TDR1 → 每条（刻号、u32 长度、TDS2/TDS1）→ 每条结果（u32 长度、CRS1 结果体）。仓库没有提供反向解析工具；`CommandResult` 的字段说明见 [command_core.md](command_core.md)。

### 4.6 使用 build_result_nodes 生成网页数据

没有测试记录时，任何 `List[CommandResult]` 也可以单独展平：

```python
import json
from main_source.bedrock_edition.DebugUtility import build_result_nodes, HtmlClass

results = [...]  # List[CommandResult]
nodes = build_result_nodes(results)
for node in nodes:
    result = node.pop("result")                 # 去掉不可 JSON 序列化的对象
    node.update(result.serialization_lightweight())

payload = json.dumps(nodes, ensure_ascii=False).replace("</", "<\\/")
html = HtmlClass.CommandListHTML.replace("/*__DEBUG_NODES__*/[]", payload, 1)
html = html.replace('/*__DEBUG_REMARK__*/""',
                    json.dumps("我的备注", ensure_ascii=False), 1)
website_url = sim.WebsiteRegister(html)   # None 时需自行保存 html 到文件
```

这是 `main_window/commandQB.py:286-314` 生成题库校验页的同款做法。`build_result_nodes` 保留父子层级（`id`/`parent`），前端据此构建调用树；`success`、`command`、`output`、`contexts`、`affect_entities` 来自 `serialization_lightweight()`。

### 4.7 常见坑

- **终端命令不是立即执行**：GUI 的发送动作只是设置文本，实际在下一个 `DebugTerminal.__tick__` 执行（约 0.1 秒节拍之后），连续多次发送会覆盖尚未执行的 `TerminalCommand`；`#command` 的循环/延时回调依赖测试窗口（`__get_feedback__()` 取当前刻记录，测试未开始/已结束时为 `None`，见第 5 节）。
- **`#testing set_test` 会清空记录**：它调用 `set_testCallback`，清空 `DebugRecords` 与 `Entities`，但保留 `AreaSetting`；需要重新 `set_area` 才改变区域。
- **网页不会总打开**：`OpenWeb=true` 还需 `WebsiteRegister` 已绑定且至少有一条结果；否则静默不打开。
- **测试区域与 CB 区域的坐标关系**：CB 脚本 `start` 是局部坐标（0~95 等），实际写入坐标要加 `(1600,-64,1600)`；配置测试区域时若想覆盖命令方块，请使用世界坐标（例如 1600 附近）。
- **tab 缩进**：`compile()` 的 `start_index` 只跳过普通空格，tab 开头不会被识别为注释/`start`/属性头（`cb_depoly.py:204-205`）。
- 直接调用 `Terminal_Compiler` 时注意它可能返回 `None` / `ParserResult` / `CompileError`（`#command` 失败），需自行处理这些分支。

