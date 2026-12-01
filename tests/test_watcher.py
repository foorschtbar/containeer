from app.docker_source import KILL_GRACE, CrashWatcher, is_ignored, take_snapshot

from conftest import FakeClient, make_cfg, raw


def event(action, name="web", when=1000.0, exit_code=None, cid="cid-web", labels=None):
    attrs = {"name": name, "image": "img:1", **(labels or {})}
    if exit_code is not None:
        attrs["exitCode"] = str(exit_code)
    return {
        "Type": "container",
        "Action": action,
        "Actor": {"ID": cid, "Attributes": attrs},
        "timeNano": int(when * 1e9),
    }


def watcher(store, **env):
    return CrashWatcher(lambda: None, store, make_cfg(**env))


def test_crash_is_recorded(store):
    w = watcher(store)
    w.handle(event("die", exit_code=1, when=1000))
    assert store.state.crashes == {"web": [[1000.0, 1]]}


def test_clean_exit_is_not_a_crash(store):
    watcher(store).handle(event("die", exit_code=0))
    assert store.state.crashes == {}


def test_kill_before_die_means_stopped_on_purpose(store):
    w = watcher(store)
    w.handle(event("kill", when=1000))  # docker stop / restart / kill
    w.handle(event("die", exit_code=143, when=1003))
    assert store.state.crashes == {}


def test_slow_stop_with_second_kill_is_still_on_purpose(store):
    w = watcher(store)
    w.handle(event("kill", when=1000))  # SIGTERM
    w.handle(event("kill", when=1060))  # SIGKILL after a long grace period
    w.handle(event("die", exit_code=137, when=1060.1))
    assert store.state.crashes == {}


def test_crash_long_after_a_kill_still_counts(store):
    w = watcher(store)
    w.handle(event("kill", when=1000))
    w.handle(event("die", exit_code=1, when=1000 + KILL_GRACE + 1))
    assert len(store.state.crashes["web"]) == 1


def test_kill_of_another_container_does_not_hide_a_crash(store):
    w = watcher(store)
    w.handle(event("kill", name="other", cid="cid-other", when=1000))
    w.handle(event("die", exit_code=1, when=1001))
    assert len(store.state.crashes["web"]) == 1


def test_replayed_events_are_not_counted_twice(store):
    w = watcher(store)
    w.handle(event("die", exit_code=1, when=1000))
    w.handle(event("die", exit_code=1, when=1000))
    assert len(store.state.crashes["web"]) == 1


def test_ignored_containers_are_not_tracked(store):
    w = watcher(store, IGNORE_CONTAINERS="tmp-*")
    w.handle(event("die", name="tmp-job", exit_code=1))
    w.handle(event("die", name="web", exit_code=1, labels={"containeer.ignore": "true"}))
    assert store.state.crashes == {}


def test_last_event_time_moves_forward(store):
    w = watcher(store)
    w.handle(event("start", when=900))  # not a die/kill: only the clock moves
    w.handle(event("kill", when=1000))
    assert store.state.last_event == 1000.0


def test_state_survives_a_restart(tmp_path):
    from app.state import StateStore

    path = str(tmp_path / "s.json")
    first = StateStore(path)
    CrashWatcher(lambda: None, first, make_cfg()).handle(event("die", exit_code=2, when=5))
    assert StateStore(path).state.crashes == {"web": [[5.0, 2]]}


# -- snapshot ---------------------------------------------------------------


def test_snapshot_reads_name_state_health_and_skips_ignored():
    client = FakeClient(
        [
            raw("web", status="Up 1 hour (healthy)"),
            raw("db", state="exited", status="Exited (0) 2 hours ago"),
            raw("tmp-1"),
            raw("quiet", labels={"containeer.ignore": "true"}),
            raw("bad", status="Up 1 minute (unhealthy)"),
            raw("starting", status="Up 5 seconds (health: starting)"),
        ]
    )
    snap = take_snapshot(client, make_cfg(IGNORE_CONTAINERS="tmp-*"))
    assert sorted(snap) == ["bad", "db", "starting", "web"]
    assert snap["web"].health == "healthy"
    assert snap["bad"].health == "unhealthy"
    assert snap["starting"].health is None
    assert snap["db"].state == "exited" and not snap["db"].is_up


def test_snapshot_uses_the_own_name_not_a_link_alias():
    item = raw("web")
    item["Names"] = ["/proxy/web-alias", "/web"]
    snap = take_snapshot(FakeClient([item]), make_cfg())
    assert list(snap) == ["web"]


def test_is_ignored_patterns():
    cfg = make_cfg(IGNORE_CONTAINERS="tmp-*,build?")
    assert is_ignored("tmp-x", {}, cfg)
    assert is_ignored("build1", None, cfg)
    assert not is_ignored("web", {"containeer.ignore": "false"}, cfg)
