"""命令编译层：compile() 的三种返回类型与错误定位。

编辑器给错误画红线靠的就是 CompileError 里的 start_index / end_index，
所以这里除了断言“报不报错”，还要断言“指向哪里”。
"""

import unittest

import support  # noqa: F401  触发原生扩展打桩

VERSION = (26, 50, 0)


class CompileResultTypeTest(unittest.TestCase):
    def setUp(self):
        from support import Game
        self.game = Game()

    def compile(self, command):
        return self.game.sim.CommandManager.compile(command, VERSION)

    def test_valid_command_returns_a_callable(self):
        compiled = self.compile("setblock 0 100 0 stone")
        self.assertTrue(callable(compiled))

    def test_syntax_error_returns_parser_result(self):
        from package.MCCommandParser import ParserResult

        result = self.compile("setblock 0 0")
        self.assertIsInstance(result, ParserResult)
        self.assertFalse(result.success)

    def test_semantic_error_returns_compile_error(self):
        from main_source.bedrock_edition.CommandClass import CompileError

        result = self.compile("setblock 0 100 0 not_a_block")
        self.assertIsInstance(result, CompileError)

    def test_compile_error_exposes_message_and_parser_result(self):
        result = self.compile("setblock 0 100 0 not_a_block")
        self.assertIn("not_a_block", result.message)
        self.assertIsNotNone(result.parser_result)


class CompileErrorPositionTest(unittest.TestCase):
    """错误位置必须是合法下标：编辑器会用 tokens[start_index] 去取坐标。"""

    def setUp(self):
        from support import Game
        self.game = Game()

    def compile(self, command):
        return self.game.sim.CommandManager.compile(command, VERSION)

    def assert_points_at(self, command, expected_text):
        result = self.compile(command)
        tokens = result.parser_result.tokens
        self.assertLess(result.start_index, len(tokens),
                        f"start_index={result.start_index} 越界（共 {len(tokens)} 个 token）")
        token = tokens[result.start_index]["token"]
        self.assertEqual(token, expected_text)
        return result

    def test_unknown_item_points_at_the_item_token(self):
        self.assert_points_at("give @s not_an_item 1", "not_an_item")

    def test_unknown_block_points_at_the_block_token(self):
        """方块 ID 不合法时，start_index 必须指向方块 token 本身。

        回归点：compiler.py 里 Block_Compiler 会先消费方块 ID（以及可能的
        方块状态/数据值），位置必须在调用它之前记下来，否则会指向下一个
        token；方块 ID 是最后一个 token 时还会直接越界。
        """
        self.assert_points_at("setblock 0 100 0 not_a_block", "not_a_block")

    def test_message_is_still_correct_for_block_errors(self):
        """位置修正后，消息本身不能被改坏。"""
        result = self.compile("setblock 0 100 0 not_a_block")
        self.assertIn("不存在的方块 ID", result.message)


class CompileMatchesExecutionTest(unittest.TestCase):
    """编译成功 == 执行时不会再报语法/语义错误。"""

    def setUp(self):
        from support import Game
        self.game = Game()
        self.game.load_chunk((0, 100, 0))

    def test_compiled_command_can_be_called(self):
        from main_source.bedrock_edition.CommandClass import CommandContext

        compiled = self.game.sim.CommandManager.compile("setblock 2 100 2 quartz_block", VERSION)
        self.assertTrue(callable(compiled))
        context = CommandContext("Server", self.game.dimension(), [0, 0, 0], [0, 0])
        result = compiled(context, self.game.sim)
        self.assertTrue(result.success)
        self.assertEqual(self.game.block_id((2, 100, 2)), "minecraft:quartz_block")

    def test_compiling_twice_is_stable(self):
        first = self.game.sim.CommandManager.compile("setblock 3 100 3 stone", VERSION)
        second = self.game.sim.CommandManager.compile("setblock 3 100 3 stone", VERSION)
        self.assertTrue(callable(first) and callable(second))


if __name__ == "__main__":
    unittest.main()
