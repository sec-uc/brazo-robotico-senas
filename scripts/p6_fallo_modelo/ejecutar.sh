#!/usr/bin/env bash
# P6 en la arquitectura actual: ¿un fallo al cargar el modelo deja sin servicio toda la API?
# Levanta kichwa-app-api (3dc0738, config de la réplica QA-01) con la carga de Whisper forzada a fallar
# (sitecustomize.py) y sin forzarla, y recorre los endpoints con sondear.py.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd); HERE=$ROOT/scripts/p6_fallo_modelo
LEGACY_REPO=${LEGACY_REPO:-$ROOT/../kichwa-app-api}; LEGACY_VENV=${LEGACY_VENV:-$ROOT/.venv-legacy}
WAV=${WAV:-$ROOT/data/audio_tts/hola__v0.wav}; WORK=$(mktemp -d)
git -C "$LEGACY_REPO" worktree add -q --detach "$WORK/legacy" 3dc0738
trap 'git -C "$LEGACY_REPO" worktree remove --force "$WORK/legacy"' EXIT
CFG=$WORK/legacy/config/config.yaml
sed -i '' -e 's/^\(  *\)fp16: true.*/\1fp16: false/' -e 's/^\(  *\)use_distil_whisper: true.*/\1use_distil_whisper: false/' "$CFG"
mkdir -p "$WORK/legacy"/{uploads,results,logs,temp}
run() { # etiqueta falla puerto
  (cd "$WORK/legacy" && P6_FALLA_MODELO=$2 PYTHONPATH=$HERE PIPELINE_CONFIG_PATH=$CFG \
     "$LEGACY_VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port $3 >"$WORK/$1.log" 2>&1 &)
  "$ROOT/.venv/bin/python" "$HERE/sondear.py" "http://127.0.0.1:$3" "$WAV" "$1" > "$WORK/$1.json"
  pkill -f "uvicorn app.main:app --host 127.0.0.1 --port $3" || true; sleep 1
}
run modelo_caido 1 8191; run normal 0 8192
"$ROOT/.venv/bin/python" -c "import json,sys; print(json.dumps([json.load(open(f)) for f in sys.argv[1:]], ensure_ascii=False, indent=1))" \
  "$WORK/modelo_caido.json" "$WORK/normal.json" > "$ROOT/results/p6_fallo_modelo_actual.json"
echo "results/p6_fallo_modelo_actual.json"
