__version__ = (1, 1, 0)

import tkinter,tkinter.font,platform,typing


class tk_Menu(tkinter.Menu) :

    def __init__(self, master: tkinter.Misc , **karg ) -> None:
        super().__init__(master,**karg)
        self.item_counter = 0

    def add_checkbutton(self, **karg) -> None:
        self.item_counter += 1
        return super().add_checkbutton(**karg)
    
    def add_command(self, **karg) -> None:
        self.item_counter += 1
        return super().add_command(**karg)
    
    def add_radiobutton(self, **karg) -> None:
        self.item_counter += 1
        return super().add_radiobutton(**karg)
    
    def add_separator(self, **karg) -> None:
        self.item_counter += 1
        return super().add_separator(**karg)

    def remove_item(self) :
        self.item_counter -= 1
        return super().delete(tkinter.END)


class tk_Sliding(tkinter.Canvas) :
    """
    你需要在frame属性中添加组件
    """

    def __init__(self, master: tkinter.Misc , **karg ) -> None:
        super().__init__(master,**karg)
        self.store_y_motion = 0
        self.frame = tkinter.Frame(self)
        self.add_component()

    def add_component(self) :
        def scroll_by_wheel(event:tkinter.Event) :
            if event.widget not in self.frame.winfo_children() : return None
            self.yview_scroll(int(-1*(event.delta/120)), "units")

        def start_to_move(event:tkinter.Event) : 
            if event.widget not in self.frame.winfo_children() : return None
            self.store_y_motion = event.y

        def scroll_by_motion(event:tkinter.Event) :
            if event.widget not in self.frame.winfo_children() : return None
            self.yview_moveto(self.yview()[0] + (self.store_y_motion - event.y)/(1600 if platform.system() == 'Windows' else 2800))
            self.store_y_motion = event.y

        self.create_window((4,4), window=self.frame, anchor="nw")

        self.frame.bind("<Configure>", lambda event: self.configure(scrollregion=self.bbox("all")))
        self.bind_all("<MouseWheel>", scroll_by_wheel)
        self.bind_all("<B1-Motion>", scroll_by_motion)
        self.bind_all("<Button-1>", start_to_move)


class tk_Msgbox(tkinter.Toplevel) :

    """
    初始化参数 parent_window : 父窗口Tk或Toplevel
    可自定义该窗口内的内容
    """
    
    def __init__(self, master: tkinter.Misc, parent_window:typing.Union[tkinter.Tk,tkinter.Toplevel], **karg) :
        if not(isinstance(parent_window,tkinter.Tk) or isinstance(parent_window,tkinter.Toplevel)) : raise TypeError("parent_window 类型不正确")
        super().__init__(master,**karg)
        self.add_component(parent_window)

    def add_component(self,parent_window : typing.Union[tkinter.Tk,tkinter.Toplevel]) :

        # 设置Toplevel窗口的标题
        self.title("MsgBox")
        self.resizable(False, False)
        self.geometry("%sx%s+%s+%s"%(int(parent_window.winfo_width()*2/3), int(parent_window.winfo_height()/4),
            int(parent_window.winfo_x() + parent_window.winfo_width()/2 - parent_window.winfo_width()/3),
            int(parent_window.winfo_y() + parent_window.winfo_height()/2 - parent_window.winfo_height()/10)))

        # 禁用关闭按钮
        self.protocol("WM_DELETE_WINDOW", lambda: None)

        # 将Toplevel窗口设置为模态窗口
        self.grab_set()


