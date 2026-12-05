"""WebSocket stream of simulated live calls for the console's live wall.

``/v1/stream?n=50&speed=20`` plays ``n`` sample calls at once, ``speed`` times faster than real
time, and sends one event per decided turn, then one per finished call. Text is masked.
"""

import asyncio
import itertools
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from callguard.bench.streaming import simulate

if TYPE_CHECKING:
    from callguard.api.app import Service

MAX_CALLS = 200
MAX_SPEED = 200.0


def register_stream(app: FastAPI, service: "Service") -> None:
    """Add the ``/v1/stream`` WebSocket to the app."""

    @app.websocket("/v1/stream")
    async def stream(
        socket: WebSocket, n: int = 50, speed: float = 20.0, lang: str = "all"
    ) -> None:
        await socket.accept()
        if not service.sample:
            await socket.send_json({"error": "no sample calls in data/sample"})
            await socket.close()
            return
        n = max(1, min(n, MAX_CALLS))
        speed = max(1.0, min(speed, MAX_SPEED))
        # lang: all, en or hi-en (the language_hint of the sample calls).
        pool = [c for c in service.sample if lang == "all" or c.language_hint == lang]
        calls = list(itertools.islice(itertools.cycle(pool or service.sample), n))
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def run() -> None:
            summary = await simulate(
                calls, service.store.current, service.model, n, speed, queue.put_nowait
            )
            await queue.put({"done": True, "summary": summary})
            await queue.put(None)

        task = asyncio.create_task(run())
        try:
            while (event := await queue.get()) is not None:
                await socket.send_json(event)
            await socket.close()
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
