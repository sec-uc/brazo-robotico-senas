"""Bus en memoria del monolito: mismos comodines que NATS y cada consumidor con su propia copia."""
import asyncio
from pathlib import Path

from rsp_common.events import Gesture, GesturePlan, Subjects

def _bus_module():
    # solo las piezas del bus: cargar main.py completo arrancaría todos los módulos
    path = Path(__file__).resolve().parents[1] / "main.py"
    src = path.read_text()
    ns: dict = {"__file__": str(path), "__name__": "mono_bus"}
    exec(src.split("def _load(")[0], ns)  # noqa: S102 — código del propio repositorio
    return ns


def test_nats_wildcards():
    m = _bus_module()["_matches"]
    assert m("voice.>", "voice.text.transcribed") and m("voice.text.>", "voice.text.transcribed")
    assert m("actuator.*", "actuator.state") and not m("actuator.*", "actuator.state.x")
    assert not m("nlp.>", "voice.text.transcribed") and not m("voice.text.>", "voice.audio.chunk")


def test_each_consumer_gets_its_own_copy_and_raw_subscribers_see_it():
    LocalBus = _bus_module()["LocalBus"]
    bus, got, raw = LocalBus(None), [], []

    async def a(ev):
        ev.trace["mutado"] = 1  # el actuador muta la traza del plan: no debe afectar a otros consumidores
        got.append(ev)

    async def b(ev):
        got.append(ev)

    async def r(subject, data):
        raw.append((subject, data["session_id"]))

    async def run():
        await bus.connect()
        await bus.subscribe(Subjects.GESTURE_PLAN, a)
        await bus.subscribe(Subjects.GESTURE_PLAN, b)
        await bus.subscribe_raw("signs.>", r)
        await bus.publish(Subjects.GESTURE_PLAN, GesturePlan(session_id="s", gestures=[Gesture(gloss="X", targets=[])]))
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert len(got) == 2 and got[0] is not got[1] and "mutado" not in got[1].trace
    assert raw == [(Subjects.GESTURE_PLAN, "s")]
