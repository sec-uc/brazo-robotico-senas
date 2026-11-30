# Correcciones de los datos publicados

Cada corrección deja el dato corregido en el propio archivo, con un campo `*_correccion` que explica qué cambió y por qué. Ninguna corrección altera una medición: solo metadatos mal registrados.

| Fecha | Archivos | Campo | Antes → después | Causa |
|---|---|---|---|---|
| 2026-11-19 | `qa01_asr_legacy_provider.json`, `qa01_replica.json` | `environment.stt_provider` | `echo` → `kichwa` | El instrumento leía el proveedor del contenedor de reconocimiento, detenido durante esas mediciones, y no el del servicio que corría fuera de contenedores con el código de la arquitectura actual (proveedor `kichwa`). Corregido en el instrumento en `dc7a17f` (variable `RSP_STT_PROVIDER`). |
| 2026-11-20 | `qa01_asr_borde_4nucleos.json`, `qa01_asr_borde_2nucleos.json` | `environment.stt_provider` | `kichwa-nativo` → `whisper` | `RSP_STT_PROVIDER` quedó exportada desde la comparación con el monolito en `run_revision_experiments.sh`; el motor medido fue faster-whisper base en el contenedor `stt`. El servicio nativo de ese paso no consumió audio durante la prueba de borde (sin transcripciones después de las 13:35:18 UTC; solo fallos de reconexión). Corregido en el guion (`unset RSP_STT_PROVIDER` y parada del servicio nativo al terminar ese paso). |
