from decimal import Decimal

import httpx
from fastapi import HTTPException


def amount(m):
    return str(Decimal(m.get("units", 0)) + Decimal(m.get("nano", 0)) / 10**9)


class TBank:
    def __init__(self, env, token):
        self.sandbox = env == "sandbox"
        prefix = "sandbox-" if self.sandbox else ""
        self.url = f"https://{prefix}invest-public-api.tbank.ru/rest/tinkoff.public.invest.api.contract.v1."
        self.token = token

    async def call(self, path, **body):
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.post(
                    self.url + path,
                    json=body,
                    headers={"Authorization": "Bearer " + self.token},
                )
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError, UnicodeError):
            raise HTTPException(
                502, "Т-Банк • проверьте токен, доступ, сеть и сертификаты"
            ) from None

    async def accounts(self):
        path = (
            "SandboxService/GetSandboxAccounts"
            if self.sandbox
            else "UsersService/GetAccounts"
        )
        return [
            dict(
                id=a["id"],
                name=a.get("name") or a["id"],
                access=a.get("accessLevel", ""),
            )
            for a in (await self.call(path)).get("accounts", [])
            if a.get("status") == "ACCOUNT_STATUS_OPEN"
        ]

    async def portfolio(self, account):
        path = (
            "SandboxService/GetSandboxPortfolio"
            if self.sandbox
            else "OperationsService/GetPortfolio"
        )
        return await self.call(path, accountId=account, currency="RUB")

    async def share(self, ticker):
        d = await self.call(
            "InstrumentsService/ShareBy",
            idType="INSTRUMENT_ID_TYPE_TICKER",
            classCode="TQBR",
            id=ticker,
        )
        return d["instrument"]

    async def market(self, ticker):
        from datetime import UTC, datetime, timedelta

        instrument = await self.share(ticker)
        uid = instrument["uid"]
        if not uid or instrument.get("ticker", ticker) != ticker:
            raise ValueError("Instrument mismatch")
        book = await self.call(
            "MarketDataService/GetOrderBook", instrumentId=uid, depth=8
        )
        if book.get("instrumentUid") != uid:
            raise ValueError("Book mismatch")
        if book.get("depth") != 8 or any(
            len(book.get(side, [])) > 8 for side in ("bids", "asks")
        ):
            raise ValueError("Unexpected book depth")
        now = datetime.now(UTC)
        data = await self.call(
            "MarketDataService/GetCandles",
            instrumentId=uid,
            interval="CANDLE_INTERVAL_HOUR",
            **{"from": (now - timedelta(days=6)).isoformat(), "to": now.isoformat()},
        )
        return dict(book=book, candles=data.get("candles", []))

    async def order_state(self, account, venue):
        path = (
            "SandboxService/GetSandboxOrderState"
            if self.sandbox
            else "OrdersService/GetOrderState"
        )
        return await self.call(
            path, accountId=account, orderId=venue, orderIdType="ORDER_ID_TYPE_EXCHANGE"
        )

    async def overview(self, account):
        value = await self.portfolio(account)
        try:
            path = (
                "SandboxService/GetSandboxOrders"
                if self.sandbox
                else "OrdersService/GetOrders"
            )
            value["brokerOrders"] = (await self.call(path, accountId=account)).get(
                "orders", []
            )
        except HTTPException:
            value["brokerOrders"] = None
        try:
            path = (
                "SandboxService/GetSandboxPositions"
                if self.sandbox
                else "OperationsService/GetPositions"
            )
            wallet = await self.call(path, accountId=account)
            value["cash"] = {k: wallet.get(k, []) for k in ("money", "blocked")}
        except HTTPException:
            value["cash"] = None
        return value
