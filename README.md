# dm-motion

Motor local determinista de motion graphics con cámara continua (*one-take*) para shorts verticales 9:16 (`1080x1920`, `30/60 fps`), diseñado para **Desmenuzando Mitos**. 100% código propio bajo licencia MIT, sin marcas de agua ni dependencias en la nube.

## Arquitectura

- `engine/web/motion.js`: runtime determinista puro en JavaScript (`window.Motion`) con físicas resorte-amortiguador analíticas, `CameraRig` 2.5D continuo, *parallax*, trazado SVG (`drawPath`), contadores, `CaptionOverlay` palabra por palabra y `defineScene()`.
- `engine/web/themes/dm-lab.css` **(tema principal — Industrial Lab)**: grafito mate `#111214`, blanco hueso `#F3F2EE`, naranja ingeniería `#FF5420`, grano fino de película, tipografía industrial (`Bahnschrift` / `Oswald` + `Consolas`), lienzo abierto técnico y subtítulos flotantes sin caja pesada. *(Se conserva `engine/web/themes/dm.css` como tema alternativo).*
- `engine/render.py`: renderizador determinista cuadro por cuadro vía Playwright (Microsoft Edge / Chromium headless) + servidor HTTP local + *shutter motion blur* adaptativo + composición transparente sobre video real (`--bg-video`, `--bg-fallback-color`) para ganchos híbridos 0–5 s.
- `engine/audio.py`: sintetizador procedimental de SFX (`whoosh`, `pop`, `tick`, `chime`, `sub_hit`) y mezclador FFmpeg estéreo `48 kHz` con `alimiter=limit=0.93:level=disabled` preservando la locución a `1.00x`.
- `engine/inspect_video.py`: auditoría de continuidad y dirección de fotografía (tiras densas de cuadros, hoja de zonas seguras TikTok/Reels/Shorts, detección automática de cortes bruscos, tramos estáticos y cuadros negros).
- `templates/dm_lab_9x16/`: plantilla principal 9:16 híbrida (gancho real + gráficas de ingeniería + veredicto editorial + `sfx.json`). *(Demo previo disponible en `templates/dm_short_9x16/`).*

## Requisitos en Windows

Ejecutar con el Python local configurado (no usar `python` a secas si apunta al alias de WindowsApps):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe -m pip install -r requirements.txt
```

## Uso rápido

Renderizar un borrador rápido (`540x960 @ 15 fps`):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_lab_9x16/scene.html --out output/draft.mp4 --sfx-json templates/dm_lab_9x16/sfx.json --draft
```

Renderizar en calidad final híbrida (clip real en gancho + transición a grafito mate con *motion blur*):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_lab_9x16/scene.html --out output/demo_dm_lab_9x16.mp4 --bg-video hook_real.mp4 --bg-start 1.0 --bg-end 2.55 --bg-fade 0.55 --bg-fallback-color "#111214" --sfx-json templates/dm_lab_9x16/sfx.json --shutter-samples 5 --shutter-angle 105
```

Renderizar una escena externa de episodio (cargando subtítulos Whisper, voz, SFX, clip real y portada sin subtítulos):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py ..\..\Desmenuzando` Mitos\02_Videos\mi-episodio\04_proyecto\scene.html --out ..\..\Desmenuzando` Mitos\02_Videos\mi-episodio\05_exportados\DM_tema_FINAL_9x16.mp4 --audio voz.wav --captions tiempos_por_palabra.json --sfx-json sfx.json --bg-video hook_real.mp4 --bg-start 0 --bg-end 3.5 --cover-at 0.5 --cover-out DM_tema_portada.jpg --shutter-samples 5 --shutter-angle 105
```

Exportar fotogramas clave sueltos sin renderizar video:

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_lab_9x16/scene.html --stills 0.60,3.60,6.20 --stills-dir output/stills
```

Ejecutar inspección de director y continuidad:

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/inspect_video.py output/demo_dm_lab_9x16.mp4 --out-dir output/_inspect_lab --fps 10 --seg 4
```