# =====================================================================
# 悬浮提示窗 Popup
# ---------------------------------------------------------------------
# 原实现位于 expand_pack\MccmdhlExt\mccmdhl2\tkapp.py，是命令编辑器的
# 补全/报错弹窗。这里保留原有 API（create / update_content / complete
# / destroy / on_text_key ...），但不再依赖命令解析器：候选对象只要有
# resolve()、writes、get_overwrite_range() 就能用。
#
# 最简用法：
#     popup = Popup(text)
#     popup.bind_to_text()                    # 绑定 <Key>/<Button-1>/<FocusOut>
#     popup.update_content(suggestions, "错误信息")
#     popup.destroy()
#
# 与 MCCmdText 配合（tkapp.py 已改为直接导入本类）：
#     popup = Popup(text)
#     text.bind("<Key>", popup.on_text_key, "+")  # 何时刷新由宿主控件的
#                                                 # update_text 决定
# =====================================================================
class tk_Popup:
    """跟随文本光标的悬浮提示窗。

    组成：一个无边框 ``Toplevel``，上方 ``Label`` 显示一行说明/错误信息，
    下方 ``Listbox`` 显示候选，右侧 ``Scrollbar``。

    典型用法（独立使用）::

        text = tkinter.Text(root)
        text.pack(fill="both", expand=True)

        popup = Popup(text)
        popup.bind_to_text()          # 绑定 <Key> / <Button-1> / <FocusOut>

        # 在你自己的刷新逻辑里调用：
        popup.update_content(suggestions, "第 1 行: 缺少参数")

        # 关闭：
        popup.destroy()

    与命令编辑器（``mccmdhl2.tkapp.MCCmdText``）配合时，宿主控件自己
    负责在文本变化后调用 ``update_content``，并且只把 ``on_text_key``
    绑定到 ``<Key>``::

        popup = Popup(text)
        text.bind("<Key>", popup.on_text_key, "+")

    候选对象（suggestion）只需要满足下面三个约定：

    ``resolve() -> str``
        列表里显示的一行文字，可以写成 ``"名字 - 说明"``。
    ``writes -> str``
        选中后写回文本框的内容。
    ``get_overwrite_range() -> (begin, end)``
        选中项要覆盖的范围。``begin`` / ``end`` 可以是带 ``line`` /
        ``column`` 属性的对象（行列从 1 开始，默认换算成
        ``"%d.%d" % (line + text.line_diff, column - 1)``），也可以
        直接是 Tk 索引字符串（如 ``"1.2"``）。

    注意：
      * 文本控件必须先 pack/grid 并完成布局，``update_position`` 依赖
        ``text.bbox("insert")``；
      * ``update_position`` 会先 ``text.see("insert")``，可能滚动文本；
      * 弹窗不抢焦点，键盘操作由 ``on_text_key`` / ``on_toplevel_key``
        转发；
      * 点击文本框、按 Esc、焦点离开都会关闭弹窗，是否重新显示由调用方
        决定。
    """

    KEYPRESS_EVENT = "<Key>"
    POPUP_HIDE_EVENT = "<FocusOut>"
    LISTBOX_CONFIRM_EVENT = "<B1-Double-ButtonRelease>"

    POPUP_HIDE_KEYS = ("Escape",)

    LABEL_WRAPLENGTH = 600
    ERRMSG_MAX_LENGTH = 100  # 提示文字的最大长度（字符）

    def __init__(
        self,
        text: tkinter.Text,
        font: typing.Optional[typing.Any] = None,
        index_converter: typing.Optional[
            typing.Callable[[typing.Any], str]
        ] = None,
    ):
        """初始化（不会立刻创建窗口，第一次 ``update_content`` 时才创建）。

        :param text: 文本框，通常是 ``tkinter.Text`` 或 ``MCCmdText``。
        :param font: 弹窗字体；默认跟随 ``text`` 的 ``font`` 配置。
        :param index_converter: 把候选范围端点换算成 Tk 索引的函数；
            默认把 1 起始的 ``line`` / ``column`` 换算成 ``"行.列"``。
        """
        self.text = text
        self.FONT = font if font is not None else text.cget("font")
        self.index_converter = index_converter or self._default_index_converter
        # 弹窗窗口（第一次 create 时才赋值）
        self.toplevel = None
        # 上方显示说明/错误信息的 Label
        self.label = None
        # 候选列表及其滚动条
        self.listbox = None
        self.scrollbar = None
        # 当前候选（任意带 resolve/writes/get_overwrite_range 的对象）
        self.suggestions: typing.List[typing.Any] = []
        # 候选数量（与 suggestions 同步更新，供方向键使用）
        self.SUGG_LEN = 0
        # 见 _focus_back：为 True 时忽略一次 <FocusOut>
        self.ignore_focusout = False
        # bind_to_text 是否已经绑定过
        self._bound = False

    # ----- 窗口生命周期 -------------------------------------------------

    def create(self):
        """创建弹窗（只创建，不定位）。已创建时直接返回。"""
        if self.toplevel is not None:
            return
        self.toplevel = tkinter.Toplevel(self.text)
        self.toplevel.wm_overrideredirect(True)  # 无标题栏、无边框
        self.scrollbar = tkinter.Scrollbar(
            self.toplevel, orient=tkinter.VERTICAL)
        self.listbox = tkinter.Listbox(
            self.toplevel,
            yscrollcommand=self.scrollbar.set,
            exportselection=False,
            font=self.FONT,
        )
        self.scrollbar.config(command=self.listbox.yview)
        self.label = tkinter.Label(
            self.toplevel,
            font=self.FONT,
            wraplength=self.LABEL_WRAPLENGTH,
        )
        self.toplevel.lift()
        # 布局交给 _layout()：有提示才显示 Label，有候选才显示 Listbox
        # 事件绑定（只在弹窗自己身上）
        self.popup_focusout_bindid = self.toplevel.bind(
            self.POPUP_HIDE_EVENT, self.on_focusout)
        self.popup_key_bindid = self.toplevel.bind(
            self.KEYPRESS_EVENT, self.on_toplevel_key)
        self.listbox_bindid = self.listbox.bind(
            self.LISTBOX_CONFIRM_EVENT, self.on_listbox_confirm)

    def destroy(self):
        """销毁弹窗，并把焦点还给文本框。可重复调用。"""
        if self.toplevel is None:
            return
        assert self.scrollbar and self.listbox and self.label
        # 把焦点还给文本框
        try:
            self.text.focus_set()
        except tkinter.TclError:
            pass
        # 解绑事件
        self.toplevel.unbind(
            self.POPUP_HIDE_EVENT, self.popup_focusout_bindid)
        self.toplevel.unbind(self.KEYPRESS_EVENT, self.popup_key_bindid)
        self.listbox.unbind(
            self.LISTBOX_CONFIRM_EVENT, self.listbox_bindid)
        # 销毁控件
        self.scrollbar.destroy()
        self.listbox.destroy()
        self.label.destroy()
        self.toplevel.destroy()
        self.scrollbar = self.listbox = self.label = self.toplevel = None

    @property
    def is_visible(self) -> bool:
        """弹窗当前是否已创建/显示。"""
        return self.toplevel is not None

    # ----- 位置 ---------------------------------------------------------

    def update_position(self):
        """把弹窗贴到文本插入光标处（下方放不下就翻到光标上方）。"""
        if self.toplevel is None:
            return
        self.text.see("insert")
        bb = self.text.bbox(self.text.index("insert"))
        if bb is None:  # 控件还没显示/布局，拿不到坐标
            return
        x, y, dx, dy = bb
        pop_width = self.toplevel.winfo_width()
        pop_height = self.toplevel.winfo_height()
        text_width = self.text.winfo_width()
        text_height = self.text.winfo_height()
        new_x = (self.text.winfo_rootx()
                 + min(x, max(0, text_width - pop_width)))
        new_y = self.text.winfo_rooty() + y
        if (text_height - (y + dy) >= pop_height  # 下方够高
                or y < pop_height):  # 上方也不够
            new_y += dy       # 放光标下面
        else:
            new_y -= pop_height  # 放光标上面
        self.toplevel.wm_geometry("+%d+%d" % (new_x, new_y))

    # ----- 内容 ---------------------------------------------------------
    @staticmethod
    def _describe(suggestion) -> str:
        """取候选的显示文字：优先 ``resolve()``，否则 ``str()``。"""
        resolve = getattr(suggestion, "resolve", None)
        if callable(resolve):
            return resolve()
        return str(suggestion)

    def _default_index_converter(self, location) -> str:
        """默认把 1 起始的 (line, column) 换算成 Tk 的 "行.列"。"""
        if isinstance(location, str):
            return location
        line = getattr(location, "line", None)
        column = getattr(location, "column", None)
        if line is None or column is None:
            raise TypeError(
                "候选范围的端点需要带 line/column，或直接给 Tk 索引字符串；"
                "也可以给 Popup 传 index_converter")
        # MCCmdText 从文本中间解析时用 line_diff 记录偏移
        return "%d.%d" % (line + getattr(self.text, "line_diff", 0),
                          column - 1)

    def _to_index(self, location) -> str:
        if isinstance(location, str):
            return location
        return self.index_converter(location)

    def update_content(self, suggestions, error: str = ""):
        """显示/刷新弹窗内容。

        :param suggestions: 可迭代的候选对象；为空时列表为空。
        :param error: 显示在顶部的说明/错误文本，过长会被截断。
        """
        if not self.toplevel:
            self.create()
        assert self.toplevel and self.listbox and self.label
        self.suggestions = list(suggestions or ())
        self.SUGG_LEN = len(self.suggestions)
        self.listbox.delete(0, "end")
        for suggestion in self.suggestions:
            self.listbox.insert("end", self._describe(suggestion))
        if self.suggestions:
            self.listbox.select_set(0)  # 默认选中第一项
        error = error or ""
        if len(error) >= self.ERRMSG_MAX_LENGTH:
            error = error[:self.ERRMSG_MAX_LENGTH - 3] + "..."
        self.label.config(text=error)
        self._layout()
        # 先让尺寸生效，再定位；否则拿到的是上一次的宽高
        self.toplevel.update_idletasks()
        self.update_position()

    def _layout(self):
        """按内容重新排布：有提示才显示 Label，有候选才显示 Listbox 和滚动条。"""
        assert self.toplevel and self.listbox and self.label and self.scrollbar
        self.label.pack_forget()
        self.listbox.pack_forget()
        self.scrollbar.pack_forget()
        if self.label.cget("text"):
            self.label.pack(side="top")
        if self.suggestions:
            self.scrollbar.pack(side="right", fill="y")
            self.listbox.pack(side="left", fill="both", expand=True)

    def _get_listbox_selection(self) -> int:
        assert self.listbox
        selection = self.listbox.curselection()
        if not selection:
            return -1
        return int(selection[0])

    def complete(self) -> bool:
        """把当前选中的候选写回文本框；没有选中项时返回 False。"""
        if not self.listbox: return False
        cursel = self._get_listbox_selection()
        if cursel == -1:
            return False
        suggestion = self.suggestions[cursel]
        begin, end = suggestion.get_overwrite_range()
        i1 = self._to_index(begin)
        i2 = self._to_index(end)
        self.text.delete(i1, i2)
        self.text.insert(i1, suggestion.writes)
        return True

    # ----- 焦点 ---------------------------------------------------------
    def _focus_back(self):
        """把焦点还给文本框，但不关闭弹窗。"""
        self.text.focus_set()
        if not self.toplevel:
            return
        # 焦点回到 Text 会让 Toplevel 收到 <FocusOut>，这里临时忽略
        self.ignore_focusout = True
        self.toplevel.update()  # 立刻触发事件
        self.ignore_focusout = False
        self.toplevel.lift()

    def try_hide(self):
        """文本框失焦时调用；具体逻辑在 ``on_try_hide``。

        把逻辑放在 ``on_try_hide`` 里，是为了让调用方可以通过
        ``popup.on_try_hide = ...`` 替换/关闭“失焦自动隐藏”的行为
        （Android 上 focus_get() 不可靠时会用到）。
        """
        self.on_try_hide(None)

    def on_try_hide(self, event=None):
        """默认的失焦处理：只有整个应用都失去焦点时才真正销毁。"""
        if self.toplevel is None:
            return
        # 文本框失焦不代表应用失焦（例如焦点落在了本弹窗上），
        # 用 focus_get() 再确认一次
        self.text.update()
        try:
            do_destroy = self.text.focus_get() is None
        except KeyError:
            # 兼容 https://bugs.python.org/issue18686
            do_destroy = False
        if do_destroy:
            self.destroy()

    def on_focusout(self, event=None):
        """弹窗自己收到 <FocusOut> 时销毁（``_focus_back`` 期间除外）。"""
        if self.ignore_focusout:
            return
        self.destroy()

    def on_text_focusout(self, event=None):
        """文本控件收到 <FocusOut>：交给 ``try_hide`` 判断。"""
        self.try_hide()

    # ----- 键盘/鼠标 ----------------------------------------------------
    def _common_keys(self, keysym: str):
        """处理公共按键；不认识的按键抛 ``ValueError``。"""
        if keysym in ("Tab", "Return"):
            succeeded = self.complete()
            return "break" if succeeded else None
        elif keysym in self.POPUP_HIDE_KEYS:
            self.destroy()
            return "break"
        else:
            raise ValueError

    def on_text_key(self, event: tkinter.Event):
        """文本框 ``<Key>`` 回调：Tab 补全、Esc 关闭、上下键选择。"""
        if not self.listbox:
            return None
        keysym = event.keysym
        try:
            res = self._common_keys(keysym)
        except ValueError:
            res = None
            if keysym in ("Up", "Down", "Home", "End"):
                cur = self._get_listbox_selection()
                if keysym == "Up":
                    new = max(0, cur - 1)
                elif keysym == "Down":
                    new = min(self.SUGG_LEN - 1, cur + 1)
                elif keysym == "Home":
                    new = 0
                else:  # End
                    new = self.SUGG_LEN - 1
                self.listbox.select_clear(cur)
                self.listbox.select_set(new)
                self.listbox.see(new)
                res = "break"
            elif keysym in ("Left", "Right"):
                # 光标左右移动时收起弹窗
                self.destroy()
        # 返回 None 时交给 Text 自己处理该按键
        return res

    def on_toplevel_key(self, event: tkinter.Event):
        """弹窗 ``<Key>`` 回调：把字符转发给文本框。"""
        if not self.toplevel:
            return
        keysym = event.keysym
        try:
            res = self._common_keys(keysym)
        except ValueError:
            char = event.char
            if keysym == "BackSpace":
                self.text.delete("insert-1c")
                res = "break"
            elif len(char) != 1:
                res = None
            else:
                p = ord(char)
                if (10 <= p <= 13          # 换行
                        or 32 <= p <= 126  # ASCII 可打印字符
                        or 161 <= p <= 255):  # 扩展 ASCII
                    self.text.insert("insert", char)
                    res = "break"
                else:
                    res = None
            # 用户开始打字后把焦点还给文本框
            self._focus_back()
        return res

    def on_listbox_confirm(self, event: tkinter.Event):
        """双击列表项：采用该候选并还焦点。"""
        self.complete()
        self._focus_back()

    def on_click(self, event=None):
        """点击文本框：关闭弹窗。"""
        self.destroy()

    # ----- 绑定到文本框 -------------------------------------------------
    def bind_to_text(self):
        """把 ``<Key>`` / ``<Button-1>`` / ``<FocusOut>`` 绑到 ``self.text``。

        适合独立使用本类时调用；重复调用不会重复绑定。
        注意：Python 3.8/3.9 的 ``Misc.unbind`` 会清掉同一事件的全部绑定，
        所以这里只提供绑定，不提供解绑（需要解绑请自行重建控件）。
        """
        if self._bound:
            return
        self.text.bind(self.KEYPRESS_EVENT, self.on_text_key, "+")
        self.text.bind("<Button-1>", self.on_click, "+")
        self.text.bind("<FocusOut>", self.on_text_focusout, "+")
        self._bound = True


