# python_nbt：Minecraft NBT 标签、SNBT 与 RootNBT

> 所属：`package/python_nbt/`；文档范围：`__init__.py`、`abc.py`、`tags.py`、`root.py`、`codec.py`、`snbt.py`、`builder.py`、`error.py`、`README.md`、`LICENSE`。
> 本文只做静态阅读整理，未修改任何源文件，也未运行项目代码；示例均为用法示例。相关文档：[MCBELab](MCBELab.md)、[MCStructureManage](MCStructureManage.md)、[MCBEWorld](MCBEWorld.md)。

## 1. 功能概述

`python_nbt` 是项目内的 Minecraft NBT（Named Binary Tag）数据层，提供标签对象模型、二进制 NBT 编解码、SNBT 文本编解码、`RootNBT` 根容器与 `NBT_Builder` 构造 DSL。它只依赖 Python 标准库（`struct`、`array`、`zlib`、`gzip`、`enum`、`typing`、`re`、`json`、`pathlib` 等），不依赖世界、LevelDB 或命令解析器，因此可以单独用于任意 NBT/SNBT 文件转换。

它的直接角色是“其它子包共用的数据表示”：

- `main_source/bedrock_edition/GameClass/__init__.py:1` 以 `nbt` 暴露本库。
- [MCBEWorld](MCBEWorld.md) 用 `read_from_nbt_file(..., byteorder="little")` / `write_to_nbt_file(...)` 读写玩家、地图、常加载区域等 NBT 数据（`package/MCBEWorld/__init__.py:19`）。
- [MCBELab](MCBELab.md) 用 `TAG_*` 构造方块实体/实体 NBT（`package/MCBELab/__init__.py:22`）。
- [MCStructureManage](MCStructureManage.md) 用本库读写 `.mcstructure`（小端、无压缩，`StructureMCS/mcstructure.py:76`）以及 `.schem`/`.schematic`（大端、gzip，`StructureSCHEM/schem.py:49`、`StructureSCHEM/schematic.py:106`）。

典型调用链：

```text
NBT 文件 → RootNBT.from_nbt / read_from_nbt_file
         → TAG_Compound / TAG_List 树 → 读取或修改 .value / 下标
         → RootNBT.to_nbt / write_to_nbt_file（可 gzip/zlib、little/big）
SNBT 文本 → TAG_*.from_snbt / RootNBT.from_snbt → 同样的 TAG 树 → to_snbt
代码数据 → NBT_Builder → *.build() → TAG 树 → 写入
```

测试方面，`unit_tests/test_06_nbt.py` 盯文件读写往返（gzip/无压缩、小端/大端、嵌套列表、中文），`unit_tests/test_12_nbt_tags.py` 覆盖各标签的 CRUD、类型推断、越界、字节序、SNBT、Builder 与 `RootNBT`。测试中体现的契约在本文对应小节引用。

## 2. 代码结构

### 2.1 文件一览

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 定义 `TAG` 枚举与 `TAGLIST` 注册表，按固定顺序导入并重新导出异常、标签类、`RootNBT`、六个读写函数、`NBT_Builder` |
| `abc.py` | 所有标签的抽象基类与混入（`TAG_Base`、`TAG_Base_End/Number/String/List/Compound/Array`）、数字/字符串元类缓存、`ARRAY_TYPECODE`、`buffer_is_readable`、`try_to_number` |
| `tags.py` | 具体标签实现：`TAG_End/Byte/Short/Int/Long/Float/Double/String/List/Compound/ByteArray/IntArray/LongArray` 及内部共享基类 `TAG_Number`、`TAG_Array` |
| `codec.py` | 数字 struct 打包/解包、tag 类型字节映射、长度前缀（无符号 16 位）、SNBT 键/字符串转义工具 |
| `snbt.py` | SNBT 词法正则、`Tokenizer` 生成器、`SnbtIO` 解析器、行列定位 `get_line` |
| `root.py` | `RootNBT` 容器、`parse_nbt/render_nbt`、`parse_snbt/render_snbt`、压缩/解压与文件校验、模块级 `read_from_*/write_to_*` 函数 |
| `builder.py` | `NBT_Builder`、键代理 `NBT_Builder_Proxy` 及各 `*_Builder_Node` 节点 |
| `error.py` | 异常类与 `throw_nbt_error`、`buffer_read` 辅助 |
| `README.md` | 库的简介与一段使用示例（与仓库实际导入路径/函数名存在差异，见第 5 节） |
| `LICENSE` | MIT License，版权 `Copyright (c) 2024 long-or` |

### 2.2 导入关系与注册顺序

```text
__init__.py
 ├─ 定义 TAG Enum、TAGLIST = {}
 ├─ import error.*
 ├─ import tags.* ──► abc ──► (部分初始化的 __init__: TAGLIST, TAG)
 │                    ├─► snbt ──► codec ──► TAG
 │                    └─► codec
 ├─ import root.* ──► tags / snbt / codec / TAGLIST
 ├─ import builder.NBT_Builder ──► tags
 └─ 填充 TAGLIST[TAG.xxx] = TAG_Xxx
```

- `TAG` 与 `TAGLIST` 必须在子模块导入前创建；`abc`、`tags`、`snbt`、`codec`、`root` 都依赖它们。直接 `import package.python_nbt` 会先执行包 `__init__`，正常使用无需关心此顺序。
- `TAGLIST` 是普通可变字典，映射 `TAG` 到标签类。解析二进制/SNBT 时大量通过 `TAGLIST[type]` 取类；运行期篡改会影响全局行为。
- 顶层没有 `__all__`，也不导出 `TAG_Base`（需从 `package.python_nbt.abc` 导入）；`BreakLoop` 需从 `package.python_nbt.error` 导入。

### 2.3 内部数据表示

| 类别 | 内部值 | 说明 |
| --- | --- | --- |
| 数字标签 | Python `int` / `float` 标量 | 不可变；构造由元类缓存；`value` 读取 |
| `TAG_String` | UTF-8 编码后的 `bytes` + 解码缓存 | 构造时可传 `str` 或 `bytes`；`get_value()` 返回 `str`（解码失败时返回原始 `bytes`） |
| `TAG_List`（元素为数字） | `array.array`，typecode 见 `ARRAY_TYPECODE` | `get_value()` 返回 `array`；迭代/索引时再包装为数字标签 |
| `TAG_List`（其它元素） | Python `list`，元素为标签对象 | 保持插入顺序 |
| `TAG_Compound` | 普通 `dict`（`str -> TAG_Base`） | 保持插入顺序 |
| `TAG_ByteArray/IntArray/LongArray` | `array.array("b"/"i"/"q")` | 通过 `.value` 可直接取得 `array` |
| `RootNBT` | `TAG_Compound`/`TAG_List` + 根名 `str` | 允许根标签为列表；根名默认为空 |

`array` 使用本机字节序，写二进制时由代码按 `mode` 调用 `byteswap()`（见 4.9 与第 5 节）。

### 2.4 二进制与文本的总体机制

- 二进制 NBT：`root.py` 的 `render_nbt()` 写出“根标签类型字节 + 2 字节根名长度 + 根名 + 负载”；复合标签按“类型字节、2 字节键长、键、值”重复并以 `0x00` 结束；列表为“1 字节元素类型 + 4 字节元素个数 + 元素”。数字用 `struct`，数组长度用 4 字节有符号 `INT`。
- SNBT：`snbt.py` 用一组正则 token（数字、带类型后缀的数值、双/单引号字符串、未加引号 key、符号、空白、注释）驱动 `SnbtIO`；标签类各自实现 `_from_snbtIO` 递归解析。输出时标签实现 `_to_snbt`（紧凑）与 `_to_snbt_format`（缩进）。
- 压缩由 `root.py` 的 `compress_file` / `decompress_buffer` 负责；模块级 `read_from_nbt_file` 默认不自动探测压缩，`RootNBT.from_nbt` 默认自动探测（第 5 节）。

### 2.5 二进制字段与 `codec.py`

`codec.py` 是二进制层的唯一转换点：

