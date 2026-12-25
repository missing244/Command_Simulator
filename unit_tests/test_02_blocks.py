"""方块类命令：setblock / fill / clone。

所有用例都在 y=100 附近操作——那一层默认是空气，可以假定初始状态，
不受区块地形生成的影响（实测 y=-60 附近有石头，会让用例结果随地形漂移）。

断言落在“世界状态真的变了”上，而不是回复文本：文本属于表现层，
以后做 i18n 时会变，世界状态不会。
"""

import unittest

from support import GameCase

Y = 100  # 缓存层空气


def load_area(game, radius=1):
    """载入 (0,0) 周围 radius 圈区块，避免用例跨区块时撞上“未载入内存”。"""
    for cx in range(-radius, radius + 1):
        for cz in range(-radius, radius + 1):
            game.load_chunk((cx * 16, 0, cz * 16))


class SetBlockTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)

    def test_places_block_in_world(self):
        self.run_ok(f"setblock 2 {Y} 2 gold_block")
        self.assertEqual(self.block_id((2, Y, 2)), "minecraft:gold_block")

    def test_placing_the_same_block_fails(self):
        """基岩版语义：目标是同一种方块时 /setblock 失败，但世界状态不变。"""
        self.run_ok(f"setblock 2 {Y} 2 stone")
        self.run_fail(f"setblock 2 {Y} 2 stone")
        self.assertEqual(self.block_id((2, Y, 2)), "minecraft:stone")

    def test_replace_overwrites_existing_block(self):
        self.run_ok(f"setblock 2 {Y} 2 stone")
        self.run_ok(f"setblock 2 {Y} 2 dirt replace")
        self.assertEqual(self.block_id((2, Y, 2)), "minecraft:dirt")

    def test_keep_only_works_on_air(self):
        self.run_ok(f"setblock 3 {Y} 3 glass keep")
        self.assertEqual(self.block_id((3, Y, 3)), "minecraft:glass")
        self.run_fail(f"setblock 3 {Y} 3 dirt keep")
        self.assertEqual(self.block_id((3, Y, 3)), "minecraft:glass")

    def test_destroy_clears_then_places(self):
        self.run_ok(f"setblock 4 {Y} 4 stone")
        self.run_ok(f"setblock 4 {Y} 4 air destroy")
        self.assertEqual(self.block_id((4, Y, 4)), "minecraft:air")

    def test_block_states_are_stored(self):
        self.run_ok(f'setblock 5 {Y} 5 stone_button["facing_direction"=1]')
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:stone_button")
        self.assertEqual(self.game.block_states((5, Y, 5)).get("facing_direction"), 1)

    def test_new_block_state_aliases_are_accepted(self):
        self.run_ok(f'setblock 7 {Y} 7 stone_button["minecraft:cardinal_direction"="north"]')
        self.assertEqual(self.block_id((7, Y, 7)), "minecraft:stone_button")
        self.assertEqual(self.game.block_states((7, Y, 7)).get("facing_direction"), 2)

        self.run_ok(f'setblock 8 {Y} 8 stone_slab["minecraft:vertical_half"="top"]')
        self.assertEqual(self.block_id((8, Y, 8)), "minecraft:smooth_stone_slab")
        self.assertIs(self.game.block_states((8, Y, 8)).get("top_slot_bit"), True)

    def test_new_block_state_alias_rejects_unsupported_value(self):
        outcome = self.game.outcome(
            f'setblock 7 {Y} 7 stone_button["minecraft:cardinal_direction"="up"]'
        )
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.kind, "CompileError")

    def test_legacy_wool_state_is_flattened_to_new_id(self):
        """旧写法 wool["color"="red"] 会被归一成新版扁平 id red_wool。"""
        self.run_ok(f'setblock 6 {Y} 6 wool["color"="red"]')
        self.assertEqual(self.block_id((6, Y, 6)), "minecraft:red_wool")

    def test_unknown_block_state_is_rejected(self):
        """校验器会对照方块调色板检查状态名，而不是照单全收。"""
        outcome = self.game.outcome(f'setblock 5 {Y} 5 stone["age"=1]')
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.kind, "CompileError")

    def test_unknown_block_id_is_a_compile_error(self):
        outcome = self.game.outcome(f"setblock 0 {Y} 0 not_a_block")
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.kind, "CompileError")
        self.assertIn("不存在的方块", outcome.output)

    def test_out_of_bounds_height_fails_cleanly(self):
        self.assertFalse(self.game.outcome("setblock 0 -999 0 stone").ok)


class FillTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)

    def test_fills_every_block_in_the_volume(self):
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 gold_block")
        for x in (5, 6):
            for z in (5, 6):
                self.assertEqual(self.block_id((x, Y, z)), "minecraft:gold_block", (x, z))

    def test_keep_does_not_overwrite(self):
        self.run_ok(f"fill 8 {Y} 8 9 {Y} 9 stone")
        self.assertFalse(self.game.outcome(f"fill 8 {Y} 8 9 {Y} 9 gold_block keep").ok)
        self.assertEqual(self.block_id((8, Y, 8)), "minecraft:stone")

    def test_destroy_mode_clears_the_volume(self):
        self.run_ok(f"fill 12 {Y} 12 13 {Y} 13 stone")
        self.run_ok(f"fill 12 {Y} 12 13 {Y} 13 air destroy")
        self.assertEqual(self.block_id((12, Y, 12)), "minecraft:air")

    def test_invalid_mode_is_a_parse_error(self):
        outcome = self.game.outcome(f"fill 0 {Y} 0 1 {Y} 1 stone not_a_mode")
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.kind, "ParserResult")

    def test_three_dimensional_volume(self):
        self.run_ok(f"fill 16 {Y} 16 17 {Y + 1} 17 glass")
        for y in (Y, Y + 1):
            self.assertEqual(self.block_id((16, y, 16)), "minecraft:glass", y)
            self.assertEqual(self.block_id((17, y, 17)), "minecraft:glass", y)

    def test_reversed_corners_are_sorted(self):
        """基岩版允许任意顺序给两个角，fill 应自动按最小/最大坐标填充。"""
        self.run_ok(f"fill 1 {Y} 1 0 {Y} 0 sand")
        for x in (0, 1):
            for z in (0, 1):
                self.assertEqual(self.block_id((x, Y, z)), "minecraft:sand", (x, z))

        # 三个轴都反着写，覆盖 x/y/z 三个 swap 分支
        self.run_ok(f"fill 5 {Y + 1} 5 4 {Y} 4 glass")
        self.assertEqual(self.block_id((4, Y, 4)), "minecraft:glass")
        self.assertEqual(self.block_id((5, Y + 1, 5)), "minecraft:glass")


class CloneTest(GameCase):
    def setUp(self):
        super().setUp()
        load_area(self.game)

    def test_copies_region_to_another_place(self):
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 diamond_block")
        self.run_ok(f"clone 5 {Y} 5 6 {Y} 6 10 {Y} 10")
        for x in (10, 11):
            for z in (10, 11):
                self.assertEqual(self.block_id((x, Y, z)), "minecraft:diamond_block", (x, z))

    def test_source_is_untouched_after_clone(self):
        self.run_ok(f"fill 5 {Y} 5 6 {Y} 6 emerald_block")
        self.run_ok(f"clone 5 {Y} 5 6 {Y} 6 14 {Y} 14")
        self.assertEqual(self.block_id((5, Y, 5)), "minecraft:emerald_block")


class UnloadedChunkTest(GameCase):
    def test_block_commands_fail_instead_of_crashing(self):
        """区块没载入时应返回失败结果，而不是把异常抛给调用方。"""
        self.assertFalse(self.game.outcome("setblock 500 -59 500 stone").ok)


if __name__ == "__main__":
    unittest.main()
