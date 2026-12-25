# MCStructureManage

> 所属：`package/MCStructureManage/`；文档范围：`__init__.py`、`__private.py`、`block.py`、`structure.py`、`codec.py`、`C_API/__init__.py`。
> 格式子包（`StructureBDX` / `StructureMCS` / `StructureSCHEM` / `StructureRUNAWAY`）中的格式对象与操作码 API 见 [MCStructureManage_formats.md](MCStructureManage_formats.md)，本文只说明 `codec.py` 如何连接这些格式层。相关依赖文档：[python_nbt.md](python_nbt.md)、[MCBELab.md](MCBELab.md)、[MCBEWorld.md](MCBEWorld.md)。

## 1. 功能概述

`MCStructureManage` 是项目中的**结构文件中间层**：它把 `.bdx`、`.mcstructure`、`.schematic`、`.schem`、`.litematic`、Java 结构 NBT，以及多种第三方客户端 JSON/加密格式统一转换为同一个 `CommonStructure` 对象，再按需编码输出。上层的存档导入导出、命令模拟器内的 `structure` 命令、调试工具测试区域和界面中的结构查看器都通过这一层读写结构。

- 对外暴露的入口（`package/MCStructureManage/__init__.py:21-32`）：`CommonStructure`、`Block`、`Codecs`、`registerCodecs`、`getStructureType`、`getStructureDataAndType`，以及四个格式子包 `StructureBDX`、`StructureMCS`、`StructureSCHEM`、`StructureRUNAWAY`。
- `CommonStructure` 负责“与格式无关”的方块/方块实体/实体/含水信息存储；`Block` 是方块 ID + 方块状态 + 含水标志的不可变值对象。
- `codec.py` 中的 `Codecs.*` 负责在 `CommonStructure` 与各具体格式之间双向转换；`verify()` 让自动探测成为可能。
- `C_API` 是可选原生扩展层：加速 `.schematic` / `.schem` / `.litematic` 解析，提供 `split`、`height_info` 和 FuHong v5 加解密。缺少原生文件时，相关功能才会报错，包本身的导入不强制加载它。

在项目中的典型角色，可直接对照现有代码：

| 使用方 | 用途 | 参考 |
| --- | --- | --- |
| `main_source/bedrock_edition/GameClass/thread.py` | 模拟器 `StructureManager`：懒加载 `.mcstructure` 文件缓存，保存为 `.mcstructure` | `main_source/bedrock_edition/GameClass/thread.py:735-748` |
| `main_source/bedrock_edition/DebugUtility/feedback.py` | 把测试区域编码成 `.mcstructure` 字节放进反馈页 | `main_source/bedrock_edition/DebugUtility/feedback.py:101` |
| `package/MCBEWorld/world.py` | 存档与 `CommonStructure` 互相导入/导出 | `package/MCBEWorld/world.py:218`、`package/MCBEWorld/world.py:322` |
| `main_source/main_window/display_ui.py` | 界面中打开/导出/放置结构文件 | `main_source/main_window/display_ui.py:955`、`:1005` |
| `expand_pack/ExecuteChange/main.py` | 探测第三方结构格式后导入 | `expand_pack/ExecuteChange/main.py:392-393` |

### 1.1 依赖关系

```text
python_nbt ──┐
MCBELab   ───┼──► Block (block.py) ──► CommonStructure (structure.py)
             │        ▲                       ▲
             │        │                       │
             └──► codec.py ──► Codecs.* ──────┘
                    │   ├── StructureBDX（BDX_File / OperationCode / RunTimeID_117）
                    │   ├── StructureMCS（Mcstructure / Mcstructure_V2）
                    │   ├── StructureSCHEM（Schematic / Schem_V1~V3）
                    │   └── StructureRUNAWAY（MianYang / GangBan / FuHong / RunAway / Kbdx 等）
                    ├── Py_module.C_brotli（BDX 压缩/解压）
                    └── C_API（可选原生扩展）
CommonStructure ──► C_API（split_commonstructure / heightmap_commonstructure）
```

- `package/MCStructureManage/__init__.py:21-23`：导入时即加载 `python_nbt`（别名 `nbt`）、`MCBELab`、`Py_module.C_brotli`（别名 `brotli`）。BDX 编解码依赖 brotli；在注入桩模块（`unit_tests/_bootstrap.py`）的环境下仍可导入。
- `codec.py:1-5`：导入 `Block` 与四个格式子包；`StructureSCHEM` 的模块导入不会触发原生扩展，但 SCHEM/SCHEMATIC/LITEMATIC 类在 `decode()`/`verify()` 中按需 `from .C_API import ...`。
- `C_API` 不在包 `__init__` 中主动导入，典型导入方式为 `import package.MCStructureManage.C_API` 或 `from package.MCStructureManage import C_API`（会触发 ABI 复制与原生加载）。
- MCBELab 侧被调用的关键函数：`TransforBlock`、`RunawayTransforBlock`、`TransforDatavalue`、`BlockTransforRunaway`、`GenerateBlockEntityNBT`、`GenerateEntity`、`GetNbtUID`、`GetNbtID`、`JE_Transfor_BE_Block`、`RunawayDataValueTransforBlock`、`AIR_BLOCKS`、`ItemTranslateData`、`EntityTranslateData`。其语义见 [MCBELab.md](MCBELab.md)。

### 1.2 典型调用链

```text
外部调用方
  ├─ getStructureType(path | bytes | stream)
  │      └─ 逐个尝试 SupportCodecs[i].verify(data, type)，返回编解码器类或 None
  ├─ CommonStructure.from_buffer(Reader, Decoder?)
  │      ├─ 未指定 Decoder：getStructureDataAndType 探测，再交给匹配的 Codecs.*().decode(data)
  │      └─ 指定 Decoder：直接 Codecs.*(Common).decode(Reader)
  ├─ 读取/修改 CommonStructure（get/set_block、get/set_blockNBT、contain、entity_nbt…）
  └─ CommonStructure.save_as(Writer, Encoder, IgnoreAir=True)
         └─ Encoder(self, IgnoreAir).encode(Writer)
```

## 2. 代码结构

### 2.1 文件与职责

```text
package/MCStructureManage/
├── __init__.py          包的公开导出：Block、CommonStructure、Codecs、探测/注册函数、格式子包
├── __private.py         内部辅助容器 TypeCheckList、BiList（不在 __init__ 中导出）
├── block.py             Block 与元类 BlockMeta（按参数缓存、不可变、可哈希）
├── structure.py         HeightInfo、CommonStructure、模块级 AirBlock
├── codec.py             Codecs 命名空间、全部编解码器类、SupportCodecs、探测与注册函数
├── C_API/
│   ├── __init__.py      平台探测、ABI 文件复制/编译、原生模块导入与 Python 包装函数
│   └── ABI_File/        预编译扩展：Win_amd64.pyd、Linux_x86_64.pyd、Linux_aarch64.build
├── StructureBDX/        BDX 格式对象、操作码与 1.17 运行时 ID 表（详见格式文档）
├── StructureMCS/        mcstructure v1/v2 格式对象
├── StructureSCHEM/      schematic / schem v1~v3 格式对象与运行时 ID 映射
└── StructureRUNAWAY/    绵阳/钢板/FuHong/跑路/情绪/TimeBuilder 等 JSON 格式对象
```

### 2.2 分层与数据流

1. **格式层**（`Structure*`）：只关心某一种文件的解析/生成，对应格式自身的属性（如 `BDX_File.get_blocks()`、`Mcstructure.block_index`）。其 API 见格式文档。
2. **方块层**（`Block`）：把方块 ID、状态、数据值、含水标志规范化为不可变对象，供所有格式共用。
3. **通用结构层**（`CommonStructure`）：统一使用 `block_index` + `block_palette` + `block_nbt` + `contain_index` + `entity_nbt` 表示体积数据。
4. **编解码层**（`codec.py`）：每个编解码器负责 `CommonStructure` ↔ 某个格式对象/字节流；`verify` 负责识别。
5. **探测与注册层**：`SupportCodecs` 是有序列表（`codec.py:2610-2615`），`getStructureType` / `getStructureDataAndType` 依次验证，`registerCodecs` 追加自定义编解码器。
6. **原生加速层**（`C_API`）：只提供性能敏感或需要加密算法的函数；Python 层通过同名包装函数调用。

关键实现约定：

