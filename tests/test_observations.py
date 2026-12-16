import json
import sqlite3

from deck import observations as obs


def test_series_breaks_on_failures_clock_jump_restart_pause():
    result = {}

    def point(
        t,
        *,
        session="a",
        group="headless",
        state="fresh",
        phase="running",
        now=None,
        **kw,
    ):
        node = dict(phase=phase, feed=dict(state=state, age_ms=25), **kw)
        obs.sample(
            result,
            node,
            dict(cpu=1, rss=60),
            dict(cpu=3, rss=255),
            42,
            group,
            session,
            t,
            now or t,
        )

    point(100)
    point(160)
    point(220, group="connected")
    assert result["longest"] == 120 and result["fresh"] == 3
    assert "api_cpu" not in result["groups"]["connected"]
    point(280, state="stale")
    point(340)
    point(400, phase="paused", recovery=True)
    point(460)
    point(560)
    point(620, session="b")
    point(680, session="b", now=800)
    assert result["gaps"] == 3 and result["streak"] == 0 and result["unavailable"] == 1
    assert result["unhealthy"] == 2 and result["reviews"] == 1
    assert result["covered"] == 120
    assert result["groups"]["headless"]["combined_rss"]["peak"] == 315


def test_week_compact_and_mismatches():
    db = sqlite3.connect(":memory:")
    obs.setup(db)
    result = {}
    for i in range(7 * 24 * 60 + 1):
        obs.sample(
            result,
            dict(phase="running", feed=dict(state="fresh", age_ms=i)),
            dict(cpu=2, rss=65),
            dict(cpu=1, rss=280),
            50,
            "connected",
            "a",
            i * 60,
            i * 60,
        )
    assert result["longest"] == 7 * 86400 and len(json.dumps(result)) < 2048
    db.execute("INSERT INTO observation VALUES (?,?)", ("x", json.dumps(result)))
    strategy = dict(id="0", version=2, plugin="user")
    build = dict(status="verified", manifest="xyz")
    run = dict(
        id="x",
        mode="Sandbox",
        phase="running",
        engine_build=build,
        strategy=strategy,
        code="abc",
        risk=dict(order=10),
        connection="PRIVATE",
    )
    output = obs.report(db, run, [strategy], run["risk"], build, "abc")
    assert output["same_engine"] and output["same_risk"] and output["same_strategy"]
    assert "session" not in output["stats"] and "PRIVATE" not in repr(output)
    changed = obs.report(
        db, run, [strategy], dict(order=100), dict(status="external"), "def"
    )
    assert not any(changed[k] for k in ("same_engine", "same_risk", "same_strategy"))
    run["engine_build"] = dict(status="external")
    assert not obs.report(db, run, [strategy], {}, run["engine_build"], "abc")[
        "same_engine"
    ]


def test_headless_process_and_restart(tmp_path):
    import subprocess
    import sys
    import time

    directory = tmp_path / "node"
    directory.mkdir()
    db = sqlite3.connect(tmp_path / "deck.db")
    obs.setup(db)
    sampler = obs.Sampler(tmp_path)
    with subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(20)"], cwd=directory
    ) as proc:
        try:
            records = [
                dict(
                    mode="Paper",
                    id="node",
                    pid=proc.pid,
                    at=time.time(),
                    strategy={"symbol": "SBER"},
                )
            ]
            sampler.poll(records, False, False)
            assert not db.execute("SELECT data FROM observation").fetchall()
            (directory / "status.json").write_text(
                json.dumps(
                    dict(
                        phase="running",
                        updated=time.time(),
                        bid="302",
                        ask="303",
                        feed=dict(
                            quote_ms=int(time.time() * 1000),
                            state="fresh",
                            max_age_ms=15000,
                        ),
                    )
                )
            )
            sampler.poll(records, False, False)
            sampler.poll(records, False, False)

            def read():
                return json.loads(
                    db.execute("SELECT data FROM observation").fetchone()[0]
                )

            assert (
                read()["samples"] == 1
                and read()["groups"]["headless"]["api_rss"]["peak"] > 0
            )
            obs.Sampler(tmp_path).poll(records, True, True)
            result = read()
            assert result["samples"] == 2 and result["gaps"] == 1
            assert result["groups"]["connected_research"]["node_rss"]["peak"] > 0
            assert result["fresh"] == 2 and result["covered"] == 0
            sampler.poll([], False, False)
            assert not sampler.previous and not sampler.due
        finally:
            proc.terminate()
    db.close()
