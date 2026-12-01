# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PLATFORM_DATA_DIR=/data
WORKDIR /srv

# ffmpeg/ffprobe voor previews van video's (zonder ffmpeg krijgen video's gewoon geen preview);
# libarchive (via libarchive-tools) om 7z en rar uit te pakken (app/libarchive.py)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libarchive-tools \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
# --no-cache: anders blijft de cache van uv (de wheels en hun uitgepakte kopie) in
# /root/.cache/uv in het image staan, zoals in de Dockerfile van het platform (a0.md, Open 9).
# /opt/venv zelf is er niet anders door
RUN uv sync --frozen --no-dev --no-cache

COPY app ./app
COPY migrations ./migrations

RUN useradd --system --uid 10001 platform && install -d -o platform -g platform /data
USER platform
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--loop", "uvloop", "--proxy-headers"]
