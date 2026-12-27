IMAGE_NAME := "mmwb"

# Default target
default:
    @just --list

# Docker targets
build tag="latest":
    # Build Docker image
    docker build -t {{IMAGE_NAME}}:{{tag}} .

run: test
    # Build and Run Docker container
    docker build -t {{IMAGE_NAME}}:local .
    docker run --rm --network host --env-file .env {{IMAGE_NAME}}:local

run_fast:
    # Build and Run Docker container
    docker build -t {{IMAGE_NAME}}:local .
    docker run --rm --network host --env-file .env {{IMAGE_NAME}}:local

shell:
    # Open a shell into the running container
    docker-compose exec {{IMAGE_NAME}} sh

# Cleanup targets


clean-docker:
    # Clean up Docker images and containers
    docker system prune -f
    docker volume prune -f


push-gitdocker tag="latest":
    # Build and push bot image
    docker build --build-arg GIT_COMMIT=$(git rev-parse --short HEAD) -t {{IMAGE_NAME}}:{{tag}} .
    docker tag {{IMAGE_NAME}}:{{tag}} ghcr.io/montelibero/{{IMAGE_NAME}}:{{tag}}
    docker push ghcr.io/montelibero/{{IMAGE_NAME}}:{{tag}}
    # Build and push webapp image
    docker build -f Dockerfile.webapp --build-arg GIT_COMMIT=$(git rev-parse --short HEAD) -t {{IMAGE_NAME}}-webapp:{{tag}} .
    docker tag {{IMAGE_NAME}}-webapp:{{tag}} ghcr.io/montelibero/{{IMAGE_NAME}}-webapp:{{tag}}
    docker push ghcr.io/montelibero/{{IMAGE_NAME}}-webapp:{{tag}}

fmt:
    cd bot && uv run --package mmwb-bot ruff format .

lint:
    cd bot && uv run --package mmwb-bot ruff check .
    cd bot && uv run --package mmwb-bot mypy core

typecheck-full:
    cd bot && uv run --package mmwb-bot mypy .

test:
    cd bot && uv run --package mmwb-bot pytest tests/

test-fast:
    cd bot && uv run --package mmwb-bot pytest tests/core tests/infrastructure tests/other -m "not integration"

test-e2e-smoke:
    cd bot && uv run --package mmwb-bot pytest tests/routers/test_common_start.py tests/routers/test_add_wallet.py tests/routers/test_wallet_setting.py tests/routers/test_send.py tests/routers/test_trade.py tests/routers/test_swap.py tests/routers/test_sign.py tests/routers/test_inout.py -m "not external"

test-external:
    cd bot && uv run --package mmwb-bot pytest tests/external -m external

arch-test:
    uv run python .linters/check_import_boundaries.py
    uv run python .linters/check_docs_contract.py
    uv run python .linters/check_exec_plan_scope_lock.py

secret-scan:
    docker run --rm -v "$PWD:/repo" -w /repo zricethezav/gitleaks:v8.24.2 detect --source=. --no-git --redact --config=.gitleaks.toml

metrics:
    uv run python .linters/metrics_snapshot.py

bench-kdf:
    uv run --with argon2-cffi python bot/scripts/argon2_benchmark.py

migrate-wallet-crypto-v2 args="--dry-run":
    if [ -f bot/scripts/migrate_wallet_crypto_v2.py ]; then cd bot && uv run --package mmwb-bot scripts/migrate_wallet_crypto_v2.py {{args}}; elif [ -f scripts/migrate_wallet_crypto_v2.py ] && [ -f ../pyproject.toml ]; then cd .. && cd bot && uv run --package mmwb-bot scripts/migrate_wallet_crypto_v2.py {{args}}; else uv run --no-project scripts/migrate_wallet_crypto_v2.py {{args}}; fi

manage-master-key args="--help":
    if [ -f bot/scripts/manage_keys.py ]; then cd bot && uv run --package mmwb-bot scripts/manage_keys.py {{args}}; elif [ -f scripts/manage_keys.py ] && [ -f ../pyproject.toml ]; then cd .. && cd bot && uv run --package mmwb-bot scripts/manage_keys.py {{args}}; else uv run --no-project scripts/manage_keys.py {{args}}; fi

start-task task_id title="":
    uv run python .linters/create_exec_plan.py {{task_id}} --title "{{title}}"

finish-task plan_name:
    uv run python .linters/complete_exec_plan.py {{plan_name}}

check: fmt lint test arch-test

check-fast: lint test-fast arch-test

pwa-test:
    cd pwa && pnpm exec vitest run

pwa-build-testnet:
    cd pwa && pnpm exec vite build --mode testnet

pwa-e2e: pwa-build-testnet
    cd pwa && pnpm exec playwright test

pwa-check: pwa-test pwa-e2e
    cd pwa && pnpm exec svelte-check && pnpm exec prettier --check src *.ts kit.js

wallet-api-check:
    cd wallet_api && uv lock --check && uv export --frozen --no-dev --no-emit-project --no-header | diff - requirements.txt
    cd wallet_api && uv run --locked ruff check && uv run --locked ruff format --check && WALLET_LINKING=0 WALLET_NETWORK=testnet uv run --locked pytest -q
    docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml config --quiet

wallet-testnet-up: wallet-api-check pwa-build-testnet
    bash wallet_api/certs.sh
    umask 077; mkdir -p wallet_api/.local && (test -s wallet_api/.local/db_password || openssl rand -hex 32 > wallet_api/.local/db_password)
    WALLET_UID=$(id -u) WALLET_GID=$(id -g) docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml up -d --build --wait --wait-timeout 90
    docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml restart static gateway
    just wallet-testnet-smoke

wallet-testnet-smoke:
    bash wallet_api/smoke.sh

wallet-testnet-down:
    docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml down

wallet-testnet-offline: wallet-testnet-smoke
    bash wallet_api/offline.sh

wallet-link-check:
    cd bot && uv run --package mmwb-bot pytest -q tests/routers/test_wallet_link.py
    cd pwa && pnpm exec prettier --check link-smoke.mjs && node link-smoke.mjs
