# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting instead:
*Security › Report a vulnerability* on https://github.com/cortress/SimCraft. You will get an answer as soon as
possible; please allow time for a fix before disclosure.

## Scope

Relevant areas are especially:

- **Auto-updater** (`src/simcraft/updater.py`): downloads releases from `github.com/cortress/SimCraft`
  over HTTPS, checks size and the SHA-256 digest published by GitHub, refuses ZIP entries outside the target
  folder, and replaces the program files via a PowerShell helper script after SimCraft exits.
- Loading project files (`.simcraft`, a ZIP with JSON and the embedded CAD model) and CAD/G-code files from
  untrusted sources.

## Supported versions

Only the latest release receives fixes. With auto-update enabled (default), SimCraft installs it on restart.

## Note on results

SimCraft results are engineering estimates, not certified calculations. Wrong results are bugs, not security
issues – please report them as normal issues (they are taken seriously).
