"""MCBELab 数据层：方块/物品 ID 归一、状态解析、方块实体 NBT、颜色与实体模板。

这是“字符串 ↔ 游戏数据”的边界层，命令行里的 `wool["color"="red"]` 最终会经过这里。
"""

import unittest

import support  # noqa: F401  触发原生扩展打桩
import package.MCBELab as M
from package.MCBELab.block import BE_BlockStates_Parser, JE_BlockStates_Parser


class TransformBlockTest(unittest.TestCase):
    def test_adds_namespace(self):
        self.assertEqual(M.TransforBlock("stone")[0], "minecraft:stone")
        self.assertEqual(M.TransforBlock("minecraft:stone")[0], "minecraft:stone")

    def test_fills_default_states(self):
        block_id, states = M.TransforBlock("stone")
        self.assertEqual(block_id, "minecraft:stone")
        self.assertEqual(states["stone_type"], "stone")

    def test_data_value_is_decoded(self):
        block_id, states = M.TransforBlock("minecraft:wool", 14)
        self.assertEqual(block_id, "minecraft:wool")
        self.assertEqual(states["color"], "red")

    def test_invalid_state_is_dropped(self):
        block_id, states = M.TransforBlock("minecraft:stone_button", {"facing_direction": 1, "nope": 2})
        self.assertEqual(states["facing_direction"], 1)
        self.assertNotIn("nope", states)

    def test_unknown_block_is_kept(self):
        self.assertEqual(M.TransforBlock("not_a_block"), ("minecraft:not_a_block", {}))

    def test_legacy_sealantern_spelling(self):
        self.assertEqual(M.TransforBlock("seaLantern")[0], "minecraft:sea_lantern")

    def test_upgrade_flattens_legacy_wool(self):
        self.assertEqual(M.UpgradeBlock("minecraft:wool", {"color": "red"}), ("minecraft:red_wool", {}))

    def test_transfor_datavalue(self):
        self.assertEqual(M.TransforDatavalue("minecraft:stone", {"stone_type": "stone"}), (1, 0))
        self.assertEqual(M.TransforDatavalue("minecraft:unknown", {}), (0, 0))

    def test_runaway_data_value(self):
        block_id, states = M.RunawayDataValueTransforBlock("minecraft:wool", 14)
        self.assertEqual(block_id, "minecraft:wool")
        self.assertEqual(states["color"], "red")

    def test_runaway_roundtrip_for_plain_id(self):
        block_id, states = M.RunawayTransforBlock("minecraft:red_wool")
        self.assertEqual(block_id, "minecraft:red_wool")
        self.assertEqual(M.BlockTransforRunaway(block_id, states), "red_wool")


class BlockStateParserTest(unittest.TestCase):
    def test_be_parser(self):
        text = '["color"="red","facing_direction"=1]'
        self.assertEqual(BE_BlockStates_Parser(text), {"color": "red", "facing_direction": 1})

    def test_be_parser_accepts_colon_and_whitespace(self):
        text = '[ "color" : "red" , "facing_direction" : 1 ]'
        self.assertEqual(BE_BlockStates_Parser(text), {"color": "red", "facing_direction": 1})

    def test_be_parser_returns_empty_without_bracket(self):
        self.assertEqual(BE_BlockStates_Parser("color=red"), {})

    def test_je_parser(self):
        self.assertEqual(JE_BlockStates_Parser("[facing=east,half=top]"),
                         {"facing": "east", "half": "top"})

    def test_je_parser_returns_empty_without_bracket(self):
        self.assertEqual(JE_BlockStates_Parser("facing=east"), {})


class JavaToBedrockTest(unittest.TestCase):
    def test_stairs(self):
        block_id, states, waterlogged = M.JE_Transfor_BE_Block(
            "minecraft:oak_stairs[facing=east,half=top]")
        self.assertEqual(block_id, "minecraft:oak_stairs")
        self.assertTrue(states["upside_down_bit"])
        self.assertFalse(waterlogged)

    def test_waterlogged_flag(self):
        block_id, states, waterlogged = M.JE_Transfor_BE_Block(
            "minecraft:oak_stairs[facing=east,half=bottom,waterlogged=true]")
        self.assertTrue(waterlogged)

    def test_unknown_block_passes_through(self):
        block_id, states, waterlogged = M.JE_Transfor_BE_Block("minecraft:not_a_block")
        self.assertEqual(block_id, "minecraft:not_a_block")
        self.assertEqual(states, {})
        self.assertFalse(waterlogged)


