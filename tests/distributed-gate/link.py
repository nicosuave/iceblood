"""A slow network between two nodes: forwards 127.0.0.1:FROM to 127.0.0.1:TO, each direction late and limited.

  link.py DELAY_US MBPS FROM:TO...
"""
import asyncio, sys, time

delay, rate = int(sys.argv[1]) / 1e6, float(sys.argv[2]) * 1e6


async def pump(r, w, free):
    """Forwards what arrives once it would have: after what was sent before it on this link, plus the delay."""
    due = asyncio.Queue(64)

    async def send():
        while (item := await due.get()) is not None:
            await asyncio.sleep(max(0, item[0] - time.monotonic()))
            w.write(item[1]); await w.drain()
        if w.can_write_eof(): w.write_eof()
    task = asyncio.create_task(send())
    try:
        while data := await r.read(65536):
            free[0] = max(free[0], time.monotonic()) + len(data) / rate
            await due.put((free[0] + delay, data))
        await due.put(None); await task
    except OSError: task.cancel()


def serve(to):
    up, down = [0.0], [0.0]

    async def one(r, w):
        await asyncio.sleep(2 * delay)  # the handshake
        r2, w2 = await asyncio.open_connection('127.0.0.1', to)
        await asyncio.gather(pump(r, w2, up), pump(r2, w, down)); w.close(); w2.close()
    return one


async def main():
    pairs = [map(int, x.split(':')) for x in sys.argv[3:]]
    await asyncio.gather(*[(await asyncio.start_server(serve(t), '127.0.0.1', f)).serve_forever() for f, t in pairs])

asyncio.run(main())
