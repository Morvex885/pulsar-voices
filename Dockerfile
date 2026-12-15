# syntax=docker/dockerfile:1
ARG TARGETARCH
FROM mirror.gcr.io/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python

FROM python AS builder
ARG TARGETARCH
WORKDIR /src
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY requirements/ requirements/
RUN python -m pip install --require-hashes -r requirements/build.lock && \
    python -m pip install --prefix /stage --no-compile --ignore-installed --no-build-isolation \
    --require-hashes -r "requirements/runtime-${TARGETARCH}.lock"
RUN apt-get update && apt-get install -y --no-install-recommends build-essential patch libsonic-dev
COPY runtime/native/ runtime/native/
COPY build/sources/piper.tar.gz build/sources/espeak.tar.gz build/sources/
RUN --network=none set -eu; dest=/stage/lib/python3.12/site-packages/piper; \
    rm "$dest"/espeakbridge*.so; CMAKE_BUILD_PARALLEL_LEVEL=4 sh runtime/native/build.sh "$dest"
COPY build/overlay/ /stage/lib/python3.12/site-packages/

FROM python AS cpu-amd64
LABEL io.hass.arch="amd64"
FROM python AS cpu-arm64
LABEL io.hass.arch="aarch64"

FROM cpu-${TARGETARCH} AS final
ARG VERSION
ARG REVISION
LABEL io.hass.type="app" io.hass.version="${VERSION}" \
    org.opencontainers.image.title="Pulsar Alisa" \
    org.opencontainers.image.description="Local Russian-only Piper TTS over Wyoming" \
    org.opencontainers.image.source="https://github.com/Morvex885/pulsar-voices" \
    org.opencontainers.image.version="${VERSION}" org.opencontainers.image.revision="${REVISION}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app HOME=/tmp
WORKDIR /usr/share/doc/pulsar-alisa
COPY LICENSE THIRD_PARTY_NOTICES Dockerfile VERSION ./
COPY voices/alisa/NOTICE ./MODEL-NOTICE
COPY licenses/ licenses/
COPY requirements/ requirements/
COPY runtime/native/ runtime/native/
COPY build/sources/piper.tar.gz build/sources/espeak.tar.gz build/sources/num2words.tar.gz build/sources/
COPY build/dictionary-source/ dictionary-source/
COPY --from=builder /stage/ /usr/local/
RUN --network=none test "$(cat VERSION)" = "$VERSION" && test -n "$REVISION" && \
    dpkg-query -W -f='${binary:Package}\t${source:Package}\t${source:Version}\n' > debian-sources.tsv && \
    python -m pip check && python -m pip freeze --all > python-packages.txt
WORKDIR /app
COPY runtime/*.py voices/alisa/manifest.json ./
COPY build/voice/ /voice/
RUN --network=none python check.py
EXPOSE 10200/tcp
ENTRYPOINT ["python", "/app/run.py"]
