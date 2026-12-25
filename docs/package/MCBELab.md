# MCBELab：基岩版方块、物品与实体数据转换库

> 所属：`package/MCBELab/`；文档范围：`__init__.py`、`block.py`、`block_entity.py`、`block_color.py`、`item.py`、`entity.py`、`translate.py` 及 `res/` 下全部资源文件。
> 本文为静态阅读整理，未修改源文件，也未运行项目代码；代码块均为“用法示例”。行号取自 `read` 工具。
> 相关文档：[python_nbt](python_nbt.md)、[MCStructureManage](MCStructureManage.md)、[MCStructureManage 格式](MCStructureManage_formats.md)、[MCBEWorld](MCBEWorld.md)、[世界、方块与存储](../bedrock_edition/world_storage.md)、[实体与物品](../bedrock_edition/entity_item.md)、[支撑层](../bedrock_edition/support.md)。

## 1. 功能概述

`MCBELab` 是项目的“基岩版数据边界层”：它不读写世界存档，也不执行命令，而是集中维护方块状态表、旧版数据值表、Java→基岩方块映射、方块颜色表、物品/附魔 ID 表、实体 NBT 模板和中文翻译表，并对外提供纯函数式的查表与转换。

### 1.1 主要职责

- **方块 ID/状态规范化**：补全 `minecraft:` 命名空间，把新版扁平化 ID 降级为旧版 ID + 状态，按整数数据值或状态字符串/字典补齐并过滤状态。
- **数据值与状态互转**：`TransforDatavalue` 从旧版 `ID + states` 求数值 ID 与数据值；`RunawayDataValueTransforBlock` 从 `ID + 数据值` 还原状态（面向网易格式的数据值表）。
- **旧版与跑路格式互转**：`RunawayTransforBlock` / `BlockTransforRunaway` 处理 `block.state` 点号形式；`UpgradeBlock` 把旧方块 + 原始状态升级为扁平化新 ID。
- **Java 版 → 基岩版**：`JE_Transfor_BE_Block` 按“Identifier → 专用状态正则表 → 通用 State 表 → Special 位掩码”四步转换 Java 方块 ID 与属性。
- **方块实体 NBT 模板**：容器、命令方块、告示牌、床、旗帜、头颅的默认 `TAG_Compound` 生成与类型判定。
- **实体模板**：从 `entityNBT.gzip` 按实体 ID 复制模板，写入位置、随机 UniqueID 与可选 CustomName。
- **颜色与翻译**：`ResolveBlockColor` 解析方块 RGBA；`ItemTranslateData` / `BlockTranslateData` / `EntityTranslateData` 提供中文名。
- **物品升级与附魔**：`UpgradeItem` 把旧物品 ID（含 aux 数据值）映射为新 ID；`EnchantID` 是附魔数字 ID 的顺序表。

### 1.2 依赖与导入约束

- 依赖项目自带的 `package.python_nbt`（别名 `nbt`）：`block_entity.py` 用 `NBT_Builder` 构造标签，`entity.py` 用 `read_from_nbt_file` 读取模板，`__init__.py:22` 执行 `from .. import python_nbt as nbt`。
- 依赖 `res/` 下 6 个 JSON 与 1 个 gzip 数据文件；这些文件在导入时即被加载到模块级变量（`block.py:6-10`、`translate.py:4`、`entity.py:6,8-23`）。
- 因为使用相对导入 `from .. import python_nbt` 和 `from . import nbt`，本包必须作为 `package` 的子包导入，不能把 `MCBELab/` 单独当作顶层包加载。
- 与其它包的关系：被 [MCStructureManage](MCStructureManage.md)（方块/结构编解码）、[MCBEWorld](MCBEWorld.md)（方块类型规范化）、`GameClass/item.py`、`GameClass/block.py`、`GameClass/thread.py` 和 `CommandClass/other.py` 使用。它不反向依赖这些模块。

### 1.3 典型调用链

1. 命令 `setblock`/`fill`：命令参数解析 → `BlockPermutation(name, states)` → `TransforBlock` → （需要时）`UpgradeBlock`；方块实体默认 NBT 由 `GenerateBlockEntityNBT` 提供。
2. 读取 `.schem` 结构：旧数字方块 ID + 数据值 → `RunawayDataValueTransforBlock` → 状态字典 → `Block` → `TransforDatavalue`/`BlockTransforRunaway` 反向编码。
3. 读取 `.schem`/`.litematica`（Java 格式）：`JE_Transfor_BE_Block` → 基岩方块状态；结构解码时 `GetNbtUID` 标记需要方块实体的方块。
4. 读取 `.mcstructure`/世界保存：`GenerateBlockEntityNBT` 生成模板后，由上层填充真实容器、告示牌、命令方块数据；`GenerateEntity` 生成实体模板。
5. 2D 预览或方块颜色查询：`ResolveBlockColor(block_id, states)` → `(r, g, b, 1)`。

## 2. 代码结构

### 2.1 文件目录

```text
package/MCBELab/
├── __init__.py          包根导出；导入 python_nbt 别名 nbt，并重导出各子模块函数/常量
├── block.py             方块表与转换核心：TransforBlock、数据值转换、JE 转换、状态解析器
├── block_entity.py      方块实体 NBT 构造、GetNbtUID/GetNbtID、ContainerNBT_ID
├── block_color.py       BLOCK_COLORS 大颜色表、AIR_BLOCKS、ResolveBlockColor
├── item.py              EnchantID、ITEM_ID_UPGRADE_MAP、UpgradeItem
├── entity.py            entityNBT.gzip 读取（InitEntityNBT）与 GenerateEntity
├── translate.py         从 translate.json 导出 Item/Block/Entity 三个中文字典
└── res/
    ├── blockstate.json  方块状态定义与旧版数据值表
    ├── flatten.json     扁平化新 ID → 旧 ID + block_data 的降级表
    ├── RA_Datavalue.json 网易格式数据值 → 状态的补充表
    ├── JEtransfor.json  Java → 基岩 ID/状态转换表
    ├── translate.json   物品/方块/实体中文名
    ├── entityNBT.gzip   102 个实体 NBT 模板的索引 + 压缩数据流
    └── blockmap.json    旧版方块名称列表（本包代码未加载）
```

### 2.2 分层与数据流

| 层 | 文件 | 输入 | 输出/副作用 |
| --- | --- | --- | --- |
| 数据加载层 | `block.py`、`translate.py`、`entity.py` | `res/` 文件 | 模块级 dict/list；导入时完成 |
| 方块转换层 | `block.py` | 方块 ID、state(s)、数据值 | 规范 ID、状态 dict、`(numeric_id, data_value)` |
| 方块实体层 | `block_entity.py` | 方块 ID 或显式 NBT id | `python_nbt.TAG_Compound` 或 `None` |
| 物品层 | `item.py` | 物品 ID、aux | 新物品 ID、附魔顺序表 |
| 颜色层 | `block_color.py` | 方块 ID、状态映射 | RGBA 四元组 |
| 实体层 | `entity.py` | 实体 ID、坐标、名称 | `TAG_Compound` 或 `None` |

