# 命令编译与执行核心（CommandClass）

> 所属：`main_source/bedrock_edition/CommandClass/`；文档范围：`__init__.py`、`__private.py`、`compiler.py`、`other.py`、`selector.py`、`json_text.py`（`sub_compiler_0.py` ~ `sub_compiler_3.py` 只在调用关系层面提及）。
>
> 单个命令的参数与反馈格式见 [commands.md](commands.md)；`CommandManager`、`MinecraftSimulator` 等管理器见 [simulator.md](simulator.md)。本文只描述命令词法解析之后的编译、上下文、结果记录、选择器、坐标、方块与 JSON 文本实现；**不修改任何源码**。

## 1. 功能概述

`CommandClass` 是命令模拟器的「语义层」：`MCCommandParser` 负责把命令字符串切成带类型的 Token 并判断语法，`CommandClass` 负责把一条语法合法的命令编译成一个可反复执行的回调。回调在运行期接收 `CommandContext` 与 `MinecraftSimulator`，返回 `CommandResult`，并把被改动方块/实体/粒子的摘要记录下来。

核心链路如下（以 `CommandManager` 为入口，见 [simulator.md](simulator.md)）：

```text
命令字符串
  └─ MCCommandParser.Start_Tokenizer_V2(command, version)
       └─ ParserResult（tokens / version / command / success）
            └─ CommandClass.Start_Compile(simulator, parser_result)
                 ├─ 语法/命令名检查
                 ├─ CommandPerProcess.__pre_process()
                 │    └─ 一遍扫描 TokenCursor：
                 │       选择器、坐标、旋转、方块、JSON 文本 → 对应的编译函数
                 │       其余 Token → args[token["type"]] 列表
                 └─ Command_Compiler_Mapping[command].__compiler__(simulator, pre_process)
                      └─ functools.partial(SubCompiler.run, s=命令原文, ...)
                           └─ 运行期 callback(context, simulator) -> CommandResult
```

关键约定：

1. **编译一次，多次执行**：`CommandManager.compile` 按 `(command, version)` 缓存编译结果；运行期只是调用回调。
2. **回调调用顺序是 `(context, game)`**，不是 `(game, context)`（见 `main_source/bedrock_edition/GameClass/thread.py:1256`）。`__private.py` 里的类型别名写反了，属已知问题。
3. **处理 Token 只看类型**：预处理不复做语法校验，依赖 `MCCommandParser` 已经保证的结构；Token 的 `["type"]` / `["token"]` 二元组是两层之间唯一的接口。
4. **编译错误以返回值或异常两种形式出现**：`Start_Compile` 把 `CompileError` 作为返回值，而不是默认抛出；只有命令名未注册等少数情况抛 `RuntimeError`。
5. **编译产物与运行期状态分离**：坐标、旋转、选择器、JSON 文本在编译期只捕获参数结构，真正依赖世界状态的部分在运行期用 `context` / `game` 求值。

典型调用场景：

- 调试终端：`Terminal_Compiler` 生成/复用回调后以 `call_obj(self.DefaultContext, self.MainThread)` 执行（`main_source/bedrock_edition/GameClass/thread.py:1052-1055`）。
- 命令方块：执行器用 `CommandContext("CommandBlock", 维度, 方块坐标+0.5, 朝向yaw)`，通过 `CommandManager.run_command` 执行（`main_source/bedrock_edition/GameClass/cb_run.py:248`；约定见该文件 1-21 行注释）。
- `/execute` 与 `/function`：编译期再切分/重解析子命令，运行期按上下文链逐层调用已编译回调；这部分属于子编译器，细节见 [commands.md](commands.md)。
- 调试快照：`CommandResult.serialization()` 被 `DebugUtility.feedback.TestDataSave` 包装进 `TDS1/TDS2` 二进制流。

## 2. 代码结构

### 2.1 文件目录

```text
main_source/bedrock_edition/CommandClass/
├─ __init__.py        对外导出 CompileError / CommandContext / CommandResult /
│                     CommandRuntimeError / MCCommandCall / Start_Compile
├─ __private.py       基础数据类型：错误、上下文、结果、操作记录别名、去引号函数
├─ compiler.py        CommandPerProcess 预处理与 Start_Compile 分发
├─ other.py           坐标、旋转、方块参数编译（含方块状态解析与条件谓词）
├─ selector.py        选择器参数编译、缓存、运行期匹配与 is_* 判定
├─ json_text.py       rawtext / JSON 文本、选择器消息、物品组件 JSON
├─ sub_compiler_0.py  版本化/元命令类编译器（function、execute 等）
├─ sub_compiler_1.py  一组命令编译器
├─ sub_compiler_2.py  一组命令编译器
└─ sub_compiler_3.py  一组命令编译器（tellraw、titleraw、testfor*、summon 等）
```

`__init__.py` 的公开导出只有：

```python
from .__private import CompileError, CommandContext, CommandResult, CommandRuntimeError
from .__private import MCCommandCall
from .compiler import Start_Compile
```

`BlockOP`、`EntityOP`、`ParticleOP`、`Selector_Compiler`、`Rawtext_Compiler` 等均**未**从包顶层导出，需要时从具体子模块导入（属内部实现；详见 4.1 节）。

### 2.2 编译流水线（按执行顺序）

1. **词法层**：`MCCommandParser.Start_Tokenizer_V2` 返回 `ParserResult`。`parser_result.tokens` 是 `Token` 列表；`Token` 为可下标访问的字典，至少含 `"type"`、`"token"`、`"start"`。`success` 为 `error is None`；`version` 是 `(int, int, int)`；`command` 是原始命令文本。`create_cursor()` 返回一次性的 `TokenCursor`（`peek/advance/matches/tell/seek/is_end/is_not_end`，越界时 `peek`/`advance` 返回 `None`；`seek` 会把索引夹在 `[0, len(tokens)]`）。
2. **命令分发**：`Start_Compile` 读取 `tokens[0]`，要求其类型为 `"Command"` 且命令名存在于 `Command_Compiler_Mapping`（`main_source/bedrock_edition/CommandClass/compiler.py:67-84`）。
3. **预处理**：`CommandPerProcess(_game, parser_result)` 在构造时执行 `__pre_process`，把 Token 流分类成 6 个容器：`positions`、`rotations`、`args`、`selectors`、`json_and_text`、`blocks`（`compiler.py:11-24`）。
4. **选版本 + 子编译器**：`Command_Compiler_Mapping[command]` 若是 `dict`，按 `version <= parser_result.version` 选择最后一个匹配项；随后调用 `CompilerClass.__compiler__(_game, per_process)`（`compiler.py:75-84`）。映射表位于 `compiler.py:93-122`；`summon` 有 `(0,0,0)`、`(1,19,80)` 两版，`execute` 有 `(0,0,0)`、`(1,19,50)` 两版。
5. **回调**：子编译器返回 `functools.partial(某个 run 函数, ...)`；`run` 通常形如 `(context, game, s=命令原文, ...)`。运行期由 `CommandManager.run_command` 调用 `callback(context, self.Simulator)`（`thread.py:1245-1258`）。

### 2.3 预处理 Token 分派

`CommandPerProcess.__pre_process`（`compiler.py:26-65`）一遍扫到底，分派如下：

