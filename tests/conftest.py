import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def computer_may_sleep(monkeypatch):
    """The windows in the tests must not keep the developer's computer awake."""
    from app import system

    monkeypatch.setattr(system.desktop_awake, "set", lambda on: True)
