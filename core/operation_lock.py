"""Trava local para impedir duas operações no mesmo jogo."""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import TracebackType

from core.errors import OperationLockedError

_STALE_AFTER_SECONDS = 24 * 60 * 60


class OperationLock:
    """Arquivo de trava exclusivo na pasta de dados do aplicativo."""

    def __init__(self, locks_dir: str | Path, game_id: str) -> None:
        self.path = Path(locks_dir) / f"{game_id}.lock"
        self._fd: int | None = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = f"{os.getpid()}\n{time.time():.0f}\n".encode("ascii")

        for _attempt in range(2):
            try:
                self._fd = os.open(
                    self.path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                if self._remove_if_stale():
                    continue
                raise OperationLockedError(
                    "Já existe uma operação em andamento para este jogo."
                ) from None
            else:
                os.write(self._fd, content)
                os.fsync(self._fd)
                return

        raise OperationLockedError(
            "Já existe uma operação em andamento para este jogo."
        )

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        self.path.unlink(missing_ok=True)

    def _remove_if_stale(self) -> bool:
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return False
        if age < _STALE_AFTER_SECONDS:
            return False
        try:
            self.path.unlink()
        except OSError:
            return False
        return True

    def __enter__(self) -> "OperationLock":
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()
