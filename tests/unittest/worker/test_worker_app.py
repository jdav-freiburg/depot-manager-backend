from depot_server.worker import app, asset_tasks


def test_tasks_registered():
    assert {"asset.sweep_unreferenced", "asset.purge_bin"} <= set(app.tasks)


def test_app_settings():
    assert app.conf.task_acks_late is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.timezone == "UTC"


def test_beat_schedule():
    s = app.conf.beat_schedule
    assert s["asset.sweep_unreferenced"]["schedule"] == 3600
    assert s["asset.sweep_unreferenced"]["task"] == "asset.sweep_unreferenced"
    assert s["asset.purge_bin"]["task"] == "asset.purge_bin"
    purge = s["asset.purge_bin"]["schedule"]
    assert purge.hour == {3} and purge.minute == {0}


def test_sweep_task_calls_lifecycle(monkeypatch):
    calls = []

    async def fake(cfg, now=None):
        calls.append(cfg)
        return 7

    monkeypatch.setattr(asset_tasks.runtime, "run", lambda f: __import__("asyncio").run(f()))
    monkeypatch.setattr(asset_tasks.lifecycle, "sweep_unreferenced", fake)
    assert asset_tasks.sweep_unreferenced.apply().get() == 7
    assert len(calls) == 1


def test_purge_task_calls_lifecycle(monkeypatch, tmp_path):
    calls = []

    async def fake(storage, cfg, now=None):
        calls.append((storage, cfg))
        return 2

    monkeypatch.setattr(asset_tasks.config.assets, "storage_path", str(tmp_path))
    monkeypatch.setattr(asset_tasks.runtime, "run", lambda f: __import__("asyncio").run(f()))
    monkeypatch.setattr(asset_tasks.lifecycle, "purge_bin", fake)
    assert asset_tasks.purge_bin.apply().get() == 2
    assert len(calls) == 1
