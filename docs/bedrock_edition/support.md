# 支撑层：常量、数学与定宽数值（constants / math_func / python_numpy）

> 所属：`main_source/bedrock_edition/`；文档范围：`constants.py`、`hardcore.zip`、`math_func.py`、`python_numpy.py`。
> 本文为静态阅读整理，未实际运行项目代码；文中的代码块均为“用法示例”。
> 路径约定：正文中的 `constants.py`、`GameClass/...`、`CommandClass/...` 等均省略共同前缀 `main_source/bedrock_edition/`；`unit_tests/...` 为仓库根相对路径，其他写出完整目录的引用以此为准。

## 1. 功能概述

这三个模块与一个数据压缩包构成 `bedrock_edition` 的“支撑层”，不实现命令、世界或实体逻辑，但为它们提供数据表、角度/向量计算和定宽数值类型。`main_source/bedrock_edition/__init__.py:6-8` 将三者暴露为：

```python
from main_source.bedrock_edition import Constants, MathFunction, np
```

其中 `np` 是项目自己的 `python_numpy` 模块别名，不是 NumPy。

支撑层的组成：

| 组成 | 对外别名 | 职责 | 主要消费者 |
| --- | --- | --- | --- |
| `constants.py` | `Constants` | 定义维度信息、坐标变换矩阵、命令方块常加载区块，并从 `hardcore.zip` 读取枚举/校验/翻译数据表 | `GameClass`（维度、世界、实体、物品、战利品）、`CommandClass`（命令校验）、`main_window`（ID 搜索） |
| `hardcore.zip` | 无（`Constants.HARDCORE_FILE` 在加载后即关闭） | 内置数据包：行为包（BP）、资源包（RP）、校验表（SV）、附加数据和中文翻译表 | `constants.py` 读取 SV/附加/翻译；`GameClass/thread.py` 另外打开它读取 BP/RP |
| `math_func.py` | `MathFunction` | Minecraft 的 yaw/pitch 与方向向量互算、`Vector3`、`Matrix4x4` | `CommandClass` 的坐标参数编译（本地坐标、`facing` 计算）、命令执行上下文 |
| `python_numpy.py` | `np` | 纯 Python 实现的 float32/float64/int8/int16/int32/int64 标量包装，模拟 C 类型宽度与回绕 | `Entity.Pos/Rotation/Motion`、`CommandContext`、计分板、刻数、物品数量/耐久、`Vector3`、`Matrix4x4` |

依赖关系：

- `constants.py:25-45` 在模块导入时打开 `hardcore.zip`，用 `json.loads()` 读出需要的成员，随后关闭压缩包。
- `math_func.py:1` 从包内导入 `np`，`Vector3`/`Matrix4x4` 的存储字段全部转换为 `np.float32`。
- `GameClass/thread.py:7` 又会独立打开同一个 `hardcore.zip`，供 `StartupGameSource` 读取 BP/RP 数据；本次审查不深入该线程模块，只说明压缩包内容的归属。
- 命令编译时：`CommandClass/other.py:14-26` 用 `Matrix4x4.from_minecraft_rotation()` 实现本地坐标；`sub_compiler_0.py:633-634`、`684-685` 和 `sub_compiler_3.py:13-17` 用 `Vector3.to_minecraft_rotation()` 把“目标点 − 执行点”换算为 yaw/pitch。

典型调用链：

1. **导入期**：`import main_source.bedrock_edition` → 导入 `np`、`Constants`、`MathFunction` → 读取并关闭内置压缩包。
2. **命令编译/执行**：`/execute ... facing`、`/tp ... facing`、`^ ^ ^` 本地坐标 → `MathFunction` → 得到 `CommandContext.rotation` / `location`。
3. **运行时数据**：实体位置、计分板分数、时间刻、物品数量等存入 `np.*` 包装对象；序列化时通过 `.value`、`int()`、`float()` 转回 Python 原生值。

同目录相关文档：

- [模拟器与线程](simulator.md)
- [世界存储与规则](world_storage.md)
- [实体与物品](entity_item.md)
- [命令核心](command_core.md)
- [命令实现](commands.md)
- [调试工具](debug_utility.md)
- 跨包数据：[MCBELab](../package/MCBELab.md)、[MCBEWorld](../package/MCBEWorld.md)

## 2. 代码结构

### 2.1 文件/类/函数目录

```text
constants.py
├── DimensionID（维度名 Literal 类型别名）
├── DIMENSION_INFO（维度比例、高度、是否计时、中文名）
├── MITRAX（方块的旋转/镜像 3×3 矩阵表，目前未被引用）
├── HARDCORE_FILE（打开 hardcore.zip 的 ZipFile，导入结束前关闭）
├── COMMAND_BLOCK_LOAD_CHUNK（主世界命令方块常加载区块集合）
├── __Extend_Data（additional_data.json 的私有缓存）
├── GAMEMODE / DIFFICULT / HUD_TYPE / INPUT_PERMISSION
├── BIOME / BLOCK_LOOT / DAMAGE_CAUSE / EFFECT / ENCHANT
├── ENTITY_SLOT / GAMERULE / STRUCTURE（来自 [SV]location.json）
└── TRANSLATE_ID（translate.json）

math_func.py
├── mc_rotation_pos(distance, ry, rx)          （距离 + yaw/pitch → 世界方向向量）
├── mc_rotation_base_vector(ry, rx)            （左、上、前三个基向量）
├── Vector3                                    （float32 三维向量）
├── Matrix4x4                                  （4×4 齐次变换矩阵）
└── __main__ 自检示例

python_numpy.py
├── Numbur_Meta                                （元类：按值缓存实例）
├── _Number                                    （数值基类）
├── _Int                                       （整数包装基类：取模/位运算）
├── float32 / float64 / int8 / int16 / int32 / int64
└── NUMBER_TYPE_TUPLE
```

### 2.2 `constants.py` 的加载机制

`constants.py:25` 用 `os.path.realpath()` 定位与自身同目录的 `hardcore.zip`，以只读方式打开；`28-43` 逐个成员 `read()` 后交给 `json.loads()`；`45` 调用 `close()`。因此：

