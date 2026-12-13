import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import app_paths


class BackupPathTests(unittest.TestCase):
    def test_backups_dir_can_be_overridden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "backups"
            with patch.dict(
                os.environ,
                {app_paths.BACKUPS_DIR_ENV: str(target)},
            ):
                self.assertEqual(app_paths.backups_dir(), target)

    def test_default_backups_dir_is_inside_program_dir(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(app_paths.BACKUPS_DIR_ENV, None)
            self.assertEqual(
                app_paths.backups_dir(),
                app_paths.program_dir() / app_paths.BACKUPS_DIR_NAME,
            )


if __name__ == "__main__":
    unittest.main()
