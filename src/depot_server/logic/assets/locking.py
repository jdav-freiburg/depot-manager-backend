import asyncio
import weakref

_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()


def dedup_lock() -> asyncio.Lock:
    """Lock serialising "look up live hash/uri, then insert/save"; one per running event loop.

    A module-level asyncio.Lock binds to the first loop that contends it, which breaks with
    per-test loops and with a fresh event loop per worker task.
    """
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = _locks[loop] = asyncio.Lock()
    return lock
