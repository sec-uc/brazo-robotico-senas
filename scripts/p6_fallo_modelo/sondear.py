"""Recorre los endpoints de la API heredada y registra qué responde con el modelo cargado o caído."""
import json, sys, time, httpx
base, wav, etiqueta = sys.argv[1], sys.argv[2], sys.argv[3]
# conexión nueva por petición: tras un 500 sin capturar, el servidor cierra la conexión reutilizada
c = httpx.Client(base_url=base, timeout=120, limits=httpx.Limits(max_keepalive_connections=0))
out = {"condicion": etiqueta}
for _ in range(240):
    try:
        if c.get("/").status_code: break
    except httpx.HTTPError: time.sleep(.5)
def hit(nombre, fn):
    try:
        r = fn(); out[nombre] = {"http": r.status_code, "detalle": (r.text[:160])}
        return r
    except Exception as e:
        out[nombre] = {"http": None, "detalle": f"{type(e).__name__}: {e}"[:160]}
h = hit("GET /", lambda: c.get("/"))
hit("GET /health", lambda: c.get("/health"))
up = hit("POST /audio/upload", lambda: c.post("/audio/upload", params={"language": "spanish"}, files={"file": ("hola.wav", open(wav, "rb"), "audio/wav")}))
fid = None
try: fid = up.json()["data"]["file_id"]
except Exception: pass
hit("GET /audio/list", lambda: c.get("/audio/list"))
if fid: hit("GET /audio/{id}", lambda: c.get(f"/audio/{fid}"))
pr = hit("POST /process/es/{id}", lambda: c.post(f"/process/es/{fid}")) if fid else None
hit("POST /process/{id}", lambda: c.post(f"/process/{fid}")) if fid else None
hit("GET /dictionary/levels", lambda: c.get("/dictionary/levels"))
hit("GET /stats", lambda: c.get("/stats"))
pid = None
try: pid = pr.json()["data"]["process_id"]
except Exception: pass
if pid:
    for _ in range(120):
        r = c.get(f"/process/status/{pid}")
        st = r.json().get("data", {}).get("status")
        if st in ("completed", "failed", "error"): break
        time.sleep(1)
    hit("GET /results/{id}", lambda: c.get(f"/results/{pid}"))
print(json.dumps(out, ensure_ascii=False, indent=1))
