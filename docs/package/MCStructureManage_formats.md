# MCStructureManage 格式层：BDX、mcstructure、schem / schematic 与跑路格式

> 所属：`package/MCStructureManage/`；文档范围：`StructureBDX/{__init__,object,operation}.py` 与 `runtimeIds_117.json`、`StructureMCS/{__init__,mcstructure}.py`、`StructureSCHEM/{__init__,schem,schematic}.py`、`StructureRUNAWAY/{__init__,classic,fuhong,gangban,mianyang,qingxu,timebuild}.py`。
> 本文只做静态阅读整理，示例均为用法示例，未修改任何源文件。`codec.py` 的实现细节见 [MCStructureManage.md](MCStructureManage.md)。
> 相关文档：[MCStructureManage.md](MCStructureManage.md)（`CommonStructure`、`Block`、编解码器注册与格式探测）、[python_nbt.md](python_nbt.md)、[MCBELab.md](MCBELab.md)。

MCStructureManage 的“格式层”是各结构格式的文件对象：它们只负责把某一种文件格式读成一个贴近原始布局的 Python 对象（数组、字典、NBT 标签、操作码对象等），并尽量原样写回。统一操作则由编解码器层完成：`Codecs.XXX(Common).decode(Reader)` 在这些格式对象之上构造通用 `CommonStructure`，`encode` 反向生成格式对象后由 `save_as` 落盘。理解本层对象布局，是排查“为什么某个字段在转换后丢失/错位”的关键。

## 1. 功能概述

- 格式层是 `Codecs` 的“数据模型”实现：每个文件格式有一个（或一组版本的）格式对象类，均为普通 Python 类，不继承 `CommonStructure`，也不直接依赖命令模拟器。
- `from_buffer` 系列类方法负责探测头部/解码二进制或 JSON；`save_as` 负责序列化。两者对输入类型的要求见 §3.2。
- 编解码器（`codec.py`）通过 `Codecs.XXX` 注册，并在 `SupportCodecs` 中按固定顺序参与自动探测。**格式对象能写回，不代表 `Codecs.XXX.encode` 可用**：`SCHEMATIC`、`SCHEM_V1~V3`、`FUHONG_V1/V2` 等编解码器的 `encode` 明确抛 `RuntimeError`，但其中 `Schematic`、`FuHong_V1/V2` 的格式对象自身仍可 `save_as`。
- 格式对象的 `size` / `origin` 语义并不统一：mcstructure 直接存原值；跑路格式通常没有 origin 字段，Codec 会用 `get_volume()` 的最小坐标归零。使用或转换前应区分“文件内坐标”和 `CommonStructure` 的局部坐标。

格式族一览（“注册名”以 `codec.py:2610-2615` 的 `SupportCodecs` 为准）：

| 格式族 | 入口类 | 来源 / 用途（依据代码注释与命名） | 编解码器注册名 | 写回能力 |
| --- | --- | --- | --- | --- |
| BDX | `StructureBDX.BDX_File` | `.bdx`，操作码流；注释提到 PhoenixBuilder 与运行时 ID 池 117 | `Codecs.BDX` | 读 + 写 |
| mcstructure | `StructureMCS.Mcstructure`、`Mcstructure_V2` | 基岩版 `.mcstructure`，小端 NBT；V1/V2 两种文件版本 | `Codecs.MCSTRUCTURE`（= `MCSTRUCTURE_V1`）、`Codecs.MCSTRUCTURE_V2` | 读 + 写 |
| schem | `StructureSCHEM.Schem_V1/V2/V3` | WorldEdit 风格 `.schem`，大端 gzip NBT，调色板保存方块名 | `Codecs.SCHEM_V1/V2/V3` | 只读 |
| schematic | `StructureSCHEM.Schematic` | 旧版 `.schematic`，大端 gzip NBT，0–255 数字 ID | `Codecs.SCHEMATIC` | Codec 只读；对象可写 |
| RunAway JSON | `StructureRUNAWAY.RunAway` | RunAway 官方 JSON 结构（方块的 name/aux/x/y/z） | `Codecs.RUNAWAY` | 读 + 写 |
| KBDX | `StructureRUNAWAY.Kbdx` | RunAway 官方 `.kbdx` 二进制结构 | `Codecs.KBDX` | 读 + 写 |
| MianYang | `StructureRUNAWAY.MianYang_V1/V2/V3` | 绵阳 JSON 结构，区块化方块列表 | `Codecs.MIANYANG_V1/V2/V3` | 读 + 写；V3 为 zlib 压缩 |
| GangBan | `StructureRUNAWAY.GangBan_V1…V7` | 钢板 JSON 结构，多个版本 | `Codecs.GANGBAN_V1…V7` | 读 + 写；V7 为 zlib 压缩 |
| FuHong | `StructureRUNAWAY.FuHong_V1/V2/V3/V4/V6` | FuHong JSON 结构；V4 加密压缩；**没有 V5 类** | `Codecs.FUHONG_V1/V2/V3/V4/V6` | V1/V2 Codec 只读；V3/V4/V6 读写 |
| QingXu | `StructureRUNAWAY.QingXu_V1` | 情绪 JSON 结构 | `Codecs.QINGXU_V1` | 读 + 写 |
| TimeBuilder | `StructureRUNAWAY.TimeBuilder_V1` | Aionos 的 TimeBuilder JSON 结构 | `Codecs.TIMEBUILDER_V1` | 读 + 写 |

典型调用链：

```text
路径/字节/流
  ├─ getStructureType / getStructureDataAndType（可选，自动探测）
  ├─ Codecs.XXX(CommonStructure).decode(Reader)
  │     └─ 格式对象.from_buffer(Reader) → 读取原始字段 → 写入 CommonStructure
  └─ Codecs.XXX(CommonStructure, IgnoreAir).encode(Writer)
        └─ 构造格式对象 → 填充字段 → 格式对象.save_as(Writer)
```

说明：

- `codec.py` 的 `getStructureType`（`package/MCStructureManage/codec.py:2623`）先尝试 gzip/大端 NBT、再尝试大端/小端 NBT，失败后尝试 `json.load` 读取根 JSON（其后的 zlib-JSON 尝试因参数用法问题不会成功，见 §9.1）；最终按 `"nbt"` / `"json"` / `"bytes"` 逐个调用 `Codecs.XXX.verify(data, data_type)`。`getStructureDataAndType`（`codec.py:2657`）返回 `(解码后的数据, 编解码器类)`，其余逻辑相同。压缩 JSON（`MIANYANG_V3`、`GANGBAN_V7`、`FUHONG_V4`）走 `"bytes"` 分支，由各自的 `verify` 解压/解密识别，可以自动探测。
- 调用方已知格式时，可直接传解码器类跳过探测，例如 `CommonStructure.from_buffer(path, Codecs.FUHONG_V4)`；探测阶段若有候选 `verify` 抛异常，`codec.py:2650` 会打印 traceback。
- `SupportCodecs` 中的顺序就是探测优先级；`SCHEMATIC` 排在 `SCHEM_*` 之前，`RUNAWAY` 排在 `FUHONG_*` 之前，`FUHONG_V3` 排在 `FUHONG_V6` 之前。

## 2. 代码结构

```text
package/MCStructureManage/
├── __init__.py                      # 导入 nbt/MCBELab/brotli，并重新导出子模块与 Block/Codecs/CommonStructure
├── codec.py                         # 各格式的 Codecs.XXX、SupportCodecs、registerCodecs、格式探测（见另一文档）
├── block.py / structure.py          # Block、CommonStructure（见另一文档）
├── __private.py                     # TypeCheckList、BiList 等内部容器
├── StructureBDX/
│   ├── __init__.py                  # 导出 BDX_File、OperationCode 模块、RunTimeID_117、操作码分类元组
│   ├── object.py                    # BDX_File：文件头、brotli、操作码流、坐标跟踪
│   ├── operation.py                 # 38 个 Operation 类、OPERATION_BYTECODES、ChestData 读写
│   └── runtimeIds_117.json          # 7684 个 [方块名, 数据值] 对，BDX 运行时 ID 池
├── StructureMCS/
│   ├── __init__.py                  # 导出 Mcstructure、Mcstructure_V2
│   └── mcstructure.py               # 两种 mcstructure NBT 版本对象
├── StructureSCHEM/
│   ├── __init__.py                  # 导出 RuntimeID_to_Block、Block_to_RuntimeID、Schematic、Schem_V1~V3
│   ├── schem.py                     # Schem_V1/V2/V3（大端 gzip NBT）
│   └── schematic.py                 # Schematic + 两张 0–255 Runtime ID 表
└── StructureRUNAWAY/
    ├── __init__.py                  # 导出 RunAway/Kbdx、MianYang_V1~V3、GangBan_V1~V7、FuHong_V1~V4/V6、QingXu_V1、TimeBuilder_V1
    ├── classic.py                   # RunAway（JSON 列表）、Kbdx（二进制）
    ├── mianyang.py                  # MianYang_V1/V2/V3（chunkedBlocks + namespaces）
    ├── gangban.py                   # GangBan_V1~V7（多种 JSON 根结构，V7 压缩）
    ├── fuhong.py                    # FuHong_V1/V2/V3/V4/V6
    ├── qingxu.py                    # QingXu_V1（嵌套 JSON 字符串）
    └── timebuild.py                 # TimeBuilder_V1（按方块类型聚合坐标）
```

各子包 `__init__` 的公开内容：

| 模块 | 公开对象 | 备注 |
| --- | --- | --- |
| `StructureBDX` | `BDX_File`、`OperationCode`（即 `operation` 模块）、`RunTimeID_117` 及 8 个操作码分类变量 | 异常类未导出，需从 `StructureBDX.object` 取 |
| `StructureMCS` | `Mcstructure`、`Mcstructure_V2` | 无其他导出 |
| `StructureSCHEM` | `Schematic`、`Schem_V1`、`Schem_V2`、`Schem_V3`、`RuntimeID_to_Block`、`Block_to_RuntimeID` | 包内同时保留旧的 `schematic.py` 文件 |
| `StructureRUNAWAY` | `MianYang_V1~V3`、`GangBan_V1~V7`、`RunAway`、`Kbdx`、`FuHong_V1~V4`、`FuHong_V6`、`QingXu_V1`、`TimeBuilder_V1` | `__init__.py:13-19`；无 `FuHong_V5` |

