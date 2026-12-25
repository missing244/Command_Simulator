# 问题报告

> 审查方式：静态阅读全部目标源码（使用行号可追溯的读取结果），对仓库内 240 个 `.py` 文件执行了 AST 语法解析，并对 `main_source`、`package`、`functionality`、`local_server`、`unit_tests`、`expand_pack`、`C_extension`、`structure_file` 执行了重复定义扫描；初始审查未运行游戏主循环，也未执行测试套件（导入部分包会触发原生扩展复制/写文件），未修改任何源代码。
> 各模块文档原位置仅保留指向对应小节的入口。

严重度说明：

- **高**：常见命令/存档路径会直接异常、静默丢数据或产生明显错误结果。
- **中**：特定功能、特定格式或特定输入下出错；有可绕过方式或影响范围有限。
- **低**：文档/注释、类型注解、错误提示等不一致，或目前没有调用方暴露的风险。
- **待确认**：可能是刻意设计，但与直觉/文档不一致，需要维护者确认语义。

> 注：上表涉及的模块文档中还有更多同类条目（例如 `simulator.md` 的类型注解、`process` 并发问题、结构实体旋转偏移等），这里按“可定位、影响明确”的标准筛选。

## 1. 各模块详细问题与风险

> 以下内容由各模块文档的“已知问题与风险”小节迁移而来，保留原文和原有编号；各模块文档中只保留入口。

### 1.1 python_nbt.md

以下均来自源码静态核对；未运行代码，问题均未修复。

1. **复合标签赋值时的值类型检查被布尔短路跳过** —— `package/python_nbt/abc.py:461-463`，同样问题在 `package/python_nbt/abc.py:498-500`。
   - 现象：`_test_key(key)` 成功时返回 `None`，表达式 `self._test_key(key) and self._test_value(value)` 在 `and` 处短路，`_test_value` 永不执行。测试 `test_12_nbt_tags.py:166-170` 只覆盖了构造 `TAG_Compound({...})` 的校验。
   - 影响：`tag["x"] = 1`、`tag.setdefault("x", None)` 都能把非标签值塞入复合标签，后续 `to_bytes()`/`to_snbt()` 才以 `AttributeError` 失败；构造器校验与赋值校验不一致。
   - 建议：改为先分别调用两个检查（例如 `self._test_key(key); self._test_value(value)`）。

2. **反向算术/位运算操作数顺序错误** —— `package/python_nbt/abc.py:255-297`。
   - 现象：`__rsub__`、`__rtruediv__`、`__rfloordiv__`、`__rmod__`、`__rdivmod__`、`__rpow__`、`__rlshift__`、`__rrshift__`、`__rand__`、`__rxor__`、`__ror__` 都写成 `self.get_value() <op> try_to_number(other)`，而 Python 反射运算应为 `other <op> self`。例：`10 - TAG_Int(3)` 得到 `TAG_Int(-7)` 而非 `TAG_Int(7)`；`2 ** TAG_Int(3)` 得到 `9` 而非 `8`。
   - 影响：依赖反射运算的表达式结果错误/静默错值，影响命令/存档数据计算。
   - 建议：反射运算改为 `try_to_number(other) <op> self.get_value()`（或交换操作数）。

3. **整数标签执行真除法会得到非整数内部值；数字位宽不在构造时校验** —— `package/python_nbt/abc.py:220-221`、`package/python_nbt/tags.py:17-23`、`package/python_nbt/codec.py:70-76`。
   - 现象：`TAG_Int(7) / 2` 返回 `TAG_Int` 实例但内部值为 `3.5`（测试 `test_12_nbt_tags.py:33` 只断言等于 `3.5`）；`pack_data` 对 INT 要求 `isinstance(data, int)`，序列化时抛 `TypeError`。此外 `TAG_Byte(300)` 等越界构造成功，直到 `pack_data` 才抛 `ValueError`。
   - 影响：算术结果看似正常、后续序列化失败；数字标签类型/范围契约在运行期不严格。
   - 建议：除法/乘方等产生 float 时拒绝对整数类型包装或明确转换规则；构造时校验范围，或让算术结果按 NBT 范围/类型收敛。

