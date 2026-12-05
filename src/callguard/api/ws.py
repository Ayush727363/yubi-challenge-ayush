"""WebSocket stream of simulated live calls for the console's live wall.

``/v1/stream?n=50&speed=20`` plays ``n`` sample calls at once, ``speed`` times faster than real
time. Each message is a list of events: one per decided turn, one per finished call, and finally
``{"done": true, "summary": ...}``. Text is masked.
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
        # lang: all (the mixed sample), en or hi-en (calls entirely in that language).
        pool = service.calls_in(lang)
        # A call played twice gets its own id, so a client never merges two plays into one line.
        calls = [
            call if i < len(pool) else call.model_copy(update={"call_id": f"{call.call_id}-{i}"})
            for i, call in enumerate(itertools.islice(itertools.cycle(pool), n))
        ]
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def run() -> None:
            summary = await simulate(
                calls, service.store.current, service.model, n, speed, queue.put_nowait
            )
            await queue.put({"done": True, "summary": summary})
            await queue.put(None)

        task = asyncio.create_task(run())
        try:
            finished = False
            while not finished:
                # Everything decided since the last message goes out as one batch, so a slow reader
                # costs one send per batch instead of one per turn.
                batch = [await queue.get()]
                while not queue.empty():
                    batch.append(queue.get_nowait())
                finished = batch[-1] is None
                events = [event for event in batch if event is not None]
                if events:
                    await socket.send_json(events)
            await socket.close()
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
