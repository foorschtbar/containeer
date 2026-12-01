"""Persistent state: the last known container list and the crash log.

The file is written atomically (temp file + rename), so a crash or power
loss can never leave a half-written state behind. A corrupt file is moved
aside instead of being overwritten, so nothing is lost silently.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass, field

from .model import ContainerInfo

log = logging.getLogger(__name__)

STATE_VERSION = 1
MARKER_MAX_AGE = 30 * 86400  # forget "loop already reported" marks after 30 days


@dataclass
class State:
    initialized: bool = False  # False until the first check has been delivered
    containers: dict[str, ContainerInfo] = field(default_factory=dict)
    # name -> [[unix time, exit code], ...]
    crashes: dict[str, list[list[float]]] = field(default_factory=dict)
    # name -> time of the last crash of a crash loop that was already reported
    markers: dict[str, float] = field(default_factory=dict)
    last_check: float | None = None
    last_event: float | None = None  # newest Docker event seen, for catch-up

    def to_dict(self) -> dict:
        return {
            "version": STATE_VERSION,
            "initialized": self.initialized,
            "containers": {n: c.to_dict() for n, c in self.containers.items()},
            "crashes": self.crashes,
            "markers": self.markers,
            "last_check": self.last_check,
            "last_event": self.last_event,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "State":
        return cls(
            initialized=bool(data.get("initialized", False)),
            containers={
                n: ContainerInfo.from_dict(c) for n, c in data.get("containers", {}).items()
            },
            crashes={n: [list(e) for e in v] for n, v in data.get("crashes", {}).items()},
            markers={n: float(t) for n, t in data.get("markers", {}).items()},
            last_check=data.get("last_check"),
            last_event=data.get("last_event"),
        )


class StateStore:
    """Thread-safe holder of the State, shared by the checker and the event watcher."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.RLock()
        self.state = self._load()

    # -- persistence -------------------------------------------------------

    def _load(self) -> State:
        try:
            with open(self.path, encoding="utf-8") as handle:
                return State.from_dict(json.load(handle))
        except FileNotFoundError:
            return State()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            aside = f"{self.path}.corrupt"
            log.error("state file %s is unreadable (%s); moving it to %s", self.path, exc, aside)
            try:
                os.replace(self.path, aside)
            except OSError:
                log.exception("could not move the unreadable state file aside")
            return State()

    def save(self) -> None:
        with self.lock:
            directory = os.path.dirname(self.path) or "."
            os.makedirs(directory, exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.state.to_dict(), handle, indent=1, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)

    # -- used by the event watcher ------------------------------------------

    def add_crash(self, name: str, when: float, exit_code: int) -> bool:
        """Record a crash and persist it. Returns False for a duplicate."""
        with self.lock:
            entries = self.state.crashes.setdefault(name, [])
            if any(abs(e[0] - when) < 0.001 for e in entries):
                return False  # replayed by the catch-up after a restart
            entries.append([when, exit_code])
            self._bump_last_event(when)
            self.save()
            return True

    def note_event(self, when: float) -> None:
        with self.lock:
            self._bump_last_event(when)

    def _bump_last_event(self, when: float) -> None:
        if self.state.last_event is None or when > self.state.last_event:
            self.state.last_event = when

    # -- used by the checker -------------------------------------------------

    def crashes_snapshot(self) -> dict[str, list[float]]:
        with self.lock:
            return {n: [e[0] for e in v] for n, v in self.state.crashes.items()}

    def last_exit_code(self, name: str) -> int:
        with self.lock:
            entries = self.state.crashes.get(name) or [[0, 0]]
            return int(max(entries, key=lambda e: e[0])[1])

    def commit_check(
        self,
        containers: dict[str, ContainerInfo],
        markers: dict[str, float],
        now: float,
        crash_window: int,
    ) -> None:
        """Make a delivered check the new baseline. Called only after sending."""
        with self.lock:
            st = self.state
            st.initialized = True
            st.containers = dict(containers)
            st.markers.update(markers)
            st.last_check = now
            # A crash older than the window can no longer be part of a future
            # loop, and everything older was just evaluated.
            cutoff = now - crash_window
            st.crashes = {
                n: kept
                for n, v in st.crashes.items()
                if (kept := [e for e in v if e[0] >= cutoff])
            }
            st.markers = {n: t for n, t in st.markers.items() if now - t < MARKER_MAX_AGE}
            self.save()
