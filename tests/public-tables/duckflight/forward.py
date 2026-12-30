# duckflight takes plain HTTP only on loopback; Cloudflare connects to the container's address.
import asyncio
async def pipe(r, w):
    try:
        while d := await r.read(262144): w.write(d); await w.drain()
    except OSError: pass
    finally: w.close()
async def handle(r, w):
    a, b = await asyncio.open_connection("127.0.0.1", 4080)
    await asyncio.gather(pipe(r, b), pipe(a, w))
async def main():
    async with await asyncio.start_server(handle, "0.0.0.0", 8123) as s: await s.serve_forever()
asyncio.run(main())
