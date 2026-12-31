.PHONY: up down logs smoke test deploy rollback

up:
	chmod +x ./scripts/*.sh
	./scripts/up.sh

down:
	docker compose down

logs:
	docker compose logs -f --tail=100 api worker reconciler probe

smoke:
	./scripts/smoke.sh

test:
	python3 scripts/verify_part_a.py
	python3 scripts/verify_part_b.py

deploy:
	./scripts/deploy.sh

rollback:
	./scripts/rollback.sh
