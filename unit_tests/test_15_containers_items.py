"""物品、容器与方块对象：ItemStack / Container / BlockPermutation / 方块组件。

这些对象是命令执行与世界状态之间的中间层，堆叠规则、深拷贝、组件 NBT
任何一处写错都会让 `/give`、`/clear`、命令方块和数据保存出现难查的偏差。
"""

import unittest

import support  # noqa: F401
from support import Game, GameCase

from main_source.bedrock_edition.GameClass.block import (
    BlockCommandComponent, BlockInventoryComponent,
)
from main_source.bedrock_edition.GameClass.item import (
    ItemDurabilityComponent, ItemEnchantableComponent,
)
from main_source.bedrock_edition.GameClass.sundries_type import Container
from package import python_nbt as nbt
from main_source.bedrock_edition import python_numpy as np

# ItemStack / BlockPermutation 是 bind_context 生成的类，必须先有模拟器实例。
_GAME = Game()
ItemStack = _GAME.sim.SimulatorModule.ItemStack
BlockPermutation = _GAME.sim.SimulatorModule.BlockPermutation


class ContainerTest(unittest.TestCase):
    def setUp(self):
        self.container = Container()
        self.container.Size = 27

    def item(self, id="diamond", count=1):
        return ItemStack(id, count)

    def test_size_allocates_slots(self):
        self.assertEqual(self.container.Size, 27)
        self.assertEqual(len(self.container.Items), 27)
        self.assertEqual(self.container.EmptySlotsCount, 27)

    def test_resize_shrinks_and_grows(self):
        self.container.Size = 9
        self.assertEqual(len(self.container.Items), 9)
        self.container.Size = 18
        self.assertEqual(len(self.container.Items), 18)
        self.assertTrue(all(item is None for item in self.container.Items))

    def test_invalid_size(self):
        with self.assertRaises(TypeError):
            self.container.Size = 1.5
        with self.assertRaises(ValueError):
            self.container.Size = -1
        with self.assertRaises(ValueError):
            self.container.Size = 101

    def test_add_item_to_empty_slot(self):
        item = self.item(count=5)
        self.assertIsNone(self.container.add_item(item))
        self.assertIs(self.container.Items[0], item)
        self.assertEqual(self.container.EmptySlotsCount, 26)

    def test_add_item_stacks_first(self):
        self.container.add_item(self.item(count=5))
        leftover = self.item(count=60)
        self.assertIsNone(self.container.add_item(leftover))
        self.assertEqual(self.container.Items[0].Count, 64)
        self.assertEqual(leftover.Count, 1)
        self.assertEqual(self.container.Items[1].Count, 1)

    def test_add_item_returns_leftover_when_full(self):
        self.container.Size = 1
        self.container.add_item(self.item(count=64))
        leftover = self.item(count=10)
        self.assertIs(self.container.add_item(leftover), leftover)
        self.assertEqual(leftover.Count, 10)

    def test_adding_same_object_is_ignored(self):
        item = self.item(count=1)
        self.container.add_item(item)
        self.assertIsNone(self.container.add_item(item))
        self.assertEqual(self.container.Items[0].Count, 1)

    def test_invalid_add(self):
        with self.assertRaises(TypeError):
            self.container.add_item("not an item")
        with self.assertRaises(TypeError):
            self.container.add_item(self.item(count=0))

    def test_clear_all(self):
        self.container.add_item(self.item())
        self.container.clear_all()
        self.assertEqual(self.container.EmptySlotsCount, 27)

    def test_find_contains_and_first_slot(self):
        self.container.set_item(3, self.item("diamond", 2))
        self.container.set_item(7, self.item("diamond", 2))
        self.assertTrue(self.container.contains(self.item("diamond")))
        self.assertEqual(self.container.find(self.item("diamond")), 3)
        self.assertEqual(self.container.find_last(self.item("diamond")), 7)
        self.assertEqual(self.container.first_item(), 3)
        self.assertEqual(self.container.first_empty_slot(), 0)
        self.assertEqual(self.container.first_empty_slot(4), 4)

    def test_get_item_deep_copy_by_default(self):
        self.container.set_item(0, self.item("diamond", 2))
        copied = self.container.get_item(0)
        self.assertIsNot(copied, self.container.Items[0])
        self.assertIs(self.container.get_item(0, deepcopy=False), self.container.Items[0])

    def test_get_set_bounds(self):
        with self.assertRaises(IndexError):
            self.container.get_item(27)
        with self.assertRaises(IndexError):
            self.container.get_item(-1)
        with self.assertRaises(IndexError):
            self.container.set_item(27, None)
        with self.assertRaises(TypeError):
            self.container.set_item(0, "bad")


