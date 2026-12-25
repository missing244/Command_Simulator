"""文件操作（package.file_operation）：读写、递归复制/移动、遍历与路径沙盒。"""

import io
import os
import unittest

import support  # noqa: F401
from support import temp_dir
import package.file_operation as F


class BasicFileOperationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir("file-ops-")

    def test_write_and_read_text(self):
        path = self.tmp / "sub" / "a.txt"
        F.write_a_file(str(path), "hello")
        self.assertEqual(F.read_a_file(str(path)), "hello")
        self.assertEqual(F.read_a_file(str(path), "readlines"), ["hello"])

    def test_write_and_read_bytes(self):
        path = self.tmp / "a.bin"
        F.write_a_file(str(path), b"\x00\x01", "wb")
        self.assertEqual(F.read_a_file(str(path), "readbyte"), b"\x00\x01")

    def test_read_missing_returns_none(self):
        self.assertIsNone(F.read_a_file(str(self.tmp / "missing.txt")))

    def test_read_invalid_utf8_returns_none(self):
        path = self.tmp / "bad.txt"
        path.write_bytes(b"\xff\xfe\x00")
        self.assertIsNone(F.read_a_file(str(path)))

    def test_delete_all_file(self):
        directory = self.tmp / "dir"
        directory.mkdir()
        (directory / "x.txt").write_text("x", encoding="utf-8")
        F.delete_all_file(str(directory))
        self.assertFalse(directory.exists())
        F.delete_all_file(str(self.tmp / "missing"))

    def test_copy_all_file_is_recursive(self):
        source = self.tmp / "source"
        (source / "nested").mkdir(parents=True)
        (source / "a.txt").write_text("a", encoding="utf-8")
        (source / "nested" / "b.txt").write_text("b", encoding="utf-8")

        target = self.tmp / "target"
        F.copy_all_file(str(source), str(target))
        self.assertEqual((target / "a.txt").read_text(encoding="utf-8"), "a")
        self.assertEqual((target / "nested" / "b.txt").read_text(encoding="utf-8"), "b")

    def test_move_all_file_moves_into_existing_target(self):
        source = self.tmp / "source"
        source.mkdir()
        (source / "a.txt").write_text("a", encoding="utf-8")
        target = self.tmp / "target"

        F.move_all_file(str(source), str(target))
        self.assertTrue((target / "source" / "a.txt").exists())
        self.assertFalse(source.exists())

    def test_move_missing_source_raises(self):
        with self.assertRaises(FileNotFoundError):
            F.move_all_file(str(self.tmp / "missing"), str(self.tmp / "target"))

    def test_file_in_path_lists_files_recursively(self):
        (self.tmp / "nested").mkdir()
        (self.tmp / "a.txt").write_text("a", encoding="utf-8")
        (self.tmp / "nested" / "b.txt").write_text("b", encoding="utf-8")
        found = {os.path.basename(path) for path in F.file_in_path(str(self.tmp))}
        self.assertEqual(found, {"a.txt", "b.txt"})

    def test_get_platform(self):
        self.assertIn(F.GetPlatform(), {"windows", "android", "linux_amd64", "linux_arm64", None})


class PathSandBoxTest(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = temp_dir("sandbox-")
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self.old_cwd)
        self.sandbox = F.PathSandBox("test_sandbox")

    def test_internal_directory_is_created(self):
        self.assertTrue(os.path.isdir(os.path.join("functionality", "test_sandbox")))

    def test_make_dir_and_path_exist(self):
        self.sandbox.make_dir("internal", "sub/dir")
        self.assertTrue(self.sandbox.path_exist("internal", "sub/dir"))
        self.assertFalse(self.sandbox.path_exist("internal", "missing"))

    def test_file_operate_and_list_dirs(self):
        with self.sandbox.file_operate("internal", "a.txt", "w", encoding="utf-8") as handle:
            handle.write("hello")
        self.assertTrue(self.sandbox.path_exist("internal", "a.txt"))

        entries = list(self.sandbox.list_dirs("internal", ""))
        self.assertIn(("internal", "file", "a.txt"), entries)

    def test_delete_path(self):
        self.sandbox.make_dir("internal", "dir")
        with self.sandbox.file_operate("internal", "dir/a.txt", "w", encoding="utf-8") as handle:
            handle.write("x")
        self.sandbox.delete_path("internal", "dir")
        self.assertFalse(self.sandbox.path_exist("internal", "dir"))

    def test_outside_paths_are_inactive_on_windows(self):
        if F.GetPlatform() == "android":
            self.skipTest("Android 上 outside 路径是真实的")
        self.assertFalse(self.sandbox.path_exist("outside", "anything"))
        # outside 的 make_dir / delete_path 在非 Android 平台应静默跳过
        self.sandbox.make_dir("outside", "x")
        self.sandbox.delete_path("outside", "x")

    def test_internal_path_traversal_is_rejected(self):
        outside_file = self.tmp / "outside.txt"
        outside_file.write_text("secret", encoding="utf-8")
        outside_dir = self.tmp / "outside_dir"
        outside_dir.mkdir()

        for operation in (
            lambda: self.sandbox.path_exist("internal", "../../outside.txt"),
            lambda: self.sandbox.file_operate("internal", "../../outside.txt", "r"),
            lambda: self.sandbox.delete_path("internal", "../../outside_dir"),
            lambda: self.sandbox.make_dir("internal", "../../escaped"),
            lambda: list(self.sandbox.list_dirs("internal", "../../")),
        ):
            with self.assertRaises(ValueError):
                operation()

        self.assertTrue(outside_file.exists())
        self.assertTrue(outside_dir.exists())
        self.assertFalse((self.tmp / "escaped").exists())

    def test_absolute_path_outside_sandbox_is_rejected(self):
        outside_file = self.tmp / "outside.txt"
        outside_file.write_text("secret", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.sandbox.file_operate("internal", str(outside_file), "r")


if __name__ == "__main__":
    unittest.main()
