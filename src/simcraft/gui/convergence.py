"""Live-Verlauf einer Strömungsrechnung: Druckresiduum (log, links) und c_W (rechts) über den Iterationen.
Einfach mit QPainter gezeichnet (keine Plot-Bibliothek nötig)."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QFont, QPainterPath
from PySide6.QtWidgets import QWidget

from . import style

C_RES = QColor(style.ACCENT)
C_CD = QColor(229, 160, 61)
C_GRID = QColor(255, 255, 255, 22)
C_TEXT = QColor(255, 255, 255, 160)


class ConvergencePlot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.clear()

    def clear(self):
        self.it: list[int] = []
        self.res: list[float] = []
        self.cd: list[float] = []
        self.title = ""
        self.update()

    def add(self, it: int, res: float, cd: float | None = None):
        self.it.append(it)
        self.res.append(res)
        if cd is not None:
            self.cd.append(cd)
        self.update()

    def set_history(self, it, res, cd=None):
        self.it, self.res, self.cd = list(it), list(res), list(cd or [])
        self.update()

    # ------------------------------------------------------------ Zeichnen
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(style.FONT_FAMILY, 8)
        p.setFont(f)
        w, h = self.width(), self.height()
        r = QRectF(38, 22, w - 38 - (44 if self.cd else 10), h - 22 - 22)
        p.setPen(C_TEXT)
        p.drawText(QRectF(0, 2, w, 16), Qt.AlignLeft | Qt.AlignVCenter, "  Residuum Druck (log)")
        if self.cd:
            p.setPen(C_CD)
            p.drawText(QRectF(0, 2, w - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f"c_W = {self.cd[-1]:.4f}")
        if len(self.it) < 2:
            p.setPen(C_TEXT)
            p.drawText(r, Qt.AlignCenter, "Verlauf erscheint beim Rechnen")
            return
        x0, x1 = self.it[0], max(self.it[-1], self.it[0] + 1)
        rv = [v for v in self.res if math.isfinite(v)] or [0.0]
        y0, y1 = math.floor(min(rv)), math.ceil(max(rv))
        if y1 - y0 < 1:
            y1 = y0 + 1

        def X(i):
            return r.left() + (i - x0) / (x1 - x0) * r.width()

        def Y(v, lo, hi):
            return r.bottom() - (v - lo) / (hi - lo) * r.height()
        p.setPen(QPen(C_GRID, 1))
        step = max(1, (y1 - y0) // 5)
        for v in range(y0, y1 + 1, step):
            y = Y(v, y0, y1)
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(C_TEXT)
            p.drawText(QRectF(0, y - 7, r.left() - 4, 14), Qt.AlignRight | Qt.AlignVCenter, f"{v}")
            p.setPen(QPen(C_GRID, 1))
        p.setPen(C_TEXT)
        p.drawText(QRectF(r.left(), r.bottom() + 3, r.width(), 16), Qt.AlignLeft, f"{x0}")
        p.drawText(QRectF(r.left(), r.bottom() + 3, r.width(), 16), Qt.AlignRight, f"Iteration {self.it[-1]}")
        self._line(p, [X(i) for i in self.it], [Y(v, y0, y1) for v in self.res], C_RES)
        if len(self.cd) >= 2:
            n = len(self.cd)
            tail = self.cd[n // 3:] if n > 6 else self.cd     # Anfangsspitzen ausblenden
            lo, hi = min(tail), max(tail)
            pad = max((hi - lo) * 0.15, abs(hi) * 1e-3, 1e-6)
            lo, hi = lo - pad, hi + pad
            its = self.it[-n:]
            ys = [min(max(Y(v, lo, hi), r.top()), r.bottom()) for v in self.cd]
            self._line(p, [X(i) for i in its], ys, C_CD)
            p.setPen(C_CD)
            for v in (lo, hi):
                p.drawText(QRectF(r.right() + 4, Y(v, lo, hi) - 7, 44, 14), Qt.AlignLeft | Qt.AlignVCenter,
                           f"{v:.3g}")

    @staticmethod
    def _line(p, xs, ys, col):
        path = QPainterPath(QPointF(xs[0], ys[0]))
        for x, y in zip(xs[1:], ys[1:]):
            if math.isfinite(y):
                path.lineTo(QPointF(x, y))
        p.setPen(QPen(col, 1.6))
        p.drawPath(path)
