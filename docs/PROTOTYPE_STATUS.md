# Prototype status

Written so a reviewer knows what they are looking at. Nothing here is a marketing claim.

## Dashboard (`app.py`): real and tested
Login, roles, throttling, SQLite threat log, live Socket.IO updates, 15 tests.
Counts such as "active threats" come from the database. When data is unavailable the UI shows `n/a` or `unavailable`, not invented numbers.

## Detection modules (~155 `.py` files): mixed
A quick static scan of the module files (a heuristic, not an audit):

| Group | Count | Meaning |
|---|---|---|
| Use real system or network APIs (psutil, sockets, subprocess, registry, hashing, HTTP) | 51 | Genuine behaviour, but not field-tested or audited |
| Generate random or simulated events | 20 | Demonstrations only; do not rely on them for detection |
| Both | 3 | Real collection plus simulated fallback |
| No clear signal | 81 | Helpers, GUI, launchers, glue; read the code |

Several modules are **Windows-only** (registry, UEFI, tray, GUI). `ultimate_main.py` launches many at once and has not been tested end to end.

## Demo values you may still see
`SecurityModulesMonitor` module statuses and the AMP-grid visualisation are static or randomised demo data and are labelled as such in the UI.

## Fixed in this clean-up
- Removed default admin password (`admin123`), a hard-coded secret key and debug-on-by-default
- Removed fake dashboard figures (98.7%, 2.4M, 99.97% uptime and similar)
- Repaired 9 modules that did not parse (merge-conflict markers, zero-width characters, broken strings, bad imports)
- Fixed a 500 error on the AMP-grid page (an undefined `moment()` helper)

## Removed from the repository
- Build output and binaries: `build/`, `dist/`, `*.exe`, `*.spec`, `*.bat`, `__pycache__`
- Runtime data: `evidence/`, `logs/`, `reports/`, `quarantine/`, `*.db`, `*.log`, baselines, state files
- Duplicates and scratch files: `README.txt`, `LICENSE.txt`, backup copies, patch notes
- `threatai.py` and `threatmodel.py`: pasted text that was never valid Python
- Two PDFs (a conflicting licence and a sample risk report with invented findings)
- `reverse_bait.py` and `BeEF.py`: offensive tooling aimed at attackers' machines does not belong in a defensive portfolio and carries legal risk

The full original is preserved in git history and the `hackathon-original` tag.

## Known limits
- Not audited, no certification of any kind
- Flask development server only
- In-memory login throttle (resets on restart, single process)
- Many modules write files to the working directory at runtime
