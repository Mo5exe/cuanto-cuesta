"""Servidor local de la version web de la sal / litio. No usa internet.

- Sirve la pagina (carpeta web/) y los sonidos (carpeta sonido/) en http://localhost:8775
- Escucha por UDP (puerto 9878) lo que mandan camara_mano.py o lidar_mano.py
  y se lo pasa a la pagina en /estado

Uso:  python servidor_web.py [--puerto 8765]
"""
import argparse
import json
import os
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(AQUI, "web")
SONIDO = os.path.join(AQUI, "sonido")
PUERTO_UDP = 9878
estado = {"msg": {"seen": 0}, "t": 0.0, "paquetes": 0, "silencio": False}


def escuchar_udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", PUERTO_UDP))
    while True:
        try:
            estado["msg"] = json.loads(s.recv(2048).decode())
            estado["t"] = time.time()
            estado["paquetes"] += 1
        except Exception:
            pass


class Manejador(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def translate_path(self, path):
        limpio = path.split("?", 1)[0]
        if limpio.startswith("/sonido/"):
            return os.path.join(SONIDO, os.path.basename(limpio))
        return super().translate_path(path)

    def do_GET(self):
        ruta, _, consulta = self.path.partition("?")
        if ruta == "/control":                          # p. ej. /control?silencio=1  o  /control?silencio=0
            for par in consulta.split("&"):
                clave, _, valor = par.partition("=")
                if clave == "silencio":
                    estado["silencio"] = valor not in ("0", "", "no")
            ruta = "/estado"
        if ruta == "/estado":
            vivo = time.time() - estado["t"] < 1.0      # sin datos recientes = nadie tocando
            cuerpo = json.dumps(dict(estado["msg"] if vivo else {"seen": 0}, sensor=vivo, silencio=estado["silencio"])).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--puerto", type=int, default=8775)
    args = ap.parse_args()
    threading.Thread(target=escuchar_udp, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", args.puerto), Manejador)
    print(f"Sal web en  http://localhost:{args.puerto}   (Ctrl+C para cerrar)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