`StructureBDX.__init__.py` 还提供以下可用于 `isinstance` 的变量（`package/MCStructureManage/StructureBDX/__init__.py:23-67`）：

| 变量 | 内容 / 用途 |
| --- | --- |
| `Support_OperationCode` | 全部 38 个操作类；`BDX_File.operation_list` 的 `TypeCheckList` 用它做类型检查 |
| `PosX_Change_OperationCode` | 改变 X 的操作：`AddXValue`、`SubtractXValue`、`AddInt8/16/32XValue` |
| `PosY_Change_OperationCode` | 改变 Y 的操作：`AddYValue`、`SubtractYValue`、`AddInt8/16/32YValue` |
| `PosZ_Change_OperationCode` | 改变 Z 的操作：`AddZValue`、`SubtractZValue`、`AddInt8/16/32ZValue`，以及 `AddInt16ZValue0`、`AddZValue0`、`AddInt32ZValue0` |
| `PosAddOne_OperationCode` | 仅使坐标 +1 的操作：`AddXValue`、`AddYValue`、`AddZValue`、`AddZValue0` |
| `PosRemoveOne_OperationCode` | 仅使坐标 −1 的操作：`SubtractXValue`、`SubtractYValue`、`SubtractZValue` |
| `CommandBlockData_OperationCode` | 确定携带命令方块数据的操作：`SetCommandBlockData`、`PlaceBlockWithCommandBlockData`、`PlaceRuntimeBlockWithCommandBlockData`、`PlaceRuntimeBlockWithCommandBlockDataAndUint32RuntimeID`、`PlaceCommandBlockWithCommandBlockData` |
| `Possible_CommandBlockData_OperationCode` | 仅 `PlaceBlockWithNBTData`，需再判断 NBT 内部方块 ID |

## 3. 通用约定

### 3.1 属性可变性

格式对象几乎都实现了自定义 `__setattr__` / `__delattr__`，规则有两类：

| 类组 | 赋值规则（以实际代码为准） |
| --- | --- |
| `BDX_File` | 唯一例外是 `author` 可在值为 `str` 时重赋；首次出现的新属性可赋；其余已有属性（`const_str`、`operation_list`）重赋直接抛异常；`__delattr__` 总是抛异常 |
| 其余格式对象 | 首次出现的新属性可赋；已有属性只有在新值的 Python 类型与旧值类型相同（`isinstance(value, type(旧值))`）时才允许重赋，否则抛异常；容器内容仍可修改；`__delattr__` 总是抛异常 |

由此带来的实际约束：

- `array.array` 属性：新旧都必须是 `array.array` 对象，typecode 不要求相同。
- `TypeCheckList` 属性：赋新的普通 `list` 会失败，必须赋 `TypeCheckList`（`Block` 列表另见 CommonStructure 的 BiList）；但可以用 `.append/.extend/.insert` 或下标赋值修改内容，元素类型受 checker 限制。
- 字典属性（如 `block_palette: Dict[int, str]`、`block_nbt`）可修改条目；`Mcstructure.block_nbt` 要求值为 `nbt.TAG_Compound`。
- `Block` 本身的属性不可改；格式对象从 NBT/JSON 得到的字符串、字典等都不是 `Block`，编解码器转换时才构造 `Block`。
- 个别类有额外特例，例如 `GangBan_V6.size` 允许在 `None` 与 `array.array` 之间重赋；`BDX_File.author` 的规则见上表。

### 3.2 `from_buffer` / `save_as` 输入输出对照

下表按代码分支整理；“流”指对应格式可接受的文件/内存流（JSON 的 `from_buffer` 用 `json.load`，文本/二进制流皆可；`save_as` 若要求文本流会在表内注明）。

| 格式对象 | 路径 / bytes / 流 | 额外内存实参 | 文件编码与 JSON 根 | `save_as` 目标 |
| --- | --- | --- | --- | --- |
| `BDX_File` | str 路径、bytes、任意带 `read` 的流 | 无 | `BD@` + brotli；内层 `BDX\0` + author + 操作码流 | str 路径或二进制可写流 |
| `Mcstructure` | 支持；流交给 `nbt.read_from_nbt_file` | `nbt.TAG_Compound` | 小端 NBT（`byteorder="little"`，无 zip） | str 路径或二进制流 |
| `Mcstructure_V2` | 支持（与 V1 相同） | `nbt.TAG_Compound` | 小端 NBT；`structure` 字段为 zlib 压缩内层 NBT | str 路径或二进制流 |
| `Schem_V1/V2/V3` | 支持；流交给 NBT 读取 | `nbt.TAG_Compound` | 大端 NBT + gzip（`byteorder="big", zip_mode="gzip"`） | **不支持，总是抛 `RuntimeError`** |
| `Schematic` | 支持 | `nbt.TAG_Compound` | 大端 NBT + gzip | str 路径或二进制流 |
| `RunAway` | str 路径、bytes、流 | `list`（`dict` 在类型注解中，但实际会因元素类型检查失败） | JSON 数组，UTF-8 | str 路径或文本流（要求 `TextIOBase`） |
| `Kbdx` | str 路径、bytes、二进制流 | 无 | 二进制头 + 20 字节记录 + JSON | str 路径或二进制流 |
| `MianYang_V1/V2` | str 路径、bytes、流 | `list`、`dict`（根应为 `dict`） | JSON 对象，UTF-8 | str 路径或文本流 |
| `MianYang_V3` | str 路径、bytes、流 | `list`、`dict` | zlib 压缩的 JSON 对象 | str 路径或二进制缓冲流（要求 `BufferedIOBase`） |
| `GangBan_V1~V6` | str 路径、bytes、流 | `list`（根为 JSON 数组；`dict` 名义支持但会失败） | JSON 数组，UTF-8 | str 路径或文本流 |
| `GangBan_V7` | str 路径、bytes、流 | `list` | zlib 压缩的 JSON 数组 | str 路径或二进制流 |
| `FuHong_V1` | str 路径、bytes、流 | `list`、`dict`（根为数组） | JSON 数组，UTF-8 | str 路径或文本流 |
| `FuHong_V2` | str 路径、bytes、流 | `list`、`dict`（根为对象） | JSON 对象（`Build_Info` + `FuHongBuild_FinalFormat`） | str 路径或文本流 |
| `FuHong_V3` | str 路径、bytes、流 | `list`、`dict` | JSON 对象（`FuHongBuild` + `BlocksList` + `Build_Info`） | str 路径或文本流 |
| `FuHong_V4` | str 路径、bytes、流 | 无 | zlib 压缩 + 加密的 FuHong V3 JSON | str 路径或二进制流 |
| `FuHong_V6` | str 路径、bytes、流 | `list`、`dict` | JSON 对象（V6 `Build_Info`） | str 路径或文本流（未显式校验类型） |
| `QingXu_V1` | str 路径、bytes、流 | `list`、`dict` | JSON 对象（`totalBlocks` + 嵌套 JSON 字符串） | str 路径或文本流 |
| `TimeBuilder_V1` | str 路径、bytes、流 | `list`、`dict` | JSON 对象（`version: "TimeBuilder"`） | str 路径或文本流 |

补充：

- 走 `nbt.read_from_nbt_file` 的类（`Mcstructure`、`Schem_V1~V3`、`Schematic`）实际也接受 `bytes`，因为 `python_nbt` 的读取函数签名包含 `bytes`；类型注解只写了 `str / FileIO / BytesIO / TAG_Compound`。
- `str` 一律被当作**文件路径**（BDX 等直接 `open`，JSON 类以文本/二进制模式打开），不是原始 JSON/NBT 文本。
- JSON 类的 `save_as` 通常会检查目标是否为 `TextIOBase`（`MianYang_V1/V2`、`RunAway`、`GangBan_V1~V6`、`FuHong_V1/V2/V3`、`QingXu_V1`、`TimeBuilder_V1` 等）；`MianYang_V3` 检查 `BufferedIOBase`；`FuHong_V6` 未检查。
- 路径形式保存时父目录会被 `os.makedirs(..., exist_ok=True)` 创建；多数 JSON 实现的 `save_as` 在路径分支上不显式 `close()` 自己打开的文件。
- `BDX_File.save_as` 会检查并补写 `Terminate`；`BDX_File.from_buffer` 解析时不会把 `Terminate` 放进 `operation_list`。

### 3.3 错误类与异常

| 名称 | 定义位置 | 触发条件 / 现状 |
| --- | --- | --- |
| `BXDFileReadError` | `package/MCStructureManage/StructureBDX/object.py:24` | `BDX_File.from_buffer` 读取前 3 字节不是 `b'BD@'`（`object.py:107`），或解压后前 4 字节不是 `b'BDX\0'`（`object.py:109`） |
| `BXDFileDecodeError` | `package/MCStructureManage/StructureBDX/object.py:25` | 已定义；当前源码没有抛出点 |
| `FormatError`（MianYang） | `package/MCStructureManage/StructureRUNAWAY/mianyang.py:15` | 缺少 `chunkedBlocks` 或 `namespaces`（`mianyang.py:89-90、153-154、218-219`） |
| `FormatError`（QingXu） | `package/MCStructureManage/StructureRUNAWAY/qingxu.py:7` | 缺少 `totalBlocks`（`qingxu.py:69`） |
| `FormatError`（TimeBuilder） | `package/MCStructureManage/StructureRUNAWAY/timebuild.py:7` | `version` 不是 `"TimeBuilder"`（`timebuild.py:79`） |

注意：三个 `FormatError` 是各模块自己定义的类，并非同一个类，也都没有从 `StructureRUNAWAY/__init__.py` 导出；`BXDFileReadError` / `BXDFileDecodeError` 同样未从 `StructureBDX/__init__.py` 导出。需要捕获时可显式导入各模块，例如 `from package.MCStructureManage.StructureBDX.object import BXDFileReadError`、`from package.MCStructureManage.StructureRUNAWAY.mianyang import FormatError`。除此之外，错误头部、缺失必需 NBT 键、非法 JSON、错误压缩流等会直接以 `KeyError`、`json.JSONDecodeError`、`zlib.error`、`TypeError` 等形式冒泡。

## 4. BDX 格式

### 4.1 文件结构与对象职责

