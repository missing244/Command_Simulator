# 模拟器生命周期与世界数据（GameClass）

> 所属：`main_source/bedrock_edition/GameClass/`；文档范围：`thread.py`、`world.py`、`cb_run.py`、`loot.py`、`__init__.py`。
>
> 本文为静态阅读整理，未运行项目代码；代码块均为“用法示例”。维度/区块/方块细节见 [world_storage.md](world_storage.md)，实体/玩家/物品见 [entity_item.md](entity_item.md)，命令编译与结果对象见 [command_core.md](command_core.md)，调试终端/CB 部署/测试反馈见 [debug_utility.md](debug_utility.md)，常量与 `GAMERULE` 数据表见 [support.md](support.md)。

## 1. 功能概述

### 1.1 定位与职责

`MinecraftSimulator`（`main_source/bedrock_edition/GameClass/thread.py:1271-1415`）是整个模拟器的“总装对象”：它把定义数据加载、世界数据、维度、命令编译、命令方块、函数调度、战利品、结构文件与调试终端组合在一起，并用自己的后台线程按“刻”推进。`GameClass` 包本身只显式导出 `MinecraftSimulator`，另外把 `nbt`、`MCBELab`、`jsonc` 挂在包上（`main_source/bedrock_edition/GameClass/__init__.py:1-5`）；`main_source/bedrock_edition/__init__.py:14-15` 还提供顶层别名 `MinecraftSimulator = GameClass.MinecraftSimulator` 与 `CommandContext = CommandClass.CommandContext`；导入路径见 4.1。

主要职责：

- **生命周期**：`__init__` 装配子管理器 → `__start_up__` 按 `load_player` 读档并按 `loop_thread` 决定是否启动循环线程 → `__game_looping__` 每轮调用 `__tick__()` 推进 → `__ending__` 写回存档。
- **数据装载**：`StartupGameSource` 从 `hardcore.zip` 读内置注册表，再从世界的 `resource_packs` / `behavior_packs` 补充方块、物品、实体、配方、战利品表等；`.mcfunction` 只在调试终端执行 `#reload` 时装载和编译。
- **运行调度**：`TickEventScheduler`（延时/循环回调）、`FunctionScheduledManager`（`/schedule`）、`CommandBlockRunner`（命令方块）、`TerminalManager`（调试终端与测试窗口）。
- **命令执行**：`CommandManager` 负责解析/编译/缓存，通过 `MCCommandParser` 与 `CommandClass` 执行。
- **数据持久化**：`World` 保存 `world.json` 与 `scoreboard.nbt`；`MinecraftSimulator` 保存 `levelname.txt` 与 `playerdata.nbt`；`StructureManager` 读写世界的 `structures/*.mcstructure`；`Dimension` 的区块库落在各维度目录。

### 1.2 依赖关系

- `package.MCCommandParser`：`CommandManager.compile`（`thread.py:1235`）调用 `Start_Tokenizer_V2(command, version)`；`CommandManager` 只按 `.success` 区分语法阶段。
- `package.MCStructureManage`：`StructureManager` 使用 `CommonStructure`（`from_buffer` / `save_as` / `block_index` / `block_palette` / `block_nbt` / `entity_nbt` / `origin` / `size`）与 `Codecs.MCSTRUCTURE`（`thread.py:8`）。
- `package.MCBELab`：`thread.py:754` 导入 `GetNbtUID` / `GenerateBlockEntityNBT`，结构保存用 `GetNbtUID` 判断方块是否需要序列化方块实体（`thread.py:779-782`；`GenerateBlockEntityNBT` 在本文件未被调用）；`GameClass/__init__.py:2` 也暴露 `MCBELab`。
- `CommandClass`：`Start_Compile`、`CompileError`、`CommandContext`、`CommandResult`、`MCCommandCall` 等，供 `CommandManager`、`TerminalManager`、`FunctionScheduledManager`、`CommandBlockRunner` 使用；多为函数内延迟导入以避开循环依赖。
- `DebugUtility`：`Terminal_Compiler`、`DebugManager`、`CBDeployCompiler`、`HtmlClass`，供 `TerminalManager`、`StartupGameSource.deserialization` 与 `#reload` 使用；细节见 [debug_utility.md](debug_utility.md)。
- `Constants`、`package.python_nbt`（以 `nbt` 暴露）、`python_numpy`（`np`）、`jsonc` 与同包模块 `world.py`/`dimension.py`/`entity.py`/`block.py`/`item.py`/`cb_run.py`/`loot.py`：分别提供数据表、NBT、定宽数值、JSONC 读取以及世界/维度/实体/方块/物品/命令方块/战利品实现；`SimulatorModule` 为每个模拟器绑定这些运行时类。

### 1.3 典型调用链

1. **GUI 进入世界**（`main_source/main_window/display_ui.py:2070-2099`）：创建 `MinecraftSimulator(Path("save_world", id))`，设置 `WebsiteRegister`（临时网页注册函数）、`ErrorCallback`，通过 `TickScheduler.register_interval(1, display_GT)` 注册 UI 刷新，最后 `__start_up__()`。
2. **退出/停止**（`display_ui.py:2303-2319`）：把 `game_process.IsGameRunning = False`，循环线程下一轮退出并自行调用 `__ending__` 完成落盘。
3. **判题/离线执行**（`main_source/main_window/commandQB.py:64-105`）：`SimulatorSession` 继承 `MinecraftSimulator`，以 `challenge=True` 与 `Path(":memory:")` 构造，不启动 tick 线程，手工反序列化定义后直接 `CommandManager.compile/run_command` 同步执行。详见 4.3。
4. **调试终端**（`display_ui.py:2325-2333`）：`DebugTerminal.set_command(text)` 只写入待执行文本并置 `TerminalSending=True`；真正的解析与执行发生在循环线程的下一次 `DebugTerminal.__tick__`。

## 2. 代码结构

### 2.1 文件与类目录

```text
GameClass/
├── __init__.py                nbt / MCBELab / jsonc / MinecraftSimulator
├── thread.py
│   ├── MinecraftSimulator (1271-1415)          总装：生命周期、线程、属性
│   ├── StartupGameSource (20-595)              硬编码数据、资源包/行为包、函数表
│   ├── DimensionManager (597-626)              维度创建、tick、存档委托
│   ├── TickEventScheduler (628-706)            延时/循环回调
│   ├── StructureManager (708-970)              .mcstructure 缓存、创建、放置
│   ├── TerminalManager (972-1062)              调试终端脚本与回调
│   ├── SimulatorModule (1064-1074)             绑定运行时类
│   ├── FunctionScheduledManager (1076-1215)    /schedule 计划
│   ├── CommandManager (1217-1269)              解析/编译缓存/执行
│   └── BlockRegisterData / RunTimeCallback (11-17)
├── world.py (15-431)          GameRuleManager / Scoreboard* / World
├── cb_run.py (57-276)         CommandBlockRunner
└── loot.py (11-203)           LootTableManager
```

### 2.2 初始化顺序与对象图

`MinecraftSimulator.__init__`（`thread.py:1275-1311`）按固定顺序装配，后面的对象可以直接读取前面对象已经建好的属性：

| 顺序 | 语句 | 生成对象 | 依赖/备注 |
| --- | --- | --- | --- |
| 1 | `SimulatorModule(self)` | 绑定了 `context` 的 `Entity`/`Player`/`ItemStack`/`BlockPermutation` 子类 | `sundries_type.bind_context`，`thread.py:1064-1074` |
| 2 | `TickEventScheduler()` | `TickScheduler` | 无依赖 |
| 3 | `StructureManager(self)` | `StructureManage` | 需要 `WorldPath`、`IsChallenge` |
| 4 | `StartupGameSource(self)` | `GameSource` | 读 `hardcore.zip`；非 challenge 时立即扫描包目录并校验 manifest |
| 5 | `LootTableManager(self)` | `LootManager` | 需要 `SimulatorModule.ItemStack` 与 `GameSource.LOOT_TABLE` |
| 6 | `World(self)` | `MinecraftWorld` | 内含 `GameRule`、`Scoreboard` |
| 7 | `DimensionManager(self)` | `DimensionManager` | 需要 `SimulatorModule.BlockPermutation`、`MinecraftWorld.WorldType` 等 |
| 8 | `CommandManager(self)` | `CommandManager` | 需要 `GameVersion` |
| 9 | `TerminalManager(self)` | `DebugTerminal` | 需要已创建好的 overworld；同时创建 `DebugManager` |
| 10 | `FunctionScheduledManager(self)` | `FunctionScheduled` | |
| 11 | `CommandBlockRunner(self)` | `CommandBlockRunner` | |
| 12 | `OnlinePlayer=[]`、`LoopThread=threading.Thread(...)` | 玩家列表、线程 | 线程尚未启动 |
| 13 | 读取 `WorldPath/"levelname.txt"` | `LevelName` | 读不到时保持 `"New_World"`；只去掉 `\n` |

注意没有名为 `Time` 的 `World` 属性：时间在 `dimension.py` 的 `Dimension.Timer` 中，且只有主世界创建 Timer（`world_storage.md` 也有相关说明）。