- tag 类型字节映射（`codec.py:23-37`）与 `TAG` 一一对应：`0x00` End、`0x01` Byte、`0x02` Short、`0x03` Int、`0x04` Long、`0x05` Float、`0x06` Double、`0x07` ByteArray、`0x08` String、`0x09` List、`0x0a` Compound、`0x0b` IntArray、`0x0c` LongArray。
- 数字格式由 `number_struct_formats` 保存，每个类型是 `(大端 Struct, 小端 Struct)`；`pack_data`/`unpack_data` 用 `[not mode]` 选择，因此 `mode=False` 取小端、`mode=True` 取大端（`codec.py:14-21`、`codec.py:66-118`）。`number_bytes_len` 给出各数字类型字节数：Byte 1、Short 2、Int 4、Long 8、Float 4、Double 8。
- 长度前缀用无符号 16 位：`length_bytes_formats = {False: Struct('<H'), True: Struct('>H')}`（`codec.py:58`）。列表/数组的元素个数用 4 字节有符号 `INT`（由 `pack_data(..., TAG.INT, mode)` 写入），区域长度为 4 字节。代码不校验名称/字符串是否超过 65535 字节，超出时 `struct.pack` 抛异常。
- 数组不经过数字 struct 逐元素编码，而是 `array.tobytes()` 整块写出；`mode=True` 时先就在地的 `array` 做 `byteswap()` 再写回（`tags.py:149-153`、`tags.py:467-477`）。该实现假定运行平台为小端（项目目标平台均如此）；本机字节序与 NBT 大端不一致由 `byteswap` 处理。
- 字符串长度前缀之外的编码：`TAG_String._from_bytesIO` 对以 `b"\x00\x00\x81"` 开头的字节会额外读取 2 字节，`to_bytes` 写长度时对同一前缀减 2（`tags.py:262-271`、`tags.py:295-298`）；这是代码中的特殊兼容分支（源码未注释用途），正常 UTF-8 字符串不触发。

`codec.py` 对外函数（均可被 `tags.py`/`snbt.py` 调用）：

| 函数 | 签名 | 返回值/行为 |
| --- | --- | --- |
| `pack_data` | `(data, data_type, mode=False)` | 数字/字符串 → `bytes`；不写入长度前缀；对 END/LIST/COMPOUND/数组类型抛 `TypeError`；不支持的数值类型或越界抛 `TypeError`/`ValueError`；带 `lru_cache` |
| `unpack_data` | `(data, data_type, mode=False)` | `bytes` → 数值或字符串；数字返回单元素 `tuple`（调用方取 `[0]`）；字符串解码失败时按 `errors='ignore'` 重试 |
| `bytes_to_tag_type` | `(data: bytes) -> TAG` | 查 `tag_type_bytes`；非法字节抛 `KeyError`（调用方通常捕获并转 `NbtParseError`） |
| `tag_type_to_bytes` | `(data: TAG) -> bytes` | 反向查表；非 `TAG` 抛 `TypeError` |
| `bytes_to_length` / `length_to_bytes` | `(data, mode=False)` / `(data, mode=False)` | 2 字节无符号长度；`mode` 选大小端 |
| `str_to_snbt_key` | `(data: str) -> str` | 空串输出 `""`；匹配 `^[a-zA-Z0-9_+-.]*$` 时原样输出；否则按是否含单/双引号选择引号形式并转义双引号（不转义反斜杠，见第 5 节） |
| `str_to_string` | `(data: str) -> str` | 等价 `json.dumps(data, ensure_ascii=False)`，用于 SNBT 字符串值 |
| `string_to_str` | `(data: str) -> str` | 去掉首尾引号并替换转义；只识别 `\\`、`\"`、`\'`、`\n`、`\r`，`\uXXXX` 原样保留，未知转义抛 `ValueError` |

`string_to_str`/`str_to_snbt_key` 的上述局限直接影响 SNBT 往返，详见第 5 节。

### 2.6 SNBT 词法与 `SnbtIO`

`snbt.py:14-25` 把 token 规则保存在 `TOKEN_SPECIFICATION`，用 `re.finditer` 迭代：

| token | 正则要点 | 含义 |
| --- | --- | --- |
| `Int` | `-?[0-9]+[BbSsLl]?` 且后面不能紧跟数字/字母/`+-._` | 整数，可带 Byte/Short/Long 后缀 |
| `Float` | `-?` + 三种数字形式（`数字.数字*`、`.数字`、`数字`）+ 可选 `FfdD` 后缀 | 实数，可带 Float/Double 后缀 |
| `SString` / `DString` | 双引号/单引号包裹，允许转义引号 | 字符串值或带引号 key |
| `Symbol` | `: , ; { } [ ]` | 结构符号 |
| `Key` | `[0-9a-zA-Z+\-._]+` | 未加引号的 key 或值（如 `true`/`false`） |
| `WS` / `Comment` | 空白；`//...\n` 或 `/*...*/` | 被跳过 |
| `Error` | 其它未识别字符 | 立即抛 `SnbtTokenError` |

`Tokenizer(code)`（`snbt.py:141-150`）是生成器函数，产出 `(type, value, (start, end))` 三元组。它跳过空白和注释，遇到 `Error` 直接抛 `SnbtTokenError`；`//` 行注释正则要求以换行结束，文末无换行的 `//` 注释不识别。`get_line(Code, Pos)` 返回错误信息使用的行号与列范围。

`SnbtIO(code)`（`snbt.py:28-137`）是解析状态对象，主要方法：

| 方法 | 行为 |
| --- | --- |
| `parse_key(token)` | 接受 `Int`/`Float`/`Key` 的原始文本，或对 `SString`/`DString` 调 `string_to_str`；否则 `SnbtParseError` |
| `parse_value(token)` | 数字 token 调 `parse_number`，解析失败退化为 `TAG_String`；字符串 token 去引号转义；`{` 交 `TAG_Compound._from_snbtIO`；`[` 交 `TAG_List._from_snbtIO`；`true`/`false` 返回 `TAG_Byte(1/0)`；其它 `throw_error` |
| `parse_number(Type, Value)` | 按 `b/s/l/f/d` 后缀返回 `TAG_Byte/Short/Long/Float/Double`；无后缀 `Int` → `TAG_Int`，`Float` → `TAG_Double`；带 `lru_cache` |
| `parse_py_number(Type, Value)` | 与 `parse_number` 的后缀规则相同，但直接返回 Python `int`/`float`，供列表把元素填入 `array` |
| `read(number=0)` | 读 token：`0` 读至 EOF 返回 `tuple`，`1/2` 返回单个/二元组，`>2` 返回定长 `tuple`；负值抛 `ValueError` |
| `_read_one()` | 取下一个 token；EOF 抛 `SnbtTokenError` |
| `close()` | 尝试再取一个 token，若还有多余 token 抛 `SnbtParseError`（带行号）；无则返回 `True` |
| `throw_error(token, value="")` | 以 token 位置构造并抛 `SnbtParseError` |
| `__enter__` / `__exit__` | 支持 `with SnbtIO(text) as ...`；退出时调用 `close()` 检查尾随 token |

解析入口：各标签的 `from_snbt` 用 `with SnbtIO(buffer) as buffer`，再由 `_from_snbtIO` 递归消费；`RootNBT.from_snbt` 走 `root.py` 的 `parse_snbt`，先尝试读取根名，再按首符号选择 Compound/List。正则不支持科学计数法；未加引号 key 只允许 ASCII 字母数字与 `+ - . _`，含中文、空格、冒号的 key 必须加引号。`true`/`false` 由 `parse_value` 只识别这两个小写写法。

格式化输出（`_to_snbt_format(buffer, indent, size)`）：`TAG_Base.to_snbt(Format=True, size=...)` 创建 `StringIO` 并以 `indent=1` 调用容器的 `_to_snbt_format`，容器在递归子项时传 `indent+1`；`RootNBT.to_snbt(format=True, ...)` 由 `render_snbt` 先写 `根名:`，再调用根标签的 `_to_snbt_format`。各类型的具体规则见 4.5；紧凑模式（`Format=False`/`format=False`）则调用 `_to_snbt`，用 `,` 连接且不插入空白。

## 3. 核心对象与属性

### 3.1 `TAG` 枚举与 `TAGLIST`

`package/python_nbt/__init__.py:26-39`：

