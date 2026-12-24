"""Simulate opt-in and local change order separately from the data channel."""
from dataclasses import dataclass, field
from pathlib import Path
import sys
from typing import Union

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))
from clipboard_image import Bitmap
from share_channel import valid_content


@dataclass(frozen=True)
class Change:
    session: object
    sequence: int
    content: Union[str, Bitmap] = field(repr=False)


class ClipboardPair:
    """Simulate two consenting endpoints and a fresh session on every reconnect."""

    def __init__(self):
        self.enabled = {"mac": False, "windows": False}
        self.connected = False
        self._reset()

    def _reset(self):
        self._session = object()
        self._sequence = 0
        self._pending = None

    def connect(self, connected):
        self.connected = bool(connected)
        self._reset()

    def toggle(self, side, enabled):
        if side not in self.enabled:
            raise ValueError("unknown endpoint")
        self.enabled[side] = bool(enabled)
        self._reset()

    def copy(self, side, content, *, remote_write=False, sensitive=False):
        if side not in self.enabled or remote_write:
            return None
        self._pending = None
        if not self.connected or not all(self.enabled.values()) or sensitive:
            return None
        if not valid_content(content):
            return None
        self._sequence += 1
        self._pending = (side, self._sequence)
        return Change(self._session, self._sequence, content)

    def deliver(self, side, change):
        if (side not in self.enabled or not self.connected or not all(self.enabled.values())
                or not isinstance(change, Change) or change.session is not self._session
                or self._pending is None or self._pending[0] == side
                or self._pending[1] != change.sequence):
            return None
        self._pending = None
        return change.content
