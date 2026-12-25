# Py_module（原生扩展与纯 Python 小工具）

> 所属：`package/Py_module/`；文档范围：`C_brotli/`（`__init__.py`、`LICENSE`、`ABI_File/`）、`C_leveldb/`（`__init__.py`、`__init__.pyi`、`ABI_File/`）、`Jsonc/`（`__init__.py`、`errors.py`、`parser.py`）、`Msgpack/`（`__init__.py`、`fallback.py`、`ext.py`、`exceptions.py`、`COPYING`、`readme.md`）、`SimplePNG/`（`__init__.py`、`png.py`）。另参考了 `C_extension/C_brotli/`、`C_extension/C_leveldb/` 中的扩展源码和类型存根，以及 `main_source/`、`package/`、`unit_tests/` 中的实际调用点。
>
> 相关文档：[MCBEWorld](MCBEWorld.md)、[MCStructureManage](MCStructureManage.md)、[MCBELab](MCBELab.md)、[python_nbt](python_nbt.md)、[utilities](utilities.md)、[package 总览](README.md)。
>
> 本文为静态审查结果，未修改任何源文件，也未运行项目代码。

## 1. 功能概述

### 1.1 定位与职责

`package/Py_module/` 是 Command_Simulator 的“底层小库”集合，向上层的 `MCStructureManage`、`MCBEWorld`、`main_source.bedrock_edition` 和 GUI 提供压缩、存档数据库、带注释 JSON、MessagePack、PNG 生成五类能力。它本身没有 `package/Py_module/__init__.py`，`package/` 也没有顶层 `__init__.py`，因此实际是 Python 3 命名空间包：按 `from package.Py_module import ...` 或 `from package.Py_module.<子库> import ...` 导入即可。

其中 `C_brotli`、`C_leveldb` 不是纯 Python 实现，而是“**加载器 + 预编译扩展**”的薄包装：导入时根据平台从各自的 `ABI_File/` 复制（Android 上还会解压并交叉编译）原生模块，再导出原生实现。其余三个子库（`Jsonc`、`Msgpack`、`SimplePNG`）只用标准库，不依赖原生扩展。

| 子库 | 实现形态 | 作用 | 项目内主要使用者 |
| --- | --- | --- | --- |
| `C_brotli` | 原生扩展加载器 + Brotli | Brotli 压缩/解压 | `package/MCStructureManage`（BDX 格式），测试的 `HAS_BROTLI` 探测 |
| `C_leveldb` | 原生扩展加载器 + Mojang LevelDB | 基岩版 LevelDB 读写 | `package/MCBEWorld`（世界数据库） |
| `Jsonc` | 纯 Python | 解析/转换带 `//`、`/* */` 注释的 JSON | `main_source/bedrock_edition/GameClass/thread.py` 读取行为包/资源包清单与数据文件 |
| `Msgpack` | 纯 Python（vendored `msgpack` 1.1.2 的 fallback 实现） | MessagePack 编解码 | `unit_tests/test_18_utilities.py`；`structure_file/MCStructureManageCache/` 旧缓存树的回退导入 |
| `SimplePNG` | 纯 Python | 8 位 RGBA 位图、最近邻缩放、写出 PNG | `main_source/main_window/display_ui.py` 的 2D 结构预览，`z_test.py`，单元测试 |

### 1.2 依赖与调用关系

```text
package/MCStructureManage ──► package/Py_module/C_brotli ──► _brotli（原生）
        │                                          └────────► ABI_File/（运行时复制/Android 编译）
        └──► CommonStructure、MCBELab、python_nbt

package/MCBEWorld ──────────► package/Py_module/C_leveldb ─► _leveldb（原生）
        │                                          └────────► ABI_File/
        └──► python_nbt、MCBELab、MCBEWorld.C_API

main_source/bedrock_edition/GameClass/thread.py ──► package/Py_module/Jsonc
main_source/main_window/display_ui.py ───────────► package/Py_module/SimplePNG
unit_tests/_bootstrap.py ──► 注入 Command_Simulator_C_API._brotli/_leveldb 桩
```

- `MCStructureManage` 的 `__init__.py` 把 `C_brotli` 以 `brotli` 名称导入（`package/MCStructureManage/__init__.py:23`），供 `StructureBDX` 和 `codec.BDX.verify` 使用。
- `MCBEWorld` 的 `__init__.py` 把 `C_leveldb` 的 `LevelDB` 类导入为顶层符号（`package/MCBEWorld/__init__.py:20`），`world.py` 用它打开 `db/` 目录（`package/MCBEWorld/world.py:5`、`:162`）。
- `GameClass/__init__.py` 将 `package.Py_module.Jsonc` 导入为 `jsonc`（`main_source/bedrock_edition/GameClass/__init__.py:3`），`thread.py` 通过 `jsonc.JsoncParser.parse_file` 读取清单和 RP/BP 文件。
- `SimplePNG` 只在 GUI 的 2D 渲染和测试中使用，不改动结构数据。
- `Msgpack` 当前没有 `package/` 或 `main_source/` 的生产代码导入它；见 §4.5 的说明。

两个原生包的分工是单向的：`MCStructureManage` 只使用 `C_brotli`，不依赖 `C_leveldb`；`MCBEWorld` 只使用 `C_leveldb`，不依赖 `C_brotli`。

### 1.3 典型调用链

1. **BDX 读写（brotli）**：`Codecs.BDX.verify` 先读 3 字节 `BD@`，再 `brotli.decompress(Data.read())[0:4]` 校验 `BDX\0`（`package/MCStructureManage/codec.py:86-94`）；`BDX_File.from_buffer` 解压并解析操作码（`package/MCStructureManage/StructureBDX/object.py:107-109`）；`save_as` 用 `brotli.compress(..., quality=6)` 写回（`:147-148`）。
2. **打开存档（leveldb）**：`World.__init__` 调 `LevelDB(world_database_path, create_if_missing=True)`（`package/MCBEWorld/world.py:162`），随后 `iterate(b'~nbt_registry_')` 读全局方块调色板（`:168-177`），并通过 `get`/`put`/`in`/`keys` 读写区块、实体和结构模板。
3. **读取包清单（Jsonc）**：`StartupGameSource.__manifest_verify__` 读取 `manifest.json`（`main_source/bedrock_edition/GameClass/thread.py:82`），`update_RP_*`/`update_BP_*` 读取动画、雾、粒子、实体、物品等 `.json`（同文件 `:135`、`:149`、`:163` 等）。
4. **2D 预览（SimplePNG）**：`display_ui.show_2D_view` 创建 `SimplePNG`，遍历 `memory_view` 直接写 RGBA 字节，最后 `save_as` 到 `BytesIO`（`main_source/main_window/display_ui.py:1142`、`:1169-1185`、`:1209-1211`）。
5. **测试引导**：`unit_tests/support.py` 先导入 `_bootstrap` 并调用 `install_stubs()`（`unit_tests/support.py:29-31`），由 `_bootstrap.py` 为 `_brotli`/`_leveldb` 注入 `Command_Simulator_C_API.*` 桩模块，再探测项目自带的 `C_brotli` 是否真的可用（`unit_tests/_bootstrap.py:87-116`）。

## 2. 代码结构

### 2.1 文件目录

