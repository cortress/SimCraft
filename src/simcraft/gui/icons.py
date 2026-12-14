"""Outline-Icons (Stroke 1.8, runde Enden) als QIcon aus SVG."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt, QRectF
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer

_P = {
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l3 3v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2z"/><path d="M8 3v5h7V3"/><path d="M8 21v-7h8v7"/>',
    "project": '<path d="M4 4h16v16H4z"/><path d="M4 9h16M9 9v11"/>',
    "mesh": '<path d="M12 3l8 5v8l-8 5-8-5V8z"/><path d="M12 3v18M4 8l16 8M20 8L4 16"/>',
    "play": '<path d="M8 5l11 7-11 7z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "iso": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
    "front": '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "top": '<path d="M4 9l8-5 8 5-8 5z"/>',
    "fit": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    "camera": '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
    "export": '<path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 15v4h14v-4"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
    "select": '<path d="M5 3l14 8-6 2-2 6z"/>',
    "clear": '<path d="M6 6l12 12M18 6L6 18"/>',
    "anim": '<path d="M3 12c3-6 6-6 9 0s6 6 9 0"/>',
    "edges": '<path d="M4 4h16v16H4zM4 12h16M12 4v16"/>',
    # Menueband
    "static": '<path d="M3 15h14l3-3"/><path d="M3 18h14"/><path d="M17 15v3"/><path d="M14 4v7M11.5 8.5 14 11l2.5-2.5"/>',
    "modal": '<path d="M3 12c1.5-5 3-5 4.5 0s3 5 4.5 0 3-5 4.5 0 3 5 4.5 0"/>',
    "thermal": '<path d="M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z"/><path d="M12 9v7"/>',
    "fixed": '<path d="M12 3v9M7 12h10"/><path d="M5 16h14M7 16l-2 4M11 16l-2 4M15 16l-2 4M19 16l-2 4"/>',
    "displacement": '<path d="M12 3v7"/><path d="M8 10h8l-4 5z"/><circle cx="9" cy="17.5" r="1.5"/><circle cx="15" cy="17.5" r="1.5"/><path d="M5 21h14"/>',
    "force": '<path d="M12 3v14M7 12l5 5 5-5"/><path d="M5 21h14"/>',
    "pressure": '<path d="M4 20h16"/><path d="M6 4v10M18 4v10M12 4v10"/><path d="M4.5 12 6 14l1.5-2M10.5 12 12 14l1.5-2M16.5 12 18 14l1.5-2"/>',
    "gravity": '<path d="M12 3v12M8 11l4 4 4-4"/><path d="M9 20.5a3 3 0 1 1 6 0"/>',
    "thermal_strain": '<path d="M7 13V5a2 2 0 0 1 4 0v8a3.5 3.5 0 1 1-4 0z"/><path d="M15 8h6M18.5 5.5 21 8l-2.5 2.5M15 15h6M18.5 12.5 21 15l-2.5 2.5"/>',
    "temperature": '<path d="M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z"/><path d="M16 6h3M16 10h3"/>',
    "heat_flux": '<path d="M4 20h16"/><path d="M8 16c-2-3 2-5 0-9M12 16c-2-3 2-5 0-9M16 16c-2-3 2-5 0-9"/>',
    "heat_power": '<path d="M12 21c-4 0-6-3-5-6 1-2 3-3 3-6 3 2 5 5 5 7 1-1 1-2 1-3 2 2 2 4 1 5-1 2-3 3-5 3z"/>',
    "convection": '<path d="M3 8h11a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h8"/>',
    "volume_heat": '<rect x="5" y="5" width="14" height="14" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M12 7v1.5M12 15.5V17M7 12h1.5M15.5 12H17"/>',
    "bolt": '<path d="M8 3h8l2 3-2 3H8L6 6z"/><path d="M10 9v12h4V9"/><path d="M10 13l4-1.5M10 16.5l4-1.5M10 20l4-1.5"/>',
    "weld": '<path d="M3 20h18M3 20V9h6v11"/><path d="M9 20c0-4 2-7 6-7"/><path d="M9 14l3 3M9 17.5l1.5 1.5"/>',
    "pdf": '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/><path d="M9 13h6M9 17h4"/>',
    "cube": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/><circle cx="12" cy="12" r="1.2"/>',
    "back": '<rect x="5" y="5" width="14" height="14" rx="2" stroke-dasharray="3 2.5"/>',
    "bottom": '<path d="M4 15l8 5 8-5-8-5z"/>',
    "left": '<path d="M5 5h10l4 3v11H9l-4-3z"/>',
    "right": '<path d="M19 5H9L5 8v11h10l4-3z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "first": '<path d="M6 5v14M18 6l-9 6 9 6z"/>',
    "last": '<path d="M18 5v14M6 6l9 6-9 6z"/>',
    "prev": '<path d="M15 6l-6 6 6 6"/>',
    "next": '<path d="M9 6l6 6-6 6"/>',
    "result": '<rect x="4" y="4" width="5" height="16" rx="1.5"/><path d="M13 7h7M13 12h7M13 17h7"/>',
    "persp": '<path d="M3 5l7 3v8l-7 3z"/><path d="M10 8l11-3v14l-11-3"/><path d="M3 5l18 0M3 19h18" stroke-dasharray="2 2.5"/>',
    "ortho": '<rect x="3" y="7" width="10" height="10" rx="1"/><rect x="11" y="4" width="10" height="10" rx="1"/><path d="M3 7l8-3M13 7l8-3M13 17l8-3"/>',
    "wind": '<path d="M3 8h11a3 3 0 1 0-3-3"/><path d="M3 12h16a3 3 0 1 1-3 3"/><path d="M3 16h7"/>',
    "flow": '<path d="M3 8h6c3 0 4 2 6 2s3-1 6-1"/><path d="M3 15h6c3 0 4 2 6 2s3-1 6-1"/><path d="M17 6l3 3-3 3"/>',
    "inlet": '<path d="M3 12h11"/><path d="M10 8l4 4-4 4"/><path d="M18 4v16"/>',
    "outlet": '<path d="M6 4v16"/><path d="M10 12h11"/><path d="M17 8l4 4-4 4"/>',
    "slip": '<path d="M4 18h16"/><path d="M6 14h9"/><path d="M12 11l3 3-3 3"/><path d="M6 8h12"/>',
    "symmetry": '<path d="M12 3v18" stroke-dasharray="2 2.5"/><path d="M9 7L4 12l5 5z"/><path d="M15 7l5 5-5 5z"/>',
    "domain": '<rect x="3" y="6" width="18" height="12" rx="1.5"/><path d="M8 12h5"/><path d="M11 10l2 2-2 2"/><rect x="14" y="10" width="3" height="4" rx="1"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "menu":'<path d="M4 7h16M4 12h16M4 17h16"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
}


def icon(name: str, color: str | None = None, size: int = 32) -> QIcon:
    if color is None:
        from . import style
        color = style.ICON
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_P[name]}</svg>')
    r = QSvgRenderer(QByteArray(svg.encode()))
    ic = QIcon()
    for s in (size, size * 2):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        r.render(p, QRectF(0, 0, s, s))
        p.end()
        ic.addPixmap(pm)
    return ic


def set_icon(w, name: str, primary: bool = False, size: int = 32):
    """Icon setzen und merken (Knopf oder QLabel), damit refresh_icons() es beim Themenwechsel neu zeichnet."""
    from . import style
    w.setProperty("iconName", name)
    w.setProperty("iconPrimary", bool(primary))
    w.setProperty("iconPx", int(size))
    ic = icon(name, style.ICON_PRIMARY if primary else style.ICON, size)
    if hasattr(w, "setIcon"):
        w.setIcon(ic)
    else:
        w.setPixmap(ic.pixmap(16, 16))


def refresh_icons(root):
    """Alle mit set_icon gesetzten Icons unter `root` in den Farben des aktuellen Themas neu zeichnen."""
    from PySide6.QtWidgets import QWidget
    for w in [root] + root.findChildren(QWidget):
        name = w.property("iconName")
        if name:
            set_icon(w, name, bool(w.property("iconPrimary")), int(w.property("iconPx") or 32))
