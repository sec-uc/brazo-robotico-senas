#!/usr/bin/env python3
"""Revisión del tutor (2.4 y 3.10): de dónde sale la cola del p95 en la replicación de QA-01, y los
intervalos con remuestreo por expresión (los 60 audios son 20 expresiones × 3 voces).

    python scripts/analysis_colas_y_agrupado.py   → results/analysis_colas_y_agrupado.json

Análisis posterior a la evaluación (exploratorio): no sustituye a los del plan registrado.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import fisher_exact, mannwhitneyu

RES = Path(__file__).resolve().parents[1] / "results"
B, COLA_MS = 10_000, 1500.0  # cola = por encima de la meta de QA-01 con voz


def expr(file: str) -> str:
    return file.split("__")[0]


def q(x, p):
    return float(np.quantile(np.asarray(x, float), p))


def cluster_boot(groups: dict[str, list], stat, rng, level=.95):
    """Remuestrea expresiones (con todas sus voces y mediciones) y recalcula el estadístico."""
    keys = list(groups)
    vals = []
    for _ in range(B):
        pick = rng.integers(0, len(keys), len(keys))
        vals.append(stat([v for i in pick for v in groups[keys[i]]]))
    a = (1 - level) / 2
    return [float(np.quantile(vals, a)), float(np.quantile(vals, 1 - a))]


def iid_boot(x, stat, rng, level=.95):
    x = list(x)
    v = [stat([x[i] for i in rng.integers(0, len(x), len(x))]) for _ in range(B)]
    a = (1 - level) / 2
    return [float(np.quantile(v, a)), float(np.quantile(v, 1 - a))]


def colas(rows) -> dict:
    out = {}
    for s in ("actual", "propuesta"):
        v = [r for r in rows if r["system"] == s and r["valid"]]
        w = np.array([r["wall_ms"] for r in v])
        tail = w > COLA_MS
        out[s] = {"validas": len(w), "p90_ms": q(w, .90), "p95_ms": q(w, .95), "p97_ms": q(w, .97),
                  "en_cola": int(tail.sum()), "fraccion_cola": float(tail.mean()),
                  "mediana_cola_ms": float(np.median(w[tail])) if tail.any() else None,
                  "mediana_caracteres_cola": float(np.median([len(r["transcript"]) for r, t in zip(v, tail) if t])),
                  "mediana_caracteres_resto": float(np.median([len(r["transcript"]) for r, t in zip(v, tail) if not t])),
                  "archivos_en_cola": dict(Counter(r["file"] for r, t in zip(v, tail) if t).most_common())}
    a, p = out["actual"], out["propuesta"]
    ta = [r["wall_ms"] for r in rows if r["system"] == "actual" and r["valid"] and r["wall_ms"] > COLA_MS]
    tp = [r["wall_ms"] for r in rows if r["system"] == "propuesta" and r["valid"] and r["wall_ms"] > COLA_MS]
    out["contraste"] = {
        "fisher_fraccion_cola_p": float(fisher_exact([[a["en_cola"], a["validas"] - a["en_cola"]],
                                                       [p["en_cola"], p["validas"] - p["en_cola"]]]).pvalue),
        "mann_whitney_duracion_cola_p": float(mannwhitneyu(ta, tp).pvalue),
        "archivos_en_cola_comunes": sorted(set(a["archivos_en_cola"]) & set(p["archivos_en_cola"])),
        "lectura": ("La cola son bucles de alucinación del mismo código de reconocimiento (transcripciones largas y "
                    "repetitivas), con frecuencia y duración sin diferencia detectable entre sistemas y en gran parte en "
                    "los mismos archivos. Como su frecuencia ronda el 5 %, el p95 cae en el borde de la cola y salta entre "
                    "el cuerpo y la cola con una o dos sesiones; el p90, fuera de ella, refleja el mismo desplazamiento "
                    "que la mediana."),
    }
    return out


def efecto_agrupado(rows, rng) -> dict:
    """Efecto principal de la replicación con remuestreo por expresión en lugar de por archivo."""
    per = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["valid"]:
            per[r["file"]][r["system"]].append(r["wall_ms"])
    files = [f for f, s in per.items() if len(s["actual"]) >= 3 and len(s["propuesta"]) >= 3]
    d = {f: float(np.median(per[f]["propuesta"]) - np.median(per[f]["actual"])) for f in files}
    groups = defaultdict(list)
    for f, v in d.items():
        groups[expr(f)].append(v)
    return {"archivos": len(files), "expresiones": len(groups), "efecto_mediana_ms": float(np.median(list(d.values()))),
            "ic95_por_archivo_ms": iid_boot(d.values(), np.median, rng),
            "ic95_por_expresion_ms": cluster_boot(groups, np.median, rng),
            "ic90_por_expresion_ms": cluster_boot(groups, np.median, rng, .90)}


def wilson(k, n, z=1.959964):
    p = k / n
    c = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    m = (p + z * z / (2 * n)) / (1 + z * z / n)
    return [float(m - c), float(m + c)]


def asr_agrupado(rng) -> dict:
    out = {}
    for name, fn in (("faster-whisper base", "qa01_asr_whisper_base.csv"), ("faster-whisper small", "qa01_asr_whisper_small.csv"),
                     ("openai-whisper base", "qa01_asr_whisper_openai.csv")):
        rows = list(csv.DictReader(open(RES / fn, encoding="utf-8")))
        m = [r["gloss_match"] == "True" for r in rows]
        sw = [float(r["software_ms"]) for r in rows if r["software_ms"]]
        g_m, g_sw = defaultdict(list), defaultdict(list)
        for r in rows:
            g_m[expr(r["file"])].append(r["gloss_match"] == "True")
            if r["software_ms"]:
                g_sw[expr(r["file"])].append(float(r["software_ms"]))
        out[name] = {"n": len(rows), "coincidencia": float(np.mean(m)), "ic95_wilson": wilson(sum(m), len(m)),
                     "ic95_por_expresion": cluster_boot(g_m, np.mean, rng),
                     "p95_software_ms": q(sw, .95), "p95_ic95_por_audio": iid_boot(sw, lambda x: q(x, .95), rng),
                     "p95_ic95_por_expresion": cluster_boot(g_sw, lambda x: q(x, .95), rng)}
    return out


def main() -> None:
    rows = [{**r, "wall_ms": float(r["wall_ms"]), "valid": r["valid"] == "True"}
            for r in csv.DictReader(open(RES / "qa01_replica.csv", encoding="utf-8"))]
    rng = np.random.default_rng(0)
    out = {"nota": "Análisis exploratorio posterior a la evaluación (revisión del tutor, 2026-11-19).",
           "colas_replicacion": colas(rows), "replicacion_por_expresion": efecto_agrupado(rows, rng),
           "reconocimiento_por_expresion": asr_agrupado(rng)}
    (RES / "analysis_colas_y_agrupado.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    c = out["colas_replicacion"]
    for s in ("actual", "propuesta"):
        print(f"{s:9s} p90 {c[s]['p90_ms']:.0f}  p95 {c[s]['p95_ms']:.0f}  p97 {c[s]['p97_ms']:.0f}  cola {c[s]['en_cola']}/{c[s]['validas']}")
    print("contraste", {k: v for k, v in c["contraste"].items() if k != "lectura"})
    print("replicación", out["replicacion_por_expresion"])
    for k, v in out["reconocimiento_por_expresion"].items():
        print(k, {a: (np.round(b, 3).tolist() if isinstance(b, list) else round(b, 3)) for a, b in v.items()})


if __name__ == "__main__":
    main()