### 2.3 循环线程与 tick 顺序

后台线程入口是 `__game_looping__`（`thread.py:1400-1412`）：每轮在未暂停时调用 `MinecraftSimulator.__tick__()`（`thread.py:1317-1328`）。`__tick__()` 内的单拍顺序如下：

| 顺序 | 调用 | 行为 | 位置 |
| --- | --- | --- | --- |
| 1 | `MinecraftWorld.__tick__()` | `CurrentTick += 1` | `thread.py:1318`；`world.py:336-337` |
| 2 | `DimensionManager.__tick__()` | 逐维度 tick：加载/卸载区块、实体 tick、时间推进 | `thread.py:1319`；`dimension.py:716-749` |
| 3 | `for _player in OnlinePlayer: _player.__tick__()` | 在线玩家 tick（玩家由 `OnlinePlayer` 列表单独 tick） | `thread.py:1320` |
| 4 | `TickScheduler.__tick_start__()` | 执行 start 桶回调 | `thread.py:1321` |
| 5 | `CommandBlockRunner.__tick__()` | 命令方块执行（受 `TestTime` 与 `commandblocksenabled` 限制） | `thread.py:1322`；`cb_run.py:83-136` |
| 6 | `FunctionScheduled.__tick__()` | `/schedule` 延时/区域计划推进 | `thread.py:1326` |
| 7 | `DebugTerminal.__tick__()` | 若 `TerminalSending` 为真则执行终端脚本并回调结果 | `thread.py:1327`；`thread.py:988-993` |
| 8 | `TickScheduler.__tick_end__()` | 执行 end 桶回调，然后 `global_tick += 1` | `thread.py:1328`；`thread.py:695-706` |

循环细节：

- 每轮结束在 `else` 分支 `time.sleep(0.1)`（`thread.py:1410`），因此正常约 10 刻/秒；暂停时仍然睡 0.1 秒但不推进任何逻辑。
- 暂停由 `IsGamePausing` 控制（`thread.py:1403`）：暂停时直接跳过 `__tick__()`，世界刻、调度器刻、命令方块、终端等全部不推进。
- 任何 tick 内未捕获异常会走 `except`（`thread.py:1404-1409`）：置 `IsGameRunning=False`、`IsGameError=True`，若设置了 `ErrorCallback` 则以 `("游戏运行出现错误\n请查看日志获取详细信息", traceback.format_exc())` 调用，然后 `break` 并执行 `__ending__()`。
- 循环结束后无条件调用 `self.__ending__()`（`thread.py:1412`），因此正常停止与异常停止最终都会走结束流程（但 `IsGameError` 仍保留）。
- 线程是 `threading.Thread(...)` 默认的非守护线程；启动循环线程后如果不把 `IsGameRunning` 置假，进程不会退出。若以 `loop_thread=False` 启动，则没有这条后台线程。
- `MinecraftSimulator.__tick__()` 也可作为无线程模式的同步单拍入口单独调用；它不检查 `IsGamePausing`，异常直接抛给调用方，并且不要与已启动的循环线程并发调用。

### 2.4 启动与停止流程

**`__start_up__(load_player=True, loop_thread=True)`**（`thread.py:1370-1381`）：

1. `IsGameEnding` 为真则抛 `RuntimeError("Simulator实例已停止运行")`。
2. 置 `IsGameStartup=True`，依次执行 `GameSource.deserialization()`（加载包内注册表，`thread.py:572-595`）、`MinecraftWorld.deserialization()`（读 `world.json`/`scoreboard.nbt`）、`DimensionManager.deserialization()`（读各维度 `DataSave.nbt`）；若 `load_player=True` 再调用 `player_deserialization()`。
3. 置 `IsGameStartup=False`、`IsGameRunning=True`；`loop_thread=True`（默认）时调用 `LoopThread.start()`，`False` 时不启动线程，适用于只读档、手工驱动 tick（可调用 `__tick__()`）的场景。
4. 不检查线程是否已启动：重复以 `loop_thread=True` 调用时由 `Thread.start()` 抛 `RuntimeError`；`loop_thread=False` 可重复执行读档但不启动线程。

**`__ending__()`**（`thread.py:1383-1398`）：

若 `IsGameEnding` 已为真则抛 `RuntimeError("Simulator实例已结束")`；否则置 `IsGameRunning=False`。若 `LoopThread.ident is None`（线程从未启动，例如只调用了 `__start_up__(loop_thread=False)`）或 `IsChallenge`，仅置 `IsGameEnding=True` 后返回，不写盘。否则依次 `os.makedirs(WorldPath, exist_ok=True)`、写 `levelname.txt`、`MinecraftWorld.serialization()`、`DimensionManager.serialization()`、`player_serialization()`，最后置 `IsGameEnding=True`。

`MinecraftSimulator` 没有独立的公开 `serialization()` / `deserialization()` 方法；读档和写盘分别内联在 `__start_up__()` / `__ending__()` 中（`World`、`Dimension`、`Entity` 等对象有自己的同名方法）。无后台线程时 `__ending__()` 不写盘，因此需要落盘时应使用 `loop_thread=True` 启动循环线程，并让循环线程退出时执行 `__ending__()`。

`__setattr__`（`thread.py:1313-1315`）在 `IsGameEnding` 为真后禁止任何属性赋值并抛 `RuntimeError`，所以对象结束时是“只读”的。注意 `__ending__` 本身不 `join` 循环线程，也不主动停止它；长期运行时应通过置 `IsGameRunning=False` 让循环线程自己调用 `__ending__`（GUI 正是这样做的，`display_ui.py:2318`）。直接调 `__ending__` 存在并发写盘与重复结束的风险，见第 5 节。

### 2.5 两种运行模式

| 方面 | 磁盘模式（`challenge=False`） | `challenge=True`（内存题库模式） |
| --- | --- | --- |
| 包加载 | `StartupGameSource.__init__` 扫描 `resource_packs` / `behavior_packs` | 跳过 `__pack_loader__`，只保留 `hardcore.zip` 内置数据 |
| `World` / 计分板 | 读/写 `world.json`、`scoreboard.nbt` | `serialization` / `deserialization` 直接返回 `None` |
| 维度数据库 | `WorldPath/dimension/<id>` | `DB_Path = ":memory:"`（`dimension.py:615`） |
| 玩家 | 读/写 `playerdata.nbt`；不足 5 人补默认玩家 | `player_deserialization` 直接补默认玩家，不读盘；`player_serialization` 不写盘 |
| 结构 | 启动时登记 `structures/*.mcstructure`（惰性读取）；`set_structure` 默认写盘 | 不扫描磁盘；`set_structure` 永不写盘 |
| 玩家/结构/世界落盘 | `__ending__` 直接写 `levelname.txt`、世界、维度、玩家 | `__ending__` 在写盘前返回；仅置结束标志，不写盘 |
| 典型使用 | GUI 主程序；需要真实存档 | 题库判题、单元测试；通常不启动 tick 线程 |

`__start_up__` 在 challenge 模式下默认仍会启动循环线程（除非传 `loop_thread=False`）；题库实际使用方式是不调用 `__start_up__`，只手工执行定义/WB 反序列化后逐条执行命令（4.3）。只加载、不启动线程可用 `__start_up__(load_player=..., loop_thread=False)`，随后可手工调用 `__tick__()`；但这种方式下 `__ending__` 不写盘（见 2.4）。

### 2.6 定义数据装载（包与 MCFUNCTIONS）

**内置数据。** `thread.py:7` 在模块导入时打开 `main_source/bedrock_edition/hardcore.zip`；`StartupGameSource.__init__`（`thread.py:33-52`）读取：

- 资源包注册表：`FOG`、`SOUND`、`PARTICLE`、`ANIMATION`、`ANIMATION_CONTROLLER`。
- 行为包注册表：`ITEM`、`BLOCK`、`ENTITY`、`RECIPE`、`LOOT_TABLE`、`FEATURE`、`FEATURE_RULE`，相机预设来自 `additional_data.json` 的 `camera_perset`。
- 其余初始化为空：`DIALOGUES`、`AIM_ASSIST`、`TEMPLATE_POOL`、`TEMPLATE_STRUCTURE`、`MCFUNCTIONS`。

**资源包/行为包目录。** 非 challenge 时 `__pack_loader__`（`thread.py:118-124`）把 `WorldPath/resource_packs`、`WorldPath/behavior_packs` 的一级子目录当作包，并逐个调用 `__manifest_verify__`（`thread.py:56-116`）：

- 必须有 `manifest.json`，根字段 `format_version`（1 或 2）、`header`、`modules`；`header` 必须含 `description`、`name`、`uuid`、`version`；`uuid` 需符合 36 字符 UUID 正则；`version`、`min_engine_version` 必须是三个整数的数组。
- 清单校验通过后，`header.min_engine_version` 存在则取它作为该包的版本元组，否则取 `main_thread.GameVersion`（`thread.py:113-114`）。只有校验通过的包才进入后续 `update_*` 扫描；失败包被排除并记入 `*_load_errors`。
- 校验/读取错误按包路径字符串分组记录在四个字典中：`RP_load_errors`、`RP_read_errors`、`BP_load_errors`、`BP_read_errors`（`thread.py:28-31`）。`update_BP_mcfunction` 另建并返回一份错误字典，见下文。

