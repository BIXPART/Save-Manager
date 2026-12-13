"""Formulário reutilizável de cadastro e configuração de jogos."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.path_safety import PathSecurityError, is_within, resolve_path
from core.platform_utils import current_os_name
from database.models import (
    LINUX,
    RETENTION_DEFAULT,
    RETENTION_MAX,
    RETENTION_MIN,
    WINDOWS,
    OSRules,
    RestoreEntry,
)
from ui.icons import fallback_icon

_OS_LABELS = {WINDOWS: "Windows", LINUX: "Linux"}
_ALL_FILES = "Todos os arquivos (*)"


def _relative_to_roots(path: str | Path, roots: tuple[str, ...]) -> str:
    """Converte um caminho escolhido para relativo ao save_root correto."""
    configured = tuple(root for root in roots if root.strip())
    if not configured:
        raise ValueError(
            "Adicione um diretório base (save_root) antes de escolher "
            "arquivos."
        )

    picked = Path(os.path.realpath(os.fspath(path)))
    matches: list[Path] = []
    invalid: list[str] = []
    for root in configured:
        try:
            resolved = resolve_path(root)
        except (PathSecurityError, OSError) as exc:
            invalid.append(str(exc))
            continue
        if is_within(picked, resolved):
            matches.append(resolved)

    if not matches:
        message = (
            "O caminho escolhido não está dentro de nenhum diretório base "
            "(save_root) configurado."
        )
        if invalid:
            message += "\n\n" + "; ".join(invalid)
        raise ValueError(message)

    root = max(matches, key=lambda item: len(str(item)))
    relative = os.path.relpath(picked, root)
    if relative in (".", ""):
        raise ValueError(
            "Escolha um arquivo ou uma subpasta dentro do diretório base, "
            "não o próprio diretório base."
        )
    return Path(relative).as_posix()


class ListEditor(QGroupBox):
    """Lista de caminhos com digitação manual e seletor opcional."""

    def __init__(
        self,
        title: str,
        hint: str,
        parent: QWidget | None = None,
        *,
        picker: str | None = None,
        roots_provider: Callable[[], tuple[str, ...]] | None = None,
        placeholder: str = "Adicionar caminho…",
    ) -> None:
        super().__init__(title, parent)
        self._picker = picker
        self._roots_provider = roots_provider

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        hint_label = QLabel(hint)
        hint_label.setObjectName("Hint")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)

        self.list_widget = QListWidget(self)
        self.list_widget.setMinimumHeight(55)
        self.list_widget.setMaximumHeight(70)
        layout.addWidget(self.list_widget)

        field_row = QHBoxLayout()
        self.input = QLineEdit(self)
        self.input.setPlaceholderText(placeholder)
        field_row.addWidget(self.input, 1)

        self.picker_button: QPushButton | None = None
        if picker is not None:
            label = {
                "folder": "Escolher pasta…",
                "file": "Escolher arquivo…",
                "any": "Escolher…",
            }.get(picker, "Escolher…")
            self.picker_button = QPushButton(label, self)
            self.picker_button.setObjectName("SecondaryButton")
            self.picker_button.clicked.connect(self._open_picker)
            field_row.addWidget(self.picker_button)
        layout.addLayout(field_row)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.add_button = QPushButton("Adicionar", self)
        self.remove_button = QPushButton("Remover", self)
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)
        layout.addLayout(actions)

        self.add_button.clicked.connect(self._add)
        self.input.returnPressed.connect(self._add)
        self.remove_button.clicked.connect(self._remove)

    def _open_picker(self) -> None:
        if self._picker == "folder":
            self._choose_folder()
            return
        if self._picker == "file":
            self._choose_file()
            return

        assert self.picker_button is not None
        menu = QMenu(self)
        file_action = menu.addAction("Escolher arquivo…")
        folder_action = menu.addAction("Escolher pasta…")
        chosen = menu.exec(
            self.picker_button.mapToGlobal(
                self.picker_button.rect().bottomLeft()
            )
        )
        if chosen is file_action:
            self._choose_file()
        elif chosen is folder_action:
            self._choose_folder()

    def _initial_directory(self) -> str:
        if self._roots_provider is not None:
            try:
                roots = self._roots_provider()
                if roots:
                    return str(resolve_path(roots[0]))
            except (PathSecurityError, OSError):
                pass
        return str(Path.home())

    def _choose_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Escolher arquivo", self._initial_directory(), _ALL_FILES
        )
        if filename:
            self._insert_picked(Path(filename))

    def _choose_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Escolher pasta", self._initial_directory()
        )
        if directory:
            self._insert_picked(Path(directory))

    def _insert_picked(self, path: Path) -> None:
        if self._roots_provider is not None:
            try:
                text = _relative_to_roots(path, self._roots_provider())
            except ValueError as exc:
                QMessageBox.warning(
                    self, "Caminho fora dos diretórios base", str(exc)
                )
                return
        else:
            text = str(path)

        self.input.setText(text)
        self._add()

    def _add(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        existing = {
            self.list_widget.item(index).text()
            for index in range(self.list_widget.count())
        }
        if text not in existing:
            self.list_widget.addItem(text)
        self.input.clear()

    def _remove(self) -> None:
        for item in self.list_widget.selectedItems():
            self.list_widget.takeItem(self.list_widget.row(item))

    def values(self) -> tuple[str, ...]:
        return tuple(
            self.list_widget.item(index).text()
            for index in range(self.list_widget.count())
        )

    def set_values(self, values: tuple[str, ...]) -> None:
        self.list_widget.clear()
        self.list_widget.addItems(list(values))


class OSRulesEditor(QScrollArea):
    """Editor das regras de um sistema operacional."""

    def __init__(self, rules: OSRules, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget(self)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        self.roots = ListEditor(
            "Diretórios base (save_roots)",
            "Autorizados para leitura e restauração. Use %APPDATA%, "
            "%USERPROFILE%, ~, $HOME ou $XDG_DATA_HOME.",
            content,
            picker="folder",
            placeholder="Adicionar diretório…",
        )
        self.include = ListEditor(
            "Incluir no SAVE (include)",
            "Arquivos, pastas ou padrões relativos ao diretório base. "
            "Por padrão, o LOAD apaga os mesmos caminhos do SAVE. Cada "
            "arquivo do backup é restaurado automaticamente para o mesmo "
            "caminho relativo ao diretório base; confira a prévia do LOAD.",
            content,
            picker="any",
            roots_provider=self._root_values,
        )
        self.purge_toggle = QCheckBox(
            "Usar uma lista separada para o que será apagado no LOAD",
            content,
        )
        self.purge_toggle.setToolTip(
            "Desmarcado, o purge usa a mesma lista do include. "
            "Marcado, você pode informar uma lista separada."
        )
        self.purge = ListEditor(
            "Excluir no LOAD (purge)",
            "Arquivos, pastas ou padrões apagados antes de restaurar. "
            "Relativos ao diretório base.",
            content,
            picker="any",
            roots_provider=self._root_values,
        )
        layout.addWidget(self.roots)
        layout.addWidget(self.include)
        layout.addWidget(self.purge_toggle)
        layout.addWidget(self.purge)
        layout.addStretch(1)
        self.setWidget(content)

        self._legacy_restore_map: tuple[RestoreEntry, ...] = ()
        self.purge_toggle.toggled.connect(self._toggle_purge)
        self.set_values(rules)

    def _root_values(self) -> tuple[str, ...]:
        return self.roots.values()

    def _toggle_purge(self, checked: bool) -> None:
        if checked and not self.purge.values():
            include = self.include.values()
            if include:
                self.purge.set_values(include)
        self.purge.setVisible(checked)

    def set_values(self, rules: OSRules) -> None:
        self.roots.set_values(rules.save_roots)
        self.include.set_values(rules.include)
        self.purge.set_values(rules.purge)
        # Destinos manuais de backups antigos são preservados no cadastro,
        # mas não são mais editados: o LOAD atual restaura automaticamente.
        self._legacy_restore_map = rules.restore_map

        # Preserva configurações antigas que tinham purge vazio de propósito.
        # Jogos novos (include e purge vazios) começam com a lista única.
        separate = (
            rules.purge != rules.include
            and (bool(rules.purge) or bool(rules.include))
        )
        self.purge_toggle.blockSignals(True)
        self.purge_toggle.setChecked(separate)
        self.purge_toggle.blockSignals(False)
        self.purge.setVisible(separate)

    def values(self) -> OSRules:
        include = self.include.values()
        purge = (
            self.purge.values()
            if self.purge_toggle.isChecked()
            else include
        )
        return OSRules(
            save_roots=self.roots.values(),
            include=include,
            purge=purge,
            restore_map=self._legacy_restore_map,
        )


class GameForm(QWidget):
    """Campos de nome, ícone e regras por sistema operacional."""

    def __init__(
        self,
        rules_by_os: dict[str, OSRules],
        name: str = "",
        icon_path: Path | None = None,
        parent: QWidget | None = None,
        retention_limit: int = RETENTION_DEFAULT,
    ) -> None:
        super().__init__(parent)
        self._icon_source: Path | None = None
        self._current_icon_path = icon_path

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)

        icon_box = QVBoxLayout()
        self.icon_preview = QLabel(self)
        self.icon_preview.setObjectName("IconPreview")
        self.icon_preview.setFixedSize(64, 64)
        self.icon_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_button = QPushButton("Escolher ícone…", self)
        self.icon_button.setObjectName("SecondaryButton")
        self.icon_button.clicked.connect(self._choose_icon)
        icon_box.addWidget(self.icon_preview, 0, Qt.AlignmentFlag.AlignLeft)
        icon_box.addWidget(self.icon_button)
        header.addLayout(icon_box)

        name_form = QFormLayout()
        self.name_edit = QLineEdit(name, self)
        self.name_edit.setPlaceholderText("Nome do jogo")
        self.name_edit.setMinimumHeight(34)
        name_form.addRow("Nome do jogo", self.name_edit)
        header.addLayout(name_form, 1)
        layout.addLayout(header)

        self.tabs = QTabWidget(self)
        self._editors: dict[str, OSRulesEditor] = {}
        current_os = current_os_name()
        other_os = WINDOWS if current_os == LINUX else LINUX
        for os_name in (current_os, other_os):
            editor = OSRulesEditor(
                rules_by_os.get(os_name, OSRules()), self.tabs
            )
            self.tabs.addTab(editor, _OS_LABELS[os_name])
            self._editors[os_name] = editor
        self.tabs.setCurrentWidget(self._editors[current_os])
        layout.addWidget(self.tabs, 1)

        retention_box = QGroupBox("Backups mantidos", self)
        retention_layout = QHBoxLayout(retention_box)
        retention_layout.setSpacing(10)
        hint = QLabel(
            "Depois de um SAVE validado, os backups mais antigos além "
            "deste número são removidos (no Drive e na cópia local).",
            retention_box,
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        self.retention_slider = QSlider(Qt.Orientation.Horizontal, retention_box)
        self.retention_slider.setRange(RETENTION_MIN, RETENTION_MAX)
        self.retention_slider.setSingleStep(1)
        self.retention_slider.setValue(
            min(max(int(retention_limit), RETENTION_MIN), RETENTION_MAX)
        )
        self.retention_spin = QSpinBox(retention_box)
        self.retention_spin.setRange(RETENTION_MIN, RETENTION_MAX)
        self.retention_spin.setValue(self.retention_slider.value())
        self.retention_slider.valueChanged.connect(self.retention_spin.setValue)
        self.retention_spin.valueChanged.connect(self.retention_slider.setValue)
        retention_layout.addWidget(hint, 1)
        retention_layout.addWidget(self.retention_slider, 1)
        retention_layout.addWidget(self.retention_spin)
        layout.addWidget(retention_box)

        self.name_edit.textChanged.connect(self._update_preview)
        self._update_preview()

    def game_name(self) -> str:
        return self.name_edit.text().strip()

    def retention_limit(self) -> int:
        return int(self.retention_spin.value())

    def icon_source(self) -> Path | None:
        return self._icon_source

    def rules(self) -> dict[str, OSRules]:
        return {
            os_name: editor.values()
            for os_name, editor in self._editors.items()
        }

    def _choose_icon(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Escolher ícone",
            "",
            "Ícones (*.png *.svg *.ico)",
        )
        if not filename:
            return
        self._icon_source = Path(filename)
        self._update_preview()

    def _update_preview(self) -> None:
        path = self._icon_source or self._current_icon_path
        icon = QIcon(str(path)) if path and Path(path).is_file() else QIcon()
        if icon.isNull():
            icon = fallback_icon(self.name_edit.text(), 64)
        self.icon_preview.setPixmap(icon.pixmap(64, 64))
