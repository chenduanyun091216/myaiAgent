#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cd -- "$PROJECT_DIR"
ENV_FILE=${MYAI_DOCKER_ENV_FILE:-.env}
CONTAINER=myaiagent-app
IMAGE_TAG=${MYAI_IMAGE_TAG:-latest}

if [ ! -r "$ENV_FILE" ]; then
    printf '找不到 MyAIAgent 环境配置文件。\n' >&2
    exit 1
fi
if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
    printf '已有 MyAIAgent 容器。请检查现有实例后再更新。\n' >&2
    exit 1
fi

exec docker run -d --name "$CONTAINER" --label app=MyAIAgent \
    --env-file "$ENV_FILE" \
    -e MYAI_APP_HOST=0.0.0.0 -e MYAI_APP_PORT=28091 -e MYAI_STATE_DIR=/app/.myai-state \
    -p "${MYAI_DOCKER_BIND:-127.0.0.1}:${MYAI_DOCKER_PORT:-28091}:28091" \
    -v myaiagent-state:/app/.myai-state \
    -v "$PROJECT_DIR/embedding_models:/app/embedding_models" \
    -v "$PROJECT_DIR/reranker_models:/app/reranker_models:ro" \
    -v "$PROJECT_DIR/OCRmodels:/app/OCRmodels:ro" \
    "myaiagent-app:$IMAGE_TAG"