导入顺序上有两个细节：

- `__init__.py:22` 先给包绑定 `nbt`，随后第 24-30 行导入子模块；子模块中的 `from . import nbt`（`block_entity.py:1`、`entity.py:1`）依赖这个已绑定的名字。
- `block.py` 在导入时直接对 4 个 JSON 调用 `json.load(fp=open(...))`；`translate.py` 读一次 `translate.json`；`entity.py` 又读一次 `translate.json` 并解压/解析 102 个实体模板。因此首次 `import package.MCBELab` 有固定的启动 IO 成本。

### 2.3 包根导出与子模块可见性

`__init__.py:24-30` 实际从包根导出的名字：

```python
from package import MCBELab

# 方块：TransforBlock, TransforDatavalue, RunawayTransforBlock, UpgradeBlock,
#       BlockTransforRunaway, JE_Transfor_BE_Block, RunawayDataValueTransforBlock
# 方块实体：GetNbtUID, GetNbtID, GenerateBlockEntityNBT
# 物品：EnchantID, UpgradeItem；实体：GenerateEntity
# 翻译：ItemTranslateData, BlockTranslateData, EntityTranslateData
# 颜色：AIR_BLOCKS, ResolveBlockColor；另有别名 MCBELab.nbt
```

没有从包根导出的对象（仍可通过子模块访问）：

- `MCBELab.block.BE_BlockStates_Parser`、`MCBELab.block.JE_BlockStates_Parser`；
- `MCBELab.block_entity.GenerateCommandBlockNBT` / `GenerateContainerNBT` / `GenerateSignNBT` / `GenerateBedNBT` / `GenerateBannerNBT` / `GenerateSkullNBT`、`ContainerNBT_ID`；
- `MCBELab.block_color.BLOCK_COLORS`；
- `MCBELab.item.ITEM_ID_UPGRADE_MAP`；
- `MCBELab.entity.InitEntityNBT`、`EntityNBT`；
- 转换数据表：`MCBELab.block.BlockState`、`OldBlockData`、`RunAwayDataValue`、`JEtransfor`、`RuntimeID_to_Block`、`SCHEMATIC_Block_to_RuntimeID`、`SpecialStates` 等。

`main_source/bedrock_edition/CommandClass/other.py:114` 直接读取 `MCBELab.block.BlockState`，属于对内部数据表的跨包使用。

## 3. 核心对象与常量

本包没有以 `class` 对外暴露的模型；核心“对象”是模块级数据表与函数结果。

### 3.1 模块级数据表

| 名称 | 位置 | 类型与规模 | 说明 |
| --- | --- | --- | --- |
| `BlockState` | `block.py:7` | `dict[str, dict]`，730 个方块 | `blockstate.json` 的对象；每项含 `default`、`support_value`、若干 `0b...` 数据值键，部分含 `runaway_blockstate_key` |
| `OldBlockData` | `block.py:8` | `dict[str, ...]`，3 个键 | `flatten.json`；`block_id` 8 条别名、`block` 378 条旧/新映射、`block_state` 2 条元数据 |
| `RunAwayDataValue` | `block.py:9` | `dict`，`notes`/`RegExp`/`Custom` | `RA_Datavalue.json`；数据值 → 状态的网易补充规则 |
| `JEtransfor` | `block.py:10` | `dict`，5 个键 | `JEtransfor.json`；Java 方块 ID/状态转换表 |
| `RuntimeID_to_Block` | `block.py:11-53` | `list[str]`，256 项 | 旧版数字 ID 顺序表（已补 `minecraft:` 前缀，索引 0=air、1=stone、2=grass、255=structure_block；`air` 与 `acacia_fence_gate` 有重复项） |
| `SCHEMATIC_Block_to_RuntimeID` | `block.py:55-56` | `dict[str, int]` | 上述列表的反向索引；重复项取最后出现的位置，`minecraft:air` 强制为 0 |
| `SpecialStates` | `block.py:58-60` | `dict` | `direction` / `facing_direction` / `top_slot_bit` 的旧状态取值转换表 |
| `SpecialStates` 中 `facing_direction` | `block.py:59` | `dict` | south→0、west→1、north→2、east→5 |
| `IdentifierAndStateSeacher` | `block.py:263` | `dict[str, re.Pattern]` | 12 条 IdentifierAndState 正则的预编译缓存 |
| `EntityNBT` | `entity.py:7` | `dict[str, TAG_Compound]`，102 项 | 实体模板缓存；键均带 `minecraft:` 前缀 |
| `Translate` | `translate.py:4`、`entity.py:6` | `dict` | 原始 `translate.json`；`entity.py` 中的副本实际未使用 |

### 3.2 常量与数据字典

#### `EnchantID`（`item.py:1-7`）

长度 42 的 `list[str]`，**下标即基岩版附魔数字 ID**，不能排序或增删：

```python
# 下标 0~41，逐项为：
["protection", "fire_protection", "feather_falling", "blast_protection",
 "projectile_protection", "thorns", "respiration", "depth_strider", "aqua_affinity",
 "sharpness", "smite", "bane_of_arthropods", "knockback", "fire_aspect", "looting",
 "efficiency", "silk_touch", "unbreaking", "fortune", "power", "punch", "flame",
 "infinity", "luck_of_the_sea", "lure", "frost_walker", "mending", "binding_curse",
 "vanishing_curse", "impaling", "riptide", "loyalty", "channeling", "multishot",
 "piercing", "quick_charge", "soul_speed", "swift_sneak", "wind_burst", "density",
 "breach", "lunge"]
```

`GameClass/item.py:77` 用 `EnchantID[enchant_id.value]` 读 NBT 附魔，`GameClass/item.py:87` 用 `EnchantID.index(name)` 写回；传入列表外的名字会抛 `ValueError`，越界数字 ID 会抛 `IndexError`。

#### `ITEM_ID_UPGRADE_MAP`（`item.py:9-169`）

`dict`，共 150 项，键有两种形式，值均为不含命名空间的字符串：

- 字符串键 39 项：旧物品 ID → 新物品 ID，如 `"fish" → "cod"`、`"totem" → "totem_of_undying"`、`"record_11" → "music_disc_11"`。
- `(id, aux)` 元组键 111 项：带附加值映射，按前缀分组为 `spawn_egg` 68 项、`dye` 20 项、`bucket` 8 项、`banner_pattern` 7 项、`boat` 6 项、`coal` 2 项，如 `("boat", 1) → "spruce_boat"`、`("dye", 1) → "red_dye"`。

