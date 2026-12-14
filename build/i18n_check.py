"""List German UI strings in the source code that have no entry in a translation file yet.

Usage:  _tools\\python\\python.exe build\\i18n_check.py [en]

Heuristic: every string literal / f-string (as template with {}) that looks like human text.
Some hits are not UI text (file names, solver keywords) - those simply need no entry.
A second, exact check: start SimCraft with SIMCRAFT_LANG=en SIMCRAFT_I18N_MISSING=missing.txt and click
through; every untranslated text that was actually shown is appended to missing.txt.
"""
import ast
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PKG = os.path.join(ROOT, "src", "simcraft")
SKIP_FILES = {"selftest.py", "style.py", "icons.py", "su2.py", "i18n.py", "updater.py"}
SKIP_CALLS = {"setObjectName", "setProperty", "get", "set", "setStyleSheet", "startswith", "endswith", "split", "join",
              "replace", "encode", "decode", "open", "getattr", "setattr", "hasattr", "compile", "search", "match",
              "sub", "findall", "set_icon", "icon", "strftime", "Path", "rstrip", "strip", "lower", "einsum"}


def candidates():
    out = {}
    for f in sorted(glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True)):
        if os.path.basename(f) in SKIP_FILES:
            continue
        tree = ast.parse(open(f, encoding="utf-8").read())
        skip = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and n.body \
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
                skip.add(id(n.body[0].value))                                    # docstrings
            if isinstance(n, ast.JoinedStr):
                skip.update(id(v) for v in n.values)
            if isinstance(n, ast.Call):
                name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                if name in SKIP_CALLS:
                    skip.update(id(a) for a in n.args)
        for n in ast.walk(tree):
            if id(n) in skip:
                continue
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                s = n.value
            elif isinstance(n, ast.JoinedStr):
                s = "".join(v.value.replace("{", "{{").replace("}", "}}") if isinstance(v, ast.Constant) else "{}"
                            for v in n.values)
            else:
                continue
            s = re.sub(r"\{:[^}]*\}", "{}", s).strip(" ,·")
            if not re.search(r"[äöüÄÖÜß]|\b(der|die|das|und|nicht|mit|für|ist|bitte|Bitte)\b", s):
                continue                                                         # only clearly German text
            if re.fullmatch(r"[\w.\-/\\:*]+", s):
                continue
            out.setdefault(s, f"{os.path.relpath(f, ROOT)}:{n.lineno}")
    return out


def main():
    lang = sys.argv[1] if len(sys.argv) > 1 else "en"
    path = os.path.join(PKG, "locale", f"{lang}.json")
    have = {k.strip(" ,·") for k in json.load(open(path, encoding="utf-8"))}
    missing = {s: loc for s, loc in candidates().items() if s not in have}
    for s, loc in sorted(missing.items(), key=lambda t: t[1]):
        print(f"{loc}\t{json.dumps(s, ensure_ascii=False)}")
    print(f"\n{len(missing)} German strings without an entry in {os.path.relpath(path, ROOT)}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
