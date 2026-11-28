.PHONY: up down logs test test-backend test-frontend e2e lint fmt typecheck gen-api eval replay verify-audit seed

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

test: test-backend test-frontend

test-backend:
	cd backend && uv run pytest -m "not eval"

test-frontend:
	cd frontend && npm test

e2e:
	docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build
	cd frontend && npx playwright test

lint:
	cd backend && uv run ruff check . && uv run lint-imports
	cd frontend && npm run lint

fmt:
	cd backend && uv run ruff format .
	cd frontend && npm run format

typecheck:
	cd backend && uv run mypy app/domain app/modules/intelligence app/modules/queries app/core
	cd frontend && npm run typecheck

gen-api:
	cd backend && uv run python -c "import json; from app.main import create_app; print(json.dumps(create_app().openapi()))" > ../frontend/openapi.json
	cd frontend && npx openapi-typescript openapi.json -o src/api/schema.d.ts && rm -f openapi.json

eval:
	cd backend && uv run python -m app.tools.eval_intents --model $(MODEL)

replay:
	cd backend && uv run python -m app.tools.replay_run $(RUN) --model $(MODEL)

verify-audit:
	cd backend && uv run python -m app.tools.verify_audit

seed:
	cd backend && uv run python -m app.db.seed.loader
