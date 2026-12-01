# dm-motion

Motor local determinista de motion graphics con cámara continua (*one-take*) para shorts verticales 9:16 (`1080x1920`, `30/60 fps`), diseñado para **Desmenuzando Mitos**. 100% código propio bajo licencia MIT, sin marcas de agua ni dependencias en la nube.

## Arquitectura

- `engine/web/motion.js`: runtime determinista puro en JavaScript (`window.Motion`) con físicas resorte-amortiguador analíticas, `CameraRig` 2.5D continuo, parallax, trazado SVG (`drawPath`), contadores, `CaptionOverlay` palabra por palabra y `defineScene()`.
- `engine/web/themes/dm.css`: identidad visual de Desmenuzando Mitos (`Oswald`, `Kalam`, paleta circuito azul marino, amarillo `#F5C428`, tarjetas y zonas seguras).
- `engine/render.py`: renderizador determinista cuadro por cuadro vía Playwright (Microsoft Edge / Chromium headless) + servidor HTTP local + *shutter motion blur* multi-subcuadro + composición opcional sobre video real (`--bg-video`) para ganchos híbridos 0–5 s.
- `engine/audio.py`: sintetizador procedimental de SFX (`whoosh`, `pop`, `tick`, `chime`, `sub_hit`) y mezclador FFmpeg estéreo `48 kHz` con limitador seguro (`level=disabled`) preservando la locución a `1.00x`.
- `engine/inspect_video.py`: auditoría de continuidad y dirección de fotografía (tiras densas de cuadros, hoja de zonas seguras TikTok/Reels/Shorts, detección automática de cortes bruscos, tramos estáticos y cuadros negros).
- `templates/dm_short_9x16/scene.html`: demo funcional de 7 s en formato 9:16 con 3 estaciones conectadas por trazos de circuito y subtítulos dinámicos.

## Requisitos en Windows

Ejecutar con el Python local configurado (no usar `python` a secas si apunta al alias de WindowsApps):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe -m pip install -r requirements.txt
```

## Uso rápido

Renderizar un borrador rápido (`540x960 @ 15 fps`):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_short_9x16/scene.html --out output/draft.mp4 --sfx-json templates/dm_short_9x16/sfx.json --draft
```

Renderizar en calidad final (`1080x1920 @ 30 fps` con desenfoque de movimiento):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_short_9x16/scene.html --out output/demo_dm_9x16.mp4 --sfx-json templates/dm_short_9x16/sfx.json --shutter-samples 3
```

Exportar fotogramas clave sueltos sin renderizar video:

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py templates/dm_short_9x16/scene.html --stills 0.5,2.6,5.5 --stills-dir output/stills
```

Render híbrido con video real de fondo en los primeros segundos (`0:00–0:04`):

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/render.py mi_escena.html --out output/hibrido.mp4 --bg-video hook.mp4 --bg-start 0 --bg-end 4.0 --audio voz.wav --sfx-json sfx.json
```

Ejecutar inspección de director y continuidad:

```powershell
C:\Users\Jareth\AppData\Local\Python\bin\python.exe engine/inspect_video.py output/demo_dm_9x16.mp4 --out-dir output/_inspect --fps 10 --seg 4
```
