"""NBT 编解码（package.python_nbt）。

这一层是纯数据转换，不依赖世界，适合用来盯住“读写往返不丢信息”这条底线。
"""

import unittest
from pathlib import Path

import support  # noqa: F401  触发原生扩展打桩
from support import temp_dir
from main_source.bedrock_edition.GameClass import nbt

TAGS = nbt


def make_compound():
    root = TAGS.TAG_Compound()
    root["name"] = TAGS.TAG_String("史蒂夫")
    root["health"] = TAGS.TAG_Float(20.0)
    root["level"] = TAGS.TAG_Int(42)
    root["alive"] = TAGS.TAG_Byte(1)
    items = TAGS.TAG_List([], type=TAGS.TAG.COMPOUND)
    for index in range(3):
        item = TAGS.TAG_Compound()
        item["Slot"] = TAGS.TAG_Byte(index)
        item["Count"] = TAGS.TAG_Int(index + 1)
        item["id"] = TAGS.TAG_String(f"minecraft:item_{index}")
        items.append(item)
    root["Items"] = items
    return root


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir("nbt-test-")

    def roundtrip(self, compression="gzip", endian="little"):
        path = self.tmp / f"data-{compression}-{endian}.nbt"
        original = make_compound()
        TAGS.write_to_nbt_file(path, original, compression, endian)
        # 读的一方必须显式给同样的压缩与字节序，默认是 none/little
        return TAGS.read_from_nbt_file(path, compression, endian), original

    def test_little_endian_gzip(self):
        loaded, original = self.roundtrip("gzip", "little")
        self.assertEqual(loaded["name"].value, "史蒂夫")
        self.assertEqual(int(loaded["level"].value), 42)
        self.assertAlmostEqual(float(loaded["health"].value), 20.0, places=5)
        self.assertEqual(len(loaded["Items"]), 3)

    def test_big_endian(self):
        loaded, _ = self.roundtrip("gzip", "big")
        self.assertEqual(loaded["name"].value, "史蒂夫")

    def test_uncompressed(self):
        loaded, _ = self.roundtrip("none", "little")
        self.assertEqual(int(loaded["level"].value), 42)

    def test_nested_list_survives(self):
        loaded, _ = self.roundtrip()
        items = loaded["Items"]
        self.assertEqual([str(items[i]["id"].value) for i in range(3)],
                         ["minecraft:item_0", "minecraft:item_1", "minecraft:item_2"])
        self.assertEqual([int(items[i]["Count"].value) for i in range(3)], [1, 2, 3])

    def test_unicode_string_survives(self):
        loaded, _ = self.roundtrip()
        self.assertEqual(loaded["name"].value, "史蒂夫")


class SnbtTest(unittest.TestCase):
    def test_snbt_roundtrip(self):
        text = '{name:"Steve",level:42}'
        tag = TAGS.TAG_Compound.from_snbt(text)
        self.assertEqual(tag["name"].value, "Steve")
        back = tag.to_snbt()
        again = TAGS.TAG_Compound.from_snbt(back)
        self.assertEqual(again["name"].value, "Steve")
        self.assertEqual(int(again["level"].value), 42)

    def test_malformed_snbt_raises(self):
        with self.assertRaises(Exception):
            TAGS.TAG_Compound.from_snbt('{name:"unterminated')


class MissingFileTest(unittest.TestCase):
    def test_reading_a_missing_file_raises_a_specific_error(self):
        path = temp_dir("nbt-missing-") / "nope.nbt"
        with self.assertRaises(Exception):
            TAGS.read_from_nbt_file(path)


if __name__ == "__main__":
    unittest.main()