class tk_LineNumbers(tkinter.Canvas) :
    """贴在 ``tkinter.Text`` 左侧的行号栏。

    自动换行（默认 ``wrap="char"``）的 Text 也能用：
    按 ``dlineinfo`` 取每个**逻辑行行首**的 y 坐标，换行产生的续行不重复编号。

    用法::

        gutter = tk_LineNumbers(frame, text)
        gutter.grid(row=0, column=0, sticky="ns")
        text.configure(yscrollcommand=lambda a, b: (sco.set(a, b), gutter.schedule()))
    """

    PADDING = 6

    def __init__(self, master: tkinter.Misc, text: tkinter.Text, **karg) -> None :
        karg.setdefault("highlightthickness", 0)
        karg.setdefault("borderwidth", 0)
        karg.setdefault("background", "#f2f2f2")
        super().__init__(master, **karg)
        self.text = text
        self._pending = None
        self._font = tkinter.font.Font(font=text.cget("font"))
        text.bind("<KeyRelease>", self.schedule, add="+")
        text.bind("<<Modified>>", self._on_modified, add="+")
        text.bind("<Configure>", self.schedule, add="+")
        self.bind("<Configure>", self.schedule, add="+")

    def _on_modified(self, event=None) -> None :
        # 复位标志，下一次编辑才能再触发 <<Modified>>
        self.text.edit_modified(False)
        self.schedule()

    def schedule(self, event=None) -> None :
        """合并多次刷新请求，避免每个按键都重画。"""
        if self._pending is not None : return
        self._pending = self.after(16, self.redraw)

    def redraw(self) -> None :
        self._pending = None
        if not self.winfo_exists() or not self.text.winfo_exists() : return
        self.delete("all")

        text = self.text
        total = int(text.index("end-1c").split(".")[0])
        width = self._font.measure("9" * len(str(total))) + self.PADDING * 2
        if int(self.cget("width")) != width : self.configure(width=width)

        height = self.winfo_height()
        first = int(text.index("@0,0").split(".")[0])
        line = first
        while line <= total :
            info = text.dlineinfo("%d.0" % line)
            if info is None :
                if line != first : break
                # 行首被滚出视野：画在顶部，仍能看出这一段属于第几行
                y, line_height = 0, self._font.metrics("linespace")
            else :
                _x, y, _w, line_height, _baseline = info
            if y > height : break
            self.create_text(width - self.PADDING, y + line_height / 2,
                anchor="e", text=str(line), fill="#909090", font=self._font)
            line += 1


