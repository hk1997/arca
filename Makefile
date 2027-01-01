.PHONY: dev-backend dev-frontend build-lambda test lint synth

dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

dev-frontend:
	cd frontend && npm run dev

build-lambda:
	bash scripts/build_lambda.sh

test:
	cd backend && uv run pytest -v
	cd worker && uv run pytest -v
	cd mcp && uv run pytest -v
	cd frontend && npm test

lint:
	cd backend && uv run ruff check .
	cd worker && uv run ruff check .
	cd mcp && uv run ruff check .
	cd frontend && npm run lint && npm run typecheck
	cd infra && uv run ruff check .

synth: build-lambda
	cd infra && cdk synth ArcaStack -c account=111111111111 -c region=eu-north-1
