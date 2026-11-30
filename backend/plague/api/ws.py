"""WebSocket endpoint ``/ws/sim`` (spec 8.4).

Server -> client JSON messages carry a ``type``: ``hello``, ``history``, ``selection`` (series
for a newly selected scope), ``frame`` (always followed by one binary message with the county
metrics, metric-major float32 little-endian, ``5 × C`` values), and ``event`` (with the event
kind in ``event``: intervention_started, intervention_ended, status, speed, outbreak_ended,
max_days_reached, error).

Client -> server: ``{"type": "select", "scope": "national" | "state:<fips>" | "county:<fips>"}``.
"""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from plague.runner import RunnerError

router = APIRouter()


@router.websocket("/ws/sim")
async def ws_sim(ws: WebSocket) -> None:
    await ws.accept()
    runner = ws.app.state.runner
    client = await runner.connect(ws)
    try:
        while True:
            msg = await ws.receive_json()
            if isinstance(msg, dict) and msg.get("type") == "select":
                try:
                    await runner.select(client, str(msg.get("scope", "national")))
                except RunnerError as e:
                    client.messages.append(
                        {"type": "event", "event": "error", "message": e.message}
                    )
                    client.wake.set()
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        with contextlib.suppress(Exception):
            await runner.disconnect(client)