**补充扫描。** `StartupGameSource.deserialization()` 用 `inspect.getmembers` 找出所有 `callable` 且名称以 `update` 开头的成员并逐一调用，唯一排除的是 `update_BP_mcfunction`（`thread.py:572-578`）。各方法把找到的标识符/定义合并进注册表：

| 方法（`thread.py`） | 扫描对象 | 写入 |
| --- | --- | --- |
| `update_RP_animations` / `update_RP_controllers` / `update_RP_fogs` / `update_RP_particles` / `update_RP_sounds` | `animations`、`animation_controllers`、`fogs`、`particles` 下 `*.json`，以及 `sounds/sound_definitions.json` | `ANIMATION` / `ANIMATION_CONTROLLER` / `FOG` / `PARTICLE` / `SOUND` |
| `update_BP_blocks` / `update_BP_items` | `blocks/*.json` / `items/*.json` | `BLOCK[id]`（`None` 或 `{"block_state", "block_loot"}`）/ `ITEM[id]`（`damage`、`max_count`、`wear_slot`、`can_enchant`） |
| `update_BP_entities` / `update_BP_recipes` | `entities/*.json` / `recipes/*.json` | `ENTITY[id]`（跨包合并 `events`/`components`/`component_groups`）/ `RECIPE[id]` |
| `update_BP_cameras` / `update_BP_dialogue` | `cameras/*.json` / `dialogue/*.json` | `CAMERA_PERSET` / `DIALOGUES`（直接写入该实例属性，不是全局常量） |
| `update_BP_loots` | `loot_tables/**/*.json`（递归） | `LOOT_TABLE[相对路径]` |
| `update_BP_features` / `update_BP_feature_rules` | `features/*.json` / `feature_rules/*.json` | `FEATURE` / `FEATURE_RULE` |
| `update_BP_template_pools` / `update_BP_template_structures` | `worldgen/template_pools/*.json` / `worldgen/structures/*.json` | `TEMPLATE_POOL` / `TEMPLATE_STRUCTURE` |
| `update_BP_mcfunction` | `functions/**/*.mcfunction`（递归） | `MCFUNCTIONS[name] = (绝对路径, 包版本, 原始行列表)` |

读取失败（JSON 语法、缺少关键字段、类型不符等）会追加到对应 `*_read_errors`；成功读取的条目直接覆盖/合并进注册表。`StartupGameSource.deserialization()` 结束时若四个错误字典中任意一个有非空列表，就用 `DebugUtility.HtmlClass.WorldLoadHTML` 生成错误页，替换占位符后交给 `WebsiteRegister`；若已设置 `WebsiteRegister`，2 秒后通过 `HtmlClass.setTimeOut` 打开浏览器（`thread.py:580-594`）。返回值是 `self`。

**MCFUNCTIONS 的生命周期。** 启动时 `update_BP_mcfunction` 被明确排除，因此 `MCFUNCTIONS` 在 `__start_up__()` 之后仍是空的；只有执行调试终端的 `#reload` 时，`reload_doing` 才会：

```text
GameSource.MCFUNCTIONS.clear()
GameSource.update_BP_mcfunction()           # 重新读盘，内容是原始文本行
DebugUtility.terminal.Function_Checker(game) # 逐行 compile，替换成已编译回调列表
CBDeployCompiler(game).compile()            # 编译 command_blocks/*.txt
```

（`main_source/bedrock_edition/DebugUtility/terminal.py:106-132`）。`Function_Checker` 对每个 `.mcfunction` 的每一行（跳过空行与 `#` 注释）调用 `CommandManager.compile(cmd, 包版本)`，成功则把条目替换为 `(绝对路径, 版本, 已编译回调列表)`；失败则把错误收集到 `mcfunction_error`，并最终清空 `MCFUNCTIONS`。`sub_compiler_0.function` 的注释说明了这两种条目形态并做了兼容（`main_source/bedrock_edition/CommandClass/sub_compiler_0.py:68-79`）。`#reload` 失败时还会生成命令方块/函数错误网页；细节见 [debug_utility.md](debug_utility.md)。

由于 `MCFUNCTIONS` 为空，**未执行过 `#reload` 的新模拟器上 `/function`、`/schedule` 会因“不存在的函数”而无法编译**；这是代码的实际顺序，不是文档推断。另外 `update_BP_mcfunction()` 返回的文件读取错误字典在 `reload_doing` 中被忽略（`terminal.py:109`），见第 5 节。

### 2.7 GameVersion

`MinecraftSimulator.GameVersion` 是类属性，当前值为 `(26, 50, 0)`（`thread.py:1273`）。它被用作：

- `GameSource` 为没有 `min_engine_version` 的包登记的函数版本（`thread.py:113`）；
- `TerminalManager` 执行普通终端命令时的版本（`thread.py:1043`）以及终端命令解析器的版本（`terminal.py:67`）；
- `FunctionScheduledManager.__run`、`CommandBlockRunner.__execute` 调用 `run_command` 时的版本（`thread.py:1211-1212`、`cb_run.py:253`）；
- `CommandManager.compile/run_command` 的默认版本（`thread.py:1229,1250`）。

`MCCommandParser` 用它和命令树节点上的 `set_version(min/max)` 区间比较（`package/MCCommandParser/parser_system.py:144-152`），所以它决定哪些命令/参数语法可用。运行时可以给实例赋新值；由于编译缓存键包含版本，切换版本会使用新的缓存项（旧项仍在）。GUI 的“游戏版本”输入框为只读（`main_source/main_window/display_ui.py:2442-2450`）。

## 3. 核心对象与属性

### 3.1 MinecraftSimulator

**主要属性**

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `WorldPath` | `Path` | 构造参数 | 存档根目录；challenge 下通常为 `Path(":memory:")` |
| `LevelName` | `str` | `"New_World"` | 构造时若存在 `levelname.txt` 则读取；结束时可写回 |
| `IsChallenge` | `bool` | 构造参数 | 内存题库模式 |
| `IsGameStartup` | `bool` | `False` | 启动/读档期间为真；`__start_up__` 完成后复位为假 |
| `IsGameRunning` | `bool` | `False` | 循环条件；置假后循环线程退出并自调 `__ending__` |
| `IsGamePausing` | `bool` | `False` | 暂停 tick（仍按 0.1 秒循环） |
| `IsGameError` | `bool` | `False` | tick 异常终止标志 |
| `IsGameEnding` | `bool` | `False` | 已结束；置真后 `__setattr__` 禁止一切赋值 |
| `ErrorCallback` | `Callable[[str, str], None]` | `None` | 内部异常回调（消息、traceback 文本） |
| `WebsiteRegister` | `Callable[[Union[bytes, str]], str]` | `None` | 临时网页注册函数，返回访问链接；用于加载错误页与调试网页 |
| `OnlinePlayer` | `List[Player]` | `[]` | 在线玩家；由 `player_deserialization` 或外部填充 |
| `LoopThread` | `threading.Thread` | 已创建未启动 | 目标为 `__game_looping__` |

其余子管理器属性（名称 → 类型/职责）：`SimulatorModule`（SimulatorModule，绑定当前模拟器的运行时类）、`TickScheduler`（TickEventScheduler）、`StructureManage`（StructureManager，注意属性名没有末尾 `r`）、`GameSource`（StartupGameSource）、`LootManager`（LootTableManager）、`MinecraftWorld`（World）、`DimensionManager`（DimensionManager）、`CommandManager`（CommandManager）、`DebugTerminal`（TerminalManager，含 `DebugManager`）、`FunctionScheduled`（FunctionScheduledManager）、`CommandBlockRunner`（CommandBlockRunner）。