class ItemStackTest(unittest.TestCase):
    def test_namespace_and_max_count(self):
        diamond = ItemStack("diamond", 3)
        self.assertEqual(diamond.Identifier, "minecraft:diamond")
        self.assertEqual(diamond.Count, 3)
        self.assertEqual(diamond.MaxCount, 64)
        self.assertEqual(ItemStack("minecraft:wooden_sword", 1).MaxCount, 1)

    def test_unknown_item_defaults_to_stackable(self):
        self.assertEqual(ItemStack("not_an_item", 1).MaxCount, 64)

    def test_compatible_requires_same_identity_and_data(self):
        diamond = ItemStack("diamond", 1)
        self.assertTrue(diamond.compatible_with(ItemStack("diamond", 2)))
        self.assertFalse(ItemStack("diamond", 1).compatible_with(ItemStack("coal", 1)))
        self.assertFalse(diamond.compatible_with(diamond))
        self.assertFalse(ItemStack("wooden_sword", 1).compatible_with(ItemStack("wooden_sword", 1)))

    def test_stackable_mutates_both_counts(self):
        first = ItemStack("diamond", 60)
        second = ItemStack("diamond", 10)
        self.assertTrue(first.stackable_with(second))
        self.assertEqual(first.Count, 64)
        self.assertEqual(second.Count, 6)

    def test_stackable_returns_false_on_incompatible(self):
        first, second = ItemStack("diamond", 1), ItemStack("coal", 1)
        self.assertFalse(first.stackable_with(second))
        self.assertEqual(first.Count, 1)
        self.assertEqual(second.Count, 1)

    def test_copy_is_independent(self):
        original = ItemStack("diamond_sword", 1)
        original.KeepOnDeath = True
        original.LockMode = "slot"
        copied = original.copy()
        self.assertIsNot(copied, original)
        self.assertEqual(copied.Identifier, original.Identifier)
        self.assertTrue(copied.KeepOnDeath)
        self.assertEqual(copied.LockMode, "slot")

    def test_components(self):
        sword = ItemStack("wooden_sword", 1)
        self.assertTrue(sword.has_component(ItemDurabilityComponent))
        self.assertTrue(sword.has_component("minecraft:enchantable"))
        self.assertEqual(sword.get_component(ItemDurabilityComponent).MaxDurability, 59)
        self.assertIsNone(ItemStack("diamond", 1).get_component(ItemDurabilityComponent))

    def test_enchantment_rules(self):
        sword = ItemStack("wooden_sword", 1)
        component = sword.get_component(ItemEnchantableComponent)
        self.assertTrue(component.add_enchantment("sharpness", 3))
        self.assertTrue(component.has_enchantment("sharpness"))
        self.assertFalse(component.add_enchantment("sharpness", 3))
        self.assertFalse(component.add_enchantment("sharpness", 999))
        self.assertFalse(component.add_enchantment("not_an_enchant", 1))
        self.assertTrue(component.remove_enchantment("sharpness"))
        self.assertFalse(component.remove_enchantment("sharpness"))

    def test_set_enchantment_level_overwrites(self):
        component = ItemStack("wooden_sword", 1).get_component(ItemEnchantableComponent)
        self.assertTrue(component.set_enchantment_level("sharpness", 2))
        self.assertTrue(component.set_enchantment_level("sharpness", 4))
        self.assertFalse(component.set_enchantment_level("sharpness", 0))

    def test_serialization_roundtrip_preserves_components(self):
        sword = ItemStack("wooden_sword", 1)
        sword.get_component(ItemEnchantableComponent).set_enchantment_level("sharpness", 2)
        sword.get_component(ItemDurabilityComponent).Damage = np.int32(10)
        sword.KeepOnDeath = True
        sword.CanDestroy = ["minecraft:stone"]
        sword.CanPlaceOn = ["minecraft:dirt"]

        data = sword.serialization()
        loaded = ItemStack.deserialization(data)
        self.assertEqual(loaded.Identifier, sword.Identifier)
        self.assertTrue(loaded.KeepOnDeath)
        self.assertEqual(loaded.CanDestroy, ["minecraft:stone"])
        self.assertEqual(loaded.CanPlaceOn, ["minecraft:dirt"])
        self.assertEqual(loaded.get_component(ItemDurabilityComponent).Damage, 10)
        self.assertTrue(loaded.get_component(ItemEnchantableComponent).has_enchantment("sharpness"))

    def test_air_serializes_to_none(self):
        self.assertIsNone(ItemStack.deserialization(
            nbt.TAG_Compound({"Name": nbt.TAG_String("minecraft:air")})
        ))

    def test_component_to_nbt_and_back(self):
        sword = ItemStack("wooden_sword", 1)
        component = sword.get_component(ItemDurabilityComponent)
        component.Damage = np.int32(7)
        nbt_data = sword.serialization()
        fresh = ItemStack("wooden_sword", 1)
        fresh.get_component(ItemDurabilityComponent).from_nbt(nbt_data)
        self.assertEqual(fresh.get_component(ItemDurabilityComponent).Damage, 7)


