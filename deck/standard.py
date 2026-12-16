"""Portable cash backtests using the official NautilusTrader 2 Python API."""

from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from nautilus_trader.backtest import BacktestNode
from nautilus_trader.common import LogLevel
from nautilus_trader.config import (
    BacktestDataConfig,
    BacktestEngineConfig,
    BacktestRunConfig,
    BacktestVenueConfig,
    DataCatalogConfig,
    LoggerConfig,
)
from nautilus_trader.execution import (
    DefaultFillModel,
    MakerTakerFeeModel,
    StaticLatencyModel,
)
from nautilus_trader.indicators import (
    DonchianChannel,
    ExponentialMovingAverage,
    RelativeStrengthIndex,
)
from nautilus_trader.model import (
    AccountType,
    BarType,
    BookType,
    Currency,
    InstrumentId,
    NautilusDataType,
    OmsType,
    OrderSide,
    Price,
    Quantity,
    TimeInForce,
)
from nautilus_trader.trading import Strategy


def configure(venue):
    global zone, currency, cutoff, last_hour
    ru = venue == "MOEX"
    zone = ZoneInfo("Europe/Moscow" if ru else "America/New_York")
    currency = Currency.from_str("RUB" if ru else "USD")
    cutoff, last_hour = (16, 18) if ru else (14, 16)


def instant(day, hour=0):
    return datetime.fromisoformat(day).replace(hour=hour, tzinfo=zone)


def ns(value):
    return int(value.timestamp()) * 10**9


def bar_type(iid):
    return BarType.from_str(f"{iid}-1-HOUR-LAST-EXTERNAL")