```text
package/Py_module/
├── C_brotli/
│   ├── __init__.py          # GetPlatform/init 加载器；compress/decompress/mode/error/version
│   ├── LICENSE              # Brotli MIT 许可证（Copyright (c) 2009-2016 The Brotli Authors）
│   └── ABI_File/
│       ├── Win_amd64.pyd        # Windows x64 原生扩展（PE）
│       ├── Linux_x86_64.pyd     # Linux x86_64 原生扩展（ELF，复制为 .so）
│       └── Linux_aarch64.build  # Android aarch64 的 ZIP 构建对象包
├── C_leveldb/
│   ├── __init__.py          # GetPlatform/init 加载器；导出 LevelDB/异常/Iterator
│   ├── __init__.pyi         # 类型存根（只覆盖 LevelDB、LevelDBException）
│   └── ABI_File/
│       ├── Win_amd64.pyd        # Windows x64 扩展（Python > 3.8）
│       ├── Win_amd64_cp38.pyd   # Windows x64 扩展（Python <= 3.8）
│       └── Linux_aarch64.build  # Android aarch64 的 ZIP 构建对象包
├── Jsonc/
│   ├── __init__.py          # 导出 JsoncParser 和三个异常类
│   ├── errors.py            # FunctionParameterError、FileError、ParserError
│   └── parser.py            # JsoncParser：正则去注释、json.loads、文件转换
├── Msgpack/
│   ├── __init__.py          # 顶层函数、版本号、异常与 ExtType/Timestamp 导出
│   ├── fallback.py          # 纯 Python Packer/Unpacker/unpackb（929 行）
│   ├── ext.py               # ExtType、Timestamp
│   ├── exceptions.py        # 解包异常与废弃的打包异常别名
│   ├── COPYING              # Apache License 2.0
│   └── readme.md            # 上游 msgpack 的中文说明（C 扩展/安装说明）
└── SimplePNG/
    ├── __init__.py          # 只导出 SimplePNG
    └── png.py               # 像素缓冲、get/set_pixel、resize、save_as
```

`C_extension/C_brotli/` 与 `C_extension/C_leveldb/` 是随仓库携带的 C 扩展源码，用于核对本包包装层的实际行为；它们不是 `package/Py_module` 运行时的组成部分，文档中只作为佐证引用。

### 2.2 原生扩展加载器

`C_brotli/__init__.py` 和 `C_leveldb/__init__.py` 采用同一套模式：模块导入时先执行 `init()`，成功或失败后都尝试导入同名原生模块；若本包目录下的导入失败，再尝试 `Command_Simulator_C_API.<name>`。

#### 2.2.1 平台判定 `GetPlatform()`

两个包各有一份几乎相同的 `GetPlatform()`（`package/Py_module/C_brotli/__init__.py:7-20`，`package/Py_module/C_leveldb/__init__.py:3-16`）：

1. 用 `subprocess.run("getprop ro.build.version.release", shell=True, capture_output=True, text=True)` 执行一次 Android 属性查询。
2. 取 `platform.uname().system` 和 `.machine`，统一转小写。
3. 按下表顺序返回平台字符串；判定顺序就是代码中的 `if/elif` 顺序。

| 判定条件 | 返回值 |
| --- | --- |
| `system == 'windows'` 且 `machine == 'amd64'` | `'windows_amd64'` |
| `system == 'android'` | `'android'` |
| 上面都不满足，但 `getprop` 的 `returncode == 0` | `'android'` |
| `system == 'linux'` 且 `machine == 'x86_64'` | `'linux_amd64'` |
| `system == 'linux'` 且 `machine == 'aarch64'` | `'linux_arm64'` |
| 其他组合 | `None` |

注意 `GetPlatform` 在 Windows/Linux 上也会执行 `getprop` 子进程；并且“**任何系统上 `getprop` 执行成功都会被判定为 Android**”并且优先于 Linux 分支（见 §5）。

#### 2.2.2 目标路径、来源文件和 ABI 选择

`init()` 先检查解释器是否为 64 位（`struct.calcsize("P") < 8` 时抛 `EnvironmentError("使用的Python或操作系统不是64位程序")`），然后计算：

- `base_path = realpath(join(__file__, ".."))`，即子库目录；
- 目标文件名 `_brotli.<ext>` / `_leveldb.<ext>`（Windows 为 `.pyd`，Linux 为 `.so`）；
- 源文件为 `ABI_File/` 下的预编译文件或 Android 构建产物。

| 平台 | `C_brotli` | `C_leveldb` |
| --- | --- | --- |
| `windows_amd64` | `ABI_File/Win_amd64.pyd` → `C_brotli/_brotli.pyd` | `py_version > (3, 8)` 用 `ABI_File/Win_amd64.pyd`，否则用 `ABI_File/Win_amd64_cp38.pyd` → `C_leveldb/_leveldb.pyd` |
| `android` | 解压 `ABI_File/Linux_aarch64.build` 到 `ABI_File/`，用 `aarch64-linux-android-gcc` 链接出 `ABI_File/Linux_aarch64.pyd`，再复制到 `site-packages/Command_Simulator_C_API/_brotli.so`（以 `-lpython<major>.<minor>` 链接） | 同样解压 `ABI_File/Linux_aarch64.build`，用 `aarch64-linux-android-g++` 加 `-lz`、`-lpython<major>.<minor>` 链接出 `ABI_File/Linux_aarch64.pyd`，复制到 `site-packages/Command_Simulator_C_API/_leveldb.so` |
| `linux_amd64` | `ABI_File/Linux_x86_64.pyd` → `C_brotli/_brotli.so` | 代码要求 `ABI_File/Linux_x86_64.pyd` → `C_leveldb/_leveldb.so`，但该文件**不在** `package/Py_module/C_leveldb/ABI_File/` 中（见 §5） |
| `linux_arm64` | `GetPlatform()` 可以返回该值，但 `init()` 没有对应分支，落到 `RuntimeError` | 同样落到 `RuntimeError` |
| 其他/`None` | `RuntimeError(f"未支持的系统{platform.uname()}")` | 同左 |

更新规则：目标文件已存在时先比较源文件与目标的 MD5，二者相同则直接返回，不重复复制（`package/Py_module/C_brotli/__init__.py:55-58`，`package/Py_module/C_leveldb/__init__.py:75-78`）；不同或目标不存在则用二进制读写覆盖复制（`:60-61`、`:80-81`）。Android 分支在比较 MD5 之前就会解压并执行交叉编译命令，且 `subprocess.run(..., capture_output=True)` 的 `returncode` 没有检查。

`init()` 的调用包在 `try/except` 中，异常只打印 traceback（`package/Py_module/C_brotli/__init__.py:63-64`，`package/Py_module/C_leveldb/__init__.py:83-84`）；之后：

```python
try:
    from . import _brotli
except:
    import Command_Simulator_C_API._brotli as _brotli
```

即“本包目录下的扩展优先，失败后再找 `Command_Simulator_C_API`”。C_leveldb 的对应代码在 `package/Py_module/C_leveldb/__init__.py:87-88`。如果两处都找不到，第二次 `import` 会抛出 `ModuleNotFoundError`，导入该包失败。

几点实际影响：