| Token 类型 | 编译函数 | 产出 / 行为 |
|---|---|---|
| `Command` | 无（当普通参数收集） | `args["Command"]` 保存命令词列表（一行里可能有多个，例如 `execute ... run tellraw ...`；用于 tellraw/titleraw 判定与子编译器取原文） |
| `Selector`、`Player_Name` | `selector.Selector_Compiler(_game, cursor)` | 向 `selectors` 追加回调，并向 `selectors_token_index` 记录起止下标 |
| `Json_Start` | 命令属于 `tellraw`/`titleraw` → `Rawtext_Compiler`；否则 `ItemComponent_Compiler` | 追加到 `json_and_text` |
| `SelectorMsg` | 同为 tellraw/titleraw 时走 `Rawtext_Compiler`，否则 `SelectorMsg_Compiler` | 追加到 `json_and_text` |
| `Absolute_Pos`、`Relative_Pos`、`Local_Pos` | `other.Pos_Compiler(cursor)` | 消费 3 个 Token，回调追加到 `positions` |
| `Absolute_Rotation`、`Relative_Rotation` | `other.Rotation_Compiler(cursor)` | 消费 2 个 Token，回调追加到 `rotations` |
| `Block_ID` | `other.Block_Compiler` | 追加 `BlockPermutation` 到 `blocks`；并检查 `call_obj.name in _game.GameSource.BLOCK`，否则抛 `CompileError` |
| `Block_ID(Condition)` | `other.Condition_Block_Compiler` | 追加判定函数到 `blocks`，不检查方块 ID 是否存在于 `GameSource` |
| 其余类型 | 无 | `args[type]` 追加原始 `token["token"]`；`args_token_index[type]` 追加 `(当前下标, 当前下标)` |

注意：

- 预处理阶段对 `tellraw`/`titleraw` 的判断使用 `set(self.args.get("Command")) & {"tellraw", "titleraw"}`；由于 `Command` 一定是第 0 个 Token，执行到 JSON Token 时 `args["Command"]` 一定已经存在，所以不会出现 `set(None)`。但这是一种顺序依赖的写法。
- JSON 处理的默认分支是「物品组件」，不是 rawtext。除 `tellraw`/`titleraw` 之外，任何命令里出现的 `Json_Start` 都要求 JSON 能被物品组件编译器接受。
- `args_token_index` 的起止下标相同，只用于错误定位，并不是完整 Token 区间。子编译器通常取 `pre_process.args_token_index["Xxx"][i][0]` 作为 `CompileError` 的 `start_index`。
- `selectors_token_index` 记录的是预处理游标在编译选择器前后的 `tell()` 值。

### 2.4 版本与错误

- 子编译器选择逻辑（`compiler.py:76-79`）依赖字典插入顺序：遍历所有 `version <= parser_result.version` 的版本，后遍历到的覆盖先遍历到的，所以 **版本键必须按升序插入**。现有映射表中只有 `summon` 与 `execute` 使用版本字典。
- `Start_Compile` 对命令根 Token 不是 `Command`、或命令未注册时抛出 `RuntimeError`（并把 `0, 1` 作为额外参数传给异常，见 `compiler.py:69-70`），而不是返回 `CompileError`。
- 预处理或 `__compiler__` 抛出的 `CompileError` 会被捕获并补上 `parser_result` 后返回；其他异常（含 `TypeError`、`KeyError`、`json.JSONDecodeError` 等）不被捕获，会直接从 `Start_Compile` 抛出。
- 运行期任何异常会被 `CommandManager.run_command` 包装为 `RuntimeError("Command run faild", callback, command)`（`thread.py:1256-1257`）。

## 3. 核心对象与属性

### 3.1 公共类型别名

定义于 `main_source/bedrock_edition/CommandClass/__private.py:51-57`。这些别名仅作静态描述，运行期不做检查，而且部分与实现不一致：

| 别名 | 代码中的定义 | 实际实现 / 说明 |
|---|---|---|
| `MCCommandCall` | `Callable[[MinecraftSimulator, "CommandContext"], "CommandResult"]` | 实际调用为 `callback(context, game)`；别名参数顺序反了 |
| `SelectorCallFunction` | `Callable[[MinecraftSimulator, "CommandContext"], List[Entity]]` | 实际调用为 `selector(context, game)`；参数顺序同样反了 |
| `PosCallFunction` | `Callable[["CommandContext"], Tuple[np.float32, np.float32, np.float32]]` | 实际 `Pos_Compiler` 返回 `Vector3`（可迭代/可下标，但不是 tuple） |
| `RotationCallFunction` | `Callable[["CommandContext"], Tuple[np.float32, np.float32]]` | 实际 `Rotation_Compiler` 返回 `List[float]` |
| `BlockConditionCall` | `Callable[[BlockPermutation], bool]` | 与 `Condition_Block_Compiler` 的产物一致 |
| `ItemStackApplierCall` | `Callable[[ItemStack], ItemStack]` | 实际就地修改物品并返回同一个 `ItemStack`；调用方通常忽略返回值 |
| `JsonTextCall` | `Callable[["CommandContext", MinecraftSimulator], str]` | 与 `RunTime_Rawtext` 的签名一致 |

### 3.2 错误类

| 类 | 字段 | 说明 |
|---|---|---|
| `CompileError` | `message: str`、`start_index: int`、`end_index: int`、`parser_result: ParserResult = None` | 编译错误基类；`__post_init__` 调用 `Exception.__init__(message)`；`__str__` 返回 `[位置 start-end] message`。`parser_result` 在 `Start_Compile` 捕获后回填 |
| `CommandRuntimeError` | `message: str` | 仅定义与导出，当前仓库中没有任何调用点；`__str__` 返回 `CommandRuntimeError(message)`。它**不是** `CompileError` 的基类，虽然其文档字符串也写着「所有命令编译异常的基类」 |

使用方式：子编译器通常 `raise CompileError("说明", token_index[0], token_index[0])`；`Start_Compile` 捕获后 `e.parser_result = parser_result` 并返回。`CompileError` 同时是 `Exception`，所以调用方既可以在 `__compiler__` 里 `raise`，也可以看到它作为返回值。

### 3.3 CommandContext

构造：

```python
CommandContext(executer, dimension, pos, rotate)
```

| 属性 | 类型 | 说明 |
|---|---|---|
| `executer` | `Entity` 或 `"Server"` 或 `"CommandBlock"` | 执行者；`@s` 及部分玩家专有命令依赖它是真实 `Entity` |
| `dimension` | `Dimension` | 执行维度对象，`Identifier` 取值为 `"overworld"` / `"nether"` / `"the_end"` |
| `location` | `List[np.float32]` | `[x, y, z]`，构造时把入参逐项转成 `np.float32` 并新建列表 |
| `rotation` | `List[np.float32]` | `[yaw, pitch]`（代码中按 `rotation[0]=yaw`、`rotation[1]=pitch` 使用；角度制） |

该类**不是**冻结数据类：属性可直接赋值。所谓「不可变辅助方法」只是返回新实例，不修改原对象：

