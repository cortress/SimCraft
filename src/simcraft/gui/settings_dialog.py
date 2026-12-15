"""Einstellungen (Datei › Einstellungen …): alles, was SimCraft allgemein betrifft, nicht ein Projekt."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QComboBox, QCheckBox,
                               QSpinBox, QLineEdit, QPushButton, QLabel, QDialogButtonBox, QFileDialog, QMessageBox)

from .. import settings, i18n
from . import style


def restart_app():
    """SimCraft neu starten (gleiches Programm, gleiche Argumente)."""
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QApplication
    args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
    if QProcess.startDetached(sys.executable, args):
        for w in QApplication.topLevelWidgets():
            w.close()
        QApplication.quit()


class SettingsDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Einstellungen")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setSpacing(10)

        # ---- Allgemein
        g = QGroupBox("Allgemein")
        f = QFormLayout(g)
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("Automatisch (Windows-Sprache)", "")
        for code, name in i18n.LANGS.items():
            self.cmb_lang.addItem(name, code)
        cur = settings.get("language") or ""
        self.cmb_lang.setCurrentIndex(max(0, self.cmb_lang.findData(cur)))
        f.addRow("Sprache", self.cmb_lang)
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Dunkel", "dark")
        self.cmb_theme.addItem("Hell", "light")
        self.cmb_theme.setCurrentIndex(0 if style.THEME == "dark" else 1)
        f.addRow("Design", self.cmb_theme)
        self.cmb_proj = QComboBox()
        self.cmb_proj.addItem("Perspektivisch", False)
        self.cmb_proj.addItem("Parallel", True)
        self.cmb_proj.setCurrentIndex(1 if settings.get("parallel_projection", False) else 0)
        f.addRow("Projektion beim Start", self.cmb_proj)
        v.addWidget(g)

        # ---- Berechnung
        g = QGroupBox("Berechnung")
        f = QFormLayout(g)
        n = os.cpu_count() or 1
        self.sp_threads = QSpinBox()
        self.sp_threads.setRange(0, n)
        self.sp_threads.setSpecialValueText(f"Alle ({n})")
        self.sp_threads.setValue(int(settings.get("threads", 0) or 0))
        self.sp_threads.setToolTip("Prozessor-Threads für Löser und Vernetzung. Weniger lässt den PC beim Rechnen "
                                   "bedienbar, rechnet aber langsamer.")
        f.addRow("Threads", self.sp_threads)
        v.addWidget(g)

        # ---- Updates
        g = QGroupBox("Updates")
        f = QVBoxLayout(g)
        self.chk_update = QCheckBox("Beim Start automatisch aktualisieren")
        self.chk_update.setChecked(bool(settings.get("auto_update", True)))
        f.addWidget(self.chk_update)
        b = QPushButton("Jetzt nach Updates suchen")
        b.clicked.connect(lambda: (self.accept(), self.main._check_update(manual=True)))
        f.addWidget(b, 0, Qt.AlignLeft)
        v.addWidget(g)

        # ---- Zusatzpakete (z. B. OpenFOAM)
        from .addons_ui import AddonsBox
        self.addons_box = AddonsBox()
        v.addWidget(self.addons_box)

        # ---- Programme und Dateien
        g = QGroupBox("Programme und Dateien")
        f = QFormLayout(g)
        row = QHBoxLayout()
        self.ed_cli = QLineEdit(settings.get("solidcraft_cli", "") or "")
        self.ed_cli.setPlaceholderText("automatisch suchen")
        row.addWidget(self.ed_cli, 1)
        b = QPushButton("…")
        b.setFixedWidth(44)
        b.clicked.connect(self._pick_cli)
        row.addWidget(b)
        f.addRow("SolidCraft-CLI", row)
        b = QPushButton(".simcraft-Dateien mit SimCraft öffnen")
        b.clicked.connect(self.main.register_file_type)
        f.addRow("", b)
        lbl = QLabel(f"Einstellungsdatei: {settings._path()}")
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl.setStyleSheet(f"color: {style.TEXT_DIM}; font-size: 11px;")
        f.addRow(lbl)
        v.addWidget(g)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Übernehmen")
        bb.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _pick_cli(self):
        p, _ = QFileDialog.getOpenFileName(self, "solidcraft-cli.exe auswählen", "",
                                           "solidcraft-cli.exe (solidcraft-cli.exe)")
        if p:
            self.ed_cli.setText(p)

    def _apply(self):
        restart = []
        lang = self.cmb_lang.currentData()
        if lang != (settings.get("language") or ""):
            settings.set("language", lang)
            if (lang or i18n.system_language()) != i18n.language():
                restart.append("Sprache")
        theme = self.cmb_theme.currentData()
        if theme != style.THEME:
            self.main.set_theme(theme)
        settings.set("parallel_projection", bool(self.cmb_proj.currentData()))
        th = self.sp_threads.value()
        if th != int(settings.get("threads", 0) or 0):
            settings.set("threads", th)
            restart.append("Threads")
        settings.set("auto_update", self.chk_update.isChecked())
        act = getattr(self.main, "act_auto_update", None)
        if act is not None:
            act.blockSignals(True)
            act.setChecked(self.chk_update.isChecked())
            act.blockSignals(False)
        settings.set("solidcraft_cli", self.ed_cli.text().strip())
        self.accept()
        if restart and QMessageBox.question(
                self.main, "Neustart nötig",
                "Die Änderung wirkt nach einem Neustart von SimCraft. Jetzt neu starten?<br>"
                "Nicht gespeicherte Änderungen am Projekt gehen verloren.") == QMessageBox.Yes:
            restart_app()