- 导入 `MCStructureManage` 会触发 `C_brotli.init()`；导入 `MCBEWorld` 会触发 `C_leveldb.init()`。在缺少对应平台的 `ABI_File` 或没有写权限时，控制台会先看到 traceback，然后才看是否回退成功。
- 成功导入后，包目录旁可能多出 `_brotli.pyd`、`_leveldb.pyd`（Windows）或 `.so`（Linux）。`app_building.py:37-39` 在打包前会显式删除这些复制出的 `_brotli.pyd`、`_leveldb.pyd`，说明该副作用是预期行为的一部分。
- 测试中安装的桩模块名为 `Command_Simulator_C_API._brotli` / `._leveldb`（`unit_tests/_bootstrap.py:87-97`），所以只是让加载器走到回退导入，并不阻止 `init()` 先尝试复制/编译本包的原生文件。
- `C_brotli` 在 Windows 上只有一个 `Win_amd64.pyd`，`init()` 不按 Python 小版本选择；`C_leveldb` 则只有 `<=3.8` 与 `>3.8` 两档。它们实际能导入哪些 Python 版本取决于二进制构建时的 ABI，静态阅读无法确认。仓库内的 `C_extension` 源码可用于重新构建。

#### 2.2.3 `ABI_File/` 清单

**`C_brotli/ABI_File/`**

| 文件 | 格式 | 用途 |
| --- | --- | --- |
| `Win_amd64.pyd` | PE（MZ 头） | Windows x64 的 `_brotli` 扩展 |
| `Linux_x86_64.pyd` | ELF | Linux x86_64 的 `_brotli` 扩展，复制后改名为 `_brotli.so` |
| `Linux_aarch64.build` | ZIP（PK 头，39 个条目） | Android aarch64 交叉编译所需的 `bin/temp.linux-aarch64-3.9/**` 对象文件 |

**`C_leveldb/ABI_File/`**

| 文件 | 格式 | 用途 |
| --- | --- | --- |
| `Win_amd64.pyd` | PE | Python > 3.8 的 Windows x64 `_leveldb` 扩展 |
| `Win_amd64_cp38.pyd` | PE | Python <= 3.8 的 Windows x64 `_leveldb` 扩展 |
| `Linux_aarch64.build` | ZIP（PK 头，51 个条目） | Android aarch64 交叉编译所需的 `build/temp.linux-aarch64-3.9/leveldb-mcpe/**` 对象文件 |

Android 的 ZIP 只包含对象文件，不包含现成的 `.so`；`init()` 靠本机的 `aarch64-linux-android-gcc/g++` 工具链链接。链接命令里对象文件路径固定为 `*-3.9` 目录，而 `-lpython` 的版本取运行时 `sys.version_info`（`C_brotli/__init__.py:26`、`C_leveldb/__init__.py:22-43`）。

### 2.3 纯 Python 模块的内部结构

- **Jsonc**：`JsoncParser.regex` 先匹配“字符串字面量”或“注释”，替换回调只删除注释分组；随后对结果再做一次相同的 `regex.sub`，最后 `json.loads`（`package/Py_module/Jsonc/parser.py:11-12`、`:27-42`、`:86-90`）。文件级入口在解析前检查路径、文件存在性与扩展名（`:65-80`），并固定以 UTF-8 打开（`:82`）。
- **Msgpack**：`fallback.py` 是完整的纯 Python 实现。`Packer._pack` 按类型分派并直接向 `BytesIO` 写 msgpack 头/数据；`Unpacker` 维护 `bytearray` 缓冲、检查点、`OutOfData` 回滚和 `max_*_len` 限制；`unpackb` 临时构造 `Unpacker` 一次性解包，检测到多余字节抛 `ExtraData`。`__init__.py` 只从 `fallback` 取三个符号（`Packer`、`Unpacker`、`unpackb`），**没有导入或用 C 扩展 `msgpack._cmsgpack`**（`package/Py_module/Msgpack/__init__.py:5`）。
- **SimplePNG**：内存布局是每行一个 `0x00` 过滤字节 + `width` 个 RGBA 像素，即每行 `1 + width * 4` 字节（`package/Py_module/SimplePNG/png.py:11`、`:31`、`:36`）。`get_pixel`/`set_pixel` 使用同一套偏移公式；`resize` 对目标像素取 `src = int(dst * src_size / dst_size)` 的最近邻；`save_as` 用 `zlib.compress` 压缩整块扫描线，并按 PNG 规范写入 IHDR（8 位、颜色类型 6）/IDAT/IEND 与 CRC（`:65-83`）。

## 3. 核心对象与属性

### 3.1 C_brotli

`C_brotli` 没有自定义类，唯一公开对象是模块级函数、常量、异常和版本号。包装层本身只做了转发和加载，参数校验、压缩失败由原生 `_brotli` 完成。

| 名称 | 类型/签名 | 值或返回 | 说明 |
| --- | --- | --- | --- |
| `version`、`__version__` | `str` | `_brotli.__version__` | 运行时取原生模块的版本字符串（`__init__.py:75`） |
| `MODE_GENERIC` | `int` | `0` | 通用数据压缩模式（`_brotli.MODE_GENERIC`） |
| `MODE_TEXT` | `int` | `1` | UTF-8 文本模式 |
| `MODE_FONT` | `int` | `2` | WOFF 2.0 字体模式 |
| `compress` | `compress(string: bytes, mode=MODE_GENERIC, quality=11, lgwin=22, lgblock=0) -> bytes` | `bytes` | 压缩字节串；参数非法或压缩失败抛 `error` |
| `decompress` | `decompress(bytes1: bytes) -> bytes` | `bytes` | 解压 Brotli 数据；失败抛 `error` |
| `error` | 异常类 | `_brotli.error` | 压缩/解压错误（`__init__.py:118-119`） |
| `GetPlatform` | `GetPlatform()` | `str` 或 `None` | 平台判定，见 §2.2.1 |
| `init` | `init()` | `None` | 原生库加载器；导入时自动调用 |

`compress` 参数含义（来自包装层 docstring，`C_brotli/__init__.py:82-104`）：

| 参数 | 类型 | 默认 | 取值/含义 |
| --- | --- | --- | --- |
| `string` | `bytes` | 无 | 待压缩数据 |
| `mode` | `int` | `MODE_GENERIC` | `MODE_GENERIC` / `MODE_TEXT` / `MODE_FONT` |
| `quality` | `int` | `11` | 0–11；越高越慢、压缩率越高 |
| `lgwin` | `int` | `22` | 窗口大小的以 2 为底对数，10–24 |
| `lgblock` | `int` | `0` | 最大输入块大小的对数，16–24；0 表示按 quality 自动选择 |

扩展的原生模块还提供 `Compressor` / `Decompressor` 流式类（`C_extension/C_brotli/_brotli.c:962-972`），但 `C_brotli/__init__.py` 没有转发这两个名字；通过本包无法访问它们。仓库内附带的 Brotli C 源码版本为 1.1.0（`C_extension/C_brotli/c/common/version.h:20-22`），运行时版本以 `_brotli.__version__` 为准。

### 3.2 C_leveldb

`C_leveldb/__init__.py` 从原生模块导出 5 个名字，并手写版本号 `__version__ = "0.0.1a"`（`package/Py_module/C_leveldb/__init__.py:90-97`）。

