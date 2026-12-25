"""联网辅助（package.connent_API）：AES 实现、JS challenge 解析、QQ 分享页解析。

不发起真实网络请求；只测纯计算/纯文本部分，避免测试依赖外网。
"""

import unittest

import support  # noqa: F401
from package import connent_API as C


class AesModeTest(unittest.TestCase):
    def setUp(self):
        self.aes = C.AES_mode()
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        self.round_keys = self.aes.round_key_generator(int.from_bytes(key, "big"))
        self.plain = list(bytes.fromhex("00112233445566778899aabbccddeeff"))

    def test_matches_aes_128_fips197_test_vector(self):
        cipher = self.aes.encrypt(self.plain, self.round_keys)
        self.assertEqual(bytes(cipher).hex(), "69c4e0d86a7b0430d8cdb78070b4c55a")

    def test_decrypt_roundtrip(self):
        cipher = self.aes.encrypt(self.plain, self.round_keys)
        plain = self.aes.decrypt(cipher, self.round_keys, [0] * 16)
        self.assertEqual(bytes(plain).hex(), bytes(self.plain).hex())

    def test_round_keys(self):
        self.assertEqual(len(self.round_keys), 11)
        self.assertTrue(all(len(round_key) == 16 for round_key in self.round_keys))

    def test_sub_bytes_and_inverse(self):
        state = list(range(16))
        self.assertEqual(self.aes.SubBytes_Inv(self.aes.SubBytes(state)), state)

    def test_shift_rows_and_inverse(self):
        state = list(range(16))
        self.assertEqual(self.aes.ShiftRows_Inv(self.aes.ShiftRows(state)), state)

    def test_mix_columns_and_inverse(self):
        state = list(range(16))
        self.assertEqual(self.aes.MixColumns_Inv(self.aes.MixColumns(state)), state)

    def test_galois_field_operations(self):
        self.assertEqual(self.aes.mod(self.aes.mul(0x02, 0x80)), 0x1B)
        self.assertEqual(self.aes.mod(0x1B), 0x1B)
        self.assertEqual(self.aes.RotWord(0x01020304), 0x02030401)

    def test_hex_helpers(self):
        raw = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(C.JS_execute.toNumber(raw.hex()), raw)
        self.assertEqual(C.JS_execute.toHex(raw), raw.hex())


class JSExecuteDecodeTest(unittest.TestCase):
    def test_simple_cookie_page(self):
        page = '<html><script>document.cookie="__test=abcdef012345"</script></html>'
        self.assertEqual(C.JS_execute.decode(page), "__test=abcdef012345")

    def test_unknown_page_raises_on_missing_cookie(self):
        """现状：页面既不是 aes.js challenge 又没有 document.cookie 时，
        re.search 返回 None，decode 直接 AttributeError（没有兜底返回 None）。"""
        with self.assertRaises(AttributeError):
            C.JS_execute.decode("nothing useful")

    def test_my_html_parser_keeps_last_data(self):
        parser = C.MyHTMLParser()
        parser.feed("<p>one</p><p>two</p>")
        self.assertEqual(parser.data1, "two")


class QqShareTest(unittest.TestCase):
    def test_extracts_plain_text(self):
        html = ('<script type="text/javascript">window.syncData = '
                '{"shareData":{"html_content":"<p>hello</p>"}};</script>')
        self.assertEqual(C.transfor_qq_share(html), "hello")

    def test_invalid_page_returns_none(self):
        self.assertIsNone(C.transfor_qq_share("not a share page"))


class OnlineApiConfigTest(unittest.TestCase):
    def test_get_online_api_updates_globals(self):
        original = (C.AUTO_LOGIN, C.MANUAL_LOGIN, C.UPDATE_EXPAND_PACK, C.APP_SPONSER_URL)
        try:
            C.get_online_api({
                "AUTO_LOGIN": ["https://example.invalid/login"],
                "MANUAL_LOGIN": ["https://example.invalid/manual"],
                "UPDATE_EXPAND_PACK": ["https://example.invalid/pack"],
                "APP_SPONSER_URL": "https://example.invalid/sponsor",
            })
            self.assertEqual(C.AUTO_LOGIN, ["https://example.invalid/login"])
            self.assertEqual(C.MANUAL_LOGIN, ["https://example.invalid/manual"])
            self.assertEqual(C.UPDATE_EXPAND_PACK, ["https://example.invalid/pack"])
            self.assertEqual(C.APP_SPONSER_URL, "https://example.invalid/sponsor")
        finally:
            C.AUTO_LOGIN, C.MANUAL_LOGIN, C.UPDATE_EXPAND_PACK, C.APP_SPONSER_URL = original

    def test_unknown_keys_are_ignored(self):
        original = (C.AUTO_LOGIN, C.MANUAL_LOGIN, C.UPDATE_EXPAND_PACK, C.APP_SPONSER_URL)
        try:
            C.get_online_api({"nope": 1})
            self.assertEqual((C.AUTO_LOGIN, C.MANUAL_LOGIN, C.UPDATE_EXPAND_PACK, C.APP_SPONSER_URL), original)
        finally:
            C.AUTO_LOGIN, C.MANUAL_LOGIN, C.UPDATE_EXPAND_PACK, C.APP_SPONSER_URL = original


if __name__ == "__main__":
    unittest.main()