- 所有常量是**导入期快照**。运行时修改 `hardcore.zip` 不会自动更新，需要重新导入/重载模块才会生效（模块通常只导入一次）。
- `Constants.HARDCORE_FILE` 在导入完成后是已关闭对象，不应继续调用它的 `.read()`。
- `__Extend_Data` 是 `additional_data.json` 的完整字典（含未导出的 `camera_perset`）；`GAMEMODE`、`DIFFICULT`、`HUD_TYPE`、`INPUT_PERMISSION` 都引用这个字典中的子字典。`camera_perset` 由 `GameClass/thread.py:46` 直接读取，不经过 `Constants`。
- `BIOME`/`STRUCTURE` 等表都是普通 `dict`，调用方可以读取；项目没有对这些常量做深拷贝保护，外部修改会在进程内持续生效（谨慎处理）。

### 2.3 坐标与 Minecraft 旋转约定

本模块采用 Minecraft 基岩版的坐标/视角约定：

- 世界坐标：`+X` 东、`+Y` 上、`+Z` 南；yaw、pitch 单位均为度。
- yaw：`0` 朝南（`+Z`），`90` 朝西（`-X`），`180`（或 `-180`）朝北（`-Z`），`-90`/`270` 朝东（`+X`）。正 yaw 从南向西转。
- pitch：`0` 水平，`+90` 向下看，`-90` 向上看（`math_func.py:9,12` 对 `rx` 取负；`unit_tests/test_10_math_vector.py:156-165` 也把“pitch 正值向下”作为约定）。

`mc_rotation_pos(distance, ry, rx)` 等价于：

```text
x = -distance * sin(ry) * cos(rx)
y = -distance * sin(rx)
z =  distance * cos(ry) * cos(rx)
```

实现内部先把弧度取负（`ry1 = -ry*pi/180`、`rx1 = -rx*pi/180`），最后把三个分量 `round(..., 6)`。`distance` 为 `0` 时得到 `[0.0, 0.0, 0.0]`；为负数时方向相反。

`mc_rotation_base_vector(ry, rx)` 返回 `[left, up, forward]`：

- `forward = mc_rotation_pos(1, ry, rx)`
- `up = mc_rotation_pos(1, ry, rx - 90)`
- `left = mc_rotation_pos(1, ry - 90, 0)`

三个向量都是三元列表，且分量已经被四舍五入到 6 位小数，所以它们只是**近似**单位正交基。`CommandClass/other.py:17` 的注释把顺序写成“右、上、前”，但函数实际返回以及 `calc_local` 的偏移注释（`other.py:19-20`）都是“左、上、前”；以实现为准。

### 2.4 `python_numpy.py` 的实现机制

- **定宽**：构造时用 `ctypes.c_float/c_double/c_byte/c_int16/c_int32/c_int64` 转换，得到 C 类型截断/回绕后的值；加、减、乘、整除、幂等结果重新调用 `self.__class__(...)`，按左操作数类型截断/回绕；**整数包装的真除法**（`/`、`/=`）例外，返回 `float64`，不再截断小数。
- **只读值**：`_Number.__setattr__`（`python_numpy.py:36-38`）只允许第一次写入 `value`，后续赋值抛 `RuntimeError`；`+=` 等不会原地修改，而是生成新对象并重新绑定名字。
- **实例缓存**：元类 `Numbur_Meta.__call__`（`python_numpy.py:11-21`）以**转换后的值**为缓存键（浮点类型用转换后值的 `hex()` 字符串，整数类型用回绕后的 `int`）缓存实例。每个包装类各自维护 `_memory`；缓存超过 131072 项时删掉最早插入的一项。`_memory` 是 `weakref.WeakValueDictionary`，未被外部引用的缓存对象会被自动回收。
- **纯 Python**：没有数组、广播、dtype、`np.sqrt` 等 NumPy 能力；`np` 只是模块别名。

## 3. 核心对象与属性

### 3.1 `constants.py` 模块常量

| 常量 | 位置 | 值/结构 | 含义与使用 |
| --- | --- | --- | --- |
| `DimensionID` | `constants.py:3` | `Literal["overworld", "nether", "the_end"]` | 维度名字符串的类型别名；`GameClass/dimension.py:613` 用作构造参数注解 |
| `DIMENSION_INFO` | `constants.py:5-9` | 3 个维度 → `scale/height/Time/translate` | 维度比例、建筑高度、是否启用时间、中文名；详见 3.1.1 |
| `MITRAX` | `constants.py:10-23` | `rotate`（0/90/180/270 度）和 `mirror`（none/x/z/xz）的 3×3 矩阵 | 方块旋转/镜像的矩阵表；本次检索未发现仓库内引用 |
| `HARDCORE_FILE` | `constants.py:25,45` | 打开中的 `zipfile.ZipFile`，导入完成后已关闭 | 仅用于导入期读取；结束后不可再用 |
| `COMMAND_BLOCK_LOAD_CHUNK` | `constants.py:26` | `set`，36 个 `(cx, cz)`，两轴各为 `range(100, 106)` | 主世界命令方块常加载区块；详见 3.1.2 |
| `__Extend_Data` | `constants.py:28` | `dict`，5 个键 | 私有缓存：`additional_data.json` 的完整内容，含未暴露的 `camera_perset` |

#### 3.1.1 `DIMENSION_INFO`

| 维度键 | `scale` | `height` `[min, max)` | `Time` | `translate` |
| --- | --- | --- | --- | --- |
| `overworld` | `1` | `[-64, 320]` | `True` | `主世界` |
| `nether` | `8` | `[0, 128]` | `False` | `下界` |
| `the_end` | `1` | `[0, 256]` | `False` | `末地` |

字段用途：

- `scale`：维度坐标比例。`CommandContext.with_dimension()`（`CommandClass/__private.py:109-115`）用 `scale1 / scale2` 同时缩放 `x`、`z`；`execute in` 编译（`CommandClass/sub_compiler_0.py:665-671`）则把 `x/z` 除以目标维度的 `scale`。`y` 不缩放。
- `height`：`Dimension.__init__` 设置 `HeightMin/HeightMax/Height`（`GameClass/dimension.py:618-627`）；命令侧 `testforblock` 用 `height[0] <= y < height[1]` 判断“世界之外”（`CommandClass/sub_compiler_3.py:585-587`）。
- `Time`：只有主世界为 `True`，`Dimension` 据此创建 `TimeManager`；世界 tick 也只有在主世界且 `dodaylightcycle` 为真时推进时间（`dimension.py:748-749`）。
- `translate`：中文显示名，用于命令上下文的轻量序列化（`CommandClass/__private.py:145`）。

