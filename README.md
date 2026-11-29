# LedgerFlow

> **Voice-first grocery ledger for Indian shop owners** — Hindi/Hinglish/English, offline-capable PWA, fully self-hosted.

---

## Quick Start (Docker)

```bash
# 1. Clone the repo
git clone <repo-url> && cd LedgerFlow

# 2. (Optional) copy & edit the env file — the app works with zero API keys
cp .env.example .env

# 3. Build & start
docker compose up -d --build

# 4. Open the app
open http://localhost:8080
```

**Demo login:** `demo` / `demo1234`

The database is migrated and seeded automatically on first boot. Subsequent `docker compose up` / `down` just starts/stops the containers — no data is lost.

---

## Architecture Overview

```
Browser (React PWA, Tailwind)
    ↕  /api  (Caddy reverse-proxy)
FastAPI (Python 3.12, SQLAlchemy 2, Alembic)
    ↕
PostgreSQL 16 (operational + analytics schema)
```

| Layer | Technology |
|---|---|
| Frontend | React 18 + Vite + Tailwind + Dexie (IndexedDB) |
| Backend | FastAPI + SQLAlchemy 2 sync + Alembic migrations |
| DB | PostgreSQL 16 with row-level security analytics views |
| LLM | PydanticAI adapter (Gemini / OpenAI / Claude) — **optional** |
| Speech | Google AI Studio Gemini Interactions API + Files API — **optional** |
| Offline | Service worker (Workbox) + IndexedDB outbox sync |
| Exports | CSV (built-in) + PDF (ReportLab) |
| Reverse proxy | Caddy 2 |

---

## Configuration (`.env`)

All settings have safe defaults — the app boots without any API keys.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | postgres://…@db:5432/ledgerflow | Postgres DSN |
| `LLM_RUNTIME` | `auto` | `auto`, `fake`, `disabled` |
| `LLM_INTENT_MODEL` | _(empty)_ | Intent model, e.g. `google:gemini-3.8-flash` |
| `GEMINI_API_KEY` | _(empty)_ | Google AI Studio key for Gemini model and speech requests |
| `GEMINI_STT_MODEL` | `gemini-3.5-transcribe` | Gemini transcription model |
| `GEMINI_STT_LANGUAGES` | `hi-IN,en-IN` | Preferred transcription languages |
| `GEMINI_STT_TIMEOUT_S` | `45` | Speech request timeout |
| `SEED_DEMO` | `true` | Load demo products/parties on first boot |
| `DEMO_USERNAME` | `demo` | Demo user login |
| `DEMO_PASSWORD` | `demo1234` | Demo user password |

See `.env.example` for the full list.

---

## Development

### Backend

```bash
cd backend
uv sync            # Install deps (requires uv)
uv run pytest      # Run tests (49+ pass)
uv run uvicorn app.main:app --reload
```

API docs: http://localhost:8000/api/v1/docs

### Frontend

```bash
cd frontend
pnpm install
pnpm dev           # Vite dev server on :5173, proxies /api → :8000
```

---

## Pipeline Overview

```
Utterance text
  → normalize (Hindi transliteration, number parse)
  → fast-path grammar check (zero LLM for common patterns)
  → shortlist (rapidfuzz product/party candidates)
  → intent agent (LLM → IntentEnvelope, grounding guards)
  → translator (IntentEnvelope → Commands)
  → execute (session ops, ledger commit, queries)
  → UtteranceResult
```

LLM is **never** used for arithmetic, DB queries, or money calculations. All money is stored and computed in integer **paise** (1 ₹ = 100 paise).

Unconfirmed drafts remain on Home for review. A transaction appears in History only after **Confirm & Save** succeeds.

---

## Phases Implemented

| Phase | Description | Status |
|---|---|---|
| 0 | Foundations (config, logging, tracing, crypto) | ✅ |
| 1 | Pure domain core (money, units, text, Hindi numbers, matching, draft, ledger rules) | ✅ |
| 2 | DB models, auth, catalogue, seed | ✅ |
| 3 | Sessions, ledger, audit | ✅ |
| 4 | Intelligence pipeline (fast-path, shortlist, intent agent, grounding, translator) | ✅ |
| 5 | Queries module (template queries + SQL agent) | ✅ |
| 6 | Speech adapters (Google AI Studio Gemini) | ✅ |
| 7 | Frontend React PWA (voice input, session cards, balances, inventory, history, settings) | ✅ |
| 8 | Offline sync (IndexedDB outbox + POST /sync replay) | ✅ |
| 9 | Exports (CSV + PDF via ReportLab) | ✅ |
| 10 | Docker, Caddy, final assembly | ✅ |

---

## Out of Scope (Future)

- GST / TDS / e-invoice compliance
- Multi-user staff roles
- Real-time WebSocket SSE
- Tally / ERP integration
- Native mobile apps
