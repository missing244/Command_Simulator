# MCBEWorld（基岩版 LevelDB 存档与基类型）

> 所属：`package/MCBEWorld/`；文档范围：`__init__.py`、`world.py`、`BaseType/`（`__init__.py`、`BlockType.py`、`ChunkType.py`、`EntityType.py`、`ItemType.py`、`OtherType.py`）、`C_API/__init__.py` 与 `C_API/ABI_File/` 布局；另参考 `C_extension/C_MCBEWorld/fast_api.c` 说明 C 辅助函数行为。
>
> 相关文档：[python_nbt](python_nbt.md)、[MCBELab](MCBELab.md)、[MCStructureManage](MCStructureManage.md)、[Py_module](Py_module.md)、[v10 子区块格式](../bedrock_subchunk/v10.md)、[模拟器世界存储](../bedrock_edition/world_storage.md)。

## 1. 功能概述

### 1.1 定位与职责

`package.MCBEWorld` 是面向 **Minecraft Bedrock（基岩版）世界目录** 的读写库。它把一个世界目录识别为“`level.dat` + `db/` LevelDB 数据库”，用 `python_nbt` 解析和生成 NBT，用 `C_leveldb` 读写 LevelDB，并把区块、子区块、实体、方块实体、物品、方块预设封装成 Python 对象。它还被 GUI 的结构转换/世界合并工具用来把 `CommonStructure` 写入真实存档，或从真实存档导出结构。

它不是模拟器自身的存储层：模拟器运行时使用自己的 SQLite 区块库（见 [world_storage.md](../bedrock_edition/world_storage.md)）；`MCBEWorld` 主要面向真实存档的读取、修改、结构进出与格式转换。

主要职责：

- **世界目录生命周期**：检测存档类型（基岩 / 网易 / 非存档）、读写 `level.dat`、创建缺失的默认文件、打开/关闭 LevelDB。
- **网易存档加解密**：根据 `db/CURRENT` 头部与 `MANIFEST-*` 文件名推导密钥，整库做循环 XOR 加解密。
- **区块与子区块**：解析子区块 v0/v1/v8/v9/v10 数据为调色板 + 索引，并序列化写回；按基岩 LevelDB 键布局读写区块、实体、方块实体、计划刻/随机刻。
- **NBT 基类型**：`ItemType`、`EntityType`（及 `ItemEntityType` / `MobType` / `PlayerType`）、`BlockPermutationType`、`BlockNbtType`，保留未识别字段到 `ExtraNBT`。
- **结构导入导出**：与 `MCStructureManage.CommonStructure` 对接，把结构方块写入世界或把一块区域读成结构。
- **其他存档数据**：本地玩家、联机玩家、计分板、地图、磁盘结构模板、常加载区域。

### 1.2 依赖关系

```text
                 package.python_nbt（NBT 标签 / 二进制编解码）
                            ▲
                            │
  package.MCBELab ──────── MCBEWorld ──────── package.Py_module.C_leveldb
       │                    │  │
       │                    │  └──────────── package.MCBEWorld.C_API（原生扩展）
       │                    │                   └─ ABI_File/{Win_amd64.pyd, Linux_x86_64.pyd, Linux_aarch64.build}
       │                    ├──────────────── package.MCStructureManage.CommonStructure（鸭子类型，仅在
       │                    │                    import_CommonStructure/export_CommonStructure 的参数上使用）
       │                    └──────────────── 标准库：os/io/gzip/base64/json/array/ctypes/...
       └─ 方块状态规范化、旧数据值转换（TransforBlock 等）
```

- `world.py` 依赖 `nbt`、`BaseType`、`C_API`、`LevelDB`，并用 `MCBELab` 间接规范化方块。
- `BlockType.py` 用 `MCBELab.TransforBlock` 合并/补齐方块状态，`MCBELab` 也提供 `GetNbtID` 等方块实体辅助函数。
- `ChunkType.py` 依赖 `C_API.chunk_parser` / `chunk_serialize` / `chunk_upgrade` 完成位打包与旧版本升级。
- `MCBEWorld/__init__.py` 只导出固定符号（见 §2.2）；`C_API` 是子模块，导入 `package.MCBEWorld` 时会被 `world.py` 触发加载。

### 1.3 典型调用链

```text
读取世界
  GetWorldEdtion(path) / GetWorldEncryptKey(path)
    → World(path)
    → 必要时解密 db/ → LevelDB(db)
    → world.get_chunk(dim, chunk_x, chunk_z)
    → ChunkType.from_leveldb(...)
    → SubChunkType.from_bytes(...) / NBTtoEntity(...) / BlockNbtType.from_nbt(...)

修改并写回
  ChunkType（改 SubChunks / Entities / BlockEntities / Ticks）
    → chunk.to_leveldb(world.world_db, dim, chunk_x, chunk_z, IncludeEntity=True)
    → world.close()   # 关闭数据库并保存 level.dat；不会替你写未保存的 Chunk 对象

结构进出
  MCStructureManage.CommonStructure.from_buffer(...)
    → world.import_CommonStructure(struct, dim, (x, y, z), callback)
    → world.export_CommonStructure(struct, dim, start, end, callback)
    → struct.save_as(...)
```

### 1.4 原生依赖与测试环境

- `package/MCBEWorld/C_API/__init__.py` 在导入时执行 `init()`：按平台从 `ABI_File/` 复制或编译 `MCBEWorld_C_API`，然后尝试 `from . import MCBEWorld_C_API`，失败则回退到 `Command_Simulator_C_API.MCBEWorld_C_API`。两边都不可用时导入失败。
- `package/Py_module/C_leveldb` 同理，需要 `_leveldb` 原生模块；失败时回退到 `Command_Simulator_C_API._leveldb`。
- 测试环境用桩替代原生扩展：`unit_tests/_bootstrap.py` 的 `install_stubs()` 注入 `Command_Simulator_C_API`、`Command_Simulator_C_API._brotli`、`Command_Simulator_C_API._leveldb`、`Command_Simulator_C_API.MCBEWorld_C_API`、`Command_Simulator_C_API.MCBEStructure_C_API`。其中桩 `LevelDB.__init__` 直接抛 `NotImplementedError('leveldb 原生扩展不可用…')`，桩 `MCBEWorld_C_API` 是空模块，因此调用 C 包装函数会缺属性。`unit_tests/support.py:29-31` 会执行打桩，`:94-95` 预先导入两个 C_API 以免后续导入噪声。
- 因此 **没有原生扩展时不能真正打开 `World`**；`unit_tests/test_23_mcbeworld_types.py` 只测试 NBT 基类型、区块键和超平坦子区块，不构造 `World`。本库文档中的世界读写示例需要真实基岩存档与可用原生扩展。

## 2. 代码结构

### 2.1 文件目录

```text
package/MCBEWorld/
├── __init__.py                (23 行) 导出 DimensionID、nbt、LevelDB、MCBELab、BaseType、World、GetWorldEdtion、GetWorldEncryptKey
├── world.py                   (390 行) 存档类型检测/密钥、World 生命周期、结构导入导出、区块查询
├── BaseType/
│   ├── __init__.py            (31 行) 基类型模块聚合导出、ModifyError/ValueError、旧版本方块映射说明
│   ├── ItemType.py            (182 行) ItemType、EnchantEmun、NoneItemNBT
│   ├── EntityType.py          (464 行) EntityType / ItemEntityType / MobType / PlayerType、NotMobEntityList、EffectID、NBTtoEntity
│   ├── BlockType.py           (258 行) BlockPermutationType、BlockNbtType、BE_BlockStates_Parser、OldVersionRunTimeBlock、GetNbtID
│   ├── ChunkType.py           (357 行) SubChunkType、ChunkType、GenerateChunkLevelDBKey、GenerateSuperflatSubChunk、ReadVarint
│   └── OtherType.py           (213 行) LocalPlayer、OnlinePlayer、Scoreboard、Map、Structure、TickingArea
└── C_API/
    ├── __init__.py            (128 行) 原生加载器 init/GetPlatform、C 函数包装
    └── ABI_File/
        ├── Win_amd64.pyd      Windows x64 CPython 扩展
        ├── Linux_x86_64.pyd   Linux x64 扩展（复制为 MCBEWorld_C_API.so）
        └── Linux_aarch64.build Android aarch64 的 ZIP 构建包（解压后由交叉编译器链接）
```

