# MCCommandParser（Bedrock 命令词法与语法解析）参考

> 所属：`package/MCCommandParser/`；文档范围：`__init__.py`（16 行）、`base_match.py`（389 行）、`special_match.py`（620 行）、`json_parser.py`（186 行）、`parser_system.py`（273 行）、`command_tree.py`（1591 行）。本文只描述**静态阅读**所得的解析器行为；命令的语义校验与执行见 [命令核心](../bedrock_edition/command_core.md)、[命令实现](../bedrock_edition/commands.md)，调试终端与反馈见 [调试工具](../bedrock_edition/debug_utility.md)。

## 1. 功能概述

`MCCommandParser` 是一个“字符级递归语法匹配器”：它把一条 Bedrock 命令字符串切成带类型的 Token，并判断这条命令是否符合内建语法树；命令的语法树由 `command_tree.py` 中的 `Command_Tree` 一次性构建，解析时按版本元组过滤分支。解析器**不执行**命令，不访问世界、实体、物品或方块数据，也不对命令做完整语义校验（例如不检查方块/物品/实体 ID 是否存在、不检查坐标越界、不检查跨参数约束）；这些由 `CommandClass` 在编译期完成。

职责与特点：

- **对外入口**：包初始化时构造单例 `Parser = Command_Parser(Command_Tree)`，并暴露 `Start_Tokenizer(command, version)` 与 `Start_Tokenizer_V2(command, version)`；前者是保留的旧接口，后者返回 `ParserResult`，是当前项目实际使用的接口（`package/MCCommandParser/__init__.py:8-15`）。
- **纯标准库**：本包只导入 `re`、`abc`、`typing`、`warnings`（`parser_system.py:8-9` 另导入 `traceback`、`itertools`、`Optional`、`Set`；`special_match.py:8`、`json_parser.py:6` 的 `ast` 等未使用），不依赖 `package` 内其它子库，也不依赖 `main_source`。因此该层可以脱离模拟器单独做语法检查与高亮（例如 `expand_pack/NBTedit/main.py:181-187` 仍使用旧接口做语法高亮）。
- **输入/输出**：输入 `command: str` 与 `version: tuple`；`parser_v2` 输出 `ParserResult`。`version` 不参与结果缓存，也不由解析器推断，完全由调用方传入。
- **解析产物**：`ParserResult.tokens` 是普通 Python `dict` 列表；另外携带 `handle`（语义分派标签）、`error`/`sub_errors`（语法错误）、`possible_nodes`（补全候选节点）。
- **与项目其它层的方向**：`MCCommandParser` 不导入 `GameClass`/`CommandClass`；反向由 `CommandClass`、`DebugUtility`、`GameClass.thread.CommandManager`、`main_source/main_window` 等消费。包总览见 [package 总览](README.md)。

典型调用链：

```text
命令文本 + 版本
  → GameClass.CommandManager.compile(command, version)          # main_source/bedrock_edition/GameClass/thread.py:1226-1243
  → MCCommandParser.Start_Tokenizer_V2 → ParserResult
  → CommandClass.Start_Compile(game, parser_result)              # 编译期语义校验/生成回调
  → callback(context, game) → CommandResult
```

## 2. 代码结构

### 2.1 文件与类目录

| 文件 | 主要内容 | 说明 |
| --- | --- | --- |
| `package/MCCommandParser/__init__.py` | `Parser` 单例、`ParserResult` 别名、`Start_Tokenizer`、`Start_Tokenizer_V2` | 包级门面；把子模块别名为 `BaseMatch`、`SpecialMatch`、`JsonPaser`、`CommandTree`、`ParserSystem` |
| `package/MCCommandParser/base_match.py` | `Match_Base`、`End_Node`/`END_NODE`、`Enum`、`Char`、`KeyWord`、`Int`、`Float`、`AnyString`、`AnyMsg`、`Token`、异常类、`TERMINATOR_RE`、`string_to_rematch` | 通用匹配器与词法基础 |
| `package/MCCommandParser/special_match.py` | `Command_Root`、`BE_*` 匹配器、`Pos_Tree`/`Rotation_Tree`/`Range_Tree`、`BE_Selector_Tree`、`BE_BlockState_Tree`、计分板/hasitem/has_property 等循环树 | Bedrock 专有参数结构 |
| `package/MCCommandParser/json_parser.py` | `Json_Parser`、`Json_Start`/`List_Start`/`Json_String`、`Json`/`List` 全局树、`Json_Tree`、`json_tokenizer(_v2)` | 命令内 JSON/rawtext 子语法 |
| `package/MCCommandParser/parser_system.py` | `TokenCursor`、`ParserResult`、`Command_Parser` | 驱动匹配、游标、结果封装 |
| `package/MCCommandParser/command_tree.py` | `Command_Tree` 以及辅助树（`Command_Loot`、`Command_Summon` 等） | 完整 Bedrock 命令语法与版本门槛 |

### 2.2 解析流程（`parser_v2`）

`Command_Parser.parser_v2` 的行为（`package/MCCommandParser/parser_system.py:212-260`）：

1. 先去掉命令开头的空格（正则 `[ ]{0,}`，只处理 ASCII 空格），结果记为局部 `command_str`；Token 的 `start`/`end` 相对于这个去掉前导空格后的字符串。
2. 从根 `Tree.tree_leaves` 开始，每层按顺序遍历候选子节点：先按版本过滤（`_version_compare`），再调用节点的 `_match_string(command_str, pointer)`；**第一个成功匹配的子节点生效**，随后只进入该节点的子树，不再回溯尝试同层的其他分支。当前层没有任何候选成功时产生 `BaseMatch.SyntaxError` 并结束解析。
3. 若命中的节点是 `Json_Start`，不直接接受它的 Token，而是调用 `json_tokenizer_v2` 单独解析 JSON 子串；JSON 起始 Token（类型 `Json_Start`）被过滤，JSON 解析会继续产生 `Key`/`Value`/`Json_Start`/... 等 Token。
4. 类型属于 `Command_Start`、`Command_End`、`Json_Start` 的 Token 不进入最终的 `tokens`（`CommandFlag`，`parser_system.py:215,232`）；`Command_End` 只是语法结束标记。
5. 成功匹配的节点若有 `handle_tag`，就把它记录为 `Handle`（后匹配的覆盖先匹配的；`parser_system.py:241`）。
6. 每次匹配后，阅读指针先到 Token 的 `end`，再由分隔符正则前进（默认 `separator=" "`、`separator_count=None`，正则 `[ ]{0,}` 允许 **0 个或多个**空格）；因此“必须有空格”的位置在解析树中并不强制，只要前一个匹配器在终止符处停住即可。`separator_count` 若传入整数，则要求每两个匹配节点之间恰好消耗该数量的分隔符。
7. 循环直到 `current_leaves.tree_leaves` 为空；**没有额外的“必须到字符串结尾”检查**。正常的命令树依赖 `END_NODE` 检查剩余字符；如果某个分支末端没有挂 `END_NODE`，匹配完成后会直接成功退出并忽略剩余文本（见 4.6）。
8. 结果返回 `ParserResult(command_str.strip(), Handle, Token_list, Error, Errors, NextNode, version)`（`parser_system.py:260`）。

简化后的循环骨架（伪代码，省略完整异常处理与 JSON 细节）：

```python
current = Tree
pointer = len(command) - len(command.lstrip(" "))
while current.tree_leaves:
    for candidate in current.tree_leaves:            # 顺序即优先级
        if not version_ok(candidate):
            continue
        token = candidate._match_string(command, pointer)  # 失败则记录并试下一个
        # Json_Start：改为调用 json_tokenizer_v2，Token 由 JSON 子解析器产生
        # CommandFlag 中的类型不追加；命中 handle_tag 时覆盖 Handle
        current = candidate                          # 只进入命中的子树
        pointer = token["end"]                       # JSON 时取其末 Token 的 end
        break
    else:
        # 本层无候选命中：构造 SyntaxError，结束，不回溯上层
        break
    pointer = separator_re.match(command, pointer).end()
```

补充：