`.bdx` 由外层 `b'BD@'` + brotli 压缩数据和内层 `b'BDX\0'` + 作者名（NUL 结尾）+ 操作码流组成（`StructureBDX/object.py:102-127`）。内层操作码按顺序模拟一个“画笔”：`Add*/Subtract*` 系列移动光标，`Place*` 系列在光标处放置方块/写入方块实体数据，`0x58` 表示终止。整数负载一律大端；`cstring` 是 UTF-8 字节加 NUL。`BDX_File` 不解释方块的语义，只保存作者、常量字符串池和操作码列表；语义（方块、命令方块、容器）由 `Codecs.BDX` 处理。

主要文件：

- `StructureBDX/object.py`：`BDX_File`、`BXDFileReadError`、`BXDFileDecodeError`、`RunTimeID_117` 加载。
- `StructureBDX/operation.py`：38 个操作类、`OPERATION_BYTECODES`、常量字符串与 ChestData 的二进制读写辅助。
- `StructureBDX/__init__.py`：操作码分类元组和公开导出。

### 4.2 `BDX_File` 属性与方法

| 属性 | 类型 | 默认值 | 含义 / 可变性 |
| --- | --- | --- | --- |
| `author` | `str` | `""` | 作者名；唯一允许被重赋值的已有属性（值必须为 `str`） |
| `const_str` | `List[str]` | `[]` | 常量字符串池；索引对应 0x05/0x07/0x0d/0x1b/0x28/0x29 操作里的字符串 ID。属性本身不能重赋，内容可修改 |
| `operation_list` | `TypeCheckList`（元素须属于 `Support_OperationCode`） | 空 | 操作码对象列表，按文件内顺序。属性本身不能重赋，内容可修改 |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `from_buffer` | `@classmethod (buffer: str \| bytes \| io.BytesIO)` | `BDX_File` | 读取路径、字节或流；校验 `BD@`/`BDX\0`；解析作者与操作码。解析出的 0x01 只进入 `const_str`，不进入 `operation_list`；遇到 `0x58` 或 EOF 停止。操作码解析异常时会关闭 `_file`（包括调用方传入的流）并原样重抛；成功路径不关闭 |
| `save_as` | `(buffer: str \| io.FileIO \| io.BytesIO)` | `None` | 写出所有常量字符串（重新编码为 0x01 操作）、`operation_list`，必要时补 `Terminate`；外层用 brotli `quality=6` 压缩。传入 str 时创建父目录并在写完后关闭文件 |
| `filter` | `(callback: Callable[[Operation], Literal[True, False]])` | 生成器 `(索引, 操作)` | 遍历 `operation_list`，对回调返回真的项产出 `(index, operation)` |
| `get_blocks` | `()` | 生成器 `(x, y, z, Operation)` | 按操作码流顺序跟踪坐标，对“放置/写入方块”类操作产出当前坐标和操作。坐标从 `(0, 0, 0)` 起算；输出为流内绝对坐标 |
| `get_volume` | `()` | `(origin_min, origin_max)`，各为 `[x, y, z]` | 通过 `get_blocks()` 求三轴最小/最大坐标。空流（没有放置类操作）时 `min()`/`max()` 会抛出 `ValueError`。对象不提供 `error_check` |

`get_blocks` 按类集合判断坐标变化（`object.py:85-98`）：X/Y/Z 变化分别由 §2 中的三个操作码元组决定；放置类操作码集合固定为 `{0x05, 0x07, 0x0d, 0x1a, 0x1b, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x28, 0x29}`。因此 `SetCommandBlockData`（0x1a）也会被视为一个“方块操作”参与体积统计，即使它本身只改 NBT。

### 4.3 操作码与二进制编码

公共约定：

- 每个操作类都有类属性 `operation_code`、类方法 `from_bytes(bytes_io)`、实例方法 `to_bytes()`；`bytes_io` 为可读的二进制流。
- `OPERATION_BYTECODES`（`operation.py:1444-1482`）以 `b"\x01"`…`b"\x58"` 为键映射操作类；未列出的字节会触发 `KeyError`。
- 下表“负载”均为大端；`cstring` 为 UTF-8 + NUL；除 0x29 的 NBT 外没有其他小端数据。
- “CB 尾”指命令方块公共字段，顺序为：`mode u32`、`command cstring`、`customName cstring`、`lastOutput cstring`、`tickdelay i32`、`executeOnFirstTick u8`、`trackOutput u8`、`conditional u8`、`needsRedstone u8`。解析时 `lastOutput` 被读出后丢弃，对象构造时固定保存为 `""`。
- “箱子项”指 `name cstring`、`count u8`、`data u16`、`slotID u8`。

| 码（十进制 / 十六进制） | 类 | 负载 | 语义 |
| --- | --- | --- | --- |
| 1 / 0x01 | `CreateConstantString` | `cstring` | 向常量字符串池追加；解析时不进入 `operation_list` |
| 5 / 0x05 | `PlaceBlockWithBlockStates1` | `u16 blockConstantStringID`、`u16 blockStatesConstantStringID` | 用字符串池中的方块名与状态串放置方块 |
| 6 / 0x06 | `AddInt16ZValue0` | `u16 value` | `z += value`（实现按无符号处理） |
| 7 / 0x07 | `PlaceBlock` | `u16 blockConstantStringID`、`u16 blockData` | 放置旧式“方块名 + 数据值”方块 |
| 8 / 0x08 | `AddZValue0` | 无 | `z += 1` |
| 9 / 0x09 | `NOP` | 无 | 空操作 |
| 12 / 0x0c | `AddInt32ZValue0` | `u32 value` | `z += value`（实现按无符号处理） |
| 13 / 0x0d | `PlaceBlockWithBlockStates2` | `u16 blockConstantStringID`、`cstring blockStatesString` | 放置方块，状态串直接内联 |
| 14 / 0x0e | `AddXValue` | 无 | `x += 1` |
| 15 / 0x0f | `SubtractXValue` | 无 | `x -= 1` |
| 16 / 0x10 | `AddYValue` | 无 | `y += 1` |
| 17 / 0x11 | `SubtractYValue` | 无 | `y -= 1` |
| 18 / 0x12 | `AddZValue` | 无 | `z += 1` |
| 19 / 0x13 | `SubtractZValue` | 无 | `z -= 1` |
| 20 / 0x14 | `AddInt16XValue` | `i16 value` | `x += value` |
| 21 / 0x15 | `AddInt32XValue` | `i32 value` | `x += value` |
| 22 / 0x16 | `AddInt16YValue` | `i16 value` | `y += value` |
| 23 / 0x17 | `AddInt32YValue` | `i32 value` | `y += value` |
| 24 / 0x18 | `AddInt16ZValue` | `i16 value` | `z += value` |
| 25 / 0x19 | `AddInt32ZValue` | `i32 value` | `z += value` |
| 26 / 0x1a | `SetCommandBlockData` | CB 尾 | 为光标处当前方块写入命令方块 NBT；是否生效由 Codec 判断方块名 |
| 27 / 0x1b | `PlaceBlockWithCommandBlockData` | `u16 blockConstantStringID`、`u16 blockData`、CB 尾 | 放置方块并写命令方块数据 |
| 28 / 0x1c | `AddInt8XValue` | `i8 value` | `x += value` |
| 29 / 0x1d | `AddInt8YValue` | `i8 value` | `y += value` |
| 30 / 0x1e | `AddInt8ZValue` | `i8 value` | `z += value` |
| 31 / 0x1f | `UseRuntimeIDPool` | `u8 runtimeId` | 选择运行时 ID 池；当前解码器不读取该属性，仍是在操作流中保留的操作 |
| 32 / 0x20 | `PlaceRuntimeBlock` | `u16 runtimeId` | 用运行时 ID 放置方块 |
| 33 / 0x21 | `PlaceBlockWithRuntimeId` | `u32 runtimeId` | 用 32 位运行时 ID 放置方块 |
| 34 / 0x22 | `PlaceRuntimeBlockWithCommandBlockData` | `u16 runtimeId`、CB 尾 | 运行时 ID 方块 + 命令方块数据 |
| 35 / 0x23 | `PlaceRuntimeBlockWithCommandBlockDataAndUint32RuntimeID` | `u32 runtimeId`、CB 尾 | 同上，32 位运行时 ID |
| 36 / 0x24 | `PlaceCommandBlockWithCommandBlockData` | `u16 data`、CB 尾 | 直接构造命令方块（`mode` 决定脉冲/重复/连锁），`data` 设置方块状态 |
| 37 / 0x25 | `PlaceRuntimeBlockWithChestData` | `u16 runtimeId`、`u8 count`、箱子项 × count | 运行时 ID 方块 + 容器物品 |
| 38 / 0x26 | `PlaceRuntimeBlockWithChestDataAndUint32RuntimeID` | `u32 runtimeId`、`u8 count`、箱子项 × count | 同上，32 位运行时 ID |
| 39 / 0x27 | `AssignDebugData` | `u32 length`、`bytes` | 调试数据，不参与建造/坐标/体积 |
| 40 / 0x28 | `PlaceBlockWithChestData` | `u16 blockConstantStringID`、`u16 blockData`、`u8 count`、箱子项 × count | 方块 + 容器物品 |
| 41 / 0x29 | `PlaceBlockWithNBTData` | `u16 blockConstantStringID`、`u16 blockStatesConstantStringID`、`u16 额外字段`、小端 NBT | 方块 + 任意方块实体 NBT。解析时额外字段被读出并丢弃，NBT 之前的数据不设长度前缀；写出时第三个 `u16` 写的是 `blockStatesConstantStringID` 的值（`operation.py:1392-1412`） |
| 88 / 0x58 | `Terminate` | 写出时附带 `b"E"` | 终止标记；`from_buffer` 在读到该字节时直接 `break`，不构造 `Terminate` 对象 |

常用构造参数（除坐标类外）：