| 方法 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `with_executor` | `(entity: Optional[Entity]) -> CommandContext` | 新上下文 | 换执行者，复用维度/位置/朝向；类型注解未包含 `"Server"`/`"CommandBlock"`，但构造器允许 |
| `with_position` | `(pos: List[float]) -> CommandContext` | 新上下文 | 换位置，坐标重新转 `np.float32` |
| `with_dimension` | `(dim: Dimension) -> CommandContext` | 新上下文 | 换维度，并把 `x/z` 按 `scale1/scale2` 缩放（主世界 1、下界 8、末地 1）；`y` 不变 |
| `with_rotation` | `(rot: List[float]) -> CommandContext` | 新上下文 | 换朝向 |
| `serialization` | `() -> bytes` | 30 字节 | 见下文二进制格式 |
| `serialization_lightweight` | `() -> dict` | 字典 | 键为 `executer`、`dimension`、`pos`、`rotation`；`Entity` 用 `repr`，维度用 `Constants.DIMENSION_INFO[Identifier]["translate"]`，坐标/朝向保留 5 位小数 |

`serialization()` 的布局（小端，格式串 `"<qhfffff"`；`main_source/bedrock_edition/CommandClass/__private.py:121-137`）：

```text
int64   executor_id    Entity.UniqueID；"Server" = -16；"CommandBlock" = -15
int16   dimension      DIMENSION_ID_MAP: overworld=0, nether=1, the_end=2（未知回退 0）
float32 pos_x, pos_y, pos_z
float32 rotation[0] (yaw), rotation[1] (pitch)
```

`DIMENSION_ID_MAP` 是类属性，与 `Constants.DIMENSION_INFO` 的键同名。注意 `executer` 既不是 `Entity` 也不是上述两个字符串时，`executor_id` 未被赋值，序列化会抛 `UnboundLocalError`。

### 3.4 CommandResult

定义于 `main_source/bedrock_edition/CommandClass/__private.py:150-323`。字段按数据类顺序如下：

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `success` | `bool` | 无 | 命令是否成功 |
| `command` | `str` | 无 | 命令原文（子编译器传入 `parser_result.command`） |
| `output` | `str` | 无 | 人类可读反馈 |
| `context_history` | `List[CommandContext]` | 无 | 执行上下文链 |
| `affected_blocks` | `BlockOP \| None` | `None` | 一次方块改动记录 |
| `affected_entities` | `List[EntityOP]` | `[]` | 可多次追加的实体操作记录 |
| `affected_particle` | `ParticleOP \| None` | `None` | 一次粒子记录 |
| `child_results` | `List[CommandResult]` | `()` | `/execute`、`/function` 等子结果树；**不参与 `serialization()`** |

方法：

| 方法 | 签名 | 返回值 | 说明 |
|---|---|---|---|
| `set_affected_blocks` | `(block_op: Optional[BlockOP])` | `self` | 值为 `None` 时清空；否则 `tuple(block_op)` |
| `set_affected_entities` | `(iterable: Iterable[Entity], op: int = 1, addition_data: list = ())` | `self` | `op` 只能是 1/2/3/4；4（tp）必须给 4 元 `(dimension, x, y, z)`；非 4 不允许额外数据；追加 `(op, list(iterable), *addition_data)` |
| `set_affected_particle` | `(particle_op: Tuple[int, float, float, float])` | `self` | 不做操作码校验 |
| `write_string` | `@staticmethod (buf: BytesIO, s: str)` | `None` | 小端 u32 字节长度 + UTF-8 |
| `write_number` | `@staticmethod (buf: BytesIO, fmt: str, *values)` | `None` | 等价于 `struct.pack("<" + fmt, *values)` |
| `write_block_op` | `@classmethod (buf, block_op)` | `None` | 写 u8 操作码及后续字段，并校验元组长度 |
| `write_entity_op` | `@classmethod (buf, entity_op)` | `None` | 只接受 `Entity` 实例并写 `UniqueID`；未知操作码/长度抛 `ValueError`/`TypeError` |
| `serialization` | `() -> bytes` | 二进制 | 见 3.4.2 |
| `serialization_lightweight` | `() -> dict` | 字典 | 键：`success`、`command`、`output`、`contexts`、`affect_entities`；`affect_entities` 是把所有 EntityOP 里的实体逐一 `repr` 扁平化后的列表；**不含**方块、粒子、子结果 |

#### 3.4.1 操作记录类型

`BlockOP`、`EntityOP`、`ParticleOP` 在 `__private.py:30-48` 以类型别名 + 注释定义（实际运行期是普通 tuple）：

> `BlockOP` 的类型别名本身有一处括号缺失（clone 元组没有在行 33 处闭合，导致 `Tuple[20]`/`Tuple[21]` 被当成 clone 元组的元素类型），类型检查器不会把 structure 操作识别为独立分支；运行期不受影响。见第 5 节。

```text
BlockOP:
  1                 setblock
  2,3,4,5,6         fill: fill-destroy / fill-hollow / fill-keep / fill-outline / fill-replace
  10,11,12,13,14,15 clone: replace/masked/filtered × 普通或 -move
  20                structure_save
  21                structure_load
EntityOP:
  1 none, 2 summon, 3 kill, 4 tp
ParticleOP:
  0 add
```

各元组形状（注释位于 `__private.py:14-48`；写盘逻辑见 `write_block_op`/`write_entity_op`）：

| 操作 | 元组形状 | 说明 |
|---|---|---|
| setblock (1) | `(1, x, y, z, block_index)` | 坐标均为整数方块坐标；`block_index` 是该维度 `Permutations` 调色线下标 |
| fill (2~6) | `(op, x1, y1, z1, x2, y2, z2, block_index, condition_index)` | 区域已排序；`condition_index` 可为 `None` |
| clone (10~15) | `(op, x1, y1, z1, x2, y2, z2, x3, y3, z3, filter_index)` | `(x3,y3,z3)` 为目标起点；`filter_index` 可为 `None` |
| structure_save (20) | `(20, x1, y1, z1, x2, y2, z2, name)` | `name: str` |
| structure_load (21) | `(21, x, y, z, rotate, mirror, name)` | `rotate` 0~3，`mirror` 0~3 |
| entity none/summon/kill (1/2/3) | `(op, [Entity, ...])` | |
| entity tp (4) | `(4, [Entity, ...], dimension, x, y, z)` | |
| particle add (0) | `(0, x, y, z)` | |

#### 3.4.2 实际二进制格式（小端，当前实现）

类文档字符串写的是「版本 2、魔数 `b"CRS2"`、含 child_results 段」，但当前代码实际写出的是 **`b"CRS1"`，且完全不含 child_results**（`__private.py:153-175` 与 `:187`、`:273-305`）。按当前代码逐字节列出如下：

```text
bytes   b"CRS1"                      MAGIC = CommandResult.MAGIC
u8      success                      0/1
string  command                      小端 u32 字节长度 + UTF-8
string  output                       小端 u32 字节长度 + UTF-8
u16     context_history 个数
repeat  CommandContext.serialization()     每项固定 30 字节（无长度前缀）
u8      affected_blocks 是否存在
若存在：
  u8    op (1)
  repeat BlockOP 载荷（op 之后的全部整数）
u8      affected_entities 是否存在（bool(affected_entities)）
若存在：
  u16   条目数
  repeat 每个 EntityOP：
    u8    op (1/2/3/4)
    u32   实体个数
    repeat int64 UniqueID
    若 op==4：u8 dimension + float32 x + float32 y + float32 z
u8      affected_particle 是否存在
若存在：
  u8    op (0=add) + float32 x + float32 y + float32 z
```

`BlockOP` 各操作码的二进制载荷：

```text
1          i32 x, y, z, block_index
2..6       i32 x1, y1, z1, x2, y2, z2, block_index, i32 条件方块下标（None 写 -1）
10..15     i32 x1, y1, z1, x2, y2, z2, x3, y3, z3, i32 过滤方块下标（None 写 -1）
20         i32 x1, y1, z1, x2, y2, z2 + string name
21         i32 x, y, z + u8 rotate + u8 mirror + string name
```

