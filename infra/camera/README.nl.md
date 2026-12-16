# Camera-opnemer (plugin camera)

[English](README.md) · Nederlands

Neemt RTSP- en ONVIF-camera's op met bewegingsdetectie, naar een lokale map (niet in SeaweedFS).
Draait los van het platform, ook op arm64 (Raspberry Pi). Alles over de werking, de omgeving, de
poort en de API: [docs/camera.md](../../docs/camera.md).

```bash
cp .env.example .env            # CAMERA_TOKEN en CAMERA_DATA_DIR invullen
docker compose up -d --build
```

Daarna in het platform: Beheer → Plugins → Camera's aanzetten, met het adres
`http://<deze machine>:8640` en hetzelfde token.
