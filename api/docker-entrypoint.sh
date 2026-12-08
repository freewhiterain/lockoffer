#!/bin/sh
set -eu

python -m alembic upgrade head

if [ "${SEED_DEMO_DATA:-true}" = "true" ]; then
    python -m app.seeds.demo_seed
fi

exec "$@"