要点：

- 一个 `CommandResult` 最多保存**一个** `affected_blocks`、一个 `affected_particle`，但可以保存**多条** `affected_entities`。
- `affected_entities` 序列化时只写 `Entity.UniqueID`，不写实体类型、位置等；消费方需要另外的实体登记表（调试管理器会把实体详情单独收集，见 `DebugUtility/feedback.py:64-74`）。
- `context_history` 每条无长度前缀，读取方必须按固定布局解析。
- `child_results`、方块/粒子摘要不在 `serialization_lightweight()` 中；调试网页的树形展示使用 `DebugUtility.build_result_nodes` 遍历内存中的 `child_results`（`DebugUtility/feedback.py:16-35`），不是二进制里的字段。

### 3.5 CommandPerProcess 与 Start_Compile

`CommandPerProcess`（`compiler.py:9-65`）：

| 属性 | 类型 | 初始值 | 说明 |
|---|---|---|---|
| `parser_result` | `ParserResult` | 入参 | 原样保存 |
| `positions` | `List[Callable[[CommandContext], Vector3]]` | `[]` | 按出现顺序收集 |
| `rotations` | `List[Callable[[CommandContext], List[float]]]` | `[]` | 同上 |
| `args` | `Dict[str, List[Union[str, int, float]]]` | `{}` | 按 Token 类型分组的参数值 |
| `selectors` | `List[Callable[[CommandContext, MinecraftSimulator], List[Entity]]]` | `[]` | 选择器回调 |
| `json_and_text` | `List[Callable]` | `[]` | rawtext / SelectorMsg / 物品组件（签名不同，见 json 章节） |
| `blocks` | `List[BlockPermutation \| BlockConditionCall]` | `[]` | 普通方块是对象，条件方块是函数 |
| `selectors_token_index` | `List[Tuple[int, int]]` | `[]` | 每个选择器在 Token 列表中的位置 |
| `args_token_index` | `Dict[str, List[Tuple[int, int]]]` | `{}` | 每个参数的起始下标 |

`Start_Compile(_game: MinecraftSimulator, parser_result: ParserResult)` 返回：
- 成功：子编译器返回的 `functools.partial`（可调用对象），约定被以 `(context, game)` 调用；
- 编译失败：`CompileError`（带 `parser_result`）；
- 命令根/注册名不合法：抛 `RuntimeError`。

顶层 `Command` 的映射表（命令名 -> 子编译器类，部分命令按版本给出字典）见 `compiler.py:93-122`；本文不重复每个命令的行为，统一指向 [commands.md](commands.md)。`sub_compiler_*.py` 的每个命令类都实现 `__compiler__(cls, _game, pre_process)`，返回 `functools.partial(cls.run, s=command, ...)`。

### 3.6 坐标与旋转（other.py）

导入：`other.py` 从 `__private` 引入 `CommandContext`、`BlockPermutation`、`Quotation_String_Transfor`、`MinecraftSimulator`、`BlockConditionCall`、`CompileError`；`MathFunction.Vector3`、`MathFunction.Matrix4x4`。

| 函数 | 签名 | 返回 | 说明 |
|---|---|---|---|
| `calc_local` | `(context, offsets: List[float]) -> Vector3` | 世界坐标 | `offsets` 是局部左/上/前；用 `context.rotation` 的 yaw、pitch 构造旋转矩阵后变换局部向量并加到 `context.location`；结果各轴夹在 `[-30000000, 30000000]` |
| `calc_abs_rel` | `(context, components: Tuple[bool, float]) -> Vector3` | 世界坐标 | 每个分量 `(is_relative, value)`；相对量加到 `context.location[i]`；绝对量中 x/z 且值为 `int` 时加 `0.5`，y 不加；结果同样夹紧 |
| `Pos_Compiler` | `(token_cursor) -> Callable[[CommandContext], Vector3]` | `partial` | `Local_Pos` 时消费 3 个 Token，`^` 后数字转 float（缺省 0.0），返回 `partial(calc_local, offsets=...)`；否则消费 3 个 `Absolute_Pos`/`Relative_Pos` Token 并返回 `partial(calc_abs_rel, components=...)` |
| `calc_rotation` | `(context, components) -> List[float]` | `[yaw, pitch]` | 相对量分别加到当前 yaw / pitch；绝对量直接替换；不归一化、不夹紧 |
| `Rotation_Compiler` | `(token_cursor) -> Callable[[CommandContext], List[float]]` | `partial` | 循环读取 2 个 Token；Token 缺失按 `(True, 0.0)`（相对 0）处理；只识别 `Absolute_Rotation` / `Relative_Rotation` |

坐标细节：

- 绝对坐标的 `+0.5` 在 `Pos_Compiler` 内按「Token 值是 Python `int` 且不是 y 轴」完成（`other.py:63-66`）；`calc_abs_rel` 又对 `is_relative=False` 且为 `int` 的 x/z 做一次同样处理（`:28-34`），两处不会重复加，因为前一步的结果已是 float。绝对值写成 `0.0` 这种浮点形式时不会加 `0.5`。
- 局部坐标的基向量由 `MathFunction.Matrix4x4.from_minecraft_rotation(yaw, pitch)` 给出，列分别为 left/up/forward（`main_source/bedrock_edition/math_func.py:149-157`）。
- 预处理只根据**当前位置 Token 的类型**选择局部/非局部分支，之后默认后面两个 Token 类型一致；这是对词法解析的信任。
- 坐标范围限制只在 `calc_local` / `calc_abs_rel` 中实现；选择器的 `x/y/z` 坐标不受这一夹紧逻辑约束。
- 角度没有 `[-180, 180]`/`[-90, 90]` 归一化，绝对朝向可越界。

用法示例（低层函数；需要真实 `context`，这里只示意）：

```python
from main_source.bedrock_edition.CommandClass.other import calc_local

# context 为真实的 CommandContext（例如从已有模拟器的维度和执行者构造）
world_pos = calc_local(context, [1, 0, 2])   # 局部左 1、上 0、前 2
```

### 3.7 方块参数（other.py）

| 函数 | 说明 |
|---|---|
| `_block_state_def(block_id)` | 从 `MCBELab.block.BlockState` 按 id 查 `support_value`；查不到时用 `MCBELab.TransforBlock(block_id)[0]` 规范化后再查；都查不到返回 `(block_id, None)`（即跳过状态校验） |
| `_parse_block_states(token_cursor, block_id)` | 读取 `BlockState` Token，循环解析 `key = value`，支持 `Next_BlockState_Argument` / `End_BlockState_Argument`；key 经 `Quotation_String_Transfor`；值按 Token 类型转 `Bool`（`raw == "true"`）/`Int`/字符串；状态不支持时抛 `CompileError` |
| `Block_Compiler(_game, token_cursor, block_id)` | 跳过方块 Token 本身；若下一 Token 是 `Start_BlockState_Argument` 则解析状态，若是 `Block_Data` 则取整数数据值，否则 `{}`；最终在**编译期**构造并返回 `_game.SimulatorModule.BlockPermutation(block_id, states)`（类型注解写的是 `Callable[[], BlockPermutation]`，但返回的是对象） |
| `Condition_Block_Compiler(_game, token_cursor, block_id)` | 同样解析状态/数据值，先构造 `BlockPermutation` 取出 `name` 与 `states`，再返回 `test_block(permutation) -> bool` 谓词；`Block_Data` 为负数时只比较方块名，不比较状态 |

