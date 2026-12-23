"""Let a request hurry a background loop along instead of waiting for its next turn."""
from __future__ import annotations

import asyncio


class Wake:
    """A sleep that another thread can cut short.

    The loop calls :meth:`sleep`; anything else, usually a request handler running in a
    worker thread, calls :meth:`wake`. Without a running loop ``wake`` does nothing. A wake
    that arrives while the loop is busy is kept, so its next ``sleep`` returns at once.
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._event: asyncio.Event | None = None

    def wake(self) -> None:
        loop, event = self._loop, self._event
        if loop is None or event is None:
            return
        try:
            loop.call_soon_threadsafe(event.set)
        except RuntimeError:  # that loop has been closed: the app is shutting down
            pass

    async def sleep(self, seconds: float) -> bool:
        """Wait ``seconds``, or less when woken. True means woken."""
        loop = asyncio.get_running_loop()
        if self._loop is not loop or self._event is None:
            self._loop, self._event = loop, asyncio.Event()
        event = self._event
        sleeper = asyncio.ensure_future(asyncio.sleep(seconds))
        waker = asyncio.ensure_future(event.wait())
        try:
            await asyncio.wait({sleeper, waker}, return_when=asyncio.FIRST_COMPLETED)
            woken = event.is_set()
            event.clear()
            if not woken:
                sleeper.result()  # a cancelled or failed sleep must not look like a normal one
            return woken
        finally:
            sleeper.cancel()
            waker.cancel()
