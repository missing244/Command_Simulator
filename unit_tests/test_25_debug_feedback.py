"""调试反馈（DebugUtility.feedback / terminal）：结果展平、二进制记录、测试区域与终端命令。"""

import io
import json
import struct
import unittest

import support  # noqa: F401
from support import GameCase
from package import python_nbt as nbt
from main_source.bedrock_edition.CommandClass import CommandResult
from main_source.bedrock_edition.DebugUtility.feedback import (
    DebugManager, TestDataSave, build_result_nodes,
)
from main_source.bedrock_edition.DebugUtility import terminal


class BuildResultNodesTest(unittest.TestCase):
    def result(self, command, children=()):
        result = CommandResult(True, command, command, [])
        result.child_results = list(children)
        return result

    def test_flat_results(self):
        nodes = build_result_nodes([self.result("a"), self.result("b")])
        self.assertEqual([node["parent"] for node in nodes], [-1, -1])
        self.assertEqual([node["id"] for node in nodes], [0, 1])

    def test_nested_results_are_preorder(self):
        child = self.result("child")
        parent = self.result("parent", [child])
        nodes = build_result_nodes([parent])
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["parent"], -1)
        self.assertEqual(nodes[1]["parent"], 0)
        self.assertIs(nodes[1]["result"], child)

    def test_deep_nesting_does_not_recurse(self):
        leaf = self.result("leaf")
        current = leaf
        for index in range(200):
            current = self.result(f"node{index}", [current])
        nodes = build_result_nodes([current])
        self.assertEqual(len(nodes), 201)
        self.assertEqual(nodes[-1]["parent"], 199)


class TestDataSaveTest(GameCase):
    def setUp(self):
        super().setUp()
        self.manager = self.game.sim.DebugTerminal.DebugManager
        self.save = TestDataSave(self.manager)

    def result(self, command="say hi"):
        return CommandResult(True, command, "output", [self.game.context()])

    def test_set_result_type_check(self):
        with self.assertRaises(TypeError):
            self.save.set_result("not a result")

    def test_serialization_results(self):
        self.save.set_result(self.result("a"))
        data = self.save.serialization_results()
        self.assertTrue(data.startswith(TestDataSave.RESULTS_MAGIC))
        count = struct.unpack("<I", data[4:8])[0]
        self.assertEqual(count, 1)
        length = struct.unpack("<I", data[8:12])[0]
        payload = data[12:12 + length]
        self.assertTrue(payload.startswith(CommandResult.MAGIC))

    def test_serialization_all_without_area(self):
        self.save.set_result(self.result())
        data = self.save.serialization_all()
        self.assertTrue(data.startswith(TestDataSave.ALL_MAGIC))
        # 跳过 magic + count + 1 条结果，最后一个字节是“无区域”标志
        count = struct.unpack("<I", data[4:8])[0]
        self.assertEqual(count, 1)
        offset = 8
        length = struct.unpack("<I", data[offset:offset + 4])[0]
        offset += 4 + length
        self.assertEqual(data[offset:offset + 1], b"\x00")

    def test_serialization_all_with_area(self):
        from package.MCStructureManage import Block, CommonStructure, getStructureType
        self.save.set_result(self.result())
        area = CommonStructure((1, 1, 1))
        area.set_block(0, 0, 0, Block("minecraft:stone", {}))
        self.save.TestArea = area
        data = self.save.serialization_all()
        # 找到区域标志并确认后面是一段可识别的 mcstructure 数据
        offset = 8
        length = struct.unpack("<I", data[offset:offset + 4])[0]
        offset += 4 + length
        self.assertEqual(data[offset:offset + 1], b"\x01")
        area_length = struct.unpack("<I", data[offset + 1:offset + 5])[0]
        area_data = data[offset + 5:offset + 5 + area_length]
        self.assertIsNotNone(getStructureType(area_data))


