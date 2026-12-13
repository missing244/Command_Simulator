from . import MCCommandParser as CommandParser, GameClass, CommandClass
from .. import MCStructureManage
from ..GameClass.dimension import Dimension
from ..GameClass.entity import Entity
from typing import List, Dict, Union, Literal, Tuple, TypedDict, Optional
import threading, io, struct, time, functools, webbrowser, json
from package import python_nbt as nbt
CommonStructure = MCStructureManage.CommonStructure
MinecraftSimulator = GameClass.MinecraftSimulator
CompileError = CommandClass.CompileError
CommandContext = CommandClass.CommandContext
CommandResult = CommandClass.CommandResult
ParserResult = CommandParser.ParserResult


def build_result_nodes(results:List["CommandResult"]) :
    """
    把若干条 CommandResult 展平成节点列表，层级关系用 parent（父节点下标）表示。

    - 前序遍历：父节点一定排在子节点前面，节点 id 就是它在列表里的下标；
    - parent 为 -1 表示根节点；
    - 用显式栈遍历，任意嵌套深度都不会触发 Python 递归上限。

    每个节点：{"id": int, "parent": int, "result": CommandResult}
    """
    nodes:List[Dict[Literal["id", "parent", "result"], Union[CommandResult, int]]] = []
    stack = [(result, -1) for result in reversed(list(results))]
    while stack :
        result, parent = stack.pop()
        node_id = len(nodes)
        nodes.append({"id": node_id, "parent": parent, "result": result})
        children = result.child_results
        for index in range(len(children) - 1, -1, -1) :
            stack.append((children[index], node_id))
    return nodes

class TestDataSave :
    """
    一条“游戏刻”的测试记录。

    两套序列化格式（均为小端）：

        serialization_results()  —— 只含命令结果
            bytes  b"TDS1"
            u32    Results 条数
            repeat u32 长度 + CommandResult.serialization() 字节

        serialization_all()      —— 命令结果 + 测试区域结构快照（mcstructure 编码）
            bytes  b"TDS2"
            u32    Results 条数
            repeat u32 长度 + CommandResult.serialization() 字节
            u8     是否存在 TestArea（0/1）
            若有：u32 长度 + mcstructure 编码的结构数据
    """

    RESULTS_MAGIC = b"TDS1"
    ALL_MAGIC = b"TDS2"

    def __init__(self, debug_manager:"DebugManager"):
        self.__manager = debug_manager
        self.TestArea:Optional[CommonStructure] = None
        self.Results:List[CommandResult] = []

    def set_result(self, command_result:CommandResult) :
        if not isinstance(command_result, CommandResult) : 
            raise TypeError("command_result 传入了非命令反馈对象")
        
        affected_entities = command_result.affected_entities
        for affects in affected_entities if affected_entities else () :
            for entity in affects[1] :
                if entity.UniqueID in self.__manager.Entities : continue
                self.__manager.Entities[entity.UniqueID] = entity.serialization_dict()

        self.Results.append(command_result)

    # ───────────────────────── 序列化 ─────────────────────────
    def __write_results__(self, buf:io.BytesIO) -> None :
        """把 Results 段写进缓冲区：u32 条数 + 每条 (u32 长度 + 结果字节)"""
        buf.write(len(self.Results).to_bytes(4, "little", signed=False))
        for command_result in self.Results :
            data = command_result.serialization()
            buf.write(len(data).to_bytes(4, "little", signed=False))
            buf.write(data)

    def serialization_results(self) -> bytes :
        """只序列化 Results（不含测试区域快照）"""
        buf = io.BytesIO()
        buf.write(self.RESULTS_MAGIC)
        self.__write_results__(buf)
        return buf.getvalue()

    def serialization_all(self) -> bytes :
        """序列化 Results 和 TestArea（结构快照按 mcstructure 编码）"""
        buf = io.BytesIO()
        buf.write(self.ALL_MAGIC)
        self.__write_results__(buf)

        if self.TestArea is None : buf.write(b"\x00")
        else :
            area_buf = io.BytesIO()
            self.TestArea.save_as(area_buf, MCStructureManage.Codecs.MCSTRUCTURE)
            area_data = area_buf.getvalue()
            buf.write(b"\x01")
            buf.write(len(area_data).to_bytes(4, "little", signed=False))
            buf.write(area_data)
        return buf.getvalue()

