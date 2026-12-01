"""Director QA, safe-zone overlay, dense motion strips, and continuity audit for dm-motion."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np


def _probe_stream_info(video_path: str) -> dict:
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    res = subprocess.run([ff, "-i", video_path], capture_output=True, text=True)
    stderr = res.stderr or ""
    info: dict = {"has_audio": False, "audio_sample_rate_hz": None, "audio_channels": None, "duration_sec": None}

    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if m_dur:
        h, m, s = int(m_dur.group(1)), int(m_dur.group(2)), float(m_dur.group(3))
        info["duration_sec"] = round(h * 3600 + m * 60 + s, 3)

    m_aud = re.search(r"Audio:\s*[^,]+,\s*(\d+)\s*Hz,\s*([^,]+)", stderr)
    if m_aud:
        info["has_audio"] = True
        info["audio_sample_rate_hz"] = int(m_aud.group(1))
        ch_desc = m_aud.group(2).strip().lower()
        info["audio_channels"] = 2 if "stereo" in ch_desc else (1 if "mono" in ch_desc else ch_desc)

    return info


def _draw_safe_zones_overlay(frame_bgr: np.ndarray, label: str) -> np.ndarray:
    """Draw semi-transparent TikTok/Reels/Shorts safe-zone guides on a 540x960 canvas."""
    h, w = frame_bgr.shape[:2]
    sx = w / 1080.0
    sy = h / 1920.0
    overlay = frame_bgr.copy()

    # Unsafe top/bottom bands outside 3:4 / platform HUD (y < 240 or y > 1680)
    y_top = int(round(240 * sy))
    y_bot = int(round(1680 * sy))
    cv2.rectangle(overlay, (0, 0), (w, y_top), (40, 40, 220), -1)
    cv2.rectangle(overlay, (0, y_bot), (w, h), (40, 40, 220), -1)

    # Right-hand TikTok/Reels action buttons (x: 930..1079, y: 900..1650)
    bx0, by0 = int(round(930 * sx)), int(round(900 * sy))
    by1 = int(round(1650 * sy))
    cv2.rectangle(overlay, (bx0, by0), (w, by1), (40, 40, 220), -1)

    blended = cv2.addWeighted(overlay, 0.28, frame_bgr, 0.72, 0.0)

    # Borders + cyan caption guide (x: 64..910, y: 1380..1580)
    cv2.line(blended, (0, y_top), (w, y_top), (60, 80, 255), 2)
    cv2.line(blended, (0, y_bot), (w, y_bot), (60, 80, 255), 2)
    cv2.rectangle(blended, (bx0, by0), (w - 1, by1), (60, 80, 255), 2)

    cx0, cy0 = int(round(64 * sx)), int(round(1380 * sy))
    cx1, cy1 = int(round(910 * sx)), int(round(1580 * sy))
    cv2.rectangle(blended, (cx0, cy0), (cx1, cy1), (220, 220, 40), 2)

    cv2.putText(blended, label, (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (0, 255, 255), 2, cv2.LINE_AA)
    return blended


def inspect_video(
    video_path: str,
    out_dir: str,
    fps: float = 8.0,
    seg_sec: float = 4.0,
    safe_zones: bool = True,
    json_path: str | None = None,
) -> dict:
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    ff = imageio_ffmpeg.get_ffmpeg_exe()

    # 1. Dense contact strips
    tile_w, tile_h = 180, 320
    raw = subprocess.run(
        [ff, "-loglevel", "error", "-i", video_path, "-vf", f"fps={fps},scale={tile_w}:{tile_h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, tile_h, tile_w, 3)
    per = max(1, int(round(fps * seg_sec)))
    cols = 8
    strips: list[str] = []
    for s in range(0, len(frames), per):
        ims = [f.copy() for f in frames[s : s + per]]
        for k, im in enumerate(ims):
            cv2.putText(im, f"{(s + k) / fps:.2f}s", (4, tile_h - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
        while len(ims) % cols:
            ims.append(np.zeros_like(frames[0]))
        sheet = np.vstack([np.hstack(ims[i : i + cols]) for i in range(0, len(ims), cols)])
        sp = out_p / f"tira_{s / fps:05.1f}.jpg"
        cv2.imwrite(str(sp), sheet, [cv2.IMWRITE_JPEG_QUALITY, 86])
        strips.append(str(sp))

    # 2. Safe-zone keyframes sheet (6 tiles, 3x2 @ 540x960)
    cap = cv2.VideoCapture(video_path)
    native_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_native = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = total_native / native_fps if total_native > 0 else len(frames) / fps

    if safe_zones and total_native > 0:
        sample_times = [min(0.35, dur * 0.08), dur * 0.20, dur * 0.40, dur * 0.60, dur * 0.80, max(0.0, dur - 0.3)]
        sz_tiles = []
        for ts in sample_times:
            idx = min(total_native - 1, max(0, int(round(ts * native_fps))))
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, fr = cap.read()
            if not ok:
                continue
            fr_half = cv2.resize(fr, (540, 960), interpolation=cv2.INTER_AREA)
            sz_tiles.append(_draw_safe_zones_overlay(fr_half, f"t={ts:.2f}s"))
        while len(sz_tiles) < 6:
            sz_tiles.append(np.zeros((960, 540, 3), dtype=np.uint8))
        sz_sheet = np.vstack([np.hstack(sz_tiles[:3]), np.hstack(sz_tiles[3:6])])
        cv2.imwrite(str(out_p / "safe_zones.jpg"), sz_sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
    cap.release()

    # 3. Continuity & motion audit at native FPS (270x480 for fast exact check)
    raw_audit = subprocess.run(
        [ff, "-loglevel", "error", "-i", video_path, "-vf", "scale=270:480", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    a_frames = np.frombuffer(raw_audit, np.uint8).reshape(-1, 480, 270, 3)

    mads: list[float] = []
    blank_frames: list[float] = []
    for idx in range(len(a_frames)):
        mean_luma = float(a_frames[idx].mean())
        if mean_luma < 3.0 or mean_luma > 252.0:
            blank_frames.append(round(idx / native_fps, 3))
        if idx > 0:
            mad = float(np.abs(a_frames[idx].astype(np.int16) - a_frames[idx - 1].astype(np.int16)).mean())
            mads.append(mad)

    hard_cuts: list[dict] = []
    for idx, mad in enumerate(mads, start=1):
        win = mads[max(0, idx - 6) : min(len(mads), idx + 5)]
        med = float(np.median(win)) if win else 0.0
        if mad > 42.0 and mad > 3.5 * max(med, 0.5):
            hard_cuts.append({"t": round(idx / native_fps, 3), "mad": round(mad, 2), "local_median": round(med, 2)})

    static_spans: list[dict] = []
    run_start: int | None = None
    for idx, mad in enumerate(mads, start=1):
        if mad < 0.35:
            if run_start is None:
                run_start = idx - 1
        else:
            if run_start is not None:
                span_dur = (idx - run_start) / native_fps
                if span_dur >= 1.8:
                    static_spans.append({"start": round(run_start / native_fps, 2), "end": round(idx / native_fps, 2), "dur": round(span_dur, 2)})
                run_start = None
    if run_start is not None:
        span_dur = (len(a_frames) - run_start) / native_fps
        if span_dur >= 1.8:
            static_spans.append({"start": round(run_start / native_fps, 2), "end": round(len(a_frames) / native_fps, 2), "dur": round(span_dur, 2)})

    stream_info = _probe_stream_info(video_path)
    audit = {
        "video": str(Path(video_path).resolve()),
        "native_fps": round(native_fps, 3),
        "total_frames": len(a_frames),
        "strip_count": len(strips),
        "mean_frame_delta": round(float(np.mean(mads)) if mads else 0.0, 3),
        "max_frame_delta": round(float(np.max(mads)) if mads else 0.0, 3),
        "hard_cuts": hard_cuts,
        "static_spans": static_spans,
        "blank_frames": blank_frames,
        "stream": stream_info,
        "passed": (len(hard_cuts) == 0 and len(static_spans) == 0 and len(blank_frames) == 0),
    }

    audit_file = Path(json_path) if json_path else (out_p / "audit.json")
    audit_file.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(audit, indent=2, ensure_ascii=False))
    return audit


def main() -> None:
    ap = argparse.ArgumentParser(description="dm-motion Director QA & Continuity Inspector")
    ap.add_argument("video", help="Path to rendered MP4")
    ap.add_argument("--out-dir", default="output/_inspect")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--seg", type=float, default=4.0)
    ap.add_argument("--no-safe-zones", action="store_true")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    inspect_video(
        video_path=args.video,
        out_dir=args.out_dir,
        fps=args.fps,
        seg_sec=args.seg,
        safe_zones=not args.no_safe_zones,
        json_path=args.json,
    )


if __name__ == "__main__":
    main()
