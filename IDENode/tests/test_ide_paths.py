"""Tests for the IDENode code manager path validation.

Run from the pack root:

    python -m unittest discover -s IDENode/tests -v
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ide_paths import (  # noqa: E402
    IdePathError,
    available_languages,
    resolve_code_path,
    validate_filename,
    validate_language,
)


class IdePathsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for language in ("python", "javascript"):
            (self.root / language).mkdir()
        (self.root / "readme.txt").write_text("not a language", encoding="utf-8")
        self.addCleanup(self._tmp.cleanup)

    # ---- available_languages ------------------------------------------------

    def test_available_languages_only_real_directories(self):
        self.assertEqual(available_languages(self.root), {"python", "javascript"})

    def test_available_languages_reports_missing_root(self):
        with self.assertRaises(IdePathError) as ctx:
            available_languages(self.root / "missing")
        self.assertEqual(ctx.exception.status, 500)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not supported")
    def test_available_languages_skips_symlinked_directory(self):
        try:
            os.symlink(self.root / "python", self.root / "lua")
        except OSError as error:
            self.skipTest(f"cannot create symlink: {error}")

        self.assertNotIn("lua", available_languages(self.root))

    # ---- language -----------------------------------------------------------

    def test_valid_language_is_returned_canonical(self):
        self.assertEqual(validate_language(" python ", self.root), "python")
        self.assertEqual(validate_language("javascript", self.root), "javascript")

    def test_invalid_languages_are_rejected(self):
        for language in [
            None,
            "",
            "   ",
            ".",
            "..",
            "../python",
            "../../../../../../../../../../../../tmp/alek",
            "..%2f..%2ftmp",
            "python/../../..",
            "python\\..\\..",
            "/etc",
            "C:\\Windows",
            "con",
            "python\x00",
            "py\nthon",
            "py\rthon",
            "readme.txt",
            "lua",
        ]:
            with self.subTest(language=language):
                with self.assertRaises(IdePathError):
                    validate_language(language, self.root)

    # ---- file names ---------------------------------------------------------

    def test_valid_filename_is_returned_stripped(self):
        self.assertEqual(validate_filename(" add.json "), "add.json")
        self.assertEqual(validate_filename("add.json "), "add.json")
        self.assertEqual(validate_filename("add"), "add")

    def test_invalid_filenames_are_rejected(self):
        for filename in [
            None,
            "",
            "  ",
            ".",
            "..",
            "../add.json",
            "..\\add.json",
            "/etc/passwd",
            "add.json/..",
            "add.json\x00",
            "sub/add.json",
            "add?.json",
            "add*.json",
            "add:stream.json",
            "x" * 201,
        ]:
            with self.subTest(filename=filename):
                with self.assertRaises(IdePathError):
                    validate_filename(filename)

    @unittest.skipUnless(os.name == "nt", "Windows reserved device names")
    def test_windows_reserved_names_are_rejected(self):
        for filename in ["CON", "CON.json", "NUL.json", "COM1.json", "lpt9.json"]:
            with self.subTest(filename=filename):
                with self.assertRaises(IdePathError):
                    validate_filename(filename)

    # ---- resolve_code_path --------------------------------------------------

    def test_resolve_code_path_returns_path_inside_language_dir(self):
        path = resolve_code_path("python", "add.json", self.root)

        self.assertEqual(path, (self.root / "python" / "add.json").resolve())

    def test_resolve_code_path_adds_json_suffix(self):
        path = resolve_code_path("python", "add", self.root, add_json_suffix=True)

        self.assertEqual(path.name, "add.json")

    def test_resolve_code_path_rejects_traversal_in_language(self):
        for language in ["..", "../../../../tmp/alek", "python/../.."]:
            with self.subTest(language=language):
                with self.assertRaises(IdePathError):
                    resolve_code_path(language, "important.cfg", self.root)

    def test_resolve_code_path_rejects_traversal_in_filename(self):
        for filename in ["../important.json", "..\\important.json", "/tmp/x.json"]:
            with self.subTest(filename=filename):
                with self.assertRaises(IdePathError):
                    resolve_code_path("python", filename, self.root)

    def test_resolve_code_path_rejects_unsupported_extension(self):
        for filename in ["add.js", "add.jso", "add.py"]:
            with self.subTest(filename=filename):
                with self.assertRaises(IdePathError):
                    resolve_code_path("python", filename, self.root, add_json_suffix=True)

    def test_resolve_code_path_accepts_uppercase_extension(self):
        path = resolve_code_path("python", "ADD.JSON", self.root)

        self.assertEqual(path.name, "ADD.JSON")

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not supported")
    def test_resolve_code_path_rejects_symlinked_file(self):
        outside_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside_dir, True)
        outside_file = outside_dir / "secret.json"
        outside_file.write_text("{}", encoding="utf-8")

        link = self.root / "python" / "linked.json"
        try:
            os.symlink(outside_file, link)
        except OSError as error:
            self.skipTest(f"cannot create symlink: {error}")

        with self.assertRaises(IdePathError):
            resolve_code_path("python", "linked.json", self.root)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not supported")
    def test_resolve_code_path_rejects_symlinked_language_dir(self):
        outside_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside_dir, True)

        try:
            os.symlink(outside_dir, self.root / "lua")
        except OSError as error:
            self.skipTest(f"cannot create symlink: {error}")

        with self.assertRaises(IdePathError):
            resolve_code_path("lua", "add.json", self.root)


if __name__ == "__main__":
    unittest.main()