### 2.2 导出关系

`package/MCBEWorld/__init__.py:15-23`：

- `DimensionID`：类常量 `Overworld = 0`、`Nether = 1`、`TheEnd = 2`。
- `nbt`：`package.python_nbt` 的别名；`LevelDB`：`package.Py_module.C_leveldb.LevelDB`；`MCBELab`：`package.MCBELab` 模块。
- `BaseType` 子包、`World`、`GetWorldEdtion`、`GetWorldEncryptKey`。
- 注意函数名拼写是 **`GetWorldEdtion`**（缺少 `i`），全项目调用均使用该拼写。

`package/MCBEWorld/BaseType/__init__.py:22-29` 额外导出：

- 异常：`ModifyError`、`ValueError`（模块自定义类，**不是**内建 `ValueError`）。
- 对象：`ItemType`、`NoneItemNBT`、`EntityType`、`ItemEntityType`、`MobType`、`PlayerType`、`NBTtoEntity`、`BlockPermutationType`、`BlockNbtType`、`OldVersionRunTimeBlock`、`SubChunkType`、`ChunkType`、`GenerateChunkLevelDBKey`、`GenerateSuperflatSubChunk`、`Scoreboard`、`Map`、`Structure`、`TickingArea`。
- **未**从 `BaseType` 导出：`LocalPlayer`、`OnlinePlayer`（在 `BaseType.OtherType` 中）、`EnchantEmun`（在 `ItemType` 模块中）、`BE_BlockStates_Parser`、`GetNbtID`、`ContainerNBT_ID`（在 `BlockType` 模块中）。
- 由于 `BaseType/__init__.py` 先用 `from .ChunkType import ... ChunkType` 绑定，`BaseType.ChunkType` 这个名字是**类**而非子模块；要访问子模块请写 `from package.MCBEWorld.BaseType.ChunkType import ...`。同理 `BaseType.ItemType`、`BaseType.EntityType` 是类。

### 2.3 数据流与分层

1. **字节/NBT 层**：`python_nbt` 的 `TAG_Compound`/`TAG_List`/`NBT_Builder`；NBT 字节流统一使用 `byteorder="little"`。
2. **LevelDB 层**：`package.Py_module.C_leveldb.LevelDB`，支持 `get/put/delete/iterate/keys/__contains__`；本库在 `ChunkType`、`World` 和 `OtherType` 中直接调用。
3. **单类型封装层**：`BaseType` 下的对象把 NBT 片段映射为属性，未映射字段进 `ExtraNBT`；方块用 `BlockPermutationType`，实体/物品同理。
4. **区块层**：`SubChunkType` 负责 4096 个方块索引 + 调色板；`ChunkType` 负责 LevelDB 中一个区块的各个键。
5. **世界层**：`World` 管理目录、`level.dat`、加密、`StructureManager`，并提供 `get_chunk`、结构导入导出。
6. **原生辅助层**：`C_API` 做旧数据升级、位打包解析/序列化、键识别、坐标范围迭代以及 CommonStructure↔Chunk 批量转换；`StructureOperatePosRange` 用 C 实现按区块切片的矩形迭代。

### 2.4 关键实现机制：`level.dat`、`runtime.cache`、结构范围

- 新建世界时（`world.py:125-133`）会创建目录与 `db/`，缺失时写入：
  - `level.dat`：由 `LevelDatFileDefaultData` 先做 base64 解码、再 gzip 解压；
  - `levelname.txt`：UTF-8 写入 `我的世界`；
  - `runtime.cache`：JSON `{"encrypt_key":null}`。
- `level.dat` 格式（`world.py:139-142,203-210`）：前 4 字节 little-endian 数据版本，接着 4 字节 little-endian 的 NBT 长度，再接着该长度的 little-endian NBT 根 Compound。读取时 `data_version` 存入私有字段，`world_nbt` 是根 `TAG_Compound`；`close()` 时按同样头结构写回。
- `runtime.cache`：JSON，保存 `encrypt_key`（base64 字符串或 null）与 `common_structure_range`（导入过的结构范围记录）。构造时读取并在结束时写回；`encrypt_key` 变化也会立刻更新（`world.py:113-115,200-202`）。初始化时若 `common_structure_range` 不存在不会主动补，直到第一次导入。
- 网易解密发生在打开 `World` 时、读取 `level.dat` 之前（`world.py:135-136`）：遍历 `db/` 中所有文件，跳过已经有 `Encrypt_Header` 头的文件，对剩余文件做 XOR 写回（去掉 4 字节头）。`GetWorldEncryptKey` 的密钥推导见 §3.1。

### 2.5 C_API 原生加载器与 `ABI_File` 布局

`C_API/__init__.py` 的 `init()`（`:19-63`）行为：

1. 检查 64 位指针宽度。
2. `GetPlatform()` 通过 `platform.uname()` 识别 `windows_amd64`、`android`（Linux 上若 `getprop` 命令返回码为 0 也会被识别为 android）、`linux_amd64`、`linux_arm64`。
3. 选择目标：
   - **windows_amd64**：`ABI_File/Win_amd64.pyd` → `C_API/MCBEWorld_C_API.pyd`；
   - **android**：解压 `ABI_File/Linux_aarch64.build`（ZIP，内含构建产物），在 `ABI_File` 中调用 `aarch64-linux-android-gcc` 链接，再把 `Linux_aarch64.pyd` 复制到 `site-packages/Command_Simulator_C_API/MCBEWorld_C_API.so`；
   - **linux_amd64**：`ABI_File/Linux_x86_64.pyd` → `C_API/MCBEWorld_C_API.so`；
   - **linux_arm64 及其他**：`init()` 没有对应分支，会抛 `RuntimeError`。
4. 若目标已存在则比较 MD5，相同则跳过复制；否则复制/生成。
5. `init()` 的异常只打印 traceback，不抛出（`:62-63`）；随后的导入若两边都失败才会真正 `ImportError`。

`ABI_File` 文件清单（通过文件头确认）：

| 文件 | 格式 | 目标平台 | 运行时处理 |
| --- | --- | --- | --- |
| `Win_amd64.pyd` | PE / Windows 扩展 | Windows x64 | 复制为 `MCBEWorld_C_API.pyd` |
| `Linux_x86_64.pyd` | ELF / Linux 扩展 | Linux x64 | 复制为 `MCBEWorld_C_API.so` |
| `Linux_aarch64.build` | ZIP 构建包 | Android aarch64 | 解压、交叉编译、复制为 `.so` 到 `site-packages/Command_Simulator_C_API/` |

## 3. 核心对象与属性

### 3.1 `World` 与模块级函数

`World` 构造：`World(world_path: str)`（`world.py:119-177`）。

**属性**

| 属性 | 类型 | 初始值/来源 | 说明 |
| --- | --- | --- | --- |
| `world_name` | `str` | 每次读取 `world_nbt["LevelName"]`，缺省 `"我的世界"` | 属性；setter 必须是非空字符串，只修改 NBT，不写 `levelname.txt` |
| `world_nbt` | `nbt.TAG_Compound` | `level.dat` 解出的根标签 | 可直接读写；赋值时检查类型；需 `close()` 才写回磁盘 |
| `world_db` | `LevelDB` | `LevelDB(db, create_if_missing=True)` | 初始化后直接重新赋值会抛 `RuntimeError`；关闭由 `close()` 负责 |
| `encrypt_key` | `bytes \| None` | 8 字节密钥；优先来自本次检测，其次 `runtime.cache` | 只能是 `bytes` 或 `None`；赋值时校验长度 8 并缓存 base64；用于关闭时重新加密 |
| `StructureManager` | `BaseType.Structure` | `Structure(world_db)` | 负责 `structuretemplate_*` 键；实现上可被重新赋值（见 §5） |
| `global_block_palette` | `list`（只读副本） | 构造时遍历 `~nbt_registry_*` 解析 | 性能考虑返回副本；当前元素是原始 `TAG_Compound`，见 §5 |
| `__runtime_cache` | `dict`（私有） | `runtime.cache` | 含 `encrypt_key`、`common_structure_range` |

**主要方法**

