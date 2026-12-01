from app.__main__ import main


def test_unreachable_docker_gives_one_clear_line_not_a_traceback(monkeypatch, capsys):
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:1")  # nothing listens there
    monkeypatch.delenv("DOCKER_TLS_VERIFY", raising=False)
    monkeypatch.delenv("DOCKER_CERT_PATH", raising=False)

    assert main(["check", "--dry-run"]) == 1

    err = capsys.readouterr().err
    assert err.startswith("cannot reach Docker:")
    assert err.count("\n") == 1 and "Traceback" not in err


def test_invalid_configuration_exits_with_2(monkeypatch, capsys):
    monkeypatch.setenv("CHECK_CRON", "nope")
    assert main(["check", "--dry-run"]) == 2
    assert "configuration error" in capsys.readouterr().err
