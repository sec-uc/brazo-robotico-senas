"""Monolito modular: la alternativa más fuerte de la ADR-001, para compararla con los microservicios.

Las mismas fronteras y los mismos contratos, en un solo proceso: se cargan los mismos módulos de
`services/*/app` sin cambiar una línea; lo único distinto es el despliegue.

  - Bus en memoria (`LocalBus`): cada evento se serializa con su contrato y cada consumidor recibe su
    propia copia, como por la red; solo desaparecen los saltos por el bus.
  - La pasarela llama a los demás módulos en el propio proceso (transporte ASGI), sin HTTP entre procesos.
  - `MONOLITH_STT=remote` (por defecto): el reconocimiento corre en un proceso aparte y se comunica por
    NATS solo en su frontera (`voice.audio.chunk`, durable como en la ADR-010, y `voice.text.transcribed`).
    `MONOLITH_STT=local`: también el reconocimiento dentro del proceso (monolito puro).

    uvicorn monolith.main:app --port 8000      (desde la raíz del repositorio)
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import re
import sys
import types
from collections import defaultdict
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI

from rsp_common.bus import EventBus
from rsp_common.events import SUBJECT_TO_MODEL, BaseEvent, Subjects

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("monolith.bus")
STT_LOCAL = os.getenv("MONOLITH_STT", "remote") == "local"
MODULES = ["auth", "voice-capture", "nlp", "sign-translation", "actuator-control", "telemetry"] + (["stt"] if STT_LOCAL else [])
# frontera con el reconocimiento cuando corre aparte: lo que sale hacia él y lo que vuelve de él
TO_REMOTE = {Subjects.AUDIO_CHUNK}
FROM_REMOTE = {Subjects.TEXT_TRANSCRIBED}


def _matches(pattern: str, subject: str) -> bool:
    """Comodines de NATS: `*` un segmento, `>` el resto."""
    parts = [".+" if p == ">" else "[^.]+" if p == "*" else re.escape(p) for p in pattern.split(".")]
    return re.match("^" + r"\.".join(parts) + "$", subject) is not None


class LocalBus:
    """Misma interfaz que rsp_common.bus.EventBus, en memoria (y NATS solo en la frontera del reconocimiento)."""

    def __init__(self, remote: EventBus | None) -> None:
        self.remote = remote
        self._typed: dict[str, list] = defaultdict(list)
        self._raw: list[tuple[str, object]] = []
        self._tasks: set[asyncio.Task] = set()
        self._connected = False

    async def connect(self, *_, **__) -> None:
        if not self._connected and self.remote is not None:
            await self.remote.connect()
        self._connected = True

    async def close(self) -> None:
        if self._connected and self.remote is not None:
            await self.remote.close()
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected and (self.remote is None or self.remote.connected)

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._done)

    def _done(self, t: asyncio.Task) -> None:
        self._tasks.discard(t)
        if not t.cancelled() and t.exception() is not None:  # como el bus real: el fallo de un consumidor se registra
            log.error("consumidor falló", exc_info=t.exception())

    async def publish(self, subject: str, event: BaseEvent) -> None:
        if self.remote is not None and subject in TO_REMOTE:
            await self.remote.publish(subject, event)  # los consumidores locales lo reciben de vuelta por NATS
            return
        payload = event.model_dump_json()
        for model, handler in self._typed.get(subject, []):
            self._spawn(handler(model.model_validate_json(payload)))
        for pattern, handler in self._raw:
            if _matches(pattern, subject):
                self._spawn(handler(subject, json.loads(payload)))

    async def subscribe(self, subject: str, handler, queue: str | None = None, model=None) -> None:
        self._typed[subject].append((model or SUBJECT_TO_MODEL.get(subject) or BaseEvent, handler))
        if self.remote is not None and subject in FROM_REMOTE:
            await self.remote.subscribe(subject, handler, queue=queue, model=model)

    async def subscribe_raw(self, subject: str, handler) -> None:
        self._raw.append((subject, handler))
        if self.remote is not None:  # lo que cruza la frontera (audio y su transcripción) llega por NATS
            for remote_subject in TO_REMOTE | FROM_REMOTE:
                if _matches(subject, remote_subject):
                    await self.remote.subscribe_raw(remote_subject, handler)


def _load(service: str):
    """Carga services/<service>/app como paquete propio (todos se llaman `app`)."""
    pkg = "mono_" + service.replace("-", "_")
    mod = types.ModuleType(pkg)
    mod.__path__ = [str(ROOT / "services" / service / "app")]
    sys.modules[pkg] = mod
    return importlib.import_module(f"{pkg}.main")


class _InProcess(httpx.AsyncBaseTransport):
    """La pasarela llama a cada módulo por su nombre de host, sin salir del proceso."""

    def __init__(self, apps: dict[str, FastAPI]) -> None:
        self._t = {host: httpx.ASGITransport(app=a) for host, a in apps.items()}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._t[request.url.host].handle_async_request(request)


bus = LocalBus(None if STT_LOCAL else EventBus(os.getenv("NATS_URL", "nats://localhost:4222"), "monolith"))
modules = {name: _load(name) for name in MODULES}
gateway = _load("gateway")
for m in [*modules.values(), gateway]:
    m.svc.bus = bus
_hosts = {name: m.app for name, m in modules.items()}
_hosts.update({httpx.URL(url).host: modules[name].app for name, url in gateway.UPSTREAMS.items() if name in modules})
gateway.client = httpx.AsyncClient(transport=_InProcess(_hosts), timeout=httpx.Timeout(30.0))
if not STT_LOCAL:  # la salud del reconocimiento se consulta a su proceso
    gateway.client._transport._t[httpx.URL(gateway.UPSTREAMS["stt"]).host] = httpx.AsyncHTTPTransport()


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with AsyncExitStack() as stack:
        for m in [*modules.values(), gateway]:  # cada módulo arranca como lo haría en su proceso
            await stack.enter_async_context(m.app.router.lifespan_context(m.app))
        yield


app = FastAPI(title="rsp-monolito-modular", lifespan=lifespan)
app.mount("/", gateway.app)
