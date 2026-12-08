# De ondertitelaar (automatische ondertitels met Whisper). Alleen voor de node met de RTX 3060 Ti
# (jbogaertmedia2), naast de upscaler.
# - whisper.cpp (MIT) met CUDA, zelf gebouwd: whisper-cli
# - ffmpeg van Debian/Ubuntu: de audio uit de video halen en in stukken knippen
# - ondertitelaar.py: de lus, alleen de standaardbibliotheek van Python
# Het model (ggml-large-v3-turbo.bin, ±1,6 GB) komt bij de eerste job in /models.
# De NVIDIA-driver komt van de host (NVIDIA container toolkit); zie README.md.
ARG CUDA_VERSION=12.6.3
FROM nvidia/cuda:${CUDA_VERSION}-devel-ubuntu24.04 AS build

ARG WHISPER_CPP_VERSION=v1.7.6
# 86 = Ampere (RTX 30xx): alleen voor deze kaart bouwen gaat veel sneller
ARG CUDA_ARCH=86
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl cmake build-essential git \
 && curl -fsSL -o /tmp/w.tar.gz \
      "https://github.com/ggml-org/whisper.cpp/archive/refs/tags/${WHISPER_CPP_VERSION}.tar.gz" \
 && mkdir /src && tar -xzf /tmp/w.tar.gz -C /src --strip-components=1 \
 && cmake -S /src -B /src/build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=${CUDA_ARCH} \
      -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DBUILD_SHARED_LIBS=OFF \
      -DCMAKE_BUILD_TYPE=Release \
 && cmake --build /src/build -j"$(nproc)" --target whisper-cli \
 && install -m 0755 /src/build/bin/whisper-cli /usr/local/bin/whisper-cli

FROM nvidia/cuda:${CUDA_VERSION}-runtime-ubuntu24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates ffmpeg python3 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local/bin/whisper-cli /usr/local/bin/whisper-cli
COPY ondertitelaar.py /usr/local/bin/ondertitelaar.py

ENV NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    WHISPER_WORK=/work \
    WHISPER_MODELS=/models \
    WHISPER_UID=10002

# Geen USER: de container start als root, zet /work en /models (ook een bind mount die als root
# werd gemaakt) op uid 10002 en werkt daarna als die gebruiker (prepare() in ondertitelaar.py).
RUN useradd -u 10002 -M -d /work ondertitelaar \
 && mkdir -p /work /models && chown 10002:10002 /work /models
CMD ["python3", "-u", "/usr/local/bin/ondertitelaar.py"]
