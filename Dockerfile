FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install only the application and runtime dependencies into the image.
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install . \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --home-dir /app --no-create-home app \
    && mkdir -p /app/data \
    && chown app:app /app/data

USER 10001:10001

ENTRYPOINT ["asx-data-feed"]
CMD ["serve"]