方块状态语法受解析器版本控制（`package/MCCommandParser/special_match.py:579-611`）：状态列表以 `[` 开始、`]` 结束；`1.20.10` 之前 key/value 之间用 `:`，`>=1.20.10` 用 `=`；值可以是字符串、布尔或整数；多个状态以 `,` 分隔。命令 Token 里 `Block_ID(Condition)` 用于谓词位置（例如 `detect`/`testforblock` 一类命令），`Block_ID` 用于实际创建方块的参数。

状态校验的特殊处理：

- 允许两个写死的「新式」状态名：`minecraft:cardinal_direction` 与 `minecraft:vertical_half`，即使它们不在 `support_value` 中也不会在首个存在性检查处被拒绝（`other.py:129-131`）。
- 代码本意是把它们映射到旧状态再校验（`SpecialStates`：`direction`、`facing_direction`、`top_slot_bit`，见 `other.py:9-11`），但当前分支的 `if/elif/else` 三条路径都会 `raise CompileError`（`other.py:143-152`），详见第 5 节。
- 若方块自身定义中就含同名状态（如注释举出的 `vault`），会走通用校验路径，不受该问题影响。

`Condition_Block_Compiler` 的谓词只检查 `permutation.name` 是否等于编译期解析出的 `BlockPermutation.name`，并把编译期 `_block.states` 逐键与 `permutation.states` 比对；因此带状态的条件通常会要求方块的全部解析状态（含默认值）一致，而不只是用户写出的那几个状态。没有状态参数（或 `Block_Data` 为负）时只比较名称。

数据值路径的已知影响：`Block_Compiler` 与 `Condition_Block_Compiler` 把整型数据值交给 `BlockPermutation`，但 `BlockPermutation.__init__` 在 `states` 为 `int` 时用一个遍历把所有状态重置为该状态的第一个默认值（`main_source/bedrock_edition/GameClass/block.py:222-235`，尤其 227-228 行），会丢弃 `TransforBlock` 按数据值查出的状态。详见第 5 节。

### 3.8 选择器（selector.py）

#### 3.8.1 常量与数据结构

- `Selector_Argument`：解析器支持的全部参数名集合；`Selector_Argument_Single`：编译期检查重复的参数名集合（`selector.py:9-12`）。注意 `m`、`tag`、`name`、`family`、`type` 不在 `Single` 中，它们的重复语义由各自逻辑或后置检查处理。
- `Entity_SlotID`：`slot.weapon.mainhand`、`slot.weapon.offhand`、`slot.armor.head/chest/legs/feet`、`slot.hotbar`、`slot.inventory`；**不包含** `slot.enderchest`、`slot.saddle`、`slot.armor` 等解析器允许的位置（`selector.py:13-14`）。
- `SELECTOR_VAR_MEMEROY`：模块级选择器参数缓存，初始只有 `{0: {"sort": "nearest"}}`（`selector.py:15`）。键是选择器参数 Token 字符串的 `hash` 之和；它不是 LRU，不清理，跨编译/跨游戏实例共享。
- `HasItemCondition`、`HasPropertyCondition`、`SelectorSaveDict`：用于静态描述选择器参数结构的 `TypedDict`（`selector.py:17-72`）。
- `DISTANCE_FUNC`：用 `entity.Pos` 与给定 origin 计算欧氏距离的 lambda（`selector.py:8`）。

`selector_save`（即 `SelectorSaveDict`）的主要键：

| 键 | 写入参数 | 含义 / 结构 |
|---|---|---|
| `pos_x`、`pos_y`、`pos_z` | `x`、`y`、`z` 的绝对形式 | 保存的坐标值（但运行期读取 `x/y/z`，见第 5 节） |
| `relative_x`、`relative_y`、`relative_z` | `x`、`y`、`z` 的 `~` 形式 | 相对偏移 float |
| `dx`、`dy`、`dz` | 同名参数 | AABB 范围 float |
| `rx`、`rxm`、`ry`、`rym` | 同名参数 | 俯仰/水平角上下界 |
| `l`、`lm`、`r`、`rm` | 同名参数 | 等级/距离上下界；负值在编译期报错 |
| `limit`、`sort` | `c`；`c` 为负时 `sort` 变 `farthest` | 结果数量上限与排序方向 |
| `scores_if`、`scores_unless` | `scores` | `List[(目标名, 下限, 上限)]` |
| `m_if`、`m_unless` | `m` | `Set[str]` 游戏模式 |
| `tag_if`、`tag_unless`、`name_if`、`name_unless`、`type_if`、`type_unless`、`family_if`、`family_unless` | 同名参数 | 正选/反选集合；`tag` 空值用空字符串标记「无标签」条件 |
| `hasitem` | `hasitem` | `List[HasItemCondition]` |
| `permission_test` | `haspermission` | `Dict[权限名, "enabled"/"disabled"]` |
| `has_property` | `has_property` | `List[HasPropertyCondition]` |

#### 3.8.2 选择器与参数语法（以解析器为准）

解析器树在 `package/MCCommandParser/special_match.py:421-572` 定义，编译期再在此基础上做语义检查。支持的写法：

- 选择器：`@p`、`@a`、`@r`、`@s`、`@e`、`@n`、`@initiator`；以及不带 `@` 的玩家名（`Player_Name`）。参数放在 `[...]` 中，以 `,` 分隔。
- 玩家名、`name`、`tag`、`family`、`type` 等的值可以是裸字符串或带引号字符串；`type` 会补全 `minecraft:` 前缀并校验存在于 `GameSource.ENTITY`。
- `type=minecraft:villager` 在编译时会被改写成 `minecraft:villager_v2`（`selector.py:581`）。
- 允许 `!` 反选：`type`/`tag`/`name`/`family`/`m` 以及范围参数；`scores` 使用 `目标名=范围`，范围支持 `a..b`、`a..`、`..b`、单值和前置 `!`。
- `haspermission={权限=enabled|disabled, ...}`；权限名必须在 `Constants.INPUT_PERMISSION` 中。
- `hasitem` 支持单对象 `{...}` 和列表 `[{...}, {...}]`；对象字段：`item`（必需，校验存在于 `GameSource.ITEM`）、`data`（0~32767）、`quantity`（范围，默认 `(True,1,131072)`）、`location`（槽位名枚举）、`slot`（范围）。有 `slot` 但没有 `location` 会在编译期报错（`selector.py:437-439`）。
- `has_property={...}` 自版本 `1.20.70` 起可用（解析器 `set_version(1,20,70,"min")`）；支持存在性写法 `property=名称`、`property=!名称` 和值测试写法 `名称=true|false|浮点数|范围|带引号字符串`。
- 参数顺序不限；`@initiator` 在编译器中直接返回运行期函数，不读取方括号参数（解析器允许它后接参数，但当前实现不会解析这些参数）。

#### 3.8.3 选择器编译函数