- 方块存储顺序为 `(x * size[1] + y) * size[2] + z`，即 z 变化最快（`structure.py:31`、`structure.py:107`、`structure.py:114`）。
- 调色板使用 `BiList`：既是列表也是“方块对象 → 索引”的映射；`set_block` 传入新的 `Block` 时调用 `block_palette.append(block)`，重复方块不会追加（`structure.py:119`、`__private.py:127-131`）。
- `block_index` 为 `array("H")`（无符号 16 位），意味着调色板索引不能超过 65535（`structure.py:61`）。
- `CommonStructure` 的 `set_block` 会自动为容器、命令方块、告示牌等方块生成一份默认方块实体 NBT（`structure.py:122-124`，依赖 `MCBELab.GenerateBlockEntityNBT`）；编解码器通常在此之后用 `set_blockNBT` 覆盖为真实数据。
- `from_buffer` 的两种模式：自动探测时解码器收到的是**已解析**的 NBT/JSON 对象（或 bytes 流）；显式指定时解码器收到原始 `Reader`（`structure.py:81-93`）。
- 保存时 `Encoder` 必须是编解码器**类**，而不是实例（`structure.py:95-100`）。

### 2.3 编解码器基类

`Codecs.CodecsBase`（`codec.py:61-79`）是抽象基类：

| 成员 | 签名 | 说明 |
| --- | --- | --- |
| `__init__` | `(self, Common, IgnoreAir: bool = True)` | 保存公共结构与“是否忽略空气”标志；由 `save_as` 调用 |
| `verify` | `(self, Data, DataType: "nbt" \| "json" \| "bytes") -> bool` | 子类实现为 `@classmethod`；自动探测时调用 |
| `decode` | `(self, Reader) -> None` | 把 `Reader` 解码到 `self.Common` |
| `encode` | `(self, Writer) -> None` | 把 `self.Common` 写出到 `Writer` |

- 探测时调用的是类方法：`class_obj.verify(data, data_type)`（`codec.py:2649`、`codec.py:2683`）。
- 解码时构造实例：`CodecsType[1](Common).decode(CodecsType[0])`（`structure.py:92`）。
- 编码时构造实例：`Encoder(self, IgnoreAir).encode(Writer)`（`structure.py:100`）。
- `IgnoreAir` 只在部分编码器中生效：MCSTRUCTURE 的 `__encode__` 不使用该参数（`codec.py:337-353`），因此类注释中“在 mcstructure 和 schematic 中不生效”是准确提示（`structure.py:98`）。

## 3. 核心对象与属性

### 3.1 Block

`Block` 定义在 `block.py:20-90`，元类 `BlockMeta`（`block.py:7-18`）实现按构造参数缓存，包注释称其为单例模式。对外构造方式：

```python
Block(id, states={}, waterlogged=False)
```

- `id`：方块 ID；缺少命名空间时由 `MCBELab.TransforBlock` 补齐 `minecraft:` 前缀，并做旧 ID 映射。
- `states`：可以是整数数据值、方块状态字符串（如 `"[facing_direction=1]"`）或字典；`TransforBlock` 会过滤当前方块不支持的状态，并按 key 排序。
- `waterlogged`：是否含水；与状态分开存储，不参与 `states`。
- 如果 `id` 字符串中含 `.`，走 `MCBELab.RunawayTransforBlock(name)` 分支（例如跑路格式的 `name.state` 写法），此时**传入的 `states` 被忽略**（`block.py:59-60`）。

属性表：

| 属性 | 类型 | 含义 / 可变性 |
| --- | --- | --- |
| `name` | `str` | 规范化后的方块 ID，如 `minecraft:stone`；创建后不可改 |
| `states` | `MappingProxyType` | 过滤并排序后的状态映射；只读视图 |
| `waterlogged` | `bool` | 含水标志 |
| `dataValue` | `tuple[int, int]` | `MCBELab.TransforDatavalue(name, states)` 的返回值：`(运行时数字 ID, 数据值)`；无法互相转换时数据值为 `0` |
| `runawayID` | `str` | `MCBELab.BlockTransforRunaway(name, states)` 生成的跑路格式名称 |
| `blockString` | `str` | `name[state=value,...]` 形式的命令方块参数字符串，例如 `minecraft:stone_button[facing_direction=1]` |

方法表：

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `from_nbt` | `@classmethod from_nbt(cls, nbt_obj: nbt.TAG_Compound)` | `Block` | 读取 `name` 与 `states`；字符串/整数/字节标签分别转成 `str`/`int`/`bool`（`block.py:71-80`） |
| `to_nbt` | `to_nbt(self)` | `nbt.TAG_Compound` | 生成 `{name, states, val, version}`；`version` 固定为 `17959425`，`val` 取 `dataValue[1]`（`block.py:82-90`） |
| `__hash__` | `__hash__(self)` | `int` | 由 `(name, waterlogged, *states.items())` 计算（`block.py:51-52`、`:68`） |
| `__eq__` | `__eq__(self, value)` | `bool` | 仅比较 `value.__hash__()` 与自身哈希（`block.py:54-55`） |
| `__setattr__` | `__setattr__(self, name, value)` | — | 属性已存在时抛出 `Exception("无法修改任何属性")`（`block.py:46-48`） |
| `__delattr__` | `__delattr__(self, name)` | — | 抛出 `Exception("无法删除任何属性")`（`block.py:43-44`） |
| `__str__` / `__repr__` | — | `str` | 调试字符串；`__str__` 额外显示 `waterlogged`（`block.py:37-41`） |

语义与注意点：

- `Block` 是**不可变**的：不能赋值已有属性，也不能删除属性。
- `states` 是 `MappingProxyType`，不能通过 `block.states[...] = ...` 修改。
- 哈希与相等性同时包含 `waterlogged`，所以 `Block("stone")` 与 `Block("stone", waterlogged=True)` 不相等（`block.py:68`、`:54-55`）。
- 缓存不是“全局唯一”而是“参数唯一”：`Block("stone")` 与 `Block("minecraft:stone")` 因原始 `id` 不同而是两个对象，但两者相等（归一化后哈希相同）。
- `from_nbt` 不读取 `val`/`version`，也不恢复 `waterlogged`（`block.py:71-80`）。

### 3.2 CommonStructure

定义在 `structure.py:26-215`。构造：

```python
CommonStructure(size=(0, 0, 0))
```

`size` 为 `(x, y, z)`，体积为三者乘积；初始 `block_index` 全为 0，`block_palette` 为空。

属性表：

| 属性 | 类型 | 默认值 | 含义 / 可变性 |
| --- | --- | --- | --- |
| `size` | `array("i")`，长度 3 | 构造参数 | 结构长宽高 `(x, y, z)`；**不能整体赋值**，但元素可改（`structure.py:59`、`:70-74`） |
| `origin` | `array("i")` | `[0, 0, 0]` | 结构保存时的世界坐标原点；不能整体赋值，元素可改（`structure.py:60`） |
| `block_index` | `array("H")`，长度 = 体积 | 全 0 | 每个位置指向 `block_palette` 的索引；元素可改 |
| `contain_index` | `dict[int, int]` | `{}` | 位置索引 → 被包含方块（通常为水）在调色板中的索引；仅 mcstructure 等支持含水的格式使用（`structure.py:62`） |
| `block_palette` | `BiList` | 空 | 方块对象列表；索引被 `block_index` 引用；重复方块不会追加（`structure.py:63`） |
| `block_nbt` | `dict[int, nbt.TAG_Compound]` | `{}` | 位置索引 → 方块实体 NBT；键是**位置索引**而不是调色板索引（`structure.py:65`） |
| `entity_nbt` | `TypeCheckList`（元素为 `nbt.TAG_Compound`） | 空 | 实体 NBT 列表（`structure.py:64`） |
| `BLOCKTYPE` | 类属性 | `Block` | 结构使用的方块对象类，供子类/外部替换（`structure.py:55`） |

索引布局：`index = (x * size[1] + y) * size[2] + z`（`structure.py:107`、`:114`、`:139` 等），即 x 最慢、z 最快。`get_block` 在任一坐标越界时返回 `None`；`set_block` 越界抛出 `ValueError`（`structure.py:103-113`）。