该表不从包根导出，但可通过 `MCBELab.item.ITEM_ID_UPGRADE_MAP` 访问（如 `MCBELab.item.ITEM_ID_UPGRADE_MAP[("boat", 1)] == "spruce_boat"`）。未命中时由 `UpgradeItem` 返回去掉命名空间的 ID。

#### `ContainerNBT_ID`（`block_entity.py:5-14`）

`dict[str, str]`，24 项，方块 ID（带命名空间）→ 方块实体 NBT 的 `id` 字段：

| NBT id | 方块 ID |
| --- | --- |
| `Chest` | `minecraft:chest`、`minecraft:trapped_chest`，以及 8 个铜箱（`copper_chest`、`exposed_copper_chest`、`weathered_copper_chest`、`oxidized_copper_chest`、`waxed_copper_chest`、`waxed_exposed_copper_chest`、`waxed_weathered_copper_chest`、`waxed_oxidized_copper_chest`） |
| `BlastFurnace` | `minecraft:blast_furnace`、`minecraft:lit_blast_furnace` |
| `Furnace` | `minecraft:furnace`、`minecraft:lit_furnace` |
| `Smoker` | `minecraft:smoker`、`minecraft:lit_smoker` |
| `ShulkerBox` | `minecraft:shulker_box`、`minecraft:undyed_shulker_box` |
| 其它 | `hopper→Hopper`、`barrel→Barrel`、`dispenser→Dispenser`、`dropper→Dropper`、`ender_chest→EnderChest`、`crafter→Crafter` |

注意彩色潜影盒的扁平化 ID 未列入，见风险一节。

#### `BLOCK_COLORS`（`block_color.py:1-557`）

`dict[str, tuple[int, int, int]]`，1176 项。键是**小写、不带命名空间**的方块 ID（同时保留旧 ID 和新 ID 别名，如 `wool` / `white_wool`、`log` / `oak_log`、`grass` / `grass_block`），值是 `(R, G, B)`，每个分量 0~255。它不从包根导出，可通过 `MCBELab.block_color.BLOCK_COLORS` 访问。

#### `AIR_BLOCKS`（`block_color.py:559-567`）

`set[str]`，29 项，全部带 `minecraft:` 前缀：

```python
{"minecraft:air", "minecraft:cave_air", "minecraft:void_air", "minecraft:structure_void",
 "minecraft:light", "minecraft:light_block", "minecraft:light_block_0", ...,
 "minecraft:light_block_15", "minecraft:bubble_column", "minecraft:fire",
 "minecraft:soul_fire", "minecraft:portal", "minecraft:end_portal",
 "minecraft:trip_wire", "minecraft:barrier"}
```

`MCStructureManage/structure.py:206` 用它统计结构中的“空气”数量（`barrier`、`trip_wire` 等也被视为空气）。

#### 翻译字典（`translate.py:4-7`）

- `ItemTranslateData`：1378 项；`BlockTranslateData`：1080 项；`EntityTranslateData`：125 项。
- 键为不带命名空间的英文 ID（如 `diamond`、`stone`、`zombie`），值为中文字符串（如“钻石”“石头”“僵尸”）。
- `MCStructureManage/codec.py:1574,1701` 等自行按值反转字典；注意 `Block` 有 2 个、`Entity` 有 3 个中文名被多个英文键共用（如“洞穴藤蔓”“风弹”），反向映射会丢失项；`Item` 无重复值。

### 3.3 方块实体 NBT 产物结构

`GenerateBlockEntityNBT` 与六个构建函数返回 `python_nbt.TAG_Compound`。每个标签的 `id` 字段是方块实体类型名（不是方块 ID）；容器构建器的 `Items` 为空列表。

| 构建函数 | 字段（类型 = 默认值） |
| --- | --- |
| `GenerateCommandBlockNBT(NBTid)`（`block_entity.py:16-28`） | `id` String、`Command` String `""`、`CustomName` String `""`、`ExecuteOnFirstTick` Byte 1、`auto` Byte 0、`TickDelay` Int 0、`conditionalMode` Byte 0、`TrackOutput` Byte 1、`Version` Int 19 |
| `GenerateContainerNBT(NBTid)`（`:30-38`） | `Findable` Byte 0、`IsOpened` Byte 0、`isMovable` Byte 1、`id` String、`Items` List（空） |
| `GenerateSignNBT(NBTid)`（`:40-62`） | `IsWaxed` Byte 0、`isMovable` Byte 1、`id` String、`FrontText` Compound、`BackText` Compound；前后两面各含 `FilteredText` String `""`、`HideGlowOutline` Byte 0、`IgnoreLighting` Byte 0、`PersistFormatting` Byte 1、`SignTextColor` Int `-16777216`、`Text` String `""`、`TextOwner` String `""` |
| `GenerateBedNBT(NBTid)`（`:64-70`） | `color` Byte 0、`isMovable` Byte 1、`id` String |
| `GenerateBannerNBT(NBTid)`（`:72-80`） | `isMovable` Byte 1、`Type` Int 0、`Patterns` List（空）、`Base` Int 0、`id` String |
| `GenerateSkullNBT(NBTid)`（`:82-91`） | `BlockEntityVersion` Int 0、`DoingAnimation` Byte 1、`MouthTickCount` Int 0、`Rotation` Float 0、`SkullType` Byte `-1`、`id` String |

`NBTid` 是调用者希望写入 `id` 字段的字符串（如 `"Chest"`、`"Sign"`、`"CommandBlock"`），不是方块 ID。`GenerateBlockEntityNBT` 负责把方块 ID 分派到这些函数并传入正确 NBT id。

### 3.4 实体模板

`InitEntityNBT()`（`entity.py:8-23`）在导入时读取 `res/entityNBT.gzip`，将每条记录解析成 `TAG_Compound` 后存入全局 `EntityNBT`。每个模板都带 `identifier`、`Pos`（3 个 Float）、`UniqueID`（Long）等字段。逐个检查模板可知 `minecraft:npc` 与 `minecraft:command_block_minecart` 自带 `CustomName`，其余抽查模板没有该键。

`GenerateEntity(id, pos, name=None)`（`entity.py:28-37`）：

- `id` 自动补 `minecraft:`，在 `EntityNBT` 中找不到时返回 `None`；
- 对模板执行 `TAG_Compound.copy()`，返回一份新的 `TAG_Compound`；
- 写入 `Pos` 的三个 Float（覆盖模板中的原值）、随机 `UniqueID`（`TAG_Long`，范围 `[-2**63, -2**61]`）；
- 仅当 `name` 是 `str` 时写入 `CustomName`（`TAG_String`）；`name=None` 时不会清除模板里已有的 `CustomName`。