class DebugManagerTest(GameCase):
    def setUp(self):
        super().setUp()
        self.manager = self.game.sim.DebugTerminal.DebugManager

    def test_initial_state(self):
        self.assertEqual(self.manager.TestTime, 0)
        self.assertFalse(self.manager.Webview)
        self.assertEqual(self.manager.Entities, {})
        self.assertEqual(self.manager.DebugRecords, {})

    def test_set_test_time(self):
        self.manager.set_testTime(10)
        self.assertEqual(self.manager.TestTime, 10)
        with self.assertRaises(ValueError):
            self.manager.set_testTime(0)

    def test_set_test_area(self):
        dimension = self.game.dimension()
        self.manager.set_testArea(dimension, (0, 0, 0), (1, 1, 1))
        self.assertEqual(self.manager.AreaSetting, (dimension, (0, 0, 0), (1, 1, 1)))

    def test_clear_all_feedback(self):
        self.manager.set_testTime(3)
        self.manager.set_testArea(self.game.dimension(), (0, 0, 0), (1, 1, 1))
        self.manager.__clear_all_feedback__()
        self.assertEqual(self.manager.TestTime, 3)  # TestTime 不属于反馈数据
        self.assertIsNone(self.manager.AreaSetting)
        self.assertEqual(self.manager.DebugRecords, {})

    def test_serialization_entities(self):
        # 走真实写入路径：set_result 记录实体操作 → Entities 里存的是 serialization_dict()
        dimension = self.game.load_chunk((0, 100, 0))
        self.run_ok("summon zombie 0 100 0")
        zombie = next(e for e in dimension.EntityCache
                      if e.Identifier == "minecraft:zombie")
        result = CommandResult(True, "summon zombie 0 100 0", "ok",
                               [self.game.context()]).set_affected_entities([zombie], op=2)
        TestDataSave(self.manager).set_result(result)

        data = json.loads(self.manager.serialization_entities().decode("utf-8"))
        key = str(zombie.UniqueID)
        self.assertIn(key, data)
        self.assertEqual(data[key]["type"], "minecraft:zombie")
        self.assertIn("pos", data[key])

    def test_serialization_records(self):
        record = TestDataSave(self.manager)
        record.set_result(CommandResult(True, "say hi", "hi", [self.game.context()]))
        self.manager.DebugRecords[3] = record

        data = self.manager.serialization_records(include_area=False)
        self.assertTrue(data.startswith(DebugManager.RECORDS_MAGIC))
        count = struct.unpack("<I", data[4:8])[0]
        self.assertEqual(count, 1)
        tick = struct.unpack("<I", data[8:12])[0]
        self.assertEqual(tick, 3)
        length = struct.unpack("<I", data[12:16])[0]
        self.assertTrue(data[16:16 + length].startswith(TestDataSave.RESULTS_MAGIC))

    def test_webview_records(self):
        record = TestDataSave(self.manager)
        record.set_result(CommandResult(True, "a", "A", [self.game.context()]))
        self.manager.DebugRecords[2] = record
        records = self.manager.__webview_records__()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["tick"], 2)
        self.assertEqual(records[0]["nodes"][0]["command"], "a")


class TerminalCompilerTest(GameCase):
    def run_terminal(self, command):
        compiled = terminal.Terminal_Compiler(self.game.sim, command)
        self.assertTrue(callable(compiled), command)
        result = compiled(self.game.context(), self.game.sim)
        self.assertTrue(result.success, getattr(result, "output", ""))
        return result

    def test_testing_set_area_and_set_test(self):
        # 对角点故意反着传，应被归一化成 min~max
        self.run_terminal("#testing set_area overworld 1 2 3 0 0 0")
        manager = self.game.sim.DebugTerminal.DebugManager
        self.assertIsNotNone(manager.AreaSetting)
        dimension, start_pos, end_pos = manager.AreaSetting
        self.assertEqual(dimension.Identifier, "overworld")
        self.assertEqual(start_pos, (0, 0, 0))
        self.assertEqual(end_pos, (1, 2, 3))

        self.run_terminal("#testing set_test 10 true")
        self.assertEqual(manager.TestTime, 10)
        self.assertTrue(manager.Webview)
        # set_test 不能把 set_area 配置好的区域清掉
        self.assertIsNotNone(manager.AreaSetting)

    def test_testing_reset_all_scoreboard(self):
        self.run_ok("scoreboard objectives add qbtest dummy")
        scoreboard = self.game.sim.MinecraftWorld.Scoreboard
        self.assertIsNotNone(scoreboard.get_objective("qbtest"))
        self.run_terminal("#testing reset all_scoreboard")
        self.assertIsNone(scoreboard.get_objective("qbtest"))

    def test_testing_reset_all_ticking_area(self):
        dimension = self.game.dimension()
        dimension.TickingArea.create_square("qbarea", [0, 0, 0], [15, 0, 15])
        self.assertEqual(dimension.TickingArea.AreaCount, 1)
        self.run_terminal("#testing reset all_ticking_area")
        self.assertEqual(dimension.TickingArea.AreaCount, 0)

    def test_testing_reset_all_load_chunk(self):
        dimension = self.game.load_chunk((0, 100, 0))
        self.run_ok("summon zombie 0 100 0")
        zombies = [e for e in dimension.EntityCache if e.Identifier == "minecraft:zombie"]
        self.assertTrue(zombies)
        zombie = zombies[0]
        self.assertTrue(dimension.is_chunk_active((0, 100, 0)))

        self.run_terminal("#testing reset all_load_chunk")

        self.assertFalse(dimension.is_chunk_active((0, 100, 0)))
        self.assertEqual(len(dimension.EntityCache), 0)
        self.assertFalse(zombie.IsValid)

    def test_unknown_terminal_command_returns_none(self):
        self.assertIsNone(terminal.Terminal_Compiler(self.game.sim, "#hello world"))

    def test_invalid_syntax_returns_parser_result(self):
        result = terminal.Terminal_Compiler(self.game.sim, "#testing")
        from package.MCCommandParser import ParserResult
        self.assertIsInstance(result, ParserResult)
        self.assertFalse(result.success)


if __name__ == "__main__":
    unittest.main()
