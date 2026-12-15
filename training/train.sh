#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
TRUST_CHECKPOINT=1 bash training/train.sh start [mari|irina|<checkpoint>] [аргументы Piper]
TRUST_CHECKPOINT=1 bash training/train.sh resume <checkpoint> [аргументы Piper]

Пути: WORK, PY, DATASET, RUNS, CACHE, EXPORT, OVERLAY.
Настройки: VOICE, ESPEAK_VOICE, BATCH, MAX_EPOCHS, USE_MRD, SEED.
Чекпойнты могут исполнять код. Используйте только доверенные файлы.
EOF
}
fail() { printf '%s\n' "$*" >&2; exit 1; }

if [[ ${1:-} == -h || ${1:-} == --help ]]; then usage; exit 0; fi
if [[ $# -lt 1 ]]; then usage >&2; exit 2; fi
mode=$1; shift

REPO=$(cd -- "$(dirname -- "$0")/.." && pwd)
WORK=${WORK:-$REPO/build/training}
PY=${PY:-$WORK/venv/bin/python}
DATASET=${DATASET:-$WORK/dataset}
RUNS=${RUNS:-$WORK/runs}
OVERLAY=${OVERLAY:-$REPO/build/overlay}
BATCH=${BATCH:-16}
MAX_EPOCHS=${MAX_EPOCHS:-1000}
VOICE=${VOICE:-ru_RU-alisa-medium}
ESPEAK_VOICE=${ESPEAK_VOICE:-ru}
SEED=${SEED:-0}
USE_MRD=${USE_MRD:-0}

case $mode in
  start)
    base=mari
    if [[ $# -gt 0 && $1 != --* ]]; then base=$1; shift; fi
    case $base in
      mari) ckpt=$WORK/base/mari.ckpt ;;
      irina) ckpt=$WORK/base/irina.ckpt ;;
      *) ckpt=$base ;;
    esac ;;
  resume)
    if [[ $# -lt 1 ]]; then usage >&2; exit 2; fi
    ckpt=$1; shift ;;
  *) usage >&2; exit 2 ;;
esac

[[ ${TRUST_CHECKPOINT:-0} == 1 ]] || fail 'Подтвердите доверие к чекпойнту: TRUST_CHECKPOINT=1'
[[ $VOICE =~ ^[[:alnum:]][[:alnum:]_.-]*$ ]] || fail 'VOICE должен быть именем файла без пути'
[[ $BATCH =~ ^[1-9][0-9]*$ && $MAX_EPOCHS =~ ^[1-9][0-9]*$ ]] || fail 'BATCH и MAX_EPOCHS должны быть целыми положительными числами'
[[ $USE_MRD == 0 || $USE_MRD == 1 ]] || fail 'USE_MRD должен быть 0 или 1'
if [[ $mode == resume && $USE_MRD == 1 ]]; then fail 'При resume настройки модели берутся из чекпойнта'; fi
[[ -f $ckpt ]] || fail "Нет чекпойнта: $ckpt"
[[ -s $DATASET/metadata.csv && -d $DATASET/wav ]] || fail "Нужны непустой metadata.csv и wav/ в $DATASET"

for arg in "$@"; do
  case ${arg%%=*} in
    --config|--ckpt_path|--model|--data|--trainer|--model.warmstart_ckpt|--model.vocoder_warmstart_ckpt|\
    --data.voice_name|--data.espeak_voice|--data.csv_path|--data.audio_dir|--data.cache_dir|--data.config_path|\
    --data.alignments_dir|--data.batch_size|--model.sample_rate|--model.use_mrd|--trainer.max_epochs|\
    --trainer.default_root_dir|--trainer.logger|--trainer.logger.*|--trainer.callbacks|--trainer.callbacks.*|\
    --seed_everything|--print_config)
      fail "Параметр зарезервирован: $arg" ;;
  esac
done

# При обучении Piper должен читать тот же словарь и правила, что и при синтезе.
piper_dir=$("$PY" -c 'from pathlib import Path; import piper; print(Path(piper.__file__).resolve().parent)')
shopt -s nullglob
espeak_files=("$OVERLAY"/piper/espeak-ng-data/*)
[[ ${#espeak_files[@]} == 5 ]] || fail "Нет пяти файлов накладки espeak-ng в $OVERLAY (см. docs/training.md)"
for f in "${espeak_files[@]}"; do
  cmp -s -- "$f" "$piper_dir/espeak-ng-data/${f##*/}" || fail "Установленный Piper не содержит накладку espeak-ng: ${f##*/}"
done

mkdir -p -- "$RUNS"
run=$(mktemp -d -- "$RUNS/train-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
run_name=${run##*/}
cache_dir=$run/cache
export_dir=$run/export
if [[ -n ${CACHE:-} ]]; then
  mkdir -p -- "$CACHE"
  cache_dir=$CACHE/cache-$run_name
fi
if [[ -n ${EXPORT:-} ]]; then
  mkdir -p -- "$EXPORT"
  export_dir=$EXPORT/export-$run_name
fi
mkdir -- "$cache_dir" "$export_dir"

if [[ $mode == resume ]]; then
  # LightningCLI возвращает hparams чекпойнта, а warmstart в on_fit_start затёр бы
  # восстановленные веса. Убираем обе настройки только в новой копии.
  resume=$run/resume.ckpt
  "$PY" - "$ckpt" "$resume" <<'PY'
import sys
from pathlib import Path

import torch

source, destination = map(Path, sys.argv[1:])
checkpoint = torch.load(source, map_location="cpu", weights_only=False)
hparams = checkpoint.get("hyper_parameters", {})
for key in ("warmstart_ckpt", "vocoder_warmstart_ckpt"):
    if key in hparams:
        hparams[key] = None
with destination.open("xb") as output:
    torch.save(checkpoint, output)
print(f"Копия для возобновления с эпохи {checkpoint['epoch']}: {destination}")
PY
  init=(--ckpt_path "$resume")
else
  init=(--model.warmstart_ckpt "$ckpt")
fi

mrd=()
if [[ $USE_MRD == 1 ]]; then mrd=(--model.use_mrd true); fi
config=$export_dir/$VOICE.onnx.json
cmd=("$PY" -m piper.train fit
  --seed_everything "$SEED"
  --data.voice_name "$VOICE"
  --data.csv_path "$DATASET/metadata.csv"
  --data.audio_dir "$DATASET/wav"
  --model.sample_rate 22050
  --data.espeak_voice "$ESPEAK_VOICE"
  --data.cache_dir "$cache_dir"
  --data.config_path "$config"
  --data.batch_size "$BATCH"
  --data.num_test_examples 20
  --trainer.max_epochs "$MAX_EPOCHS"
  --trainer.check_val_every_n_epoch 10
  --trainer.default_root_dir "$run"
  "${mrd[@]}" "${init[@]}" "$@")

log=$run/train.log
{ printf '%q ' "${cmd[@]}"; printf '\n\n'; } > "$log"
setsid nohup "${cmd[@]}" >> "$log" 2>&1 < /dev/null &
printf 'PID: %s\nЛог: %s\nКаталог запуска: %s\nКонфиг голоса: %s\n' "$!" "$log" "$run" "$config"