#### 3.1.2 `COMMAND_BLOCK_LOAD_CHUNK`

- 取值：`(i, j) ∈ {100..105} × {100..105}`，共 36 个主世界区块；对应方块坐标 `x/z ∈ [1600, 1695]`。
- 维度加载：主世界加载这些区块时若内存中没有，直接建立空区块（`dimension.py:647-652`）。
- 保存：主世界保存这些区块时直接跳过（`dimension.py:666-669`）；`__reload_CB_chunk__()`（`dimension.py:679-682`）会重建空白区块；每刻计算加载集合时无条件加入这 36 个区块（`dimension.py:737-738`）。
- 执行：命令方块执行器只扫描这些区块的方块实体表（`GameClass/cb_run.py:117`，文件头说明见 `cb_run.py:6-10`）。
- 测试/界面也依赖该约定：`unit_tests/support.py:183-184` 明确说明“只扫描区块 100..105，即 x/z 在 1600~1695”；主窗口导出命令方块区域时遍历该集合（`main_source/main_window/display_ui.py:2467-2479`）。

### 3.2 压缩包数据驱动的常量

| 常量 | 数据源（`hardcore.zip` 成员 → 键） | 条目数 | 结构与含义 | 读取/使用位置 |
| --- | --- | --- | --- | --- |
| `GAMEMODE` | `additional_data.json` → `gamemode_type` | 10 | 别名/数字 → 模式编号：`0` survival、`1` creative、`2` adventure、`spectator` 为 `3` | `constants.py:29`；本次检索未发现其他引用 |
| `DIFFICULT` | `additional_data.json` → `difficult_type` | 12 | `peaceful`→0、`easy`→1、`normal`→2、`hard`→3，另含 `p/e/n/h` 和 `0..3` | `/difficulty` 编译时 `Constants.DIFFICULT[token]`（`CommandClass/sub_compiler_1.py:693-711`） |
| `HUD_TYPE` | `additional_data.json` → `hud_type` | 14 | 键为 HUD 元素名，值全为 `null` | `/hud` 参数校验（`CommandClass/sub_compiler_2.py:16-50`）；模拟器没有客户端界面状态，只校验名称 |
| `INPUT_PERMISSION` | `additional_data.json` → `input_permission` | 11 | 权限名 → 整数（1..12 等），项目只用键名做校验 | `/inputpermission` 校验（`sub_compiler_2.py:52-107`）；目标选择器 `haspermission` 校验（`selector.py:546-559`） |
| `BIOME` | `[SV]biome.json` | 88 | 群系 ID → `{"dimension": [...]}`，ID 带 `minecraft:` 前缀 | `/locate biome` 编译校验（`sub_compiler_2.py:200-205`）；`Dimension.get_closest_biome()` 按维度伪随机搜索（`dimension.py:757-788`） |
| `BLOCK_LOOT` | `[SV]block_loot.json` | 469（含 `global`） | 方块 ID → `{"rules": [...], "default_loot": {...}}`；`global` 提供 `tools`、`condition` | `LootTableManager.__init__` 赋值到 `self.LootBlock`（`GameClass/loot.py:16`）；`loot_from_block()` 按工具/附魔选掉落（`loot.py:26-73`） |
| `DAMAGE_CAUSE` | `[SV]damage_cause.json` | 36 | 伤害类型 → `bool`；仅 `override`、`self_destruct` 为 `true` | `/damage` 编译校验（`sub_compiler_1.py:561-565`）；`Entity.apply_damage()` 用该布尔决定是否跳过“受击后伤害免疫”的差值计算（`entity.py:1386-1396`） |
| `EFFECT` | `[SV]effect.json` | 37 | 效果名 → `null` | 实体效果组件的增删/查 NBT 时校验（`entity.py:268,325`）；`/effect` 校验和清除全部效果（`sub_compiler_1.py:744-768`） |
| `ENCHANT` | `[SV]enchant.json` | 42 | 附魔名 → `{"id": 数字ID, "max_lvl": 上限}` | `/enchant` 名称/数字 ID 解析与等级上限（`sub_compiler_1.py:798-833`）；物品附魔组件（`GameClass/item.py:97,107`） |
| `ENTITY_SLOT` | `[SV]entity_slot.json` | 14 | 槽位名 → `null` | `constants.py:39`；本次检索未发现其他引用 |
| `GAMERULE` | `[SV]gamerule.json` | 38 | 规则名 → `{"default"}` 或 `{"default","min","max"}` | `GameRuleManager` 校验和遍历（`GameClass/world.py:59-84`）；`/gamerule`（`sub_compiler_1.py:1064-1122`）。详见 3.2.1 |
| `STRUCTURE` | `[SV]location.json` | 35 | 结构 ID（带 `minecraft:` 前缀）→ `{"dimension": [...]}` | `/locate structure` 校验（`sub_compiler_2.py:206-211`）；`Dimension.get_closest_structure()`（`dimension.py:790-819`） |
| `TRANSLATE_ID` | `translate.json` | 13 类（共 5130 项） | 分类标签（如 `[物品]`）→ `{ID: 中文名}` | `entity.py:1173,1176`（物品/实体显示名）、`selector.py:113`（按名称匹配）、`main_source/main_window/display_ui.py:284-285`（ID 搜索） |

补充说明：

