.PHONY: up down logs smoke deploy rollback

up:
	@if [ ! -f .env ]; then echo "Missing .env - copy .env.example to .env first"; exit 1; fi
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100 api worker reconciler probe

smoke:
	./scripts/smoke.sh

deploy:
	./scripts/deploy.sh

rollback:
	./scripts/rollback.sh
