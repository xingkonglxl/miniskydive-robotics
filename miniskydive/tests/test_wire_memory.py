"""Keep all screenshots in memory without encoding discarded GPT history."""
import pytest

from skydive_agent.context.memory import SharedKVCacheMemory32K
from skydive_agent.llm.company_responses import convert
from skydive_agent.types import ScreenFrame


def history():
    memory = SharedKVCacheMemory32K("system")
    frames = [ScreenFrame(bytes([i]), 640, 360, seq=i) for i in range(1, 8)]
    memory.append_user("initial", frame=frames[0], pinned=True)
    memory.append_assistant("click 5 10")
    memory.append_user("first motion", frame=frames[1], extra_frames=frames[2:4])
    memory.append_assistant("wait 200")
    memory.append_user("newest motion", frame=frames[4], extra_frames=frames[5:])
    memory.append_assistant("done")
    memory.append_user("check the result")
    return memory


@pytest.mark.parametrize("limit", [None, 0, 1, 2, 3, 4, 5, 6, 7, 10])
def test_wire_view_matches_full_conversion_without_mutating_memory(limit):
    memory = history()
    original = memory.messages()
    expected = convert(original, image_limit=limit)
    wire = memory.messages(image_limit=limit)
    assert convert(wire) == convert(wire, image_limit=limit) == expected
    assert memory.messages() == original


def test_unused_frames_are_not_encoded(monkeypatch):
    memory = history()
    data_url = ScreenFrame.data_url
    encoded = []

    def observed(frame):
        encoded.append(frame.seq)
        return data_url(frame)

    monkeypatch.setattr(ScreenFrame, "data_url", observed)
    memory.messages(image_limit=2)
    assert sorted(encoded) == [5, 6, 7]  # Never truncate the freshest motion sequence.
    encoded.clear()
    memory.messages(image_limit=4)
    assert sorted(encoded) == [4, 5, 6, 7]