**主要方法**

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__setattr__` | `(name, value)` | `None` | `IsGameEnding` 为真后任何赋值抛 `RuntimeError` |
| `player_serialization` | `()` | `None` | challenge 或玩家列表为空时不写；否则 gzip 小端 NBT，键为 `str(UniqueID)` |
| `player_deserialization` | `(default_count=5)` | `None` | challenge 只补玩家；非 challenge 先清空列表再读 `playerdata.nbt`，不足 `default_count` 时补默认玩家 |
| `__tick__` | `()` | `None` | 同步执行一拍的完整顺序（见 2.3）；不启动线程、不检查 `IsGamePausing`、不捕获异常 |
| `__start_up__` | `(load_player=True, loop_thread=True)` | `None` | 见 2.4；`loop_thread=False` 只加载不启动线程；已结束再调抛 `RuntimeError` |
| `__ending__` | `()` | `None` | 见 2.4；无线程启动或 challenge 时只置结束标志，不写盘 |
| `__game_looping__` | `()` | `None` | 后台线程主循环，见 2.3 |

### 3.2 SimulatorModule

`__init__(context)`（`thread.py:1064-1074`）为每个模拟器生成绑定上下文的子类：

- `Entity`、`Player`（来自 `entity.py`）、`ItemStack`（`item.py`）、`BlockPermutation`（`block.py`）。
- 绑定逻辑在 `main_source/bedrock_edition/GameClass/sundries_type.py:5-24`：生成 `Wrapped(cls)` 子类并设类属性 `context=_context`，同时保留 `__name__` / `__doc__`。
- 这些子类通过类属性 `context` 访问同一模拟器的 `GameSource`、`MinecraftWorld` 等对象，因此**不要直接实例化原始 `Entity`/`Player`/`ItemStack` 类**，应使用 `sim.SimulatorModule.Entity` 或维度/命令提供的工厂。细节见 [entity_item.md](entity_item.md) 与 [world_storage.md](world_storage.md)。

### 3.3 DimensionManager

- 构造时为 `Constants.DIMENSION_INFO` 的每个键（`overworld`、`nether`、`the_end`，`main_source/bedrock_edition/constants.py:5-9`）创建 `Dimension`，存于私有字典。
- `__iter__()` 遍历 `(维度名, Dimension)` 对。
- `__tick__()` 依次对每个维度调用 `Dimension.__tick__()`。
- `get_dimension(id)`：先执行一次 `id.replace("minecraft:", "", 1)`；不合法抛 `ValueError`，否则返回 `Dimension`（合法键一定存在）。
- `serialization()` / `deserialization()` 逐维度转发。

### 3.4 StartupGameSource

**主要属性**

| 属性 | 说明 |
| --- | --- |
| `main_thread` | 所属 `MinecraftSimulator` |
| `world_path`、`current_root_path` | 存档目录；构造时固定为 `Path.cwd()` |
| `RP_folders`、`BP_folders` | 构造中先赋为包目录列表，随后被替换成 `{Path: 版本元组}` 字典（仅含 manifest 校验通过的包）；共用的代码只遍历键 |
| `RP_load_errors` / `BP_load_errors` | `{包根相对路径字符串: [错误文本]}`，清单阶段 |
| `RP_read_errors` / `BP_read_errors` | 读取阶段错误；各 `update_*` 方法追加 |
| 注册表 | `FOG`、`SOUND`、`PARTICLE`、`ANIMATION`、`ANIMATION_CONTROLLER`、`ITEM`、`BLOCK`、`ENTITY`、`RECIPE`、`LOOT_TABLE`、`FEATURE`、`FEATURE_RULE`、`CAMERA_PERSET`、`DIALOGUES`、`AIM_ASSIST`、`TEMPLATE_POOL`、`TEMPLATE_STRUCTURE`、`MCFUNCTIONS` |

**主要方法**

| 方法 | 返回值 | 说明 |
| --- | --- | --- |
| `__manifest_verify__(paths)` | `(成功包字典, 错误字典)` | 校验包清单并确定版本；内部实现 |
| `__pack_loader__()` | `None` | 扫描两个包目录 |
| `update_*()` | 多数为 `None` | 见 2.6 的表；各方法独立捕获错误并记录 |
| `update_BP_mcfunction()` | `BP_read_errors` 字典 | 读取原始函数文本；启动时不调用 |
| `deserialization()` | `self` | 执行全部 `update*`（除 mcfunction），按需生成错误页 |

`BLOCK` 条目的形状：若方块 JSON 缺少 `states` 或缺少 `minecraft:loot` 组件，则登记 `None`；否则登记 `{"block_state": states, "block_loot": 战利品定义}`（`thread.py:254-256`）。`ITEM` 条目初始为 `{}`，再补充 1~32767 的 `damage`、1~64 的 `max_count`、`wear_slot`（只识别 `slot.armor.chest` / `feet` / `legs`）与 `can_enchant` 列表（`thread.py:305-332`）。

### 3.5 TickEventScheduler

`__init__` 中维护私有 `__global_tick`（默认 0）、`__events_start`、`__events_end`，每个桶为 `{目标刻: [(间隔, 回调), ...]}`。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `register_delay` | `(tick, callback, end_of_tick=False)` | `None` | 注册 `tick` 刻后只执行一次的回调；`tick<=0` 抛 `ValueError` |
| `register_interval` | `(tick, callback, end_of_tick=False)` | `None` | 注册每 `tick` 刻执行的回调；`tick<=0` 抛 `ValueError` |
| `unregister_delay` | `(callback, all=False)` | `None` | 按函数对象身份删除延时回调；`all=False` 只删首个 |
| `unregister_interval` | `(callback, all=False)` | `None` | 按函数 `__code__` 删除循环回调；`all=False` 只删首个 |
| `__tick_start__` | `()` | `None` | 执行当前刻 start 桶；回调返回 `"break"` 则不再续约 |
| `__tick_end__` | `()` | `None` | 执行 end 桶；最后 `__global_tick += 1` |

要点：

- 回调无参数，返回 `"break"` 表示终止该循环（延时回调本来就是一次性的）。其他返回值不影响续约。
- 由 `MinecraftSimulator.__game_looping__` 在 start/end 两个阶段分别驱动；回调在**循环线程**中执行。
- 下一轮执行时间按注册时的当前 `global_tick + tick` 计算，因此在同一拍内注册的事件最早下一拍生效；`__tick_end__` 是最后一步，之后全局刻才加一。
- 回调抛出的异常不会被调度器捕获，会直接让模拟器 tick 异常终止（见 2.3）。在回调中修改同一桶（注销）属于对正在遍历的列表的修改，行为需谨慎。
- `unregister_interval` 用 `__code__` 判断相同嵌套函数/工厂函数生成的不同闭包也会被一起匹配；`unregister_delay` 则要求函数对象同一。终端 `#command` 每次新建闭包，导致延时注销实际无效，详见第 5 节。

### 3.6 StructureManager

**属性**：私有 `__challenge`、`__root_dir = WorldPath/"structures"`、`__cache`（名称 → `Path` 或 `CommonStructure`）。非 challenge 构造时把 `structures/*.mcstructure` 的 stem 与绝对路径填入缓存（惰性读取）；challenge 下不扫描。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__contains__` | `(item: str)` | `bool` | 名称是否在缓存中 |
| `__delitem__` | `(key: str)` | `None` | 弹出缓存；若缓存值是磁盘 `Path` 则删除文件；若是内存结构则同时删除同名的潜在磁盘文件 |
| `get_structure` | `(name: str)` | `CommonStructure \| None` | 不存在返回 `None`；缓存值为 `Path` 时用 `CommonStructure.from_buffer` 读盘并替换缓存 |
| `set_structure` | `(name, structure, mode="disk")` | `None` | 写入缓存；`mode=="memory"` 或 challenge 不落盘，否则写 `<name>.mcstructure`（`save_as(..., Codecs.MCSTRUCTURE)`） |
| `create_structure` | `(dimension, start_pos, end_pos, include_blocks=True, include_entities=True, unload_ok=False)` | `CommonStructure` | 从维度复制区域为结构，详见下 |
| `place_structure` | `(name, dimension, to_pos, rotation="0_degrees", mirror="none", include_entities=True, include_blocks=True, integrity=100.0, seed=None)` | `List[Entity]` | 放置结构，返回本次生成并登记的实体列表 |

**`create_structure` 行为**（`thread.py:751-851`）：

- `dimension` 必须是 `Dimension` 实例，否则 `ValueError`；起终点内部用 `math.floor` 并排序；Y 坐标夹到 `[HeightMin, HeightMax)`。
- 结构 `origin` 记录为排序后的 `x1, y1, z1`（用于实体相对坐标）。
- 方块调色板直接按 `dimension.Permutations` 顺序构造，`BlockIndex` 的下标就是该调色板的索引；`block_index` 按 `((x*size_y)+y)*size_z+z` 布局。
- 当 `unload_ok=False` 时，先检查覆盖范围内每个区块都已加载（`is_chunk_active`），否则抛 `UnloadedChunksError`；随后按区块、按 X 列、按 Y 逐段切片复制方块索引。
- 只为 NBT UID 为 1（容器类）或 2（命令方块）的方块读取 `block_obj.serialization()` 写入 `block_nbt`；其他方块实体（UID 3~8）不复制。
- `include_entities=True` 时遍历 `dimension.EntityCache`：跳过 `Player`、无效实体、有载具的乘客（乘客随载具）；按 `floor(Pos)` 落在范围内的逐个序列化进 `entity_nbt`。
- `include_blocks=False` 时调用 `block_index.clear()`。

**`place_structure` 行为**（`thread.py:853-970`）：

- 校验 `dimension` 类型、`to_pos` 至少三维、结构存在；不存在的结构抛 `ValueError`。
- 预检目标包围盒覆盖的区块是否都已加载，避免放到一半失败；若 `include_blocks` 且纵向完全越界则不预检。
- 方块遍历：跳过 `minecraft:structure_void`；先按 `mirror` 再按 `rotation` 变换 X/Z（与命令参数顺序一致）；对 `integrity<100` 用本地 `random.Random(seed)` 或随机序列抽样跳过；通过 `BlockPermutation` 调用 `dimension.set_block_permutation` 放置；若有 `block_nbt`，则对目标方块 `deserialization` 并把 `x/y/z` 改回目标坐标。
- 实体：用存档 `Pos - origin` 求相对坐标，再以 `size-1-offset` 公式变换 X/Z（与方块索引的 `size-1-index` 公式相近但不完全等价，见第 5 节）；Y 越界跳过；用 `SimulatorModule.Entity.deserialization(entity_tag, dimension, enable_old_uniqueID=False)` 创建，写回 `Pos`，把 `Rotation[0]` 按镜像/旋转修正后放入目标区块与 `EntityCache`，最后返回列表。
- 不处理 `waterlogged` 与 `CommonStructure.contain_index`；不提供动画模式（`/structure load` 的动画参数在命令层被忽略）。`/structure` 命令如何调用这些 API 见 `main_source/bedrock_edition/CommandClass/sub_compiler_3.py:57-181`。

### 3.7 TerminalManager

**属性**：`MainThread`、`TerminalSending: bool`、`TerminalCommand: str`、`TerminalRunCallback`、`DefaultContext`（`CommandContext("Server", overworld, [0,0,0], [0,0])`）、`DebugManager`（`DebugManager(self)`）。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__tick__` | `()` | `None` | 若 `TerminalSending`：执行 `__execute()`，把结果列表交给回调（若有），然后清空命令与标志 |
| `__execute` | `()` | `List[Tuple[int, ...]]` | 逐行执行脚本；行号为 0 起 |
| `run_command` | `(command: str)` | `None \| ParserResult \| ...` | 调用 `DebugUtility.Terminal_Compiler`；`None` 原样返回，`ParserResult` 原样返回，其余（应是可调用对象）以 `(DefaultContext, MainThread)` 调用 |
| `set_run_callback` | `(callback)` | `None` | 设置每批执行结果回调 |
| `set_command` | `(s: str)` | `None` | 设置待执行文本并把 `TerminalSending` 置真 |