| 函数 | 签名 | 说明 |
|---|---|---|
| `minecraft_ID_transfor(s)` | `str -> str` | 没有 `:` 时补 `minecraft:` |
| `Quotation_String_transfor_2(s)` | `str -> str` | 仅去掉首尾引号，不处理转义 |
| `Selector_Compiler(_game, token_cursor)` | 返回 `partial`（或 `RunTime_Selector_Initiator` 裸函数） | 解析 `@...` 或玩家名；`@p/@a/@r/@s/@e/@n/@initiator` 选择对应运行期函数；玩家名走 `RunTime_Selector_Name` |
| `Selector_Save_Set(_game, selector_save, token_cursor, selector_argument)` | `None` | 按参数名从游标读取值并写入 `selector_save`；期间做类型/存在性/范围校验 |
| `HasItem_Complier(_game, token_cursor)` | `List[dict]` | 解析一个或多个 hasitem 条件（函数名拼写如此） |
| `Range_Complier(token_cursor)` | `Tuple[bool, int, int]` | 解析可选 `!` + 范围；返回第一项表示「正向（True）/反向（False）」而非字面意义的 not |
| `apply_selector_position(context_location, selector_save)` | `List[np.float32]` | 应用 x/y/z 或相对偏移得到选择原点；当前存在键名不一致问题 |
| `RunTime_Selector_Entity` / `_Player` / `_All_Player` / `_Random` / `_Self` / `_Name` / `_Initiator` | `(context, game, ...)` | 运行期匹配函数，见下表 |
| `Selector_Condition_Test` | `(context, game, origin, selector_var, entity, is_alive=True) -> bool` | 所有运行期选择器共用的个体过滤函数 |
| `get_all_passengers(entity)` | `List[Entity]` | 展开乘客；跳过 `Player`，用 `visited` 去重 |
| `test_tools` | 静态方法集合 | `scores_test_if`、`scores_test_unless`、`name_test` |

运行期匹配函数：

| 函数 | 使用的候选实体 | 默认结果 |
|---|---|---|
| `RunTime_Selector_Entity`（`@e`；`@n` 为其别名并预设 `limit=1`） | `OnlinePlayer` + 其乘客；随后遍历**所有维度**的 `EntityCache` 与 `UnloadChunkEntityCache` 及这些实体的乘客（不跳过玩家，无全局去重） | 按距离排序，默认不限数量 |
| `RunTime_Selector_Player`（`@p`） | 仅 `OnlinePlayer` | `limit` 默认 1，过滤时 `is_alive=True`，按距离排序 |
| `RunTime_Selector_All_Player`（`@a`） | 仅 `OnlinePlayer` | 默认不限数量，`is_alive=False` |
| `RunTime_Selector_Random`（`@r`） | 若没有 `type` 条件、或 `type_if` 只含玩家，则只用 `OnlinePlayer`；否则收集 OnlinePlayer 的乘客与全部维度实体（规则同 `@e`） | `limit` 默认 1，`random.shuffle` 后截取；按 `c` 的符号可禁用负值 |
| `RunTime_Selector_Self`（`@s`） | `context.executer`（仅当它是 `Entity`） | 通过 `Selector_Condition_Test(..., is_alive=False)` 才返回 |
| `RunTime_Selector_Name`（玩家名） | `OnlinePlayer` 中 `CustomName` 精确相等的玩家；取第一个做死亡检查 | 不处理方括号参数 |
| `RunTime_Selector_Initiator`（`@initiator`） | 无 | 恒返回 `[]` |

`Selector_Condition_Test` 的检查顺序与语义（`selector.py:116-289`）：

1. `entity.IsValid` 必须为真；若 `is_alive` 且存在 `EntityHealthComponent`，要求 `CurrentValue > 0`。
2. `type_if/types_unless`：`Identifier` 必须不在反选集合、在正选集合中。
3. `name_if/name_unless`：`test_tools.name_test` 用 `CustomName` 的小写匹配；没有自定义名时退回到实体翻译名；编译期 `name` 值也被小写化。
4. `rx/rxm/ry/rym`：实体 `Rotation[1]`（pitch）与 `[0]`（yaw）直接做上下界比较，没有角度环绕。
5. `l/lm/m_if/m_unless`：非 `Player` 或条件不满足即失败；`m` 通过 `GameMode.match_mode` 对一组模式进行匹配。
6. `tag_if/tag_unless`：正选要求集合是实体 `Tags` 的子集；反选要求交集为空；空字符串表示「无标签」的正/反条件。
7. `family_if/family_unless`：从 `EntityTypeFamilyComponent.Family` 取家族集合，同样的子集/交集判断。
8. `scores_if/scores_unless`：通过 `game.MinecraftWorld.Scoreboard` 查询；计分板目标不存在时 `scores_if` 失败、`scores_unless` 成功；`scores_unless` 只要任何一项满足就排除实体。
9. `permission_test`：非 `Player` 直接失败；逐项比较 `InputPermission.get_permission(权限)` 与期望值（当前比较字符串写错，见第 5 节）。
10. `r/rm`：先要求实体 `Dimension is context.dimension`，再比较距离。
11. `hasitem`：遍历槽位或默认槽位集合收集物品；检查物品 ID、数据值/耐久伤害、数量范围。
12. `dx/dy/dz`：要求实体 `Dimension is context.dimension`；以选择原点和实体 AABB（由 `EntityAABBComponent`、`EntityScaleComponent` 计算）做体积相交判断。
13. `has_property`：读取 `EntityPropertyComponent.Properties`；存在性条件或值/范围测试。

选择器缓存：`Selector_Compiler` 先扫描参数区间，按所有 Token 字符串的 `hash` 求和得到 `check_sum`；命中 `SELECTOR_VAR_MEMEROY` 就直接复用同一个 `selector_save`，跳过参数解析与后置校验；没有参数的选择器使用 `check_sum = 0` 的条目（`selector.py:659-670`）。后置校验（`selector.py:688-713`）包括：`r/rm` 与 `l/lm` 的大小关系、`@r` 负 `c`、`@p/@a` 的类型条件、`name/type/m` 的重复与正反混用检查、参数重复计数等。

`is_*` 判定函数：

| 函数 | 作用 |
|---|---|
| `is_player_only_selector(selector_partial)` | 判断编译产物是否只会匹配玩家；当传入的是 partial 且 `func` 为 `@p`、`@a`、玩家名、`@s` 时返回真；对 `@e`/`@r` 根据 `type_if` 是否含 `minecraft:player` 判断（`@r` 没有 `type_if` 时直接视为玩家，**没有检查 `type_unless`**）；函数里也列出了 `RunTime_Selector_Initiator`，但 `@initiator` 实际不是 partial，见第 5 节 |
| `is_npc_only_selector(selector_partial)` | 对 `@s` 恒真；对 `@e`/`@r` 检查 `type_if` 是否含 `minecraft:npc` |
| `is_single_entity_selector(selector_partial)` | 判断是否至多一个结果：`@initiator`、`@s`、玩家名、未给 limit 的 `@r`/`@p` 为真；否则看 `limit == 1` |

这些函数被大量子编译器用来做目标数量/类型约束（例如 `give` 要求玩家、`teleport` 某些形式要求单个实体）。注意它们要求传入 `functools.partial`；`@initiator` 不是 partial（`selector.py:656`），前两个函数会在取 `.func` 时失败。

### 3.9 JSON 文本与物品组件（json_text.py）

#### 3.9.1 模块结构

`json_text.py` 在导入时创建一个独立的选择器解析器：

```python
selector_tree = MCCommandParser.SpecialMatch.Command_Root().add_leaves(
    *MCCommandParser.SpecialMatch.BE_Selector_Tree(MCCommandParser.BaseMatch.END_NODE))
Parser = MCCommandParser.ParserSystem.Command_Parser(selector_tree)
```