## 4. API 调用方法

推荐导入方式：

```python
from package import MCBELab
import package.MCBELab.block as block            # 或直接 MCBELab.block
import package.MCBELab.block_entity as block_entity
import package.MCBELab.block_color as block_color
import package.MCBELab.item as item
import package.MCBELab.entity as entity
```

### 4.1 ID 规整规则速查

不同函数对命名空间的处理并不统一，调用前先查表：

| 函数 | 不含 `:` 的 ID | 含命名空间但非 `minecraft:` | 备注 |
| --- | --- | --- | --- |
| `TransforBlock` | 补 `minecraft:` | 保留原命名空间 | 先处理 `seaLantern` 拼写；再做 `flatten.block_id` 别名映射 |
| `TransforDatavalue` | 不补；查表失败 | 原样作为 `BlockState` 键 | 必须传带命名空间的键 |
| `RunawayTransforBlock` | 补 `minecraft:` | 保留 | 不走别名映射 |
| `BlockTransforRunaway` | 不补；会被当作未知 ID | 返回时去掉 `minecraft:` 前缀 | 其它命名空间前缀不会被去掉 |
| `RunawayDataValueTransforBlock` | 补 `minecraft:` | 保留 | 不走别名映射 |
| `UpgradeBlock` | 不补 | 原样 | 只做 `flatten.block_id` 别名与旧 ID 升级 |
| `JE_Transfor_BE_Block` | 补 `minecraft:` | 保留 | 再用 `Identifier` 表改名 |
| `GetNbtUID` / `GetNbtID` / `GenerateBlockEntityNBT` | 补 `minecraft:` | 保留 | 之后按容器表/后缀匹配 |
| `GenerateEntity` | 补 `minecraft:` | 保留 | 模板表全部使用 `minecraft:` 键 |
| `UpgradeItem` | 原样 | 去掉 `minecraft:` 前缀 | 返回值一律不含命名空间 |
| `ResolveBlockColor` | 原样可用 | 去掉 `minecraft:` | 统一转小写 |

`TransforBlock` 的 `id` 规整顺序（`block.py:61-64`）：

1. 若 `id.endswith("seaLantern")`，先替换为 `sea_lantern`（会丢掉原有命名空间，之后统一补成 `minecraft:`）；
2. 没有 `:` 时补 `minecraft:`；
3. 若在 `OldBlockData["block_id"]` 中，替换为别名目标（8 条：如 `minecraft:stone_block_slab` → `minecraft:stone_slab`、`minecraft:double_stone_block_slab2` → `minecraft:double_stone_slab2`）。

### 4.2 方块规范化：`TransforBlock`

签名（`block.py:61`）：

```python
TransforBlock(id: str, value: Union[int, str, dict] = {}) -> Tuple[str, Dict[str, Union[bool, int, str]]]
```

第二个参数三种形态：

- `int`：旧版数字数据值。只有 `id` 本身在 `BlockState` 中时才按 `bin(value)` 查状态；`BlockState` 无对应二进制键则取该方块 `default`。
- `str`：只应是**方括号部分**，例如 `'["color"="red","facing_direction"=1]'`，由 `BE_BlockStates_Parser` 解析。传入完整 `"wool[...]"` 会因首字符不是 `[` 而得到空状态。
- `dict`：会被复制；`MappingProxyType` 也被显式接受（`block.py:83`）。其它映射类型（既非 `dict` 也非 `MappingProxyType`）、`bool`、`None`、列表等会被当作空状态。

处理分支（`block.py:66-103`）：

1. `id` 在 `BlockState` 且 `value` 的类型恰好是 `int`：按数据值取状态并返回，不再做降级合并。
2. 否则 `id` 在 `OldBlockData["block"]` 中：结果 ID 取映射目标的旧版 ID，状态为“目标默认状态 + `block_data`”；输入 `value` 的 `int` 在此分支被忽略。
3. 否则 `id` 在 `BlockState` 中：结果为该方块默认状态。
4. 否则返回 `(补过命名空间的 id, {})`。

之后统一做：状态键排序 → 状态归一化 → 特殊兼容转换 → 过滤。特殊转换只处理两对状态：

- `minecraft:cardinal_direction`：若目标状态含 `facing_direction`，写入 `SpecialStates["facing_direction"]` 的值；否则若含 `direction`，写入 `SpecialStates["direction"]` 的值；无论目标是否支持，都删除该状态。
- `minecraft:vertical_half`：仅当目标状态含 `top_slot_bit` 时把 `top`/`bottom` 转成 `True`/`False`；同样无条件删除原键。

**过滤规则**：对传入的状态字典，只有“键已存在于当前状态表”且“值在该键的 `support_value` 列表中”的项才会保留；不合法项被静默丢弃（`block.py:101-102`）。因此对未知键不会报错。

返回值的状态字典按 key 排序；值类型为 `bool`/`int`/`str`。若目标方块没有状态定义（如 `air`、`dirt`），返回 `(id, {})`。

用法示例：

```python
from package import MCBELab

MCBELab.TransforBlock("stone")
# ("minecraft:stone", {"stone_type": "stone"})  —— support_value 默认值

MCBELab.TransforBlock("minecraft:wool", 14)
# ("minecraft:wool", {"color": "red"})

MCBELab.TransforBlock("minecraft:stone", '["stone_type"="diorite"]')
# ("minecraft:stone", {"stone_type": "diorite"})

MCBELab.TransforBlock("minecraft:stone", {"stone_type": "granite", "bogus": 2})
# ("minecraft:stone", {"stone_type": "granite"})  —— "bogus" 被丢弃

MCBELab.TransforBlock("minecraft:white_wool")
# ("minecraft:wool", {"color": "white"})  —— 新版 ID 降级为旧 ID + 状态

MCBELab.TransforBlock("seaLantern")
# ("minecraft:sea_lantern", {})           —— 特例拼写

MCBELab.TransforBlock("not_a_block")
# ("minecraft:not_a_block", {})
```

### 4.3 数字数据值：`TransforDatavalue` 与 `RunawayDataValueTransforBlock`

```python
TransforDatavalue(id: str, states: Dict[str, Union[bool, int, str]]) -> Tuple[int, int]  # block.py:105
```

- 第一个返回值是 `SCHEMATIC_Block_to_RuntimeID.get(id, 0)`；该表只覆盖 `block.py:11-53` 的 256 个旧 ID，未知 ID 与空气都得到 `0`。
- 若 `id` 不在 `BlockState`，直接返回 `(numeric_id, 0)`。
- 否则在 `BlockState[id]` 中查找“值恰好等于 `states`”的 `0b...` 键（跳过 `default`；`support_value` 不会相等），取第一个匹配键，以 `int(key, 2)` 作为数据值；找不到返回数据值 `0`。比较是全等比较，多一个键、少一个键或值类型不同都不会命中。

