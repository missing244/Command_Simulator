"""玩家与被选目标相关的命令：tp / gamemode / give / clear / tag / effect。"""

import unittest

from support import GameCase

Y = 100


class TeleportTest(GameCase):
    def setUp(self):
        super().setUp()
        self.game.load_chunk((0, 0))
        self.player = self.game.player(0)

    def test_absolute_xz_without_decimal_is_block_centre(self):
        """基岩版规则：绝对 x/z 不写小数点时落在方块中心（+0.5），y 不受影响。"""
        self.run_ok("tp @s 10 100 10", executor=self.player)
        self.assertEqual(list(self.player.Pos), [10.5, 100.0, 10.5])

    def test_absolute_with_decimal_is_exact(self):
        self.run_ok("tp @s 10.0 100.0 10.0", executor=self.player)
        self.assertEqual(list(self.player.Pos), [10.0, 100.0, 10.0])

    def test_relative_coordinates_are_relative_to_the_execution_position(self):
        self.run_ok("tp @s ~1 ~2 ~3", executor=self.player)  # 上下文位置是 (0,0,0)
        self.assertEqual(list(self.player.Pos), [1.0, 2.0, 3.0])

    def test_teleport_named_player(self):
        other = self.game.player(1)
        self.run_ok("tp Player1 7 100 7", executor=self.player)
        self.assertEqual(list(other.Pos), [7.5, 100.0, 7.5])
        # 具名传送不应该动到执行者
        self.assertNotEqual(list(self.player.Pos), [7.5, 100.0, 7.5])

    def test_nearest_player_selector(self):
        """@p 选离执行位置最近的玩家；把 Player0 放到远处后应该选中别人。"""
        self.run_ok("tp Player0 200 100 200", executor=self.player)
        outcome = self.game.outcome("tp @p 0 100 0", executor=self.player)
        self.assertTrue(outcome.ok)
        self.assertNotEqual(list(self.player.Pos), [0.5, 100.0, 0.5])


class GameModeTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_switch_to_creative(self):
        mode = self.player.GameMode
        self.run_ok("gamemode creative @s", executor=self.player)
        self.assertEqual(mode.Mode, mode.CREATIVE)

    def test_switch_back_to_survival(self):
        mode = self.player.GameMode
        self.run_ok("gamemode creative @s", executor=self.player)
        self.run_ok("gamemode survival @s", executor=self.player)
        self.assertEqual(mode.Mode, mode.SURVIVAL)

    def test_invalid_mode_fails(self):
        self.assertFalse(self.game.outcome("gamemode not_a_mode @s", executor=self.player).ok)


class InventoryTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)
        self.inventory = self.player.Inventory

    def filled(self):
        """注意：/give 先放快捷栏（HotBar），背包满了才进 Inventory。"""
        items = [i for i in self.player.HotBar.Items if i is not None]
        items += [i for i in self.inventory.Items if i is not None]
        return items

    def test_give_adds_item(self):
        self.run_ok("give @s diamond 3", executor=self.player)
        items = self.filled()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].Count, 3)

    def test_give_stacks_into_one_slot(self):
        self.run_ok("give @s diamond 3", executor=self.player)
        self.run_ok("give @s diamond 2", executor=self.player)
        items = self.filled()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].Count, 5)

    def test_clear_removes_items(self):
        self.run_ok("give @s diamond 3", executor=self.player)
        self.run_ok("clear @s diamond", executor=self.player)
        self.assertEqual(self.filled(), [])

    def test_inventory_capacity_is_27(self):
        self.assertEqual(len(self.inventory.Items), 27)

    def test_give_fills_hotbar_first(self):
        self.run_ok("give @s diamond 1", executor=self.player)
        self.assertTrue(any(i for i in self.player.HotBar.Items))
        self.assertFalse(any(i for i in self.inventory.Items))

    def test_give_unknown_item_fails(self):
        self.assertFalse(self.game.outcome("give @s not_an_item 1", executor=self.player).ok)


class TagTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_add_and_remove_tag(self):
        self.run_ok("tag @s add hero", executor=self.player)
        self.assertIn("hero", self.player.Tags)
        self.run_ok("tag @s remove hero", executor=self.player)
        self.assertNotIn("hero", self.player.Tags)

    def test_tags_start_empty(self):
        self.assertEqual(set(self.player.Tags), set())

    def test_duplicate_add_is_allowed(self):
        self.run_ok("tag @s add hero", executor=self.player)
        self.assertFalse(self.game.outcome("tag @s add hero", executor=self.player).ok)


class EffectTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_effect_command_succeeds(self):
        self.run_ok("effect @s speed 10 1", executor=self.player)

    def test_unknown_effect_fails(self):
        self.assertFalse(self.game.outcome("effect @s not_an_effect 10 1", executor=self.player).ok)

    def test_clear_effect_succeeds(self):
        self.run_ok("effect @s speed 10 1", executor=self.player)
        self.run_ok("effect @s clear", executor=self.player)


if __name__ == "__main__":
    unittest.main()