- **无回溯**：一旦进入某个子节点，后续失败不会退回该层的其它候选。因此语法树的候选顺序就是优先级；有重叠前缀的分支（例如 `fill` 的多种方块参数、`execute` 的旧/新语法）依赖这个顺序与版本过滤。
- **版本过滤**：在每个分支处执行，不在记录 Token 时执行；若某层因版本筛选后无候选，结果就是“非期望的参数”。
- **前导空格/斜杠**：`Command_Tree` 根节点下既有 `Command_Start`（字符 `/`）也有所有命令节点（`command_tree.py:1445` 把子节点提升到根），所以 `setblock ...` 与 `/setblock ...` 都被解析器接受；`Command_Start` Token 被过滤。
- **错误位置**：`Error` 是 `BaseMatch.SyntaxError`，`args[0]` 为 `>>{word}<< 非期望的参数`，`pos=(start,end)`、`word` 是当前指针处的“非终止符连续串”（取不到时退化为一个字符，`parser_system.py:250-255`）。错误相关字串相对于去掉前导空格后的命令。
- **`sub_errors`**：遍历同层候选时，每个 `_match_string` 抛出的异常都追加到 `Errors`；一旦某个候选成功，`Errors.clear()`（`parser_system.py:243`）；解析整体失败时返回最后失败那一层尝试过程中的异常。JSON 子解析内部也会维护自己的 `errors` 并清空。因此“成功的解析”通常 `sub_errors == []`；失败时它不包含“为什么最终失败”的统一文本，而是各候选的原始异常对象。
- **`possible_nodes`**：格式错误时收集“当前层所有下一级候选节点”（`parser_v2` 的 `NextNode`），来自 `current_leaves.tree_leaves`；JSON 失败时还会来自 JSON 子树的候选。**不使用已输入片段过滤，也不按版本过滤**。`ParserResult.get_auto_complete()` 只是把各节点 `_auto_complete()` 的字典合并（`parser_system.py:113-116`），因此调用方需自行按已输入前缀过滤（见 4.3 示例）。
- **JSON 失败时**：外层 `try/except/finally` 中 `finally` 会用 `Token_list[-1]["end"]` 更新指针（`parser_system.py:234-238`），然后 `continue` 尝试同层其它候选；若 JSON 已经把部分 Token 追加进 `Token_list`，这些残留不会被回滚。详见第 5 节。

### 2.3 旧接口 `parser`

`Command_Parser._parser`/`parser`（`parser_system.py:163-209`）是同一套树遍历的早期实现：

- `_parser` 每次调用会 `warnings.warn("Command_Parser is deprecated, use new_function instead", DeprecationWarning, stacklevel=2)`（`parser_system.py:164`）。
- `parser` 成功时返回 `List[Token]`；失败时返回三元组 `(带位置说明的字符串, 异常对象, 补全字典)`（`parser_system.py:207-208`）。异常对象的类别是该次失败抛出的 `Command_Match_Exception`；补全字典由 `_get_auto_complete(e)` 先合并 `e.current.tree_leaves` 的候选，再用 `e.word` 对候选键做正则子串过滤（`parser_system.py:154-161`）。
- `_parser` 内部对每个候选使用裸 `except` 并继续，因此大量子匹配异常被吞掉，最后统一的 `SyntaxError` 才被抛给 `parser`。
- `parser` 的错误处理直接读取 `e.args[0]`、`e.pos[0]`、`e.pos[1]`；若某个异常没有 `pos`（例如随后所说的自定义分隔符导致的 `AttributeError`），会在处理错误时再抛 `AttributeError`。

## 3. 核心对象与属性

### 3.1 `Token` 与异常

`Token` 是 `TypedDict`（`base_match.py:24-28`）；运行时是普通可下标字典：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `type` | `str` | 节点的 `token_type`，如 `Command`、`Block_ID`、`Absolute_Pos`、`Value`、`Key` |
| `token` | `str \| int \| float` | 匹配到的值。`Int` 存 `int`；`Float` 含小数点时存 `float`，不含时存 `int`；字符串类保留原文（引号字符串保留引号） |
| `start` | `int` | 在（去前导空格的）命令串中的起始下标 |
| `end` | `int` | 结束下标（不含） |

特殊值：`End_Node` 返回 `token=""`，但类型 `Command_End` 会被过滤；`AnyMsg` 在无剩余文本时也返回空串。

异常体系：

| 类 | 基类 | 含义/属性 |
| --- | --- | --- |
| `Not_Match_Object` | `Exception` | `add_leaves` 传入非 `Match_Base` 对象（`base_match.py:14,76-77`） |
| `Command_Match_Exception` | `Exception` | 匹配异常基类；构造时 `**kargs` 的每个键被设为同名属性（`base_match.py:15-18`），常用属性：`pos=(start,end)`、`word=str`、`current=Match_Base`（旧接口） |
| `Not_Match` | `Command_Match_Exception` | 当前候选不匹配（常规分支失败） |
| `SyntaxError` | `Command_Match_Exception` | 解析器在某层找不到候选；`parser_v2` 产生，带 `pos`、`word`（不带 `current`） |
| `To_Many_Args` | `Command_Match_Exception` | `End_Node` 发现还有剩余字符（`>>...<< 多余的参数`） |
| `Illegal_Match` | `Command_Match_Exception` | `special_match.py` 中的特殊匹配非法（如引号字符串失败、数字单位失败） |
| `Json_Error` | `Command_Match_Exception` | 定义了但代码路径未抛出（JSON 解析实际抛 `Not_Match`/`Illegal_Match`） |

>`SyntaxError` 是包内定义的自定义异常，与内置 `SyntaxError` 同名但不同对象；捕获时请用 `package.MCCommandParser.BaseMatch.SyntaxError`。异常携带的 `pos`/`word`/`current` 通过 `__setattr__` 挂在实例上。

### 3.2 `Match_Base` 与基础匹配器

`Match_Base`（`base_match.py:39-94`）是所有匹配节点的抽象基类（`abc.ABCMeta`，两个抽象方法 `_match_string`、`_auto_complete`）。属性：

| 属性 | 类型（实际） | 默认 | 含义 |
| --- | --- | --- | --- |
| `token_type` | `str` | 必填构造参数 | Token 的 `type`；构造时在第一个 `:` 处分隔出类型名 |
| `argument_dimension` | `List[str]` | `[]`（无 `:` 时） | `token_type` 冒号后的 `;` 分隔列表，用于补全项的提示文本 |
| `tree_leaves` | `List[Match_Base]` | `[]` | 子节点（语法树） |
| `handle_tag` | `Optional[str]` | `None` | `set_handle` 设置；解析命中时写入 `ParserResult.handle` |
| `minimum_version` / `maximum_version` | `Optional[tuple]`（注解写作 `List[int]`） | `None` | `set_version` 设置的最小/最大版本元组 |

方法：

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `add_leaves` | `add_leaves(*obj)` | `self`（`End_Node` 例外返回 `None`） | 校验每个参数是 `Match_Base` 后追加到 `tree_leaves` |
| `set_version` | `set_version(v1:int, v2:int, v3:int, _type:Literal["min","max"])` | `self` | 存为 `(v1,v2,v3)`；`_type` 不是 `"min"`/`"max"` 时静默不修改 |
| `set_handle` | `set_handle(handle:str)` | `self` | 设置 `handle_tag` |
| `_match_string` | `_match_string(s:str, s_pointer:int)` | `Token`（dict） | 抽象方法；具体匹配器实现，失败抛 `Command_Match_Exception` 子类 |
| `_auto_complete` | `_auto_complete()` | `Dict[str,str]` | 抽象方法；候选文本 → 提示文本 |

`token_type` 的格式是 `"Dimension:dimension1;dimension2;..."`（见类文档字符串 `base_match.py:45-50`）；`Dimension` 成为 Token 类型，冒号后的列表成为补全项的提示文本。例如 `Enum("Color:red;blue", "red", "blue")` 的 `token_type` 为 `Color`、`argument_dimension` 为 `["red","blue"]`，补全结果为 `{"red":"red","blue":"blue"}`（与 `unit_tests/test_11_parser_core.py:20-24` 锁定的契约一致）。

**终止符（terminator）**：`TERMINATOR_RE = string_to_rematch(r' ,@~^$&"!#%+*/=[{]}\|<>`')`（`base_match.py:36`）。`string_to_rematch` 把每个字符转成 `\uXXXX` 形式（`base_match.py:31-34`），因此实际字符集合是：空格、`,`、`@`、`~`、`^`、`$`、`&`、`"`、`!`、`#`、`%`、`+`、`*`、`/`、`=`、`[`、`{`、`]`、`}`、`|`、`\`、`<`、`>`、`` ` ``。`AnyString`/`Enum`/`Char`/`Int`/`Float` 的“读取到终止符为止”都基于它；标识符通常由 `AnyString` 或 `Char` 读取，故 `minecraft:stone`、`slot.weapon.mainhand` 等包含非终止符 `:`、`.` 的字符串可完整读取。`KeyWord` 与 `AnyMsg` 不使用该集合；`End_Node` 用 `.` 正则，遇到换行也会停住。

基础匹配器：

