# 通用工具库：`file_operation`、`tk_tool`、`connent_API`

> 文档范围：`package/file_operation.py`、`package/tk_tool.py`、`package/connent_API.py`。
> 本文件只做静态阅读整理，示例为用法示例；未修改任何源文件。

这三个模块位于 `package/` 顶层，相互独立，也基本不依赖其它子包：

- `file_operation.py`：文件/目录操作、文本/字节读写、路径沙箱，供界面和扩展包做简单的本地存储。
- `tk_tool.py`：Tk 通用控件与辅助函数（菜单、消息窗、补全浮窗、行号栏、滚动容器、字体等）。
- `connent_API.py`（文件名如此）：AES 纯 Python 实现、网页 JS 挑战解析、网络请求、QQ 分享页解析、在线配置 API。

## 1. 代码结构与依赖

```text
package/
├── file_operation.py   # 常规文件操作 + PathSandBox
├── tk_tool.py          # Tk 控件（依赖 tkinter）
└── connent_API.py      # AES + 联网辅助（标准库）
```

- `file_operation.py` 只用标准库 `os`、`shutil`、`subprocess`、`platform`、`io`、`typing`。
- `tk_tool.py` 依赖 `tkinter`；`tk_Popup`/`tk_LineNumbers` 等还需要 `tkinter.font`。在无显示环境导入会失败，测试套件未覆盖该模块。
- `connent_API.py` 依赖 `re`、`time`、`gzip`、`json`、`traceback`、`itertools`、`urllib`、`html.parser`。
- 三者都是普通模块（不是子包），按 `import package.file_operation as FileOperation` 或 `from package import file_operation` 导入。

## 2. `file_operation.py`

### 2.1 平台与平台相关路径

| 函数 | 签名 | 行为 |
| --- | --- | --- |
| `GetPlatform()` | `() -> str | None` | 先执行 `getprop ro.build.version.release`，再按 `platform.uname()` 判断；返回 `windows`、`android`、`linux_amd64`、`linux_arm64`；匹配不到返回 `None` |

注意：`getprop` 在 Windows/Linux 上只是命令失败（返回码非 0），不会抛异常（`capture_output=True`）。`subprocess.run` 使用 `shell=True`，每次调用都会启动一次 shell。

### 2.2 文件操作函数

| 函数 | 签名 | 返回值/行为 |
| --- | --- | --- |
| `move_all_file` | `(src_dir: str, dst_dir: str)` | 校验 `src_dir` 存在，创建 `dst_dir`，然后 `shutil.move(src_dir, dst_dir)`：把整个源目录移动到目标目录下。目标已存在时结果是 `dst_dir/<src 目录名>`，不是“把源目录内容逐个移入” |
| `copy_all_file` | `(copy_path: str, target_path: str)` | 递归创建目标目录，逐项复制（目录递归、文件 `shutil.copy2`） |
| `write_a_file` | `(path: str, data: str | bytes, mode: Literal["w+","wb"]="w+")` | 自动创建父目录；`w+` 以 UTF-8 文本写入，`wb` 以二进制写入；写完关闭文件。`mode` 非这两种时 `file2` 未定义，会抛 `UnboundLocalError` |
| `read_a_file` | `(path: str, mode: Literal["read","readlines","readbyte"]="read")` | 路径不是文件则返回 `None`；按模式读取；`UnicodeDecodeError` 时返回 `None`；其它 OSError 未捕获 |
| `delete_all_file` | `(path: str)` | 路径存在时 `shutil.rmtree(path)`（目录递归删除）；对文件路径会抛 `NotADirectoryError` |
| `file_in_path` | `(path: str) -> Generator[str, Any, Any]` | 递归遍历，逐个 `yield` 文件路径（不含目录本身）；`os.walk` 默认忽略错误 |