方法表：

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `from_buffer` | `@classmethod from_buffer(cls, Reader: str \| bytes \| IOBase, Decoder=None)` | `CommonStructure` | 自动或显式编解码器加载；`Decoder` 必须是 `Codecs.CodecsBase` 子类，否则 `TypeError`；自动探测失败抛 `TypeError`（`structure.py:80-93`） |
| `save_as` | `save_as(self, Writer: str \| IOBase, Encoder, IgnoreAir: bool = True)` | `None` | 用指定编码器类写出；`IgnoreAir` 仅对部分编码器有效（`structure.py:95-100`） |
| `get_block` | `get_block(self, pos_x, pos_y, pos_z)` | `Block \| None` | 越界返回 `None`；否则返回调色板对象（`structure.py:103-108`） |
| `set_block` | `set_block(self, pos_x, pos_y, pos_z, block: int \| Block)` | `None` | 越界抛 `ValueError`；`int` 视为调色板索引，`Block` 会自动追加/复用调色板索引；并尝试生成默认方块实体 NBT（`structure.py:110-124`） |
| `get_blockNBT` | `get_blockNBT(self, pos_x, pos_y, pos_z)` | `nbt.TAG_Compound \| None` | 直接按位置返回，不检查坐标范围（`structure.py:138-140`） |
| `set_blockNBT` | `set_blockNBT(self, pos_x, pos_y, pos_z, nbt)` | `None` | 传入真值则写入，传入 `None` 则删除该位置的键（`structure.py:142-145`） |
| `get_contain_block` | `get_contain_block(self, pos_x, pos_y, pos_z)` | `int \| Block` | 越界返回 `None`；存在于 `contain_index` 时返回**调色板索引整数**，否则返回模块级 `AirBlock`（`structure.py:126-131`） |
| `set_contain_block` | `set_contain_block(self, pos_x, pos_y, pos_z, block: int \| Block)` | `None` | 写入 `contain_index`；**不检查坐标范围**，也不校验索引（`structure.py:133-136`） |
| `count` | `count(self, block_obj: Block)` | `int` | 统计结构内与给定方块相等（按哈希/相等语义）的方块数量（`structure.py:148-151`） |
| `split` | `split(self, start_pos, end_pos)` | `CommonStructure` | 按闭区间裁切（坐标含端点）；返回的新结构原点为 0，实体位置会平移；需要 `C_API.split_commonstructure`（`structure.py:153-195`） |
| `height_info` | `height_info(self, max_height: int = 2147483647)` | `HeightInfo` | 计算高度图；需要 `C_API.heightmap_commonstructure`；空气按 `MCBELab.AIR_BLOCKS` 判定（`structure.py:197-215`） |

其他行为说明：

- `from_buffer` 先构造 `cls()`，随后解码器内部通常会再次调用 `CommonStructure.__init__` 以按文件尺寸重置数组（例如 `codec.py:103`、`:310-314`）。因此不要在解码器执行前依赖初始数组内容。
- `save_as` 不做编码器类型检查，传错对象会在调用时抛错。
- `count` 通过 `block_palette` 中的 `Block` 相等性判断；由于 `Block.__eq__` 依赖哈希，哈希冲突理论上会误判，但在正常方块集合下按设计工作。
- 新构造的空结构在 `block_palette` 为空时，`get_block` 对范围内坐标会因取 `block_palette[0]` 抛出 `IndexError`，应先通过 `set_block` 或直接填充调色板/索引后再读取（见第 5 节）。
- `split` 要求至少能导入 `C_API`，否则在 `from . import C_API` 处失败；`height_info` 同理。
- `height_info` 的 `air_data` 固定为 65536 项（`structure.py:203`），而 `block_index` 是 16 位无符号数组，二者容量上限一致。

### 3.3 HeightInfo

定义在 `structure.py:10-24`，由 `CommonStructure.height_info()` 返回。它不是包的顶层导出对象，需要时可 `from package.MCStructureManage.structure import HeightInfo`。

| 属性/方法 | 类型/签名 | 说明 |
| --- | --- | --- |
| `size` | `tuple[int, int]` | 高度图的 `(x, z)` 尺寸；`height_info` 中设为 `(size[0], size[2])` |
| `height_map` | `array("H")` | 每个 `(x, z)` 列的高度值 |
| `index_map` | `array("H")` | 每列高度对应位置的索引 |
| `shadow_map` | `array("H")` | 阴影/遮挡用映射（由原生函数填充） |
| `get_height(x, z)` | 返回 `int` | `index = x * self.size[1] + z`，读取 `height_map[index]` |
| `get_index(x, z)` | 返回 `int` | 同上索引方式读取 `index_map[index]` |

`HeightInfo.get_height/get_index` 不做越界检查；`shadow_map` 目前没有对应的读取方法。

### 3.4 内部辅助类型

这两个类定义在 `package/MCStructureManage/__private.py`，**不在** `MCStructureManage.__init__` 中导出，但可通过 `from package.MCStructureManage.__private import TypeCheckList, BiList` 或 `from package.MCStructureManage import _...` 以外的方式访问（子模块路径）。

#### TypeCheckList