| 方法 | 签名/参数 | 返回 | 说明 |
| --- | --- | --- | --- |
| `close` | `close(encryption=False)` | `None` | 写 `runtime.cache`、序列化写回 `level.dat`、关闭 LevelDB；`encryption=True` 且 `encrypt_key` 非空时再对 `db/` 做网易加密。重复调用无副作用（`__del__` 也会调用） |
| `import_CommonStructure` | `(CommonStructure, dimension: int, startPos: Tuple[int,int,int], CallbackFunc=None)` | `None` | 把结构按“最小角”放到 `startPos`；详见 §4.3 |
| `export_CommonStructure` | `(CommonStructure, dimension: int, startPos, endPos, CallbackFunc=None)` | `None` | 将闭区间区域导出进传入对象（会重新初始化该对象）；详见 §4.3 |
| `get_chunk` | `(dimension, chunk_pos_x, chunk_pos_z)` | `ChunkType \| None` | 先 `chunk_exists`，再 `ChunkType.from_leveldb(self, ...)` |
| `chunk_exists` | `(dimension, chunk_pos_x, chunk_pos_z)` | `bool` | 检查区块键 `,`（44）或 `6`（54）是否存在，任一存在即 `True` |
| `chunk_pos_iter` | `(dimension)` | 可迭代 `(chunk_x, chunk_z)` | 遍历 `world_db.keys()`，用 `C_API.is_chunk_key` 识别操作码 `6` 的区块键 |
| `__str__` | `()` | 字符串 | 形如 `<MCBEWorld name='我的世界' encrypt=False>` |

**模块级函数**（`world.py:10-41`）

| 函数 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `GetWorldEdtion` | `(path: str)` | `"Netease" \| "Bedrock" \| None` | 需要同时存在 `level.dat` 与 `db/CURRENT`，否则 `None`；读 `db/CURRENT` 前 4 字节，等于 `Encrypt_Header`（`b"\x80\x1d\x30\x01"`）则 `"Netease"`，否则 `"Bedrock"` |
| `GetWorldEncryptKey` | `(path: str)` | `bytes \| None` | `db/CURRENT` 不存在或未加密返回 `None`；取 `db/` 下第一个名字以 `MANIFEST` 开头的文件，用 `文件名 + b"\x0a"` 与 `CURRENT` 头部之后的字节循环 XOR，取前 8 字节作为密钥 |

补充事实：

- `World` 构造时若存档原本是网易版且 `CURRENT` 有加密头，会先解密再打开数据库；解密后 `CURRENT` 不再带 `Encrypt_Header`，因此**之后 `GetWorldEdtion` 会返回 `"Bedrock"`**。
- `encrypt_key` 在构造函数末尾会优先采用 `runtime.cache` 保存的 key，即“已解密但仍保留密钥”的世界再次打开时，`world.encrypt_key` 仍可能是 8 字节值（`world.py:153-167`）。
- `world.close()` 默认 `encryption=False`，不会自动恢复网易加密；只有显式 `close(encryption=True)` 才会加密（并要求 `encrypt_key` 非 `None`）。详见 §5。

### 3.2 `ItemType`

构造：`ItemType(id: str, count: int = 1, data_value: int = 0)`。`id` 无命名空间且不含冒号时自动补 `minecraft:`。`Count` 用 `ctypes.c_int8` 截断，`DataValue` 用 `ctypes.c_int16` 截断。

**属性与 NBT 对应**（`ItemType.py:71-127`）

| 属性 | 类型 | NBT 字段（读 / 写） | 说明 |
| --- | --- | --- | --- |
| `Identifier` | `str` | 顶层 `Name` | 读写；赋值自动补命名空间 |
| `Count` | `int` | 顶层 `Count`（TAG_Byte） | int8 截断 |
| `DataValue` | `int` | 顶层 `Damage`（TAG_Short） | 物品数据值；与 `tag.Damage` 不是同一字段 |
| `CanDestroy` | `List[str]` | 顶层 `CanDestroy`（字符串列表） | 可原地 append；写入时过滤非字符串 |
| `CanPlaceOn` | `List[str]` | 顶层 `CanPlaceOn`（字符串列表） | 同上 |
| `Name` | `str` | `tag.display.Name` | 自定义名称 |
| `Lore` | `List[str]` | `tag.display.Lore` | 自定义描述 |
| `Damage` | `int` | `tag.Damage` | 耐久损耗，TAG_Short |
| `Enchantment` | `Dict[str, int]` | `tag.ench` 的 `{id, lvl}` 列表 | 键必须属于 `EnchantEmun`（见下） |
| `ItemLockMode` | `None \| "lock_in_slot" \| "lock_in_inventory"` | `tag["minecraft:item_lock"]`（1/2） | 赋 `0/1/2` 会转换为对应字符串；0 对应 `None` |
| `KeepOnDeath` | `bool` | `tag["minecraft:keep_on_death"]`（TAG_Byte） | 文档注释写 `int`，代码实际为 `bool` |
| `Items` | `Dict[int, ItemType]` | `tag.Items` 列表（每项带 `Slot`） | 容器内物品（如潜影盒） |
| `ExtraNBT` | `nbt.TAG_Compound` | `tag` 下其余字段 | 读写时与字段合并，保留未知数据 |

- `EnchantEmun`（源码拼写如此）是 `dict[str, int]`，覆盖 `protection`(0) 到 `breach`(40)；附魔 NBT 的 `id`/`lvl` 都是 TAG_Short，读取时按数字 ID 查表得英文键。
- `from_nbt(nbt_data)` 要求 `Name` 非空，否则返回 `None`；非法类型也返回 `None`。`to_nbt()` 每次都写 `WasPickedUp=0`、空的 `display`（除非有内容）、`tag.Damage` 与 `minecraft:keep_on_death`；`Items` 仅非空时写。
- `copy()` 重新构造后通过 `object.__setattr__` 复制各属性并深拷贝 `Items` 与 `ExtraNBT`；是少数可用的 `copy` 实现。
- `NoneItemNBT` 是模块级常量，由空 `ItemType` 生成后删掉 `tag`、`CanDestroy`、`CanPlaceOn`；**共享对象，使用前务必 `.copy()`**。例如 `MobType.to_nbt` 就是这样做。
- 异常：赋值未知/不支持类型的已有属性抛模块自定义 `ValueError`，赋值不存在的属性抛 `ModifyError`；`CanDestroy` 等可变容器可原地修改。

### 3.3 实体类型：`EntityType` 及其子类

继承关系：

```text
EntityType
├── ItemEntityType        掉落物（minecraft:item）
└── MobType
    └── PlayerType        玩家（minecraft:player）
```

构造：`EntityType(id, pos=[0,0,0], rotation=[0,0])`（子类参数相同）。`Pos`、`Rotation` 实际存为 `array.array("f")`；`UniqueID` 构造时随机生成 `[-2**62, 2**62]` 的整数。`Pos` 坐标可在原地改元素，但不能整套重新赋值。

#### 3.3.1 `EntityType` 公共属性

| 属性 | 类型 | NBT 字段 | 代码是否实现读写/说明 |
| --- | --- | --- | --- |
| `UniqueID` | `int` | `UniqueID` | 读：`from_nbt` 读入；写：`to_nbt` **未使用该属性**，而是重新随机一个 32 位负数 Long（见 §5） |
| `Identifier` | `str` | `identifier` | 读：`from_nbt` 使用；写：`to_nbt` 写出。赋值逻辑有命名空间判断错误（见 §5） |
| `Pos` | `array("f")` 3 项 | `Pos`（TAG_List[TAG_Float]） | 读写 3 个坐标 |
| `Rotation` | `array("f")` 2 项 | `Rotation`（TAG_List[TAG_Float]） | 读写 2 个角度 |
| `CustomName` | `str` | `CustomName` | 读写；读时缺失则 `""` |
| `CustomNameVisible` | `bool` | `CustomNameVisible` | 读写 |
| `Invulnerable` | `bool` | `Invulnerable` | 读写 |
| `Tags` | `set` | `Tags`（字符串列表） | 读：填充集合；写：**不从该集合输出**，实际通过 `ExtraNBT` 原样写回；`from_nbt` 也未把它排除在 `ExtraNBT` 外 |
| `ChestItems` | `Dict[int, ItemType]` | `ChestItems`（带 `Slot` 的物品列表） | 读写；仅容器类实体使用 |
| `FallingBlock` | `BlockPermutationType \| None` | `FallingBlock`（Compound） | 读写；下落方块实体使用 |
| `ExtraNBT` | `nbt.TAG_Compound` | 所有未映射字段 | 读：除固定键外全部复制；写：合并回去（后写覆盖同名） |