| 枚举 | 值 | 含义 | 对应类 |
| --- | --- | --- | --- |
| `TAG.END` | 0 | 结束标记 | `TAG_End` |
| `TAG.BYTE` | 1 | 有符号 8 位 | `TAG_Byte` |
| `TAG.SHORT` | 2 | 有符号 16 位 | `TAG_Short` |
| `TAG.INT` | 3 | 有符号 32 位 | `TAG_Int` |
| `TAG.LONG` | 4 | 有符号 64 位 | `TAG_Long` |
| `TAG.FLOAT` | 5 | 32 位浮点 | `TAG_Float` |
| `TAG.DOUBLE` | 6 | 64 位浮点 | `TAG_Double` |
| `TAG.BYTE_ARRAY` | 7 | 字节数组 | `TAG_ByteArray` |
| `TAG.STRING` | 8 | UTF-8 字符串 | `TAG_String` |
| `TAG.LIST` | 9 | 同类列表 | `TAG_List` |
| `TAG.COMPOUND` | 10 | 键值复合 | `TAG_Compound` |
| `TAG.INT_ARRAY` | 11 | 整型数组 | `TAG_IntArray` |
| `TAG.LONG_ARRAY` | 12 | 长整型数组 | `TAG_LongArray` |

`TAGLIST` 在 `__init__.py:81-93` 填充，13 个枚举全部有映射。`TAG_Base.type` 是 `TAG` 成员，`tag.id` 返回对应的整数值（`abc.py:138-142`）。

### 3.2 继承结构与元类

```text
TAG_Base (ABC, __slots__=())
├── TAG_Base_End ─────────────── TAG_End
├── TAG_Base_Number ──────────── TAG_Number ── TAG_Byte/Short/Int/Long/Float/Double
│                                               (metaclass=TAG_Number_Meta)
├── TAG_Base_String ──────────── TAG_String (metaclass=TAG_String_Meta)
├── TAG_Base_List ────────────── TAG_List
├── TAG_Base_Compound ────────── TAG_Compound
└── TAG_Base_Array ───────────── TAG_Array ── TAG_ByteArray/TAG_IntArray/TAG_LongArray
```

- `TAG_Number`、`TAG_Array` 是“共享实现基类”：本身 `type = None`、未注册到 `TAGLIST`；真正对外使用的是六个数字子类与三个数组子类。
- `TAG_Base` 及其 `TAG_Base_*` 用 `abc.abstractmethod` 约束：`get_value/set_value`、`_from_bytes*`、`_from_snbt*`、`_to_snbt*`、`to_bytes`、`copy`、`get_info`、`__repr__`。`TAG_Base_End` 把这些方法都重写为返回 `None` 的空实现，因此 `TAG_End` 可以实例化但基本没有可用值（见 3.9）。
- `TAG_Number_Meta`（`abc.py:37-46`）：重写 `__call__(v=0)`，先用 `try_to_number(v)` 把 `int`/`float`/`TAG_Base_Number` 统一成数值，再以数值为键缓存实例。每个子类有独立 `_memory`，因此 `TAG_Int(42) is TAG_Int(42)`，但 `TAG_Int(42) is TAG_Long(42)` 为假。
- `TAG_String_Meta`（`abc.py:49-57`）：以构造参数（`str` 或 `bytes`）为键缓存实例，`TAG_String("same") is TAG_String("same")`。`bytes` 与等值 `str` 是不同缓存键。
- 由于有缓存，数字/字符串标签在项目里通常被当作不可变值对象使用；`set_value()` 对它们直接抛 `AttributeError`。

### 3.3 `TAG_Base` 公共接口

`TAG_Base`（`abc.py:60-151`）提供所有标签共有的行为：

| 成员 | 签名/属性 | 说明 |
| --- | --- | --- |
| `type` | 类属性 `TAG` | 标签类型；实例通过 `id` 读取整数值 |
| `id` | 只读属性 `int` | 等价 `type.value`；赋值抛 `AttributeError` |
| `value` | 属性 | 等价 `get_value()` / `set_value()`；数字与字符串的 setter 会抛 `AttributeError` |
| `from_bytes(buffer, mode=False)` | classmethod | `buffer` 为 `bytes` 或可读、可 seek 的 `IOBase`；`mode=True` 表示大端 |
| `from_snbt(buffer)` | classmethod | `buffer` 为 `str` 或 `SnbtIO` |
| `to_bytes()` | 抽象方法 | 子类实现；多数实现额外接受 `mode` 布尔参数 |
| `to_snbt(Format=False, size=4)` | 方法 | 注意首字母大写的 `Format`；`Format=True` 时要求 `size` 为 `1..16` 的整数，否则 `TypeError`/`ValueError` |
| `get_info(ellipsis=False)` / `print_info()` | 方法 | 调试信息；`print_info` 直接打印 |
| `copy()` | 抽象方法 | 各子类语义不同（见下） |
| `__repr__` | 抽象方法 | 子类实现 |
| `__str__` | 方法 | 默认 `to_snbt()`；`TAG_String` 覆盖为原始值 |
| `__bytes__` | 方法 | `to_bytes()` |
| `__bool__` | 方法 | `bool(get_value())`：0、空串、空容器为假 |

注意：`TAG_Base.from_bytes()` 对 `IOBase` 会校验可读、可 seek（`abc.py:23-27`）；`from_snbt()` 仅在传入 `SnbtIO` 时直接使用，传入 `str` 时自行创建并关闭 `SnbtIO`。

### 3.4 数值标签：`TAG_Number` 与六个子类

| 类 | `type` | `id` | `unit`（SNBT 后缀） | 构造函数 |
| --- | --- | --- | --- | --- |
| `TAG_Byte` | `TAG.BYTE` | 1 | `"b"` | `(value=0)` |
| `TAG_Short` | `TAG.SHORT` | 2 | `"s"` | 同上 |
| `TAG_Int` | `TAG.INT` | 3 | `""` | 同上 |
| `TAG_Long` | `TAG.LONG` | 4 | `"l"` | 同上 |
| `TAG_Float` | `TAG.FLOAT` | 5 | `"f"` | 同上 |
| `TAG_Double` | `TAG.DOUBLE` | 6 | `"d"` | 同上 |

构造与属性（`tags.py:17-74`）：

- 构造参数可为 Python 数值或另一个数字标签（经 `try_to_number` 取 `.get_value()`）；默认 `0`；超出 NBT 位宽**不会在构造时报错**（例如 `TAG_Byte(300)` 可以创建），直到序列化时由 `struct` 报 `ValueError`。
- 元类缓存使实例通常唯一；`copy()` 返回 `self`。
- `.value`/`get_value()` 返回标量；`set_value()` 抛 `AttributeError("不能调用的方法")`；`id` 只读。
- `to_bytes(mode=False)`：`mode=True` 大端；数字标签的 `_from_bytes(buffer, mode)` 从 `bytes` 读取，`_from_bytesIO` 按需读固定长度并包装为 `NbtParseError`。
- SNBT：`to_snbt()` 返回 `f"{value}{unit}"`（如 `"1b"`、`"2l"`、`"1.5f"`、`"1.5d"`、`"42"`）；`_from_snbt` 会检查解析结果是否与目标类 `type` 一致，不一致抛 `SnbtParseError`（测试 `test_12_nbt_tags.py:53-56`）。
- `__repr__`：`<TAG.BYTE value=1 bytes=b'\x01' at 0x...>`；`get_info()` 返回 `TAG_Byte(1)`（参数名为 `a` 而非 `ellipsis`，但位置兼容）。
- `__bool__` 由基类按值判断；`float(tag)`、`int(tag)`（经 `__index__`）、`format(tag, spec)` 均可用。

数值语义（`abc.py:185-318`）：

| 运算符/方法 | 行为 |
| --- | --- |
| `hash(tag)` | 等价于对 `get_value()` 求哈希 |
| `==`、`!=`、`<`、`<=`、`>`、`>=` | 先把对方交给 `try_to_number`，再与内部数值比较；对方不是 `int/float/TAG_Base_Number`（如字符串、`None`）时抛 `ValueError`，**不是**返回 `NotImplemented` |
| `+ - * / // % **`、位运算、正负号、`abs`、`~` | 结果用 `self.__class__(结果)` 包装；`/` 可能让整数标签内部变成 `float`（见第 5 节）；结果不检查位宽 |
| `divmod(tag, other)` | 返回 `(商, 余)` 两个标签 |
| 反向运算 `__r*__` | 全部实现，但 `rsub/rtruediv/rfloordiv/rmod/rdivmod/rpow/rlshift/rrshift/rand/rxor/ror` 的操作数顺序写反（见第 5 节）；`radd/rmul` 由于可交换而结果碰巧正确 |
| `round(tag, n)` | 返回同类标签；`n` 为假值（如 0）时调用无 `ndigits` 的 `round` |
| `format(tag, spec)` | 透传数值的 `format` |
| `__index__` | 返回 `int(get_value())`，可用于下标 |

