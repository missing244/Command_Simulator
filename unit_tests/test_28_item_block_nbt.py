"""ItemStack / Block 的 NBT 序列化与反序列化，以及两者的衔接。

重点：

* 序列化 → 反序列化 → 再序列化 必须得到相同的 SNBT（互相可逆）；
* 容器方块里的物品条目必须能被 ``ItemStack.deserialization`` 直接读回，
  且去掉 ``Slot`` 后与 ``ItemStack.serialization()`` 一致（MCBE 的平铺格式）。
"""

import unittest

import support  # noqa: F401
from support import GameCase

from main_source.bedrock_edition.GameClass.block import (
    Block, BlockCommandComponent, BlockInventoryComponent,
)
from main_source.bedrock_edition.GameClass.item import ItemEnchantableComponent
from package import python_nbt as nbt


class ItemStackNbtTest(GameCase):
    """ItemStack.serialization / deserialization 的互逆性。"""

    def setUp(self):
        super().setUp()
        self.ItemStack = self.game.sim.SimulatorModule.ItemStack

    def test_plain_roundtrip_is_stable(self):
        item = self.ItemStack("diamond", 5)
        data = item.serialization()
        loaded = self.ItemStack.deserialization(data)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.Identifier, "minecraft:diamond")
        self.assertEqual(int(loaded.Count), 5)
        self.assertEqual(loaded.serialization().to_snbt(), data.to_snbt())

    def test_components_roundtrip_is_stable(self):
        sword = self.ItemStack("wooden_sword", 1)
        enchant = sword.get_component(ItemEnchantableComponent)
        enchant.set_enchantment_level("sharpness", 3)
        enchant.set_enchantment_level("unbreaking", 2)
        sword.KeepOnDeath = True
        sword.LockMode = "slot"
        sword.CanDestroy = ["minecraft:stone"]
        sword.CanPlaceOn = ["minecraft:dirt"]

        data = sword.serialization()
        loaded = self.ItemStack.deserialization(data)
        self.assertTrue(loaded.KeepOnDeath)
        self.assertEqual(loaded.LockMode, "slot")
        self.assertEqual(loaded.CanDestroy, ["minecraft:stone"])
        self.assertEqual(loaded.CanPlaceOn, ["minecraft:dirt"])
        loaded_enchant = loaded.get_component(ItemEnchantableComponent)
        self.assertTrue(loaded_enchant.has_enchantment("sharpness"))
        self.assertTrue(loaded_enchant.has_enchantment("unbreaking"))
        # __eq__ 比较内部附魔表，等级不一致会失败
        self.assertEqual(loaded_enchant, enchant)
        self.assertEqual(loaded.serialization().to_snbt(), data.to_snbt())

    def test_malformed_enchantment_entries_are_ignored(self):
        item = self.ItemStack("wooden_sword", 1)
        item.get_component(ItemEnchantableComponent).set_enchantment_level("sharpness", 2)
        data = item.serialization()

        ench = data["tag"]["ench"]
        ench.append(nbt.TAG_Compound())                       # 缺 id / lvl
        ench.append(nbt.TAG_Compound({                        # 越界的附魔 id
            "id": nbt.TAG_Short(9999), "lvl": nbt.TAG_Short(1)}))
        ench.append(nbt.TAG_Compound({                        # id 类型不对
            "id": nbt.TAG_String("x"), "lvl": nbt.TAG_Short(1)}))

        loaded = self.ItemStack.deserialization(data)
        component = loaded.get_component(ItemEnchantableComponent)
        self.assertTrue(component.has_enchantment("sharpness"))
        self.assertFalse(component.has_enchantment("unbreaking"))

    def test_air_deserializes_to_none(self):
        self.assertIsNone(self.ItemStack.deserialization(
            nbt.TAG_Compound({"Name": nbt.TAG_String("minecraft:air")})))


