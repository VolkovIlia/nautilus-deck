"""Owner-initiated SandboxService operations. Never replay a mutation on timeout."""

import re
import time

from fastapi import HTTPException

from .broker import TBank, amount
from .runtime_errors import check
from .store import get, put

FULL = "ACCOUNT_ACCESS_LEVEL_FULL_ACCESS"
ACCOUNT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}")
UNKNOWN = "Т-Банк не подтвердил операцию. Проверьте счета и баланс перед повтором."


async def accounts(bank):
    rows = await bank.accounts()
    check(
        isinstance(rows, list)
        and all(
            isinstance(a, dict)
            and isinstance(a.get("id"), str)
            and ACCOUNT.fullmatch(a["id"])
            and isinstance(a.get("name"), str)
            and isinstance(a.get("access"), str)
            for a in rows
        )
        and len({a["id"] for a in rows}) == len(rows),
        "Не удалось проверить список счетов Sandbox",
    )
    return [{key: a[key] for key in ("id", "name", "access")} for a in rows]


def writable(rows, account):
    return any(a["id"] == account and a["access"] == FULL for a in rows)


async def execute(q, bank, active, require_session):
    items = get("keys", [])
    entry = next((x for x in items if x["id"] == q.connection), None)
    check(
        entry
        and entry.get("adapter", "tbank") == "tbank"
        and entry["env"] == "sandbox"
        and isinstance(bank, TBank)
        and bank.sandbox
        and q.mode == "Sandbox"
        and q.env == "sandbox"
        and q.adapter == "tbank"
        and not q.token
        and not q.run,
        "Выберите подключение Т-Банка в Sandbox",
    )
    check(
        entry.get("revision", "") == q.revision,
        "Подключение изменилось. Повторно откройте форму запуска.",
    )
    require_session()
    if q.op == "sandbox_refresh":
        rows = await accounts(bank)
        require_session()
        if rows != entry["accounts"]:
            entry.update(accounts=rows, revision=q.id)
            put("keys", items)
        return dict(count=len(rows))

    previous = entry.get("sandbox_result") or {}
    check(
        q.previous == previous.get("id", ""),
        "Операции Sandbox изменились. Проверьте последнее подтверждение.",
    )
    if previous.get("status") == "unknown":
        check(q.checked, "Сначала проверьте результат предыдущей операции Sandbox")
    opening = q.op == "sandbox_open"
    if opening:
        check(
            q.name.strip()
            and q.confirm == q.name.strip()
            and not q.account
            and q.rubles is None,
            "Подтвердите название счёта Sandbox",
        )
        method = "OpenSandboxAccount"
        body = dict(name=q.name.strip())
    else:
        check(
            q.op == "sandbox_fund"
            and q.account
            and q.confirm == q.account
            and q.rubles
            and writable(entry["accounts"], q.account),
            "Проверьте счёт, доступ и сумму Sandbox",
        )
        check(
            not any(
                r["mode"] == "Sandbox" and r["account"] == q.account for r in active
            ),
            "Остановите узел",
        )
        check(writable(await accounts(bank), q.account), "Нужен полный доступ к счёту")
        require_session()
        method = "SandboxPayIn"
        body = dict(
            accountId=q.account,
            amount=dict(currency="rub", units=str(q.rubles), nano=0),
        )

    # A crash, transport failure or incomplete response leaves a durable unknown result.
    receipt = dict(
        id=q.id,
        op=q.op,
        status="unknown",
        at=int(time.time()),
        account=q.account,
        rubles=q.rubles,
        name=body.get("name", ""),
    )
    entry["sandbox_result"] = receipt
    put("keys", items)
    try:
        answer = await bank.call("SandboxService/" + method, **body)
        if opening:
            account = answer["accountId"]
            if not isinstance(account, str) or not ACCOUNT.fullmatch(account):
                raise ValueError()
            receipt["account"] = account
        else:
            balance = answer["balance"]
            if (
                balance["currency"].lower() != "rub"
                or not re.fullmatch(r"-?\d{1,19}", str(balance["units"]))
                or type(balance.get("nano", 0)) is not int
                or abs(balance.get("nano", 0)) >= 10**9
            ):
                raise ValueError()
            receipt["balance"] = amount(balance)
    except (
        HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        ArithmeticError,
    ):
        raise HTTPException(502, UNKNOWN) from None
    receipt["status"] = "confirmed"
    put("keys", items)
    require_session()
    return receipt
