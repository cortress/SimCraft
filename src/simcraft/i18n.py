"""Languages / Sprachen.

Source texts in the code are German. Other languages come from ``locale/<lang>.json``
(``{"German text": "translation"}``). Keys may be templates with ``{}`` placeholders for
f-strings, e.g. ``"Mode {}: {} Hz"`` -> ``"Mode {}: {} Hz"``; placeholders can be reordered in
the translation with ``{0}``, ``{1}``.

For German (default) nothing is changed. For any other language ``install_qt()`` hooks the
Qt text setters (labels, buttons, menus, tooltips, message boxes, combo boxes, log ...), so the
GUI code keeps plain German strings. Non-Qt output (3D view, PDF report) calls ``tr()`` directly.

Find missing translations: run with ``SIMCRAFT_LANG=en SIMCRAFT_I18N_MISSING=<file>``; every
German text shown without a translation is appended to <file>. ``build/i18n_check.py`` lists
strings from the source code that have no entry yet.
"""
from __future__ import annotations

import json
import os
import re
import string
import sys

LANGS = {"de": "Deutsch", "en": "English"}
_lang = "de"
_exact: dict[str, str] = {}
_templates: list[tuple[str, re.Pattern, str, bool]] = []
_cache: dict[str, str] = {}
_missing_file = os.environ.get("SIMCRAFT_I18N_MISSING")
_missing_seen: set[str] = set()
_ORIG = 0x0100 + 500          # Qt.UserRole + 500: German original of a combo box entry


def locale_dir() -> str:
    for base in (getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(__file__))):
        if base:
            for d in (os.path.join(base, "locale"), os.path.join(base, "simcraft", "locale")):
                if os.path.isdir(d):
                    return d
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "locale")


def system_language() -> str:
    try:
        import ctypes
        if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x07:
            return "de"
        return "en"
    except Exception:  # noqa: BLE001
        import locale
        return "de" if (locale.getlocale()[0] or "").lower().startswith(("de", "german")) else "en"


def language() -> str:
    return _lang


def init(lang: str | None = None) -> str:
    """Pick the language: argument, SIMCRAFT_LANG, setting 'language', else the Windows language."""
    global _lang
    if not lang:
        lang = os.environ.get("SIMCRAFT_LANG")
    if not lang:
        from . import settings
        lang = settings.get("language") or system_language()
    _lang = lang if lang in LANGS else "en"
    _exact.clear()
    _lower.clear()
    _templates.clear()
    _cache.clear()
    if _lang != "de":
        load(os.path.join(locale_dir(), f"{_lang}.json"))
    return _lang


def load(path: str) -> None:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    for k, v in d.items():
        if not v or k.startswith("_"):
            continue
        frag = k[:1] in ", ·"                 # fragment of a composed text (", außen {} mm")
        k, v = k.strip(" ,·"), v.strip(" ,·")
        _lower.setdefault(k.lower(), v)
        if "{}" in k:
            parts = list(string.Formatter().parse(k))
            lit = "".join(p[0] for p in parts)
            if not re.search(r"[A-Za-zÄÖÜäöüß]{2,}", lit):
                continue
            rx = "".join(re.escape(p[0]) + ("(.+?)" if p[1] is not None else "") for p in parts)
            prefix = parts[0][0] if parts else ""
            _templates.append((prefix, re.compile(rx, re.S), v, frag and k.startswith("{}")))
        else:
            _exact[k] = v
    _templates.sort(key=lambda t: -len(t[1].pattern))


_lower: dict[str, str] = {}
_HARD = re.compile(r"(<br\s*/?>|\n|<p[^>]*>|</p>|<li>|</li>|</?b>|</?i>|</?span[^>]*>|&nbsp;|  +| · | – | — | \| )")
_SENT = re.compile(r"((?<=[.!?])\s+(?=[A-ZÄÖÜ„]))")
_STAMP = re.compile(r"(\s*(?:\[\d{1,2}:\d\d:\d\d\]\s*)?(?:[•▸▾⚠]\s*)?)(.*)", re.S)
_EDGE = re.compile(r"(.*?)((?:\s*\[[^\]]*\])?[\s:…,.]*)", re.S)
_COMMA = re.compile(r"(, )")
_NUMBERED = re.compile(r"(.+?)( \d+| \(\d+\)| \([^()]*\))", re.S)
_NOISE = re.compile(r"[-+\d.,\s/×()e%|]*\s*[A-Za-zµ°²³·/]{0,5}|[\w\-. ]+\.(step|stp|stl|igs|iges|brep|simcraft|femsim|pdf|png|csv|vtu|gcode|3mf)"
                    r"|https?://\S+|[A-Z]:\\\S.*", re.I)


