#!/usr/bin/env bash
# Запускать из клона Git на целевой архитектуре. Никаких push из этого скрипта.
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(<VERSION)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
revision=$(git rev-parse HEAD)
image=pulsar-alisa:$version
case $(uname -m) in
    x86_64) arch=amd64; hass=amd64 ;;
    aarch64|arm64) arch=arm64; hass=aarch64 ;;
    *) echo 'Нужен нативный Linux amd64 или arm64.' >&2; exit 1 ;;
esac
case ${1:-} in
    build)
        docker buildx build --platform "linux/$arch" --load --build-arg VERSION="$version" \
            --build-arg REVISION="$revision" -t "$image" .
        ;;
    test)
        docker image inspect "$image" | python3 -c '
import json, sys
version, revision, arch, hass = sys.argv[1:]
info, = json.load(sys.stdin)
labels = info["Config"]["Labels"]
expected = {"io.hass.type": "app", "io.hass.arch": hass, "io.hass.version": version,
            "org.opencontainers.image.source": "https://github.com/Morvex885/pulsar-voices",
            "org.opencontainers.image.revision": revision, "org.opencontainers.image.version": version}
if info["Os"] != "linux" or info["Architecture"] != arch or not expected.items() <= labels.items():
    sys.exit("Некорректная архитектура или метки образа")
print(arch, info["Size"], "bytes", info["Id"])' "$version" "${IMAGE_REVISION:-$revision}" "$arch" "$hass"
        cid=$(docker run -d --network none --cpus=2 --memory=2g --tmpfs /data \
            -v "$PWD/tests:/tests:ro" "$image")
        cleanup() {
            docker logs "$cid" >&2 || true
            docker rm -f "$cid" >/dev/null
        }
        trap cleanup EXIT
        docker exec "$cid" python -c '
import socket, time
end = time.monotonic() + 90
while True:
    try:
        with socket.create_connection(("127.0.0.1", 10200), timeout=1):
            break
    except ConnectionRefusedError:
        if time.monotonic() >= end:
            raise
        time.sleep(0.2)'
        docker exec "$cid" python /tests/smoke.py
        docker exec "$cid" python /tests/bridge.py
        docker exec "$cid" python /tests/representations.py --voice-dir /voice | \
            sha256sum | diff - tests/representations.sha256
        docker stats --no-stream "$cid"
        docker stop -t 10 "$cid" >/dev/null
        test "$(docker inspect --format '{{.State.ExitCode}}' "$cid")" = 0
        ;;
    *) echo 'bash tools/image.sh build|test' >&2; exit 2 ;;
esac