它用于把 rawtext 中的选择器字符串、`score.name` 选择器、选择器消息片段解析成 Token 流，再交给 `Selector_Compiler`。

| 函数 | 签名 | 返回值 / 说明 |
|---|---|---|
| `ItemComponent_Applier` | `(item_stack, item_component: dict) -> ItemStack` | 就地设置物品属性并返回同一个对象 |
| `ItemComponent_Compiler` | `(_game, token_cursor)` | 读到 `All_Json_End` 后 `json.loads`，校验组件名和结构，返回 `functools.partial(ItemComponent_Applier, item_component=...)`；运行期由调用方以 `comp(item)` 使用 |
| `Rawtext_Compiler` | `(_game, token_cursor)` | 读到 `All_Json_End` 后 `json.loads`，调用 `Rawtext_Analysis` 编译内嵌选择器，返回 `functools.partial(RunTime_Rawtext, rawtext_json=...)` |
| `Rawtext_Analysis` | `(_game, rawtext_json, token_range, path="root") -> None` | 递归校验/编译 rawtext；原地把 `selector` 字符串替换为编译后的回调 |
| `RunTime_Rawtext` | `(context, _game, rawtext_json) -> str` | 拼接 `RunTime_Analysis` 得到的文本片段 |
| `RunTime_Analysis` | `(context, _game, rawtext_json) -> List[str]` | 逐元素求值 text/selector/score/translate |
| `SelectorMsg_Compiler` | `(_game, token_cursor)` | 读取一个 `SelectorMsg` Token，用 `split_by_selectors` 切分后编译其中选择器，返回 `RunTime_SelectorMsg` 的 partial |
| `split_by_selectors` | `(s: str) -> List[str]` | 识别 `@` 后跟 `a/e/p/r/s` 的片段（支持方括号与引号感知），其余为字符串 |
| `RunTime_SelectorMsg` | `(context, _game, msg: list) -> str` | 逐片段求值；回调片段替换为匹配实体 `__str__` 的逗号连接，空结果变空串 |

#### 3.9.2 rawtext 支持范围（以现有代码为准）

`Rawtext_Analysis` 要求顶层对象含 `"rawtext"`，且其值是列表；列表每个元素必须包含以下**之一**：

| 元素键 | 值要求 | 运行期行为 |
|---|---|---|
| `text` | 字符串 | 直接追加 |
| `selector` | 字符串 | 用上文 `Parser` 解析，编译为选择器回调；运行期用 `Selector_Compiler` 的结果匹配实体，并按 `", ".join(e.__str__())` 追加 |
| `score` | 对象，必须含 `objective` 与 `name`，两者初始都必须是字符串 | 通过计分板取分数；`name` 为普通字符串时按假玩家（`ScoreboardIdentity.TypeFakePlayer`）查询；`name` 以 `@` 开头时会再编译成选择器并取所有匹配实体的分数，以逗号连接 |
| `translate` | 字符串，可选 `with` | 见下 |

`translate` 的 `with` 支持两种形态：`dict`（递归调用 `Rawtext_Analysis`，仍需带 `rawtext`）或 `list`（列表项必须全部是字符串）。占位符只处理两种写法：

- `%%s`：按 `with` 结果顺序依次替换，指针递增。
- `%%数字`：正则 `%%(\d+)`；替换索引为「已消费的 `%%s` 个数 + 数字 - 1」（`json_text.py:139-145`），如果混用两种写法，数字占位符的编号会受到前面 `%%s` 数量的影响。

示例（仅示意支持的结构）：

```json
{
  "rawtext": [
    {"text": "Hello "},
    {"selector": "@p"},
    {"score": {"objective": "kills", "name": "@p"}},
    {"translate": "%%s killed %%1", "with": ["Steve", "Zombie"]}
  ]
}
```

明确**未实现**的部分：

- 代码没有处理 `clickEvent`、`hoverEvent`、`color`、`bold`/`italic`/`underlined`、`extra`、`font`、`insertion` 等字段；也没有点击/悬停事件解析。
- 若某个元素**只**包含这些未实现字段而没有 `text`/`selector`/`score`/`translate`，会在编译期落到 `Rawtext_Analysis` 的末尾抛出 `CompileError("...需要提供有效的组件信息")`（`json_text.py:209`）；如果同时带有已实现字段，未实现字段会被安静忽略。
- `with` 列表不支持嵌套对象；`translate` 只识别 `%%s`/`%%数字`，不识别的占位符原样保留。
- rawtext 内嵌选择器支持解析器允许的完整选择器语法，但由于走同一套 `Selector_Compiler`，同样受第 5 节的选择器问题影响。

`SelectorMsg`（如 `tell`/`say` 一类消息参数）不走 rawtext，而是把整段消息按选择器切分；`split_by_selectors` 只识别 `@a`、`@e`、`@p`、`@r`、`@s`，所以 `@n`、`@initiator` 在这类消息里不会被当作选择器，会保留为普通文本（见第 5 节）。

#### 3.9.3 物品组件 JSON

`ItemComponent_Compiler` 允许的键（`json_text.py:31-68`）：

| 组件 | 值要求 | 应用效果 |
|---|---|---|
| `minecraft:keep_on_death` | 必须为 `{}`（字典且长度 0） | `ItemStack.KeepOnDeath = True` |
| `minecraft:can_destroy` | 仅一个键 `blocks`，值为字符串列表；每项补 `minecraft:` 前缀并校验存在于 `GameSource.BLOCK` | `ItemStack.CanDestroy = 补全后的列表` |
| `minecraft:can_place_on` | 同上，键为 `blocks` | `ItemStack.CanPlaceOn = 补全后的列表` |
| `minecraft:item_lock` | 仅一个键 `mode`，值为 `lock_in_inventory` 或 `lock_in_slot` | `LockMode = "inventory"` 或 `"slot"` |

未知组件键会抛 `CompileError("不存在的物品组件：...")`。多个组件键可以同时出现，应用顺序按 `ItemComponent_Applier` 中的判断顺序执行；`ItemComponent_Applier` 只修改传入的物品对象，在 `give`、`replaceitem` 等命令中由 `comp_applier(item)` 显式调用。

注意：`ItemComponent_Compiler` 和 `Rawtext_Compiler` 对 JSON 的 `json.loads` 没有异常包装，非法 JSON 抛的是 `json.JSONDecodeError`，不会变成 `CompileError`（见第 5 节）。

## 4. API 调用方法

### 4.1 推荐导入路径

```python
# 对外（包顶层实际导出的符号）
from main_source.bedrock_edition import CommandClass
# CommandClass.CompileError
# CommandClass.CommandContext
# CommandClass.CommandResult
# CommandClass.CommandRuntimeError
# CommandClass.MCCommandCall
# CommandClass.Start_Compile

# 模拟器与解析器（通常通过已有的 simulator 对象使用）
from main_source.bedrock_edition import MCCommandParser
```

内部实现的导入方式（不推荐用于外部稳定 API）：

```python
from main_source.bedrock_edition.CommandClass.selector import (
    Selector_Compiler, is_player_only_selector, is_single_entity_selector,
)
from main_source.bedrock_edition.CommandClass.other import (
    Pos_Compiler, Rotation_Compiler, Block_Compiler, Condition_Block_Compiler,
)
from main_source.bedrock_edition.CommandClass.json_text import (
    Rawtext_Compiler, ItemComponent_Compiler, SelectorMsg_Compiler,
)
from main_source.bedrock_edition.CommandClass.compiler import CommandPerProcess
```

