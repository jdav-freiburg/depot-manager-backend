import logging
from uuid import uuid4

from depot_server.logic.assets import preview_hook


def test_schedule_preview_sends_task(monkeypatch):
    from depot_server.worker import app

    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(app, "send_task", lambda name, **kw: calls.append((name, kw)))
    asset_id, sha = uuid4(), "ab" * 32

    preview_hook.schedule_preview(asset_id, sha)

    assert calls == [("asset.generate_preview", {"args": [str(asset_id), sha], "retry": False})]


def test_schedule_preview_broker_down_is_logged_not_raised(monkeypatch, caplog):
    from depot_server.worker import app

    def broker_down(name, **kw):
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(app, "send_task", broker_down)
    asset_id = uuid4()

    with caplog.at_level(logging.ERROR):
        preview_hook.schedule_preview(asset_id, "cd" * 32)

    assert str(asset_id) in caplog.text
