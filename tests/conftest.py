import pytest

from app.config import Config
from app.state import StateStore


def make_cfg(**env):
    base = {"TELEGRAM_BOT_TOKEN": "123:SECRET", "TELEGRAM_CHAT_ID": "42", "TZ": "UTC"}
    base.update(env)
    return Config.from_env(base)


def raw(name, state="running", image="img:1", image_id="sha256:aaaaaaaaaaaaaaaa",
        status="Up 2 hours", labels=None, cid=None):
    """A container as returned by the Docker API's container list."""
    return {
        "Id": cid or f"id-{name}",
        "Names": [f"/{name}"],
        "Image": image,
        "ImageID": image_id,
        "State": state,
        "Status": status,
        "Labels": labels or {},
    }


class FakeApi:
    def __init__(self, containers):
        self.containers_list = containers

    def containers(self, all=True):
        return list(self.containers_list)


class FakeClient:
    def __init__(self, containers=()):
        self.api = FakeApi(list(containers))

    def set(self, *containers):
        self.api.containers_list = list(containers)

    def info(self):
        return {"Name": "testhost"}


class RecordingNotifier:
    def __init__(self):
        self.sent = []
        self.fail = False

    def send(self, text):
        from app.notify import NotifyError

        if self.fail:
            raise NotifyError("boom")
        self.sent.append(text)


@pytest.fixture
def cfg():
    return make_cfg()


@pytest.fixture
def store(tmp_path):
    return StateStore(str(tmp_path / "state.json"))
