"""结构层：CommonStructure 的坐标/调色板语义，以及各结构编码器的往返。

test_08 只覆盖了 mcstructure 的主路径；这里把 MCStructureManage 里
“能编码也能解码”的格式全部跑一遍，并单独锁住 CommonStructure 的容器行为。
"""

import io
import unittest

import _bootstrap
import support  # noqa: F401  触发原生扩展打桩
import package.MCStructureManage as M
from package import python_nbt as nbt


def build_structure():
    structure = M.CommonStructure((2, 1, 2))
    structure.set_block(0, 0, 0, M.Block("minecraft:stone", {}))
    structure.set_block(1, 0, 0, M.Block("minecraft:stone", {}))
    structure.set_block(0, 0, 1, M.Block("minecraft:stone", {}))
    structure.set_block(1, 0, 1, M.Block("minecraft:glass", {}))
    return structure


def blocked_names(structure):
    return [structure.get_block(x, 0, z).name for x in range(2) for z in range(2)]


class BlockObjectTest(unittest.TestCase):
    def test_blocks_are_cached(self):
        self.assertIs(M.Block("stone", {}), M.Block("stone", {}))
        self.assertIsNot(M.Block("stone", {}), M.Block("glass", {}))

    def test_states_and_waterlog(self):
        block = M.Block("stone_button", {"facing_direction": 1}, waterlogged=True)
        self.assertEqual(block.name, "minecraft:stone_button")
        self.assertEqual(block.states["facing_direction"], 1)
        self.assertTrue(block.waterlogged)
        self.assertTrue(block.blockString.startswith("minecraft:stone_button["))

    def test_equality_and_hash(self):
        first = M.Block("stone", {})
        second = M.Block("stone", {})
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertNotEqual(M.Block("stone", {}, waterlogged=True), first)

    def test_nbt_roundtrip_preserves_name(self):
        original = M.Block("minecraft:stone_button", {"facing_direction": 2})
        loaded = M.Block.from_nbt(original.to_nbt())
        self.assertEqual(loaded.name, original.name)

    def test_nbt_roundtrip_preserves_states(self):
        original = M.Block("minecraft:stone_button", {"facing_direction": 2})
        loaded = M.Block.from_nbt(original.to_nbt())
        self.assertEqual(dict(loaded.states), dict(original.states))

    def test_data_value_is_exposed(self):
        block = M.Block("stone", {})
        self.assertIsInstance(block.dataValue, tuple)
        self.assertEqual(len(block.dataValue), 2)

    def test_immutable(self):
        block = M.Block("stone", {})
        with self.assertRaises(Exception):
            block.name = "minecraft:dirt"
        with self.assertRaises(Exception):
            del block.name


