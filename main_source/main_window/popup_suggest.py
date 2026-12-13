"""给 ``tk_Popup`` 用的命令提示库。

把三套语法合并成一个入口，按“光标前的当前行”路由：

============================  ==========================================
普通命令                       say / execute / tp ...（从 Command_Tree 提取）
终端命令                       #reload / #testing / #command（从 TerminalCommandParser 提取）
脚本关键字                     end / pass（不在解析树里，写死）
============================  ==========================================

用法::

    from main_source.main_window import popup_suggest

    popup = popup_suggest.Popup(self.input_box1)
    popup_suggest.attach(popup, self.input_box1, version)

``version`` 可以是元组、``None``，也可以是一个返回版本号的函数（世界还没加载时用得上）。

也可以只用纯函数::

    popup_suggest.suggest_for_line("#command ", 9)
"""

from __future__ import annotations

import functools
from typing import List, Optional, Sequence, Tuple

from package.MCCommandParser import CommandTree
from package import tk_tool


# ───────────────────────── 候选对象 ─────────────────────────
class Suggestion:
    """``tk_Popup`` 需要的候选对象：显示文字 / 写回文字 / 覆盖范围。"""

    __slots__ = ("text", "begin", "end", "desc", "space")

    def __init__(self, text: str, begin: str, end: str, desc: str = "", space: bool = True):
        self.text = text
        self.begin = begin          # Tk 索引，例如 "3.2"
        self.end = end              # Tk 索引
        self.desc = desc
        self.space = space          # 补全后是否补一个空格（选择器参数/JSON 这类紧凑参数不补）

    def resolve(self) -> str:
        return "%s    %s" % (self.text, self.desc) if self.desc else self.text

    @property
    def writes(self) -> str:
        return self.text

    def get_overwrite_range(self):
        return (self.begin, self.end)

    def __repr__(self) -> str:
        return "Suggestion(%r)" % (self.text,)


# ───────────────────────── 树工具 ─────────────────────────
def _names_of(node) -> List[str]:
    """取节点的字面量：``Char``/``KeyWord`` 的 ``base_input`` 可能是 str 或 tuple。"""
    value = getattr(node, "base_input", None)
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return []

def _in_version(node, version) -> bool:
    """节点上的 minimum_version / maximum_version 是元组或 None。"""
    if version is None:
        return True
    minimum = getattr(node, "minimum_version", None)
    maximum = getattr(node, "maximum_version", None)
    if minimum is not None and tuple(version) < tuple(minimum):
        return False
    if maximum is not None and tuple(version) > tuple(maximum):
        return False
    return True

def _walk(node, args: Sequence[str]):
    """沿解析树往下走：先按字面量匹配，匹配不上就把 token 当成“值”交给第一个值节点。

    走不动时返回最后停在的节点（而不是 None），这样还能拿它判断“需要输入什么”。
    """
    current = node
    for token in args:
        children = list(getattr(current, "tree_leaves", []))
        matched = None
        for child in children:
            if token in _names_of(child):
                matched = child
                break
        if matched is None:
            for child in children:
                if not _names_of(child):
                    matched = child
                    break
        if matched is None:
            return current
        current = matched
    return current

def _child_literals(node) -> Tuple[str, ...]:
    if node is None:
        return ()
    names: List[str] = []
    for child in getattr(node, "tree_leaves", []):
        for name in _names_of(child):
            if name not in names:
                names.append(name)
    return tuple(names)


# ───────────────────────── 命令名 ─────────────────────────
@functools.lru_cache(maxsize=16)
def command_names(version: Optional[Tuple[int, int, int]] = None) -> Tuple[str, ...]:
    """所有普通命令名（含别名，如 tell/msg/w），按版本过滤。

    同一个名字可能有多个节点（覆盖不同版本段），只要有一个节点在范围内就保留。
    """
    names: List[str] = []
    for node in CommandTree.Command_Tree.tree_leaves:
        if getattr(node, "token_type", None) != "Command":
            continue
        if not _in_version(node, version):
            continue
        for name in _names_of(node):
            if name not in names:
                names.append(name)
    return tuple(sorted(names))

@functools.lru_cache(maxsize=1)
def _terminal_tree():
    # 懒加载：terminal 会连带导入 bedrock_edition，放到第一次用到时再付这个成本
    from main_source.bedrock_edition.DebugUtility import terminal
    return terminal.TerminalCommandParser.Tree


