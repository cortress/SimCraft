"""Zusatzpakete in der Oberfläche: Liste in den Einstellungen, Installieren mit Fortschritt, Entfernen."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressDialog,
                               QMessageBox, QWidget)

from .. import addons
from ..i18n import num
from . import style


class _Bridge(QObject):
    progress = Signal(int, int)
    done = Signal(object, str)


def install(parent, aid: str) -> bool:
    """Paket mit Fortschrittsanzeige laden und installieren. True bei Erfolg."""
    spec = addons.CATALOG[aid]
    try:
        info = addons.remote_info(aid)
    except addons.AddonError as ex:
        QMessageBox.warning(parent, "Zusatzpaket", f"{spec['name']} ist nicht abrufbar:\n{ex}")
        return False
    if QMessageBox.question(
            parent, "Zusatzpaket installieren",
            f"{spec['name']} herunterladen und installieren?\n\n{spec['info']}\n\n"
            f"Download {num(info['size'] / 1e6, ".0f")} MB von GitHub (Prüfsumme wird kontrolliert), "
            f"installiert etwa {num(info['size'] * 4.2 / 1e6, ".0f")} MB.") != QMessageBox.Yes:
        return False
    dlg = QProgressDialog(f"{spec['name']} wird geladen …", "Abbrechen", 0, 1000, parent)
    dlg.setWindowTitle("Zusatzpaket")
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    br = _Bridge()
    result = {}
    cancel = threading.Event()
    dlg.canceled.connect(cancel.set)

    def on_prog(got, total):
        dlg.setValue(int(1000 * got / max(total, 1)))
        dlg.setLabelText(f"{spec['name']} wird geladen … {num(got / 1e6, ".0f")} von {num(total / 1e6, ".0f")} MB")
    br.progress.connect(on_prog)

    def on_done(meta, err):
        result["meta"], result["err"] = meta, err
        dlg.close()
    br.done.connect(on_done)

    def work():
        try:
            m = addons.install(aid, progress=lambda g, t: br.progress.emit(g, t), stop=cancel.is_set, info=info)
            br.done.emit(m, "")
        except Exception as ex:  # noqa: BLE001
            br.done.emit(None, str(ex))
    threading.Thread(target=work, daemon=True).start()
    dlg.exec()
    while "err" not in result:                       # Abbrechen gedrückt: auf das Ende des Downloads warten
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        cancel.wait(0.05)
    if result["err"]:
        if result["err"] != "abgebrochen":
            QMessageBox.warning(parent, "Zusatzpaket", f"Installation fehlgeschlagen:\n{result['err']}")
        return False
    QMessageBox.information(parent, "Zusatzpaket", f"{spec['name']} ist installiert.")
    return True


class AddonsBox(QGroupBox):
    """Gruppe „Zusatzpakete“ für den Einstellungsdialog."""

    def __init__(self, parent=None):
        super().__init__("Zusatzpakete", parent)
        self.v = QVBoxLayout(self)
        t = QLabel("Große Erweiterungen, die nicht jeder braucht. SimCraft lädt sie erst bei Bedarf von GitHub.")
        t.setWordWrap(True)
        t.setStyleSheet(f"color: {style.TEXT_DIM}; font-size: 11px;")
        self.v.addWidget(t)
        self.rows = {}
        for aid in addons.CATALOG:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel()
            lbl.setWordWrap(True)
            lbl.setToolTip(addons.CATALOG[aid]["info"])
            h.addWidget(lbl, 1)
            b = QPushButton()
            b.clicked.connect(lambda _=False, a=aid: self._toggle(a))
            h.addWidget(b, 0, Qt.AlignTop)
            self.v.addWidget(w)
            self.rows[aid] = (lbl, b)
            self.refresh(aid)

    def refresh(self, aid):
        lbl, b = self.rows[aid]
        spec, m = addons.CATALOG[aid], addons.installed(aid)
        if m:
            state = f"installiert ({num(m['size'] / 1e6, ".0f")} MB)"
            if addons.outdated(aid):
                state += " – neuere Fassung verfügbar"
        else:
            state = "nicht installiert"
        lbl.setText(f"<b>{spec['name']}</b> · {state}<br><span style='color:{style.TEXT_DIM}'>{spec['info']}</span>")
        b.setText("Aktualisieren" if m and addons.outdated(aid) else ("Entfernen" if m else "Installieren"))

    def _toggle(self, aid):
        if addons.installed(aid) and not addons.outdated(aid):
            if QMessageBox.question(self, "Zusatzpaket entfernen",
                                    f"{addons.CATALOG[aid]['name']} entfernen? Es lässt sich jederzeit wieder "
                                    "installieren.") != QMessageBox.Yes:
                return
            try:
                addons.remove(aid)
            except OSError as ex:
                QMessageBox.warning(self, "Zusatzpaket", f"Entfernen nicht möglich (wird es gerade benutzt?):\n{ex}")
        else:
            install(self, aid)
        self.refresh(aid)
