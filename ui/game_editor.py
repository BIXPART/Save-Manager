"""Formulário reutilizável de cadastro e configuração de jogos."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database.models import LINUX, WINDOWS, OSRules, RestoreEntry
from ui.icons import fallback_icon

_OS_LABELS = {WINDOWS: "Windows", LINUX: "Linux"}


class ListEditor(QGroupBox):
    """Lista simples de caminhos com adicionar e remover."""

    def __init__(self, title: str, hint: str, parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        hint_label = QLabel(hint)
        hint_label.setObjectName("Hint")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)

        self.list_widget = QListWidget(self)
        self.list_widget.setMinimumHeight(70)
        self.list_widget.setMaximumHeight(110)
        layout.addWidget(self.list_widget)

        row = QHBoxLayout()
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Adicionar caminho…")
        self.add_button = QPushButton("Adicionar", self)
        self.remove_button = QPushButton("Remover", self)
        row.addWidget(self.input, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        layout.addLayout(row)

        self.add_button.clicked.connect(self._add)
        self.input.returnPressed.connect(self._add)
        self.remove_button.clicked.connect(self._remove)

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


class PairEditor(QGroupBox):
    """Tabela de membros do ZIP associados a destinos locais."""

    def __init__(self, title: str, hint: str, parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        hint_label = QLabel(hint)
        hint_label.setObjectName("Hint")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(
            ["Arquivo no backup", "Destino local (absoluto)"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setMinimumHeight(120)
        layout.addWidget(self.table)

        fields = QHBoxLayout()
        self.member_edit = QLineEdit(self)
        self.member_edit.setPlaceholderText("Ex.: Saves/slot1.sav")
        self.target_edit = QLineEdit(self)
        self.target_edit.setPlaceholderText(
            "Ex.: %APPDATA%\\Jogo\\Saves\\slot1.sav"
        )
        fields.addWidget(self.member_edit, 1)
        fields.addWidget(self.target_edit, 2)
        layout.addLayout(fields)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.add_button = QPushButton("Adicionar par", self)
        self.remove_button = QPushButton("Remover selecionado", self)
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)
        layout.addLayout(actions)

        self.add_button.clicked.connect(self._add)
        self.remove_button.clicked.connect(self._remove)

    def _add(self) -> None:
        member = self.member_edit.text().strip()
        target = self.target_edit.text().strip()
        if not member or not target:
            QMessageBox.warning(
                self,
                "Dados incompletos",
                "Informe o arquivo no backup e o destino local.",
            )
            return

        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(member))
        self.table.setItem(row, 1, QTableWidgetItem(target))
        self.member_edit.clear()
        self.target_edit.clear()

    def _remove(self) -> None:
        rows = sorted(
            {
                index.row()
                for index in self.table.selectionModel().selectedRows()
            },
            reverse=True,
        )
        for row in rows:
            self.table.removeRow(row)

    def values(self) -> tuple[RestoreEntry, ...]:
        entries: list[RestoreEntry] = []
        for row in range(self.table.rowCount()):
            member_item = self.table.item(row, 0)
            target_item = self.table.item(row, 1)
            member = member_item.text().strip() if member_item else ""
            target = target_item.text().strip() if target_item else ""
            if member or target:
                entries.append(RestoreEntry(member=member, target=target))
        return tuple(entries)

    def set_values(self, entries: tuple[RestoreEntry, ...]) -> None:
        self.table.setRowCount(0)
        for entry in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(entry.member))
            self.table.setItem(row, 1, QTableWidgetItem(entry.target))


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
        )
        self.include = ListEditor(
            "Incluir no SAVE (include)",
            "Arquivos, pastas ou padrões relativos ao diretório base. "
            "Ex.: Saves ou Saves/*.sav",
            content,
        )
        self.purge = ListEditor(
            "Excluir no LOAD (purge)",
            "Arquivos e pastas apagados antes de restaurar. "
            "Relativos ao diretório base.",
            content,
        )
        self.restore_map = PairEditor(
            "Destinos da restauração (restore_map)",
            "Cada arquivo do ZIP é copiado para o destino informado.",
            content,
        )

        layout.addWidget(self.roots)
        layout.addWidget(self.include)
        layout.addWidget(self.purge)
        layout.addWidget(self.restore_map)
        layout.addStretch(1)
        self.setWidget(content)

        self.set_values(rules)

    def set_values(self, rules: OSRules) -> None:
        self.roots.set_values(rules.save_roots)
        self.include.set_values(rules.include)
        self.purge.set_values(rules.purge)
        self.restore_map.set_values(rules.restore_map)

    def values(self) -> OSRules:
        return OSRules(
            save_roots=self.roots.values(),
            include=self.include.values(),
            purge=self.purge.values(),
            restore_map=self.restore_map.values(),
        )


class GameForm(QWidget):
    """Campos de nome, ícone e regras por sistema operacional."""

    def __init__(
        self,
        rules_by_os: dict[str, OSRules],
        name: str = "",
        icon_path: Path | None = None,
        parent: QWidget | None = None,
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
        for os_name in (WINDOWS, LINUX):
            editor = OSRulesEditor(
                rules_by_os.get(os_name, OSRules()), self.tabs
            )
            self.tabs.addTab(editor, _OS_LABELS[os_name])
            self._editors[os_name] = editor
        layout.addWidget(self.tabs, 1)

        self.name_edit.textChanged.connect(self._update_preview)
        self._update_preview()

    def game_name(self) -> str:
        return self.name_edit.text().strip()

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
