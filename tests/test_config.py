import pytest

from app.config import Config, ConfigError, parse_duration

from conftest import make_cfg


def test_defaults():
    cfg = Config.from_env({})
    assert cfg.check_cron == "0 */4 * * *"
    assert (cfg.notify_new, cfg.notify_missing, cfg.notify_crash_loop) == (True, True, True)
    assert (cfg.notify_stopped, cfg.notify_health, cfg.notify_image) == (False, False, False)
    assert cfg.crash_loop_count == 3
    assert cfg.crash_loop_window == 3600
    assert cfg.ignore_patterns == ()


@pytest.mark.parametrize(
    "text, seconds",
    [("90", 90), ("90s", 90), ("30m", 1800), ("1h", 3600), ("2d", 172800), (" 5 M ", 300)],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "abc", "0", "-5m", "1.5h", "1w"])
def test_parse_duration_rejects(text):
    with pytest.raises(ConfigError):
        parse_duration(text)


def test_flags_and_lists():
    cfg = make_cfg(NOTIFY_STOPPED="yes", NOTIFY_NEW="off", IGNORE_CONTAINERS=" tmp-* , build ,")
    assert cfg.notify_stopped is True
    assert cfg.notify_new is False
    assert cfg.ignore_patterns == ("tmp-*", "build")


@pytest.mark.parametrize(
    "env",
    [
        {"CHECK_CRON": "every day"},
        {"TZ": "Mars/Base"},
        {"NOTIFY_NEW": "maybe"},
        {"CRASH_LOOP_COUNT": "1"},
        {"CRASH_LOOP_COUNT": "x"},
        {"CRASH_LOOP_WINDOW": "soon"},
    ],
)
def test_invalid_values_are_rejected(env):
    with pytest.raises(ConfigError):
        make_cfg(**env)


def test_telegram_required_only_when_asked():
    cfg = Config.from_env({})
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
        cfg.require_telegram()
    make_cfg().require_telegram()