`EntityType` 方法：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `from_nbt` | `(nbt_data, Obj=None)` | `EntityType \| None` | `identifier` 缺失/为空返回 `None`；随后直接索引 `UniqueID`/`Pos`/`Rotation`，这些键缺失会抛 `KeyError`；可用 `Obj` 传入已构造的子类实例 |
| `to_nbt` | `()` | `nbt.TAG_Compound` | 生成 `identifier`、新随机 `UniqueID`、`Pos`、`Rotation`、`CustomName`、`CustomNameVisible`、`Invulnerable`，再合并可选字段与 `ExtraNBT` |
| `copy` | `()` | `EntityType` | 复制后重新随机 `UniqueID`；当前实现会因重新赋值 `Pos` 等触发校验异常（见 §5） |
| `__setattr__` / `__delattr__` | 内部协议 | — | 只允许赋值 `Identifier`、`CustomName`、`UniqueID`、`CustomNameVisible`、`Invulnerable`；其他已有属性抛自定义 `ValueError`，未知属性抛 `ModifyError`；禁止删除 |

#### 3.3.2 `ItemEntityType`

| 属性 | 类型 | NBT 字段 | 说明 |
| --- | --- | --- | --- |
| `Age` | `int` | `Age`（TAG_Short） | 存活时间；int16 截断；读写 |
| `Health` | `int` | `Health`（TAG_Short） | 生命；int16 截断；读写 |
| `Item` | `ItemType \| None` | `Item`（Compound） | 物品实体持有的物品；构造默认 `None`，`to_nbt` 假设非空（为 `None` 会抛 `AttributeError`） |

- 固定使用 `minecraft:item` 标识；`from_nbt` 不读取/不信任源 NBT 的 `identifier`；它直接索引 `Age`、`Health`、`Item`，缺失会抛 `KeyError`。
- `from_nbt` 把 `Age`/`Health`/`Item` 从 `ExtraNBT` 中删除，避免重复。
- 由于 `EntityType.__setattr__` 的白名单不含 `Pos`/`Tags` 等，构造对象后同样需要原地修改这些容器。

#### 3.3.3 `MobType`

| 属性 | 类型 | NBT 字段 | 说明 |
| --- | --- | --- | --- |
| `ActiveEffects` | `Dict[str, Dict[str, int]]` | `ActiveEffects`（Compound 列表） | 键为 `EffectID` 中的名称；值为 `{"Amplifie": 等级, "Duration": 时长, "ShowParticles": 粒子}`；注意原键拼写为 **`Amplifie`** |
| `Mainhand` | `ItemType \| None` | `Mainhand` 列表第 0 项 | 主手物品 |
| `Offhand` | `ItemType \| None` | `Offhand` 列表第 0 项 | 副手物品 |
| `ArmorHead` | `ItemType \| None` | `Armor` 列表下标 0 | 头盔位 |
| `ArmorChest` | `ItemType \| None` | `Armor` 列表下标 1 | 胸甲位 |
| `ArmorLegs` | `ItemType \| None` | `Armor` 列表下标 2 | 护腿位 |
| `ArmorFeet` | `ItemType \| None` | `Armor` 列表下标 3 | 靴子位 |
| `ArmorWolf` | `ItemType \| None` | `Armor` 列表下标 4 | 狼铠位 |

- `from_nbt` 直接以 `nbt_data["Offhand"]`、`nbt_data["Mainhand"]`、`nbt_data["Armor"]` 访问列表；这些键缺失会抛 `KeyError`（不是静默兼容）。随后调用 `EntityType.from_nbt` 并从 `ExtraNBT` 删除对应键。
- 药效的 `Id` 为 1 起始索引，查 `EffectID`（36 项，从 `speed` 到 `raid_omen`）；`Id` 超范围会越界。
- `to_nbt` 固定写 5 项 `Armor` 列表（空位用 `NoneItemNBT.copy()`）；`ActiveEffects` 写 `Ambient`、`DisplayOnScreenTextureAnimation`、`DurationEasy/Hard/Normal`、`FactorCalculationData` 等附加字段。
- `MobType.copy()` 在父类 `copy()` 基础上复制药效字典；父类 `copy()` 当前不可用（见 §5）。

#### 3.3.4 `PlayerType`

除继承 `EntityType`/`MobType` 的字段外，还映射：

| 属性 | 类型 | NBT 字段 | 说明 |
| --- | --- | --- | --- |
| `GameMode` | `int` | `PlayerGameMode` | 读 `PlayerGameMode`，写回为 int |
| `Dimension` | `int` | `DimensionId` | 玩家维度 |
| `LevelData` | `Dict["Level"\|"Progress", int]` | `PlayerLevel` / `PlayerLevelProgress` | `Progress` 写为 TAG_Float |
| `SpawnLocation` | `Dict["Dimension"\|"X"\|"Y"\|"Z", int]` | `SpawnDimension` / `SpawnX` / `SpawnY` / `SpawnZ` | 出生点 |
| `Inventory` | `Dict[int, ItemType]` | `Inventory`（按 `Slot`） | 背包 |
| `EnderChestInventory` | `Dict[int, ItemType]` | `EnderChestInventory`（按 `Slot`） | 末影箱 |
| `Mainhand`（继承） | `ItemType \| None` | 从 `SelectedInventorySlot` 取 | **只读映射**：`from_nbt` 用 `SelectedInventorySlot` 选主手，`to_nbt` 不再写回该字段 |

- `PlayerType.from_nbt` 调用 `MobType.from_nbt`，因此同样依赖 `Mainhand`/`Offhand`/`Armor`/`ActiveEffects` 等键；`to_nbt` 继承 Mob 的护甲/手部/药效输出，再加玩家字段。`PlayerType.copy()` 主动抛 `RuntimeError("玩家对象无法被拷贝")`。
- 玩家自己的 `Inventory` 与 `EnderChestInventory` 会被 `PlayerType.from_nbt` 从 `ExtraNBT` 删除。

#### 3.3.5 实体分派：`NBTtoEntity`

`NBTtoEntity(nbt_data)`（`EntityType.py:454-463`）接受 `bytes` 或 `TAG_Compound`；`bytes` 用 `read_from_nbt_file` 解析。没有 `identifier` 时返回 `None`；否则规范化命名空间后分派：

| `identifier` | 返回类型 |
| --- | --- |
| `minecraft:player` | `PlayerType` |
| `minecraft:item` | `ItemEntityType` |
| 属于 `NotMobEntityList` 的 ID（箭、船、矿车、投掷物、经验球等非生物实体） | `EntityType` |
| 其他（生物） | `MobType` |

`NotMobEntityList` 在模块加载时由裸 ID 更名为 `minecraft:` 前缀；`EffectID` 是药效名称表。没有命中专用类的未知实体按 `MobType` 处理。

### 3.4 方块类型与旧版本映射

#### 3.4.1 `BlockPermutationType`

构造：`BlockPermutationType(id, state={}, waterlogged=False, version=17959425)`。`id` 与 `state` 会先交给 `MCBELab.TransforBlock`：补命名空间、按旧格式/状态表补齐默认状态、丢弃无效状态、排序。

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `Identifier` | `str` | 规范化后的方块 ID | 初始化后不可重新赋值 |
| `States` | `MappingProxyType` | 规范化状态字典 | 只读视图；不能赋值，也不能增删状态；需要新状态请新建对象 |
| `Waterlogged` | `bool` | `False` | 仅存在于对象中，`to_nbt` 不写该字段 |
| `Version` | `int` | 默认 17959425（来自构造/`from_nbt` 的默认值） | 写入 NBT 的 `version` |

- `__eq__` 通过比较 `(Identifier, Waterlogged, *States.items())` 的 hash 判断相等；`__hash__` 返回该元组的 hash。`States` 为只读映射，因此对象可用于集合/`list.index`。
- `__setattr__` 只禁止**覆盖已有属性**（允许添加新属性）；`__delattr__` 总是抛 `ModifyError`。
- 方法：
  - `from_nbt(nbt_data)`：要求 `name` 存在（否则 `None`）；优先读 `states` 子 Compound，没有时读 `val` 并调用 `MCBELab.TransforBlock`；TAG_Byte→`bool`、TAG_Int→`int`、TAG_String→`str`；`version` 缺省 17959425。**不读取 `Waterlogged`**。
  - `to_nbt()`：写 `{name, states, version}`；`states` 中只输出 `bool`（TAG_Byte）、`int`（TAG_Int）、`str`（TAG_String），不写 `Waterlogged`。