继承自 `list`，为列表元素做类型校验（`__private.py:9-48`）：

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__init__` | `(*args)` | 与 `list` 相同；`Checker` 初始为 `None` |
| `setChecker` | `(types: tuple)` | 设置允许的类型（非 tuple 自动包成单元素 tuple），返回 `self` |
| `append` / `insert` / `extend` / `__setitem__` | 标准列表签名 | 不满足 `Checker` 时抛 `TypeError`；`extend` 在逐个元素校验 |
| `copy` | `()` | 返回同类新对象并保留 `Checker` |

注意：`__init__` 和 `list` 构造路径不会校验初始元素；只有在设置 `Checker` 之后通过 `append`/`insert`/`extend`/赋值修改时才会校验。`Checker` 为 `None` 时任何元素都会触发 `isinstance` 的 `TypeError`，所以使用前必须调用 `setChecker`。

#### BiList

同时支持“按整数索引”和“按值查索引”的列表（`__private.py:50-158`）：

- 内部有正向列表 `__forward` 与“值 → 索引”字典 `__backward`。
- `__getitem__(index)`：若 `index` 的类**恰好**是 `int`，走列表索引；否则按键在 `__backward` 查找，找不到抛 `KeyError`。
- `append(value)`：已存在则直接返回已有索引；否则追加并返回新索引。
- `insert(index, value)`：值已存在则不插入并返回 `None`；否则插入并重建后续索引。
- `__setitem__(key, value)`：`key` 为索引；值已存在则忽略本次赋值；否则替换并更新字典。
- `__delitem__(key)`：`key` 为 int 时按索引删除，否则按值删除；找不到抛 `KeyError`。
- `pop(index)`、`remove(value)`、`index(value, start=0, stop=2**63-1)`、`clear()`、`copy()` 语义类似 `list`。
- 支持 `+`、`+=`、`*`、`==` 之外的比较（`__contains__` 按值字典判断）、`reversed()`、`len()`。
- 用“含重复值的可迭代对象”直接构造时，构造函数不会去重，`__backward` 只保留最后一次出现的索引；后续按值查找会得到最后一个索引。这是内部结构上的注意点。

### 3.5 编解码器清单

所有编解码器都是 `Codecs.CodecsBase` 的嵌套子类，通过 `Codecs.XXX` 访问。`SupportCodecs` 列出用于自动探测的 28 个编解码器（`codec.py:2610-2615`），顺序即探测优先级；`FunctionCommand`、`TextCommand` 是仅编码的工具类，不在 `SupportCodecs` 中。

#### 二进制/NBT 类

| 编解码器 | 格式 / 扩展名 | verify 输入类型 | 解码 | 编码 | 版本/行为要点 |
| --- | --- | --- | --- | --- | --- |
| `BDX` | BDX，`.bdx` | `bytes` | 支持 | 支持 | 要求流开头为 `BD@`，经 brotli 解压后以 `BDX\0` 开头（`codec.py:84-94`）；支持常见放置方块、命令方块、容器、NBT 操作码，未知操作码跳过（`codec.py:252-259`） |
| `MCSTRUCTURE_V1`（别名 `MCSTRUCTURE`） | 基岩版 `.mcstructure` v1（小端 NBT） | `nbt` | 支持 | 支持 | 要求 `format_version == 1`，且含 `size` 与 `structure`（`codec.py:356-363`）；用 `StructureMCS.Mcstructure` |
| `MCSTRUCTURE_V2` | 基岩版 `.mcstructure` v2（压缩） | `nbt` | 支持 | 支持 | 要求 `format_version == 2`（`codec.py:377-384`）；用 `StructureMCS.Mcstructure_V2`；编码体积超过 `2147483647` 抛 `MemoryError`（`codec.py:340`） |
| `SCHEMATIC` | MCEdit `.schematic` | `nbt` | 支持 | **不支持** | 要求 `Width`/`Height`/`Length`/`Blocks`/`Data`（`codec.py:400-407`）；解码走 `StructureSCHEM.Schematic` 与 `C_API.codecs_parser_schematic`；`encode` 抛 `RuntimeError` |
| `SCHEM_V1` | Sponge `.schem` v1 | `nbt` | 支持 | **不支持** | 要求 `Version`/`Width`/`Height`/`Length`/`BlockData`/`Palette`（`codec.py:463-470`）；解码依赖 `C_API.codecs_parser_schem` |
| `SCHEM_V2` | Sponge `.schem` v2 | `nbt` | 支持 | **不支持** | 要求 `Version`/`Width`/`Height`/`Length`/`Blocks`（`codec.py:521-528`）；继承 `SCHEM_V1` 的编码实现 |
| `SCHEM_V3` | Sponge `.schem` v3 | `nbt` | 支持 | **不支持** | 要求顶层含 `Schematic` 复合标签，且其内含上述 v2 字段（`codec.py:537-545`） |
| `LITEMATIC_V1` | Litematic `.litematic` | `nbt` | 支持 | **不支持** | 要求 `Version` 与 `Regions`（`codec.py:554-560`）；解码时用大端 gzip 读取（`codec.py:565`），走 `C_API.codecs_parser_litematic` |
| `JAVASTRUCTURE` | Java 结构 NBT | `nbt` | 支持 | **不支持** | 要求 `blocks`/`palette`/`size`（`codec.py:637-643`）；解码用大端 gzip，`JE_Transfor_BE_Block` 转换，并设置含水（`codec.py:645-675`） |
| `KBDX` | KBDX（跑路官方二进制） | `bytes` | 支持 | 支持 | `verify` 读取前 4 字节计数、跳过 20×count 字节后解析 JSON（`codec.py:1853-1862`）；编码只写方块与命令方块 NBT |

#### JSON / 自定义格式类

| 编解码器 | 格式 / 识别要点 | verify 输入类型 | 解码 | 编码 | 备注 |
| --- | --- | --- | --- | --- | --- |
| `RUNAWAY` | 跑路官方 JSON；list 且首项含 `name`、`x` 为 int | `json` | 支持 | 支持 | 方块与 `aux` 转换；不处理 NBT/实体（`codec.py:1800-1848`） |
| `MIANYANG_V1` | 绵阳 v1 JSON；`chunkedBlocks` + `namespaces` + `totalBlocks` | `json` | 支持 | 支持 | 解析命令方块 SNBT；不处理实体（`codec.py:680-797`） |
| `MIANYANG_V2` | 绵阳 v2 JSON；`chunkedBlocks` + `namespaces` + `totB` | `json` | 支持 | 支持 | 支持命令方块/容器 NBT 与实体（`codec.py:799-935`） |
| `MIANYANG_V3` | 绵阳 v3（zlib 压缩 JSON） | `bytes` | 支持 | 支持 | `verify` 要求 `bytes` 并自行 `zlib.decompress`（`codec.py:939-948`）；支持实体 |
| `GANGBAN_V1` | 钢板 JSON v1；list 末两项分别为含 `start`/`end` 的 dict 与含 `list` 的 dict | `json` | 支持 | 支持 | 方块 + 命令方块 `cmds`（`codec.py:1074-1154`） |
| `GANGBAN_V2` | 钢板 JSON v2；首项含 `p`/`id`、末项含 `list` | `json` | 支持 | 支持 | 与 V1 类似，体积由 `get_volume()` 得出（`codec.py:1156-1235`） |
| `GANGBAN_V3` | 钢板 JSON v3；首项含 `name`、第二项为 str | `json` | 支持 | 支持 | 分块结构，支持方块 NBT（`codec.py:1237-1331`） |
| `GANGBAN_V4` | 钢板 JSON v4；首项含 `name`、第二项为非空 str 列表 | `json` | 支持 | 支持 | 与 V3 类似（`codec.py:1333-1427`） |
| `GANGBAN_V5` | 钢板 JSON v5；list，首项为 int、末项为 list、倒数第二项含 `ep` | `json` | 支持 | 支持 | 定长 6 字段记录；支持命令方块与容器（`codec.py:1429-1546`） |
| `GANGBAN_V6` | 钢板 JSON v6；list，首项为 list、末项为 list | `json` | 支持 | 支持 | 支持命令方块、容器；支持实体（`codec.py:1548-1675`） |
| `GANGBAN_V7` | 钢板 JSON v7（zlib 压缩） | `bytes` | 支持 | 支持 | `verify` 要求 `bytes`；支持容器与实体（`codec.py:1677-1798`） |
| `FUHONG_V1` | FuHong JSON v1；首项含 `name` 且 `x` 为 list | `json` | 支持 | **不支持** | `encode` 抛 `RuntimeError`（`codec.py:1964-1965`） |
| `FUHONG_V2` | FuHong JSON v2；含 `Build_Info` 与 `FuHongBuild_FinalFormat` list | `json` | 支持 | **不支持** | `encode` 抛 `RuntimeError`（`codec.py:2067-2068`） |
| `FUHONG_V3` | FuHong JSON v3；`BlocksList` + `FuHongBuild` + `Build_Info`（`ConvertVersion != 6`） | `json` | 支持 | 支持 | 支持命令方块、告示牌、容器、实体（`codec.py:2131-2290`） |
| `FUHONG_V4` | FuHong v4（zlib + C_API 解密后为 v3 结构） | `bytes` | 支持 | 支持 | `verify` 中 `C_API.fuhong_v5_decrypt`，需要原生扩展（`codec.py:2294-2314`） |
| `FUHONG_V6` | FuHong JSON v6；与 V3 相同但 `ConvertVersion == 6` | `json` | 支持 | 支持 | 继承 V3 的编解码流程（`codec.py:2316-2339`） |
| `QINGXU_V1` | 情绪 JSON；含 `totalBlocks` 且 `"0"` 为 str | `json` | 支持 | 支持 | 仅方块，坐标取顶层 `X/Y/Z`（`codec.py:2341-2391`） |
| `TIMEBUILDER_V1` | TimeBuilder JSON；`version == "TimeBuilder"` 且 `block` 为 list | `json` | 支持 | 支持 | 按方块对象聚合坐标（`codec.py:2393-2449`） |

#### 仅编码工具

| 编解码器 | 输出 | 说明 |
| --- | --- | --- |
| `FunctionCommand` | `.zip`（`.mcfunction` 包） | 把结构切分成不超过 80×80 的区块（`codec.py:2541-2572`），贪心合并为 `setblock`/`fill` 命令并生成 `Loader/__loop__`、`__init__`、`__wait__` 等函数；`verify` 恒为 `False`，`decode` 抛 `RuntimeError` |
| `TextCommand` | 纯文本命令文件 | 同样是 80×80 切分，向文本流写入 `/tickingarea` 与 `/setblock`/`/fill` 命令；仅接受文本流或路径（`codec.py:2580-2607`） |

调用约束：

- `FunctionCommand`/`TextCommand` 不在 `SupportCodecs` 中，只能通过 `save_as(Writer, Codecs.FunctionCommand)` 等显式方式使用。
- 它们输出的是命令序列，不能作为结构文件再次 `from_buffer`。

### 3.6 编解码器与格式子包的连接方式

`codec.py` 不重新实现格式解析，而是把 `CommonStructure` 的字段翻译到格式对象：

| 编解码器 | 使用的格式对象/接口 | 关键地址 |
| --- | --- | --- |
| `BDX` | `StructureBDX.BDX_File.from_buffer`、`get_volume()`、`get_blocks()`、`OperationCode.*`、`RunTimeID_117`、`BDX_File.save_as` | `codec.py:96-304` |
| `MCSTRUCTURE_V1/V2` | `StructureMCS.Mcstructure` / `Mcstructure_V2` 的 `from_buffer`、`save_as`；字段 `size`、`origin`、`block_index`、`contain_index`、`block_palette`、`entity_nbt`、`block_nbt` | `codec.py:306-393` |
| `SCHEMATIC` | `StructureSCHEM.Schematic`、`RuntimeID_to_Block`、`Block_to_RuntimeID` | `codec.py:409-458` |
| `SCHEM_V1/V2/V3` | `StructureSCHEM.Schem_V1/V2/V3` 的 `block_index`、`block_palette`、`size` | `codec.py:472-549` |
| `MIANYANG_V1/V2/V3` | `StructureRUNAWAY.MianYang_V1/V2/V3` 的 `chunks`、`block_palette`、`entities`、`get_volume()` | `codec.py:680-1072` |
| `GANGBAN_V1~V7` | `StructureRUNAWAY.GangBan_V1~V7` | `codec.py:1074-1798` |
| `RUNAWAY` / `KBDX` | `StructureRUNAWAY.RunAway` / `Kbdx` | `codec.py:1800-1931` |
| `FUHONG_V1~V4/V6` | `StructureRUNAWAY.FuHong_V1/V2/V3/V4/V6` | `codec.py:1933-2339` |
| `QINGXU_V1` / `TIMEBUILDER_V1` | `StructureRUNAWAY.QingXu_V1` / `TimeBuilder_V1` | `codec.py:2341-2449` |
| `SCHEMATIC`/`SCHEM`/`LITEMATIC` 解码 | `C_API.codecs_parser_schematic` / `codecs_parser_schem` / `codecs_parser_litematic` | `codec.py:410`、`:473`、`:563` |
| `LITEMATIC_V1`/`JAVASTRUCTURE` | 直接使用 `python_nbt.read_from_nbt_file(..., byteorder="big", zip_mode="gzip")` 解析各自的 NBT 结构 | `codec.py:565`、`:647` |

格式对象自身的构造、属性、操作码细节见 [MCStructureManage_formats.md](MCStructureManage_formats.md)。

### 3.7 含水、容器与实体信息

- **含水方块**：`Block.waterlogged` 在 `GetWaterTag(palette)` 中转化为 `array("H")` 标记（`codec.py:11-17`），`minecraft:seagrass`、`minecraft:kelp` 也会被标记为含水。`InsertWater(palette)` 负责查找或追加 `minecraft:water`，其返回值被当作 `contain_index` 中水的调色板索引（`codec.py:19-26`）。`CommonStructure.contain_index` 只有支持含水的格式才读写（目前 mcstructure 编解码器、schem/litematic/javastructure 解码路径会使用）。
- **方块实体**：`MCBELab.GenerateBlockEntityNBT(id)` 为容器/命令方块/告示牌/床/旗帜/头颅等生成默认 NBT（`block_entity.py:117-127`）。`CommonStructure.set_block` 会调用它；各编解码器随后通过 `set_blockNBT` 填入文件中的真实数据。BDX 的命令方块、容器操作码也直接构造对应的 NBT 结构。
- **容器物品**：BDX 的 `PlaceBlockWithChestData`/`PlaceRuntimeBlockWithChestData` 操作码会生成 `Items` 列表，每项包含 `Count`（Byte）、`Damage`（Short）、`Name`（String）、`Slot`（Byte）、`tag`（空 Compound）（`codec.py:218-245`）；各 JSON 编解码器在解码/编码时按各自结构转换 `Items`。
- **实体**：存放在 `CommonStructure.entity_nbt` 的 `TAG_Compound` 列表中。MCSTRUCTURE 直接透传该列表（`codec.py:313`、`:347`）；MIANYANG_V2/V3、GANGBAN_V6/V7、FUHONG_V2/V3/V4/V6 有实体读写；BDX、SCHEM 系列、KBDX、RUNAWAY、QINGXU、TIMEBUILDER 不处理实体。不同编解码器对实体 `Pos` 的坐标原点约定并不一致（见第 5 节）。
- **`IgnoreAir`**：多数编码器在遍历方块时检查 `block.name == "minecraft:air"` 并跳过（如 `codec.py:285`、`:759`、`:1136`）；MCSTRUCTURE 编码不使用该参数。

### 3.8 模块级辅助函数与注册表

`codec.py` 还导出以下模块级对象（不在包的 `__init__` 顶层导出，需从 `package.MCStructureManage.codec` 导入；注册与探测函数已由包顶层重新导出）：

| 名称 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `GetWaterTag` | `GetWaterTag(palette: List[Block])` | `array.array("H")` | 逐项判断 `block.waterlogged`、`minecraft:seagrass`、`minecraft:kelp`，生成与调色板等长的 0/1 含水标记（`codec.py:11-17`） |
| `InsertWater` | `InsertWater(palette: List[Block])` | `int` | 查找调色板中的 `minecraft:water`，不存在则在末尾追加；返回水方块的调色板索引。**当前实现返回循环变量 `index`，返回值不可靠**（见第 5 节） |
| `SupportCodecs` | 模块级 `list[type]` | — | 自动探测使用的编解码器有序列表，共 28 项（`codec.py:2610-2615`）；可读但建议通过 `registerCodecs` 修改 |
| `registerCodecs` | `registerCodecs(CodecsType: type)` | `None` | 校验并追加自定义编解码器到 `SupportCodecs`；不返回原列表 |
| `getStructureType` | `getStructureType(IO_Byte_Path: str \| bytes \| IOBase)` | `type \| None` | 返回匹配的编解码器类；无匹配、无编解码器通过 `verify` 时返回 `None` |
| `getStructureDataAndType` | `getStructureDataAndType(IO_Byte_Path: str \| bytes \| IOBase)` | `tuple \| None` | 返回 `(解析后的数据/流, 编解码器类)`；无匹配时返回 `None` |

两个探测函数的流程（`codec.py:2623-2692`）：

1. 按输入类型准备数据源：`str` 作为文件路径以 `"rb"` 打开；`bytes` 包装成 `io.BytesIO`；`io.IOBase` 直接使用；其他类型抛 `ValueError`。
2. 依次尝试按 NBT 读取：`getStructureType` 的顺序为 `("gzip", "big")`、`("none", "big")`、`("none", "little")`；`getStructureDataAndType` 的顺序为 `("gzip", "big")`、`("none", "little")`、`("none", "big")`（`codec.py:2631`、`:2665`）。每次尝试前 `_file.seek(0)`。
3. 若 NBT 读取都失败，再尝试普通 JSON（`json.load(fp=_file)`）。其后的 zlib 分支写成 `json.load(fp=zlib.decompress(_file.read()))`，给 `fp` 传入的是 `bytes` 而非文件对象，调用必然抛 `AttributeError` 并被吞掉，因此该分支实际是死代码；此时 `data_type` 保持 `"bytes"`，原始流交给后续自行解压/解密的 `verify`（如 `MIANYANG_V3`、`GANGBAN_V7`、`FUHONG_V4`）。详见第 5 节第 2 条与 [MCStructureManage_formats.md](MCStructureManage_formats.md) §9.1。
4. 遍历 `SupportCodecs`：若 `data_type == "bytes"`，先把数据流 `seek(0)`；调用 `class_obj.verify(data, data_type)`。`verify` 抛异常时打印 traceback 并继续下一个（`codec.py:2650`、`:2684`）。
5. 命中时：对用户传入的 `IOBase` 流复位到 0；`getStructureType` 返回类本身；`getStructureDataAndType` 再执行 `_file.seek(0)` 并返回 `(data, 类)`。若输入是路径字符串，`getStructureType` 不会关闭其内部打开的文件；`getStructureDataAndType` 会返回 `_file`（bytes 分支）或已解析数据（nbt/json 分支）。

`getStructureType` 的 `data_type == "bytes"` 分支返回的是原始字节流；`verify` 对 `bytes` 的约定是“可读取的流”（例如 BDX 读取 `Data.read(3)`、KBDX 读取计数）。压缩 JSON 类的 `verify` 只接受 `bytes`，且探测中的 zlib-JSON 分支因传入 `bytes` 给 `json.load(fp=...)` 而失效，所以这些类目前正是通过 `bytes` 分支被识别（详见第 5 节第 2 条）；不要把该分支“修正”为 `json.loads` 而不调整 `verify`。

### 3.9 C_API 原生层

`C_API/__init__.py` 既是原生扩展加载器，也是 Python 包装层。

加载流程（`C_API/__init__.py:19-66`）：

1. `init()` 先要求 `struct.calcsize("P") == 8`，否则抛 `EnvironmentError`。
2. `GetPlatform()` 在 Windows amd64 返回 `"windows_amd64"`，Android 返回 `"android"`，Linux x86_64 返回 `"linux_amd64"`，Linux aarch64 返回 `"linux_arm64"`（`C_API/__init__.py:4-17`）。
3. 根据平台确定目标路径与 ABI 源文件：
   - Windows：目标 `C_API/MCBEStructure_C_API.pyd`，源 `ABI_File/Win_amd64.pyd`。
   - Linux amd64：目标 `C_API/MCBEStructure_C_API.so`，源 `ABI_File/Linux_x86_64.pyd`。
   - Android：解压 `ABI_File/Linux_aarch64.build`，在 `ABI_File` 目录用 `aarch64-linux-android-gcc` 链接出 `Linux_aarch64.pyd`，再放到 `site-packages/Command_Simulator_C_API/MCBEStructure_C_API.so`。
4. 目标文件已存在时比较源与目标的 MD5，相同则直接返回；否则把 ABI 源文件复制到目标路径（Android 为编译后复制）。
5. 模块导入：先尝试 `from . import MCBEStructure_C_API`，失败则退回 `import Command_Simulator_C_API.MCBEStructure_C_API as MCBEStructure_C_API`（`C_API/__init__.py:65-66`）。
6. `init()` 及平台探测的异常在模块导入时被 `try/except: traceback.print_exc()` 打印后吞掉（`C_API/__init__.py:62-63`）；随后的原生模块导入若仍失败，则抛出 `ImportError`。

包装函数：

| 函数 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `GetPlatform` | `GetPlatform()` | `str \| None` | 平台字符串或 `None` |
| `init` | `init()` | `None` | 幂等复制/编译 ABI 文件；已同步时提前返回 |
| `fuhong_v5_decrypt` | `(bytes1: bytes)` | `str` | 调用原生 FuHong v5 解密 |
| `fuhong_v5_encrypt` | `(str1: str)` | `bytes` | 调用原生 FuHong v5 加密 |
| `codecs_parser_schematic` | `(block_array, blockData_array, blockIndex_array, blockPalette_array, blockType_array, Volume: Tuple[int,int,int])` | `Dict[int, int]` | 加速 schematic 解析；返回“位置索引 → 方块实体类型标记”字典 |
| `codecs_parser_schem` | `(block_array, blockIndex_array, blockNBT_array, contain_dict, water_tag_array, water_index: int, Volume)` | `Dict[int, int]` | 加速 schem 解析，并回填 `contain_dict` 等输出数组 |
| `codecs_parser_litematic` | `(block_array, blockIndex_array, commonIndex_array, blockNBT_array, contain_dict, water_tag_array, water_index, OriginX, OriginY, OriginZ, SizeX, SizeY, SizeZ, RegionOriginX, RegionOriginY, RegionOriginZ, RegionSizeX, RegionSizeY, RegionSizeZ, bits_per_block)` | `Dict[int, int]` | 加速 litematic 解析 |
| `heightmap_commonstructure` | `(input_index, output_height, output_index, shadow_index, Size, AirData, MaxHeight)` | `None` | 计算 `HeightInfo` 三张映射；`Size` 为结构 `(x, y, z)`，`AirData` 为调色板空气标记 |
| `split_commonstructure` | `(input_index, output_index, Size, StartPos, EndPos)` | `None` | 用原生代码裁切 `block_index`；输出数组需由调用方预先分配 |

除 `GetPlatform`/`init`/加解密外，这些包装函数只是把参数原样转交给 `MCBEStructure_C_API` 的同名函数。原生层缺失时，导入 `C_API` 或以下路径会在导入阶段失败；`MCStructureManage` 包本身的导入不依赖它（`codec.py` 与 `structure.py` 都在函数内部延迟导入）。

### 3.10 各编解码器行为细节

**BDX**（`codec.py:81-304`）

- 解码：`BDX_File.from_buffer` 得到体积与操作码序列；先把 `minecraft:air` 追加到调色板，再按操作码回放。支持 0x05/0x07/0x0d（不同状态写法的放置方块）、0x1a（修改命令方块数据）、0x1b、0x20/0x21（运行时 ID）、0x22/0x23、0x24、0x25/0x26（容器数据）、0x28、0x29（带 NBT）；其余操作码跳过（`codec.py:252-259`）。
- 命令方块：根据操作码构造 `CommandBlock` 标签，字段包括 `Command`、`CustomName`、`ExecuteOnFirstTick`、`auto`、`TickDelay`、`conditionalMode`、`TrackOutput`、`Version`；当命令匹配 `ExecuteTest` 正则时 `Version` 为 38，否则为 19（`codec.py:134`）；部分操作码固定为 19（`:206`）。
- 容器：`Items` 列表的元素字段为 `Count`(Byte)、`Damage`(Short)、`Name`(String)、`Slot`(Byte)、`tag`(Compound)（`:220-226`）。
- 编码：先按调色板顺序写入 `const_str` 的“方块 ID + 状态字符串”对（`:276-280`）；遍历 `block_index` 与坐标乘积，跳过 `block_index < 0` 或（`IgnoreAir` 时）空气；按坐标差值选择 `AddXValue`/`AddInt32XValue` 等操作码；有 `block_nbt` 的位置写 `PlaceBlockWithNBTData`，否则写 `PlaceBlockWithBlockStates1`（`:283-304`）。BDX 不处理实体和 `contain_index`。

**MCSTRUCTURE**（`codec.py:306-393`）

- 解码：`Mcstructure.from_buffer`（或 `Mcstructure_V2`）得到 `Mcstructure` 对象后，直接拷贝 `size`、`origin`、`block_index`、`block_palette`、`entity_nbt`、`block_nbt`；`contain_index` 由数组转成“位置 → 索引”的字典并丢弃负值（`:310-312`）。
- `block_nbt` 中的每个值若含 `block_entity_data`，会被解包成其内部标签（`:316-318`）。
- 调色板转换：缺失 `name` 时用 `minecraft:info_update2`；`states` 中的 `TAG_Byte` 转 `bool`；若调色板中没有空气则追加一个（`:320-328`）。负的 `block_index` 会被替换为空气索引，然后转为 `array("H")`（`:330-334`）。
- 编码：`size`、`origin` 传回格式对象；`contain_index` 初始化为 -1 数组后按字典回填；调色板使用 `Block.to_nbt`；`block_nbt` 的每个值重新包一层 `{"block_entity_data": value}`（`:337-353`）。
- 这是少数能完整保留方块、含水、方块实体与实体的编解码器；`MCSTRUCTURE_V2` 只改变容器格式（`format_version=2`、压缩存储），复用同一套转换方法。

**SCHEMATIC / SCHEM / LITEMATIC / JAVASTRUCTURE**（`codec.py:397-679`）

- 这四个解码器都以 `StructureObject.__init__(size)` 开始，`origin` 保持默认 `[0,0,0]`。
- `SCHEMATIC` 用 `StructureSCHEM.RuntimeID_to_Block` 与 `NBTBlockBit` 数组交给原生解析器，随后按返回的 NBT 位置调用 `GenerateBlockEntityNBT` 生成**默认**方块实体（不是文件中的真实内容）（`:409-434`）。
- `SCHEM_V1/V2/V3` 共用 `operation_structure`：`JE_Transfor_BE_Block` 把 Java 方块转换为基岩方块，`GetNbtUID` 标记方块实体，`InsertWater`/`GetWaterTag` 处理水，再由原生解析器填充索引、含水和 NBT（`:472-494`）。V1/V2/V3 的差异只在文件包装方式和 `verify` 条件。
- `LITEMATIC_V1` 先由各 region 的 `Position`/`Size` 求并集体积，再逐 region 建调色板并调用原生解析器；支持负 size 的 region（`:562-630`）。
- `JAVASTRUCTURE` 用纯 Python 解析：按 `palette` 建立基岩方块表，若 Java 调色板中没有空气则前置一个空气，遍历 `blocks` 用 `set_block` 放置，含水的方块再写 `contain_index`（`:645-675`）。
- 这四个编解码器都不支持编码；`SCHEM_V1`（及其子类 V2/V3）与 `LITEMATIC_V1` 各自的 `encode` 都直接抛 `RuntimeError`。它们的 Python 侧只保留方块与（默认生成的）方块实体占位，不保留实体列表。

**MIANYANG**（`codec.py:680-1072`）

- 解码：由 `MianYang_V1/V2/V3.get_volume()` 求体积，先追加空气，再按 chunk 内的 `blocks` 放置方块；方块状态通过 `RunawayDataValueTransforBlock` 从 `aux` 转换。
- 方块实体的原始数据编码在 `blockCompleteNBT`（URI 编码的 SNBT）中；V1 用正则从字符串中提取命令方块的 `Command`/`CustomName`/`auto`/`TickDelay`/`Version`；V2/V3 对命令方块构造 `CommandBlock` 标签，对非命令方块则解析 SNBT，仅在含 `Items` 时写入 `block_nbt`（`:715-764`、`:835-864`）。
- V2/V3 额外把 `entities` 通过 `GenerateEntity` 转成 `entity_nbt`；V1 不处理实体。
- 编码：按 16×16 分块，位置为 `origin + 本地坐标`；有命令方块 NBT 时写入 `blockCompleteNBT`，V2/V3 对容器也写入 SNBT；V2/V3 会把实体写回 `entities`（`:740-797`、`:872-935`、`:1009-1072`）。V3 的压缩由格式对象负责。

**GANGBAN**（`codec.py:1074-1798`）

- V1/V2：以列表/字典形式保存 `{id, aux, p, cmds}`，`cmds` 包含 `mode`、`condition`、`cmd`、`name`、`tick`、`should`、`on`；V2 体积由 `get_volume()` 计算，V1 使用结构对象的 `size`/`origin`。
- V3/V4：按 chunk 分块，方块记录为 `[id, dataValue, x, y, z]`，NBT 以额外字符串记录；方块实体通过 `GetNbtID` 补充 `id` 后写入（`:1252-1277`、`:1348-1373`）。
- V5：扁平列表，每条记录 6 个基础字段；`datatype == 1` 为命令方块，`== 4` 为容器（后面跟 NBT/物品列表）；编码时根据 `block_nbt` 是否含 `Items` 或方块是否为命令方块决定类型（`:1444-1546`）。
- V6/V7：增量坐标（相对上一方块）排列；支持方块实体中的命令/容器信息，以及实体列表。V7 用 zlib 压缩，`verify` 只接受 `bytes`（`:1548-1798`）。
- 这些版本的编码都会跳过 `block_index < 0` 和（`IgnoreAir` 时）空气；大多数路径不保留 `contain_index`。

**FUHONG**（`codec.py:1933-2339`）

- V1：列表项以 `x`/`y`/`z` 列表（而非标量）保存坐标；仅解码。
- V2：`chunks` 中按方块 `name` 聚合坐标，使用 `d`（状态列表）与 `c`（命令列表）等字段；解码支持命令方块与容器，支持 `en` 实体项；仅解码。
- V3 共用 `__decode__`/`__encode__`：以 32×32 分块；方块记录包含调色板索引、数据值以及坐标列表；NBT 数据按方块类型分派到 `Command`、`Sign`（`_sign`/`hanging_sign`）或 `Container`；文本 ID 项按实体处理（`:2188-2215`）。实体在编码时写入 `chunks` 的 `block` 列表（`:2264-2273`）。
- V4 的 `verify` 先 `zlib.decompress` 再用 `C_API.fuhong_v5_decrypt` 解密，因此依赖原生扩展；V6 与 V3 的差异仅在 `verify` 的 `ConvertVersion` 条件（`:2294-2339`）。

**RUNAWAY / KBDX / QINGXU / TIMEBUILDER**

- `RUNAWAY`：按方块 `name`/`aux`/`x`/`y`/`z` 列表读写，仅方块级；编码从 `index` 还原方块 ID 与数据值。
- `KBDX`：解码读取方块列表与 `block_nbt` 列表，命令方块数据写入 `CommandBlock` 标签；编码用 `Block.runawayID` 建立格式调色板映射，只写方块与命令方块数据。
- `QINGXU_V1`：解码只用 `block["Name"]` 构造方块（不读取状态），按 `X/Y/Z` 本地坐标放置；编码以 `runawayID` 写回。
- `TIMEBUILDER_V1`：方块列表按“方块 → 坐标列表”聚合；解码先建整个调色板再按坐标设置索引；编码遍历调色板与坐标，`IgnoreAir` 时跳过空气并从结果中移除空气条目（`:2393-2449`）。

**FunctionCommand / TextCommand**（`codec.py:2451-2607`）

- 两者都按 80×80（x、z 方向）切分结构并调用 `CommonStructure.split`；`generate_command` 用贪心算法把相同方块的连续区域合并成 `fill`，体积上限为 32768，单方块用 `setblock`（`:2461-2508`）。
- `FunctionCommand` 生成 zip：每累计 5000 条命令写一个 `Loader/processN.mcfunction`，并生成 `Loader/__init__`、`__loop__`、`__wait__` 驱动命令方块（`:2518-2578`）。
- `TextCommand` 直接把 `/tickingarea` 与 `/setblock`、`/fill` 命令写入文本流或路径文件；若传入非文本流会抛 `TypeError`（`:2590-2607`）。

## 4. API 调用方法

### 4.1 推荐导入路径

```python
from package import MCStructureManage as MSM
from package.MCStructureManage import (
    CommonStructure, Block, Codecs, registerCodecs,
    getStructureType, getStructureDataAndType,
)
from package import python_nbt as nbt
from package import MCBELab
```

- 格式子包：`from package.MCStructureManage import StructureBDX, StructureMCS, StructureSCHEM, StructureRUNAWAY`。
- 原生层：`import package.MCStructureManage.C_API as C_API`（会触发平台探测与 ABI 复制）。
- 内部辅助：`from package.MCStructureManage.__private import TypeCheckList, BiList`；`HeightInfo` 从 `package.MCStructureManage.structure` 导入。

### 4.2 主流程：探测 → 打开 → 查看/修改 → 另存

```python
from package import MCStructureManage as MSM

