# `package` 依赖库总览

`package/` 是 Command_Simulator 的底层库集合，与 Tk 界面无直接耦合（除 `tk_tool` 外），可被 `main_source/bedrock_edition`、扩展包和独立脚本复用。它没有顶层 `__init__.py`（Python 3 命名空间包），各子库按 `from package import ...` 或 `from package.<subpackage> import ...` 导入。

> 本目录文档基于静态阅读整理，未修改任何源文件。问题汇总见 [../issues.md](../issues.md)。

## 1. 子库一览

| 子库/模块 | 作用 | 依赖 | 文档 |
| --- | --- | --- | --- |
| `python_nbt/` | NBT 标签、SNBT、二进制/文本编解码、`RootNBT`、Builder | 标准库 | [python_nbt.md](python_nbt.md) |
| `Py_module/C_brotli` | Brotli 压缩/解压（原生扩展加载器） | 原生 `_brotli` | [Py_module.md](Py_module.md) |
| `Py_module/C_leveldb` | LevelDB 读写（原生扩展加载器） | 原生 `_leveldb` | [Py_module.md](Py_module.md) |
| `Py_module/Jsonc` | 带注释 JSON 解析 | 标准库 `re` | [Py_module.md](Py_module.md) |
| `Py_module/Msgpack` | MessagePack 纯 Python 实现（fallback） | 标准库 | [Py_module.md](Py_module.md) |
| `Py_module/SimplePNG` | 简单 RGBA 位图与 PNG 写出 | 标准库 `zlib/struct` 等 | [Py_module.md](Py_module.md) |
| `MCBELab/` | 基岩版方块/物品/实体数据表与转换函数 | `python_nbt`、资源 JSON | [MCBELab.md](MCBELab.md) |
| `MCBEWorld/` | 基岩版存档（LevelDB）读取/写入与基类型 | `python_nbt`、`C_leveldb`、`MCBELab` | [MCBEWorld.md](MCBEWorld.md) |
| `MCCommandParser/` | MCBE 命令词法/语法解析与补全 | 标准库 | [MCCommandParser.md](MCCommandParser.md) |
| `MCStructureManage/` | 结构文件通用对象、编解码器与格式层 | `python_nbt`、`MCBELab`、`C_brotli` | [MCStructureManage.md](MCStructureManage.md)、[MCStructureManage_formats.md](MCStructureManage_formats.md) |
| `file_operation.py` | 文件/目录递归操作、`PathSandBox` | 标准库 | [utilities.md](utilities.md) |
| `tk_tool.py` | Tk 通用控件（菜单、弹窗、行号、滚动容器等） | `tkinter` | [utilities.md](utilities.md) |
| `connent_API.py` | AES 实现、QQ 分享解析、网络请求与登录配置常量 | 标准库 | [utilities.md](utilities.md) |

## 2. 依赖关系

```text
                  ┌──────────────┐
                  │  python_nbt  │◄──────────────┐
                  └──────┬───────┘               │
                         │                       │
        ┌────────────────┼────────────────┐      │
        ▼                ▼                ▼      │
   MCBELab          MCBEWorld       MCStructureManage
        │                │                │
        └────────┬───────┘                │
                 ▼                        ▼
          Py_module/C_leveldb        Py_module/C_brotli

  MCCommandParser（独立，仅标准库）
  file_operation / tk_tool / connent_API（独立工具）
```

- `MCBELab/__init__.py`、`MCBEWorld/__init__.py`、`MCStructureManage/__init__.py` 都通过相对导入使用 `package.python_nbt`；因此它们必须作为 `package` 的子包导入，不能在 `package/` 目录内直接作为顶层模块运行。
- `MCStructureManage` 在导入时加载 `C_brotli`，`MCBEWorld` 在导入时加载 `C_leveldb`，`MCStructureManage/C_API`、`MCBEWorld/C_API` 会加载各自的原生扩展。原生加载器在 Windows/Android/Linux 上尝试从同级 `ABI_File/` 复制 `.pyd`/`.so` 到包目录（或 `site-packages/Command_Simulator_C_API`），复制失败时打印 traceback，然后可能退回 `Command_Simulator_C_API.<name>` 导入。测试通过 `unit_tests/_bootstrap.py` 注入桩模块来避免真实依赖。

