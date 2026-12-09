import os
import tempfile
import unittest
from pathlib import Path

from core import path_safety as ps


class PathExpansionTests(unittest.TestCase):
    def test_expands_percent_variable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = ps.expand_path(
                "%APPDATA%/Game", env={"APPDATA": tmp}
            )
            self.assertEqual(result, Path(tmp) / "Game")

    def test_expands_dollar_variable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = ps.expand_path("$HOME/Game", env={"HOME": tmp})
            self.assertEqual(result, Path(tmp) / "Game")

    def test_expands_user_home(self) -> None:
        result = ps.expand_path("~/Game")
        self.assertEqual(result, Path.home() / "Game")

    def test_rejects_undefined_variable(self) -> None:
        with self.assertRaises(ps.PathSecurityError):
            ps.expand_path("%SAVE_MANAGER_NAO_DEFINIDA%/Game", env={})

    def test_rejects_empty_and_null(self) -> None:
        with self.assertRaises(ps.PathSecurityError):
            ps.expand_path("   ")
        with self.assertRaises(ps.PathSecurityError):
            ps.expand_path("a\x00b")


class AbsoluteTemplateTests(unittest.TestCase):
    def test_accepts_absolute_forms(self) -> None:
        for value in (
            "/home/user/Game",
            "~/.local/share/Game",
            "C:\\Users\\Test\\Game",
            "%APPDATA%\\Game",
            "$HOME/Game",
            "${HOME}/Game",
        ):
            with self.subTest(value=value):
                self.assertTrue(ps.is_absolute_template(value))

    def test_rejects_relative_forms(self) -> None:
        for value in ("Game", "Saves/Game", "", "   ", "a\x00b"):
            with self.subTest(value=value):
                self.assertFalse(ps.is_absolute_template(value))

    def test_configured_path_requires_absolute(self) -> None:
        self.assertEqual(
            ps.validate_configured_path("%APPDATA%\\Game"),
            "%APPDATA%\\Game",
        )
        with self.assertRaises(ps.PathSecurityError):
            ps.validate_configured_path("Game")


class ContainmentTests(unittest.TestCase):
    def test_inside_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "game"
            root.mkdir()
            target = root / "Saves" / "slot1.sav"
            self.assertTrue(ps.is_within(target, root))
            self.assertEqual(
                ps.ensure_within(target, [root]),
                Path(os.path.realpath(target)),
            )

    def test_prefix_is_not_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "game"
            sibling = Path(tmp) / "game2"
            root.mkdir()
            sibling.mkdir()
            self.assertFalse(ps.is_within(sibling / "file", root))
            with self.assertRaises(ps.PathSecurityError):
                ps.ensure_within(sibling / "file", [root])

    def test_parent_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "game"
            root.mkdir()
            with self.assertRaises(ps.PathSecurityError):
                ps.ensure_within(Path(tmp) / "fora", [root])

    def test_no_roots_configured(self) -> None:
        with self.assertRaises(ps.PathSecurityError):
            ps.ensure_within("qualquer", [])


class MemberValidationTests(unittest.TestCase):
    def test_accepts_relative_members(self) -> None:
        cases = {
            "Saves/slot1.sav": "Saves/slot1.sav",
            "Saves\\slot1.sav": "Saves/slot1.sav",
            "./Saves/slot1.sav": "Saves/slot1.sav",
            "Saves//slot1.sav": "Saves/slot1.sav",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ps.validate_relative_member(raw), expected)

    def test_rejects_dangerous_members(self) -> None:
        for raw in (
            "",
            "../evil",
            "a/../../evil",
            "/etc/passwd",
            "\\server\\share",
            "C:/Windows",
            "C:\\Windows",
            "a\x00b",
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ps.PathSecurityError):
                    ps.validate_relative_member(raw)

    def test_resolve_member_inside_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resolved = ps.resolve_member("Saves/slot1.sav", root)
            self.assertEqual(
                resolved, Path(os.path.realpath(root / "Saves" / "slot1.sav"))
            )

    def test_resolve_member_rejects_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ps.PathSecurityError):
                ps.resolve_member("../fora.sav", tmp)

    def test_symlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "game"
            outside = base / "outside"
            root.mkdir()
            outside.mkdir()
            link = root / "link"
            try:
                os.symlink(outside, link, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Criação de links simbólicos indisponível.")

            with self.assertRaises(ps.PathSecurityError):
                ps.resolve_member("link/file.sav", root)


if __name__ == "__main__":
    unittest.main()
