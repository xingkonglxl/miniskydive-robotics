from __future__ import annotations

import asyncio
import json
import time

from skydive_agent.media_protocol import MEDIA_HEADER, FramePublisher
from skydive_agent.types import ScreenFrame


def test_concurrent_frame_producers_send_distinct_paired_ids():
    async def check() -> None:
        first_binary_sent = asyncio.Event()
        unblock_first = asyncio.Event()
        sent: list[str | bytes] = []

        class BlockingSocket:
            async def send(self, value: str | bytes) -> None:
                sent.append(value)
                if len(sent) == 1:
                    first_binary_sent.set()
                    await unblock_first.wait()

        publisher = FramePublisher(BlockingSocket(), time.monotonic())
        streaming = ScreenFrame(
            jpeg_bytes=b"streaming-image", width=4, height=4, seq=90
        )
        requested = ScreenFrame(
            jpeg_bytes=b"requested-image", width=5, height=5, seq=91
        )

        streaming_task = asyncio.create_task(
            publisher.publish(streaming, "media.frame.meta", change_ratio=0.25)
        )
        await first_binary_sent.wait()
        requested_task = asyncio.create_task(
            publisher.publish(requested, "media.frame.result", request_id="r1", ok=True)
        )
        await asyncio.sleep(0)

        # The second producer must wait until the first binary/meta pair is complete.
        assert len(sent) == 1
        unblock_first.set()
        await asyncio.gather(streaming_task, requested_task)

        assert len(sent) == 4
        first_binary, first_meta_raw, second_binary, second_result_raw = sent
        assert isinstance(first_binary, bytes)
        assert isinstance(first_meta_raw, str)
        assert isinstance(second_binary, bytes)
        assert isinstance(second_result_raw, str)

        first_meta = json.loads(first_meta_raw)
        second_result = json.loads(second_result_raw)
        assert (
            MEDIA_HEADER.unpack_from(first_binary)[2] == first_meta["data"]["seq"] == 1
        )
        assert (
            MEDIA_HEADER.unpack_from(second_binary)[2]
            == second_result["data"]["seq"]
            == 2
        )
        assert first_binary[MEDIA_HEADER.size :] == streaming.jpeg_bytes
        assert second_binary[MEDIA_HEADER.size :] == requested.jpeg_bytes
        assert first_meta["type"] == "media.frame.meta"
        assert first_meta["data"]["change_ratio"] == 0.25
        assert second_result["type"] == "media.frame.result"
        assert second_result["data"]["request_id"] == "r1"
        assert second_result["data"]["ok"] is True
        assert publisher.latest is not None
        assert publisher.latest.seq == 2
        assert publisher.latest.jpeg_bytes == requested.jpeg_bytes

    asyncio.run(check())
