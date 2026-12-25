"""战利品：方块掉落规则、工具/附魔条件、实体掉落表。

掉落是随机的，所以断言只落在“可能出现的物品集合”和数量区间上，
不锁死某一次随机结果。
"""

import unittest

import support  # noqa: F401
from support import GameCase

from main_source.bedrock_edition.GameClass.item import ItemEnchantableComponent


class BlockLootTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 0))
        self.sim = self.game.sim

    def place(self, pos, block_id):
        self.dim.set_block_permutation(
            list(pos), self.sim.SimulatorModule.BlockPermutation(block_id, {})
        )
        return self.dim.get_block(list(pos))

    def loot(self, block, tool=None):
        return self.sim.LootManager.loot_from_block(block, tool)

    def item(self, id, count=1):
        return self.sim.SimulatorModule.ItemStack(id, count)

    def test_air_drops_nothing(self):
        self.assertEqual(self.loot(self.dim.get_block([0, 100, 0])), [])

    def test_unknown_block_drops_itself(self):
        block = self.place((6, 100, 0), "minecraft:not_a_block")
        self.assertEqual([item.Identifier for item in self.loot(block)], ["minecraft:not_a_block"])

    def test_stone_needs_a_pickaxe(self):
        block = self.place((1, 100, 0), "minecraft:stone")
        self.assertEqual(self.loot(block), [])
        self.assertEqual([item.Identifier for item in self.loot(block, self.item("minecraft:wooden_pickaxe"))],
                         ["minecraft:cobblestone"])

    def test_diamond_ore_requires_iron_pickaxe(self):
        block = self.place((2, 100, 0), "minecraft:diamond_ore")
        self.assertEqual(self.loot(block, self.item("minecraft:wooden_pickaxe")), [])
        result = self.loot(block, self.item("minecraft:iron_pickaxe"))
        self.assertEqual([item.Identifier for item in result], ["minecraft:diamond"])

    def test_silk_touch_returns_the_block_itself(self):
        block = self.place((3, 100, 0), "minecraft:stone")
        pickaxe = self.item("minecraft:diamond_pickaxe")
        pickaxe.get_component(ItemEnchantableComponent).set_enchantment_level("silk_touch", 1)
        result = self.loot(block, pickaxe)
        self.assertEqual([item.Identifier for item in result], ["minecraft:stone"])

    def test_shears_on_leaves(self):
        block = self.place((4, 100, 0), "minecraft:oak_leaves")
        result = self.loot(block, self.item("minecraft:shears"))
        self.assertEqual([item.Identifier for item in result], ["minecraft:oak_leaves"])

    def test_default_loot_is_used_when_no_rule_matches(self):
        block = self.place((5, 100, 0), "minecraft:grass_block")
        self.assertEqual([item.Identifier for item in self.loot(block)], ["minecraft:dirt"])


class EntityLootTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 0))
        self.sim = self.game.sim
        self.run_ok("summon zombie 5 100 5")
        self.zombie = next(e for e in self.dim.EntityCache
                           if getattr(e, "Identifier", "") == "minecraft:zombie")

    def test_zombie_drops_rotten_flesh(self):
        result = self.sim.LootManager.loot_from_entity(self.zombie)
        # set_count 的区间是 0..2，因此这一池可能抽到 0 个。
        self.assertTrue(all(item.Identifier == "minecraft:rotten_flesh" for item in result))
        self.assertLessEqual(sum(int(item.Count) for item in result), 2)

    def test_cow_drops_leather_and_beef(self):
        self.run_ok("summon cow 8 100 8")
        cow = next(e for e in self.dim.EntityCache
                   if getattr(e, "Identifier", "") == "minecraft:cow")
        result = self.sim.LootManager.loot_from_entity(cow)
        # 掉落表带随机 count/条件，单次抽取可能是空列表；这里只锁“不会掉出表外物品”。
        self.assertIsInstance(result, list)
        self.assertTrue({item.Identifier for item in result} <= {"minecraft:leather", "minecraft:beef"})

    def test_loot_table_accepts_loot_tables_prefix_and_json_suffix(self):
        for name in ("entities/zombie", "loot_tables/entities/zombie", "entities/zombie.json"):
            result = self.sim.LootManager.loot_from_table(name)
            self.assertIsInstance(result, list, name)

    def test_unknown_table_returns_empty(self):
        self.assertEqual(self.sim.LootManager.loot_from_table("entities/not_a_table"), [])

    def test_empty_table_returns_empty(self):
        self.assertEqual(self.sim.LootManager.loot_from_table("empty"), [])

    def test_tiers_pool_can_generate_an_entry(self):
        table_name = next(
            (name for name, table in self.sim.GameSource.LOOT_TABLE.items()
             if "pools" in table and any("tiers" in pool for pool in table["pools"])),
            None,
        )
        if table_name is None:
            self.skipTest("当前游戏源里没有 tiers 类型的战利品池")
        result = self.sim.LootManager.loot_from_table(table_name)
        self.assertIsInstance(result, list)


if __name__ == "__main__":
    unittest.main()
