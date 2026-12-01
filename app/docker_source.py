"""Everything that talks to the Docker daemon."""

from __future__ import annotations

import fnmatch
import logging
import threading
import time
from typing import Callable

from .config import Config
from .model import ContainerInfo
from .state import StateStore

log = logging.getLogger(__name__)

IGNORE_LABEL = "containeer.ignore"

# A crash is a "die" event with a non-zero exit code that was not preceded by
# a "kill" event. Docker sends "kill" for `docker stop`, `restart` and `kill`
# (stop sends SIGTERM first, SIGKILL after the grace period), so anything
# done on purpose by you or by Compose is excluded. This is how long after
# such a signal a "die" still counts as the result of it.
KILL_GRACE = 120


def is_ignored(name: str, labels: dict | None, cfg: Config) -> bool:
    if labels and str(labels.get(IGNORE_LABEL, "")).lower() == "true":
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in cfg.ignore_patterns)


def _container_name(names: list[str]) -> str:
    # Names look like "/web" (own name) or "/other/alias" (link alias).
    own = [n for n in names if n.count("/") == 1]
    return (own or names)[0].lstrip("/").split("/")[-1]


def _health(status: str) -> str | None:
    if "(unhealthy)" in status:
        return "unhealthy"
    if "(healthy)" in status:
        return "healthy"
    return None  # no healthcheck, or still starting


def take_snapshot(client, cfg: Config) -> dict[str, ContainerInfo]:
    """List all containers (running or not), without the ignored ones."""
    result: dict[str, ContainerInfo] = {}
    for raw in client.api.containers(all=True):
        name = _container_name(raw.get("Names") or [raw["Id"][:12]])
        if is_ignored(name, raw.get("Labels"), cfg):
            continue
        result[name] = ContainerInfo(
            name=name,
            id=raw["Id"],
            image=raw.get("Image", ""),
            image_id=raw.get("ImageID", ""),
            state=raw.get("State", ""),
            health=_health(raw.get("Status", "")),
        )
    return result


def host_name(client, cfg: Config) -> str:
    if cfg.host_name:
        return cfg.host_name
    try:
        return client.info().get("Name", "") or "docker"
    except Exception:  # noqa: BLE001 - a name is cosmetic
        return "docker"


class CrashWatcher(threading.Thread):
    """Listens to Docker events and records crashes in the state store."""

    def __init__(self, client_factory: Callable[[], object], store: StateStore, cfg: Config):
        super().__init__(name="crash-watcher", daemon=True)
        self._client_factory = client_factory
        self._store = store
        self._cfg = cfg
        self._kills: dict[str, float] = {}  # container id -> time of last kill
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        delay = 2.0
        while not self._halt.is_set():
            try:
                self._watch()
                delay = 2.0
            except Exception as exc:  # noqa: BLE001 - keep the watcher alive
                log.warning("Docker event stream lost (%s); retrying in %.0fs", exc, delay)
            if self._halt.wait(delay):
                return
            delay = min(delay * 2, 60.0)

    def _watch(self) -> None:
        client = self._client_factory()
        since = self._store.state.last_event
        # Catch up on events missed while containeer was not running. The
        # daemon only keeps a limited history, so this is best effort.
        kwargs = {"since": int(since)} if since else {}
        stream = client.events(
            decode=True,
            filters={"type": "container", "event": ["die", "kill"]},
            **kwargs,
        )
        log.info("listening for container crashes")
        for event in stream:
            if self._halt.is_set():
                return
            self.handle(event)

    def handle(self, event: dict) -> None:
        """Process one Docker event. Public so tests can feed events directly."""
        actor = event.get("Actor") or {}
        attrs = actor.get("Attributes") or {}
        name = attrs.get("name")
        container_id = actor.get("ID") or event.get("id", "")
        action = event.get("Action") or event.get("status", "")
        when = event["timeNano"] / 1e9 if "timeNano" in event else float(event.get("time", time.time()))
        if not name:
            return

        self._store.note_event(when)

        if action == "kill":
            self._kills[container_id] = when
            self._kills = {i: t for i, t in self._kills.items() if when - t < KILL_GRACE * 2}
            return
        if action != "die":
            return

        try:
            exit_code = int(attrs.get("exitCode", "0"))
        except ValueError:
            return
        if exit_code == 0:
            return  # a clean exit is not a crash
        killed_at = self._kills.get(container_id)
        if killed_at is not None and 0 <= when - killed_at <= KILL_GRACE:
            return  # stopped or killed on purpose
        if is_ignored(name, attrs, self._cfg):
            return
        if self._store.add_crash(name, when, exit_code):
            log.info("crash recorded: %s exited with code %s", name, exit_code)