- 命令方块类统一接收 `mode, command, customName="", tickdelay=0, executeOnFirstTick=False, trackOutput=True, conditional=False, needsRedstone=False`；`PlaceBlockWithCommandBlockData` 在其前加 `blockConstantStringID, blockData`，`PlaceRuntimeBlockWithCommandBlockData` / `…AndUint32RuntimeID` 前加 `runtimeId`，`PlaceCommandBlockWithCommandBlockData` 前加 `data`。
- 容器类构造为 `(runtimeId, ChestData=[])` 或 `(blockConstantStringID, blockData, ChestData=[])`；用 `add_item(name, count, data, slotID)` 追加物品。`ChestData` 每项是 `{"name": str, "count": int, "data": int, "slotID": int}`。
- 坐标类：`*Value0` 类与 `AddInt8/16/32*Value` 构造参数为 `value`；`AddXValue`、`SubtractXValue` 等无参数类通过类属性 `value` 为 `1` 或 `-1`。

`operation.py` 的内部辅助：`OperationBase` 只提供通用 `__repr__`；`Signed_Int_Meta`、`Unsigned_Int_Meta`、`Two_Int_Meta` 是元类，既按入参缓存构造结果，也允许 `from_bytes` 把读出的字节直接传给类构造；`match_string_bytes` 从当前流位置读取到 NUL 的字节；`read_chest_data` / `write_chest_data` 负责箱子项编解码；`memory_list` 保存了六个无参数坐标步进类（`Add/Subtract X/Y/Z`）的共享实例。

`RunTimeID_117`（`StructureBDX/object.py:153-154`）在导入时从 `StructureBDX/runtimeIds_117.json` 读取，共 7684 项，每项为 `[方块名, 数据值]`。`Codecs.BDX` 用它把 `PlaceRuntimeBlock` 等操作码的 `runtimeId` 还原为 `Block`。`Codecs.BDX` 与 `codec.py` 的对应关系统计见 §8。

### 4.4 `Codecs.BDX` 如何使用这些操作

解码：`Codecs.BDX.decode` 构造 `BDX_File`，通过 `get_volume()` 得到包围盒，并以其最小点为原点建立 `CommonStructure`；随后遍历 `BDX.get_blocks()`，按操作码分派（`codec.py:108-259`）：

| 操作码 | 解码处理 |
| --- | --- |
| 0x05、0x07、0x0d | 按常量字符串池/状态串/数据值构造 `Block` 并 `set_block` |
| 0x1a | 只有当前坐标方块名以 `command_block` 结尾时才生成命令方块 NBT；并按 `mode` 把方块类型改成 `command/repeating/chain` |
| 0x1b | 放置方块；若是命令方块则写命令方块 NBT |
| 0x20、0x21 | 用 `RunTimeID_117[runtimeId]` 构造 `Block` 并放置（0x21 也走同一处理） |
| 0x22、0x23 | 运行时 ID 方块 + 命令方块 NBT |
| 0x24 | 用模式表生成命令方块方块，写命令方块 NBT（Version 固定 19） |
| 0x25、0x26 | 运行时 ID 方块 + 容器 NBT（`MCBELab.GenerateBlockEntityNBT`） |
| 0x28 | 方块 + 容器 NBT |
| 0x29 | 方块 + 原样 NBT |

解码端的 `CommandBlockNbt` 字段包含 `id="CommandBlock"`、`Command`、`CustomName`、`ExecuteOnFirstTick`、`auto`（取 `not needsRedstone`）、`TickDelay`、`conditionalMode`、`TrackOutput=1`、`Version`（命令匹配 `execute …` 时为 38，否则 19）。`lastOutput` 不写回。

编码：`Codecs.BDX.encode`（`codec.py:261-304`）新建 `BDX_File`，先为每个 `block_palette` 元素向 `const_str` 依次追加方块名与状态字符串（因此方块 i 的 ID 为 `2*i`、`2*i+1`），再按 `zip(block_index, product(x, y, z))` 迭代（z 变化最快）：

- 跳过 `block_index < 0` 与 `IgnoreAir=True` 时的 `minecraft:air`；
- 位置变化时发出 `AddXValue`/`AddInt32XValue` 等；差值为 1 才用 +1 操作，否则用 32 位有符号增量；Y、Z 同理；
- 若该索引在 `block_nbt` 中，发 `PlaceBlockWithNBTData(2*i, 2*i+1, nbt)`，否则发 `PlaceBlockWithBlockStates1(2*i, 2*i+1)`；
- 最后调用 `BDX.save_as`，由它写出常量字符串、操作码并补 `Terminate`。

用法示例（需要真实的 `.bdx` 文件；示例未运行验证）：

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCStructureManage.StructureBDX import BDX_File, OperationCode

bdx = BDX_File.from_buffer("samples/demo.bdx")
print(bdx.author, len(bdx.const_str), len(bdx.operation_list))
min_pos, max_pos = bdx.get_volume()

for index, oper in bdx.filter(lambda o: isinstance(o, OperationCode.PlaceBlockWithBlockStates1)):
    print(index, oper.blockConstantStringID, oper.blockStatesConstantStringID)

for x, y, z, oper in bdx.get_blocks():
    # 这里只使用位置；oper 的具体字段按操作码类读取
    pass

# 转成通用结构后再导出为其他格式
common = CommonStructure.from_buffer("samples/demo.bdx")
common.save_as("samples/out.mcstructure", Codecs.MCSTRUCTURE_V2)

# 手工构造并写出一份最小的 BDX
new_bdx = BDX_File()
new_bdx.author = "example"
new_bdx.const_str.extend(["minecraft:stone", "[]"])
new_bdx.operation_list.append(OperationCode.PlaceBlockWithBlockStates1(0, 1))
new_bdx.save_as("samples/stone.bdx")
```

## 5. mcstructure 格式

### 5.1 版本与对象

`StructureMCS` 提供两个类（`StructureMCS/mcstructure.py`）：

| 版本 | 类 | `format_version` | `structure` 字段 | 编解码器 |
| --- | --- | --- | --- | --- |
| V1 | `Mcstructure` | 1 | 直接是持有 `block_indices`/`palette`/`entities` 的复合标签 | `Codecs.MCSTRUCTURE`（类名 `MCSTRUCTURE_V1`） |
| V2 | `Mcstructure_V2` | 2 | `compression` + zlib 压缩的内层 NBT 字节数组 | `Codecs.MCSTRUCTURE_V2` |

V1 的属性（`mcstructure.py:32-39`）：

| 属性 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `size` | `array.array("i")` | `[0, 0, 0]` | 结构尺寸 (x, y, z) |
| `origin` | `array.array("i")` | `[0, 0, 0]` | 结构保存位置 |
| `block_index` | `array.array("i")` | 空 | 按 xyz（z 变化最快）存放的方块索引，`-1` 表示跳过 |
| `contain_index` | `array.array("i")` | 空 | 含水等“包含方块”的索引，`-1` 表示跳过 |
| `block_palette` | `TypeCheckList`（元素 `nbt.TAG_Compound`） | 空 | 方块调色板，条目含 `name` 与 `states` |
| `entity_nbt` | `TypeCheckList`（元素 `nbt.TAG_Compound`） | 空 | 实体 NBT 列表 |
| `block_nbt` | `dict[int, nbt.TAG_Compound]` | `{}` | 位置索引（整数）→ 方块位置数据（原始复合标签） |

注意：`Mcstructure` 对象层的 `block_nbt` **不拆** `block_entity_data`；`Codecs.MCSTRUCTURE_V1` 解码时才会取出 `block_nbt[key]["block_entity_data"]`，编码时重新包回 `{"block_entity_data": value}`（`codec.py:316-318、352-353`）。

方法：

| 方法 | 说明 |
| --- | --- |
| `error_check()` | 校验：`size`/`origin` 长度为 3；`block_index`/`contain_index` 长度等于体积；`max(contain_index)` 与 `max(block_index)` 不得超出 `block_palette` 长度；调色板每项必须有 `name: TAG_String`、`states: TAG_Compound`，状态的键为 `str`、值为 `TAG_String/TAG_Byte/TAG_Int`；`block_nbt` 的键必须为 `int`、值为 `TAG_Compound`。**不校验**实体 NBT，也不拒绝负索引（`max` 只检查上界）；空结构时 `max()` 会抛 `ValueError`（`mcstructure.py:50-70`） |
| `from_buffer(buffer)` | 接受路径、流或 `nbt.TAG_Compound`；V1 读取小端 NBT，按下方 §5.2 取字段。不检查 `format_version` |
| `save_as(buffer)` | 写出 V1 结构；不调用 `error_check`；写入 `format_version=1`、`structure_world_origin`、`structure/entities` 等 |

V2 复用了 V1 的全部属性与方法，只覆盖 `from_buffer` / `save_as`。

### 5.2 V1 NBT 布局（代码读取/写入的字段）

| 路径 | 写入类型 | 读取要求 | 说明 |
| --- | --- | --- | --- |
| `format_version` | `TAG_Int(1)` | 不读取 | 仅写入 |
| `size` | `TAG_List`（元素 `TAG_Int`） | 必需 | 直接赋给 `size` |
| `structure_world_origin` | `TAG_List`（元素 `TAG_Int`） | 可选 | 缺失时保留默认 `[0,0,0]` |
| `structure/block_indices[0]` | `TAG_List`（元素 `TAG_Int`） | 必需 | 方块索引，长度应为体积 |
| `structure/block_indices[1]` | `TAG_List`（元素 `TAG_Int`） | 必需 | 包含方块索引，长度应为体积 |
| `structure/entities` | `TAG_List`（元素 `TAG_Compound`） | 可选 | 原样存入 `entity_nbt` |
| `structure/palette/default/block_palette` | `TAG_List`（元素 `TAG_Compound`） | 必需 | 每项为 `{name, states}` |
| `structure/palette/default/block_position_data` | `TAG_Compound` | 必需 | 键为位置索引字符串，值为方块位置数据复合标签；代码把键 `int()` 后存入 `block_nbt` |

`from_buffer` 的读取顺序见 `mcstructure.py:73-89`；`save_as` 始终写出 `StructureNBT['structure']['entities']`、`palette['default']['block_palette']`、`block_position_data` 三个容器（即使为空），并调用 `nbt.write_to_nbt_file(_file, StructureNBT, byteorder="little")` 写出普通小端 NBT（`mcstructure.py:91-118`）。对象层在这里不校验数组长度与索引范围。

### 5.3 V2 NBT 布局

V2 顶层字段（`mcstructure.py:145-179`）：

| 路径 | 写入类型 | 读取时 | 说明 |
| --- | --- | --- | --- |
| `format_version` | `TAG_Int(2)` | 不校验版本 | — |
| `compression` | `TAG_Int(1)` | `compression` 缺失按 0 处理 | 0 或 1 |
| `size` | `TAG_List(TAG_Int)` | 必需 | 同 V1 |
| `structure_world_origin` | `TAG_List(TAG_Int)` | 可选 | 同 V1 |
| `structure` | `TAG_ByteArray`（zlib 压缩的内层 NBT 字节） | 必需 | `compression==0` 时直接取字节；否则 `zlib.decompress(memoryview(...))`，再以 `byteorder="little"` 解析内层 NBT |

内层 NBT 根字段：`block_indices`（元素为 `TAG_IntArray`）、`entities`（可选）、`palette/default/block_palette`、`palette/default/block_position_data`（`mcstructure.py:133-141`）。V2 读取时如果 `block_indices` 只有一项，`contain_index` 会被填成 `array.array("b", b"\x00") * 体积`，即全 0（见 §9.4）。V2 的 `save_as` 始终写入两个 `TAG_IntArray`、`compression=1`，内层 NBT 用小端编码后用 zlib 压缩，再写外层小端 NBT。

### 5.4 `Codecs.MCSTRUCTURE_*` 如何转换

- `verify`：`MCSTRUCTURE_V1` 在 `DataType == "nbt"` 时要求 `format_version`（默认 1）等于 1 且同时存在 `size` 与 `structure`；`MCSTRUCTURE_V2` 要求版本等于 2（`codec.py:355-393`）。
- `MCSTRUCTURE_V1.decode`：读入 `Mcstructure`（V2 时为 `Mcstructure_V2`）后把 `size`、`origin` 原样复制；`contain_index` 只保留 `j >= 0` 的项并转成 `{位置: 方块索引}` 字典；`entity_nbt` 原样复制；对每个 `block_nbt` 项取出 `block_entity_data`；把 NBT 调色板转成 `Block` 列表：缺失 `name` 时用 `"minecraft:info_update2"`，`TAG_Byte` 状态转 `bool`，其余用 `.value`；找不到空气时在列表末尾追加 `Block("air")`；把 `block_index` 中的 `-1` 替换为空气索引并转成 `array("H")`；最后设置 `block_palette`。`contain_index` 的字典和 `block_palette` 的初始值处理见 `codec.py:306-335`。
- `encode`：体积超过 `2147483647` 时抛 `MemoryError`；把 `block_index` 转成 `array("i")`，`contain_index` 先以 `-1` 填满（`array("i", b"\xff\xff\xff\xff") * 长度`）再叠加字典；调色板用 `Block.to_nbt()` 生成 NBT；`block_nbt` 重新包成 `{"block_entity_data": 原值}`；V1/V2 分别实例化对应类再 `save_as`（`codec.py:337-394`）。
- 两个 Codec 的 `verify` 都要求 `"size"` 与 `"structure"` 存在；`MCSTRUCTURE = MCSTRUCTURE_V1`（`codec.py:395`）。

用法示例：

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCStructureManage.StructureMCS import Mcstructure, Mcstructure_V2

mcs = Mcstructure.from_buffer("samples/demo.mcstructure")
mcs.error_check()
print(mcs.size, len(mcs.block_palette), len(mcs.block_index))

# 对象层可以直接写回 V1
mcs.save_as("samples/copy_v1.mcstructure")

# 通用结构读取与导出（自动探测按 format_version 区分 V1/V2）
common = CommonStructure.from_buffer("samples/demo.mcstructure")
common.save_as("samples/out_v2.mcstructure", Codecs.MCSTRUCTURE_V2)

# 指定版本读取 V2
mcs2 = Mcstructure_V2.from_buffer("samples/demo_v2.mcstructure")
print(mcs2.size, mcs2.origin)
```

