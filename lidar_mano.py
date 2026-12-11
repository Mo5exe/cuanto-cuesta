"""Pared tactil con LIDAR Slamtec RPLIDAR (C1, A1, A2...) -> Blender.

El LIDAR se monta al ras de la pared, de modo que su plano de barrido quede a 1-3 cm
de la superficie. Todo lo que cruza ese plano dentro de la zona calibrada cuenta como
"toque" y se manda a Blender por UDP con el mismo formato que la camara web.

Uso:
  python lidar_mano.py                 abre el LIDAR (puerto automatico) y la ventana
  python lidar_mano.py --puerto COM5   fuerza un puerto
  python lidar_mano.py --simular       sin LIDAR: el mouse hace de mano (clic y arrastrar)
  python lidar_mano.py --prueba 8      prueba automatica sin ventana durante 8 segundos

Teclas en la ventana:
  B  aprender el fondo (hacerlo SIN nadie tocando la pared)
  1  esquina superior izquierda   } tocar la pared en esa esquina de la imagen
  2  esquina superior derecha     } y apretar la tecla
  3  esquina inferior izquierda   }
  + / -  acercar o alejar la vista      Q o Esc  salir
"""
import argparse
import json
import math
import os
import socket
import struct
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "pylibs"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

CONFIG = os.path.join(AQUI, "lidar_config.json")
DESTINOS = [("127.0.0.1", 9877), ("127.0.0.1", 9878)]   # Blender y la version web
BINES = 720   # resolucion del fondo: medio grado
DEFECTO = {
    "puerto": "auto",
    "baudios": 460800,          # RPLIDAR C1. Para A1/A2 usar 115200 (o 256000 en A2M7/A3)
    "esquinas": None,           # [[x,y] sup-izq, [x,y] sup-der, [x,y] inf-izq] en mm
    "fondo": None,              # distancia del fondo por cada medio grado (0 = sin dato)
    "margen_fondo_mm": 60,      # cuanto mas cerca que el fondo tiene que estar algo para contar
    "dist_min_mm": 80,
    "dist_max_mm": 6000,
    "separacion_grupo_mm": 90,  # puntos mas lejos que esto son objetos distintos
    "puntos_min": 2,            # puntos minimos para aceptar un toque
    "borde": 0.03,              # tolerancia fuera de la zona (fraccion del ancho/alto)
    "cerca_inicial": 0.45,      # fuerza apenas se toca (0 a 1)
    "t_lleno_s": 1.5,           # segundos tocando hasta llegar a fuerza 1
    "suavizado": 0.5,           # 0 = no se mueve, 1 = sin suavizar
    # --- modo "suelo": LIDAR horizontal, detecta gente que camina ---
    "modo": "suelo",            # "suelo" (gente caminando) o "pared" (pared tactil)
    "frente_grados": None,      # hacia donde esta el publico; None = lo deduce del espacio libre
    "ancho_mm": 4000,           # ancho de la zona donde camina la gente
    "profundidad_mm": 3500,     # hasta que distancia del LIDAR cuenta
    "cerca_mm": 700,            # a esta distancia o menos, fuerza maxima
    "cerca_lejos": 0.2,         # fuerza en el borde lejano de la zona
    "union_persona_mm": 450,    # puntos mas cerca que esto son la misma persona (dos piernas)
    "espejo": False,            # invierte izquierda y derecha
}


def frente_abierto(fondo):
    """Direccion (grados) del espacio mas despejado segun el fondo aprendido."""
    f = np.array(fondo, dtype=float)
    a = np.radians(np.arange(BINES) * (360.0 / BINES))
    return float(np.degrees(np.arctan2((f * np.sin(a)).sum(), (f * np.cos(a)).sum())) % 360)


def ejes_suelo(cfg):
    """Vectores 'hacia el publico' y 'derecha del LIDAR' en mm (x = d*sen(ang), y = d*cos(ang))."""
    g = cfg["frente_grados"] if cfg["frente_grados"] is not None else cfg.get("_frente_auto", 0.0)
    t = math.radians(g)
    return np.array([math.sin(t), math.cos(t)]), np.array([math.cos(t), -math.sin(t)])