```python
TransforDatavalue("minecraft:stone", {"stone_type": "stone"})  # (1, 0)
TransforDatavalue("minecraft:wool", {"color": "red"})          # (35, 14)
TransforDatavalue("minecraft:unknown", {})                     # (0, 0)
TransforDatavalue("minecraft:stone", {"stone_type": "diorite"})  # 数据值按二进制索引
TransforDatavalue("minecraft:white_wool", {})                  # (0, 0)：不在 BlockState，也不会降级
```

> 参数必须是带命名空间的 ID；传 `"wool"` 会被当成未知。

```python
RunawayDataValueTransforBlock(id: str, dataValue: int)  # block.py:146，无返回注解
```

返回 `(带命名空间的 ID, 状态字典)`。查找优先级：

1. 依次遍历 `RA_Datavalue.json["RegExp"]`，用 `re.search` 找第一个匹配 `id` 的正则；若该正则表中有 `bin(dataValue)` 键，用其状态。
2. 否则若 `RA_Datavalue.json["Custom"]` 中有该 `id` 且含该二进制键，用其状态。
3. 否则若 `BlockState` 有该 `id`，用 `BlockState[id].get(binary_key, {})`。
4. 否则返回 `(id, {})`。

它不做 `default` 回退，也不应用 `flatten` 别名。返回的是新建字典，不会修改源表。

```python
RunawayDataValueTransforBlock("minecraft:wool", 14)
# ("minecraft:wool", {"color": "red"})  —— 走 BlockState 回退

RunawayDataValueTransforBlock("minecraft:anvil", 1)
# ("minecraft:anvil", {"damage": "undamaged", "direction": 1})  —— 走 Custom
```

### 4.4 跑路格式：`RunawayTransforBlock` / `BlockTransforRunaway`

```python
RunawayTransforBlock(id: str) -> Tuple[str, Dict[str, Union[bool, int, str]]]  # block.py:113
BlockTransforRunaway(id: str, states: Dict[str, Union[bool, int, str]]) -> str  # block.py:134
```

`RunawayTransforBlock` 解析点号格式 `block.state1.state2`（`id.split(".")`，第一段是方块 ID）：

- 只处理 `BlockState[id]` 带 `runaway_blockstate_key` 的方块（共 9 个：`carpet`、`concrete`、`concrete_powder`、`stained_glass`、`wool`、`shulker_box`、`log`、`log2`、`stone`）。
- 对每个需要的状态键，依次尝试后续各段：把该段中**第一个大写字母**转成 `_小写`（如 `graniteSmooth` → `granite_smooth`），再检查是否在 `support_value` 中；取第一个命中的段。
- 没有点、ID 未知、方块没有 `runaway_blockstate_key` 时返回 `(补命名空间的 id, {})`。没有命中的状态键不会补默认值。

```python
RunawayTransforBlock("stone.graniteSmooth")
# ("minecraft:stone", {"stone_type": "granite_smooth"})

RunawayTransforBlock("minecraft:red_wool")   # 不在 BlockState，也非点号写法
# ("minecraft:red_wool", {})
```

`BlockTransforRunaway` 是反向转换：要求 `id` 在 `BlockState` 且模型带 `runaway_blockstate_key`；对每个键读取 `states[key]`（**缺键会抛 `KeyError`**），按 `_` 拆分，首段保留、后续段首字母大写后拼接，最后返回“去掉 `minecraft:` 前缀的 ID + 点号 + 状态段”。没有 runaway 键或未知 ID 时只返回去掉命名空间前缀的 ID；它只输出 `runaway_blockstate_key` 列出的状态，其它状态会被丢弃。

```python
BlockTransforRunaway("minecraft:wool", {"color": "light_blue"})
# "wool.lightBlue"

BlockTransforRunaway("minecraft:stone", {"stone_type": "granite_smooth"})
# "stone.graniteSmooth"

BlockTransforRunaway("minecraft:red_wool", {})  # 未知 ID -> "red_wool"
```

### 4.5 旧方块升级：`UpgradeBlock`

```python
UpgradeBlock(id: str, states: Dict[str, Union[bool, int, str]]) -> Tuple[str, Dict[str, Union[bool, int, str]]]  # block.py:173
```

算法：

1. 若 `id` 在 `OldBlockData["block_id"]`（8 条别名）中，先替换成别名目标；
2. 复制 `states`（不改调用者字典）；
3. 按 `flatten.json["block"]` 的插入顺序扫描：找到第一条满足“`block_id` 等于当前 `id`”且“其 `block_data` 的每个键值都在 `states` 中精确存在”的记录后，把 `id` 换成该记录的新 ID，并删除已匹配的状态键，停止扫描；
4. 返回 `(新/原 ID, 剩余状态)`。未命中任何记录时返回原 `id` 和完整副本。

该函数不补命名空间，输入若是 `"wool"` 不会命中 `minecraft:wool`。`UpgradeBlock` 与 `TransforBlock` 的“新版 → 旧版”方向相反：`TransforBlock("minecraft:white_wool")` 得到旧 `wool`，`UpgradeBlock("minecraft:wool", {"color": "white"})` 得到 `minecraft:white_wool`。

```python
UpgradeBlock("minecraft:wool", {"color": "red"})
# ("minecraft:red_wool", {})

UpgradeBlock("minecraft:log", {"old_log_type": "oak", "pillar_axis": "y"})
# ("minecraft:oak_log", {"pillar_axis": "y"})

UpgradeBlock("minecraft:stone", {"stone_type": "granite"})
# ("minecraft:granite", {})
```

### 4.6 Java → 基岩：`JE_Transfor_BE_Block` 与状态解析器

```python
JE_Transfor_BE_Block(id: str, states: dict = None) -> Tuple[str, dict, bool]  # block.py:264
```

调用形态：

- `JE_Transfor_BE_Block("minecraft:oak_stairs[facing=east,half=top]")`：`states` 为 `None`，从 `[` 处切开 ID 并用 `JE_BlockStates_Parser` 解析括号部分。
- `JE_Transfor_BE_Block("minecraft:oak_stairs", {"facing": "east", "half": "top"})`：只把 `isinstance(states, dict)` 当作状态字典；**传入 `MappingProxyType` 等非 `dict` 映射时，该参数会被忽略**，而 `id` 会被当作完整字符串处理。
- ID 自动补 `minecraft:`；状态里的 `waterlogged` 只用于计算第三个返回值，不负责写回水方块状态。

转换流程（`block.py:265-324`）：