注意：`CommonStructure.save_as` 的 `IgnoreAir` 参数在 mcstructure 编码中不生效（`structure.py:95-100` 的说明），空气方块会按调色板原样写出。

## 6. schem 与 schematic 格式

### 6.1 `Schem_V1` / `Schem_V2` / `Schem_V3`

三者都管理大端 gzip 压缩的 `.schem` NBT，*按 yzx 顺序*储存（x 坐标变化最快，类文档说明见 `StructureSCHEM/schem.py:8-22`），属性相同：

| 属性 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `size` | `array.array("i")` | `[0, 0, 0]` | (Width, Height, Length) |
| `block_index` | `array.array("B")` | 空 | 按 yzx 顺序的调色板索引，长度应为体积 |
| `block_palette` | `Dict[int, str]` | `{}` | 调色板索引 → 方块名。读取时由 `Palette` 的 `TAG_Compound` 反转为 `{索引: 名称}` |
| `block_nbt` | `TypeCheckList`（元素 `nbt.TAG_Compound`） | 空 | 读取时原样保存 `BlockEntities` 列表 |

注：表中的 `array('B')` 是构造时的初始类型；`from_buffer` 会用 NBT `TAG_ByteArray` 的值对象整体替换 `block_index`（该数组通常为 `array('b')`），读入后的 typecode 以文件为准。

版本差异：

| 类 | NBT 顶层结构 | 调色板/数据位置 | 读取的方块实体 | `Codecs` 的 verify 条件 |
| --- | --- | --- | --- | --- |
| `Schem_V1` | `Width/Height/Length` 直接在根，`BlockData`、`Palette` 也在根 | 根 `BlockData`（`TAG_ByteArray`）、根 `Palette`（`TAG_Compound`，名称→`TAG_Int`） | 根 `BlockEntities`（可选） | `nbt` 且根含 `Version`、`Width`、`Height`、`Length`、`BlockData`、`Palette` |
| `Schem_V2` | 根含 `Version`、`Width`、`Height`、`Length`、`Blocks` 复合标签 | `Blocks/Data`、`Blocks/Palette` | `Blocks/BlockEntities`（可选） | `nbt` 且根含 `Version`、`Width`、`Height`、`Length`、`Blocks` |
| `Schem_V3` | 根含 `Schematic` 复合标签，内部才是指定字段 | `Schematic/Blocks/Data`、`Schematic/Blocks/Palette` | `Schematic/Blocks/BlockEntities`（可选） | `nbt` 且根含 `Schematic`，其内部含 `Version`、`Width`、`Height`、`Length`、`Blocks` |

读取方法（`schem.py:46-59、109-122、165-179`）：

- 均可用路径、流或 `nbt.TAG_Compound`；先以 `byteorder="big", zip_mode="gzip"` 读入 NBT。
- 尺寸取 `Width/Height/Length` 的 `TAG_Short` 值；`block_index` 取 `array.array` 字节数组；调色板按 `Palette.items()` 中 `(名称键, TAG_Int 值)` 反向构造 `{id: 名称}`；`block_nbt` 只取 `BlockEntities` 列表（缺失不报错）。
- `error_check()` 只检查 `size` 长度为 3、`block_index` 长度等于体积（`schem.py:40-43`）。
- `save_as()` 永远抛出 `RuntimeError("该格式无法写回为二进制流对象")`，其后的写回代码不可达（`schem.py:61-63`）；`Schem_V2`/`Schem_V3` 继承该方法。

`Codecs.SCHEM_V1/V2/V3` 只支持解码：`decode` 分别调用对应格式对象的 `from_buffer`，再走 `SCHEM_V1.operation_structure`（`codec.py:460-549`）：用 `MCBELab.JE_Transfor_BE_Block` 把 Java 方块名转换为基岩 `Block`，调色板索引数组交由 `C_API.codecs_parser_schem` 解析，`InsertWater`/`GetWaterTag` 处理含水，最后生成 `block_nbt`。`encode` 直接抛 `RuntimeError(f"{Writer} 并不支持序列化数据对象")`。想要写入 `.schem` 需要另行实现编码器或直接使用其他格式。

用法示例（只读）：

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCStructureManage.StructureSCHEM import Schem_V2, Schematic

schem = Schem_V2.from_buffer("samples/demo.schem")
print(schem.size, len(schem.block_index), len(schem.block_palette))
# schem.save_as("samples/copy.schem")  # RuntimeError

common = CommonStructure.from_buffer("samples/demo.schem", Codecs.SCHEM_V2)
# common.save_as(..., Codecs.SCHEM_V2)  # 同样不支持写出
```

### 6.2 `Schematic`

`Schematic` 管理大端 gzip 压缩的 `.schematic`（旧数字 ID 格式），只支持 0–255 数字 ID 的方块；编码器遇到不在 `Block_to_RuntimeID` 中的方块会跳过（类文档，`schematic.py:56-75`；Codec 行为见 `codec.py:452`）。

| 属性 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `size` | `array.array("i")` | `[0, 0, 0]` | Width/Height/Length |
| `origin` | `array.array("i")` | `[0, 0, 0]` | `WEOriginX/Y/Z`，缺失保持 0 |
| `offset` | `array.array("i")` | `[0, 0, 0]` | `WEOffsetX/Y/Z`，缺失保持 0 |
| `block_index` | `array.array("B")` | 空 | 方块数字 ID，按 yzx 顺序 |
| `block_data` | `array.array("b")` | 空 | 方块数据值，按 yzx 顺序 |
| `entity_nbt` | `TypeCheckList`（`TAG_Compound`） | 空 | `Entities` 列表 |
| `block_nbt` | `TypeCheckList`（`TAG_Compound`） | 空 | `TileEntities` 列表 |

注：与 `Schem_V1~V3` 一样，`from_buffer` 会把 `block_index`、`block_data` 替换为 NBT `TAG_ByteArray` 的 `array` 值对象（通常为 `array('b')`）。

方法与 NBT 字段：

- `from_buffer`：接受路径、流、`TAG_Compound`；以大端 gzip 读入；读取 `Width`、`Height`、`Length`、可选的 `WEOriginX/Y/Z`、`WEOffsetX/Y/Z`、`Blocks`（`TAG_ByteArray`）、`Data`（`TAG_ByteArray`）、`Entities`、`TileEntities`（`schematic.py:103-123`）。
- `error_check`：只检查 `size`/`origin` 长度为 3、`block_index` 长度等于体积；不检查 `block_data` 长度（`schematic.py:96-100`）。
- `save_as`：写出 `Width/Height/Length`（`TAG_Short`）、`WEOriginX/Y/Z`、`WEOffsetX/Y/Z`（`TAG_Int`）、`Materials="Alpha"`、`Blocks`、`Data`、`Entities`、`TileEntities`，以大端 gzip 写回（`schematic.py:125-151`）。`DataVersion`、调色板、`Materials` 旧值等元数据不会保留。
- `Codecs.SCHEMATIC`：`verify` 要求 `nbt` 且同时含 `Width`、`Height`、`Length`、`Blocks`、`Data`；`decode` 调用 `Schematic.from_buffer` 后经 `C_API.codecs_parser_schematic` 转换；**`encode` 永远抛 `RuntimeError`**（`codec.py:397-458`）。因此虽然 `Schematic.save_as` 能用，但通过 `CommonStructure.save_as` 写 `.schematic` 不行。

两张模块级映射表在 `StructureSCHEM/schematic.py:7-52`，由 `StructureSCHEM/__init__.py` 导出：

| 变量 | 类型 | 说明 |
| --- | --- | --- |
| `RuntimeID_to_Block` | `List[str]`，长度 256 | 数字 ID 0–255 → 带 `minecraft:` 前缀的方块名。列表中有 4 个 `air`（索引 0、36、253、254）和 2 个 `acacia_fence_gate`（索引 187、192），末项 `structure_block` 在索引 255 |
| `Block_to_RuntimeID` | `Dict[str, int]` | 由上面的列表反向构造：先排除所有 `air` 再设置 `"minecraft:air" -> 0`；重复名称取较靠后的索引 |

用法示例：

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCStructureManage.StructureSCHEM import Schematic

# 读取旧版 .schematic，转换成 CommonStructure
common = CommonStructure.from_buffer("samples/old.schematic", Codecs.SCHEMATIC)

# 对象层支持写回（但 Codec 层不支持）
sch = Schematic.from_buffer("samples/old.schematic")
print(list(sch.size), list(sch.origin), list(sch.offset))
sch.save_as("samples/copy.schematic")
```