- 表中“条目数”是对当前 `hardcore.zip` 的静态统计；不同压缩包版本数量会变化，调用方不应硬编码数量。
- `GAMEMODE`、`HUD_TYPE`、`INPUT_PERMISSION`、`EFFECT`、`ENTITY_SLOT` 的值在项目里基本只用到“键是否存在”，值的类型/数值仅在对应业务代码需要时读取。
- `DAMAGE_CAUSE` 的布尔值不是“是否合法”的含义：键是否存在表示伤害类型是否被 `/damage` 接受，值表示是否属于不参与受伤冷却差值计算的 `override/self_destruct` 一类（`entity.py:1390-1393`）。
- `STRUCTURE` 的常量名与文件 `[SV]location.json` 不同；`[SV]biome.json`、`[SV]location.json` 都使用带命名空间的 ID，而 `EFFECT`、`ENCHANT`、`GAMERULE` 的键通常不带 `minecraft:`。
- `additional_data.json` 中的 `camera_perset`（6 个相机模式，值为 `null`）未导出为常量，`GameClass/thread.py:46` 直接读取供相机命令使用。

#### 3.2.1 `GAMERULE` 细节

38 条规则名：

`commandblockoutput`、`commandblocksenabled`、`dodaylightcycle`、`doentitydrops`、`dofiretick`、`doimmediaterespawn`、`doinsomnia`、`dolimitedcrafting`、`domobloot`、`domobspawning`、`dotiledrops`、`doweathercycle`、`drowningdamage`、`falldamage`、`firedamage`、`freezedamage`、`functioncommandlimit`、`keepinventory`、`maxcommandchainlength`、`mobgriefing`、`naturalregeneration`、`playerssleepingpercentage`、`playerwaypoints`、`projectilescanbreakblocks`、`pvp`、`randomtickspeed`、`recipesunlock`、`respawnblocksexplode`、`sendcommandfeedback`、`showbordereffect`、`showcoordinates`、`showdaysplayed`、`showdeathmessages`、`showrecipemessages`、`showtags`、`spawnradius`、`tntexplodes`、`tntexplosiondropdecay`。

其中 5 条为整数规则（含范围），其余为布尔规则：

| 整数规则 | `default` | `min` | `max` |
| --- | --- | --- | --- |
| `functioncommandlimit` | 10000 | 0 | 10000 |
| `maxcommandchainlength` | 65536 | 0 | 2147483647 |
| `playerssleepingpercentage` | 10 | -2147483648 | 2147483647 |
| `randomtickspeed` | 3 | 0 | 10000 |
| `spawnradius` | 10 | 0 | 10000 |

布尔规则只包含 `default`。`GameRuleManager` 在赋值时检查“名字存在、类型与默认值一致、整数在 min..max 内”，不满足就静默忽略（`world.py:59-68`），而 `/gamerule` 编译器会提前拦截非法值（`sub_compiler_1.py:1093-1101`）。注意 `default` 与 `GameRuleManager.__init__` 中硬编码的初始值存在不一致，见第 5 节。

### 3.3 `hardcore.zip` 全部数据文件

`constants.py` 只读取其中的 SV 表、`additional_data.json` 和 `translate.json`；其余 BP/RP 文件由 `GameClass/thread.py:7,33-46,290` 打开并读入 `StartupGameSource` 的字典中；资源包/行为包加载流程会在此基础上合并用户包（例如方块注册见 `thread.py:233-256`，物品注册见 `258-332`）。

| 文件 | 条目数 | 结构 | 角色 |
| --- | --- | --- | --- |
| `additional_data.json` | 5 | 5 个键：`gamemode_type`、`difficult_type`、`camera_perset`、`hud_type`、`input_permission` | 枚举与权限数据；除 `camera_perset` 外的 4 个经 `Constants` 暴露，`camera_perset` 由线程模块直接读取 |
| `translate.json` | 13 类 / 5130 项 | 分类标签 → 名称映射 | UI 搜索、实体/物品显示名、选择器名称匹配 |
| `[SV]biome.json` | 88 | `{群系ID: {"dimension": [维度名...]}}` | `/locate biome` 的合法 ID 与维度归属；伪随机搜索的候选集合 |
| `[SV]location.json` | 35 | `{结构ID: {"dimension": [维度名...]}}` | `/locate structure` 的合法 ID 与维度归属；常量名 `STRUCTURE` |
| `[SV]block_loot.json` | 469 | `global` + 各方块规则/默认掉落 | 方块掉落表，由 `LootTableManager.loot_from_block()` 使用 |
| `[SV]damage_cause.json` | 36 | `{伤害类型: bool}` | `/damage` 参数校验与 `Entity.apply_damage()` 的免疫处理 |
| `[SV]effect.json` | 37 | `{效果名: null}` | 效果名称合法性表 |
| `[SV]enchant.json` | 42 | `{附魔名: {"id": int, "max_lvl": int}}` | 附魔解析、等级上限；线程模块为物品附魔能力读取键集（`thread.py:290`） |
| `[SV]entity_slot.json` | 14 | `{槽位名: null}` | 槽位名清单；当前代码未引用 |
| `[SV]gamerule.json` | 38 | `{规则名: {"default": ..., [min, max]}}` | 游戏规则名称、类型与范围；见 3.2.1 |
| `[BP]block.json` | 1265 | `{方块ID: null}`（静态数据全为 null） | 内置方块 ID 注册表；加载行为包时 `GameSource.BLOCK` 可能被替换为 `{"block_state":..., "block_loot":...}` 或保持 `None` |
| `[BP]entity.json` | 127 | `{实体ID: {"description", "components", "component_groups", "events"}}` | 实体定义；实体组件的装配与行为数据来源（`GameClass/entity.py` 中多处读取 `GameSource.ENTITY`） |
| `[BP]item.json` | 1624 | `{物品ID: {}}` 或含 `max_count`/`damage`/`wear_slot`/`can_enchant` | 内置物品属性；物品堆叠数、耐久、可附魔槽位 |
| `[BP]recipe.json` | 4112 | `{配方ID: null}` | 配方 ID 注册表；配方面板/解锁命令校验 |
| `[BP]loot_table.json` | 308 | 战利品表名 → `{"pools": [...]}` | 箱子、钓鱼等战利品生成；`GameSource.LOOT_TABLE` |
| `[BP]feature.json` | 286 | `{地物ID: null}` | `/place feature` 等命令的地物 ID 校验 |
| `[BP]feature_rule.json` | 170 | `{规则ID: null}` | `/place featurerule` 等命令的地物规则 ID 校验 |
| `[RP]animations.json` | 547 | `{动画ID: null}` | `/playanimation` 动画 ID 校验 |
| `[RP]animation_controller.json` | 189 | `{控制器ID: null}` | 动画控制器 ID 注册表；载入 `GameSource.ANIMATION_CONTROLLER`，当前命令代码未检索到读取 |
| `[RP]fog.json` | 80 | `{雾ID: null}` | `/fog` 的雾 ID 校验 |
| `[RP]particle.json` | 183 | `{粒子ID: null}` | `/particle` 的粒子 ID 校验 |
| `[RP]sound.json` | 1851 | `{声音ID: null}` | `/playsound`、`/music` 等声音 ID 校验 |