path = "demo.bdx"                      # 需要真实的结构文件

# 1. 只探测格式（返回编解码器类或 None）
kind = MSM.getStructureType(path)
print(kind)                            # 例如 <class '...Codecs.BDX'> 或 None

# 2. 自动探测并加载为 CommonStructure
structure = MSM.CommonStructure.from_buffer(path)
print(tuple(structure.size), tuple(structure.origin))  # (x, y, z) 与原点
print(len(structure.block_palette), len(structure.entity_nbt))
print(structure.get_block(0, 0, 0))

# 3. 查看/修改方块、方块实体与实体
structure.set_block(0, 0, 0, MSM.Block("minecraft:stone", {}))
print(structure.count(MSM.Block("minecraft:stone", {})))
structure.set_blockNBT(0, 0, 0, None)   # 删除该位置的方块实体 NBT

# 4. 用指定编码器保存（必须是编解码器类，不是实例）
structure.save_as("demo.mcstructure", MSM.Codecs.MCSTRUCTURE)
```

自动探测的读取范围由 `SupportCodecs` 顺序决定；同一份数据若同时满足多个编解码器的 `verify`，取列表中最先出现者。探测时会消耗流的位置，函数在返回前会把用户传入的流 `seek(0)`，但内部打开的路径文件不会被关闭（见第 5 节）。

### 4.3 显式指定编解码器

当自动探测不可用或结果不符合预期时，显式传入解码器类：

```python
import io
from package import MCStructureManage as MSM