## 7. StructureRUNAWAY 格式族

`StructureRUNAWAY` 的类均处理第三方结构文件，普遍没有固定文件头，自动探测完全依赖 JSON 根结构（或二进制/ZLIB 特征）。下面先总述，再按系列展开。注意：

- 这些格式对象之间没有统一基类，字段命名和版本差异很大；多数的 `from_buffer` 支持 `list`/`dict` 直接传入，但根应是数组还是对象取决于格式。
- 大多数类提供 `get_volume()` 与 `error_check()`，但并非全部（如 `GangBan_V5` 使用 `size` 而无 `get_volume`）。
- 坐标约定因系列而异：RunAway、KBDX、FuHong V1 的坐标字段是直接数值；MianYang、GangBan V3~V7、FuHong V3~V6 等按区块保存相对坐标，`get_volume`/Codec 再结合区块起点计算。是否把 `CommonStructure.origin` 加到写回坐标上取决于具体 Codec：MianYang V1~V3、GangBan V1~V4、QingXu 使用 origin；RunAway、KBDX、GangBan V5~V7、FuHong V3/V4/V6 不使用 origin，直接写局部/相对坐标。具体以各小节为准。

各系列文件形态：

| 系列 | 格式对象 | 根结构 / 二进制形态 | 压缩 | 编解码器 |
| --- | --- | --- | --- | --- |
| RunAway | `RunAway` | JSON 数组：`[{name, aux?, x, y, z}, ...]` | 无 | `RUNAWAY` |
| KBDX | `Kbdx` | 4 字节小端方块数 + 每项 20 字节 `<iiiII` + JSON | 无 | `KBDX` |
| MianYang | `MianYang_V1/V2/V3` | JSON 对象：`chunkedBlocks`、`namespaces`、`totalBlocks`/`totB`，V2/V3 可有 `entities` | V3 为 zlib | `MIANYANG_V1/2/3` |
| GangBan | `GangBan_V1~V7` | JSON 数组的 7 种布局 | V7 为 zlib | `GANGBAN_V1~V7` |
| FuHong | `FuHong_V1/V2/V3/V4/V6` | V1 JSON 数组；V2/V3/V6 JSON 对象；V4 加密压缩 | V4 为 zlib + 加密 | `FUHONG_V1/2/3/4/6` |
| QingXu | `QingXu_V1` | JSON 对象，值为嵌套 JSON 字符串 | 无 | `QINGXU_V1` |
| TimeBuilder | `TimeBuilder_V1` | JSON 对象：`version: "TimeBuilder"`、`block` 列表 | 无 | `TIMEBUILDER_V1` |

### 7.1 RunAway 与 KBDX

#### `RunAway`

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `blocks` | `TypeCheckList`（元素 `dict`） | 空 | 每项 `{name, aux?, x, y, z}`；`aux` 可省略，`error_check` 会补 0 |

- `from_buffer`：路径、bytes、流或 `list`；JSON 根应为数组。`save_as` 写出紧凑 JSON 数组（`separators=(',', ':')`），要求文本流。
- `get_volume`：遍历每个方块的 `x/y/z` 求最小/最大（数组为空会抛出空序列错误）。
- `error_check`：逐项校验 `name` 为 `str`、`aux` 为 `int`、`x/y/z` 为 `int`，并把缺省的 `aux` 写回为 0；`save_as` 不调用 `error_check`。
- `Codecs.RUNAWAY` 解码时对每个方块调用 `MCBELab.RunawayDataValueTransforBlock(name, aux)` 得到基岩方块名与状态；编码时用 `block_palette` 的 `name`、`dataValue[1]` 和局部坐标生成 `{name, aux, x, y, z}`。没有 `origin` 字段。

#### `Kbdx`

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `blocks` | `TypeCheckList`（元素 `tuple`） | 空 | 每项 `(x, y, z, index, data)`，读写为 `<iiiII`（20 字节） |
| `block_palette` | `dict` | `{}` | 从 JSON 剩余字段读入；**实际语义是方块名 → 索引**（`str -> int`） |
| `block_nbt` | `TypeCheckList`（元素 `dict`） | 空 | 从 JSON 的 `BlockEntityData` 列表读入 |

- 文件读取：`from_buffer` 读前 4 字节小端得到 `block_count`，用 `struct.Struct("<iiiII").iter_unpack` 逐项读取 20 字节记录，再把剩余部分交给 `json.load`；取出 `BlockEntityData` 作为 `block_nbt`，其余 JSON 键值写入 `block_palette`（`classic.py:142-163`）。
- 文件写出：`save_as` 写 4 字节小端计数、每项 20 字节打包记录，再写 `{"BlockEntityData": [...], <方块名>: <索引>, ...}` 的 UTF-8 JSON（`classic.py:165-181`）。
- `get_volume` 从前三项求包围盒；`error_check` 检查每项长度和前三项为 `int`、`index > 0`，并且**按 `int -> str` 校验 `block_palette`**（与类实际使用的 `str -> int` 相反，见 §9.5）。
- `Codecs.KBDX` 解码时反转调色板为 `{索引: 名称}`，用 `block[3]` 取方块名、`block[4]` 取数据值，位置减去 `PosStart`；对 `block_nbt` 中 `id` 以 `command_block` 结尾的项构造命令方块 NBT。编码时把 `Block.runawayID` → 索引写入 `block_palette`，写出方块的 5 元组和命令方块 NBT 字典。`save_as` 不调用 `error_check`。

### 7.2 MianYang 系列

共同属性：

| 属性 | 类型 | 出现版本 | 说明 |
| --- | --- | --- | --- |
| `chunks` | `TypeCheckList`（元素 `dict`） | V1/V2/V3 | 区块列表；每项 `{startX, startZ, blocks}` |
| `block_palette` | `TypeCheckList`（元素 `str`） | V1/V2/V3 | `namespaces` 列表 |
| `entities` | `TypeCheckList`（元素 `list`） | V2/V3 | 每项 `[x, y, z, CustomName, identifier]`（Codec 编码顺序，解码取 `entity[4]` 作为 identifier、`entity[3]` 作为名称） |

方块 token：`[方块索引, 数据值, x, y, z, JsonStr?]`（`mianyang.py:24`）。区块坐标：`x`/`z` 是相对 `startX`/`startZ` 的偏移，`y` 为绝对坐标；`get_volume` 用 `(startX + x, y, startZ + z)` 求包围盒。可选的 `JsonStr` 是 JSON 字符串，含 `blockNBT` 与 `blockCompleteNBT`（SNBT 的 URL 编码），命令方块/容器/告示牌等 NBT 信息由 Codec 解析。

版本差异：

| 类 | JSON 顶层字段 | `save_as` 输出 | 压缩 | 备注 |
| --- | --- | --- | --- | --- |
| `MianYang_V1` | `chunkedBlocks`、`namespaces`、`totalBlocks` | 同名三字段 | 无 | 缺少 `chunkedBlocks`/`namespaces` 时抛 `FormatError` |
| `MianYang_V2` | 在 V1 基础上读 `entities`（可选）；保存写 `totB` | `chunkedBlocks`、`namespaces`、`totB`、`entities` | 无 | `error_check` 先验证 `entities` 再调用父类 |
| `MianYang_V3` | 同 V2，但整个 JSON 经 zlib 压缩 | 同 V2 字段，zlib 压缩字节 | zlib | `save_as` 要求 `BufferedIOBase` |

- `MianYang_V1.save_as` 通过 `self.error_check()` 计算并写入 `totalBlocks`；`MianYang_V2/V3` 的 `save_as` 同样会调用 `error_check` 并写入 `totB`。V1/V2 只接受文本流，V3 只接受二进制流（`mianyang.py:80-110、144-175、209-241`）。
- `error_check` 返回区块方块总数；V1 校验每个 token 长度、前 5 项整数、可选第 6 项为可解析的 JSON 字符串；V2/V3 额外校验实体 5 元组。
- `Codecs.MIANYANG_V1` 的 `verify` 检查 `totalBlocks`，`MIANYANG_V2` 检查 `totB`，`MIANYANG_V3` 检查 `bytes` 类型下 zlib 解压后的 JSON。三者的 `decode` 都用 `get_volume()` 建立 `CommonStructure`；V2/V3 额外处理实体，V2/V3 对 NBT 负载区分命令方块、容器与普通方块，V1 只按命令方块方式处理。