- 注意：`States` 为只读映射，`BlockPermutationType("stone").States["x"] = ...` 不可行；另外 `__setattr__` 允许添加任意新属性，与“不可变”语义不完全一致。

#### 3.4.2 `BlockNbtType`

构造：`BlockNbtType(id, pos=[0,0,0])`。这里的 `id` 是**方块实体类型 ID**（如 `Chest`、`Hopper`），不是方块 ID；`pos` 为世界坐标。

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `Identifier` | `str` | 构造参数 | NBT `id`；可赋 `str` |
| `x` / `y` / `z` | `int` | 构造参数 | NBT 坐标；赋值经 `ctypes.c_int32` 截断 |
| `CustomName` | `str` | `""` | 自定义名 |
| `Items` | `Dict[int, ItemType]` | `{}` | 仅映射顶层 `Items` 列表（要求同时含 `Name` 与 `Slot`，`Slot` 能转成整数后按槽位填入） |
| `ExtraNBT` | `nbt.TAG_Compound` | 空 Compound | 其他全部 NBT 字段 |

- `from_nbt` 要求 `id`、`x`、`y`、`z` 都存在，否则返回 `None`；`CustomName` 可选；`Items` 中非 `Name`/`Slot` 或槽位非整数的项跳过。
- `to_nbt` 必写 `id`、`x`、`y`、`z`、`CustomName`；`Items` 非空时写列表并给每项加 TAG_Byte `Slot`；`ExtraNBT` 合并最后。
- `x/z` 在 `ChunkType.to_leveldb` 写区块缓存前会按 `(x % 16) + chunk_x * 16` 校正（`y` 不变），故导出/导入后坐标可用于区块内定位。
- `BlockType.py` 另含 `ContainerNBT_ID` 与 `GetNbtID(id)`：后者通过 `ContainerNBT_ID` 和 `command_block`/`hanging_sign`/`_sign`/`_shelf` 后缀，把方块 ID 映射为 Bedrock 方块实体 NBT 名称；这两个符号没有从 `BaseType` 导出，且 `MCBELab` 有一份功能相近的实现。

#### 3.4.3 `BE_BlockStates_Parser` 与旧运行时 ID

- `BlockType.BE_BlockStates_Parser(s: str)`（`BlockType.py:44-72`）：解析 `[key=value, ...]` 形式的方块状态字符串；键/值按 JSON 规则处理引号、布尔与整数，支持 `=` 或 `:`；首个非空白字符不是 `[` 时返回 `{}`，遇到非法输入提前停止并返回已解析部分。它**不是**从 `BaseType` 导出；`MCBELab.block` 另有一份同名实现供 `TransforBlock` 使用。
- `OldVersionRunTimeBlock`：按数字 ID 排列的 1.0–1.2 旧方块英文 ID 列表（`BlockType.py:6-37`），仅在读取 v0 子区块时用于把 `(旧数字 ID, 数据值)` 还原成现代方块，再经 `MCBELab.TransforBlock` 升级状态。它与 `MCBELab` 的 `RuntimeID_to_Block`、`SCHEMATIC_Block_to_RuntimeID` 不是同一张表，后者服务于结构文件/数据值转换。
- v8/v9 子区块调色板直接保存 NBT 方块预设，由 `BlockPermutationType.from_nbt` 读取；v10 调色板保存的是**全局 registry 编号**，需要 `world.global_block_palette` 才能还原（当前实现存在类型问题，见 §5）。

### 3.5 区块与子区块

#### 3.5.1 `SubChunkType`

构造：`SubChunkType()`，16×16×16 子区块。

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `Version` | `int` | `9` | 构造默认值；`from_bytes` 不修改它，`to_bytes` 按 `self.Version` 写出但字段布局固定为 v9 |
| `BlockIndex` | `array("H")` | 4096 个 0 | 每个格子的调色板下标；展平顺序按 C 扩展为 `x * 256 + z * 16 + y` |
| `BlockPalette` | `List[BlockPermutationType]` | `[air]` | 方块层调色板；v10 从 `from_bytes` 直接读时元素可能是 `int`（registry 编号） |
| `ContainBlockIndex` | `array("H")` | 4096 个 0 | 第二层（水/含水层）下标 |
| `ContainBlockPalette` | `List[BlockPermutationType]` | `[air, water(liquid_depth=0)]` | 第二层调色板 |
| `bit_size` / `block_size` | 类属性 `list` | `[1,2,3,4,5,6,8,16]` / `[2,4,8,16,32,64,256,65536]` | 序列化时按调色板长度选择每格位数 |

方法：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `from_bytes` | `(bytes_io: bytes \| io.IOBase)` | `SubChunkType` | 解析下列版本；输入类型不符抛 `TypeError`；多数截断数据抛 `RuntimeError`（v10 varint 读到末尾抛 `EOFError`）；未知版本抛 `RuntimeError` |
| `to_bytes` | `(layer_id: int)` | `bytes` | 以 v9 布局、固定 2 个 storage 层写出，头部写入 `layer_id`；即使对象来源是 v0/v1/v8/v10，也没有对应的逆向写出分支 |

读取版本差异（`ChunkType.py:86-166`）：

| 头部 `version` | 读取内容 | 结果 |
| --- | --- | --- |
| `0` | 1 字节版本 + 4096 字节方块 ID + 2048 字节 nibble 数据值 | `chunk_upgrade` 写入 `BlockIndex` 并返回 256×256×2 的查找表；Python 再据查找表与 `OldVersionRunTimeBlock` 构调色板；`Version` 仍为 9 |
| `1` | 位宽字节、位打包索引、4 字节调色板项数、NBT 调色板项 | 逐项 `BlockPermutationType.from_nbt` |
| `8` | 1 字节层数；每层：位宽字节、索引、4 字节项数、NBT 调色板 | 支持读取，写出会变为 v9 |
| `9` | 2 字节（取第 1 字节为层数，第 2 字节为 y 索引被丢弃）；每层同上 | 当前写出的就是该格式 |
| `10` | 2 字节（第 1 字节层数，第 2 字节 y 索引）；每层：1 字节 palette_header、varint 项数、varint 调色板项、可选 `0x80`、1 字节 storage_header、位打包数据 | 调色板读成 `int` 列表，必须借助 World 映射；详见 §5 |

- `GenerateChunkLevelDBKey(dimension, chunk_x, chunk_z, operation_id=None)`（`ChunkType.py:13-19`）：`chunk_x`、`chunk_z` 为 4 字节有符号 little-endian；**除主世界（dimension=0）外**再附 4 字节有符号维度；`operation_id` 非空时附 1 字节。例如主世界 `(1,2)` 的基础键是 `01 00 00 00 02 00 00 00`（8 字节），下界键再加 `01 00 00 00`。
- `GenerateSuperflatSubChunk()`：新建 `SubChunkType`，用 `DefaultChunkData` 填充 `BlockIndex`，并把 `BlockPalette` 设为 `DefaultChunkPalette`（air/bedrock/dirt/grass），用于缺失的 `-4` 层。
- `ReadVarint(buf, count=1)` 是 v10 解析用的 LEB128 内部助手，不对外导出。

#### 3.5.2 `ChunkType`

构造：`ChunkType()`，默认 `Version=41`。

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `Version` | `int` | `41` | 可赋值 int；写入 `,` 键时取 1 字节（>255 会溢出）；读取缺失 `,` 键时保持 41 |
| `SubChunks` | `Dict[int, SubChunkType]` | `{}` | 键为子区块层号（如 `-4`、`0`）；可在原地增删 |
| `Entities` | `List[EntityType \| ItemEntityType \| MobType]` | `[]` | 真实类型是列表，尽管类文档写成 `Dict[bytes, EntityType]` |
| `BlockEntities` | `List[BlockNbtType]` | `[]` | 方块实体 |
| `PendingTicks` | `List[nbt.TAG_Compound]` | `[]` | 计划刻 NBT |
| `RandomTicks` | `List[nbt.TAG_Compound]` | `[]` | 随机刻 NBT |

