.PHONY: up down restart-backend logs migrate revision sync-docs test live-test live-report
COMPOSE := docker compose --env-file backend/.env
problem ?= D1
restart_after ?= 0
up:
	$(COMPOSE) up --build -d
down:
	$(COMPOSE) down
restart-backend:
	$(COMPOSE) restart backend
logs:
	$(COMPOSE) logs -f backend
migrate:
	$(COMPOSE) exec backend uv run alembic upgrade head
revision:
	cd backend && uv run alembic revision --autogenerate -m "$(message)"
sync-docs:
	$(COMPOSE) exec backend uv run python -m app.city_client.sync_docs
test:
	cd backend && uv run pytest -q
live-test:
	uv run --directory backend python ../scripts/live_verify.py --problem "$(problem)" --seconds-per-minute 9 --restart-after $(restart_after)
live-report:
	uv run --directory backend python ../scripts/verify_live_results.py $(runs)