1. 读入 `JE_ID`、`JE_State`，记录 `JE_waterlog = bool(JE_State.get("waterlogged", False))`；
2. 用 `JEtransfor["Identifier"]` 把 Java ID 换成基岩 ID（179 条源键、88 个不同目标；例如 `oak_sign → standing_sign`、`oak_button → wooden_button`、`shulker_box → undyed_shulker_box`）；
3. 若 Java ID 匹配 `_slab$` 且 `type == "double"`，修改基岩 ID：`*_cut_copper_slab` 换成 `double_cut_copper_slab`，其余按结尾有无数字分别改成 `*_double_slab`；
4. 调用 `TransforBlock(BE_ID)` 取得默认状态；若 Java ID 以 `big_dripleaf_stem` 结尾，写入 `big_dripleaf_head = False`；
5. 在 `JEtransfor["IdentifierAndState"]`（12 条正则）中找第一条匹配 `JE_ID` 的规则，按规则里的状态名逐个处理：找到当前 `JE_State` 的键、值映射、且目标 BE 状态存在时写入；按钮的 `face=floor/ceiling` 有特殊分支；`_slab$` 的 `double` 跳过写入；写完后删除该 Java 状态键；
6. 剩余 Java 状态按 `JEtransfor["State"]`（51 个状态名）处理：按表内顺序寻找第一个当前 `BE_State` 已有的目标状态；映射值为 `null` 时直接赋值，否则只在 Java 值转成字符串后命中的映射表中赋值；
7. 若 `BE_ID` 在 `JEtransfor["Special"]` 中（4 个方块：`vine`、`resin_clump`、`sculk_vein`、`glow_lichen`），按 `Operation == "OR"` 把各方向布尔状态的位值做或运算写入 `BEstate`；
8. 返回 `(BE_ID, BE_State, JE_waterlog)`。

注意：若调用者传入 `states` 是普通 `dict`，第 5 步的 `del JE_State[je_state]` 会同步修改调用者的字典（见风险一节）；第 7 步的 Special 只基于剩余 `JE_State` 计算位掩码。

```python
from package import MCBELab

block_id, states, waterlogged = MCBELab.JE_Transfor_BE_Block(
    "minecraft:oak_stairs[facing=east,half=top]"
)
# block_id == "minecraft:oak_stairs"；states["upside_down_bit"] 为 True；waterlogged 为 False

block_id, states, waterlogged = MCBELab.JE_Transfor_BE_Block(
    "minecraft:oak_stairs[facing=east,half=bottom,waterlogged=true]"
)
# waterlogged 为 True

# 未知 Java ID 原样（补命名空间后）返回
MCBELab.JE_Transfor_BE_Block("minecraft:not_a_block")
# ("minecraft:not_a_block", {}, False)
```

两个解析器（不在包根导出，可经 `MCBELab.block` 或 `from package.MCBELab.block import ...` 使用）：

```python
BE_BlockStates_Parser(s: str)   # block.py:199，无返回注解；返回 dict
JE_BlockStates_Parser(s: str)   # block.py:232，无返回注解；返回 dict
```

- `BE_BlockStates_Parser` 识别 Bedrock 的 `[key=value, ...]` 形式：键和字符串值用双引号，支持 `=` 或 `:`，允许空格；键/值类型由 `json.loads` 决定（`true/false` → bool，`[0-9]+` → int，带引号 → str）。首字符（跳过空格）不是 `[` 返回 `{}`。示例：`BE_BlockStates_Parser('["color"="red","facing_direction"=1]')` → `{"color": "red", "facing_direction": 1}`。
- `JE_BlockStates_Parser` 识别 `[facing=east,half=top]` 形式：键与值只匹配 `[a-zA-Z0-9]+`；值先尝试 `json.loads`，失败则保留字符串。首字符不是 `[` 返回 `{}`。由于正则不含下划线，`single_wall` 这类值只会解析到 `single`（见风险）。

### 4.7 方块实体 NBT：`GetNbtUID` / `GetNbtID` / `GenerateBlockEntityNBT`

```python
GetNbtUID(id)          # block_entity.py:95，无类型注解；返回 int | None
GetNbtID(id: str)      # block_entity.py:106；返回 str | None
GenerateBlockEntityNBT(id: str)  # block_entity.py:117；返回 nbt.TAG_Compound | None
```

三者共用同一套条件判断，按顺序为：

| 条件 | UID (`GetNbtUID`) | NBT 类型 (`GetNbtID`) | 生成的 NBT |
| --- | --- | --- | --- |
| `id` 在 `ContainerNBT_ID` 中 | 1 | `ContainerNBT_ID[id]` | `GenerateContainerNBT(类型)` |
| 以 `command_block` 结尾 | 2 | `"CommandBlock"` | `GenerateCommandBlockNBT("CommandBlock")` |
| 以 `hanging_sign` 结尾 | 3 | `"HangingSign"` | `GenerateSignNBT("HangingSign")` |
| 以 `_sign` 结尾（且非 hanging_sign） | 4 | `"Sign"` | `GenerateSignNBT("Sign")` |
| 以 `bed` 结尾 | 5 | `"Bed"` | `GenerateBedNBT("Bed")` |
| 以 `_banner` 结尾 | 6 | `"Banner"` | `GenerateBannerNBT("Banner")` |
| 以 `_shelf` 结尾 | 7 | `"Shelf"` | `GenerateContainerNBT("Shelf")` |
| 以 `skull` 或 `_head` 结尾 | 8 | `"Skull"` | `GenerateSkullNBT("Skull")` |
| 其它 | `None` | `None` | `None` |

`id` 会自动补 `minecraft:`。匹配是后缀匹配，因此 `repeating_command_block`、`oak_sign`、`white_bed`、`white_banner`、`skeleton_skull` 等都按上表命中。`GetNbtUID` 的数字 UID 被结构编解码的 C API 用作“该方块是否有方块实体/是哪种”的标记（`MCStructureManage/codec.py:419,485,612` 等）；`thread.py:779` 只使用了 UID 1 与 2。

```python
MCBELab.GetNbtUID("chest")           # 1
MCBELab.GetNbtUID("oak_sign")        # 4
MCBELab.GetNbtUID("skeleton_skull")  # 8
MCBELab.GetNbtUID("stone")           # None

MCBELab.GetNbtID("chest")            # "Chest"
MCBELab.GetNbtID("oak_sign")         # "Sign"

tag = MCBELab.GenerateBlockEntityNBT("chest")
tag["id"].value                      # "Chest"
len(tag["Items"])                    # 0

MCBELab.GenerateBlockEntityNBT("repeating_command_block")["Command"].value  # ""
MCBELab.GenerateBlockEntityNBT("stone")  # None
```

直接使用某个子模块构建器时，传入的 `NBTid` 必须已是 NBT 类型名：

