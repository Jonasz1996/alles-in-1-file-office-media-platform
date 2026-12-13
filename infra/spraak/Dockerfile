# De spraakdienst van Jarvis (plugin jarvis, docs/jarvis.md): spraak naar tekst en tekst naar
# spraak op de processor (CPU), zonder grafische kaart.
# - whisper.cpp (MIT), zelf gebouwd voor de CPU: whisper-server houdt het model in het geheugen
# - Piper (MIT), de vaste release van rhasspy/piper (met espeak-ng en onnxruntime erbij)
# - spraak.py: de voordeur met het token, alleen de standaardbibliotheek van Python
# Het model (ggml-small-q5_1.bin, ±190 MB) en de stemmen komen bij de eerste start in /models.
FROM debian:bookworm-slim AS build

ARG WHISPER_CPP_VERSION=v1.7.6
# Zonder -march=native, zodat de image op elke node draait; AVX2/FMA/F16C hebben alle nodes
# (Intel 8e generatie en nieuwer). Een oudere processor: bouw met --build-arg AVX2=OFF.
ARG AVX2=ON
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl cmake build-essential \
 && curl -fsSL -o /tmp/w.tar.gz \
      "https://github.com/ggml-org/whisper.cpp/archive/refs/tags/${WHISPER_CPP_VERSION}.tar.gz" \
 && mkdir /src && tar -xzf /tmp/w.tar.gz -C /src --strip-components=1 \
 && cmake -S /src -B /src/build -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=${AVX2} \
      -DGGML_FMA=${AVX2} -DGGML_F16C=${AVX2} -DWHISPER_BUILD_TESTS=OFF \
      -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_SDL2=OFF -DBUILD_SHARED_LIBS=OFF \
      -DCMAKE_BUILD_TYPE=Release \
 && cmake --build /src/build -j"$(nproc)" --target whisper-server \
 && install -m 0755 /src/build/bin/whisper-server /usr/local/bin/whisper-server

ARG PIPER_VERSION=2023.11.14-2
ARG PIPER_SHA256=a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992
RUN curl -fsSL -o /tmp/piper.tgz \
      "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_x86_64.tar.gz" \
 && echo "${PIPER_SHA256}  /tmp/piper.tgz" | sha256sum -c - \
 && mkdir -p /opt && tar -xzf /tmp/piper.tgz -C /opt

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates python3 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local/bin/whisper-server /usr/local/bin/whisper-server
COPY --from=build /opt/piper /opt/piper
COPY spraak.py /usr/local/bin/spraak.py

ENV SPRAAK_MODELS=/models \
    SPRAAK_PORT=8089 \
    SPRAAK_UID=10003

# Geen USER: de container start als root, zet /models (ook een bind mount die als root werd
# gemaakt) op uid 10003 en werkt daarna als die gebruiker (prepare() in spraak.py).
RUN useradd -u 10003 -M -d /models spraak && mkdir -p /models && chown 10003:10003 /models
EXPOSE 8089
HEALTHCHECK --interval=30s --timeout=5s --start-period=10m \
  CMD python3 -c "import urllib.request,os;urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8089/health',headers={'Authorization':'Bearer '+os.environ['SPRAAK_TOKEN']}),timeout=4)"
CMD ["python3", "-u", "/usr/local/bin/spraak.py"]
