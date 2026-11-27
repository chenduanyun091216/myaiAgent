ARG DEPS_IMAGE=myaiagent-deps:latest

FROM ${DEPS_IMAGE}

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    CHROMA_PRODUCT_TELEMETRY_IMPL=client.chroma_telemetry.DisabledProductTelemetry \
    ANONYMIZED_TELEMETRY=false \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN cmp -s requirements.txt /opt/myai-deps/requirements.txt || \
    { echo "requirements.txt 与依赖镜像不一致，请先重建依赖镜像并通过 DEPS_IMAGE 指定。" >&2; exit 1; }

COPY --chown=1001:1001 run.py wsgi.py gunicorn.conf.py ./
COPY --from=production_config --chown=1001:1001 config.py ./config.py
COPY --chown=1001:1001 runtime/ ./runtime/
COPY --chown=1001:1001 scripts/init_database.py ./scripts/init_database.py
COPY --chown=1001:1001 client/ ./client/
COPY --chown=1001:1001 utils/ ./utils/
COPY --chown=1001:1001 views/ ./views/
COPY --chown=1001:1001 models/ ./models/
COPY --chown=1001:1001 common_tools/ ./common_tools/
COPY --chown=1001:1001 agent/ ./agent/
COPY --chown=1001:1001 templates/ ./templates/
COPY --chown=1001:1001 static/ ./static/
COPY --chown=1001:1001 docs/*.md ./docs/
RUN addgroup --system --gid 1001 app && \
    adduser --system --uid 1001 --ingroup app --home /app app && \
    mkdir -p /app/embedding_models /app/.myai-state /app/reranker_models/bge-reranker-base /app/OCRmodels && \
    chown app:app /app /app/embedding_models /app/.myai-state /app/reranker_models /app/reranker_models/bge-reranker-base /app/OCRmodels

EXPOSE 28091

USER app

HEALTHCHECK --interval=30s --timeout=8s --start-period=120s --retries=3 CMD ["python", "-m", "runtime.container_main", "--healthcheck"]

CMD ["python", "-m", "runtime.container_main"]
