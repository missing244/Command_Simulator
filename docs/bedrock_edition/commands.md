# Bedrock 命令编译器（CommandClass.sub_compiler_0 ~ 3）参考

> 所属：`main_source/bedrock_edition/CommandClass/`；文档范围：`sub_compiler_0.py`（794 行）、`sub_compiler_1.py`（1185 行）、`sub_compiler_2.py`（1779 行）、`sub_compiler_3.py`（1180 行）。编译入口与命令映射见同目录 `compiler.py`；选择器、JSON 文本、坐标/旋转/方块条件的编译在 `selector.py`、`json_text.py`、`other.py`（另行文档）。

## 1. 功能概述

这四个文件实现 Bedrock 命令的“编译器 + 运行时”：每条命令对应一个类，类的 `__compiler__(cls, _game, pre_process)` 负责在**编译期**校验参数并返回一个可调用对象（通常是 `functools.partial` 绑定的运行期方法），运行期由 `CommandManager.run_command` 以 `callback(context, game)` 调用，返回 `CommandResult`。命令的具体语法树、版本门槛与分词在 `package/MCCommandParser/command_tree.py` 中定义；本模块只消费已分词的 `ParserResult` 与 `CommandPerProcess` 预处理结果。

职责与依赖：

- **解析与编译**：`MCCommandParser.Start_Tokenizer_V2(command, version)` → `ParserResult` → `CommandClass.Start_Compile(game, parser_result)`。`CommandPerProcess` 先把 token 顺序编译成选择器、坐标、旋转、方块条件、JSON 文本等函数对象，再交给命令类。
- **运行期对象**：`_game` 即 `GameClass.thread.MinecraftSimulator`，提供 `DimensionManager`、`MinecraftWorld`（含 `Scoreboard`、`GameRule`、`MobEvents`、`WeatherType`、`Music`、`SpawnLocation`）、`GameSource` 注册表（`ENTITY`、`ITEM`、`BLOCK`、`SOUND`、`FOG`、`LOOT_TABLE`、`MCFUNCTIONS` 等）、`StructureManage`、`FunctionScheduled`、`LootManager`、`CommandManager`。
- **命令映射**：`compiler.py` 的 `Command_Compiler_Mapping` 把命令根 token 映射到实现类（或“版本 → 实现类”的字典），并统一做版本选择。
- **与其它模块**：`selector.py` 负责选择器函子及 `is_player_only_selector` / `is_single_entity_selector` / `is_npc_only_selector` 判断；`other.py` 负责 `Pos_Compiler` / `Rotation_Compiler` / `Block_Compiler` / `Condition_Block_Compiler`；`json_text.py` 负责 `Rawtext_Compiler` / `ItemComponent_Compiler` / `SelectorMsg_Compiler`。

典型调用链：

```
命令文本
 → CommandManager.compile(command, version)              # GameClass/thread.py
 → MCCommandParser.Start_Tokenizer_V2 → ParserResult
 → CommandClass.Start_Compile(game, parser_result)
 → Class.__compiler__(game, pre_process) → functools.partial
 → CommandManager.CompileData[(command, version)] 缓存
 → partial(context, game) → CommandResult
```

`function` 命令不直接执行文本，而是执行 `#reload` 时由 `DebugUtility.terminal.Function_Checker` 预先编译好的命令对象列表。

## 2. 代码结构

### 2.1 文件与类目录

| 文件 | 类 / 函数 | 一句话说明 |
| --- | --- | --- |
| `sub_compiler_0.py` | `function` | `/function`，含函数栈、`functioncommandlimit`、`execute ... function` 展开 |
| | `execute_1_19` | 旧语法 execute（隐含 run 的尾随命令、detect） |
| | `execute_1_19_50` | 1.19.50+ 子命令链 execute（as/at/positioned/…/if/unless/run） |
| `sub_compiler_1.py` | `__block_op_index__` | 方块谓词 → 调色板下标（供 `affected_blocks`） |
| | `ability` `aimassist` `alwaysday` `camera` `camerashake` `controlscheme` | 玩家能力、视角与输入类命令 |
| | `clear` `clearspawnpoint` `clone` `damage` `daylock` `dialogue` `difficulty` `effect` `enchant` `event` `fill` `fog` `gamemode` `gamerule` `give` | 清背包、世界/方块、实体状态、物品等 |
| `sub_compiler_2.py` | `hud` `inputpermission` `kick` `kill` `list_command` `locate` `loot` `me` `mobevent` `music` `particle` `place` `playanimation` `playsound` `replaceitem` `recipe` `ride` `schedule` `scoreboard` `setblock` `setworldspawn` `spawnpoint` `spreadplayers` | 界面、实体与物品、计分板、方块、世界、调度等 |
| `sub_compiler_3.py` | `__facing_rotation__` `__facing_angle__` | facing 参数解析工具 |
| | `scriptevent` `structure` `stopsound` `summon_1_0_0` `summon_1_70_0` `tag` `teleport` `tellraw` `testfor` `testforblock` `testforblocks` `tickingarea` `time` `titleraw` `toggledownfall` `tell` `volumearea` `weather` `xp` | 其余命令、结构、时间、消息、经验等 |
| `compiler.py` | `CommandPerProcess`、`Start_Compile`、`Command_Compiler_Mapping` | 预处理、统一编译入口、版本选择 |
| `__private.py` | `CompileError`、`CommandContext`、`CommandResult`、`Quotation_String_Transfor` | 共享数据结构与工具 |

> 注意模块别名拼写：`compiler.py` 用 `SubComplier0` ~ `SubComplier3`（少一个 `i`）导入四个模块，但类本身是 `sub_compiler_N`。对外使用时建议直接 `from ...CommandClass import sub_compiler_1`。

### 2.2 编译与运行时契约

- `__compiler__` 是类方法，签名固定为 `(cls, _game, pre_process)`；返回值通常是一个绑定好参数的 `functools.partial`，例如 `functools.partial(cls.run, s=command, name=name)`。运行期方法签名统一为 `(context, game, s, ...)`，其中 `s` 及解析好的函子被绑定为关键字参数。
- 实际运行期调用是 `callback(context, game)`（`CommandManager.run_command`，`GameClass/thread.py:1245-1258`）或 `sub_callback(run_context, game)`（execute/function 内）。因此 `context`、`game` 是**前两个位置参数**，不要写成 `(game, context)`。
- 编译期以 `CompileError(message, start_index, end_index)` 报错；`Start_Compile` 捕获后把 `parser_result` 挂到异常上并返回异常对象，`CommandManager` 将其缓存到 `CompileErrorData`。所以调用方拿到的可能是 `CompileError` 而不是可调用对象。**`CompileError` 的 `start_index`/`end_index` 没有默认值**，只传 message 会先触发 `TypeError`（详见第 8 节）。
- 语法错误由解析器返回 `ParserResult`（`success=False`）；根 token 不是 `Command` 或命令未注册时 `Start_Compile` 抛 `RuntimeError`。
- 命令内部的参数访问采用“按 token 类型取值、按出现顺序取用”的模式：`pre_process.args["Item_Type"][0]`、`pre_process.positions[0]`、`pre_process.blocks[1]` 等；某个 token 类型第一次出现的位置决定它属于哪个参数。
- 版本选择在 `Start_Compile` 内完成（`compiler.py:75-80`）：映射值若为字典，则按字典迭代顺序遍历所有 `version <= parser_result.version` 的项并覆盖，最终取满足条件的最大版本。当前 `execute`、`summon` 使用这种字典，且键按升序插入（`compiler.py:112`、`:120`）。
- 编译结果按 `(command, version)` 缓存在 `CommandManager.CompileData`；`#reload` 只清空并重编译 `GameSource.MCFUNCTIONS` 和命令方块，不会清空这个缓存（`DebugUtility/terminal.py:106-132`，`GameClass/thread.py:1226-1243`）。

#### 2.2.1 编译期校验速查

这些校验都发生在 `__compiler__` 调用期间（因此也发生在 `CommandManager.compile` 的缓存之前）。未通过时一般抛出 `CompileError`，位置参数指向对应 token 区间。

| 校验类别 | 涉及命令（类） | 规则 / 典型消息 |
| --- | --- | --- |
| 玩家专用选择器 | `ability`、`aimassist`、`camera`、`camerashake`（给了选择器时）、`clear`（给了选择器时）、`clearspawnpoint`（给了选择器时）、`controlscheme`、`dialogue`（玩家参数）、`enchant`、`fog`、`gamemode`（给了选择器时）、`give`、`hud`、`inputpermission`、`kick`、`loot`（give 目标）、`playsound`（给了选择器时）、`recipe`、`spawnpoint`（给了选择器时）、`stopsound`、`tell`、`tellraw`、`titleraw`、`xp`（给了选择器时） | 调用 `selector.py:is_player_only_selector`，失败抛“选择器是非玩家类型”。`@p`/`@a`/`@s`/`@r`、玩家名、`@e[type=minecraft:player]` 视为玩家专用；`@e`、`@e[type=!minecraft:player]` 等不是。 |
| 单目标选择器 | `camera`（`target_entity`/`attach`/`set` 的第二个选择器）、`damage` 的 `entity` 来源、`dialogue` 的 NPC、`loot` 的 `kill` 来源、`ride` 的坐骑（及 `teleport_ride` 的乘客）、`summon_1_70_0` 的 `facing entity`、`teleport` 的 `facing entity`、`execute_1_19_50` 的 `if/unless score` 目标 | 失败抛“选择器是非单目标类型”；`execute` 的计分条件使用专用消息“execute ... score 的目标选择器必须是单目标类型”。 |
| NPC 专用 | `dialogue` 的 NPC 参数 | 调用 `is_npc_only_selector`，失败抛“选择器是非NPC类型”。注意 `selector.py:755` 把 `@s` 直接视为 NPC，编译期不会校验执行者实际类型，运行期再按 `Identifier == "minecraft:npc"` 过滤。 |
| 实体定义 | `summon_1_0_0`、`summon_1_70_0`、`ride` 的 `summon_rider`/`summon_ride` | 实体 ID 缺少 `minecraft:` 时补前缀；必须在 `GameSource.ENTITY` 中，否则“不存在的实体ID”；`description.is_summonable` 为假时“不能被召唤的实体ID”。 |
| 物品定义 | `give`、`clear`（给了物品 ID 时）、`replaceitem` | 通过 `ItemStack(id).Identifier` 归一化后必须在 `GameSource.ITEM`，否则“不存在的物品ID”。`clear` 对空物品 ID 跳过校验。 |
| 方块定义 | 所有携带 `Block_ID`/`Block_ID(Condition)` token 的命令 | `CommandPerProcess` 在预处理阶段用 `Block_Compiler` 查 `GameSource.BLOCK`，未知 ID 抛“不存在的方块 ID”；条件方块用 `Condition_Block_Compiler` 生成谓词。 |
| 声音与音乐 | `music`、`playsound`、`stopsound` | 必须在 `GameSource.SOUND`；`music` 还要求曲目 ID 以 `record.` 或 `music.game.` 开头；`stopsound` 的声音 ID 可省略。 |
| 其它资源注册表 | `fog`→`FOG`、`particle` 与 `music`→`PARTICLE`/`SOUND`、`playanimation`→`ANIMATION`、`recipe`→`RECIPE`、`loot`→`LOOT_TABLE`、`dialogue`→`DIALOGUES`、`place`→`TEMPLATE_STRUCTURE`/`TEMPLATE_POOL`/`FEATURE`/`FEATURE_RULE`、`function` 与 `schedule`→`MCFUNCTIONS` | 各自校验存在性；`place` 在空结构/拼图池注册表下也会报错（见第 8 节第 8 条）；`place` 的 `feature`/`featurerule` 使用内置注册表。 |
| 数值与范围 | `fill`/`clone`/`testforblocks` 的体积、`structure` 的 `MAX_SIZE`、`spreadplayers` 的 `distance < range`、`effect` 的秒数/增幅器、`enchant` 等级、`gamerule` 的类型与范围、`scoreboard` 的随机/测试上下界、`xp` 的数量、`clear` 的数据值/最大清除数、`give`/`replaceitem` 的数量与数据值 | 一部分由解析树的 `Int`/`Float` 的 `min_value`/`max_value` 约束（语法错误），一部分在 `__compiler__` 中检查并抛 `CompileError`。例如 `spreadplayers` 抛“散播距离必须小于区域范围”，`scoreboard` 抛“随机数下限值必须小于上限值”“比较下限值不能大于上限值”。 |
| 特殊布尔写法 | 各命令的 `true/false` 参数 | 编译器直接用 `args["X"][0] == "true"` 转成 Python bool；不写时的默认值由各类的 `.get(name, (default,))` 决定。 |

