"""Trayectoria de mínimo jerk del brazo real: mismas expectativas que tenían las pruebas del
cliente móvil (usb_arm_test.dart) cuando la trayectoria vivía allí (ADR-005, revisión)."""
import importlib

import pytest


@pytest.fixture
def traj(monkeypatch):
    for k in ("TRAJ_COMMAND_GAP_MS", "TRAJ_FINGER_PEAK_DEG_S", "TRAJ_ARM_PEAK_DEG_S", "TRAJ_ARM_MAX_STEP_DEG"):
        monkeypatch.delenv(k, raising=False)
    import app.trajectory as t
    return importlib.reload(t)


def test_min_jerk_starts_and_ends_at_rest_and_is_monotonic(traj):
    assert traj.min_jerk(0) == 0 and traj.min_jerk(1) == 1 and traj.min_jerk(0.5) == pytest.approx(0.5)
    assert traj.min_jerk(0.05) < 0.003 and 1 - traj.min_jerk(0.95) < 0.003
    xs = [traj.min_jerk(i / 20) for i in range(21)]
    assert xs == sorted(xs)


def test_durations_per_group_from_peak_speed(traj):
    # dedo 120° a 300 °/s → 1,875·120/300 = 0,75 s; brazo 30° a 60 °/s → 0,94 s
    assert traj.durations({1: 15, 12: 90}, {1: 135, 12: 120}, 2) == (750, 938)
    assert traj.durations({1: 100}, {1: 101}, 2) == (traj.MIN_DURATION_MS, 0)
    assert traj.durations({}, {1: 50}, 2) == (0, 0)  # sin origen: directo
    assert traj.durations({6: 50}, {6: 50}, 2) == (0, 0)


def test_sample_is_synchronised_exact_at_the_end_and_direct_without_origin(traj):
    start, goal = {1: 0, 2: 100}, {1: 100, 2: 50, 3: 70}
    assert traj.sample(start, goal, 1000, 0) == {1: 0, 2: 100, 3: 70}
    assert traj.sample(start, goal, 1000, 500) == {1: 50, 2: 75, 3: 70}
    assert traj.sample(start, goal, 1000, 1000) == goal


def test_limited_bandwidth_sends_the_servo_furthest_from_its_setpoint(traj):
    order = [4, 1, 12]
    assert traj.pick({4: 110, 1: 60, 12: 90}, {4: 100, 1: 30, 12: 90}, order) == 1
    assert traj.pick({4: 110, 1: 40}, {4: 100, 1: 30}, order) == 4  # empate: orden seguro
    assert traj.pick({12: 90, 1: 60}, {1: 30}, order) == 12  # posición desconocida primero
    assert traj.pick({4: 102}, {4: 100}, order) is None
    assert traj.pick({4: 101}, {4: 100}, order, deadband=1) == 4  # al final, exacto


def test_arm_and_wrist_get_small_steps_and_priority(traj):
    assert traj.pick({6: 53, 12: 93}, {6: 50, 12: 90}, [6, 12]) == 12
    assert traj.pick({6: 53, 12: 92}, {6: 50, 12: 90}, [6, 12]) is None
    assert traj.pick({6: 70, 12: 93}, {6: 50, 12: 90}, [6, 12]) == 12
    assert traj.pick({6: 54, 12: 92}, {6: 50, 12: 90}, [6, 12]) == 6
    start, goal = {6: 50, 9: 60, 12: 60}, {6: 120, 9: 120, 12: 120}
    f, a = traj.durations(start, goal, traj.UPDATES_PER_SERVO)
    assert f < 800 and a > 2 * f
    mid = traj.sample(start, goal, f, f, a)
    assert mid[6] == 120 and mid[12] < 90  # el dedo llegó; el brazo va por menos de la mitad


def test_trajectory_driver_clamps_api_angles_before_writing(monkeypatch):
    """move()/move_many() llegan sin recortar desde la API: nada fuera de límites debe salir al puerto."""
    import asyncio

    pytest.importorskip("serial")
    import app.drivers as drivers
    from app.hardware import HEADER_BYTE, INACTIVE, SERVOS

    async def no_sleep(_s):
        return None

    monkeypatch.setattr(drivers.asyncio, "sleep", no_sleep)
    d = drivers.TrajectorySerialDriver("loop://")
    written: list[bytes] = []

    async def capture(data: bytes) -> None:
        written.append(data)

    d._write = capture
    ch = next(c for c in SERVOS if c not in INACTIVE)
    asyncio.run(d.move(ch, 999, 0))
    asyncio.run(d.move_many([(ch, -50)], 0))
    frames = [w for w in written if w != bytes([HEADER_BYTE])]
    assert frames
    for sid, angle in frames:
        assert SERVOS[sid].min_angle <= angle <= SERVOS[sid].max_angle