| 类 | 构造签名 | 匹配语义 / 产生 Token | `_auto_complete` |
| --- | --- | --- | --- |
| `End_Node` | `End_Node()`；全局单例 `END_NODE` | 以 `.{0,}` 检查剩余文本：无剩余时成功，返回 `{"type":"Command_End","token":"","start":end,"end":end}`；有 `.` 能匹配的非空剩余（空格已在解析器分隔符处消费）则抛 `To_Many_Args`。由于 `.` 不匹配换行，剩余文本从换行开始时会被当作空匹配（不报错）；`add_leaves` 被重写为直接返回 `None` | `{"\n":"行结束"}` |
| `Enum` | `Enum(token_type, *s, terminator=TERMINATOR_RE)` | 先读终止符前的整段，再做 `^(s1|s2|...)$` 全匹配；不在枚举中抛 `Not_Match` | 每个枚举值 → 对应 `argument_dimension` 项或 `""` |
| `Char` | `Char(token_type, s, terminator=TERMINATOR_RE)` | 读终止符前的整段，再要求其完全等于固定串 `s`；不相等抛 `Not_Match`。名为 Char，但 `s` 可为任意长度 | 固定串 → 第一项提示 |
| `KeyWord` | `KeyWord(token_type, *s)` | 在当前位置按候选顺序取长度等于关键字长度的文本，要求精确等于其中一个 `s`；不做终止符切分。字面比较已做 Unicode 转义 | 每个关键字 → 对应提示 |
| `Int` | `Int(token_type, *unit_word, min_value=-2147483648, max_value=2147483647, terminator=TERMINATOR_RE)` | 读取带可选符号与单位的整数；正则 `^(-+)?[0-9]{1,}$`；有单位时必须带尾部单位（单位不进入 Token 值），无单位时 `+` 开头会被拒绝；范围含端点；越界抛 `Not_Match`；成功 Token 为 `int`，`end` 包含单位 | 无单位：`{"0":提示}`；有单位：`{"0单位":提示}` |
| `Float` | `Float(token_type, *unit_word, min_value=-1e20, max_value=1e20, terminator=TERMINATOR_RE)` | 支持整数、小数、前导 `.`/尾随 `.` 的形式；必须带 `+`/`-` 时要写符号；无科学计数法；单位规则同 `Int`；范围含端点；含小数点存 `float`，否则存 `int`；`start`/`end` 覆盖单位 | 同 `Int` 的 `"0"`/`"0单位"` |
| `AnyString` | `AnyString(token_type, atuo_complete={}, terminator=TERMINATOR_RE)` | 读取终止符前的连续非终止符字符；**空串不算匹配**（抛 `Not_Match`）；不做数值/引号处理 | 直接返回传入的 `atuo_complete` 字典（参数名拼写如此） |
| `AnyMsg` | `AnyMsg(token_type)` | 读取剩余全部字符（含空格与换行，可用空串），不再检查后续分隔 | `{}` |

**版本门槛的实际比较**在 `Command_Parser._version_compare`（`parser_system.py:144-152`）：

```text
未设置时：max=(1000,0,0)，min=(0,0,0)
命中条件：min_v <= version < max_v
```

即 `set_version(...,"min")` 是**含**该版本，`set_version(...,"max")` 是**不含**该版本（上界开区间）。`maximum_version is minimum_version is None` 特判为总是通过；`min`/`max` 组件的 `None` 用上述哨兵替代。版本元组按 Python 元组字典序比较。

**补全与 handle**：`handle_tag` 只记录，不参与匹配；解析器在命中时覆盖 `ParserResult.handle`。补全字典由各节点的 `_auto_complete()` 给出，键是候选文本、值是提示；没有 `argument_dimension` 时提示为 `""`。

### 3.3 Bedrock 专用匹配器与树（`special_match.py`）

对外（`__all__`）导出 `BE_String`、`BE_Quotation_String`、`Relative_Offset_Float`、`Local_Offset_Float`，但其余类/函数也可直接访问。

| 类 | 构造签名 | 行为 |
| --- | --- | --- |
| `Command_Root` | `Command_Root()` | 解析树根，`token_type="Root"`；`_match_string`/`_auto_complete` 为空实现，解析器只读取它的 `tree_leaves` |
| `Illegal_Match` | — | `special_match` 专用匹配异常（继承 `Command_Match_Exception`） |
| `BE_Not_Int_Float` | `BE_Not_Int_Float(token_type, *unit_word, terminator=TERMINATOR_RE)` | `Float` 子类，但 `re_test` 只接受带小数点的浮点数（拒绝整数、`+1` 等整数形式）；不改变 `Float` 的默认范围 |
| `BE_Range_Int` | `BE_Range_Int(token_type, terminator=TERMINATOR_RE)` | `Int` 子类；`re_match` 额外把 `.` 排除，避免范围 `12..20` 被贪婪读成一段；继承 `Int` 的 `^(-+)?[0-9]{1,}$` 与默认范围，不接收单位词参数 |
| `BE_String` | `BE_String(token_type, terminator=TERMINATOR_RE, auto_complete=None)` | 读到终止符前的非空串；若整体匹配数字/小数形式（`re_test`，`special_match.py:77`）、或读到的串为空，则抛 `Illegal_Match`；因此“纯数字名字”必须用引号形式 |
| `BE_Quotation_String` | `BE_Quotation_String(token_type, auto_complete=None)` | 要求当前位置是 `"`；内部允许 `\"`/`\\` 等转义形式，一直匹配到闭合双引号（`special_match.py:102`）；Token 保留首尾双引号和转义原文，不解析；失败抛 `Illegal_Match` |
| `BE_BlockState_String` | 继承 `BE_Quotation_String`（`BE_BlockState_String(token_type, auto_complete=None)`） | 与引号字符串相同，只是多一个 `_set_auto_complete(auto_complete={})` 方法；用于方块状态键与字符串值 |
| `Relative_Offset_Float` | `Relative_Offset_Float(token_type)` | 匹配 `~` 或 `~` 后接可选符号、小数/整数（`~` 单独也合法）；保留 `~` 前缀作为 Token 字符串，不转数值；非法抛 `Illegal_Match`；补全 `{"~":提示}` |
| `Local_Offset_Float` | `Local_Offset_Float(token_type)` | 同上，但前缀是 `^`；补全 `{"^":提示}` |

相对坐标与局部坐标的 Token 值形如 `"~"`、`"~1.5"`、`"~-2"`、`"^"`，由编译层负责解释（类型 `Relative_Pos`/`Local_Pos` 与 `Relative_Rotation` 等由调用方传入的 `token_type` 决定）。

树构造函数（均把 `*end_node` 作为末级后续分支挂到相应节点上）：

| 函数 | 签名 | 返回/用途 |
| --- | --- | --- |
| `String_Tree` | `String_Tree(token_type="Scoreboard_Name", *end_node)` | 返回列表：`BE_String(token_type)` 与 `BE_Quotation_String(token_type)` 两个分支，各自挂 `*end_node` |
| `Scoreboard_Entity_Name_Tree` | `Scoreboard_Entity_Name_Tree(*end_node)` | 返回列表：`KeyWord("Objective_Name","*")` 与完整 `BE_Selector_Tree(*end_node)` |
| `Rotation_Tree` | `Rotation_Tree(*end_node)` | 两轴；每轴为绝对 `Float("Absolute_Rotation")` 或 `Relative_Offset_Float("Relative_Rotation")` |
| `Pos_Tree` | `Pos_Tree(*end_node)` | 三轴；第一/二/三坐标可为绝对或相对，或三轴全为局部 `Local_Offset_Float("Local_Pos")`；不接受局部与绝对混合 |
| `Range_Tree` | `Range_Tree(*end_node)` | 范围：`min..max`、`min..`、`..max`、单值、以及它们的 `!` 取反形式；端点使用 `BE_Range_Int` |
| `middle_scores_loop` | `middle_scores_loop(*end_node)` | 选择器 `scores={名=范围,...}` 的递归树（起始 Token `{`） |
| `middle_haspermission_loop` | `middle_haspermission_loop(*end_node)` | `haspermission={权限=enabled\|disabled,...}` |
| `middle_hasitem_single_args_loop` | `middle_hasitem_single_args_loop(*end_node)` | `{item=...,data=...,quantity=范围,location=槽位名,slot=范围}` 递归；`item` 为 ID 字符串，`data` 为整数，`quantity`/`slot` 为范围，`location` 为槽位枚举 |
| `middle_hasitem_multiple_args_loop` | `middle_hasitem_multiple_args_loop(*end_node)` | 在单个对象外再包一层 `[ ..., ... ]` |
| `middle_hasproperty_loop` | `middle_hasproperty_loop(*end_node)` | `has_property={...}`；支持 `property=名`、`property=!名`、`名称=true/false/浮点数/范围/引号字符串`（`BE_Not_Int_Float` 用于带小数点的数） |
| `BE_Selector_Tree` | `BE_Selector_Tree(*end_node)` | 返回列表：目标选择器、`BE_String` 玩家名、`BE_Quotation_String` 玩家名三个分支 |
| `BE_BlockState_Tree` | `BE_BlockState_Tree(*end_node)` | 返回**单个**节点（不是列表）；`[` 开始，空 `[]` 合法 |

