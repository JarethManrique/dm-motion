"""Procedural 48 kHz stereo SFX synthesizer and FFmpeg audio mixer for dm-motion."""
from __future__ import annotations

import json
import os
import subprocess
import wave
from typing import Any

import imageio_ffmpeg
import numpy as np

SR = 48000


def _envelope_adsr(n: int, attack: int, release: int) -> np.ndarray:
    env = np.ones(n, dtype=np.float32)
    if attack > 0:
        a = min(attack, n)
        env[:a] = np.linspace(0.0, 1.0, a, dtype=np.float32)
    if release > 0:
        r = min(release, n)
        env[-r:] *= np.linspace(1.0, 0.0, r, dtype=np.float32) ** 1.6
    return env


def gen_whoosh(dur: float = 0.36, pitch_lo: float = 160.0, pitch_hi: float = 950.0, seed: int = 7) -> np.ndarray:
    """Stereo sweeping air whoosh with subtle low-end body."""
    n = max(1, int(dur * SR))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    rng = np.random.default_rng(seed)

    # Swept multi-harmonic tone + shaped noise burst
    noise = rng.standard_normal(n).astype(np.float32)
    # Simple 1-pole swept smoothing approximation
    kernel_len = max(3, int(SR * 0.0025))
    smooth = np.convolve(noise, np.ones(kernel_len, dtype=np.float32) / kernel_len, mode="same")
    air = noise - 0.75 * smooth

    freq = np.linspace(pitch_lo, pitch_hi, n, dtype=np.float32)
    phase = 2.0 * np.pi * np.cumsum(freq) / SR
    tone = 0.25 * np.sin(phase)

    bell = np.sin(np.pi * (t / dur)) ** 1.4
    mono = (0.42 * air + tone) * bell

    # Slight stereo widening via 1.5 ms L/R decorrelation
    shift = int(0.0015 * SR)
    left = mono
    right = np.roll(mono, shift)
    right[:shift] = mono[:shift] * 0.6
    return np.stack([left, right], axis=1).astype(np.float32) * 0.7


def gen_pop(freq: float = 520.0, dur: float = 0.11) -> np.ndarray:
    """Clean pitched UI pop."""
    n = max(1, int(dur * SR))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    f_sweep = freq * (0.65 + 0.75 * np.exp(-t / 0.022))
    phase = 2.0 * np.pi * np.cumsum(f_sweep) / SR
    sig = np.sin(phase) * np.exp(-t / 0.032) * _envelope_adsr(n, int(0.003 * SR), int(0.02 * SR))
    return np.stack([sig, sig], axis=1).astype(np.float32) * 0.75


def gen_tick(freq: float = 1350.0, dur: float = 0.045) -> np.ndarray:
    """Crisp digital click/tick."""
    n = max(1, int(dur * SR))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    sig = (0.65 * np.sin(2.0 * np.pi * freq * t) + 0.35 * np.sin(2.0 * np.pi * freq * 2.1 * t)) * np.exp(-t / 0.011)
    sig *= _envelope_adsr(n, int(0.001 * SR), int(0.01 * SR))
    return np.stack([sig, sig], axis=1).astype(np.float32) * 0.65


def gen_sub_hit(dur: float = 0.28) -> np.ndarray:
    """Tight low-end impact for hook or verdict punch."""
    n = max(1, int(dur * SR))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    freq = 44.0 + 78.0 * np.exp(-t / 0.035)
    phase = 2.0 * np.pi * np.cumsum(freq) / SR
    sig = np.sin(phase) * np.exp(-t / 0.095) * _envelope_adsr(n, int(0.004 * SR), int(0.04 * SR))
    return np.stack([sig, sig], axis=1).astype(np.float32) * 0.85


def gen_chime(freqs: tuple[float, ...] = (523.25, 659.25, 783.99), dur: float = 0.48) -> np.ndarray:
    """Warm verdict triad chime."""
    n = max(1, int(dur * SR))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    for idx, f in enumerate(freqs):
        delay = idx * 0.035
        mask = np.maximum(0.0, t - delay)
        active = (t >= delay).astype(np.float32)
        note = active * np.sin(2.0 * np.pi * f * mask) * np.exp(-mask / 0.17)
        pan = 0.38 + 0.24 * (idx / max(1, len(freqs) - 1))
        left += note * (1.0 - pan * 0.4)
        right += note * (0.6 + pan * 0.4)
    norm = max(1.0, float(np.max(np.abs([left, right]))))
    return (np.stack([left, right], axis=1) / norm * 0.65).astype(np.float32)


