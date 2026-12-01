"""Plain data types shared by the other modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# A container counts as "up" in these states. "restarting" is up on purpose:
# a crash-looping container flaps between running and restarting, and that
# is reported as a crash loop, not as a stream of stop/start messages.
UP_STATES = frozenset({"running", "restarting"})


@dataclass(frozen=True)
class ContainerInfo:
    name: str
    id: str
    image: str  # image reference as given at creation, e.g. "postgres:16"
    image_id: str  # content ID of the image the container was created from
    state: str  # running, exited, restarting, paused, created, dead, ...
    health: str | None = None  # "healthy", "unhealthy" or None (none/starting)

    @property
    def is_up(self) -> bool:
        return self.state in UP_STATES

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ContainerInfo":
        return cls(
            name=data["name"],
            id=data["id"],
            image=data.get("image", ""),
            image_id=data.get("image_id", ""),
            state=data.get("state", ""),
            health=data.get("health"),
        )


@dataclass(frozen=True)
class CrashLoop:
    name: str
    crashes: int  # crashes since the loop began
    first: float  # unix time of the first crash in the loop
    last: float  # unix time of the latest crash
    last_exit_code: int


@dataclass
class Report:
    """Everything worth telling the user after one check."""

    new: list[ContainerInfo] = field(default_factory=list)
    missing: list[ContainerInfo] = field(default_factory=list)  # last known info
    crash_loops: list[CrashLoop] = field(default_factory=list)
    stopped: list[ContainerInfo] = field(default_factory=list)
    started: list[ContainerInfo] = field(default_factory=list)
    unhealthy: list[ContainerInfo] = field(default_factory=list)
    healthy_again: list[ContainerInfo] = field(default_factory=list)
    # (previous, current) pairs for containers whose image changed
    image_changed: list[tuple[ContainerInfo, ContainerInfo]] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (
            self.new
            or self.missing
            or self.crash_loops
            or self.stopped
            or self.started
            or self.unhealthy
            or self.healthy_again
            or self.image_changed
        )
