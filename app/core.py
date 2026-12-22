"""Runs the engine in a background thread and brings its answers to the window's thread."""
import asyncio
import logging
import threading

from PySide6.QtCore import QObject, Signal
from shiboken6 import isValid

from parser_core.engine import UserError
from parser_core.i18n import N_, tr

log = logging.getLogger(__name__)
OOPS = N_("Что-то пошло не так. Попробуйте ещё раз.")


class Core(QObject):
    event = Signal(str, object)
    _answer = Signal(object, object)

    def __init__(self, make_engine):
        """make_engine(emit) is called inside the background thread."""
        super().__init__()
        self._make_engine = make_engine
        self._loop: asyncio.AbstractEventLoop | None = None
        self._engine = None
        self._stop: asyncio.Event | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="core", daemon=True)
        self._answer.connect(self._deliver)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(10)

    def stop(self) -> None:
        if self._loop and self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(10)

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:
            log.exception("core stopped")
        finally:
            self._ready.set()

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._engine = self._make_engine(lambda kind, data=None: self.event.emit(kind, data))
        await self._engine.open()
        self._ready.set()
        await self._stop.wait()
        await self._engine.close()

    def ask(self, owner: QObject, method: str, *args, done=None, failed=None) -> None:
        """Calls an engine method. The answer is dropped if the owner is gone by then."""
        if not self._loop or not self._thread.is_alive():
            return
        future = asyncio.run_coroutine_threadsafe(getattr(self._engine, method)(*args),
                                                  self._loop)
        future.add_done_callback(
            lambda f: self._answer.emit((owner, method, done, failed), f))

    def _deliver(self, request, future) -> None:
        owner, method, done, failed = request
        if not isValid(owner) or future.cancelled():
            return
        error = future.exception()
        if error is None:
            if done:
                done(future.result())
            return
        if not isinstance(error, UserError):
            log.error("%s failed", method, exc_info=error)
        if failed:
            failed(str(error) if isinstance(error, UserError) else tr(OOPS))