SFX_GENERATORS = {
    "whoosh": lambda c: gen_whoosh(float(c.get("dur", 0.36))),
    "pop": lambda c: gen_pop(float(c.get("freq", 520.0)), float(c.get("dur", 0.11))),
    "tick": lambda c: gen_tick(float(c.get("freq", 1350.0)), float(c.get("dur", 0.045))),
    "sub_hit": lambda c: gen_sub_hit(float(c.get("dur", 0.28))),
    "chime": lambda c: gen_chime(tuple(c.get("freqs", (523.25, 659.25, 783.99))), float(c.get("dur", 0.48))),
}


def write_wav_stereo(path: str, audio: np.ndarray, sr: int = SR) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    clipped = np.clip(audio, -0.98, 0.98)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def build_sfx_track(cues: list[dict[str, Any]], duration: float, out_wav: str, sr: int = SR) -> str:
    """Render a stereo 48 kHz SFX bed WAV from cue objects {t, type, gain}."""
    total_samples = max(1, int(np.ceil(duration * sr)))
    buf = np.zeros((total_samples, 2), dtype=np.float32)
    for cue in cues:
        t0 = float(cue.get("t", 0.0))
        kind = str(cue.get("type", "pop")).lower()
        gain = float(cue.get("gain", 0.45))
        gen = SFX_GENERATORS.get(kind)
        if gen is None:
            raise ValueError(f"Unsupported SFX type: {kind}")
        snd = gen(cue) * gain
        start_idx = max(0, int(round(t0 * sr)))
        if start_idx >= total_samples:
            continue
        end_idx = min(total_samples, start_idx + len(snd))
        buf[start_idx:end_idx] += snd[: end_idx - start_idx]

    # Soft safety limiting without altering dynamic balance
    peak = float(np.max(np.abs(buf)))
    if peak > 0.92:
        buf = np.tanh(buf / peak * 1.2) * 0.90
    write_wav_stereo(out_wav, buf, sr=sr)
    return out_wav


def build_sfx_track_from_json(sfx_json: str, duration: float, out_wav: str) -> str:
    with open(sfx_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    cues = data["cues"] if isinstance(data, dict) else data
    return build_sfx_track(cues, duration, out_wav)


def mix_audio_to_video(
    video_path: str,
    out_path: str,
    voice_path: str | None = None,
    sfx_wav: str | None = None,
    music_path: str | None = None,
    music_db: float = -22.0,
    duration: float | None = None,
) -> str:
    """Mux video + voice (1.00x untouched) + SFX + music into 48 kHz stereo AAC MP4."""
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    cmd: list[str] = [ff, "-y", "-loglevel", "error", "-i", video_path]

    audio_inputs: list[tuple[str, str]] = []
    if voice_path:
        audio_inputs.append(("voice", voice_path))
    if sfx_wav:
        audio_inputs.append(("sfx", sfx_wav))
    if music_path:
        audio_inputs.append(("music", music_path))

    if not audio_inputs:
        raise ValueError("mix_audio_to_video requires at least one audio input.")

    for _, path in audio_inputs:
        cmd.extend(["-i", path])

    filter_parts: list[str] = []
    labels: list[str] = []
    for idx, (kind, _) in enumerate(audio_inputs, start=1):
        lbl = f"[a{idx}]"
        if kind == "music":
            filter_parts.append(
                f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={music_db}dB{lbl}"
            )
        else:
            filter_parts.append(
                f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo{lbl}"
            )
        labels.append(lbl)

    if len(labels) == 1:
        mix_chain = f"{labels[0]}alimiter=limit=0.93:level=disabled[aout]"
    else:
        joined = "".join(labels)
        mix_chain = (
            f"{joined}amix=inputs={len(labels)}:duration=longest:normalize=0,"
            f"alimiter=limit=0.93:level=disabled[aout]"
        )
    filter_parts.append(mix_chain)

    cmd.extend([
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ac",
        "2",
        "-ar",
        "48000",
    ])
    if duration is not None:
        cmd.extend(["-t", f"{duration:.3f}"])
    cmd.extend(["-movflags", "+faststart", out_path])

    subprocess.run(cmd, check=True)
    return out_path
