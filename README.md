# SentinelIT NextGEN: Cybersecurity Prototype

[![CI](https://github.com/zulu74/SentinelIT_NextGEN-CYBERSECURITY-SOFTWARE/actions/workflows/ci.yml/badge.svg)](https://github.com/zulu74/SentinelIT_NextGEN-CYBERSECURITY-SOFTWARE/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Status](https://img.shields.io/badge/status-hackathon%20prototype-orange)

A Flask security dashboard plus ~150 small, standalone Python monitoring modules
(USB, DNS, honeypots, SIEM-style logging, CVE checks, quarantine and more),
built for low-resource offices in Africa. It began as an entry for the
**Africa Deep Tech Challenge 2025** and the **Bolt Hackathon**.

> **Honest status:** this is a **hackathon prototype**, not a finished product.
> The dashboard, login, database and threat log are real and tested. Many
> detection modules are demonstrations, and some use simulated events. Exactly
> which is which is documented in [docs/PROTOTYPE_STATUS.md](docs/PROTOTYPE_STATUS.md).
> The production-grade work is in my other repositories (see below).

## What works and is tested

- Login with hashed passwords, role checks (admin-only user creation), login throttling (5 failures in 15 minutes returns HTTP 429)
- No default credentials: the first admin password is generated at first start (or set with environment variables)
- Dashboard and threat log backed by SQLite, live updates over Socket.IO
- Security headers, HttpOnly/SameSite cookies, same-origin Socket.IO
- Demo data is **off by default** and labelled `[DEMO]` when enabled
- 15 automated tests (`pytest`), lint and security scan in CI

## Run it

```bash
git clone https://github.com/zulu74/SentinelIT_NextGEN-CYBERSECURITY-SOFTWARE.git
cd SentinelIT_NextGEN-CYBERSECURITY-SOFTWARE
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py        # prints the first-admin password ONCE, serves http://127.0.0.1:5000
```

| Variable | Purpose |
|---|---|
| `SENTINELIT_SECRET_KEY` | Flask session key (random per start if unset) |
| `SENTINELIT_ADMIN_EMAIL` / `SENTINELIT_ADMIN_PASSWORD` | First admin (otherwise a random password is printed once) |
| `SENTINELIT_DATABASE_URI` | Database (default: local SQLite) |
| `SENTINELIT_ALLOWED_ORIGINS` | Extra Socket.IO origins (default: same-origin) |
| `SENTINELIT_DEMO_DATA=1` | Insert labelled `[DEMO]` sample threats |
| `SENTINELIT_HOST` / `_PORT` / `_DEBUG` | Binds to `127.0.0.1` by default; debug is opt-in |

`app.py` uses Flask's development server. Put it behind a real WSGI server and TLS before exposing it.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest -q tests
```

## Repository map

- `app.py`: dashboard, login, API, Socket.IO
- `templates/`, `static/`: UI
- `*.py` modules: standalone monitors and traps (see the status document)
- `yara_rules/`, `go_modules/`: detection rules and a Go helper
- `docs/PROTOTYPE_STATUS.md`: what is real, what is simulated, what was removed

## More serious work

| Repository | What it shows |
|---|---|
| [secure-ingest-vault](https://github.com/zulu74/secure-ingest-vault) | Post-quantum hybrid encryption, sessions, WebAuthn passkeys, 186 tests |
| [secure-cloud-landing-zone](https://github.com/zulu74/secure-cloud-landing-zone) | Hardened AWS landing zone with CI |
| [breach-replay-aws](https://github.com/zulu74/breach-replay-aws) | Replay of cloud breach scenarios |
| [nexus-workspace](https://github.com/zulu74/nexus-workspace) | Microservice workspace with tests and CI |

## Licence

All rights reserved. The source is visible for evaluation only; see [LICENSE](LICENSE).
Contact: admin@diakriszuluinvestmentsprojects.co.za

## Security

Found a vulnerability? Please email the address above rather than opening a public issue.
