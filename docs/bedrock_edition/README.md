# `main_source/bedrock_edition` 库总览

> 文档范围：`main_source/bedrock_edition/` 下的全部 Python 模块与 `hardcore.zip` 数据。
> 本目录只做静态阅读整理；**没有修改任何源文件**。

`bedrock_edition` 是 MCBE 命令模拟器的核心库：它把 Minecraft 基岩版的“命令字符串”解释为可执行的 Python 回调，并在内存中维护一个可 tick、可存档的世界，包括维度、区块、方块、方块实体、实体、玩家、物品、计分板、战利品、命令方块、计划函数与调试测试框架。

它不是 `package/` 的上层包装，而是反过来使用 `package/` 中的通用能力：

```text
main_source/bedrock_edition
├── GameClass/       模拟对象与运行循环（世界、维度、实体、物品、线程、调度）
├── CommandClass/    命令编译/执行（上下文、结果、选择器、子编译器、文本 JSON）
├── DebugUtility/    调试终端、测试记录、HTML 反馈、命令方块部署
├── constants.py     常量与内置数据表（来自 hardcore.zip）
├── math_func.py     Vector3 / Matrix4x4 / Minecraft 旋转角
├── python_numpy.py  定宽数值包装（np.int32、np.float32 等）
└── hardcore.zip     命令模拟器专属数据表（生物群系、掉落、效果、规则等）
```

## 1. 公共导出与导入

`main_source/bedrock_edition/__init__.py` 导出：

```python
import package.file_operation as FileOperation
from package import MCCommandParser, MCStructureManage, MCBELab
from . import python_numpy as np
from . import constants as Constants
from . import math_func as MathFunction
from . import GameClass, CommandClass, DebugUtility
MinecraftSimulator = GameClass.MinecraftSimulator
CommandContext = CommandClass.CommandContext
```

推荐导入方式：

```python
# 库级对象
import main_source.bedrock_edition as Minecraft_BE
sim_cls = Minecraft_BE.MinecraftSimulator          # 顶层别名，等价于 Minecraft_BE.GameClass.MinecraftSimulator
context_cls = Minecraft_BE.CommandClass.CommandContext

# 或直接从子包导入（避免总是加载整个库）
from main_source.bedrock_edition import MinecraftSimulator, CommandContext
from main_source.bedrock_edition.GameClass import MinecraftSimulator
from main_source.bedrock_edition.CommandClass import (
    CommandContext, CommandResult, CompileError, CommandRuntimeError, Start_Compile,
)
from main_source.bedrock_edition.DebugUtility import (
    CBDeployCompiler, Terminal_Compiler, DebugManager, build_result_nodes,
)
```

注意：

- 仓库根目录的 `main_source/` 和 `package/` 都没有 `__init__.py`，按 Python 3 命名空间包导入；运行时工作目录必须使仓库根目录在 `sys.path` 中。
- `main_source/bedrock_edition/__init__.py:14-15` 把 `MinecraftSimulator` 与 `CommandContext` 暴露为顶层别名（`from main_source.bedrock_edition import MinecraftSimulator, CommandContext`），同时 `GameClass` / `CommandClass` 仍保留原有导出。
- `GameClass/__init__.py` 只导出 `nbt`、`MCBELab`、`jsonc`、`MinecraftSimulator`；`Dimension`、`Block`、`Container` 等需要从具体子模块导入。
- `CommandClass/__init__.py` 导出 `CompileError, CommandContext, CommandResult, CommandRuntimeError, MCCommandCall, Start_Compile`。
- `DebugUtility/__init__.py` 导出 `CBDeployCompiler, Terminal_Compiler, DebugManager, build_result_nodes, HtmlClass`。
- 顶层 `import main_source.bedrock_edition` 会加载 `hardcore.zip` 与部分数据表，并间接加载 `package` 下的多个库（包括会尝试复制原生扩展的 `C_leveldb`/`C_brotli`）。在受限环境或测试中应使用 `unit_tests/_bootstrap.py` 提供的桩。

## 2. 分层架构

| 层 | 模块 | 职责 | 详细文档 |
| --- | --- | --- | --- |
| 基础数值/常量 | `python_numpy.py`、`math_func.py`、`constants.py` | 定宽数值、向量/矩阵、维度信息、数据表 | [support.md](support.md) |
| 世界数据 | `GameClass/world.py`、`dimension.py`、`block.py`、`sundries_type.py` | 世界规则与计分板、维度/区块/调色板、方块与方块实体、通用容器 | [world_storage.md](world_storage.md) |
| 实体与物品 | `GameClass/entity.py`、`item.py`、`loot.py` | 实体/玩家/组件、物品堆叠、掉落表 | [entity_item.md](entity_item.md)、[simulator.md](simulator.md) |
| 运行循环 | `GameClass/thread.py`、`cb_run.py` | `MinecraftSimulator`、加载源、调度、终端、结构管理、命令方块执行 | [simulator.md](simulator.md) |
| 命令层 | `CommandClass/*.py` | 命令编译、选择器/参数编译、命令实现、结果与上下文 | [command_core.md](command_core.md)、[commands.md](commands.md) |
| 调试辅助 | `DebugUtility/*.py` | 调试终端、测试记录、HTML、CB 部署脚本 | [debug_utility.md](debug_utility.md) |

主要依赖方向（简化）：