| 导出名 | 实际对象 | 说明 |
| --- | --- | --- |
| `LevelDB` | 数据库类 | 键值均为 `bytes` 的磁盘数据库 |
| `LevelDBException` | 异常类 | 所有 LevelDB 相关错误的基类 |
| `LevelDBEncrypted` | **异常类**（继承 `LevelDBException`） | 打开加密/Marketplace 世界时由原生扩展抛出；**不是加密数据库类** |
| `LevelDBIteratorException` | 异常类（继承 `LevelDBException`） | 迭代器已销毁或当前项无效时抛出 |
| `Iterator` | 迭代器类 | 不可从 Python 直接构造，由 `new_iterator()` 返回 |

上述异常与类定义可由随仓库的 Cython 源码核对：异常类在 `C_extension/C_leveldb/src/leveldb/_leveldb.pyx:42-56`，`Iterator` 在 `:74`，`LevelDB` 在 `:162`。注意 `package/Py_module/C_leveldb/__init__.pyi` 只声明了 `LevelDBException` 和 `LevelDB`，没有这三个名字（见 §5）。

#### 3.2.1 `LevelDB` 构造参数

`LevelDB.__init__` 的参数来自 `C_extension/C_leveldb/src/leveldb/_leveldb.pyx:170-245`，类型存根在 `package/Py_module/C_leveldb/__init__.pyi:11-24`。

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `path` | 必填 | 数据库目录路径（`str`） |
| `create_if_missing` | `False` | 目录不存在时是否创建；为 `False` 且目录不存在会抛 `LevelDBException` |
| `error_if_exists` | `False` | 数据库已存在时是否报错 |
| `paranoid_checks` | `None` | 传给 LevelDB 的校验选项；`None` 表示不覆盖默认值 |
| `write_buffer_size` | `None` | 写缓冲大小；`None` 时实现取 4 MiB（`:206-215`） |
| `max_open_files` | `None` | 最大打开文件数；`None` 表示保持默认 |
| `lru_cache_size` | `None` | 块缓存大小；`None` 时取 40 MiB |
| `block_size` | `None` | 数据块大小；`None` 时取 160 KiB |
| `block_restart_interval` | `None` | 块内重启点间隔 |
| `max_file_size` | `None` | 最大文件大小 |
| `bloom_filter_bits` | `0` | 大于 0 时创建 Bloom 过滤器 |

构造时若 `path` 不存在且 `create_if_missing` 为真，会先 `os.makedirs(path)`（`_leveldb.pyx:187-191`）；打开失败时会尝试修复损坏的数据库（`:235-241`），若状态为“Marketplace worlds are not supported.”则抛 `LevelDBEncrypted`（`:242-244`）。`LevelDB` 没有公开实例属性；内部持有 C++ 数据库指针、读写选项、互斥锁和迭代器弱引用集合。

#### 3.2.2 `LevelDB` 方法

下表综合 `package/Py_module/C_leveldb/__init__.pyi:25-39` 与扩展源码 `_leveldb.pyx`；以“*.pyx*”标注的方法在二进制扩展中存在，但不出现在本仓库的 `.pyi` 中。

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `close` | `close(compact: bool = False)` | `None` | 关闭数据库；`compact=True` 时先做全库压缩；重复调用无副作用；关闭后其他操作抛 `LevelDBException` |
| `compact` | `compact()`（*.pyx*） | `None` | 主动做一次全库压缩 |
| `get` | `get(key: bytes) -> bytes` | `bytes` | 读取键；键不存在抛 `KeyError`（不是 `LevelDBException`）；其他错误抛 `LevelDBException` |
| `put` | `put(key: bytes, val: bytes)` | `None` | 写入/覆盖一个键值对 |
| `putBatch` | `putBatch(data: Dict[bytes, bytes])` | `None` | 批量写入；扩展源码允许值为 `None` 表示批量删除（`_leveldb.pyx:306-327`），`.pyi` 未体现 |
| `delete` | `delete(key: bytes)` | `None` | 删除一个键（键不存在不报错） |
| `iterate` | `iterate(start: bytes = None, end: bytes = None)` | 生成器，产生 `(bytes, bytes)` | 按键序迭代；`end` 为**开区间上界**（`key >= end` 时停止，`_leveldb.pyx:374-386`） |
| `keys` | `keys()` | 生成器，产生 `bytes` | 全部键 |
| `items` | `items()` | 生成器，产生 `(bytes, bytes)` | 全部键值对 |
| `new_iterator` | `new_iterator()`（*.pyx*） | `Iterator` | 创建手动控制的迭代器；需自行 `seek*`/`next`/`valid` |
| `__contains__` | `key in db` | `bool` | 通过 `get()` 判断，键不存在返回 `False` |
| `__getitem__` | `db[key]` | `bytes` | 等价于 `get(key)`，缺失抛 `KeyError` |
| `__setitem__` | `db[key] = value` | `None` | 等价于 `put` |
| `__delitem__` | `del db[key]` | `None` | 等价于 `delete` |
| `__iter__` | `iter(db)` | 生成器 | 等价于 `keys()` |
| `__del__` | — | `None` | 对象销毁时调用 `close()` |

#### 3.2.3 `Iterator`

`Iterator` 由 `LevelDB.new_iterator()` 或内部生成器创建，直接执行 `Iterator()` 会抛 `RuntimeError("Iterator cannot be created from python")`（`_leveldb.pyx:78-79`）。

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `valid` | `valid()` | `bool` | 当前是否指向有效条目 |
| `seek_to_first` | `seek_to_first()` | `None` | 移到第一项 |
| `seek_to_last` | `seek_to_last()` | `None` | 移到最后一项 |
| `seek` | `seek(target: bytes)` | `None` | 移到 `target` 或其后的位置 |
| `next` | `next()` | `None` | 后移一项 |
| `prev` | `prev()` | `None` | 前移一项 |
| `key` | `key()` | `bytes` | 当前键；迭代器无效时抛 `LevelDBIteratorException` |
| `value` | `value()` | `bytes` | 当前值；迭代器无效时抛 `LevelDBIteratorException` |

迭代器被所属数据库关闭时会被销毁（`close()` 遍历 `WeakSet`，`_leveldb.pyx:253-261`）；此后调用上述方法抛 `LevelDBIteratorException`（`_leveldb.pyx:69-72`、`:96-99`）。

#### 3.2.4 异常层次

```text
Exception
└── LevelDBException
    ├── LevelDBEncrypted
    └── LevelDBIteratorException
```

- `get` 的“键不存在”是 `KeyError`，不是 `LevelDBException`（`_leveldb.pyx:294-297`）。
- 数据库关闭后再读写会抛 `LevelDBException("The database has been closed.")`（`_leveldb.pyx:157-160`）；`iterate` 等生成器要到开始迭代时才触发该异常；迭代器会抛 `LevelDBIteratorException`。
- `LevelDBEncrypted` 只在打开阶段因 `CURRENT` 无效（加密世界的文件头）触发，见 `_leveldb.pyx:243-244`。

### 3.3 Jsonc

`Jsonc` 导出 4 个名字（`package/Py_module/Jsonc/__init__.py:4-5`）：`JsoncParser`、`FileError`、`FunctionParameterError`、`ParserError`。`JsoncParser` 的内部状态只有类级正则，不需要实例化。

