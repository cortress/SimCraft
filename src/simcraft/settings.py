"""Einstellungen portabel neben der EXE (settings.json); falls dort nicht
beschreibbar, unter %APPDATA%\\SimCraft."""
from __future__ import annotations

import json
import os
import sys


def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _path() -> str:
    d = app_dir()
    if os.access(d, os.W_OK):
        return os.path.join(d, "settings.json")
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SimCraft")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "settings.json")


_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            with open(_path(), encoding="utf-8") as f:
                _cache = json.load(f)
        except (OSError, ValueError):
            _cache = {}
    return _cache


def get(key, default=None):
    return _load().get(key, default)


def set(key, value):  # noqa: A001
    d = _load()
    d[key] = value
    try:
        with open(_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
    except OSError:
        pass
