"""基岩版存档基类型（package.MCBEWorld.BaseType）：物品/方块/方块实体 NBT 与区块键。

这一层只做存档数据的封装，不打开 LevelDB；适合在没有原生存档库的环境里单独验证。
"""

import unittest

import support  # noqa: F401
from package.MCBEWorld import DimensionID
from package.MCBEWorld.BaseType import (
    BlockNbtType, BlockPermutationType, ItemType, OldVersionRunTimeBlock,
    GenerateChunkLevelDBKey,
)
from package.MCBEWorld.BaseType.ChunkType import GenerateSuperflatSubChunk, SubChunkType
from package import python_nbt as nbt


class ItemTypeTest(unittest.TestCase):
    def test_constructor_defaults(self):
        item = ItemType("diamond", 5, 2)
        self.assertEqual(item.Identifier, "minecraft:diamond")
        self.assertEqual(item.Count, 5)
        self.assertEqual(item.DataValue, 2)
        self.assertEqual(item.Damage, 0)
        self.assertEqual(item.Lore, [])
        self.assertEqual(item.Enchantment, {})
        self.assertFalse(item.KeepOnDeath)

    def test_namespaced_id_is_kept(self):
        self.assertEqual(ItemType("minecraft:stone").Identifier, "minecraft:stone")

    def test_nbt_roundtrip(self):
        item = ItemType("diamond", 5)
        item.Name = "My Diamond"
        item.Lore.extend(["line1", "line2"])
        item.Enchantment["sharpness"] = 3
        item.Damage = 2
        item.KeepOnDeath = True
        item.CanDestroy.append("minecraft:stone")

        loaded = ItemType.from_nbt(item.to_nbt())
        self.assertEqual(loaded.Identifier, "minecraft:diamond")
        self.assertEqual(loaded.Count, 5)
        self.assertEqual(loaded.Name, "My Diamond")
        self.assertEqual(loaded.Lore, ["line1", "line2"])
        self.assertEqual(loaded.Enchantment, {"sharpness": 3})
        self.assertEqual(loaded.Damage, 2)
        self.assertTrue(loaded.KeepOnDeath)
        self.assertEqual(loaded.CanDestroy, ["minecraft:stone"])

    def test_extra_nbt_survives(self):
        item = ItemType("diamond")
        item.ExtraNBT["custom"] = nbt.TAG_String("value")
        loaded = ItemType.from_nbt(item.to_nbt())
        self.assertEqual(loaded.ExtraNBT["custom"].value, "value")

    def test_nested_items(self):
        container = ItemType("shulker_box")
        container.Items[0] = ItemType("diamond", 3)
        loaded = ItemType.from_nbt(container.to_nbt())
        self.assertEqual(loaded.Items[0].Identifier, "minecraft:diamond")
        self.assertEqual(loaded.Items[0].Count, 3)

    def test_invalid_nbt(self):
        self.assertIsNone(ItemType.from_nbt(nbt.TAG_Compound()))
        self.assertIsNone(ItemType.from_nbt(nbt.TAG_String("x")))

    def test_item_lock_mode(self):
        item = ItemType("diamond")
        item.ItemLockMode = 1
        self.assertEqual(item.ItemLockMode, "lock_in_slot")
        item.ItemLockMode = "lock_in_inventory"
        self.assertEqual(item.ItemLockMode, "lock_in_inventory")

    def test_unknown_attribute_is_rejected(self):
        with self.assertRaises(Exception):
            ItemType("diamond").Unknown = 1

    def test_assigning_namespaced_identifier_does_not_double_prefix(self):
        item = ItemType("diamond")
        item.Identifier = "minecraft:stone"
        self.assertEqual(item.Identifier, "minecraft:stone")
        item.Identifier = "stone"
        self.assertEqual(item.Identifier, "minecraft:stone")

    def test_copy(self):
        item = ItemType("diamond", 2)
        item.Name = "x"
        item.Lore.extend(["line"])
        item.Enchantment["sharpness"] = 2
        item.Damage = 1
        item.Items[0] = ItemType("coal", 3)
        item.ExtraNBT["custom"] = nbt.TAG_String("v")

        copied = item.copy()
        self.assertIsNot(copied, item)
        self.assertEqual(copied.Identifier, item.Identifier)
        self.assertEqual(copied.Count, item.Count)
        self.assertEqual(copied.Name, "x")
        self.assertEqual(copied.Lore, ["line"])
        self.assertEqual(copied.Enchantment, {"sharpness": 2})
        self.assertEqual(copied.Damage, 1)
        self.assertEqual(copied.Items[0].Identifier, "minecraft:coal")
        self.assertIsNot(copied.Items[0], item.Items[0])
        self.assertEqual(copied.ExtraNBT["custom"].value, "v")

        copied.Name = "changed"
        copied.Items[0].Count = 1
        self.assertEqual(item.Name, "x")
        self.assertEqual(item.Items[0].Count, 3)