### 2.3 CommandPerProcess：token 如何被消费

`CommandPerProcess.__init__`（`compiler.py:11-65`）对 token 做一次顺序扫描：

| token 类型 | 产物 | 说明 |
| --- | --- | --- |
| `Selector`、`Player_Name` | `selectors`、`selectors_token_index` | 交给 `Selector_Compiler`；玩家名字也编译成选择器 |
| `Json_Start`、`SelectorMsg` | `json_and_text` | 命令名属于 `{"tellraw", "titleraw"}` 时用 `Rawtext_Compiler`；`SelectorMsg` 用 `SelectorMsg_Compiler`；否则用 `ItemComponent_Compiler`（物品组件 JSON） |
| `Absolute_Pos`、`Relative_Pos`、`Local_Pos` | `positions` | `Pos_Compiler`，运行期按 `CommandContext` 求值（支持 ~、^） |
| `Absolute_Rotation`、`Relative_Rotation` | `rotations` | `Rotation_Compiler`，运行期求值 |
| `Block_ID`、`Block_ID(Condition)` | `blocks` | `Block_Compiler` 产出 `BlockPermutation`；`Condition_Block_Compiler` 产出 `test_block(permutation) -> bool` 谓词；未知方块 ID 在编译期报错 |
| 其余类型 | `args[type]` 列表、`args_token_index[type]` | 保存 token 文本及在 token 列表中的位置区间 |

因此：

- 各命令类对 `selectors`/`positions`/`rotations`/`blocks` 的取用是**位置相关**的：例如 `give` 只取 `selectors[0]`、`fill` 取 `positions[0..1]` 与 `blocks[0..1]`、`loot` 取多个选择器时按“目标在前、来源在后”的书写顺序。
- `execute` 需要把同一条命令里多个 execute 层的 token 拆开，它通过子命令窗口内各类 token 的**计数**去切分全局列表（`sub_compiler_0.py:420-552`）。
- 选择器/坐标/旋转/谓词是编译好的函数对象，运行期调用约定分别是 `selector(context, game)`、`pos_get(context)`、`rotation_get(context)`、`block_test(permutation)`。
- `CommandPerProcess` 本身不缓存；缓存的是 `Start_Compile` 的最终产物（`CommandManager`）。

### 2.4 运行期结果模型

所有命令返回 `CommandResult(success, command, output, context_history)`，并可附带：

- `affected_blocks`：单个 `BlockOP`（见 3.2）；
- `affected_entities`：`EntityOP` 列表，`set_affected_entities(iterable, op=1, addition_data=())` 追加；
- `affected_particle`：`(0, x, y, z)`；
- `child_results`：execute/function 聚合的子命令结果。

`success` 的约定并不完全统一：

- 目标选择器匹配不到通常返回 `False`，错误/提示写入 `output`（多为中文）。
- 某些“只反馈/仅模拟”命令在选中目标即返回 `True`，即使没有真正改变世界状态（如 `hud`、`kick`、`camera` 系列、`scriptevent`、`place`）。
- 某些命令只要目标存在就算成功（如 `give` 对所有玩家标记成功、`function` 只要函数存在就返回成功），内部失败记录在 `output`/`child_results`。
- `execute` 的顶层成功条件是“至少有一个子命令执行成功”（`success_count` 非 0），失败分支也进入 `child_results` 并计入 output 的“失败 N 次”。

### 2.5 版本门槛速查

解析树的版本门槛不属于这四个文件，但决定命令能否进入编译/运行；默认 `MinecraftSimulator.GameVersion = (26, 50, 0)`（`GameClass/thread.py:1273`）。下表只列显式 `set_version` 的主要节点（`command_tree.py`）。

| 版本 | 命令 / 参数 | 备注 |
| --- | --- | --- |
| 1.16.100 | `clearspawnpoint` | 命令整体 |
| 1.18.30 | `tickingarea preload` | 子命令 |
| 1.19.00 | `loot replace entity` | 子目标 |
| 1.19.10 | `locate` | 新语法（biome/structure）下界；旧语法 `/locate <structure>` 上界 |
| 1.19.40 | `loot replace block` | 子目标 |
| 1.19.50 | `execute` | 旧/新语法分界；等于该版本时选 `execute_1_19_50` |
| 1.19.70 | `fill`/`setblock`/`testforblock`/`clone` 的方块数据值分支上界；`summon` 旋转分支下界；选择器 `dx/dy/dz` 改用浮点 | 详见第 8 节 summon 问题 |
| 1.19.80 | `inputpermission`；`summon` facing 分支；`fill` 的方块状态分支 | `summon` 从该版本开始映射到 `summon_1_70_0` |
| 1.20.30 | `camera`；`recipe` | 命令整体 |
| 1.20.40 | `camera` 的 `entity_offset`/`view_offset` | 子参数 |
| 1.20.70 | 选择器的 `has_property`；`damage` 的 `suicide` 上界 | `suicide` 仅 ≤1.20.70 |
| 1.21.40 | `effect clear <id>` 与 `infinite`；`schedule` 的 `clear`/`on_area_loaded clear` | 子命令/子参数 |
| 1.21.50 | `aimassist`；`schedule delay`；`inputpermission` 的移动类权限 | 命令/子命令 |
| 1.21.60 | `loot ... mine` 来源；`camera` 的 `target_entity`/`remove_target` | 子参数 |
| 1.21.70 | `place` | 命令整体 |
| 1.21.90 | `controlscheme` | 命令整体 |
| 1.21.111 | `camera` 的 `fov_set`/`fov_clear` | 子参数 |
| 1.21.10（上界） | `volumearea` | 之后版本不再解析该命令 |
| 1.26.60 | `time pause/resume`、`time query time`、`time set ... next/previous/stay`、`time of <clock> ...` | 子命令/子参数 |
| 26.10.0 | `camera` 的 `attach_to_entity`/`detach_from_entity`/`play_spline` | 子参数 |

命令实现类自身只在 `compiler.py` 里按版本分派两个命令：`execute`（`(0,0,0)` → 旧，`(1,19,50)` → 新）与 `summon`（`(0,0,0)` → 旧，`(1,19,80)` → 新），见 `compiler.py:112`、`:120`。

## 3. 核心对象、公共函数与常量

### 3.1 CommandContext

`CommandContext`（`__private.py:74-148`）字段：`executer`（`Entity` 或字符串 `"Server"`/`"CommandBlock"`）、`dimension`、`location`（`np.float32` 三元列表）、`rotation`（`[yaw, pitch]`）。常用方法：

| 方法 | 说明 |
| --- | --- |
| `with_executor(entity)` | 以新执行者复制上下文 |
| `with_position(pos)` | 以新位置复制 |
| `with_rotation(rot)` | 以新朝向复制 |
| `with_dimension(dim)` | 切换维度并用 `scale1/scale2` 换算 x/z（`__private.py:109-115`） |
| `serialization()` / `serialization_lightweight()` | 二进制/可读序列化 |

`CommandContext.DIMENSION_ID_MAP = {"overworld": 0, "nether": 1, "the_end": 2}`。

### 3.2 CommandResult 与操作记录

`CommandResult`（`__private.py:150-208`）是 dataclass，字段顺序：

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `success` | `bool` | — | 命令是否成功 |
| `command` | `str` | — | 原始命令文本（通常编译时绑定为 `s`） |
| `output` | `str` | — | 反馈文本 |
| `context_history` | `List[CommandContext]` | — | 上下文链；execute 的 child 会补充执行链 |
| `affected_blocks` | `BlockOP` | `None` | 单条方块操作 |
| `affected_entities` | `List[EntityOP]` | `[]` | 多条实体操作 |
| `affected_particle` | `ParticleOP` | `None` | 粒子操作 |
| `child_results` | 列表 | `()` | 子命令/函数结果 |

操作记录编码（`__private.py:14-48`）：

| 操作 | 编码 | 字段 |
| --- | --- | --- |
| `setblock` | 1 | `(1, x, y, z, block_index)` |
| `fill` 系列 | 2~6 | `(op, x1,y1,z1, x2,y2,z2, block_index, replace_condition_index)` |
| `clone` 系列 | 10~15 | `(op, x1..z2, target_x,target_y,target_z, filter_block_index)` |
| `structure save` | 20 | `(20, x1,y1,z1, x2,y2,z2, name)` |
| `structure load` | 21 | `(21, x,y,z, rotate, mirror, name)` |
| 实体操作 | 1~4 | `(op, [Entity...])`；`op=4`（tp）额外 `(dimension, x, y, z)` |
| 粒子操作 | 0 | `(0, x, y, z)` |

`fill` 的 `replace_condition_index` 与 `clone` 的 `filter_block_index` 允许为 `None`（“不存在/无法确定”），序列化时写为 -1（`__private.py:229-237`）。注意 `CommandResult` 的序列化魔数常量实际是 `b"CRS1"`（`__private.py:187`），类注释写的是 `CRS2`，以代码为准。

### 3.3 模块级公共工具

| 函数 | 位置 | 说明 |
| --- | --- | --- |
| `__facing_rotation__(origin, target)` | `sub_compiler_3.py:13-17` | 用 `MathFunction.Vector3(...).to_minecraft_rotation()` 计算从 origin 指向 target 的 `[yaw, pitch]`（度） |
| `__facing_angle__(context, game, facing_get, facing_type, origin)` | `sub_compiler_3.py:19-30` | 统一解析 facing：`facing_type="rotation"` 直接返回角度；`"pos"` 按坐标算朝向；否则当作实体选择器，取第一个实体 **Pos（脚部）** 计算朝向；无匹配返回 `(None, "没有与目标选择器匹配的目标")`；`facing_get is None` 返回 `(None, None)` |
| `__block_op_index__(dimension, condition)` | `sub_compiler_1.py:8-16` | `condition is None` 返回 `None`；否则遍历 `dimension.Permutations` 找满足谓词的调色板下标。**实际返回：有匹配取第一个，无匹配返回 2147483647**（与函数 docstring 的“多个/无匹配返回 None”不一致，见第 8 节） |

其它模块常量：

- `SCORE_COMPARE`（`sub_compiler_0.py:8-9`）：`= > < <= >=` → 比较函数，供 execute 的 `if score` 使用。
- `DIMENSION_LIST = tuple(Constants.DIMENSION_INFO)`（`sub_compiler_0.py:7`）：`("overworld", "nether", "the_end")`。
- `DISTANCE_FUNC`（`sub_compiler_2.py:6`）：二维欧氏距离，`locate` 用于计算到命中点的水平距离。
- `EntitySlotAcceptItem`（`sub_compiler_2.py:7-13`）：`slot.armor.chest/legs/feet` → 允许放入的护甲物品 ID 列表，`loot.replace_entity` 与 `replaceitem.replace_entity` 共用。

### 3.4 命令类常量与属性

| 类 | 属性 | 值 | 用途 |
| --- | --- | --- | --- |
| `clone` | `MAX_VOLUME` | `655360` | 单次 clone 区域体积上限 |
| `fill` | `MAX_VOLUME` | `32768` | 单次 fill 方块数上限 |
| `testforblocks` | `MAX_VOLUME` | `524288` | testforblocks 区域上限（execute `if blocks` 另有同样的 524288 硬编码，`sub_compiler_0.py:713`） |
| `structure` | `MAX_SIZE` | `(64, 320, 64)` | structure save 区域三轴上限 |
| `tag` | `MAX_TAG_COUNT` | `32767` | 单个实体标签数量上限 |
| `effect` | `INFINITE_SECONDS` | `-1` | `infinite` 秒数映射值；`EntityEffectComponent.__tick__` 只在 duration == 0 时过期，-1 因此不会过期 |
| `gamemode` | `MODE_NAME` | `{0: "生存", 1: "创造", 2: "冒险", 5: "世界默认", 6: "旁观"}` | 反馈文本用 |
| `difficulty` | `CANONICAL` | `("peaceful", "easy", "normal", "hard")` | 难度数值 → 名称 |
| `time` | `TIME_OF_DAY` | `("day","noon","sunrise","sunset","night","midnight")` | 仅作文档；实际校验在 `TimeManager.resolve_time_marker` |
| `spreadplayers` | `MAX_TRY` | `64` | 每个实体按三角分布随机挑格子的最大尝试次数 |
| `spreadplayers` | `INVALID_SURFACE` | 熔岩/水/气泡柱/火/岩浆块/凋灵玫瑰/营火/甜浆果丛/传送门等的 `minecraft:` 集合 | 落点安全检查（`sub_compiler_2.py:1662-1667`） |
| `scoreboard` | `INT32_MIN` / `INT32_MAX` | `-2147483648` / `2147483647` | 分数范围与溢出判定 |
| `summon_1_0_0` | `VERSION` | `(0, 0, 0)` | 旧语法树标识 |
| `summon_1_70_0` | `VERSION` | `(1, 19, 80)` | 新语法树标识（注意类名中的 1_70_0 与 VERSION 不一致） |

