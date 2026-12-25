"""记分板与选择器。

记分板直接读 ``MinecraftWorld.Scoreboard`` 的对象，避免依赖回复文本；
选择器则通过“命令作用到谁身上”来验证（例如谁被传送了）。
"""

import unittest

from support import GameCase

Y = 100


class ScoreboardObjectiveTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)
        self.board = self.game.sim.MinecraftWorld.Scoreboard

    def test_add_objective(self):
        self.run_ok("scoreboard objectives add kills dummy", executor=self.player)
        objective = self.board.get_objective("kills")
        self.assertIsNotNone(objective)
        self.assertEqual(objective.Identifier, "kills")

    def test_duplicate_objective_fails(self):
        self.run_ok("scoreboard objectives add kills dummy", executor=self.player)
        self.assertFalse(self.game.outcome("scoreboard objectives add kills dummy", executor=self.player).ok)

    def test_remove_objective(self):
        self.run_ok("scoreboard objectives add kills dummy", executor=self.player)
        self.run_ok("scoreboard objectives remove kills", executor=self.player)
        self.assertIsNone(self.board.get_objective("kills"))

    def test_setdisplay_sidebar(self):
        self.run_ok("scoreboard objectives add kills dummy", executor=self.player)
        self.run_ok("scoreboard objectives setdisplay sidebar kills", executor=self.player)
        # 管理器没有公开的 getter，只能读私有字段；顺手记一笔：这里缺一个 display 查询接口
        shown = self.board._ScoreboardManager__DisplaySidebar
        self.assertEqual(shown, "kills")

    def test_invalid_criteria_fails(self):
        self.assertFalse(self.game.outcome("scoreboard objectives add bad not_a_criteria", executor=self.player).ok)


class ScoreboardPlayerTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)
        self.board = self.game.sim.MinecraftWorld.Scoreboard
        self.run_ok("scoreboard objectives add kills dummy", executor=self.player)
        self.objective = self.board.get_objective("kills")

    def score(self, entity=None):
        """get_score 只接受 ScoreboardIdentity，不接受实体本身。"""
        return self.objective.get_score((entity or self.player).ScoreboardIdentity)

    def test_set(self):
        self.run_ok("scoreboard players set @s kills 5", executor=self.player)
        self.assertEqual(self.score(), 5)

    def test_add(self):
        self.run_ok("scoreboard players set @s kills 5", executor=self.player)
        self.run_ok("scoreboard players add @s kills 3", executor=self.player)
        self.assertEqual(self.score(), 8)

    def test_remove(self):
        self.run_ok("scoreboard players set @s kills 5", executor=self.player)
        self.run_ok("scoreboard players remove @s kills 2", executor=self.player)
        self.assertEqual(self.score(), 3)

    def test_negative_scores_are_allowed(self):
        self.run_ok("scoreboard players set @s kills -4", executor=self.player)
        self.assertEqual(self.score(), -4)

    def test_reset_clears_the_participant(self):
        self.run_ok("scoreboard players set @s kills 5", executor=self.player)
        self.run_ok("scoreboard players reset @s kills", executor=self.player)
        self.assertIn(self.score(), (0, None))

    def test_scores_are_per_player(self):
        other = self.game.player(1)
        self.run_ok("scoreboard players set @s kills 5", executor=self.player)
        self.run_ok("scoreboard players set @s kills 9", executor=other)
        self.assertEqual(self.objective.get_score(self.player.ScoreboardIdentity), 5)
        self.assertEqual(self.objective.get_score(other.ScoreboardIdentity), 9)

    def test_unknown_objective_fails(self):
        self.assertFalse(self.game.outcome("scoreboard players set @s nope 1", executor=self.player).ok)


class SelectorTest(GameCase):
    def setUp(self):
        super().setUp()
        self.game.load_chunk((0, 0))

    def test_self_selector_targets_executor_only(self):
        player = self.game.player(0)
        self.run_ok(f"tp @s 1 {Y} 1", executor=player)
        self.assertEqual(list(player.Pos), [1.5, float(Y), 1.5])
        for other in self.game.players[1:]:
            self.assertNotEqual(list(other.Pos), [1.5, float(Y), 1.5])

    def test_all_players_selector(self):
        self.run_ok(f"tp @a 2 {Y} 2")
        for player in self.game.players:
            self.assertEqual(list(player.Pos), [2.5, float(Y), 2.5])

    def test_nearest_player_selector(self):
        # 所有人先站到同一处，再把 Player0 挪远，@p 就不该是它
        self.run_ok(f"tp @a 0 {Y} 0")
        self.run_ok("tp Player0 50 100 50")
        self.run_ok(f"tp @p 3 {Y} 3", executor=self.game.player(1))
        self.assertEqual(list(self.game.player(0).Pos), [50.5, 100.0, 50.5])

    def test_type_filter_matches_nothing_without_entities(self):
        outcome = self.game.outcome(f"tp @e[type=zombie] 0 {Y} 0")
        self.assertFalse(outcome.ok)  # 世界里还没有僵尸

    def test_type_filter_matches_summoned_entity(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.run_ok(f"tp @e[type=zombie] 6 {Y} 6")
        zombies = [e for e in self.game.dimension().EntityCache if getattr(e, "Identifier", "") == "minecraft:zombie"]
        self.assertTrue(zombies)
        self.assertEqual(list(zombies[0].Pos)[:1], [6.5])

    def test_unknown_selector_argument_is_rejected(self):
        self.assertFalse(self.game.outcome("tp @a[not_a_filter=1] 0 0 0").ok)


if __name__ == "__main__":
    unittest.main()
