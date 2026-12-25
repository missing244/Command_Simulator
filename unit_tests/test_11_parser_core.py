"""解析器底层构件：Match_Base 家族、TokenCursor、JSON 分词器。

命令行解析的“行为契约”已经在 test_01 里覆盖；这里补的是更底层的匹配单元，
它们的错误类型与 token 边界是编译器和编辑器共同依赖的。
"""

import unittest

import support  # noqa: F401  触发原生扩展打桩
import package.MCCommandParser as P
from package.MCCommandParser import BaseMatch, JsonPaser, SpecialMatch
from package.MCCommandParser.parser_system import ParserResult, TokenCursor


def token(node, text, pos=0):
    return node._match_string(text, pos)


class MatchBaseTest(unittest.TestCase):
    def test_token_type_and_dimension_are_split(self):
        node = BaseMatch.Enum("Color:red;blue", "red", "blue")
        self.assertEqual(node.token_type, "Color")
        self.assertEqual(node.argument_dimension, ["red", "blue"])
        self.assertEqual(node._auto_complete(), {"red": "red", "blue": "blue"})

    def test_invalid_token_type_type(self):
        with self.assertRaises(TypeError):
            BaseMatch.Enum(1, "a")

    def test_add_leaves_rejects_non_match(self):
        node = BaseMatch.Enum("E", "a")
        with self.assertRaises(BaseMatch.Not_Match_Object):
            node.add_leaves("b")

    def test_add_leaves_returns_self_for_chaining(self):
        node = BaseMatch.Enum("E", "a")
        self.assertIs(node.add_leaves(BaseMatch.END_NODE), node)

    def test_version_and_handle_setters(self):
        node = BaseMatch.Enum("E", "a")
        self.assertIs(node.set_version(1, 19, 0, "min"), node)
        self.assertEqual(node.minimum_version, (1, 19, 0))
        node.set_version(1, 20, 0, "max")
        self.assertEqual(node.maximum_version, (1, 20, 0))
        self.assertIs(node.set_handle("PASS"), node)
        self.assertEqual(node.handle_tag, "PASS")

    def test_string_to_rematch_escapes_unicode(self):
        self.assertEqual(BaseMatch.string_to_rematch('"'), "\\u0022")
        self.assertEqual(BaseMatch.string_to_rematch("a"), "\\u0061")

    def test_end_node_accepts_end_of_string(self):
        self.assertEqual(token(BaseMatch.END_NODE, "", 0)["type"], "Command_End")

    def test_end_node_rejects_trailing_arguments(self):
        with self.assertRaises(BaseMatch.To_Many_Args):
            token(BaseMatch.END_NODE, " extra", 0)


class EnumCharKeywordTest(unittest.TestCase):
    def test_enum_accepts_member(self):
        node = BaseMatch.Enum("Mode", "add", "remove")
        self.assertEqual(token(node, "add"), {"type": "Mode", "token": "add", "start": 0, "end": 3})

    def test_enum_rejects_other_word(self):
        with self.assertRaises(BaseMatch.Not_Match):
            token(BaseMatch.Enum("Mode", "add", "remove"), "set")

    def test_enum_is_anchored_at_pointer(self):
        self.assertEqual(token(BaseMatch.Enum("Mode", "add"), "xx add", 3)["token"], "add")

    def test_char_matches_exact_single_character(self):
        node = BaseMatch.Char("Letter", "a")
        self.assertEqual(token(node, "a")["token"], "a")
        with self.assertRaises(BaseMatch.Not_Match):
            token(node, "b")

    def test_keyword_consumes_exact_text(self):
        node = BaseMatch.KeyWord("To", ":")
        self.assertEqual(token(node, ":")["token"], ":")
        with self.assertRaises(BaseMatch.Not_Match):
            token(node, "=")

    def test_keyword_auto_complete(self):
        self.assertEqual(BaseMatch.KeyWord("To", ":")._auto_complete(), {":": ""})

    def test_enum_auto_complete_without_dimensions(self):
        self.assertEqual(BaseMatch.Enum("E", "a", "b")._auto_complete(), {"a": "", "b": ""})


