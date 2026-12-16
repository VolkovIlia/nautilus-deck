"""Clocked synthetic quotes for a disconnected Nautilus LiveNode."""

import asyncio
import math
import time
from decimal import Decimal

from nautilus_trader.adapters.sandbox import (
    SandboxExecutionClientConfig,
    SandboxExecutionClientFactory,
)
from nautilus_trader.common import Environment
from nautilus_trader.config import DataClientConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.live import LiveNode
from nautilus_trader.live.clients import DataClientFactory, MarketDataClient
from nautilus_trader.model import (
    AccountType,
    BookType,
    Equity,
    Money,
    OmsType,
    Price,
    Quantity,
    QuoteTick,
    Symbol,
    TraderId,
)


class FeedConfig(DataClientConfig):
    def __init__(self, *, instrument, **kwargs):
        self.instrument = instrument


class LocalQuotes(MarketDataClient):
    stream = None

    async def _connect(self):
        self._handle_instrument(self.config.instrument)

    async def _disconnect(self):
        self.cancel_stream()

    def cancel_stream(self):
        if self.stream is not None:
            self.stream.cancel()
            self.stream = None

    async def _unsubscribe_quotes(self, command):
        self.cancel_stream()

    async def _subscribe_quotes(self, command):
        if self.config.instrument.id not in command.instrument_ids:
            raise ValueError("Unsupported training instrument")
        self.cancel_stream()
        self.stream = self.create_task(self.feed(), "deck-simulated-quotes")

    async def feed(self):
        n = 0
        # A visible top of book of one lot. Only the native sandbox matches orders.
        lot = self.config.instrument.lot_size
        while True:
            mid = 30000 + round(60 * math.sin(n / 7) + 15 * math.sin(n / 2))
            now = time.time_ns()
            self._handle_data(
                QuoteTick(
                    self.config.instrument.id,
                    Price.from_str(f"{(mid - 1) / 100:.2f}"),
                    Price.from_str(f"{(mid + 1) / 100:.2f}"),
                    lot,
                    lot,
                    now,
                    now,
                )
            )
            n += 1
            await asyncio.sleep(1)


class FeedFactory(DataClientFactory):
    @staticmethod
    def create(*, name, config, cache, clock):
        return LocalQuotes(
            name=name,
            config=config,
            cache=cache,
            clock=clock,
            venue=config.instrument.id.venue,
        )


def node_for(iid, settlement, symbol):
    instrument = Equity(
        iid,
        Symbol(symbol),
        settlement,
        2,
        Price.from_str("0.01"),
        0,
        0,
        lot_size=Quantity.from_str("10"),
    )
    fee = Decimal("0.0005")
    simulation = SandboxExecutionClientConfig(
        venue=iid.venue,
        starting_balances=[Money.from_str(f"300000 {settlement}")],
        account_type=AccountType.CASH,
        oms_type=OmsType.NETTING,
        book_type=BookType.L1_MBP,
        base_currency=settlement,
        liquidity_consumption=True,
        bar_execution=False,
        fee_model=MakerTakerFeeModel(maker_rate=fee, taker_rate=fee),
    )
    return (
        LiveNode.builder("DECK-SIM", TraderId("TRAINING-001"), Environment.SANDBOX)
        .with_reconciliation(False)
        .with_delay_post_stop_secs(0)
        .with_timeout_connection_secs(10)
        .with_timeout_disconnection_secs(3)
        .add_data_client("TRAINING", FeedFactory, FeedConfig(instrument=instrument))
        .add_simulated_exec_client(
            str(iid.venue), SandboxExecutionClientFactory(), simulation
        )
        .build()
    )