class tk_Scrollbar_Text(tkinter.Frame) :
    """
    初始化参数均在属性input_box上生效
    """

    def __init__(self, master: tkinter.Misc, vertical_scrollbar=True,horizontal_scrollbar=True, **karg ) -> None:
        super().__init__(master)
        self.input_box = tkinter.Text(self, show=None, height=21, width=28, font=get_default_font(10), undo=True)
        self.input_box.config(**karg)
        self.input_box.grid()
        if vertical_scrollbar :
            sco1 = tkinter.Scrollbar(self,orient='vertical')
            self.input_box.config(yscrollcommand=sco1.set)
            sco1.config(command=self.input_box.yview)
            sco1.grid(row=0,column=1,sticky=tkinter.N+tkinter.S)
        if horizontal_scrollbar :
            sco2 = tkinter.Scrollbar(self,orient="horizontal")
            self.input_box.config(xscrollcommand=sco2.set)
            sco2.config(command=self.input_box.xview)
            sco2.grid(row=1,column=0,sticky=tkinter.W+tkinter.E)


class tk_Scrollbar_ListBox(tkinter.Frame) :
    """
    初始化参数均在属性input_box上生效
    """

    def __init__(self, master: tkinter.Misc, vertical_scrollbar=True,horizontal_scrollbar=True, **karg ) -> None:
        super().__init__(master)
        self.input_box = tkinter.Listbox(self,show=None,height=21,width=28,font=get_default_font(10))
        self.input_box.config(**karg)
        self.input_box.grid()
        if vertical_scrollbar :
            sco1 = tkinter.Scrollbar(self,orient='vertical')
            self.input_box.config(yscrollcommand=sco1.set)
            sco1.config(command=self.input_box.yview)
            sco1.grid(row=0,column=1,sticky=tkinter.N+tkinter.S)
        if horizontal_scrollbar :
            sco2 = tkinter.Scrollbar(self,orient="horizontal")
            self.input_box.config(yscrollcommand=sco2.set)
            sco2.config(command=self.input_box.xview)
            sco2.grid(row=1,column=0,sticky=tkinter.W+tkinter.E)


