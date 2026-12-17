# Contributing to SimCraft

Thanks for your interest! SimCraft is a portable FEM/CFD tool for Windows. Contributions of all kinds are welcome:
bug reports, validation cases, translations, documentation, code.

The project language is English. If English is hard for you, German is welcome too in issues and pull requests.

## Ways to help

- **Report a bug** – use the *Bug report* issue template. Attach the model (STEP/STL) if you can, and the
  `_update\update.log` or the log tab text if relevant.
- **Check results** – compare SimCraft with hand calculations, other FE programs or tests. Validation cases are
  the most valuable contribution: see `src/tests/validate.py`.
- **Translate** – `src/simcraft/locale/en.json` (German → English). New languages: copy `en.json` to `<code>.json`
  and add the code to `LANGS` in `src/simcraft/i18n.py`.
- **Pick a task** – [TODO.md](TODO.md) and [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md); issues labelled
  `good first issue` are a good start.

## Development setup

Windows 10/11 64-bit, CPU with AVX2, ~3 GB disk.

```powershell
git clone https://github.com/cortress/SimCraft.git
cd SimCraft
powershell -ExecutionPolicy Bypass -File build\setup.ps1   # portable Python 3.12 + packages (+ SU2) into _tools
cd src
..\_tools\python\python.exe simcraft_app.py               # start from source
..\_tools\python\python.exe tests\validate.py             # must print "ALLE TESTS BESTANDEN" (all tests passed)
```

Build the portable EXE: `powershell -ExecutionPolicy Bypass -File build\build.ps1` → `dist\SimCraft`.

Architecture, conventions and the decision log: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). A compact
overview is in [AGENTS.md](AGENTS.md) – it is written for AI agents but is the quickest map of the code
for humans too.

## Rules for code changes

1. **Accuracy first.** Every validation case must stay within **2 %** of the reference. New analysis features need
   a new case in `src/tests/validate.py` (analytical solution or well-documented benchmark).
2. **Run the tests** before opening a pull request:
   ```powershell
   cd src
   ..\_tools\python\python.exe tests\validate.py
   ..\_tools\python\python.exe tests\gui_smoke.py ..\samples\platte_bohrungen.step
   ```
   plus the CFD/STL/G-code/updater/add-on tests if you touched those areas (list in [AGENTS.md](AGENTS.md)).
3. **UI text** is German in the code (the source language of the UI; code, comments and docs are English); add the English translation to `src/simcraft/locale/en.json` and run
   `..\_tools\python\python.exe ..\build\i18n_check.py`. Check UI changes in both languages
   (Settings › Language, or `SIMCRAFT_LANG=en`).
4. Use the pinned packages from `requirements.txt`. Adding a dependency needs a good reason (EXE size!) and an
   entry in [LICENSES.md](LICENSES.md) with its license – only licenses compatible with GPL-3.0.
   Large optional programs (like OpenFOAM) do not go into the ZIP but become an **add-on** (`simcraft/addons.py`):
   a separate GitHub release that SimCraft downloads on demand. Build the package with a script in `build/`
   from the official upstream binaries, put the license text and a source link into it, and list it in
   LICENSES.md under "Optional add-ons". Add-on releases are made by the maintainer (`build\release_addon.ps1`).
5. Do not edit `.py` files with Windows PowerShell `Set-Content`/`Out-File` (breaks UTF-8).
6. Keep pull requests focused; one topic per PR. Update `CHANGELOG.md` (in English).

## Pull requests

- Fork, create a branch (`fix/…`, `feature/…`), commit, open a PR against `main`.
- Fill in the PR template (what, why, how tested, screenshots for UI changes).
- CI runs the core tests on Windows. The maintainer reviews, merges and makes releases.

## AI-assisted contributions

Welcome – please follow [AGENTS.md](AGENTS.md), review the result yourself, and say in the PR which parts were
generated. You are responsible for what you submit.

## License

By contributing you agree that your contribution is licensed under the
[GNU General Public License v3.0 or later](LICENSE), like the rest of SimCraft.

## Code of conduct

Be respectful and constructive – see [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