`move_all_file` 与 `copy_all_file` 的语义**不对称**：前者移动目录本身，后者复制目录内容。该行为已被 `unit_tests/test_21_file_operations.py` 的测试固定，改用时请按测试语义理解。

用法示例：

```python
import package.file_operation as FileOperation

FileOperation.write_a_file("save_world/demo/note.txt", "hello")
content = FileOperation.read_a_file("save_world/demo/note.txt")   # "hello"
raw = FileOperation.read_a_file("data.bin", "readbyte")            # bytes 或 None
for file_path in FileOperation.file_in_path("save_world/demo"):
    print(file_path)
```

### 2.3 `PathSandBox`

面向“应用内目录 + Android 外部存储”的双路径读写封装。

| 成员 | 说明 |
| --- | --- |
| `__init__(sandboxName: str)` | `internal_path = functionality/<sandboxName>`；`outside_path = /storage/emulated/0/Documents/Pydroid3/Command_Simulator/<sandboxName>`；构造时调用 `make_dir("all")` |
| `path_exist(path_type, local_path)` | `"internal"` 检查应用内路径；`"external"` 只有 Android 才检查；返回布尔值（`all` 时只返回 internal 的结果，见下） |
| `delete_path(path_type, local_path)` | 删除文件或递归删除目录；`outside` 仅在 Android 生效 |
| `list_dirs(path_type, local_path)` | 生成器，`yield (path_type, "file"|"dir", 相对路径)`；`path_type` 为 `internal`/`outside` |
| `make_dir(path_type, local_path="")` | 创建目录，`exist_ok=True`；outside 创建失败被静默忽略 |
| `file_operate(path_type, local_path, *arg, **karg)` | 返回 `open(os.path.join(base, local_path), *arg, **karg)` 的文件对象（调用方负责关闭） |

示例：

```python
from package.file_operation import PathSandBox
sandbox = PathSandBox("[EXP]Commannd_Template")
sandbox.make_dir("internal", "sub")
with sandbox.file_operate("internal", "sub/data.json", "w", encoding="utf-8") as f:
    f.write("{}")
```

注意：

- `path_type="all"` 时，`path_exist` 在 internal 命中后直接 `return`，不再检查 outside；`delete_path`/`make_dir` 则两边都处理（outside 仅 Android）。
- 外部路径写死为 Android/Pydroid3 路径；在 Windows/Linux 上 outside 路径不可用。
- 没有路径穿越校验（`local_path` 中的 `..` 不会被拦截），不要用它处理不可信输入。
- `insert` 示例中的文件夹名 `Commannd_Template` 是现状拼写，与 `functionality/` 下真实目录一致。

## 3. `tk_tool.py`

`__version__ = (1, 1, 0)`。所有控件都依赖 Tk；没有测试覆盖，以下说明按源码。

### 3.1 控件/类总览

| 名称 | 基类 | 作用 |
| --- | --- | --- |
| `tk_Menu` | `tkinter.Menu` | 记录条目数的菜单；`remove_item()` 删除最后一项并递减计数 |
| `tk_Sliding` | `tkinter.Canvas` | 可鼠标滚轮/拖拽滑动的 Canvas；通过 `self.frame` 放子控件 |
| `tk_Msgbox` | `tkinter.Toplevel` | 模态小窗口，按父窗口尺寸定位；禁用关闭按钮 |
| `tk_Popup` | `object` | 跟随文本光标的补全/错误浮窗（无边框 Toplevel + Label + Listbox + Scrollbar） |
| `tk_LineNumbers` | `tkinter.Canvas` | Text 左侧行号栏 |
| `tk_Scrollbar_Text` | `tkinter.Frame` | 带滚动条的 Text；文本框在 `.input_box` |
| `tk_Scrollbar_ListBox` | `tkinter.Frame` | 带滚动条的 Listbox；列表框在 `.input_box` |
| `tk_TellBox` | `tkinter.Canvas` | 根据父窗口尺寸计算居中位置/尺寸的小画布（仅接受 `tkinter.Tk`） |
| `ScrollableFrame` | `tkinter.Frame` | 用 Canvas+Scrollbar 包装的可滚动 Frame；内容放在 `.scrollable_frame` |

