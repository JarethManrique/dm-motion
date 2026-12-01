# dm-motion — Reglas del proyecto

## 1. Entorno Python y FFmpeg
- Usar siempre `C:\Users\Jareth\AppData\Local\Python\bin\python.exe` (nunca `python` a secas en Windows).
- Usar siempre `imageio_ffmpeg.get_ffmpeg_exe()` dentro de scripts Python; no asumir `ffmpeg` global en `PATH`.
- Renderizado determinista 100 % local y sin copiar código con licencia no comercial.

## 2. Identidad visual principal (*Industrial Lab*)
- Tema estándar: `engine/web/themes/dm-lab.css` y plantilla base `templates/dm_lab_9x16/`.
- Paleta fija: grafito mate `#111214`, blanco hueso `#F3F2EE`, naranja ingeniería `#FF5420` como único acento protagonista (`#D94B43` solo en `MITO ✗` tachado y `#34C77B` en `REALIDAD ✓`). Cero azul neón, cero *glow* difuso y cero tarjetas redondeadas repetitivas.
- Toda escena HTML debe registrar `Motion.defineScene({ duration, width, height, render(t) })` como función pura del tiempo `t`.

## 3. Zonas seguras y audio (Desmenuzando Mitos)
- Resolución estándar: `1080x1920`, `30 fps`.
- Contenido clave dentro de `y: 240..1680`.
- Evitar columna derecha de botones (`x: 930..1079, y: 900..1650`).
- Subtítulos flotantes palabra por palabra dentro de `y: 1405..1565` y `x: 64..910`.
- Audio final siempre en estéreo (`2` canales), `48000 Hz`, locución a `1.00x` y `alimiter=limit=0.93:level=disabled`.

## 4. Puerta obligatoria de dirección antes de entregar
- Ejecutar `engine/inspect_video.py` sobre cualquier video o prueba antes de darlo por terminado.
- Revisar visualmente `safe_zones.jpg` y las tiras `tira_*.jpg`, además de `audit.json` (`hard_cuts == 0`, `static_spans == 0`, `blank_frames == 0`).