def _find_node(token_type: str):
    """在命令树里按 token_type 找节点（树有共享/成环，必须去重）。"""
    stack, seen = [CommandTree.Command_Tree], set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if getattr(node, "token_type", None) == token_type:
            return node
        stack.extend(getattr(node, "tree_leaves", ()))
    return None


@functools.lru_cache(maxsize=1)
def selector_arguments() -> Tuple[str, ...]:
    """选择器方括号里能填的参数名：x/y/z/dx/.../type/m/tag/name/scores/..."""
    return _child_literals(_find_node("Start_Selector_Argument"))

@functools.lru_cache(maxsize=1)
def terminal_names() -> Tuple[str, ...]:
    """终端命令名（不带 #）：reload / testing / command。"""
    names: List[str] = []
    for node in _terminal_tree().tree_leaves:          # 根下只有 "#" 节点
        for child in getattr(node, "tree_leaves", []):
            if getattr(child, "token_type", None) != "Command":
                continue
            for name in _names_of(child):
                if name not in names:
                    names.append(name)
    return tuple(names)

def _terminal_node(first: str):
    """按 "#command" 找终端命令节点。"""
    name = first.lstrip("#")
    for node in _terminal_tree().tree_leaves:
        for child in getattr(node, "tree_leaves", []):
            if getattr(child, "token_type", None) == "Command" and name in _names_of(child):
                return child
    return None

def terminal_arguments(first: str, args: Sequence[str]) -> Tuple[str, ...]:
    """终端命令下一段可以填什么，例如 ``#command`` → 四个 tick_* 枚举。"""
    return _child_literals(_walk(_terminal_node(first), args))

def command_arguments(first: str, args: Sequence[str],
                      version: Optional[Tuple[int, int, int]] = None) -> Tuple[str, ...]:
    """普通命令下一段可以填什么，例如 ``scoreboard`` → objectives / players。"""
    for node in CommandTree.Command_Tree.tree_leaves:
        if getattr(node, "token_type", None) != "Command":
            continue
        if first not in _names_of(node) or not _in_version(node, version):
            continue
        return _child_literals(_walk(node, args))
    return ()


# ───────────────────────── 行 → 候选 ─────────────────────────
SCRIPT_KEYWORDS = ("end", "pass")       # 在 tick 执行器里硬编码，解析树里没有

# ── 命令方块文件（cb_depoly）方言 ──
CB_KEYWORDS = ("start", "empty")        # 行级关键字
CB_DIRECTIONS = ("y-", "y+", "z-", "z+", "x-", "x+")
CB_TYPES = ("循环", "连锁", "脉冲")
CB_CONDITIONS = ("有条件", "无条件")
CB_REDSTONE = ("红石", "常开")
CB_PROPERTIES = CB_DIRECTIONS + CB_TYPES + CB_CONDITIONS + CB_REDSTONE
CB_PROP_HINT = "属性：方向 y±/z±/x±、类型 循环/连锁/脉冲、条件 有条件/无条件、红石/常开、延迟数字"

DEFAULT_HINT = "下列文字为推荐提示"

# 下一段是“要你自己输入的值”时，顶部显示什么
VALUE_HINTS = {
    "Int": "此处需要输入整数",
    "Float": "此处需要输入浮点数",
    "Absolute_Pos": "此处需要输入坐标",
    "Relative_Pos": "此处需要输入坐标",
    "Local_Pos": "此处需要输入坐标",
    "Absolute_Rotation": "此处需要输入旋转角",
    "Relative_Rotation": "此处需要输入旋转角",
    "Selector": "此处需要输入目标（如 @p / @e[type=pig]）",
    "Player_Name": "此处需要输入玩家名",
    "Block_ID": "此处需要输入方块 ID",
    "Block_ID(Condition)": "此处需要输入方块 ID",
    "AnyString": "此处需要输入文本",
    "AnyMsg": "此处需要输入文本",
    "Json_Start": "此处需要输入 JSON",
}

def _command_node(first: str, version=None):
    for node in CommandTree.Command_Tree.tree_leaves:
        if getattr(node, "token_type", None) != "Command":
            continue
        if first in _names_of(node) and _in_version(node, version):
            return node
    return None

