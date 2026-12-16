"""Use the fork's Postgres cache with only the native simulated execution venue."""

import json
import sys
import threading
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "deck"), str(root / ".engine/python")]
from decimal import Decimal

from nautilus_trader.adapters.sandbox import (
    SandboxExecutionClientConfig,
    SandboxExecutionClientFactory,
)
from nautilus_trader.common import Environment
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.infrastructure import PostgresCacheConfig
from nautilus_trader.live import LiveExecutionEngineConfig, LiveNode
from nautilus_trader.model import (
    AccountType,
    BookType,
    Currency,
    InstrumentId,
    Money,
    OmsType,
    OrderSide,
    Price,
    Quantity,
    StrategyId,
    TimeInForce,
    TraderId,
)
from nautilus_trader.trading import Strategy, StrategyConfig
from order_view import OrderSources

config = json.load(sys.stdin)
assert config["database"] == "deck_test" and config["host"] == "127.0.0.1"
iid = InstrumentId.from_str("SBER-TQBR.MOEX")
phase = sys.argv[1]


class Probe(Strategy):
    sources = OrderSources(
        dict(
            mode="Sandbox",
            id=phase,
            strategy=dict(
                name="First" if phase == "create" else "Other",
                version=2 if phase == "create" else 3,
            ),
        )
    )

    def on_start(self):
        assert self.cache.instrument(iid)
        orders = self.cache.orders_open(instrument_id=iid, strategy_id=self.strategy_id)
        if phase == "create":
            assert not orders
            for manual, price in [(False, "290.00"), (True, "289.00")]:
                order = self.order_factory.limit(
                    iid,
                    OrderSide.BUY,
                    Quantity.from_str("10" if manual else "30"),
                    Price.from_str(price),
                    time_in_force=TimeInForce.DAY,
                )
                decision = dict(
                    kind="manual" if manual else "entry",
                    quantity=str(order.quantity),
                    requested=str(order.quantity),
                    reference=price,
                    ticks=0,
                    limit=price,
                )
                if not manual:
                    decision.update(
                        signal="trend",
                        fast=5,
                        slow=20,
                        ema_fast="290.06",
                        ema_slow="290.01",
                        ns="1787565600000000000",
                        close=price,
                        rsi="54",
                        upper="291.55",
                        enter=True,
                        exit=False,
                    )
                self.sources.record(self.cache, order, manual, decision)
                self.submit_order(order)
        else:
            assert len(orders) == 2
            self.record(orders)

    def record(self, orders):
        rows = [self.sources.project(self.cache, o) for o in orders]
        Path(phase + ".json").write_text(
            json.dumps(sorted(rows, key=lambda x: x["price"]))
        )

    def on_order_accepted(self, event):
        orders = self.cache.orders_open(instrument_id=iid, strategy_id=self.strategy_id)
        if len(orders) == 2:
            self.record(orders)


simulation = SandboxExecutionClientConfig(
    venue=iid.venue,
    starting_balances=[Money.from_str("300000 RUB")],
    account_type=AccountType.CASH,
    oms_type=OmsType.NETTING,
    book_type=BookType.L1_MBP,
    base_currency=Currency.from_str("RUB"),
    fee_model=MakerTakerFeeModel(
        maker_rate=Decimal("0.0005"), taker_rate=Decimal("0.0005")
    ),
)
node = (
    LiveNode.builder("CACHE-TEST", TraderId("DECK-001"), Environment.SANDBOX)
    .with_delay_post_stop_secs(0)
    .with_reconciliation(False)
    .with_load_state(True)
    .with_save_state(True)
    .with_exec_engine_config(
        LiveExecutionEngineConfig(generate_missing_orders=False, load_cache=True)
    )
    .with_cache_database_factory(PostgresCacheConfig(**config))
    .add_simulated_exec_client("MOEX", SandboxExecutionClientFactory(), simulation)
    .build()
)
node.add_strategy(Probe(StrategyConfig(strategy_id=StrategyId("DECK-001"))))
handle = node.handle()
timer = threading.Timer(15 if phase == "create" else 2, handle.stop)
timer.start()
try:
    node.run()
finally:
    timer.cancel()
    node.dispose()
assert Path(phase + ".json").is_file()