### 3.5 主要命令类的方法签名索引

> 约定：除标注 `cls` 的类方法（以及 `@staticmethod`）外，下表运行期方法均按 `(context, game, s, ...)` 顺序调用，第一个位置参数是 `CommandContext`、第二个是 `MinecraftSimulator`；方法定义中没有 `self`。`__compiler__` 额外接收 `_game`、`pre_process`。这些名字对 API 用户即公开可用，但在类外直接调用前需要自行准备已编译的函子。

**`function`（`sub_compiler_0.py:12-195`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__compiler__` | `(cls, _game, pre_process)` | 取 `args["Function"]`，校验注册表后返回 `partial(run, name=...)` |
| `__is_function_call__` | `(command)` | 判断一个执行对象是否为纯 `function` 调用（`partial.func is function.run`） |
| `__expand_execute_function__` | `(game, command, context)` | 若 `command` 是 `execute` 的 partial 且其 `sub_callback` 是 `function.run`，返回 `(函数名, 上下文生成器, failures)`，否则 `None` |
| `__lines__` | `(entry)` | 取函数体命令列表，兼容 `(路径, 版本, 内容)` 与裸列表 |
| `run` | `(context, game, s, name)` | 执行函数体；返回带 `child_results` 的 `CommandResult` |

**`execute_1_19`（`sub_compiler_0.py:197-358`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__compiler__` | `(cls, _game, pre_process)` | 逐层展平 execute 链，编译最内层命令 |
| `__split_stage__` | `(pre_process, parser_result)` | 返回 `(stage, sub_command, sub_index)`；stage 含选择器、坐标、detect 坐标、detect 方块条件、该层命令原文 |
| `__walk__` | `(context, game, stages, failures, stats=None)` | 生成 `(run_context, chain)`；`stats["matched"]` 累计匹配实体数 |
| `run` | `(context, game, s, stages, sub_command, sub_callback)` | 遍历上下文并执行子命令 |

**`execute_1_19_50`（`sub_compiler_0.py:360-792`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__compiler__` | `(cls, _game, pre_process)` | 展平子命令链；无 `run` 时 `sub_callback=None` |
| `__split_chain__` | `(pre_process, parser_result)` | 返回 `(stages, sub_command, sub_index)`；按子命令窗口 token 计数取用预处理列表 |
| `__anchor_pos__` | `(entity, anchor)` | 取脚部/眼部位坐标（眼高 = 碰撞箱高度×scale×0.9 近似） |
| `__score_identities__` | `(getter, context, game)` | 选择器结果转 `ScoreboardIdentity`；实体不存在而选择器带名字时构造假玩家 |
| `__walk__` | `(context, game, stages, failures)` | 深度优先生成 `(run_context, chain)`，失败的上下文写入 failures |
| `run` | `(context, game, s, stages, sub_command, sub_callback)` | 遍历上下文并执行子命令 |

**`scoreboard`（`sub_compiler_2.py:1213-1549`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__compiler__` | `(cls, _game, pre_process)` | 按 `Argument`/`Argument#2` 分派 objectives / players 各分支 |
| `obj_add` / `obj_list` / `obj_remove` | `(context, game, s, scoreboard_name, display_name)` / `(context, game, s)` / `(context, game, s, scoreboard_name)` | 计分板增、列、删 |
| `obj_display` | `(context, game, s, display_id, scoreboard_name=None)` | 设置/清除显示槽 |
| `score_set` | `(context, game, s, mode, source, scb, value)` | `set`/`add`/`remove`，含溢出保护 |
| `score_list` | `(context, game, s, sources)` | 列出目标在各计分板的分数 |
| `score_reset` | `(context, game, s, source, scb=None)` | 重置指定/全部计分板 |
| `score_random` | `(context, game, s, source, scb, min1, max1)` | 随机分数 |
| `score_test` | `(context, game, s, source, scb, min1, max1)` | 区间测试 |
| `score_operation` | `(context, game, s, mode, source1, source2, scb1, scb2)` | 运算/交换 |

**`structure`（`sub_compiler_3.py:57-181`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `save` | `(context, game, s, name, start_pos, end_pos, save_mode="memory", has_entity=True, has_block=True)` | 校验尺寸、保存结构、记录 BlockOP op=20 |
| `load` | `(context, game, s, name, start_pos, rotation="0_degrees", mirror="none", has_entity=True, has_block=True, integrity=100.0, seed=None)` | 加载结构、记录 op=21 与实体 op=2 |
| `delete` | `(context, game, s, name)` | 删除结构 |

**`loot`（`sub_compiler_2.py:229-473`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `give` / `insert` / `spawn` | `(context, game, s, entity_get, loot_get)` / `(context, game, s, pos_get, loot_get)` / 同上 | 三种战利品去向 |
| `replace_block` | `(context, game, s, pos_get, slot_index, slot_count, loot_get)` | 往容器指定槽位写入 |
| `replace_entity` | `(context, game, s, entity_get, slot, slot_index, slot_count, loot_get)` | 往实体槽位写入；护甲白名单见 `EntitySlotAcceptItem` |
| `__loot_get__` | `(context, game, loot_from, source, tool)` | 运行时取战利品，返回 `(物品列表, 错误信息)` |
| `__get_slot__` | `(entity, slot)` | 槽位名 → `(Container, 固定下标或 None)`；不支持返回 `None` |
| `__normalize_table__` | `(name)` | 去掉 `loot_tables/` 前缀与 `.json` 后缀 |
| `__resolve_tool__` | `(game, context, tool=None)` | `mainhand/offhand` 取执行者手部，否则按物品 ID 构造 |

**`summon_1_0_0` / `summon_1_70_0`（`sub_compiler_3.py:214-304`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `summon_1_0_0.run` | `(context, game, s, entity_id, pos_get=None, entity_event=None, entity_name=None)` | 旧语法；朝向固定 `(0, 0)` |
| `summon_1_70_0.run` | `(context, game, s, entity_id, pos_get=None, facing_get=None, facing_type=None, entity_event=None, entity_name=None)` | 新语法；`facing_type` 为 `"rotation"`/`"pos"`/`"entity"` |

**`teleport`（`sub_compiler_3.py:377-514`）**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__teleport__`（staticmethod） | `(context, game, s, victim_list, dimension, pos, rotation=None, check_block=False)` | 逐个传送；`rotation` 可为 `None`、`[yaw,pitch]` 或按实体求值的可调用对象 |
| `tp_self_pos` | `(context, game, s, pos_get, facing_get=None, facing_type=None, check_block=None)` | 传送执行者到坐标 |
| `tp_self_entity` | `(context, game, s, destination_get, check_block=None)` | 传送执行者到实体目的地（取第一个） |
| `tp_entity_entity` | `(context, game, s, victim_get, destination_get, check_block=None)` | 实体到实体 |
| `tp_entity_pos` | `(context, game, s, victim_get, pos_get, facing_get=None, facing_type=None, check_block=None)` | 实体到坐标 |

**`schedule` / `tickingarea` / `time`**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `schedule.add_area` | `(context, game, s, mode, mcfunc, center_get=None, end_get=None, radius=None, tickingarea=None)` | `mode` 为 `"area"`/`"circle"`/`"tickingarea"`；可能立即执行函数 |
| `schedule.add_delay` | `(context, game, s, mcfunc, time, unit="t", replace=True)` | 延时 0 时立即执行 |
| `schedule.clear` | `(context, game, s, mode, mcfunc=None, tickingarea=None)` | mode：`function`/`tickingarea`/`delay`/`all` |
| `tickingarea.add_circle` / `add_area` | `(context, game, s, from_pos, radius, name=None, preload=False)` / `(context, game, s, from_pos, to_pos, name=None, preload=False)` | 新增区域；不写名称时自动分配 |
| `tickingarea.print_area` / `remove_area` / `preload_set` | `(context, game, s, print_all=False)` / `(context, game, s, pos_get=None, name=None, remove_all=None)` / `(context, game, s, pos_get=None, name=None, preload=None)` | 列出/移除/设置预加载 |
| `time.query` / `set_paused` / `add` / `set` | `(context, game, s, mode, clock=None)` / `(context, game, s, paused, clock=None)` / `(context, game, s, value, clock=None)` / `(context, game, s, value=None, marker=None, when=None, clock=None)` | 时间读写；clock 参数当前被 `__timer__` 忽略 |

**方块、物品、经验相关运行期函数**

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `fill.fill_block` | `(context, game, s, start_pos, end_pos, block=None, fill_mode="replace", replace_condition=None)` | classmethod；体积/高度校验后 `fill_blocks` |
| `clone.run` | `(context, game, s, start1, end1, start2, mask_mode="replace", clone_mode="normal", block_test=None)` | classmethod；体积校验后 `clone_blocks` |
| `setblock.run` | `(context, game, s, pos_get, block, mode="replace")` | classmethod；单方块 `fill_blocks` |
| `testforblock.run` | `(context, game, s, pos_get, block_test)` | 无副作用测试 |
| `testforblocks.run` | `(context, game, s, start1, end1, start2, mask_mode="all", max_block=MAX_VOLUME)` | 区域比较 |
| `spreadplayers.run` | `(context, game, s, entity_get, hori_get, distance, range1, max_height=100000, relative_height=False)` | classmethod；散布 |
| `clear.clear_specific` | `(context, game, s, entity_get=None, item_id=None, data=-1, max_count=None)` | 多玩家清除并汇总反馈 |
| `clear.clear_items` | `(cls, player, item_id=None, data=-1, max_count=None)` | classmethod；返回匹配/清除数量 |
| `give.give_item` | `(context, game, s, entity_get, item_id, count=1, data=0, comp_applier=None)` | 发放并处理背包溢出 |
| `replaceitem.replace_block` / `replace_entity` | `(context, game, s, pos_get, slot_id, item_id, replace_mode="destroy", amount=1, data=0, comp_applier=None)` / `(context, game, s, entity_get, slot, slot_id, item_id, ...)` | 写入容器/实体槽位 |
| `effect.clear` / `effect.give` | `(context, game, s, entity_get, effect_id=None)` / `(context, game, s, entity_get, effect_id, seconds=30, amplifier=0)` | 移除/添加效果 |
| `enchant.enchant_item` | `(context, game, s, entity_get, enchant_id, enchant_level=1, enchant_max=1)` | 给主手物品附魔 |
| `xp.modify_level` / `modify_point` | `(context, game, s, entity_get=None, value=0)` / 同上 | 等级/经验修改 |

## 4. API 调用方法

### 4.1 推荐路径：通过 CommandManager

```python
from main_source.bedrock_edition import GameClass, CommandClass

# game: 已初始化的 MinecraftSimulator；context: CommandContext
call = game.CommandManager.compile("/give @p diamond 3", game.GameVersion)
if callable(call):
    result = call(context, game)          # CommandResult
else:
    # call 可能是 ParserResult（语法错误）或 CompileError
    ...
```

或直接使用 `CommandManager.run_command(context, command, version)`（会复用缓存并在内部抛出 `RuntimeError("Command run faild", ...)` 包装运行期异常）。**该流程需要真实/初始化过的游戏对象，示例未经执行验证。**

### 4.2 直接调用编译入口

```python
from main_source.bedrock_edition import MCCommandParser, CommandClass