class Cash(Strategy):
    def __init__(self, config):
        super().__init__()
        self.settings = config
        self.fast = ExponentialMovingAverage(config.fast)
        self.slow = ExponentialMovingAverage(config.slow)
        self.channel = DonchianChannel(config.slow)
        self.rsi = RelativeStrengthIndex(config.fast)
        self.account_scope = {"venue": config.iid.venue}
        self.peak = Decimal(300000)
        self.drawdown = Decimal(0)
        self.halt = False
        self.denied = 0
        self.failure = None

    def on_start(self):
        self.subscribe_bars(bar_type(self.settings.iid))

    def on_stop(self):
        self.unsubscribe_bars(bar_type(self.settings.iid))

    def on_order_rejected(self, e):
        self.denied += 1

    def on_order_denied(self, e):
        self.denied += 1

    def measure_equity(self, cash):
        mark = self.portfolio.equity(**self.account_scope).get(currency)
        value = cash if mark is None else mark.as_decimal()
        self.peak = max(value, self.peak)
        self.drawdown = max(self.drawdown, 1 - value / self.peak)
        return value

    def _owned_units(self):
        return sum(
            (
                p.signed_qty
                for p in self.cache.positions_open(
                    instrument_id=self.settings.iid, strategy_id=self.strategy_id
                )
            ),
            Decimal(0),
        )

    def signals(self, bar, high):
        close = float(bar.close.as_decimal())
        if self.settings.signal == "passive":
            return True, False
        if self.settings.signal == "trend":
            return self.fast.value > self.slow.value, self.fast.value < self.slow.value
        if self.settings.signal == "breakout":
            return close > high, close < self.fast.value
        return self.rsi.value < 30 and close < self.fast.value, self.rsi.value >= 55

    def on_bar(self, bar):
        try:
            ts = datetime.fromtimestamp(bar.ts_event / 1e9, zone)
            high = self.channel.upper
            ready = self.channel.initialized
            for indicator in (self.fast, self.slow, self.channel, self.rsi):
                indicator.handle_bar(bar)
            if (
                not ready
                or bar.ts_event < self.settings.first
                or ts.weekday() >= 5
                or not 10 <= ts.hour <= last_hour
            ):
                return
            enter, exit_ = self.signals(bar, high)
            self._trade_bar(
                bar,
                enter,
                exit_
                or (ts.weekday() == 4 and ts.hour >= cutoff)
                or bar.ts_event >= self.settings.exit_at,
            )
        except Exception as exc:
            self.failure = exc
            raise

    def price(self, side, ref):
        inst = self.cache.instrument(self.settings.iid)
        change = self.settings.ticks * inst.price_increment.raw
        raw = ref.raw + (change if side == OrderSide.BUY else -change)
        return Price.from_raw(raw, inst.price_precision)

    def place(self, side, quantity, *, reference):
        order = self.order_factory.limit(
            self.settings.iid,
            side,
            Quantity.from_str(format(quantity, "f")),
            self.price(side, reference),
            time_in_force=TimeInForce.DAY,
            reduce_only=side == OrderSide.SELL,
        )
        self.submit_order(order)

    def _trade_bar(self, bar, enter, exit_now):
        iid = self.settings.iid
        account = self.portfolio.account(**self.account_scope)
        cash = account.balance_free(currency).as_decimal()
        self.halt |= self.measure_equity(cash) < Decimal("276000")
        exiting = exit_now or self.halt
        orders = [o for o in self.cache.orders(instrument_id=iid) if not o.is_closed]
        if getattr(self, "assessment", None) is not None:
            self.observe(cash=str(cash), working=bool(orders))
        if orders:
            for o in orders:
                if exiting and o.is_open and o.is_buy and not o.is_pending_cancel:
                    self.cancel_order(o.client_order_id)
            return
        owned = self._owned_units()
        if exiting:
            if owned > 0:
                self.place(OrderSide.SELL, owned, reference=bar.close)
        elif enter and not owned:
            instrument = self.cache.instrument(iid)
            lot = (
                instrument.lot_size.as_decimal() if instrument.lot_size else Decimal(1)
            )
            price = self.price(OrderSide.BUY, bar.close).as_decimal()
            units = min(
                cash * self.settings.allocation / (price * Decimal("1.01")),
                bar.volume.as_decimal() / 100,
            )
            if units >= lot:
                self.place(OrderSide.BUY, units // lot * lot, reference=bar.close)


def run_fold(
    catalog,
    instrument,
    signal,
    fast,
    slow,
    window,
    fee,
    *,
    limit_offset_ticks,
    factory=Cash,
):
    iid = InstrumentId.from_str(instrument)
    start, end = window
    venue = BacktestVenueConfig(
        name=str(iid.venue),
        account_type=AccountType.CASH,
        oms_type=OmsType.NETTING,
        starting_balances=[f"300000 {currency}"],
        base_currency=currency,
        book_type=BookType.L1_MBP,
        bar_execution=True,
        allow_cash_borrowing=False,
        liquidity_consumption=True,
        fee_model=MakerTakerFeeModel(maker_rate=fee, taker_rate=fee),
        latency_model=StaticLatencyModel(base_latency_nanos=10**9),
        fill_model=DefaultFillModel(prob_slippage=1.0, random_seed=42),
    )
    data = BacktestDataConfig(
        data_type=NautilusDataType.Bar,
        catalog=DataCatalogConfig(path=str(catalog), read_only=True),
        instrument_id=iid,
        bar_types=[str(bar_type(iid))],
        start_time=ns(instant(start) - timedelta(days=14)),
        end_time=ns(instant(end, last_hour + 1)),
    )
    config = BacktestRunConfig(
        venues=[venue],
        data=[data],
        raise_exception=True,
        dispose_on_completion=False,
        engine=BacktestEngineConfig(logging=LoggerConfig(stdout_level=LogLevel.ERROR)),
    )
    node = BacktestNode(configs=[config])
    robot = factory(
        SimpleNamespace(
            iid=iid,
            fast=fast,
            slow=slow,
            signal=signal,
            ticks=limit_offset_ticks,
            first=ns(instant(start)),
            exit_at=ns(instant(end, cutoff)),
        )
    )
    try:
        node.build()
        node.add_strategy(config.id, robot)
        (report,) = node.run()
        if robot.failure:
            raise robot.failure
        cache = node.get_engine_cache(config.id)
        if (
            robot.denied
            or cache.orders_open()
            or cache.positions_open()
            or not report.iterations
        ):
            raise ValueError("Остались открытые позиции или заявки, либо были отказы")
        account = node.get_engine_portfolio(config.id).account(iid.venue)
        total = account.balance_total(currency).as_decimal()
        return dict(
            instrument=instrument,
            fast=fast,
            slow=slow,
            signal=signal,
            window=window,
            fee=str(fee),
            net_pnl=str(total - 300000),
            final_cash=str(total),
            currency=str(currency),
            closed_positions=report.total_positions,
            orders=report.total_orders,
            max_drawdown=str(robot.drawdown),
            iterations=report.iterations,
        )
    finally:
        node.dispose()
