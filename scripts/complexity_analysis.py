#!/usr/bin/env python3
"""QA-11 complementario (revisión del tutor, 3.15): complejidad ciclomática y acoplamiento por módulo,
sobre los mismos archivos que coupling_analysis.py (código fuente .py y .dart, sin pruebas).

    pip install lizard==1.26.1
    python scripts/complexity_analysis.py      # → results/complexity.json

Complejidad ciclomática de McCabe por función (lizard); umbral de 10, el de McCabe (1976).
Acoplamiento eferente (Ce) por módulo: módulos internos distintos que importa.
Análisis posterior a la evaluación: el umbral de 400 líneas de QA-11 sigue siendo el veredicto.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import lizard

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coupling_analysis import ROOT, SYSTEMS, code_files  # noqa: E402

CCN_LIMIT = 10
DEAD = {"robot_conection_app/lib/presentation/home/screens/sign_language_screen.dart"}  # código muerto (auditoría)
PY_IMPORT = re.compile(r"^\s*(?:from\s+([.\w]+)\s+import|import\s+([.\w]+))", re.M)
DART_IMPORT = re.compile(r"^\s*import\s+'(package:(\w+)/[^']+|[^':]+\.dart)'", re.M)


def internal_imports(p: Path, unit: str, base: Path) -> set[str]:
    text = p.read_text(encoding="utf-8", errors="ignore")
    if p.suffix == ".dart":
        pkg = (base.parent / "pubspec.yaml").read_text().split("name:")[1].split()[0] if (base.parent / "pubspec.yaml").exists() else ""
        return {m.group(1) for m in DART_IMPORT.finditer(text) if (m.group(2) == pkg) or m.group(1).endswith(".dart") and not m.group(1).startswith("package:")}
    tops = {d.name for d in base.iterdir() if d.is_dir()} | {"app", "rsp_common", "kichwa_translator", "config"}
    mods = set()
    for m in PY_IMPORT.finditer(text):
        name = m.group(1) or m.group(2)
        if name.startswith(".") or name.split(".")[0] in tops:
            mods.add(name)
    return mods


def summary(funcs: list[int], ce: list[int]) -> dict:
    funcs = sorted(funcs)
    q = lambda x, p: x[min(len(x) - 1, int(round(p * (len(x) - 1))))] if x else None
    return {"funciones": len(funcs), "ccn_media": round(sum(funcs) / len(funcs), 2) if funcs else None,
            "ccn_p95": q(funcs, .95), "ccn_max": funcs[-1] if funcs else None,
            f"funciones_ccn_mayor_{CCN_LIMIT}": sum(c > CCN_LIMIT for c in funcs),
            f"proporcion_ccn_mayor_{CCN_LIMIT}": round(sum(c > CCN_LIMIT for c in funcs) / len(funcs), 4) if funcs else None,
            "modulos": len(ce), "ce_media": round(sum(ce) / len(ce), 2) if ce else None, "ce_max": max(ce) if ce else None}


def main() -> None:
    out = {"herramienta": f"lizard {lizard.version}", "umbral_ccn": CCN_LIMIT}
    for system, units in SYSTEMS.items():
        res = {}
        for unit, base in units.items():
            funcs, funcs_live, ce, ce_live, worst = [], [], [], [], []
            for p in code_files(base):
                rel = str(p.relative_to(ROOT))
                info = lizard.analyze_file(str(p))
                cc = [f.cyclomatic_complexity for f in info.function_list]
                n_ce = len(internal_imports(p, unit, base))
                funcs += cc
                ce.append(n_ce)
                if rel not in DEAD:
                    funcs_live += cc
                    ce_live.append(n_ce)
                worst += [(f.cyclomatic_complexity, f"{rel}:{f.name}") for f in info.function_list]
            res[unit] = {"todo": summary(funcs, ce), "sin_codigo_muerto": summary(funcs_live, ce_live),
                         "funciones_mas_complejas": [w for _, w in sorted(worst, reverse=True)[:5]]}
        out[system] = res
    (ROOT / "robot-signs-platform" / "results" / "complexity.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    for system in SYSTEMS:
        for unit, v in out[system].items():
            print(f"{system:9s} {unit:22s} {v['sin_codigo_muerto']}")


if __name__ == "__main__":
    main()