**脚本语义**（`thread.py:995-1046`）：

- 按 `\n` 拆行，行号从 0 开始。
- 预扫描所有 `#reload`：只执行**第一个** `#reload`，其余同内容的行标记为已处理而跳过。
- 主循环：空行或仅空白行直接跳过（不消耗 `pass` 计数）；`#` 行作为终端命令交给 `run_command`；`pass N` 跳过后续 N 个非空、非注释行；`end` 立即终止；其余行作为普通 MC 命令用 `CommandManager.run_command(DefaultContext, raw_line, GameVersion)` 执行。
- 返回 `[(行号, 结果对象), ...]`。未识别/解析失败的 `#` 行可能得到 `None` 或 `ParserResult`；`#command` 的编译错误会触发 `TerminalManager.run_command` 的类型缺陷，已在 [debug_utility.md](debug_utility.md) 第 5 节报告。

**终端命令**由 `DebugUtility.terminal.Terminal_Compiler` 解析（`main_source/bedrock_edition/DebugUtility/terminal.py:15-59`）：

| 终端命令 | 作用 |
| --- | --- |
| `#reload` | 重载 `.mcfunction`、编译函数并部署 `command_blocks/*.txt`；失败时清空函数表并打开错误页 |
| `#testing reset all_load_chunk\|all_scoreboard\|all_ticking_area` | 卸载全部区块 / 清空计分板 / 清空常加载区域 |
| `#testing set_area <dimension> <x1> <y1> <z1> <x2> <y2> <z2>` | 配置测试区域快照范围 |
| `#testing set_test <TestTime> <true\|false>` | 设置测试时间并绑定每刻记录/倒计时回调；`TestTime>0` 期间命令方块才会运行 |
| `#command tick_start_loop\|tick_end_loop\|tick_start_delay\|tick_end_delay <time> <命令>` | 编译一条命令并注册到 `TickScheduler` 的 start/end 循环或延时队列，同时把结果追加到当前刻测试记录 |

`#testing set_test` 的机制：`set_testTime` 设置 `TestTime`；`set_testCallback` 清空 `Entities`/`DebugRecords`（保留 `AreaSetting`）并注册每刻 start/end 回调（start 拍创建本刻 `TestDataSave` 与区域快照，end 拍递减 `TestTime`，归零后按需打开网页）。`TestTime` 默认为 0，而它同时是 `CommandBlockRunner` 的执行开关；`DebugManager` 的字段、序列化与回调问题见 [debug_utility.md](debug_utility.md)。

### 3.8 FunctionScheduledManager

**属性**：`MainThread`、私有 `__delay`（`[[函数名, 剩余刻], ...]`）、私有 `__area`（区域计划字典列表）；类常量 `UNIT_TICKS = {"t": 1, "s": 20, "d": 24000}`。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `add_delay` | `(function, time, unit="t", replace=True)` | `int`（刻数）或立即执行的命令结果 | `replace=True` 先移除同名延时计划；`time==0` 时立即以默认上下文执行；否则入队并返回换算后的刻数 |
| `add_area` | `(function, context, start_pos, end_pos)` | 立即执行结果或 `True` | context 必须是 `CommandContext`；按区块坐标取矩形；若区域全部已加载则立即执行 |
| `add_circle` | `(function, context, center_pos, radius)` | 立即执行结果或 `True` | 半径单位为区块，按切比雪夫距离展开为正方形（中心区块坐标 ±r） |
| `add_tickingarea` | `(function, context, name)` | 立即执行结果或 `True` | 该常加载区域已存在则立即执行，否则等待它出现 |
| `clear` | `(function)` | `int` | 移除延时 + 区域计划数 |
| `clear_delay` / `clear_area` | `(function)` | `int` | 仅按函数名移除 |
| `clear_tickingarea` | `(name, function=None)` | `int` | 按区域名移除；`function=None` 时移除该区域全部计划 |
| `__tick__` | `()` | `None` | 先推进延时（到点执行后移除），再检查区域计划，条件命中后移除并执行 |

`__run(function, context=None, immediately=False)`（`thread.py:1201-1215`）：

- 若 `function` 不在 `GameSource.MCFUNCTIONS`：返回 `None`。
- 上下文缺省时构造 `CommandContext("Server", overworld, SpawnLocation, [0,0])`。
- `immediately=True` 时直接返回 `CommandManager.run_command(context, f"function {function}", GameVersion)` 的结果。
- 条件达成触发时，执行结果假定为 `CommandResult`，给 `output` 加前缀 `"[/schedule达成条件]"`，并写入当前刻测试记录（若存在）。

`/schedule` 编译时还会检查函数存在于 `MCFUNCTIONS`（`main_source/bedrock_edition/CommandClass/sub_compiler_2.py:1106-1165`），所以同样依赖先执行 `#reload`。`/schedule` 的命令语法与计划语义在 sub_compiler 中实现，本文只覆盖管理器。

### 3.9 CommandManager

**属性**（`thread.py:1217-1224`）：

| 属性 | 实际内容 | 类型注解 |
| --- | --- | --- |
| `Simulator` | 所属模拟器 | — |
| `SyntaxErrorData` | `(command, version)` → `ParserResult`（语法错误） | `Dict[str, ParserResult]` |
| `CompileErrorData` | `(command, version)` → `CompileError`（编译错误） | `Dict[str, CompileError]` |
| `CompileData` | `(command, version)` → 可调用回调（`functools.partial`） | `Dict[str, RunTimeCallback]` |

注意三个字典的实际键是**二元组** `(command, version)`，与注解的 `str` 不符（见第 5 节）。`RunTimeCallback` 只在 `thread.py:15-17` 以 `Protocol` 定义，签名标注为 `(__call__(self, _game, *args))`，而实际回调调用形式是 `callback(context, simulator)`（`thread.py:1256`）。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `compile` | `(command: str, version: Tuple[int,int,int]=None)` | 可调用回调 \| `ParserResult` \| `CompileError` | 默认 `GameVersion`；缓存键 `(command, version)`；语法失败返回 `ParserResult` 并缓存，编译失败返回/缓存 `CompileError` |
| `run_command` | `(context, command: str, version: ...=None)` | `None` \| `ParserResult` \| `CompileError` \| `CommandResult` | 空/纯空白命令返回 `None`；缓存命中直接执行；未命中先 `compile`；回调执行异常包装为 `RuntimeError("Command run faild", callback, command) from e` |
| `search_entity` | `(selector_string: str)` | `List[Entity]` | 在 overworld 原点构造默认 Server 上下文执行 `testfor <selector>`；成功返回 `result.affected_entities[0][1]` 的列表；`CompileError` 直接重新抛出；其他失败抛 `RuntimeError("selector字符串含有语法错误")` |

`compile` 的流程：`MCCommandParser.Start_Tokenizer_V2(command, version)` → 若 `not parser_result.success` 存 `SyntaxErrorData` 并返回该 `ParserResult`；否则 `CommandClass.Start_Compile(self.Simulator, parser_result)` → 若返回 `CompileError` 存 `CompileErrorData`，否则存 `CompileData`。返回类型集合见 4.4。

### 3.10 CommandBlockRunner