### 3.4 `math_func.py`

#### 3.4.1 自由函数

| 函数 | 签名（按源码） | 返回 | 说明 |
| --- | --- | --- | --- |
| `mc_rotation_pos` | `(distance: float, ry: float, rx: float)` | `[x, y, z]`（Python `list[float]`） | 从 yaw/pitch 和距离生成世界方向向量；结果各分量保留 6 位小数；不校验角度范围，`ry/rx` 可任意取值 |
| `mc_rotation_base_vector` | `(ry: float, rx: float)` | `[left, up, forward]`，每个是三元 `list[float]` | 由 `mc_rotation_pos` 组合出的局部基；分量同样四舍五入到 6 位；不要求输入先归一化 |

示例：

```python
from main_source.bedrock_edition import MathFunction

MathFunction.mc_rotation_pos(10, 0, 0)       # [0.0, 0.0, 10.0]，朝南
MathFunction.mc_rotation_pos(10, 90, 0)      # [-10.0, 0.0, 0.0]，朝西
MathFunction.mc_rotation_pos(1, 0, 90)       # [0.0, -1.0, 0.0]，pitch 正向下
left, up, forward = MathFunction.mc_rotation_base_vector(0, 0)
# 结果约为 [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]
```

#### 3.4.2 `Vector3`

构造：`Vector3(x=0.0, y=0.0, z=0.0)`；三个分量构造时转为 `np.float32`（`math_func.py:26-29`），即使传入 `float`/`int`。`__slots__` 只允许 `x/y/z`，不能附加任意属性。

| 属性 | 类型 | 默认值 | 含义/可变性 |
| --- | --- | --- | --- |
| `x` | `np.float32` | `0.0` | 东/西分量；可直接重新赋值 |
| `y` | `np.float32` | `0.0` | 上/下分量；可直接重新赋值 |
| `z` | `np.float32` | `0.0` | 南/北分量；可直接重新赋值 |

| 方法 | 签名/用法 | 返回 | 说明 |
| --- | --- | --- | --- |
| `__add__` | `v + other` | `Vector3` | 逐分量相加；不做类型检查，依赖另一对象有 `x/y/z` |
| `__sub__` | `v - other` | `Vector3` | 逐分量相减 |
| `__mul__` | `v * scalar` | `Vector3` | 标量乘法；`scalar` 为数值对象（含 `np.float32`） |
| `__rmul__` | `scalar * v` | `Vector3` | 直接转发到 `v * scalar` |
| `__truediv__` | `v / scalar` | `Vector3` | 标量为 0 时抛 `ZeroDivisionError`；结果仍用 `np.float32` 包装 |
| `__neg__` | `-v` | `Vector3` | 三分量取负 |
| `dot` | `v.dot(other)` | `np.float32` | 点积；通过包装类型的乘法/加法实现 |
| `cross` | `v.cross(other)` | `Vector3` | 叉积 |
| `length` | `v.length()` | `np.float32` | `sqrt(x²+y²+z²)`；内部使用 `math.sqrt` |
| `length_squared` | `v.length_squared()` | `np.float32` | 平方和 |
| `normalize` | `v.normalize()` | `Vector3` | 长度为零时抛 `ValueError` |
| `to_minecraft_rotation` | `v.to_minecraft_rotation()` | `(yaw, pitch)`（Python `float` 二元组） | 反推视角；长度平方 `< 1e-12` 时返回 `(0.0, 0.0)`；角度归一化并保留 6 位小数 |
| `__repr__` | `repr(v)` | `str` | `Vector3(x, y, z)` |
| `__iter__` | `for i in v` | 迭代器 | 依次产出 `x/y/z` |
| `__getitem__` | `v[0]`、`v[1]`、`v[2]` | `np.float32`，其他键为 `None` | 不是 `IndexError`；切片、负索引、越界索引都返回 `None` |

说明：

- `Vector3` 没有定义 `__eq__`，因此按对象身份判等、默认按对象身份哈希；需要比较内容时自行比较三个分量。
- `to_minecraft_rotation` 公式为 `ry = normalize_deg(degrees(atan2(dz, dx)) - 90)`，`rx = -degrees(atan2(dy, hypot(dx, dz)))`；`ry` 归一化到 `[-180, 180)`，因此正北通常表示为 `-180.0`。
- 示例：

```python
from main_source.bedrock_edition import MathFunction

v = MathFunction.Vector3(0, 0, 10)
yaw, pitch = v.to_minecraft_rotation()       # (0.0, 0.0)，朝南
back = MathFunction.mc_rotation_pos(10, yaw, pitch)

norm = MathFunction.Vector3(3, 4, 0).normalize()
assert abs(float(norm.length()) - 1.0) < 1e-6
```

#### 3.4.3 `Matrix4x4`

构造：`Matrix4x4(m)`，`m` 必须是 4 行 × 4 列的数值列表；否则抛 `ValueError`。构造时对输入做一次列表复制并把所有元素转为 `np.float32`，所以外部之后修改原列表不会影响矩阵。

| 属性 | 类型 | 含义 |
| --- | --- | --- |
| `m` | `list[list[np.float32]]`（4×4） | 按行存储的齐次变换矩阵；平移量位于第 4 列（`m[0][3]`、`m[1][3]`、`m[2][3]`） |

