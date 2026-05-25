"""Pluggable audio I/O — the thin, swappable layer.

The brain (the database) is the star; STT/TTS are intentionally small adapters
behind two interfaces so you can drop in any engine — or a real mic/speaker, or
a telephony transport — without touching the brain.

This environment has no microphone or speaker, so the reference loop is a
FILE / CLI harness: audio-in file -> transcript -> brain -> reply text ->
audio-out file. Swapping in a live mic/speaker is a documented change to these
adapters only (see README "Swap in real STT/TTS / telephony").

Engines provided:
  STT:  WhisperSTT (openai-whisper, local model)        — REAL
        MockSTT    (echoes a text file as the transcript) — STUB, no audio
  TTS:  PiperTTS   (piper CLI + an .onnx voice)          — REAL
        EspeakTTS  (espeak-ng, zero-config WAV)          — REAL fallback
        MockTTS    (writes the reply text to a .txt)     — STUB, no audio

Each engine reports `.available()` so the harness can pick the best present one
and PRINT which path (real vs mock) it took — honest verification by default.
"""

from __future__ import annotations

import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol


@dataclass
class Transcript:
    text: str
    engine: str
    is_real_audio: bool  # True if produced from real audio, False if stubbed


@dataclass
class AudioOut:
    path: Optional[Path]      # WAV path if audio was synthesized, else None
    text: str                 # the spoken text
    engine: str
    is_real_audio: bool       # True if a real WAV was written, False if stubbed


# --------------------------------------------------------------------------- #
# Interfaces
# --------------------------------------------------------------------------- #
class STT(Protocol):
    name: str

    def available(self) -> bool: ...
    def transcribe(self, audio_path: Path) -> Transcript: ...


class TTS(Protocol):
    name: str

    def available(self) -> bool: ...
    def synthesize(self, text: str, out_path: Path) -> AudioOut: ...


# --------------------------------------------------------------------------- #
# STT engines
# --------------------------------------------------------------------------- #
class WhisperSTT:
    """openai-whisper, local model (e.g. 'base'). Real speech-to-text.

    For a faster/streaming production path, swap this for faster-whisper or a
    provider (Deepgram, AssemblyAI) — same interface.
    """

    name = "whisper"

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size
        self._model = None

    def available(self) -> bool:
        try:
            import whisper  # noqa: F401
        except Exception:
            return False
        return True

    def _ensure_model(self):
        if self._model is None:
            import whisper

            self._model = whisper.load_model(self.model_size)
        return self._model

    def transcribe(self, audio_path: Path) -> Transcript:
        model = self._ensure_model()
        result = model.transcribe(str(audio_path), fp16=False)
        return Transcript(
            text=result["text"].strip(),
            engine=f"whisper:{self.model_size}",
            is_real_audio=True,
        )


class MockSTT:
    """Stub STT: there is no audio. If `audio_path` is a .txt, its contents are
    used as the 'transcript'; otherwise the configured `canned` text is used.
    Clearly marks the turn as NOT real audio so reports stay honest.
    """

    name = "mock"

    def __init__(self, canned: str = "") -> None:
        self.canned = canned

    def available(self) -> bool:
        return True

    def transcribe(self, audio_path: Path) -> Transcript:
        text = self.canned
        p = Path(audio_path)
        if p.suffix.lower() in {".txt", ".text"} and p.exists():
            text = p.read_text(encoding="utf-8").strip()
        return Transcript(text=text, engine="mock", is_real_audio=False)


# --------------------------------------------------------------------------- #
# TTS engines
# --------------------------------------------------------------------------- #
class PiperTTS:
    """piper CLI + an .onnx voice -> a WAV file. Real, local, offline TTS."""

    name = "piper"

    def __init__(self, voice_model: Optional[str] = None, binary: str = "piper") -> None:
        self.voice_model = voice_model
        self.binary = binary

    def available(self) -> bool:
        return bool(shutil.which(self.binary)) and bool(self.voice_model) and Path(self.voice_model).exists()

    def synthesize(self, text: str, out_path: Path) -> AudioOut:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.binary, "--model", str(self.voice_model), "--output_file", str(out_path)],
            input=text.encode("utf-8"),
            capture_output=True,
        )
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"piper failed: {proc.stderr.decode('utf-8', 'replace')[:300]}")
        return AudioOut(path=out_path, text=text, engine="piper", is_real_audio=True)


class EspeakTTS:
    """espeak-ng -> WAV. Zero-config robotic fallback so the loop always emits
    real audio even without a piper voice model."""

    name = "espeak"

    def __init__(self, binary: str = "espeak-ng") -> None:
        self.binary = binary

    def available(self) -> bool:
        return bool(shutil.which(self.binary))

    def synthesize(self, text: str, out_path: Path) -> AudioOut:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.binary, "-w", str(out_path), text], capture_output=True
        )
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"espeak failed: {proc.stderr.decode('utf-8', 'replace')[:300]}")
        return AudioOut(path=out_path, text=text, engine="espeak-ng", is_real_audio=True)


class MockTTS:
    """Stub TTS: writes the reply text to a .txt next to where the WAV would go.
    Marks the turn as NOT real audio."""

    name = "mock"

    def synthesize(self, text: str, out_path: Path) -> AudioOut:
        txt = Path(out_path).with_suffix(".txt")
        txt.parent.mkdir(parents=True, exist_ok=True)
        txt.write_text(text, encoding="utf-8")
        return AudioOut(path=txt, text=text, engine="mock", is_real_audio=False)

    def available(self) -> bool:
        return True


# --------------------------------------------------------------------------- #
# Auto-pick helpers
# --------------------------------------------------------------------------- #
def pick_stt(prefer: Optional[STT] = None, whisper_model: str = "base") -> STT:
    """Return the best available STT: a caller's choice, else Whisper, else Mock."""
    if prefer is not None and prefer.available():
        return prefer
    w = WhisperSTT(whisper_model)
    if w.available():
        return w
    return MockSTT()


def pick_tts(prefer: Optional[TTS] = None, piper_voice: Optional[str] = None) -> TTS:
    """Return the best available TTS: caller's choice, else Piper, else espeak,
    else Mock."""
    if prefer is not None and prefer.available():
        return prefer
    p = PiperTTS(voice_model=piper_voice)
    if p.available():
        return p
    e = EspeakTTS()
    if e.available():
        return e
    return MockTTS()


def read_wav_meta(path: Path) -> str:
    """Tiny helper for the harness to print WAV duration/sample-rate proof."""
    try:
        with wave.open(str(path), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate()
            return f"{frames / rate:.2f}s @ {rate}Hz"
    except Exception:
        return "n/a"