**选择器**（`special_match.py:421-572`）：

- 关键字分支为 `KeyWord("Selector","@p","@a","@r","@s","@e","@n","@initiator")`；其后可选 `[` 参数列表 `]`，或直接接 `*end_node`。
- 参数列表项 `Selector_Var2`（`special_match.py:430-443`）：`x y z`、`dx dy dz`、`r rm rx rxm ry rym`、`l lm c`、`type`、`m`、`tag`、`name family`、`scores`、`haspermission`、`hasitem`、`has_property`。参数顺序不限、可重复匹配（循环树）。
- 参数值：`x/y/z` 为 `Relative_Offset_Float("Relative_Value")` 或 `Float("Static_Value")`；`dx/dy/dz` 在 `version < (1,19,70)` 是 `Int("Static_Value")`，`>= (1,19,70)` 是 `Float("Static_Value")`；`r/rm/rx/rxm/ry/rym` 为 `Float("Value")`；`l/lm/c` 为 `Int("Value")`；`m` 为模式枚举并支持 `!`；`type` 为任意字符串或 `!`；`name`/`family`/`tag` 为 `BE_String`/`BE_Quotation_String`，支持 `!`；`scores`、`haspermission`、`hasitem`、`has_property` 见上表。
- `tag` 分支额外允许空值：`tag=` 与 `tag=!`（`special_match.py:497-520`）会被解析器接受；编译层把空值当作“无标签”条件处理。
- `has_property` 仅在 `version >= (1,20,70)` 可用（`special_match.py:442`）。选择器的行内 `=`、`,`、`]` 等均通过参数子节点解析，不是单独的字符串切分。
- 玩家名/名字类值不带引号时用 `BE_String`，纯数字串会被拒；带引号则可用 `BE_Quotation_String`。

**方块状态**（`special_match.py:574-614`）：

- 结构为 `[ 状态键 ( "=" 或 ":" ) 值 ( "," 状态键 ... ) ]`，允许空 `[]`。
- **键和字符串值都是 `BE_BlockState_String`，因此必须写成双引号字符串**（例如 `"stone_type"`）；数字值用 `Int`（支持负号，`+` 号会被拒绝），布尔值用 `Enum("Bool","true","false")`。
- 版本：`version < (1,20,10)` 用 `:`，`version >= (1,20,10)` 用 `=`（`special_match.py:584-611`）。这与常见旧/新语法切换一致，注意 `1.20.10` 本身使用 `=`。
- 状态树被 `setblock`、`fill`、`clone` 的过滤方块、`testforblock`、`execute if block` 等位置复用；`Block_ID` 与 `Block_ID(Condition)` 两种 Token 类型由命令树中的 `AnyString` 名称区分。

### 3.4 JSON 子解析器

`json_parser.py` 负责命令参数中的 JSON 子串（例如 `tellraw` 的 rawtext、`give` 的物品组件、`titleraw` 文本）：

| 名称 | 类型/签名 | 说明 |
| --- | --- | --- |
| `Json_Start` / `List_Start` | `KeyWord` 子类，`KeyWord(token_type, *s)` 构造 | 分别用 `"{"`、`"["` 匹配对象/数组起始，Token 类型为 `Json_Start`/`List_Start` |
| `Json_String` | `Json_String(token_type, auto_complete=None)` | 只接受带首尾双引号的 JSON 字符串；Token 保留引号；允许 `\"`、`\\`、`\uXXXX` 等转义形式（只做正则结构检查） |
| `creat_value_tree` | `creat_value_tree(*end_node)` | 生成 `Value` 候选：`Json_String`、`Float`、`true/false/null`，并分别挂 `*end_node`（函数名拼写如此） |
| `Json_Tree` | `Json_Tree(*end_node)` | 返回一个新的 `Json_Start("Json_Start","{")` 节点，只负责匹配开头的 `{` 并把 `*end_node` 挂为其后续分支；真正的对象/数组内容由 `json_tokenizer(_v2)` 用全局 `Json`/`List` 树解析 |
| `Json` / `List` | 模块级完整语法树根 | 导入时构造；对象键必须为字符串、值可为字符串/数字/`true`/`false`/`null`/对象/数组；不允许尾随逗号（逗号后必须再有 `Key`/值） |
| `Json_Parser` | `Json_Parser(command_str:str, read_pointers:int=0)` | 属性 `command_str`、`read_pointers`、`recursion_count`；实例方法 `parser(Token_list)`、`parser_v2(token_list, errors, next_node)`（均返回 `None`，原地追加 Token）；内部递归解析，嵌套深度超过 512 时无法继续 |
| `json_tokenizer` | `json_tokenizer(token_list, s, pos)` → `None` | 旧入口；用 `Json_Parser(s,pos).parser(token_list)`，成功后把最后一个 Token 的 `type` 改为 `All_Json_End` |
| `json_tokenizer_v2` | `json_tokenizer_v2(s, pos, token_list, errors, next_node)` → `None` | 新入口；失败路径把候选节点追加进 `next_node` 并抛 `Not_Match` |

JSON 解析特点：

- **只负责结构**：不验证 `rawtext` 必需键、物品组件名、数值范围等语义；这些交给 `json_text.py` 等消费方。
- **对象专用入口**：`Json_Tree` 只匹配对象起始 `{`；顶层数组不能直接作为命令 JSON 参数（数组可作为对象内的值，或用 `Json_Parser`/`List` 的底层头解析）。
- **内部空白**：JSON 子解析器自己的空白正则包含换行、空格、回车、制表符（`json_parser.py:93`）；与命令层的“仅空格分隔”不同。
- **Token 类型**：对象/数组起始会以 `Json_Start`/`List_Start` 出现在最终 `tokens` 中；键为 `Key`，冒号为 `To`，标量值为 `Value`（字符串值保留引号，布尔/`null` 为字符串，数字按 `Float` 规则可能为 `int`/`float`），分隔/结束为 `Json_Next`/`Json_End`/`List_Next`/`List_End`；整个 JSON 的最后一个 Token 被改成 `All_Json_End`，供消费方判断 JSON 边界（`unit_tests/test_11_parser_core.py:266-284` 固化了这一约定）。
- **无注释、无严格 JSON 数字语法**：注释不会被识别；`Float` 允许的正负号与小数点形式比 JSON 标准更宽松（见第 5 节）。
- **嵌套对象/数组**：`Json_Parser` 遇到 `Json_Start`/`List_Start` 节点时递归调用全局 `Json`/`List` 树；递归前会把子 Token 追加到同一列表，因此嵌套结构的 Token 是扁平顺序。

其接收的结构可概括为（`<number>` 采用 `Float` 的宽松数值语法）：

```text
<json>   := "{" [ <key> ":" <value> ( "," <key> ":" <value> )* ] "}"
<key>    := <json-string>
<value>  := <json-string> | <number> | true | false | null | <json> | <array>
<array>  := "[" [ <value> ( "," <value> )* ] "]"
<json-string> := '"' ( 非引号/非反斜杠字符 | 反斜杠转义 )* '"'
```

### 3.5 `parser_system.py`：游标、结果与驱动器

**`TokenCursor`**（`parser_system.py:14-76`；`TokenCursor(tokens: List[Token])`，私有 `__tokens`/`__index`）：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `is_end` / `is_not_end` | `is_end()` / `is_not_end()` | `bool` | 是否到达末尾 |
| `tell` | `tell()` | `int` | 当前索引 |
| `seek` | `seek(offset:int, whence:Literal[0,1,2]=0)` | `int` | 类似 `io.seek`：0 绝对、1 相对当前、2 相对末尾；结果夹在 `[0, len(tokens)]`；`whence` 非法抛 `ValueError` |
| `peek` | `peek()` | `Token \| None` | 不移动索引，越界返回 `None` |
| `advance` | `advance()` | `Token \| None` | 返回当前 Token 并前进；越界返回 `None` |
| `expect` | `expect(token_type:str)` | `Token \| None` | 当前 Token 类型匹配则消费并返回，否则不移动并返回 `None`（不抛异常） |
| `matches` | `matches(*token_types:str)` | `Token \| None` | 当前 Token 属于任给类型则消费并返回，否则不移动并返回 `None` |