4. **数字列表切片读取会触发 `ValueError`** —— `package/python_nbt/abc.py:391-395`（数字包装逻辑 `package/python_nbt/tags.py:42-46`）。
   - 现象：`TAG_List([TAG_Int(1), TAG_Int(2)])[0:2]` 中 `self.get_value()[0:2]` 是 `array('i', [1,2])`，随后 `TAGLIST[TAG.INT](...)` 经 `try_to_number` 对 `array` 判断失败，抛 `ValueError`；非数字列表切片则返回普通 `list`（不是 `TAG_List`）。
   - 影响：列表切片不可用，且切片返回类型不一致。
   - 建议：数字列表切片另行包装成 `TAG_List`，或明确不支持并抛 `TypeError`。

5. **`reversed()` / `__reversed__()` 实现不可用** —— `package/python_nbt/abc.py:404-408`、`package/python_nbt/abc.py:540-544`。
   - 现象：`TAG_List.reversed()` 和 `TAG_Array.reversed()` 调用 `self.get_value().reversed()`，而 `list`/`array` 没有 `.reversed()` 方法，抛 `AttributeError`；`__reversed__` 把 `reversed(...)` 迭代器传给标签构造函数，`set_value` 不接受迭代器，抛 `TypeError`。
   - 影响：内置 `reversed(tag)` 和自定义 `tag.reversed()` 均不可用。
   - 建议：`__reversed__` 返回 `self.__class__(list(reversed(self.get_value())))`（数组需按类型转换）；删除坏掉的 `reversed()` 或改为原地反转的明确实现。

6. **`TAG_Array.copy()` 与数字 `TAG_List.copy()` 共享底层 `array`** —— `package/python_nbt/tags.py:206-207`、`package/python_nbt/tags.py:555-556`、`package/python_nbt/tags.py:170-171`、`package/python_nbt/tags.py:494-496`。
   - 现象：`TAG_Array.copy()` 调用 `self.__class__(self)`，经 `set_value(TAG_Array)` 走“同 typecode 的 array 直接保存引用”分支；数字 `TAG_List.copy()` 用 `self.__class__(self.__value)`，也经同一 array 分支。两者副本与原对象共享 `array`，修改副本（如 `append`）会影响原对象。
   - 影响：期望的深复制语义被破坏；现有测试只检查了 `TAG_Compound.copy()`，未覆盖数组和数字列表。
   - 建议：复制路径显式 `array(self.get_value().typecode, self.get_value())`。另注意 `TAG_List(other_numeric_TAG_List)` 会调用不存在的 `array.copy()` 并抛 `AttributeError`（`package/python_nbt/tags.py:498-501`），应一并修正。

7. **复合标签 `set_value` 对列表/数组静默无操作** —— `package/python_nbt/tags.py:662-667`。
   - 现象：`TAG_Compound.set_value(list)`、`TAG_Compound.set_value(TAG_List)`、`TAG_Compound.set_value(TAG_ByteArray/TAG_IntArray/TAG_LongArray)` 的对应分支只有 `pass`，调用成功但不修改内容，也不报错。
   - 影响：看似通用的 `set_value` 在传这些容器时静默丢数据；类型注解却把这些类型列为合法输入。
   - 建议：要么实现明确转换，要么抛出 `TypeError`，不要静默忽略。

8. **列表/数组合并的两个问题** —— `package/python_nbt/abc.py:370-375`、`package/python_nbt/abc.py:511-515`。
   - 现象一（顺序反转）：`TAG_List` 与 `TAG_Array` 的 `__add__` 在 `other` 是普通 `list` 时写 `self.__class__(other) + self`，例如 `tag + [x]` 的结果是 `[x] + tag`。数组路径同样如此。
   - 现象二（空列表误报）：`TAG_List.__add__` 在比较元素类型之后才检查 `if not bool(other)`；空列表元素类型为 `TAG.END`，因此 `TAG_List([TAG_Int(1)]) + TAG_List()` 会因 `INT != END` 抛 `TypeError`，而不是返回副本。
   - 影响：列表拼接结果顺序错误；合法拼接被拒绝。
   - 建议：修正顺序为 `self.__class__(self) + self.__class__(other)` 等，并在类型比较前处理空列表。