```python
from package.MCBELab import block_entity as be

be.GenerateContainerNBT("Chest")["id"].value           # "Chest"
be.GenerateCommandBlockNBT("CommandBlock")["Version"].value  # 19
be.GenerateSignNBT("Sign")["FrontText"]["Text"].value  # ""
be.GenerateBedNBT("Bed")["isMovable"].value            # 1
be.GenerateBannerNBT("Banner")["Base"].value           # 0
be.GenerateSkullNBT("Skull")["SkullType"].value        # -1
```

### 4.8 实体：`GenerateEntity` 与 `InitEntityNBT`

```python
GenerateEntity(id: str, pos: Tuple[int, int, int], name: str = None) -> Union[nbt.TAG_Compound, None]  # entity.py:28
```

- `id` 可不带命名空间；未知实体返回 `None`（不抛异常）。
- `pos` 按索引取前三个分量写入 `Pos` 的 Float 标签，因此实际可使用任意长度 ≥3 的序列；不足 3 个会 `IndexError`。
- 返回 `TAG_Compound`；`name` 仅接受 `str`，其它类型被忽略。

```python
tag = MCBELab.GenerateEntity("zombie", (1, 2, 3), "Bob")
tag["identifier"].value                # "minecraft:zombie"
[tag["Pos"][i].value for i in range(3)]  # [1.0, 2.0, 3.0]
tag["CustomName"].value                # "Bob"
tag["UniqueID"].value                  # 负的 Long

MCBELab.GenerateEntity("not_an_entity", (0, 0, 0))  # None
```

`InitEntityNBT()`（`entity.py:8`）通常无需手动调用：导入时已执行一次（`entity.py:23`）。它会重新打开 `res/entityNBT.gzip`，向全局 `EntityNBT` 追加/覆盖条目，不清空已有项，也不关闭 gzip 文件对象；需要手工刷新模板时可在 `MCBELab.entity` 模块访问，例如 `from package.MCBELab.entity import InitEntityNBT; InitEntityNBT()`。

### 4.9 物品：`UpgradeItem` 与附魔

```python
UpgradeItem(id: str, aux: int = None) -> str  # item.py:171
```

- 先去掉一个开头的 `minecraft:` 前缀；
- 若 `aux` 不为 `None`，先查 `(id, aux)`；未命中再查字符串 `id`；
- 命中返回映射值；未命中返回去掉命名空间后的原 `id`（不会补回命名空间）。
- 不抛 `KeyError`；`id` 非字符串时会在 `startswith` 处抛属性错误。

```python
MCBELab.UpgradeItem("fish")                 # "cod"
MCBELab.UpgradeItem("minecraft:fish")       # "cod"
MCBELab.UpgradeItem("boat", 1)              # "spruce_boat"
MCBELab.UpgradeItem("minecraft:dye", 1)     # "red_dye"
MCBELab.UpgradeItem("minecraft:diamond")    # "diamond"（去掉命名空间但未映射）

MCBELab.EnchantID[9]                        # "sharpness"
MCBELab.EnchantID.index("sharpness")        # 9
```

### 4.10 颜色：`ResolveBlockColor`

```python
ResolveBlockColor(block_id: str, states: dict)  # block_color.py:569，无返回注解
```

解析规则：

1. `name = block_id.lower().replace("minecraft:", "")`（去掉所有 `minecraft:` 子串）。
2. 从 `states` 取一个“颜色相关状态值”：依次尝试 `color`、`wood_type`、`stone_slab_type`，取第一个真值。`states` 只要有 `get` 方法就使用 `get`；否则若有 `__getitem__`，用带异常捕获的索引方式读取。
3. 若取到 `color_state`，拼接 `f"{color_state}_{name}"` 作为查询名，否则用 `name`。
4. 精确命中 `BLOCK_COLORS[name]` 返回 `(r, g, b, 1)`（**alpha 为 1，不是 255**）。
5. 否则把 `BLOCK_COLORS` 的所有键按长度降序排序，返回第一个“作为子串出现在 `name` 中”的键对应颜色和 alpha 1。
6. 完全无命中返回 `(0, 0, 0, 0)`。

```python
MCBELab.ResolveBlockColor("minecraft:stone", {})             # (128, 128, 128, 1)
MCBELab.ResolveBlockColor("minecraft:wool", {"color": "red"})  # (153, 51, 51, 1)
MCBELab.ResolveBlockColor("minecraft:not_a_block", {})       # (0, 0, 0, 0)
MCBELab.block_color.BLOCK_COLORS["stone"]                    # (128, 128, 128)
```

调用者若需要 0~255 的 alpha，应自行乘 255；上层 2D 预览代码正是这么做的。

### 4.11 翻译数据

```python
MCBELab.ItemTranslateData["diamond"]   # "钻石"
MCBELab.BlockTranslateData["stone"]    # "石头"
MCBELab.EntityTranslateData["zombie"]  # "僵尸"
```

键不带命名空间。用 `dict` 反向映射中文 → ID 时需注意中文重名碰撞（见 §3.2）。

### 4.12 异常与空值约定汇总

| API | 失败/缺失时的行为 |
| --- | --- |
| `TransforBlock` | 未知 ID 返回 `(id, {})`；非法状态被丢弃；状态字符串解析不完整时可能抛 `IndexError`（见风险） |
| `TransforDatavalue` | 未知 ID 返回 `(0, 0)`；状态不精确匹配返回数据值 0 |
| `RunawayTransforBlock` | 无点/未知/无 runaway 键返回 `(id, {})` |
| `BlockTransforRunaway` | 所需状态缺失抛 `KeyError`；未知 ID 返回去前缀 ID |
| `RunawayDataValueTransforBlock` | 表中无对应数据值返回 `(id, {})`，不抛出“未找到” |
| `UpgradeBlock` | 无匹配返回原 ID 和状态副本；`states` 必须支持 `.copy()` |
| `JE_Transfor_BE_Block` | 不认识的 Java ID 会经 `TransforBlock` 原样透传；未知结果可抛解析器异常 |
| `GetNbtUID` / `GetNbtID` / `GenerateBlockEntityNBT` | 未识别返回 `None`（不是异常） |
| `GenerateEntity` | 未知实体返回 `None`；`pos` 长度不足抛 `IndexError` |
| `UpgradeItem` | 未映射返回去前缀 ID；不抛未知 ID 异常 |
| `ResolveBlockColor` | 未命中返回 `(0, 0, 0, 0)`（透明） |

## 5. 资源文件格式

### 5.1 `res/blockstate.json`（897,645 字节，8,643 行）

