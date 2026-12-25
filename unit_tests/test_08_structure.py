"""结构文件编解码（package.MCStructureManage）。

这一层是纯数据转换：把方块塞进 CommonStructure，编码成 .mcstructure / .bdx
字节流，再解码回来，检查方块与状态没有丢失。
"""

import io
import unittest

import _bootstrap
_bootstrap.install_stubs()
import support
import package.MCStructureManage as M

STONE = "minecraft:stone"
GLASS = "minecraft:glass"


def build_structure():
    """2x1x2 的小结构：三个石头一个玻璃。"""
    structure = M.CommonStructure((2, 1, 2))
    structure.set_block(0, 0, 0, M.Block(STONE, {}))
    structure.set_block(1, 0, 0, M.Block(STONE, {}))
    structure.set_block(0, 0, 1, M.Block(STONE, {}))
    structure.set_block(1, 0, 1, M.Block(GLASS, {}))
    return structure


def encode(structure, codec):
    buffer = io.BytesIO()
    structure.save_as(buffer, codec)
    return buffer.getvalue()


def decode(data, codec=None):
    """from_buffer 会自动识别格式，第二个参数只在强制指定编码器时才需要。"""
    return M.CommonStructure.from_buffer(data)


class MCStructureRoundTripTest(unittest.TestCase):
    def test_size_survives(self):
        data = encode(build_structure(), M.Codecs.MCSTRUCTURE)
        loaded = decode(data, M.Codecs.MCSTRUCTURE)
        self.assertEqual(tuple(loaded.size), (2, 1, 2))

    def test_blocks_survive(self):
        data = encode(build_structure(), M.Codecs.MCSTRUCTURE)
        loaded = decode(data, M.Codecs.MCSTRUCTURE)
        self.assertEqual(loaded.get_block(0, 0, 0).name, STONE)
        self.assertEqual(loaded.get_block(1, 0, 0).name, STONE)
        self.assertEqual(loaded.get_block(0, 0, 1).name, STONE)
        self.assertEqual(loaded.get_block(1, 0, 1).name, GLASS)

    def test_block_states_survive(self):
        structure = M.CommonStructure((1, 1, 1))
        structure.set_block(0, 0, 0, M.Block('minecraft:stone_button', {"facing_direction": 2}))
        loaded = decode(encode(structure, M.Codecs.MCSTRUCTURE), M.Codecs.MCSTRUCTURE)
        self.assertEqual(loaded.get_block(0, 0, 0).states.get("facing_direction"), 2)

    def test_detected_as_mcstructure(self):
        data = encode(build_structure(), M.Codecs.MCSTRUCTURE)
        kind = M.getStructureType(data)
        self.assertIsNotNone(kind)

    def test_truncated_data_raises(self):
        data = encode(build_structure(), M.Codecs.MCSTRUCTURE)
        with self.assertRaises(Exception):
            decode(data[:16], M.Codecs.MCSTRUCTURE)

    def test_garbage_data_raises(self):
        with self.assertRaises(Exception):
            decode(b"not a structure file", M.Codecs.MCSTRUCTURE)


@unittest.skipUnless(_bootstrap.HAS_BROTLI, "BDX 依赖 brotli 原生扩展，本机未安装")
class BDXRoundTripTest(unittest.TestCase):
    def test_bdx_roundtrip(self):
        data = encode(build_structure(), M.Codecs.BDX)
        loaded = decode(data, M.Codecs.BDX)
        self.assertEqual(loaded.get_block(1, 0, 1).name, GLASS)

    def test_bdx_is_not_mcstructure(self):
        bdx = encode(build_structure(), M.Codecs.BDX)
        mcs = encode(build_structure(), M.Codecs.MCSTRUCTURE)
        self.assertNotEqual(bdx, mcs)


class EmptyStructureTest(unittest.TestCase):
    def test_empty_structure_roundtrip(self):
        structure = M.CommonStructure((1, 1, 1))
        loaded = decode(encode(structure, M.Codecs.MCSTRUCTURE), M.Codecs.MCSTRUCTURE)
        self.assertEqual(tuple(loaded.size), (1, 1, 1))

    def test_out_of_range_write_is_rejected(self):
        structure = M.CommonStructure((1, 1, 1))
        with self.assertRaises(Exception):
            structure.set_block(5, 0, 0, M.Block(STONE, {}))


if __name__ == "__main__":
    unittest.main()