parser_result = MCCommandParser.Start_Tokenizer_V2("/fill 0 0 0 1 1 1 stone", (1, 21, 0))
if not parser_result.success:
    raise ValueError(parser_result.error)
call = CommandClass.Start_Compile(game, parser_result)
if isinstance(call, CommandClass.CompileError):
    raise call
result = call(context, game)
```

`Start_Compile(game, parser_result)` 在 `CommandClass.__init__` 中导出（`CommandClass/__init__.py`）。

### 4.3 直接调用命令类的运行期方法

命令类的方法本身是公开静态/类方法，可绕过编译阶段直接调用，但必须自行提供已经编译好的选择器/坐标函子：

```python
from main_source.bedrock_edition.CommandClass import sub_compiler_1 as SubComplier1

# entity_get: selector.py 编译出的选择器函子，运行期按 (context, game) 调用
result = SubComplier1.give.give_item(
    context, game, "/give @p diamond 3",
    entity_get, "minecraft:diamond", count=3,
)
```

命名对照：`compiler.py` 内部导入别名是 `SubComplier0/1/2/3`，模块实际名是 `sub_compiler_0/1/2/3`；类如 `SubComplier1.give` 的 `functools.partial` 是编译产物，`SubComplier1.give.give_item` 是可直接调用的运行期方法。

### 4.4 如何取得可用的选择器/坐标函子

上面示例里的 `entity_get` 来自 `Selector_Compiler`。它通常由 `CommandPerProcess` 在编译某条命令时生成；如果确实要在类外单独取用，可以用一条语法正确的“宿主命令”构造处理器后取 `pre.selectors[0]`：

```python
from main_source.bedrock_edition import MCCommandParser
from main_source.bedrock_edition.CommandClass.compiler import CommandPerProcess

parser_result = MCCommandParser.Start_Tokenizer_V2("/give @p diamond 1", (1, 21, 0))
pre = CommandPerProcess(game, parser_result)
entity_get = pre.selectors[0]         # 运行期按 (context, game) 调用
```

坐标/旋转/方块谓词同理分别取自 `pre.positions`、`pre.rotations`、`pre.blocks`。这些是预处理器的内部产物，做二次封装时注意：它们依赖编译时的 `_game` 注册表快照；在类外直接拼装运行期调用不会经过 `Start_Compile` 的参数校验，因此错误只会以运行期异常/失败结果出现。

### 4.5 常见坑

- 运行期标记 `(context, game)` 顺序，不要按类型别名 `SelectorCallFunction = Callable[[MinecraftSimulator, CommandContext], ...]` 的注释顺序传参（`__private.py:52` 的别名顺序与所有调用点一致地相反）。
- 编译期为了做类型检查（玩家专用、单目标、NPC 等）会调用 `selector.py` 的判断函数；`@e[type=minecraft:player]` 被视为玩家专用，`@e[type=!minecraft:player]` 不是。
- `execute` 的嵌套链会在编译期被展开、最内层只编译一次；不要在运行期再对 `execute` 的 `sub_command` 文本重复编译。
- 使用 `function` 前通常需要执行 `#reload`；见第 8 节第 5 条。
- `game.GameVersion` 决定解析树与版本选择；`function` 体内的命令使用所属行为包目录的版本（`GameSource.MCFUNCTIONS[name][1]`）。

### 4.6 终端与命令方块入口

- 终端：`DebugUtility.terminal.Terminal_Compiler(game, s)` 只解析 `#reload`/`#testing`/`#command` 这类终端指令，返回的是 `ParserResult`/`partial`/`None`（`DebugUtility/terminal.py:61-71`）。终端里的普通命令行由 `TerminalManager.run_command` 直接调用 `game.CommandManager.run_command(context, line, version)`（`GameClass/thread.py:1042-1044`），不会为本模块额外分词。
- 命令方块：`GameClass/cb_run.py` 以 `game.CommandManager.run_command(context, comp.Command, game.GameVersion)` 执行（`cb_run.py:253`）；这里的 `context` 是命令方块对应的 `CommandContext`，`executer` 可能为 `"CommandBlock"`，依赖执行者的命令（无选择器的 `kill`/`gamemode`/`xp`、`give` 之外的 targeting 等）要留意其有无实体执行者时的失败分支。
- 游戏内终端对象是 `MinecraftSimulator.DebugTerminal`（类型为 `TerminalManager`），以及 `CommandBlockRunner`、`TickScheduler`；`#command` 系列可将命令对象注册为每 tick/延时的循环回调，但这些都复用同一套 `CommandManager` 缓存与 `CommandResult`。

## 5. 命令总览表

“版本门槛”指解析树中 `set_version` 的门槛；未列出的子参数门槛写在备注中。命令根 token 到实现类的映射以 `compiler.py:93-122` 为准。

| 命令键 | 编译类 | 版本门槛 | 备注 |
| --- | --- | --- | --- |
| `function` | `SubComplier0.function` | — | 声明于 `sub_compiler_0.py` |
| `execute` | `SubComplier0.execute_1_19` / `execute_1_19_50` | `≤1.19.50` / `≥1.19.50` | 映射值是按版本选择的字典 |
| `ability` | `SubComplier1.ability` | — | 玩家专用 |
| `aimassist` | `SubComplier1.aimassist` | 1.21.50+ | 仅模拟 |
| `alwaysday` | `SubComplier1.alwaysday` | — | 修改 `dodaylightcycle` |
| `camera` | `SubComplier1.camera` | 1.20.30+ | attach/detach/play_spline 26.10.0+；target 类 1.21.60+；fov 类 1.21.111+ |
| `camerashake` | `SubComplier1.camerashake` | — | 仅模拟 |
| `clear` | `SubComplier1.clear` | — | 清背包 |
| `clearspawnpoint` | `SubComplier1.clearspawnpoint` | 1.16.100+ | 清除个人出生点 |
| `clone` | `SubComplier1.clone` | — | 复制区域 |
| `controlscheme` | `SubComplier1.controlscheme` | 1.21.90+ | 仅模拟 |
| `damage` | `SubComplier1.damage` | — | `suicide` 仅 ≤1.20.70 |
| `daylock` | `SubComplier1.daylock` | — | 与 alwaysday 同义 |
| `dialogue` | `SubComplier1.dialogue` | — | 仅模拟；需 NPC 选择器 |
| `difficulty` | `SubComplier1.difficulty` | — | 设置世界难度 |
| `effect` | `SubComplier1.effect` | — | `clear <id>`、`infinite` 需 1.21.40+ |
| `enchant` | `SubComplier1.enchant` | — | 玩家主手物品 |
| `event` | `SubComplier1.event` | — | 触发实体事件 |
| `fill` | `SubComplier1.fill` | — | 方块数据值分支仅 ≤1.19.70 |
| `fog` | `SubComplier1.fog` | — | 玩家迷雾栈 |
| `gamemode` | `SubComplier1.gamemode` | — | 玩家专用 |
| `gamerule` | `SubComplier1.gamerule` | — | 编译期校验规则名与类型 |
| `give` | `SubComplier1.give` | — | 玩家专用 |
| `hud` | `SubComplier2.hud` | — | 仅模拟 |
| `inputpermission` | `SubComplier2.inputpermission` | 1.19.80+ | 1.21.50+ 增加移动类权限 |
| `kick` | `SubComplier2.kick` | — | 虚假踢出 |
| `kill` | `SubComplier2.kill` | — | 不杀创造模式玩家 |
| `list` | `SubComplier2.list_command` | — | 映射键 `list` |
| `locate` | `SubComplier2.locate` | 1.19.10+ | 旧语法 ≤1.19.10 |
| `loot` | `SubComplier2.loot` | — | `replace block` 1.19.40+；`replace entity` 1.19.00+；`mine` 来源 1.21.60+ |
| `me` / `say` | `SubComplier2.me` | — | 两个映射键 |
| `mobevent` | `SubComplier2.mobevent` | — | 事件读写 |
| `music` | `SubComplier2.music` | — | 部分参数仅记录 |
| `particle` | `SubComplier2.particle` | — | 仅记录粒子操作 |
| `place` | `SubComplier2.place` | 1.21.70+ | 仅模拟，无生成能力 |
| `playanimation` | `SubComplier2.playanimation` | — | 仅模拟 |
| `playsound` | `SubComplier2.playsound` | — | 仅模拟 |
| `replaceitem` | `SubComplier2.replaceitem` | — | 物品/方块容器槽位 |
| `recipe` | `SubComplier2.recipe` | 1.20.30+ | 配方解锁 |
| `ride` | `SubComplier2.ride` | — | 骑乘/载具 |
| `schedule` | `SubComplier2.schedule` | — | `clear` 等 1.21.40+；`delay` 1.21.50+ |
| `scoreboard` | `SubComplier2.scoreboard` | — | 计分板 |
| `setblock` | `SubComplier2.setblock` | — | 方块数据值 ≤1.19.70 |
| `setworldspawn` | `SubComplier2.setworldspawn` | — | 世界出生点 |
| `spawnpoint` | `SubComplier2.spawnpoint` | — | 个人出生点 |
| `spreadplayers` | `SubComplier2.spreadplayers` | — | 实体散布 |
| `scriptevent` | `SubComplier3.scriptevent` | — | 仅模拟 |
| `structure` | `SubComplier3.structure` | — | 结构保存/加载/删除 |
| `stopsound` | `SubComplier3.stopsound` | — | 仅模拟 |
| `summon` | `SubComplier3.summon_1_0_0` / `summon_1_70_0` | `<1.19.80` / `≥1.19.80` | 语法树在 1.19.70 起支持 rotation，见第 8 节 |
| `tag` | `SubComplier3.tag` | — | 标签 |
| `teleport` / `tp` | `SubComplier3.teleport` | — | 两个映射键 |
| `tellraw` | `SubComplier3.tellraw` | — | rawtext JSON |
| `testfor` | `SubComplier3.testfor` | — | 选择器匹配 |
| `testforblock` | `SubComplier3.testforblock` | — | 方块数据值 ≤1.19.70 |
| `testforblocks` | `SubComplier3.testforblocks` | — | 区域比较 |
| `tickingarea` | `SubComplier3.tickingarea` | — | `preload` 1.18.30+ |
| `time` | `SubComplier3.time` | — | `pause/resume`、`query time`、`of <clock>` 1.26.60+ |
| `title` / `titleraw` | `SubComplier3.titleraw` | — | 两个映射键共用一类 |
| `toggledownfall` | `SubComplier3.toggledownfall` | — | 切换天气 |
| `tell` / `msg` / `w` | `SubComplier3.tell` | — | 三个映射键 |
| `volumearea` | `SubComplier3.volumearea` | ≤1.21.10 | `__compiler__` 固定抛错（已移除） |
| `weather` | `SubComplier3.weather` | — | 持续时间当前被忽略 |
| `xp` | `SubComplier3.xp` | — | 经验/等级 |

## 6. `execute` 与 `function` 专项

### 6.1 旧语法 `execute_1_19`

语法（≤1.19.50）：`/execute <来源:选择器> <坐标> [detect <坐标> <方块> [数据值]] <命令>`。类注释见 `sub_compiler_0.py:197-217`。

- **隐含 run**：尾随命令从第一个 `Command` 类型 token 开始（`sub_compiler_0.py:254-267`），不需要、也不支持 `run` 关键字（那是 1.19.50+ 的语法）。
- 每个来源实体都会成为一次子命令的执行者：位置以该实体为基础解析（`~` 相对它、`^` 相对它的朝向），随后在该位置执行 `detect`，不匹配则跳过该实体（`sub_compiler_0.py:307-326`）。
- 编译期把嵌套 execute 展开为阶段表 `(来源选择器, 坐标, detect坐标, detect方块条件, 该层命令文本)`；最内层命令只编译一次并作为 `sub_callback` 绑定（`sub_compiler_0.py:224-243`）。
- 运行期 `run` 调用 `__walk__` 深度优先遍历；每次通过先前的改动会影响后续分支的选择器与 `detect` 判定。没有来源/坐标或缺少可选参数时 `__split_stage__` 抛 `CompileError`（这些分支构造写法见第 8 节）。
- 若选择器一次都没匹配到实体：返回 `success=False`，output 为“没有与目标选择器匹配的目标”，但仍带 `child_results`（`sub_compiler_0.py:347-350`）；否则 output 为“命令执行完成：\n成功 X 次，失败 Y 次”。

