# AGENTS.md — AI List Assist

Repo-specific rules extending `~/.config/jaios/AGENTS.md`. See [SETUP_GUIDE.md](./SETUP_GUIDE.md) and [SECURITY.md](./SECURITY.md) for full details.

## Commands
- `make smoke` - Run offline smoke test (`tests/test_smoke.py`; creates/removes local `*.db` files in cwd)
- `make test` - Run full pytest suite with sentinel env vars
- `make lint` - Run `flake8` syntax/undefined-name checks (`E9,F63,F7,F82`)
- `detect-secrets scan` - Scan for accidental credentials before staging/committing
- `pip-audit -r requirements.txt` - Check Python dependency vulnerabilities
- `doppler --no-check-version run -p jaios-notion-gateway -c prd -- python app_enhanced.py` - Run Flask locally (port 5000)
- `docker compose -f docker-compose.dev.yml up --build` - Run containerized dev stack

**IMPORTANT**: Run `make smoke` (or targeted `pytest`) and `make lint` before committing. Do not run `simulate_listing_flow.py` as an offline test (hits external eBay sandbox).

## Project Structure
- `app_enhanced.py` - Main Flask entrypoint and service orchestrator (current stack; FastAPI/React migration is planned work, not live)
- `services/` - Core service layer (vision, valuation, Gemini REST client, eBay REST integration, SQLite DBs)
- `shared/models.py` - Dataclasses and enums
- `templates/` - Jinja2 web UI templates
- `tests/` - Pytest suite (use `@patch` / local mocks, avoid global `sys.modules` mocks)
- `requirements.txt` - Python 3.12+ dependencies (use `pip`; bake into image)

## Conventions
- **ALWAYS** use Python dataclasses and strict type hints across services and public methods.
- **ALWAYS** preserve the Triple-DB SQLite WAL strategy (`valuations.db`, `listings.db`, `consignment.db`) and offline-first caching.
- **ALWAYS** use modern eBay REST APIs (Inventory, Offer, Taxonomy, Account) with dynamic Business Policies — never legacy Trading API.
- **Docker sandbox:** Container runs non-root (UID 1000), `read_only: true` root FS, 1.5 CPU / 2G RAM. Write only to `/app/data`, `/tmp`, or `/run`.
- **Route integrations:** Keep Gemini calls in `services/gemini_rest_client.py`, Vision in `services/vision_service.py`, and protect sensitive routes with `@require_api_key`.

## Security
- **NEVER** create, read, print, or commit `.env` files, API keys, RuNames, or eBay tokens; inject secrets at runtime via Doppler (`jaios-notion-gateway` / `prd`).
- **NEVER** enable live eBay publishing without human approval (`ENABLE_EBAY_PUBLISHING=0`).
- **NEVER** modify CI/CD workflows (`.github/workflows/`), `docker-compose.dev.yml`, or the local CUPS print bridge without explicit human approval.