9. **SNBT 转义处理不完整，部分字符串无法往返** —— `package/python_nbt/codec.py:48-54`、`package/python_nbt/codec.py:136-152`、`package/python_nbt/codec.py:155-165`。
   - 现象：写出字符串用 `json.dumps`（`str_to_string`，`codec.py:151-152`），会把制表符/退格/换页编码为 `\t`、`\b`、`\f`；但读入规则 `string_to_str_rule` 只认识 `\\`、`\"`、`\'`、`\n`、`\r`，遇到 `\t` 等会抛 `ValueError`。`\uXXXX` 在 `string_to_str` 中被原样返回而非解码。键路径 `str_to_snbt_key` 只处理引号、不转义反斜杠，键中含 `\` 会写出无法解析的文本。
   - 影响：含控制字符/反斜杠（或含 Unicode 转义）的字符串或键，在 `to_snbt()` 后无法被 `from_snbt()` 还原，破坏 SNBT 往返。
   - 建议：统一使用一套完整的转义表；`string_to_str` 支持 JSON 转义与 `\u` 解码；键输出使用同一转义函数。

10. **字符串标签没有值相等但定义了值哈希** —— `package/python_nbt/abc.py:321-349`（仅 `__hash__`、无 `__eq__`）、`package/python_nbt/tags.py:244-256`（构造缓存）。
    - 现象：`TAG_String("a") == "a"` 为假；两个不等价来源但内容相同的字符串标签（如 `str` 构造与 `bytes` 构造）因不是同一缓存实例也为假；而哈希按内容计算，导致内容相同的两个对象不相等却同哈希。这虽然不违反 Python 的相等/哈希契约（不同对象允许同哈希），但使以标签为键的字典/集合以及直接与字符串比较的行为与直觉不符。
    - 影响：用户以标签对象比较字符串会得到错误结论；文档/测试只覆盖了缓存同一性的 `is` 情况（`test_12_nbt_tags.py:25-27`）。
    - 建议：实现 `__eq__` 与 `__ne__`（按值比较，类型不匹配返回 `NotImplemented`），或至少明确文档化应按 `.value` 比较。

11. **SNBT 的 `true`/`false` 列表元素与数字列表内部表示不一致** —— `package/python_nbt/tags.py:388-399`、`package/python_nbt/tags.py:467-476`、`package/python_nbt/snbt.py:59-62`。
    - 现象：`[true,false]` 首个 token 是 `Key`（而非 `Int/Float`），`is_number` 保持 `False`，元素以标签对象存入 Python `list`；但 `List.set_type(TAG.BYTE)` 后 `test_type()` 把 `__is_number_list` 置为真。此后 `to_bytes()` 对列表执行 `self.__value.byteswap()`/`tobytes()` 时抛 `AttributeError`；`value_is_array()` 也返回不一致的标记。
    - 影响：可解析的 SNBT 数据在再次序列化时失败。
    - 建议：解析布尔列表时按数字列表处理（转为 `array`），或让 `test_type`/序列化以实际存储类型为准。

12. **`RootNBT` 的流校验因短路只执行第一项** —— `package/python_nbt/root.py:136`、`149`、`163`、`172`、`189`、`210`（辅助函数 `root.py:14-32` 成功时返回 `None`）。
    - 现象：`is_byte_io(data) and is_read_io(data) and is_seek_io(data)` 中 `is_byte_io` 成功返回 `None`，`and` 短路，后续可读/可写/可 seek 校验不执行。测试未覆盖非法流。
    - 影响：传入只写流、不可读流、不可 seek 的流时不能得到明确的 `NbtBufferError`，而是在后续 `read/seek` 处出现其它异常；自动探测压缩和错误回溯依赖 seek 时可能失败。
    - 建议：逐项调用校验函数，不要用 `and` 连接返回 `None` 的函数。

13. **压缩/字节序的默认值与校验问题** —— `package/python_nbt/root.py:129`、`262`、`182`、`276`、`38-44`、`46-57`、`138`、`150`。
    - 现象：`RootNBT.from_nbt` 默认 `zip_mode=None`（自动探测），而模块级 `read_from_nbt_file` 默认 `'none'`（不探测）；`from_dat`/`read_from_dat_file` 默认也是 `'none'`。自动探测只匹配 gzip 的 `1f 8b` 与 zlib 的 `78 9c` 两种特定头，其它合法 zlib 头不会被识别。`compress_file` 对未知 `zip_mode` 返回 `None`（没有报错）；`byteorder` 只判断是否等于 `'big'`，其他值（包括拼写错误）静默按小端处理。
    - 影响：调用者容易在“自动探测”与“不探测”之间得到不一致行为，读取常见 gzip 存档时直接失败；非法参数可能延迟到写流/返回 `None` 才暴露。
    - 建议：统一默认策略，且在入口处校验 `zip_mode`/`byteorder` 取值。

14. **路径打开的文件句柄未关闭** —— `package/python_nbt/root.py:133`、`148`、`161`、`171`、`186`、`209`。
    - 现象：`from_nbt/to_nbt/from_snbt/to_snbt/from_dat/to_dat` 在传入路径时 `open(...)` 后直接赋给局部变量，解析/写出完成后没有关闭，也没有 `with`。此外文本模式 `open(path, 'r'/'w')` 未指定 `encoding`（`root.py:161`、`171`），依赖平台默认编码。
    - 影响：长进程/Windows 下可能持续占用文件句柄，导致后续删除/覆盖失败；中文 SNBT 文件在默认编码非 UTF-8 的环境中可能乱码或解码异常。
    - 建议：使用 `with open(..., encoding='utf-8')`，或由调用方传入流并负责关闭。

15. **列表根的 `RootNBT.items/values/keys` 不可用** —— `package/python_nbt/root.py:235-242`、`package/python_nbt/root.py:225-233`。
    - 现象：`RootNBT.set_tag`/解析允许根标签为 `TAG_List`，但 `items()/values()/keys()` 直接调用根标签的同名方法；`TAG_List` 没有这些方法，会抛 `AttributeError`。测试只覆盖了复合根。
    - 影响：根为列表的合法 RootNBT 无法使用这三个便捷接口。
    - 建议：按根标签类型分别处理，或声明这些方法仅适用于复合根并抛明确错误。

16. **SNBT 入口与签名不一致** —— `package/python_nbt/root.py:292-293`、`package/python_nbt/root.py:158-164`、`package/python_nbt/root.py:166-176`、`package/python_nbt/root.py:300`。
    - 现象：`read_from_snbt_file(data: Union[str, bytes, IOBase])` 的类型注解允许 `bytes`，但 `RootNBT.from_snbt` 只处理 `str`/`Path`/文本流，传 `bytes` 会抛 `NbtBufferError`；`RootNBT.to_snbt` 注解返回 `str`，但在 `target` 非空时返回 `None`；`write_to_snbt_file` 的 `size` 注解写成 `str`，应为 `int`。
    - 影响：按类型注解调用会失败或得到与标注不同的返回。
    - 建议：修正注解或补上 `bytes` 支持；统一返回值语义。

17. **DAT 文件的头部字段未校验、工具版本写死** —— `package/python_nbt/root.py:191-201`、`package/python_nbt/root.py:212`。
    - 现象：`from_dat` 读取工具版本和 NBT 长度后不使用；`to_dat` 的表头固定写 `b'\x0A\x00\x00\x00'`，不随 `byteorder` 改变，也不从可配置项派生。损坏/截断的长度字段不会被发现。
    - 影响：与外部工具交换时无法保证版本/长度字段一致；对截断文件可能读到后续垃圾数据才报错。
    - 建议：读取时校验长度与版本；写出时按约定编码版本；在文档中明确该 8 字节头的固定布局。

18. **`TAG_String._from_bytes` 忽略长度前缀** —— `package/python_nbt/tags.py:258-261`。
    - 现象：`from_bytes` 的 `bytes` 分支直接取 `buffer[2:]`，不读取/校验前 2 字节长度，也不检查是否有尾随字节；而 `IOBase` 分支（`tags.py:262-271`）才会解析长度。`TAG_String.from_bytes(b"\x00\x05helloEXTRA")` 会得到 `"helloEXTRA"`。
    - 影响：损坏或拼接了额外数据的字符串会被静默接受；与二进制格式的长度约束不一致。
    - 建议：统一走带长度解析的路径，或在 `bytes` 分支按长度切片并校验。

19. **`TAG_List.set_type` 不校验/转换已有元素** —— `package/python_nbt/tags.py:511-525`、`package/python_nbt/tags.py:524-525`。
    - 现象：`set_type()` 仅修改 `__type` 并更新 `__is_number_list`。若列表已有复合/字符串元素，再 `set_type(TAG.INT)`，会出现 `value_is_array()` 为真但内部仍是标签列表的状态，后续迭代/序列化行为不一致。
    - 影响：运行期切换元素类型可造成静默的数据表示破坏。
    - 建议：非空列表禁止随意改类型，或同步转换/清空元素。

20. **运行期缓存无上界** —— `package/python_nbt/abc.py:37-46`、`package/python_nbt/abc.py:49-57`、`package/python_nbt/codec.py:65`、`94`、`package/python_nbt/snbt.py:66`、`85`。
    - 现象：数字/字符串元类用类级 `_memory` 缓存所有构造值（无上限）；`pack_data/unpack_data` 与 `SnbtIO.parse_number/parse_py_number` 使用 `lru_cache(maxsize=None)`（后两者是实例方法，缓存键含 `self`，还会延长 `SnbtIO` 生命周期）。
    - 影响：长时间运行的模拟器若持续构造大量不同的数字/字符串或解析大量 SNBT，内存只增不减。
    - 建议：对有界用途改用有界缓存或弱引用；至少在长期运行进程中评估该增长。

21. **README 示例与本仓库实际 API 不一致** —— `package/python_nbt/README.md:23`、`package/python_nbt/README.md:27`。
    - 现象：示例写 `import python_nbt as nbt` 和 `nbt.from_nbt_file(...)`；本项目实际导入路径是 `from package import python_nbt`，对外函数名为 `read_from_nbt_file`（模块级函数在 `__init__.py:67-75` 导出，没有 `from_nbt_file`）。示例也没有给出 gzip 文件所需的 `zip_mode`。
    - 影响：直接复制 README 示例会先导入失败，随后函数不存在。
    - 建议：更新 README 的导入路径与函数名，并说明默认不自动探测压缩。

22. **测试未覆盖的约定**（供后续回归时注意，不是源码缺陷）：`test_12_nbt_tags.py:183-187` 只验证复合标签复制，未覆盖数组/数字列表复制；`test_12_nbt_tags.py:166-170` 只验证构造器校验，未覆盖赋值；`test_12_nbt_tags.py:211-214` 覆盖 `[B;...]`/`[I;...]` 解析，但未覆盖 `[true,false]` 及转义字符往返。

23. **`NbtDataError` 被同一 `try` 捕获，对外不可见** —— `package/python_nbt/root.py:59-65`。
    - 现象：根标签类型不是 `TAG.COMPOUND`/`TAG.LIST` 时，`parse_nbt` 先 `raise NbtDataError(...)`，但该语句在 `try: ... except Exception as e: throw_nbt_error(e, buffer, 1)` 之内，异常被立即捕获并以 `NbtParseError` 重新抛出。`NbtDataError` 在库中只有这一处 `raise`。
    - 影响：调用方按 `except NbtDataError` 处理根类型错误永远不会命中；README/接口直觉中的“数据错误”实际表现为解析错误。
    - 建议：把类型判断移出该 `try`，或捕获后显式 `raise` 原异常，保持异常类型契约。

## 2. 验证建议

本报告为静态审查，没有运行项目（导入部分库会复制原生扩展文件）。若要确认修复效果，建议：

1. 先跑 `python run_tests.py`（29 个测试模块，约几十秒），确认当前基线。
2. 针对本报告的问题补充回归用例：
   - 玩家存读档往返（`HotBar`/`Inventory`）；
   - `#reload` 前后 `/function`、缓存失效；
   - 选择器绝对坐标、`haspermission`、`has_property`；
   - `#command` 非法参数与测试结束后的回调；
   - `/spreadplayers`、`/schedule delay add 10s`、`/alwaysday true`；
   - 结构格式探测（若修复 `codec.py` 的 zlib 分支，需同时验证 `MIANYANG_V3`/`GANGBAN_V7`/`FUHONG_V4` 的 `verify` 仍能命中）;
   - 网易存档的打开/关闭/再打开；
   - `python_numpy` 的移位、真除、`round`（已补充 `unit_tests/test_10_math_vector.py` 回归用例）。
3. 修复时遵循仓库现有约定：`unit_tests/README.md` 要求断言落在世界状态上（方块/背包/分数/实体位置），并避免用系统临时目录（使用 `support.temp_dir()`）。