辅助函数：

| 函数 | 说明 |
| --- | --- |
| `copy_to_clipboard(text)` | 创建临时 Entry、选中文本并触发 `<<Copy>>`（未显式销毁控件） |
| `get_selection_component(text)` | 返回 Text 选区的内容：普通文本字符串与嵌入控件对应的 `{"key_arg": ...}` 交替组成列表；无选区返回 `None` |
| `get_default_font(size, **karg)` | 以系统 `TkDefaultFont` 的 family 创建指定字号字体 |
| `platform_string(str1)` | 非 aarch64-Linux 时在文本两侧加空格；aarch64-Linux 返回原字符串 |

### 3.2 `tk_Menu`

```python
menu = tk_tool.tk_Menu(root)
menu.add_command(label="打开", command=open_file)
menu.add_separator()
menu.add_command(label="退出", command=root.destroy)
menu.remove_item()      # 删除最后一项（内部 item_counter 同步）
```

重写的方法：`add_checkbutton`、`add_command`、`add_radiobutton`、`add_separator`，每次调用 `item_counter += 1` 后转调父类；`remove_item` 递减计数并 `delete(tkinter.END)`。

### 3.3 `tk_Sliding`

- 构造：`tk_Sliding(master, **canvas_options)`；自动创建 `self.frame = tkinter.Frame(self)`，并在 `(4,4)` 放置。
- 在 `self.frame` 内添加子控件后，Canvas 会随 `<Configure>` 更新滚动区域。
- 绑定的是 `bind_all` 的鼠标滚轮、`<B1-Motion>`、`<Button-1>`；多个实例共存时会互相叠加事件处理，且对所有控件生效（回调里只处理 `self.frame` 直接子控件的事件）。

### 3.4 `tk_Msgbox`

```python
box = tk_tool.tk_Msgbox(root, root)
box.title("自定义")      # 可继续修改
# 往 box 里添加自己的控件...
```

- `parent_window` 必须是 `tkinter.Tk` 或 `tkinter.Toplevel`，否则 `TypeError`。
- 初始尺寸为父窗口宽度的 2/3、高度的 1/4，并相对父窗口居中；`grab_set()` 实现模态；禁用 `WM_DELETE_WINDOW`。调用方需要自行提供关闭方式。

### 3.5 `tk_Popup`（补全/错误浮窗）

这是较完整的键盘交互组件，候选对象只需满足三个约定：

| 成员 | 类型 | 说明 |
| --- | --- | --- |
| `resolve()` | `() -> str` | 显示文本（可选；没有时用 `str(obj)`） |
| `writes` | `str` | 选中后写入 Text 的内容 |
| `get_overwrite_range()` | `() -> (begin, end)` | 覆盖范围；端点是带 `line`/`column` 的对象（1 起始）或 Tk 索引字符串 |

主要 API：

| 方法 | 说明 |
| --- | --- |
| `__init__(text, font=None, index_converter=None)` | 不立即创建窗口；`index_converter` 可将行列端点转为 Tk 索引 |
| `create()` | 首次创建无边框 Toplevel/Label/Listbox/Scrollbar 并绑定事件；重复调用无效果 |
| `destroy()` | 解绑、销毁控件并归还焦点；可重复调用 |
| `is_visible` | 属性，弹窗是否已创建 |
| `update_content(suggestions, error="")` | 写候选与提示文本；过长提示按 `ERRMSG_MAX_LENGTH=100` 截断；刷新后更新位置 |
| `update_position()` | 用 `text.bbox("insert")` 贴在光标下方；下方不够时翻到上方 |
| `complete()` | 把当前候选写回 Text；无选中项返回 `False` |
| `bind_to_text()` | 给 `text` 绑定 `<Key>`、`<Button-1>`、`<FocusOut>`；重复调用不会重复绑定 |
| `on_text_key(event)` | Tab/Return 补全，Esc 关闭，Up/Down/Home/End 选择，左右键关闭 |
| `on_toplevel_key(event)` | 把字符/BackSpace 转发给 Text，然后焦点还给 Text |
| `on_listbox_confirm(event)` | 双击候选项补全并还焦点 |

