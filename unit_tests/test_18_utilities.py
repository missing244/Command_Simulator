"""通用工具模块：JSONC 解析、Msgpack 编解码、SimplePNG 生成。

这三个模块都是“别的包依赖的纯 Python 小工具”，出错时的表现（异常类型、
文件格式）比内部实现更值得锁住。
"""

import io
import json
import struct
import unittest
import zlib

import support  # noqa: F401
from support import temp_dir
from package.Py_module import Jsonc
from package.Py_module.Msgpack import ExtType, Packer, Timestamp, Unpacker, packb, unpackb
from package.Py_module.SimplePNG import SimplePNG


class JsoncParseStringTest(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(Jsonc.JsoncParser.parse_str('{"a": 1}'), {"a": 1})

    def test_line_comments(self):
        data = Jsonc.JsoncParser.parse_str('// comment\n{"a": 1}')
        self.assertEqual(data, {"a": 1})

    def test_block_comments(self):
        data = Jsonc.JsoncParser.parse_str('{"a": /* inline */ 1}')
        self.assertEqual(data, {"a": 1})

    def test_comment_markers_inside_strings_are_kept(self):
        data = Jsonc.JsoncParser.parse_str('{"url": "https://example.com//path"}')
        self.assertEqual(data["url"], "https://example.com//path")

    def test_escaped_quotes_do_not_expose_comment_markers(self):
        text = '{"a": "quote \\" // keep /* keep */"}'
        data = Jsonc.JsoncParser.parse_str(text)
        self.assertEqual(data, {"a": 'quote " // keep /* keep */'})

    def test_instance_call_and_empty_string(self):
        self.assertEqual(Jsonc.JsoncParser().parse_str('{"a": 1}'), {"a": 1})
        with self.assertRaises(Jsonc.FunctionParameterError):
            Jsonc.JsoncParser.parse_str("")

    def test_non_string_parameter(self):
        with self.assertRaises(Jsonc.FunctionParameterError):
            Jsonc.JsoncParser.parse_str(123)

    def test_malformed_json(self):
        with self.assertRaises(Jsonc.ParserError):
            Jsonc.JsoncParser.parse_str('{"a": }')


class JsoncFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir("jsonc-")

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_parse_jsonc_file(self):
        path = self.write("a.jsonc", '// header\n{"a": 1}')
        self.assertEqual(Jsonc.JsoncParser.parse_file(path), {"a": 1})

    def test_parse_json_file(self):
        path = self.write("a.json", '{"a": 1}')
        self.assertEqual(Jsonc.JsoncParser.parse_file(path), {"a": 1})

    def test_missing_file(self):
        with self.assertRaises(Jsonc.FileError):
            Jsonc.JsoncParser.parse_file(self.tmp / "missing.jsonc")

    def test_unsupported_extension(self):
        path = self.write("a.txt", "{}")
        with self.assertRaises(Jsonc.FileError):
            Jsonc.JsoncParser.parse_file(path)

    def test_convert_to_json(self):
        path = self.write("a.jsonc", '/* x */ {"a": 1}')
        Jsonc.JsoncParser.convert_to_json(path)
        target = self.tmp / "a.json"
        self.assertTrue(target.exists())
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"a": 1})
        self.assertTrue(path.exists())

    def test_convert_to_json_can_remove_source(self):
        path = self.write("b.jsonc", '{"b": 2}')
        Jsonc.JsoncParser.convert_to_json(path, remove_file=True)
        self.assertFalse(path.exists())
        self.assertTrue((self.tmp / "b.json").exists())

    def test_convert_to_json_refuses_existing_target(self):
        path = self.write("c.jsonc", '{"c": 3}')
        (self.tmp / "c.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(Jsonc.FileError):
            Jsonc.JsoncParser.convert_to_json(path)

    def test_convert_to_json_keeps_source_when_target_exists(self):
        path = self.write("e.jsonc", '{"e": 5}')
        target = self.tmp / "e.json"
        target.write_text("{}", encoding="utf-8")
        with self.assertRaises(Jsonc.FileError):
            Jsonc.JsoncParser.convert_to_json(path, remove_file=True)
        self.assertTrue(path.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "{}")

    def test_convert_to_jsonc(self):
        path = self.write("d.json", '{"d": 4}')
        Jsonc.JsoncParser.convert_to_jsonc(path)
        self.assertTrue((self.tmp / "d.jsonc").exists())

    def test_convert_to_jsonc_keeps_source_when_target_exists(self):
        path = self.write("f.json", '{"f": 6}')
        target = self.tmp / "f.jsonc"
        target.write_text("{}", encoding="utf-8")
        with self.assertRaises(Jsonc.FileError):
            Jsonc.JsoncParser.convert_to_jsonc(path, remove_file=True)
        self.assertTrue(path.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "{}")

    def test_convert_to_jsonc_can_remove_source(self):
        path = self.write("g.json", '{"g": 7}')
        Jsonc.JsoncParser.convert_to_jsonc(path, remove_file=True)
        self.assertFalse(path.exists())
        self.assertTrue((self.tmp / "g.jsonc").exists())


class MsgpackTest(unittest.TestCase):
    def test_primitives(self):
        for value in (None, True, False, 0, 1, -1, 127, 128, -128, 1.5, "text", b"bytes"):
            self.assertEqual(unpackb(packb(value)), value)

    def test_containers(self):
        value = {"a": [1, 2, 3], "b": {"c": "d"}, "e": None}
        self.assertEqual(unpackb(packb(value)), value)

    def test_empty_containers(self):
        self.assertEqual(unpackb(packb([])), [])
        self.assertEqual(unpackb(packb({})), {})

    def test_ext_type_roundtrip(self):
        packed = packb(ExtType(42, b"data"))
        unpacked = unpackb(packed)
        self.assertIsInstance(unpacked, ExtType)
        self.assertEqual(unpacked.code, 42)
        self.assertEqual(unpacked.data, b"data")

    def test_timestamp_roundtrip(self):
        stamp = Timestamp(1700000000, 123)
        unpacked = unpackb(packb(stamp))
        self.assertEqual(unpacked, stamp)

    def test_packer_and_unpacker(self):
        packer = Packer()
        data = packer.pack(1) + packer.pack("two")
        unpacker = Unpacker()
        unpacker.feed(data)
        self.assertEqual(list(unpacker), [1, "two"])

    def test_unpacker_stream_api(self):
        unpacker = Unpacker(io.BytesIO(packb([1, 2])))
        self.assertEqual(unpacker.unpack(), [1, 2])

    def test_extra_data_raises(self):
        from package.Py_module.Msgpack import ExtraData
        with self.assertRaises(ExtraData):
            unpackb(packb(1) + b"\x00")

    def test_invalid_data_raises(self):
        from package.Py_module.Msgpack import UnpackValueError
        with self.assertRaises(UnpackValueError):
            unpackb(b"\xc1")


class SimplePngTest(unittest.TestCase):
    def test_properties(self):
        image = SimplePNG(3, 2)
        self.assertEqual(image.width, 3)
        self.assertEqual(image.height, 2)
        self.assertEqual(image.size, (3, 2))
        self.assertEqual(len(image.memory_view), (3 * 4 + 1) * 2)

    def test_pixel_roundtrip(self):
        image = SimplePNG(2, 2)
        image.set_pixel(1, 1, (10, 20, 30, 0.5))
        pixel = image.get_pixel(1, 1)
        self.assertEqual(pixel[:3], (10, 20, 30))
        self.assertAlmostEqual(pixel[3], 0.5, places=2)

    def test_float_dimensions_are_floored_consistently(self):
        image = SimplePNG(2.9, 3.1)
        self.assertEqual(image.size, (2, 3))
        self.assertEqual(len(image.memory_view), (2 * 4 + 1) * 3)

    def test_pixel_bounds_are_checked(self):
        image = SimplePNG(2, 2)
        for x, y in ((-1, 0), (2, 0), (0, -1), (0, 2)):
            with self.assertRaises(IndexError):
                image.get_pixel(x, y)
            with self.assertRaises(IndexError):
                image.set_pixel(x, y, (0, 0, 0, 1))

    def test_resize_accepts_float_dimensions(self):
        image = SimplePNG(2, 2)
        scaled = image.resize(4.9, 3.1)
        self.assertEqual(scaled.size, (4, 3))

    def test_save_as_rejects_bytes(self):
        with self.assertRaises(TypeError):
            SimplePNG(1, 1).save_as(b"")

    def test_save_as_path_writes_file(self):
        path = temp_dir("png-") / "img.png"
        SimplePNG(1, 1).save_as(str(path))
        self.assertTrue(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_resize_nearest_neighbour(self):
        image = SimplePNG(2, 2)
        image.set_pixel(0, 0, (255, 0, 0, 1))
        image.set_pixel(1, 0, (0, 255, 0, 1))
        image.set_pixel(0, 1, (0, 0, 255, 1))
        image.set_pixel(1, 1, (255, 255, 255, 1))
        enlarged = image.resize(4, 4)
        self.assertEqual(enlarged.size, (4, 4))
        self.assertEqual(enlarged.get_pixel(0, 0)[:3], (255, 0, 0))
        self.assertEqual(enlarged.get_pixel(3, 3)[:3], (255, 255, 255))
        self.assertEqual(enlarged.get_pixel(1, 0)[:3], (255, 0, 0))

    def test_save_as_writes_valid_png(self):
        image = SimplePNG(2, 1)
        image.set_pixel(0, 0, (1, 2, 3, 1))
        image.set_pixel(1, 0, (4, 5, 6, 1))
        buffer = io.BytesIO()
        image.save_as(buffer)
        data = buffer.getvalue()

        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))

        offset = 8
        chunks = {}
        while offset < len(data):
            length = struct.unpack(">I", data[offset:offset + 4])[0]
            kind = data[offset + 4:offset + 8]
            payload = data[offset + 8:offset + 8 + length]
            chunks[kind] = payload
            offset += 12 + length

        width, height, bit_depth, color_type = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
        self.assertEqual((width, height, bit_depth, color_type), (2, 1, 8, 6))
        self.assertEqual(zlib.decompress(chunks[b"IDAT"]), bytes(image.memory_view))


if __name__ == "__main__":
    unittest.main()