| 方法 | 签名/用法 | 返回 | 说明 |
| --- | --- | --- | --- |
| `Matrix4x4.identity()` | 类方法 | `Matrix4x4` | 单位矩阵 |
| `Matrix4x4.translation(x, y, z)` | 类方法 | `Matrix4x4` | 平移矩阵 |
| `Matrix4x4.scale(sx, sy, sz)` | 类方法 | `Matrix4x4` | 缩放矩阵 |
| `Matrix4x4.from_minecraft_rotation(ry, rx)` | 类方法 | `Matrix4x4` | 由 yaw/pitch 构造旋转基矩阵；第 0~2 列依次是 `left/up/forward`，底部齐次行为 `[0,0,0,1]` |
| `__add__` | `A + B` | `Matrix4x4` | 逐元素相加；`B` 不是 `Matrix4x4` 时抛 `TypeError`；齐次行也参与 |
| `__sub__` | `A - B` | `Matrix4x4` | 逐元素相减；规则同加法 |
| `__mul__` | `A * vector` | `Vector3` | 按齐次坐标 `(x,y,z,1)` 变换并除以 `w`；`w == 0` 时抛 `ZeroDivisionError`；只接受 `Vector3`（未做显式类型检查） |
| `transform_point(point)` | `A.transform_point(v)` | `Vector3` | 等价于 `A * v`，包含平移 |
| `transform_vector(vector)` | `A.transform_vector(v)` | `Vector3` | 忽略平移（`w = 0`）；不做除以 `w` |
| `__repr__` | `repr(A)` | `str` | 四行、每行四列，按 16 位小数格式化 `.value` |

约定说明：

- 矩阵按**列向量**约定使用，`from_minecraft_rotation(ry, rx)` 的列是本地坐标轴 `[left, up, forward]`。因此 `transform_vector(Vector3(l, u, f))` 的结果是 `left*l + up*u + forward*f`，与 `CommandClass/other.py:14-26` 的本地坐标计算一致。
- 没有矩阵乘法（也没有 `__matmul__`）、转置、求逆、比较运算；需要组合变换时应自行展开矩阵元素或用连续调用 `transform_point/transform_vector`。
- 矩阵分量同样是 `np.float32`，大坐标下存在 float32 精度限制。
- 示例：

```python
from main_source.bedrock_edition import MathFunction

rot = MathFunction.Matrix4x4.from_minecraft_rotation(90, 0)
world_vector = rot.transform_vector(MathFunction.Vector3(0, 0, 1))
# 朝西：约为 Vector3(-1.0, 0.0, 0.0)

point = MathFunction.Matrix4x4.translation(10, 20, 30).transform_point(
    MathFunction.Vector3(1, 2, 3)
)   # 约为 Vector3(11.0, 22.0, 33.0)
```

### 3.5 `python_numpy.py`

#### 3.5.1 数值类型

| 类型 | 底层 C 类型 | 构造转换 | 范围/语义 | 项目中的典型用途 |
| --- | --- | --- | --- | --- |
| `float32` | `ctypes.c_float` | `float(value)` | IEEE-754 单精度；赋值/运算后按单精度舍入 | 坐标、旋转、运动、`Vector3`/`Matrix4x4` 分量 |
| `float64` | `ctypes.c_double` | `float(value)` | 双精度 | 备用浮点类型 |
| `int8` | `ctypes.c_byte` | `float(value).__trunc__()` | 有符号 8 位（-128..127），越界按二进制回绕 | 物品 `Count` |
| `int16` | `ctypes.c_int16` | `int(value)` | 有符号 16 位（-32768..32767），越界回绕 | 物品 `Damage`、实体 `Fire` |
| `int32` | `ctypes.c_int32` | `int(value)` | 有符号 32 位，越界回绕 | 计分板分数、世界刻、维度时间、实体 `DeathTime`/`PortalCooldown` |
| `int64` | `ctypes.c_int64` | `int(value)` | 有符号 64 位，越界回绕 | 备用整数类型 |

构造行为：

- 六个类的构造签名都写有默认值 `value=...`（省略号），但元类 `Numbur_Meta.__call__` 要求至少传入一个位置参数，因此**正常调用不能省略值**：`np.int32()` 会在元类层抛 `TypeError`。
- 元类 `Numbur_Meta.__call__(self, v)` 只接受名为 `v` 的位置参数；类 `__init__(self, value=...)` 的 `value` 不会成为可用的关键字参数，因此 `np.float32(value=1.5)` 也会抛 `TypeError`，应统一写位置参数 `np.float32(1.5)`。
- 字符串也可传入（例如 `np.float32("1.5")` 会走 `float(value)`）；`int8` 还会先转成 `float` 再截断。
- 浮点转整数类型按向零截断：`np.int32(2.9)` 得到 `2`，`np.int32(-2.9)` 得到 `-2`；随后按 C 类型宽度回绕。
- `np.float32(1.1)` 的实际值是单精度近似 `1.100000023841858`（`unit_tests/test_10_math_vector.py:15-17`）。
- 六个类都定义在模块级，`NUMBER_TYPE_TUPLE = (float32, float64, int8, int16, int32, int64)`（`python_numpy.py:319`），供需要枚举/识别包装类型的代码使用；内部运算通过 `_unwrap` 统一处理，不依赖该元组。

#### 3.5.2 属性、缓存与不可变性

| 项目 | 行为 | 位置 |
| --- | --- | --- |
| `.value` | 保存转换后的 Python 原生 `int`/`float`；第一次构造写入后不可再赋值，第二次赋值抛 `RuntimeError("value属性无法被重新赋值")` | `python_numpy.py:36-38` |
| 实例缓存 | 相同类的相同**转换后数值**返回同一对象：`np.float32("1.5") is np.float32(1.5)`、`np.int8(200) is np.int8(-56)`；`-0.0` 与 `0.0` 的浮点键不同，不共用对象；每个类单独缓存 | `python_numpy.py:11-30` |
| 缓存上限/回收 | 缓存长度超过 131072 时删除一个最早插入的键；`_memory` 使用弱引用值，未被引用的对象会被 GC 回收 | `python_numpy.py:11-21` |
| 数值读回 | `int()`/`float()`/`complex()` 返回 Python 原生值；`.value` 也是原生值，便于写 NBT/JSON/struct | `python_numpy.py:145-149` |
| 哈希/真假 | `hash()` 委托给底层原生值，因此与同值原生数可混用作字典键；`bool()` 委托到底层值 | `python_numpy.py:40-44` |
| 可变性 | 包装对象本身不可变；`x += 1` 实际是重新绑定为新对象；若要修改列表中元素，需写回列表（`pos[0] += ...`） | — |