class BlockPermutationTypeTest(unittest.TestCase):
    def test_constructor(self):
        block = BlockPermutationType("stone", {})
        self.assertEqual(block.Identifier, "minecraft:stone")
        self.assertEqual(block.States["stone_type"], "stone")
        self.assertFalse(block.Waterlogged)
        self.assertEqual(block.Version, 17959425)

    def test_equality_and_hash(self):
        first = BlockPermutationType("stone", {})
        second = BlockPermutationType("stone", {})
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertNotEqual(first, BlockPermutationType("glass", {}))

    def test_nbt_roundtrip(self):
        original = BlockPermutationType("stone_button", {"facing_direction": 1})
        loaded = BlockPermutationType.from_nbt(original.to_nbt())
        self.assertEqual(loaded.Identifier, original.Identifier)
        self.assertEqual(dict(loaded.States), dict(original.States))

    def test_from_nbt_rejects_missing_name(self):
        self.assertIsNone(BlockPermutationType.from_nbt(nbt.TAG_Compound()))

    def test_immutable(self):
        block = BlockPermutationType("stone", {})
        with self.assertRaises(Exception):
            block.Identifier = "minecraft:dirt"
        with self.assertRaises(Exception):
            del block.Identifier


class BlockNbtTypeTest(unittest.TestCase):
    def test_constructor(self):
        block = BlockNbtType("chest", (1, 2, 3))
        self.assertEqual(block.Identifier, "chest")
        self.assertEqual((block.x, block.y, block.z), (1, 2, 3))
        self.assertEqual(block.CustomName, "")

    def test_nbt_roundtrip(self):
        original = BlockNbtType("chest", (1, 2, 3))
        original.CustomName = "Storage"
        loaded = BlockNbtType.from_nbt(original.to_nbt())
        self.assertEqual(loaded.Identifier, "chest")
        self.assertEqual((loaded.x, loaded.y, loaded.z), (1, 2, 3))
        self.assertEqual(loaded.CustomName, "Storage")

    def test_invalid_nbt(self):
        self.assertIsNone(BlockNbtType.from_nbt(nbt.TAG_Compound()))


class ChunkKeyTest(unittest.TestCase):
    def test_overworld_key_has_no_dimension_field(self):
        self.assertEqual(GenerateChunkLevelDBKey(0, 1, 2),
                         (1).to_bytes(4, "little", signed=True) + (2).to_bytes(4, "little", signed=True))

    def test_other_dimension_key_includes_dimension_and_operation(self):
        key = GenerateChunkLevelDBKey(1, 1, 2, 44)
        self.assertEqual(key, (1).to_bytes(4, "little", signed=True)
                         + (2).to_bytes(4, "little", signed=True)
                         + (1).to_bytes(4, "little", signed=True) + b"\x2c")

    def test_negative_coordinates(self):
        key = GenerateChunkLevelDBKey(0, -1, -2)
        self.assertEqual(int.from_bytes(key[:4], "little", signed=True), -1)
        self.assertEqual(int.from_bytes(key[4:8], "little", signed=True), -2)

    def test_dimension_enum(self):
        self.assertEqual((DimensionID.Overworld, DimensionID.Nether, DimensionID.TheEnd), (0, 1, 2))

    def test_superflat_subchunk(self):
        subchunk = GenerateSuperflatSubChunk()
        self.assertIsInstance(subchunk, SubChunkType)
        self.assertEqual(len(subchunk.BlockIndex), 4096)
        self.assertEqual(len(subchunk.BlockPalette), 4)
        self.assertIn("stone", OldVersionRunTimeBlock)


if __name__ == "__main__":
    unittest.main()