**`ParserResult`**（`parser_system.py:78-116`）：

构造签名 `ParserResult(command, handle, tokens, error, sub_errors, possible_nodes, version)`；属性：

| 属性 | 类型 | 含义 |
| --- | --- | --- |
| `command` | `str` | 去掉前导空格并 `.strip()` 后的命令文本 |
| `handle` | `Optional[str]` | 最后一次命中的 `handle_tag`；无则 `None` |
| `tokens` | `List[Token]` | 成功匹配的 Token（过滤 `Command_Start`/`Command_End`/`Json_Start`） |
| `error` | `Optional[Exception]` | 最终错误；`success` 为 `error is None` |
| `sub_errors` | `List[Exception]` | 最终失败层尝试各候选时收集的异常（成功匹配会清空） |
| `possible_nodes` | `List[Match_Base]` | 语法不完整时的下一级候选节点（用于补全） |
| `version` | `tuple` | 调用方传入的版本元组原样保存 |

方法/属性：`success`（property，`error is None`）、`create_cursor()`（返回当前 `tokens` 的新 `TokenCursor`）、`get_auto_complete()`（合并 `possible_nodes` 的 `_auto_complete()` 字典，不做过滤）、`__repr__`（含 `success`、Token 数、错误数、handle）。

**`Command_Parser`**（`parser_system.py:118-260`）：

构造 `Command_Parser(Tree:SpecialMatch.Command_Root, separator:str=" ", separator_count:int=None)`；校验：

- `Tree` 必须是 `Command_Root`，否则 `TypeError`；
- `separator` 必须是长度为 1 的字符串，否则 `TypeError`/`Exception`；
- `separator_count` 必须为 `None` 或正整数，否则 `TypeError`/`Exception`。

属性：`Tree`、`separator`、`separator_count`，以及内部错误正则 `no_match_error1`/`no_match_error2`（`parser_system.py:137-141`）。

方法：

| 方法 | 签名 | 返回 | 说明 |
| --- | --- | --- | --- |
| `parser` | `parser(command_str:str, version:Tuple[int,int,int])` | `List[Token] \| Tuple[str, Exception, Dict[str,str]]` | 旧接口；成功返回 Token 列表，失败返回三元组（注解实际只写了二元组，见第 5 节）；内部 `_parser` 发 `DeprecationWarning` |
| `parser_v2` | `parser_v2(command_str:str, version:Tuple[int,int,int])` | `ParserResult` | 当前接口；详见 2.2 |
| `_version_compare` | `_version_compare(version, leaves)` | `bool` | 版本门槛判断（半开区间） |
| `_parser` | `_parser(command_str, version)` | `List[Token]` | 旧接口实现，内部调 `warnings.warn` |

### 3.6 `Command_Tree` 的组织

`command_tree.py` 在模块导入时构建整棵语法树，不需要实例化；`__init__.py` 用它创建全局 `Parser`，因此**导入该包会完整构建所有节点**。文件布局：

1. **前置共享树**（`command_tree.py:3-167`）：`Command_Replaceitem`、`Command_Structure`、`Command_Summon`、`Command_Summon_Rotation_Old/New`、`Command_Loot`、`Command_Teleport_Check_For_Blocks`、`Command_Teleport_Rotation`、`Command_Title`、`Obrit_Camera_Setting`、`Camera_Ease_Type` 等。它们只是未挂入总树的子树片段，供多个命令复用。
2. **`Command_Tree` 主体**（`command_tree.py:171-1444`）：`Command_Root().add_leaves(KeyWord("Command_Start","/").add_leaves(<所有命令>))`。命令按名字大致字母序排列，普通命令都是 `Char("Command","<名字>").add_leaves(...)`；带别名或重复版本分支的用 `Enum("Command",...)` 或多个同名字节点。代码注释中的 `✓`/`V` 是作者的人工测试/版本标记，不是语法的一部分。
3. **根节点提升**（`command_tree.py:1445`）：`Command_Tree.add_leaves(*Command_Tree.tree_leaves[0].tree_leaves)`，把 `/` 节点下的所有命令同时提到根节点下，于是既接受 `/setblock ...` 也接受 `setblock ...`。同时根 `tree_leaves` 末尾两个分别成为“旧 execute”和“新 execute”节点。
4. **旧 `execute` 语法**（`command_tree.py:1449-1462`）挂到版本 `< (1,19,50)` 的 `execute` 节点；**新 `execute` 语法**（`Command_Execute`，`command_tree.py:1464-1578`）挂到 `>= (1,19,50)` 节点。旧语法用选择器/坐标/方块测试链；新语法实现 `align`、`anchored`、`as`、`at`、`facing`、`in`、`positioned`、`rotated`、`if`/`unless`（`block`/`blocks`/`entity`/`score`）、`run`。
5. 部分命令有版本分段：`locate`（`command_tree.py:671-684`）、`summon`（`1194-1229`）、`execute`（`1442-1443`）；谓词方块参数等也有版本分支。

命令名单（解析树中 `Command` Token 可取的命令名，含别名；共 69 个唯一名称）：

```text
ability aimassist alwaysday camera camerashake clear clearspawnpoint clone
controlscheme damage daylock dialogue difficulty effect enchant event execute
fill fog function gamemode gamerule give hud inputpermission kick kill list
locate loot me mobevent msg music particle place playanimation playsound recipe
replaceitem ride say schedule scoreboard scriptevent setblock setworldspawn
spawnpoint spreadplayers stopsound structure summon tag teleport tell tellraw
testfor testforblock testforblocks tickingarea time title titleraw toggledownfall
tp volumearea w weather xp
```

说明：`tell`/`msg`/`w` 由同一个 `Enum` 命令节点接受；`tp`/`teleport` 同理；`execute` 有旧/新两个节点；`summon` 有三个版本段；`locate` 有新旧两个版本段。命令名到 `CommandClass` 实现类的映射在 `main_source/bedrock_edition/CommandClass/compiler.py:93-122`，与上述名字一一对应。

**解析树中的版本门槛**（`set_version` 均来自 `command_tree.py`/`special_match.py`；下表为“min”表示从该版本起含、 “max”表示到该版本前不含）：

| 版本门槛 | 作用对象 | 说明 |
| --- | --- | --- |
| `min (1,16,100)` | `clearspawnpoint` | 命令整体 |
| `min (1,18,30)` | `tickingarea preload` | 子命令 |
| `min (1,19,0)` / `min (1,19,40)` | `loot replace entity` / `loot replace block` | 子目标 |
| `min (1,19,10)` / `max (1,19,10)` | `locate` | 新语法/旧语法分界，`1.19.10` 本身走新语法 |
| `max (1,19,50)` / `min (1,19,50)` | `execute` | 旧/新语法，`1.19.50` 本身走新语法 |
| `max (1,19,70)` | `fill`/`setblock`/`testforblock`/`clone` 的 `Block_Data`，`damage` 的 `Damager_Type=suicide` 枚举分支 | 方块数据值分支；`damage` 的 `suicide` 另有 `AnyString("Damager_Type")` 兜底，门槛并不能完全排除该文本 |
| `min (1,19,70)` | 选择器 `dx/dy/dz` 改用 `Float`；`clone` 的过滤方块谓词；`fill` 部分分支；`execute if block` 的部分分支 | 与旧的 `Int`/数据值分支成对 |
| `min (1,19,80)` | `inputpermission`、`fill` 的新方块状态分支、`summon` 的 `facing` 旋转分支 | |
| `max (1,19,80)` | `summon` 旧式旋转语法的中间版本段 | 与 `1,19,70 min` 组成 `[1.19.70, 1.19.80)` |
| `min (1,20,10)` / `max (1,20,10)` | 方块状态键值分隔符 `=` / `:` | `1.20.10` 本身用 `=` |
| `min (1,20,30)` | `camera`、`recipe` | 命令整体 |
| `min (1,20,40)` | `camera` 的 `entity_offset` / `view_offset` | 子参数 |
| `max (1,20,70)` | `damage` 的 `suicide` 枚举分支 | 另见上面的 `AnyString` 兜底 |
| `min (1,20,70)` | 选择器 `has_property` | 参数整体 |
| `max (1,21,10)` | `volumearea` | `volumearea` 在 `>= (1,21,10)` 不再解析 |
| `min (1,21,40)` | `effect clear <id>` / `effect ... infinite`、`schedule ... clear` | |
| `min (1,21,50)` | `aimassist`、`schedule delay`、`inputpermission` 的移动类权限 | |
| `min (1,21,60)` | `loot ... mine`、`camera` 的 `target_entity`/`remove_target` | |
| `min (1,21,70)` / `min (1,21,90)` | `place` / `controlscheme` | 命令整体 |
| `min (1,21,111)` | `camera` 的 `fov_set` / `fov_clear` | |
| `min (1,26,60)` | `time` 的 `pause/resume`、`query time`、`set ... next/previous/stay`、`of <clock>` | 与默认 `GameVersion=(26,50,0)` 的元组格式不一致，见第 5 节 |
| `min (26,10,0)` | `camera` 的 `attach_to_entity`/`detach_from_entity`/`play_spline` | 与上面 `(1,26,60)` 写法不一致 |