#### 3.5.3 运算、比较与异常

以下行为默认返回**左操作数所属的包装类**（`self.__class__(...)`），因此整数类型的加、减、乘、整除、幂结果会再次截断/回绕；**整数包装的 `/` 是例外，返回 `float64`**。

| 类别 | 支持的方法 | 行为 | 源码语义/注意点 |
| --- | --- | --- | --- |
| 加、减、乘、幂 | `+ - * **` 及 `__r...__`/`__i...__` | 另一方为 `int`/`float` 或包装数；结果为左操作数类型 | 整数结果仍按目标类型截断/回绕 |
| 真除法 | `/` 及 `__r...__`/`__i...__` | 浮点包装返回同类型；整数包装返回 `float64` | `np.int32(7) / 2` → `float64(3.5)`；`2 / np.int32(4)` → `float64(0.5)`；`x /= 2` 后 `x` 为 `float64` |
| 整除 | `//`、`__rfloordiv__`、`__ifloordiv__` | 结果为左操作数类型（整数包装会截断） | 右侧支持 `int`/`float` 或包装数，不再因混合浮点抛 `AttributeError` |
| 取模/divmod | `%`、`divmod`、`__r...__`、`__i...__`（`divmod` 仅 `_Int`） | 结果为包装数或 `(商, 余数)` | `float32` 也支持 `%`；右侧支持 `int`/`float` 或包装数 |
| 位运算 | `& | ^ ~` 及反射/原地方法（仅 `_Int`） | 结果为整数包装 | 对象可为 `int` 或包装整数；无浮点支持 |
| 移位 | `<< >>` 及反射/原地方法（仅 `_Int`） | 结果为整数包装，遵循 Python 左/右移语义 | 已实现 `__rlshift__`/`__rrshift__`/`__ilshift__`/`__irshift__` |
| 比较 | `< <= > >= == !=` | 返回 Python `bool`；先把包装数取出 `.value` 再比较 | 与不兼容类型做排序比较由 Python 抛 `TypeError`；`np.float32(1) == "1"` 为 `False` |
| 一元运算 | `-x`、`+x`、`abs(x)` | 返回同类型包装 | — |
| 类型转换 | `int()`、`float()`、`complex()`、`round(x, ndigits=None)`、`math.floor/ceil/trunc` | 返回 Python 原生值 | `ndigits` 可省略，`round(np.float32(1.5)) == 2` |
| 字符串 | `str(x)`、`repr(x)` | 返回底层值的字符串（无类型前缀） | `repr(np.int32(7)) == "7"` |
| 索引 | `__index__`（仅 `_Int`） | 返回底层 `int`，可用于列表索引 | 浮点包装不提供 |

所有运算不支持真正的 NumPy 数组/广播；`_Number` 的运算分支通过 `_unwrap` 先取包装对象的 `.value`，其它对象原样交给 Python 运算符，因此不兼容类型通常得到 Python 的 `TypeError`/`ValueError`。

#### 3.5.4 在本项目中的使用

| 使用位置 | 包装类型 | 说明 |
| --- | --- | --- |
| `GameClass/entity.py:1072-1074` | `Pos`/`Rotation`/`Motion` 为 `np.float32` 列表 | 实体位置、朝向、速度；传入 NBT 时转为 `float`（`entity.py:1193-1195`） |
| `GameClass/entity.py:1082-1085` | `Fire` (`np.int16`)、`DeathTime` (`np.int32`)、`FallDistance` (`np.float32`)、`PortalCooldown` (`np.int32`) | 实体状态字段 |
| `GameClass/world.py:316,323` | `CurrentTick` (`np.int32`)、`SpawnLocation` (`np.float32`) | 世界刻与出生点 |
| `GameClass/world.py:120,146-155,296` | 计分板分数 `np.int32` | 目标分数存储与反序列化 |
| `GameClass/item.py:140-141` | `Count` (`np.int8`)、`Damage` (`np.int16`) | 物品堆叠数与数据值 |
| `GameClass/loot.py:165-166` | 耐久损耗 `np.int32` | 掉落物品的耐久计算 |
| `GameClass/dimension.py:411-418,428,452` | 时间 `np.int32` | `TimeManager` 时间与常量 `TicksPerDay`/`TicksPerSecond` |
| `CommandClass/__private.py:88-93,128-137` | 上下文位置/旋转 `np.float32` | 命令上下文位置、旋转与二进制序列化（`.value` + `struct.pack`） |
| `CommandClass/selector.py:293-310` | 选择器坐标 `np.float32` | 相对/绝对坐标叠加 |
| `math_func.py:27-29,119` | `Vector3`、`Matrix4x4` 分量 `np.float32` | 向量/矩阵计算 |
| `GameClass/world.py:154` | `np.int32(value)` | 对外分数统一转换为 32 位 |
| `GameClass/thread.py:954,963` | `np.float32` | 传送/旋转时写回实体字段 |

使用注意：JSON 序列化不能直接序列化包装对象，现有代码通常显式写 `.value` 或 `float()/int()`（例如 `world.py:367,373`、`dimension.py:446-447`）；自己写持久化时也应这样转换。

## 4. API 调用方法

### 4.1 推荐导入路径

```python
# 包内统一入口
from main_source.bedrock_edition import Constants, MathFunction, np

# 单模块入口
from main_source.bedrock_edition import constants as C
from main_source.bedrock_edition import python_numpy as Num
from main_source.bedrock_edition.math_func import Vector3, Matrix4x4, mc_rotation_pos
```

导入会触发内置压缩包读取，并且 `np` 不是 NumPy；若项目内已有真正的 NumPy，请注意命名冲突。

### 4.2 常量使用示例

