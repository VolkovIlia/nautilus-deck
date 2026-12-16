"""Run a trusted provider in its own environment, exposing market data only."""

import asyncio
import json
import os
import re
import socket
from pathlib import Path


async def send(writer, row):
    writer.write(
        json.dumps(row, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    )
    async with asyncio.timeout(5):
        await writer.drain()


async def handle(provider, reader, writer):
    try:
        async with asyncio.timeout(5):
            request = json.loads(await reader.readline())
            symbol = request["symbol"]
            op = request["op"]
            if (
                request["version"] != 1
                or not re.fullmatch("[A-Z0-9]{2,12}", symbol)
                or op not in ("instrument", "quotes", "bars")
            ):
                return
            ref = await provider.instrument(symbol)
            header = {
                key: ref[key]
                for key in ("symbol", "venue", "board", "currency", "lot", "step")
            }
        if op == "bars":
            start, end = request["start"], request["end"]
            if not (
                type(start) == type(end) == int
                and 0 < start <= end < 2**63
                and end - start <= 31 * 86400 * 10**9
            ):
                return
            async with asyncio.timeout(7):
                bars = await provider.bars(symbol, start, end)
                if len(bars) > 512:
                    return
                await send(
                    writer,
                    dict(
                        header,
                        bars=[
                            {
                                k: b[k]
                                for k in (
                                    "symbol",
                                    "ns",
                                    "open",
                                    "high",
                                    "low",
                                    "close",
                                    "volume",
                                )
                            }
                            for b in bars
                        ],
                    ),
                )
        else:
            await send(writer, header)
            if op == "quotes":
                stream = aiter(provider.quotes(symbol))
                while True:
                    async with asyncio.timeout(15):
                        tick = await anext(stream)
                    if reader.at_eof():
                        return
                    await send(
                        writer,
                        {
                            k: tick[k]
                            for k in (
                                "symbol",
                                "ns",
                                "bid",
                                "ask",
                                "bid_size",
                                "ask_size",
                            )
                        },
                    )
    except Exception:
        # Keep provider details (including credentials) off the wire.
        return
    finally:
        writer.close()


async def serve(path, provider, ready=None):
    """Serve one request per connection. Never unlink another server's socket."""
    path = Path(path)
    clients = set()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with sock:
        sock.bind(str(path))
        inode = path.stat().st_ino
        try:
            path.chmod(0o600)

            async def accept(reader, writer):
                if len(clients) >= 64:
                    writer.close()
                    return
                task = asyncio.current_task()
                clients.add(task)
                try:
                    await handle(provider, reader, writer)
                finally:
                    clients.discard(task)

            async with await asyncio.start_unix_server(
                accept, sock=sock, limit=4096
            ) as server:
                if ready:
                    ready.set()
                await server.serve_forever()
        finally:
            for task in clients:
                task.cancel()
            await asyncio.gather(*clients, return_exceptions=True)
            if path.exists() and path.lstat().st_ino == inode:
                os.unlink(path)
