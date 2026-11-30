"""Regenera contracts/asyncapi.yaml desde los modelos de libs/rsp_common/rsp_common/events.py.

Uso: python scripts/export_asyncapi.py   (el contrato publicado no se edita a mano)
"""
import pathlib

import yaml
from pydantic.json_schema import models_json_schema

from rsp_common.events import SUBJECT_TO_MODEL

OUT = pathlib.Path(__file__).resolve().parents[1] / "contracts" / "asyncapi.yaml"


def build() -> dict:
    models = list(dict.fromkeys(SUBJECT_TO_MODEL.values()))
    _, defs = models_json_schema([(m, "validation") for m in models], ref_template="#/components/schemas/{model}")
    return {
        "asyncapi": "2.6.0",
        "info": {"title": "Robot Signs Platform — eventos", "version": "0.2.0",
                 "description": "Contratos del pipeline voz→seña sobre NATS. Generado desde "
                                "libs/rsp_common/rsp_common/events.py"},
        "servers": {"nats": {"url": "nats://nats:4222", "protocol": "nats"}},
        "channels": {s: {"description": m.__name__, "publish": {"message": {"$ref": f"#/components/schemas/{m.__name__}"}}}
                     for s, m in SUBJECT_TO_MODEL.items()},
        "components": {"schemas": defs["$defs"]},
    }


if __name__ == "__main__":
    OUT.write_text(yaml.safe_dump(build(), sort_keys=False, allow_unicode=True))
    print(f"escrito {OUT}")
