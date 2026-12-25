"""解析器（package.MCCommandParser）的行为契约。

这一层不依赖世界，纯字符串进、token 出，是最适合先固定下来的部分。
"""

import unittest

import support  # noqa: F401  触发原生扩展打桩
import package.MCCommandParser as P

VERSION = (26, 50, 0)


def parse(command: str):
    return P.Start_Tokenizer_V2(command, VERSION)


def tokens(command: str):
    return [(t["type"], t["token"]) for t in parse(command).tokens]


class ValidCommandTest(unittest.TestCase):
    def test_setblock_tokens(self):
        self.assertEqual(
            tokens("setblock 0 0 0 stone"),
            [
                ("Command", "setblock"),
                ("Absolute_Pos", 0),
                ("Absolute_Pos", 0),
                ("Absolute_Pos", 0),
                ("Block_ID", "stone"),
            ],
        )

    def test_command_name_is_first_token(self):
        for command, name in (
            ("say hi", "say"),
            ("fill 0 0 0 1 1 1 stone", "fill"),
            ("scoreboard objectives add test dummy", "scoreboard"),
        ):
            self.assertEqual(tokens(command)[0], ("Command", name))

    def test_namespaced_block_id_is_kept_verbatim(self):
        result = parse("setblock 0 0 0 minecraft:stone")
        self.assertTrue(result.success)
        self.assertIn(("Block_ID", "minecraft:stone"), tokens("setblock 0 0 0 minecraft:stone"))

    def test_selector_token(self):
        self.assertEqual(tokens("tp @s ~ ~1 ~")[1], ("Selector", "@s"))

    def test_selector_arguments_are_tokenized_apart(self):
        """带参数的选择器不是单个 token，而是被拆成 选择器 / 参数名 / 比较符 / 值。"""
        parsed = tokens("tp @a[type=zombie] 0 0 0")
        self.assertEqual(parsed[1], ("Selector", "@a"))
        self.assertIn(("Selector_Argument", "type"), parsed)
        self.assertIn(("Value", "zombie"), parsed)

    def test_execute_nests_a_command_token(self):
        parsed = tokens("execute as @a run say hi")
        self.assertEqual(parsed[1], ("Sub_Command", "as"))
        self.assertEqual(parsed[3], ("Sub_Command", "run"))
        self.assertIn(("Command", "say"), parsed)


class PositionTypeTest(unittest.TestCase):
    """三种坐标必须被区分开——编译器靠 token 类型决定怎么解释。"""

    def test_absolute_relative_local_are_distinguished(self):
        self.assertEqual(tokens("setblock 1 2 3 stone")[1:4],
                         [("Absolute_Pos", 1), ("Absolute_Pos", 2), ("Absolute_Pos", 3)])
        self.assertEqual(tokens("setblock ~ ~1 ~ stone")[1:4],
                         [("Relative_Pos", "~"), ("Relative_Pos", "~1"), ("Relative_Pos", "~")])
        self.assertEqual(tokens("setblock ^ ^ ^ stone")[1:4],
                         [("Local_Pos", "~") if False else ("Local_Pos", "^")] * 3)

    def test_float_absolute_position(self):
        self.assertEqual(tokens("setblock 1.5 2.25 3.0 stone")[1:4],
                         [("Absolute_Pos", 1.5), ("Absolute_Pos", 2.25), ("Absolute_Pos", 3.0)])


class InvalidCommandTest(unittest.TestCase):
    def test_missing_argument_is_incomplete_not_ok(self):
        result = parse("setblock 0 0 0")
        self.assertFalse(result.success)
        self.assertIsNotNone(result.error)
        # 不完整时给出候选节点，编辑器靠它做补全
        self.assertTrue(result.possible_nodes)

    def test_unknown_command_has_no_tokens(self):
        result = parse("notacommand 1 2")
        self.assertFalse(result.success)
        self.assertEqual(result.tokens, [])

    def test_command_without_required_argument_fails(self):
        for command in ("tp", "setblock", "fill"):
            self.assertFalse(parse(command).success, command)

    def test_say_without_message_is_accepted(self):
        """`/say` 单独一条在解析层是合法的（消息可空），真正的空消息在编译层才处理。"""
        self.assertTrue(parse("say").success)


class WhitespaceTest(unittest.TestCase):
    def test_leading_slash_is_ignored(self):
        self.assertTrue(parse("/setblock 0 0 0 stone").success)

    def test_extra_spaces_are_ignored(self):
        self.assertEqual(tokens("  setblock   0 0 0   stone  "), tokens("setblock 0 0 0 stone"))

    def test_empty_command_is_rejected(self):
        self.assertFalse(parse("").success)


class LegacyApiContractTest(unittest.TestCase):
    """旧入口 Start_Tokenizer 的返回类型是 list | tuple，两者行为不同。

    这里显式把现状锁住：一旦有人统一了 API，这组测试会先红，提醒去更新调用方。
    """

    def test_success_returns_list_of_tokens(self):
        result = P.Start_Tokenizer("setblock 0 0 0 stone", VERSION)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 5)

    def test_failure_returns_three_tuple(self):
        result = P.Start_Tokenizer("setblock 0 0 0", VERSION)
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 3)
        message, error, autocomplete = result
        self.assertIsInstance(message, str)
        self.assertIsInstance(error, Exception)


if __name__ == "__main__":
    unittest.main()