## 3. 原生扩展与 ABI 文件

`package/Py_module/C_brotli`、`package/Py_module/C_leveldb`、`package/MCBEWorld/C_API`、`package/MCStructureManage/C_API` 都有类似的 `GetPlatform()` + `init()` 逻辑：

1. 用 `platform.uname()`/`getprop` 判断 `windows_amd64`、`android`、`linux_amd64`、`linux_arm64`。
2. 根据 Python 版本选择 `ABI_File/` 下的预编译扩展（例如 `Win_amd64.pyd`、`Win_amd64_cp38.pyd`、`Linux_x86_64.pyd`、`Linux_aarch64.build`）。
3. 比较 MD5，必要时复制到目标路径（Android 下会解压 `Linux_aarch64.build` 并调用交叉编译器）。
4. 导入 `_brotli`/`_leveldb`/`MCBEWorld_C_API`/`MCBEStructure_C_API`；失败时回退到 `Command_Simulator_C_API.*`。

这意味着：

- 文档/脚本在缺少原生扩展的环境中使用这些库时，可能会看到加载器打印的 traceback；这不等于 Python 代码语法错误。
- 测试/CI 应优先使用 `unit_tests/_bootstrap.py` 的 `install_stubs()`。
- 在仓库内直接运行脚本时，当前工作目录会影响相对路径资源加载（例如 `ExecuteChange` 依赖 `package/MCBELab/res/blockstate.json`）；`run_tests.py` 会切到仓库根目录。

## 4. 典型组合用法

### 4.1 命令解析

```python
from package import MCCommandParser

result = MCCommandParser.Start_Tokenizer_V2("setblock ~ ~ ~ stone", (1, 20, 0))
print(result.success, result.handle)
for token in result.tokens:
    print(token["type"], repr(token["token"]), token["start"], token["end"])
```

`ParserResult` 的关键字段、错误/补全候选和旧版 `Start_Tokenizer` 的差异见 [MCCommandParser.md](MCCommandParser.md)。`bedrock_edition` 的 `CommandManager.compile()` 正是通过 `Start_Tokenizer_V2` 把命令交给 `CommandClass.Start_Compile()`。

### 4.2 结构文件读写

```python
from package import MCStructureManage

structure = MCStructureManage.CommonStructure.from_buffer("demo.mcstructure")
print(structure.size, len(structure.block_palette), len(structure.entity_nbt))

block = structure.get_block(0, 0, 0)
structure.save_as("copy.mcstructure", MCStructureManage.Codecs.MCSTRUCTURE)
```

`from_buffer` 省略 `Decoder` 时会自动探测格式；`save_as` 需要显式编码器类（或使用 `MCStructureManage.Codecs` 中的注册项）。格式对象和操作码见 [MCStructureManage_formats.md](MCStructureManage_formats.md)。

### 4.3 NBT

```python
from package import python_nbt as nbt

root = nbt.read_from_nbt_file("playerdata.nbt", zip_mode="gzip", byteorder="little")
compound = root.get_tag()
print(compound["Identifier"].value)
```

### 4.4 基岩数据转换

```python
from package import MCBELab

block_id, states = MCBELab.TransforBlock("stone", 0)
data_value = MCBELab.TransforDatavalue("minecraft:stone", {"stone_type": "stone"})
```

`MCBELab` 的资源文件位于 `package/MCBELab/res/`，不同版本的数据表在导入时全部载入内存。各函数的参数形态、返回值和注意事项见 [MCBELab.md](MCBELab.md)。

## 5. 文档阅读顺序建议

1. 从 [python_nbt.md](python_nbt.md) 开始（结构、存档、实体都依赖 NBT）。
2. 再看 [MCBELab.md](MCBELab.md) 与 [MCStructureManage.md](MCStructureManage.md)，理解“方块状态/NBT/结构文件”的表示。
3. 需要解析命令时看 [MCCommandParser.md](MCCommandParser.md)。
4. 需要读写真实基岩版存档时看 [MCBEWorld.md](MCBEWorld.md)。
5. 工具与 GUI 支撑看 [utilities.md](utilities.md) 和 [Py_module.md](Py_module.md)。
