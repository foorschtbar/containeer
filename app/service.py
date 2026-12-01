"""The check itself and the scheduling loop around it."""

from __future__ import annotations

import logging
import signal
import threading
import time
from datetime import datetime

import docker
from croniter import croniter

from .config import Config
from .detect import diff, find_crash_loops
from .docker_source import CrashWatcher, host_name, take_snapshot
from .notify import Notifier, NotifyError, TelegramNotifier
from .render import render_baseline, render_report
from .state import StateStore

log = logging.getLogger(__name__)


def run_check(
    client,
    cfg: Config,
    store: StateStore,
    notifier: Notifier | None,
    *,
    dry_run: bool = False,
    now: float | None = None,
) -> str | None:
    """Compare the current containers with the saved list and report changes.

    The saved list only moves forward after the message was delivered, so a
    failed delivery is simply retried at the next check. Returns the message
    text that was (or, for a dry run, would be) sent, or None if there was
    nothing to say.
    """
    now = time.time() if now is None else now
    current = take_snapshot(client, cfg)
    host = host_name(client, cfg)

    with store.lock:
        state = store.state
        initialized = state.initialized
        previous = dict(state.containers)
        since = state.last_check

    markers: dict[str, float] = {}
    if not initialized:
        text: str | None = render_baseline(current, host)
    else:
        report = diff(previous, current, cfg)
        # Crash loops are evaluated even when switched off, so that turning
        # them on later does not dump old crashes on you.
        loops, markers = find_crash_loops(
            store.crashes_snapshot(), dict(state.markers), cfg, store.last_exit_code
        )
        if cfg.notify_crash_loop:
            report.crash_loops = loops
        text = None if report.is_empty() else render_report(report, host, since, cfg.tz)

    if dry_run:
        return text

    if text is not None:
        assert notifier is not None
        notifier.send(text)  # raises NotifyError: nothing is committed then
    store.commit_check(current, markers, now, cfg.crash_loop_window)
    return text


def _wait_until(stop: threading.Event, target: datetime, tz) -> bool:
    """Sleep until `target`. Returns True if asked to stop meanwhile."""
    while not stop.is_set():
        remaining = (target - datetime.now(tz)).total_seconds()
        if remaining <= 0:
            return False
        stop.wait(min(remaining, 60))
    return True


def serve(cfg: Config) -> None:
    cfg.require_telegram()
    client = docker.from_env()
    client.ping()
    store = StateStore(cfg.state_path)
    notifier = TelegramNotifier(cfg)

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    watcher = CrashWatcher(docker.from_env, store, cfg)
    watcher.start()

    schedule = croniter(cfg.check_cron, datetime.now(cfg.tz))
    log.info(
        "containeer started: checking on schedule %r (%s), %d containers known",
        cfg.check_cron,
        cfg.tz.key,
        len(store.state.containers),
    )

    if not store.state.initialized:
        _safe_check(client, cfg, store, notifier)  # first run: baseline right away

    while not stop.is_set():
        target = schedule.get_next(datetime)
        log.info("next check at %s", target.strftime("%Y-%m-%d %H:%M %Z"))
        if _wait_until(stop, target, cfg.tz):
            break
        _safe_check(client, cfg, store, notifier)

    watcher.stop()
    with store.lock:
        store.save()
    log.info("containeer stopped")


def _safe_check(client, cfg: Config, store: StateStore, notifier: Notifier) -> None:
    try:
        text = run_check(client, cfg, store, notifier)
        log.info("check done: %s", "message sent" if text else "no changes")
    except NotifyError as exc:
        log.error("check not committed, will retry at the next check: %s", exc)
    except Exception:  # noqa: BLE001 - one failed check must not stop the service
        log.exception("check failed")