顶层是 `dict[str, dict]`，730 个带 `minecraft:` 前缀的方块 ID。每个方块项：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `default` | `dict[str, bool/int/str]` | 该方块的默认状态；所有 `default` 键都在 `support_value` 中有对应项 |
| `support_value` | `dict[str, list[bool/int/str]]` | 每个状态键允许的取值列表 |
| `runaway_blockstate_key` | `list[str]`，可选 | 可转成点号格式的状态键；只有 9 个方块有 |
| `0b...` | `dict[str, bool/int/str]` | 以 Python `bin(dataValue)` 字符串为键的完整状态；整个文件共 5,650 个这样的状态条目 |

状态值的类型包括 `str`（如 `"oak"`）、`int`（如 `facing_direction` 的 0~5）、`bool`（如 `upside_down_bit`）。示例：`minecraft:wool`（`blockstate.json:883`）的 `support_value.color` 为 16 种旧版颜色名（白色是 `white`，浅灰是 `silver`），`0b0`~`0b1111` 对应数据值；`minecraft:stone`（`:4544`）有 `stone_type` 的 7 个取值。空气、某些无状态方块以及 `minecraft:grass`/`yellow_flower` 这些 ID 不在此文件中；因此对这些 ID，`TransforBlock` 走“返回空状态”的分支。

### 5.2 `res/flatten.json`（46,336 字节，453 行）

顶层 3 个键：

| 字段 | 类型与规模 | 说明 |
| --- | --- | --- |
| `block_id` | `dict[str, str]`，8 项（`:2-11`） | 方块 ID 别名；如 `minecraft:double_stone_block_slab → minecraft:double_stone_slab`、`minecraft:stone_block_slab4 → minecraft:stone_slab4` |
| `block` | `dict[str, dict]`，378 项（`:12-443`） | 新版扁平化 ID → `{"block_id": 旧 ID, "block_data": 状态字典}`；54 个不同旧目标，其中 42 条记录的 `block_data` 含多个键 |
| `block_state` | `dict[str, dict]`，2 项（`:444-452`） | 新状态名 → `version`、`old_name`、`value_map`（`minecraft:vertical_half` 与 `minecraft:block_face` 的旧名对应）；**本包代码未使用** |

示例记录（`:13`）：`"minecraft:white_wool": {"block_id": "minecraft:wool", "block_data": {"color": "white"}}`。该表只被 `TransforBlock`（降级）和 `UpgradeBlock`（升级）读取其中的 `block_id` 与 `block`。

### 5.3 `res/RA_Datavalue.json`（194,731 字节，2,053 行）

顶层 3 个键：

- `notes`（`:2-12`）：7 条说明文字；写明这是“网易 MC 特殊方块数据值数据表”，并建议未命中时回退 `blockstate.json`，仍无法查到则设为默认无状态。
- `RegExp`（`:14-803`）：17 条规则，`正则字符串 → {bin(dataValue): 状态字典}`；例如 `_button$` 有 12 个二进制键，`_door$` 有 32 个。
- `Custom`（`:804-2052`）：74 个带命名空间的方块 ID，`ID → {bin(dataValue): 状态字典}`；如 `minecraft:anvil` 的数据值 0~3 对应损坏程度与朝向。

顺序即优先级：`RunawayDataValueTransforBlock` 取 **第一个** `re.search` 成功的正则。当前数据中 `(_log|_wood)$` 位于更专门的正则之前（见风险）。

### 5.4 `res/JEtransfor.json`（20,617 字节，323 行）

顶层 5 个键：

| 字段 | 类型与规模 | 说明 |
| --- | --- | --- |
| `注释` | `list[str]`，4 条（`:2-7`） | 转换顺序说明：Identifier → IdentifierAndState 正则 → 普通 State |
| `Identifier` | `dict`，179 条源 ID、88 个不同目标（`:8-188`） | Java 方块 ID → `{"name": 基岩 ID}`；例如 `oak_sign → standing_sign`、`cobweb → web`、`bricks → brick_block` |
| `IdentifierAndState` | `dict`，12 条（`:189-235`） | 正则 → `{Java 状态名: {BEstate, 各 Java 值: 基岩值}}`；按钮、台阶、门、活板门、告示牌、铁轨、墙、海草、拉杆等专用规则；台阶的 `double` 值是字符串 `"Function(replaceID)"` |
| `State` | `dict`，51 条（`:236-316`） | Java 状态名 → 有序 `{候选基岩状态名: 值映射或 null}`；`null` 表示原样赋值；例：`facing` 依次尝试 `direction`、`weirdo_direction`、`facing_direction`、`coral_direction`、`torch_facing_direction` |
| `Special` | `dict`，4 条（`:317-322`） | 方块 ID → `{"BEstate": ..., "Operation": "OR", 方向: 位值}`；仅 `vine`、`resin_clump`、`sculk_vein`、`glow_lichen` |

`Identifier` 的源/目标 ID 与 `Special` 的方块 ID 均带命名空间；`IdentifierAndState` 的键是状态正则、`State` 的键是 Java 状态名，都不带命名空间。转出的基岩 ID 还会再经过 `TransforBlock` 的降级合并，因此结果通常落在 `blockstate.json` 的旧 ID 上。

### 5.5 `res/translate.json`（91,957 字节，单行）

顶层 3 个字典：`Item`（1378）、`Block`（1080）、`Entity`（125）。键是不带命名空间的英文 ID，值是中文名字符串。文件由 `translate.py` 读取并拆成三个导出字典；`Item` 无重复中文值，`Block` 有 1 个中文名（2 个键）重复、`Entity` 有 3 个中文名重复（如“风弹”）。

### 5.6 `res/entityNBT.gzip`（11,843 字节压缩）

单个 gzip 流，内部是多条**自定义索引记录**顺序拼接，不是多个 gzip 成员：

```text
重复：
  [4 字节 big-endian] 实体 ID 的 UTF-8 字节长度 name_len
  [4 字节 big-endian] NBT 字节长度 nbt_len
  [name_len 字节]     UTF-8 实体 ID（如 "minecraft:zombie"）
  [nbt_len 字节]      原始 NBT 数据
```

共 102 条，所有 ID 都带 `minecraft:` 前缀。NBT 数据由 `python_nbt.read_from_nbt_file(byte_data2).get_tag()` 解析（`entity.py:22`）；外层长度用大端，内层 NBT 按项目 `python_nbt` 默认字节序读取。模板根 compound 含 `identifier`、`Pos`、`UniqueID`、`Rotation` 等字段，具体标签数量随实体类型变化。

### 5.7 `res/blockmap.json`（4,407 字节，35 行）

顶层为 `{"BEOldVersionMap": [...], "": []}`；`BEOldVersionMap` 是 255 个旧版基岩方块英文名称（如 `stone`、`grass_block`、`short_grass`）的列表，`""` 键为空列表。**`grep` 未发现本包或其他项目 Python 文件加载它**，目前不在任何转换流程中。

