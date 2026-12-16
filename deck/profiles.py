"""Owner-managed local cache databases. Keep credentials out of run metadata."""

import asyncio
import json
import re
import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .engine import pinned
from .runtime_errors import check
from .store import fork, get, put, seal, unseal

NAME = r"^[a-z_][a-z0-9_]{0,62}$"


class Database(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database: str = Field(pattern=NAME)
    username: str = Field(pattern=NAME)
    port: int = Field(ge=1024, le=65535)
    password: SecretStr = Field(min_length=1, max_length=512)
    initialize: bool = False

    def params(self):
        return dict(
            host="127.0.0.1",
            port=self.port,
            database=self.database,
            username=self.username,
            password=self.password.get_secret_value(),
        )


def path(root, mode, account):
    check(
        mode in ("Live", "Sandbox")
        and re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", account),
        "Выберите счёт",
    )
    directory = root / "profiles" / mode / account
    check(directory.resolve() == directory, "Проверьте каталог профиля")
    return directory


def info(root, mode, account):
    directory = path(root, mode, account)
    entry = get("cache:" + mode + ":" + account)
    if entry:
        return dict(kind="managed", checked=entry["checked"], version=entry["version"])
    return dict(kind="file" if (directory / "postgres.json").is_file() else "missing")


async def verify(config, mode, account, initialize, require_session):
    try:
        import psycopg
    except ImportError:
        raise HTTPException(503, "Установите psycopg и libpq на сервере") from None
    try:
        async with (
            asyncio.timeout(18),
            await psycopg.AsyncConnection.connect(
                host="127.0.0.1",
                hostaddr="127.0.0.1",
                port=config["port"],
                dbname=config["database"],
                user=config["username"],
                password=config["password"],
                connect_timeout=4,
                options="-c statement_timeout=6000 -c lock_timeout=1500",
            ) as conn,
        ):

            async def one(sql):
                return await (await conn.execute(sql)).fetchone()

            check(
                conn.pgconn.used_password
                and (await one("SELECT current_schema() = 'public'"))[0],
                "Проверьте параметры базы",
            )
            role = await one("""SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
            AND datdba=r.oid AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
            FROM pg_roles r JOIN pg_database ON datname=current_database() WHERE rolname=current_user""")
            check(
                role and role[0],
                "Нужен отдельный владелец базы без административных прав",
            )
            await conn.execute("SELECT pg_advisory_xact_lock(681473215)")
            bound = await one("SELECT to_regclass('deck_owner.binding') IS NOT NULL")
            if not bound[0]:
                check(initialize, "База не привязана к этому счёту")
                empty = await one("""SELECT NOT EXISTS(
                  SELECT FROM pg_namespace n WHERE left(nspname,3)<>'pg_' AND nspname NOT IN ('information_schema','public')
                ) AND NOT EXISTS (
                  SELECT FROM pg_class WHERE relnamespace='public'::regnamespace
                ) AND NOT EXISTS (
                  SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace
                ) AND NOT EXISTS (
                  SELECT FROM pg_type WHERE typnamespace='public'::regnamespace
                )""")
                check(empty[0], "Для создания схемы нужна пустая база")
                require_session()
                await conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
                identity = pinned.current()
                check(
                    identity["status"] in ("external", "verified"),
                    "Для создания схемы обновите или проверьте копию движка",
                )
                source = pinned.root if identity["status"] == "verified" else fork
                for name in ("types", "functions", "partitions", "tables"):
                    sql = (source / "schema" / "sql" / (name + ".sql")).read_text()
                    await conn.execute(sql)
                check(
                    pinned.current() == identity, "Сборка изменилась во время настройки"
                )
                await conn.execute("CREATE SCHEMA deck_owner")
                await conn.execute(
                    "CREATE TABLE deck_owner.binding(mode text NOT NULL,account text NOT NULL)"
                )
                await conn.execute(
                    "INSERT INTO deck_owner.binding VALUES (%s,%s)", (mode, account)
                )
            rows = await (
                await conn.execute(
                    "SELECT mode,account FROM deck_owner.binding LIMIT 2"
                )
            ).fetchall()
            check(rows == [(mode, account)], "База закреплена за другим профилем")
            ready = await one("""SELECT bool_and(COALESCE(has_table_privilege(to_regclass(name),'SELECT')
            AND has_table_privilege(to_regclass(name),'INSERT')
            AND has_table_privilege(to_regclass(name),'UPDATE')
            AND has_table_privilege(to_regclass(name),'DELETE'),false))
            FROM unnest(ARRAY['general','trader','account','strategy','instrument','"order"','order_event','position','position_event','account_event']) AS name""")
            check(ready[0], "Проверьте таблицы и права кэша Nautilus")
            require_session()
            return conn.info.server_version
    except (psycopg.Error, TimeoutError, OSError, ValueError):
        raise HTTPException(
            409, "Проверьте PostgreSQL, доступ и SQL-файлы форка"
        ) from None


async def configure(root, q, c, require_session):
    check(
        c.get("adapter", "tbank") == "tbank"
        and c.get("env") in ("sandbox", "production"),
        "Выберите подключение Т-Банка",
    )
    mode = "Sandbox" if c["env"] == "sandbox" else "Live"
    check(
        q.mode == mode
        and q.revision == c.get("revision", "")
        and q.confirm == q.account
        and q.cache,
        "Проверьте среду и номер счёта",
    )
    check(
        any(
            a["id"] == q.account
            and a.get("access") == "ACCOUNT_ACCESS_LEVEL_FULL_ACCESS"
            for a in c["accounts"]
        ),
        "Нужен полный доступ к счёту",
    )
    directory = path(root, mode, q.account)
    check(
        not (directory / "postgres.json").exists(),
        "Профиль управляется файлом postgres.json",
    )
    key = "cache:" + mode + ":" + q.account
    old = get(key)
    config = q.cache.params()
    check(
        config["database"] not in ("postgres", "template0", "template1")
        and "\0" not in config["password"],
        "Проверьте параметры базы",
    )
    if old:
        previous = json.loads(unseal(old["secret"]))
        check(
            all(previous[k] == config[k] for k in ("port", "database", "username")),
            "Можно заменить только пароль закреплённой базы",
        )
    else:
        check(
            not directory.exists() or not any(directory.iterdir()),
            "Есть файлы старого профиля. Проверьте восстановление на сервере.",
        )
    encrypted = seal(json.dumps(config))
    version = await verify(
        config, mode, q.account, not old and q.cache.initialize, require_session
    )
    require_session()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    put(key, dict(secret=encrypted, checked=int(time.time()), version=version))


async def load(root, mode, account, require_session):
    directory = path(root, mode, account)
    record = get("cache:" + mode + ":" + account)
    if not record:
        check(
            (directory / "postgres.json").is_file(),
            "Нужен локальный профиль PostgreSQL для счёта • см. гид",
        )
        return None
    check(
        directory.is_dir() and not (directory / "postgres.json").exists(),
        "Проверьте каталог профиля",
    )
    config = json.loads(unseal(record["secret"]))
    await verify(config, mode, account, False, require_session)
    require_session()
    return config
