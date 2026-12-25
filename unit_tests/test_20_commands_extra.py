"""命令语义补全：execute / fill 模式 / clone 模式 / 时间 / 天气 / 规则 / 附魔 / 经验 / rawtext。

已有的 test_02/03/04/07 覆盖了基础命令；这里专门补“模式参数”和“执行上下文”
这类最容易在重构中悄悄坏掉的分支。
"""

import unittest

from support import GameCase

Y = 100


def load_area(game, radius=1):
    for cx in range(-radius, radius + 1):
        for cz in range(-radius, radius + 1):
            game.load_chunk((cx * 16, 0, cz * 16))


class ExecuteTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)
        self.player = self.game.player(0)

    def test_positioned_changes_execution_position(self):
        self.run_ok("execute positioned 10 100 10 run setblock ~ ~ ~ glass")
        self.assertEqual(self.block_id((10, Y, 10)), "minecraft:glass")

    def test_at_uses_entity_position(self):
        self.run_ok("tp @s 4 100 4", executor=self.player)
        self.run_ok("execute at @s run setblock ~ ~ ~ gold_block", executor=self.player)
        self.assertEqual(self.block_id((4, Y, 4)), "minecraft:gold_block")

    def test_as_changes_executor(self):
        self.run_ok("execute as @a run tag @s add marked")
        for player in self.game.players:
            self.assertIn("marked", player.Tags)

    def test_if_block_guard(self):
        self.run_ok("setblock 1 100 1 stone")
        self.run_ok("execute if block 1 100 1 stone run setblock 2 100 2 gold_block")
        self.assertEqual(self.block_id((2, Y, 2)), "minecraft:gold_block")

    def test_if_block_guard_fails(self):
        self.run_fail("execute if block 1 100 1 stone run setblock 2 100 2 gold_block")
        self.assertEqual(self.block_id((2, Y, 2)), "minecraft:air")

    def test_unless_block_guard(self):
        self.run_ok("execute unless block 1 100 1 stone run setblock 3 100 3 glass")
        self.assertEqual(self.block_id((3, Y, 3)), "minecraft:glass")

    def test_chained_conditions(self):
        self.run_ok("execute positioned 5 100 5 if block 5 100 5 air run setblock 5 100 5 stone")
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:stone")


class FillModesTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)

    def test_keep_mode_does_not_overwrite(self):
        self.run_ok(f"fill 0 {Y} 0 1 {Y} 1 stone")
        # keep 模式下没有可填充的空气，count=0，命令按“未改变任何方块”返回失败。
        self.run_fail(f"fill 0 {Y} 0 1 {Y} 1 glass keep")
        self.assertEqual(self.block_id((0, Y, 0)), "minecraft:stone")

    def test_hollow_mode_leaves_air_inside(self):
        self.run_ok(f"fill 0 {Y} 0 2 {Y + 2} 2 stone hollow")
        self.assertEqual(self.block_id((0, Y, 0)), "minecraft:stone")
        self.assertEqual(self.block_id((1, Y + 1, 1)), "minecraft:air")

    def test_outline_mode_leaves_air_inside(self):
        self.run_ok(f"fill 5 {Y} 5 7 {Y + 2} 7 glass outline")
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:glass")
        self.assertEqual(self.block_id((6, Y + 1, 6)), "minecraft:air")

    def test_replace_only_matching_block(self):
        self.run_ok(f"fill 10 {Y} 10 11 {Y} 11 dirt")
        self.run_ok("setblock 10 100 10 stone")
        self.run_ok(f"fill 10 {Y} 10 11 {Y} 11 gold_block replace dirt")
        self.assertEqual(self.block_id((10, Y, 10)), "minecraft:stone")
        self.assertEqual(self.block_id((11, Y, 11)), "minecraft:gold_block")

    def test_volume_limit(self):
        self.run_fail(f"fill 0 {Y} 0 40 {Y + 20} 40 stone")


class CloneModesTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game, radius=2)

    def test_replace_is_default(self):
        self.run_ok(f"fill 0 {Y} 0 1 {Y} 1 stone")
        self.run_ok(f"clone 0 {Y} 0 1 {Y} 1 5 {Y} 5")
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:stone")
        self.assertEqual(self.block_id((6, Y, 6)), "minecraft:stone")

    def test_masked_skips_air(self):
        self.run_ok(f"setblock 0 {Y} 0 stone")
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 glass")
        self.run_ok(f"clone 0 {Y} 0 1 {Y} 1 5 {Y} 5 masked")
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:stone")
        self.assertEqual(self.block_id((6, Y, 6)), "minecraft:glass")

    def test_filtered_only_matches_block(self):
        self.run_ok(f"setblock 0 {Y} 0 stone")
        self.run_ok(f"setblock 1 {Y} 0 glass")
        self.run_ok(f"clone 0 {Y} 0 1 {Y} 0 10 {Y} 10 filtered normal stone")
        self.assertEqual(self.block_id((10, Y, 10)), "minecraft:stone")
        self.assertEqual(self.block_id((11, Y, 10)), "minecraft:air")

    def test_move_clears_source(self):
        self.run_ok(f"setblock 0 {Y} 0 stone")
        self.run_ok(f"clone 0 {Y} 0 0 {Y} 0 8 {Y} 8 replace move")
        self.assertEqual(self.block_id((8, Y, 8)), "minecraft:stone")
        self.assertEqual(self.block_id((0, Y, 0)), "minecraft:air")

    def test_overlap_is_rejected_in_normal_mode(self):
        self.run_ok(f"fill 0 {Y} 0 2 {Y} 2 stone")
        self.run_fail(f"clone 0 {Y} 0 2 {Y} 2 1 {Y} 1")

    def test_overlap_is_allowed_in_force_mode(self):
        self.run_ok(f"fill 0 {Y} 0 2 {Y} 2 stone")
        self.run_ok(f"clone 0 {Y} 0 2 {Y} 2 1 {Y} 1 replace force")


class TimeWeatherTest(GameCase):
    def setUp(self):
        super().setUp()
        self.timer = self.game.dimension().Timer

    def test_time_set_day(self):
        self.run_ok("time set day")
        self.assertEqual(int(self.timer.get_time_of_day()), 1000)

    def test_time_set_night(self):
        self.run_ok("time set night")
        self.assertEqual(int(self.timer.get_time_of_day()), 13000)

    def test_time_add(self):
        self.run_ok("time set day")
        self.run_ok("time add 1000")
        self.assertEqual(int(self.timer.get_time_of_day()), 2000)

    def test_time_query(self):
        self.run_ok("time set day")
        outcome = self.game.outcome("time query daytime")
        self.assertTrue(outcome.ok)
        self.assertIn("1000", outcome.output)

    def test_time_pause_and_resume(self):
        self.run_ok("time pause")
        self.assertTrue(self.timer.Paused)
        self.run_ok("time resume")
        self.assertFalse(self.timer.Paused)

    def test_time_of_daylight(self):
        self.run_ok("time of daylight set day")
        self.assertEqual(int(self.timer.get_time_of_day()), 1000)

    def test_weather(self):
        world = self.game.sim.MinecraftWorld
        self.run_ok("weather rain")
        self.assertEqual(world.WeatherType, "rain")
        self.run_ok("weather thunder")
        self.assertEqual(world.WeatherType, "thunder")
        self.run_ok("weather clear")
        self.assertEqual(world.WeatherType, "clear")

    def test_weather_invalid(self):
        self.assertFalse(self.game.outcome("weather snow").ok)


class GameRuleTest(GameCase):
    def setUp(self):
        super().setUp()
        self.rules = self.game.sim.MinecraftWorld.GameRule

    def test_set_boolean(self):
        self.run_ok("gamerule commandblocksenabled false")
        self.assertFalse(self.rules.commandblocksenabled)

    def test_set_int(self):
        self.run_ok("gamerule spawnradius 12")
        self.assertEqual(self.rules.spawnradius, 12)

    def test_query(self):
        outcome = self.game.outcome("gamerule spawnradius")
        self.assertTrue(outcome.ok)
        self.assertIn("5", outcome.output)

    def test_unknown_rule_fails(self):
        self.assertFalse(self.game.outcome("gamerule not_a_rule true").ok)

    def test_invalid_value_fails(self):
        self.assertFalse(self.game.outcome("gamerule spawnradius not_an_int").ok)
        self.assertFalse(self.game.outcome("gamerule spawnradius -1").ok)


class EnchantExperienceTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_enchant_main_hand(self):
        self.run_ok("give @s wooden_sword 1", executor=self.player)
        self.run_ok("enchant @s sharpness 1", executor=self.player)
        sword = self.player.HotBar.Items[self.player.SelectedSlotIndex]
        self.assertIsNotNone(sword)

    def test_enchant_unknown_fails(self):
        self.run_ok("give @s wooden_sword 1", executor=self.player)
        self.assertFalse(self.game.outcome("enchant @s not_an_enchant 1", executor=self.player).ok)

    def test_enchant_without_item_fails(self):
        self.assertFalse(self.game.outcome("enchant @s sharpness 1", executor=self.player).ok)

    def test_xp_adds_levels(self):
        self.run_ok("xp 5L @s", executor=self.player)
        self.assertGreaterEqual(int(self.player.LevelInfo.Level), 5)


class RawTextTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_tellraw_text(self):
        outcome = self.game.outcome('tellraw @a {"rawtext":[{"text":"hello"}]}')
        self.assertTrue(outcome.ok)
        self.assertIn("hello", outcome.output)

    def test_tellraw_selector(self):
        outcome = self.game.outcome('tellraw @a {"rawtext":[{"selector":"@s"}]}')
        self.assertTrue(outcome.ok)

    def test_tellraw_invalid_json_fails(self):
        self.assertFalse(self.game.outcome('tellraw @a {"rawtext":').ok)

    def test_titleraw(self):
        self.assertTrue(self.game.outcome('titleraw @a title {"rawtext":[{"text":"hi"}]}').ok)

    def test_tellraw_score(self):
        self.run_ok("scoreboard objectives add points dummy")
        self.run_ok("scoreboard players set @s points 7", executor=self.player)
        outcome = self.game.outcome(
            'tellraw @a {"rawtext":[{"score":{"name":"@s","objective":"points"}}]}')
        self.assertTrue(outcome.ok)

    def test_tellraw_translate_with_string_list(self):
        outcome = self.game.outcome(
            'tellraw @a {"rawtext":[{"translate":"%%s","with":["x"]}]}')
        self.assertTrue(outcome.ok)

    def test_tellraw_translate_with_non_string_list_fails(self):
        outcome = self.game.outcome(
            'tellraw @a {"rawtext":[{"translate":"%%s","with":[1]}]}')
        self.assertFalse(outcome.ok)


class TestForBlocksTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)

    def test_matching_regions(self):
        self.run_ok(f"fill 0 {Y} 0 1 {Y} 1 stone")
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 stone")
        self.run_ok(f"testforblocks 0 {Y} 0 1 {Y} 1 5 {Y} 5")

    def test_non_matching_regions(self):
        self.run_ok(f"fill 0 {Y} 0 1 {Y} 1 stone")
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 gold_block")
        self.run_fail(f"testforblocks 0 {Y} 0 1 {Y} 1 5 {Y} 5")

    def test_masked_ignores_source_air(self):
        self.run_ok(f"setblock 0 {Y} 0 stone")
        self.run_ok(f"setblock 5 {Y} 5 stone")
        self.run_ok(f"setblock 6 {Y} 5 gold_block")
        self.run_ok(f"testforblocks 0 {Y} 0 1 {Y} 0 5 {Y} 5 masked")


class TickingAreaCommandTest(GameCase):
    def test_add_list_remove(self):
        manager = self.game.dimension().TickingArea
        self.run_ok("tickingarea add 0 100 0 1 100 1 test")
        self.assertTrue(manager.has_tickingarea("test"))
        outcome = self.game.outcome("tickingarea list")
        self.assertTrue(outcome.ok)
        self.assertIn("test", outcome.output)
        self.run_ok("tickingarea remove test")
        self.assertFalse(manager.has_tickingarea("test"))

    def test_add_circle(self):
        manager = self.game.dimension().TickingArea
        self.run_ok("tickingarea add circle 0 100 0 2 circle")
        self.assertTrue(manager.has_tickingarea("circle"))

    def test_duplicate_name_fails(self):
        self.run_ok("tickingarea add 0 100 0 1 100 1 test")
        self.assertFalse(self.game.outcome("tickingarea add 0 100 0 2 100 2 test").ok)

    def test_remove_all(self):
        manager = self.game.dimension().TickingArea
        self.run_ok("tickingarea add 0 100 0 1 100 1 a")
        self.run_ok("tickingarea add 0 100 0 1 100 1 b")
        self.run_ok("tickingarea remove_all")
        self.assertEqual(manager.AreaCount, 0)


if __name__ == "__main__":
    unittest.main()
