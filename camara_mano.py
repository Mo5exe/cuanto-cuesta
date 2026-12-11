"""Detecta una mano con la camara web y manda su posicion a Blender por UDP.

Uso:  python camara_mano.py [--camara 0] [--test]
Salir: tecla Q o ESC en la ventana de la camara.
"""
import argparse
import json
import math
import os
import socket
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "pylibs"))

import cv2  # noqa: E402
import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402

MODELO = os.path.join(AQUI, "hand_landmarker.task")
DESTINOS = [("127.0.0.1", 9877), ("127.0.0.1", 9878)]   # Blender y la version web
# True = imagen como en un espejo; False = imagen tal como la ve la camara
ESPEJO = False
# Tamano de la mano en la imagen: lejos ~0.10, muy cerca ~0.45
TAM_LEJOS, TAM_CERCA = 0.10, 0.45
UNIONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
           (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camara", type=int, default=0)
    ap.add_argument("--test", action="store_true", help="procesa unos fotogramas sin ventana y sale")
    args = ap.parse_args()

    cap = cv2.VideoCapture(args.camara, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        print("No se pudo abrir la camara", args.camara)
        return 1

    opciones = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=MODELO),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
    )
    detector = vision.HandLandmarker.create_from_options(opciones)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    inicio = time.time()
    n = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            print("La camara no entrega imagen")
            break
        if ESPEJO:
            frame = cv2.flip(frame, 1)
        alto, ancho = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        res = detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb),
                                        int((time.time() - inicio) * 1000))
        msg = {"seen": 0}
        if res.hand_landmarks:
            lm = res.hand_landmarks[0]
            palma = [lm[i] for i in (0, 5, 9, 13, 17)]
            x = sum(p.x for p in palma) / 5
            y = sum(p.y for p in palma) / 5
            tam = math.hypot((lm[9].x - lm[0].x) * ancho, (lm[9].y - lm[0].y) * alto) / alto
            cerca = min(1.0, max(0.0, (tam - TAM_LEJOS) / (TAM_CERCA - TAM_LEJOS)))
            msg = {"seen": 1, "x": round(x, 4), "y": round(y, 4), "cerca": round(cerca, 4)}
            if not args.test:
                pts = [(int(p.x * ancho), int(p.y * alto)) for p in lm]
                for a, b in UNIONES:
                    cv2.line(frame, pts[a], pts[b], (255, 120, 220), 2)
                for p in pts:
                    cv2.circle(frame, p, 3, (255, 255, 255), -1)
                cv2.putText(frame, f"cerca {cerca:.2f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        for destino in DESTINOS:
            sock.sendto(json.dumps(msg).encode(), destino)
        n += 1

        if args.test:
            if n >= 30:
                print("TEST OK", n, "fotogramas", f"{ancho}x{alto}", "ultimo:", msg)
                break
            continue
        cv2.imshow("Mano -> Blender (Q para salir)", frame)
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            break

    cap.release()
    cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