def _hint_of(node) -> str:
    """节点没有字面量候选时，按“下一个值节点”的类型给出需要输入什么。"""
    if node is None:
        return ""
    if not _has_more(node):                          # 命令已经完整，不再提示继续输入
        return ""
    children = [child for child in getattr(node, "tree_leaves", ())
                if getattr(child, "token_type", "") != "Command_End"]
    if any(_names_of(child) for child in children):
        return ""                                   # 有候选，不需要“输入值”提示
    for child in children:                          # 先看子节点（下一段要填什么）
        hint = VALUE_HINTS.get(getattr(child, "token_type", ""))
        if hint:
            return hint
    own = getattr(node, "token_type", "")           # 再看当前节点本身是不是值
    if own in VALUE_HINTS:
        return VALUE_HINTS[own]
    return "此处需要输入参数" if children else ""


def _has_more(node) -> bool:
    """这个节点后面还有非“命令结束”的分支吗？"""
    if node is None:
        return False
    return any(getattr(child, "token_type", "") != "Command_End"
               for child in getattr(node, "tree_leaves", ()))


def _compact_context(line_text: str, name: str) -> bool:
    """判断补全后是否不加空格：括号里（选择器参数/方块状态/JSON）或候选本身是左括号。"""
    depth = 0
    for char in line_text:
        if char in "[{(":
            depth += 1
        elif char in "]})":
            depth = max(0, depth - 1)
    return depth > 0 or name.endswith(("[", "{", "("))


def _inside_bracket(text: str, open_char: str, close_char: str) -> int:
    """返回最后一个未闭合括号的下标；不在括号里返回 -1。"""
    depth = 0
    start = -1
    for index, char in enumerate(text):
        if char == open_char:
            if depth == 0:
                start = index
            depth += 1
        elif char == close_char:
            depth = max(0, depth - 1)
            if depth == 0:
                start = -1
    return start


def _analyze_command(line_text: str, cursor: int, line: int = 1,
                     version: Optional[Tuple[int, int, int]] = None):
    """普通带 / 的命令行（终端命令、MC 命令）。"""
    text = line_text
    stripped = text.lstrip()
    if not stripped:
        return [], ""

    # ── JSON 内部 ──
    if _inside_bracket(text, "{", "}") >= 0:
        return [], "此处需要输入 JSON"

    # ── 方括号内部：选择器参数 / 方块状态 ──
    bracket = _inside_bracket(text, "[", "]")
    if bracket >= 0:
        head = text[:bracket].rstrip()
        head_words = head.split()
        prefix_word = head_words[-1] if head_words else ""
        inside = text[bracket + 1:]
        prefix = inside.split(",")[-1].lstrip()
        begin = "%d.%d" % (line, max(0, cursor - len(prefix)))
        end = "%d.%d" % (line, cursor)
        if prefix_word.startswith("@"):
            if "=" in prefix:                       # 正在填参数值
                return [], "此处需要输入参数值"
            keys = [key for key in selector_arguments()
                    if key.startswith(prefix) and key != prefix]
            if keys:
                suggestions = [Suggestion(key, begin, end, space=False) for key in keys]
                return suggestions, DEFAULT_HINT
            if prefix in selector_arguments():       # 键名已经完整，等号后面才是值
                return [], "此处需要输入参数值"
            return [], "此处需要输入选择器参数"
        return [], "此处需要输入方块状态或参数"

    ends_with_space = stripped.endswith(" ")
    parts = stripped.split()
    token = "" if ends_with_space else parts[-1]

    def build(candidates: Sequence[str], suppress_exact: bool = False) -> List[Suggestion]:
        # 参数位置：已经打完整的词不再重复列为候选（否则会自己补自己）
        if suppress_exact and token:
            candidates = [name for name in candidates if name != token]
        begin = "%d.%d" % (line, max(0, cursor - len(token)))
        end = "%d.%d" % (line, cursor)
        return [Suggestion(name, begin, end,
                           space=not _compact_context(text, name))
                for name in candidates]

    # ── 终端命令（# 开头） ──
    if stripped.startswith("#"):
        first = parts[0]
        if len(parts) == 1 and not ends_with_space:
            names = ["#" + name for name in terminal_names()]
            suggestions = build([name for name in names if name.startswith(first)])
            return suggestions, (DEFAULT_HINT if suggestions else "")
        args = parts[1:] if ends_with_space else parts[1:-1]
        node = _walk(_terminal_node(first), args)
        suggestions = build([name for name in _child_literals(node)
                             if name.startswith(token)], suppress_exact=True)
        hint = DEFAULT_HINT if suggestions else (_hint_of(node) or
               ("此处需要输入参数" if _has_more(node) else ""))
        return suggestions, hint

    # ── 第一个词：脚本关键字 + 普通命令 ──
    if len(parts) == 1 and not ends_with_space:
        keywords = [word for word in SCRIPT_KEYWORDS if word.startswith(token)]
        commands = [name for name in command_names(version) if name.startswith(token)]
        suggestions = build(keywords + commands)
        return suggestions, (DEFAULT_HINT if suggestions else "")

    # ── 第二个词以后：按解析树下钻 ──
    args = parts[1:] if ends_with_space else parts[1:-1]
    node = _walk(_command_node(parts[0], version), args)
    suggestions = build([name for name in _child_literals(node) if name.startswith(token)],
                        suppress_exact=True)
    # 只要还在一条已知命令里，就至少给一句提示，避免“打了一半完全没有 UI”
    hint = DEFAULT_HINT if suggestions else (_hint_of(node) or
           ("此处需要输入参数" if _has_more(node) else ""))
    return suggestions, hint

