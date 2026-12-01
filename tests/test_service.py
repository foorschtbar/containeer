import json
import os

import pytest

from app.notify import NotifyError
from app.service import run_check
from app.state import StateStore

from conftest import FakeClient, RecordingNotifier, make_cfg, raw

H = 3600


@pytest.fixture
def notifier():
    return RecordingNotifier()


def test_first_check_sends_a_baseline_and_saves_it(cfg, store, notifier):
    client = FakeClient([raw("a"), raw("b", state="exited")])
    text = run_check(client, cfg, store, notifier, now=1000)
    assert "Watching 2 containers (1 running)" in text
    assert store.state.initialized and sorted(store.state.containers) == ["a", "b"]


def test_changes_are_reported_exactly_once(cfg, store, notifier):
    client = FakeClient([raw("a"), raw("b")])
    run_check(client, cfg, store, notifier, now=1000)

    client.set(raw("a"), raw("c"))  # b gone, c new
    text = run_check(client, cfg, store, notifier, now=2000)
    assert "New (1)" in text and "<code>c</code>" in text
    assert "Missing (1)" in text and "<code>b</code>" in text

    assert run_check(client, cfg, store, notifier, now=3000) is None  # nothing new
    assert len(notifier.sent) == 2  # baseline + one change report


def test_failed_delivery_keeps_the_old_baseline_so_the_change_is_retried(cfg, store, notifier):
    client = FakeClient([raw("a")])
    run_check(client, cfg, store, notifier, now=1000)

    client.set(raw("a"), raw("new"))
    notifier.fail = True
    with pytest.raises(NotifyError):
        run_check(client, cfg, store, notifier, now=2000)
    assert "new" not in store.state.containers

    notifier.fail = False
    text = run_check(client, cfg, store, notifier, now=3000)
    assert "<code>new</code>" in text


def test_failed_baseline_is_retried_too(cfg, store, notifier):
    client = FakeClient([raw("a")])
    notifier.fail = True
    with pytest.raises(NotifyError):
        run_check(client, cfg, store, notifier, now=1000)
    assert not store.state.initialized
    notifier.fail = False
    assert "Watching 1 containers" in run_check(client, cfg, store, notifier, now=2000)


def test_dry_run_sends_and_saves_nothing(cfg, store, notifier):
    client = FakeClient([raw("a")])
    text = run_check(client, cfg, store, None, dry_run=True, now=1000)
    assert "Watching 1 containers" in text
    assert not store.state.initialized
    assert not os.path.exists(store.path)


def test_toggling_a_category_on_later_does_not_dump_old_changes(store, notifier):
    off = make_cfg()  # NOTIFY_STOPPED is off
    client = FakeClient([raw("a")])
    run_check(client, off, store, notifier, now=1000)
    client.set(raw("a", state="exited"))
    assert run_check(client, off, store, notifier, now=2000) is None  # silent, but remembered

    on = make_cfg(NOTIFY_STOPPED="true")
    assert run_check(client, on, store, notifier, now=3000) is None


def test_stopped_is_reported_separately_from_missing(store, notifier):
    cfg = make_cfg(NOTIFY_STOPPED="true")
    client = FakeClient([raw("a"), raw("b")])
    run_check(client, cfg, store, notifier, now=1000)
    client.set(raw("a", state="exited"))  # a stopped, b removed
    text = run_check(client, cfg, store, notifier, now=2000)
    assert "Stopped (1)" in text and "Missing (1)" in text


def test_crash_loop_is_reported_once_per_loop(cfg, store, notifier):
    client = FakeClient([raw("web")])
    run_check(client, cfg, store, notifier, now=1000)

    for i, t in enumerate((1100, 1400, 1700)):
        store.add_crash("web", t, 1)
    text = run_check(client, cfg, store, notifier, now=1000 + 4 * H)
    assert "Crash loop (1)" in text and "3 crashes" in text and "exit code 1" in text

    # the loop goes on for hours: no second message
    for t in range(1700 + 600, 1700 + 4 * H, 600):
        store.add_crash("web", t, 1)
    assert run_check(client, cfg, store, notifier, now=1000 + 8 * H) is None


def test_two_crashes_per_hour_are_not_a_loop(cfg, store, notifier):
    client = FakeClient([raw("web")])
    run_check(client, cfg, store, notifier, now=1000)
    store.add_crash("web", 1100, 1)
    store.add_crash("web", 1200, 1)
    assert run_check(client, cfg, store, notifier, now=1000 + 4 * H) is None


def test_crash_loop_survives_a_failed_delivery(cfg, store, notifier):
    client = FakeClient([raw("web")])
    run_check(client, cfg, store, notifier, now=1000)
    for t in (1100, 1200, 1300):
        store.add_crash("web", t, 9)

    notifier.fail = True
    with pytest.raises(NotifyError):
        run_check(client, cfg, store, notifier, now=1000 + 4 * H)
    notifier.fail = False
    assert "Crash loop" in run_check(client, cfg, store, notifier, now=1000 + 8 * H)


def test_crash_loop_switched_off(store, notifier):
    cfg = make_cfg(NOTIFY_CRASH_LOOP="false")
    client = FakeClient([raw("web")])
    run_check(client, cfg, store, notifier, now=1000)
    for t in (1100, 1200, 1300):
        store.add_crash("web", t, 1)
    assert run_check(client, cfg, store, notifier, now=1000 + 4 * H) is None


def test_old_crashes_are_pruned_after_a_check(cfg, store, notifier):
    client = FakeClient([raw("web")])
    run_check(client, cfg, store, notifier, now=1000)
    store.add_crash("web", 1100, 1)
    run_check(client, cfg, store, notifier, now=1000 + 4 * H)
    assert store.state.crashes == {}


def test_state_file_is_valid_json_and_reloads(cfg, store, notifier, tmp_path):
    run_check(FakeClient([raw("a")]), cfg, store, notifier, now=1000)
    data = json.loads((tmp_path / "state.json").read_text())
    assert data["initialized"] is True and "a" in data["containers"]
    assert "a" in StateStore(store.path).state.containers


def test_corrupt_state_is_moved_aside_not_overwritten(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{ not json")
    store = StateStore(str(path))
    assert not store.state.initialized
    assert (tmp_path / "state.json.corrupt").read_text() == "{ not json"
