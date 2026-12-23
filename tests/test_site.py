"""Production and desktop workflows against fresh isolated databases."""
import json
import sqlite3
import secrets
import pytest
from fastapi.testclient import TestClient

from planner import agent
from planner.server import create_app
from planner.settings import Settings
from planner.storage import Store, StaleSession
from test_planner import START, BASE, chat, new


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "mode", lambda: "local")
    return Settings(tmp_path / "site.db", production=True, domain="events.example.org",
                    proxy_token=secrets.token_hex(32))


def account(settings, name):
    return {"X-Planner-User": name, "X-Planner-Proxy": settings.proxy_token,
            "X-Forwarded-Proto": "https", "Origin": "https://" + settings.domain}


def login(settings, name="teacher"):
    return TestClient(create_app(settings), base_url="https://" + settings.domain,
                      headers=account(settings, name))


def test_gateway_and_session_ownership(site):
    with TestClient(create_app(site), base_url="https://" + site.domain) as c:
        assert c.get("/health/live").json()["status"] == "ok"
        assert c.get("/health/ready").json()["status"] == "ready"
        assert c.get("/api/sessions").status_code == 403
        c.headers.update(account(site, "alice"))
        assert c.get("/docs").status_code == c.get("/openapi.json").status_code == 404
        config = c.get("/api/config")
        assert config.json()["account"] == "alice"
        assert config.headers["cache-control"] == "no-store"
        assert config.headers["x-request-id"] and site.proxy_token not in config.text
        assert c.get("/").status_code == 200
        assert c.post("/api/sessions", headers={"Origin":"https://other.example.org"}).status_code == 403
        a = chat(c, new(c), START)
        c.headers.update(account(site, "bob"))
        assert c.get("/api/sessions").json() == []
        assert c.get("/api/sessions/" + a["id"]).status_code == 404
        chat(c, a, "45人", 404)
        b = new(c)
        assert b["id"] != a["id"]
    with login(site, "alice") as c:
        assert c.get("/api/sessions/" + a["id"]).json() == a
        assert len(c.get("/api/sessions").json()) == 1


def test_schema_migration_is_idempotent_and_keeps_local_records(site):
    with sqlite3.connect(site.database) as db:
        db.executescript("""
          CREATE TABLE sessions (id TEXT PRIMARY KEY,title TEXT NOT NULL,updated TEXT NOT NULL,
              version INTEGER NOT NULL DEFAULT 0,data TEXT NOT NULL);
          CREATE TABLE turns (session_id TEXT NOT NULL,version INTEGER NOT NULL,entry TEXT NOT NULL,
              PRIMARY KEY(session_id,version));
        """)
        db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)",
                   ("first","已保存","2026",1,json.dumps({"brief":{},"plan":None})))
        db.execute("INSERT INTO turns VALUES(?,?,?)", ("first",1,json.dumps({"text":"original"})))
    with login(site, "local") as remote:
        assert remote.get("/api/sessions").json() == []
    with TestClient(create_app(Settings(site.database))) as local:
        state = local.get("/api/sessions/first").json()
        assert state["version"] == 1 and state["history"] == [{"text":"original"}]
        assert state["title"] == "已保存"


def test_write_budget_and_limits(site):
    from dataclasses import replace
    with login(replace(site, writes_per_minute=1)) as c:
        new(c)
        denied = c.post("/api/sessions")
        assert denied.status_code == 429 and "retry-after" in denied.headers
        c.headers.update(account(site, "other"))
        new(c)
        assert c.post("/api/sessions", content=b"x" * 65537).status_code == 413


def test_paged_history_gaps_and_delta(site):
    from dataclasses import replace
    with login(replace(site, writes_per_minute=100)) as c:
        s = chat(c, new(c), START)
        path = "/api/sessions/" + s["id"]
        c.headers.update({"X-Planner-Delta":"1"})
        for n in range(32):
            msg = {"text": f"查看流程{n}", "version":s["version"]}
            r = c.post(path + "/chat",json=msg)
            assert r.status_code == 200
            s = r.json()
            assert s["delta"] and len(s["history"]) == 1
        check = c.post(path + "/chat", json={"text":"打勾","version":s["version"],
                       "action":"check","params":{"task":1,"done":True}}).json()
        assert check["history"] == [] and check["studio"]["team"]["done"] == [1]
        recent = c.get(path).json()
        assert len(recent["history"]) == 30
        older = c.get(path, params={"before":recent["history_before"]}).json()
        assert older["history_before"] is None
        assert [x["user"] for x in older["history"]+recent["history"]] == [
            START, *(f"查看流程{n}" for n in range(32))]
        new(c)
        assert c.get("/api/sessions?offset=1&limit=1").json()[0]["id"] == s["id"]
        assert c.get(path + "?limit=0").status_code == 422


def test_concurrency_guard_and_stale_commit(site):
    with login(site) as c:
        s = new(c)
        service = c.app.state.service
        with service.reserve(("site:teacher",s["id"])):
            chat(c, s, START, 429)
        first = chat(c, s, START)
        with pytest.raises(StaleSession):
            service.store.commit("site:teacher",s["id"],0,{},"changed",{},delta=True)
        assert c.get("/api/sessions/"+s["id"]).json() == first


def test_direct_updates_and_time_choices(site, monkeypatch):
    with login(site) as c:
        s = new(c)
        path = "/api/sessions/" + s["id"] + "/chat"
        monkeypatch.setattr(agent,"mode",lambda:"model")
        monkeypatch.setattr(agent,"get_model",lambda:pytest.fail("structured form must not use a model"))
        def update(state, changes):
            return c.post(path,json={"version":state["version"],"text":"修改条件","action":"revise",
                                     "params":{"changes":changes}}).json()
        s = update(s,{**BASE,"projector":False})
        assert s["plan"]["cost"]["total"] == 400
        s = update(s,{"budget":550})
        assert s["plan"]["cost"]["total"] == 400 and s["plan"]["cost"]["balance"] == 150
        s = update(s,{"people":61,"projector":True,"pack":"基础包"})
        assert len(s["time_options"]) == 2
        monkeypatch.setattr(agent,"mode",lambda:"local")
        viewed = chat(c,s,"查看价目表")
        assert viewed["time_options"] == s["time_options"]
        chosen = update(viewed,{"slot":"上午"})
        assert not chosen.get("time_options") and chosen["plan"]["cost"]["total"] == 745


def test_production_config_requires_explicit_identity(tmp_path,monkeypatch):
    for k in ("DOMAIN","PROXY_TOKEN","DB","BASE_URL","API_KEY","MODEL"):
        monkeypatch.delenv("PLANNER_"+k,raising=False)
    monkeypatch.setenv("PLANNER_ENV","production")
    with pytest.raises(ValueError,match="PLANNER_DB"):
        Settings.from_env()
    monkeypatch.setenv("PLANNER_DB",str(tmp_path / "sample.sqlite"))
    with pytest.raises(ValueError,match="DOMAIN"):
        Settings.from_env()
    monkeypatch.setenv("PLANNER_DOMAIN","events.example.org")
    with pytest.raises(ValueError,match="PROXY_TOKEN"):
        Settings.from_env()
    monkeypatch.setenv("PLANNER_PROXY_TOKEN",secrets.token_hex(32))
    assert Settings.from_env().production
