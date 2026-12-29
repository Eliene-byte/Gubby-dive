"""Bridge between Qt's event loop and asyncio.

All network work (LLM, STT, TTS) is written as coroutines. This bus owns a
background asyncio loop and marshals results back to the GUI thread through
queued Qt signals, so the interface never blocks on I/O.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from concurrent.futures import Future
from typing import Any, Callable, Dict, Optional, Tuple

from PySide6.QtCore import QObject, Signal

DoneCallback = Optional[Callable[[Any], None]]
ErrorCallback = Optional[Callable[[str], None]]


class AsyncBus(QObject):
    """Runs coroutines on a private loop and delivers results on the GUI thread."""

    _done = Signal(str, object)
    _failed = Signal(str, str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="gubby-asyncio", daemon=True
        )
        self._thread.start()
        self._callbacks: Dict[str, Tuple[DoneCallback, ErrorCallback]] = {}
        self._futures: Dict[str, Future] = {}
        self._done.connect(self._on_done)
        self._failed.connect(self._on_failed)

    # ------------------------------------------------------------------ api
    def submit(
        self,
        coro,
        on_done: DoneCallback = None,
        on_error: ErrorCallback = None,
        key: Optional[str] = None,
    ) -> str:
        """Schedule ``coro`` and call the callbacks on the GUI thread."""
        task_key = key or uuid.uuid4().hex
        self._callbacks[task_key] = (on_done, on_error)
        future = asyncio.run_coroutine_threadsafe(self._run(task_key, coro), self._loop)
        self._futures[task_key] = future
        return task_key

    def call_blocking(
        self,
        func: Callable[..., Any],
        *args: Any,
        on_done: DoneCallback = None,
        on_error: ErrorCallback = None,
        **kwargs: Any,
    ) -> str:
        """Run a blocking function in the executor and report back asynchronously."""

        async def _wrapper():
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, lambda: func(*args, **kwargs))

        return self.submit(_wrapper(), on_done=on_done, on_error=on_error)

    def cancel(self, key: str) -> None:
        future = self._futures.pop(key, None)
        self._callbacks.pop(key, None)
        if future is not None:
            future.cancel()

    def is_running(self, key: str) -> bool:
        future = self._futures.get(key)
        return bool(future and not future.done())

    def shutdown(self) -> None:
        for future in list(self._futures.values()):
            future.cancel()
        self._futures.clear()
        self._callbacks.clear()
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)

    # -------------------------------------------------------------- internal
    async def _run(self, key: str, coro) -> None:
        try:
            result = await coro
        except asyncio.CancelledError:
            self._failed.emit(key, "Operação cancelada.")
            return
        except Exception as exc:  # surfaced to the UI as a friendly string
            message = str(exc).strip() or exc.__class__.__name__
            self._failed.emit(key, message)
            return
        self._done.emit(key, result)

    def _on_done(self, key: str, result: Any) -> None:
        self._futures.pop(key, None)
        callback, _ = self._callbacks.pop(key, (None, None))
        if callback is not None:
            try:
                callback(result)
            except Exception:
                pass

    def _on_failed(self, key: str, message: str) -> None:
        self._futures.pop(key, None)
        _, callback = self._callbacks.pop(key, (None, None))
        if callback is not None:
            try:
                callback(message)
            except Exception:
                pass
