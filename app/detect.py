"""Pure comparison logic: no Docker, no network, no clock. Easy to test."""

from __future__ import annotations

from .config import Config
from .model import ContainerInfo, CrashLoop, Report


def newest_loop(times: list[float], count: int, window: int) -> tuple[float, float] | None:
    """Find the newest run of `count` crashes that fit into `window` seconds.

    Returns (first, last) of that run, or None.
    """
    ordered = sorted(times)
    for i in range(len(ordered) - count, -1, -1):
        if ordered[i + count - 1] - ordered[i] <= window:
            return ordered[i], ordered[i + count - 1]
    return None


def evaluate_crash_loop(
    times: list[float], marker: float | None, count: int, window: int
) -> tuple[tuple[float, float, int] | None, float | None]:
    """Decide whether the crashes of one container form a new loop to report.

    A loop is reported once. Crashes that follow a reported loop without a
    pause longer than `window` belong to the same loop and stay quiet. The
    marker (time of the last crash already accounted for) moves along.

    Returns ((first, last, crashes) or None, new marker).
    """
    fresh = sorted(t for t in times if marker is None or t > marker)
    if not fresh:
        return None, marker
    if marker is not None and fresh[0] - marker <= window:
        return None, fresh[-1]  # the loop we already told you about continues
    loop = newest_loop(fresh, count, window)
    if loop is None:
        return None, marker  # a few crashes, but not a loop (yet)
    first = loop[0]
    return (first, fresh[-1], sum(1 for t in fresh if t >= first)), fresh[-1]


def diff(
    prev: dict[str, ContainerInfo], cur: dict[str, ContainerInfo], cfg: Config
) -> Report:
    """Compare two container lists. Categories switched off are left out."""
    report = Report()

    for name in sorted(cur.keys() - prev.keys()):
        if cfg.notify_new:
            report.new.append(cur[name])
    for name in sorted(prev.keys() - cur.keys()):
        if cfg.notify_missing:
            report.missing.append(prev[name])

    for name in sorted(cur.keys() & prev.keys()):
        before, now = prev[name], cur[name]
        if cfg.notify_stopped:
            if before.is_up and not now.is_up:
                report.stopped.append(now)
            elif not before.is_up and now.is_up:
                report.started.append(now)
        if cfg.notify_health:
            if now.health == "unhealthy" and before.health != "unhealthy":
                report.unhealthy.append(now)
            elif now.health == "healthy" and before.health == "unhealthy":
                report.healthy_again.append(now)
        if cfg.notify_image and before.image_id != now.image_id:
            report.image_changed.append((before, now))

    return report


def find_crash_loops(
    crashes: dict[str, list[float]],
    markers: dict[str, float],
    cfg: Config,
    last_exit_code,
) -> tuple[list[CrashLoop], dict[str, float]]:
    """Evaluate all containers. Returns (loops to report, updated markers)."""
    loops: list[CrashLoop] = []
    new_markers: dict[str, float] = {}
    for name in sorted(crashes):
        found, marker = evaluate_crash_loop(
            crashes[name], markers.get(name), cfg.crash_loop_count, cfg.crash_loop_window
        )
        if marker is not None:
            new_markers[name] = marker
        if found:
            first, last, total = found
            loops.append(CrashLoop(name, total, first, last, last_exit_code(name)))
    return loops, new_markers
