import asyncio

from depot_server.logic.assets.locking import dedup_lock


def test_dedup_lock_is_per_loop() -> None:
    async def use() -> asyncio.Lock:
        lock = dedup_lock()
        async with lock:
            pass
        assert dedup_lock() is lock
        return lock

    assert asyncio.run(use()) is not asyncio.run(use())
