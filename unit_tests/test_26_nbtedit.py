"""NBTedit 的纯数据部分（expand_pack/NBTedit/Blocks.py）：稀疏三维数组与方块对象。"""

import unittest

import support  # noqa: F401
from expand_pack.NBTedit import Blocks
from package import python_nbt as nbt


class SparseArrayTest(unittest.TestCase):
    def test_set_value_grows_array(self):
        array = []
        Blocks.SetArrayValue("a", array, {"x": 2, "y": 1, "z": 0})
        self.assertEqual(Blocks.GetArrayValue(array, {"x": 2, "y": 1, "z": 0}), "a")
        self.assertEqual(Blocks.GetArraySize(array), [3, 2, 1])

    def test_get_missing_returns_none(self):
        self.assertIsNone(Blocks.GetArrayValue([], {"x": 0, "y": 0, "z": 0}))
        self.assertIsNone(Blocks.GetArrayValue([[]], {"x": 0, "y": 1, "z": 0}))

    def test_set_overwrites(self):
        array = []
        Blocks.SetArrayValue(1, array, {"x": 0, "y": 0, "z": 0})
        Blocks.SetArrayValue(2, array, {"x": 0, "y": 0, "z": 0})
        self.assertEqual(Blocks.GetArrayValue(array, {"x": 0, "y": 0, "z": 0}), 2)

    def test_size_uses_max_dimensions(self):
        array = [[[1, 2, 3]], [[1]]]
        self.assertEqual(Blocks.GetArraySize(array), [2, 1, 3])


class NbtEditBlockTest(unittest.TestCase):
    def test_block_state_parser(self):
        block = Blocks.Block("stone", '["color"="red"]')
        self.assertEqual(block.BlockStates, {"color": "red"})

    def test_missing_states(self):
        block = Blocks.Block("stone")
        self.assertIsNone(block.BlockStates)
        self.assertIsNone(block.BlockData)

    def test_bdx_command_nbt(self):
        nbt_data = {
            "command": "say hi",
            "customName": "test",
            "executeOnFirstTick": 1,
            "tickdelay": 2,
            "trackOutput": 1,
            "needsRedstone": 0,
            "conditional": 0,
        }
        block = Blocks.Block("command_block", Mode="bdx", Type="BlockEntity",
                             Name="Command", NBT=nbt_data)
        self.assertEqual(block.BlockNBT["Command"].value, "say hi")
        self.assertEqual(block.BlockNBT["TickDelay"].value, 2)
        self.assertEqual(block.BlockNBT["id"].value, "CommandBlock")

    def test_nbt_mode_keeps_supplied_tag(self):
        tag = nbt.TAG_Compound({"x": nbt.TAG_Int(1)})
        block = Blocks.Block("chest", Mode="NBT", NBT=tag)
        self.assertIs(block.BlockNBT, tag)

    def test_get_class_name(self):
        self.assertEqual(Blocks.GetClassName(Blocks.Block("stone")), "Block")


if __name__ == "__main__":
    unittest.main()