# ------------------------------------------------------------------ protocolo
def decodificar(buf):
    """Decodifica mediciones del modo SCAN estandar (5 bytes cada una).

    Devuelve (lista de (inicio_de_vuelta, angulo_grados, distancia_mm), bytes consumidos,
    bytes descartados por estar desalineados).
    """
    out, i, n, malos = [], 0, len(buf), 0
    while i + 5 <= n:
        b0, b1, b2, b3, b4 = buf[i], buf[i + 1], buf[i + 2], buf[i + 3], buf[i + 4]
        s, ns = b0 & 1, (b0 >> 1) & 1
        if s == ns or not (b1 & 1):   # bits de control invalidos: correr un byte
            i += 1
            malos += 1
            continue
        out.append((bool(s), ((b1 >> 1) | (b2 << 7)) / 64.0, (b3 | (b4 << 8)) / 4.0))
        i += 5
    return out, i, malos


def codificar(inicio, angulo, distancia, calidad=40):
    """Inversa de decodificar (se usa para probar el decodificador)."""
    a, d = int(round(angulo * 64)), int(round(distancia * 4))
    b0 = (calidad << 2) | (1 if inicio else 2)
    return bytes([b0 & 0xFF, ((a << 1) & 0xFF) | 1, (a >> 7) & 0xFF, d & 0xFF, (d >> 8) & 0xFF])


class Lidar:
    """RPLIDAR por puerto serie, modo SCAN estandar."""

    def __init__(self, puerto, baudios):
        import serial
        self.ser = serial.Serial(puerto, baudios, timeout=1)
        self.ser.dtr = False          # en los adaptadores de A1/A2, DTR bajo = motor girando
        self.candado = threading.Lock()
        self.vuelta = None
        self.n_vueltas = 0
        self.descartados = 0
        self.activo = False
        self.descripcion = f"{puerto} a {baudios}"

    def _cmd(self, cmd, datos=b""):
        if datos:
            pkt = bytes([0xA5, cmd, len(datos)]) + datos
            chk = 0
            for b in pkt:
                chk ^= b
            pkt += bytes([chk])
        else:
            pkt = bytes([0xA5, cmd])
        self.ser.write(pkt)

    def _respuesta(self, largo, espera=2.0):
        """Busca el descriptor A5 5A y devuelve `largo` bytes de datos (o None)."""
        fin, buf = time.time() + espera, bytearray()
        while time.time() < fin:
            buf += self.ser.read(1)
            k = buf.find(b"\xA5\x5A")
            if k >= 0 and len(buf) >= k + 7:
                return self.ser.read(largo) if largo else b""
        return None

    def info(self):
        self._cmd(0x50)
        d = self._respuesta(20)
        if not d or len(d) < 20:
            return None
        return {"modelo": d[0], "firmware": f"{d[2]}.{d[1]:02d}", "hardware": d[3], "serie": d[4:20].hex().upper()}

    def salud(self):
        self._cmd(0x52)
        d = self._respuesta(3)
        return None if not d or len(d) < 3 else {0: "bien", 1: "advertencia", 2: "error"}.get(d[0], str(d[0]))

    def iniciar(self):
        self._cmd(0x25)                              # STOP
        time.sleep(0.1)
        self.ser.reset_input_buffer()
        datos = {"info": self.info(), "salud": self.salud()}
        self._cmd(0xA8, struct.pack("<H", 600))      # velocidad del motor (C1 y serie S)
        time.sleep(0.6)
        self.ser.reset_input_buffer()
        self._cmd(0x20)                              # SCAN
        if self._respuesta(0) is None:
            raise RuntimeError("El LIDAR no respondio al pedido de barrido. Revisar puerto y baudios.")
        self.activo = True
        threading.Thread(target=self._bucle, daemon=True).start()
        return datos

    def _bucle(self):
        buf, ang, dist = bytearray(), [], []
        while self.activo:
            try:
                buf += self.ser.read(max(1, self.ser.in_waiting))
            except Exception:
                break
            medidas, usados, malos = decodificar(buf)
            del buf[:usados]
            self.descartados += malos
            for inicio, a, d in medidas:
                if inicio and ang:
                    with self.candado:
                        self.vuelta = (np.array(ang), np.array(dist))
                        self.n_vueltas += 1
                    ang, dist = [], []
                if d > 0:
                    ang.append(a)
                    dist.append(d)

    def leer(self):
        with self.candado:
            return self.vuelta, self.n_vueltas

    def cerrar(self):
        self.activo = False
        try:
            self._cmd(0x25)
            self._cmd(0xA8, struct.pack("<H", 0))
            self.ser.dtr = True
            self.ser.close()
        except Exception:
            pass