```python
text = tkinter.Text(root)
text.pack()
popup = tk_tool.tk_Popup(text)
popup.bind_to_text()
popup.update_content([candidate], "第 1 行：缺少参数")
```

注意：

- `update_position()` 需要 Text 已完成布局；`bbox` 为 `None` 时不移动窗口。
- 构造参数/常量：`KEYPRESS_EVENT="<Key>"`、`POPUP_HIDE_EVENT="<FocusOut>"`、`LISTBOX_CONFIRM_EVENT="<B1-Double-ButtonRelease>"`、`POPUP_HIDE_KEYS=("Escape",)`、`LABEL_WRAPLENGTH=600`。
- `on_text_key` 在列表为空时返回 `None`；候选数量为 0 时按 Up/Down 会得到 `-1` 并调用 `select_set(-1)`（行为依赖 Tk 版本）。

### 3.6 行号与滚动容器

- `tk_LineNumbers(master, text, **karg)`：构造时设置默认 `highlightthickness=0`、`borderwidth=0`、`background="#f2f2f2"`；监听 Text 的 `<KeyRelease>`、`<<Modified>>`、`<Configure>` 与自身的 `<Configure>`，用 `after(16, redraw)` 合并刷新。`schedule()` 只保留一个待执行回调。换行产生的续行不会重复编号。
  ```python
  gutter = tk_tool.tk_LineNumbers(frame, text)
  gutter.grid(row=0, column=0, sticky="ns")
  text.configure(yscrollcommand=lambda a, b: (scrollbar.set(a, b), gutter.schedule()))
  ```
- `tk_Scrollbar_Text(master, vertical_scrollbar=True, horizontal_scrollbar=True, **karg)`：创建 `.input_box` Text；`karg` 直接传给 Text。
- `tk_Scrollbar_ListBox(master, vertical_scrollbar=True, horizontal_scrollbar=True, **karg)`：创建 `.input_box` Listbox；`karg` 直接传给 Listbox。
- `ScrollableFrame(parent, *args, **kwargs)`：创建 `canvas`、`scrollbar`、`scrollable_frame`，用 `grid` 放置；在 `.scrollable_frame` 中放内容即可。滚轮用 `bind_all`，多个实例会冲突。

### 3.7 `get_selection_component` 的返回结构

Text 中可能插入窗口控件（`window_create`），其 `key_arg` 字典会被附带返回：

```python
parts = tk_tool.get_selection_component(text_widget)
# None（无选区）或 ["文本", {"key_arg": {...}}, "更多文本", ...]
```

只统计被选区覆盖的嵌入控件，文本与控件按顺序分成片段。多行选区时 `compare_pos` 的行列判断比较宽松，可能包含选区外同列位置的嵌入窗口（静态分析发现的边界问题）。

## 4. `connent_API.py`

### 4.1 模块常量

| 常量 | 值/用途 |
| --- | --- |
| `TEST_BAIDU_URL` | `https://www.baidu.com` |
| `APP_INFO_URL` | 应用信息页 URL |
| `APP_SPONSER_URL` | 赞助页 URL，可被 `get_online_api` 覆盖 |
| `AUTO_LOGIN` / `MANUAL_LOGIN` / `UPDATE_EXPAND_PACK` | 在线 API 地址列表，可被 `get_online_api` 覆盖 |
| `qq_share_re_search` | 从 QQ 分享页提取 `window.syncData = ...;</script>` 的正则元组 |

