#!/bin/sh
set -eu

python -m alembic upgrade head

if [ "${DEMO_MODE:-false}" = "true" ] && [ "${SEED_DEMO_DATA:-false}" = "true" ]; then
    python -m app.seeds.demo_seed
fi

exec "$@"
