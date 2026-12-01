import pytest
import requests

from app.model import ContainerInfo, CrashLoop, Report
from app.notify import NotifyError, TelegramNotifier, split_message
from app.render import render_report

from conftest import make_cfg


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response or FakeResponse(), error, []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        if self.error:
            raise self.error
        return self.response


def test_sends_html_to_the_configured_chat():
    session = FakeSession()
    TelegramNotifier(make_cfg(), session).send("<b>hi</b>")
    url, body = session.calls[0]
    assert url == "https://api.telegram.org/bot123:SECRET/sendMessage"
    assert body["chat_id"] == "42" and body["parse_mode"] == "HTML" and body["text"] == "<b>hi</b>"


def test_network_error_does_not_leak_the_token():
    session = FakeSession(error=requests.ConnectionError("failed for /bot123:SECRET/sendMessage"))
    with pytest.raises(NotifyError) as err:
        TelegramNotifier(make_cfg(), session).send("x")
    assert "SECRET" not in str(err.value)
    assert "SECRET" not in repr(err.value.__cause__)
    assert err.value.__suppress_context__


def test_telegram_error_is_reported_with_its_reason():
    session = FakeSession(FakeResponse(400, {"description": "chat not found"}))
    with pytest.raises(NotifyError, match="HTTP 400: chat not found"):
        TelegramNotifier(make_cfg(), session).send("x")


def test_split_message_keeps_lines_whole_and_under_the_limit():
    text = "\n".join(f"line {i:04d}" for i in range(1000))
    chunks = split_message(text, limit=500)
    assert all(len(c) <= 500 for c in chunks)
    assert "\n".join(chunks) == text


def test_split_message_handles_one_huge_line():
    chunks = split_message("x" * 1000, limit=400)
    assert [len(c) for c in chunks] == [400, 400, 200]


def test_long_report_becomes_several_messages():
    session = FakeSession()
    TelegramNotifier(make_cfg(), session).send("\n".join("y" * 100 for _ in range(100)))
    assert len(session.calls) > 1


def test_render_escapes_html_in_names():
    evil = ContainerInfo("<b>x</b>&", "id", "img<1>", "sha256:a", "running")
    text = render_report(Report(new=[evil]), "host<>", None, make_cfg().tz)
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;&amp;" in text
    assert "host&lt;&gt;" in text


def test_render_crash_loop_and_sections():
    report = Report(crash_loops=[CrashLoop("web", 5, 0, 600, 137)])
    text = render_report(report, "h", 0, make_cfg().tz)
    assert "Crash loop (1)" in text and "5 crashes" in text and "exit code 137" in text
    assert "New" not in text  # empty sections are not shown