def _shift_index(index: str, offset: int) -> str:
    """把 "行.列" 索引整体右移 offset 列。"""
    line, column = index.split(".")
    return "%s.%d" % (line, int(column) + offset)


def _cb_head_suggestions(text: str, cursor: int, line: int):
    """``[...]`` 属性头里面：方向 / 类型 / 条件 / 红石 / 延迟。"""
    start = text.index("[")
    inside = text[start + 1:]
    used_text, _, current = inside.rpartition(",")
    used = [part.strip() for part in used_text.split(",") if part.strip()] if used_text else []
    prefix = current.strip()
    candidates = [prop for prop in CB_PROPERTIES
                  if prop.startswith(prefix) and prop not in used and prop != prefix]
    if candidates:
        begin = "%d.%d" % (line, max(0, cursor - len(current.lstrip())))
        end = "%d.%d" % (line, cursor)
        return ([Suggestion(prop, begin, end, space=False) for prop in candidates],
                DEFAULT_HINT)
    if prefix in CB_PROPERTIES or prefix.isdigit():
        return [], "属性已完整，继续输入 , 或 ]"
    return [], CB_PROP_HINT


def _analyze_cb(line_text: str, cursor: int, line: int = 1,
                version: Optional[Tuple[int, int, int]] = None):
    """命令方块文件方言：start/empty 关键字、[属性] 头、头后面的 MC 命令。"""
    text = line_text
    stripped = text.lstrip()
    if not stripped or stripped.startswith("#"):
        return [], ""                                    # 空行 / 注释

    # ── [方向,属性] 头 ──
    if stripped.startswith("["):
        close_index = text.find("]")
        if close_index < 0:
            return _cb_head_suggestions(text, cursor, line)
        rest = text[close_index + 1:]
        if not rest.strip():                              # 头后面还没写命令
            begin = "%d.%d" % (line, max(0, cursor - len(rest.lstrip())))
            end = "%d.%d" % (line, cursor)
            return ([Suggestion(name, begin, end) for name in command_names(version)],
                    DEFAULT_HINT)
        suggestions, hint = _analyze_command(rest, len(rest), line=line, version=version)
        offset = close_index + 1
        for suggestion in suggestions:
            suggestion.begin = _shift_index(suggestion.begin, offset)
            suggestion.end = _shift_index(suggestion.end, offset)
        return suggestions, hint

    # ── 行首第一个词：cb 关键字 + 普通命令 ──
    if " " not in stripped and "\t" not in stripped:
        keywords = [word for word in CB_KEYWORDS if word.startswith(stripped)]
        commands = [name for name in command_names(version) if name.startswith(stripped)]
        names = list(dict.fromkeys(keywords + commands))
        begin = "%d.%d" % (line, max(0, cursor - len(stripped)))
        end = "%d.%d" % (line, cursor)
        return ([Suggestion(name, begin, end) for name in names],
                DEFAULT_HINT if names else "")

    # ── start x y z ──
    if stripped.startswith("start ") or stripped.startswith("start\t"):
        if len(stripped.split()) - 1 < 3:
            return [], "start 需要 3 个整数坐标"
        return [], ""

    # ── 其它行：普通 MC 命令 ──
    return _analyze_command(text, cursor, line=line, version=version)


def analyze_for_line(line_text: str, cursor: int, line: int = 1,
                     version: Optional[Tuple[int, int, int]] = None,
                     dialect: str = "command"):
    """返回 (候选列表, 顶部提示)。``dialect="cb"`` 时按命令方块文件语法提示。"""
    if dialect == "cb":
        return _analyze_cb(line_text, cursor, line, version)
    return _analyze_command(line_text, cursor, line, version)