用法示例：

```python
from package.MCStructureManage import CommonStructure, Codecs
from package.MCStructureManage.StructureRUNAWAY import MianYang_V1

my = MianYang_V1.from_buffer({
    "chunkedBlocks": [],
    "namespaces": [],
    "totalBlocks": 0,
})
print(my.error_check())          # 0

# V3 可自动探测；也可显式指定解码器
common = CommonStructure.from_buffer("samples/mianyang_v3.bin", Codecs.MIANYANG_V3)
```

### 7.3 GangBan 系列

`gangban.py` 提供 V1–V7 七种 JSON 形态，版本差异主要体现在根列表布局、调色板形式、块数据压缩方式。先看属性对照：

| 类 | 主要属性（类型 / 默认） | 区块或方块表示 | 坐标 / 体积 |
| --- | --- | --- | --- |
| `GangBan_V1` | `size`、`origin`（`array("i", [0,0,0])`）；`blocks`（`TypeCheckList`，元素 `dict`）；`block_palette`（`TypeCheckList[str]`） | 根 `[blocks..., {"start":[x,y,z], "end":[...]}, {"list":[...]}]`；方块 `{id, aux?, p:[x,y,z], cmds?}` | `from_buffer` 用 `start/end` 推算尺寸与 origin，end 为闭区间；`save_as` 按 `origin + size - 1` 生成 end。无 `get_volume` |
| `GangBan_V2` | `blocks`、`block_palette`；无 `size/origin` | 根 `[blocks..., {"list":[...]}]`；方块同 V1 | `get_volume` 从 `p` 求包围盒；`save_as` 不写范围 |
| `GangBan_V3` | `chunks`（`TypeCheckList[dict]`）；`block_palette`（`Dict[int, str]`） | 根 `[INFO1, palette字符串, chunk...]`，调色板为 `"[id]name[id]"` 字符串；chunk 见下 | `get_volume` 用 `grids.x + data[2]`、`data[3]`、`grids.z + data[4]` |
| `GangBan_V4` | 继承 V3，但 `block_palette` 改为 `TypeCheckList[str]` | 根 `[INFO2, [名称...], chunk...]`；chunk 与 V3 相同 | 同 V3 |
| `GangBan_V5` | `size`（`array("i")`）；`blocks` 类型受检（`list/int/dict`）；`block_palette`（`TypeCheckList[str]`） | 根 `[扁平 token..., {"ep":[size-1...]}, palette列表]`；6 个整数 token + 按类型附加的 NBT 负载 | `size = [ep[i] + 1]`；无 `get_volume` |
| `GangBan_V6` | `size`（默认 `None`，可赋 `array`）；`blocks`、`entities`、`block_palette` | 根 `[实体..., 方块..., palette列表]`；方块 `[dx,dy,dz,a,b,可选负载]`；实体 5 元组 | `get_volume` 累加方块前 3 项求包围盒；`save_as` **不写范围对象** |
| `GangBan_V7` | 继承 V6 | zlib 压缩的 V6 JSON | 同 V6 |

具体版式要点：

- **V1/V2 方块与命令**：`id` 是 `block_palette` 索引；`aux` 默认 0；`p` 为 `[x,y,z]`。`cmds` 若存在，`error_check` 要求 `mode`（`Repeating`/`Chain`/`Tick`）、`condition`（bool）、`cmd`（str），`on` 可缺省为 False，并补 `last`、`name`、`tick`、`should`、`auto` 的默认值（`gangban.py:63-90、158-183`）。Codec 解码时用 `RunawayDataValueTransforBlock(id, aux)`，编码时写 `block.dataValue[1]` 并写 `cmds`。
- **V3/V4**：chunk 为 `{id, grids:{x,z,x1,z1}, data:[...]}`，其中 `data` 每项前 5 项为整数 `[调色板索引, 数据值, 局部x, y, 局部z]`；第 6 项可以是 `"nbt"` 并跟第 7 项 SNBT 字符串，也有编码器会额外写入一条 `"nbt2"`（方块自身状态 SNBT）的记录。块的绝对坐标由 `grids.x/grids.z` 加局部 x/z 得到。V3 的 `block_palette` 从 `"[id]name[id]"` 字符串经正则解析，V4 直接是名称数组。`error_check` 返回方块总数并检查 token 长度/类型及 NBT 标记（`gangban.py:274-296`）。
- **V5**：`blocks` 是一维扁平列表，编码器的 token 为 6 个整数 `[类型, x, y, z, a, b]`。Codec 的约定是：类型 0/3 为普通方块（`a`=调色板索引、`b`=数据值），类型 1 为命令方块（`a`=数据值、`b`=0/1/2 对应脉冲/重复/连锁），类型 4 为容器（`a`/`b` 仍为调色板索引/数据值）；类型 1 与 4 在 6 个整数之后各有一个负载：命令方块为 `{auto, condition, cmd, name, delay}` 字典，容器为物品列表（每项 `{ns, aux, num, slot}`）。`save_as` 在末尾追加 `{"ep":[size-1...]}` 和调色板列表；`from_buffer` 反向弹出这两项并令 `size = ep + 1`（`gangban.py:492-526`）。
- **V6**：根为实体列表 + 方块列表 + 调色板列表；方块前 3 项是相对上一个方块的前缀和（`dx, dy, dz`），第 4/5 项为调色板索引/数据值（命令方块则是数据值/模式），附加的第 6 项为物品列表或命令字典。实体每项 `[x, y, z, 名称, identifier]`。`get_volume` 累加前三个坐标分量（不含实体）求包围盒。
- **V7**：读写都在 V6 JSON 外包一层 zlib（`gangban.py:662-698`）。

`GangBan_V1/V2/V5/V6` 的 `from_buffer` 在传入 Python `list` 时会直接 `pop()` 根列表末尾元素（V1/V5/V6 两项，V2 一项），因此调用方传入的列表会被清空一部分（见 §9.7）。各版本的 `Codecs` 检测条件见 §8。

使用示例（直接读 V6 对象）：

```python
from package.MCStructureManage.StructureRUNAWAY import GangBan_V6

raw = [
    [1.0, 2.0, 3.0, "stone", "minecraft:item"],  # 实体：x, y, z, 名称, identifier（示意）
    [2, 3, 4, 0, 0],                              # 方块：dx, dy, dz, 调色板索引, 数据值
    {"ep": [4, 4, 4]},                             # 范围对象（当前实现会弹出但不赋 size）
    ["minecraft:stone"],                           # 调色板
]
gb = GangBan_V6.from_buffer(raw)
print(gb.block_palette, gb.blocks)
```

> 上面的示意仅列出代码读取的关键字段；真实文件由对应工具生成，`GangBan_V6.from_buffer` 会按末尾两项弹出调色板与“范围”对象，且范围对象中的 `ep` 不会被使用，见 §9.8。

### 7.4 FuHong 系列

| 类 | 根结构 / 属性 | 压缩/加密 | `from_buffer` 备注 | Codec 写回 |
| --- | --- | --- | --- | --- |
| `FuHong_V1` | JSON 数组；`blocks`（元素 `{name, aux?, x:[int], y:[int], z:[int]}`） | 无 | `get_volume` 取坐标数组首项；`error_check` 校验列表字段 | `FUHONG_V1`：`encode` 抛 `RuntimeError` |
| `FuHong_V2` | JSON 对象 `{Build_Info, FuHongBuild_FinalFormat:[{startX, startZ, block:[...]}]}`；`chunks` | 无 | `get_volume` 遍历带 `n` 的项并按 `x/y/z` 数组求包围盒；`save_as` 会生成随机种子/时间的 `Build_Info` | `FUHONG_V2`：`encode` 抛 `RuntimeError` |
| `FuHong_V3` | JSON 对象 `{Build_Info, FuHongBuild:[{startX, startZ, block:[...]}], BlocksList:[str], BlockCalculationPos, TimeUsed}`；`chunks`、`block_palette`、`block_calculation_pos` | 无 | 读取 `BlockCalculationPos`（缺省 False）；`save_as` 调用 `error_check` 并生成 `Build_Info` | 支持 |
| `FuHong_V4` | 同 V3 的 JSON 结构 | zlib 压缩 + `C_API.fuhong_v5_decrypt/encrypt` | 读取时先 `zlib.decompress` 再解密，交给 `FuHong_V3.from_buffer`；对象仍为 V3 字段 | 支持 |
| `FuHong_V6` | 类似 V3 的 JSON 对象，但 `Build_Info` 字段集不同 | 无 | `from_buffer` 委托 `FuHong_V3.from_buffer`；**没有**复制 `block_calculation_pos` | 支持 |

关键结构：

- V3 的 chunk 项为 `{startX, startZ, block:[...]}`。`block` 项由 `id` 的类型区分：`id` 为 `str` 表示实体 `[id, CustomName, x, y, z]`；为 `int` 表示方块 `[调色板索引, 数据值, [xs], [ys], [zs], 可选NBT负载列表]`。方块/实体的 x、z 相对 chunk 的 `startX`/`startZ`，y 为绝对坐标；`get_volume` 使用 `startX + posx`、`posy`、`startZ + posz`。
- `BlocksList` 是方块名称数组，Codec 解码时用 `block_palette[id]` 取名称；编码时把 `block_palette` 追加到 `BlocksList`。V3 的 `save_as` 会生成 `Build_Info`，并把 `BlockCalculationPos` 固定写成 `True`。
- `FuHong_V4` 的 `from_buffer` 对路径/bytes/流输入执行 `zlib.decompress(_file.read())` 后再调用 `C_API.fuhong_v5_decrypt`（`fuhong.py:381-397`）；`save_as` 则把 V3 JSON 加密、zlib 压缩后写出（`fuhong.py:399-411`）。项目更新说明指出当前 `FuHong_V4` 是原 FuHong_V5 的更名类（`z_SkyFeather.txt:83-85`）。
- `FuHong_V6` 的 `save_as` 写出的顶层键为 `FuHongBuild`、`BlocksList`、`toobtotalBlocks`、`BlockCalculationPos`、`TimeUsed`、`Build_Info`，其中 `Build_Info` 含 `Version: 20260221`、`UserName`、`ToolVersion` 等，**不含** `ConvertVersion`（`fuhong.py:439-473`）；这会影响自动探测，见 §9.2。
- 没有 `FuHong_V5` 格式对象类，`StructureRUNAWAY/__init__.py:17` 只导入 V1、V2、V3、V4、V6；`codec.py` 文档字符串仍写着 `FUHONG_V5`。