class tk_TellBox(tkinter.Canvas) :

    def __init__(self, master: tkinter.Misc, parent_window:typing.Union[tkinter.Tk,tkinter.Toplevel], **karg) :
        if not isinstance(parent_window,tkinter.Tk) : raise TypeError("parent_window 类型不正确")
        super().__init__(master,width=int(parent_window.winfo_width()/1.1), height=int(parent_window.winfo_height()/3.9),**karg)

        # 设置Toplevel窗口的标题
        self.rootx = int(parent_window.winfo_x() + parent_window.winfo_width()/2 - parent_window.winfo_width()/1.1/2.1) - parent_window.winfo_x()
        self.rooty = int(parent_window.winfo_y() + parent_window.winfo_height()/2 + parent_window.winfo_height()/10) - parent_window.winfo_y()



def copy_to_clipboard(text:str) :
    entry1 = tkinter.Entry()
    entry1.insert(tkinter.END, text)
    entry1.selection_range("0",tkinter.END)
    entry1.event_generate("<<Copy>>")

def get_selection_component(text : tkinter.Text) :
    button_list = text.winfo_children() ; button_content = text.dump("0.0", tkinter.END, window=True)
    result_list = []
    button_list_text = [str(i) for i in button_list]
    button_list = [button_list[button_list_text.index(i[1])] for i in button_content]

    def compare_pos(now : str,start : str,end : str) :
        now,start,end = [int(i) for i in now.split(".")],[int(i) for i in start.split(".")],[int(i) for i in end.split(".")]
        return (start[0] <= now[0] <= end[0]) and (start[1] <= now[1] <= end[1])

    try :
        start_index = start = text.index("sel.first")
        end_index = text.index("sel.last")
    except : return None
    else : 
        for i in range(len(button_content)) :
            if not compare_pos(button_content[i][2],start_index,end_index) : continue
            get_text = text.get(start,button_content[i][2])
            if get_text != "" : result_list.append(get_text)
            result_list.append({
                "key_arg" : button_list[i].key_arg.copy() if (
                    hasattr(button_list[i],'key_arg') and isinstance(button_list[i].key_arg,type({}))
                ) else None
            })
            start = button_content[i][2]
        result_list.append(text.get(start,end_index))
    return result_list

