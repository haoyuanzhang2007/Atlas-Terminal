"""The API can reach only the workstation desktop service on its private network."""

import asyncio
from contextlib import suppress


async def relay(reader, writer):
    async def copy(src, dst):
        while chunk := await src.read(65536):
            dst.write(chunk)
            await dst.drain()
        dst.write_eof()

    peer = None
    try:
        upstream, peer = await asyncio.open_unix_connection("/desk/in.sock")
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(copy(reader, peer))
            tasks.create_task(copy(upstream, writer))
    except* (OSError, RuntimeError):
        pass
    finally:
        for stream in (writer, peer):
            if stream:
                stream.close()
                with suppress(OSError):
                    await stream.wait_closed()


async def main():
    async with await asyncio.start_server(relay, "0.0.0.0", 8001) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
