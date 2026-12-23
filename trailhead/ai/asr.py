"""Optional speech-to-text: whisper.cpp first, then transformers. Never invents a transcript."""

from __future__ import annotations

import importlib.util
import logging
import tempfile
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SAMPLE_RATE_HZ = 16_000


class AsrUnavailable(RuntimeError):
    """No transcript can be produced."""


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def asr_available() -> bool:
    """True if some speech engine is installed; does not load a model."""
    return _installed("pywhispercpp") or (_installed("transformers") and _installed("torch"))


@lru_cache(maxsize=1)
def _whisper_cpp() -> Any:
    from pywhispercpp.model import Model

    return Model("tiny")


@lru_cache(maxsize=1)
def _transformers_pipeline() -> Any:
    from transformers import pipeline

    return pipeline("automatic-speech-recognition", model="openai/whisper-tiny", device="cpu")


def _resample_to_wav(source: Path, target: Path) -> None:
    import miniaudio

    sound = miniaudio.decode_file(str(source), nchannels=1, sample_rate=SAMPLE_RATE_HZ)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE_HZ)
        out.writeframes(sound.samples)


def _run_whisper_cpp(audio: Path) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        if _installed("miniaudio"):
            wav = Path(tmp) / "audio_16k.wav"
            _resample_to_wav(audio, wav)
            audio = wav
        segments = _whisper_cpp().transcribe(str(audio))
    return " ".join(s.text.strip() for s in segments).strip()


def _run_transformers(audio: Path) -> str:
    return _transformers_pipeline()(str(audio)).get("text", "").strip()


def transcribe(path: str | Path) -> str:
    """Text spoken in the audio file, or AsrUnavailable."""
    audio = Path(path)
    if not audio.is_file():
        raise AsrUnavailable("no audio file to transcribe")
    failures: list[str] = []
    for module, run in (("pywhispercpp", _run_whisper_cpp), ("transformers", _run_transformers)):
        if not _installed(module):
            failures.append(f"{module} not installed")
            continue
        try:
            text = run(audio)
        except Exception as exc:  # engines and codecs raise many types
            log.exception("%s transcription failed", module)
            failures.append(f"{module} failed: {exc}")
            continue
        if text:
            return text
        failures.append(f"{module} heard no speech")
    raise AsrUnavailable("; ".join(failures))