with open("demo.schem", "rb") as f:
    structure = MSM.CommonStructure.from_buffer(f, MSM.Codecs.SCHEM_V2)

# 解码后再编码为 mcstructure 需要选择支持编码的编解码器
structure.save_as("demo.mcstructure", MSM.Codecs.MCSTRUCTURE)
```

注意 `from_buffer` 的参数顺序是 `(Reader, Decoder)`。传入 `Decoder` 时，`Reader` 会原样交给 `decode`，不做预解析。

### 4.4 一次拿到“解析后的数据 + 编解码器”

```python
from package import MCStructureManage as MSM

with open("demo.json", "rb") as f:         # 需要真实文件
    raw = f.read()
result = MSM.getStructureDataAndType(raw)
if result is None:
    raise ValueError("未知结构格式")

data, codec = result
print(codec)
# 需要结构对象时，直接把原始数据与探测到的 codec 再交给 from_buffer
structure = MSM.CommonStructure.from_buffer(raw, codec)
```

`getStructureDataAndType` 成功时返回 `(data, codec)`：`bytes` 输入对应 `data` 为可读流，NBT 输入对应解析后的 `TAG_Compound`，JSON 输入对应 `dict`；失败时隐式返回 `None`。

### 4.5 从零创建结构

```python
import io
from package import MCStructureManage as MSM