**属性**：`MainThread`、`Schedules: Dict[坐标, 剩余刻]`、`LastActivated: Dict[坐标, bool]`、`LastActivatedSource: Dict[坐标, 命令组件对象]`、`ExecutedCount: int`、每刻临时状态 `CurrentTick`、`ToRun`、`Pending`、`ActivatedUpdate`。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__tick__` | `()` | `None` | 每刻入口（见下方执行模型） |
| `__load__` | `(dimension, block, pos)` | `True` / `False` / `int` 延时刻数 | 判断方块本刻能否执行，并把延时写入 `Schedules` |
| `__can_activate__` | `(dimension, pos, auto)` | `bool` | `auto`（常开）直接返回真；否则要求六个相邻方向存在红石块 |
| `__get_cb__` | `(dimension, pos)` | `(Block, BlockCommandComponent) \| None` | 坐标必须是命令方块且区块在内存中 |
| `__run__` | `(dimension, start_pos, max_chain)` | `None` | 执行一个方块并沿朝向串联链式方块；用 `LastExecution` 防同刻回环 |
| `__check_condition__` | `(dimension, pos, facing)` | `bool` | 有条件方块读取“朝向反方向的方块”当前 `SuccessCount > 0` |
| `__execute__` | `(dimension, pos, block, comp)` | `None` | 调用 `CommandManager.run_command`，写回 `SuccessCount` / `LastExecution`，更新 `ExecutedCount`，登记测试反馈 |
| `__describe_block__` | `(block, pos)` | `str` | 生成输出前缀 `[类型命令方块 (x,y,z) 条件=... 朝向=...]` |

**执行模型**（`cb_run.py:83-136`）：

1. 入口检查：`DebugManager.TestTime <= 0` 直接返回；`MinecraftWorld.GameRule.commandblocksenabled` 为假返回；取 overworld，找不到则返回。
2. 重置每刻状态：`CurrentTick = int(World.CurrentTick)`、`ExecutedCount=0`、`ToRun=[]`、`Pending=set()`、`ActivatedUpdate={}`；读取 `maxcommandchainlength`。
3. **延时队列**：遍历 `Schedules`。方块不存在、或失去激活条件则删除计划；剩余刻减一，到点后从队列移除并加入 `ToRun`（若本刻尚未排队）。
4. **扫描候选方块**：遍历 `Constants.COMMAND_BLOCK_LOAD_CHUNK` 的 36 个区块（`constants.py:26`，主世界 `__load_chunk__` 会把它们当空区块加载，见 `dimension.py:649-652`），读取 `Chunk.BlockEntities` 中的命令方块；链式方块跳过（只能由前一个方块触发）；其余通过 `__load__` 判断本刻是否执行，返回整数则写入 `Schedules`。
5. **执行与链式传播**：按 `ToRun` 顺序调用 `__run__`；若当前方块朝向的下一个方块是链式命令方块，则按规则继续，有条件方块还要看前一个方块的 `SuccessCount`。若链式方块需要延时则把延时写入 `Schedules` 并终止该链；若前序条件失败，则后续有条件方块也不执行。
6. **更新激活状态**：`LastActivated.update(ActivatedUpdate)`，供脉冲方块下一刻判断上升沿。

补充规则：

- 脉冲（`command_block`）按上升沿触发：命令组件对象变化视为新方块（`LastActivatedSource` 身份比较），之后仅在激活状态由“否”变“是”时执行；重复方块若已在延时队列则不在扫描阶段重复入队。
- 执行上下文固定为 `CommandContext("CommandBlock", dimension, [x+0.5, y+0.5, z+0.5], [0.0, 0.0])`（`cb_run.py:248-250`）；docstring 说传“朝向 yaw”但代码恒传 `0.0`，且 `FACING_YAW` 定义了却未使用（`cb_run.py:38-39`），见第 5 节。
- 条件不满足时把 `SuccessCount` 清零；空命令不执行；`maxcommandchainlength` 限制实际执行的命令数（`ExecutedCount`）而非遍历方块数。
- 结果处理：`CommandResult` 直接用；`CompileError` 转成失败 `CommandResult`；其他（如 `ParserResult`）按 `result.error` 转成失败结果并加前缀（`cb_run.py:252-257`）。模块 docstring 写由 `Dimension.__tick__` 驱动，实际是 `MinecraftSimulator.__tick__()` 第 5 步（`thread.py:1322`）。

### 3.11 LootTableManager

**属性**：`MainThread`、`ItemStack`（绑定的物品类）、`LootBlock = Constants.BLOCK_LOOT`、`LootTable = GameSource.LOOT_TABLE`、`BlockDef = GameSource.BLOCK`（当前未使用）。

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__table_normalize__` | `(table_name)` | `str` | 去掉一次 `loot_tables/` 前缀和 `.json` 后缀 |
| `loot_from_block` | `(block: Block, tool: ItemStack=None)` | `List[ItemStack]` | 用 `Constants.BLOCK_LOOT` 的 `global.tools` 与 `global.condition` 判断 |
| `loot_from_entity` | `(entity: Entity, tool: ItemStack=None)` | `List[ItemStack]` | 取 `EntityLootComponent.Table`，归一化后调用 `loot_from_table` |
| `loot_from_table` | `(table_path, tool=None, source: Entity=None)` | `List[ItemStack]` | 按表内 `pools` 抽取，支持 `rolls` 与 `tiers` |

行为说明：

- **方块**：`block.Permutation.name` 不在 `BLOCK_LOOT` 中时返回 `[自身物品]`；条目为空集合返回 `[]`；遍历 `rules`，第一个满足条件的规则决定结果（`"self"` 返回自身 1 个，否则按 `{item_id: count}` 构造多个物品），无规则命中时用 `default_loot`，仍无则 `[]`。条件检查支持 `enchantment`（要求工具带该附魔）与 `required_tool`（按工具列表中的顺序位置比较等级门槛）。
- **实体**：没有 `EntityLootComponent` 返回 `[]`，否则读取 `Table`（如 `loot_tables/entities/...json`）并调用战利品表抽取。
- **战利品表**：`LootTable.get(归一化名称, {})`，缺失或没有 `pools` 返回 `[]`；每个 pool 先检查 `conditions`；有 `rolls` 时按整数或 `{min,max}` 随机次数，从 `entries` 按权重选条目；只有 `tiers` 时用 `initial_range` 掷初始档位，再由 `bonus_rolls`/`bonus_chance` 抽提升，档位夹到条目数后取对应条目；条目的 `functions` 只实现 `set_count`、`set_data`、`set_damage` 三个。
- **条件**（`loot.py:114-131`）：实现 `has_mark_variant`、`has_variant`、`random_chance`、`random_chance_with_looting`、`random_regional_difficulty_chance`；`killed_by_player_or_pets` 与 `killed_by_player` 固定返回假。`_select_entry` 的注释写“权重 + floor(quality * luck)”，但实际只用 `entry["weight"]`（无 luck/quality 参数）；详见第 5 节。

### 3.12 World