方法：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `from_leveldb` | `(minecraft_world, dimension, chunk_x, chunk_z)` | `ChunkType` | 从 `minecraft_world.world_db` 读取版本、子区块、实体、方块实体、计划刻/随机刻；异常大多被捕获跳过 |
| `to_leveldb` | `(minecraft_leveldb, dimension, chunk_x, chunk_z, *, IncludeEntity=False)` | `None` | 写回 `,`、`6`、`3`/`:`、方块实体 `1`，再逐个写子区块；仅 `IncludeEntity=True` 时写 `digp`/`actorprefix` 实体 |

`from_leveldb` 读取的键（基础键记为 `K = GenerateChunkLevelDBKey(...)`）：

| 键 | 内容 |
| --- | --- |
| `K + b","` | 区块版本（1 字节 little-endian，缺省 41） |
| `K + b"/" + 1 字节有符号层号` | 子区块，扫描 `-128..127`；v10 的整数调色板项会用 `global_block_palette` 替换 |
| `b"digp" + K` | 实体索引，每 8 字节为一组；对每组取 `actorprefix`+索引作为实体 NBT 键 |
| `K + b"1"` | 拼接的方块实体 NBT 流；逐条 `BlockNbtType.from_nbt` |
| `K + b"3"` | 计划刻 NBT 流 |
| `K + b":"` | 随机刻 NBT 流 |

补充：

- 没有 `digp` 时实体为空；没有 `K+b"1"` 时方块实体为空；解析失败通常被 `except: pass`/`continue` 吞掉。读取计划刻/随机刻及方块实体的 `while` 循环没有“读取出错后至少前进”的进度保护（见 §5）。
- `to_leveldb` 的实体索引字节来自 `Entity.to_nbt()["UniqueID"]`：`(-(UniqueID >> 32)).to_bytes(4,"big") + (UniqueID & 0xffffffff).to_bytes(4,"big")`；由于 `EntityType.to_nbt` 当前会换新 ID，该索引也会随每次写入变化（见 §5）。
- `to_leveldb` 不会删除当前 `SubChunks` 中已不存在的旧子区块键，也不会在 `IncludeEntity=False` 时删除旧实体键。

#### 3.5.3 区块存储键概览

| 键构造 | 长度（主世界/其他维度） | 含义 |
| --- | --- | --- |
| `K`（无操作码） | 8 / 12 | 区块基础键 |
| `K + b","`（操作码 44，即 ASCII `,`） | 9 / 13 | 区块版本 |
| `K + b"6"`（操作码 54） | 9 / 13 | 区块存在/初始化标记；`ChunkType.to_leveldb` 固定写 `b"\x02\x00\x00\x00"`，结构导入写同样内容 |
| `K + b"/" + layer` | 10 / 14 | 子区块数据，`layer` 为有符号 1 字节的 y 层号（`y//16`） |
| `K + b"1"` | 9 / 13 | 方块实体 NBT 流 |
| `K + b"3"` | 9 / 13 | 计划刻 NBT 流 |
| `K + b":"` | 9 / 13 | 随机刻 NBT 流 |
| `b"digp" + K` | 12 / 16 | 实体索引 |
| `b"actorprefix" + 8 字节索引` | 19 | 单个实体 NBT |

- 主世界（0）键不含维度字段，下界（1）与末地（2）键含 4 字节维度。
- `C_API.is_chunk_key(key_bytes, dimension)` 只接受长度 9（dimension=0）或 13（dimension≠0）且最后 1 字节为 ASCII `6` 的键；其他键、维度不符均返回 `False`，命中时返回 `(chunk_x, chunk_z)`。因此 `chunk_pos_iter` 只枚举操作码 `6` 的区块键。
- `World.chunk_exists` 同时检查操作码 44 和 54。

#### 3.5.4 子区块坐标顺序与层号

- `BlockIndex` 的格子顺序按 C 扩展代码为 `local_x * 256 + local_z * 16 + local_y`（`x` 最慢、`z` 中间、`y` 最快）；结构导入导出使用同一约定（`C_extension/C_MCBEWorld/fast_api.c:296,382`）。
- 层号 = `floor(world_y / 16)`（C 的 `number_div` 对负数向下取整）；主世界可覆盖 `-4..19`，对应 y `-64..319`。`import_CommonStructure` 按结构 y 范围加载/新建对应层；缺失的 `-4` 层会用超平坦子区块填充。

### 3.6 其他存档对象（`BaseType.OtherType`）

这些类都接收/使用 `LevelDB` 对象；`from_leveldb` 的主要读入键与 `to_leveldb` 写出的键如下：

| 类 | 导入路径 | 属性 | LevelDB 键 | 方法与行为 |
| --- | --- | --- | --- | --- |
| `LocalPlayer` | `BaseType.OtherType`（未从 `BaseType` 导出） | `player: TAG_Compound` | `b"~local_player"` | `from_leveldb(leveldb)` 键缺失返回 `None`；`to_leveldb(leveldb)` 写小端 NBT |
| `OnlinePlayer` | `BaseType.OtherType`（未导出） | `players: Dict[str, TAG_Compound]` | 所有以 `b"player_"` 开头的键 | `from_leveldb` 把键按 UTF-8 解码为字典键；`to_leveldb` 逐个写回 |
| `Scoreboard` | `BaseType` 导出 | `nbt: TAG_Compound` | `b"scoreboard"` | `from_leveldb` 缺失返回 `None`；`to_leveldb` 写回 |
| `Map` | `BaseType` 导出 | `maps: Dict[str, TAG_Compound]` | 所有以 `b"map_"` 开头的键 | 键保留完整字符串（如 `map_0`） |
| `Structure` | `BaseType` 导出（`World.StructureManager` 即它） | 私有 `__leveldb` | `b"structuretemplate_<name>"` | `len()` 数量；`iter` 名称；`in` 判断；`get(name)` 取原始 bytes；`set(name, bytes)` 写入；`delete(name)`；`clear()`；`getAll()` 返回名称列表 |
| `TickingArea` | `BaseType` 导出 | `tickingareas: Dict[str, TAG_Compound]` | 所有以 `b"tickingarea_"` 开头的键 | 字典键是前缀后的名称（按第一个 `_` 切分一次）；`to_leveldb` 重组键写回 |

- `Structure` 的 `set` 只有 `put` 没有返回值（类型注解写 `-> bytes` 但实现返回 `None`）；`get` 的值是结构模板 NBT 原始 bytes，不是 `CommonStructure`。
- `LocalPlayer`、`Scoreboard` 的 `from_leveldb` 只把 `leveldb.get` 包在裸 `except` 中（键缺失或读取异常返回 `None`），随后的 NBT 解析没有异常保护；`OnlinePlayer`/`Map`/`TickingArea` 按前缀过滤键，不做其他格式校验。

### 3.7 C_API 函数（`package.MCBEWorld.C_API`）

```python
cycle_xor(bytes1: bytes, bytes2: bytes) -> bytes
chunk_upgrade(array1: array.array, block_index: bytes, block_data: bytes) -> bytes
chunk_parser(bytes1: bytes, array1: array.array, block_use_bit: int) -> None
chunk_serialize(array1: array.array, block_count: int) -> bytes
is_chunk_key(key_bytes: bytes, dimension: int) -> Union[Literal[False], tuple]
StructureOperatePosRange(startX: int, startZ: int, endX: int, endZ: int) -> Iterable[Tuple[int,int,int,int]]
import_CommonStructure_to_chunk(startX, startY, startZ, SizeX, SizeY, SizeZ,
    chunkStartX, chunkStartY, chunkStartZ, chunkEndX, chunkEndY, chunkEndZ,
    subchunk, blockindex: array.array, blockList: list, Array: array.array) -> None
export_chunk_to_CommonStructure(startX, startY, startZ, SizeX, SizeY, SizeZ,
    chunkStartX, chunkStartY, chunkStartZ, chunkEndX, chunkEndY, chunkEndZ,
    subchunk, blockindex: array.array, blocklog: dict, blockList: list,
    Array1: array.array, Array2: array.array) -> None
```

