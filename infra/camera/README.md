# Camera recorder (plugin camera)

English · [Nederlands](README.nl.md)

Records RTSP and ONVIF cameras with motion detection, to a local folder (not in SeaweedFS). Runs
separately from the platform, also on arm64 (Raspberry Pi). Everything about how it works, the
environment, the port and the API: [docs/camera.md](../../docs/camera.md).

```bash
cp .env.example .env            # fill in CAMERA_TOKEN and CAMERA_DATA_DIR
docker compose up -d --build
```

Then in the platform: Admin → Plugins → turn on Cameras, with the address
`http://<this machine>:8640` and the same token.