class Simulador:
    """Hace de LIDAR: un cuarto vacio y, si hay toque, un objeto redondo."""

    descripcion = "SIMULADOR (sin LIDAR)"
    descartados = 0

    def __init__(self):
        self.toque = None          # (x, y) en mm o None
        self.t0 = time.time()

    def iniciar(self):
        return {"info": None, "salud": "simulado"}

    def leer(self):
        ang = np.arange(0, 360, 0.72)
        r = np.radians(ang)
        dx, dy = np.sin(r), np.cos(r)
        with np.errstate(divide="ignore", invalid="ignore"):   # paredes del cuarto
            tx = np.where(dx > 0, 2500 / dx, np.where(dx < 0, -2500 / dx, np.inf))
            ty = np.where(dy > 0, 2600 / dy, np.where(dy < 0, -300 / dy, np.inf))
        dist = np.minimum(tx, ty)
        if self.toque is not None:                              # circulo de 45 mm de radio
            cx, cy = self.toque
            b = dx * cx + dy * cy
            disc = b * b - (cx * cx + cy * cy - 45.0 ** 2)
            ok = (disc > 0) & (b > 0)
            dist = np.where(ok, np.minimum(dist, b - np.sqrt(np.maximum(disc, 0))), dist)
        dist = dist + np.random.normal(0, 3, len(dist))
        return (ang, dist), int((time.time() - self.t0) * 10)

    def cerrar(self):
        pass


def buscar_puerto():
    from serial.tools import list_ports
    puertos = list(list_ports.comports())
    for p in puertos:                                   # CP210x de Silicon Labs: el adaptador de Slamtec
        if p.vid == 0x10C4 or "CP210" in (p.description or ""):
            return p.device, puertos
    usb = [p for p in puertos if p.vid is not None]
    return (usb[0].device if len(usb) == 1 else None), puertos


# ------------------------------------------------------------------ deteccion
def a_xy(ang, dist):
    r = np.radians(ang)
    return np.stack([dist * np.sin(r), dist * np.cos(r)], axis=1)


def es_frente(ang, dist, cfg):
    """True donde la medicion esta claramente delante del fondo aprendido."""
    ok = (dist >= cfg["dist_min_mm"]) & (dist <= cfg["dist_max_mm"])
    if cfg["fondo"]:
        f = np.array(cfg["fondo"], dtype=float)
        f[f <= 0] = np.inf
        f = np.minimum(f, np.minimum(np.roll(f, 1), np.roll(f, -1)))   # tambien los vecinos
        ok &= dist < f[(ang * (BINES / 360.0)).astype(int) % BINES] - cfg["margen_fondo_mm"]
    return ok


def agrupar(xy, cfg):
    """Devuelve una lista de grupos (arrays de indices) de puntos contiguos."""
    if len(xy) == 0:
        return []
    grupos, actual = [], [0]
    for i in range(1, len(xy)):
        if np.hypot(*(xy[i] - xy[i - 1])) <= cfg["separacion_grupo_mm"]:
            actual.append(i)
        else:
            grupos.append(np.array(actual))
            actual = [i]
    grupos.append(np.array(actual))
    if len(grupos) > 1 and np.hypot(*(xy[0] - xy[-1])) <= cfg["separacion_grupo_mm"]:
        grupos[0] = np.concatenate([grupos.pop(), grupos[0]])          # el corte de los 0/360 grados
    return grupos


def a_uv(xy, esquinas):
    si, sd, ii = (np.array(e, dtype=float) for e in esquinas)
    e1, e2 = sd - si, ii - si
    p = xy - si
    return np.stack([p @ e1 / (e1 @ e1), p @ e2 / (e2 @ e2)], axis=1)