class IntFloatTest(unittest.TestCase):
    def test_int_parses_signed(self):
        self.assertEqual(token(BaseMatch.Int("I"), "-42")["token"], -42)
        self.assertEqual(token(BaseMatch.Int("I"), "0")["token"], 0)

    def test_int_does_not_accept_a_leading_plus(self):
        """现状：re_match 允许 '+'，但 re_test 只认 '-'，因此 '+42' 会抛 Not_Match。"""
        with self.assertRaises(BaseMatch.Not_Match):
            token(BaseMatch.Int("I"), "+42")

    def test_int_rejects_float(self):
        with self.assertRaises(BaseMatch.Not_Match):
            token(BaseMatch.Int("I"), "1.5")

    def test_int_range(self):
        node = BaseMatch.Int("I", min_value=0, max_value=10)
        self.assertEqual(token(node, "10")["token"], 10)

    def test_int_out_of_range_reports_not_match(self):
        with self.assertRaises(BaseMatch.Not_Match) as raised:
            token(BaseMatch.Int("I", min_value=0, max_value=10), "11")
        self.assertIn("范围", str(raised.exception))

    def test_int_unit_word(self):
        node = BaseMatch.Int("Time", "s", "t")
        result = token(node, "20s")
        self.assertEqual(result["token"], 20)
        self.assertEqual(result["end"], 3)
        with self.assertRaises(BaseMatch.Not_Match):
            token(node, "20x")

    def test_float_parses_decimals_and_integers(self):
        self.assertEqual(token(BaseMatch.Float("F"), "1.25")["token"], 1.25)
        self.assertEqual(token(BaseMatch.Float("F"), "3")["token"], 3)
        self.assertEqual(token(BaseMatch.Float("F"), "-0.5")["token"], -0.5)

    def test_float_rejects_trailing_dot_only(self):
        with self.assertRaises(BaseMatch.Not_Match):
            token(BaseMatch.Float("F"), ".")

    def test_float_range(self):
        node = BaseMatch.Float("F", min_value=0, max_value=1)
        self.assertEqual(token(node, "0.5")["token"], 0.5)
        with self.assertRaises(BaseMatch.Not_Match):
            token(node, "1.5")

    def test_int_and_float_auto_complete(self):
        self.assertEqual(BaseMatch.Int("I", "s")._auto_complete(), {"0s": ""})
        self.assertEqual(BaseMatch.Float("F")._auto_complete(), {"0": ""})


class AnyMatchTest(unittest.TestCase):
    def test_any_string_reads_until_terminator(self):
        node = BaseMatch.AnyString("ID")
        result = token(node, "minecraft:stone", 0)
        self.assertEqual(result["token"], "minecraft:stone")

    def test_any_string_requires_content(self):
        with self.assertRaises(BaseMatch.Not_Match):
            token(BaseMatch.AnyString("ID"), "")

    def test_any_msg_accepts_everything(self):
        node = BaseMatch.AnyMsg("Msg")
        self.assertEqual(token(node, "hello world !@#")["token"], "hello world !@#")
        self.assertEqual(token(node, "")["token"], "")


class SpecialMatchTest(unittest.TestCase):
    def test_be_string_rejects_number(self):
        node = SpecialMatch.BE_String("Name")
        self.assertEqual(token(node, "Steve")["token"], "Steve")
        with self.assertRaises(SpecialMatch.Illegal_Match):
            token(node, "123")

    def test_be_quotation_string(self):
        node = SpecialMatch.BE_Quotation_String("Name")
        self.assertEqual(token(node, '"Steve"')["token"], '"Steve"')
        with self.assertRaises(SpecialMatch.Illegal_Match):
            token(node, "Steve")

    def test_relative_offset_float(self):
        node = SpecialMatch.Relative_Offset_Float("Pos")
        self.assertEqual(token(node, "~")["token"], "~")
        self.assertEqual(token(node, "~1.5")["token"], "~1.5")
        self.assertEqual(token(node, "~-2")["token"], "~-2")
        with self.assertRaises(SpecialMatch.Illegal_Match):
            token(node, "1")

    def test_local_offset_float(self):
        node = SpecialMatch.Local_Offset_Float("Pos")
        self.assertEqual(token(node, "^")["token"], "^")
        self.assertEqual(token(node, "^1.5")["token"], "^1.5")
        with self.assertRaises(SpecialMatch.Illegal_Match):
            token(node, "~")

    def test_be_range_int_does_not_consume_dot(self):
        node = SpecialMatch.BE_Range_Int("Range")
        self.assertEqual(token(node, "12..20")["end"], 2)

    def test_command_root_rejects_non_match(self):
        with self.assertRaises(BaseMatch.Not_Match_Object):
            SpecialMatch.Command_Root().add_leaves("bad")


