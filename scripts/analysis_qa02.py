#!/usr/bin/env python3
"""QA-02: tiempos de envío por gesto en el brazo real, a partir de las líneas RSP_ARM.

    python scripts/analysis_qa02.py results/qa02_brazo_real_v3 results/qa02_trajectory

Cada prefijo P lee P_logcat.txt (o P_log.txt) y P_sesiones.txt. Métricas, como en el suplemento:
configuración principal (GLOSA#i; quedan fuera MAS y UN, sin índice), trazos (GLOSA#i~k), regreso
(reset) y envío completo de cada expresión (del primer envío al fin del último reset de su sesión).
"""
import re
import statistics
import sys
from pathlib import Path

LINE = re.compile(r"RSP_ARM label=(\S+) n=(\d+).*?start=(\d+) end=(\d+) send_ms=(\d+)")


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p / 100 * (len(xs) - 1)))]


def load(prefix):
    log = next(Path(prefix + s) for s in ("_logcat.txt", "_log.txt") if Path(prefix + s).exists())
    rows = [(m[1], int(m[2]), int(m[3]), int(m[4]), int(m[5])) for m in map(LINE.search, log.read_text().splitlines()) if m]
    starts = [int(l.split()[-1]) for l in Path(prefix + "_sesiones.txt").read_text().splitlines() if l.strip()]
    return rows, starts


def summary(prefix):
    rows, starts = load(prefix)
    main = [r for r in rows if re.fullmatch(r"[A-ZÑ_]+#\d+", r[0])]
    strokes = [r for r in rows if "~" in r[0]]
    resets = [r for r in rows if r[0] == "reset"]
    bounds = starts + [10**15]
    whole = []
    for a, b in zip(bounds, bounds[1:]):
        s = [r for r in rows if a <= r[2] < b]
        if s and s[-1][0] == "reset" and len(s) > 1:
            first = s[1] if s[0][0] == "reset" and s[0][1] >= 10 else s[0]  # reset inicial al reconectar
            whole.append(s[-1][3] - first[2])
    out = {"sesiones": len(starts), "envios": len(rows)}
    for name, xs in (("principal", [r[4] for r in main]), ("principal_n", [r[1] for r in main]),
                     ("trazo", [r[4] for r in strokes]), ("reset", [r[4] for r in resets]), ("expresion", whole)):
        out[name] = (len(xs), statistics.median(xs), pct(xs, 95)) if xs else (0, None, None)
    return out


if __name__ == "__main__":
    res = {p: summary(p) for p in sys.argv[1:]}
    for p, r in res.items():
        print(p)
        for k, v in r.items():
            print(f"  {k:12} {v}")
    if len(res) == 2:
        (a, ra), (b, rb) = res.items()
        print(f"principal: {rb['principal'][1] / ra['principal'][1] - 1:+.1%} ({Path(b).name} frente a {Path(a).name})")