def detectar(ang, dist, cfg):
    orden = np.argsort(ang)
    ang, dist = ang[orden], dist[orden]
    xy = a_xy(ang, dist)
    frente = es_frente(ang, dist, cfg)
    res = {"xy": xy, "frente": frente, "en_zona": np.zeros(len(xy), bool), "candidato": None, "toque": None}
    xf = xy[frente]
    grupos = [g for g in agrupar(xf, cfg) if len(g) >= cfg["puntos_min"]]
    if grupos:
        res["candidato"] = xf[max(grupos, key=len)].mean(axis=0)       # para calibrar las esquinas
    if cfg["modo"] == "suelo":
        if len(xf):
            fr, de = ejes_suelo(cfg)
            lat, prof = xf @ de, xf @ fr
            dentro = (np.abs(lat) <= cfg["ancho_mm"] / 2) & (prof > 0) & (prof <= cfg["profundidad_mm"])
            res["en_zona"][np.flatnonzero(frente)[dentro]] = True
            xz = xf[dentro]
            gz = [g for g in agrupar(xz, dict(cfg, separacion_grupo_mm=cfg["union_persona_mm"])) if len(g) >= cfg["puntos_min"]]
            if gz:                                                      # la persona mas cercana al LIDAR
                c = min((xz[g].mean(axis=0) for g in gz), key=lambda p: float(np.hypot(p[0], p[1])))
                u = 0.5 - float(c @ de) / cfg["ancho_mm"]               # visto desde el publico, mirando la pantalla
                if cfg["espejo"]:
                    u = 1.0 - u
                v = 1.0 - float(c @ fr) / cfg["profundidad_mm"]         # cerca del LIDAR = frente del cristal
                res["toque"] = (float(np.clip(u, 0, 1)), float(np.clip(v, 0, 1)), c, float(np.hypot(c[0], c[1])))
        return res
    if cfg["esquinas"] and len(xf):
        uv = a_uv(xf, cfg["esquinas"])
        b = cfg["borde"]
        dentro = (uv[:, 0] >= -b) & (uv[:, 0] <= 1 + b) & (uv[:, 1] >= -b) & (uv[:, 1] <= 1 + b)
        idx = np.flatnonzero(frente)
        res["en_zona"][idx[dentro]] = True
        xz = xf[dentro]
        gz = [g for g in agrupar(xz, cfg) if len(g) >= cfg["puntos_min"]]
        if gz:
            c = xz[max(gz, key=len)].mean(axis=0)
            u, v = a_uv(c[None, :], cfg["esquinas"])[0]
            res["toque"] = (float(np.clip(u, 0, 1)), float(np.clip(v, 0, 1)), c)
    return res


class Seguidor:
    """Suaviza el toque, exige que dure dos barridos y calcula la fuerza segun el tiempo."""

    def __init__(self, cfg):
        self.cfg, self.uv, self.t0, self.vistos, self.perdidos, self.dist = cfg, None, None, 0, 0, 0.0

    def paso(self, toque, ahora):
        if toque is None:
            self.perdidos += 1
            if self.perdidos >= 3:
                self.uv, self.t0, self.vistos = None, None, 0
        else:
            self.perdidos = 0
            self.vistos += 1
            u, v = toque[0], toque[1]
            if self.uv is None:
                self.uv, self.t0 = (u, v), ahora
            else:
                k = self.cfg["suavizado"]
                self.uv = (self.uv[0] + (u - self.uv[0]) * k, self.uv[1] + (v - self.uv[1]) * k)
        if toque is not None and len(toque) > 3:
            self.dist = toque[3]
        suelo = self.cfg["modo"] == "suelo"
        if self.uv is None or self.vistos < 2:
            return {"seen": 0, "modo": "suelo" if suelo else "pantalla"}
        if suelo:                                    # la fuerza depende de cuan cerca esta la persona
            a, b, lejos = self.cfg["cerca_mm"], self.cfg["profundidad_mm"], self.cfg["cerca_lejos"]
            cerca = lejos + (1 - lejos) * min(1.0, max(0.0, 1 - (self.dist - a) / max(b - a, 1)))
            return {"seen": 1, "x": round(self.uv[0], 4), "y": round(self.uv[1], 4), "cerca": round(cerca, 3),
                    "modo": "suelo", "dist_mm": round(self.dist)}
        c0 = self.cfg["cerca_inicial"]
        cerca = c0 + (1 - c0) * min(1.0, (ahora - self.t0) / self.cfg["t_lleno_s"])
        return {"seen": 1, "x": round(self.uv[0], 4), "y": round(self.uv[1], 4), "cerca": round(cerca, 3), "modo": "pantalla"}