更完整的“命令 × 版本 × 运行期实现类”速查见 [命令实现](../bedrock_edition/commands.md) 的 2.5 节；其中本层只负责把版本门槛体现为“哪些解析分支可选”。

### 3.7 常见 Token 类型速查

Token 的 `type` 由语法节点的 `token_type` 决定；同名类型会在不同上下文中复用（例如 `Value` 既用于选择器参数，也用于 JSON 标量）。下表只列最常用、且由本包直接产生的类型；各命令的参数类型以 `command_tree.py` 为准。

| Token 类型 | 产生位置 | 值的形态/说明 |
| --- | --- | --- |
| `Command` | `Char`/`Enum("Command",...)` 命令名 | 命令名原文；`execute` 子命令后的命令也产生该类型 |
| `Command_Start` / `Command_End` | 根 `/` 的 `KeyWord`、`End_Node` | 被过滤，不出现在最终 `tokens` |
| `Selector` | 选择器关键字 `KeyWord` | `@p`、`@a`、`@e` 等原文 |
| `Player_Name` | `BE_String`/`BE_Quotation_String` | 玩家名；引号形式保留引号 |
| `Selector_Argument` | 选择器参数名节点 | 参数名原文（如 `type`、`c`） |
| `Start_Selector_Argument` / `Next_Selector_Argument` / `End_Selector_Argument` | 选择器内 `[` / `,` / `]` | 标点文本 |
| `Equal` / `Not` | 选择器/方块状态等处的 `=` / `!` | 标点文本 |
| `Relative_Value` / `Static_Value` | 选择器 `x/y/z` 或 `dx/dy/dz` | 相对形式保留 `~`；静态形式为 `int`/`float` |
| `Absolute_Pos` / `Relative_Pos` / `Local_Pos` | `Pos_Tree` | 绝对坐标为数字，相对/局部坐标保留 `~`/`^` 前缀 |
| `Absolute_Rotation` / `Relative_Rotation` | `Rotation_Tree` | 绝对角度为数字，相对角度保留 `~` |
| `Block_ID` / `Block_ID(Condition)` | 命令树中的 `AnyString` | 方块 ID 原文；是否有条件含义由位置决定 |
| `Block_Data` | `setblock`/`fill`/`testforblock` 等的旧数据值分支 | 整数；受版本门槛限制 |
| `Start_BlockState_Argument` / `Next_BlockState_Argument` / `End_BlockState_Argument` | 方块状态列表的 `[` / `,` / `]` | 标点文本 |
| `BlockState` | `BE_BlockState_String` 键 | 带引号的状态名（如 `"stone_type"`） |
| `Bool` / `Int` / `String` | 方块状态或 `has_property` 的值 | 布尔/整数/字符串；`String` 为带引号形式 |
| `SelectorMsg` / `Msg` | `AnyMsg` 等消息参数 | 消息原文；可为空串 |
| `Start_Score_Argument`、`Scoreboard_Name`、`Range_Min`、`Range_Max`、`Range_Sign` | `middle_scores_loop`、`Range_Tree` | 计分板目标名与范围参数 |
| `Start_Permission_Argument`、`Permission_Argument` | `middle_haspermission_loop` | 权限参数（`enabled`/`disabled`） |
| `Start_Item_Condition`、`Start_Item_Argument`、`Item_Argument`、`Item_ID` | `hasitem` 相关循环 | 列表/对象边界、字段名、物品 ID |
| `Start_Property_Argument`、`Property_Argument`、`Property` | `has_property` 循环（`>=1.20.70`） | 属性参数名/值 |
| `Json_Start` / `List_Start` | JSON 对象/数组起始 `{` / `[` | `{` / `[`；对象入口由 `json_parser` 产生 |
| `Key` / `To` / `Value` / `Json_Next` / `Json_End` | JSON 对象键、冒号、值、逗号、`}` | `Key` 为带引号字符串；`Value` 可能是数字/布尔/字符串 |
| `List_Next` / `List_End` | JSON 数组的逗号、`]` | — |
| `All_Json_End` | JSON 子解析器把最后一个 Token 改型 | 标记整个 JSON 参数的边界 |

命令专属类型（如 `Setblock_Mode`、`Fill_Mode`、`Time_Model`、`Mode`、`Argument`、`Command` 等）数量很多，命名由各分支的 `token_type` 决定；本包不维护一份集中注册表，消费方既要看 `type` 也要结合当前命令与 Token 顺序（`CommandClass` 的 `CommandPerProcess` 正是按类型分派到对应子编译器）。

## 4. API 调用方法

### 4.1 推荐导入路径

```python
from package import MCCommandParser
from package.MCCommandParser import Start_Tokenizer_V2, ParserResult
from package.MCCommandParser import BaseMatch, SpecialMatch, JsonPaser, CommandTree, ParserSystem
```

`main_source.bedrock_edition.__init__` 也重导出 `MCCommandParser`，所以在模拟器一侧常用：

```python
from main_source.bedrock_edition import MCCommandParser
```

注意包级别名 `JsonPaser` 是故意/历史拼写（`__init__.py:4`）；子模块本名是 `json_parser.py`。`BaseMatch`、`SpecialMatch` 的 `__all__` 只列出部分名字，但模块属性全部可访问；使用 `from ... import *` 时只会导入 `__all__` 中列出的项。

### 4.2 基本解析与 Token 检查

```python
from package import MCCommandParser

result = MCCommandParser.Start_Tokenizer_V2("/setblock ~ ~ ~ stone", (1, 21, 0))
print(result.success)                 # True
print(result.handle)                  # None（setblock 路径没有 set_handle）
print(result.version)                 # (1, 21, 0)

for token in result.tokens:
    print(token["type"], repr(token["token"]), token["start"], token["end"])
# 预期类型依次为：Command、Relative_Pos、Relative_Pos、Relative_Pos、Block_ID
# 三个坐标的 token 值均为 "~"；Block_ID 的 token 值为 "stone"
```

用 `create_cursor()` 顺序消费（`CommandClass` 的预处理即如此）：

```python
cursor = result.create_cursor()
while cursor.is_not_end():
    token = cursor.advance()
    if token["type"] == "Command":
        command_name = token["token"]
```

直接用匹配器（单元测试式用法；节点可重复用于匹配）：

```python
node = BaseMatch.Int("Time", "s", "t")
print(node._match_string("20s more", 0))
# {'type': 'Time', 'token': 20, 'start': 0, 'end': 3}

node = BaseMatch.Enum("Mode:red;blue", "red", "blue")
print(node._auto_complete())          # {'red': 'red', 'blue': 'blue'}
print(node.set_version(1, 19, 0, "min").add_leaves(BaseMatch.END_NODE) is node)  # True
```

### 4.3 错误、子错误与补全

```python
result = MCCommandParser.Start_Tokenizer_V2("/setblock 0 0 0 stone extra", (1, 21, 0))
print(result.success)                 # False
print(result.error.args[0])           # '>>extra<< 非期望的参数'
print(result.error.pos)               # (start, end) 字符下标，指向 extra
print(result.error.word)              # 'extra'
print([n.__class__.__name__ for n in result.possible_nodes])
# 预期：Int、BE_BlockState_Tree、Enum、End_Node（即 Block_ID 的子分支）
print(result.get_auto_complete())
# 预期包含 '0'、'['、'replace'、'keep'、'destroy'、'\n' 等键；
# 其中 '0' 来自在当前版本已被过滤掉的 Block_Data(Int) 分支，说明 V2 候选不按版本过滤
```

**V2 补全需要调用方过滤**（`get_auto_complete` 不按版本和已输入内容过滤）：

```python
result = MCCommandParser.Start_Tokenizer_V2("setbloc", (1, 21, 0))
prefix = "setbloc"
candidates = {
    text: hint
    for text, hint in result.get_auto_complete().items()
    if text.startswith(prefix)
}
print(result.success, result.error.word)   # False, 'setbloc'
print(candidates)                          # {'setblock': ''}（预期）
```

旧接口返回三元组，补全字典已经按 `error.word` 子串过滤（`parser_system.py:154-161,203-209`）：

