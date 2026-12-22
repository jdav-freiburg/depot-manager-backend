#!/bin/sh
set -eu

if [ "${DEPOT_MIGRATE_ON_START:-true}" = "false" ]; then
    echo "entrypoint: DEPOT_MIGRATE_ON_START=false, skipping migration"
else
    echo "entrypoint: running database migration"
    status=0
    tortoise -c depot_server.config.TORTOISE_ORM migrate || status=$?
    if [ "$status" -ne 0 ]; then
        echo "entrypoint: migration failed (exit $status), not starting" >&2
        exit "$status"
    fi
fi

exec "$@"