### 6.2 现代语法 `execute_1_19_50`

语法（≥1.19.50）：`/execute <子命令> [<子命令> ...] [run <命令>]`。子命令按书写顺序改变上下文，每个子命令都可能把一条分支分裂成多条（`sub_compiler_0.py:360-385`）。

| 子命令 | 阶段 kind | 行为 |
| --- | --- | --- |
| `align <axes>` | `align` | 把指定轴坐标向下取整（`xyz` 任意子集） |
| `anchored <eyes/feet>` | `anchored` | 把执行位置换成执行者眼/脚位置；同时影响后续 `at`/`positioned as`/`facing entity` 读取目标时使用的锚点；不新增历史链条目 |
| `as <选择器>` | `as` | 只换执行者（`@s`、`^` 跟随新执行者） |
| `at <选择器>` | `at` | 取目标位置（受 anchored 影响）、维度与**目标朝向**，保留执行者 |
| `positioned <坐标>` | `positioned_pos` | 换位置（`~` 相对当前位置、`^` 相对当前朝向） |
| `positioned as <选择器>` | `positioned_as` | 取目标位置与维度；旋转保持当前上下文 |
| `rotated <yaw> <pitch>` | `rotated_angle` | 换朝向 |
| `rotated as <选择器>` | `rotated_as` | 取目标朝向 |
| `facing <坐标>` | `facing_pos` | 从当前执行位置指向该坐标 |
| `facing entity <选择器> [eyes/feet]` | `facing_entity` | 从当前位置指向目标实体的眼/脚位置（默认 feet） |
| `in <overworld/nether/the_end>` | `in` | 切换维度；x/z 会除以目标维度 `Constants.DIMENSION_INFO[...]["scale"]`（见第 8 节与类注释不一致） |
| `if block` / `unless block` | `if_block` | 目标位置方块谓词；坐标不可读/未加载视为失败 |
| `if blocks` / `unless blocks` | `if_blocks` | 比较两区域；`all`/`masked`；体积上限 524288 |
| `if entity` / `unless entity` | `if_entity` | 选择器至少匹配一个实体 |
| `if score` / `unless score` | `if_score` | `matches <范围>`，或与另一目标/计分项比较（`=`、`>`、`<`、`<=`、`>=`）；目标必须是单目标选择器；假玩家按名字构造 `ScoreboardIdentity` |
| `run <命令>` | — | 编译最内层命令一次；`run` 后若还是 `execute`，编译期继续展平 |
| 缺少 `run` | — | 只求值上下文与条件；上下文走完即记一次成功 |

其它要点：

- `__split_chain__` 用 token 窗口计数分配本层的选择器/坐标/旋转/方块谓词（`sub_compiler_0.py:420-552`）；`run` 之后的所有文本作为子命令。`execute` 缺少子命令、缺少选择器/坐标/计分项、或 `if score` 目标不是单目标都会抛 `CompileError`。
- 锚点近似：`__anchor_pos__` 取脚部坐标；眼部用碰撞箱高度（默认 1.8）× 缩放 × 0.9 近似（`sub_compiler_0.py:554-564`）。
- 运行期用显式栈深度优先遍历；选择器为空或分支条件不通过时往 `failures` 追加失败结果，不作为上下文产出。`if score` 在左/右目标没有任何分数时不通过。
- 顶层 `run` 时，每个最内层上下文的 `child.context_history` 会被补上 `chain[:-1]`（`sub_compiler_0.py:782-784`）；没有 `run` 时每个上下文产出一条成功 `CommandResult`，`context_history` 就是上下文链本身。
- `run` 后命令编译失败会被包装为带“execute 的最终命令语法/编译错误”的 `CompileError`。

用法示例：

```mcfunction
/execute as @a at @s if block ~ ~-1 ~ minecraft:stone run say 站在石头上
/execute as @e[type=pig] positioned as @s unless entity @s[tag=done] run tag @s add done
/execute if score @p gold matches 10.. run give @p diamond 1
```

### 6.3 `function` 与 MCFUNCTION 执行

`GameSource.MCFUNCTIONS` 的条目（`GameClass/thread.py:555-569`、`DebugUtility/terminal.py:77-104`）：

- 载入存档时：`名字 → (绝对路径, 行为包版本, 原始文本行列表)`；名字是 `functions/` 下的相对路径去掉 `.mcfunction`。
- 执行 `#reload` 后：`DebugUtility.terminal.Function_Checker` 逐行编译，空行与 `#` 注释被剔除，条目变为 `(绝对路径, 版本, 已编译对象列表)`。`function.__lines__` 同时兼容元组与裸列表两种形态（`sub_compiler_0.py:68-79`）。

编译期：

- `function.__compiler__` 只校验函数名存在于注册表（`sub_compiler_0.py:31-40`），返回绑定 `name` 的 `partial`。
- 函数体内每条命令用 `CommandManager.compile(line, version)` 编译；编译错误由 `Function_Checker` 收集成 `mcfunction_error`，`#reload` 有错误时会清空注册表并反馈。

运行期（`sub_compiler_0.py:81-195`）：

- 函数栈用显式 `frames` 列表实现，不使用 Python 递归；纯 `function` 调用压栈展开，函数体中的 `execute ... function` 会先展开 execute 前缀的上下文生成器，每个上下文执行一遍函数体后再取下一个。
- 每条函数体命令都计入 `functioncommandlimit`（默认取 `GameRule.functioncommandlimit`，缺失默认 10000）；达到上限整条调用链中止，output 追加“（达到 functioncommandlimit=N 的限制，已中止）”，顶层 `success` 仍为 `True`。
- 根函数的命令结果放进顶层 `child_results`；嵌套函数调用被包装成“函数执行完成：共执行 N 条命令”的 `CommandResult` 挂到调用方的 `sink`，其自身 `child_results` 保存该次调用的命令结果。`execute ... function` 则产生“命令执行完成：\n成功 X 次，失败 Y 次”，每个上下文的函数结果为其 child。
- 不存在的函数名（运行期注册表被清空/改名）返回 `False` + “不存在的函数：...”。
- **函数体尚未 `#reload` 编译时，原始行是字符串**；`run` 遍历到非可调用对象会 `raise RuntimeError("command不是可执行对象")`（`sub_compiler_0.py:157-158`），而不是补编译。

用法示例：

```mcfunction
# 先确保执行过 #reload，functions/foo.mcfunction 内已编译
function foo
execute as @a at @s run function foo
```

### 6.4 `execute ... function` 的展开路径

`function.__expand_execute_function__`（`sub_compiler_0.py:47-66`）只识别一种形态：`command` 是 `execute_1_19.run` 或 `execute_1_19_50.run` 的 `partial`，并且它绑定的 `sub_callback` 也是 `function.run` 的 `partial`（函数名从 `sub_callback.keywords["name"]` 取）。

| 场景 | 执行方式 | 结果特征 |
| --- | --- | --- |
| 直接在命令管理器执行 `execute as @a run function foo` | 普通嵌套：`execute.run` 遍历上下文，每个上下文调用一次 `function.run` | 外层 `execute` 的 `child_results` 是若干“函数执行完成：共执行 N 条命令”结果，其 `output` 为“命令执行完成：\n成功 X 次，失败 Y 次” |
| 在某个函数体内有一行 `execute as @a run function foo` | `function.run` 识别并建立 kind=`walk` 帧，每取一个上下文压入 kind=`run` 帧执行 foo 的函数体，再取下一个 | 不会增加 Python 调用深度；每个分支的函数体先执行完，后面的分支选择器/条件才能看到其改动 |
| 在函数体内直接写 `function foo` | `__is_function_call__` 识别，压入 kind=`run` 帧（`sink=[]`，`owner=当前帧`），跑完后包装结果挂回当前帧 | 函数调用结果树形嵌套，不会平铺到同一层 |
| 在函数体内写 `function foo`，但 foo 行本身是 `execute ... function bar` 的包装且 `sub_callback` 不是纯 `function.run` | 不满足展开条件，按普通已编译命令对象调用 | 仍然执行，但不会与 execute 的前缀求值交错展开 |

函数栈的 `functioncommandlimit` 计数是“执行一行算一次”（包括纯 `function` 行与 `execute ... function` 行），达到上限时退出 `while frames` 循环，尚未执行的帧被丢弃；已经收集的结果与 `child_results` 保留，顶层 `success` 仍为 `True`，output 末尾追加中止说明。`function.run` 中函数体的每个命令帧都用进入时的 `count` 作为 `start`，用于计算“共执行 N 条命令”的 N（`sub_compiler_0.py:91-125`）。

### 6.5 函数结果层级示意

下面是按代码路径推导的结果层级（`command` 字段视调用方式为原命令文本或 `function <name>`；“函数执行完成”文本由 `function_result` 构造）：

```text
CommandResult(success=True, command="function foo", output="函数执行完成：共执行 7 条命令")
  child_results = [
    CommandResult(True, command="say hi", output=...),
    CommandResult(True, command="function bar", output="函数执行完成：共执行 2 条命令")
      child_results = [
        CommandResult(True, command="say bar1", ...),
        CommandResult(True, command="say bar2", ...),
      ],
    CommandResult(True, command="execute as @a run function baz",
                  output="命令执行完成：\n成功 2 次，失败 0 次")
      child_results = [
        CommandResult(True, command="function baz", output="函数执行完成：共执行 3 条命令",
                      child_results=[...]),
        CommandResult(True, command="function baz", ...),
      ],
    ...
  ]
```

顶层结果不复制子命令的世界改动记录；需要还原执行链时看 `context_history` 与各 child 的 `affected_*`。execute 的失败分支（无匹配选择器/条件不通过）以 `success=False` 的 child 形式出现，且可能没有对应的子命令结果。

## 7. 分类命令详解

> 以下“返回”默认指 `CommandResult`：未特别说明时，目标选择器匹配不到返回 `False`（附带中文 output）；成功时附带的 `affected_entities`/`affected_blocks` 见各行。所有类均不在运行期重新分词，参数在编译期已经校验或绑定。

### 7.1 玩家状态与能力

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `ability` | `/ability <目标> [worldbuilder/mayfly/mute] [true/false]` | 仅接受玩家专用选择器。handler 分为 queryall/query/set；读写 `Player.Ability`，返回受影响玩家（op 1）。`query` 输出 True/False 玩家列表。 |
| `aimassist` | `/aimassist <目标> clear/set <参数...>` | 1.21.50+；编译只校验玩家选择器，`set` 的角度/距离/预设参数全部被忽略；仅反馈，返回受影响玩家。 |
| `controlscheme` | `/controlscheme <目标> clear/set <方案>` | 1.21.90+；方案参数被忽略；仅反馈，返回受影响玩家。 |
| `camera` | `/camera <目标> clear/fade/attach_to_entity/detach_from_entity/play_spline/set/target_entity/remove_target/fov_set/fov_clear ...` | 玩家专用；`set` 校验相机预设 ID 存在于 `GameSource.CAMERA_PERSET`；`add_target`/`attach`/`set` 的第二个选择器要求单目标；`fade` 只使用颜色参数；其余参数（缓动、facing/pos/rot 等）多数被忽略。**仅反馈，不保存相机状态**；返回玩家（`set_focus`/`set_attach`/`set_camera` 同时把聚焦实体记入 affected_entities）。 |
| `camerashake` | `/camerashake add <目标> <参数> stop [目标]` | `add` 需目标；`stop` 可不写目标（回退为执行者本人，仅当执行者是 Player）。强度/时间/类型被忽略；仅反馈，返回玩家。 |
| `fog` | `/fog <目标> push <迷雾ID> <用户ID> / pop <用户ID> / remove <用户ID>` | 玩家专用；`push` 校验迷雾 ID 存在于 `GameSource.FOG`，往 `Player.FogStack` 追加 `{"user_id","id"}`；`pop` 从栈顶起删除一个同 `user_id` 项，`remove` 删除所有同 `user_id` 项；返回成功/失败玩家列表。 |
| `gamemode` | `/gamemode <survival/s/0/creative/c/1/adventure/a/2/default/d/spectator> [目标]` | 玩家专用；无目标时用执行者；通过 `Player.GameMode.set_mode` 设置；反馈显示第一个目标最终模式（`MODE_NAME`）；返回受影响玩家。 |
| `xp` | `/xp <数值> [目标]`；`/xp <数值>L [目标]` | 玩家专用；无目标用执行者。`L` 分支用 `LevelInfo.set_level(max(0, 当前 + 值))`（可升可降）；点数值分支用 `LevelInfo.add_experience(value)`（编译期要求正数，见第 8 节）；返回玩家，output 列出新等级/进度。 |