class BlockNbtTest(GameCase):
    """Block.serialization / deserialization 的互逆性（含方块实体组件）。"""

    def setUp(self):
        super().setUp()
        self.sim = self.game.sim
        self.BlockPermutation = self.sim.SimulatorModule.BlockPermutation
        self.ItemStack = self.sim.SimulatorModule.ItemStack
        self.dim = self.game.load_chunk((0, 100, 0))

    def fresh_block(self, name, states=None):
        block = Block()
        block.Permutation = self.BlockPermutation(name, states or {})
        return block

    def test_command_block_roundtrip(self):
        component = self.game.place_command_block(
            (1600, 100, 1600), "say hi", "repeating", auto=True, delay=2)
        component.CustomName = "cb"
        data = component.Block.serialization()

        fresh = self.fresh_block(
            "repeating_command_block", dict(component.Block.Permutation.states))
        self.assertIsNotNone(fresh.deserialization(data))
        restored = fresh.get_component(BlockCommandComponent)
        self.assertEqual(restored.Command, "say hi")
        self.assertEqual(restored.CustomName, "cb")
        self.assertEqual(restored.TickDelay, 2)
        self.assertTrue(restored.Auto)
        self.assertEqual((fresh.x, fresh.y, fresh.z), (1600, 100, 1600))
        self.assertEqual(fresh.serialization().to_snbt(), data.to_snbt())

    def test_container_roundtrip_keeps_items(self):
        self.dim.set_block_permutation([3, 100, 3], self.BlockPermutation("minecraft:chest"))
        chest = self.dim.get_block([3, 100, 3])
        inventory = chest.get_component(BlockInventoryComponent)

        sword = self.ItemStack("wooden_sword", 1)
        sword.get_component(ItemEnchantableComponent).set_enchantment_level("sharpness", 2)
        inventory.Container.set_item(0, sword)
        inventory.Container.set_item(1, self.ItemStack("diamond", 3))

        data = chest.serialization()
        fresh = self.fresh_block("minecraft:chest")
        self.assertIsNotNone(fresh.deserialization(data))
        restored = fresh.get_component(BlockInventoryComponent)
        self.assertEqual(restored.Container.Items[0].Identifier, "minecraft:wooden_sword")
        self.assertTrue(restored.Container.Items[0].get_component(ItemEnchantableComponent)
                        .has_enchantment("sharpness"))
        self.assertEqual(int(restored.Container.Items[1].Count), 3)
        self.assertEqual(fresh.serialization().to_snbt(), data.to_snbt())


class ItemBlockInteropTest(GameCase):
    """容器里的物品条目必须和 ItemStack 的 NBT 互相对应。"""

    def setUp(self):
        super().setUp()
        self.sim = self.game.sim
        self.ItemStack = self.sim.SimulatorModule.ItemStack
        self.BlockPermutation = self.sim.SimulatorModule.BlockPermutation
        self.dim = self.game.load_chunk((0, 100, 0))
        self.dim.set_block_permutation([5, 100, 5], self.BlockPermutation("minecraft:chest"))

    def test_container_entry_is_flat_item_nbt(self):
        item = self.ItemStack("diamond_sword", 1)
        item.get_component(ItemEnchantableComponent).set_enchantment_level("sharpness", 2)
        inventory = self.dim.get_block([5, 100, 5]).get_component(BlockInventoryComponent)
        inventory.Container.set_item(0, item)

        entry = self.dim.get_block([5, 100, 5]).serialization()["Items"][0]
        # MCBE 格式：{Slot, Name, Count, Damage, tag...}，而不是 {Slot, Item:{...}}
        self.assertIn("Slot", entry)
        self.assertIn("Name", entry)
        self.assertNotIn("Item", entry)

        item_nbt = item.serialization()
        self.assertEqual(sorted(k for k in entry if k != "Slot"), sorted(item_nbt))
        for key in item_nbt:
            self.assertEqual(entry[key].to_snbt(), item_nbt[key].to_snbt())

        # 整条 entry 可以被 ItemStack.deserialization 直接读回
        loaded = self.ItemStack.deserialization(entry)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.Identifier, "minecraft:diamond_sword")
        self.assertTrue(loaded.get_component(ItemEnchantableComponent)
                        .has_enchantment("sharpness"))

    def test_item_nbt_can_be_wrapped_into_container(self):
        item = self.ItemStack("apple", 7)
        entry = nbt.TAG_Compound({"Slot": nbt.TAG_Byte(2)})
        for key, value in item.serialization().items():
            entry[key] = value
        holder = nbt.TAG_Compound({"Items": nbt.TAG_List([entry], type=nbt.TAG_Compound)})

        fresh = Block()
        fresh.Permutation = self.BlockPermutation("minecraft:chest")
        fresh.get_component(BlockInventoryComponent).from_nbt(holder)
        restored = fresh.get_component(BlockInventoryComponent).Container.Items[2]
        self.assertEqual(restored.Identifier, "minecraft:apple")
        self.assertEqual(int(restored.Count), 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
