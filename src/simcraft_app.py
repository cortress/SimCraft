"""Entry point of SimCraft (also for the portable EXE)."""
import os
import sys


def _setup_env():
    os.environ.setdefault("QT_API", "pyside6")
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    cache = os.path.join(base, "cache")
    try:
        os.makedirs(cache, exist_ok=True)
        test = os.path.join(cache, ".w")
        open(test, "w").close()
        os.remove(test)
    except OSError:
        cache = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SimCraft", "cache")
        os.makedirs(cache, exist_ok=True)
    os.environ.setdefault("NUMBA_CACHE_DIR", cache)
    threads = 0
    try:                                   # setting "Threads" (0 = all)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from simcraft import settings
        threads = int(settings.get("threads", 0) or 0)
    except Exception:  # noqa: BLE001
        pass
    n = str(threads if threads > 0 else (os.cpu_count() or 1))
    os.environ.setdefault("NUMBA_NUM_THREADS", n)
    if threads > 0:
        os.environ.setdefault("MKL_NUM_THREADS", n)
        os.environ.setdefault("OMP_NUM_THREADS", n)
    if getattr(sys, "frozen", False):
        # The portable version only ships the MKL kernels up to AVX2 (size); MKL must not look for others.
        os.environ.setdefault("MKL_ENABLE_INSTRUCTIONS", "AVX2")
        # find MKL (PARDISO) in the EXE folder
        internal = getattr(sys, "_MEIPASS", base)
        for cand in ("mkl_rt.2.dll", "mkl_rt.dll", "mkl_rt.3.dll"):
            p = os.path.join(internal, cand)
            if os.path.isfile(p):
                os.environ.setdefault("PYPARDISO_MKL_RT", p)
                break
        os.add_dll_directory(internal)
    return base


def main():
    if "--gmsh-worker" in sys.argv:        # gmsh helper process (issue 1): without Qt, without settings
        try:                               # no error window of the EXE: the main process reports the error
            from simcraft import gmsh_worker
            code = gmsh_worker.main(sys.argv[sys.argv.index("--gmsh-worker") + 1:])
        except BaseException:  # noqa: BLE001
            code = 2
        os._exit(code)
    base = _setup_env()
    if "--selftest" in sys.argv:
        from simcraft.selftest import run
        sys.exit(0 if run(os.path.join(base, "selftest.txt")) else 1)
    from PySide6.QtWidgets import QApplication, QSplashScreen
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap, QPainter, QColor, QFont, QIcon

    if sys.platform == "win32":
        # own app ID: the taskbar shows the SimCraft icon instead of the Python icon
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SimCraft.SimCraft")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("SimCraft")
    for d in (getattr(sys, "_MEIPASS", base), base, os.path.join(base, "..", "build")):
        ico = os.path.join(d, "simcraft.ico")
        if os.path.isfile(ico):
            app.setWindowIcon(QIcon(ico))
            break
    from simcraft.gui import style
    style.load_fonts([base, getattr(sys, "_MEIPASS", base)])
    from simcraft import settings as _settings
    from simcraft import i18n
    i18n.init()
    i18n.install_qt()          # before importing the UI (English: translate texts at the Qt boundary)
    style.set_theme(_settings.get("theme", "dark"))
    app.setStyle("Fusion")
    app.setPalette(style.palette())
    app.setFont(style.app_font())
    app.setStyleSheet(style.stylesheet())

    pm = QPixmap(520, 220)
    pm.fill(QColor(style.BG))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    f = QFont(style.FONT_FAMILY, 34, QFont.Bold)
    p.setFont(f)
    p.setPen(QColor(style.TEXT))
    p.drawText(40, 110, "Sim")
    w1 = p.fontMetrics().horizontalAdvance("Sim")
    f2 = QFont(style.FONT_FAMILY, 34, QFont.Light)
    f2.setItalic(True)
    p.setFont(f2)
    p.setPen(QColor(style.ACCENT))
    p.drawText(40 + w1 + 4, 110, "Craft")
    p.setFont(QFont(style.FONT_FAMILY, 10))
    p.setPen(style.fg(150))
    p.drawText(42, 150, "Lade Löser und Grafik …")
    p.end()
    splash = QSplashScreen(pm, Qt.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()

    from simcraft.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    splash.finish(w)
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        a = sys.argv[1]
        if a.lower().endswith(".simcraft"):
            w.open_project(a)
        else:
            w.load_cad(a)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