#### 3.3.1 `JsoncParser` 方法

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `parse_str` | `parse_str(_string: str) -> dict` | `dict` | 解析 JSON 字符串内容并移除注释；**没有 `@staticmethod` 装饰器**，应通过类调用；参数是 JSON 文本，不是文件路径 |
| `parse_file` | `parse_file(filepath: Union[str, os.PathLike]) -> dict` | `dict` | 读取 `.json`/`.jsonc` 文件并解析；静态方法 |
| `convert_to_json` | `convert_to_json(filepath: Union[str, os.PathLike], remove_file: bool = False) -> None` | `None` | 解析 `.jsonc` 后写出同名 `.json`；不写注释 |
| `convert_to_jsonc` | `convert_to_jsonc(filepath: Union[str, os.PathLike], remove_file: bool = False)` | `None` | 解析 `.json` 后写出同名 `.jsonc`；只换扩展名，不生成注释；静态方法 |

所有带 `filepath` 的方法都会先尝试 `os.fspath(filepath)`，传入不可路径化的对象抛 `FunctionParameterError`；空路径也抛 `FunctionParameterError`（`parser.py:65-74`、`:107-116`、`:151-160`）。`parse_file` 额外要求路径存在且是文件、扩展名必须是 `json` 或 `jsonc`（区分大小写，`:76-80`）。`convert_to_json` / `convert_to_jsonc` 还额外检查 `remove_file` 必须是 `bool`（`:118-123`、`:162-167`）。

#### 3.3.2 异常

| 异常 | 继承 | 触发条件 |
| --- | --- | --- |
| `FunctionParameterError` | `Exception` | 参数类型错误、路径为空、`remove_file` 非 `bool`、`parse_str` 传非 `str` |
| `FileError` | `Exception` | `parse_file` 路径不存在/不是文件、扩展名不被支持；转换时目标文件已存在 |
| `ParserError` | `Exception` | 去除注释后的文本不能通过 `json.loads`（包括空字符串、JSON 语法错误等） |

`FunctionParameterError.__str__` 返回构造时传入的第一条消息（`package/Py_module/Jsonc/errors.py:6-11`）；`FileError`、`ParserError` 没有额外字段。

#### 3.3.3 注释剥离规则与边界

`JsoncParser.regex`（`parser.py:11`）的含义是：

```python
(\".*?\"|\'.*?\')|(/\*.*?\*/|//[^\r\n]*$)
```

配合 `re.MULTILINE | re.DOTALL`：第一分组匹配双引号或单引号字符串并原样保留；第二分组匹配 `/* ... */` 块注释或行尾的 `// ...` 行注释并输出空串。这样字符串里的 `//` 不会被当成注释（例如 `https://example.com//path`），而真实的注释会被删除。字符串只按“从引号到下一个引号”的非贪婪方式识别，**不处理 `\"` 转义和 `\\`**，具体后果见 §5。

此外，`parse_str` 的参数文档写的是“path to file”和“为空时抛 `FunctionParameterError`”，但实现只检查 `type(_string) != str`（`parser.py:19-25`、`:33-36`），空字符串会落到 `json.loads` 的错误包装里，最终抛 `ParserError`。`parse_str` 没有 `@staticmethod`（`:14`），通过类调用可用，通过实例调用会把实例自身当成 `_string`。`parse_file` 与两个 `convert_*` 都是 `@staticmethod`。

### 3.4 Msgpack

这是随仓库引入的 **msgpack 1.1.2 的 pure-Python fallback 实现**（版本号硬编码在 `package/Py_module/Msgpack/__init__.py:7-8`）。`__init__.py` 从 `fallback` 导入 `Packer`、`Unpacker`、`unpackb`，从 `ext` 导入 `ExtType`、`Timestamp`，并用 `from .exceptions import *` 导出所有解包异常；没有 `_cmsgpack` 扩展的导入。

#### 3.4.1 顶层 API

| 名称 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `version` | 元组 `(1, 1, 2)` | 元组 | 版本 |
| `__version__` | 字符串 `"1.1.2"` | 字符串 | 版本 |
| `pack`、`dump` | `pack(o, stream, **kwargs)` | `None` | 构造 `Packer(**kwargs)`，把 `packer.pack(o)` 写入 `stream` |
| `packb`、`dumps` | `packb(o, **kwargs)` | `bytes` | 一次性打包 |
| `unpack`、`load` | `unpack(stream, **kwargs)` | `object` | 读取 `stream.read()` 的全部字节后调用 `unpackb`；不是流式接口 |
| `unpackb`、`loads` | `unpackb(packed, **kwargs)` | `object` | 一次性解包；多余字节抛 `ExtraData`，数据不完整抛 `ValueError`，嵌套过深抛 `StackError` |

`load`/`loads`/`dump`/`dumps` 是兼容 simplejson、marshal、pickle 风格的别名（`__init__.py:41-46`）。`unpack` 会把流一次性读完，因此对“多个 msgpack 对象拼接”的输入需要改用 `Unpacker`。

#### 3.4.2 `Packer` 选项与方法

构造签名：`Packer(*, default=None, use_single_float=False, autoreset=True, use_bin_type=True, strict_types=False, datetime=False, unicode_errors=None, buf_size=None)`（`fallback.py:653-664`）。

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| `default` | `None` | 遇到不支持类型时调用的转换函数 |
| `use_single_float` | `False` | `True` 时 float 用 32 位，否则用 64 位 |
| `autoreset` | `True` | 每次 `pack` 后返回缓冲内容并清空；`False` 时需要 `bytes()`/`reset()` |
| `use_bin_type` | `True` | `bytes` 用 bin 类型（spec 2.0），`str` 启用 str8 类型 |
| `strict_types` | `False` | `True` 时使用精确类型检查（子类不按父类打包，tuple 不按 list 打包） |
| `datetime` | `False` | `True` 时把带 `tzinfo` 的 `datetime` 打成 `Timestamp` |
| `unicode_errors` | `None` | 编码字符串时的错误处理，默认 `"strict"` |
| `buf_size` | `None` | 仅 C 实现使用的内部缓冲参数；纯 Python 实现忽略它 |

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `pack` | `pack(obj)` | `bytes` 或 `None` | `autoreset=True` 返回字节；否则写入内部缓冲并返回 `None` |
| `pack_map_pairs` | `pack_map_pairs(pairs)` | `bytes` 或 `None` | 打包 map 的键值对序列 |
| `pack_array_header` | `pack_array_header(n)` | `bytes` 或 `None` | 写数组头；`n >= 2**32` 抛 `ValueError` |
| `pack_map_header` | `pack_map_header(n)` | `bytes` 或 `None` | 写 map 头；`n >= 2**32` 抛 `ValueError` |
| `pack_ext_type` | `pack_ext_type(typecode, data)` | `None` | 写扩展类型；`typecode` 须为 0–127 的 int，`data` 须为 bytes |
| `bytes` | `bytes()` | `bytes` | 取内部缓冲内容 |
| `reset` | `reset()` | `None` | 清空内部缓冲（`autoreset=False` 时有用） |
| `getbuffer` | `getbuffer()` | memoryview | 内部缓冲视图 |

`Packer` 没有公开属性；缓冲、选项均保存在内部字段。`pack` 出错时会重置内部缓冲再抛出异常（`fallback.py:800-809`）。

#### 3.4.3 `Unpacker` 选项与方法

