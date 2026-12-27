"""Async bridge for Celery tasks.

One persistent event loop per worker process: Tortoise connections are bound to the loop that created
them, so every task call must run in that same loop. Tortoise is initialised lazily on the first call and
closed on `worker_process_shutdown`.

Tortoise's active context lives in a contextvar, which is per asyncio task. The context created by the
first call is therefore kept here and re-entered by every later call.
"""
import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar, cast

from celery.signals import worker_process_shutdown
from tortoise import Tortoise
from tortoise.context import TortoiseContext, get_current_context

from depot_server.config import config

T = TypeVar("T")

_loop: asyncio.AbstractEventLoop | None = None
_ctx: TortoiseContext | None = None


def run(coro_factory: Callable[[], Awaitable[T]]) -> T:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()

    async def _main() -> T:
        global _ctx
        ctx = _ctx
        if ctx is None:
            await Tortoise.init(config=config.db.to_tortoise_config())
            # Tortoise.init() has just activated a context, so it is never None here
            ctx = _ctx = cast(TortoiseContext, get_current_context())
        with ctx:
            return await coro_factory()

    return _loop.run_until_complete(_main())


def _reset() -> None:
    """Close connections and the loop; the next `run` starts from scratch."""
    global _loop, _ctx
    if _loop is not None and not _loop.is_closed():
        if _ctx is not None:
            _loop.run_until_complete(_ctx.close_connections())
        _loop.close()
    _loop = None
    _ctx = None


@worker_process_shutdown.connect
def _on_worker_process_shutdown(**_kwargs: object) -> None:
    _reset()
