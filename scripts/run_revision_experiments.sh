#!/usr/bin/env bash
# Experimentos de la revisión del tutor (2026-11-19). Requiere árbol limpio, como run_evaluation.sh.
#   scripts/run_revision_experiments.sh [monolito|borde|todo]      (~2 h con «todo»)
#
#  1. QA-06 en el monolito modular de la ADR-001 (reconocimiento aparte y monolito puro), con echo.
#  2. QA-01 replicado contra la arquitectura actual con el mismo código de reconocimiento, para el
#     monolito y, en la misma sesión, para los microservicios (mismo protocolo que run_replica_qa01.sh).
#  3. QA-01 con voz (faster-whisper base) en un equipo de borde emulado: 4 y 2 núcleos compartidos.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD PY=$PWD/.venv/bin/python
WHAT=${1:-todo}
LEGACY_REPO=${LEGACY_REPO:-$ROOT/../kichwa-app-api}
LEGACY_VENV=${LEGACY_VENV:-$ROOT/.venv-legacy}
REPS=${REPS:-5}
[ -z "$(git status --porcelain -- . ':!results' ':!data/audio_tts' ':!data/audio_ctrl')" ] || { echo "el árbol tiene cambios sin commit"; exit 1; }
BUS_TOKEN=${BUS_TOKEN:-$(grep -E '^BUS_TOKEN=' .env 2>/dev/null | cut -d= -f2- || true)}
export BUS_TOKEN=${BUS_TOKEN:?defina BUS_TOKEN en .env}
MS="docker compose -f docker-compose.yml"
down_all() { $MS down >/dev/null 2>&1 || true; COMPOSE_PROJECT_NAME=rspmono COMPOSE_FILE=docker-compose.monolith.yml docker compose down >/dev/null 2>&1 || true; }
step() { echo; echo "==== $*"; }