def suggest_for_line(line_text: str, cursor: int, line: int = 1,
                     version: Optional[Tuple[int, int, int]] = None,
                     dialect: str = "command") -> List[Suggestion]:
    """只要候选（兼容旧调用）。需要顶部提示请用 :func:`analyze_for_line`。"""
    return analyze_for_line(line_text, cursor, line=line, version=version, dialect=dialect)[0]


def suggest_for(text_widget, version: Optional[Tuple[int, int, int]] = None,
                dialect: str = "command") -> List[Suggestion]:
    """直接吃一个 ``tkinter.Text``，从 ``insert`` 位置往前取当前行。"""
    line, column = (int(part) for part in text_widget.index("insert").split("."))
    line_text = text_widget.get("%d.0" % line, "insert")
    return suggest_for_line(line_text, column, line=line, version=version, dialect=dialect)


# ───────────────────────── Popup ─────────────────────────

Popup = tk_tool.tk_Popup

def _resolve_version(version):
    """version 可以是元组 / None / 返回版本的函数（世界没加载时函数返回 None）。"""
    if callable(version):
        try:
            return version()
        except Exception:
            return None
    return version

def _bind_listbox(popup: Popup, text_widget, version) -> None:
    """给候选列表绑单击：点一下就补全（列表每次重建，所以按控件本身去重）。"""
    listbox = popup.listbox
    if listbox is None or getattr(listbox, "_suggest_bound", False):
        return
    listbox._suggest_bound = True

    def on_click(event):
        index = listbox.nearest(event.y)
        if index < 0:
            return
        listbox.selection_clear(0, "end")
        listbox.selection_set(index)
        listbox.see(index)
        popup.complete()            # attach 里包过：补全 + 空格 + 刷新
        popup._focus_back()

    listbox.bind("<ButtonRelease-1>", on_click, add="+")

def refresh(popup: Popup, text_widget=None, version=None, dialect: str = "command") -> None:
    """重新计算候选/提示：有内容就刷新弹窗，什么都没有就关掉。"""
    widget = text_widget if text_widget is not None else popup.text
    line, column = (int(part) for part in widget.index("insert").split("."))
    line_text = widget.get("%d.0" % line, "insert")
    suggestions, hint = analyze_for_line(
        line_text, column, line=line, version=_resolve_version(version), dialect=dialect)
    if not suggestions and not hint:
        popup.destroy()
        return
    popup.update_content(suggestions, hint)
    _bind_listbox(popup, widget, version)

# 这些键不改变文本，刷新会把用户的上下选择重置回第一行（也会让 Esc 关掉的弹窗重开）
_NO_REFRESH_KEYS = {
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "Escape", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R",
    "Alt_L", "Alt_R", "Caps_Lock",
}

def attach(popup: Popup, text_widget, version=None, dialect: str = "command") -> None:
    """把弹窗接到文本框上：按键、点击、失焦 + 每次按键后刷新候选。

    会在原有的 ``<KeyRelease>`` 绑定后面追加，不会覆盖宿主自己的处理。
    ``dialect="cb"`` 时按命令方块文件语法提示。
    """
    if getattr(popup, "_suggest_attached", False):
        return
    popup._suggest_attached = True

    popup.bind_to_text()

    # 补全后按候选类型决定是否补空格，并立刻刷新到下一段
    original_complete = popup.complete

    def complete_with_space():
        index = popup._get_listbox_selection()
        suggestion = None
        if 0 <= index < len(popup.suggestions):
            suggestion = popup.suggestions[index]
        if not original_complete():
            return False
        # 选择器参数 / 方块状态 / JSON 这类紧凑语法不补空格
        if suggestion is None or getattr(suggestion, "space", True):
            text_widget.insert("insert", " ")
        refresh(popup, text_widget, version, dialect=dialect)
        return True

    popup.complete = complete_with_space

    def on_tab(event):
        # 弹窗内部的 Tab 补全；没有候选时也吞掉 Tab，避免命令里插入制表符
        return popup.on_text_key(event) or "break"

    def on_key_release(event):
        if event.keysym in _NO_REFRESH_KEYS:
            return
        refresh(popup, text_widget, version, dialect=dialect)

    text_widget.bind("<Tab>", on_tab, add="+")
    text_widget.bind("<KeyRelease>", on_key_release, add="+")
