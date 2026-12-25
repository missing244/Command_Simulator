"""NBT 数据层深测：标签 CRUD、SNBT、字节编码、RootNBT 文件读写。

test_06 盯的是“文件往返不丢信息”，这里补的是每个标签自己的契约：
类型推断、越界、错误输入、大小端、SNBT 解析，以及 RootNBT 的二进制/文本两种入口。
"""

import array
import io
import unittest

import support  # noqa: F401  触发原生扩展打桩
from support import temp_dir
from package import python_nbt as nbt
from package.python_nbt import error as nbt_error


class TagNumberTest(unittest.TestCase):
    def test_number_value_and_type(self):
        self.assertEqual(nbt.TAG_Int(42).value, 42)
        self.assertEqual(nbt.TAG_Int(42).id, 3)
        self.assertEqual(nbt.TAG_Byte(1).unit, "b")
        self.assertEqual(nbt.TAG_Long(7).unit, "l")
        self.assertEqual(nbt.TAG_Float(1.5).type, nbt.TAG.FLOAT)

    def test_number_instances_are_cached(self):
        self.assertIs(nbt.TAG_Int(42), nbt.TAG_Int(42))
        self.assertIs(nbt.TAG_String("same"), nbt.TAG_String("same"))

    def test_number_arithmetic_returns_same_tag_type(self):
        self.assertEqual(nbt.TAG_Int(2) + 3, 5)
        self.assertEqual(nbt.TAG_Int(5) - 2, 3)
        self.assertEqual(nbt.TAG_Int(2) * 3, 6)
        self.assertEqual(nbt.TAG_Int(7) / 2, 3.5)
        self.assertEqual(nbt.TAG_Int(7) // 2, 3)
        self.assertEqual(nbt.TAG_Int(7) % 2, 1)
        self.assertIsInstance(nbt.TAG_Int(2) + 3, nbt.TAG_Int)

    def test_reflected_arithmetic_uses_other_as_left_operand(self):
        self.assertEqual(10 - nbt.TAG_Int(3), 7)
        self.assertEqual(10 / nbt.TAG_Int(4), 2.5)
        self.assertEqual(10 // nbt.TAG_Int(4), 2)
        self.assertEqual(10 % nbt.TAG_Int(4), 2)
        self.assertEqual(10 ** nbt.TAG_Int(2), 100)
        self.assertEqual(10 << nbt.TAG_Int(2), 40)
        self.assertEqual(10 >> nbt.TAG_Int(2), 2)
        self.assertEqual(10 & nbt.TAG_Int(6), 2)
        self.assertEqual(10 ^ nbt.TAG_Int(6), 12)
        self.assertEqual(10 | nbt.TAG_Int(6), 14)

        quotient, remainder = divmod(10, nbt.TAG_Int(3))
        self.assertEqual((quotient, remainder), (3, 1))
        self.assertIsInstance(quotient, nbt.TAG_Int)
        self.assertIsInstance(remainder, nbt.TAG_Int)

    def test_number_comparison(self):
        self.assertTrue(nbt.TAG_Int(2) > 1)
        self.assertTrue(nbt.TAG_Int(2) >= nbt.TAG_Int(2))
        self.assertTrue(nbt.TAG_Int(2) < 3)
        self.assertTrue(nbt.TAG_Int(2) <= 2)
        with self.assertRaises(ValueError):
            nbt.TAG_Int(2) == "2"

    def test_number_snbt(self):
        self.assertEqual(nbt.TAG_Int(42).to_snbt(), "42")
        self.assertEqual(nbt.TAG_Byte(1).to_snbt(), "1b")
        self.assertEqual(nbt.TAG_Long(2).to_snbt(), "2l")
        self.assertEqual(nbt.TAG_Float(1.5).to_snbt(), "1.5f")
        self.assertEqual(nbt.TAG_Double(1.5).to_snbt(), "1.5d")

    def test_number_from_snbt_checks_type(self):
        self.assertEqual(nbt.TAG_Int.from_snbt("42").value, 42)
        with self.assertRaises(Exception):
            nbt.TAG_Int.from_snbt('"text"')

    def test_number_is_immutable(self):
        with self.assertRaises(AttributeError):
            nbt.TAG_Int(1).set_value(2)

    def test_number_tag_can_be_converted_to_float(self):
        self.assertEqual(float(nbt.TAG_Float(1.5)), 1.5)
        self.assertEqual(float(nbt.TAG_Int(2)), 2.0)
        self.assertEqual(float(nbt.TAG_Double(2.25)), 2.25)

    def test_bytes_are_roundtrippable(self):
        for tag in (nbt.TAG_Byte(1), nbt.TAG_Short(2), nbt.TAG_Int(3),
                    nbt.TAG_Long(4), nbt.TAG_Float(1.5), nbt.TAG_Double(2.5)):
            loaded = tag.__class__.from_bytes(tag.to_bytes())
            self.assertEqual(loaded.value, tag.value)


class TagStringTest(unittest.TestCase):
    def test_string_value_length_and_str(self):
        value = nbt.TAG_String("史蒂夫")
        self.assertEqual(value.value, "史蒂夫")
        self.assertEqual(len(value), 3)
        self.assertEqual(str(value), "史蒂夫")
        self.assertEqual(nbt.TAG_String("a") + "b", nbt.TAG_String("ab"))
        self.assertEqual(nbt.TAG_String("a") * 2, nbt.TAG_String("aa"))

    def test_string_rejects_non_string(self):
        with self.assertRaises(TypeError):
            nbt.TAG_String(1)

    def test_unicode_snbt_roundtrip(self):
        tag = nbt.TAG_String("a\"b")
        loaded = nbt.TAG_String.from_snbt(tag.to_snbt())
        self.assertEqual(loaded.value, "a\"b")

    def test_string_bytes_roundtrip(self):
        tag = nbt.TAG_String("hello")
        self.assertEqual(nbt.TAG_String.from_bytes(tag.to_bytes()).value, "hello")


class TagListTest(unittest.TestCase):
    def test_empty_list(self):
        tag = nbt.TAG_List()
        self.assertEqual(len(tag), 0)
        self.assertEqual(tag.to_snbt(), "[]")
        self.assertEqual(tag.get_type(), nbt.TAG.END)

    def test_list_infers_type_when_created_from_tags(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1), nbt.TAG_Int(2)])
        self.assertEqual(tag.get_type(), nbt.TAG.INT)
        self.assertEqual([item.value for item in tag], [1, 2])

    def test_list_rejects_wrong_type(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1)], type=nbt.TAG.INT)
        with self.assertRaises(TypeError):
            tag.append(nbt.TAG_String("x"))

    def test_list_crud(self):
        tag = nbt.TAG_List([], type=nbt.TAG.INT)
        tag.append(nbt.TAG_Int(1))
        tag.append(nbt.TAG_Int(2))
        tag.insert(1, nbt.TAG_Int(3))
        self.assertEqual([item.value for item in tag], [1, 3, 2])
        self.assertIn(nbt.TAG_Int(3), tag)
        self.assertEqual(tag.pop(1).value, 3)
        tag.remove(nbt.TAG_Int(2))
        self.assertEqual([item.value for item in tag], [1])
        tag.clear()
        self.assertEqual(len(tag), 0)

    def test_list_snbt_roundtrip(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1), nbt.TAG_Int(2)], type=nbt.TAG.INT)
        self.assertEqual(tag.to_snbt(), "[1,2]")
        loaded = nbt.TAG_List.from_snbt("[1,2,3]")
        self.assertEqual([item.value for item in loaded], [1, 2, 3])

    def test_nested_list(self):
        outer = nbt.TAG_List([], type=nbt.TAG.LIST)
        outer.append(nbt.TAG_List([nbt.TAG_Int(1)]))
        self.assertEqual(outer[0][0].value, 1)

    def test_list_bytes_roundtrip(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1), nbt.TAG_Int(2)], type=nbt.TAG.INT)
        loaded = nbt.TAG_List.from_bytes(tag.to_bytes())
        self.assertEqual([item.value for item in loaded], [1, 2])

    def test_list_merge_order_and_empty_operand(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1)])
        self.assertEqual([item.value for item in tag + [nbt.TAG_Int(2)]], [1, 2])
        self.assertEqual([item.value for item in tag + nbt.TAG_List()], [1])
        self.assertEqual([item.value for item in nbt.TAG_List() + tag], [1])

    def test_list_slice_reversed_and_copy(self):
        tag = nbt.TAG_List([nbt.TAG_Int(1), nbt.TAG_Int(2), nbt.TAG_Int(3)])
        sliced = tag[0:2]
        self.assertIsInstance(sliced, nbt.TAG_List)
        self.assertEqual([item.value for item in sliced], [1, 2])
        self.assertEqual([item.value for item in reversed(tag)], [3, 2, 1])

        tag.reversed()
        self.assertEqual([item.value for item in tag], [3, 2, 1])

        copied = tag.copy()
        copied.append(nbt.TAG_Int(4))
        self.assertEqual([item.value for item in tag], [3, 2, 1])

        rebuilt = nbt.TAG_List(tag)
        rebuilt.append(nbt.TAG_Int(5))
        self.assertEqual([item.value for item in tag], [3, 2, 1])