class CommonStructureTest(unittest.TestCase):
    def test_initial_state(self):
        structure = M.CommonStructure((2, 3, 4))
        self.assertEqual(tuple(structure.size), (2, 3, 4))
        self.assertEqual(len(structure.block_index), 24)
        self.assertEqual(tuple(structure.origin), (0, 0, 0))
        self.assertEqual(len(structure.block_palette), 0)

    def test_set_and_get_block(self):
        structure = M.CommonStructure((2, 1, 2))
        stone = M.Block("stone", {})
        structure.set_block(0, 0, 0, stone)
        structure.set_block(1, 0, 1, M.Block("glass", {}))
        self.assertIs(structure.get_block(0, 0, 0), stone)
        self.assertEqual(structure.get_block(1, 0, 1).name, "minecraft:glass")
        self.assertIsNone(structure.get_block(2, 0, 0))
        self.assertIsNone(structure.get_block(0, 1, 0))
        self.assertIsNone(structure.get_block(0, 0, 2))

    def test_out_of_range_write_is_rejected(self):
        structure = M.CommonStructure((1, 1, 1))
        for position in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0)):
            with self.assertRaises(ValueError, msg=position):
                structure.set_block(*position, M.Block("stone", {}))

    def test_palette_dedupes_equal_blocks(self):
        structure = M.CommonStructure((3, 1, 1))
        structure.set_block(0, 0, 0, M.Block("stone", {}))
        structure.set_block(1, 0, 0, M.Block("stone", {}))
        structure.set_block(2, 0, 0, M.Block("glass", {}))
        self.assertEqual(len(structure.block_palette), 2)
        self.assertEqual(structure.count(M.Block("stone", {})), 2)
        self.assertEqual(structure.count(M.Block("glass", {})), 1)
        self.assertEqual(structure.count(M.Block("dirt", {})), 0)

    def test_contain_blocks(self):
        structure = M.CommonStructure((1, 1, 1))
        water = M.Block("minecraft:water", {})
        structure.set_block(0, 0, 0, water)
        structure.set_contain_block(0, 0, 0, M.Block("minecraft:water", {}))
        self.assertEqual(structure.get_contain_block(0, 0, 0), 0)
        self.assertIs(structure.block_palette[0], water)
        self.assertIsNone(structure.get_contain_block(2, 0, 0))

    def test_block_nbt(self):
        structure = M.CommonStructure((1, 1, 1))
        data = nbt.TAG_Compound({"id": nbt.TAG_String("Chest")})
        structure.set_blockNBT(0, 0, 0, data)
        self.assertIs(structure.get_blockNBT(0, 0, 0), data)
        structure.set_blockNBT(0, 0, 0, None)
        self.assertIsNone(structure.get_blockNBT(0, 0, 0))

    def test_size_is_immutable_assignment_but_elements_are_mutable(self):
        structure = M.CommonStructure((1, 1, 1))
        with self.assertRaises(Exception):
            structure.size = (2, 2, 2)
        structure.size[0] = 2
        self.assertEqual(structure.size[0], 2)

    def test_missing_c_api_methods_are_skipped_cleanly(self):
        from package.MCStructureManage import C_API
        native = getattr(C_API, "MCBEStructure_C_API", None)
        if native is None or not hasattr(native, "split_commonstructure"):
            self.skipTest("本机没有 MCBEStructure_C_API 原生扩展")
        structure = build_structure()
        part = structure.split((0, 0, 0), (0, 0, 0))
        self.assertEqual(tuple(part.size), (1, 1, 1))


CODEC_CASES = [
    ("BDX", "bytes"),
    ("KBDX", "bytes"),
    ("MCSTRUCTURE", "bytes"),
    ("MCSTRUCTURE_V1", "bytes"),
    ("MIANYANG_V3", "bytes"),
    ("GANGBAN_V7", "bytes"),
    ("FUHONG_V3", "text"),
    ("FUHONG_V6", "text"),
    ("GANGBAN_V1", "text"),
    ("GANGBAN_V2", "text"),
    ("GANGBAN_V3", "text"),
    ("GANGBAN_V4", "text"),
    ("GANGBAN_V6", "text"),
    ("MIANYANG_V1", "text"),
    ("MIANYANG_V2", "text"),
    ("QINGXU_V1", "text"),
    ("RUNAWAY", "text"),
    ("TIMEBUILDER_V1", "text"),
]


