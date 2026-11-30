"""Planificación de movimiento del brazo real (ADR-005: el servicio de actuadores es el único
dueño del modelo del hardware, y la trayectoria forma parte de ese modelo).

Hasta la versión v1.1.x esta lógica vivía en el cliente móvil (`arm_trajectory.dart`), una
desviación de la ADR-005. Aquí se porta sin cambios de comportamiento: trayectorias articulares
con perfil de mínimo jerk (polinomio quíntico, Flash y Hogan 1985), con ancho de banda limitado
por el firmware (un comando cada `COMMAND_GAP_MS`), y la tableta queda como puente USB que solo
reenvía bytes (`SERIAL_PORT=socket://<tableta>:7000`).

Sin E/S: `Segment` produce la consigna en cada instante y elige qué servo actualizar; el driver
(`drivers.TrajectorySerialDriver`) escribe los bytes.
"""
from __future__ import annotations

import math
import os

# ponytail: perillas de calibración medidas en el brazo real (2026-11-12). Si un servo no llega a
# la consigna (zumba o se queda corto), bajar su velocidad; si todo se ve lento, subirla.
FINGER_PEAK_DEG_S = float(os.getenv("TRAJ_FINGER_PEAK_DEG_S", "300"))
ARM_PEAK_DEG_S = float(os.getenv("TRAJ_ARM_PEAK_DEG_S", "60"))
# Paso máximo (°) entre dos comandos a brazo o muñeca: con 10-30° el movimiento lateral se veía a golpes.
ARM_MAX_STEP_DEG = int(os.getenv("TRAJ_ARM_MAX_STEP_DEG", "3"))
MIN_DURATION_MS = 400
# Ritmo que admite el firmware: con ~200 comandos/s se desbordaba el búfer serial del Arduino.
COMMAND_GAP_MS = int(os.getenv("TRAJ_COMMAND_GAP_MS", "30"))
UPDATES_PER_SERVO = 2
DEADBAND_DEG = 4
# Tiempos de la seña en el brazo: sostén al final de una seña o palabra, letra intermedia de un
# deletreo y detención en cada punto de paso del trazo.
HOLD_MS = int(os.getenv("TRAJ_HOLD_MS", "650"))
LETTER_HOLD_MS = int(os.getenv("TRAJ_LETTER_HOLD_MS", "350"))
VIA_DWELL_MS = 30
# Canales que mueven más masa (brazo y muñeca): pasos menores y prioridad en el ancho de banda.
ARM_FROM_CHANNEL = 12


def is_arm(channel: int) -> bool:
    return channel >= ARM_FROM_CHANNEL


def step_of(channel: int, deadband: int) -> int:
    return min(ARM_MAX_STEP_DEG, deadband) if is_arm(channel) else deadband


def min_jerk(tau: float) -> float:
    """s(τ) = 10τ³ − 15τ⁴ + 6τ⁵: posición normalizada de mínimo jerk."""
    t = max(0.0, min(1.0, tau))
    return t * t * t * (10 + t * (-15 + 6 * t))


def durations(start: dict[int, int], target: dict[int, int], updates: int) -> tuple[int, int]:
    """Duración (ms) de dedos y de brazo, cada grupo con la suya: T = 1,875·Δ/v_pico o, si es
    más, lo que tardan en caber sus comandos; los dedos ceden turnos al brazo cuando se mueve."""
    finger_delta = arm_delta = fingers = arm_commands = 0
    for ch, goal in target.items():
        s = start.get(ch)
        if s is None or s == goal:
            continue
        delta = abs(goal - s)
        if is_arm(ch):
            arm_delta = max(arm_delta, delta)
            arm_commands += max(updates, math.ceil(delta / ARM_MAX_STEP_DEG))
        else:
            finger_delta = max(finger_delta, delta)
            fingers += 1
    slot = COMMAND_GAP_MS + 2

    def group(delta: int, peak: float, commands: float) -> int:
        if delta == 0:
            return 0
        return math.ceil(max(MIN_DURATION_MS, max(1.875 * delta / peak * 1000, commands * slot * 1.25)))

    return (group(finger_delta, FINGER_PEAK_DEG_S, fingers * updates * (1.5 if arm_delta > 0 else 1.0)),
            group(arm_delta, ARM_PEAK_DEG_S, float(arm_commands)))


def sample(start: dict[int, int], target: dict[int, int], finger_ms: int, t_ms: float,
           arm_ms: int | None = None) -> dict[int, int]:
    """Consigna de cada canal en el instante t; sin posición de partida conocida, va directo."""
    def s(ch: int) -> float:
        d = arm_ms if arm_ms is not None and is_arm(ch) else finger_ms
        return 1.0 if d <= 0 else min_jerk(t_ms / d)

    # round() de Dart redondea .5 lejos de cero; Python, al par: se iguala para no cambiar el movimiento
    def dart_round(x: float) -> int:
        return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))

    return {ch: goal if start.get(ch) is None else dart_round(start[ch] + (goal - start[ch]) * s(ch))
            for ch, goal in target.items()}


def pick(setpoint: dict[int, int], sent: dict[int, int], order: list[int], deadband: int = DEADBAND_DEG) -> int | None:
    """Ancho de banda limitado: el canal más alejado de su consigna, en pasos (brazo y muñeca
    primero; empate, el primero del orden seguro). None si todos están en su banda muerta."""
    best, best_score, best_arm = None, 1.0 - 1e-9, False
    for ch in order:
        sp = setpoint.get(ch)
        if sp is None:
            continue
        last = sent.get(ch)
        score = math.inf if last is None else abs(sp - last) / step_of(ch, deadband)
        if score < 1.0 - 1e-9:
            continue
        arm = is_arm(ch)
        if best is None or (arm and not best_arm) or (arm == best_arm and score > best_score):
            best, best_score, best_arm = ch, score, arm
    return best


def mid_spelled_word(gestures: list, i: int) -> bool:
    """Dentro de una palabra deletreada se pasa de letra a letra sin volver al inicio."""
    return (i + 1 < len(gestures) and gestures[i].kind == "fingerspell" and gestures[i + 1].kind == "fingerspell"
            and gestures[i + 1].gloss.split(":")[0] == gestures[i].gloss.split(":")[0])


if __name__ == "__main__":  # autocomprobación: mismos valores que las pruebas del cliente Dart
    assert min_jerk(0) == 0 and min_jerk(1) == 1 and abs(min_jerk(0.5) - 0.5) < 1e-12
    f, a = durations({1: 100, 12: 90}, {1: 40, 12: 120}, UPDATES_PER_SERVO)
    assert a == math.ceil(1.875 * 30 / ARM_PEAK_DEG_S * 1000) and f >= MIN_DURATION_MS
    assert pick({1: 50, 12: 100}, {1: 100, 12: 90}, [1, 12]) == 12  # el brazo va primero
    assert pick({1: 100}, {1: 99}, [1]) is None  # dentro de la banda muerta
    print("ok")