`World.__init__`（`world.py:312-334`）是“世界级”数据容器，下面的 `MinecraftWorld` 名字才是实例属性名。

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `EntityCreateCount` | `int` | `1` | 实体 UniqueID 生成计数；新实体创建时自增 |
| `OpenCount` | `int` | `0` | 读档时读入值 +1；用于 UniqueID 高位（`entity.py:1067`） |
| `CurrentTick` | `np.int32` | `0` | 每 tick 加一 |
| `Seed` | `int` | 随机 `1..2**55-1` | 世界种子 |
| `Difficulty` | `Literal[0,1,2,3]` | `1` | 难度 |
| `DefaultGamemode` | `Literal[0,1,2,6]` | `1` | 默认游戏模式 |
| `SimulatorDistance` | `Literal[4,6,8,10]` | `4` | 模拟距离（每刻加载范围） |
| `WorldType` | `Literal["infinity","flat"]` | `"infinity"` | 世界类型 |
| `WeatherType` | `Literal["clear","rain","thunder"]` | `"clear"` | 天气 |
| `SpawnLocation` | `List[np.float32]` | `[0.5, -50, 0.5]` | 世界出生点 |
| `MobEvents` | `dict` | 四项布尔事件开关 | 生物事件 |
| `GameRule` | `GameRuleManager` | — | 游戏规则 |
| `Scoreboard` | `ScoreboardManager` | — | 计分板 |
| `Music` | `List[dict]` | `[]` | 音乐队列，元素为 `{"track": ..., "repeat": ...}` |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__deepcopy__` | `(memo)` | `self` | 深拷贝返回自身（共享世界对象） |
| `__tick__` | `()` | `None` | `CurrentTick += 1` |
| `play_music` / `queue_music` / `stop_music` | `(trackName, repeatMode="play_once")` / `()` | `None` | 分别插入队首、追加队尾、弹出队首；`repeatMode` 只接受 `loop`/`play_once` |
| `serialization` | `()` | `None` | challenge 直接返回；否则写 `world.json` 与 `scoreboard.nbt` |
| `deserialization` | `()` | `self` | `world.json` 不存在直接返回；计分板文件单独读 |

持久化细节见 3.15 与 3.14。

### 3.13 GameRuleManager

- 构造时硬编码 33 个布尔规则与 5 个整数规则（`spawnradius`、`randomtickspeed`、`functioncommandlimit`、`maxcommandchainlength`、`playersleepingpercentage`），共 38 条，与 `Constants.GAMERULE` 的键一致（`world.py:18-57`）。
- `__setattr__(name, value)`（`world.py:59-68`）：
  - `name not in Constants.GAMERULE` → 抛 `KeyError`；
  - 值类型与 `Constants.GAMERULE[name]["default"]` 的 `type` 不完全一致 → **静默返回、不赋值**；
  - 整数规则超出 `[min,max]` → 同样静默忽略；
  - 合法才写入。
- `serialization()` 返回所有在 `Constants.GAMERULE` 中且实例上存在的规则字典。
- `deserialization(data)` 是**类方法**，新建实例后对 `data` 中出现的规则逐条 `__setattr__`；缺失的规则保留硬编码初始值。

初始默认值与 `[SV]gamerule.json` 的 `default` 有 4 处不一致（`showcoordinates`、`spawnradius`、`randomtickspeed`、`playersleepingpercentage`），已在 [support.md](support.md) 第 5 节报告，本文不重复。

### 3.14 ScoreboardIdentity / ScoreboardObjective / ScoreboardManager

**ScoreboardIdentity**（`world.py:86-110`）

- 常量 `TypeEntity=1`、`TypePlayer=2`、`TypeFakePlayer=3`。
- `Identifier`（`str` 入参取 `md5(name)` 的 60 位整数，整数入参保留；构造后不可改）、`DisplayName`（默认 `str(id)`，唯一可改的属性）、`IdentityType`（不可改）；`__eq__`/`__hash__` 按 `Identifier`。

**ScoreboardObjective**（`world.py:112-155`）

- `Identifier`、`Criteria`、`DisplayName`、`IsValid`；分数存于私有 `__Scores: Dict[ScoreboardIdentity, np.int32]`。
- `IsValid=True` 时仅 `DisplayName`、`IsValid` 可改；`IsValid=False` 后除 `IsValid`、`__class__`、`__dict__`、`__setattr__` 外的读取都抛 `AttributeError`。
- 方法：`__iter__` 产出 `(身份, 分数)`、`__contains__`、`__delitem__`、`clear_score(participant=None)`、`get_score(participant)`、`set_score(participant, value)`；后两个要求 `participant.__class__ is ScoreboardIdentity`，`set_score` 把 `int`/`float` 转成 `np.int32`。

**ScoreboardManager**（`world.py:157-303`）

| 方法 | 说明 |
| --- | --- |
| `__iter__` / `__contains__` | 迭代目标对象；`in` 接受目标对象或名称 |
| `add_objective` / `get_objective` / `remove_objective` | 添加（已存在返回 `None`）/获取（不存在返回 `None`）/删除（设 `IsValid=False`、清理显示槽位；不存在返回 `False`）；签名为 `(id, criteria="dummy", display_name=None)` |
| `modify_display_slot(slot_name, id=None)` | `slot_name` 属于 `DisplaySlot = ("list","sidebar","belowname")`；`id=None` 清空槽位；返回是否生效 |
| `register_identity(participant)` | Player → `TypePlayer`（名称取 `CustomName`），Entity → `TypeEntity`，`str` → `TypeFakePlayer`；其他类型抛 `TypeError` |
| `get_all_participants()` / `clear_participant(participant="all")` | 前者生成器去重遍历所有目标中的身份；后者 `"all"` 清空全部目标分数，否则按身份删除（不存在时安全忽略） |
| `serialization` / `deserialization` | 生成 `scoreboard.nbt` 的 NBT 根；类方法读取，支持 `FormatVersion` 1，其它版本抛 `ValueError` |

计分板 NBT 结构（`world.py:230-303`）：根为 `TAG_Compound`，含 `FormatVersion:TAG_Byte(1)`、`DisplayObjective:TAG_Compound{list?,sidebar?,belowname?}`（值为目标名 `TAG_String`）、`Participants:TAG_List[TAG_Compound{Identifier:TAG_Long,IdentityType:TAG_Byte,DisplayName:TAG_String}]`、`Objectives:TAG_List[TAG_Compound{Criteria,Identifier,DisplayName,Scores}]`；`Scores` 的每项为 `TAG_Compound{ScoreboardId:TAG_Int(Participants 下标), Score:TAG_Int}`。读取时先构造参与身份列表，再按 `ScoreboardId` 分配分数，显示槽位通过 `modify_display_slot` 恢复。

### 3.15 持久化文件一览

- `levelname.txt`：`__init__` 读、`__ending__()` 写；读取时只去掉 `\n`。`world.json`（字段见 3.12，读档时 `OpenCount` 在旧值上加一）与未压缩小端 NBT 的 `scoreboard.nbt`（结构见 3.14）由 `World` 读写。
- `playerdata.nbt`：`player_serialization`/`player_deserialization` 读写，gzip 小端 NBT，根下键为 `str(UniqueID)`。
- `dimension/<id>/DataSave.nbt` 与区块库由 `Dimension` 管理（见 [world_storage.md](world_storage.md)）；`structures/*.mcstructure` 由 `StructureManager` 惰性加载/按需写入。`terminal.txt` 由 GUI 读写（`display_ui.py:2299,2311`）而非模拟器；`command_blocks/*.txt`、`_cb_editor.json` 由 `DebugUtility.CBDeployCompiler` 处理（见 [debug_utility.md](debug_utility.md)）。

## 4. API 调用方法

### 4.1 导入路径

```python
from main_source.bedrock_edition import MinecraftSimulator, CommandContext  # 顶层别名（新增）
from main_source.bedrock_edition.GameClass import MinecraftSimulator
from main_source.bedrock_edition.GameClass.thread import (
    StartupGameSource, DimensionManager, TickEventScheduler, StructureManager,
    TerminalManager, SimulatorModule, FunctionScheduledManager, CommandManager,
)
from main_source.bedrock_edition.GameClass.world import (
    World, GameRuleManager, ScoreboardManager, ScoreboardObjective, ScoreboardIdentity,
)
from main_source.bedrock_edition.GameClass.cb_run import CommandBlockRunner
from main_source.bedrock_edition.GameClass.loot import LootTableManager
from main_source.bedrock_edition import CommandClass, DebugUtility
```

`MinecraftSimulator` 与 `CommandContext` 同时是各自子包和 `main_source.bedrock_edition` 的顶层导出（后者为 `main_source/bedrock_edition/__init__.py:14-15` 新增的别名）；其余类/管理器需要按子模块导入（或不总是从顶层导出）。

### 4.2 真实存档模式（`save_world/<id>`）

GUI 的实际创建方式（`display_ui.py:2073-2099`）可简化成：

```python
from pathlib import Path
from main_source.bedrock_edition.GameClass import MinecraftSimulator

game = MinecraftSimulator(Path("save_world", "my_world"))
game.WebsiteRegister = register_temp_html   # 可选：接收 HTML，返回可访问 URL
game.ErrorCallback = on_error              # 可选：接收 (提示文本, traceback 文本)
game.TickScheduler.register_interval(1, on_tick)  # 可选：每刻回调
game.__start_up__()                        # 读档并启动循环线程（loop_thread 默认 True）
# 之后由其它线程交互；停止时：
game.IsGameRunning = False                 # 循环线程下一轮退出后自动 __ending__ 写盘
```

- `WorldPath` 可以指向尚不存在的新目录；`Dimension` 构造时会创建对应维度目录，`__ending__` 写盘时也会 `makedirs`。但如果目录内已有 `resource_packs` / `behavior_packs` 且路径不在当前工作目录下，清单校验阶段会因 `Path.relative_to(Path.cwd())` 失败，见第 5 节。
- `WebsiteRegister` 最好在 `__start_up__` 之前设置，否则启动期发现包错误时无法注册错误页（`thread.py:591-593`）；停止时推荐置 `IsGameRunning=False`，直接调 `__ending__()` 不会 `join` 循环线程。
- 如果只需要同步加载数据 / 手工驱动 tick、不启动后台线程，可用 `game.__start_up__(load_player=..., loop_thread=False)`；此时 `LoopThread.ident is None`，`__ending__()` 只置结束标志而不写盘，且 `MinecraftSimulator` 没有独立的公开保存方法。需要落盘时请使用默认 `loop_thread=True` 启动循环线程，并让循环线程退出时执行 `__ending__()`。加载后可以直接调用 `game.__tick__()` 手工推进单拍（它不处理暂停判断与异常重试）。

### 4.3 challenge 内存模式（`main_source/main_window/commandQB.py` 的 `SimulatorSession`）

题库中的会话类（`commandQB.py:64-105`）是代码库内最真实的 challenge 用法（下方为构造部分节选）：

```python
from pathlib import Path
from main_source.bedrock_edition import CommandClass
from main_source.bedrock_edition.GameClass import MinecraftSimulator
class SimulatorSession(MinecraftSimulator):
    def __init__(self) -> None:
        super().__init__(Path(":memory:"), challenge=True)
        # 不走 __start_up__：手工完成定义/世界/维度加载，不启动 tick 线程
        self.GameSource.deserialization()
        self.MinecraftWorld.deserialization()      # challenge 下为空操作
        self.DimensionManager.deserialization()
        overworld = self.DimensionManager.get_dimension("overworld")
        self.default_context = CommandClass.CommandContext(
            "Server", overworld, [0, 0, 0], [0.0, 0.0])
```

`MinecraftSimulator.__tick__()`（`thread.py:1317-1328`）封装了单拍流程；手工驱动时可调用它，但异常与暂停判断只有循环线程会处理。

判题流程（`commandQB.py:151-174`）：先对每行 `CommandManager.compile`，只有返回值可调用才算通过；再逐行 `run_command(default_context, cmd)`；最后用 checker 通过 `MinecraftWorld`/`DimensionManager` 等查询世界状态。

实际会话在构造时预加载三个维度的区块，但现有 `_load_region` 把区块坐标又乘 16 传给了 `__load_chunk__`（该方法接收**区块坐标**，`dimension.py:647`；已见 [world_storage.md](world_storage.md) 第 5 节）。正确写法是 `overworld.__load_chunk__((0, 0))`；challenge 下可用 `session.player_deserialization(1)` 补 1 名默认玩家。challenge 下 `player_serialization` 与世界/结构写盘都被跳过，会话收尾调 `__ending__` 只置 `IsGameEnding`。需要自动 tick（命令方块、`/schedule` 等）时必须显式 `__start_up__()`（默认 `loop_thread=True`）；也可在手工加载后调用 `__tick__()` 推进单拍，并注意 `TestTime` 门控与 `MCFUNCTIONS` 需 `#reload`。

### 4.4 编译、执行与结果判断

```python
from main_source.bedrock_edition import CommandClass
context = CommandClass.CommandContext(
    "Server", session.DimensionManager.get_dimension("overworld"), [0, 0, 0], [0.0, 0.0])
compiled = session.CommandManager.compile("setblock ~ ~ ~ stone")
if callable(compiled):
    result = session.CommandManager.run_command(context, "setblock ~ ~ ~ stone")
else:
    # compiled 可能是 ParserResult（语法错误）或 CommandClass.CompileError（编译错误）
    ...
if isinstance(result, CommandClass.CommandResult):
    print(result.success, result.output)
```

返回形态速查：

| 调用 | 成功/一般情况 | 失败/特殊情况 |
| --- | --- | --- |
| `CommandManager.compile(cmd, version=None)` | 可调用回调（`functools.partial`） | `ParserResult`（语法错误）或 `CommandClass.CompileError`（编译错误，缓存） |
| `CommandManager.run_command(context, cmd, version=None)` | `CommandClass.CommandResult` | 空命令 `None`；语法错误返回 `ParserResult`；编译错误返回 `CompileError`；回调运行期异常抛 `RuntimeError` |
| `CommandManager.search_entity(selector)` | `List[Entity]`（可能为空） | `CompileError` 重新抛出；其他失败抛 `RuntimeError` |

`CommandManager.compile` 的 `version` 可为 `None`（使用 `GameVersion`）；传入自定义版本元组会生成独立缓存项。`run_command` 的 `context` 只要满足 `CommandContext` 接口即可，但许多命令会假定 `context.dimension` 有效。

### 4.5 终端、测试与 tick 回调

```python
# 发送一段终端脚本：在下一个 tick 由循环线程执行
game.DebugTerminal.set_run_callback(lambda feedback: print(feedback))
game.DebugTerminal.set_command(
    "#testing set_test 20 false\n"
    "say 测试开始"           # 普通 MC 命令，不需要斜杠前缀
)
```

- 终端命令本身也是“下一拍执行”；GUI 会直接把结果回调用于渲染（`display_ui.py:2582-2600`），连续多次 `set_command` 会覆盖尚未执行的文本。
- 测试窗口：`#testing set_area ...` 配置区域快照后，`#testing set_test <刻数> <是否开网页>` 开始；命令方块与 `#command` 回调依赖当前刻的测试记录。
- 自定义每刻/延时回调：`game.TickScheduler.register_interval(1, on_tick)`（start 阶段每刻）与 `game.TickScheduler.register_delay(20, some_once, end_of_tick=True)`（20 刻后 end 阶段一次）。回调运行在模拟器循环线程；返回 `"break"` 才会自动终止循环。
- 提前注销时延时回调要保留注册时的同一函数对象，循环回调则注意 `__code__` 匹配语义；回调内不要直接操作 Tk 控件，也不要同步调用 `__ending__`。

### 4.6 结构存取

```python
dim = game.DimensionManager.get_dimension("overworld")
# 保存：区域内的区块必须已加载（或传 unload_ok=True 跳过检查）
structure = game.StructureManage.create_structure(
    dim, (0, 60, 0), (3, 63, 3))
game.StructureManage.set_structure("demo", structure)          # 默认 mode="disk"
# 仅内存可传 "memory"；放置前目标包围盒涉及区块也都必须已加载
placed_entities = game.StructureManage.place_structure(
    "demo", dim, (10, 60, 10),
    rotation="90_degrees", mirror="none",
    include_entities=True, include_blocks=True, integrity=100.0, seed=None)
if "demo" in game.StructureManage: del game.StructureManage["demo"]
```

- `structure_void` 不被放置；`integrity<100` 随机跳过方块；`seed` 固定随机序列；`place_structure` 返回生成的实体列表。`/structure save/load/delete` 走同一组 API，并带 64×320×64 区域上限（`sub_compiler_3.py:75-76`），动画参数被忽略。
- `get_structure(name)` 不存在返回 `None`；`set_structure` 不检查对象类型；`del` 直接删除同名磁盘文件。

### 4.7 命令方块、函数与计划

- 命令方块只在 `TestTime > 0` 的测试窗口内由 `CommandBlockRunner` 执行，且需要 `commandblocksenabled` 为真；方块坐标由 `CBDeployCompiler` 部署到 `1600,-64,1600` 起始的命令方块区域（与 `Constants.COMMAND_BLOCK_LOAD_CHUNK` 对应，`cb_depoly.py:18-21`）。
- `.mcfunction` 与 `#reload`：函数在 `#reload` 前不在 `MCFUNCTIONS` 中；`/function`、`/schedule` 的编译校验会失败；`#reload` 成功之后 `MCFUNCTIONS` 中保存的是已编译回调列表，`#reload` 失败会清空整个表。
- `/schedule` 管理器接口（也可直接调用）示例：

```python
overworld = game.DimensionManager.get_dimension("overworld")
context = CommandClass.CommandContext("Server", overworld, [0, 0, 0], [0.0, 0.0])
game.FunctionScheduled.add_delay("demo:tick", 20, "t", replace=True)
game.FunctionScheduled.add_area("demo:tick", context, (0, 0, 0), (15, 0, 15))
game.FunctionScheduled.clear("demo:tick")
```

- `add_delay` 没有 context 参数，`time==0` 的立即执行使用默认 Server 上下文与出生点；需要指定上下文立即执行时用 `add_area`。计划由 `FunctionScheduled.__tick__` 在命令方块之后、调试终端之前推进。

### 4.8 参数、异常与常见坑

| 场景 | 现象/约定 |
| --- | --- |
| 重复 `__start_up__` | 已启动线程后再以默认 `loop_thread=True` 调用会由 `Thread.start()` 抛 `RuntimeError`；`loop_thread=False` 可重复执行读档但不启动线程；已结束实例再调用抛 `RuntimeError` |
| 手工 tick | `game.__tick__()` 同步执行一拍；不启动线程、不修改 `IsGameRunning`、不检查 `IsGamePausing`，异常直接抛给调用方；不要与已启动的循环线程并发调用 |
| 无线程模式落盘 | `__start_up__(loop_thread=False)` 后 `__ending__()` 因 `LoopThread.ident is None` 只置结束标志、不写盘；`MinecraftSimulator` 没有独立的公开保存方法，需要落盘时使用 `loop_thread=True` 并让循环线程退出时执行 `__ending__()` |
| 结束后赋值 | `IsGameEnding=True` 后任何属性赋值抛 `RuntimeError`；对外停止请用 `IsGameRunning=False` |
| 空命令 | `run_command("  ")` 返回 `None`；`TerminalManager` 也会跳过空行 |
| 编译返回非回调 | 必须判断 `callable(result)`，而不是只看真值；`ParserResult` / `CompileError` 都不是回调 |
| 命令方块不执行 | 检查 `TestTime`、`commandblocksenabled`、方块是否在 `command_block`/`chain_command_block`/`repeating_command_block` 区块、区块是否加载 |
| 结构 API 的区块要求 | `create_structure` 与 `place_structure` 都要求涉及区块已在内存（`UnloadedChunksError`）；`include_entities` 只收集 `EntityCache` 中有效实体 |

完整的问题清单与位置见第 5 节。