```text
CommandClass ──依赖──> GameClass（实体/维度/物品/方块对象）
     │                    │
     ├─> MCCommandParser  ├─> MCBELab（数据表/方块实体/实体模板）
     ├─> constants        ├─> MCStructureManage（结构读写）
     └─> python_numpy     ├─> python_nbt / Jsonc / C_brotli / C_leveldb
                          └─> package.file_operation
DebugUtility ──依赖──> CommandClass、GameClass、MCCommandParser、MCStructureManage
```

`GameClass/thread.py` 在需要时延迟导入 `CommandClass`，以打破模块循环；`Dimension`/`Entity` 也使用局部导入。

## 3. 运行生命周期

1. **构造**：`MinecraftSimulator(world_path, challenge=False)` 创建各管理器（`SimulatorModule`、`TickScheduler`、`StructureManage`、`GameSource`、`LootManager`、`MinecraftWorld`、`DimensionManager`、`CommandManager`、`DebugTerminal`、`FunctionScheduled`、`CommandBlockRunner`）与 `LoopThread`，读取 `levelname.txt`。
2. **开始**：`__start_up__(load_player=True, loop_thread=True)` 设置 `IsGameStartup`，依次加载 `GameSource`、`MinecraftWorld`、`DimensionManager`，并按需 `player_deserialization()`；随后复位 `IsGameStartup`、设置 `IsGameRunning`，在 `loop_thread=True` 时启动后台 tick 线程，`loop_thread=False` 时只加载数据不启动线程。
3. **每 tick**（约 0.1 秒一次，封装在 `MinecraftSimulator.__tick__()` 中）：`MinecraftWorld.__tick__()` → `DimensionManager.__tick__()` → 玩家 `__tick__()` → `TickScheduler.__tick_start__()` → `CommandBlockRunner.__tick__()` → `FunctionScheduled.__tick__()` → `DebugTerminal.__tick__()` → `TickScheduler.__tick_end__()`。
4. **命令执行**：`CommandManager.compile()` 用 `MCCommandParser.Start_Tokenizer_V2()` 解析，再调用 `CommandClass.Start_Compile()` 得到回调；`run_command()` 以 `(CommandContext, MinecraftSimulator)` 调用回调并缓存结果。
5. **结束**：`__ending__()` 停止循环；在循环线程已启动且非挑战模式下直接写 `LevelName`、保存世界/维度/玩家。若循环线程从未启动（如 `__start_up__(loop_thread=False)`）或 `challenge=True`，`__ending__()` 只置 `IsGameEnding=True` 而不写盘。当前模拟器没有独立的公开保存方法；需要落盘时应使用 `loop_thread=True` 并让循环线程退出时执行 `__ending__()`。`IsGameEnding` 为真后，模拟器实例拒绝再写属性。
6. **挑战/无盘模式**：`challenge=True` 时使用内存数据库、跳过资源包和玩家存档，不启动实际存档读写；`__start_up__` 默认仍会启动循环线程（可用 `loop_thread=False` 禁止）。`unit_tests/support.py` 与 `main_source/main_window/commandQB.py` 的 `SimulatorSession` 使用此模式并手工推进状态。

## 4. 目录与文档索引

| 文件 | 文档 |
| --- | --- |
| `GameClass/thread.py`、`world.py`、`cb_run.py`、`loot.py` | [simulator.md](simulator.md) |
| `GameClass/dimension.py`、`block.py`、`sundries_type.py` | [world_storage.md](world_storage.md) |
| `GameClass/entity.py`、`item.py` | [entity_item.md](entity_item.md) |
| `CommandClass/__private.py`、`compiler.py`、`other.py`、`selector.py`、`json_text.py` | [command_core.md](command_core.md) |
| `CommandClass/sub_compiler_0.py` … `sub_compiler_3.py` | [commands.md](commands.md) |
| `DebugUtility/`（terminal、feedback、cb_depoly、HtmlClass） | [debug_utility.md](debug_utility.md) |
| `constants.py`、`math_func.py`、`python_numpy.py`、`hardcore.zip` | [support.md](support.md) |

## 5. 最小使用示例

### 5.1 构造命令上下文并执行

```python
import pathlib
from main_source.bedrock_edition import MinecraftSimulator   # 顶层别名（也可从 GameClass.thread 导入）
from main_source.bedrock_edition.CommandClass import CommandContext

game = MinecraftSimulator(pathlib.Path("save_world/8f3a2e3"))
game.__start_up__(load_player=True, loop_thread=False)   # 读档并加载玩家，不启动 tick 线程

dim = game.DimensionManager.get_dimension("overworld")
dim.__load_chunk__((0, 0))                  # 先加载区块（区块坐标），否则读写方块会抛 UnloadedChunksError
ctx = CommandContext("Server", dim, [0, 100, 0], [0.0, 0.0])
game.CommandManager.run_command(ctx, "setblock 0 100 0 stone", game.GameVersion)
# 本示例不启动循环线程，不会自动落盘；需要落盘时使用默认 loop_thread=True 的启动/停止流程
```

### 5.2 编译与执行分离

```python
result = game.CommandManager.compile("say hello", game.GameVersion)
if callable(result):
    command_result = result(ctx, game)
else:
    # ParserResult（语法错误）或 CompileError（编译错误）
    print(type(result).__name__, result)
```

### 5.3 直接访问世界对象

```python
block = dim.get_block((0, 100, 0))          # 需要区块已加载
print(block.Permutation.name, block.Permutation.states)
```

更多细节（区块加载要求、属性表、异常、限制）见各模块文档。
