"""命令题库（main_window.commandQB）：拆行、判题上下文、题目与默认题库。

题库用 challenge 模式 + 内存维度启动真实模拟器，不读写磁盘，也不启动 tick 线程，
正好可以当作“命令行为”的集成测试入口。
"""

import unittest

import support  # noqa: F401
from main_source.main_window import commandQB


class SplitCommandsTest(unittest.TestCase):
    def test_blank_and_comments(self):
        script = "\n# comment\n  \nsetblock 0 0 0 stone\n# tail\n"
        self.assertEqual(commandQB.split_commands(script), ["setblock 0 0 0 stone"])

    def test_leading_slash_is_removed(self):
        self.assertEqual(commandQB.split_commands("/say hi\n//say bye"),
                         ["say hi", "say bye"])

    def test_none_and_empty(self):
        self.assertEqual(commandQB.split_commands(None), [])
        self.assertEqual(commandQB.split_commands(""), [])

    def test_inline_hash_is_not_a_comment(self):
        self.assertEqual(commandQB.split_commands("say a # b"), ["say a # b"])


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.session = commandQB.SimulatorSession()

    def tearDown(self):
        self.session.close()

    def test_session_has_players_and_dimension(self):
        self.assertEqual(len(self.session.players), 5)
        self.assertIsNotNone(self.session.dimension)
        self.assertIsNotNone(self.session.player)
        self.assertEqual(self.session.version, (26, 50, 0))

    def test_run_script_stops_after_failure(self):
        context = commandQB.ValidationContext(self.session, "x")
        results = self.session.run_script("say hi\nnot_a_command\nsay bye", context)
        self.assertEqual(len(results), 2)
        self.assertFalse(commandQB.result_success(results[-1]))

    def test_load_chunk_is_safe(self):
        self.session.load_chunk(0, 0)
        self.session.load_chunk(999999, 999999)

    def test_close_is_safe(self):
        self.session.close()
        self.session.close()


class ValidationContextTest(unittest.TestCase):
    def setUp(self):
        self.session = commandQB.SimulatorSession()
        self.context = commandQB.ValidationContext(self.session, "")
        self.session.run_script(
            "scoreboard objectives add kills dummy\n"
            "scoreboard players set @s kills 4\n"
            "tag @s add hero\n"
            "give @s diamond 3\n"
            "setblock 0 0 0 stone\n"
            "summon zombie 2 0 2",
            self.context,
        )

    def tearDown(self):
        self.session.close()

    def test_block(self):
        self.assertEqual(self.context.block(0, 0, 0), "minecraft:stone")
        self.assertEqual(self.context.block(10, 100, 10), "minecraft:air")

    def test_block_object(self):
        block = self.context.block_object(0, 0, 0)
        self.assertIsNotNone(block)
        self.assertEqual(block.Permutation.name, "minecraft:stone")

    def test_objectives_and_score(self):
        self.assertIn("kills", self.context.objectives())
        self.assertIsNotNone(self.context.objective("kills"))
        self.assertEqual(self.context.score("kills", "@s"), 4)
        self.assertIsNone(self.context.score("missing", "@s"))

    def test_entities_and_entity_count(self):
        self.assertGreaterEqual(len(self.context.entities("@e")), 1)
        self.assertGreaterEqual(self.context.entity_count("minecraft:zombie"), 1)
        self.assertEqual(len(self.context.entities("@a")), 5)
        self.assertEqual(len(self.context.entities("@e[type=minecraft:zombie]")), 1)

    def test_tags(self):
        self.assertTrue(self.context.has_tag("hero", "@s"))
        self.assertFalse(self.context.has_tag("missing", "@s"))

    def test_item_count(self):
        self.assertGreaterEqual(self.context.item_count("minecraft:diamond", "@s"), 3)
        self.assertEqual(self.context.item_count("minecraft:coal", "@s"), 0)

    def test_output_and_last_result(self):
        self.assertTrue(self.context.output())
        self.assertIsNotNone(self.context.last_result)

    def test_run_extra_command(self):
        result = self.context.run("testfor @e[type=minecraft:zombie]")
        self.assertTrue(commandQB.result_success(result))


