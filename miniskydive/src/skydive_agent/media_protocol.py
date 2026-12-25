"""Shared binary media framing used by the native desktop clients."""

from __future__ import annotations

import asyncio
import json
import struct
import time
from dataclasses import replace
from typing import Any

from .types import ScreenFrame

MEDIA_HEADER = struct.Struct(">BdI")


class FramePublisher:
    """Assign frame IDs at publication time while keeping image and metadata paired."""

    def __init__(self, ws: Any, t0: float) -> None:
        self._ws = ws
        self._t0 = t0
        self._seq = 0
        self._lock = asyncio.Lock()
        self.latest: ScreenFrame | None = None

    async def publish(self, frame: ScreenFrame, event_type: str, **data: Any) -> None:
        # The passive capture loop and on-demand capture share this path. Keep
        # each JPEG and its reference serialized while websocket.send yields.
        async with self._lock:
            self._seq += 1
            frame = replace(frame, seq=self._seq)
            await self._ws.send(
                MEDIA_HEADER.pack(1, time.monotonic() - self._t0, frame.seq)
                + frame.jpeg_bytes
            )
            self.latest = frame
            await self._ws.send(
                json.dumps({"type": event_type, "data": {**data, "seq": frame.seq}})
            )