def tr(s, _depth=0):
    """Translate a (rendered) German text into the current language."""
    if _lang == "de" or not isinstance(s, str) or not s:
        return s
    r = _cache.get(s)
    if r is not None:
        return r
    r = _translate(s, _depth)
    if r is None:
        r = s
        if (_missing_file and _depth == 0 and re.search(r"[A-Za-zÄÖÜäöüß]{3,}", s) and s not in _missing_seen
                and not _NOISE.fullmatch(s.strip())):
            _missing_seen.add(s)
            try:
                with open(_missing_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(s, ensure_ascii=False) + "\n")
            except OSError:
                pass
    if len(_cache) > 20000:
        _cache.clear()
    _cache[s] = r
    return r


def _group(g, depth):
    return tr(g, depth + 1) if depth < 5 else g


def _whole(s: str, depth: int, forbid: str | None = None):
    """Translate s as one unit (exact entry or template), ignoring time stamps, units and edges."""
    if s in _exact:
        return _exact[s]
    lead, mid = _STAMP.fullmatch(s).groups()
    m = _EDGE.fullmatch(mid)
    core, trail = m.group(1), m.group(2)
    if not re.search(r"[A-Za-zÄÖÜäöüß]{2,}", core):
        return None
    for c, t in ((mid, ""), (core, trail)) if trail else ((mid, ""),):
        if c in _exact:
            return lead + _exact[c] + t
        if c.isupper() and c.lower() in _lower:
            return lead + _lower[c.lower()].upper() + t
        for prefix, rx, en, frag in _templates:
            if not c.startswith(prefix) or (frag and depth == 0 and not forbid):
                continue
            mm = rx.fullmatch(c)
            if mm and forbid and any(forbid in g for g in mm.groups()):
                continue                       # a placeholder would swallow a neighbouring piece
            if mm:
                try:
                    return lead + en.format(*[_group(g, depth) for g in mm.groups()]) + t
                except (IndexError, KeyError, ValueError):
                    break
    mm = _NUMBERED.fullmatch(core)                 # "Kraft 1", "Kopfseite (0)", "Schraube 1 (M8 8.8)"
    if mm and depth < 5:
        base = _whole(mm.group(1), depth + 1)
        if base is not None:
            return lead + base + mm.group(2) + trail
    return None


def _translate(s: str, depth: int):
    r = _whole(s, depth)
    if r is not None or depth >= 5:
        return r
    best, best_left = None, None
    for rx in (_HARD, _SENT, _COMMA):                     # composed text: longest translatable runs of pieces
        parts = rx.split(s)                       # [text, sep, text, sep, ..., text]
        if len(parts) < 3:
            continue
        out, i, changed, left = [], 0, False, 0
        while i < len(parts):
            hit = None
            for j in range(len(parts) - 1, i - 1, -2):
                cand = "".join(parts[i:j + 1])
                if not cand.strip():
                    break
                t = _whole(cand, depth, ", " if rx is _COMMA else None) if j > i else _translate(cand, depth + 1)
                if t is not None and t != cand:
                    hit = (j, t)
                    break
            if hit:
                j, t = hit
                out.append(t)
                changed = True
            else:
                j = i
                out.append(parts[i])
                left += len(parts[i])
            if j + 1 < len(parts):
                out.append(parts[j + 1])
            i = j + 2
        if changed and (best_left is None or left < best_left):   # the split that leaves least German
            best, best_left = "".join(out), left
            if not left:
                break
    return best


def num(x, spec=".3g") -> str:
    """Decimal number in the style of the language (German: comma)."""
    s = format(x, spec)
    return s.replace(".", ",") if _lang == "de" else s


def grp(n, spec=",.0f") -> str:
    """Large number with thousands separator (German: 66.230, English: 66,230)."""
    s = format(n, spec)
    return s.replace(",", ".") if _lang == "de" else s


def tr_list(items):
    return [tr(x) for x in items]


# ----------------------------------------------------------------- Qt hooks
def _a(args, idx=None):
    """Translate str positional args (all, or only the given indices)."""
    return tuple(tr(a) if isinstance(a, str) and (idx is None or i in idx) else a for i, a in enumerate(args))


