# CrisisGrid

A disaster-coordination platform: model a city as a grid, simulate a disaster, see cascading failures, allocate resources, score field reports, rehearse and plan recovery. **No external AI/API key needed**: all analysis modules are deterministic code in `crisisgrid/engine.py`.

## Run (VS Code terminal)
```
python -m venv venv
venv\Scripts\activate        # Windows  (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
set CRISISGRID_DEV=1         # Mac/Linux: export CRISISGRID_DEV=1
python app.py
```
Open http://127.0.0.1:5000, create an account, open the dashboard.

## AI assistant
The dashboard chat box works with **no key**: `crisisgrid/assistant.py` answers from the engine's own data (English and a few Hinglish keywords). Optional: set `GEMINI_API_KEY` (and `GEMINI_MODEL`) to let Gemini rephrase the answer. Any LLM failure falls back to the local answer, so deployment cannot break because of it.

## Demo access (no account needed)
Demo token: `crisisgrid-demo-2026`. Direct link: `http://127.0.0.1:5000/demo/crisisgrid-demo-2026`, or paste the token in the "Demo access" box on the login page. Change it with the `DEMO_TOKEN` env variable, or set it empty to disable demo access.

## Deploy on Render
Push to GitHub, then Render > New > Blueprint (reads `render.yaml`), or create a Web Service with build `pip install -r requirements.txt` and start `gunicorn "app:create_app()" --workers 1 --threads 4 --bind 0.0.0.0:$PORT`. Set env vars `SECRET_KEY` (random), `COOKIE_SECURE=1`, `TRUST_PROXY=1`, `PYTHON_VERSION=3.12.7`. Keep one worker: sessions, rate limiting and SQLite are per-process. On the free plan the disk is ephemeral and the app sleeps when idle, so registered accounts reset on restart; the demo token always works. For permanent accounts use a Render Postgres or a paid persistent disk.

## Test
```
pytest -v
```

## Structure
- `app.py` Flask app factory: auth (register, login, forgot/reset), dashboard, JSON API, SQLite tables `users`, `resets`, `scenarios` (per-user simulation history)
- `crisisgrid/engine.py` city map, what-if simulator, butterfly effect, optimizer, explainer, trust, rehearsal, recovery
- `templates/`, `static/` accessible UI (skip link, labels, focus styles, aria-live, reduced motion)
- `tests/` pytest suite for engine and app

## Security
Password hashing (Werkzeug), CSRF tokens on every POST, strict CSP with no inline scripts, session reset on login, login throttling, single-use hashed reset tokens (30 min), no user enumeration on forgot-password, input validation on all API fields, parameterised SQL.

## Before production
Set `SECRET_KEY`, run behind HTTPS, send reset links by email (see `forgot()` in `app.py`), use a shared rate limiter.

## Ideas for next steps
Real city data import, live sensor feeds, multi-user incident rooms, map tiles, an optional LLM explainer.