class BlockPermutationTest(unittest.TestCase):
    def test_simple_block(self):
        permutation = BlockPermutation("stone", {})
        self.assertEqual(permutation.name, "minecraft:stone")
        self.assertEqual(dict(permutation.states), {})

    def test_state_is_kept_and_normalized(self):
        permutation = BlockPermutation("wool", {"color": "red"})
        self.assertEqual(permutation.name, "minecraft:red_wool")
        self.assertEqual(dict(permutation.states), {})

    def test_equality_and_hash(self):
        first = BlockPermutation("stone", {})
        second = BlockPermutation("stone", {})
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertFalse(first == "stone")

    def test_states_are_read_only(self):
        permutation = BlockPermutation("stone", {})
        with self.assertRaises(Exception):
            permutation.name = "dirt"
        with self.assertRaises(Exception):
            del permutation.name

    def test_serialization_roundtrip(self):
        original = BlockPermutation("stone_button", {"facing_direction": 1})
        loaded = BlockPermutation.deserialization(original.serialization())
        self.assertEqual(loaded.name, original.name)
        self.assertEqual(dict(loaded.states), dict(original.states))

    def test_deserialization_rejects_missing_name(self):
        self.assertIsNone(BlockPermutation.deserialization(nbt.TAG_Compound()))


class BlockTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 100, 0))

    def test_air_and_liquid_flags(self):
        air = self.dim.get_block([0, 100, 0])
        self.assertTrue(air.is_air)
        self.assertFalse(air.is_liquid)

        self.run_ok("setblock 0 100 0 water")
        water = self.dim.get_block([0, 100, 0])
        self.assertTrue(water.is_liquid)
        self.assertFalse(water.is_air)

    def test_position_is_floor(self):
        block = self.dim.get_block([0, 100, 0])
        block.x = 1.9
        self.assertEqual(block.x, 1)

    def test_serialization_roundtrip(self):
        from main_source.bedrock_edition.GameClass.block import Block
        self.run_ok("setblock 2 100 2 gold_block")
        original = self.dim.get_block([2, 100, 2])
        loaded = Block().deserialization(original.serialization())
        self.assertEqual(loaded.x, original.x)
        self.assertEqual(loaded.y, original.y)
        self.assertEqual(loaded.z, original.z)

    def test_command_block_component(self):
        component = self.game.place_command_block(
            (1600, 100, 1600), "say hi", "repeating", auto=True, delay=2)
        self.assertIsInstance(component, BlockCommandComponent)
        self.assertEqual(component.Command, "say hi")
        self.assertTrue(component.Auto)
        self.assertEqual(component.TickDelay, 2)

        data = component.Block.serialization()
        fresh = self.game.place_command_block((1601, 100, 1600), "", "repeating")
        fresh.from_nbt(data)
        self.assertEqual(fresh.Command, "say hi")
        self.assertEqual(fresh.TickDelay, 2)

    def test_inventory_component_on_chest(self):
        permutation = self.game.sim.SimulatorModule.BlockPermutation("minecraft:chest", {})
        self.dim.set_block_permutation([5, 100, 5], permutation)
        block = self.dim.get_block([5, 100, 5])
        component = block.get_component(BlockInventoryComponent)
        self.assertIsNotNone(component)
        self.assertEqual(component.Container.Size, 27)

    def test_deserialization_requires_coordinates(self):
        from main_source.bedrock_edition.GameClass.block import Block
        from package import python_nbt as nbt
        self.assertIsNone(Block().deserialization(nbt.TAG_Compound({"x": nbt.TAG_Int(1)})))


if __name__ == "__main__":
    unittest.main()
