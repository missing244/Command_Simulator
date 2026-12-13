"""MCBE 命令题库（基于真实 MinecraftSimulator）。

判题流程：

1. 从 Text 读取整段答案，按行拆成有效命令，并检查本题允许的命令数；
2. 创建 ``MinecraftSimulator``（challenge + :memory:）；
3. 先对每条命令调用 ``CommandManager.compile`` 做语法/编译检查；
   失败时记录行号、列号和错误信息，并由界面把对应行标红；
4. 全部通过后再调用 ``CommandManager.run_command`` 执行；
5. 执行完成后调用题目的 ``checker(game)``，用模拟世界 API
   查询最终效果；
6. 失败时用专用窗口显示命令、执行结果、反馈和未通过原因，并可把
   ``HtmlClass.CommandListHTML`` 注入后注册为临时网页，自动打开浏览器。
"""
import json, itertools, types, webbrowser, random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Literal, List, Optional, Set, Tuple

import tkinter
import tkinter.messagebox

import package.tk_tool as tk_tool
from . import constant as AppConstant
from ..bedrock_edition import CommandClass
from ..bedrock_edition.DebugUtility import HtmlClass, build_result_nodes
from ..bedrock_edition.GameClass import MinecraftSimulator


# ---------------------------------------------------------------------------
# 文本拆分 / 结果辅助
# ---------------------------------------------------------------------------
def split_commands(script: str) :
    """把整段答案拆成非空命令；``#`` 开头视为注释。"""
    result:List[Tuple[int, str]] = []
    for line_no, line in enumerate((script or "").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        while line.startswith("/"):
            line = line[1:].strip()
        if line: result.append((line_no, line))
    return result

def result_success(result: Any) -> bool:
    """判断 CommandManager 返回的原生结果。"""
    if isinstance(result, CommandClass.CommandResult):
        return bool(result.success)
    if isinstance(result, CommandClass.CompileError):
        return False
    return bool(getattr(result, "success", False))

def result_text(result: Any) -> str:
    if isinstance(result, CommandClass.CommandResult):
        return str(result.output)
    if isinstance(result, CommandClass.CompileError):
        return str(result.message)
    return str(getattr(result, "error", "") or result)


# ---------------------------------------------------------------------------
# 模拟器会话
# ---------------------------------------------------------------------------
class SimulatorSession(MinecraftSimulator):
    """一次判题使用的 MinecraftSimulator 会话。

    使用 ``challenge=True`` + ``Path(":memory:")``，不启动 tick 线程。
    """

    def __init__(self) -> None:
        super().__init__(Path(":memory:"), challenge=True)
        self.GameSource.deserialization()
        self.MinecraftWorld.deserialization()
        self.DimensionManager.deserialization()

        Overworld = self.DimensionManager.get_dimension("overworld")
        self.argument_passing = {}
        self.default_context = CommandClass.CommandContext("Server", Overworld, [0, 0, 0], [0.0, 0.0])
        self._load_region("overworld", -100, -100, 100, 100)
        self._load_region("nether", -100, -100, 100, 100)
        self._load_region("the_end", -100, -100, 100, 100)

    def _load_region(self, dim: str, x1: int, z1: int, x2: int, z2: int) -> None:
        cx1, cx2 = int(x1) // 16, int(x2) // 16
        cz1, cz2 = int(z1) // 16, int(z2) // 16
        dimension = self.DimensionManager.get_dimension(dim)
        for cx in range(min(cx1, cx2), max(cx1, cx2) + 1):
            for cz in range(min(cz1, cz2), max(cz1, cz2) + 1):
                dimension.__load_chunk__((cx * 16, cz * 16))

    def _run_commands(self, *command:str) :
        return [
            self.CommandManager.run_command(self.default_context, _c)
            for _c in command
        ]

    def _get_score(self, objective: str, entity_or_str) :
        objective_obj = self.MinecraftWorld.Scoreboard.get_objective(objective)
        identity = self.MinecraftWorld.Scoreboard.register_identity(entity_or_str)
        return objective_obj.get_score(identity)
    
    def close(self) -> None:
        # challenge 模式不会写盘；只做收尾，不启动/结束 tick 线程
        try: self.__ending__()
        except Exception: pass


# ---------------------------------------------------------------------------
# 判题上下文：语法/编译检查、命令执行、最终效果查询都集中在这里
# ---------------------------------------------------------------------------
class Validation:
    """一次答案验证的完整上下文。

    这个对象同时保存：

    - ``commands``：拆分后的有效命令（行数 + 命令字符串）；
    - ``compile_error``：命令的编译错误（行数 + 错误对象）；
    - ``results``：每条命令的原生执行结果；
    - ``ok / stage / message``：整体验证状态；
    - ``session``：本次验证使用的 MinecraftSimulator。

    """

    def __init__(self, answer:str, question:"Question") -> None:
        self.commands = split_commands(answer)
        self.max_commands = question.max_commands
        self.repeat_tick = question.repeat_tick

        self.session = SimulatorSession()
        self.ok = False
        self.stage:Literal["input", "compile", "start_up", "run"] = ""
        self.message = ""
        self.compile_error = []
        self.results = []

    def __repr__(self) -> str:
        return ("ValidationContext(ok=%r, stage=%r,"
                "commands=%d, results=%d)" % (
                    self.ok, self.stage, len(self.commands), len(self.results)))

    # ----- 验证流程 -----------------------------------------------------
    def check_input(self) -> bool:
        self.stage = "input"
        if not self.commands: self.message="没有有效命令内容" ; return False
        if len(self.commands) > self.max_commands:
            self.message="本题最多允许 %d 条有效命令，当前 %d 条" \
                % (self.max_commands, len(self.commands))
            return False
        return True
    
    def compile_all(self) -> bool:
        """先做命令数量检查，再逐条 compile。"""

        self.stage = "compile"
        for line_no, command in self.commands:
            result = self.session.CommandManager.compile(command)
            if not callable(result): self.compile_error.append((line_no, result))
        return not bool(self.compile_error)

    def run_startup(self, start_up:Optional[Callable[[SimulatorSession], None]]) -> bool:
        self.stage = "start_up"
        if callable(start_up) : start_up(self.session)
        return True

    def run_all(self) -> bool:
        """全部编译通过后逐条执行。"""
        self.stage = "run"
        for times in range(1, self.repeat_tick+1) :
            for _, command in self.commands :
                result:CommandClass.CommandResult = self.session.CommandManager.run_command(
                    self.session.default_context, command)
                result.output = ("{第%s次执行} " % times) + result.output
                self.results.append(result)
        return True

    def run_checker(self, checker:Callable[[SimulatorSession], bool]) :
        """执行题目的 checker，用模拟世界 API 验证最终效果。"""
        self.stage = "check"
        result_value = checker(self.session)

        if result_value :
            self.ok = True
            self.message = "验证通过"
        else : self.message = "命令执行结果未满足题目要求"


    def close(self) -> None:
        try: self.session.close()
        except Exception: pass

def compile_error_info(result: Any, line_no: int) -> tuple:
    """从 ParserResult / CompileError 提取行、列和消息。"""
    if isinstance(result, CommandClass.CompileError):
        column = 1
        parser_result = getattr(result, "parser_result", None)
        tokens = getattr(parser_result, "tokens", None) or []
        index = getattr(result, "start_index", 0)
        if 0 <= index < len(tokens):
            column = int(tokens[index].get("start", 0)) + 1
        return line_no, column, str(getattr(result, "message", result))

    error = getattr(result, "error", None)
    pos = getattr(error, "pos", None)
    column = int(pos[0]) + 1 if pos else 1
    return line_no, column, str(error if error is not None else result)


# ---------------------------------------------------------------------------
# 题目对象
# ---------------------------------------------------------------------------
@dataclass
class Question:
    id: str
    text: str
    level: Literal[1,2,3]
    checker: Optional[Callable[[SimulatorSession], Any]]
    start_up: Callable[[SimulatorSession], None] = None
    repeat_tick: int = 1
    max_commands: int = 1000

    def check(self, answer:str) -> Validation:
        context = Validation(answer, self)

        def run_checker() -> bool:
            if not callable(self.checker):
                context.message = "题目尚未配置 checker"
                return False
            context.run_checker(self.checker)
            return True

        checks = [
            context.check_input, 
            context.compile_all, 
            lambda:context.run_startup(self.start_up), 
            context.run_all, 
            run_checker,
        ]
        try:
            for _ in itertools.takewhile(lambda x: x(), checks) : pass
        except Exception as err:
            context.message = "判题异常：%s" % err
        finally:
            context.close()
        return context

class QuestionBank:

    def __init__(self) -> None:
        self.questions: List[Question] = []

    def __len__(self) -> int:
        return len(self.questions)

    def __iter__(self):
        return iter(self.questions)

    def __getitem__(self, index: int) -> Question:
        return self.questions[index]

    def register(self, id: str, text: str, level:Literal[1,2,3,4,5], 
        start_up: Optional[Callable[[SimulatorSession], None]] = None,
        checker: Optional[Callable[[SimulatorSession], Any]] = None,
        max_commands: Optional[int] = 1000) -> Question:
        
        question_id = (id or "").strip()
        if not question_id:
            raise ValueError("题目 ID 不能为空")
        if level not in {1, 2, 3, 4, 5}:
            raise ValueError("题目 level 必须为1,2,3,4,5")
        if any(question.id == question_id for question in self.questions):
            raise ValueError("题目 ID 重复：%s" % question_id)
        if checker is not None and not callable(checker):
            raise TypeError("checker 必须可调用或为 None")
        if start_up is not None and not callable(start_up):
            raise TypeError("checker 必须可调用或为 None")
        question = Question(
            id=question_id, text=text, checker=checker, level=level,
            start_up=start_up, max_commands=max_commands)
        self.questions.append(question)
        return question


# ---------------------------------------------------------------------------
# 专用网页详情
# ---------------------------------------------------------------------------
def build_command_list_html(validation) -> str:
    results = list(getattr(validation, "results", []))
    command_results = [
        result for result in results
        if isinstance(result, CommandClass.CommandResult)
    ]

    # 用 DebugUtility 的展平函数保留 execute 等命令的父子层级。
    nodes = build_result_nodes(command_results)
    for node in nodes:
        result = node.pop("result")
        node.update(result.serialization_lightweight())

    compile_errors = {}
    for line_no, result in getattr(validation, "compile_error", []):
        line, column, message = compile_error_info(result, line_no)
        compile_errors[line_no] = (column, message)

    remark = str(getattr(validation, "message", "") or "")
    if compile_errors:
        line_no, (column, message) = next(iter(compile_errors.items()))
        remark = "第 %s 行第 %s 列开始：%s" % (line_no, column, message)

    remark_json = json.dumps(remark, ensure_ascii=False).replace("</", "<\\/")
    nodes_json = json.dumps(nodes, ensure_ascii=False).replace("</", "<\\/")
    html = HtmlClass.CommandListHTML
    html = html.replace('/*__DEBUG_REMARK__*/""', remark_json, 1)
    html = html.replace('/*__DEBUG_NODES__*/[]', nodes_json, 1)
    return html


# ---------------------------------------------------------------------------
# 题库界面
# ---------------------------------------------------------------------------
class CommandQB(tkinter.Frame):
    """严格沿用主窗口 300x640 布局的题库界面。

    题库进度保存在 ``user_manager.save_data["command_qb"]``：
    ``solved`` 是已通过题目 ID 列表，``current`` 是当前题目下标。
    """

    def __init__(self, main_win, **karg) -> None:
        super().__init__(main_win.window, **karg)
        self.main_win = main_win
        self.bank = build_default_bank()
        self.index = 0
        self.solved: Set[str] = set()
        self._detail_window = None
        self._report_window = None
        self._answer_question_id: Optional[str] = None
        self._loading_answer = False

        win_w = self.main_win.window.winfo_width()
        win_h = self.main_win.window.winfo_height()
        if win_w <= 1: win_w = 300
        if win_h <= 1: win_h = 640
        self._width = win_w
        self._height = win_h - max(int(win_h * 0.075), 40)
        self.configure(width=self._width, height=self._height)
        self.pack_propagate(False)

        self._build_ui()
        self._load_progress()
        self.show_question()

    # ----- 进度持久化 ---------------------------------------------------
    def _progress_store(self):
        manager = getattr(self.main_win, "user_manager", None)
        data = getattr(manager, "save_data", None) if manager is not None else None
        if not isinstance(data, dict): return None
        store = data.get("command_qb")
        if not isinstance(store, dict):
            store = {"solved": [], "current": 0}
            data["command_qb"] = store
        if not isinstance(store.get("solved"), list):
            store["solved"] = []
        if not isinstance(store.get("current"), int):
            store["current"] = 0
        if not isinstance(store.get("answers"), dict):
            store["answers"] = {}
        return store

    def _load_progress(self) -> None:
        store = self._progress_store()
        if store is None:
            return
        ids = {question.id for question in self.bank.questions}
        self.solved = {qid for qid in store["solved"]
                       if isinstance(qid, str) and qid in ids}
        current = store.get("current", 0)
        if not isinstance(current, int):
            current = 0
        if self.bank.questions:
            self.index = max(0, min(current, len(self.bank.questions) - 1))
        else:
            self.index = 0
        self._save_progress()

    def _save_progress(self) -> None:
        """把已通过题目和当前题号写进 save_data。

        只改内存里的 ``user_manager.save_data``，落盘交给它的定时 ``write_back``。
        """
        store = self._progress_store()
        if store is None:
            return
        store["solved"] = sorted(self.solved)
        store["current"] = int(self.index)

    # ----- 界面 ---------------------------------------------------------
    def _font(self, size: int, **kw):
        return tk_tool.get_default_font(size, **kw)

    def _build_ui(self) -> None:
        top = tkinter.Frame(self, height=int(self._height*0.07))
        top.pack(fill="x", pady=(4, 0))
        top.pack_propagate(False)
        tkinter.Button(
            top, text="←", width=3, font=self._font(11), background="orange",
            command=self.back_to_welcome).place(x=6, rely=0.5, anchor="w")
        tkinter.Label(
            top, text="MCBE命令题库", font=self._font(18), fg="black"
        ).place(relx=0.5, rely=0.5, anchor="center")

        warp_width = self._width * (0.95 if AppConstant.SoftwarePlatform == "android" else 0.9)
        self.question_label = tkinter.Label(self, text="", font=self._font(11),
            justify="left", anchor="nw", wraplength=int(warp_width), height=5, fg="black")
        self.question_label.pack(fill="x", padx=12, pady=(4, 2))

        answer_frame = tkinter.Frame(self)
        answer_frame.pack(fill="x", padx=12)
        self.answer_text = tkinter.Text(answer_frame, height=15, width=28, font=self._font(10), undo=True)
        self.answer_text.tag_configure(
            "syntax_error", foreground="#9c1414", underline=True)
        answer_scroll = tkinter.Scrollbar(
            answer_frame, orient="vertical", command=self.answer_text.yview)
        self.answer_text.configure(yscrollcommand=answer_scroll.set)
        self.answer_text.grid(row=0, column=0, sticky="nsew")
        answer_scroll.grid(row=0, column=1, sticky="ns")
        answer_frame.grid_columnconfigure(0, weight=1)
        self.answer_text.bind("<<Modified>>", self._on_answer_modified)
        self.answer_text.edit_modified(False)
        self.answer_text.bind("<FocusIn>", self.main_win.set_focus_input)
        self.answer_text.bind("<Control-Return>", self._on_submit_hotkey)

        button_frame = tkinter.Frame(self)
        button_frame.pack(fill="x", padx=12, pady=(4, 0))
        for column in range(3):
            button_frame.grid_columnconfigure(column, weight=1)
        tkinter.Button(
            button_frame, text="提交答案", bg="#66ccff", font=self._font(10),
            width=9, command=self.submit_answer).grid(
                row=0, column=0, columnspan=3, padx=2, pady=2, sticky="ew")
        tkinter.Button(
            button_frame, text="上一题", bg="#e9ff46", font=self._font(9),
            width=6, command=self.prev_question).grid(
                row=1, column=0, padx=2, pady=2, sticky="ew")
        tkinter.Button(
            button_frame, text="做题详情", bg="#ffcc66", font=self._font(9),
            width=9, command=self.show_details).grid(
                row=1, column=1, padx=2, pady=2, sticky="ew")
        tkinter.Button(
            button_frame, text="下一题", bg="#e9ff46", font=self._font(9),
            width=6, command=self.next_question).grid(
                row=1, column=2, padx=2, pady=2, sticky="ew")

        # 底部跳转题号
        jump_frame = tkinter.Frame(self)
        jump_frame.pack(side="bottom", fill="x", padx=12, pady=(2, 4))
        tkinter.Button(jump_frame, text="跳题", bg="#4af17f", font=self._font(9),
            width=5, command=self.jump_to_question).pack(side="right")
        self.jump_total_label = tkinter.Label(jump_frame, text="", font=self._font(9), fg="#666666")
        self.jump_total_label.pack(side="right", padx=(6, 0))
        self.jump_entry = tkinter.Entry(jump_frame, width=5, font=self._font(9), justify="center")
        self.jump_entry.pack(side="right", padx=(4, 4), ipady=1)
        self.jump_entry.bind("<Return>", self._on_jump_entry)

    # ----- 题库刷新 -----------------------------------------------------
    def refresh(self) -> None:
        self.show_question()

    def reset_progress(self) -> None:
        self.index = 0
        self.solved.clear()
        self._save_progress()
        self.show_question()

    # ----- 显示 ---------------------------------------------------------
    def _current_question(self) -> Optional[Question]:
        if not self.bank.questions:
            return None
        self.index %= len(self.bank.questions)
        return self.bank.questions[self.index]

    def show_question(self) -> None:
        # 切题前先把旧题目的 Text 内容写进用户数据的 answers
        self._save_answer_text()

        question = self._current_question()
        self.answer_text.tag_remove("syntax_error", "1.0", "end")
        if hasattr(self, "jump_entry"):
            self.jump_entry.delete(0, "end")
            self.jump_entry.insert(0, str(self.index + 1))
        if hasattr(self, "jump_total_label"):
            self.jump_total_label.config(text="/ %d" % len(self.bank.questions))

        self._loading_answer = True
        try:
            self.answer_text.delete("1.0", "end")
            if question is None:
                self._answer_question_id = None
                self.question_label.config(text="题库还是空的。")
                return

            self._answer_question_id = question.id
            star_lvl = "[" + ("★" * question.level) + ("☆" * (3 - question.level)) + "]"
            self.question_label.config(text=star_lvl+question.text)
            store = self._progress_store()
            if store is not None:
                saved = store.get("answers", {}).get(question.id, "")
                if saved:
                    self.answer_text.insert("1.0", saved)
        finally:
            self._loading_answer = False
            self.answer_text.edit_modified(False)

    # ----- 答案即时保存 -------------------------------------------------
    def _save_answer_text(self) -> None:
        """把当前 Text 内容写入 save_data，不调用 write_back。"""
        question_id = self._answer_question_id
        if not question_id:
            return
        store = self._progress_store()
        if store is None:
            return
        answers = store.get("answers")
        if not isinstance(answers, dict):
            answers = {}
            store["answers"] = answers
        answers[question_id] = self.answer_text.get("1.0", "end-1c")

    def _on_answer_modified(self, event=None) -> None:
        if self._loading_answer:
            return
        if not self.answer_text.edit_modified():
            return
        self.answer_text.edit_modified(False)
        self._save_answer_text()

    # ----- 交互 ---------------------------------------------------------
    def _on_submit_hotkey(self, event=None):
        self.submit_answer()
        return "break"

    def _mark_error(self, line: int, column: int) -> None:
        line = max(1, int(line))
        column = max(1, int(column or 1))
        end = "%d.end" % line
        line_text = self.answer_text.get("%d.0" % line, end)
        if column > len(line_text):
            # 错误发生在行尾时，整行标红（否则 tag 范围长度为 0）
            start = "%d.0" % line
        else:
            start = "%d.%d" % (line, column - 1)
        self.answer_text.tag_add("syntax_error", start, end)
        self.answer_text.see(start)

    def submit_answer(self) -> None:
        question = self._current_question()
        if question is None: return

        answer = self.answer_text.get("1.0", "end-1c")
        self._save_answer_text()
        self.answer_text.tag_remove("syntax_error", "1.0", "end")
        self.update_idletasks()

        try: validation = question.check(answer)
        except Exception as err:
            validation = types.SimpleNamespace(
                ok=False,
                message="判题异常：%s" % err,
                commands=[],
                compile_error=[],
                results=[],
                stage="error",
            )

        # 编译失败：标红错误发生的行
        if validation.compile_error:
            for line_no, result in validation.compile_error:
                line, column, _ = compile_error_info(result, line_no)
                self._mark_error(line, column)

        if validation.ok:
            self.solved.add(question.id)
            self._save_progress()
        self.show_report(validation)

    def show_report(self, validation) -> None:
        """专用验证结果窗口。"""
        if self._report_window is not None:
            try:
                if self._report_window.winfo_exists():
                    self._report_window.destroy()
            except tkinter.TclError: pass
            self._report_window = None

        ok = bool(getattr(validation, "ok", False))
        window = tkinter.Toplevel(self)
        self._report_window = window
        window.title("Validate " + ("Success" if ok else "Failure"))
        window.transient(self.main_win.window)
        window.resizable(False, False)

        width = int(self._width - 20)
        height = int(self._height * 0.8)
        root = self.main_win.window
        root_x, root_y = root.winfo_rootx(), root.winfo_rooty()
        root_w, root_h = root.winfo_width(), root.winfo_height()
        if root_w <= 1:
            root_w, root_h = self._width, self._height + 48
        window.geometry("%dx%d+%d+%d" % (
            width, height,
            root_x + (root_w - width) // 2,
            root_y + (root_h - height) // 2))

        bottom = tkinter.Frame(window)
        bottom.pack(side="bottom", fill="x")
        tkinter.Button(bottom, text="查看详细执行信息", font=self._font(9), background="#ea71ff",
            command=lambda: self._open_web_report(validation)).pack(
            side="left", padx=4, pady=4, expand=True, fill="x")
        tkinter.Button(bottom, text="关闭", font=self._font(9), background="#ea71ff",
            command=self._close_report).pack(side="left", padx=4, pady=4, expand=True, fill="x")

        body = tkinter.Frame(window)
        body.pack(fill="both", expand=True)
        text = tkinter.Text(body, wrap="char", font=self._font(9), padx=6, pady=6)
        scroll = tkinter.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("ok", foreground="#0a7a2f")
        text.tag_configure("bad", foreground="#9c1414")
        text.tag_configure("normal", foreground="#333333")

        if ok:
            text.insert("end", "答案验证通过\n", "ok")
            text.insert("end", getattr(validation, "message", ""), "normal")

            all_done = (bool(self.bank.questions)
                and all(question.id in self.solved
                for question in self.bank.questions))
            if all_done:
                text.insert("end", "\n\n\n\n\n\n\n", "ok")
                text.insert(
                    "end",
                    "恭喜你！你已经通过了全部 %d 道命令题。\n\n"
                    % len(self.bank.questions),
                    "ok")
                text.insert(
                    "end",
                    "   从第一条命令到最后一道综合题，靠的不是运气，"
                    "而是你的耐心、思考和一次次尝试。\n"
                    "   请把这份“再试一次”的劲头带到以后：不管是更复杂的命令、"
                    "编程学习，还是生活中的其他事情。\n"
                    "   继续加油，愿你在命令的世界里越来越熟练，"
                    "也愿你在未来每一件想做的事情上，都能保持好奇、坚持和勇气。",
                    "normal")
        else:
            text.insert("end", "答案验证失败\n", "bad")
            for line_no, result in getattr(validation, "compile_error", []):
                line, column, message = compile_error_info(result, line_no)
                text.insert("end", "行%d第 列%d：%s\n" % (line, column, message), "bad")

            reason = str(getattr(validation, "message", "") or "")
            if reason: text.insert("end", "未通过原因：%s\n" % reason, "bad")
            text.insert("end", "\n")

            commands = list(getattr(validation, "commands", []))
            results = list(getattr(validation, "results", []))
            for index, item in enumerate(commands):
                if isinstance(item, tuple) and len(item) == 2: line_no, command = item
                else: line_no, command = index + 1, str(item)
                raw = results[index] if index < len(results) else None
                text.insert("end", "第 %d 行：%s\n" % (line_no, command), "normal")
                if raw is None:
                    text.insert("end", "结果：语法/编译错误未执行\n\n", "normal")
                    continue
                text.insert("end", "结果：%s\n" % (
                    "成功" if result_success(raw) else "失败"), "normal")
                text.insert("end", "反馈：%s\n\n" % result_text(raw), "normal")

            if not reason:
                for _, result in zip(commands, results):
                    if not result_success(result):
                        reason = result_text(result)
                        break
        text.config(state="disabled")
        window.protocol("WM_DELETE_WINDOW", self._close_report)

    def _close_report(self) -> None:
        if self._report_window is not None:
            try:
                self._report_window.destroy()
            except tkinter.TclError:
                pass
            self._report_window = None

    def _open_web_report(self, validation) -> None:
        compile_errors = list(getattr(validation, "compile_error", []) or [])
        if compile_errors:
            messages = []
            for line_no, result in compile_errors:
                line, column, message = compile_error_info(result, line_no)
                messages.append("第 %d 行第 %d 列：%s" % (line, column, message))
            tkinter.messagebox.showerror("Error", "命令存在语法/编译错误\n请修改正确后再次执行")
            return

        server = getattr(self.main_win, "http_server", None)
        register = getattr(server, "register_tempfile", None)
        if not callable(register):
            tkinter.messagebox.showwarning(
                "提示", "当前环境没有临时网页注册函数，无法打开网页详情。")
            return
        try:
            url = register(build_command_list_html(validation))
        except Exception as err:
            tkinter.messagebox.showerror("错误", "生成网页失败：%s" % err)
            return
        if url:
            webbrowser.open(url)

    def show_details(self) -> None:
        """弹出做题详情：总题数、已通过、当前题和每题状态。"""
        if self._detail_window is not None:
            try:
                if self._detail_window.winfo_exists():
                    self._detail_window.lift()
                    self._detail_window.focus_set()
                    return
            except tkinter.TclError:
                pass
            self._detail_window = None

        window = tkinter.Toplevel(self)
        self._detail_window = window
        window.title("Question Details")
        window.transient(self.main_win.window)
        window.resizable(False, False)

        width = int(self._width - 20)
        height = int(self._height * 0.8)
        root = self.main_win.window
        root_x, root_y = root.winfo_rootx(), root.winfo_rooty()
        root_w, root_h = root.winfo_width(), root.winfo_height()
        if root_w <= 1:
            root_w, root_h = self._width, self._height + 48
        window.geometry("%dx%d+%d+%d" % (
            width, height,
            root_x + (root_w - width) // 2,
            root_y + (root_h - height) // 2))

        bottom = tkinter.Frame(window)
        bottom.pack(side="bottom", fill="x")
        tkinter.Button(bottom, text="关闭", font=self._font(10), width=6,
            background="#6fff7b", command=self._close_details).pack(pady=4)

        body = tkinter.Frame(window)
        body.pack(fill="both", expand=True)
        text = tkinter.Text(body, wrap="none", font=self._font(9), padx=6, pady=6)
        scroll = tkinter.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)

        text.tag_configure("done", foreground="#0a7a2f")
        text.tag_configure("current", foreground="#2756FF")
        text.tag_configure("normal", foreground="#333333")
        total = len(self.bank.questions)
        solved_count = sum(1 for q in self.bank.questions if q.id in self.solved)
        text.insert("end", "共 %d 题，已通过 %d 题\n\n" % (total, solved_count), "normal")
        for i, question in enumerate(self.bank.questions):
            mark = "✓" if question.id in self.solved else "○"
            pointer = "▶" if i == self.index else ""
            title = question.text.replace("\n", " ")
            if len(title) > 20: title = title[:20] + "…"
            if i == self.index: tag = "current"
            elif question.id in self.solved: tag = "done"
            else: tag = "normal"
            text.insert("end", "%s%s%d.%s\n" % (pointer, mark, i+1, title), tag)
        text.config(state="disabled")
        window.protocol("WM_DELETE_WINDOW", self._close_details)

    def _close_details(self) -> None:
        if self._detail_window is not None:
            try:
                self._detail_window.destroy()
            except tkinter.TclError:
                pass
            self._detail_window = None

    def _on_jump_entry(self, event=None):
        self.jump_to_question()
        return "break"

    def jump_to_question(self) -> None:
        if not self.bank.questions:
            return
        value = self.jump_entry.get().strip()
        try:
            number = int(value)
        except (TypeError, ValueError):
            tkinter.messagebox.showerror(
                "跳转失败", "请输入 1 到 %d 之间的题号。" % len(self.bank.questions))
            return
        if number < 1 or number > len(self.bank.questions):
            tkinter.messagebox.showerror(
                "跳转失败", "题号超出范围：1 到 %d。"
                % len(self.bank.questions))
            return
        self.index = number - 1
        self._save_progress()
        self.show_question()

    def prev_question(self) -> None:
        if not self.bank.questions:
            return
        self.index = (self.index - 1) % len(self.bank.questions)
        self._save_progress()
        self.show_question()

    def next_question(self) -> None:
        if not self.bank.questions:
            return
        self.index = (self.index + 1) % len(self.bank.questions)
        self._save_progress()
        self.show_question()

    def back_to_welcome(self) -> None:
        self.main_win.set_display_frame("welcome_screen")



# ---------------------------------------------------------------------------
# 内置题目
# ---------------------------------------------------------------------------
def build_default_bank() -> QuestionBank:
    bank = QuestionBank()

    # ------------------------------------------------------------------
    # 本地判题辅助
    # ------------------------------------------------------------------
    def add_question(qid: str, text: str, level: int, startup=None,
            checker=None, max_commands: int = 1, repeat_tick: int = 1):
        question = bank.register(
            qid, text, level, start_up=startup,
            checker=checker, max_commands=max_commands)
        question.repeat_tick = repeat_tick
        return question

    def add_one_player(session:SimulatorSession) :
        session.player_deserialization(1)

    def block_at(session:SimulatorSession, x: int, y: int, z: int):
        return session.DimensionManager.get_dimension("overworld").get_block(
            (int(x), int(y), int(z)))

    def block_checker(x:int, y:int, z:int, name: str,
        state: str = None, value=None):
        def checker(session:SimulatorSession) -> bool:
            try: block = block_at(session, x, y, z)
            except Exception: return False
            if block.Permutation.name != name: return False
            if state is None: return True
            return block.Permutation.states.get(state) == value
        return checker

    def rect_checker(x1:int, y1:int, z1:int, x2:int, y2:int, z2:int, name:str):
        def checker(session) -> bool:
            for x in range(min(x1, x2), max(x1, x2) + 1):
                for y in range(min(y1, y2), max(y1, y2) + 1):
                    for z in range(min(z1, z2), max(z1, z2) + 1):
                        try: block = block_at(session, x, y, z)
                        except Exception: return False
                        if block.Permutation.name != name: return False
            return True
        return checker

    def map_checker(mapping):
        def checker(session:SimulatorSession) -> bool:
            for (x, y, z), name in mapping.items():
                try: block = block_at(session, x, y, z)
                except Exception: return False
                if block.Permutation.name != name: return False
            return True
        return checker

    def tag_checker(tag: str, present: bool = True):
        def checker(session) -> bool:
            if not session.OnlinePlayer:
                return False
            return (tag in session.OnlinePlayer[0].Tags) == present
        return checker

    def item_count(session:SimulatorSession, identifier: str) -> int:
        if not session.OnlinePlayer:
            return 0
        total = 0
        player = session.OnlinePlayer[0]
        for attr in ("HotBar", "Inventory"):
            inventory = getattr(player, attr, None)
            if inventory is None:
                continue
            for stack in getattr(inventory, "Items", []):
                if stack is not None and getattr(stack, "Identifier", "") == identifier:
                    total += int(getattr(stack, "Count", 0))
        return total

    def item_checker(identifier: str, expected: int = None):
        def checker(session) -> bool:
            count = item_count(session, identifier)
            return count >= expected if expected is None else count == expected
        return checker

    def player_position_checker(x: float, y: float, z: float):
        def checker(session) -> bool:
            if not session.OnlinePlayer:
                return False
            pos = session.OnlinePlayer[0].Pos
            return (abs(float(pos[0]) - x) < 0.75
                    and abs(float(pos[1]) - y) < 1.01
                    and abs(float(pos[2]) - z) < 0.75)
        return checker

    def weather_checker(value: str):
        def checker(session) -> bool:
            return session.MinecraftWorld.WeatherType == value
        return checker

    def time_checker(value: int):
        def checker(session) -> bool:
            return (session.DimensionManager.get_dimension("overworld")
                    .Timer.get_time_of_day() == value)
        return checker

    # ------------------------------------------------------------------
    # Level 1：基础命令通晓
    # ------------------------------------------------------------------
    
    def startup_clear(session:SimulatorSession):
        session.player_deserialization(1)
        random_count = session.argument_passing["count"] = random.randint(5, 55)
        session._run_commands("give @a diamond %s" % random_count)
    def checker_clear(session:SimulatorSession):
        random_count = session.argument_passing["count"]
        player = session.OnlinePlayer[0]
        idx = player.HotBar.first_item()
        if idx is None : return False
        return player.HotBar.get_item(idx, deepcopy=False).Count == (random_count-3)
    add_question("l1_clear_01",
        "玩家背包里有钻石，用一条命令清除3颗钻石。",
        1, startup=startup_clear, checker=checker_clear)

    def checker_difficulty(session:SimulatorSession):
        return session.MinecraftWorld.Difficulty == 3
    add_question("l1_difficulty_01",
        "把游戏难度设置为困难(hard)。",
        1, checker=checker_difficulty)

    def checker_effect(session:SimulatorSession):
        component = session.OnlinePlayer[0].get_component("minecraft:effect", bottom=True)
        test1 = component.get_effect_duration("speed") == 10 * 20
        test2 = component.get_effect_amplifier("speed") == 1
        return test1 and test2
    add_question("l1_effect_01",
        "给玩家者添加10秒，2级的速度效果。",
        1, startup=add_one_player, checker=checker_effect)

    def checker_gamerule_daylight(session:SimulatorSession):
        return session.MinecraftWorld.GameRule.dodaylightcycle is False
    add_question("l1_gamerule_01",
        "玩家想要关闭服务器的日夜循环，请用一条命令实现。",
        1, checker=checker_gamerule_daylight)
    def checker_gamerule_keep(session:SimulatorSession):
        return session.MinecraftWorld.GameRule.keepinventory is True
    add_question("l1_gamerule_02",
        "玩家想要启用服务器的死亡不掉落功能，请用一条命令实现。",
        1, checker=checker_gamerule_keep)

    def startup_gamemode(session:SimulatorSession):
        session.player_deserialization(3)
    def checker_gamemode(session:SimulatorSession):
        return all(player.GameMode.Mode == 2 for player in session.OnlinePlayer)
    add_question("l1_gamemode_01",
        "把所有玩家的游戏模式改为冒险模式。",
        1, startup=startup_gamemode, checker=checker_gamemode)

    def checker_give(session:SimulatorSession):
        count = 0
        for inventory in (session.OnlinePlayer[0].HotBar, session.OnlinePlayer[0].Inventory):
            idx = inventory.first_item()
            if idx is None : continue
            item = inventory.Items[idx]
            if item.Identifier != "minecraft:emerald" : continue
            count += int(item.Count)
        return count == 4
    add_question("l1_give_01",
        "世界上有一个玩家，给这个玩家4个绿宝石。",
        1, startup=add_one_player, checker=checker_give)

    def checker_inputpermission(session:SimulatorSession):
        return session.OnlinePlayer[0].InputPermission.get_permission("jump") is False
    add_question("l1_inputpermission_01",
        "关闭玩家的跳跃输入权限。",
        1, startup=add_one_player,
        checker=checker_inputpermission)

    def checker_spawnpoint(session:SimulatorSession):
        point = session.OnlinePlayer[0].SpawnPoint
        return (abs(float(point[0]) - 4.5) < 0.01
            and abs(float(point[1]) - 5.0) < 0.01
            and abs(float(point[2]) - 6.5) < 0.01)
    add_question("l1_spawnpoint_01",
        "把玩家的个人出生点设置为(4.5,5,6.5)。",
        1, startup=add_one_player, checker=checker_spawnpoint)

    def checker_tag_add(session:SimulatorSession):
        return "vip" in session.OnlinePlayer[0].Tags
    add_question("l1_tag_01",
        "世界上有一个玩家，给玩家添加标签vip。",
        1, startup=add_one_player, checker=checker_tag_add)

    def startup_tag_remove(session:SimulatorSession):
        session.player_deserialization(1)
        session._run_commands("tag @a add old")
    def checker_tag_remove(session:SimulatorSession):
        return "old" not in session.OnlinePlayer[0].Tags
    add_question("l1_tag_02",
        "玩家已有标签old，用一条命令移除这个标签。",
        1, startup=startup_tag_remove, checker=checker_tag_remove)

    def checker_tp_01(session:SimulatorSession):
        pos = session.OnlinePlayer[0].Pos
        return (abs(float(pos[0]) - 1) < 0.01
                and abs(float(pos[1]) - 2) < 0.01
                and abs(float(pos[2]) - 3) < 0.01)
    add_question("l1_tp_01",
        "把玩家传送到精准位置(1,2,3)。",
        1, startup=add_one_player, checker=checker_tp_01)

    def startup_tp_02(session:SimulatorSession):
        session.player_deserialization(2)
        session.argument_passing["near_pos"] = session.CommandManager.search_entity("@a[c=1]")[0].Pos.copy()
        session.argument_passing["far_player"] = session.CommandManager.search_entity("@a[c=-1]")[0]
    def checker_tp_02(session:SimulatorSession):
        return session.argument_passing["near_pos"] == session.argument_passing["far_player"].Pos
    add_question("l1_tp_02",
        "命令执行位置在(0,0,0)，世界上有两个玩家，"
        "把距离(0,0,0)最远的玩家传送到(0,0,0)最近的玩家。",
        1, startup=startup_tp_02, checker=checker_tp_02)

    def checker_xp_01(session:SimulatorSession):
        return int(session.OnlinePlayer[0].LevelInfo.Level) == 5
    add_question("l1_xp_01",
        "给玩家增加5级经验等级。",
        1, startup=add_one_player, checker=checker_xp_01)

    l1_blocks = [
        ("01", 4, 0, 2, "玻璃", "glass", None, None),
        ("02", 6, 0, 4, "装满蜂蜜的蜂巢", "bee_nest", "honey_level", 5)]
    for code, x, y, z, label, name, state, state_val in l1_blocks: add_question(
        "l1_block_%s" % code,
        "用一条命令在坐标(%d,%d,%d)放置一块%s。" % (x, y, z, label),
        1, checker=block_checker(x, y, z, "minecraft:"+name, state, state_val))
    def destroy_setblock_start(session:SimulatorSession) :
        session._run_commands("setblock 1 2 3 brick_block")
    def destroy_setblock(session:SimulatorSession) :
        from ..bedrock_edition.GameClass.entity import EntityItemComponent
        test1 = block_checker(1, 2, 3, "minecraft:diamond_block")(session)
        test2 = session.CommandManager.search_entity("@e[type=item]")
        if bool(test1 and test2) and test2[0].Identifier == "minecraft:item" :
            comp:EntityItemComponent = test2[0].get_component(EntityItemComponent)
            return comp.ItemStack.Identifier == "minecraft:brick_block"
        else : return False
    add_question("l1_block_03",
        "坐标(1,2,3)处现有一块红砖块，用一条命令生成一个红砖块掉落物，并且在该位置放置一块钻石块。",
        1, checker=destroy_setblock, startup=destroy_setblock_start)

    add_question("l1_fill_01",
        "用一条fill命令把(8,0,8)到(10,1,10)的区域填成石头。",
        1, checker=rect_checker(8, 0, 8, 10, 1, 10, "minecraft:stone"))
    l1_fill_02_keep = {(1, 1, 1): "minecraft:glass", (2, 2, 2): "minecraft:gold_block",
        (3, 0, 3): "minecraft:brick_block"}
    def l1_fill_02_startup(session:SimulatorSession) -> None:
        """把区域清成空气，再放几块非空气方块，用来检验 replace 不会覆盖它们。"""
        BlockPermutation = session.SimulatorModule.BlockPermutation
        Overworld = session.DimensionManager.get_dimension("overworld")
        Overworld.fill_blocks((0, 0, 0), (3, 3, 3), BlockPermutation("air"), "replace")
        for pos, name in l1_fill_02_keep.items() :
            Overworld.set_block_permutation(pos, BlockPermutation(name))
    def l1_fill_02_checker(session:SimulatorSession) -> bool:
        """空气必须变成石头，原有的非空气方块必须原样保留。"""
        Overworld = session.DimensionManager.get_dimension("overworld")
        for x in range(4):
            for y in range(4):
                for z in range(4):
                    expected = l1_fill_02_keep.get((x, y, z), "minecraft:stone")
                    if Overworld.get_block((x, y, z)).Permutation.name != expected:
                        return False
        return True
    add_question("l1_fill_02",
        "用一条fill命令把(0,0,0)到(3,3,3)的区域里的空气方块全部填充成石头，"
        "区域里不是空气的方块不能被改变。",
        1, checker=l1_fill_02_checker, startup=l1_fill_02_startup)

    def objective_checker(name:str, display_name:str=None):
        def checker(session:SimulatorSession) -> bool:
            scb_obj = session.MinecraftWorld.Scoreboard.get_objective(name)
            if not scb_obj : return False
            if display_name is not None : return scb_obj.DisplayName == display_name
            return True
        return checker
    add_question("l1_objective_01",
        "创建一个ID为sin的dummy计分板。",
        1, checker=objective_checker("sin"))
    add_question("l1_objective_02",
        "创建一个ID为kills，显示名字为击杀榜的dummy计分板。",
        1, checker=objective_checker("kills", "击杀榜"))
    def startup_call(session:SimulatorSession) :
        session.player_deserialization(2)
        session._run_commands("scoreboard objectives add points dummy")
    def checker_call(session:SimulatorSession) :
        for _player in session.OnlinePlayer :
            if session._get_score("points", _player) != 520 : return False
        return True
    add_question("l1_score_01",
        "世界上有2个玩家，把这两个玩家的points计分板分数设为520。",
        1, startup=startup_call,
        checker=checker_call)
    def startup_call(session:SimulatorSession) :
        session.player_deserialization(5)
        session._run_commands(
            "scoreboard objectives add p1 dummy",
            "scoreboard objectives add p2 dummy",
            "scoreboard players random @a p1 -1000 1000")
    def checker_call(session:SimulatorSession) :
        for _player in session.OnlinePlayer :
            sco1 = session._get_score("p1", _player)
            sco2 = session._get_score("p2", _player)
            if sco1 != sco2 : return False
        return True
    add_question("l1_score_02",
        "世界上有5个玩家，每个玩家的p1计分板都有分数，"
        "使用一条命令将每个玩家的p1计分板分数原模原样的设置到p2计分板。",
        1, startup=startup_call,
        checker=checker_call)

    def checker_call(session:SimulatorSession):
        pigs = session.CommandManager.search_entity("@e[type=pig]")
        if not pigs : return False
        pig = pigs[0]
        return pig.Pos[0] == 2 and pig.Pos[1] == 0 and pig.Pos[2] == 1
    add_question("l1_summon_01",
        "在坐标(2.0,0.0,1.0)召唤一只猪。",
        1, checker=checker_call)









    return bank

    # ------------------------------------------------------------------
    # Level 2：多命令、计分板运算、标签、物品、execute
    # ------------------------------------------------------------------
    l2_fills = [
        ("01", 0, 1, 0, 4, 1, 4, "石头", "stone"),
        ("02", 6, 1, 0, 7, 2, 1, "玻璃", "glass"),
        ("03", 9, 1, 9, 9, 3, 9, "砖块", "brick_block"),
        ("04", 11, 1, 9, 12, 2, 9, "金块", "gold_block"),
    ]
    for code, x1, y1, z1, x2, y2, z2, label, name in l2_fills:
        add_question("l2_fill_%s" % code,
            "用一条 fill 命令把(%d, %d, %d)到(%d, %d, %d)的区域填成%s。"
            % (x1, y1, z1, x2, y2, z2, label),
            2, checker=rect_checker(
                x1, y1, z1, x2, y2, z2, "minecraft:" + name))

    add_question("l2_fill_05",
        "先把(0, 1, 6)到(2, 1, 8)填成玻璃，再用一条命令把同一区域替换成石头。",
        2, startup=start_commands("fill 0 1 6 2 1 8 glass"),
        checker=rect_checker(0, 1, 6, 2, 1, 8, "minecraft:stone"))

    add_question("l2_score_01",
        "创建计分板 kills，并把 Alice 的 kills 分数设为 5。",
        2, checker=lambda session: (
            objective_checker("kills")(session)
            and score_checker("kills", "Alice", 5)(session)),
        max_commands=2)

    add_question("l2_score_02",
        "计分板 kills 中 Alice 已有 3 分，使用一条命令给 Alice 增加 4 分。",
        2, startup=start_scores("kills", ("Alice", 3)),
        checker=score_checker("kills", "Alice", 7))

    add_question("l2_score_03",
        "计分板 kills 中 Alice 已有 10 分，使用一条命令给 Alice 减少 3 分。",
        2, startup=start_scores("kills", ("Alice", 10)),
        checker=score_checker("kills", "Alice", 7))

    add_question("l2_score_04",
        "计分板 points 中 A=4、B=2，用一条命令执行 A += B。",
        2, startup=start_scores("points", ("A", 4), ("B", 2)),
        checker=score_checker("points", "A", 6))

    add_question("l2_score_05",
        "计分板 points 中 A=5、B=3，用一条命令执行 A -= B。",
        2, startup=start_scores("points", ("A", 5), ("B", 3)),
        checker=score_checker("points", "A", 2))

    add_question("l2_score_06",
        "计分板 points 中 A=3、B=4，用一条命令执行 A *= B。",
        2, startup=start_scores("points", ("A", 3), ("B", 4)),
        checker=score_checker("points", "A", 12))

    add_question("l2_tag_01",
        "给命令执行者添加标签 vip。",
        2, startup=start_player, checker=tag_checker("vip"))

    add_question("l2_tag_02",
        "给命令执行者添加标签 hero。",
        2, startup=start_player, checker=tag_checker("hero"))

    add_question("l2_tag_03",
        "命令执行者已有标签 old，用一条命令移除它。",
        2, startup=start_commands("tag @s add_question old", with_player=True),
        checker=tag_checker("old", False))

    add_question("l2_tag_04",
        "命令执行者已有标签 a 和 b，用一条命令移除标签 a。",
        2, startup=start_commands(
            "tag @s add_question a", "tag @s add_question b", with_player=True),
        checker=lambda session: (
            bool(session.OnlinePlayer)
            and "a" not in session.OnlinePlayer[0].Tags
            and "b" in session.OnlinePlayer[0].Tags))

    add_question("l2_item_01",
        "给命令执行者 3 个钻石。",
        2, startup=start_player,
        checker=item_checker("minecraft:diamond", 3))

    add_question("l2_item_02",
        "给命令执行者 5 个绿宝石。",
        2, startup=start_player,
        checker=item_checker("minecraft:emerald", 5))

    add_question("l2_item_03",
        "命令执行者背包里有 2 个苹果，用一条命令全部清除。",
        2, startup=start_commands("give @s apple 2", with_player=True),
        checker=item_checker("minecraft:apple", 0))

    add_question("l2_summon_01",
        "在 (0, 0, 0)、(2, 0, 0)、(4, 0, 0) 各召唤一只僵尸。",
        2, max_commands=3,
        checker=entity_checker("minecraft:zombie", 3))

    add_question("l2_summon_02",
        "在 (6, 0, 0)、(8, 0, 0) 各召唤一头牛。",
        2, max_commands=2,
        checker=entity_checker("minecraft:cow", 2))

    add_question("l2_summon_03",
        "在 (0, 0, 12)、(2, 0, 12)、(4, 0, 12)、(6, 0, 12) 各召唤一只猪。",
        2, max_commands=4,
        checker=entity_checker("minecraft:pig", 4))

    add_question("l2_summon_04",
        "召唤两只羊和一头牛。",
        2, max_commands=3,
        checker=lambda session: (
            entity_checker("minecraft:sheep", 2)(session)
            and entity_checker("minecraft:cow", 1)(session)))

    add_question("l2_execute_01",
        "用 execute 让执行者以自身位置执行 setblock，在 (2, 2, 2) 放石头。",
        2, startup=start_player,
        checker=block_checker(2, 2, 2, "minecraft:stone"))

    add_question("l2_execute_02",
        "如果 (0, 0, 0) 是石头，就在 (1, 2, 2) 放一块玻璃。",
        2, startup=start_commands("setblock 0 0 0 stone"),
        checker=block_checker(1, 2, 2, "minecraft:glass"))

    add_question("l2_execute_03",
        "如果 (0, 0, 0) 不是石头，就在 (2, 2, 2) 放一块砖块。",
        2, startup=start_commands("setblock 0 0 0 glass"),
        checker=block_checker(2, 2, 2, "minecraft:brick_block"))

    add_question("l2_execute_04",
        "执行者站在 (0, 0, 0) 附近；用嵌套 execute 检查 (0, 0, 0) 是石头后，在 (3, 2, 2) 放金块。",
        2, startup=start_commands(
            "setblock 0 0 0 stone", with_player=True),
        checker=block_checker(3, 2, 2, "minecraft:gold_block"))

    add_question("l2_execute_05",
        "用 execute positioned 把执行位置设为 (5, 5, 5)，然后在那里放钻石块。",
        2, checker=block_checker(5, 5, 5, "minecraft:diamond_block"))

    add_question("l2_state_01",
        "在 (3, 4, 5) 放置一个蜂蜜等级为 5 的蜂巢。",
        2, checker=block_checker(3, 4, 5, "minecraft:bee_nest",
                                 "honey_level", 5))

    add_question("l2_state_02",
        "在 (4, 4, 5) 放置一个蜂蜜等级为 2 的蜂巢。",
        2, checker=block_checker(4, 4, 5, "minecraft:bee_nest",
                                 "honey_level", 2))

    add_question("l2_world_01",
        "把天气改成雷雨。",
        2, checker=weather_checker("thunder"))

    # ------------------------------------------------------------------
    # Level 3：组合建造、clone、条件 execute、多刻累计
    # ------------------------------------------------------------------
    build_01 = {
        (0, 0, 0): "minecraft:gold_block", (1, 0, 0): "minecraft:gold_block",
        (2, 0, 0): "minecraft:gold_block", (0, 0, 1): "minecraft:gold_block",
        (1, 0, 1): "minecraft:stone", (2, 0, 1): "minecraft:gold_block",
        (0, 0, 2): "minecraft:gold_block", (1, 0, 2): "minecraft:gold_block",
        (2, 0, 2): "minecraft:gold_block",
    }
    add_question("l3_build_01",
        "在(0,0,0)到(2,0,2)建一个金块边框，中心(1,0,1)放石头。",
        3, checker=map_checker(build_01), max_commands=2)

    build_02 = {}
    for x in (4, 5):
        for y in range(3):
            build_02[(x, y, 0)] = ("minecraft:glass" if y == 1
                                   else "minecraft:brick_block")
    add_question("l3_build_02",
        "在(4,0,0)到(5,2,0)建一面砖墙，中间一层换成玻璃。",
        3, checker=map_checker(build_02), max_commands=2)

    build_03 = {}
    for x in range(8, 11):
        for z in range(0, 3):
            build_03[(x, 0, z)] = (
                "minecraft:gold_block" if (x + z) % 2 == 0
                else "minecraft:stone")
    add_question("l3_build_03",
        "在(8,0,0)到(10,0,2)铺一个金块和石头交替的棋盘。",
        3, checker=map_checker(build_03), max_commands=6)

    build_04 = {
        (1, 4, 5): "minecraft:oak_log", (1, 5, 5): "minecraft:oak_log",
        (1, 6, 5): "minecraft:oak_log",
    }
    for x in range(0, 3):
        for z in range(4, 7):
            build_04[(x, 7, z)] = "minecraft:oak_leaves"
    add_question("l3_build_04",
        "在(1,4,5)到(1,6,5)建树干，再在(0,7,4)到(2,7,6)铺树叶。",
        3, checker=map_checker(build_04), max_commands=2)

    build_05 = {}
    for x in range(4, 7):
        for z in range(4, 7):
            build_05[(x, 4, z)] = "minecraft:stone"
    build_05[(5, 5, 5)] = "minecraft:gold_block"
    add_question("l3_build_05",
        "用石头铺(4,4,4)到(6,4,6)的底座，再在(5,5,5)放一块金块。",
        3, checker=map_checker(build_05), max_commands=2)

    start_clone_01 = start_map({
        (0, 0, 10): "minecraft:gold_block",
        (1, 0, 10): "minecraft:gold_block",
        (2, 0, 10): "minecraft:gold_block",
    })
    add_question("l3_clone_01",
        "把(0,0,10)到(2,0,10)的三个金块复制到(5,0,10)。",
        3, startup=start_clone_01,
        checker=map_checker({
            (5, 0, 10): "minecraft:gold_block",
            (6, 0, 10): "minecraft:gold_block",
            (7, 0, 10): "minecraft:gold_block",
        }))

    start_clone_02 = start_map({
        (4, 0, 10): "minecraft:glass", (5, 0, 10): "minecraft:glass",
        (4, 1, 10): "minecraft:glass", (5, 1, 10): "minecraft:glass",
    })
    add_question("l3_clone_02",
        "把(4,0,10)到(5,1,10)的玻璃复制到(8,0,10)。",
        3, startup=start_clone_02,
        checker=map_checker({
            (8, 0, 10): "minecraft:glass", (9, 0, 10): "minecraft:glass",
            (8, 1, 10): "minecraft:glass", (9, 1, 10): "minecraft:glass",
        }))

    start_clone_03 = start_map({
        (8, 0, 10): "minecraft:stone", (9, 0, 10): "minecraft:gold_block",
        (8, 1, 10): "minecraft:gold_block", (9, 1, 10): "minecraft:stone",
    })
    add_question("l3_clone_03",
        "把(8,0,10)到(9,1,10)的石头/金块图案复制到(11,0,10)。",
        3, startup=start_clone_03,
        checker=map_checker({
            (11, 0, 10): "minecraft:stone",
            (12, 0, 10): "minecraft:gold_block",
            (11, 1, 10): "minecraft:gold_block",
            (12, 1, 10): "minecraft:stone",
        }))

    start_clone_04 = start_map({
        (0, 0, 12): "minecraft:brick_block",
        (1, 0, 12): "minecraft:brick_block",
        (2, 0, 12): "minecraft:brick_block",
    })
    add_question("l3_clone_04",
        "把(0,0,12)到(2,0,12)的砖块复制到(5,0,12)和(8,0,12)。",
        3, startup=start_clone_04, max_commands=2,
        checker=map_checker({
            (5, 0, 12): "minecraft:brick_block",
            (6, 0, 12): "minecraft:brick_block",
            (7, 0, 12): "minecraft:brick_block",
            (8, 0, 12): "minecraft:brick_block",
            (9, 0, 12): "minecraft:brick_block",
            (10, 0, 12): "minecraft:brick_block",
        }))

    add_question("l3_execute_01",
        "如果(0,0,0)是石头，就在(1,2,2)到(2,2,3)填玻璃。",
        3, startup=start_commands("setblock 0 0 0 stone"),
        checker=rect_checker(1, 2, 2, 2, 2, 3, "minecraft:glass"))

    add_question("l3_execute_02",
        "如果(0,0,0)不是石头，就在(2,2,2)放砖块。",
        3, startup=start_commands("setblock 0 0 0 glass"),
        checker=block_checker(2, 2, 2, "minecraft:brick_block"))

    add_question("l3_execute_03",
        "用 execute as/at 让执行者在(4,2,4)到(5,2,5)填玻璃。",
        3, startup=start_player,
        checker=rect_checker(4, 2, 4, 5, 2, 5, "minecraft:glass"))

    add_question("l3_execute_04",
        "执行者在(0,0,0)附近；嵌套 execute 检查石头后，在(3,2,2)放金块。",
        3, startup=start_commands(
            "setblock 0 0 0 stone", with_player=True),
        checker=block_checker(3, 2, 2, "minecraft:gold_block"))

    add_question("l3_score_01",
        "计分板 points 中 A=4、B=2，执行 A += B。",
        3, startup=start_scores("points", ("A", 4), ("B", 2)),
        checker=score_checker("points", "A", 6))

    add_question("l3_score_02",
        "计分板 points 中 A=5、B=3，执行 A -= B。",
        3, startup=start_scores("points", ("A", 5), ("B", 3)),
        checker=score_checker("points", "A", 2))

    add_question("l3_score_03",
        "计分板 points 中 A=3、B=4，执行 A *= B。",
        3, startup=start_scores("points", ("A", 3), ("B", 4)),
        checker=score_checker("points", "A", 12))

    add_question("l3_score_04",
        "计分板 points 中 A=10，用两条命令把 A 改成 12。",
        3, startup=start_scores("points", ("A", 10)),
        checker=score_checker("points", "A", 12), max_commands=2)

    add_question("l3_score_05",
        "计分板 points 中 A=10，用一条命令清空 A 的 points 分数。",
        3, startup=start_scores("points", ("A", 10)),
        checker=lambda session: score_value(session, "points", "A") is None)

    add_question("l3_item_01",
        "给执行者 2 个钻石和 3 个绿宝石。",
        3, startup=start_player, max_commands=2,
        checker=lambda session: (
            item_checker("minecraft:diamond", 2)(session)
            and item_checker("minecraft:emerald", 3)(session)))

    add_question("l3_item_02",
        "执行者背包里有 5 个钻石，用一条命令全部清除。",
        3, startup=start_commands("give @s diamond 5", with_player=True),
        checker=item_checker("minecraft:diamond", 0))

    add_question("l3_item_03",
        "执行者背包里有 3 个苹果，再给他 2 个苹果，最终应有 5 个。",
        3, startup=start_commands("give @s apple 3", with_player=True),
        checker=item_checker("minecraft:apple", 5))

    add_question("l3_summon_01",
        "在三个不同位置各召唤一只僵尸。",
        3, max_commands=3,
        checker=entity_checker("minecraft:zombie", 3))

    add_question("l3_summon_02",
        "召唤 2 头牛和 2 只猪。",
        3, max_commands=4,
        checker=lambda session: (
            entity_checker("minecraft:cow", 2)(session)
            and entity_checker("minecraft:pig", 2)(session)))

    add_question("l3_summon_03",
        "在四个不同位置各召唤一只羊。",
        3, max_commands=4,
        checker=entity_checker("minecraft:sheep", 4))

    add_question("l3_summon_04",
        "在三个不同位置各召唤一头牛。",
        3, max_commands=3,
        checker=entity_checker("minecraft:cow", 3))

    add_question("l3_tick_01",
        "计分板 points 中执行者当前为 0；连续 5 刻，每刻给执行者加 1 分。",
        3, startup=start_commands(
            "scoreboard objectives add_question points dummy", with_player=True),
        checker=score_checker("points", "@s", 5),
        repeat_tick=5)

    add_question("l3_tick_02",
        "连续 4 刻，每刻召唤一头牛。",
        3, checker=entity_checker("minecraft:cow", 4), repeat_tick=4)

    add_question("l3_tick_03",
        "计分板 coins 中 Alice 当前为 0；连续 3 刻，每刻给 Alice 加 2 分。",
        3, startup=start_scores("coins", ("Alice", 0)),
        checker=score_checker("coins", "Alice", 6), repeat_tick=3)

    # ------------------------------------------------------------------
    # Level 4：大型建造、复杂 execute、多刻任务
    # ------------------------------------------------------------------
    build_06 = {}
    for x in range(0, 5):
        for z in range(0, 5):
            border = x in (0, 4) or z in (0, 4)
            build_06[(x, 8, z)] = (
                "minecraft:gold_block" if border else "minecraft:stone")
    add_question("l4_build_01",
        "在 y=8 建一个 5x5 平台：外圈金块，内部石头。",
        4, checker=map_checker(build_06), max_commands=2)

    build_07 = {}
    for x in range(0, 3):
        for z in range(0, 3):
            build_07[(x, 10, z)] = "minecraft:stone"
            build_07[(x, 11, z)] = "minecraft:glass"
    add_question("l4_build_02",
        "在 y=10 到 y=11 建一个 3x3 的石头底座和玻璃上层。",
        4, checker=map_checker(build_07), max_commands=2)

    build_08 = {}
    for x in range(4, 8):
        for z in range(4, 8):
            gold = (x < 6) == (z < 6)
            build_08[(x, 13, z)] = (
                "minecraft:gold_block" if gold else "minecraft:stone")
    add_question("l4_build_03",
        "在(4,13,4)到(7,13,7)铺一个 2x2 分块交替的金块/石头棋盘。",
        4, checker=map_checker(build_08), max_commands=4)

    build_09 = {}
    for x in (0, 2):
        for y in range(13, 16):
            build_09[(x, y, 8)] = "minecraft:brick_block"
    for x in range(0, 3):
        build_09[(x, 13, 9)] = "minecraft:stone"
    add_question("l4_build_04",
        "在(0,13,8)和(2,13,8)各建一座 3 格高的砖塔，并用石头连接塔底。",
        4, checker=map_checker(build_09), max_commands=3)

    start_clone_05 = start_map({
        (0, 0, 14): "minecraft:gold_block",
        (1, 0, 14): "minecraft:stone",
        (0, 1, 14): "minecraft:stone",
        (1, 1, 14): "minecraft:gold_block",
        (2, 0, 14): "minecraft:gold_block",
        (2, 1, 14): "minecraft:gold_block",
    })
    add_question("l4_clone_01",
        "把(0,0,14)到(2,1,14)的图案复制到(5,0,14)。",
        4, startup=start_clone_05,
        checker=map_checker({
            (5, 0, 14): "minecraft:gold_block",
            (6, 0, 14): "minecraft:stone",
            (5, 1, 14): "minecraft:stone",
            (6, 1, 14): "minecraft:gold_block",
            (7, 0, 14): "minecraft:gold_block",
            (7, 1, 14): "minecraft:gold_block",
        }))

    start_clone_06 = start_map({
        (8, 0, 14): "minecraft:glass", (9, 0, 14): "minecraft:glass",
        (8, 1, 14): "minecraft:glass", (9, 1, 14): "minecraft:glass",
    })
    add_question("l4_clone_02",
        "把(8,0,14)到(9,1,14)的玻璃复制到(11,0,14)和(13,0,14)。",
        4, startup=start_clone_06, max_commands=2,
        checker=map_checker({
            (11, 0, 14): "minecraft:glass", (12, 0, 14): "minecraft:glass",
            (11, 1, 14): "minecraft:glass", (12, 1, 14): "minecraft:glass",
            (13, 0, 14): "minecraft:glass", (14, 0, 14): "minecraft:glass",
            (13, 1, 14): "minecraft:glass", (14, 1, 14): "minecraft:glass",
        }))

    start_clone_07 = start_map({
        (0, 0, 6): "minecraft:brick_block",
        (1, 0, 6): "minecraft:brick_block",
        (2, 0, 6): "minecraft:brick_block",
        (3, 0, 6): "minecraft:brick_block",
    })
    add_question("l4_clone_03",
        "把(0,0,6)到(3,0,6)的砖块复制到(6,0,6)。",
        4, startup=start_clone_07,
        checker=map_checker({
            (6, 0, 6): "minecraft:brick_block",
            (7, 0, 6): "minecraft:brick_block",
            (8, 0, 6): "minecraft:brick_block",
            (9, 0, 6): "minecraft:brick_block",
        }))

    add_question("l4_execute_01",
        "如果(0,0,0)是石头，就在(1,2,2)放玻璃。",
        4, startup=start_commands("setblock 0 0 0 stone"),
        checker=block_checker(1, 2, 2, "minecraft:glass"))

    add_question("l4_execute_02",
        "用 execute as/at 让执行者在(4,4,4)到(5,4,5)填玻璃，再用 execute positioned 在(6,4,6)放金块。",
        4, startup=start_player, max_commands=2,
        checker=lambda session: (
            rect_checker(4, 4, 4, 5, 4, 5, "minecraft:glass")(session)
            and block_checker(6, 4, 6, "minecraft:gold_block")(session)))

    add_question("l4_execute_03",
        "(0,0,0)是石头时，执行 execute positioned (5,5,5)，在那里放钻石块。",
        4, startup=start_commands("setblock 0 0 0 stone"),
        checker=block_checker(5, 5, 5, "minecraft:diamond_block"))

    add_question("l4_execute_04",
        "执行者在(0,0,0)附近；嵌套检查(0,0,0)是石头后，在(3,2,2)放金块。",
        4, startup=start_commands(
            "setblock 0 0 0 stone", with_player=True),
        checker=block_checker(3, 2, 2, "minecraft:gold_block"))

    add_question("l4_tick_01",
        "计分板 points 中执行者为 0；连续 10 刻，每刻加 1 分。",
        4, startup=start_commands(
            "scoreboard objectives add_question points dummy", with_player=True),
        checker=score_checker("points", "@s", 10), repeat_tick=10)

    add_question("l4_tick_02",
        "计分板 total=0、gain=3；连续 6 刻执行 total += gain。",
        4, startup=start_scores("stats", ("A", 0), ("B", 3)),
        checker=score_checker("stats", "A", 18), repeat_tick=6)

    add_question("l4_tick_03",
        "计分板 points 中 A=10，用两条命令把 A 改成 15。",
        4, startup=start_scores("points", ("A", 10)),
        checker=score_checker("points", "A", 15), max_commands=2)

    add_question("l4_tick_04",
        "计分板 coins 中 Alice=20；连续 5 刻，每刻减少 2 分。",
        4, startup=start_scores("coins", ("Alice", 20)),
        checker=score_checker("coins", "Alice", 10), repeat_tick=5)

    add_question("l4_state_01",
        "在(1,6,1)放一个蜂蜜等级为 1 的蜂巢。",
        4, checker=block_checker(1, 6, 1, "minecraft:bee_nest",
                                 "honey_level", 1))

    add_question("l4_state_02",
        "在(3,6,1)放一个蜂蜜等级为 3 的蜂巢。",
        4, checker=block_checker(3, 6, 1, "minecraft:bee_nest",
                                 "honey_level", 3))

    add_question("l4_state_03",
        "在(5,6,1)放一个蜂蜜等级为 4 的蜂巢。",
        4, checker=block_checker(5, 6, 1, "minecraft:bee_nest",
                                 "honey_level", 4))

    add_question("l4_world_01",
        "把天气改成下雨。",
        4, checker=weather_checker("rain"))

    add_question("l4_world_03",
        "把时间设为夜晚。",
        4, checker=time_checker(13000))

    add_question("l4_world_04",
        "把命令执行者传送到(1, 2, 3)。",
        4, startup=start_player,
        checker=player_position_checker(1.5, 2.0, 3.5))

    # ------------------------------------------------------------------
    # Level 5：趣味建筑、多刻任务、复杂嵌套
    # ------------------------------------------------------------------
    heart = {
        (1, 15, 0): "minecraft:red_concrete",
        (3, 15, 0): "minecraft:red_concrete",
    }
    for x in range(0, 5):
        heart[(x, 15, 1)] = "minecraft:red_concrete"
        heart[(x, 15, 2)] = "minecraft:red_concrete"
    for x in range(1, 4):
        heart[(x, 15, 3)] = "minecraft:red_concrete"
    heart[(2, 15, 4)] = "minecraft:red_concrete"
    add_question("l5_build_01",
        "在 y=15 用红色混凝土拼一个 5x5 的爱心。",
        5, checker=map_checker(heart), max_commands=6)

    checker_16 = {}
    for x in range(6, 10):
        for z in range(0, 4):
            gold = (x < 8) == (z < 2)
            checker_16[(x, 15, z)] = (
                "minecraft:gold_block" if gold else "minecraft:stone")
    add_question("l5_build_02",
        "在(6,15,0)到(9,15,3)铺一个 2x2 分块交替的棋盘。",
        5, checker=map_checker(checker_16), max_commands=4)

    pyramid = {}
    for x in range(0, 5):
        for z in range(6, 11):
            pyramid[(x, 16, z)] = "minecraft:stone"
    for x in range(1, 4):
        for z in range(7, 10):
            pyramid[(x, 17, z)] = "minecraft:gold_block"
    pyramid[(2, 18, 8)] = "minecraft:diamond_block"
    add_question("l5_build_03",
        "用三层方块搭金字塔：底层 5x5 石头，中层 3x3 金块，顶端钻石块。",
        5, checker=map_checker(pyramid), max_commands=3)

    cross = {}
    for z in range(0, 5):
        cross[(2, 19, z)] = "minecraft:gold_block"
    for x in range(0, 5):
        cross[(x, 19, 2)] = "minecraft:gold_block"
    add_question("l5_build_04",
        "在 y=19 用两条 fill 命令拼一个 5x5 的金色十字。",
        5, checker=map_checker(cross), max_commands=2)

    smile = {
        (9, 19, 0): "minecraft:yellow_concrete",
        (11, 19, 0): "minecraft:yellow_concrete",
        (9, 19, 2): "minecraft:yellow_concrete",
        (10, 19, 2): "minecraft:yellow_concrete",
        (11, 19, 2): "minecraft:yellow_concrete",
    }
    for x in range(9, 12):
        smile[(x, 19, 1)] = "minecraft:yellow_concrete"
    add_question("l5_build_05",
        "在(9,19,0)到(11,19,2)用黄色混凝土搭一个笑脸。",
        5, checker=map_checker(smile), max_commands=5)

    add_question("l5_tick_01",
        "连续 10 刻，每刻给执行者的 points 加 1 分。",
        5, startup=start_commands(
            "scoreboard objectives add_question points dummy", with_player=True),
        checker=score_checker("points", "@s", 10), repeat_tick=10)

    add_question("l5_tick_02",
        "连续 8 刻，每刻召唤一头牛。",
        5, checker=entity_checker("minecraft:cow", 8), repeat_tick=8)

    add_question("l5_tick_03",
        "计分板 stats 中 total=0、gain=4；连续 5 刻执行 total += gain。",
        5, startup=start_scores("stats", ("A", 0), ("B", 4)),
        checker=score_checker("stats", "A", 20), repeat_tick=5)

    add_question("l5_tick_04",
        "连续 4 刻，每刻给执行者加 2 分并召唤一头牛。",
        5, startup=start_commands(
            "scoreboard objectives add_question points dummy", with_player=True),
        checker=lambda session: (
            score_checker("points", "@s", 8)(session)
            and entity_checker("minecraft:cow", 4)(session)),
        max_commands=2, repeat_tick=4)

    add_question("l5_execute_01",
        "(0,0,0)是石头且(1,0,0)不是石头时，在(3,2,2)放金块。",
        5, startup=start_commands(
            "setblock 0 0 0 stone", "setblock 1 0 0 glass"),
        checker=block_checker(3, 2, 2, "minecraft:gold_block"))

    add_question("l5_execute_02",
        "执行者在(0,0,0)附近，石头也在(0,0,0)；用 execute as/at 加嵌套 if 在(3,2,2)放金块。",
        5, startup=start_commands(
            "setblock 0 0 0 stone", with_player=True),
        checker=block_checker(3, 2, 2, "minecraft:gold_block"))

    add_question("l5_execute_03",
        "(5,5,5)是石头时，用 execute positioned 在那里放钻石块。",
        5, startup=start_commands("setblock 5 5 5 stone"),
        checker=block_checker(5, 5, 5, "minecraft:diamond_block"))

    start_clone_08 = start_map({
        (0, 0, 14): "minecraft:gold_block",
        (1, 0, 14): "minecraft:stone",
        (2, 0, 14): "minecraft:gold_block",
        (0, 1, 14): "minecraft:stone",
        (1, 1, 14): "minecraft:gold_block",
        (2, 1, 14): "minecraft:stone",
    })
    add_question("l5_clone_01",
        "把(0,0,14)到(2,1,14)的金块/石头图案复制到(5,0,14)。",
        5, startup=start_clone_08,
        checker=map_checker({
            (5, 0, 14): "minecraft:gold_block",
            (6, 0, 14): "minecraft:stone",
            (7, 0, 14): "minecraft:gold_block",
            (5, 1, 14): "minecraft:stone",
            (6, 1, 14): "minecraft:gold_block",
            (7, 1, 14): "minecraft:stone",
        }))

    start_clone_09 = start_map({
        (8, 0, 14): "minecraft:brick_block",
        (9, 0, 14): "minecraft:brick_block",
        (10, 0, 14): "minecraft:brick_block",
    })
    add_question("l5_clone_02",
        "把(8,0,14)到(10,0,14)的砖块复制到(11,0,14)和(13,0,14)。",
        5, startup=start_clone_09, max_commands=2,
        checker=map_checker({
            (11, 0, 14): "minecraft:brick_block",
            (12, 0, 14): "minecraft:brick_block",
            (13, 0, 14): "minecraft:brick_block",
            (14, 0, 14): "minecraft:brick_block",
            (15, 0, 14): "minecraft:brick_block",
        }))

    add_question("l5_fun_01",
        "建一个“蜂巢旅馆”：在(0,20,0)、(2,20,0)、(4,20,0)分别放蜂蜜等级 1、3、5 的蜂巢。",
        5, max_commands=3,
        checker=lambda session: (
            block_checker(0, 20, 0, "minecraft:bee_nest",
                          "honey_level", 1)(session)
            and block_checker(2, 20, 0, "minecraft:bee_nest",
                              "honey_level", 3)(session)
            and block_checker(4, 20, 0, "minecraft:bee_nest",
                              "honey_level", 5)(session)))

    add_question("l5_fun_02",
        "中奖了：把执行者的 coins 设为 100，并给他添加标签 winner。",
        5, startup=start_commands(
            "scoreboard objectives add_question coins dummy", with_player=True),
        max_commands=2,
        checker=lambda session: (
            score_checker("coins", "@s", 100)(session)
            and tag_checker("winner")(session)))

    return bank