# ------------------------------------------------------------------ configuracion
def cargar_cfg():
    cfg = dict(DEFECTO)
    if os.path.exists(CONFIG):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("No se pudo leer lidar_config.json, uso valores por defecto:", e)
    if cfg["fondo"]:
        cfg["_frente_auto"] = frente_abierto(cfg["fondo"])
    return cfg


def guardar_cfg(cfg):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in cfg.items() if not k.startswith("_")}, f, indent=1)


# ------------------------------------------------------------------ ventana
LADO = 760


class Vista:
    def __init__(self):
        self.escala = (LADO / 2) / 3000.0      # px por mm: entran 3 m hacia cada lado
        self.centro = (LADO // 2, LADO // 2)

    def px(self, p):
        return int(self.centro[0] + p[0] * self.escala), int(self.centro[1] - p[1] * self.escala)

    def mm(self, x, y):
        return (x - self.centro[0]) / self.escala, (self.centro[1] - y) / self.escala

    def dibujar(self, res, cfg, msg, estado, aprendiendo):
        im = np.zeros((LADO, LADO, 3), np.uint8)
        for r in range(1000, 7000, 1000):
            cv2.circle(im, self.centro, int(r * self.escala), (40, 40, 40), 1)
            cv2.putText(im, f"{r // 1000} m", (self.centro[0] + 4, self.centro[1] - int(r * self.escala) + 14), 0, 0.4, (70, 70, 70), 1)
        if res is not None:
            for p, f, z in zip(res["xy"], res["frente"], res["en_zona"]):
                cv2.circle(im, self.px(p), 2 if not f else 3, (0, 255, 120) if z else ((255, 255, 255) if f else (90, 90, 90)), -1)
            if res["candidato"] is not None:
                cv2.circle(im, self.px(res["candidato"]), 12, (0, 220, 255), 1)
        suelo = cfg["modo"] == "suelo"
        if suelo:
            fr, de = ejes_suelo(cfg)
            m, p = cfg["ancho_mm"] / 2, cfg["profundidad_mm"]
            quad = np.array([self.px(-de * m), self.px(de * m), self.px(de * m + fr * p), self.px(-de * m + fr * p)], np.int32)
            cv2.polylines(im, [quad], True, (255, 160, 60), 2)
            cv2.circle(im, self.centro, int(cfg["cerca_mm"] * self.escala), (255, 160, 60), 1)
            cv2.putText(im, "PUBLICO", self.px(fr * (p + 250) - de * 300), 0, 0.6, (255, 160, 60), 2)
        elif cfg["esquinas"]:
            si, sd, ii = (np.array(e, dtype=float) for e in cfg["esquinas"])
            quad = np.array([self.px(si), self.px(sd), self.px(sd + ii - si), self.px(ii)], np.int32)
            cv2.polylines(im, [quad], True, (255, 160, 60), 2)
            for nombre, p in (("1", si), ("2", sd), ("3", ii)):
                cv2.putText(im, nombre, self.px(p), 0, 0.7, (255, 160, 60), 2)
        if res is not None and res["toque"] is not None:
            cv2.circle(im, self.px(res["toque"][2]), 16, (200, 80, 255), 3)
        cv2.circle(im, self.centro, 6, (60, 60, 255), -1)
        cv2.putText(im, "LIDAR", (self.centro[0] + 10, self.centro[1] + 5), 0, 0.45, (60, 60, 255), 1)
        if suelo:
            toque = (f"PERSONA a {msg.get('dist_mm', 0) / 1000:.1f} m  x={msg['x']:.2f}  fuerza={msg['cerca']:.2f}" if msg.get("seen") else "nadie en la zona")
            lineas = [estado, "MODO SUELO (gente caminando) - " + toque,
                      "fondo: " + ("aprendido" if cfg["fondo"] else "FALTA (tecla B, sin nadie en la zona)"),
                      f"zona: {cfg['ancho_mm'] / 1000:.1f} m de ancho x {cfg['profundidad_mm'] / 1000:.1f} m | espejo: {'si' if cfg['espejo'] else 'no'}",
                      "B fondo | F pararse al fondo y al centro de la zona | E espejo | M modo pared | + - zoom | Q salir"]
        else:
            toque = f"TOQUE x={msg['x']:.2f} y={msg['y']:.2f} fuerza={msg['cerca']:.2f}" if msg.get("seen") else "sin toque"
            lineas = [estado, "MODO PARED - " + toque,
                      "fondo: " + ("aprendido" if cfg["fondo"] else "FALTA (tecla B, sin tocar la pared)"),
                      "zona: " + ("calibrada" if cfg["esquinas"] else "FALTA (teclas 1, 2, 3 tocando cada esquina)"),
                      "B fondo | 1 sup-izq  2 sup-der  3 inf-izq | M modo suelo | + - zoom | Q salir"]
        if aprendiendo:
            lineas.insert(0, "APRENDIENDO FONDO... no tocar la pared")
        for i, t in enumerate(lineas):
            cv2.putText(im, t, (10, 22 + i * 22), 0, 0.55, (0, 0, 0), 4)
            cv2.putText(im, t, (10, 22 + i * 22), 0, 0.55, (230, 230, 230), 1)
        return im


# ------------------------------------------------------------------ programa
def aprender_fondo(muestras):
    fondo = np.zeros(BINES)
    for ang, dist in muestras:
        b = (ang * (BINES / 360.0)).astype(int) % BINES
        for i, d in zip(b, dist):
            if d > 0 and (fondo[i] == 0 or d < fondo[i]):
                fondo[i] = d
    return [round(float(x), 1) for x in fondo]


def main():
    ap = argparse.ArgumentParser(description="Pared tactil con LIDAR Slamtec -> Blender")
    ap.add_argument("--puerto")
    ap.add_argument("--baudios", type=int)
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--prueba", type=float, metavar="SEG", help="prueba automatica sin ventana (usa el simulador)")
    args = ap.parse_args()

    cfg = cargar_cfg()
    if args.baudios:
        cfg["baudios"] = args.baudios
    prueba = args.prueba is not None

    if args.simular or prueba:
        lidar = Simulador()
    else:
        puerto = args.puerto or (None if cfg["puerto"] == "auto" else cfg["puerto"])
        if not puerto:
            puerto, lista = buscar_puerto()
            if not puerto:
                print("No encontre el LIDAR. Puertos disponibles:")
                for p in lista:
                    print("  ", p.device, "-", p.description)
                print("Conectar el LIDAR por USB, o indicar el puerto:  --puerto COM5")
                print("Para probar sin LIDAR:  --simular")
                return 1
        lidar = Lidar(puerto, cfg["baudios"])
    try:
        datos = lidar.iniciar()
    except Exception as e:
        print("No se pudo iniciar el LIDAR:", e)
        lidar.cerrar()
        return 1
    print("LIDAR:", lidar.descripcion, "|", datos)

    if prueba:   # zona y fondo de prueba, sin tocar el archivo de configuracion
        cfg = dict(cfg, esquinas=[[-1000, 1300], [1000, 1300], [-1000, 100]], fondo=None, modo="pared")
        cfg["fondo"] = aprender_fondo([lidar.leer()[0] for _ in range(5)])

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    seguidor, vista = Seguidor(cfg), Vista()
    muestras_fondo, fin_fondo = [], 0.0
    ultima, t_hz, n_hz, hz, res, msg = -1, time.time(), 0, 0.0, None, {"seen": 0, "modo": "pantalla"}
    inicio, registro = time.time(), []
    if not prueba:
        nombre = "LIDAR -> Blender (Q para salir)"
        cv2.namedWindow(nombre)
        if isinstance(lidar, Simulador):
            def raton(ev, x, y, flags, _):
                if ev == cv2.EVENT_LBUTTONUP:
                    lidar.toque = None
                elif ev == cv2.EVENT_LBUTTONDOWN or (ev == cv2.EVENT_MOUSEMOVE and flags & cv2.EVENT_FLAG_LBUTTON):
                    lidar.toque = vista.mm(x, y)
            cv2.setMouseCallback(nombre, raton)

    while True:
        ahora = time.time()
        if prueba:
            t = ahora - inicio
            lidar.toque = (300.0, 900.0) if 1.0 < t < args.prueba - 1.0 else None
            if t > args.prueba:
                break
        vuelta, n = lidar.leer()
        if vuelta is not None and n != ultima:
            ultima = n
            n_hz += 1
            if ahora < fin_fondo:
                muestras_fondo.append(vuelta)
            elif muestras_fondo:
                cfg["fondo"] = aprender_fondo(muestras_fondo)
                cfg["_frente_auto"] = frente_abierto(cfg["fondo"])
                muestras_fondo = []
                guardar_cfg(cfg)
            res = detectar(vuelta[0], vuelta[1], cfg)
            msg = seguidor.paso(res["toque"], ahora)
            if prueba and msg.get("seen"):
                registro.append((msg["x"], msg["y"], msg["cerca"]))
        if ahora - t_hz >= 1.0:
            hz, n_hz, t_hz = n_hz / (ahora - t_hz), 0, ahora
        for destino in DESTINOS:
            sock.sendto(json.dumps(msg).encode(), destino)

        if prueba:
            time.sleep(1 / 30)
            continue
        estado = f"{lidar.descripcion} | {hz:.0f} vueltas/s | {0 if res is None else len(res['xy'])} puntos"
        cv2.imshow(nombre, vista.dibujar(res, cfg, msg, estado, ahora < fin_fondo))
        k = cv2.waitKey(30) & 0xFF
        if k in (ord("q"), ord("Q"), 27):
            break
        if k in (ord("b"), ord("B")):
            muestras_fondo, fin_fondo = [], ahora + 2.0
        if k in (ord("1"), ord("2"), ord("3")) and res is not None and res["candidato"] is not None:
            esq = cfg["esquinas"] or [[-500.0, 1000.0], [500.0, 1000.0], [-500.0, 300.0]]
            esq[k - ord("1")] = [round(float(res["candidato"][0]), 1), round(float(res["candidato"][1]), 1)]
            cfg["esquinas"] = esq
            guardar_cfg(cfg)
        if k in (ord("m"), ord("M")):
            cfg["modo"] = "pared" if cfg["modo"] == "suelo" else "suelo"
            guardar_cfg(cfg)
        if k in (ord("e"), ord("E")):
            cfg["espejo"] = not cfg["espejo"]
            guardar_cfg(cfg)
        if k in (ord("f"), ord("F")) and res is not None and res["candidato"] is not None:
            c = res["candidato"]                       # la persona marca el centro y el fondo de la zona
            cfg["frente_grados"] = round(math.degrees(math.atan2(c[0], c[1])) % 360, 1)
            cfg["profundidad_mm"] = int(max(1000, math.hypot(c[0], c[1]) + 200))
            guardar_cfg(cfg)
        if k in (ord("+"), ord("=")):
            vista.escala *= 1.25
        if k in (ord("-"), ord("_")):
            vista.escala /= 1.25

    lidar.cerrar()
    for destino in DESTINOS:
        sock.sendto(json.dumps({"seen": 0, "modo": "pantalla"}).encode(), destino)
    cv2.destroyAllWindows()
    if prueba:
        if registro:
            a = np.array(registro)
            print(f"PRUEBA OK: {len(a)} toques | x medio {a[:, 0].mean():.3f} (esperado 0.650) | "
                  f"y medio {a[:, 1].mean():.3f} (esperado 0.333) | fuerza {a[:, 2].min():.2f} -> {a[:, 2].max():.2f}")
        else:
            print("PRUEBA FALLO: no se detecto ningun toque")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