class TagCompoundTest(unittest.TestCase):
    def setUp(self):
        self.tag = nbt.TAG_Compound({
            "name": nbt.TAG_String("Steve"),
            "level": nbt.TAG_Int(42),
            "alive": nbt.TAG_Byte(1),
        })

    def test_mapping_interface(self):
        self.assertEqual(len(self.tag), 3)
        self.assertEqual(self.tag["level"].value, 42)
        self.assertIn("name", self.tag)
        self.assertEqual(set(self.tag.keys()), {"name", "level", "alive"})
        self.assertEqual({key for key in self.tag}, {"name", "level", "alive"})
        self.assertEqual(self.tag.get("nope", None), None)

    def test_set_and_delete(self):
        self.tag["extra"] = nbt.TAG_Double(1.5)
        self.assertEqual(self.tag["extra"].value, 1.5)
        del self.tag["extra"]
        self.assertNotIn("extra", self.tag)

    def test_constructor_validates_values(self):
        with self.assertRaises(TypeError):
            nbt.TAG_Compound({"bad": 1})
        with self.assertRaises(TypeError):
            nbt.TAG_Compound({1: nbt.TAG_Int(1)})

    def test_snbt(self):
        self.assertEqual(self.tag.to_snbt(), '{name:"Steve",level:42,alive:1b}')
        loaded = nbt.TAG_Compound.from_snbt(self.tag.to_snbt())
        self.assertEqual(loaded["name"].value, "Steve")
        self.assertEqual(loaded["level"].value, 42)

    def test_pretty_snbt(self):
        pretty = self.tag.to_snbt(Format=True, size=2)
        self.assertIn("\n", pretty)
        self.assertIn("  name:", pretty)

    def test_copy_is_independent(self):
        copied = self.tag.copy()
        copied["level"] = nbt.TAG_Int(99)
        self.assertEqual(self.tag["level"].value, 42)
        self.assertEqual(copied["level"].value, 99)

    def test_bytes_roundtrip(self):
        loaded = nbt.TAG_Compound.from_bytes(self.tag.to_bytes())
        self.assertEqual(loaded["name"].value, "Steve")
        self.assertEqual(loaded["level"].value, 42)

    def test_get_info(self):
        self.assertIn("TAG_Compound", self.tag.get_info())
        self.assertIn("3 items", self.tag.get_info(True))

    def test_assignment_and_setdefault_validate_values(self):
        with self.assertRaises(TypeError):
            self.tag["bad"] = 1
        with self.assertRaises(TypeError):
            self.tag.setdefault("bad", 1)
        self.assertIs(self.tag.setdefault("level", None), self.tag["level"])
        self.assertNotIn("bad", self.tag)

    def test_set_value_rejects_list_and_array(self):
        with self.assertRaises(TypeError):
            self.tag.set_value([nbt.TAG_Int(1)])
        with self.assertRaises(TypeError):
            self.tag.set_value(nbt.TAG_List([nbt.TAG_Int(1)]))
        with self.assertRaises(TypeError):
            self.tag.set_value(nbt.TAG_IntArray([1]))
        self.assertEqual(self.tag["level"].value, 42)