### 7.5 QingXu 与 TimeBuilder

#### `QingXu_V1`

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `chunks` | `TypeCheckList`（元素 `list`） | 空 | 每个 chunk 是方块字典列表，方块为 `{Name, X, Y, Z}` |

文件格式为 JSON 对象：`{"totalBlocks": N, "0": "<chunk json>", ...}`；每个 chunk 字符串解析后是 `{"totalPoints": M, "centerX": ..., "centerY": ..., "centerZ": ..., "0": "<block json>", ...}`（类文档与 `qingxu.py:60-104`）。`from_buffer` 检查 `totalBlocks`，按 `0..N-1` 取 chunk，按 `0..totalPoints-1` 取方块并 `json.loads`；`save_as` 反向生成嵌套字符串并计算每个 chunk 的坐标中点；`error_check` 校验每个方块 4 个字段的类型；`get_volume` 遍历所有方块。`Codecs.QINGXU_V1` 的编码用 `block.runawayID` 写入 `Name`，解码只按 `Name` 构造 `Block`（没有数据值/状态字段的转换）。

#### `TimeBuilder_V1`

| 属性 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `blocks` | `TypeCheckList`（元素 `dict`） | 空 | 每项 `{name, aux, pos: [[x,y,z], ...]}`；本实现的编码器会把同一方块类型的坐标合并到一项 |

文件为 JSON 对象 `{"version": "TimeBuilder", "block": [...]}`。`from_buffer` 仅校验收到的 `version` 是否为 `"TimeBuilder"`；`error_check` 校验每项 `name`、`aux`、`pos` 及坐标三元组；`save_as` 先 `error_check` 再写回；`get_volume` 遍历 `blocks` 中所有 `pos` 求包围盒。`Codecs.TIMEBUILDER_V1` 解码时以 `block_palette = [air] + blocks` 构造调色板，位置按 `PosStart` 归零后写入；编码时按调色板生成 `blocks` 项，再按 `block_index` 往每项 `pos` 追加位置（`IgnoreAir=True` 时移除空气项）。

`TimeBuilder_V1.get_volume` 的最小值初值是 `[0, 0, 0]`，因此对全部为正的坐标会把最小值钳到 0（见 §9.10）。

跑路系列的通用用法（需要真实样本文件；示例未运行验证）：

```python
from package.MCStructureManage import CommonStructure, Codecs

# 对已知格式直接指定解码器，顺带跳过探测阶段的候选 verify
common = CommonStructure.from_buffer("samples/fuhong_v4.bin", Codecs.FUHONG_V4)
common.save_as("samples/out.json", Codecs.RUNAWAY)   # JSON 文本流路径
common.save_as("samples/out.kbdx", Codecs.KBDX)      # 二进制路径
```

## 8. 编解码器注册、探测与格式对象对照

### 8.1 编解码器清单（按 `SupportCodecs` 顺序）

`codec.py:2610-2615`：

```text
BDX, MCSTRUCTURE(=MCSTRUCTURE_V1), MCSTRUCTURE_V2, SCHEMATIC, RUNAWAY, KBDX,
MIANYANG_V1, MIANYANG_V2, MIANYANG_V3,
GANGBAN_V1, GANGBAN_V2, GANGBAN_V3, GANGBAN_V4, GANGBAN_V5, GANGBAN_V6, GANGBAN_V7,
FUHONG_V1, FUHONG_V2, FUHONG_V3, FUHONG_V4, FUHONG_V6,
QINGXU_V1, TIMEBUILDER_V1, SCHEM_V1, SCHEM_V2, SCHEM_V3,
LITEMATIC_V1, JAVASTRUCTURE
```

- `MCSTRUCTURE` 是 `MCSTRUCTURE_V1` 的别名（`codec.py:395`）；`MCSTRUCTURE_V2` 继承 V1 的 `decode` 流程，仅替换格式对象与 `verify`。
- `LITEMATIC_V1`、`JAVASTRUCTURE` 已在 `codec.py` 中实现并注册，但没有本文件夹内的格式对象，本文不展开。
- `FunctionCommand`、`TextCommand` 是纯编码器，不参与 `SupportCodecs`，`verify` 恒 False（`codec.py:2451-2606`）。
- 自定义编解码器通过 `registerCodecs(CodecsType)` 追加到 `SupportCodecs`；要求 `Codecs.CodecsBase` 在其 MRO 中（`codec.py:2617-2621`）。

### 8.2 `verify` 条件一览

| Codec | 需要的 `DataType` | 判定条件（摘要） |
| --- | --- | --- |
| `BDX` | `"bytes"` | 前 3 字节为 `BD@`，brotli 解压后前 4 字节为 `BDX\0` |
| `MCSTRUCTURE_V1` / `MCSTRUCTURE` | `"nbt"` | `format_version`（默认 1）为 1，且 `size`、`structure` 存在 |
| `MCSTRUCTURE_V2` | `"nbt"` | `format_version` 为 2，且 `size`、`structure` 存在 |
| `SCHEMATIC` | `"nbt"` | `Width`、`Height`、`Length`、`Blocks`、`Data` 存在 |
| `SCHEM_V1` | `"nbt"` | `Version`、`Width`、`Height`、`Length`、`BlockData`、`Palette` 存在 |
| `SCHEM_V2` | `"nbt"` | `Version`、`Width`、`Height`、`Length`、`Blocks` 存在 |
| `SCHEM_V3` | `"nbt"` | 存在 `Schematic`，其内含 `Version`、`Width`、`Height`、`Length`、`Blocks` |
| `RUNAWAY` | `"json"` | 根为数组，前 10 项均为 dict，首项有 `name` 且 `x` 为 int |
| `KBDX` | `"bytes"` | 读取前 4 字节计数后跳过 `20 * count` 字节，其余可解析为 JSON |
| `MIANYANG_V1` | `"json"` | dict，含 `chunkedBlocks`、`namespaces`、`totalBlocks` |
| `MIANYANG_V2` | `"json"` | dict，含 `chunkedBlocks`、`namespaces`、`totB` |
| `MIANYANG_V3` | `"bytes"` | zlib 解压后 JSON dict，含 `chunkedBlocks`、`namespaces`、`totB` |
| `GANGBAN_V1` | `"json"` | 数组，末项 dict 含 `list`，倒数第二项 dict 含 `start`、`end` |
| `GANGBAN_V2` | `"json"` | 数组，末项 dict 含 `list`，首项 dict 含 `p`、`id` |
| `GANGBAN_V3` | `"json"` | 数组，首项 dict 含 `name`，第二项为 `str` |
| `GANGBAN_V4` | `"json"` | 数组，首项 dict 含 `name`，第二项为非空列表且首元素为 `str` |
| `GANGBAN_V5` | `"json"` | 数组且长度 ≥3，首项为 int、末项为 list、倒数第二项 dict 含 `ep` |
| `GANGBAN_V6` | `"json"` | 数组且长度 ≥3，首项为 list、倒数第二项为 list/dict、末项为 list |
| `GANGBAN_V7` | `"bytes"` | zlib 解压后为数组，满足 GANGBAN_V6 的形态（首 list、倒数第二 list/dict、末 list） |
| `FUHONG_V1` | `"json"` | 数组，首项 dict 含 `name`，`x` 为 list |
| `FUHONG_V2` | `"json"` | dict，`Build_Info` 为 dict，`FuHongBuild_FinalFormat` 为 list |
| `FUHONG_V3` | `"json"` | dict，`BlocksList` list、`FuHongBuild` list、`Build_Info` dict，且 `Build_Info.ConvertVersion`（默认 5）不等于 6 |
| `FUHONG_V4` | `"bytes"` | zlib 解压并调用 `C_API.fuhong_v5_decrypt` 后为 dict，含 `BlocksList`、`FuHongBuild` 列表 |
| `FUHONG_V6` | `"json"` | 同 V3 的字段，但要求 `Build_Info.ConvertVersion == 6` |
| `QINGXU_V1` | `"json"` | dict，含 `totalBlocks` 且键 `"0"` 的值为 str |
| `TIMEBUILDER_V1` | `"json"` | dict，`version == "TimeBuilder"` 且 `block` 为 list |
| `LITEMATIC_V1`（范围外） | `"nbt"` | `Version`、`Regions` 存在 |
| `JAVASTRUCTURE`（范围外） | `"nbt"` | `blocks`、`palette`、`size` 存在 |

### 8.3 自动探测流程要点

1. 读入对象为 str 路径时先 `open(..., "rb")`；bytes 转 `BytesIO`；必须是 `io.IOBase`，否则 `ValueError`。
2. NBT 探测顺序：`getStructureType` 为 `gzip/big` → `none/big` → `none/little`；`getStructureDataAndType` 为 `gzip/big` → `none/little` → `none/big`（顺序不同，结果类型相同）。任一成功即置 `data_type="nbt"`。
3. 否则尝试 `json.load(fp=_file)`（直接读根 JSON）。失败后还会尝试 `json.load(fp=zlib.decompress(_file.read()))`，但该调用传入的是 bytes 而不是文件对象，必然抛 `AttributeError` 并被吞掉（§9.1）；因此 zlib 压缩的 JSON 不会进入 `"json"` 分支，而是留在 `"bytes"` 分支，由对应 codec 的 `verify` 自行解压/解密识别。
4. 若三者都失败，保持 `data_type="bytes"`，`data` 仍是原始流；随后按 `SupportCodecs` 顺序调用 `verify`。`verify` 抛异常会被 `traceback.print_exc()` 并跳过。
5. 自动探测失败时，`CommonStructure.from_buffer` 抛 `TypeError(f"{Reader}是不支持解析的文件或数据")`（`package/MCStructureManage/structure.py:87-88`）。

自动探测的用法示例：

```python
from package.MCStructureManage import getStructureType, getStructureDataAndType

decoder = getStructureType("samples/demo.mcstructure")       # 例如 Codecs.MCSTRUCTURE
data, decoder2 = getStructureDataAndType("samples/demo.json") # data 为解析后的 NBT 标签/JSON 对象或原始流
```