class QuestionTest(unittest.TestCase):
    def test_correct_answer(self):
        question = commandQB.Question(
            "放石头",
            expected="setblock 0 0 0 stone",
            checker=lambda ctx: ctx.block(0, 0, 0) == "minecraft:stone",
        )
        ok, message = question.check("setblock 0 0 0 stone")
        self.assertTrue(ok, message)
        self.assertEqual(message, "回答正确")

    def test_empty_answer(self):
        question = commandQB.Question("空")
        ok, message = question.check("")
        self.assertFalse(ok)
        self.assertIn("没有可执行", message)

    def test_invalid_command(self):
        question = commandQB.Question(
            "错命令", expected="setblock 0 0 0 stone",
            checker=lambda ctx: True,
        )
        ok, message = question.check("not_a_command")
        self.assertFalse(ok)
        self.assertIn("命令执行失败", message)

    def test_expected_mismatch_without_checker(self):
        question = commandQB.Question("比对", expected="say a")
        ok, message = question.check("say b")
        self.assertFalse(ok)
        self.assertIn("不一致", message)

    def test_checker_false_returns_message(self):
        question = commandQB.Question("判题", checker=lambda ctx: (False, "再试试"))
        ok, message = question.check("say hi")
        self.assertFalse(ok)
        self.assertEqual(message, "再试试")

    def test_checker_exception_is_reported(self):
        question = commandQB.Question("异常", checker=lambda ctx: 1 / 0)
        ok, message = question.check("say hi")
        self.assertFalse(ok)
        self.assertIn("判题函数异常", message)

    def test_setup_string(self):
        question = commandQB.Question(
            "初始化", setup="scoreboard objectives add kills dummy",
            checker=lambda ctx: ctx.objective("kills") is not None,
        )
        ok, message = question.check("say hi")
        self.assertTrue(ok, message)

    def test_setup_failure(self):
        question = commandQB.Question("坏初始化", setup="not_a_command")
        ok, message = question.check("say hi")
        self.assertFalse(ok)
        self.assertIn("题目初始化失败", message)

    def test_setup_callable(self):
        def setup(context):
            context.run("scoreboard objectives add kills dummy")

        question = commandQB.Question(
            "初始化函数", setup=setup,
            checker=lambda ctx: ctx.objective("kills") is not None,
        )
        ok, message = question.check("say hi")
        self.assertTrue(ok, message)


class QuestionBankTest(unittest.TestCase):
    def test_register_and_iterate(self):
        bank = commandQB.QuestionBank()
        question = bank.register("题目", expected="say hi", category="基础")
        self.assertEqual(len(bank), 1)
        self.assertIs(bank[0], question)
        self.assertEqual(list(bank), [question])
        self.assertEqual(bank.categories(), ["基础"])

    def test_register_many(self):
        bank = commandQB.QuestionBank()
        bank.register_many([
            {"text": "a", "category": "A"},
            {"text": "b", "category": "B"},
        ])
        self.assertEqual(len(bank), 2)
        self.assertEqual(bank.categories(), ["A", "B"])

    def test_clear(self):
        bank = commandQB.QuestionBank()
        bank.register("题目")
        bank.clear()
        self.assertEqual(len(bank), 0)
        self.assertEqual(bank.categories(), [])


class DefaultBankTest(unittest.TestCase):
    def test_bank_is_not_empty(self):
        bank = commandQB.get_default_bank()
        self.assertGreater(len(bank), 0)
        self.assertIn("基础", bank.categories())

    def test_default_bank_is_singleton(self):
        self.assertIs(commandQB.get_default_bank(), commandQB.get_default_bank())

    def test_every_expected_answer_passes(self):
        bank = commandQB.build_default_bank()
        for question in bank:
            with self.subTest(question=question.text):
                ok, message = question.check(question.expected)
                self.assertTrue(ok, message)

    def test_wrong_answer_does_not_pass(self):
        bank = commandQB.build_default_bank()
        for question in bank:
            with self.subTest(question=question.text):
                ok, _ = question.check("say definitely wrong")
                self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