class TagArrayTest(unittest.TestCase):
    def test_from_array(self):
        for tag_type, typecode in (
            (nbt.TAG_ByteArray, "b"),
            (nbt.TAG_IntArray, "i"),
            (nbt.TAG_LongArray, "q"),
        ):
            tag = tag_type(array.array(typecode, [1, 2, 3]))
            self.assertEqual(list(tag), [1, 2, 3])
            self.assertIn(";", tag.to_snbt())

    def test_from_snbt(self):
        byte_array = nbt.TAG_ByteArray.from_snbt("[B;1b,2b,3b]")
        self.assertEqual(list(byte_array), [1, 2, 3])
        int_array = nbt.TAG_IntArray.from_snbt("[I;1,2,3]")
        self.assertEqual(list(int_array), [1, 2, 3])

    def test_out_of_range_value_is_rejected(self):
        tag = nbt.TAG_ByteArray()
        with self.assertRaises(ValueError):
            tag.append(999)

    def test_bytes_roundtrip(self):
        tag = nbt.TAG_IntArray(array.array("i", [1, 2, 3]))
        loaded = nbt.TAG_IntArray.from_bytes(tag.to_bytes())
        self.assertEqual(list(loaded), [1, 2, 3])

    def test_array_can_be_built_from_list(self):
        cases = (
            (nbt.TAG_ByteArray, "[B;1b,2b,3b]"),
            (nbt.TAG_IntArray, "[I;1,2,3]"),
            (nbt.TAG_LongArray, "[L;1l,2l,3l]"),
        )
        for tag_type, expected in cases:
            tag = tag_type([1, 2, 3])
            self.assertEqual(list(tag), [1, 2, 3])
            self.assertEqual(tag.to_snbt(), expected)

        tag = nbt.TAG_IntArray([1, 2, 3])
        tag.set_value([4, 5])
        self.assertEqual(list(tag), [4, 5])

    def test_array_merge_reversed_and_copy(self):
        tag = nbt.TAG_IntArray([1, 2, 3])
        self.assertEqual(list(tag + [4]), [1, 2, 3, 4])
        self.assertEqual(list(reversed(tag)), [3, 2, 1])

        tag.reversed()
        self.assertEqual(list(tag), [3, 2, 1])
        copied = tag.copy()
        copied.append(4)
        self.assertEqual(list(tag), [3, 2, 1])


