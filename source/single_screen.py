"""Single-display candidate. One Windows input owner, explicit focus only.

All controller methods are serialized on the UI owner. Monitor I/O must run on a
worker, never an input callback. A new controller is required for a new session.
This module registers no hotkeys, starts no input capture and touches no display.
"""
from dataclasses import dataclass
from enum import Enum, auto
from uuid import UUID, uuid4

from bridge import Edge, ReturnEdge


@dataclass(frozen=True)
class Shortcut:
    modifiers: frozenset = frozenset(("Ctrl","Shift"))
    key: str = "F10"

    def __post_init__(self):
        if (type(self.modifiers) is not frozenset or len(self.modifiers) != 2 or
                not self.modifiers.issubset({"Ctrl","Shift","Alt"}) or
                self.key not in set("ABCDEFGHIJKLMNOPQRSTUVWXYZ") | {f"F{i}" for i in range(1,12)}):
            raise ValueError("Use two modifiers and a letter or F1–F11")

    def matches(self, modifiers, key, *, repeat=False, composing=False, alt_graph=False):
        return (not repeat and not composing and not alt_graph and
                modifiers == self.modifiers and key == self.key)


@dataclass(frozen=True)
class MonitorMap:
    identity: str
    windows: int
    mac: int
    tested_to_mac: bool = False
    tested_to_windows: bool = False

    def __post_init__(self):
        if (not isinstance(self.identity, str) or not self.identity.strip() or
                any(type(code) is not int or not 1 <= code <= 255
                    for code in (self.windows, self.mac)) or self.windows == self.mac):
            raise ValueError("Select one monitor and two distinct confirmed inputs")

    @property
    def automatic(self):
        return self.tested_to_mac is True and self.tested_to_windows is True


class Focus(Enum):
    WINDOWS = auto()
    TO_MAC = auto()
    MAC = auto()
    TO_WINDOWS = auto()
    RECOVERY = auto()


@dataclass(frozen=True)
class Switch:
    id: UUID
    monitor: str
    target: int
    expires: float


class SingleScreen:
    """Switch only on explicit requests, never because of a pointer or file edge."""
    def __init__(self, profile):
        self.profile = profile
        self.phase = Focus.WINDOWS
        self.pending = None
        self.paired = self.input_ready = self.audio_ready = self.sound = False
        self.edge = Edge(crossing=False)
        self.return_edge = ReturnEdge(crossing=False)

    @property
    def keyboard_mouse_target(self):
        return "mac" if self.phase == Focus.MAC else "windows"

    @property
    def audio_route(self):
        if self.phase == Focus.MAC and self.paired and self.sound and self.audio_ready:
            return "mac-to-windows"
        return None

    @property
    def allow_file_crossing(self):
        return False

    def accept_session(self, *, paired, remote_ready, agreed_single_screen, windows_owns_input):
        if self.phase != Focus.WINDOWS:
            raise RuntimeError("Recover local focus before changing sessions")
        self.paired = paired is True
        self.input_ready = all(flag is True for flag in
                               (paired, remote_ready, agreed_single_screen, windows_owns_input))
        self.sound = self.audio_ready = False

    def set_sound(self, enabled, *, both_ready):
        self.sound = enabled is True
        self.audio_ready = self.paired and both_ready is True

    def _request(self, target, now):
        self.pending = Switch(uuid4(), self.profile.identity, target, now+5)
        self.phase = Focus.TO_WINDOWS if target == self.profile.windows else Focus.TO_MAC
        return self.pending

    def toggle(self, now, *, observed_monitor, observed_input,
               repeated=False, keys_or_buttons_held=False):
        # The caller waits until the switch chord itself is released.
        if repeated or self.pending or keys_or_buttons_held:
            return None
        if self.phase not in (Focus.WINDOWS, Focus.MAC):
            return None
        if not self.profile.automatic or not self.paired or not self.input_ready:
            return None
        expected = self.profile.windows if self.phase == Focus.WINDOWS else self.profile.mac
        if observed_monitor != self.profile.identity or observed_input != expected:
            self.phase = Focus.RECOVERY
            return None
        target = self.profile.mac if self.phase == Focus.WINDOWS else self.profile.windows
        return self._request(target,now)

    def observed(self, token, now, monitor, code):
        """A write acknowledgment alone cannot prove the new input is active."""
        request = self.pending
        if not request or token != request.id:
            return False
        if now >= request.expires or monitor != request.monitor:
            self.recover()
            return False
        if code != request.target:
            return False
        self.pending = None
        if code == self.profile.windows:
            self.phase = Focus.WINDOWS
        elif self.paired and self.input_ready:
            self.phase = Focus.MAC
        else:
            self.recover()
            return False
        return True

    def tick(self, now):
        if self.pending and now >= self.pending.expires:
            self.recover()

    def recover(self):
        # Local keyboard/mouse first. A manual display button may still be needed.
        self.pending = None
        self.phase = Focus.RECOVERY

    def return_local(self, now, *, connected, monitor_reachable):
        """F12, stop, lock or disconnect. Never depend on monitor I/O to release input."""
        if not connected:
            self.paired = self.input_ready = self.sound = self.audio_ready = False
        if self.phase == Focus.WINDOWS:
            return None
        self.recover()
        if monitor_reachable and self.profile.automatic:
            return self._request(self.profile.windows,now)
        return None

    def confirm_local(self, monitor, code):
        if (self.phase == Focus.RECOVERY and monitor == self.profile.identity and
                code == self.profile.windows):
            self.phase = Focus.WINDOWS
            return True
        return False
