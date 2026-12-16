"""Nautilus data client for a local TQBR feed. No execution transport."""

import asyncio

from nautilus_trader.config import DataClientConfig
from nautilus_trader.live import BarsResponse
from nautilus_trader.live.clients import DataClientFactory, MarketDataClient
from nautilus_trader.model import Bar, Price, Quantity, QuoteTick
from paper_protocol import connect, history, quote, receive, reference

INVALID = (OSError, ValueError, TypeError, KeyError, ArithmeticError, RecursionError)


class Config(DataClientConfig):
    def __init__(self, path, ref, instrument, bars, stats):
        self.path = path
        self.ref = ref
        self.instrument = instrument
        self.bars = bars
        self.stats = stats


def px(value):
    return Price.from_str(format(value, "f"))


def size(value):
    return Quantity.from_str(str(value))


class PaperClient(MarketDataClient):
    stream = None
    last = 0

    async def _connect(self):
        self._handle_instrument(self.config.instrument)

    async def _disconnect(self):
        await self.cancel_stream()

    async def cancel_stream(self):
        if self.stream is not None:
            self.stream.cancel()
            await asyncio.gather(self.stream, return_exceptions=True)
            self.stream = None
        self.config.stats["connected"] = False

    async def _unsubscribe_quotes(self, command):
        await self.cancel_stream()

    async def _subscribe_quotes(self, command):
        if self.config.instrument.id not in command.instrument_ids:
            raise ValueError("Instrument mismatch")
        if self.stream is None or self.stream.done():
            self.stream = self.create_task(self.feed(), "deck-paper-quotes")

    async def feed(self):
        cfg = self.config
        stats = cfg.stats
        retry = 1
        while True:
            try:
                async with connect(cfg.path, cfg.ref["symbol"], "quotes") as reader:
                    header = await asyncio.wait_for(receive(reader), 5)
                    if reference(header, cfg.ref["symbol"]) != cfg.ref:
                        raise ValueError()
                    while True:
                        row = await asyncio.wait_for(receive(reader), 15)
                        now = self.clock.timestamp_ns()
                        ns, bid, ask, bids, asks = quote(row, cfg.ref, now, self.last)
                        self.last = ns
                        self._handle_data(
                            QuoteTick(
                                cfg.instrument.id,
                                px(bid),
                                px(ask),
                                size(bids),
                                size(asks),
                                ns,
                                now,
                            )
                        )
                        if not stats["connected"]:
                            stats.update(connected=True, since=ns)
                        retry = 1
            except INVALID:
                stats.update(connected=False, retries=stats["retries"] + 1)
                await asyncio.sleep(retry)
                retry = min(15, retry * 2)

    async def _request_bars(self, request):
        cfg = self.config
        if request.bar_type != cfg.bars:
            raise ValueError("Unsupported bar type")
        start, end = request.start_ns, request.end_ns
        try:
            async with asyncio.timeout(8):
                async with connect(
                    cfg.path, cfg.ref["symbol"], "bars", start=start, end=end
                ) as reader:
                    payload = await receive(reader)
            if reference(payload, cfg.ref["symbol"]) != cfg.ref:
                raise ValueError()
            now = self.clock.timestamp_ns()
            values = history(payload["bars"], cfg.ref, start, end, now)
            rows = [
                Bar(cfg.bars, px(op), px(hi), px(lo), px(close), size(volume), ns, ns)
                for ns, op, hi, lo, close, volume in values
            ]
            cfg.stats["history"] = "ready" if rows else "empty"
            if rows:
                cfg.stats["last_bar"] = rows[-1].ts_event // 10**9
        except INVALID:
            cfg.stats["history"] = "error"
            rows = []
        self._handle_response(
            BarsResponse(
                self.client_id,
                cfg.bars,
                rows,
                request.request_id,
                self.clock.timestamp_ns(),
                start,
                end,
                request.params,
            )
        )


class Factory(DataClientFactory):
    @staticmethod
    def create(*, name, config, cache, clock):
        return PaperClient(
            name=name,
            config=config,
            cache=cache,
            clock=clock,
            venue=config.instrument.id.venue,
        )
