from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from trailhead.ai import asr
from trailhead.ai.llm import DEFAULT_REPO, LlamaBackend, ModelUnavailable

MESSAGES = [{"role": "user", "content": "hi"}]


class Model:
    def __init__(self) -> None:
        self.fail = False
        self.text = "ok"

    def create_chat_completion(self, **_: Any) -> Any:
        if self.fail:
            raise RuntimeError("boom")
        return iter([{"choices": [{"delta": {"content": self.text}}]}])


def test_env_overrides_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert LlamaBackend().repo == DEFAULT_REPO
    monkeypatch.setenv("TRAILHEAD_LLM_REPO", "org/model")
    monkeypatch.setenv("TRAILHEAD_LLM_FILE", "m.gguf")
    backend = LlamaBackend()
    assert (backend.repo, backend.filename) == ("org/model", "m.gguf")


def test_streams_text_and_loads_once() -> None:
    loads: list[str] = []
    model = Model()
    backend = LlamaBackend(loader=lambda r, f: loads.append(r) or model)
    assert list(backend.stream(MESSAGES)) == ["ok"]
    assert list(backend.stream(MESSAGES)) == ["ok"]
    assert len(loads) == 1


def test_breaker_opens_then_recovers_after_cooldown() -> None:
    now = [0.0]
    model = Model()
    backend = LlamaBackend(loader=lambda r, f: model, clock=lambda: now[0], cooldown_s=60)
    model.fail = True
    for _ in range(2):
        with pytest.raises(ModelUnavailable):
            list(backend.stream(MESSAGES))
    assert not backend.available()
    now[0] = 61.0
    model.fail = False
    assert backend.available()
    assert list(backend.stream(MESSAGES)) == ["ok"]


def test_empty_output_and_load_failure_are_unavailable() -> None:
    model = Model()
    model.text = ""
    with pytest.raises(ModelUnavailable):
        list(LlamaBackend(loader=lambda r, f: model).stream(MESSAGES))

    def broken(repo: str, filename: str) -> Any:
        raise OSError("no network")

    with pytest.raises(ModelUnavailable, match="no network"):
        list(LlamaBackend(loader=broken).stream(MESSAGES))


def test_busy_model_times_out_and_lock_is_released() -> None:
    backend = LlamaBackend(loader=lambda r, f: Model(), lock_timeout_s=0.01)
    first = backend.stream(MESSAGES)
    next(first)
    with pytest.raises(ModelUnavailable, match="busy"):
        list(backend.stream(MESSAGES))
    first.close()
    assert list(backend.stream(MESSAGES)) == ["ok"]


def test_missing_audio_raises(tmp_path: Path) -> None:
    with pytest.raises(asr.AsrUnavailable):
        asr.transcribe(tmp_path / "none.wav")


def test_no_engine_raises_instead_of_inventing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"")
    monkeypatch.setattr(asr, "_installed", lambda module: False)
    assert not asr.asr_available()
    with pytest.raises(asr.AsrUnavailable, match="not installed"):
        asr.transcribe(audio)


def test_engine_failure_is_reported_and_leaves_no_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"junk")

    def fail(path: Path) -> str:
        raise ValueError("bad codec")

    monkeypatch.setattr(asr, "_installed", lambda module: True)
    monkeypatch.setattr(asr, "_run_whisper_cpp", fail)
    monkeypatch.setattr(asr, "_run_transformers", lambda path: "")
    with pytest.raises(asr.AsrUnavailable, match=r"bad codec.*heard no speech"):
        asr.transcribe(audio)
    assert list(tmp_path.iterdir()) == [audio]