构造签名：`Unpacker(file_like=None, *, read_size=0, use_list=True, raw=False, timestamp=0, strict_map_key=True, object_hook=None, object_pairs_hook=None, list_hook=None, unicode_errors=None, max_buffer_size=100*1024*1024, ext_hook=ExtType, max_str_len=-1, max_bin_len=-1, max_array_len=-1, max_map_len=-1, max_ext_len=-1)`（`fallback.py:226-246`）。

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| `file_like` | `None` | 提供 `.read(n)` 的流；给出后不能用 `feed()`，改为按需读取 |
| `read_size` | `0` | 每次从流读取的字节数；0 表示 `min(max_buffer_size, 16*1024)`；不得大于 `max_buffer_size` |
| `use_list` | `True` | 数组解成 `list`，否则解成 `tuple` |
| `raw` | `False` | `True` 时 raw 解成 `bytes`，否则按 UTF-8 解成 `str` |
| `timestamp` | `0` | 0→`Timestamp`，1→float 秒，2→int 纳秒，3→`datetime`（UTC） |
| `strict_map_key` | `True` | 只允许 `str`/`bytes` 作为 map 键 |
| `object_hook` / `object_pairs_hook` | `None` | 解出 map 后的回调，二者互斥 |
| `list_hook` | `None` | 解出数组后的回调 |
| `unicode_errors` | `None` | 解码字符串的错误处理，默认 `"strict"` |
| `max_buffer_size` | `100*1024*1024` | 缓冲上限；超出抛 `BufferFull`；0 在实现中表示 `2**31-1`（文档写的是 `2**32-1`） |
| `ext_hook` | `ExtType` | 非时间戳扩展类型的构造回调 |
| `max_str_len` / `max_bin_len` / `max_array_len` / `max_map_len` / `max_ext_len` | `-1` | 各类长度上限；`-1` 时分别回落到 `max_buffer_size`（map 为 `max_buffer_size // 2`） |

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `feed` | `feed(next_bytes)` | `None` | 追加待解数据；流模式下不可用；超出缓冲上限抛 `BufferFull` |
| `unpack` | `unpack()` | `object` | 解出下一个对象；数据不足抛 `OutOfData` |
| `skip` | `skip()` | `None` | 跳过下一个对象 |
| `read_array_header` | `read_array_header()` | `int` | 只读数组头并返回元素数；非数组抛 `ValueError("Expected array")` |
| `read_map_header` | `read_map_header()` | `int` | 只读 map 头并返回键值对数；非 map 抛 `ValueError` |
| `read_bytes` | `read_bytes(n)` | `bytearray` 切片 | 直接读取 n 字节，不检查是否足以构成完整对象 |
| `tell` | `tell()` | `int` | 已消费的字节偏移 |
| `__iter__` / `__next__` | `iter(unpacker)` | 迭代 | 循环解出对象；`OutOfData` 在迭代时转为 `StopIteration` |

`Unpacker` 用 `feed()` 模式时，`unpack()` 遇到数据不足会抛 `OutOfData` 并回滚到检查点；用文件流模式时则主动补读。包内没有公开的缓冲/偏移属性，可通过 `tell()` 查询消费位置。

#### 3.4.4 异常与扩展类型

| 名称 | 继承 | 触发/含义 |
| --- | --- | --- |
| `UnpackException` | `Exception` | 解包相关异常基类（并非所有解包错误都继承它） |
| `BufferFull` | `UnpackException` | `feed` 后缓冲超过上限 |
| `OutOfData` | `UnpackException` | 数据不完整 |
| `FormatError` | `ValueError`、`UnpackException` | msgpack 头部不合法 |
| `StackError` | `ValueError`、`UnpackException` | 嵌套过深（`RecursionError` 转换而来） |
| `ExtraData` | `ValueError`（`UnpackValueError`） | 一次性解包后还有多余字节；含 `.unpacked`、`.extra` |
| `UnpackValueError` | `ValueError` | 为兼容保留的别名 |
| `PackException` / `PackValueError` / `PackOverflowError` | `Exception` / `ValueError` / `OverflowError` | 废弃别名，分别是内建异常本身 |

`ExtType` 是 `namedtuple("ExtType", "code data")` 的子类：`code` 必须是 0–127 的 `int`，`data` 必须是 `bytes`，否则抛 `TypeError` 或 `ValueError`（`package/Py_module/Msgpack/ext.py:6-16`）。

`Timestamp` 是 msgpack 时间戳扩展类型（EXT code `-1`），字段为 `seconds`、`nanoseconds`，`__slots__` 仅此两个；构造时要求 `seconds` 为 `int`、`nanoseconds` 为 0–999,999,999 的 `int`。可用方法：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `from_bytes` | `Timestamp.from_bytes(b)` | `Timestamp` | 解析 32/64/96 位时间戳负载；长度不符抛 `ValueError` |
| `to_bytes` | `to_bytes()` | `bytes` | 按 32/64/96 位自动选择编码 |
| `from_unix` | `Timestamp.from_unix(unix_sec)` | `Timestamp` | 从 POSIX 秒数（int/float）创建 |
| `to_unix` | `to_unix()` | `float` | 转 POSIX 秒 |
| `from_unix_nano` | `Timestamp.from_unix_nano(unix_ns)` | `Timestamp` | 从 POSIX 纳秒创建 |
| `to_unix_nano` | `to_unix_nano()` | `int` | 转 POSIX 纳秒 |
| `to_datetime` | `to_datetime()` | `datetime`（UTC） | 转 UTC `datetime` |
| `from_datetime` | `Timestamp.from_datetime(dt)` | `Timestamp` | 从带时区的 `datetime` 创建；取整秒和微秒×1000 |

### 3.5 SimplePNG

类定义在 `package/Py_module/SimplePNG/png.py`，`__init__.py` 只导出 `SimplePNG`。构造方式：`SimplePNG(width: int, height: int)`（`png.py:8-11`）。

#### 3.5.1 属性

| 属性 | 类型 | 含义 |
| --- | --- | --- |
| `width` | `int` | 图像宽度（只读属性，返回 `math.floor(width)`） |
| `height` | `int` | 图像高度（只读属性，返回 `math.floor(height)`） |
| `size` | `Tuple[int, int]` | `(width, height)`（只读属性） |
| `memory_view` | `memoryview` | 内部 `bytearray` 的视图，可直接读写；只读属性名，但视图内容可变 |

内部像素数据没有公开属性，通过 `memory_view` 暴露；每行首字节是 PNG 过滤类型，构造出的图像全部为 `0`（无过滤）。因此整个缓冲长度为 `(width * 4 + 1) * height`。注意 `width`/`height` 属性虽然做了 `math.floor`，`__pixels` 的分配仍使用原始 `width`/`height` 参数（见 §5）。

#### 3.5.2 方法

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `get_pixel` | `get_pixel(x: int, y: int) -> Tuple[int, int, int, float]` | `(r, g, b, a)` | r/g/b 为 0–255 的整数，a 为 0–1 的浮点数（存储字节除以 255）；无边界检查 |
| `set_pixel` | `set_pixel(x: int, y: int, rgba: Tuple[int, int, int, float])` | `None` | 写入 r/g/b 字节，alpha 用 `int(a * 255)` 量化；无边界检查，r/g/b 越界时 `bytearray` 抛 `ValueError`，非整数抛 `TypeError` |
| `resize` | `resize(width: int, height: int) -> SimplePNG` | 新 `SimplePNG` | 最近邻缩放，返回新对象，不修改原图 |
| `save_as` | `save_as(buffer: Union[str, IOBase, BytesIO])` | `None` | 写出 PNG；`str` 视为文件路径，否则若为可写对象则直接写入；见 §5 的 `bytes` 分支 |