```python
legacy = MCCommandParser.Start_Tokenizer("setblock 0 0 0", (1, 21, 0))
message, error, autocomplete = legacy   # 失败时
print(message, type(error).__name__, error.pos, autocomplete)

tokens = MCCommandParser.Start_Tokenizer("setblock 0 0 0 stone", (1, 21, 0))
# 成功时 tokens 是 List[Token]
# 注意：_parser 内部会发出 DeprecationWarning
```

### 4.4 版本差异、handle 与自定义树

```python
old = MCCommandParser.Start_Tokenizer_V2("/setblock 0 0 0 stone 0", (1, 19, 60))
new = MCCommandParser.Start_Tokenizer_V2("/setblock 0 0 0 stone 0", (1, 21, 0))
print(old.success)                        # True；末位 0 被解析为 Block_Data
print([t["type"] for t in old.tokens][-1])  # 'Block_Data'
print(new.success)                        # False；1.19.70 起不再有该数据值分支
```

```python
# handle 用于让 CommandClass 在同一命令的不同子形态之间分派
result = MCCommandParser.Start_Tokenizer_V2("/ability @s mayfly true", (1, 21, 0))
print(result.handle)                      # 'ability.set'
```

自定义语法树和独立解析器（`json_text.py` 解析 rawtext 内嵌选择器即采用这种模式）：

```python
from package.MCCommandParser import BaseMatch, SpecialMatch, ParserSystem

selector_tree = SpecialMatch.Command_Root().add_leaves(
    *SpecialMatch.BE_Selector_Tree(BaseMatch.END_NODE)
)
parser = ParserSystem.Command_Parser(selector_tree)
result = parser.parser_v2("@e[type=zombie,c=1]", (1, 21, 0))
print(result.success)                     # True
print([(t["type"], t["token"]) for t in result.tokens])
```

JSON 子解析器可直接调用（Token 列表会被原地追加；最后一个 Token 类型为 `All_Json_End`）：

```python
from package.MCCommandParser import JsonPaser

tokens = []
JsonPaser.json_tokenizer(tokens, '{"a":1,"b":[true,null,"x"]}', 0)
print(tokens[0]["type"], tokens[-1]["type"])   # Json_Start, All_Json_End
```

### 4.5 消费方如何使用 `ParserResult`

以下为静态确认的调用关系，不是运行示例（多数需要已初始化的模拟器）：

- **`GameClass.thread.CommandManager.compile`**（`main_source/bedrock_edition/GameClass/thread.py:1226-1243`）：以 `_game.GameVersion` 调用 `Start_Tokenizer_V2`；`not parser_result.success` 时把 `ParserResult` 放入 `SyntaxErrorData` 并返回；成功时交给 `CommandClass.Start_Compile`。默认 `GameVersion = (26, 50, 0)`（`thread.py:1273`）。
- **`CommandClass`**（`main_source/bedrock_edition/CommandClass/`）：
  - `compiler.py:67-84` 要求 `tokens[0]["type"] == "Command"`，读取 `tokens` 决定编译类；按 `parser_result.version` 选择版本化实现。
  - `CommandPerProcess.__pre_process`（`compiler.py:31-65`）通过 `parser_result.create_cursor()` 顺序消费 Token，按 `type` 把 `Selector`/`Player_Name`、`Json_Start`/`SelectorMsg`、坐标/旋转、`Block_ID`/`Block_ID(Condition)` 交给对应编译器，其余 Token 放入 `args[type]`。
  - 各命令子编译器（如 `sub_compiler_1.py:24`）读取 `parser_result.handle` 做分支；`parser_result.command` 用作反馈中的原文。
  - `json_text.py:168-173,189-194` 用独立的 `Command_Parser(selector_tree)` 对 rawtext 内部的 `selector`/`score.name` 字符串再解析，使用 `parser_result.success`、`error.args[0]`、`create_cursor()`。
  - 编译异常 `CompileError` 会通过 `parser_result` 回填，用于根据 `tokens[index]["start"]` 定位（`DebugUtility`/GUI 也会用）。
- **`DebugUtility`**：`terminal.py:61-71` 用终端专用树调用 `parser_v2`，失败时直接把 `ParserResult` 返回给上层；`Function_Checker` 用 `error.pos[0]` 定位（`terminal.py:93-99`）；`cb_depoly.py:176-228` 对 `ParserResult` 取出 `error` 抛出或把 `tokens[index]["start"]` 换算到行内列号。终端调试命令（`#reload`、`#testing`、`#command`）不是 `Command_Tree` 中的命令，而是 `DebugUtility` 另行建树（`terminal.py:15-59`）。
- **主窗口**：`main_source/main_window/popup_suggest.py` 目前直接遍历 `CommandTree.Command_Tree` 生成提示（`popup_suggest.py:125,144,190,232`），没有走 `ParserResult.possible_nodes`；`commandQB.py:191-205` 从 `ParserResult.error.pos` 或 `CompileError.parser_result.tokens` 提取行列。
- **`possible_nodes` / `get_auto_complete()`**：本次静态检索未发现 `main_source` 中的生产代码调用它们（测试断言其非空）；如果界面或工具要接入补全，需要自行实现前缀/版本过滤。

### 4.6 当前解析器覆盖范围与语法限制

- 命令集合由 `Command_Tree` 固定为 69 个名字；未知命令在解析层直接失败。`execute` 现代条件的实现仅 `block`、`blocks`、`entity`、`score` 四类（`command_tree.py:1534-1571`），不包含其它条件类型。
- 选择器参数集合固定为 3.3 所列 12 组；未列出的参数会在 `]` 前失败。`has_property` 在 `1.20.70` 之前不可用；`dx/dy/dz` 在 `1.19.70` 之前只接受整数。
- 方块状态的键和字符串值必须是双引号字符串（`BE_BlockState_String` 继承引号字符串）；状态列表允许空 `[]`；值不支持浮点数（`Int`/布尔/字符串）。命令的词法层不会对 ID、状态是否存在做语义校验。
- `BE_String` 会把纯数字形式（如 `123`、`1.5`）判为非法，因此无引号的数字玩家名/标签名会被拒绝；需要时使用 `BE_Quotation_String` 的引号写法。
- 数字：`Int` 不接受 `+` 前缀；`Float` 不支持科学计数法；`Int`/`Float` 的范围检查含端点。
- 空白：命令层只把 ASCII 空格当作分隔符，Tab、换行、回车不作为命令分隔符；前导空格被去掉。Tab/换行可能被 `AnyString`/`AnyMsg` 读入 Token 文本，或使当前匹配器直接失败，具体取决于参数类型；JSON 子解析器对空白更宽松。
- 引号字符串不会在解析层解码转义，Token 保留引号和反斜杠原文；后续 `json.loads`/文本编译器才解释。
- `Json_Tree` 只能匹配对象 `{...}`，顶层数组不能直接作为命令 JSON 参数；JSON 子解析器不识别注释，且数字语法比严格 JSON 宽松。
- 语法树的末端如果没有 `END_NODE`，解析器在子树为空时直接成功退出，不再检查剩余输入；编写自定义树时应始终在终止分支挂 `BaseMatch.END_NODE`（现有 `command_tree.py` 中的 JSON 调用均传入 `END_NODE`）。
- 版本门槛是“节点选择”而非“值校验”：例如 `damage` 的 `suicide` 在 `>=1.20.70` 仍可能通过无版本的 `AnyString("Damager_Type")` 兜底分支；`NextNode` 还可能包含被版本过滤掉的节点。

### 4.7 编写自定义匹配器与语法树

如果要扩展命令语法，通常有两种做法：复用本包的基础匹配器直接组装树，或继承 `Match_Base` 实现自定义 Token 规则。自定义匹配器的最小约定：

1. 构造函数以 `token_type: str` 调用 `super().__init__(token_type)`，必要时设置 `re_match`/`support_range` 等内部状态。
2. 实现 `_match_string(s, s_pointer)`，成功时返回 `{"type": token_type, "token": value, "start": ..., "end": ...}`；失败时抛 `BaseMatch.Not_Match`（或其它 `Command_Match_Exception` 子类），并尽量带上 `pos`/`word` 方便错误展示。
3. 实现 `_auto_complete()`，返回“候选文本 → 提示”字典；不需要补全时返回 `{}`。
4. 子节点用 `add_leaves(...)` 挂载；终止分支必须挂 `BaseMatch.END_NODE`（否则解析器可能不检查剩余输入）。
5. 需要版本门槛时在构造后调用 `set_version(..., "min"/"max")`；需要让编译层区分分支时调用 `set_handle("tag")`。

下面示例在原 `Int` 基础上限定“只接受偶数”，再组装成一棵只解析 `/even <偶数>` 的小树：