| 函数 | 行为 |
| --- | --- |
| `cycle_xor` | 把 `bytes1` 每个字节与 `bytes2` 循环异或，返回等长 `bytes`；未对空 `bytes2` 做保护（C 端按 `key_len` 取模） |
| `chunk_upgrade` | 旧区块升级：把 4096 个旧数字方块 ID 与 2048 个 nibble 数据值按唯一对建立查找表，返回 256×256×2 字节的 `array("H")` 查找表；同时把映射后的调色板下标写入 `array1`（`ChunkType` 当前传 `BlockIndex`） |
| `chunk_parser` | 把位打包的 4096 个下标写入 `array1`；要求字节长度是 4 的倍数、位宽 1..32；包装层参数顺序与 C 内部顺序不同（包装层已转置） |
| `chunk_serialize` | 把 4096 项 `array1` 按位宽序列化为字节；参数名 `block_count` 实际表示每格位宽；要求 `array1` 长度 4096 |
| `is_chunk_key` | 判定区块键是否为操作码 `6` 的键并返回 `(x, z)`；仅 9/13 字节长度的键可能命中 |
| `StructureOperatePosRange` | 把 `[startX,endX) × [startZ,endZ)` 按 16×16 区块切割为 `(x1,z1,x2,z2)` 的惰性迭代器；矩形按“x 外层、z 内层”推进，端点处裁剪，负坐标采用向下取整；支持 `len()` |
| `import_CommonStructure_to_chunk` | 在已准备好的子区块字典中，把 CommonStructure 的方块索引映射到子区块 `BlockIndex`；`blockindex` 为 CommonStructure 索引数组，`blockList` 为 CommonStructure 调色板（`BlockPermutationType`），`Array` 为 CommonStructure→子区块调色板的 16 位缓存数组 |
| `export_chunk_to_CommonStructure` | 从子区块读取方块索引与含水层索引，填入 CommonStructure 的 `block_index`/`contain_index`，并向 `blockList` 追加新方块；`Array1`/`Array2` 为转换缓存数组 |

- `chunk_parser`/`chunk_serialize` 只做原始数组读写，不检查调色板；`BlockIndex` 中下标是否合法由调用方保证。
- C 扩展中 `is_chunk_key` 只识别最后字节 `'6'` 的长度-9/13 键；`StructureOperatePosRange` 的长度计算为 `x_len * z_len`，其中 `x_len = floor((endX-1)/16) - floor(startX/16) + 1`（对正负坐标都使用 C 的向下取整除法）。

## 4. API 调用方法

### 4.1 推荐导入

```python
# 存档与元数据
from package.MCBEWorld import (
    DimensionID, World, GetWorldEdtion, GetWorldEncryptKey, BaseType, C_API, nbt, LevelDB,
)

# 基类型（注意 BaseType.ChunkType 解析为类；需要子模块时用完整路径）
from package.MCBEWorld.BaseType import (
    ItemType, NoneItemNBT, EntityType, ItemEntityType, MobType, PlayerType, NBTtoEntity,
    BlockPermutationType, BlockNbtType, ChunkType, SubChunkType,
    GenerateChunkLevelDBKey, GenerateSuperflatSubChunk,
    Scoreboard, Map, Structure, TickingArea,
)
from package.MCBEWorld.BaseType.ItemType import EnchantEmun
from package.MCBEWorld.BaseType.BlockType import BE_BlockStates_Parser, GetNbtID, ContainerNBT_ID
from package.MCBEWorld.BaseType.OtherType import LocalPlayer, OnlinePlayer
from package.MCBEWorld.BaseType.ChunkType import GenerateSuperflatSubChunk as make_flat
```

- `import package.MCBEWorld` 会加载 `C_API` 和 `C_leveldb` 原生模块；在无原生扩展的测试环境先用 `_bootstrap.install_stubs()`（见 §1.4）。
- `BaseType` 的 `ValueError`/`ModifyError` 是自定义异常；`except ValueError` 捕获不到它们，除非导入的正是 `BaseType.ValueError`。

### 4.2 读取存档与区块（需要真实存档与原生扩展）

以下示例中的 `path`、`entity_nbt_bytes` 需替换为真实路径/存档数据。

```python
from package.MCBEWorld import World, DimensionID, GetWorldEdtion

path = r"path/to/minecraftWorld"
print(GetWorldEdtion(path))        # "Bedrock" / "Netease" / None

world = World(path)
try:
    print(world.world_name)        # 来自 level.dat 的 LevelName；缺失时回退 "我的世界"
    print(type(world.world_nbt), world.world_nbt["LevelName"].value)

    # 遍历操作码 6 的区块键
    for cx, cz in world.chunk_pos_iter(DimensionID.Overworld):
        chunk = world.get_chunk(DimensionID.Overworld, cx, cz)
        if chunk is None:
            continue
        print(cx, cz, chunk.Version, list(chunk.SubChunks.keys()), len(chunk.Entities))
        # 每个子区块的调色板和 4096 个下标
        for layer, sub in chunk.SubChunks.items():
            print(layer, len(sub.BlockPalette), len(sub.BlockIndex))
finally:
    world.close()                  # 写回 level.dat 并关闭 LevelDB
```

`World(path)` 若目录不存在会自动建档；若原世界是网易版，构造时会先解密 `db/` 下的文件（会修改磁盘），不要在未备份的真实存档上直接试跑。

### 4.3 区块的修改与写回

```python
from package.MCBEWorld import World, BaseType

world = World(path)
try:
    chunk = world.get_chunk(0, 0, 0)       # 区块 (0,0) 必须已存在
    if chunk is None:
        raise SystemExit("区块不存在")

    sub = chunk.SubChunks[-4]              # y = -64..-49 的子区块
    perm = BaseType.BlockPermutationType("stone", {})
    try:
        slot = sub.BlockPalette.index(perm)
    except ValueError:
        slot = len(sub.BlockPalette)
        sub.BlockPalette.append(perm)

    # 子区块内 (local_x=0, local_z=0, local_y=0) 即世界 (0, -64, 0)
    sub.BlockIndex[0] = slot

    chunk.to_leveldb(world.world_db, 0, 0, 0)   # 默认不写实体
    # 若要同时保存 chunk.Entities，需 IncludeEntity=True
finally:
    world.close()
```

- `to_leveldb` 参数是 **LevelDB 对象**（`world.world_db`），不是 `World` 本身。
- 只改 `BlockPalette` 而不同步 `BlockIndex`、或只改 `BlockIndex` 而调色板越界，都会写出无效区块；`to_bytes` 的位宽按调色板长度计算。
- 删除子区块后旧键不会自动删除；实体默认不写（`IncludeEntity=False`）。

### 4.4 物品与实体 NBT

```python
from package.MCBEWorld.BaseType import ItemType, NBTtoEntity
from package import python_nbt as nbt

item = ItemType("diamond_sword", 1)
item.Name = "Excalibur"
item.Lore.extend(["第一行", "第二行"])
item.Enchantment["sharpness"] = 5
item.ExtraNBT["custom_data"] = nbt.TAG_String("keep-me")
item_nbt = item.to_nbt()                  # TAG_Compound，可直接写入物品栏列表
again = ItemType.from_nbt(item_nbt)       # 还原对象

# 从实体 NBT 字节识别具体类型
entity = NBTtoEntity(entity_nbt_bytes)    # bytes 或 TAG_Compound
if entity is not None:
    entity.Pos[0] += 1.0                  # array("f") 只能原地元素赋值
    entity.CustomName = "改名"
    raw = entity.to_nbt()
```

不要依赖 `EntityType.Identifier = "..."` 与 `EntityType.copy()`：前者命名空间判断有误，后者会因属性赋值校验失败（见 §5）。实体字段尽量用构造/`from_nbt` 生成，坐标和标签等可变容器用原地修改。

### 4.5 `CommonStructure` 导入/导出（范围语义）

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCBEWorld import World

world = World(path)
try:
    # 导入：startPos 是结构最小角，放置范围 = [start, start + size)
    struct = CommonStructure.from_buffer("demo.mcstructure")
    def progress(now, total):
        print(now, "/", total)
    world.import_CommonStructure(struct, 0, (0, -64, 0), progress)

    # 导出：startPos/endPos 为闭区间，顺序可颠倒（内部按轴交换）
    out = CommonStructure()               # 会被重新初始化
    world.export_CommonStructure(out, 0, (0, -64, 0), (15, 63, 15), progress)
    out.save_as("out.mcstructure", Codecs.MCSTRUCTURE)
finally:
    world.close()
