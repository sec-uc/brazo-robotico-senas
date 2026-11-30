#!/usr/bin/env python3
"""Revisión del tutor (2.3): monolito modular (ADR-001) frente a microservicios en QA-01, con el mismo
código de reconocimiento y el mismo protocolo que la replicación (docs/plan-replica-qa01.md).

    python scripts/analysis_monolito.py   (qa01_replica_monolito.csv + qa01_replica_microservicios_r2.csv
                                            → results/analysis_monolito.json)

Cada corrida es pareada con la arquitectura actual; el contraste directo monolito − microservicios
compara medianas por archivo de dos corridas de la misma sesión (pareado por archivo, no en el tiempo).
Comparación posterior a la evaluación: exploratoria.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import wilcoxon

RES = Path(__file__).resolve().parents[1] / "results"
DELTA, B, MIN_VALID = 200.0, 10_000, 3
RUNS = {"monolito": ("qa01_replica_monolito.csv", "monolito"), "microservicios": ("qa01_replica_microservicios_r2.csv", "propuesta")}


def boot(x, level, rng):
    x = np.asarray(x)
    v = [np.median(x[rng.integers(0, len(x), len(x))]) for _ in range(B)]
    a = (1 - level) / 2
    return [float(np.quantile(v, a)), float(np.quantile(v, 1 - a))]


def per_file(rows, system):
    per = defaultdict(list)
    for r in rows:
        if r["system"] == system and r["valid"] == "True":
            per[r["file"]].append(float(r["wall_ms"]))
    return {f: float(np.median(v)) for f, v in per.items() if len(v) >= MIN_VALID}


def contrast(a: dict, b: dict, rng) -> dict:
    files = sorted(set(a) & set(b))
    d = np.array([a[f] - b[f] for f in files])
    ci90 = boot(d, .90, rng)
    return {"archivos": len(files), "efecto_mediana_ms": float(np.median(d)), "ic95_ms": boot(d, .95, rng), "ic90_ms": ci90,
            "wilcoxon_p": float(wilcoxon(d).pvalue) if np.any(d) else None,
            "equivalente_tost_200": bool(-DELTA < ci90[0] and ci90[1] < DELTA)}


def main() -> None:
    rng = np.random.default_rng(0)
    data = {k: list(csv.DictReader(open(RES / fn, encoding="utf-8"))) for k, (fn, _) in RUNS.items()}
    out = {"nota": __doc__.strip().splitlines()[0], "frente_a_actual": {}, "por_sistema": {}}
    med = {}
    for k, (_, name) in RUNS.items():
        rows = data[k]
        med[k] = per_file(rows, name)
        out["frente_a_actual"][k] = contrast(med[k], per_file(rows, "actual"), rng)
        for s in ("actual", name):
            w = [float(r["wall_ms"]) for r in rows if r["system"] == s and r["valid"] == "True"]
            out["por_sistema"][f"{k}:{s}"] = {"validas": len(w), "mediana_ms": float(np.median(w)),
                                             "p90_ms": float(np.quantile(w, .9)), "p95_ms": float(np.quantile(w, .95))}
    out["monolito_menos_microservicios"] = contrast(med["monolito"], med["microservicios"], rng)
    (RES / "analysis_monolito.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "nota"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