structure = MSM.CommonStructure((2, 2, 2))
structure.origin[0], structure.origin[1], structure.origin[2] = 100, 64, 200

structure.set_block(0, 0, 0, MSM.Block("minecraft:stone", {}))
structure.set_block(1, 0, 1, MSM.Block("minecraft:chest", {"facing_direction": 2}))

# set_block 已为箱子生成默认方块实体 NBT；如需自定义可覆盖：
from package import MCBELab
chest_nbt = MCBELab.GenerateBlockEntityNBT("minecraft:chest")
structure.set_blockNBT(1, 0, 1, chest_nbt)

# 含水：把水追加到调色板并写入 contain_index
structure.set_contain_block(0, 0, 0, MSM.Block("minecraft:water", {}))
structure.entity_nbt.append(MCBELab.GenerateEntity("pig", (100.5, 64, 200.5)))

buffer = io.BytesIO()
structure.save_as(buffer, MSM.Codecs.MCSTRUCTURE_V2)
# 用同一编解码器读回
loaded = MSM.CommonStructure.from_buffer(io.BytesIO(buffer.getvalue()), MSM.Codecs.MCSTRUCTURE_V2)
```

以上示例中的坐标与方块参数需根据实际结构尺寸调整；`set_block` 要求坐标在 `size` 范围内，`set_contain_block`、`set_blockNBT` 在代码层面不检查坐标范围。

### 4.6 注册自定义编解码器

自定义编解码器必须继承 `Codecs.CodecsBase`，实现 `verify`（推荐 `@classmethod`）、`decode`、`encode`：

```python
from package import MCStructureManage as MSM
from package import python_nbt as nbt

class MyJsonCodec(MSM.Codecs.CodecsBase):

    @classmethod
    def verify(cls, Data, DataType):
        # Data 的类型由探测流程决定：nbt/json/bytes
        return DataType == "json" and isinstance(Data, dict) and Data.get("format") == "my-json"

    def decode(self, Reader):
        # Reader 是上面 verify 通过时解析出的数据对象
        common = self.Common
        size = Reader["size"]
        common.__init__(size)
        common.block_palette.append(MSM.Block("minecraft:air"))
        # ...根据 Reader 填充 block_index / block_palette / block_nbt / entity_nbt

    def encode(self, Writer):
        # Writer 可以是路径字符串或文本/二进制流
        import json
        data = {"format": "my-json", "size": list(self.Common.size)}
        if isinstance(Writer, str):
            with open(Writer, "w", encoding="utf-8") as f:
                json.dump(data, f)
        else:
            json.dump(data, Writer)

