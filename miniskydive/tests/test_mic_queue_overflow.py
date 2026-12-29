# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Microphone bursts may outpace the consumer without surfacing QueueFull errors."""

import asyncio
import sys
import types

import pytest

from skydive_agent.audio.mic import enqueue_audio_chunk, iter_microphone_pcm16


def _chunk(value: int) -> bytes:
    return value.to_bytes(2, "little")


def test_enqueue_audio_chunk_drops_when_full():
    async def run():
        queue = asyncio.Queue(maxsize=1)
        enqueue_audio_chunk(queue, _chunk(1))
        enqueue_audio_chunk(queue, _chunk(2))
        assert await queue.get() == _chunk(1)
        assert queue.empty()

    asyncio.run(run())


@pytest.mark.parametrize("burst", [127, 128, 140])
def test_microphone_drops_overflow_without_loop_errors(monkeypatch, burst):
    cb = None

    class FakeRawInputStream:
        def __init__(self, *, callback: object, **_kwargs):
            nonlocal cb
            cb = callback

        def __enter__(self):
            for value in range(burst):
                cb(_chunk(value), 128, None, None)
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        types.SimpleNamespace(RawInputStream=FakeRawInputStream),
    )

    async def run():
        errors = []
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, ctx: errors.append(ctx.get("exception"))
        )
        chunks = iter_microphone_pcm16()
        kept = min(burst, 128)
        got = [await anext(chunks) for _ in range(kept)]
        cb(_chunk(999), 128, None, None)
        got.append(await anext(chunks))
        await chunks.aclose()
        assert got == [_chunk(value) for value in range(kept)] + [_chunk(999)]
        assert errors == []

    asyncio.run(asyncio.wait_for(run(), timeout=5))