`resize` 的目标位置按 `src_x = int(dst_x * src_width / dst_width)`、`src_y` 同理选取源像素，并对下标做 `min(..., src_size - 1)` 保护（`png.py:43-57`）。`save_as` 写出的 IHDR 固定为位深 8、颜色类型 6（RGBA），不写其他可选块（`png.py:70-83`）。

## 4. API 调用方法

### 4.1 推荐导入路径

```python
from package.Py_module import C_brotli, C_leveldb, Jsonc, SimplePNG
from package.Py_module.C_brotli import compress, decompress, error
from package.Py_module.C_leveldb import (
    LevelDB, LevelDBException, LevelDBEncrypted,
    LevelDBIteratorException, Iterator,
)
from package.Py_module.Jsonc import (
    JsoncParser, FileError, FunctionParameterError, ParserError,
)
from package.Py_module.Msgpack import (
    pack, packb, unpack, unpackb, Packer, Unpacker,
    ExtType, Timestamp, ExtraData, OutOfData, FormatError, StackError,
)
from package.Py_module.SimplePNG import SimplePNG
```

### 4.2 C_brotli 用法

```python
from package.Py_module import C_brotli as brotli

raw = b"hello" * 100
packed = brotli.compress(raw, quality=6)
restored = brotli.decompress(packed)

print(brotli.version, len(raw), len(packed))
```

配合 BDX 格式时通常由 `MCStructureManage` 间接调用；若需要手动读写 BDX，可以用 `BDX_File`：

```python
import io
from package.MCStructureManage.StructureBDX import BDX_File

bdx = BDX_File.from_buffer("demo.bdx")  # 需要真实 BDX 文件
out = io.BytesIO()
bdx.save_as(out)                        # 写出 b"BD@" + brotli(quality=6)
```

常见错误：

- 传给 `compress`/`decompress` 的不是 `bytes` 或数据损坏时，捕获 `brotli.error`（它由原生扩展提供，不是 `ValueError`）。
- 原生扩展不可用时，`C_brotli` 的导入会在控制台打印 traceback；单看这一现象不能判断后续结构解析一定失败，因为还可能走 `Command_Simulator_C_API` 回退。

### 4.3 C_leveldb 用法

```python
import tempfile
from package.Py_module.C_leveldb import LevelDB

with tempfile.TemporaryDirectory() as path:
    db = LevelDB(path, create_if_missing=True)
    try:
        db.put(b"key", b"value")
        print(db.get(b"key"))          # b"value"
        print(b"key" in db)            # True
        db.putBatch({b"a": b"1", b"b": b"2"})
        for key, value in db.iterate(b"a", b"c"):
            print(key, value)
    finally:
        db.close(compact=True)
```

说明：

- 打开不存在的目录时必须传 `create_if_missing=True`，否则抛 `LevelDBException`；目录下已有数据库时该参数不会报错。
- `get()` 键不存在抛 `KeyError`，不是 `LevelDBException`；判断存在性可以优先用 `key in db`。
- `putBatch` 的字典可以带 `None` 值表示删除（以扩展源码为准，`.pyi` 未声明这一点）。
- `iterate(start, end)` 的 `end` 是不包含的上界；不传 `start`/`end` 则遍历全部。
- 数据库对象关闭后，继续读写会抛 `LevelDBException`；不要保留迭代器跨 `close()` 使用。

对接 `MCBEWorld` 时一般不直接碰 `LevelDB`，而是：

```python
from package import MCBEWorld

world = MCBEWorld.World("path/to/real_world")  # 不存在时会被创建为空白世界
try:
    print(world.world_db.keys())
    print(world.get_chunk(0, 0, 0))
finally:
    world.close()
```

`World` 构造时会先做网易存档解密（若检测到），再用 `LevelDB(..., create_if_missing=True)` 打开数据库；实现细节见 [MCBEWorld.md](MCBEWorld.md)。若绕过 `World` 直接打开加密世界，可能收到 `LevelDBEncrypted` 异常：

```python
try:
    db = LevelDB("encrypted_world/db")
except LevelDBEncrypted:
    # 先按 MCBEWorld 的流程读取密钥、解密 db/ 后再打开
    ...
```

### 4.4 Jsonc 用法

```python
from package.Py_module import Jsonc

text = '''// 头注释
{
  "url": "https://example.com//path",
  "value": /* 内联注释 */ 1
}
'''
data = Jsonc.JsoncParser.parse_str(text)
assert data["url"] == "https://example.com//path"
```

读取文件并转换：

```python
from pathlib import Path
from package.Py_module.Jsonc import JsoncParser

src = Path("tmp/manifest.jsonc")
src.parent.mkdir(exist_ok=True)
src.write_text("// demo\n{\"format_version\": 2}", encoding="utf-8")

JsoncParser.convert_to_json(src)       # 生成 tmp/manifest.json，保留 .jsonc
```

在 `GameClass` 中，项目通过 `thread.py` 的 `jsonc` 别名调用（例如 `jsonc.JsoncParser.parse_file(manifest_path)`，`main_source/bedrock_edition/GameClass/thread.py:82`）。手动使用时优先直接导入 `package.Py_module.Jsonc`，避免连带导入 `GameClass` 的其他依赖。

常见限制：

- `parse_file` 只接受扩展名 `json`/`jsonc`（区分大小写），路径可用 `str` 或 `os.PathLike`；其他扩展名抛 `FileError`。
- 解析器是 JSONC 的“去注释 + 标准 `json`”实现，不处理尾随逗号、单引号字符串（虽然正则能匹配，但仍要 `json.loads` 接受）、BOM 等。UTF-8 BOM 会保留为文本开头，`json.loads` 会失败并被包装为 `ParserError`。
- `convert_to_json`/`convert_to_jsonc` 写出的内容由 `json.dumps(data, indent=2)` 生成，非 ASCII 字符默认会被转义为 `\uXXXX`，且 `convert_to_jsonc` 不会插入任何注释。输入文件扩展名应与目标相反，否则目标路径等于源路径，可能触发 `FileError` 或删除/重写源文件（见 §5）。

### 4.5 Msgpack 用法

```python
from package.Py_module.Msgpack import packb, unpackb

blob = packb({"size": (16, 16, 16), "flag": True})
obj = unpackb(blob)
print(obj)           # tuple 默认解为 list
```

扩展类型和时间戳：

```python
from package.Py_module.Msgpack import ExtType, Timestamp, packb, unpackb

ext = unpackb(packb(ExtType(42, b"data")))
assert ext.code == 42 and ext.data == b"data"

stamp = Timestamp(1700000000, 123)
assert unpackb(packb(stamp)) == stamp
```

流式/分块解包：

```python
from io import BytesIO
from package.Py_module.Msgpack import Packer, Unpacker

data = Packer().pack(1) + Packer().pack("two")

unpacker = Unpacker(BytesIO(data))
print(unpacker.unpack())         # 1
print(unpacker.unpack())         # "two"

unpacker2 = Unpacker()
unpacker2.feed(data)
print(list(unpacker2))           # [1, "two"]
```

