# AI upscaling on the RTX 3060 Ti (phase 11, step 5c)

English · [Nederlands](README.nl.md)

The upscaler enlarges chosen videos and photos in advance with AI (Real-ESRGAN) and puts the
result next to the original: a video as a second version `<name> - AI 4K.mkv`, a photo as
`<name> - AI 2x.jpg` (or 4x, in the same format and with the original's EXIF). Everyone can choose
**AI upscale…** in Files; an admin also with the button on a film's page. The models
(`realesrgan-x4plus`, `realesrgan-x4plus-anime`, `realesr-animevideov3`) are already in the
Real-ESRGAN release that the image downloads. It only uses the card in the window of
/beheer → Media → AI upscaling (by default minute 20 to 35 of every hour). That way AI-verslag
(:00 to :15) and the security analysis (:45 to :00) go first. Design:
`docs/fase-11/ai-upscaling.md` (development repo).

Everything below happens on the GPU node (192.168.1.20), on that node's Proxmox host. **No PCI
passthrough** is involved: the host gets the driver, and the LXCs only get the devices
`/dev/nvidia*`. That way the AI-verslag LXC and the platform LXC share the card.

## 1. The driver on the Proxmox host

```bash
# On the host (the node's shell in Proxmox), not in an LXC
apt update && apt install -y pve-headers-$(uname -r) build-essential
# Download the driver from nvidia.com (Linux 64-bit, e.g. 550.x). Remember the version: every
# LXC gets exactly the same one.
sh NVIDIA-Linux-x86_64-<version>.run --dkms
nvidia-smi                       # must show the RTX 3060 Ti
ls -l /dev/nvidia*               # note the major numbers (usually 195 and 5xx)
```

Make sure the devices exist at boot (otherwise an LXC does not see them after a restart):

```bash
cat > /etc/udev/rules.d/70-nvidia.rules <<'R'
KERNEL=="nvidia", RUN+="/bin/bash -c '/usr/bin/nvidia-smi -L && /bin/chmod 666 /dev/nvidia*'"
KERNEL=="nvidia_uvm", RUN+="/bin/bash -c '/usr/bin/nvidia-modprobe -c0 -u && /bin/chmod 0666 /dev/nvidia-uvm*'"
R
echo -e "nvidia\nnvidia_uvm" >> /etc/modules-load.d/nvidia.conf
```

## 2. The card to the LXCs

Do this for **both** LXCs: the AI-verslag one and the platform one on this node. Put in
`/etc/pve/lxc/<CTID>.conf` (the numbers 195 and 5xx from `ls -l /dev/nvidia*` above):

```
lxc.cgroup2.devices.allow: c 195:* rwm
lxc.cgroup2.devices.allow: c 5xx:* rwm
lxc.mount.entry: /dev/nvidia0 dev/nvidia0 none bind,optional,create=file
lxc.mount.entry: /dev/nvidiactl dev/nvidiactl none bind,optional,create=file
lxc.mount.entry: /dev/nvidia-uvm dev/nvidia-uvm none bind,optional,create=file
lxc.mount.entry: /dev/nvidia-uvm-tools dev/nvidia-uvm-tools none bind,optional,create=file
lxc.mount.entry: /dev/nvidia-modeset dev/nvidia-modeset none bind,optional,create=file
```

Restart the LXC. Then install **in the LXC** the same driver version, but without the kernel
module:

```bash
sh NVIDIA-Linux-x86_64-<version>.run --no-kernel-module
nvidia-smi                       # the same card as on the host
```

Does AI-verslag still run as before? Check that first, before you continue.

## 3. Docker and the NVIDIA container toolkit (only in the platform LXC)

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit.gpg] https://#' \
  > /etc/apt/sources.list.d/nvidia-container-toolkit.list
apt update && apt install -y nvidia-container-toolkit
nvidia-ctk runtime configure --runtime=docker
# In an unprivileged LXC the toolkit may not set cgroups:
sed -i 's/^#\?no-cgroups = .*/no-cgroups = true/' /etc/nvidia-container-runtime/config.toml
systemctl restart docker
docker run --rm --gpus all debian:bookworm-slim nvidia-smi   # must show the card
```

## 4. Starting the upscaler

1. On /beheer → Media → AI upscaling: **Create token for the upscaler** and copy the token. Also
   turn it **On** there and check that the window is 20 to 35.
2. In the platform LXC on the GPU node:

```bash
cd /opt/platform/src/infra/upscaler      # or wherever the repo is
cp .env.example .env && nano .env        # PLATFORM_URL and UPSCALER_TOKEN
docker compose up -d --build
docker compose logs -f                    # "het venster gaat dicht" (window closing) or "klaar" (done) are good
```

3. Choose a film with the **AI upscaling** button on its page. Between :20 and :35 you see it
   running on /beheer (percentage). After the window it waits until the next hour.

## What to expect

- About 1 film of 2 hours per day (1080p → 2160p). This is an estimate still to be measured on
  the card.
- Temporary space in `work/`: the original, ~4 GB per running piece, plus the finished pieces.
- Video memory stays under the limit from /beheer (default 4096 MB). If less is free, for example
  because another AI job overruns, the upscaler waits for the next window.

## Problems

The log of this container is in Dutch; the messages are quoted as they appear.

- `Permission denied: '/work/…'`: the folder for `work/` on the host was owned by root. Since
  bugfix round 1 of 8/12 the container starts as root, sets `/work` to uid 10001
  (`UPSCALER_UID`) itself and then works as that user: rebuilding the image
  (`docker compose up -d --build`, or the role in ClusterForge) is enough. If it still starts as
  another user, it works in the container's /tmp and the log says so.
- `niets te doen (de kaart is van de ondertitelaar)` (nothing to do, the card belongs to the
  subtitler): Whisper is busy. If a Whisper job got stuck (like the permission error above with
  the subtitler), the new subtitler gives it up after three errors and the card becomes free; or
  cancel the job on /beheer.
- A job that fails three times in a row on the same error is given up (`mislukt: …` (failed) in
  the log, with the reason on /beheer).