`try_to_number`（`abc.py:29-34`）是上述比较与算术的统一入口：接受 `int`、`float`、`TAG_Base_Number`，其它类型抛 `ValueError`。测试 `test_12_nbt_tags.py:38-45` 明确断言 `TAG_Int(2) == "2"` 抛 `ValueError`。

### 3.5 `TAG_String`

`tags.py:244-321`，元类 `TAG_String_Meta`。

| 项 | 行为 |
| --- | --- |
| 构造 | `TAG_String(value="")`；`value` 必须是 `str` 或 `bytes`，否则 `TypeError`。传 `str` 时内部保存 UTF-8 字节；传 `bytes` 时视为已编码数据 |
| `.value` / `get_value()` | 返回解码后的 `str`；解码失败时返回原始 `bytes`（类型注解仍写 `str`） |
| `set_value()` | 抛 `AttributeError("不能调用的方法")` |
| `id` / `type` | `TAG.STRING` / 8 |
| `__len__` | 字符串字符数 |
| `__str__` | 返回原始值，不带 SNBT 引号（测试 `test_12_nbt_tags.py:74-80`） |
| `__hash__` | `hash(get_value())`；**没有定义 `__eq__`** |
| `__format__` | 透传 `format(value, spec)` |
| `__add__` | 仅接受 `str` 或同类标签，返回同类新值；其他类型 `TypeError` |
| `__mul__` / `__mod__` | 字符串重复 / `%` 格式化，返回同类标签 |
| `to_snbt()` | 使用 `json.dumps(value, ensure_ascii=False)` 生成双引号字符串 |
| `_to_snbt_format` | 同 `to_snbt()`（字符串不换行） |
| `to_bytes(mode=False)` | 2 字节长度前缀（大小端由 `mode` 决定）+ UTF-8 字节；对内部以 `b"\x00\x00\x81"` 开头的特殊编码有额外分支 |
| `copy()` | 返回 `self` |
| `__repr__` | 截断显示值/字节（超过 10 个字符加 `...`） |
| `_from_bytes` | 直接取 `buffer[2:]`，不读取/校验长度前缀（见第 5 节） |
| `_from_bytesIO` | 先读 2 字节长度，再读取对应字节；对 `b"\x00\x00\x81"` 前缀额外读 2 字节 |
| `from_snbt` | 解析后要求结果是 `TAG.STRING`，否则 `SnbtParseError` |

`TAG_String` 的构造缓存意味着同一个 Python 字符串字面量得到的实例通常相同；但从 `bytes` 构造的等价字符串与从 `str` 构造的实例不是同一对象。由于没有 `__eq__`，两者的 `==` 为假（详见第 5 节）。

### 3.6 `TAG_List`：类型规则与列表 API

`tags.py:324-563`，基类 `TAG_Base_List`（`abc.py:351-443`）。对外两个“类型”需要区分：

- `tag.type` 永远为 `TAG.LIST`（`id` 为 9），表示容器类别。
- `tag.get_type()` 返回**元素**的 `TAG`，`set_type(...)` 设置元素类型；构造参数 `type` 也是元素类型（虽然名字与内置 `type` 冲突，测试中写法为 `TAG_List([], type=TAG.COMPOUND)`）。

构造与类型推断：

| 场景 | 结果 |
| --- | --- |
| `TAG_List()` | 元素类型 `TAG.END`、空列表 |
| `TAG_List([], type=TAG.INT)` | 元素类型 `INT`，内部为 `array('i')` |
| `TAG_List([TAG_Int(1), TAG_Int(2)])` | 从首个元素推断类型 `INT`；元素类型不一致抛 `TypeError` |
| `TAG_List([1, 2])` | 非标签元素：代码在拼装错误信息时访问 `v.type`，实际会抛 `AttributeError` 而非 `TypeError` |
| `TAG_List(array('i', [...]))` | 由 `array.typecode` 反推元素类型；内部直接保存该 `array` 对象 |
| `TAG_List(other_TAG_List)` | 复制元素类型；非数字列表 `list.copy()` 正常；**数字列表会调用 `array.copy()`，array 无此方法而抛 `AttributeError`**（`tags.py:498-501`） |
| `TAG_List(TAG_ByteArray/TAG_IntArray/TAG_LongArray)` | 使用其内部数组与元素类型，直接共享数组对象 |
| `TAG_List([...], type=TAG.X)` 且传入非空列表 | `set_value` 会根据列表首元素**覆盖**显式传入的 `type` |

类型操作：

- `get_type() -> TAG`；`set_type(type)` 接受 `int`、`TAG` 或 `TAGLIST` 中任一类对象（如 `TAG_Int`，取其 `.type`），否则 `TypeError`；`set_type` 只改标记，不校验/转换已有元素（`tags.py:511-525`）。
- `test_type()` 仅根据元素类型是否在 `ARRAY_TYPECODE` 中设置 `__is_number_list`；`value_is_array()` 返回该标志，不代表内部值一定是 `array`（SNBT 的 `[true]` 即可能出现标志为真但列表元素是标签对象，见第 5 节）。
- 内部表示：数字元素类型用 `array.array` 保存原始数值，其它类型用 `list` 保存标签对象。内部数组通过 `.value` 直接暴露。
- 对空列表调用 `append/insert` 时，`test_value` 会把空列表的类型改成新元素的类型（即使建列表时显式给了别的类型）；非空列表则严格比较 `value.type`。

元素类型校验与“包装”行为（`TAG_Base_List.test_value` 由 `TAG_List.test_value` 实现，`tags.py:527-539`）：

- `append/insert/__setitem__/remove` 接收的元素必须是 `TAGLIST` 中的标签实例（不能直接塞 Python `int`）；数字列表的 `test_value` 返回 `value.get_value()` 原始数值存入数组，非数字列表返回标签对象本身。
- 迭代与下标：数字列表的 `__iter__`/`__getitem__` 会把内部数值重新包装为对应数字标签（`abc.py:382-395`）；非数字列表直接返回存储的标签对象。切片是例外：数字列表切片会把 `array` 切片传给数字标签构造器，触发 `try_to_number` 失败（第 5 节）。
- `__contains__` 对内部原始值做 `in`；数字列表里 `TAG_Int(3) in tag` 可因数字标签的相等实现而成立（测试 `test_12_nbt_tags.py:120`），但结构/字符串列表的成员判断走“标签对象相等”，而复合标签、列表标签与字符串标签没有值相等（字符串仅同缓存实例相同），语义并不统一。

