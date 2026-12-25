"""扩展包里的纯逻辑：ExecuteChange 命令升级、Mccmdhl 的 Reader/Translator/解析入口。

ExecuteChange 的 transform_core 在导入时按相对路径读取 blockstate.json，
因此本模块会先把工作目录切到工程根目录（run_tests.py 也会这么做）。
"""

import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)

import support  # noqa: F401
import expand_pack.ExecuteChange.transform_core as T
from expand_pack.MccmdhlExt.mccmdhl2 import MCCmdParser, Reader, ReaderError, Translator
from expand_pack.MccmdhlExt.mccmdhl2.parser import SyntaxError_


class TransformBlockTest(unittest.TestCase):
    def test_namespace_is_added(self):
        self.assertEqual(T.transfor.Block_ID_transfor("stone"), "minecraft:stone")
        self.assertEqual(T.transfor.Block_ID_transfor("minecraft:stone"), "minecraft:stone")

    def test_block_state_lookup(self):
        self.assertEqual(T.transfor.find_block_state(False, "minecraft:stone", 0),
                         '["stone_type":"stone"]')
        self.assertEqual(T.transfor.find_block_state(True, "minecraft:stone", 0),
                         '["stone_type"="stone"]')

    def test_unknown_block_has_empty_state(self):
        self.assertEqual(T.transfor.find_block_state(False, "minecraft:not_a_block", 0), "[]")


class CommandTransformTest(unittest.TestCase):
    def setUp(self):
        # 全部转换开启；起始 1.19.0，目标 1.19.50（BlockState 用冒号语法）
        T.Analysis_Setting(((True, True, True, True), 0, 1))

    def test_setblock_data_value(self):
        self.assertEqual(T.Command_Str_Transfor("setblock 0 0 0 stone 0"),
                         'setblock 0 0 0 minecraft:stone["stone_type":"stone"]')

    def test_setblock_without_data_is_untouched(self):
        self.assertEqual(T.Command_Str_Transfor("setblock 0 0 0 minecraft:stone"),
                         "setblock 0 0 0 minecraft:stone")

    def test_fill_data_value(self):
        self.assertEqual(T.Command_Str_Transfor("fill 0 0 0 1 1 1 stone 0"),
                         'fill 0 0 0 1 1 1 minecraft:stone["stone_type":"stone"]')

    def test_old_execute_is_rewritten(self):
        self.assertEqual(
            T.Command_Str_Transfor("execute @a ~ ~ ~ setblock ~ ~ ~ stone 0"),
            'execute as @a at @s run setblock ~ ~ ~ minecraft:stone["stone_type":"stone"]',
        )

    def test_summon_is_not_changed(self):
        self.assertEqual(T.Command_Str_Transfor("summon zombie 0 0 0"),
                         "summon zombie 0 0 0")

    def test_invalid_command_returns_error_tuple(self):
        result = T.Command_Str_Transfor("***")
        self.assertIsInstance(result, tuple)
        self.assertIn("语法错误", result[0])

    def test_blockstate_equals_syntax(self):
        T.Analysis_Setting(((True, True, True, True), 0, 2))
        self.assertEqual(T.Command_Str_Transfor("setblock 0 0 0 stone 0"),
                         'setblock 0 0 0 minecraft:stone["stone_type"="stone"]')


class MccmdhlReaderTest(unittest.TestCase):
    def test_next_and_peek(self):
        reader = Reader("ab")
        self.assertEqual(reader.peek(), "a")
        self.assertEqual(reader.next(), "a")
        self.assertEqual(reader.next(), "b")
        self.assertEqual(reader.next(), None)

    def test_read_word_and_terminators(self):
        reader = Reader("hello world")
        self.assertEqual(reader.read_word(), "hello")
        self.assertTrue(reader.is_terminating_char(reader.peek()))

    def test_read_int_and_float(self):
        reader = Reader("123 -45 1.5")
        self.assertEqual(reader.read_int(), 123)
        reader.skip_spaces()
        self.assertEqual(reader.read_int(), -45)
        reader.skip_spaces()
        self.assertEqual(reader.read_float(), 1.5)

    def test_read_float_without_integer_part(self):
        reader = Reader(".5")
        self.assertEqual(reader.read_float(no_int_part_ok=True), 0.5)

    def test_read_int_out_of_range(self):
        with self.assertRaises(ReaderError):
            Reader(str(2**40)).read_int()

    def test_read_unquoted_path(self):
        self.assertEqual(Reader("a/b/c").read_unquoted_path(), "a/b/c")
        self.assertEqual(Reader("/leading").read_unquoted_path(), "")
        self.assertEqual(Reader("double//slash").read_unquoted_path(), "")

    def test_locations_and_slices(self):
        reader = Reader("hello\nworld")
        start = reader.get_location()
        reader.read_until_eol()
        end = reader.get_location()
        self.assertEqual(reader.get_slice(start, end), "hello")
        self.assertEqual(reader.linecol_to_location(2, 1).line, 2)
        with self.assertRaises(ValueError):
            reader.linecol_to_location(9, 1)

    def test_state_save_and_jump(self):
        reader = Reader("abcdef")
        reader.next()
        state = reader.state_save()
        pointer = reader.pointer
        reader.next()
        reader.next()
        reader.state_jump(state)
        self.assertEqual(reader.pointer, pointer)

    def test_skip_current_line(self):
        reader = Reader("first\nsecond")
        reader.skip_current_line()
        self.assertEqual(reader.read_word(), "second")


class TranslatorTest(unittest.TestCase):
    def test_get_falls_back_to_key(self):
        translator = Translator.empty_translation()
        self.assertEqual(translator.get("missing"), "missing")

    def test_merge_from(self):
        first = Translator.empty_translation()
        first.map["a"] = "A"
        second = Translator.empty_translation()
        second.map["b"] = "B"
        merged = Translator.merge_from(first, second)
        self.assertEqual(merged.get("a"), "A")
        self.assertEqual(merged.get("b"), "B")

    def test_from_json(self):
        import json
        from support import temp_dir
        path = temp_dir("translator-") / "t.json"
        path.write_text(json.dumps({"error": {"syntax": "bad"}}), encoding="utf-8")
        translator = Translator.from_json(str(path))
        self.assertEqual(translator.get("error.syntax"), "bad")


class MccmdhlParserTest(unittest.TestCase):
    def test_valid_commands_parse(self):
        for source in ("say hi", "setblock 0 0 0 stone", "execute as @a run say hi",
                       "time set day", "give @s diamond 3"):
            with self.subTest(source=source):
                parser = MCCmdParser(source)
                parser.parse_line()  # 不抛异常即通过

    def test_invalid_command_raises_syntax_error(self):
        parser = MCCmdParser("notacommand")
        with self.assertRaises(SyntaxError_):
            parser.parse_line()

    def test_error_can_be_resolved(self):
        parser = MCCmdParser("notacommand")
        try:
            parser.parse_line()
        except SyntaxError_ as err:
            message = parser.resolve_error(err)
            self.assertIsInstance(message, str)
            self.assertTrue(message)
        else:
            self.fail("应当抛出 SyntaxError_")

    def test_default_tree_is_cached(self):
        from expand_pack.MccmdhlExt.mccmdhl2 import get_default_tree
        self.assertIs(get_default_tree(), get_default_tree())

    def test_parse_line_marks_finished(self):
        parser = MCCmdParser("say hi")
        parser.parse_line()
        self.assertTrue(parser.is_finish())
        self.assertTrue(parser.get_font_marks())


if __name__ == "__main__":
    unittest.main()