class UpgradeItemTest(unittest.TestCase):
    def test_simple_mapping(self):
        self.assertEqual(M.UpgradeItem("fish"), "cod")
        self.assertEqual(M.UpgradeItem("minecraft:fish"), "cod")
        self.assertEqual(M.UpgradeItem("totem"), "totem_of_undying")

    def test_aux_mapping(self):
        self.assertEqual(M.UpgradeItem("boat", 1), "spruce_boat")
        self.assertEqual(M.UpgradeItem("minecraft:dye", 1), "red_dye")
        self.assertEqual(M.UpgradeItem("spawn_egg", 32), "zombie_spawn_egg")

    def test_unknown_item_is_returned_without_namespace(self):
        self.assertEqual(M.UpgradeItem("minecraft:diamond"), "diamond")


class BlockEntityNbtTest(unittest.TestCase):
    def test_container(self):
        tag = M.GenerateBlockEntityNBT("chest")
        self.assertEqual(tag["id"].value, "Chest")
        self.assertEqual(len(tag["Items"]), 0)

    def test_command_block(self):
        tag = M.GenerateBlockEntityNBT("repeating_command_block")
        self.assertEqual(tag["id"].value, "CommandBlock")
        self.assertEqual(tag["Command"].value, "")

    def test_sign_has_front_and_back(self):
        tag = M.GenerateBlockEntityNBT("oak_sign")
        self.assertEqual(tag["id"].value, "Sign")
        self.assertIn("FrontText", tag)
        self.assertIn("BackText", tag)

    def test_bed_and_banner_and_skull(self):
        self.assertEqual(M.GenerateBlockEntityNBT("red_bed")["id"].value, "Bed")
        self.assertEqual(M.GenerateBlockEntityNBT("white_banner")["id"].value, "Banner")
        self.assertEqual(M.GenerateBlockEntityNBT("skeleton_skull")["id"].value, "Skull")

    def test_plain_block_has_no_block_entity(self):
        self.assertIsNone(M.GenerateBlockEntityNBT("minecraft:stone"))

    def test_nbt_id_and_uid(self):
        self.assertEqual(M.GetNbtID("chest"), "Chest")
        self.assertEqual(M.GetNbtUID("chest"), 1)
        self.assertEqual(M.GetNbtID("oak_sign"), "Sign")
        self.assertEqual(M.GetNbtUID("oak_sign"), 4)
        self.assertEqual(M.GetNbtUID("skeleton_skull"), 8)
        self.assertIsNone(M.GetNbtUID("stone"))


class GenerateEntityTest(unittest.TestCase):
    def test_known_entity(self):
        tag = M.GenerateEntity("zombie", (1, 2, 3), "Bob")
        self.assertIsNotNone(tag)
        self.assertEqual([tag["Pos"][i].value for i in range(3)], [1.0, 2.0, 3.0])
        self.assertEqual(tag["CustomName"].value, "Bob")
        self.assertLess(tag["UniqueID"].value, 0)

    def test_unknown_entity_returns_none(self):
        self.assertIsNone(M.GenerateEntity("not_an_entity", (0, 0, 0)))

    def test_two_entities_have_different_ids(self):
        first = M.GenerateEntity("zombie", (0, 0, 0))
        second = M.GenerateEntity("zombie", (0, 0, 0))
        self.assertNotEqual(first["UniqueID"].value, second["UniqueID"].value)


class BlockColorTest(unittest.TestCase):
    def test_known_block(self):
        self.assertEqual(M.ResolveBlockColor("minecraft:stone", {}), (128, 128, 128, 1))

    def test_state_aware_color(self):
        self.assertEqual(M.ResolveBlockColor("minecraft:wool", {"color": "red"}), (153, 51, 51, 1))

    def test_unknown_block_is_transparent(self):
        self.assertEqual(M.ResolveBlockColor("minecraft:not_a_block", {}), (0, 0, 0, 0))

    def test_air_is_air(self):
        self.assertIn("minecraft:air", M.AIR_BLOCKS)
        self.assertIn("minecraft:cave_air", M.AIR_BLOCKS)


class TranslateDataTest(unittest.TestCase):
    def test_translate_tables_are_loaded(self):
        self.assertTrue(M.ItemTranslateData)
        self.assertTrue(M.BlockTranslateData)
        self.assertTrue(M.EntityTranslateData)

    def test_known_entries(self):
        self.assertIn("diamond", M.ItemTranslateData)
        self.assertIn("stone", M.BlockTranslateData)
        self.assertIn("zombie", M.EntityTranslateData)


if __name__ == "__main__":
    unittest.main()
