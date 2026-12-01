"""Deterministic headless browser frame renderer for dm-motion."""
from __future__ import annotations

import argparse
import base64
import http.server
import json
import os
import posixpath
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np
from playwright.sync_api import sync_playwright

try:
    from engine.audio import build_sfx_track_from_json, mix_audio_to_video
    from engine.inspect_video import _draw_safe_zones_overlay
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from engine.audio import build_sfx_track_from_json, mix_audio_to_video
    from engine.inspect_video import _draw_safe_zones_overlay


REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_normalized_captions(captions_path: str | None) -> bytes:
    if not captions_path:
        return b"[]"
    raw = json.loads(Path(captions_path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "words" in raw:
        raw = raw["words"]
    norm: list[dict] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            norm.append({"start": float(item[0]), "end": float(item[1]), "word": str(item[2]).strip()})
        elif isinstance(item, dict) and "word" in item:
            norm.append({
                "start": float(item.get("start", 0.0)),
                "end": float(item.get("end", 0.0)),
                "word": str(item["word"]).strip(),
            })
    return json.dumps(norm, ensure_ascii=False).encode("utf-8")


class _EngineHTTPHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/__captions.json":
            data: bytes = getattr(self.server, "captions_bytes", b"[]")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def translate_path(self, path: str) -> str:
        clean = urllib.parse.unquote(urllib.parse.urlparse(path).path)
        clean = posixpath.normpath(clean)
        scene_dir: Path | None = getattr(self.server, "scene_dir", None)
        if scene_dir is not None and (clean == "/scene" or clean.startswith("/scene/")):
            rel = clean[len("/scene"):].lstrip("/")
            base = scene_dir
        else:
            rel = clean.lstrip("/")
            base = Path(self.directory)
        parts = [p for p in rel.split("/") if p and p not in (".", "..")]
        target = base.joinpath(*parts) if parts else base
        return str(target)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _start_local_server(
    repo_root: Path,
    scene_dir: Path | None = None,
    captions_bytes: bytes = b"[]",
) -> tuple[_ThreadingHTTPServer, int]:
    def handler_factory(*args, **kwargs):
        return _EngineHTTPHandler(*args, directory=str(repo_root), **kwargs)

    server = _ThreadingHTTPServer(("127.0.0.1", 0), handler_factory)
    server.scene_dir = scene_dir  # type: ignore[attr-defined]
    server.captions_bytes = captions_bytes  # type: ignore[attr-defined]
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _launch_browser(pw):
    try:
        return pw.chromium.launch(channel="msedge", headless=True)
    except Exception:
        return pw.chromium.launch(headless=True)


def _decode_png_bytes(raw: bytes, alpha: bool = False) -> np.ndarray:
    arr = np.frombuffer(raw, dtype=np.uint8)
    flag = cv2.IMREAD_UNCHANGED if alpha else cv2.IMREAD_COLOR
    img = cv2.imdecode(arr, flag)
    if img is None:
        raise RuntimeError("Failed to decode rendered screenshot PNG.")
    return img


def _cover_resize(frame: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    fh, fw = frame.shape[:2]
    scale = max(target_w / fw, target_h / fh)
    nw, nh = int(round(fw * scale)), int(round(fh * scale))
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    x0 = (nw - target_w) // 2
    y0 = (nh - target_h) // 2
    return resized[y0 : y0 + target_h, x0 : x0 + target_w]


def _load_bg_capture(bg_video: str, bg_start: float) -> tuple[cv2.VideoCapture, float]:
    cap = cv2.VideoCapture(bg_video)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open background video: {bg_video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if bg_start > 0:
        cap.set(cv2.CAP_PROP_POS_MSEC, bg_start * 1000.0)
    return cap, fps


def _read_bg_at_time(cap: cv2.VideoCapture, src_fps: float, t_src: float, last_frame: np.ndarray | None) -> np.ndarray | None:
    target_idx = max(0, int(round(t_src * src_fps)))
    cur_idx = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
    if cur_idx != target_idx:
        if target_idx < cur_idx or target_idx - cur_idx > 10:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
        else:
            while cur_idx < target_idx:
                cap.grab()
                cur_idx += 1
    ok, frame = cap.read()
    return frame if ok else last_frame


def render_scene(
    scene_path: str,
    out_path: str | None = None,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float | None = None,
    shutter_samples: int = 1,
    shutter_angle: float = 180.0,
    crf: int = 17,
    bg_video: str | None = None,
    bg_start: float = 0.0,
    bg_end: float | None = None,
    bg_fade: float = 0.45,
    bg_fallback_color: str = "#111214",
    query: str | None = None,
    audio_path: str | None = None,
    sfx_json: str | None = None,
    music_path: str | None = None,
    captions_path: str | None = None,
    stills: list[float] | None = None,
    stills_dir: str | None = None,
    cover_out: str | None = None,
    cover_at: float = 0.5,
) -> None:
    scene_abs = Path(scene_path).resolve()
    if not scene_abs.exists():
        raise FileNotFoundError(f"Scene file not found: {scene_abs}")

    try:
        rel_url = scene_abs.relative_to(REPO_ROOT).as_posix()
        scene_dir: Path | None = None
    except ValueError:
        scene_dir = scene_abs.parent
        rel_url = f"scene/{scene_abs.name}"

    captions_bytes = _load_normalized_captions(captions_path)
    server, port = _start_local_server(REPO_ROOT, scene_dir=scene_dir, captions_bytes=captions_bytes)
    url = f"http://127.0.0.1:{port}/{rel_url}"
    if query:
        url += ("&" if "?" in url else "?") + query.lstrip("?")

    hx = bg_fallback_color.lstrip("#")
    if len(hx) == 6:
        r_f, g_f, b_f = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    else:
        r_f, g_f, b_f = 17, 18, 20
    fallback_bgr = np.array([b_f, g_f, r_f], dtype=np.float32)

    bg_cap = None
    bg_fps = 30.0
    bg_last: np.ndarray | None = None
    if bg_video:
        bg_cap, bg_fps = _load_bg_capture(bg_video, bg_start)

    t_wall_start = time.perf_counter()

    try:
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=1,
            )
            page = context.new_page()
            page.goto(url, wait_until="networkidle")
            page.wait_for_function("window.__READY__ === true", timeout=20000)

            meta = page.evaluate(
                "() => ({ duration: (window.__SCENE__ && window.__SCENE__.duration) || 5.0, "
                "width: (window.__SCENE__ && window.__SCENE__.width) || 1080, "
                "height: (window.__SCENE__ && window.__SCENE__.height) || 1920 })"
            )
            scene_dur = float(duration if duration is not None else meta["duration"])
            design_w = float(meta["width"])
            design_h = float(meta["height"])

            if width != int(design_w) or height != int(design_h):
                zoom_x = width / design_w
                zoom_y = height / design_h
                zoom = min(zoom_x, zoom_y)
                page.evaluate(f"document.documentElement.style.zoom = '{zoom:.6f}';")

            cdp = context.new_cdp_session(page)
            if bg_video:
                page.evaluate("document.documentElement.style.background = 'transparent'; document.body.classList.add('transparent-bg');")
                cdp.send(
                    "Emulation.setDefaultBackgroundColorOverride",
                    {"color": {"r": 0, "g": 0, "b": 0, "a": 0}},
                )

            def capture_at(ts: float) -> np.ndarray:
                page.evaluate(f"window.__renderFrame({ts:.6f});")
                if bg_video:
                    raw_png = page.screenshot(type="png", omit_background=True)
                else:
                    res = cdp.send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
                    raw_png = base64.b64decode(res["data"])
                img = _decode_png_bytes(raw_png, alpha=bool(bg_video))
                if img.shape[1] != width or img.shape[0] != height:
                    img = cv2.resize(img, (width, height), interpolation=cv2.INTER_AREA)
                return img

            def render_composited(ts: float) -> np.ndarray:
                nonlocal bg_last
                if shutter_samples <= 1:
                    fg = capture_at(ts)
                else:
                    shutter_dur = (shutter_angle / 360.0) / fps
                    offsets = np.linspace(-0.5 * shutter_dur, 0.5 * shutter_dur, shutter_samples)
                    t_lo = float(np.clip(ts + offsets[0], 0.0, scene_dur))
                    t_hi = float(np.clip(ts + offsets[-1], 0.0, scene_dur))
                    img_lo = capture_at(t_lo).astype(np.float32)
                    img_hi = capture_at(t_hi).astype(np.float32)
                    endpoint_diff = float(np.abs(img_hi - img_lo).mean())
                    if shutter_samples > 2 and endpoint_diff >= 2.0:
                        acc = img_lo + img_hi
                        for off in offsets[1:-1]:
                            sub_t = float(np.clip(ts + off, 0.0, scene_dur))
                            acc += capture_at(sub_t).astype(np.float32)
                        fg = np.clip(acc / shutter_samples, 0, 255).astype(np.uint8)
                    else:
                        fg = np.clip((img_lo + img_hi) * 0.5, 0, 255).astype(np.uint8)

                if not bg_video or bg_cap is None:
                    return fg[:, :, :3]

                # Composite RGBA HTML over optional real background clip
                bg_alpha = 1.0
                if bg_end is not None and ts > bg_end - bg_fade:
                    bg_alpha = float(np.clip((bg_end - ts) / max(1e-3, bg_fade), 0.0, 1.0))

                if bg_alpha > 0.001:
                    raw_bg = _read_bg_at_time(bg_cap, bg_fps, bg_start + ts, bg_last)
                    if raw_bg is not None:
                        bg_last = raw_bg
                        bg_fit = _cover_resize(raw_bg, width, height).astype(np.float32)
                    else:
                        bg_fit = np.broadcast_to(fallback_bgr, (height, width, 3)).copy()
                    base = bg_fit * bg_alpha + fallback_bgr * (1.0 - bg_alpha)
                else:
                    base = np.broadcast_to(fallback_bgr, (height, width, 3)).copy()

                if fg.shape[2] < 4:
                    return fg[:, :, :3]
                fg_rgb = fg[:, :, :3].astype(np.float32)
                fg_a = (fg[:, :, 3:4].astype(np.float32)) / 255.0
                comp = fg_rgb * fg_a + base * (1.0 - fg_a)
                return np.clip(comp, 0, 255).astype(np.uint8)

            if cover_out:
                cover_p = Path(cover_out).resolve()
                cover_p.parent.mkdir(parents=True, exist_ok=True)
                page.evaluate("document.body.classList.add('hide-captions');")
                cover_frame = render_composited(float(cover_at))
                ok_c, enc_c = cv2.imencode(".jpg", cover_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
                if not ok_c:
                    raise RuntimeError("Failed encoding cover JPEG.")
                cover_p.write_bytes(enc_c.tobytes())
                zonas_frame = _draw_safe_zones_overlay(
                    cv2.resize(cover_frame, (540, 960), interpolation=cv2.INTER_AREA),
                    f"portada t={cover_at:.2f}s",
                )
                zonas_p = cover_p.with_name(cover_p.stem + "_zonas.jpg")
                ok_z, enc_z = cv2.imencode(".jpg", zonas_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                if ok_z:
                    zonas_p.write_bytes(enc_z.tobytes())
                page.evaluate("document.body.classList.remove('hide-captions');")
                print(f"[cover] saved {cover_p} (+ {zonas_p.name})")

            if stills:
                out_stills = Path(stills_dir or "output/stills")
                out_stills.mkdir(parents=True, exist_ok=True)
                for ts in stills:
                    frame = render_composited(float(ts))
                    p = out_stills / f"still_{ts:06.2f}s.png"
                    ok, enc = cv2.imencode(".png", frame)
                    if not ok:
                        raise RuntimeError(f"Failed encoding still at {ts}s")
                    p.write_bytes(enc.tobytes())
                    print(f"[stills] saved {p}")

            if out_path:
                out_abs = Path(out_path).resolve()
                out_abs.parent.mkdir(parents=True, exist_ok=True)
                needs_mux = bool(audio_path or sfx_json or music_path)
                video_target = (
                    out_abs.with_name(out_abs.stem + "_silent.tmp.mp4") if needs_mux else out_abs
                )

                ff = imageio_ffmpeg.get_ffmpeg_exe()
                ff_cmd = [
                    ff,
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "rawvideo",
                    "-vcodec",
                    "rawvideo",
                    "-pix_fmt",
                    "bgr24",
                    "-s",
                    f"{width}x{height}",
                    "-r",
                    str(fps),
                    "-i",
                    "-",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-preset",
                    "medium",
                    "-crf",
                    str(crf),
                    "-movflags",
                    "+faststart",
                    str(video_target),
                ]
                proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE)
                total_frames = max(1, int(round(scene_dur * fps)))
                try:
                    for idx in range(total_frames):
                        ts = idx / fps
                        frame = render_composited(ts)
                        assert proc.stdin is not None
                        proc.stdin.write(frame.tobytes())
                        if idx % 15 == 0 or idx == total_frames - 1:
                            elapsed = time.perf_counter() - t_wall_start
                            print(f"[render] frame {idx + 1}/{total_frames} (t={ts:.2f}s) elapsed={elapsed:.1f}s")
                finally:
                    if proc.stdin:
                        proc.stdin.close()
                    ret = proc.wait()
                    if ret != 0:
                        raise RuntimeError(f"FFmpeg video encode failed with exit code {ret}")

                if needs_mux:
                    with tempfile.TemporaryDirectory() as tmpd:
                        sfx_wav = None
                        if sfx_json:
                            sfx_wav = os.path.join(tmpd, "sfx.wav")
                            build_sfx_track_from_json(sfx_json, scene_dur, sfx_wav)
                        mix_audio_to_video(
                            video_path=str(video_target),
                            out_path=str(out_abs),
                            voice_path=audio_path,
                            sfx_wav=sfx_wav,
                            music_path=music_path,
                            duration=scene_dur,
                        )
                    if video_target.exists():
                        video_target.unlink()

                total_elapsed = time.perf_counter() - t_wall_start
                print(
                    f"[done] {out_abs} ({width}x{height} @ {fps}fps, {scene_dur:.2f}s) "
                    f"in {total_elapsed:.1f}s ({total_frames / max(0.01, total_elapsed):.2f} frames/s)"
                )

            context.close()
            browser.close()
    finally:
        if bg_cap is not None:
            bg_cap.release()
        server.shutdown()


def main() -> None:
    ap = argparse.ArgumentParser(description="dm-motion deterministic HTML-to-MP4 renderer")
    ap.add_argument("scene", help="Path to scene HTML file")
    ap.add_argument("--out", help="Output MP4 file path")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1920)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--duration", type=float, default=None)
    ap.add_argument("--draft", action="store_true", help="Fast 540x960 @ 15fps preview without motion blur")
    ap.add_argument("--shutter-samples", type=int, default=1, help="Subframe samples for shutter motion blur")
    ap.add_argument("--shutter-angle", type=float, default=105.0)
    ap.add_argument("--crf", type=int, default=17)
    ap.add_argument("--bg-video", help="Optional real video background for hybrid 0-5s hook")
    ap.add_argument("--bg-start", type=float, default=0.0)
    ap.add_argument("--bg-end", type=float, default=None)
    ap.add_argument("--bg-fade", type=float, default=0.45)
    ap.add_argument("--bg-fallback-color", default="#111214")
    ap.add_argument("--query", default=None, help="Optional URL query string appended to scene URL")
    ap.add_argument("--audio", help="Optional voiceover track (preserved at 1.00x)")
    ap.add_argument("--sfx-json", help="Optional JSON SFX cue sheet")
    ap.add_argument("--music", help="Optional background music track")
    ap.add_argument("--captions", default=None, help="Optional Whisper JSON (tiempos_por_palabra.json)")
    ap.add_argument("--stills", help="Comma-separated timestamps in seconds for PNG snapshots")
    ap.add_argument("--stills-dir", default="output/stills")
    ap.add_argument("--cover-out", default=None, help="Optional JPEG thumbnail output without captions")
    ap.add_argument("--cover-at", type=float, default=0.5, help="Timestamp in seconds for cover snapshot")
    args = ap.parse_args()

    width, height, fps, shutter = args.width, args.height, args.fps, args.shutter_samples
    if args.draft:
        width, height, fps, shutter = 540, 960, 15, 1

    stills_list = [float(x.strip()) for x in args.stills.split(",") if x.strip()] if args.stills else None
    if not args.out and not stills_list and not args.cover_out:
        ap.error("Specify --out, --stills, and/or --cover-out.")

    render_scene(
        scene_path=args.scene,
        out_path=args.out,
        width=width,
        height=height,
        fps=fps,
        duration=args.duration,
        shutter_samples=shutter,
        shutter_angle=args.shutter_angle,
        crf=args.crf,
        bg_video=args.bg_video,
        bg_start=args.bg_start,
        bg_end=args.bg_end,
        bg_fade=args.bg_fade,
        bg_fallback_color=args.bg_fallback_color,
        query=args.query,
        audio_path=args.audio,
        sfx_json=args.sfx_json,
        music_path=args.music,
        captions_path=args.captions,
        stills=stills_list,
        stills_dir=args.stills_dir,
        cover_out=args.cover_out,
        cover_at=args.cover_at,
    )


if __name__ == "__main__":
    main()