```python
from package.MCCommandParser import BaseMatch, SpecialMatch, ParserSystem


class EvenInt(BaseMatch.Int):
    """继承 Int 的读取与范围逻辑，仅追加偶数校验。"""

    def _match_string(self, s, s_pointer):
        token = super()._match_string(s, s_pointer)
        if token["token"] % 2:
            raise BaseMatch.Not_Match(
                "需要偶数", pos=(token["start"], token["end"]), word=str(token["token"])
            )
        return token


tree = SpecialMatch.Command_Root().add_leaves(
    BaseMatch.KeyWord("Command_Start", "/").add_leaves(
        BaseMatch.Char("Command", "even").add_leaves(
            EvenInt("Value", min_value=0).add_leaves(BaseMatch.END_NODE)
        )
    )
)

parser = ParserSystem.Command_Parser(tree)
good = parser.parser_v2("/even 4", (1, 21, 0))
bad = parser.parser_v2("/even 3", (1, 21, 0))
print(good.success, [(t["type"], t["token"]) for t in good.tokens])
# True，预期 Token 为 ('Command','even')、('Value',4)
print(bad.success, bad.error.word)          # False, '3'
```

注意事项：解析器不回溯，子树一旦命中就按子树继续；匹配器只应依赖传入的 `s`/`s_pointer`，不要把匹配状态存进节点（全局 `Parser` 会复用同一棵树）；如果要在树中复用 `BaseMatch.END_NODE`，不要对它调用 `set_handle`/`set_version`/`add_leaves`。

### 4.8 现有测试对契约的锁定

本次只静态阅读测试，未执行；以下测试可作为行为回归的起点：

- `unit_tests/test_01_parser.py`：`Start_Tokenizer_V2` 的 Token 序列（命令名、三种坐标类型、选择器参数拆分、`execute` 嵌套命令）、版本 `(26,50,0)` 下的行为、空格/前导斜杠处理、错误时的 `possible_nodes`、旧接口成功返回 `list` / 失败返回三元组。
- `unit_tests/test_11_parser_core.py`：`token_type` 与 `argument_dimension` 拆解、`add_leaves` 校验、`set_version`/`set_handle` 返回 `self`、各基础匹配器的成功/失败、`BE_*` 匹配、`TokenCursor`、`ParserResult` 字段、JSON Token 序列与非法 JSON 的拒绝。
- `expand_pack/NBTedit/main.py:181-187`：旧接口返回三元组的实际调用示例（其中使用 `Error[1].pos`）。

### 4.9 常见坑速查

- `success` 只表示“语法树匹配没有 error”。部分语法允许空值（例如 `say` 无消息时 `AnyMsg` 返回空串），语义层可能进一步拒绝；没有额外“非空”检查。
- 版本门槛是半开区间：`max` 版本本身不命中；检查命令某版本是否可用时，要按 `min <= version < max` 与元组字典序判断。`time` 的 `(1,26,60)` 与默认 `(26,50,0)` 不一致是现存风险。
- `tokens` 不含 `Command_Start`、`Command_End`，但 JSON 解析产生的 `Json_Start`、`All_Json_End` 会保留；使用标记命令的词法切片时，要把这些 JSON Token 与原字符串一起考虑（`json_text.py` 就是按 Token 的 token 原样拼接后再 `json.loads`）。
- 解析器接受带或不带前导 `/` 的命令；Token 的 `start`/`end` 相对“去掉前导空格后的命令串”，不是调用方原始字符串的坐标。展示错误列号时通常直接用 `error.pos`。
- V2 的 `possible_nodes` 不受当前输入前缀和版本过滤影响；要显示补全列表，调用方需要自行过滤（当前 GUI 的提示直接遍历 `CommandTree`）。
- 每个终端分支都应挂 `END_NODE`。如果某个分支在命中后没有子节点，`parser_v2` 会在该层直接成功退出，并不会自动检查字符串尾部；`Json_Tree()` 不传 `end_node` 时也有此风险。
- 命中的多个 `handle` 以后一个为准；编译层依赖该标签区分子形态，自定义分支应避免复用冲突的 handle 名称。
- 本层不做坐标/选择器/字符串的语义转换：相对坐标保留 `~`/`^`，引号字符串保留引号，数值单位（`s`/`t`/`d`）不进入 Token 值。
- 旧接口 `Start_Tokenizer` 成功返回 `list`、失败返回三元组，并发出 `DeprecationWarning`；不要按类型注解把它当作“失败二元组”。

## 附录 A：类与函数起始行索引

下表行号来自本次静态阅读（`read` 工具显示的行号），用快速定位；具体行为以正文和源码为准。

**`package/MCCommandParser/base_match.py`**

| 类 / 函数 | 起始行 | 类 / 函数 | 起始行 |
| --- | --- | --- | --- |
| `Not_Match_Object` | 14 | `Command_Match_Exception` | 15 |
| `Not_Match` | 20 | `SyntaxError` | 21 |
| `To_Many_Args` | 22 | `Token` | 24 |
| `string_to_rematch` | 31 | `TERMINATOR_RE` | 36 |
| `Match_Base` | 39 | `End_Node` | 96 |
| `END_NODE` | 121 | `Enum` | 124 |
| `Char` | 163 | `KeyWord` | 199 |
| `Int` | 242 | `Float` | 285 |
| `AnyString` | 330 | `AnyMsg` | 358 |

**`package/MCCommandParser/special_match.py`**

| 类 / 函数 | 起始行 | 类 / 函数 | 起始行 |
| --- | --- | --- | --- |
| `Illegal_Match` | 12 | `Command_Root` | 15 |
| `BE_Not_Int_Float` | 37 | `BE_Range_Int` | 43 |
| `BE_String` | 60 | `BE_Quotation_String` | 89 |
| `Relative_Offset_Float` | 120 | `Local_Offset_Float` | 148 |
| `BE_BlockState_String` | 176 | `String_Tree` | 182 |
| `Scoreboard_Entity_Name_Tree` | 194 | `Rotation_Tree` | 208 |
| `Pos_Tree` | 226 | `Range_Tree` | 261 |
| `middle_scores_loop` | 295 | `middle_haspermission_loop` | 310 |
| `middle_hasitem_single_args_loop` | 323 | `middle_hasitem_multiple_args_loop` | 370 |
| `middle_hasproperty_loop` | 379 | `BE_Selector_Tree` | 421 |
| `BE_BlockState_Tree` | 574 | | |

**`package/MCCommandParser/json_parser.py`、`parser_system.py`、`__init__.py`、`command_tree.py`**

| 文件 / 类 / 函数 | 起始行 | 文件 / 类 / 函数 | 起始行 |
| --- | --- | --- | --- |
| `json_parser.py`: `Not_Parser_Object` | 11 | `json_parser.py`: `Json_Error` | 12 |
| `json_parser.py`: `Json_Start` | 14 | `json_parser.py`: `List_Start` | 15 |
| `json_parser.py`: `Json_String` | 17 | `json_parser.py`: `creat_value_tree` | 43 |
| `json_parser.py`: `Json` | 51 | `json_parser.py`: `Json_Key_And_Value` | 52 |
| `json_parser.py`: `List` | 71 | `json_parser.py`: `Json_Tree` | 85 |
| `json_parser.py`: `Json_Parser` | 89 | `json_parser.py`: `json_tokenizer` | 178 |
| `json_parser.py`: `json_tokenizer_v2` | 182 | | |
| `parser_system.py`: `TokenCursor` | 14 | `parser_system.py`: `ParserResult` | 78 |
| `parser_system.py`: `Command_Parser` | 118 | `__init__.py`: `Parser` | 8 |
| `__init__.py`: `Start_Tokenizer` | 11 | `__init__.py`: `Start_Tokenizer_V2` | 14 |
| `command_tree.py`: `Command_Replaceitem` | 4 | `command_tree.py`: `Command_Structure` | 16 |
| `command_tree.py`: `Command_Summon` | 32 | `command_tree.py`: `Command_Summon_Rotation_Old` | 41 |
| `command_tree.py`: `Command_Summon_Rotation_New` | 56 | `command_tree.py`: `Command_Loot` | 75 |
| `command_tree.py`: `Command_Teleport_Check_For_Blocks` | 100 | `command_tree.py`: `Command_Teleport_Rotation` | 109 |
| `command_tree.py`: `Command_Title` | 128 | `command_tree.py`: `Obrit_Camera_Setting` | 140 |
| `command_tree.py`: `Camera_Ease_Type` | 164 | `command_tree.py`: `Command_Tree` | 171 |
| `command_tree.py`: 根节点提升 | 1445 | `command_tree.py`: `Command_Execute` | 1465 |
| `command_tree.py`: 新 execute 挂载 | 1576 | | |