`strict_map_key` 默认开启；项目旧结构缓存树用 `strict_map_key=False` 读取数字键的 map（`structure_file/MCStructureManageCache/StructureNEXUS_NP/nexus_np.py:92-106`；同一文件 `:211` 用 `use_bin_type=True` 打包），但该缓存树的相对导入路径当前不可用，见下：

```python
from package.Py_module.Msgpack import packb, unpackb

unpackb(packb({1: "x"}))                         # 抛 ValueError
unpackb(packb({1: "x"}), strict_map_key=False)   # {1: "x"}
```

关于仓库内的实际使用：

- `unit_tests/test_18_utilities.py:16` 直接导入本包测试基本类型、容器、扩展类型、时间戳、流式 API、`ExtraData`/`UnpackValueError`。
- `structure_file/MCStructureManageCache/` 的 `StructureBDS/bds.py:8`、`StructureMCFUNZIP/mcfunzip.py:8`、`StructureNEXUS_NP/nexus_np.py:8` 尝试 `from ...Py_module import msgpack`，从该文件的相对层级计算（`StructureNEXUS_NP` → `MCStructureManageCache` → `structure_file`）会寻找 `structure_file/Py_module`，而仓库中不存在该目录；导入失败后回退到顶层 `import msgpack`。`unit_tests/README.md:78` 也把该目录描述为“是待复制进 `package/` 的缓存副本，当前导入路径不可用”。因此**当前生产路径没有实际使用 `package.Py_module.Msgpack`**，它主要由单元测试覆盖。
- `Msgpack/readme.md` 描述的是上游 `pip install msgpack` 与 C 扩展的使用方式，不能当作本包安装方式；本包只提供 fallback 实现。

### 4.6 SimplePNG 用法

```python
from io import BytesIO
from package.Py_module.SimplePNG import SimplePNG

img = SimplePNG(2, 2)
img.set_pixel(0, 0, (255, 0, 0, 1.0))

scaled = img.resize(4, 4)
print(scaled.get_pixel(0, 0))    # (255, 0, 0, 1.0)

buf = BytesIO()
scaled.save_as(buf)
with open("red.png", "wb") as f:
    f.write(buf.getvalue())
```

直接写 `memory_view`（GUI 2D 预览的做法）：

```python
img = SimplePNG(3, 2)
mv = img.memory_view

for y in range(img.height):
    for x in range(img.width):
        i = y * (1 + img.width * 4) + 1 + x * 4
        mv[i:i + 4] = bytes((x * 100, y * 100, 0, 255))
```

说明：

- 坐标 `(0, 0)` 位于左上角，`x` 沿行方向、`y` 沿列方向；索引必须满足 `0 <= x < width`、`0 <= y < height`。
- `set_pixel` 的 alpha 是 0–1 的浮点数，内部量化为 `int(a * 255)`；`get_pixel` 再除以 255，因此存在 1/255 的量化误差。直接写 `memory_view` 时 alpha 是 0–255 的字节。
- `save_as` 的路径参数只接受 `str`，`pathlib.Path` 会被当作流式对象而失败；需要路径时先 `str(path)`。
- `save_as` 写出的 PNG 是标准 8 位 RGBA，但只有 IHDR/IDAT/IEND，没有其他辅助块；像素过滤类型全部为 0，图像本身是全透明/全黑，直到写入像素数据。

### 4.7 测试覆盖

`unit_tests/test_18_utilities.py` 按四个测试类覆盖本组纯 Python 模块：

| 测试类 | 覆盖内容 |
| --- | --- |
| `JsoncParseStringTest`（`:20`） | 普通 JSON、行注释、块注释、字符串内 `//` 保留、非字符串参数异常、畸形 JSON 异常 |
| `JsoncFileTest`（`:45`） | `.jsonc`/`.json` 读取、缺失文件、非法扩展名、`convert_to_json` 保留/删除源文件、目标已存在报错、`convert_to_jsonc` |
| `MsgpackTest`（`:97`） | 基本类型、容器、空容器、`ExtType`、`Timestamp`、`Packer`/`Unpacker`、流式 `unpack()`、`ExtraData`、非法数据 |
| `SimplePngTest`（`:144`） | 属性与 `memory_view` 长度、像素往返、最近邻缩放、PNG 结构与 IDAT 解压校验 |

`unit_tests/_bootstrap.py` 的作用是给没有原生扩展的环境提供最小桩：

- `install_stubs()` 将 `Command_Simulator_C_API`、`._brotli`、`._leveldb`、`.MCBEWorld_C_API`、`.MCBEStructure_C_API` 注入 `sys.modules`（`:87-97`），其中 LevelDB 的桩类在构造时直接抛 `NotImplementedError`（`:51-69`）。
- `_probe_packaged_brotli()` 会实际导入 `package.Py_module.C_brotli`，用一次真实压缩/解压判断是否可用（`:100-116`），结果写入 `HAS_BROTLI`；`test_08_structure.py:75` 与 `test_17_structures.py:187` 用该标志跳过需要 BDX 的测试。
- `unit_tests/support.py` 在导入时先读取 `_bootstrap` 并调用 `install_stubs()`（`unit_tests/support.py:29-31`），因此即使 `test_18_utilities.py` 只测纯 Python 模块，也会经过 C_brotli 的加载/探测流程。
- `test_18_utilities.py` 不涉及 C_brotli/C_leveldb；除 `_bootstrap` 的 brotli 探测外，测试套件没有断言真实原生加载，也没有 LevelDB 数据库读写用例。`unit_tests/README.md:73-79` 明确说明 worlds 相关测试需要 leveldb 原生扩展，当前不覆盖 `world.py`。

按 `unit_tests/README.md` 的约定，可单独运行该模块：

```text
python run_tests.py test_18_utilities
```

### 4.8 跨模块常见坑

- **加载与导入**：在未提供对应 `ABI_File` 的平台上导入 `MCStructureManage`/`MCBEWorld` 会先看到原生加载 traceback；如只需使用纯 Python 子库（Jsonc/Msgpack/SimplePNG），分别导入它们，不要导入父包。
- **文件副作用**：源码目录在 Windows 上导入后会出现 `_brotli.pyd`、`_leveldb.pyd`；如果工作区只读，加载器复制失败，后端只能依赖 `Command_Simulator_C_API` 或失败。`app_building.py` 在打包前会删除这两个文件。
- **异常类型**：brotli 用 `brotli.error`，LevelDB 的缺键是 `KeyError`，Jsonc 的参数错误/文件错误/解析错误是三个不同异常，Msgpack 的 `FormatError` 同时是 `ValueError` 和 `UnpackException`。不要笼统用 `except Exception` 掩盖这些区别。
- **数据表示**：`Packer` 默认 `use_bin_type=True`、`Unpacker` 默认 `raw=False`；`str` 与 `bytes` 在解包后会按 `raw` 选项反转。`SimplePNG` 内部 alpha 是字节，但 `get_pixel`/`set_pixel` 的 alpha 是浮点数。
- **迭代器边界**：`LevelDB.iterate(start, end)` 的 `end` 不包含；`SimplePNG.get_pixel` 没有边界检查，越界可能静默写到相邻字节而不是立即报错。

