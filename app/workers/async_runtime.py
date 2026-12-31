import asyncio

from celery.signals import worker_process_init, worker_process_shutdown

from app.database.session import engine

_loop: asyncio.AbstractEventLoop | None = None


def get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
    return _loop


def run_async(coro):
    return get_loop().run_until_complete(coro)


@worker_process_init.connect
def init_worker_process(**_kwargs) -> None:
    run_async(engine.dispose())


@worker_process_shutdown.connect
def shutdown_worker_process(**_kwargs) -> None:
    loop = get_loop()
    if not loop.is_closed():
        loop.run_until_complete(engine.dispose())
        loop.close()
