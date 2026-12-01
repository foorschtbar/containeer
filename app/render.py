"""Turns a Report into message text (Telegram HTML)."""

from __future__ import annotations

from datetime import datetime, tzinfo
from html import escape

from .model import ContainerInfo, Report


def _when(ts: float, tz: tzinfo) -> str:
    return datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M")


def _short(image_id: str) -> str:
    return image_id.removeprefix("sha256:")[:12]


def _line(info: ContainerInfo, extra: str = "") -> str:
    image = f" ({escape(info.image)})" if info.image else ""
    return f"• <code>{escape(info.name)}</code>{image}{extra}"


def _section(title: str, lines: list[str]) -> list[str]:
    return [f"<b>{title} ({len(lines)})</b>", *lines, ""]


def render_report(report: Report, host: str, since: float | None, tz: tzinfo) -> str:
    head = f"<b>containeer</b> · {escape(host)}"
    if since:
        head += f"\nChanges since {_when(since, tz)}"
    out: list[str] = [head, ""]

    if report.new:
        out += _section("➕ New", [_line(c) for c in report.new])
    if report.missing:
        out += _section("➖ Missing", [_line(c) for c in report.missing])
    if report.crash_loops:
        lines = []
        for loop in report.crash_loops:
            lines.append(
                f"• <code>{escape(loop.name)}</code>: {loop.crashes} crashes "
                f"since {_when(loop.first, tz)}, last {_when(loop.last, tz)} "
                f"(exit code {loop.last_exit_code})"
            )
        out += _section("🔁 Crash loop", lines)
    if report.stopped:
        out += _section("⏹ Stopped", [_line(c, f" – {escape(c.state)}") for c in report.stopped])
    if report.started:
        out += _section("▶️ Running again", [_line(c) for c in report.started])
    if report.unhealthy:
        out += _section("🩺 Unhealthy", [_line(c) for c in report.unhealthy])
    if report.healthy_again:
        out += _section("💚 Healthy again", [_line(c) for c in report.healthy_again])
    if report.image_changed:
        lines = [
            f"• <code>{escape(new.name)}</code>: {escape(old.image)} <code>{_short(old.image_id)}</code>"
            f" → {escape(new.image)} <code>{_short(new.image_id)}</code>"
            for old, new in report.image_changed
        ]
        out += _section("🖼 Image changed", lines)

    return "\n".join(out).rstrip()


def render_baseline(containers: dict[str, ContainerInfo], host: str) -> str:
    up = sum(1 for c in containers.values() if c.is_up)
    return (
        f"<b>containeer</b> · {escape(host)}\n\n"
        f"Watching {len(containers)} containers ({up} running). "
        "From now on you only hear about changes."
    )
