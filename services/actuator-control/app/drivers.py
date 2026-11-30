"""Drivers de conexión con el brazo (patrón Strategy, como el
`RobotConnectionService` heredado de la app Flutter, que era el único punto
del sistema antiguo con una abstracción correcta).

  simulator — sin hardware; simula el tiempo de movimiento. Es el driver por
              defecto y el que usan las pruebas y los benchmarks.
  serial    — USB/serial con pyserial; misma trama que el firmware actual.
  trajectory — brazo real con trayectorias de mínimo jerk (trajectory.py); el puerto puede ser
              local o la tableta como puente USB (socket://). Sustituye a la trayectoria que
              generaba el cliente móvil (desviación de la ADR-005 hasta v1.1.x).
  batch     — simula un firmware que recibe la pose completa en una trama
              ([201][n][servo, ángulo]×n) y la aplica de una vez: una espera por
              gesto en lugar de una por servo (propuesta de trabajo futuro).
  Añadir ROS 2, Bluetooth o un brazo distinto = una clase nueva aquí.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Protocol

from . import trajectory as traj
from .hardware import BAUD_RATE, HEADER_BYTE, INACTIVE, clamp, initial_positions, order_targets

log = logging.getLogger("actuator.drivers")


class Driver(Protocol):
    name: str
    positions: dict[int, int]

    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def move(self, servo_id: int, angle: int, inter_command_ms: int) -> None: ...
    def is_connected(self) -> bool: ...


class SimulatorDriver:
    name = "simulator"

    def __init__(self, inter_command_ms: int | None = None) -> None:
        self.positions = initial_positions()
        self._connected = False
        # el firmware real necesita ~150 ms entre comandos; el simulador respeta
        # ese tiempo por defecto para que las latencias medidas sean realistas
        self.inter_command_ms = inter_command_ms if inter_command_ms is not None else int(
            os.getenv("SIM_INTER_COMMAND_MS", "150"))

    async def connect(self) -> None:
        self._connected = True
        log.info("simulador conectado")

    async def close(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    async def move(self, servo_id: int, angle: int, inter_command_ms: int) -> None:
        await asyncio.sleep(min(inter_command_ms, self.inter_command_ms) / 1000)
        self.positions[servo_id] = clamp(servo_id, angle)


class SerialDriver:
    name = "serial"

    def __init__(self, port: str, baud: int = BAUD_RATE) -> None:
        import serial  # dependencia opcional (pyserial)

        self._serial_mod = serial
        self.port = port
        self.baud = baud
        self._ser = None
        self.positions = initial_positions()

    async def connect(self) -> None:
        self._ser = self._serial_mod.Serial(self.port, self.baud, timeout=1)
        self._ser.dtr = True
        self._ser.rts = True
        await asyncio.sleep(2.0)  # el Arduino se reinicia al abrir el puerto
        log.info("serial conectado en %s @ %d", self.port, self.baud)

    async def close(self) -> None:
        if self._ser and self._ser.is_open:
            self._ser.close()

    def is_connected(self) -> bool:
        return bool(self._ser and self._ser.is_open)

    async def move(self, servo_id: int, angle: int, inter_command_ms: int) -> None:
        assert self._ser
        safe = clamp(servo_id, angle)
        loop = asyncio.get_running_loop()
        # misma secuencia que RobotController.sendCommand (Dart): cabecera, espera, comando
        await loop.run_in_executor(None, self._ser.write, bytes([HEADER_BYTE]))
        await asyncio.sleep(inter_command_ms / 1000)
        await loop.run_in_executor(None, self._ser.write, bytes([servo_id, safe]))
        self.positions[servo_id] = safe


class TrajectorySerialDriver:
    """Brazo real con trayectorias de mínimo jerk (trajectory.py), misma trama heredada.

    `url` es cualquier puerto de pyserial: `/dev/ttyUSB0` (brazo en el equipo), `socket://tableta:7000`
    (brazo en la tableta, que solo reenvía bytes al USB) o `loop://` (sin hardware, pruebas).
    Conecta de forma perezosa: si el puente no está, el plan falla con un error claro y el siguiente
    vuelve a intentarlo. Sin ACK del firmware, la posición conocida es la última consigna enviada;
    tras (re)conectar el Arduino se reinicia, así que el primer movimiento va directo al inicio.
    """

    name = "trajectory"

    def __init__(self, url: str, baud: int = BAUD_RATE) -> None:
        import serial  # dependencia opcional (pyserial)

        self._serial_mod = serial
        self.url = url
        self.baud = baud
        self._ser = None
        self.sent: dict[int, int] = {}  # última consigna por canal; vacío = posición desconocida
        self.positions = initial_positions()
        self.gestures_log: list[dict] = []  # QA-02: un registro por segmento (envío, no ejecución)

    async def connect(self) -> None:
        try:
            await self._open()
        except Exception as exc:  # noqa: BLE001 — el puente puede no estar todavía
            log.warning("puente serial no disponible (%s): %s", self.url, exc)

    async def _open(self) -> None:
        loop = asyncio.get_running_loop()
        self._ser = await loop.run_in_executor(
            None, lambda: self._serial_mod.serial_for_url(self.url, self.baud, timeout=1))
        if not self.url.startswith(("socket://", "loop://")):
            self._ser.dtr = True
            self._ser.rts = True
            await asyncio.sleep(2.0)  # el Arduino se reinicia al abrir el puerto
        self.sent.clear()
        log.info("trayectoria conectada en %s", self.url)
        await self.segment(home_targets(), "reset", updates=1)

    async def close(self) -> None:
        if self._ser and self._ser.is_open:
            self._ser.close()

    def is_connected(self) -> bool:
        return bool(self._ser and self._ser.is_open)

    async def _write(self, data: bytes) -> None:
        await asyncio.get_running_loop().run_in_executor(None, self._ser.write, data)

    async def move(self, servo_id: int, angle: int, inter_command_ms: int) -> None:
        await self.segment([(servo_id, angle)], f"servo{servo_id}")

    async def move_many(self, targets: list[tuple[int, int]], inter_command_ms: int) -> None:
        await self.segment(targets, "pose")

    async def segment(self, targets: list[tuple[int, int]], label: str, updates: int = traj.UPDATES_PER_SERVO) -> None:
        """Un movimiento hacia `targets` en orden seguro. Recorta aquí cada ángulo: move() y move_many()
        llegan con lo que manda la API, y la interpolación entre dos poses recortadas no sale de los límites."""
        if not self.is_connected():
            await self._open()
        # no gastar ancho de banda en canales muertos
        cmds = [(ch, clamp(ch, a)) for ch, a in targets if ch not in INACTIVE]
        if not cmds:
            return
        start_pose = dict(self.sent)
        goal = dict(cmds)
        order = [ch for ch, _ in cmds]
        finger_ms, arm_ms = traj.durations(start_pose, goal, updates)
        dur = max(finger_ms, arm_ms)
        t0 = time.monotonic()
        started = ms()
        n = 0
        try:
            while True:
                t = min((time.monotonic() - t0) * 1000, dur)
                sp = traj.sample(start_pose, goal, finger_ms, t, arm_ms)
                ch = traj.pick(sp, self.sent, order, deadband=1 if t >= dur else traj.DEADBAND_DEG)
                if ch is None:
                    if t >= dur:
                        break
                    await asyncio.sleep(traj.COMMAND_GAP_MS / 1000)
                    continue
                # mismo patrón que la app heredada: cabecera, 2 ms, servo y ángulo, luego la pausa
                await self._write(bytes([HEADER_BYTE]))
                await asyncio.sleep(0.002)
                await self._write(bytes([ch, sp[ch]]))
                self.sent[ch] = self.positions[ch] = sp[ch]
                n += 1
                await asyncio.sleep(traj.COMMAND_GAP_MS / 1000)
        except Exception:
            self.close_quietly()
            raise
        end = ms()
        self.gestures_log.append({"label": label, "n": n, "start": started, "end": end, "send_ms": end - started})
        del self.gestures_log[:-500]
        log.info("RSP_ARM label=%s n=%d start=%d end=%d send_ms=%d", label, n, started, end, end - started)

    def close_quietly(self) -> None:
        try:
            if self._ser:
                self._ser.close()
        except Exception:  # noqa: BLE001
            pass
        self._ser = None
        self.sent.clear()  # al reabrir el Arduino se reinicia: posición desconocida

    async def perform(self, gestures: list, i: int, ordered_targets, ordered_keyframes) -> None:
        """Gesto completo en el brazo: pose, trazo con puntos de paso, sostén y vuelta al inicio
        (salvo entre letras de una misma palabra deletreada, que pasan directo a la siguiente)."""
        g = gestures[i]
        label = f"{g.gloss}#{i}"
        await self.segment(ordered_targets, label)
        for k, pose in enumerate(ordered_keyframes, 1):
            await asyncio.sleep(traj.VIA_DWELL_MS / 1000)
            await self.segment(pose, f"{label}~{k}")
        mid = traj.mid_spelled_word(gestures, i)
        await asyncio.sleep((traj.LETTER_HOLD_MS if mid else traj.HOLD_MS) / 1000)
        if not mid:
            await self.segment(home_targets(), "reset", updates=1)


def home_targets() -> list[tuple[int, int]]:
    return order_targets(initial_positions())


class BatchSimulatorDriver(SimulatorDriver):
    """Pose completa en una sola trama; el firmware actual no la soporta (QA-05)."""

    name = "batch"
    BATCH_HEADER = 201

    def frame(self, targets: list[tuple[int, int]]) -> bytes:
        return bytes([self.BATCH_HEADER, len(targets), *(b for sid, a in targets for b in (sid, clamp(sid, a)))])

    async def move_many(self, targets: list[tuple[int, int]], inter_command_ms: int) -> None:
        self.last_frame = self.frame(targets)
        for sid, a in targets:
            self.positions[sid] = clamp(sid, a)
        await asyncio.sleep(min(inter_command_ms, self.inter_command_ms) / 1000)  # una espera por pose


async def move_all(driver: Driver, targets: list[tuple[int, int]], inter_command_ms: int) -> None:
    """Pose completa: en una trama si el driver lo admite, si no servo a servo."""
    if hasattr(driver, "move_many"):
        await driver.move_many(targets, inter_command_ms)
        return
    for servo_id, angle in targets:
        await driver.move(servo_id, angle, inter_command_ms)


def build_driver() -> Driver:
    kind = os.getenv("ACTUATOR_DRIVER", "simulator").lower()
    if kind == "batch":
        return BatchSimulatorDriver()
    if kind == "trajectory":  # brazo real con mínimo jerk; en la tableta: SERIAL_PORT=socket://<ip>:7000
        return TrajectorySerialDriver(os.getenv("SERIAL_PORT", "/dev/ttyUSB0"), int(os.getenv("SERIAL_BAUD", str(BAUD_RATE))))
    if kind == "serial":
        return SerialDriver(os.getenv("SERIAL_PORT", "/dev/ttyUSB0"), int(os.getenv("SERIAL_BAUD", str(BAUD_RATE))))
    return SimulatorDriver()


def ms() -> int:
    return int(time.time() * 1000)
