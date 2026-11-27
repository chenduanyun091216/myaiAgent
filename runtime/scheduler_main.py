"""Run the existing periodic schedulers once per container."""

import asyncio
import signal

from run import app_lifespan


async def main():
    from models.database_init import require_installed_database

    await asyncio.to_thread(require_installed_database)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)
    async with app_lifespan(None):
        await stopping.wait()


if __name__ == '__main__':
    asyncio.run(main())
