.PHONY: help dev test lint fmt format-check typecheck check up down logs clean

help:
	@echo "dev          启动 uvicorn (127.0.0.1:8010)"
	@echo "check        lint + format-check + typecheck + test"
	@echo "up           docker compose up -d"
	@echo "down         docker compose down"

dev:
	.venv/bin/uvicorn contextd.main:app --reload --host $${CONTEXTD_API_HOST:-127.0.0.1} --port $${CONTEXTD_API_PORT:-8010}

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests

fmt:
	.venv/bin/ruff format src tests
	.venv/bin/ruff check --fix src tests

format-check:
	.venv/bin/ruff format --check src tests

typecheck:
	.venv/bin/mypy

check: lint format-check typecheck test

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache .mypy_cache .ruff_cache