class CodecRoundTripTest(unittest.TestCase):
    def test_supported_codecs_roundtrip(self):
        for name, mode in CODEC_CASES:
            if name == "BDX" and not _bootstrap.HAS_BROTLI:
                continue
            codec = getattr(M.Codecs, name)
            with self.subTest(codec=name):
                writer = io.BytesIO() if mode == "bytes" else io.StringIO()
                build_structure().save_as(writer, codec)
                data = writer.getvalue()
                self.assertTrue(data, name)
                reader = io.BytesIO(data) if mode == "bytes" else io.StringIO(data)
                loaded = M.CommonStructure.from_buffer(reader, codec)
                self.assertEqual(tuple(loaded.size), (2, 1, 2), name)
                self.assertEqual(blocked_names(loaded), [
                    "minecraft:stone", "minecraft:stone", "minecraft:stone", "minecraft:glass",
                ], name)

    def test_codec_is_detected_from_mcstructure_bytes(self):
        writer = io.BytesIO()
        build_structure().save_as(writer, M.Codecs.MCSTRUCTURE)
        kind = M.getStructureType(writer.getvalue())
        self.assertIsNotNone(kind)
        self.assertTrue(issubclass(kind, M.Codecs.CodecsBase))

    @unittest.skipUnless(_bootstrap.HAS_BROTLI, "BDX 依赖 brotli 原生扩展")
    def test_bdx_is_detected(self):
        writer = io.BytesIO()
        build_structure().save_as(writer, M.Codecs.BDX)
        kind = M.getStructureType(writer.getvalue())
        self.assertIs(kind, M.Codecs.BDX)

    def test_unknown_data_returns_no_codec(self):
        self.assertIsNone(M.getStructureType(b"not a structure file"))

    def test_unsupported_encoder_type_is_rejected(self):
        with self.assertRaises(TypeError):
            M.CommonStructure.from_buffer(b"x", dict)

    def test_save_to_a_path(self):
        from support import temp_dir
        path = temp_dir("structure-") / "out.mcstructure"
        build_structure().save_as(str(path), M.Codecs.MCSTRUCTURE)
        loaded = M.CommonStructure.from_buffer(str(path))
        self.assertEqual(blocked_names(loaded), [
            "minecraft:stone", "minecraft:stone", "minecraft:stone", "minecraft:glass",
        ])

    def test_mcstructure_v2_roundtrip(self):
        codec = M.Codecs.MCSTRUCTURE_V2
        writer = io.BytesIO()
        build_structure().save_as(writer, codec)
        loaded = M.CommonStructure.from_buffer(io.BytesIO(writer.getvalue()), codec)
        self.assertEqual(blocked_names(loaded), [
            "minecraft:stone", "minecraft:stone", "minecraft:stone", "minecraft:glass",
        ])

    def test_gangban_v5_roundtrip(self):
        codec = M.Codecs.GANGBAN_V5
        writer = io.StringIO()
        build_structure().save_as(writer, codec)
        loaded = M.CommonStructure.from_buffer(io.StringIO(writer.getvalue()), codec)
        self.assertEqual(tuple(loaded.size), (2, 1, 2))
        self.assertEqual(blocked_names(loaded), [
            "minecraft:stone", "minecraft:stone", "minecraft:stone", "minecraft:glass",
        ])


class StructurePlacementEntityTransformTest(support.GameCase):
    def test_entity_mirror_and_rotation_use_continuous_coordinates(self):
        start = (200, 100, 200)
        dim = self.game.load_chunk(start)
        structure = M.CommonStructure((3, 1, 3))
        structure.block_palette.append(M.Block("minecraft:stone", {}))
        structure.entity_nbt.append(nbt.TAG_Compound({
            "Identifier": nbt.TAG_String("minecraft:zombie"),
            "Pos": nbt.TAG_List([
                nbt.TAG_Float(0.5), nbt.TAG_Float(0.0), nbt.TAG_Float(0.5),
            ]),
            "Rotation": nbt.TAG_List([nbt.TAG_Float(0.0), nbt.TAG_Float(0.0)]),
        }))
        self.game.sim.StructureManage.set_structure(
            "entity_transform", structure, mode="memory"
        )

        cases = (
            ("0_degrees", "x", (202.5, 100.0, 200.5)),
            ("90_degrees", "none", (202.5, 100.0, 200.5)),
            ("180_degrees", "none", (202.5, 100.0, 202.5)),
            ("270_degrees", "none", (200.5, 100.0, 202.5)),
        )
        for rotation, mirror, expected in cases:
            placed = self.game.sim.StructureManage.place_structure(
                "entity_transform", dim, start,
                rotation=rotation, mirror=mirror, include_blocks=False,
            )
            self.assertEqual(len(placed), 1, (rotation, mirror))
            for actual, exp in zip(placed[0].Pos, expected):
                self.assertAlmostEqual(float(actual), exp, places=5)


if __name__ == "__main__":
    unittest.main()
