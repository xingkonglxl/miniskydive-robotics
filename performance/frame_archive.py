"""Bounded in-memory archive of simulator frames from the current reset."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


DEFAULT_MAX_FRAMES = 32
DEFAULT_MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class ArchivedFrame:
    """One immutable simulator observation retained for read-only recall."""

    frame: str
    sequence: int
    tool: str
    image: bytes
    issue: str | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "sequence": self.sequence,
            "tool": self.tool,
            "error": self.issue,
        }


class FrameArchive:
    """Keep only frames produced by the active reset, with size and count caps."""

    def __init__(
        self,
        *,
        max_frames: int = DEFAULT_MAX_FRAMES,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        if max_frames < 2:
            raise ValueError("max_frames must be at least 2")
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self.max_frames = max_frames
        self.max_bytes = max_bytes
        self._frames: dict[str, ArchivedFrame] = {}
        self.reset()

    @property
    def current(self) -> ArchivedFrame | None:
        return next(reversed(self._frames.values()), None)

    def __len__(self) -> int:
        return len(self._frames)

    def reset(self) -> None:
        """Invalidate every prior frame and start a clean reset."""
        self._sequence = 0
        self._bytes = 0
        self._frames.clear()

    def add(
        self,
        frame: str,
        image: bytes,
        *,
        tool: str,
        issue: str | None = None,
    ) -> ArchivedFrame:
        if not isinstance(frame, str) or not frame or any(c.isspace() for c in frame):
            raise ValueError("frame id must be a non-empty token")
        if frame in self._frames:
            raise ValueError("duplicate frame id")
        if not isinstance(image, bytes) or not image:
            raise ValueError("frame image must be non-empty JPEG bytes")
        if len(image) > self.max_bytes:
            raise ValueError("frame image exceeds archive byte budget")
        self._sequence += 1
        record = ArchivedFrame(
            frame=frame,
            sequence=self._sequence,
            tool=tool,
            image=image,
            issue=issue,
        )
        self._frames[frame] = record
        self._bytes += len(image)
        self._trim()
        return record

    def resolve(self, frames: list[str]) -> list[ArchivedFrame]:
        """Resolve 1–2 earlier frame ids in chronological order without changing state."""
        if not 1 <= len(frames) <= 2:
            raise ValueError("recall requires 1–2 earlier frame ids")
        if any(not isinstance(frame, str) or not frame for frame in frames):
            raise ValueError("frame id must be a non-empty string")
        if len(set(frames)) != len(frames):
            raise ValueError("duplicate frame id in recall request")
        current = self.current
        if current is not None and current.frame in frames:
            raise ValueError("the current frame is appended automatically")
        missing = [frame for frame in frames if frame not in self._frames]
        if missing:
            available = ", ".join(self._frames) or "none"
            raise ValueError(
                f"frame unavailable or expired; available frames: {available}"
            )
        return sorted(
            (self._frames[frame] for frame in frames), key=lambda item: item.sequence
        )

    def _trim(self) -> None:
        # add() rejects a single frame larger than the entire byte budget.
        # Removing the oldest entry therefore always preserves the newest.
        while len(self._frames) > self.max_frames or self._bytes > self.max_bytes:
            removed = self._frames.pop(next(iter(self._frames)))
            self._bytes -= len(removed.image)