### 4.2 AES 与 JS 挑战

`AES_mode` 是纯 Python 的 AES-128 实现（含 S 盒、MixColumns、密钥扩展等内部方法）：

| 成员 | 说明 |
| --- | --- |
| `SubBytes` / `SubBytes_Inv` | S 盒字节替换 |
| `ShiftRows` / `ShiftRows_Inv` | 行移位 |
| `MixColumns` / `MixColumns_Inv` | 列混合 |
| `round_key_generator(_16bytes_key)` | 生成 11 组 16 字节轮密钥；输入需为 128 位整数 |
| `encrypt(plaintext_list, RoundKeys)` | 对 16 字节列表加密，返回 16 字节列表 |
| `decrypt(ciphertext_list, RoundKeys, vi)` | 解密单个 16 字节块并与 `vi` 异或 |
| `_16bytes2num` / `num_2_16bytes` | 16 字节 ↔ 整数（大端） |

`JS_execute` 用于解析站点 AES 防护脚本：

| 成员 | 说明 |
| --- | --- |
| `toNumber(str)` | 把 32 位十六进制字符串转为 16 字节 `bytearray` |
| `toHex(byte)` | 把字节序列转为小写十六进制字符串 |
| `@classmethod decode(http_str)` | 识别 `a=toNumbers(...)`,`b=...`,`c=...` 或 `document.cookie="..."`，返回 cookie 字符串；页面不匹配时可能抛异常 |
| `@classmethod cbc_decode(text1, key, vi)` | 用 `AES_mode` 解密并转十六进制 |

注意：`AES_mode.encrypt/decrypt` 只按单块/固定轮数工作；`decrypt` 的最后一个参数 `vi` 实际只做一次异或，不实现通用多块 CBC。`JS_execute` 使用 `eval` 解析从网页正则提取的十六进制字符串（输入受正则约束，但仍应只用于可信站点）。

### 4.3 网络与分享页

| 函数 | 签名 | 说明 |
| --- | --- | --- |
| `url_request` | `(urls: str | List[str], post_data: dict = None, request_headers: dict = {}, timeout_s: float = 5) -> bytes | None` | 依次尝试每个 URL 两次；POST 时对 `post_data` 做 `urlencode`；遇到 AES 挑战页时调用 `JS_execute.decode` 并把 cookie 写入 `request_headers["cookie"]` 后重试；支持 gzip 响应。无结果时返回 `None` |
| `transfor_qq_share` | `(a: str) -> str | None` | 从 QQ 分享页 HTML 中提取 `window.syncData` JSON 的 `shareData.html_content`，用 `HTMLParser` 提取最后一个 data 文本 |
| `get_online_api` | `(json1: dict)` | 根据字典中的 `AUTO_LOGIN`/`MANUAL_LOGIN`/`UPDATE_EXPAND_PACK`/`APP_SPONSER_URL` 覆盖模块全局变量；无返回值 |

用法：

```python
from package import connent_API

data = connent_API.url_request("https://example.com/api", {"key": "value"})
if data is not None:
    print(data.decode("utf-8", "replace"))
```

注意：

1. `request_headers={}` 是可变默认参数。发生 AES 挑战后 cookie 会写进这个共享字典，可能影响同一进程中后续不带 headers 的请求，也可能被带到其它域名。
2. 文档字符串称“不产生异常”，但实际只捕获了 `urlopen` 的异常；`response.read()`、`gzip.decompress`、`JS_execute.decode` 等异常会向外传播。
3. 重试循环是 `for url, times in itertools.product(urls, range(2))`，即先对第一个 URL 试两次再换下一个；若某次返回挑战页，下一次使用更新后的 cookie 重试。
4. `transfor_qq_share` 只保留 `HTMLParser.handle_data` 最后一次收到的数据，页面结构变化时结果可能为空或被截断。