### 4.2 通过 CommandManager 执行命令（推荐）

以下示例对应真实调用点 `thread.py:984`、`thread.py:1245-1258`、`thread.py:1052-1055` 的写法。`sim` 必须是已经创建好的 `MinecraftSimulator`，并已加载世界/命令源；不加载真实存档时示例不可直接运行。

```python
from main_source.bedrock_edition import CommandClass, GameClass

# MinecraftSimulator 持有 CommandManager、DimensionManager、OnlinePlayer 等
sim = ...  # 真实 MinecraftSimulator 实例
overworld = sim.DimensionManager.get_dimension("overworld")
context = CommandClass.CommandContext("Server", overworld, [0, 0, 0], [0, 0])

result = sim.CommandManager.run_command(context, "summon minecraft:zombie ~ ~ ~", sim.GameVersion)
if isinstance(result, CommandClass.CommandResult):
    print(result.success, result.output)
elif isinstance(result, CommandClass.CompileError):
    print("编译错误:", result)               # __str__ 已包含 Token 区间
else:
    # CommandManager 在语法错误时返回 ParserResult
    print("语法错误:", result.error)
```

`CommandManager.run_command` 的实际行为（`thread.py:1245-1258`）：

- 空白命令返回 `None`；
- 从 `CompileData` 取缓存，命中失败时调用 `compile`；
- 若缓存/编译结果不是 callable（`ParserResult` 或 `CompileError`），原样返回；
- 否则调用 `callback(context, self.Simulator)`，捕获取消任何异常并抛 `RuntimeError("Command run faild", callback, command) from e`；
- 返回值类型：`CommandResult | CompileError | ParserResult | None`（成功路径下固定为 `CommandResult`；回调内部若返回错误对象，这里不会过滤）。

调试终端的管理器入口使用不同包装：`Terminal_Compiler` 返回 `None`、`ParserResult` 或回调；`TerminalManager.run_command` 最终调用 `call_obj(self.DefaultContext, self.MainThread)`（`thread.py:1049-1055`）。

### 4.3 手动解析 + 编译

```python
from main_source.bedrock_edition import MCCommandParser, CommandClass
from main_source.bedrock_edition.CommandClass import Start_Compile

parser_result = MCCommandParser.Start_Tokenizer_V2("testfor @e[type=zombie]", sim.GameVersion)
if not parser_result.success:
    raise RuntimeError("语法错误: %s" % (parser_result.error,))

call_obj = Start_Compile(sim, parser_result)
if isinstance(call_obj, CommandClass.CompileError):
    print("编译失败:", call_obj)
else:
    result = call_obj(context, sim)          # 注意顺序：(context, game)
    print(result.success, result.output)
```

注意这里没有使用 `CommandManager` 的缓存与异常包装，因此运行期异常会直接冒出来；编译错误仍以返回值形式出现。

### 4.4 读取与序列化结果

```python
def describe(result: CommandClass.CommandResult) -> None:
    print(result.command, result.success, result.output)
    for context in result.context_history:
        print(context.serialization_lightweight())
    if result.affected_blocks is not None:
        print("block op:", result.affected_blocks[0])
    for op in result.affected_entities:
        print("entity op:", op[0], len(op[1]))
    if result.affected_particle is not None:
        print("particle:", result.affected_particle)

    raw = result.serialization()             # b"CRS1" 开头
    light = result.serialization_lightweight()
```

`CommandResult` 是可变的普通数据类；子编译器常用链式调用：

```python
result = CommandResult(True, s, "ok", [context])
result.set_affected_entities(entity_list)        # op=1 (none)
result.set_affected_blocks(block_op)             # block_op 为 BlockOP 元组
result.set_affected_particle((0, x, y, z))
```

### 4.5 参数、返回值与异常约定

| 接口 | 输入 | 成功返回 | 失败形态 |
|---|---|---|---|
| `MCCommandParser.Start_Tokenizer_V2(command, version)` | 命令文本、版本元组 | `ParserResult.success == True` | `ParserResult.success == False`，读取 `.error` |
| `Start_Compile(sim, parser_result)` | 已解析结果 | `functools.partial` | `CompileError` 返回值；命令根/命令名不合法抛 `RuntimeError` |
| 编译后的回调 | `(context, sim)` | `CommandResult` | 运行期异常由调用方处理；`CommandManager` 会包装为 `RuntimeError` |
| `CommandResult.serialization()` | 无 | `bytes`（`CRS1` 格式） | 未知 BlockOP/EntityOP 操作码、字段数不符、非 `Entity` 元素抛 `ValueError`/`TypeError` |
| `CommandContext.serialization()` | 无 | 30 字节 | `executer` 不是 `Entity`/`"Server"`/`"CommandBlock"` 时可能 `UnboundLocalError` |
| 选择器/坐标回调（内部） | `(context, game)` 或 `(context)` | 实体列表 / `Vector3` / `[yaw,pitch]` | 编译期 `CompileError`；运行期问题见第 5 节 |

### 4.6 常见坑

1. **回调顺序**：`callback(context, game)`，不是类型别名写成 `(game, context)` 的顺序。
2. **`CompileError` 默认是返回值**：`Start_Compile` 与 `CommandManager.compile` 都返回它；只有 `CommandManager.run_command` 里的运行期异常才以异常抛出。判断返回值时要用 `isinstance(result, CommandClass.CompileError)`，而不是只捕获异常。
3. **不要把 `ParserResult` 当回调调用**：`CommandManager.compile` 在语法错误时返回 `ParserResult`；`run_command` 会原样返回，`Start_Compile` 则只接受已成功的解析结果。
4. **服务器执行者的 `@s` 为空**：`CommandContext("Server", ...)` 的 `executer` 不是 `Entity`，`@s` 选择器返回空列表；`give` 等要求玩家的命令因此不会成功。
5. **选择器的 `x/y/z` 绝对坐标当前会出错**：编译期存的是 `pos_x` 等键，运行期读取的是 `x` 等键（详见第 5 节）。
6. **`@e` 的维度限制**：只有带 `r/rm` 或 `dx/dy/dz` 时才会比较维度；不带这些参数可能跨维度选到实体。
7. **选择器缓存是全局的**：`SELECTOR_VAR_MEMEROY` 不会清理，且命中后跳过参数校验；如果运行期触发了缓存命中但参数结构有过异常，行为将复用第一次编译的结果。
8. **rawtext 不是通用 JSON 文本**：只支持 `text/selector/score/translate`；`clickEvent`/`hoverEvent` 等没有实现；`translate` 占位符只支持 `%%s`/`%%数字`。
9. **`CommandResult.child_results` 不在二进制里**：需要子结果树请使用内存对象与 `DebugUtility.build_result_nodes`，不要指望 `serialization()` 带回子结果。
10. **坐标/角度夹紧**：位置被夹到 ±30000000；旋转不归一化；选择器坐标也不受位置夹紧。
11. **方块状态的两种写法受版本控制**：解析器在 `1.20.10` 前后接受不同的分隔符；并且两个新式状态名当前会在校验分支抛错。
12. **数据值路径**：给方块参数传整数数据值时，最终状态可能被 `BlockPermutation` 重置为默认值（见第 5 节）。