用法示例：

```mcfunction
/ability @a mayfly true
/xp 5L @p
/gamemode creative @s
```

### 7.2 实体、伤害、效果与移动

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `summon_1_0_0` | `/summon <实体ID> [坐标] [事件] [名称]`（<1.19.80） | 校验实体 ID（缺少 `minecraft:` 前缀时补全）存在且 `is_summonable`；不读取朝向往 `spawn_entity` 传入 `(0,0)`；设置 `CustomName`；返回 `affected_entities(..., 2)`（召唤）。捕获未加载区块/非法位置/`SummonFalidError` 并返回失败文本。 |
| `summon_1_70_0` | `/summon <实体ID> [坐标] [旋转/facing <坐标或选择器>] [事件] [名称]`（≥1.19.80） | 同样校验实体；有 `facing` 时按坐标（要求单目标选择器校验）或实体计算朝向，有旋转时直接用；朝向缺省为 `(0,0)`；其余同旧版。facing 实体取实体脚部位置（`__facing_angle__`）。 |
| `kill` | `/kill [目标]` | 可选选择器；无选择器用执行者；**剔除创造模式玩家**；逐个 `entity.kill()`；无目标返回失败；成功时 output 按 `(Identifier, str)` 分组计数，返回 `affected_entities(..., 3)`（kill）。 |
| `damage` | `/damage <目标> <伤害值> [伤害类型] [entity <伤害来源>]` | 伤害值编译为 `float` ≥0；伤害类型必须在 `Constants.DAMAGE_CAUSE` 或为 `suicide`（编译期校验）；`entity` 分支的来源选择器要求单目标；结算交给 `Entity.apply_damage`；成功/免疫均汇总到 output；`success` 取决于是否至少有一个实体受伤，affected_entities 包含所有匹配实体。 |
| `effect` | `/effect <目标> clear [效果ID]`；`/effect <目标> <效果ID> [秒数/infinite] [增幅器] [是否隐藏粒子]` | 目标选择器必填；秒数缺省 30，0 等价于 clear；`infinite` 映射为 `effect.INFINITE_SECONDS = -1`，`EntityEffectComponent` 内部把秒数换算为刻并支持 -1 不过期；增幅器 ≥0；隐藏粒子参数被解析但忽略；`give` 不校验效果 ID（未知 ID 由 `add_effect` 返回 False），`clear` 会校验带 ID 时的存在性；返回成功/失败列表的汇总结果。 |
| `tag` | `/tag <目标> add <标签> / remove <标签> / list` | 目标必填。add 跳过已有同名标签或达到 `MAX_TAG_COUNT` 的实体；remove 跳过不存在标签的实体；list 输出排序后的标签；返回受影响实体。 |
| `teleport` | `/teleport <目的地目标> [flags]`；`/teleport <受害者> <目的地目标/坐标> [朝向参数] [flags]` | 编译时依据第一个 token 类型与 positions/selectors 数量分成 tp_self_pos、tp_self_entity、tp_entity_pos、tp_entity_entity。目的地实体取第一个匹配；传送到目标实体时使用其维度、位置与 yaw（pitch 固定 0）；坐标目的地保留原朝向，除非给了 rotation/facing；相对角度按每个受害者自身朝向求值；`checkForBlocks` 传给 `Dimension.teleport_entity`；`forceProvidedPositionOnDimensionChange` 解析但不生效。每个成功受害者记录 `affected_entities(op=4, [维度 id, x, y, z])`。 |
| `event` | `/event entity <目标> <事件ID>` | 读取 `GameSource.ENTITY[标识]["events"]`；事件 ID 必须在其中，然后调用 `entity.trigger_event`；无匹配或事件不存在返回失败/部分成功。 |
| `ride` | `/ride <目标> start_riding <坐骑> [teleport_ride/teleport_rider] [if_group_fits/until_full]`、`stop_riding`、`evict_riders`、`summon_rider <实体ID> [事件] [名称]`、`summon_ride <实体ID> [no_ride_change/reassign_rides/skip_riders] [事件] [名称]` | 乘坐关系通过 `EntityRideableComponent` 的 `can_add_rider`/`add_rider`/`eject_rider` 处理；`start_riding` 的坐骑选择器必须单目标，`teleport_ride` 要求乘客选择器单目标；跨维度不可骑乘；`teleport_rider` 用 `Dimension.teleport_entity`，`teleport_ride` 直接改坐骑坐标；生成实体走 `Dimension.spawn_entity`。返回受影响实体并额外记录生成/传送操作。 |
| `testfor` | `/testfor <目标>` | 选择器匹配至少一个实体返回 `True`，output 按 `(Identifier, str)` 分组统计；返回受影响实体。 |
| `playanimation` | `/playanimation <目标> <动画ID> [下一状态] [淡出时间] [停止表达式] [动画控制器]` | 仅校验动画 ID 存在于 `GameSource.ANIMATION`（**未校验**控制器 ID）；不播放动画，仅反馈，返回受影响实体。 |

用法示例：

```mcfunction
/summon minecraft:pig 10 64 10
/effect @a speed 30 1
/damage @e[type=pig] 2 entity @p
```

### 7.3 物品、容器与战利品

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `give` | `/give <玩家> <物品ID> [数量] [数据值] [物品组件JSON]` | 玩家专用；物品 ID 用 `ItemStack(...).Identifier` 归一化并校验在 `GameSource.ITEM`；数量会按 `ItemStack.MaxCount` 拆分逐组塞入快捷栏/背包，装不下的部分生成 `minecraft:item` 实体并记录 `affected_entities(op=2)`；`minecraft:air` 跳过实际发放但仍把玩家记为成功；组件 JSON 由 `ItemComponent_Compiler` 应用。success 取决于是否有匹配玩家。 |
| `clear` | `/clear [目标] [物品ID] [数据值] [最大清除数]` | 玩家专用；无目标用执行者。匹配容器为 `HotBar`、`Inventory`、护甲组件的 `Hand`/`Equippable`（末影箱不参与）；数据值 -1 表示不限，带耐久组件的按耐久损伤比较，其余按 `item.Damage` 比较；最大清除数=0 只统计不删除（仍会在匹配到物品时返回 success=True）；最大清除数按每个玩家独立计算；成功清到至少一个物品返回 True，并返回受影响玩家。 |
| `replaceitem` | `/replaceitem block <坐标> <槽位> [keep/destroy] <物品ID> [数量] [数据值] [组件JSON]`；`/replaceitem entity <目标> <槽位名> <槽位> [keep/destroy] ...` | 槽位下标从 0 开始且不能为负；物品 ID 归一化并校验；数量被截断到 `MaxCount`；`keep` 在槽位已有物品时失败；方块容器要求 `BlockInventoryComponent`；实体槽位用 `loot.__get_slot__`（支持 `slot.weapon.mainhand/offhand`、`slot.armor.head/chest/legs/feet`、`slot.hotbar`、`slot.inventory`、`slot.enderchest`、非玩家 `slot.inventory/slot.chest`；`slot.saddle` 等不支持）；护甲槽会按 `EntitySlotAcceptItem` 过滤；玩家会刷新主手；返回受影响实体。 |
| `loot` | `give <玩家> <来源>`、`insert <坐标> <来源>`、`spawn <坐标> <来源>`、`replace block <坐标> slot.container <槽位> [数量] <来源>`、`replace entity <目标> <槽位> <槽位下标> [数量] <来源>`；来源：`kill <单目标> / loot <表ID> / mine <坐标>`，后可选 `mainhand/offhand` 或物品 ID 作为工具 | `give` 的目标选择器必须玩家专用；来源 `kill` 的选择器要求单目标；`loot` 表 ID 会去掉 `loot_tables/` 前缀与 `.json` 后缀后校验 `GameSource.LOOT_TABLE`；工具 `mainhand/offhand` 取执行者护甲组件的 Hand[0/1]，其他物品 ID 直接构造。`give` 给每个玩家复制一份战利品，装不下的掉落为物品实体；`insert` 往方块容器 `add_item`；`spawn` 在目标坐标生成物品实体并记录 op=2；`replace block` 从指定槽位开始按数量覆盖并检查容量/容器；`replace entity` 用 `loot.__get_slot__` 解析槽位、按 `EntitySlotAcceptItem` 过滤护甲并刷新玩家主手（过滤分支存在先记失败后又记成功的逻辑问题，见第 8 节）。 |
| `enchant` | `/enchant <玩家> <附魔名称或数字ID> [等级]` | 玩家专用；名称去掉 `minecraft:` 并转小写后在 `Constants.ENCHANT` 查键，数字 ID 按 `Constants.ENCHANT[id]["id"]` 反查；等级必须在 `1..max_lvl`；作用于主手选中槽位（`HotBar.Items[SelectedSlotIndex]`）且物品需有 `ItemEnchantableComponent`；返回成功/失败玩家列表。 |
| `recipe` | `/recipe give/take <玩家> <配方ID或*>` | 1.20.30+；玩家专用；`*` 表示全部配方；否则配方 ID 必须**原样**在 `GameSource.RECIPE`（代码不会自动补 `minecraft:` 前缀，尽管类注释如此声称）；give 写入 `Player.UnlockRecipe`，take 移除；重复/未解锁分别进入失败列表；返回受影响玩家。 |

用法示例：

```mcfunction
/give @p diamond 3
/clear @p minecraft:stone -1 10
/replaceitem entity @p slot.weapon.mainhand 0 replace diamond_sword
/enchant @p sharpness 5
```

