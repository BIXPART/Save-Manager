"""Ícones dos jogos com alternativa gerada a partir do nome."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

from database.models import Game

_PALETTE = (
    "#2A6FD6",
    "#7E57C2",
    "#00897B",
    "#F57C00",
    "#C2185B",
    "#5C6BC0",
    "#00838F",
    "#8D6E63",
)


def fallback_icon(name: str, size: int = 128) -> QIcon:
    """Gera um ícone com a inicial do jogo e uma cor estável."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    color = QColor(_PALETTE[digest[0] % len(_PALETTE)])

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(
        QRectF(0, 0, size, size), size * 0.18, size * 0.18
    )

    letter = (name.strip()[:1] or "?").upper()
    font = QFont()
    font.setBold(True)
    font.setPixelSize(int(size * 0.5))
    painter.setFont(font)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(
        pixmap.rect(),
        Qt.AlignmentFlag.AlignCenter,
        letter,
    )
    painter.end()
    return QIcon(pixmap)


def load_game_icon(
    game: Game, icons_dir: str | Path, size: int = 128
) -> QIcon:
    """Carrega o ícone salvo do jogo ou gera um substituto."""
    if game.icon_path:
        path = Path(icons_dir) / game.icon_path
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return fallback_icon(game.name, size)
