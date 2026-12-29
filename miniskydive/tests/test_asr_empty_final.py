# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Regression coverage for final and partial WebSocket ASR segments."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from skydive_agent.audio.asr import WebSocketStreamingASR, clean_asr_transcript
from skydive_agent.config import ASRConfig


def _transcribe(*messages):
    ws = AsyncMock()
    ws.__aiter__.return_value = [json.dumps(message) for message in messages]
    asr = WebSocketStreamingASR(
        ASRConfig(api_key_cleared=True), connect=AsyncMock(return_value=ws)
    )
    result = asyncio.run(asr.transcribe(bytes(3200), 16000))
    assert result.is_final
    return result.text


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ([{"partial": "clock"}, {"text": "", "is_final": True}], ""),
        ([{"partial": "clock"}, {"text": " \t", "is_final": True}], ""),
        (
            [
                {"text": "first", "is_final": True},
                {"text": "second", "is_final": True},
                {"partial": "drop"},
                {"text": "", "is_final": True},
            ],
            "first second",
        ),
        ([{"partial": "draft"}, {"partial": "last draft"}], "last draft"),
        ([{"partial": "draft"}, {"type": "final"}], "draft"),
        ([{"text": "draft", "final": False}, {"text": "done", "final": True}], "done"),
        ([{"final": "done"}, {"partial": "draft"}, {"final": ""}], "done"),
        ([{"text": "show", "is_final": True}], "show"),
        (
            [
                {
                    "text": "language Chinese<asr_text>打开设置</asr_text>",
                    "is_final": True,
                }
            ],
            "打开设置",
        ),
        (
            [
                {
                    "text": "<|zh|><|NEUTRAL|><|Speech|><|woitn|>打开设置",
                    "is_final": True,
                }
            ],
            "打开设置",
        ),
        ([{"text": "<|zh|><|NEUTRAL|><|Speech|>", "is_final": True}], ""),
    ],
)
def test_websocket_transcript_segments(messages, expected):
    assert _transcribe(*messages) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("language Chinese<asr_text>打开设置</asr_text>", "打开设置"),
        ("<|zh|><|NEUTRAL|><|Speech|><|woitn|>打开副屏终端", "打开副屏终端"),
        ("打开 <|en|>设置", "打开 设置"),
        ("", ""),
    ],
)
def test_clean_asr_transcript(raw, expected):
    assert clean_asr_transcript(raw) == expected