class SnbtTest(unittest.TestCase):
    def test_typed_values(self):
        tag = nbt.TAG_Compound.from_snbt('{b:1b,s:2s,i:3,l:4l,f:1f,d:2d,str:"x"}')
        self.assertEqual(tag["b"].type, nbt.TAG.BYTE)
        self.assertEqual(tag["s"].type, nbt.TAG.SHORT)
        self.assertEqual(tag["i"].type, nbt.TAG.INT)
        self.assertEqual(tag["l"].type, nbt.TAG.LONG)
        self.assertEqual(tag["f"].type, nbt.TAG.FLOAT)
        self.assertEqual(tag["d"].type, nbt.TAG.DOUBLE)
        self.assertEqual(tag["str"].value, "x")

    def test_decimal_float_snbt_is_supported(self):
        cases = (
            ("{f:1.5f}", "f", 1.5, nbt.TAG.FLOAT),
            ("{d:2.5d}", "d", 2.5, nbt.TAG.DOUBLE),
            ("{u:3.5}", "u", 3.5, nbt.TAG.DOUBLE),
            ("{n:-0.5}", "n", -0.5, nbt.TAG.DOUBLE),
            ("{m:.5}", "m", 0.5, nbt.TAG.DOUBLE),
            ("{t:1.}", "t", 1.0, nbt.TAG.DOUBLE),
        )
        for text, key, expected, expected_type in cases:
            value = nbt.TAG_Compound.from_snbt(text)[key]
            self.assertEqual(value.type, expected_type, text)
            self.assertEqual(value.value, expected, text)

    def test_quoted_keys(self):
        tag = nbt.TAG_Compound.from_snbt('{"key with space":1}')
        self.assertEqual(tag["key with space"].value, 1)

    def test_nested_structures(self):
        tag = nbt.TAG_Compound.from_snbt('{a:{b:[1,2,3]},c:[{x:1},{x:2}]}')
        self.assertEqual(tag["a"]["b"][2].value, 3)
        self.assertEqual(tag["c"][1]["x"].value, 2)

    def test_malformed_snbt_raises(self):
        for text in ('{a:}', '{a:1', '{a 1}', '[1,2'):
            with self.assertRaises(Exception):
                nbt.TAG_Compound.from_snbt(text)

    def test_string_escape_roundtrips(self):
        values = (
            "a\tb",
            "a\bb",
            "a\fb",
            "a\u0001b",
            "你好",
            'quote"and\'s\\slash',
            "trailing\\",
            "\U0001F600",
        )
        for value in values:
            tag = nbt.TAG_String(value)
            self.assertEqual(nbt.TAG_String.from_snbt(tag.to_snbt()).value, value)

    def test_unicode_escape_inputs(self):
        self.assertEqual(
            nbt.TAG_String.from_snbt(r'"\u4f60\u597d"').value,
            "你好",
        )
        self.assertEqual(
            nbt.TAG_String.from_snbt(r'"\uD83D\uDE00"').value,
            "😀",
        )
        self.assertEqual(
            nbt.TAG_String.from_snbt(r'"\t\b\f"').value,
            "\t\b\f",
        )
        with self.assertRaises(nbt_error.SnbtParseError):
            nbt.TAG_String.from_snbt(r'"\q"')

    def test_key_escape_roundtrips(self):
        for key in ("a\\b", 'a"b', "a'b", "line\nkey", "\u0001", "a\tb"):
            tag = nbt.TAG_Compound({key: nbt.TAG_Int(1)})
            loaded = nbt.TAG_Compound.from_snbt(tag.to_snbt())
            self.assertEqual(loaded[key].value, 1)


