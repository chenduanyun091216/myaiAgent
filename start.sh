#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cd -- "$PROJECT_DIR"
PYTHON="$PROJECT_DIR/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    printf '请先为 MyAIAgent 创建并安装 .venv。\n' >&2
    exit 1
fi

exec "$PYTHON" -m uvicorn run:create_app --factory \
    --host "${MYAI_APP_HOST:-127.0.0.1}" --port "${MYAI_APP_PORT:-28091}" "$@"