def get_default_font(size:int,**karg) :
    import tkinter.font
    a = tkinter.font.nametofont("TkDefaultFont").actual()['family']
    return tkinter.font.Font(family=a,size=size,**karg)

def platform_string(str1:str) :
    system_info = platform.uname()
    if system_info.system.lower() == 'windows' : return f" {str1} "
    elif system_info.system.lower() == 'linux' and system_info.machine == "aarch64" : return str1
    else : return f" {str1} "





class ScrollableFrame(tkinter.Frame):
    def __init__(self, parent, *args, **kwargs):
        super().__init__(parent, *args, **kwargs)

        # 创建Canvas和滚动条
        self.canvas = tkinter.Canvas(self)
        self.scrollbar = tkinter.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollable_frame = tkinter.Frame(self.canvas)
        
        # 配置Canvas
        self.scrollable_frame.bind("<Configure>",
            lambda e: self.canvas.configure( scrollregion=self.canvas.bbox("all")))
        
        # 将Frame放入Canvas
        self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="n")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        
        # 布局
        self.canvas.grid(row=0, column=0)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        
        # 绑定鼠标滚轮事件
        _on_mousewheel = lambda e: self.canvas.yview_scroll(int(-1*(e.delta/120)), "units")
        self.canvas.bind_all("<MouseWheel>", _on_mousewheel)