MSM.registerCodecs(MyJsonCodec)
```

- `registerCodecs` 校验 `Codecs.CodecsBase` 是否在 `CodecsType.mro()` 中，不在则抛 `TypeError`；已注册则忽略；注册后追加到 `SupportCodecs` 末尾，因此其探测优先级最低（`codec.py:2617-2621`）。
- 自定义编解码器若希望在自动探测中被优先匹配，只能通过安排其 `verify` 条件实现（当前接口没有“插入到最前”的参数）。
- 类必须是可实例化的具体类：`CodecsBase` 的三个抽象方法未全部覆盖时实例化会失败。

### 4.7 裁剪、高度图与命令输出

```python
from package import MCStructureManage as MSM

structure = MSM.CommonStructure.from_buffer("demo.mcstructure")

# 需要 C_API 原生扩展；坐标端点均包含
part = structure.split((0, 0, 0), (structure.size[0] // 2, structure.size[1] - 1,
                                    structure.size[2] // 2))
print(tuple(part.size))

info = structure.height_info()
print(info.get_height(0, 0), info.get_index(0, 0))
print(len(info.height_map), info.size)

# 仅编码的命令工具
structure.save_as("build.zip", MSM.Codecs.FunctionCommand)   # 生成 .mcfunction 包
structure.save_as("build.txt", MSM.Codecs.TextCommand)       # 生成文本命令列表
```

`split` / `height_info` 依赖原生扩展；在缺少 `C_API` 或未注入桩模块的环境中调用会因导入失败而报错。`FunctionCommand` 写 zip、`TextCommand` 写文本；两者都不检查结构是否为空，尺寸为 0 时生成的输出没有实际方块命令，调用前应确认体积非零。

### 4.8 参数、返回值与异常速查

| 场景 | 行为/异常 |
| --- | --- |
| `getStructureType` / `getStructureDataAndType` 传入非 `str`/`bytes`/`IOBase` | 抛 `ValueError`（`codec.py:2627`、`:2661`） |
| 自动探测无匹配编解码器 | 返回 `None`；`from_buffer` 随之抛 `TypeError`（`structure.py:88`） |
| `from_buffer` 的 `Decoder` 不是 `CodecsBase` 子类 | 抛 `TypeError`（`structure.py:84-85`） |
| `set_block` 坐标越界 | 抛 `ValueError`（`structure.py:111-113`） |
| `set_block` 传入负索引或越界调色板索引 | `array("H")` 赋值会抛 `OverflowError`/`IndexError`，或索引到错误方块 |
| `split` 结束坐标小于起始坐标 | 抛 `ValueError`（`structure.py:155-156`） |
| `save_as` 缺少编码器实现（SCHEMATIC、SCHEM、LITEMATIC、JAVASTRUCTURE、FUHONG_V1/V2） | 抛 `RuntimeError` |
| `.mcstructure` 编码体积 > 2^31-1 | 抛 `MemoryError`（`codec.py:340`） |
| 自定义编解码器 `verify` 中抛异常 | 探测函数打印 traceback 后继续尝试下一个（`codec.py:2650`、`:2684`） |
| 原生扩展缺失/平台不支持 | `C_API.init` 打印 traceback，随后导入可能抛 `ImportError`；分块/高度图/加密路径不可用 |
| 非 64 位 Python | `C_API.init` 抛 `EnvironmentError`（`C_API/__init__.py:21`），该异常在 `C_API` 导入时被 `try/except` 打印并吞掉 |
| `TypeCheckList` 元素类型不符 | 抛 `TypeError`（`__private.py:23`、`:28`、`:35`、`:45-47`） |
| 修改/删除 `Block`、`CommonStructure` 属性 | 抛 `Exception("无法修改…"/"无法删除…")`（`block.py:43-48`、`structure.py:70-77`） |

### 4.9 常见坑

1. **未初始化就读取**：新建 `CommonStructure((x, y, z))` 后 `block_palette` 为空，范围坐标上的 `get_block` 会触发 `IndexError`；应始终先建立调色板（`set_block` 或填充索引）再读。
2. **`get_contain_block` 的返回类型**：存在含水信息时返回的是 `int`（调色板索引），不是 `Block`；只有在键不存在时才返回 `Block("air")`。不要直接对返回值取 `.name`。
3. **`set_block` 会自动写方块实体 NBT**：覆盖容器/命令方块后，如果没有再显式设置，位置上的 `block_nbt` 会被默认值替换；而把带 NBT 的位置改成普通方块时，旧键不会被自动删除（见第 5 节）。
4. **`block_nbt` 的键是位置索引**，不是方块索引、也不是调色板索引；`get_blockNBT` 按坐标算出的就是位置索引。
5. **`IgnoreAir` 不是万能开关**：`MCSTRUCTURE` 编码不使用它；部分格式也不检查空气；需要在编码后自行验证体积/输出大小。
6. **解码器对原始 `Reader` 的期望不同**：`MCSTRUCTURE_V1/V2`、`SCHEMATIC`、`SCHEM_*`、`LITEMATIC_V1`、`JAVASTRUCTURE` 等可接受已解析 NBT；`BDX`/`KBDX`/压缩 JSON 类需要字节流。自动探测会替你做第一层解析，显式解码则把原始对象直接交给 `decode`，两者不要混用错参数。
7. **自动探测与压缩 JSON**：`MIANYANG_V3`、`GANGBAN_V7`、`FUHONG_V4` 的 `verify` 只接受 `bytes`。当前探测函数中的 zlib-JSON 分支因为 `json.load(fp=bytes)` 必然抛 `AttributeError` 而被吞掉，所以 `data_type` 保持 `"bytes"`，这些 `verify` 能收到原始流并自行解压/解密，自动探测目前可用。若把该分支改为 `json.loads`/`BytesIO`，三者会收到 `"json"` 而不再命中，必须同步修改 `verify`。`FUHONG_V4` 依赖 `C_API.fuhong_v5_decrypt`，没有原生扩展时其 `verify` 也会失败。
8. **实体坐标语义不统一**：从 mcstructure 读出的实体 `Pos` 通常按世界坐标保存；部分 JSON 编解码器在解码时减去体积起点、编码时减去 `origin`，跨格式转换后实体位置可能偏移，需要按目标格式修正。
9. **`Codecs.MCSTRUCTURE` 是 `Codecs.MCSTRUCTURE_V1` 的别名**，不是 v2；要写 v2 必须显式指定 `Codecs.MCSTRUCTURE_V2`。
10. **`Block` 缓存按原始参数**：`Block("stone")` 和 `Block("minecraft:stone")` 不共享实例（但相等）；依赖 `is` 判断身份时要注意。
11. **缺少原生扩展时的行为**：Python 层会在需要时 `from . import C_API`；单元测试通过 `unit_tests/_bootstrap.py` 打桩。直接运行时如果看到 `C_API` 的 traceback，并不代表 Python 源码语法错误（`docs/package/README.md` 有同类说明）。

### 4.10 与 MCBEWorld、模拟器的配合

`MCStructureManage` 不直接访问存档或世界；它负责把结构文件变成 `CommonStructure`，再由 `MCBEWorld.World` 或模拟器的结构管理逻辑落地：

```python
from package import MCStructureManage as MSM

# 1. 结构文件 → CommonStructure
structure = MSM.CommonStructure.from_buffer("demo.mcstructure")

# 2. 写入存档（world 为已打开的 MCBEWorld.World 对象；维度 0=主世界）
world.import_CommonStructure(structure, 0, (0, 100, 0))

# 3. 从存档区域导出到 CommonStructure，再保存为文件
area = MSM.CommonStructure()
world.export_CommonStructure(area, 0, (0, 100, 0), (15, 100, 15))
area.save_as("area.mcstructure", MSM.Codecs.MCSTRUCTURE)
```

- `World.import_CommonStructure` 读取 `size`、`block_index`、`contain_index`、`block_palette`、`block_nbt` 写入区块；`export_CommonStructure` 反向填充这些字段（`package/MCBEWorld/world.py:218-366`）。两者的签名与方块置换表示见 [MCBEWorld.md](MCBEWorld.md)。
- 模拟器内 `StructureManager` 对结构文件懒加载：`get_structure` 调用 `CommonStructure.from_buffer(f)`，`set_structure` 调用 `save_as(f, Codecs.MCSTRUCTURE)`（`main_source/bedrock_edition/GameClass/thread.py:735-748`）。这条路径只使用 `.mcstructure`，不涉及其他编解码器。
- `MCBEWorld` 的导入会按 `contain_index` 设置含水、按 `block_nbt` 写方块实体，因此从文件读入的结构务必正确区分这两种信息；编码器不保留含水/实体的格式（如 RUNAWAY、QINGXU、SCHEMATIC 等）转换后这两类信息会丢失。

