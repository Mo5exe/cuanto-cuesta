"""LIDAR con interfaz de calibracion en el navegador.

Lee el RPLIDAR, detecta personas (modo suelo) o toques (modo pared), manda el resultado
a Blender y a la obra del salar (web/salar.html), y sirve la pantalla de calibracion en
http://localhost:8767   (copia del LIDAR del coral para el salar: la del coral usa 8766)

Uso:
  python lidar_app.py                  abre el LIDAR y la pantalla de calibracion
  python lidar_app.py --simular        sin LIDAR (cuarto vacio con una persona que camina)
  python lidar_app.py --sin-navegador  no abre la pagina sola (para dejarlo andando en una muestra)
  python lidar_app.py --red            permite abrir la calibracion desde otro equipo de la misma red
"""
import argparse
import json
import math
import os
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import lidar_mano as L  # noqa: E402  (deteccion, protocolo y configuracion)

np = L.np
PAGINA = os.path.join(AQUI, "web", "calibrar.html")
candado = threading.Lock()
comp = {"snap": {}, "fondo_t": None, "captura": None, "evento": {"n": 0, "tipo": "", "ok": True}, "datos": None}

# claves que la pagina puede cambiar, con su conversion y limites
EDITABLES = {
    "modo": lambda v: v if v in ("suelo", "pared") else None,
    "espejo": bool,
    "frente_grados": lambda v: float(v) % 360,
    "ancho_mm": lambda v: int(min(12000, max(500, float(v)))),
    "profundidad_mm": lambda v: int(min(10000, max(600, float(v)))),
    "cerca_mm": lambda v: int(min(5000, max(150, float(v)))),
    "esquinas": lambda v: [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in v] if len(v) == 3 else None,
}


def instantanea(res, cfg, msg, lidar, hz, ahora):
    pts = []
    if res is not None:
        marca = res["frente"].astype(int) + res["en_zona"].astype(int)      # 0 fondo, 1 delante, 2 en zona
        pts = np.column_stack([np.round(res["xy"]).astype(int), marca]).tolist()
    vista = {k: v for k, v in cfg.items() if k != "fondo" and not k.startswith("_")}
    vista["fondo_ok"] = bool(cfg["fondo"])
    vista["frente_efectivo"] = cfg["frente_grados"] if cfg["frente_grados"] is not None else round(cfg.get("_frente_auto", 0.0), 1)
    cap = comp["captura"]
    return {
        "puntos": pts,
        "candidato": None if res is None or res["candidato"] is None else [round(float(v)) for v in res["candidato"]],
        "toque": None if res is None or res["toque"] is None else [round(float(v)) for v in res["toque"][2]],
        "msg": msg,
        "lidar": {"descripcion": lidar.descripcion, "vueltas_s": round(hz, 1), "puntos": len(pts),
                  "datos": comp["datos"], "simulado": isinstance(lidar, L.Simulador)},
        "cfg": vista,
        "cuenta": {"fondo": None if comp["fondo_t"] is None else max(0.0, round(comp["fondo_t"] - ahora, 1)),
                   "aprendiendo": comp.get("aprendiendo", False),
                   "captura": None if cap is None else {"que": cap["que"], "seg": max(0.0, round(cap["t"] - ahora, 1))}},
        "evento": dict(comp["evento"]),
    }


def crear_servidor(cfg, puerto, red):
    class Manejador(BaseHTTPRequestHandler):
        def _json(self, obj, codigo=200):
            cuerpo = json.dumps(obj).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            ruta = self.path.split("?", 1)[0]
            if ruta == "/api/estado":
                with candado:
                    return self._json(comp["snap"])
            if ruta in ("/", "/calibrar", "/calibrar.html"):
                with open(PAGINA, "rb") as f:
                    cuerpo = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            self._json({"error": "no existe"}, 404)

        def do_POST(self):
            ruta = self.path.split("?", 1)[0]
            try:
                datos = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
            except Exception:
                return self._json({"error": "datos invalidos"}, 400)
            ahora = time.time()
            with candado:
                if ruta == "/api/config":
                    cambiados = []
                    for k, v in datos.items():
                        if k in EDITABLES:
                            try:
                                nuevo = EDITABLES[k](v)
                            except Exception:
                                nuevo = None
                            if nuevo is not None:
                                cfg[k] = nuevo
                                cambiados.append(k)
                    if cambiados:
                        L.guardar_cfg(cfg)
                    return self._json({"ok": True, "cambiados": cambiados})
                if ruta == "/api/fondo":
                    comp["fondo_t"] = ahora + min(30.0, max(0.0, float(datos.get("espera", 5))))
                    return self._json({"ok": True})
                if ruta == "/api/capturar" and datos.get("que") in ("frente", "esq1", "esq2", "esq3"):
                    comp["captura"] = {"que": datos["que"], "t": ahora + min(30.0, max(0.0, float(datos.get("espera", 5))))}
                    return self._json({"ok": True})
                if ruta == "/api/cancelar":
                    comp["fondo_t"], comp["captura"] = None, None
                    return self._json({"ok": True})
            self._json({"error": "no existe"}, 404)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("0.0.0.0" if red else "127.0.0.1", puerto), Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def capturar(que, res, cfg):
    """Usa lo que el LIDAR tiene delante ahora para fijar el frente o una esquina."""
    if res is None or res["candidato"] is None:
        return False
    c = res["candidato"]
    if que == "frente":
        cfg["frente_grados"] = round(math.degrees(math.atan2(c[0], c[1])) % 360, 1)
        cfg["profundidad_mm"] = int(max(1000, math.hypot(c[0], c[1]) + 200))
    else:
        esq = cfg["esquinas"] or [[-500.0, 1000.0], [500.0, 1000.0], [-500.0, 300.0]]
        esq[int(que[-1]) - 1] = [round(float(c[0]), 1), round(float(c[1]), 1)]
        cfg["esquinas"] = esq
    L.guardar_cfg(cfg)
    return True