```python
from main_source.bedrock_edition import Constants

# 维度信息
assert Constants.DIMENSION_INFO["nether"]["scale"] == 8
assert Constants.DIMENSION_INFO["overworld"]["height"] == [-64, 320]

# 枚举/校验表
assert Constants.DIFFICULT["hard"] == 3
assert Constants.ENCHANT["sharpness"]["max_lvl"] == 5
assert "speed" in Constants.EFFECT
assert "minecraft:bamboo_jungle" in Constants.BIOME
assert "overworld" in Constants.BIOME["minecraft:bamboo_jungle"]["dimension"]
assert (100, 100) in Constants.COMMAND_BLOCK_LOAD_CHUNK

# 显示名（分类标签是硬编码的；键不一定带 minecraft: 前缀）
name = Constants.TRANSLATE_ID["[物品]"].get("acacia_boat", "item.acacia_boat.name")

# 规则表读法：数据表里的默认值不等于运行时实际初始值，见第 5 节
rule = Constants.GAMERULE["spawnradius"]      # {"default": 10, "min": 0, "max": 10000}
```

如果确实需要读取压缩包里其他成员（BP/RP），不要复用 `Constants.HARDCORE_FILE`（它已关闭），应重新打开：

```python
import json, zipfile
from pathlib import Path
from main_source.bedrock_edition import constants as C

zip_path = Path(C.__file__).with_name("hardcore.zip")
with zipfile.ZipFile(zip_path, "r") as z:
    sounds = json.loads(z.read("[RP]sound.json"))
```

通常不需要这样做：`GameSource` 已在启动时把 BP/RP 表读入内存，消耗这些数据时应通过 `GameSource` 或 `Constants`。

### 4.3 数学 API 使用示例

```python
from main_source.bedrock_edition import MathFunction

# 方向向量 → yaw/pitch
origin = [0.0, 64.0, 0.0]
target = [10.0, 64.0, 0.0]
direction = MathFunction.Vector3(target[0]-origin[0],
                                 target[1]-origin[1],
                                 target[2]-origin[2])
yaw, pitch = direction.to_minecraft_rotation()      # (-90.0, 0.0)，朝东

# yaw/pitch → 单位方向
fx, fy, fz = MathFunction.mc_rotation_pos(1, yaw, pitch)

# 本地坐标偏移 → 世界偏移
rot = MathFunction.Matrix4x4.from_minecraft_rotation(yaw, pitch)
local_offset = MathFunction.Vector3(0.0, 0.0, 2.0)   # 向前 2 格
world_offset = rot.transform_vector(local_offset)
```

`CommandClass/other.py:14-26` 的 `calc_local()` 就是把上述步骤与执行点相加，并把结果各轴钳制在 `[-30000000, 30000000]`；`Pos_Compiler()`（`other.py:40-72`）负责解析 `^` 本地坐标以及绝对/相对坐标。

参数与异常要点：

- `mc_rotation_pos`/`mc_rotation_base_vector`：没有参数校验；`distance` 可正可负；返回普通列表（不是 `Vector3`）。
- `Vector3`：`/0` 抛 `ZeroDivisionError`，零向量 `normalize()` 抛 `ValueError`；`to_minecraft_rotation()` 对零向量返回 `(0.0, 0.0)`；`v[非0/1/2]` 返回 `None`。
- `Matrix4x4`：构造参数不是 4×4 时抛 `ValueError`；`+`/`-` 右侧不是矩阵时抛 `TypeError`；矩阵乘向量时 `w=0` 抛 `ZeroDivisionError`。
- 不建议把 `Matrix4x4.__add__/__sub__` 的结果继续当作仿射变换使用（见第 5 节）。

### 4.4 `python_numpy` 使用示例

```python
from main_source.bedrock_edition import np

speed = np.float32(1.1)        # 单精度近似 1.100000023841858
slot = np.int8(200)            # -56，c_byte 回绕
score = np.int32(7)
score += 1                     # 生成并绑定新的 int32 实例

assert isinstance(slot, np.int8)
assert slot.value == -56
assert hash(np.float32(1)) == hash(1)
assert np.float32(3.5) is np.float32(3.5)   # 元类缓存

# 0 参数调用不可用；需要显式传值
# np.int32()  # -> TypeError
```

与原生数值混用时可正常计算；通常结果类型跟随左操作数，**整数包装的 `/` 除外（返回 `float64`）**：

```python
np.float32(1) + 2          # float32(3.0)
2 + np.float32(1)          # float32(3.0)
np.int32(7) + 2            # int32(9)
np.int8(120) + 10          # int8(-126)，回绕
np.int32(7) / 2            # float64(3.5)
np.int32(7) // 2.0         # int32(3)
round(np.float32(1.5))     # 2（Python 原生 int）
```

`python_numpy` 的移位、整数真除、`round`、混合类型运算与缓存键修复已由 `unit_tests/test_10_math_vector.py` 的回归用例覆盖。

### 4.5 常见坑

1. **不要把它当 NumPy**：没有 `np.array`、`np.sqrt`、广播和 dtype；需要数学函数时导入 Python `math`。
2. **`isinstance` 检查不认包装类型**：`isinstance(np.int32(1), int)` 为 `False`。项目里很多分支写法是 `isinstance(x, (int, float))`，直接传包装对象会走另一条路径；必要时用 `.value` 或 `int()`/`float()` 转换。
3. **整数包装的 `/` 返回 `float64`**：不再截断；`//` 仍返回左操作数类型，可能截断小数。
4. **混合类型运算**：`int`/`float` 与包装数可以互算；不兼容类型由 Python 抛 `TypeError`，不再因直接访问 `.value` 抛 `AttributeError`。
5. **局部坐标基的方向**：`mc_rotation_base_vector` 返回顺序是 `[left, up, forward]`；`CommandClass/other.py:17` 的“右、上、前”注释是笔误。
6. **`round(x)` 单参数可用**：`ndigits` 默认 `None`；包装数的 `__format__` 仍没有为格式说明单独实现，需要格式化时先 `float()/int()`。
7. **缓存共享与 `.value` 只读**：两个相同数值可能是同一对象；不要试图通过改 `.value` 原地更新数据，也不要依赖“每次构造都是新对象”。
8. **压缩包句柄已关闭**：`Constants.HARDCORE_FILE` 只在导入期可用；运行期修改压缩包不会影响已加载常量。
9. **构造参数只能位置传入**：包装类由自定义元类拦截调用，`np.int32(value=1)` 这类看似符合类签名的写法不可用；请写 `np.int32(1)`。

