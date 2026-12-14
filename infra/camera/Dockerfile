# De camera-opnemer (plugin camera, docs/camera.md). Draait op arm64 (Raspberry Pi) en amd64:
# debian:bookworm-slim, ffmpeg en python3 uit Debian zijn er voor beide.
#   docker build -t platform-camera:local infra/camera
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg python3 ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*

COPY opnemer.py /usr/local/bin/opnemer.py

ENV CAMERA_DATA=/data \
    CAMERA_PORT=8640 \
    PYTHONDONTWRITEBYTECODE=1

RUN useradd -u 10001 -M -d /data camera && mkdir -p /data && chown 10001:10001 /data
USER 10001
EXPOSE 8640
HEALTHCHECK --interval=30s --timeout=5s CMD python3 -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('CAMERA_PORT','8640')+'/health',timeout=4)"
CMD ["python3", "-u", "/usr/local/bin/opnemer.py"]
