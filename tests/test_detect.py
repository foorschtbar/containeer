from app.detect import diff, evaluate_crash_loop, find_crash_loops, newest_loop
from app.model import ContainerInfo

from conftest import make_cfg

H = 3600


def info(name, state="running", image="img:1", image_id="sha256:a", health=None, cid=None):
    return ContainerInfo(name, cid or f"id-{name}", image, image_id, state, health)


def lst(*items):
    return {i.name: i for i in items}


# -- new / missing ---------------------------------------------------------


def test_new_and_missing_are_found_by_name():
    prev = lst(info("a"), info("b"))
    cur = lst(info("b"), info("c"))
    report = diff(prev, cur, make_cfg())
    assert [c.name for c in report.new] == ["c"]
    assert [c.name for c in report.missing] == ["a"]


def test_recreated_container_with_same_name_is_silent():
    prev = lst(info("web", cid="old"))
    cur = lst(info("web", cid="new"))
    assert diff(prev, cur, make_cfg()).is_empty()


def test_stopped_container_is_not_missing():
    prev = lst(info("web"))
    cur = lst(info("web", state="exited"))
    report = diff(prev, cur, make_cfg())
    assert report.is_empty()  # NOTIFY_STOPPED is off by default


def test_switched_off_categories_are_left_out():
    prev = lst(info("a"))
    cur = lst(info("b"))
    report = diff(prev, cur, make_cfg(NOTIFY_NEW="false", NOTIFY_MISSING="false"))
    assert report.is_empty()


# -- optional categories -----------------------------------------------------


def test_stopped_and_started():
    cfg = make_cfg(NOTIFY_STOPPED="true")
    prev = lst(info("a"), info("b", state="exited"), info("c"))
    cur = lst(info("a", state="exited"), info("b"), info("c", state="restarting"))
    report = diff(prev, cur, cfg)
    assert [c.name for c in report.stopped] == ["a"]
    assert [c.name for c in report.started] == ["b"]
    # "restarting" counts as up, so c is neither stopped nor started
    assert "c" not in [c.name for c in report.stopped + report.started]


def test_paused_counts_as_stopped():
    cfg = make_cfg(NOTIFY_STOPPED="true")
    report = diff(lst(info("a")), lst(info("a", state="paused")), cfg)
    assert [c.name for c in report.stopped] == ["a"]


def test_health_changes():
    cfg = make_cfg(NOTIFY_HEALTH="true")
    prev = lst(info("a", health="healthy"), info("b", health="unhealthy"), info("c"))
    cur = lst(info("a", health="unhealthy"), info("b", health="healthy"), info("c", health="healthy"))
    report = diff(prev, cur, cfg)
    assert [c.name for c in report.unhealthy] == ["a"]
    assert [c.name for c in report.healthy_again] == ["b"]  # c was never unhealthy


def test_image_change():
    cfg = make_cfg(NOTIFY_IMAGE="true")
    prev = lst(info("a", image_id="sha256:old"), info("b"))
    cur = lst(info("a", image_id="sha256:new"), info("b"))
    report = diff(prev, cur, cfg)
    assert [(o.image_id, n.image_id) for o, n in report.image_changed] == [("sha256:old", "sha256:new")]


# -- crash loops -----------------------------------------------------------


def test_newest_loop():
    assert newest_loop([0, 10, 20], 3, 60) == (0, 20)
    assert newest_loop([0, 100, 200], 3, 60) is None
    assert newest_loop([0, 10, 1000, 1010, 1020], 3, 60) == (1000, 1020)
    assert newest_loop([0, 10], 3, 60) is None


def test_two_crashes_are_not_a_loop():
    found, marker = evaluate_crash_loop([0, 60], None, 3, H)
    assert found is None and marker is None


def test_loop_is_reported_once():
    found, marker = evaluate_crash_loop([0, 600, 1200], None, 3, H)
    assert found == (0, 1200, 3)
    assert marker == 1200
    # nothing new at the next check
    found, marker = evaluate_crash_loop([0, 600, 1200], marker, 3, H)
    assert found is None and marker == 1200


def test_ongoing_loop_stays_quiet_across_a_long_check_interval():
    _, marker = evaluate_crash_loop([0, 600, 1200], None, 3, H)
    # crashes every 10 minutes for the next 4 hours
    more = [1200 + 600 * i for i in range(1, 25)]
    found, marker2 = evaluate_crash_loop(more, marker, 3, H)
    assert found is None
    assert marker2 == more[-1]


def test_new_loop_after_a_quiet_pause_is_reported_again():
    _, marker = evaluate_crash_loop([0, 600, 1200], None, 3, H)
    later = [10 * H, 10 * H + 60, 10 * H + 120]
    found, marker2 = evaluate_crash_loop(later, marker, 3, H)
    assert found == (10 * H, 10 * H + 120, 3)
    assert marker2 == 10 * H + 120


def test_loop_that_began_and_ended_between_checks_is_still_found():
    # three crashes in 10 minutes, long before "now"; the check sees them late
    found, _ = evaluate_crash_loop([100, 400, 700], None, 3, H)
    assert found == (100, 700, 3)


def test_find_crash_loops_over_several_containers():
    cfg = make_cfg()
    loops, markers = find_crash_loops(
        {"a": [0, 60, 120], "b": [0, 5000], "c": [1, 2, 3]}, {}, cfg, lambda name: 7
    )
    assert [(l.name, l.crashes, l.last_exit_code) for l in loops] == [("a", 3, 7), ("c", 3, 7)]
    assert set(markers) == {"a", "c"}