```

范围与语义（`world.py:218-366`）：

- **导入**：`startPos` 是结构放置的最小角，覆盖 `[x, x+SizeX) × [y, y+SizeY) × [z, z+SizeZ)`；`SizeX/Y/Z = CommonStructure.size`。结构自身没有旋转/镜像参数。
- **导出**：`startPos`、`endPos` 均包含在结果内；每轴若 `startPos > endPos` 会交换；尺寸为 `abs(end-start)+1`。传入的对象会被 `CommonStructure.__init__(size)` 重新初始化，旧内容（含 `entity_nbt`）被丢弃；`origin` 重置为 `(0,0,0)`。
- **高度校验**：
  - 导入主世界：`-64 <= startY < 320` 且 `-64 <= startY+SizeY < 320`；下界/末地：`0 <= startY < 256` 且 `0 <= startY+SizeY < 256`。越界抛内建 `ValueError`。注意判断用的是 `startY+SizeY`，因此顶部方块恰好到 319/255 的结构会被拒绝（见 §5）。
  - 导出：仅校验 `startY`、`endY`（交换前）在对应维度范围内；x/z 不做边界检查。
- **写入内容**：导入按区块遍历 `C_API.StructureOperatePosRange(startX, startZ, startX+SizeX, startZ+SizeZ)`，为每个区块加载/创建所需子区块，调 C 函数写方块；随后处理 `CommonStructure.contain_index`（第二层/含水层）写 `ContainBlockIndex`；再处理 `block_nbt`，把每个 NBT 的 `x/y/z` 改为世界坐标并追加到区块 `K+"1"` 的 NBT 流。每个区块写 `K+","`=41 和 `K+"6"` 标记。
- **导出内容**：遍历相交区块，读 `ChunkObj.SubChunks` 的 `BlockIndex`、`ContainBlockIndex` 与调色板，填充结构的 `block_index`、`contain_index`；仅收集结构范围内、且 `BlockEntities` 坐标在范围内的方块实体到 `block_nbt`。最终把内部 `BlockPermutationType` 调色板转换为 `CommonStructure.BLOCKTYPE`（`Block`）对象。
- **实体**：**不导入也不导出** `CommonStructure.entity_nbt`；两个方法都只处理方块、含水层（第二层）和方块实体。导出结果 `entity_nbt` 为空。
- **含水层**：导入时构造 `BlockPermutationType` 只传 `j.name`、`j.states`（`world.py:224`），不读取调色板元素的 `Waterlogged`；含水层完全依赖 `CommonStructure.contain_index`。若只给 `block_palette` 元素设 `Waterlogged=True` 而没有对应的 `contain_index`，导入后不会生成第二层。
- **回调**：`CallbackFunc(processID, IterLen)`，`processID` 从 1 递增，`IterLen` 是区块矩形数量。导出的 `get_chunk` 为空时 `continue`，该块不触发回调。
- **运行时记录**：导入后会在 `runtime.cache` 的 `common_structure_range[本地时间字符串]` 记录 `[startX, startY, startZ, startX+SizeX, startY+SizeY, startZ+SizeZ]`（最大端为开区间）；导出不更新该字段。导入同时会立即重写 `runtime.cache`。

### 4.6 其他对象用法

```python
from package.MCBEWorld import World
from package.MCBEWorld.BaseType import Map, Structure, TickingArea, Scoreboard
from package.MCBEWorld.BaseType.OtherType import LocalPlayer, OnlinePlayer
from package import python_nbt as nbt

world = World(path)
try:
    db = world.world_db
    lp = LocalPlayer.from_leveldb(db)
    if lp is not None:
        lp.player["PlayerGameMode"] = nbt.TAG_Int(1)   # 示意
        lp.to_leveldb(db)

    boards = Scoreboard.from_leveldb(db)      # 缺失时 None；boards.nbt 为 TAG_Compound
    maps = Map.from_leveldb(db)               # maps.maps["map_0"] = TAG_Compound
    areas = TickingArea.from_leveldb(db)      # areas.tickingareas["名称"] = TAG_Compound
    names = world.StructureManager.getAll()   # 结构模板名列表
    raw = world.StructureManager.get(names[0]) if names else b""
finally:
    world.close()
```

- `StructureManager` 的值是 `structuretemplate_*` 键对应的原始 bytes；`World.get_chunk` / `Structure` 等对象不会自动把模板 NBT 转成 `CommonStructure`，需 `CommonStructure.from_buffer`（见 [MCStructureManage](MCStructureManage.md)）。
- `LocalPlayer`、`OnlinePlayer` 需从 `BaseType.OtherType` 导入；`LocalPlayer.from_leveldb` 的 `player` 字段是完整 TAG_Compound，需要自己用 `python_nbt` 操作。

### 4.7 网易存档检测、密钥与关闭

```python
from package.MCBEWorld import GetWorldEdtion, GetWorldEncryptKey, World

path = r"path/to/world"
edition = GetWorldEdtion(path)              # "Netease" / "Bedrock" / None
key = GetWorldEncryptKey(path) if edition == "Netease" else None

world = World(path)                         # 网易存档在此处解密 db/
try:
    ...
finally:
    world.close(encryption=(edition == "Netease"))
```

- `GetWorldEncryptKey` 返回 8 字节；加密头为 `b"\x80\x1d\x30\x01"`。`World` 构造函数在检测到 `"Netease"` 时会自动解密；未检测到但 `runtime.cache` 有 base64 密钥时，`world.encrypt_key` 仍会被恢复。
- 默认 `close()` 不会重新加密，可能使网易存档留在明文状态（`GetWorldEdtion` 之后返回 `"Bedrock"`）；显式 `close(encryption=True)` 才会加密，但当前实现还会给 `CURRENT` 追加额外的 `\n`（见 §5）。
- 新手建议：在副本上操作。`GetWorldEncryptKey` 是否能取到正确密钥取决于 `db/` 下 `MANIFEST*` 的枚举顺序。

### 4.8 区块键与 C_API 范围迭代示例

```python
from package.MCBEWorld.BaseType import GenerateChunkLevelDBKey
from package.MCBEWorld import C_API

# 主世界区块 (1,2)，操作码 54（ASCII '6'）
key6 = GenerateChunkLevelDBKey(0, 1, 2, 54)
assert key6 == (1).to_bytes(4, "little", signed=True) + (2).to_bytes(4, "little", signed=True) + b"6"

# 子区块 -4：基础键 + b"/" + 有符号 1 字节层号
sub_key = GenerateChunkLevelDBKey(0, 0, 0) + b"/" + (-4).to_bytes(1, "little", signed=True)

# 按区块切片的矩形 -> (x1, z1, x2, z2)，end 为开区间
for rect in C_API.StructureOperatePosRange(1, 1, 17, 17):
    print(rect)
```

- `GenerateChunkLevelDBKey` 的 `operation_id` 是 0..255 的无符号单字节；维度为 0 时省略维度字段，非 0 时以 4 字节有符号数写入。
- `C_API` 函数直接依赖原生扩展；测试环境的空桩无法真正调用这些函数（见 §1.4）。

### 4.9 异常与参数约定速查

- 存档元数据：`GetWorldEdtion` 返回 `None` 表示缺 `level.dat` 或 `db/CURRENT`；`GetWorldEncryptKey` 返回 `None` 表示无加密头、缺 `db/CURRENT` 或没有 `MANIFEST*`。
- `World.import_CommonStructure` / `export_CommonStructure` 的越界检查抛内建 `ValueError`；其余模块大量抛 `BaseType.ValueError` 或 `ModifyError`。
- `ItemType.from_nbt`、`BlockPermutationType.from_nbt`、`BlockNbtType.from_nbt` 在必填字段缺失时返回 `None`（`ItemType`/`BlockPermutationType` 对非 `TAG_Compound` 输入也返回 `None`）；`NBTtoEntity` 在 `identifier` 为空时返回 `None`；`ChunkType.from_leveldb` 解析单项失败通常静默跳过；`SubChunkType.from_bytes` 在多数结构截断时抛 `RuntimeError`，v10 的 varint 读到末尾抛 `EOFError`。
- `World.get_chunk` 缺失返回 `None`；`Scoreboard`/`LocalPlayer` 键缺失返回 `None`；`OnlinePlayer`/`Map`/`TickingArea` 无数据时返回空容器。
- `World.close()` 可重复调用；`world_db` 关闭后再操作会依赖底层异常。关闭不会替你保存仍只在内存中的 `ChunkType`，也不负责关闭 GUI 中的其他资源。

