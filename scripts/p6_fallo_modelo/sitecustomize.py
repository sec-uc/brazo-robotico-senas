# Fallo inyectado para la prueba de P6: cualquier carga de modelo Whisper falla.
import os
if os.environ.get("P6_FALLA_MODELO") == "1":
    import whisper
    def _falla(*a, **k):
        raise RuntimeError("fallo inyectado: no se pudo cargar el modelo")
    whisper.load_model = _falla