### 7.4 方块、结构与世界编辑

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `setblock` | `/setblock <坐标> <方块> [方块状态] [replace/keep/destroy]` | 方块由预处理器编译成 `BlockPermutation`；先调用 `Permutations.append` 取得调色板下标，再以单方块区域调用 `Dimension.fill_blocks`；成功返回 `affected_blocks((1, x,y,z, block_index))`，溢出/掉落物记录 `affected_entities(items, 2)`；`success` 取决于 `fill_blocks` 返回的 number > 0。 |
| `fill` | `/fill <起点> <终点> <方块> [replace/destroy/keep/hollow/outline] [替换方块条件]` | 坐标取整并排序；检查世界高度范围；体积上限 32768；调用 `Dimension.fill_blocks`；成功时 `affected_blocks` 的 op 由模式映射（destroy=2、hollow=3、keep=4、outline=5、replace=6）并带替换条件方块的下标（`__block_op_index__`）；`success` 为填充数量 > 0；被破坏/掉落的物品记入 `affected_entities(op=2)`。类注释引用的 `fill_1_19_80` 子类在当前代码中并不存在（映射直接使用 `fill`）。 |
| `clone` | `/clone <起点1> <终点1> <目标起点> [replace/masked/filtered] [force/move/normal] <过滤方块>` | 坐标取整、源区域排序；体积上限 655360；调用 `Dimension.clone_blocks`，捕获未加载区块/非法位置/`RegionOverlapError` 转为失败结果；`success` 为复制数量 > 0；`affected_blocks` 为 clone 系列 op（replace=10、masked=11、filtered=12；move 再加 3），过滤模式附带过滤方块下标。 |
| `testforblock` | `/testforblock <坐标> <方块条件>` | 检查坐标在世界高度内；坐标越界、区块未加载或方块谓词不匹配分别给出不同中文失败信息；不修改世界，不附 affected。 |
| `testforblocks` | `/testforblocks <起点1> <终点1> <目标起点> [masked/all]` | 体积上限 524288；两区域逐方块比较，先比 `BlockPermutation`，再比所有 `BlockComponent` 的 NBT 数据（`__same_block__`）；`masked` 跳过源区域空气；未加载/越界返回失败；全部相同才返回 True。 |
| `structure` | `/structure save <名称> <起点> <终点> [包含实体] [memory/disk] [包含方块]`；`/structure load <名称> <起点> [旋转] [镜像] ...`；`/structure delete <名称>` | 通过 `game.StructureManage` 的 `create_structure`/`set_structure`/`get_structure`/`place_structure`/`__delitem__`；save 区域三轴分别限制在 `MAX_SIZE=(64,320,64)`，输出记录 `BlockOP op=20`；load 要求结构存在、起点高度合法，调用 `place_structure`（旋转/镜像/实体/方块/完整度/种子），记录 `op=21`，放置出的实体记 `op=2`；delete 需存在。限制：无动画支持（`animationMode`/`animationSeconds` 被忽略）、`waterlogged` 被忽略。 |
| `tickingarea` | `/tickingarea add <起点> <终点> [名称] [true/false]`；`add circle <中心> <半径1~4> [名称] [true/false]`；`list [all-dimensions]`；`remove <名称或坐标>`；`remove_all`；`preload <名称或坐标> [true/false]` | 每个维度一份 `Dimension.TickingArea`；区域方块数按区块统计，矩形超过 100 个区块拒绝；数量上限 10；无名称时自动生成 `Area0..Area9` 中第一个空闲名；`remove` 按名称或按坐标所在区块匹配，`remove_all` 清空；`preload` 读写区域字典的 `Preload`；返回成功/失败的文本。 |
| `place` | `/place structure <结构ID> [坐标] [选项]`、`jigsaw <拼图池ID> <目标ID> <最大深度> [坐标] [选项]`、`feature <地物ID> [坐标]`、`featurerule <地物规则ID> [坐标]` | 1.21.70+；编译期在对应注册表（`TEMPLATE_STRUCTURE`/`TEMPLATE_POOL`/`FEATURE`/`FEATURE_RULE`）中校验名称并可选读取坐标；**运行期只做反馈，不生成结构/地物**（`place_structure` 仍为 `NotImplementedError` 之类的未实现能力）。当前代码在注册表为空时仍会报“不存在的结构ID”，与类注释的“空注册表跳过校验”不符（见第 8 节）。 |
| `spreadplayers` | `/spreadplayers <x> <z> <散播距离> <区域范围> <目标> [最大高度]` | 编译期要求散播距离 < 区域范围；x/z 实际来自 `pre_process.rotations[0]`（解析树把它们建成旋转，见第 8 节）；按散播距离切格、用“两个 rand 相减”的三角分布选格（中间概率高），格子中心水平距离天然满足间距；每实体最多尝试 `MAX_TRY=64` 次，选不到则从所有可用格子随机补；落点用 `get_surface_block` 找地表并跳过 `INVALID_SURFACE`，找不到返回失败；成功时逐个设置位置并调用 `Dimension.teleport_entity`，每个实体记录一条 `op=4`；`Max_Height` 绝对或相对（相对时以执行者 y 为基准）。 |
| `setworldspawn` | `/setworldspawn [坐标]` | 不写坐标用执行点；坐标向下取整后 x/z 各 +0.5；写入 `MinecraftWorld.SpawnLocation`（`np.float32`）；始终成功（无目标匹配概念）；无 affected 记录。 |
| `spawnpoint` | `/spawnpoint [目标] [坐标]` | 玩家专用；无目标用执行者；坐标缺省用执行点，x/z +0.5；写入每个 `Player.SpawnPoint`；返回受影响玩家。 |
| `clearspawnpoint` | `/clearspawnpoint [目标]` | 1.16.100+；玩家专用；把目标 `SpawnPoint` 重置为 `MinecraftWorld.SpawnLocation`；返回受影响玩家。 |
| `locate` | `/locate biome <群系ID>`；`/locate structure <结构ID> [true/false]`；旧语法 `/locate <结构ID>` | 1.19.10+；校验群系/结构 ID；通过 `Dimension.get_closest_biome`/`get_closest_structure` 搜索（文档称范围约 128 区块）；命中后输出区块坐标与水平距离（`DISTANCE_FUNC`），未命中返回 False；`true/false`（`Value`）参数被忽略。 |

用法示例：

```mcfunction
/setblock 10 64 10 minecraft:stone
/fill 0 64 0 4 64 4 minecraft:oak_planks replace minecraft:air
/clone 0 64 0 4 64 4 10 64 0 masked normal
/structure save house 0 64 0 9 70 9 true memory true
/tickingarea add 0 64 0 15 64 15 demo
```

### 7.5 环境、数字规则与声音

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `difficulty` | `/difficulty <peaceful/easy/normal/hard/p/e/n/h/0/1/2/3>` | 用 `Constants.DIFFICULT` 把别名转为数值；写入 `MinecraftWorld.Difficulty`；反馈使用 `CANONICAL` 名称；始终成功。 |
| `gamerule` | `/gamerule [<规则名> [true/false/整数]]` | 不写规则名时列出 `Constants.GAMERULE` 中存在的规则当前值；写规则名不写值时为查询；写值在编译期校验规则存在、布尔/整数类型与整数范围，写入 `MinecraftWorld.GameRule` 属性。响应为文本；不会校验 `GameRuleManager` 的静默失败（编译期已拦截）。 |
| `alwaysday` | `/alwaysday [true/false]` | 不写值为查询；写值设置 `GameRule.dodaylightcycle`，为 True 时还会把时间设为正午；反馈文本以 `alwaysday` 命名。 |
| `daylock` | `/daylock [true/false]` | 与 `alwaysday` 同一行为（也用 `dodaylightcycle`）；不写值查询；反馈文本以 `dodaylightcycle` 命名。 |
| `time` | `/time add <刻数>`；`/time query <day/daytime/gametime/time>`；`/time set <刻数/时间标记> [next/previous/stay]`；`/time pause/resume`；`/time of <clock> ...` | 通过 `time.__timer__` 取 overworld 的 `Dimension.Timer`（**该函数忽略传入的 clock 参数**，始终取 overworld 计时器）；`add` 把 `CurrentTime` 增加（最小 0）；`set` 数字表示“当天时间点”= `day*TicksPerDay + value`，时间标记走 `resolve_time_marker`，`when` 支持 next/previous/stay；`pause/resume` 写 `Timer.Paused`；query 的 `day` 取 `get_day()`、`daytime` 取 `get_time_of_day()`、`gametime/time` 取 `CurrentTime`。均返回文本（`success=True`），`__timer__` 的 error 分支当前不会触发。 |
| `weather` | `/weather clear/rain/thunder [持续刻数]`；`/weather query` | 写 `MinecraftWorld.WeatherType`；query 返回当前类型。**持续时间参数被解析但未使用**（也没有创建 `WeatherDuration` 字段）。 |
| `toggledownfall` | `/toggledownfall` | `WeatherType == "clear"` 时随机切到 `rain` 或 `thunder`，否则切回 `clear`；返回文本。 |
| `mobevent` | `/mobevent <事件ID> [true/false]` | `MinecraftWorld.MobEvents` 字典键必须存在（`minecraft:ender_dragon_event` 等）；写值设置布尔，不写值查询；返回文本。 |
| `particle` | `/particle <粒子ID> [坐标]` | 校验粒子 ID 存在于 `GameSource.PARTICLE`；不实际生成粒子，返回 `set_affected_particle((0, x, y, z))` 和文本（坐标缺省用执行点）。 |
| `music` | `/music play/queue <音乐ID> [音量] [淡入淡出] [play_once/loop]`；`stop [淡入淡出]`；`volume <音量>` | 校验音乐 ID 在 `GameSource.SOUND` 且以 `record.` 或 `music.game.` 开头；`play`/`queue` 调用 `MinecraftWorld.play_music`/`queue_music`（只传曲目与重复模式，音量与淡入淡出**不生效**）；`stop` 要求 `MinecraftWorld.Music` 非空后调用 `stop_music`；`volume` 只检查当前有音乐后返回文本，不修改记录。 |
| `playsound` | `/playsound <声音ID> [目标] [坐标] [音量] [音调] [最小音量]` | 校验声音 ID；目标为可选玩家专用选择器（缺省回退执行者），坐标缺省执行点；音量/音调/最小音量被忽略；仅反馈，返回受影响玩家。 |
| `stopsound` | `/stopsound <目标> [声音ID]` | 玩家专用；可选声音 ID 仍在 `GameSource.SOUND` 校验；仅反馈，返回受影响玩家。 |

用法示例：

```mcfunction
/gamerule dofiretick false
/time set noon
/weather rain 6000
/particle minecraft:heart 0 64 0
```

### 7.6 `scoreboard` 计分板

语法（解析树 `command_tree.py:1003-1089`）：

- `/scoreboard objectives add <名称> dummy [显示名]`、`list`、`remove <名称>`、`setdisplay <list/sidebar/belowname> [名称] [ascending/descending]`
- `/scoreboard players set/add/remove <目标> <计分板> <值>`
- `/scoreboard players list [目标]`
- `/scoreboard players reset <目标> [计分板]`
- `/scoreboard players random <目标> <计分板> <最小值> <最大值>`
- `/scoreboard players test <目标> <计分板> [最小值/*] [最大值/*]`
- `/scoreboard players operation <目标1> <计分板1> <操作符> <目标2> <计分板2>`

目标来源的解析（`sub_compiler_2.py:1240-1273`）：

- `*` → 所有已有计分板参与者（`obj` 来源，`kind="star"`）；
- 选择器（包含玩家名）→ `"selector"`，按 token 出现顺序排序；
- 普通名字：优先匹配在线玩家的 `CustomName`，否则以假玩家身份 `ScoreboardIdentity(name, TypeFakePlayer)` 登记。

编译与运行：

| 方法 | 行为 |
| --- | --- |
| `obj_add` / `obj_list` / `obj_remove` / `obj_display` | 添加/列出/移除计分板，`modify_display_slot(display_id, name)`；setdisplay 不存在的计分板会失败；`Sort` 参数被忽略；均不带 affected。 |
| `score_set(mode, source, scb, value)` | 目标必须存在；`set/add/remove` 对应 `=/+/-`；用 `__test_overflow__` 检查 32 位范围，溢出时保留旧值并在 output 标记“溢出未修改”；返回受影响实体（仅实体）。 |
| `score_list` | 没给目标时列全部参与者；逐个展示每个计分板分数；返回受影响实体。 |
| `score_reset` | 可指定单个计分板或全部清空。 |
| `score_random` | 编译期校验 min ≤ max；逐个参与者 `random.randint` 后写入。 |
| `score_test` | 支持 `*` 作为边界（编译期换成 INT32 范围）；无任何目标通过时返回 False。 |
| `score_operation` | 支持 `+= -= *= /= %= = < > ><`；除法/取模跳过 0；除模按向零截断实现；溢出时保留当前值并标记溢出；`><` 交换两边分数；两个来源中左侧在开头解析一次，**右侧在左侧每个目标的循环内重新解析**（与代码注释的“各解析一次”不一致）。返回受影响实体。 |

其它：`scoreboard` 的编译函数只覆盖上述 mode/sub 组合，其它组合因解析树限制不会到达；`objectives setdisplay` 的 `Sort` 仅解析不使用。

用法示例：

```mcfunction
/scoreboard objectives add gold dummy "金币"
/scoreboard players set @p gold 100
/scoreboard players add @p gold 10
/scoreboard players operation @p gold += @s gold
/scoreboard objectives setdisplay sidebar gold
```

### 7.7 消息、界面与玩家管理

| 命令 | 语法与关键参数 | 行为与返回 |
| --- | --- | --- |
| `tell` / `msg` / `w` | `/tell <玩家> <消息>` | 玩家专用；消息由 `SelectorMsg_Compiler` 编译；仅反馈“执行者向玩家发送悄悄话”，返回受影响玩家。 |
| `me` / `say` | `/me <消息>`；`/say <消息>` | 无目标；由选择器消息编译文本，以执行者名义输出；返回文本（无 affected）。 |
| `tellraw` | `/tellraw <玩家> <rawtext JSON>` | 玩家专用；必须带 JSON；由 `Rawtext_Compiler` 在运行期生成文本；仅反馈，返回受影响玩家。 |
| `title` / `titleraw` | `<目标> clear/reset/times <淡入> <停留> <淡出>/title/subtitle/actionbar <文本或JSON>` | 玩家专用；`clear/reset/times` 的参数来自 `Model`/`Fade_In`/`Fade_Out`（解析树第三、四个参数都叫 `Fade_Out`，编译器按位置取用）；文本由 `SelectorMsg`/`Rawtext` 编译；**全部仅反馈，不保存标题状态**，返回受影响玩家。 |
| `scriptevent` | `/scriptevent <消息ID> <消息>` | 消息 ID 必须含 `:`，且不能以 `minecraft:` 开头；无脚本引擎，只返回“已发送脚本事件（仅模拟）”；不附 affected。 |
| `dialogue` | `/dialogue open <NPC> <玩家> [场景ID]`；`/dialogue change <NPC> <场景ID> [玩家]` | 第一个选择器必须单目标且为 NPC 类型（`is_npc_only_selector`，`@s` 恒为真）；玩家选择器必须玩家专用；场景 ID（若给出）必须在 `GameSource.DIALOGUES` 中；仅反馈，返回受影响玩家（不含 NPC）。 |
| `kick` | `/kick <玩家> [原因]` | 玩家专用；原因参数（`Msg`）被忽略；只反馈“虚假踢出”，返回受影响玩家。 |
| `list` | `/list` | 列出 `game.OnlinePlayer` 的数量与名字，返回受影响玩家。 |