def install_qt() -> None:
    """Translate GUI text at the Qt boundary. Call before importing the GUI modules."""
    if _lang == "de":
        return
    from PySide6 import QtWidgets as W, QtGui as G

    def patch(cls, name, idx=None):
        orig = getattr(cls, name)

        def f(self, *a, **k):
            return orig(self, *_a(a, idx), **k)
        setattr(cls, name, f)

    def patch_static(cls, name, idx):
        orig = getattr(cls, name)

        def f(*a, **k):
            return orig(*_a(a, idx), **{kk: tr(v) if kk in ("caption", "filter", "title", "text", "label") else v
                                        for kk, v in k.items()})
        setattr(cls, name, staticmethod(f))

    for cls, names in ((W.QLabel, ("setText",)), (W.QAbstractButton, ("setText",)),
                       (W.QWidget, ("setToolTip", "setWindowTitle", "setStatusTip", "setWhatsThis")),
                       (G.QAction, ("setText", "setToolTip", "setStatusTip", "setIconText")),
                       (W.QGroupBox, ("setTitle",)), (W.QMenu, ("setTitle", "addMenu", "addSection")),
                       (W.QLineEdit, ("setPlaceholderText",)), (W.QPlainTextEdit, ("appendPlainText",)),
                       (W.QTextEdit, ("append",)), (W.QMessageBox, ("setText", "setInformativeText")),
                       (W.QAbstractSpinBox, ("setSpecialValueText",)),
                       (W.QSpinBox, ("setSuffix", "setPrefix")), (W.QDoubleSpinBox, ("setSuffix", "setPrefix")),
                       (W.QTreeWidgetItem, ("setText",)), (W.QListWidgetItem, ("setText",)),
                       (W.QTableWidgetItem, ("setText",)), (W.QProgressBar, ("setFormat",))):
        for n in names:
            patch(cls, n)
    for cls in (W.QMenu, W.QToolBar):
        patch(cls, "addAction")
    patch(W.QFormLayout, "addRow", {0})
    patch(W.QFormLayout, "insertRow", {1})
    from PySide6.QtCore import QLocale        # numbers with decimal point, without thousands separator
    loc = QLocale(QLocale.English, QLocale.UnitedStates)
    loc.setNumberOptions(QLocale.OmitGroupSeparator)
    QLocale.setDefault(loc)
    patch(W.QTabWidget, "addTab")
    patch(W.QTabWidget, "insertTab")
    patch(W.QTabWidget, "setTabText")
    patch(W.QTabWidget, "setTabToolTip")
    for n in ("setHorizontalHeaderLabels", "setVerticalHeaderLabels"):
        orig_h = getattr(W.QTableWidget, n)
        setattr(W.QTableWidget, n, lambda self, labels, _o=orig_h: _o(self, tr_list(labels)))
    orig_th = W.QTreeWidget.setHeaderLabels
    W.QTreeWidget.setHeaderLabels = lambda self, labels: orig_th(self, tr_list(labels))
    orig_dt = G.QPainter.drawText
    G.QPainter.drawText = lambda self, *a: orig_dt(self, *_a(a))
    for n, idx in (("information", {1, 2}), ("warning", {1, 2}), ("critical", {1, 2}), ("question", {1, 2}),
                   ("about", {1, 2})):
        patch_static(W.QMessageBox, n, idx)
    for n in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory"):
        patch_static(W.QFileDialog, n, {1, 3})
    for n in ("getText", "getDouble", "getInt", "getItem"):
        patch_static(W.QInputDialog, n, {1, 2})

    # combo boxes: show the translation, but code keeps seeing the German original
    C = W.QComboBox
    o_add, o_ins, o_txt, o_cur, o_find, o_set = (C.addItem, C.insertItem, C.itemText, C.currentText, C.findText,
                                                 C.setItemText)

    def add_item(self, *a, **k):
        a = list(a)
        i = 1 if a and not isinstance(a[0], str) else 0      # (icon, text, data)
        orig = a[i] if i < len(a) else ""
        if isinstance(orig, str):
            a[i] = tr(orig)
        o_add(self, *a, **k)
        self.setItemData(self.count() - 1, orig, _ORIG)

    def insert_item(self, index, *a, **k):
        a = list(a)
        i = 1 if a and not isinstance(a[0], str) else 0
        orig = a[i] if i < len(a) else ""
        if isinstance(orig, str):
            a[i] = tr(orig)
        o_ins(self, index, *a, **k)
        pos = index if 0 <= index < self.count() else self.count() - 1
        self.setItemData(pos, orig, _ORIG)

    def add_items(self, items):
        for t in items:
            add_item(self, t)

    def item_text(self, i):
        o = self.itemData(i, _ORIG)
        return o if isinstance(o, str) else o_txt(self, i)

    def current_text(self):
        i = self.currentIndex()
        o = self.itemData(i, _ORIG) if i >= 0 else None
        return o if isinstance(o, str) else o_cur(self)

    def find_text(self, text, *a):
        for i in range(self.count()):
            if item_text(self, i) == text:
                return i
        return o_find(self, text, *a)

    def set_item_text(self, i, text):
        o_set(self, i, tr(text))
        self.setItemData(i, text, _ORIG)

    C.addItem, C.insertItem, C.addItems, C.itemText = add_item, insert_item, add_items, item_text
    C.currentText, C.findText, C.setItemText = current_text, find_text, set_item_text

    # constructors with text arguments
    def wrap(mod, name, idx=None):
        base = getattr(mod, name)
        sub = type(name, (base,), {"__init__": lambda self, *a, **k: base.__init__(self, *_a(a, idx), **k)})
        setattr(mod, name, sub)

    for n in ("QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QMenu", "QTableWidgetItem",
              "QListWidgetItem"):
        wrap(W, n)
    wrap(G, "QAction")
    base_ti = W.QTreeWidgetItem
    W.QTreeWidgetItem = type("QTreeWidgetItem", (base_ti,), {
        "__init__": lambda self, *a, **k: base_ti.__init__(
            self, *[tr_list(x) if isinstance(x, list) and all(isinstance(s, str) for s in x) else x for x in a], **k)})
