# Command_Simulator 项目文档

本目录是 `Command_Simulator` 的代码参考文档，重点覆盖两个可复用的 Python 库：

- `main_source/bedrock_edition/`：MCBE 命令模拟器的核心（模拟器、世界、实体、命令编译与调试工具）。
- `package/`：与界面无直接关系的底层库（NBT、解析器、结构格式、基岩数据表、存档读写、通用工具）。

另外提供一份 [问题报告](issues.md)，汇总静态审查中确认的缺陷、风险与文档/实现不一致项。**本次文档工作没有修改任何源代码**；`issues.md` 中的问题均未修复，仅作记录。

> 说明：`docs/bedrock_subchunk/v10.md` 是更早的基岩版子区块格式笔记，与本次生成的 API 文档相互独立。

## 1. 文档导航

### 1.1 核心库 `main_source/bedrock_edition`

| 文档 | 内容 |
| --- | --- |
| [库总览](bedrock_edition/README.md) | 分层架构、依赖关系、生命周期、导入约定与快速上手 |
| [模拟器与线程](bedrock_edition/simulator.md) | `MinecraftSimulator`、`World`、`DimensionManager`、命令方块执行器、战利品表、调度器、终端/结构管理器 |
| [世界存储与方块](bedrock_edition/world_storage.md) | `Dimension`、区块与 SQLite、`Block`/`BlockPermutation`、方块实体、`TimeManager`、`TickingArea`、`Container` |
| [实体与物品](bedrock_edition/entity_item.md) | `Entity`、`Player`、实体组件、`ItemStack`、物品组件、存档 |
| [命令核心](bedrock_edition/command_core.md) | 编译管线、`CommandContext`、`CommandResult`、选择器、坐标/旋转/方块参数、rawtext/JSON 文本 |
| [命令实现](bedrock_edition/commands.md) | 各 `sub_compiler_*.py` 中的命令类、语法、运行时行为与限制 |
| [调试工具](bedrock_edition/debug_utility.md) | `#` 调试终端、测试记录 TDS/TDR、HTML 反馈页、命令方块部署编译器 |
| [支撑模块](bedrock_edition/support.md) | 常量与 `hardcore.zip` 数据、数学函数、`python_numpy` 定宽数值 |

### 1.2 依赖库 `package`

| 文档 | 内容 |
| --- | --- |
| [package 总览](package/README.md) | 各子包依赖关系、导入方式、原生扩展加载机制、组合用法 |
| [MCBELab](package/MCBELab.md) | 基岩版方块/物品/实体数据表、ID 与状态转换、方块实体与实体 NBT 生成、颜色解析 |
| [MCBEWorld](package/MCBEWorld.md) | 基岩版存档对象、LevelDB 区块/实体基类型、网易加密、结构导入导出 |
| [MCCommandParser](package/MCCommandParser.md) | MCBE 命令词法与语法解析、匹配器家族、版本控制、补全候选 |
| [MCStructureManage](package/MCStructureManage.md) | `CommonStructure`、`Block`、编解码器注册与格式探测、C_API |
| [MCStructureManage 格式层](package/MCStructureManage_formats.md) | BDX / mcstructure / schem / schematic / 跑路格式对象与操作码 |
| [python_nbt](package/python_nbt.md) | NBT 标签、SNBT、二进制/文本读写、Builder |
| [Py_module](package/Py_module.md) | `C_brotli`、`C_leveldb`、`Jsonc`、`Msgpack`、`SimplePNG` |
| [通用工具](package/utilities.md) | `file_operation`、`tk_tool`、`connent_API` |

## 2. 项目结构

```text
Command_Simulator/
├── main.py                     # 图形界面入口（Tk）
├── update.py                   # 更新脚本（当前exit()）
├── unit_tests/
│   ├── run_tests.py            # unittest 测试启动器
│   └── test_***_***.py         # 各种测试模块 + 引导层（见 README）
│
├── main_source/
│   ├── bedrock_edition/        # ★ 模拟器核心库（本文档重点）
│   ├── main_window/            # Tk 界面（本文档未逐模块展开）
│   └── app_source/             # 关于/隐私/协议文本与图标资源
│
├── package/                    # ★ 依赖库（本文档重点）
├── functionality/              # 应用内行为包模板、相关文件处理工具读取路径
├── local_server/               # 本地 HTTP 服务静态资源
├── expand_pack/                # 内置扩展包（转换、提示、模板、可视化等）
├── save_world/                 # 模拟世界存档目录
├── C_extension/                # 原生扩展源码与 ABI 文件
└── docs/                       # 本文档目录
```

### 2.1 运行入口