monolito() {
  down_all
  export COMPOSE_PROJECT_NAME=rspmono
  step "1a. QA-06 en el monolito con el reconocimiento aparte: reinicio abrupto y corte de 16 s"
  export COMPOSE_FILE=docker-compose.monolith.yml MONOLITH_STT=remote
  docker compose up -d --build --wait >/dev/null
  export RSP_SUT_NOTE="monolito modular (ADR-001), reconocimiento en proceso aparte, echo; $(git rev-parse --short HEAD)"
  $PY scripts/experiments.py qa06 --label monolito_crash --mode crash | tail -3
  $PY scripts/experiments.py qa06 --label monolito_outage --mode outage --outage 16 | tail -3
  step "1b. QA-06 en el monolito puro: el reconocimiento dentro del proceso"
  export MONOLITH_STT=local
  docker compose up -d --wait monolith >/dev/null && docker compose stop stt >/dev/null
  export RSP_SUT_NOTE="monolito modular puro (ADR-001), reconocimiento en el mismo proceso, echo; $(git rev-parse --short HEAD)"
  $PY scripts/experiments.py qa06 --label monolito_puro_crash --mode crash --service monolith | tail -3
  docker compose down >/dev/null
  unset COMPOSE_FILE COMPOSE_PROJECT_NAME MONOLITH_STT

  step "2. QA-01 con el mismo código de reconocimiento: monolito y microservicios frente a la actual"
  [ -z "$(git -C "$LEGACY_REPO" status --porcelain)" ] || { echo "kichwa-app-api tiene cambios sin commit"; exit 1; }
  WORK=$(mktemp -d)
  trap 'pkill -f "uvicorn app.main:app --host 127.0.0.1 --port 8090" || true; pkill -f "rspstt.main:app --host 127.0.0.1 --port 8095" || true
        git -C "$LEGACY_REPO" worktree remove --force "$WORK/legacy" >/dev/null 2>&1 || true' EXIT
  # la arquitectura actual en el mismo commit que la replicación publicada (sin el motor añadido en QA-03)
  git -C "$LEGACY_REPO" worktree add -q --detach "$WORK/legacy" "${LEGACY_REF:-3dc0738}"
  CFG=$WORK/legacy/config/config.yaml
  sed -i '' -e 's/^\(  *\)fp16: true.*/\1fp16: false/' -e 's/^\(  *\)use_distil_whisper: true.*/\1use_distil_whisper: false/' "$CFG"
  mkdir -p "$WORK/legacy"/{uploads,results,logs,temp} "$WORK/stt" && ln -s "$ROOT/services/stt/app" "$WORK/stt/rspstt"
  (cd "$WORK/legacy" && "$LEGACY_VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port 8090 >"$WORK/legacy.log" 2>&1 &)
  start_stt() {
    pkill -f "rspstt.main:app --host 127.0.0.1 --port 8095" || true; sleep 1
    (cd "$WORK/legacy" && NATS_URL=nats://127.0.0.1:4222 STT_PROVIDER=kichwa KICHWA_CONFIG_PATH=$CFG \
       BUS_DURABLE_SUBJECTS=voice.audio.chunk BUS_DURABLE_MAX_AGE_S=30 PYTHONPATH=$WORK/stt:$ROOT/libs:$WORK/legacy \
       "$LEGACY_VENV/bin/uvicorn" rspstt.main:app --host 127.0.0.1 --port 8095 >"$WORK/stt.log" 2>&1 &)
    for port in 8095 8090; do
      for _ in $(seq 1 120); do curl -fs "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break; sleep 2; done
      curl -fs "http://127.0.0.1:$port/health" >/dev/null || { echo "el servicio de $port no arrancó"; tail -30 "$WORK"/*.log; exit 1; }
    done
    curl -fs http://127.0.0.1:8095/health | grep -q '"stt"' || { echo "8095 no es el servicio stt"; exit 1; }
  }
  export RSP_STT_PROVIDER=kichwa-nativo
  NOTE="actual kichwa-app-api $(git -C "$WORK/legacy" rev-parse --short HEAD); config.yaml con fp16=false y use_distil_whisper=false en ambos"

  export COMPOSE_PROJECT_NAME=rspmono COMPOSE_FILE=docker-compose.monolith.yml:docker-compose.native.yml MONOLITH_STT=remote \
         STT_URL=http://host.docker.internal:8095
  docker compose up -d --build --wait monolith >/dev/null
  start_stt
  RSP_SUT_NOTE="monolito $(git rev-parse --short HEAD) con STT nativo (kichwa); $NOTE" \
    $PY scripts/experiments.py replica --reps "$REPS" --label monolito --name monolito | tail -8
  docker compose down >/dev/null
  unset COMPOSE_PROJECT_NAME COMPOSE_FILE MONOLITH_STT STT_URL

  docker compose -f docker-compose.yml -f docker-compose.native.yml up -d --build --wait >/dev/null
  docker compose -f docker-compose.yml -f docker-compose.native.yml stop stt >/dev/null
  start_stt
  RSP_SUT_NOTE="microservicios $(git rev-parse --short HEAD) con STT nativo (kichwa); $NOTE; misma sesión que el monolito" \
    $PY scripts/experiments.py replica --reps "$REPS" --label microservicios_r2 --name propuesta | tail -8
  $PY scripts/analysis_monolito.py
  # el STT nativo no debe seguir conectado al bus en los pasos siguientes
  pkill -f "rspstt.main:app --host 127.0.0.1 --port 8095" || true
  unset RSP_STT_PROVIDER
}

borde() {
  down_all
  WH="-f docker-compose.yml -f docker-compose.whisper.yml -f docker-compose.edge.yml"
  for cores in 0-3 0-1; do
    n=$(( ${cores#*-} + 1 ))
    step "3. QA-01 con voz en un equipo de borde emulado: $n núcleos compartidos"
    EDGE_CPUSET=$cores docker compose $WH up -d --build --wait >/dev/null
    RSP_SUT_NOTE="borde emulado: cpuset $cores para todos los contenedores, memoria acotada (docker-compose.edge.yml); $(git rev-parse --short HEAD)" \
      $PY scripts/experiments.py qa01 --label borde_${n}nucleos --n 60 | tail -3
  done
  docker compose $WH down >/dev/null
}

case "$WHAT" in
  monolito) monolito ;;
  borde) borde ;;
  todo) monolito; borde ;;
esac
down_all
docker compose up -d >/dev/null
echo "experimentos de la revisión terminados sobre $(git rev-parse --short HEAD)"
