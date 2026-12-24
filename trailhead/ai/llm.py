"""Optional local language model (llama-cpp-python).

Nothing here ever substitutes text for a model: every failure raises ModelUnavailable.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from functools import lru_cache
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_REPO = "google/gemma-4-E2B-it-qat-q4_0-gguf"
DEFAULT_FILE = "gemma-4-E2B_q4_0-it.gguf"

Message = dict[str, str]


class ModelUnavailable(RuntimeError):
    """The language model cannot answer right now."""


def _load_llama(repo: str, filename: str) -> Any:
    from huggingface_hub import hf_hub_download
    from llama_cpp import Llama

    path = hf_hub_download(repo_id=repo, filename=filename)
    return Llama(model_path=path, n_ctx=4096, verbose=False)


class LlamaBackend:
    """One shared model: serialised by a lock, rested by a circuit breaker after failures."""

    def __init__(
        self,
        repo: str | None = None,
        filename: str | None = None,
        *,
        loader: Callable[[str, str], Any] | None = None,
        lock_timeout_s: float = 30.0,
        cooldown_s: float = 300.0,
        failure_threshold: int = 2,
        max_tokens: int = 512,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.repo = repo or os.environ.get("TRAILHEAD_LLM_REPO", DEFAULT_REPO)
        self.filename = filename or os.environ.get("TRAILHEAD_LLM_FILE", DEFAULT_FILE)
        self._loader = loader
        self._lock = threading.Lock()
        self._lock_timeout_s = lock_timeout_s
        self._cooldown_s = cooldown_s
        self._failure_threshold = failure_threshold
        self._max_tokens = max_tokens
        self._clock = clock
        self._failures = 0
        self._open_until_s = 0.0
        self._model: Any = None

    def available(self) -> bool:
        """True if a call is worth attempting; does not load or download the model."""
        if self._clock() < self._open_until_s:
            return False
        return self._loader is not None or importlib.util.find_spec("llama_cpp") is not None

    def _record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._failure_threshold:
            self._open_until_s = self._clock() + self._cooldown_s
            log.warning("language model resting for %.0f s after failures", self._cooldown_s)

    def stream(self, messages: Sequence[Message]) -> Iterator[str]:
        """Yield text fragments of the reply to `messages` (OpenAI-style role/content)."""
        if not self.available():
            raise ModelUnavailable("llama-cpp-python is not installed or the model is resting")
        if not self._lock.acquire(timeout=self._lock_timeout_s):
            raise ModelUnavailable("the model is busy with another request")
        try:
            if self._model is None:
                self._model = (self._loader or _load_llama)(self.repo, self.filename)
            chunks = self._model.create_chat_completion(
                messages=list(messages),
                max_tokens=self._max_tokens,
                temperature=0.2,
                stream=True,
            )
            produced = False
            for chunk in chunks:
                text = chunk["choices"][0]["delta"].get("content")
                if text:
                    produced = True
                    yield text
            if not produced:
                raise ModelUnavailable("the model returned no text")
            self._failures = 0
        except ModelUnavailable:
            self._record_failure()
            raise
        except Exception as exc:  # third-party code raises many types
            log.exception("language model failed")
            self._record_failure()
            raise ModelUnavailable(f"language model failed: {exc}") from exc
        finally:
            self._lock.release()


@lru_cache(maxsize=1)
def default_backend() -> LlamaBackend:
    """The process-wide backend, so that only one model is ever loaded."""
    return LlamaBackend()
