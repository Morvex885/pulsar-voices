#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Использование: bash evaluation/eval_ckpt.sh CKPT НОВЫЙ_КАТАЛОГ [параметры] [-- параметры_метрик]
  --config PATH       конфиг ONNX от этого обучения (по умолчанию конфиг выпущенного голоса)
  --phrases PATH      свой список фраз
  --heldout PATH      дополнить фразами из раздела heldout.csv
  --noise-scale N     шум генератора
  --noise-w N         шум длительности фонем
  --length-scale N    масштаб длительности
  PY=python PORT=10297 EVAL_ON_CPU=1 TTS_THREADS=2 — параметры окружения (необязательные).
EOF
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then usage; exit 0; fi
if (( $# < 2 )); then usage >&2; exit 2; fi
CKPT=$1 OUT=$2
shift 2
EVAL=$(cd -- "$(dirname -- "$0")" && pwd)
REPO=$(dirname -- "$EVAL")
PY=${PY:-python}
PORT=${PORT:-10297}
VOICE=ru_RU-alisa-medium
CONFIG=$REPO/build/voice/$VOICE.onnx.json
SYNTH_ARGS=() SERVER_ARGS=()
while (( $# )); do
    case $1 in
        --) shift; break ;;
        --config|--phrases|--heldout|--noise-scale|--noise-w|--length-scale)
            if (( $# < 2 )); then usage >&2; exit 2; fi
            case $1 in
                --config) CONFIG=$2 ;;
                --phrases|--heldout) SYNTH_ARGS+=("$1" "$2") ;;
                *) SERVER_ARGS+=("$1" "$2") ;;
            esac
            shift 2 ;;
        *) usage >&2; exit 2 ;;
    esac
done

export PYTHONPATH="$REPO/runtime${PYTHONPATH:+:$PYTHONPATH}"
if [[ ${EVAL_ON_CPU:-0} == 1 ]]; then export CUDA_VISIBLE_DEVICES=; fi

if [[ ! -f $CKPT || ! -f $CONFIG ]]; then
    printf 'Нужны чекпойнт %s и конфиг %s.\n' "$CKPT" "$CONFIG" >&2
    exit 2
fi
"$PY" - "$PORT" <<'PY'
import socket
import sys

try:
    port = int(sys.argv[1])
    if not 1 <= port <= 65535:
        raise ValueError
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
except (OSError, ValueError):
    sys.exit(f"Выберите свободный локальный порт: PORT={sys.argv[1]} недоступен.")
PY

mkdir -p -- "$(dirname -- "$OUT")"
mkdir -- "$OUT"
MODEL=$OUT/voice
mkdir -- "$MODEL"
"$PY" "$REPO/training/export_onnx.py" --checkpoint "$CKPT" --output-file "$MODEL/$VOICE.onnx"
cp -- "$CONFIG" "$MODEL/$VOICE.onnx.json"
printf '{}\n' > "$MODEL/voices.json"

# Запуск отдельного сервера: те же патчи в том же порядке, что у основного сервера.
"$PY" -c '
import cpu_threads, units_ru, stress_fix_ru, latin_ru
cpu_threads.install()
units_ru.install()
stress_fix_ru.install()
latin_ru.install()
from wyoming_piper.__main__ import run
run()
' --uri "tcp://127.0.0.1:$PORT" --data-dir "$MODEL" --download-dir "$MODEL" \
    --voice "$VOICE" --yo --max-cached-voices 1 "${SERVER_ARGS[@]}" \
    > "$OUT/server.log" 2>&1 &
SERVER=$!
stop_server() {
    kill "$SERVER" 2>/dev/null || true
    wait "$SERVER" 2>/dev/null || true
}
trap stop_server EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Открытый порт ещё не означает, что загрузилась нужная модель.
"$PY" - "$EVAL" "$PORT" "$VOICE" "$SERVER" "$OUT/server.log" <<'PY'
import asyncio
import os
import sys

client_dir, port, voice, pid, log = sys.argv[1:]
sys.path.insert(0, client_dir)
from wyoming_tts import describe

async def ready():
    async with asyncio.timeout(60):
        while True:
            os.kill(int(pid), 0)
            try:
                info = await describe("127.0.0.1", int(port))
            except ConnectionRefusedError:
                await asyncio.sleep(0.2)
                continue
            if not any(v.installed and v.name == voice for tts in info.tts for v in tts.voices):
                sys.exit(f"Сервер не объявил {voice}; журнал: {log}")
            return

try:
    asyncio.run(ready())
except (TimeoutError, OSError) as exc:
    sys.exit(f"Сервер не готов ({type(exc).__name__}); журнал: {log}")
PY
"$PY" "$EVAL/synth.py" --system "candidate=127.0.0.1:$PORT:$VOICE" --out "$OUT" "${SYNTH_ARGS[@]}"
stop_server
trap - EXIT
"$PY" "$EVAL/metrics.py" --run "$OUT" --stress candidate=mitrokun "$@"
