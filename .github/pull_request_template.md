## What and why

<!-- What does this change, and why? Link issues: "Fixes #123", known issues: "KI-07". -->

## How tested

- [ ] `tests\validate.py` – ALLE TESTS BESTANDEN (all tolerances ≤ 2 %)
- [ ] `tests\gui_smoke.py ..\samples\platte_bohrungen.step` – GUI-TEST BESTANDEN
- [ ] Other tests for the touched area (CFD / STL / G-code / updater): …
- [ ] New validation case added (for new analysis features)

## Checklist

- [ ] UI text: English entries in `src/simcraft/locale/en.json`, `build\i18n_check.py` clean
- [ ] UI changes: screenshots attached (German and English)
- [ ] `CHANGELOG.md` updated; docs updated if behaviour changed
- [ ] New dependency? Listed in `LICENSES.md` with a GPL-3.0-compatible license
- [ ] AI-assisted? Say which parts, and that you reviewed them ([AGENTS.md](../AGENTS.md))
