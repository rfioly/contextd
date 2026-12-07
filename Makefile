.PHONY: help dev test lint fmt format-check typecheck check migrate ci up down logs clean

help:
	@echo "dev          启动 uvicorn (127.0.0.1:8010)"
	@echo "check        lint + format-check + typecheck + test"
	@echo "ci           migrate + alembic check + check"
	@echo "up           docker compose up -d"
	@echo "down         docker compose down"

dev:
	.venv/bin/uvicorn contextd.main:app --reload --host $${CONTEXTD_API_HOST:-127.0.0.1} --port $${CONTEXTD_API_PORT:-8010}

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests scripts migrations

fmt:
	.venv/bin/ruff format src tests scripts migrations
	.venv/bin/ruff check --fix src tests scripts migrations

format-check:
	.venv/bin/ruff format --check src tests scripts migrations

typecheck:
	.venv/bin/mypy

migrate:
	.venv/bin/alembic upgrade head

check: lint format-check typecheck test

ci: migrate
	.venv/bin/alembic check
	$(MAKE) check

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache .mypy_cache .ruff_cache