列表 API（`abc.py:368-443`）：

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__len__` / `__bool__` | — | 元素个数 / 是否非空 |
| `__iter__` | — | 数字元素产出数字标签，其他产出标签 |
| `__contains__` | `item` | 委托内部值 `in` |
| `__getitem__` / `__setitem__` / `__delitem__` | `key` | 支持下标；切片读取数字列表有缺陷（第 5 节）；切片赋值不支持 |
| `append(value)` / `insert(index, value)` | 标签 | 先 `test_value` 再写入 |
| `pop(key)` | `int` | 数字列表返回包装后的标签；非数字返回标签 |
| `remove(value)` | 标签 | 先 `test_value`，数字列表按原始值移除 |
| `clear()` | — | 数字列表重置为同 typecode 的空 `array`，其他清空 `list` |
| `extend(other)` | `TAG_List` 或可转换对象 | 同类先比较元素类型再追加；否则尝试 `self.__class__(other)` 后递归 |
| `__add__(other)` | 标签/`list` | 返回新 `TAG_List`；类型不一致抛 `TypeError`；空列表与不同元素类型相加会误报；`tag + list` 的结果顺序被反转（第 5 节） |
| `__reversed__()` / `reversed()` | — | 两者实现都有问题（第 5 节） |
| `copy()` | — | 非数字列表逐元素 `copy()`；数字列表通过 `TAG_List(array)` 构造，可能共享数组（第 5 节） |
| `get_info(ellipsis=False)` | — | 超过 10 个元素时显示前 5、后 5 与 `...more` |
| `__repr__` | — | `<TAG.LIST type=TAG.INT count=2 at 0x...>` |
| `to_snbt(Format=False, size=4)` | — | 紧凑 `[1,2]`；格式化规则见 4.5 |

SNBT 解析（`TAG_List._from_snbtIO`，`tags.py:373-411`）：`[]` 返回空列表；`[B;...]`、`[I;...]`、`[L;...]` 分别交给数组类；首个数字 token 会根据后缀确定为 `BYTE/SHORT/INT/LONG/FLOAT/DOUBLE`，连续数值用 `parse_py_number` 直接入 `array`，其他 token 必须具有相同标签类型否则 `SnbtParseError`；解析 `true/false` 得到的 `TAG_Byte` 会被当作字节列表元素，但 `is_number` 标记没有置位（第 5 节）。测试 `test_12_nbt_tags.py:127-131` 覆盖紧凑往返。

### 3.7 `TAG_Compound`：字典接口与类型校验

`tags.py:566-694`，基类 `TAG_Base_Compound`（`abc.py:446-500`）。内部为 `dict`。

构造与赋值：

- `TAG_Compound()` 为空字典；`TAG_Compound(value)` 支持：
  - `dict`：逐项检查键为 `str`、值为 `TAG_Base`，通过后**直接保存传入字典的引用**（不复制）；
  - 另一个 `TAG_Compound`：保存其内部字典的引用（共享）；
  - `list`、`TAG_List`、三个数组：**静默忽略**（`set_value` 中对应分支为 `pass`，原内容不变）。
- `.value` 返回内部 `dict`；`.value = ...`/`set_value` 接受上述类型；直接修改 `.value` 返回的字典会绕过键/值检查。
- `.copy()` 新建复合标签并对每个值递归 `copy()`；数字/字符串子标签因 `copy()` 返回自身而共享，复合/列表（非数字）子结构独立，但数字列表/数组的别名问题仍在（第 5 节）。

字典 API（`abc.py:454-500`）：

| 方法 | 签名 | 行为 |
| --- | --- | --- |
| `__len__` | — | 键数量 |
| `__getitem__` | `key` | 先检查键类型，再取字典元素 |
| `__setitem__` | `key, value` | 先检查键；**值检查因短路不会执行**（第 5 节） |
| `__delitem__` | `key` | 检查键后删除 |
| `__iter__` / `__contains__` | — | 迭代键；`key in tag` 直接判断内部字典（不校验键类型） |
| `get(key, default=None)` | — | 检查键后返回 `dict.get` 结果；`default` 可为任意对象 |
| `keys()` / `values()` / `items()` | — | 返回内部字典的视图（原生的 `dict_keys` 等） |
| `pop(key, default=None)` | — | 检查键后弹出；不存在时返回 `default` |
| `popitem()` | — | 弹出最后一项，返回 `(key, value)` |
| `setdefault(key, default=None)` | — | 与 `__setitem__` 同样受短路影响，值检查不执行 |
| `clear()` | — | 清空 |

键/值检查由 `TAG_Compound._test_key` / `_test_value`（`tags.py:671-675`）实现：键必须 `str`，值必须 `TAG_Base`。构造时校验；赋值时的绕过见第 5 节。解析二进制时会读取“类型、2 字节键长、键、值”，直到 `0x00`；SNBT 解析支持带引号/不加引号的 key（`TAG_Compound._from_snbtIO`，`tags.py:607-622`）。

`get_info` 采用前 5 项、`...more`、后 5 项的顺序显示（`tags.py:677-686`）；`__repr__` 为 `<TAG.COMPOUND count=N at 0x...>`。不支持哈希/比较运算（未定义 `__hash__`/`__eq__`，按对象身份）。

### 3.8 数组标签：`TAG_Array` 与 `TAG_ByteArray`/`TAG_IntArray`/`TAG_LongArray`

`tags.py:77-207` 与 `tags.py:697-715`，基类 `TAG_Base_Array`（`abc.py:503-570`）。

| 类 | `type`（`id` 见 3.1） | `_type`（元素） | `unit`：`(SNBT 前缀, SNBT 后缀, array typecode)` | `range`（闭区间） |
| --- | --- | --- | --- | --- |
| `TAG_ByteArray` | `TAG.BYTE_ARRAY`（7） | `TAG.BYTE` | `("B", "b", "b")` | `-128 .. 127` |
| `TAG_IntArray` | `TAG.INT_ARRAY`（11） | `TAG.INT` | `("I", "", "i")` | `-2147483648 .. 2147483647` |
| `TAG_LongArray` | `TAG.LONG_ARRAY`（12） | `TAG.LONG` | `("L", "l", "q")` | `-9223372036854775808 .. 9223372036854775807` |

构造与取值：

- `TAG_ByteArray(value=None)` 等：`None` 时空数组；`value` 可为 `list`、`array`、`TAG_List`、`TAG_Compound`（取其 `.values()`）或三个数组标签类；其他类型抛 `TypeError`。非 `None` 时调用 `set_value`。
- `set_value(value)` 规则（`tags.py:158-179`）：`list` 用 `array.fromlist` 转换，失败（含越界、非整数）包装成 `ValueError`；`TAG_List`/数组标签递归取 `get_value()`；`TAG_Compound` 递归取其值的列表；同 typecode 的 `array` **直接保存引用**；不同 typecode 的 `array` 先 `tolist()` 再转换。其他类型 `TypeError`。
- `.value`/`get_value()` 返回内部 `array`（可直接修改）；`.value = ...` 走 `set_value`。
- `test_value(value)`：只接受 `int` 或 `TAG_Byte/TAG_Short/TAG_Int/TAG_Long`；整数不在 `range` 内抛 `ValueError("超出范围(...)的数字 ...")`；不支持 `TAG_Float/TAG_Double`（抛 `TypeError`）。
- **没有自动回绕（wrap）**：越界是 `ValueError`/构造时的 `OverflowError` 包装，不做二补码截断。项目调用方需要自行用 `ctypes.c_int8/c_int16(...).value` 等方式先回绕（例如 `package/MCBEWorld/BaseType/ItemType.py:135`），这是使用数组/字节标签时的常见做法。测试 `test_12_nbt_tags.py:216-219` 断言 `TAG_ByteArray().append(999)` 抛 `ValueError`。
- SNBT：`to_snbt()` 输出 `[B;1b,2b]`、`[I;1,2]`、`[L;1l,2l]`（测试 `test_12_nbt_tags.py:226-235`）；解析数组时 `_from_snbt` 要求 `[`、前缀字母、`;`，`_from_snbtIO` 再读取数值；前缀字母大小写固定为大写 B/I/L。
- 二进制：`_from_bytesIO` 读 4 字节 `INT` 计数，然后 `array.fromfile` 读取 `count` 个元素；`to_bytes(mode)` 写 4 字节计数 + `array.tobytes()`，`mode=True` 时就地 `byteswap()` 后再换回。`_from_bytes` 通过 `BytesIO` 走同一路径。
- 迭代/下标/成员判断均直接针对内部 `array`：迭代产出 Python 整数（不是标签对象），`tag[0]` 返回整数，`tag[0:2]` 返回 `array`；`append/insert` 返回 None 并写回数组；`pop(index)` 返回整数；`remove(value)` 按原始值删除；`clear()` 重置为空 `array`；`extend(other)` 同类直接扩展，否则尝试转换。
- `__add__`：同类数组直接拼接；与普通 `list` 相加时会先构造新数组再加，但顺序被反转（第 5 节）。不支持加法得到不同数组类型。
- `.copy()`：`self.__class__(self)`；由于构造/设置同 typecode 数组时直接保存引用，**副本与原对象共享底层 `array`**（第 5 节）。
- `get_info(ellipsis=False)` 前 5/后 5 显示；`__repr__` 为 `<TAG.INT_ARRAY count=3 at 0x...>`。未定义值相等/哈希（对象身份）。

### 3.9 `TAG_End`

`tags.py:210-211`：仅设置 `type = TAG.END`；所有抽象方法由 `TAG_Base_End`（`abc.py:154-183`）重写为空实现。因此：

- `TAG_End()` 可以创建，`.id == 0`、`.type == TAG.END`；但 `get_value()`、`to_bytes()`、`to_snbt()` 均返回 `None`，`set_value()` 什么也不做，`copy()` 返回 `None`；`__repr__` 返回 `None`（若被 `repr()` 使用会因要求 `str` 而报错）。
- 它在正常数据流中只作为终止标记/类型占位，不应作为普通值构造；`TAG_List.to_bytes()` 对空列表会写出元素类型 `0`，读取端遇到 `type=0` 且 `count>0` 时仍会尝试读取并可能产生 `None` 元素（`tags.py:351-363`），这不是有效 NBT。

### 3.10 `RootNBT`

`root.py:120-257`。作用：把“根标签 + 根名”绑定，并提供 NBT/SNBT/DAT 三种入口和类似容器的只读访问。

构造与属性：

| 成员 | 说明 |
| --- | --- |
| `__init__(tag=None, root_name="")` | `tag` 默认 `TAG_Compound()`；`tag` 必须是 `TAG_Compound` 或 `TAG_List`，否则 `TypeError`；`root_name` 必须 `str`，否则 `TypeError` |
| `get_tag()` / `set_tag(tag)` | 取/设置根标签；`set_tag` 只接受 `TAG_Compound`/`TAG_List` |
| `get_root_name()` / `set_root_name(name)` | 取/设置根名，根名可为空串 |
| `__getitem__(key)` / `__iter__` / `__len__` / `__contains__` | 委托根标签；对列表根可按整数下标访问 |
| `items()` / `values()` / `keys()` | 委托根标签的 `items/values/keys`；**仅当根标签是 `TAG_Compound` 时可用**，列表根会抛 `AttributeError`（第 5 节） |
| `__repr__` | 自定义多行表示，包含根名与标签 `repr` |

类方法/实例方法：

| 方法 | 签名（关键参数） | 返回值 | 说明 |
| --- | --- | --- | --- |
| `from_nbt` | `(data, zip_mode=None, byteorder='little')` | `RootNBT` | `data` 可为路径（`str`/`Path`）、`bytes` 或二进制 `IOBase`；`zip_mode=None` 时读前两字节自动识别 gzip/zlib；`byteorder` 只识别 `'big'`，其余按小端 |
| `to_nbt` | `(target=None, zip_mode='none', byteorder='little')` | `bytes` | `target` 为空时返回编码后的字节；为路径/二进制流时写入目标，**仍然返回字节**；`zip_mode` 支持 `'none'/'gzip'/'zlib'` |
| `from_snbt` | `(data)` | `RootNBT` | `data` 可为 SNBT 文本、已存在文件路径或文本流；`str` 若对应已存在文件则按文件读取，否则按文本内容解析 |
| `to_snbt` | `(target=None, format=False, size=4)` | `str` 或 `None` | `target` 为空时返回文本；给了目标（路径/文本流）则写入并返回 `None`；`format` 与 `TAG_*.to_snbt` 的 `Format` 不同（小写） |
| `from_dat` | `(data, zip_mode='none', byteorder='little')` | `RootNBT` | 读取 4 字节工具版本、4 字节 NBT 长度后解析剩余 NBT；两个头字段当前被读取但未使用；默认不自动探测压缩 |
| `to_dat` | `(target=None, zip_mode='none', byteorder='little')` | `bytes` | 写出固定 4 字节 `b'\x0A\x00\x00\x00'`（工具版本 10）+ 4 字节 NBT 长度 + NBT；压缩作用于包含 8 字节头的整体 |

二进制解析约束（`root.py:59-77`）：`parse_nbt` 只接受根标签类型 `TAG.COMPOUND` 或 `TAG.LIST`；其他类型源码先 `raise NbtDataError`，但该 `raise` 位于同一 `try` 内，随即被 `except Exception` 捕获并通过 `throw_nbt_error` 改抛 `NbtParseError`（见第 5 节）。

`RootNBT` 没有 `__setitem__`/`get`，要修改内容通常在 `get_tag()` 返回的标签上操作，或通过 `root["key"]` 读取后再修改子标签。SNBT 输出总是包含根名和冒号，根名为空时输出 `"":{...}`。

### 3.11 模块级读写函数

`root.py:260-303`，均由 `RootNBT` 类方法包装；返回 `RootNBT` 或 `None`：

```python
read_from_nbt_file(data, zip_mode='none', byteorder='little') -> RootNBT
write_to_nbt_file(file, tag, zip_mode='none', byteorder='little', root_name='') -> None
read_from_dat_file(data, zip_mode='none', byteorder='little') -> RootNBT
write_to_dat_file(file, tag, zip_mode='none', byteorder='little', root_name='') -> None
read_from_snbt_file(data) -> RootNBT
write_to_snbt_file(file, tag, root_name='', format=False, size=4) -> None
```

- `data` 为路径、`bytes`（NBT/DAT）或流；`file` 为路径或流。`write_*` 的 `tag` 可以是 `TAG_Compound`、`TAG_List` 或 `RootNBT`；传标签时会用 `root_name` 包成临时 `RootNBT`，传 `RootNBT` 时忽略该参数。
- `write_to_snbt_file` 的 `size` 在源码中注解为 `str`（`root.py:300`），实际应为 `int`，传给 `RootNBT.to_snbt` 后校验。
- 默认值差异：`read_from_nbt_file`/`read_from_dat_file` 默认 `zip_mode='none'`，不会自动识别压缩；只有 `RootNBT.from_nbt` 的默认 `None` 才触发自动识别（第 5 节）。测试 `unit_tests/test_06_nbt.py:37-47` 的注释也明确说明“读的一方必须显式给同样的压缩与字节序，默认是 none/little”。

### 3.12 `NBT_Builder` 与节点系统

`builder.py:20-178`。`NBT_Builder` 是 stateless 的工厂，每个方法返回一个“节点”而非标签；节点通过 `.build()` 变成真正的 `TAG_*` 对象。

| 方法 | 返回节点 | 说明 |
| --- | --- | --- |
| `compound(**nodes)`，别名 `cpd` | `NBT_Compound_Builder_Node` | 关键字参数作为键；值可为节点或 `key()` 代理；键名必须是合法 Python 标识符，否则用代理 |
| `list(*nodes)`，别名 `lst` | `NBT_List_Builder_Node` | 元素必须都是节点；类型由首个元素推断 |
| `byte_array/int_array/long_array(*nodes)`，别名 `bay/iay/lay` | 对应数组节点 | 参数必须为 `int`；范围在 `build()` 时由数组标签检查 |
| `byte/short/int/long(v)`，别名 `bte/sht/lng` | 对应数字节点 | `v` 必须 `int` |
| `float/double(v)`，别名 `flt/dbl` | 对应浮点节点 | `v` 必须 `int` 或 `float` |
| `string(v)`，别名 `str` | `NBT_String_Builder_Node` | `v` 必须 `str` |
| `key(s)` | `NBT_Builder_Proxy` | 供 `compound` 使用的动态键；代理继承全部工厂方法，链式调用后在 `compound` 中同时取键名与节点 |
| `return_node(node)` | 节点 | 钩子；基类直接返回节点，代理重写为保存 `.node` 并返回自身 |

节点类（`builder.py:107-178`）：

- `NBT_Builder_Node(value)`：保存 `.value`；`.tag` 是目标标签类；`.build()` 调用 `self.tag(self.value)`。
- `NBT_Compound_Builder_Node`：`build()` 新建 `TAG_Compound`，把每个子节点 `build()` 后调用 `set_value`。
- `NBT_List_Builder_Node`：`build()` 新建 `TAG_List`，把子节点 `build()` 成标签列表后 `set_value`（空列表得到元素类型 `END` 的列表）。
- `NBT_Array_Builder_Node` 及三个子类：`build()` 新建对应数组标签并 `set_value`。
- 数字/字符串节点：使用基类 `build()`，直接构造。
- 若把未链式调用叶子方法的 `key("x")` 直接作为 `compound` 值，`compound()` 访问代理的 `.node` 时会 `AttributeError`（代理只有链式调用后才有 `.node`）。

用法（对应测试 `test_12_nbt_tags.py:282-306`）：

```python
from package import python_nbt as nbt

b = nbt.NBT_Builder()
tag = b.compound(
    name=b.string("Steve"),
    level=b.int(3),
    items=b.list(b.string("a"), b.string("b")),
    custom=b.key("minecraft:custom").byte(1),   # 键名含冒号，使用代理
).build()

print(tag["custom"].value)        # 1
print(tag["name"].value)          # "Steve"
```

### 3.13 异常体系

`error.py:6-28`；顶层 `__init__.py:43-51` 导出除 `BreakLoop` 外的异常：

| 异常 | 用途 |
| --- | --- |
| `SnbtTokenError` | 词法阶段遇到非法字符或提前到达 EOF（`Tokenizer`/`SnbtIO._read_one`） |
| `SnbtParseError` | SNBT 语法/类型错误，带行列位置 |
| `NbtParseError` | 二进制 NBT 解析错误；`buffer_read` 在读取不足时抛 `"ELO Error"` |
| `NbtFileError` | 路径不存在/不是文件、zlib/gzip 解压失败 |
| `NbtBufferError` | 传入的流不符合文本/二进制/可读写/可 seek 要求 |
| `NbtDataError` | 数据语义错误；本库只在 `parse_nbt` 的根类型检查中 `raise`，随即被同一 `try` 捕获并转为 `NbtParseError`，对外实际不可见（第 5 节） |
| `NbtContextError` | 已定义，但在本库源码中未被抛出（保留异常类） |
| `BreakLoop` | 内部用于列表格式化时的提前结束循环，不对外导出 |

辅助函数：`throw_nbt_error(e, buffer, length)` 会把缓冲区回退 `length` 字节、截取最多 10 字节的片段并重新抛 `NbtParseError`；它依赖 `buffer.seek`，所以失败路径上的流也必须可 seek。`buffer_read(buffer, length, msg)` 读不足即抛 `NbtParseError`。

## 4. API 调用方法

### 4.1 推荐导入

```python
from package import python_nbt as nbt          # 项目内推荐
from package.python_nbt import error as nbt_error
from package.python_nbt.abc import TAG_Base     # 只做类型注解时
```

常见入口：

- `from main_source.bedrock_edition.GameClass import nbt`（`GameClass/__init__.py:1` 已暴露）。
- 不要按 README 写 `import python_nbt as nbt`：当前仓库布局下 `python_nbt` 是 `package` 的子包，顶层没有同名目录（见第 5 节）。

### 4.2 读取 gzip 小端存档文件（需要真实文件）

```python
from package import python_nbt as nbt

root = nbt.read_from_nbt_file(
    "save_world/demo/playerdata.nbt",   # 换成真实存档文件；键名按实际文件
    zip_mode="gzip",
    byteorder="little",
)
print(root.get_root_name())
tag = root.get_tag()
if "PlayerGameMode" in tag:
    print(tag["PlayerGameMode"].value)
```

- `read_from_nbt_file` 返回 `RootNBT`；`get_tag()` 返回根标签，通常是 `TAG_Compound`。
- 若忘记 `zip_mode="gzip"`，默认按未压缩读取压缩数据，通常在解析根标签类型时抛 `NbtParseError`（`NbtDataError` 会被转成它）。若不确定压缩格式，可用 `RootNBT.from_nbt(path)`（默认 `zip_mode=None`，自动探测）。
- `unit_tests/test_06_nbt.py:44-68` 用显式 `("gzip", "little")`、`("gzip", "big")`、`("none", "little")` 验证往返、嵌套列表与中文。

### 4.3 自动探测压缩（`RootNBT.from_nbt`）

```python
from package import python_nbt as nbt

root = nbt.RootNBT.from_nbt("save_world/demo/data.nbt")  # zip_mode=None 自动识别
data = root.get_tag()
print(root.to_nbt(zip_mode="gzip", byteorder="little"))   # 返回 bytes
```

自动探测逻辑在 `root.py:46-57`：先读 2 字节，按 gzip magic `1f 8b` 或 zlib 头 `78 9c` 判断；不匹配时保持原流。若使用模块级 `read_from_nbt_file`，需自己指定 `zip_mode`。

### 4.4 构建与修改复合标签

```python
from package import python_nbt as nbt

root = nbt.RootNBT(nbt.TAG_Compound(), "root")
tag = root.get_tag()

tag["Health"] = nbt.TAG_Float(20.0)
tag["Items"] = nbt.TAG_List([], type=nbt.TAG.COMPOUND)

item = nbt.TAG_Compound({
    "Slot": nbt.TAG_Byte(0),
    "Name": nbt.TAG_String("minecraft:stone"),
})
tag["Items"].append(item)

nbt.write_to_nbt_file("out.nbt", root, zip_mode="gzip", byteorder="little")
```

- `TAG_List([], type=TAG.COMPOUND).append(...)` 要求元素是 `TAG_Compound`；空列表首次追加前若类型不是 `COMPOUND`，会被自动改成新元素类型（见 3.6）。
- `TAG_Byte` 的取值应在 `-128..127`；需要按无符号字节写入时，调用方应先用 `ctypes.c_int8` 转换（项目内做法，如 `ItemType.py:135`），本库不做回绕。
- 修改已有根标签也可以直接用 `root["key"]["child"]...` 定位到子标签；但 `RootNBT` 本身不提供 `__setitem__` 新增顶层键，需对 `root.get_tag()` 操作。

### 4.5 SNBT 解析与格式化输出

```python
from package import python_nbt as nbt

compound = nbt.TAG_Compound.from_snbt(
    '{Name:"Steve",Level:42,Pos:[1.5,2.0,3.5],Tags:["a","b"]}'
)
print(compound["Name"].value)           # Steve
print(compound["Pos"][0].type)          # TAG.DOUBLE（无后缀实数解析为 double）
compact = compound.to_snbt()            # 紧凑文本
pretty = compound.to_snbt(Format=True, size=2)   # 注意 Format 首字母大写
root = nbt.RootNBT.from_snbt('root:{x:1,y:2}')
print(root.get_root_name())             # root
print(root.to_snbt())                   # root:{x:1,y:2}
```

- SNBT 类型后缀：`b/B` → Byte，`s/S` → Short，`l/L` → Long，`f/F` → Float，`d/D` → Double；无后缀整数 → Int；无后缀小数/带小数点形式（`1.5`、`.5`、`1.`）→ Double；`true`/`false` → Byte 1/0。测试 `test_12_nbt_tags.py:243-251` 验证带后缀类型与十进制浮点。
- 支持 `//` 与 `/* ... */` 注释、带空格的引号键（测试 `test_12_nbt_tags.py:267-269`）、数组 `[B;...]`/`[I;...]`/`[L;...]`。
- 根标签只允许 Compound 或 List；根名可省略（以 `{`/`[` 开头）或写成 `name:`。`RootNBT.to_snbt()` 会始终写出根名，包括空根名 `"":{...}`。
- `TAG_Base.to_snbt(Format=True, size=...)` 的 `size` 必须是 1~16 的整数；`RootNBT.to_snbt(format=True, size=...)` 参数名小写，校验逻辑相同（`render_snbt`，`root.py:109-117`）。
- 格式化规则（`_to_snbt_format`）：数字/字符串保持原样；复合标签空为 `{}`，仅含一项且值为 Byte/Short/Int/Float/Double（不含 Long）时写单行，其余多行缩进；列表在少量简单元素时写单行，较大的数字列表（≥16 项且元素为 Byte/Short/Int/Long/Float/Double）按近似平方排布；数组 0 项写 `[B;]`，1~3 项单行，否则多行；缩进字符串为 `size` 个空格。
- 解析错误会带行列位置（`SnbtParseError`），例如未闭合字符串、缺逗号/冒号等；`SnbtIO.__exit__` 会检查是否存在尾随 token 并抛 `SnbtParseError`（`snbt.py:98-104`、`133-137`）。测试 `test_12_nbt_tags.py:276-279` 覆盖若干非法输入。

### 4.6 写入大端 DAT 格式（需要目标路径）

```python
from package import python_nbt as nbt

root = nbt.RootNBT(nbt.TAG_Compound({"Data": nbt.TAG_Int(1)}), "root")
nbt.write_to_dat_file(
    "out_level.dat",
    root,
    zip_mode="none",      # 不自动探测；可显式给 'gzip'/'zlib'
    byteorder="big",
)
loaded = nbt.read_from_dat_file("out_level.dat", zip_mode="none", byteorder="big")
print(loaded.get_tag()["Data"].value)
```

- DAT 头：4 字节工具版本（写死为 10 的字节序表示 `0A 00 00 00`）+ 4 字节 NBT 长度（按 `byteorder` 编码）+ NBT。读取时会解析前两个字段，但源码不使用它们（`root.py:191-201`）。
- 若要读写的是基岩版常见的 gzip 小端 `level.dat`，请显式 `zip_mode="gzip", byteorder="little"`；默认值不会自动识别。
- `to_dat()` 未给 `target` 时返回完整字节，给了路径/流时写入并仍返回字节；`write_to_dat_file` 返回 `None`。

### 4.7 用 Builder 生成树

见 3.12 的完整示例。要点：

- 节点只在 `.build()` 时真正创建 `TAG_*`；同一节点重复 `build()` 会得到新的标签。
- `compound` 的关键字参数名必须符合 Python 标识符；不符合的键（如 `minecraft:custom`）用 `node.key("...").byte(1)` / `.string(...)` 这样链式代理。
- Builder 的校验函数（`test_node/test_int/test_str/test_number`，`builder.py:7-17`）在构树时立即检查参数类型；数组范围和数字范围直到 `build()` 后写入标签时才可能报错。
- 项目内使用例：`package/MCBEWorld/BaseType/BlockType.py:150-159` 用 Builder 生成方块状态变量 NBT；`ItemType.py:129-179` 用 Builder 生成物品 NBT。

### 4.8 字节级读写

```python
from package import python_nbt as nbt

raw = nbt.TAG_Int(42).to_bytes()             # 小端默认
big = nbt.TAG_Int(42).to_bytes(True)         # 大端
print(nbt.TAG_Int.from_bytes(raw).value)     # 42

arr = nbt.TAG_IntArray([1, 2, 3])
blob = arr.to_bytes()
loaded = nbt.TAG_IntArray.from_bytes(blob)
print(loaded.value.typecode, loaded.to_snbt())   # i [I;1,2,3]

compound = nbt.TAG_Compound({"n": nbt.TAG_Int(1)})
roundtrip = nbt.TAG_Compound.from_bytes(compound.to_bytes())
```

- `TAG_Number.to_bytes(mode=False)`、`TAG_String.to_bytes(mode=False)`、`TAG_List/TAG_Array/TAG_Compound.to_bytes(mode=False)` 中 `mode=True` 表示大端；`RootNBT` 层使用字符串参数 `byteorder="little"/"big"`，内部折算为 `mode = (byteorder == "big")`。
- `TAG_* .from_bytes` 的第二个参数也是 `mode`，仅影响数字/长度字段/数组的字节序；`TAG_String` 的字节路径不解析长度，详见第 5 节。
- 根级二进制建议使用 `RootNBT`/`write_to_nbt_file`，它会补根标签类型和根名；直接 `TAG_Compound.to_bytes()` 只得到复合标签的负载（以 `0x00` 结尾），不含根类型字节。

### 4.9 参数与返回值速查

| 参数/概念 | 取值 | 说明 |
| --- | --- | --- |
| `zip_mode` | `'none'`、`'gzip'`、`'zlib'`，或对 `from_nbt` 默认的 `None` | `None` 仅 `RootNBT.from_nbt` 默认；自动探测只读前 2 字节。非法字符串在 `compress_file` 返回 `None`，未校验 |
| `byteorder` | `'little'`、`'big'` | 只判断 `data == 'big'`；其它值按小端处理，无校验 |
| `mode`（标签/编解码层） | `bool` | `True` 为大端；`codec.number_struct_formats` 用 `[not mode]` 选择 struct（`codec.py:14-21`） |
| `Format`（`TAG_Base.to_snbt`） | `bool`，默认 `False` | 首字母大写；`size` 须为 1~16 |
| `format`（`RootNBT.to_snbt`、`write_to_snbt_file`） | `bool`，默认 `False` | 小写；底层调用 `render_snbt` |
| `size` | `int`，默认 4 | 缩进空格数；`TAG_Base`/`render_snbt` 校验 1~16 |
| 字符串长度前缀 | 无符号 16 位（`<H`/`>H`） | 名称/值超过 65535 字节时 `length_to_bytes` 会失败；写端有 `\x00\x00\x81` 特殊分支 |
| 数组长度/列表长度 | 4 字节有符号 `TAG.INT` | 与标准 NBT 的长度约定一致；数组长度后接原始 `array` |

### 4.10 常见坑

1. **默认压缩不一致**：`read_from_nbt_file`/`from_dat` 默认 `zip_mode='none'`；读取 gzip/zlib 文件必须显式指定。`RootNBT.from_nbt` 默认自动探测，`RootNBT.to_nbt` 默认不压缩。
2. **格式化参数大小写**：标签对象是 `to_snbt(Format=True, size=...)`；`RootNBT`/`write_to_snbt_file` 是 `format=...`。混用会得到 `TypeError`（意外关键字）。
3. **复合赋值不会校验值**：由于 `__setitem__` 内部短路（第 5 节），给 `TAG_Compound` 赋 Python 原生值不会立即报错，直到序列化时才可能失败。调用方应始终赋 `TAG_*`。
4. **数字标签不可变**：`set_value` 抛异常；不要试图修改内部值，也不要依赖缓存实例作为可变对象。`TAG_Number` 的算术结果是新对象（或缓存对象）。
5. **数字比较会抛异常**：`TAG_Int(2) == "2"`、`TAG_Int(2) == None` 抛 `ValueError`；做混合类型成员判断/排序时要先取 `.value`。
6. **字符串标签无值相等/排序**：`TAG_String("a") == TAG_String("a")` 通常因元类缓存共享实例而为真，但不同缓存的等价实例或用 `bytes` 构造的实例为假；应比较 `.value`。
7. **列表元素必须是标签**：不能 `TAG_List([1, 2])`，要 `[TAG_Int(1), TAG_Int(2)]`；数字列表的元素访问/迭代返回标签，数组的元素访问/迭代返回 Python 数字。
8. **数组不回绕**：`TAG_ByteArray().append(128)` 抛 `ValueError`；需要按位宽回绕时在调用方用 `ctypes.c_int8/c_int16` 处理。
9. **`TAG_Int(7) / 2` 的类型**：结果是 `TAG_Int` 但内部值为 `3.5`，不能再可靠地序列化；做除法后若要保持整数语义应先转回。
10. **复制不一定独立**：复合标签复制会递归复制子结构，但数字/字符串子标签共享（本身不可变）；数字列表与数组的 `copy()` 可能共享底层 `array`。现有测试 `test_12_nbt_tags.py:183-187` 只验证了 `TAG_Compound.copy()`。
11. **文件句柄未关闭**：给路径时 `from_*/to_*` 会 `open()` 但未关闭，Windows 上要及时释放/使用流对象自行关闭（第 5 节）。
12. **`RootNBT` 顶层访问**：有 `__getitem__` 没有 `__setitem__`/`get`；需要增删顶层键时在 `get_tag()` 上操作。根为列表时不能调用 `items/values/keys`。

### 4.11 测试对照

| 测试 | 覆盖点（证据） |
| --- | --- |
| `unit_tests/test_06_nbt.py:33-68` | 复合标签构造、嵌套列表、中文；gzip 小端/大端、无压缩往返；读取时压缩/字节序必须与写入一致（注释 `40-41`） |
| `unit_tests/test_06_nbt.py:71-90` | SNBT 解析/往返、非法 SNBT 抛异常、缺失文件抛异常 |
| `unit_tests/test_12_nbt_tags.py:17-72` | 数字标签 `.value/.id/.unit/.type`、元类缓存（25-27）、算术与比较（29-44）、SNBT 后缀（46-51）、不可变（58-60）、字节往返（67-72） |
| `unit_tests/test_12_nbt_tags.py:74-95` | 字符串值/长度/`str`/`+`/`*`、类型拒绝、SNBT 引号往返、字节往返 |
| `unit_tests/test_12_nbt_tags.py:97-141` | 空列表、类型推断、类型拒绝、CRUD、SNBT 往返、嵌套列表、字节往返 |
| `unit_tests/test_12_nbt_tags.py:144-196` | 复合字典接口、赋值删除、构造校验、SNBT/pretty、复制独立性、字节往返、`get_info` |
| `unit_tests/test_12_nbt_tags.py:199-239` | 数组从 `array`/`list`/SNBT 构造、越界拒绝、字节往返、SNBT 输出 |
| `unit_tests/test_12_nbt_tags.py:242-279` | SNBT 后缀类型、十进制浮点、引号键、嵌套结构、非法输入 |
| `unit_tests/test_12_nbt_tags.py:282-306` | Builder 嵌套、`key()` 代理、Builder 参数类型错误 |
| `unit_tests/test_12_nbt_tags.py:309-374` | `RootNBT` 各压缩/字节序组合往返、文件往返、DAT/SBNT 往返、根标签/根名校验、映射接口、缺失文件与垃圾字节 |

这些测试是静态阅读到的契约证据，本次任务未运行它们；部分新增行为（如赋值类型检查、数组/数字列表复制、SNBT 转义边界）没有测试覆盖，相关风险见下一节。