- **图形界面**：`python main.py`，由 `main_source/main_window/windows.py` 的 `control_windows` 创建 Tk 主窗口；`display_ui.py` 创建世界时构造 `MinecraftSimulator(WorldPath)`，再调用 `__start_up__()` 启动后台 tick 线程。
- **无界面/脚本**：构造 `MinecraftSimulator` 后可用 `__start_up__(load_player=True, loop_thread=False)` 一次加载定义/世界/维度/玩家并置运行标志（不启动 tick 线程；加载步骤与 `unit_tests/support.py` 的 `Game` 类手工调用 `GameSource` → `MinecraftWorld` → `DimensionManager` → `player_deserialization` 等价），再调用 `CommandManager.run_command(context, command, version)`；需要手工推进时调用 `__tick__()`。模拟器没有独立的公开保存方法，无线程模式下 `__ending__()` 只置结束标志、不写盘；需要落盘时使用默认 `loop_thread=True` 并让循环线程退出时执行 `__ending__()`。
- **测试**：`python run_tests.py`（可加 `-v`、`-k`、模块名），测试代码只依赖标准库；原生扩展由 `unit_tests/_bootstrap.py` 打桩。

### 2.2 运行时数据流

```text
命令字符串
  → MCCommandParser.Start_Tokenizer_V2(cmd, version)       package/MCCommandParser
  → ParserResult(tokens, handle, error, possible_nodes)
  → CommandClass.Start_Compile(game, parser_result)        main_source/bedrock_edition/CommandClass
  → 可调用对象 callback(context, game) -> CommandResult
  → CommandManager 缓存并按 (command, version) 复用
  → callback 修改 MinecraftSimulator 的世界/实体/计分板等状态
  → DebugUtility 记录结果、生成反馈页
```

```text
世界状态
  World / Dimension / Entity / Block / ItemStack
    ├─ 持久化：world.json、scoreboard.nbt、dimension/<id>/{DataSave.nbt, chunks.db}、playerdata.nbt、structures/
    └─ 外部格式：MCBELab 数据表、MCStructureManage 结构编解码器、python_nbt NBT、Py_module 原生扩展
```

## 3. 快速开始（无界面）

下面的写法用 `MinecraftSimulator` 的启动入口完成与 `unit_tests/support.py` 相同的无界面加载步骤（不启动 tick 线程）；所有接口的详细说明见各模块文档。

```python
import pathlib
from main_source.bedrock_edition import MinecraftSimulator   # 顶层别名
from main_source.bedrock_edition import CommandContext

world_path = pathlib.Path("save_world/demo_world")
game = MinecraftSimulator(world_path)                     # 不启动线程
game.__start_up__(load_player=False, loop_thread=False)   # 读取定义/世界/维度（不读玩家）；不启动 tick 线程

overworld = game.DimensionManager.get_dimension("overworld")
overworld.__load_chunk__((0, 0))               # 方块 (0,100,0) 所在区块；参数是区块坐标
context = CommandContext("Server", overworld, [0, 0, 0], [0, 0])
result = game.CommandManager.run_command(context, "setblock 0 100 0 stone", game.GameVersion)
print(result.success, result.output)
```

需要注意：

1. 区块不会自动载入。读写方块前通常需要先加载区块（`dimension.__load_chunk__((cx, cz))`，区块坐标 = 方块坐标 `// 16`）；`unit_tests/support.py` 的 `Game.load_chunk()` 封装了这一步。
2. `CommandManager.run_command()` 的返回值可能是 `CommandResult`、`CompileError` 或 `ParserResult`，调用方要用 `isinstance` 区分（见 [commands.md](bedrock_edition/commands.md) 与 `unit_tests/support.py` 的 `Outcome`）。
3. 不启动后台线程（`__start_up__(..., loop_thread=False)` 或手工加载）时没有自动 tick；需要手工推进时调用 `game.__tick__()`（单拍顺序见 [simulator.md](bedrock_edition/simulator.md)），或使用默认 `__start_up__()` 启动循环线程。无线程模式下 `__ending__()` 只置结束标志、不写盘；当前模拟器没有独立的公开保存方法，需要落盘时使用 `loop_thread=True`。
4. 真实存档/资源包路径不要指向 `save_world` 以外的只读位置；模拟器会在世界目录下创建 `dimension/`、`structures/` 等子目录。

## 4. 文档约定

- 文档按“功能概述 → 代码结构 → 核心对象与属性 → API 调用方法”组织；已知问题与风险已统一收录在 [issues.md](issues.md)，各模块文档末尾只保留入口。
- 文件引用使用仓库相对路径 + `read` 工具行号，例如 `main_source/bedrock_edition/GameClass/thread.py:1271`；由于部分文件使用 CRLF，外部工具统计的行数可能略有差异。
- 所有内容基于**静态阅读**整理；示例是用法示例，未在本次任务中逐一运行验证。
