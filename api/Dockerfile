FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        ffmpeg \
        fontconfig \
        libatomic1 \
        fonts-noto-cjk \
        fonts-noto-cjk-extra \
    && fc-cache -f \
    && mkdir -p /ms-playwright \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/api
COPY pyproject.toml ./

RUN mkdir -p app && touch app/__init__.py \
    && python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir . \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* app

COPY app ./app
RUN python -m pip install --no-cache-dir --no-deps --no-build-isolation .

RUN groupadd --system --gid 10001 lockoffer \
    && useradd --system --uid 10001 --gid lockoffer --create-home lockoffer \
    && mkdir -p /app/api/uploads \
    && chown -R lockoffer:lockoffer /app/api /ms-playwright

COPY --chown=lockoffer:lockoffer alembic.ini ./alembic.ini
COPY --chown=lockoffer:lockoffer alembic ./alembic
COPY --chown=lockoffer:lockoffer docker-entrypoint.sh ./docker-entrypoint.sh

USER lockoffer
EXPOSE 8000

ENTRYPOINT ["sh", "/app/api/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
