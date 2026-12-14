<img src="imagenes/icono.png" width="96" align="right" alt="">

# ¿Cuánto cuesta?

**Mónica Jacobo, 2026.** Instalación interactiva para proyectar en pared.

![¿Cuánto cuesta? — racimo de cristales de sal sobre el espejo de agua del salar](imagenes/portada.jpg)

Un racimo de cristales de sal flota sobre el espejo de agua de un salar, bajo un cielo de atardecer. Cuando una persona se acerca, o apoya la mano en la pared, el racimo responde: sale una onda desde ese punto, los cristales se abren en espiral, cada uno a su ritmo, tiemblan un rato y vuelven despacio. El agua se agita y aparece una voz. La versión está pensada para **una persona a la vez**.

## Qué hace falta

- Windows con Python 3.10 o más nuevo (`python` en el PATH).
- Chrome o Edge actualizado (la obra usa WebGL2).
- Un proyector.
- Una de estas dos entradas:
  - un **LIDAR** Slamtec RPLIDAR (C1, A1, A2…) por USB, o
  - una **cámara web**.

Instalar las librerías una sola vez: doble clic en `instalar_librerias.bat`, o en una terminal:

```
pip install -r requirements.txt
```

## Cómo se usa

| Para | Hacer doble clic en |
|---|---|
| Proyectar con LIDAR | `iniciar_lidar.bat` |
| Probar sin LIDAR (una persona simulada) | `iniciar_lidar.bat --simular` |
| Proyectar con cámara web | `iniciar_camara.bat` |
| Exponer **sin marcas** con LIDAR (sin esquinas, sin círculo amarillo, sin barra de estado) | `iniciar_lidar_sin_marcas.bat` |
| Exponer **sin marcas** con cámara web | `iniciar_camara_sin_marcas.bat` |

Llevar la ventana de la obra a la pantalla del proyector y apretar **F** para pantalla completa.

La versión **sin marcas** (`web/cuanto_cuesta_sin_marcas.html`) es para exponer: calibrar antes con la versión común y después abrir la sin marcas. El estado del sensor y el lugar donde ve la mano se muestran en una **ventana negra aparte** (`web/estado.html`), que se puede dejar detrás de la obra o en otra pantalla.

### Calibrar el LIDAR

La pantalla de calibración se abre sola en `http://localhost:8767`. Allí se elige el modo:

- **pared**: la persona toca la pared proyectada;
- **suelo**: la persona camina frente a la proyección.

En la obra, la tecla **S** muestra las ayudas para calibrar: las esquinas 1, 2 y 3 (donde apoyar la mano) y un círculo amarillo donde el LIDAR ve la mano. La calibración se guarda en `lidar_config.json`.

### Teclas de la obra

| Tecla | Qué hace |
|---|---|
| F | pantalla completa |
| S | ayudas para calibrar el LIDAR |
| H | datos (cuadros por segundo, entrada, fuerza) |
| G | girar el racimo |
| M | silencio |

## Cómo está hecha

- Los cristales se modelaron en **Blender** con Geometry Nodes y se exportaron a `web/sal.bin`.
- La imagen se dibuja en el navegador con **WebGL2** y shaders GLSL propios: cielo, espejo de agua con reflejo y cristales translúcidos.
- `servidor_web.py` sirve la obra en `http://localhost:8775` y le pasa lo que detectan los sensores.
- `lidar_app.py` y `lidar_mano.py` leen el LIDAR y detectan a la persona o el toque en la pared.
- `camara_mano.py` detecta la mano con **MediaPipe** (`hand_landmarker.task`).
- Todo funciona sin internet.

## Archivos

```
web/salar.html        la obra (con las ayudas para calibrar, tecla S)
web/cuanto_cuesta_sin_marcas.html  la obra sin marcas, para exponer
web/estado.html       ventana aparte con el estado del sensor
imagenes/             ícono y portada
web/calibrar.html     pantalla de calibración del LIDAR
web/sal.bin, sal.json los cristales
sonido/               fondo musical y voz
servidor_web.py       servidor local
lidar_app.py          LIDAR con calibración
lidar_mano.py         detección con LIDAR
camara_mano.py        detección con cámara web
hand_landmarker.task  modelo de MediaPipe para la mano (Google, licencia Apache 2.0)
```

---

*English:* "What does it cost?" is an interactive wall-projection installation by Mónica Jacobo (2026). A cluster of salt crystals floats over a salt flat; when a person comes close or touches the wall, the crystals open in a spiral and slowly settle back. It works with a Slamtec RPLIDAR or a webcam, runs offline in Chrome or Edge, and is meant for one person at a time. Install with `pip install -r requirements.txt` and run `iniciar_lidar.bat` (or `iniciar_lidar.bat --simular` to try it without a sensor).