class BuilderTest(unittest.TestCase):
    def test_nested_builder(self):
        node = nbt.NBT_Builder()
        tag = node.compound(
            name=node.string("Steve"),
            level=node.int(3),
            pos=node.compound(x=node.float(1.0), y=node.float(2.0), z=node.float(3.0)),
            items=node.list(node.string("a"), node.string("b")),
        ).build()
        self.assertEqual(tag["name"].value, "Steve")
        self.assertEqual(tag["pos"]["z"].value, 3.0)
        self.assertEqual([item.value for item in tag["items"]], ["a", "b"])

    def test_key_proxy(self):
        node = nbt.NBT_Builder()
        tag = node.compound(value=node.key("minecraft:custom").byte(1)).build()
        self.assertEqual(tag["minecraft:custom"].value, 1)
        self.assertNotIn("value", tag)

    def test_builder_type_errors(self):
        node = nbt.NBT_Builder()
        with self.assertRaises(TypeError):
            node.compound(bad="not a node")
        with self.assertRaises(TypeError):
            node.int("not an int")


class RootNbtTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir("nbt-root-")
        self.root = nbt.RootNBT(nbt.TAG_Compound({
            "name": nbt.TAG_String("史蒂夫"),
            "level": nbt.TAG_Int(42),
        }), "root")

    def test_binary_roundtrip_for_all_compressions_and_orders(self):
        for zip_mode in ("none", "gzip", "zlib"):
            for byteorder in ("little", "big"):
                data = self.root.to_nbt(zip_mode=zip_mode, byteorder=byteorder)
                loaded = nbt.RootNBT.from_nbt(data, zip_mode=zip_mode, byteorder=byteorder)
                self.assertEqual(loaded.get_root_name(), "root")
                self.assertEqual(loaded["name"].value, "史蒂夫")
                self.assertEqual(loaded["level"].value, 42)

    def test_file_roundtrip(self):
        path = self.tmp / "data.nbt"
        nbt.write_to_nbt_file(path, self.root, "gzip", "little")
        loaded = nbt.read_from_nbt_file(path, "gzip", "little")
        self.assertEqual(loaded["level"].value, 42)

    def test_dat_roundtrip(self):
        data = self.root.to_dat()
        loaded = nbt.RootNBT.from_dat(data)
        self.assertEqual(loaded["level"].value, 42)

    def test_snbt_target_stream(self):
        buffer = io.StringIO()
        self.root.to_snbt(buffer)
        self.assertEqual(buffer.getvalue(), 'root:{name:"史蒂夫",level:42}')

    def test_snbt_roundtrip_with_root_name(self):
        loaded = nbt.RootNBT.from_snbt('root:{name:"史蒂夫",level:42}')
        self.assertEqual(loaded.get_root_name(), "root")
        self.assertEqual(loaded["level"].value, 42)

    def test_snbt_returns_text_when_no_target(self):
        self.assertEqual(self.root.to_snbt(), 'root:{name:"史蒂夫",level:42}')
        formatted = self.root.to_snbt(format=True)
        self.assertIn("root:", formatted)
        self.assertIn("\n", formatted)

    def test_non_seekable_stream_is_rejected(self):
        class NonSeekable(io.BytesIO):
            def seekable(self):
                return False

        with self.assertRaises(nbt_error.NbtBufferError):
            nbt.RootNBT.from_nbt(NonSeekable(b""))

    def test_module_level_reader_auto_detects_compression(self):
        data = self.root.to_nbt(zip_mode="gzip")
        loaded = nbt.read_from_nbt_file(io.BytesIO(data))
        self.assertEqual(loaded["level"].value, 42)

    def test_root_tag_must_be_compound_or_list(self):
        with self.assertRaises(TypeError):
            nbt.RootNBT(nbt.TAG_Int(1))

    def test_root_name_must_be_string(self):
        with self.assertRaises(TypeError):
            nbt.RootNBT(nbt.TAG_Compound(), 1)

    def test_mapping_interface(self):
        self.assertEqual(len(self.root), 2)
        self.assertIn("name", self.root)
        self.assertEqual(self.root["level"].value, 42)
        self.assertEqual(set(self.root.keys()), {"name", "level"})
        self.assertEqual(self.root.get_tag()["level"].value, 42)

    def test_missing_file_raises(self):
        with self.assertRaises(nbt_error.NbtFileError):
            nbt.read_from_nbt_file(self.tmp / "missing.nbt")

    def test_garbage_bytes_raise(self):
        with self.assertRaises(Exception):
            nbt.RootNBT.from_nbt(b"not nbt at all")


if __name__ == "__main__":
    unittest.main()