需要 NPC 或场景注册表的行为包数据时，`dialogue` 的编译校验依赖 `GameSource.DIALOGUES`；`scriptevent` 的命名空间规则见上。

### 7.8 `schedule` 函数调度

语法（`command_tree.py:940-1001`，类说明见 `sub_compiler_2.py:1093-1104`）：

- `on_area_loaded add <坐标1> <坐标2> <函数>`、`add circle <中心> <半径> <函数>`、`add tickingarea <常加载区域名> <函数>`
- `on_area_loaded clear function <函数>`、`clear tickingarea <区域名> [函数]`
- `clear <函数>`
- `delay add <函数> <时间>[D/S/T] [replace/append]`
- `delay clear <函数>`

编译期：函数名必须在 `GameSource.MCFUNCTIONS`；delay 的单位从原始 token 文本末尾字符判断（纯数字默认 t）。来源数据与调度计划由 `GameClass.thread.FunctionScheduledManager` 维护（`/schedule` 的命中、移除、执行逻辑在 `thread.py:1076-1215`）。

运行期：

- `add_area`：面积为矩形时把坐标落成区块范围，交给 `manager.add_area`；圆为 `manager.add_circle`；tickingarea 为 `manager.add_tickingarea`；如果目标区域/区域名已满足则立即执行函数返回其 `CommandResult`，output 前缀 `[/schedule立刻执行]`；否则返回“已将<函数>放入队列中等待执行（...）”。
- `add_delay`：`manager.add_delay(function, time, unit, replace)`；时间为 0 时 manager 立即运行函数并返回其 `CommandResult`（同样加前缀）；否则返回包含“N 刻后”的文本；`replace=False` 即 append。
- `clear`：按 mode 调 `clear_area`/`clear_tickingarea`/`clear_delay`/`clear`，反馈“删除了 N 个队列函数”，`success` 取决于删除数 > 0。
- **单位后缀当前会触发编译期 `KeyError`**：见第 8 节第 1 条；`delay` 命令的时间参数与参数名问题需要先修复。

用法示例：

```mcfunction
/schedule delay add tick 20 replace
/schedule on_area_loaded add 0 64 0 15 64 15 tick
/schedule clear tick
```

### 7.9 已移除与仅模拟清单

- `volumearea`：`__compiler__` 固定抛出 `CompileError("volumearea 命令已被移除")`（`sub_compiler_3.py:1090-1092`）；由于只传 message，实际还会因构造参数缺失而变成 `TypeError`（见第 8 节）。当前默认 `GameVersion=(26,50,0)` 下，该命令解析树已过了 `≤1.21.10` 的上限而无法解析；仅旧游戏版本会进入这个编译路径。
- 仅模拟/仅反馈（不真正修改客户端或世界状态）：`aimassist`、`controlscheme`、`camera` 全部子命令、`camerashake`、`hud`、`kick`、`playanimation`、`playsound`、`stopsound`、`scriptevent`、`dialogue`、`place`、`title`/`titleraw`、`tellraw`、`tell`/`msg`/`w`、`me`/`say`、`particle`（只记录 ParticleOP）、`music` 的音量与淡入淡出部分、`camera` 的淡入淡出时间/缓动等。
- `gamerule` 的写入、`time` 的设定、`alwaysday`/`daylock` 会改变实际世界状态；`weather` 只改 `WeatherType`，持续时间不生效；`time of <clock>` 的 clock 参数不生效。

### 7.10 编译错误与运行期反馈速查

**编译期常见 `CompileError.message`（不带“不存在的...”前缀以外的说明）**

| 类别 | 典型文本 | 出处（类/辅助） |
| --- | --- | --- |
| 选择器类型 | `选择器是非玩家类型`、`选择器是非单目标类型`、`选择器是非NPC类型`、`execute ... score 的目标选择器必须是单目标类型` | 各命令的 `__compiler__`、`execute_1_19_50.__split_chain__` |
| 选择器/坐标缺失 | `execute 缺少子命令`、`execute 缺少目标选择器`、`execute 缺少执行坐标`、`execute 缺少要执行的命令`、`execute if/unless ... 缺少...` | `sub_compiler_0.py` 的 `__compiler__`/`__split_stage__`/`__split_chain__` |
| 注册表项 | `不存在的函数：`、`不存在的物品ID：`、`不存在的方块 ID:`、`不存在的实体ID：`、`不能被召唤的实体ID：`、`不存在的药水效果：`、`不存在的附魔ID：`、`不存在的游戏规则：`、`不存在的摄像机预设ID：`、`不存在的HUD元素：`、`不存在的权限：`、`不存在的迷雾ID：`、`不存在的粒子ID：`、`不存在的声音ID：`、`不存在的音乐ID:`、`不符合格式的音乐ID:`、`不存在的结构ID：`、`不存在的拼图池ID：`、`不存在的地物ID：`、`不存在的地物规则ID：`、`不存在的配方ID：`、`不存在的场景ID：`、`不存在的战利品表ID：` | 各类的编译期校验，或 `compiler.py` 的 `CommandPerProcess`（方块） |
| 数值/类型 | `散播距离必须小于区域范围`、`随机数下限值必须小于上限值`、`比较下限值不能大于上限值`、`附魔等级应该在 1~N 内`、`游戏规则 X 是布尔类型`、`游戏规则 X 是整数类型`、`游戏规则 X 的取值范围为 a~b`、`槽位索引不能为负数`、`未知的 tickingarea 参数：`、`经验数量需要正数` | 各命令 `__compiler__` |
| 结构性参数 | `clone 需要三组坐标`、`structure save 需要起点与终点坐标`、`structure load 需要起点坐标`、`teleport 缺少目标坐标`、`tellraw 缺少 rawtext JSON 参数`、`tell 缺少消息参数`、`缺少标题文本参数`、`testforblock 缺少坐标参数`、`testforblock 缺少方块参数`、`testforblocks 需要三组坐标`、`tickingarea add 需要起点与终点坐标`、`volumearea 命令已被移除` | 各命令 `__compiler__`（其中多处是第 8 节第 2 条的缺陷构造，实际会变成 `TypeError`） |
| 版本/序列化 | `execute`、`summon` 等类内部使用的 `CompileError` 也会带位置；`CommandPerProcess` 的未知方块 ID 会先于命令类抛出 | `compiler.py`、各 `__compiler__` |

**运行期典型 `output`（返回 `CommandResult(success=False/True, ...)`，不是异常）**

| 情况 | 文本示例 |
| --- | --- |
| 目标不存在 | `无选择器匹配的实体`、`没有与目标选择器匹配的目标`、`无选择器匹配的玩家`、`没有与目标选择器匹配的NPC`、`没有与目标选择器匹配的聚焦实体`、`没有与目标选择器匹配的朝向目标实体`、`没有与目标选择器匹配的战利品来源实体` |
| 计分板 | `不存在计分板 X`、`已存在计分板 X`、`没有匹配的追踪目标`、`没有目标的分数通过测试`、`没有匹配的赋值追踪目标` |
| 方块/区域 | `区域大小超过N个方块`、`起始位置...处于世界之外`、`结束位置...处于世界之外`、`...为未加载的区块`、`...方块与目标方块不相同`、`...内存在不相同的方块` |
| 结构 | `区域...超过64*320*64大小`、`保存结构失败：...`、`不存在结构 X`、`无法在...位置加载结构` |
| 容器/槽位 | `...处的方块不是容器`、`指定的栏位位置超过容器的容量`、`指定的栏位位置已存在物品`、`...的方块并不是容器` |
| execute | `detect 的坐标...未匹配到指定方块`、`条件不通过：...`、`命令执行完成：\n成功 X 次，失败 Y 次` |
| function | `函数执行完成：共执行 N 条命令`、`（达到 functioncommandlimit=N 的限制，已中止）`、`不存在的函数：...`；未 reload 时是运行期异常 `RuntimeError("command不是可执行对象")` |
| schedule | `已将<函数>放入队列中等待执行（...）`、`删除了 N 个队列函数`，立即执行时前缀 `[/schedule立刻执行]`，命中时（`thread.py:1213`）前缀 `[/schedule达成条件]` |
| 其他 | `已将天气更改为...`、`游戏难度设置为...`、`已将时间设定为...`、`无法匹配到...背包中的物品`、`指定的栏位...` 等各命令构造的中文文本 |

## 附录 A：类与源码起始行索引

下表行号用于快速定位（`read` 工具显示的行号；区间到下一个类之前或文件末尾）。所有命令键到类的映射仍以第 5 节与 `compiler.py:93-122` 为准。

**`main_source/bedrock_edition/CommandClass/sub_compiler_0.py`**

| 类 / 函数 | 起始行 |
| --- | --- |
| `function` | 12 |
| `execute_1_19` | 197 |
| `execute_1_19_50` | 360 |

**`main_source/bedrock_edition/CommandClass/sub_compiler_1.py`**

| 类 / 函数 | 起始行 | 类 / 函数 | 起始行 |
| --- | --- | --- | --- |
| `__block_op_index__` | 8 | `clear` | 303 |
| `ability` | 19 | `clearspawnpoint` | 421 |
| `aimassist` | 71 | `clone` | 456 |
| `alwaysday` | 102 | `controlscheme` | 515 |
| `camera` | 126 | `damage` | 546 |
| `camerashake` | 268 | `daylock` | 598 |
| `dialogue` | 625 | `gamemode` | 1027 |
| `difficulty` | 693 | `gamerule` | 1064 |
| `effect` | 713 | `give` | 1124 |
| `enchant` | 789 | `event` | 860 |
| `fill` | 891 | `fog` | 951 |

**`main_source/bedrock_edition/CommandClass/sub_compiler_2.py`**

| 类 | 起始行 | 类 | 起始行 |
| --- | --- | --- | --- |
| `hud` | 16 | `inputpermission` | 52 |
| `kick` | 109 | `kill` | 136 |
| `list_command` | 168 | `locate` | 185 |
| `loot` | 229 | `me` | 475 |
| `mobevent` | 494 | `music` | 524 |
| `particle` | 577 | `place` | 603 |
| `playanimation` | 649 | `playsound` | 677 |
| `replaceitem` | 718 | `recipe` | 816 |
| `ride` | 881 | `schedule` | 1093 |
| `scoreboard` | 1213 | `setblock` | 1551 |
| `setworldspawn` | 1583 | `spawnpoint` | 1605 |
| `spreadplayers` | 1640 | | |

**`main_source/bedrock_edition/CommandClass/sub_compiler_3.py`**

| 类 / 函数 | 起始行 | 类 / 函数 | 起始行 |
| --- | --- | --- | --- |
| `__facing_rotation__` | 13 | `structure` | 57 |
| `__facing_angle__` | 19 | `stopsound` | 183 |
| `scriptevent` | 33 | `summon_1_0_0` | 214 |
| `summon_1_70_0` | 252 | `tag` | 306 |
| `teleport` | 377 | `tellraw` | 516 |
| `testfor` | 543 | `testforblock` | 566 |
| `testforblocks` | 598 | `tickingarea` | 692 |
| `time` | 879 | `titleraw` | 972 |
| `toggledownfall` | 1031 | `tell` | 1050 |
| `volumearea` | 1079 | `weather` | 1094 |
| `xp` | 1121 | | |

**`main_source/bedrock_edition/CommandClass/compiler.py`**

| 对象 | 起始行 |
| --- | --- |
| `CommandPerProcess` | 9 |
| `Start_Compile` | 67 |
| `Command_Compiler_Mapping` | 93 |