def main():
    ap = argparse.ArgumentParser(description="LIDAR Slamtec con calibracion en el navegador")
    ap.add_argument("--puerto")
    ap.add_argument("--baudios", type=int)
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--sin-navegador", action="store_true")
    ap.add_argument("--puerto-web", type=int, default=8767)
    ap.add_argument("--red", action="store_true", help="aceptar conexiones de otros equipos de la red local")
    ap.add_argument("--segundos", type=float, help="cerrar solo despues de tantos segundos (para pruebas)")
    ap.add_argument("--config", help="usar otro archivo de configuracion (para pruebas o varios montajes)")
    args = ap.parse_args()

    if args.config:
        L.CONFIG = os.path.abspath(args.config)
    cfg = L.cargar_cfg()
    if args.baudios:
        cfg["baudios"] = args.baudios
    if args.simular:
        lidar = L.Simulador()
    else:
        puerto = args.puerto or (None if cfg["puerto"] == "auto" else cfg["puerto"])
        encontrado, lista = L.buscar_puerto()
        if not puerto or puerto not in [p.device for p in lista]:
            puerto = encontrado
        if not puerto:
            print("No encontre el LIDAR. Puertos disponibles:")
            for p in lista:
                print("  ", p.device, "-", p.description)
            print("Conectarlo por USB, indicar el puerto con --puerto COM5, o probar con --simular")
            return 1
        lidar = L.Lidar(puerto, cfg["baudios"])
    try:
        comp["datos"] = lidar.iniciar()
    except Exception as e:
        print("No se pudo iniciar el LIDAR:", e)
        lidar.cerrar()
        return 1

    try:
        crear_servidor(cfg, args.puerto_web, args.red)
    except OSError as e:
        print("No se pudo abrir la pantalla de calibracion en el puerto", args.puerto_web, "-", e)
        lidar.cerrar()
        return 1
    url = f"http://localhost:{args.puerto_web}"
    print("LIDAR:", lidar.descripcion, "|", comp["datos"])
    print("Calibracion en ", url, "  (Ctrl+C para cerrar)")
    if not args.sin_navegador:
        webbrowser.open(url)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    seguidor = L.Seguidor(cfg)
    muestras, fin_fondo = [], 0.0
    ultima, t_hz, n_hz, hz, res = -1, time.time(), 0, 0.0, None
    msg = {"seen": 0, "modo": cfg["modo"]}
    inicio = time.time()
    try:
        while True:
            ahora = time.time()
            if args.segundos and ahora - inicio > args.segundos:
                break
            if isinstance(lidar, L.Simulador):        # una persona que camina en ocho frente al LIDAR
                t = ahora - inicio
                lidar.toque = (1200 * math.sin(t * 0.5), 1300 + 700 * math.sin(t * 0.9)) if (t % 30) < 22 else None
            with candado:
                if comp["fondo_t"] is not None and ahora >= comp["fondo_t"]:
                    comp["fondo_t"], muestras, fin_fondo = None, [], ahora + 2.0
                comp["aprendiendo"] = ahora < fin_fondo
                cap = comp["captura"]
                if cap is not None and ahora >= cap["t"]:
                    ok = capturar(cap["que"], res, cfg)
                    comp["captura"] = None
                    comp["evento"] = {"n": comp["evento"]["n"] + 1, "tipo": cap["que"], "ok": ok}
            vuelta, n = lidar.leer()
            if vuelta is not None and n != ultima:
                ultima = n
                n_hz += 1
                if ahora < fin_fondo:
                    muestras.append(vuelta)
                elif muestras:
                    with candado:
                        cfg["fondo"] = L.aprender_fondo(muestras)
                        cfg["_frente_auto"] = L.frente_abierto(cfg["fondo"])
                        L.guardar_cfg(cfg)
                        comp["evento"] = {"n": comp["evento"]["n"] + 1, "tipo": "fondo", "ok": True}
                    muestras = []
                with candado:
                    res = L.detectar(vuelta[0], vuelta[1], cfg)
                    msg = seguidor.paso(res["toque"], ahora)
            if ahora - t_hz >= 1.0:
                hz, n_hz, t_hz = n_hz / (ahora - t_hz), 0, ahora
            snap = instantanea(res, cfg, msg, lidar, hz, ahora)
            with candado:
                comp["snap"] = snap
            datos = json.dumps(msg).encode()
            for destino in L.DESTINOS:
                sock.sendto(datos, destino)
            time.sleep(1 / 30)
    except KeyboardInterrupt:
        pass
    lidar.cerrar()
    for destino in L.DESTINOS:
        sock.sendto(json.dumps({"seen": 0, "modo": cfg["modo"]}).encode(), destino)
    return 0


if __name__ == "__main__":
    sys.exit(main())
