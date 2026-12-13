import tkinter, tkinter.messagebox, tkinter.simpledialog, webbrowser
from pathlib import Path
from typing import Dict, List, Optional

import package.tk_tool as tk_tool
from ..bedrock_edition.DebugUtility.cb_depoly import (
    CB_STATE_FILE, disabled_cb_files, save_cb_editor_state)


class Game_CBfileEditor(tkinter.Frame) :
    """命令方块文件编辑器。

    管理 ``<WorldPath>/command_blocks/*.txt``（只看这一层，不递归子目录）：

    * 新建 / 打开 / 保存 / 另存为 / 退出编辑器；
    * 多标签编辑（标签带未保存标记 ●，可单独关闭）；
    * 左侧文件列表：勾选 = 参与 ``#reload``，取消勾选 = 跳过该文件；
      勾选状态写入同目录的 ``_cb_editor.json``，由 ``CBDeployCompiler`` 读取；
    * 编辑区带行号栏和竖向滚动条；
    * 退出模拟世界时由 ``Game_Run.exit_world`` 调用 ``reset()`` 清空所有文件。
    """

    HINT = "非勾选状态表示该CB文件将被忽略加载。修改命令方块文件后，需要在终端执行 #reload 重新加载"

    MAX_NAME_CHARS = 9                  # 左侧文件名最多显示多少个字符
    NAME_COLOR = "#e7f0fb"              # 普通文件
    NAME_ACTIVE_COLOR = "#b7d8f0"       # 当前编辑的文件
    NAME_DIRTY_COLOR = "#f6e3a6"        # 有未保存修改
    CLOSE_COLOR = "#f4d6d6"

    def __init__(self, main_win, world_path=None, **karg) -> None :
        super().__init__(main_win.window, **karg)
        self.main_win = main_win
        self.world_path:Optional[Path] = None
        self.buffers:Dict[str, str] = {}
        self.dirty:Dict[str, bool] = {}
        self.active:Optional[str] = None
        self._loading = False
        self._enabled_vars:Dict[str, tkinter.BooleanVar] = {}
        self._build_ui()
        self.reset()
        if world_path is not None : self.bind_world(world_path)

    # ───────────────────────── 界面 ─────────────────────────

    def _build_ui(self) -> None :
        # 标题 + 按钮分两行：窗口窄时按钮不会压住标题
        win_w = self.main_win.window.winfo_width()
        header = tkinter.Frame(self)
        header.pack(fill="x", padx=8, pady=(8, 2))
        header.grid_columnconfigure(0, weight=1)

        tkinter.Label(header, text="CB文件编辑器",
            font=tk_tool.get_default_font(14)).grid(row=0, column=0, sticky="w")

        tkinter.Button(header, text="退出编辑器", bg="#ff6b6b", fg="white",
            font=tk_tool.get_default_font(10), width=10,
            command=self.exit_editor).grid(row=0, column=1, sticky="e", padx=(6, 0))

        button_row = tkinter.Frame(header)
        button_row.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        for text, command, color in (
                ("新建", self.new_file, "#b7ecc4"),
                ("保存", self.save_active, "#f6e3a6"),
                ("另存", self.save_as, "#e2cdf2"),
                ("隐藏列表", self.toggle_file_panel, "#dcdcdc"),
                ("帮助", self.open_help, "#14ecd6")) :
            button = tkinter.Button(button_row, text=text, command=command,
                bg=color, fg="black", font=tk_tool.get_default_font(9),
                activebackground=color)
            button.pack(side="left", padx=(0, 4))
            if text.endswith("隐藏列表") : self.file_toggle_button = button

        # 提示语固定在底部
        self.hint = tkinter.Label(self, text=self.HINT, fg="#b36b00", anchor="w",
            justify="left", font=tk_tool.get_default_font(8))
        self.hint.pack(side="bottom", fill="x", padx=10, pady=(2, 6))
        self.hint.bind("<Configure>",
            lambda e : self.hint.configure(wraplength=max(120, int(e.width*0.95))))

        body = tkinter.Frame(self)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # 左：文件列表（勾选控制是否参与 reload）
        left = tkinter.LabelFrame(body, text="文件")
        left.grid(row=0, column=0, sticky="nsew")
        self.file_panel = left
        self._file_panel_visible = True
        self.file_canvas = tkinter.Canvas(left, width=int(win_w * 0.65), highlightthickness=0)
        self.file_scroll = tkinter.Scrollbar(left, orient="vertical",
            command=self.file_canvas.yview)
        self.file_inner = tkinter.Frame(self.file_canvas)
        self.file_inner.bind("<Configure>",
            lambda e : self.file_canvas.configure(scrollregion=self.file_canvas.bbox("all")))
        self.file_window = self.file_canvas.create_window(
            (0, 0), window=self.file_inner, anchor="nw")
        self.file_canvas.configure(yscrollcommand=self.file_scroll.set)
        # 让内部行宽度跟随画布，文件名按钮才能撑开、关闭按钮才不会被挤出去
        self.file_canvas.bind("<Configure>",
            lambda e : self.file_canvas.itemconfigure(self.file_window, width=e.width))
        self.file_canvas.pack(side="left", fill="both", expand=True)
        self.file_scroll.pack(side="right", fill="y")
        self.file_canvas.bind("<MouseWheel>",
            lambda e : self.file_canvas.yview_scroll(int(-e.delta / 120), "units"))

        # 右：编辑区
        right = tkinter.Frame(body)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        editor = tkinter.Frame(right)
        editor.pack(fill="both", expand=True)
        text_scroll = tkinter.Scrollbar(editor, orient="vertical")
        # width=1/height=1：不让 Text 的默认尺寸把窗口撑开，实际大小由网格分配
        self.text = tkinter.Text(editor, undo=True, width=1, height=1,
            font=tk_tool.get_default_font(10), state="disabled")
        self.gutter = tk_tool.tk_LineNumbers(editor, self.text)
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        editor.grid_columnconfigure(1, weight=1)
        editor.grid_rowconfigure(0, weight=1)
        text_scroll.grid(row=0, column=2, sticky="ns")
        self.text.bind("<FocusIn>", self.main_win.set_focus_input)

        def on_text_scroll(first, last) :
            text_scroll.set(first, last)
            self.gutter.schedule()
        self.text.configure(yscrollcommand=on_text_scroll)
        text_scroll.config(command=self.text.yview)
        self.text.bind("<<Modified>>", self._on_text_modified, add="+")

        # 自动提示：命令方块文件方言（start/empty、[属性] 头、普通命令）
        from main_source.main_window import popup_suggest
        self.command_popup = popup_suggest.Popup(self.text)
        popup_suggest.attach(self.command_popup, self.text,
            self._game_version, dialect="cb")

    def _game_version(self) :
        game = getattr(self.main_win, "game_process", None)
        return getattr(game, "GameVersion", None) if game is not None else None

    def _close_popup(self) -> None :
        try : self.command_popup.destroy()
        except Exception : pass

    def toggle_file_panel(self) -> None :
        """窗口窄时可以收起左侧文件列表，把宽度让给编辑区。"""
        if self._file_panel_visible :
            self.file_panel.grid_remove()
        else :
            self.file_panel.grid()
        self._file_panel_visible = not self._file_panel_visible
        self.file_toggle_button.config(
            text="隐藏列表" if self._file_panel_visible else "显示列表")

    def show(self) -> None :
        """铺满主窗口：其它界面按内容大小 pack，编辑器需要占满高度。"""
        self.pack(fill="both", expand=True)

    def open_help(self) :
        webbrowser.open_new("http://localhost:32323/tutorial/CommandDebug.html#main_2")

    # ───────────────────────── 绑定世界 / 复位 ─────────────────────────

    def bind_world(self, world_path) -> None :
        """切换到指定世界；重复调用同一个世界不会清空已打开的文件。"""
        if world_path is None : return
        path = Path(world_path)
        if self.world_path == path :
            self._render_files()
            return
        self.reset()
        self.world_path = path
        (path / "command_blocks").mkdir(parents=True, exist_ok=True)
        self._render_files()

    def reset(self) -> None :
        """清空所有打开的文件与界面（退出模拟世界时调用）。"""
        self._close_popup()
        self.buffers.clear()
        self.dirty.clear()
        self.active = None
        self.world_path = None
        self._loading = True
        try :
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.edit_modified(False)
            self.text.edit_reset()
            self.text.configure(state="disabled")
        finally :
            self._loading = False
        self._render_files()
        self.gutter.schedule()

    # ───────────────────────── 文件列表 ─────────────────────────

    def _render_files(self) -> None :
        for child in self.file_inner.winfo_children() : child.destroy()
        self._enabled_vars.clear()

        if self.world_path is None :
            tkinter.Label(self.file_inner, text="（未绑定世界）", fg="gray").pack(anchor="w")
            return

        folder = self.world_path / "command_blocks"
        folder.mkdir(parents=True, exist_ok=True)
        disabled = disabled_cb_files(self.world_path)
        files = sorted(path.name for path in folder.glob("*.txt"))

        if not files :
            tkinter.Label(self.file_inner, text="（没有 .txt 文件）", fg="gray").pack(anchor="w")
        for name in files :
            row = tkinter.Frame(self.file_inner)
            row.pack(fill="x", anchor="w")
            var = tkinter.BooleanVar(value=name not in disabled)
            self._enabled_vars[name] = var
            tkinter.Checkbutton(row, variable=var,
                command=lambda n=name : self._toggle_enabled(n)).pack(side="left")

            opened = name in self.buffers
            mark = "● " if self.dirty.get(name) else ""
            if self.dirty.get(name) : color = self.NAME_DIRTY_COLOR
            elif name == self.active : color = self.NAME_ACTIVE_COLOR
            else : color = self.NAME_COLOR
            tkinter.Button(row, text=mark + self._short_name(name), anchor="w",
                width=1, relief="flat", bg=color,
                activebackground=color, fg=("black" if var.get() else "#999999"),
                font=tk_tool.get_default_font(9),
                command=lambda n=name : self.open_file(n)).pack(
                    side="left", fill="x", expand=True, padx=(2, 0))
            if opened :
                tkinter.Button(row, text="×", width=2, relief="flat",
                    bg=self.CLOSE_COLOR, activebackground=self.CLOSE_COLOR,
                    command=lambda n=name : self.close_tab(n)).pack(side="left")
        self.file_inner.update_idletasks()
        self.file_canvas.configure(scrollregion=self.file_canvas.bbox("all"))

    def _short_name(self, name:str) -> str :
        """文件名超过 MAX_NAME_CHARS 时截断显示。"""
        if len(name) <= self.MAX_NAME_CHARS : return name
        return name[:self.MAX_NAME_CHARS - 1] + "…"

    def _toggle_enabled(self, name:str) -> None :
        """勾选/取消勾选：立即落盘到 _cb_editor.json。"""
        if self.world_path is None : return
        var = self._enabled_vars.get(name)
        if var is None : return
        disabled = disabled_cb_files(self.world_path)
        if var.get() : disabled.discard(name)
        else : disabled.add(name)
        try :
            save_cb_editor_state(self.world_path, {"disabled": sorted(disabled)})
        except Exception as error :
            tkinter.messagebox.showerror("保存失败", "启用状态写入失败：\n%s" % (error, ))
            return
        # 让文件名颜色跟着启用状态变（延迟，避免销毁正在响应的复选框）
        self.after_idle(self._render_files)

    # ───────────────────────── 文本变化 ─────────────────────────

    def _on_text_modified(self, event=None) -> None :
        self.text.edit_modified(False)
        if self._loading or self.active is None : return
        # 切换文件时 <<Modified>> 可能延迟触发，用内容比较避免把刚打开的文件标脏
        current = self.text.get("1.0", "end-1c")
        if current == self.buffers.get(self.active, "") :
            if self.dirty.get(self.active) :
                self.dirty[self.active] = False
                self._render_files()
            return
        if not self.dirty.get(self.active) :
            self.dirty[self.active] = True
            self._render_files()

    # ───────────────────────── 打开 / 切换 / 关闭 ─────────────────────────

    def open_file(self, name:str) -> None :
        if self.world_path is None :
            tkinter.messagebox.showwarning("提示", "请先进入一个世界")
            return
        if name not in self.buffers :
            path = self.world_path / "command_blocks" / name
            try :
                content = path.read_text(encoding="utf-8") if path.is_file() else ""
            except Exception as error :
                tkinter.messagebox.showerror("打开失败", "%s\n%s" % (name, error))
                return
            self.buffers[name] = content
            self.dirty[name] = False
        self.switch_to(name)

    def switch_to(self, name:str) -> None :
        if self.active == name : return
        self._flush_active()
        self._close_popup()
        self.active = name
        self._loading = True
        try :
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("1.0", self.buffers.get(name, ""))
            self.text.edit_reset()
            self.text.edit_modified(False)
        finally :
            self._loading = False
        self.gutter.schedule()
        # 延迟重画：本次点击的按钮就在文件列表里，立即销毁会报 bad window path
        self.after_idle(self._render_files)

    def close_tab(self, name:str) -> None :
        if self.active == name : self._flush_active()
        if self.dirty.get(name) :
            if not tkinter.messagebox.askyesno("关闭文件",
                "%s 还有未保存的修改，是否保存？" % (name, )) :
                return
            if not self.save_file(name) : return

        self.buffers.pop(name, None)
        self.dirty.pop(name, None)
        if self.active == name :
            self.active = None
            self._loading = True
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.configure(state="disabled")
            self._loading = False
            remaining = list(self.buffers)
            if remaining : self.switch_to(remaining[0])
        self.after_idle(self._render_files)

    # ───────────────────────── 新建 / 保存 ─────────────────────────

    def _ask_name(self, title:str, initial:str = "") -> Optional[str] :
        raw = tkinter.simpledialog.askstring(title,
            "文件名（只能放在 command_blocks 目录下，自动补 .txt）：",
            initialvalue=initial, parent=self)
        if raw is None : return None
        name = raw.strip().replace("\\", "/")
        if not name or "/" in name or name in (".", "..") :
            tkinter.messagebox.showerror("文件名无效", "不能为空，也不能包含路径分隔符")
            return None
        if not name.lower().endswith(".txt") : name += ".txt"
        return name

    def new_file(self) -> None :
        if self.world_path is None :
            tkinter.messagebox.showwarning("提示", "请先进入一个世界")
            return
        name = self._ask_name("新建命令方块文件", "untitled.txt")
        if not name : return
        path = self.world_path / "command_blocks" / name
        if path.exists() :
            if tkinter.messagebox.askyesno("新建文件", "%s 已存在，是否直接打开？" % (name, )) :
                self.open_file(name)
            return
        try :
            path.write_text("", encoding="utf-8")
        except Exception as error :
            tkinter.messagebox.showerror("新建失败", str(error))
            return
        self.buffers[name] = ""
        self.dirty[name] = False
        self.switch_to(name)
        self._render_files()

    def _flush_active(self) -> None :
        if self.active is None : return
        self.buffers[self.active] = self.text.get("1.0", "end-1c")

    def _write(self, name:str, content:str) -> bool :
        if self.world_path is None : return False
        try :
            folder = self.world_path / "command_blocks"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(content, encoding="utf-8")
        except Exception as error :
            tkinter.messagebox.showerror("保存失败", "%s\n%s" % (name, error))
            return False
        self.buffers[name] = content
        self.dirty[name] = False
        self._render_files()
        return True

    def save_active(self) -> None :
        if self.active is None :
            tkinter.messagebox.showinfo("保存", "当前没有打开的文件")
            return
        self._flush_active()
        self._write(self.active, self.buffers[self.active])

    def save_file(self, name:str) -> bool :
        """保存指定文件（退出前批量保存用）。"""
        if name == self.active : self._flush_active()
        return self._write(name, self.buffers.get(name, ""))

    def save_as(self) -> None :
        if self.active is None :
            tkinter.messagebox.showinfo("另存为", "当前没有打开的文件")
            return
        name = self._ask_name("另存为", self.active)
        if not name : return
        self._flush_active()
        content = self.buffers[self.active]
        if not self._write(name, content) : return
        # 把当前文件改名为新文件名
        old = self.active
        self.buffers.pop(old, None)
        self.dirty.pop(old, None)
        self.active = name
        self._render_files()

    # ───────────────────────── 退出 ─────────────────────────

    def exit_editor(self) -> None :
        """有未保存修改时，必须全部保存成功才允许退出。"""
        dirty = [name for name, flag in self.dirty.items() if flag]
        if dirty :
            if not tkinter.messagebox.askyesno("退出编辑器",
                "有 %d 个文件未保存：\n%s\n\n是否全部保存后退出？" %
                (len(dirty), "\n".join(dirty))) :
                return
            for name in dirty :
                if not self.save_file(name) : return

        game_run = self.main_win.display_frame.get("game_run")
        if game_run is not None : game_run.display_mode = "running"
        self.main_win.set_display_frame("game_run")