class TokenCursorTest(unittest.TestCase):
    def setUp(self):
        self.tokens = [
            {"type": "Command", "token": "say", "start": 0, "end": 3},
            {"type": "Msg", "token": "hi", "start": 4, "end": 6},
        ]
        self.cursor = TokenCursor(self.tokens)

    def test_initial_state(self):
        self.assertEqual(self.cursor.tell(), 0)
        self.assertFalse(self.cursor.is_end())
        self.assertTrue(self.cursor.is_not_end())
        self.assertIs(self.cursor.peek(), self.tokens[0])

    def test_advance_and_peek(self):
        self.assertIs(self.cursor.advance(), self.tokens[0])
        self.assertIs(self.cursor.peek(), self.tokens[1])
        self.assertIs(self.cursor.advance(), self.tokens[1])
        self.assertIsNone(self.cursor.advance())
        self.assertTrue(self.cursor.is_end())

    def test_seek_absolute_relative_and_end(self):
        self.assertEqual(self.cursor.seek(1), 1)
        self.assertEqual(self.cursor.seek(-1, 1), 0)
        self.assertEqual(self.cursor.seek(-1, 2), 1)
        self.assertEqual(self.cursor.seek(99), 2)
        self.assertEqual(self.cursor.seek(-99), 0)

    def test_seek_invalid_whence(self):
        with self.assertRaises(ValueError):
            self.cursor.seek(0, 3)

    def test_expect_consumes_only_matching_type(self):
        self.assertIsNone(self.cursor.expect("Msg"))
        self.assertEqual(self.cursor.tell(), 0)
        self.assertIs(self.cursor.expect("Command"), self.tokens[0])
        self.assertEqual(self.cursor.tell(), 1)

    def test_matches_accepts_one_of_many_types(self):
        self.assertIs(self.cursor.matches("Msg", "Command"), self.tokens[0])
        self.assertIs(self.cursor.matches("Msg"), self.tokens[1])
        self.assertIsNone(self.cursor.matches("Msg"))
        self.assertEqual(self.cursor.tell(), 2)


class ParserResultTest(unittest.TestCase):
    def test_success_depends_on_error(self):
        good = ParserResult("say hi", None, [], None, [], [], (1, 0, 0))
        bad = ParserResult("say", None, [], BaseMatch.Not_Match("x"), [], [], (1, 0, 0))
        self.assertTrue(good.success)
        self.assertFalse(bad.success)
        self.assertIn("ParserResult", repr(good))

    def test_create_cursor_points_at_tokens(self):
        result = ParserResult("cmd", None, [{"type": "Command", "token": "x", "start": 0, "end": 1}],
                              None, [], [], (1, 0, 0))
        cursor = result.create_cursor()
        self.assertEqual(cursor.peek()["token"], "x")

    def test_get_auto_complete_merges_nodes(self):
        class Node:
            def __init__(self, data):
                self.data = data

            def _auto_complete(self):
                return self.data

        result = ParserResult("c", None, [], None, [], [Node({"a": "A"}), Node({"b": "B"})], (1, 0, 0))
        self.assertEqual(result.get_auto_complete(), {"a": "A", "b": "B"})


class JsonTokenizerTest(unittest.TestCase):
    def test_object_tokens(self):
        tokens = []
        JsonPaser.json_tokenizer(tokens, '{"a":1,"b":[true,null,"x"]}', 0)
        types = [item["type"] for item in tokens]
        self.assertEqual(types[0], "Json_Start")
        self.assertEqual(types[-1], "All_Json_End")
        self.assertIn("Key", types)
        self.assertIn("Value", types)
        self.assertIn("List_Start", types)
        self.assertEqual(tokens[-1]["end"], len('{"a":1,"b":[true,null,"x"]}'))

    def test_nested_object_and_list(self):
        tokens = []
        text = '{"nested":{"x":[1,2,3]}}'
        JsonPaser.json_tokenizer(tokens, text, 0)
        values = [item["token"] for item in tokens if item["type"] == "Value"]
        self.assertEqual(values, [1, 2, 3])
        self.assertEqual(tokens[-1]["type"], "All_Json_End")

    def test_unclosed_object_is_rejected(self):
        tokens = []
        with self.assertRaises(Exception):
            JsonPaser.json_tokenizer(tokens, '{"a":1', 0)

    def test_non_json_text_is_rejected(self):
        tokens = []
        with self.assertRaises(Exception):
            JsonPaser.json_tokenizer(tokens, "not json", 0)


if __name__ == "__main__":
    unittest.main()