class DebugManager :

    RECORDS_MAGIC = b"TDR1"          # DebugRecords 二进制流的魔数

    def __init__(self, main_thread:MinecraftSimulator):
        self.MainThread = main_thread
        self.TestTime:int = 0
        self.Webview:bool = False
        self.AreaSetting:tuple = None
        self.Entities:Dict[int, dict] = {}
        self.DebugRecords:Dict[int, TestDataSave] = {}

    def __open_website__(self) :
        """
        把 DebugRecords 渲染到 CommandDebug.html 并打开浏览器。

        页面里有一段占位符 /*__DEBUG_RECORDS__*/[]，替换成 JSON 数组；
        字符串里可能含有 "</script>"，所以把 "</" 转义成 "<\\/" 再注入。
        """
        from . import HtmlClass
        if not self.Webview : return None                 # #testing set_test 的 OpenWeb 开关
        if not self.MainThread.WebsiteRegister : return None
        if not any(i.Results for i in self.DebugRecords.values()) : return None

        payload = json.dumps(self.__webview_records__(), ensure_ascii=False).replace("</", "<\\/")
        html_content = HtmlClass.CommandDebugHTML.replace("/*__DEBUG_RECORDS__*/[]", payload, 1)
        website = self.MainThread.WebsiteRegister(html_content)
        HtmlClass.setTimeOut(2, webbrowser.open_new, website)

    def __webview_records__(self) -> List[Dict] :
        """
        按刻号升序整理成页面需要的数据。

        每刻的 results 会被展平成节点列表（父节点用 parent 下标指向），
        这样无论函数嵌套多深，JSON 的嵌套深度都只有 2 层，页面也不用递归渲染。
        """
        records = []
        sorted_record = sorted(self.DebugRecords.items(), key = lambda item : int(item[0]))
        for tick, record in sorted_record :
            nodes = build_result_nodes(record.Results)
            for node in nodes :
                command_result = node.pop("result")
                dict1 = command_result.serialization_lightweight()
                node.update(dict1)
            records.append({"tick": int(tick), "nodes": nodes})
        return records


    def __create_feedback__(self) :
        tick = self.MainThread.MinecraftWorld.CurrentTick.value
        return self.DebugRecords.setdefault(tick, TestDataSave(self))

    def __get_feedback__(self) :
        tick = self.MainThread.MinecraftWorld.CurrentTick.value
        return self.DebugRecords.get(tick)

    def __clear_all_feedback__(self) :
        self.Webview = False
        self.AreaSetting = None
        self.Entities.clear()
        self.DebugRecords.clear()


    # ───────────────────────── 序列化 ─────────────────────────
    def serialization_entities(self) -> bytes :
        """
        序列化 self.Entities。

        格式：JSON（UTF-8），键是实体 UniqueID 的字符串形式，值是 Entity.serialization_dict()：

            {"<UniqueID>": {"uid": ..., "type": ..., "pos": [...], "rotation": [...],
                            "tags": [...], "valid": true, "passengers": [...]}, ...}

        之所以用 JSON，是因为 serialization_dict() 本来就是给渲染层用的、
        可 JSON 序列化的轻量结构（不含 NBT），浏览器端直接 JSON.parse 即可。
        """
        return json.dumps(self.Entities, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def serialization_records(self, include_area:bool=True) -> bytes :
        """
        序列化 self.DebugRecords（按刻号升序排列）。

        格式（小端）：

            bytes  b"TDR1"
            u32    记录条数
            repeat:
                u32  刻号
                u32  数据长度
                bytes TestDataSave.serialization_all()      （include_area=True，含测试区域快照）
                      或 TestDataSave.serialization_results()（include_area=False，只有命令结果）

        每条数据本身还是 TestDataSave 自己的 TDS2 / TDS1 格式，
        需要单独再解一层；这样做的好处是“有区域快照”和“只有结果”两种记录可以混在一起传。
        """
        records = sorted(self.DebugRecords.items(), key = lambda item : int(item[0]))
        buf = io.BytesIO()
        buf.write(self.RECORDS_MAGIC)
        buf.write(len(records).to_bytes(4, "little", signed=False))
        for tick, record in records :
            data = record.serialization_all() if include_area else record.serialization_results()
            buf.write(int(tick).to_bytes(4, "little", signed=False))
            buf.write(len(data).to_bytes(4, "little", signed=False))
            buf.write(data)
        return buf.getvalue()


    def set_testTime(self, time:int) :
        if time <= 0 : raise ValueError("time 参数需要大于0的正数")
        self.TestTime = time

    def set_testArea(self, dimension:Dimension, start:Tuple[int, int, int], end:Tuple[int, int, int]) :
        self.AreaSetting = (dimension, start, end)

    def set_testCallback(self) :
        # 只清空“反馈数据”，保留 set_area / set_test 预先配置好的 AreaSetting
        self.Entities.clear()
        self.DebugRecords.clear()

        def test_create_feedback() :
            TestSave = self.__create_feedback__()
            if self.AreaSetting : TestSave.TestArea = \
                self.MainThread.StructureManage.create_structure(
                *self.AreaSetting, unload_ok=True)
            if self.TestTime <= 1 : return "break"

        def test_tickEnd_things() :
            self.TestTime -= 1
            if self.TestTime <= 0:
                if self.Webview : self.__open_website__()
                return "break"

        self.MainThread.TickScheduler.unregister_interval(test_create_feedback, all=True)
        self.MainThread.TickScheduler.unregister_interval(test_tickEnd_things, all=True)
        self.MainThread.TickScheduler.register_interval(1, test_create_feedback)
        self.MainThread.TickScheduler.register_interval(1, test_tickEnd_things, end_of_tick=True)

    def set_testWebview(self, open:bool) :
        self.Webview = open



    



