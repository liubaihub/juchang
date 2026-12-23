import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_openai import ChatOpenAI

from planner import agent
from planner.engine import evaluate
from planner.local import extract, local_turn

START = "周六下午办一场30人分享会，需要投影，预算500元，标准包。"
EMPTY = {"brief": {}, "plan": None}
BASE = dict(event="分享会", day="周六", slot="下午", people=30, budget=500,
            pack="标准包", projector=True)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_DB", str(tmp_path / "case.db"))
    for key in ("MODEL", "API_KEY", "BASE_URL"):
        monkeypatch.setenv("PLANNER_" + key, "")
    from planner import server
    with TestClient(server.create_app(server.Settings(tmp_path / "case.db"))) as c:
        yield c


def new(c):
    res = c.post("/api/sessions")
    assert res.status_code == 201
    return res.json()


def chat(c, state, text, expected=200):
    url = f"/api/sessions/{state['id']}/chat"
    res = c.post(url, json={"text": text, "version": state["version"]})
    assert res.status_code == expected, res.text
    return res.json()


def test_three_turns(client):
    first = chat(client, new(client), START)
    assert first["brief"] == BASE
    assert first["plan"]["cost"]["total"] == 460
    second = chat(client, first, "报名增加到了45人，其他不变")
    assert second["brief"] == {**BASE, "people": 45}
    assert second["plan"]["venue"]["code"] == "B"
    assert second["plan"]["cost"]["balance"] == -190
    assert [x["name"] for x in second["history"][-1]["trace"]] == [
        "find_venues", "calculate_budget", "compare_packages"]
    third = chat(client, second, "那就换基础包，预算别涨")
    assert third["plan"]["cost"]["total"] == 465
    assert third["plan"]["cost"]["balance"] == 35
    assert third["brief"] == {**BASE, "people": 45, "pack": "基础包"}


def test_session_isolation_and_reopen(client):
    first = chat(client, new(client), START)
    other = chat(client, new(client), "预算多少")
    assert not other["brief"] and not other["plan"]
    assert len(client.get("/api/sessions").json()) == 2
    from planner import server
    settings = server.Settings(client.app.state.service.store.path)
    with TestClient(server.create_app(settings)) as reopened:
        assert reopened.get("/api/sessions/" + first["id"]).json() == first
    assert client.get("/api/sessions/missing").status_code == 404


def test_stale_update(client):
    initial = new(client)
    first = chat(client, initial, START)
    chat(client, initial, "改成90人", 409)
    assert client.get("/api/sessions/" + first["id"]).json() == first


@pytest.mark.parametrize("message", ["", "   ", "0人", "-4人", "预算-1元", "a" * 2001])
def test_invalid_does_not_overwrite(client, message):
    first = chat(client, new(client), START)
    chat(client, first, message, 422)
    assert client.get("/api/sessions/" + first["id"]).json() == first


@pytest.mark.parametrize(("count","code"), [(1,"A"),(40,"A"),(41,"B"),(60,"B"),(61,None)])
def test_seat_limit(count, code):
    out = evaluate(BASE, {"people": count})
    if code:
        assert out["plan"]["venue"]["code"] == code
    else:
        assert not out["plan"] and out["trace"][-1]["name"] == "alternate_times"


def test_ask_for_missing_conditions():
    first = local_turn("周六下午分享会，三十人，需要投影", EMPTY)
    assert not first["trace"] and "总预算" in first["text"]
    next_turn = local_turn("五百元", first)
    assert next_turn["plan"]["cost"]["total"] == 460
    assert "暂按" in next_turn["text"]


def test_tight_budget_and_comparison():
    out = evaluate(BASE, {"budget": 0})
    assert out["plan"]["cost"]["balance"] == -460
    assert "基础包方案也需要" in out["text"]
    out = evaluate(BASE, {"budget":460})
    assert out["plan"]["cost"]["balance"] == 0
    comparison = local_turn("对比基础包和标准包", out)
    assert comparison["brief"]["pack"] == "标准包"
    assert len(comparison["plan"]["options"]) == 3


def test_confirm_only_after_offer():
    out = evaluate(BASE, {"people":45})
    assert local_turn("可以", out)["plan"]["cost"]["total"] == 465
    assert local_turn("好的", evaluate(BASE, {}))["brief"] == BASE


@pytest.mark.parametrize(("msg","expected"), [
    ("人数增加15人", {"people":45}),
    ("预算减少100元", {"budget":400}),
    ("周五晚上", {"day":"周五","slot":"晚上"}),
    ("不用投影", {"projector":False}),
    ("预算改成1,200元", {"budget":1200}),
    ("人数改成４５人", {"people":45}),
    ("人数从30人改为45人", {"people":45}),
    ("预算从500元改到750元", {"budget":750}),
    ("不要换成基础包", {}),
    ("不要标准包，换成基础包", {"pack":"基础包"}),
])
def test_change_only_the_requested_field(msg, expected):
    assert extract(msg, BASE)[0] == expected


def test_venue_choice_and_time():
    out = local_turn("改到周五晚上", evaluate(BASE, {}))
    assert out["plan"]["venue"]["code"] == "B"
    limited = local_turn("指定A室", out)
    assert not limited["plan"] and "时段已占用" in limited["text"]
    assert local_turn("自动选场地", limited)["plan"]["venue"]["code"] == "B"
    assert not evaluate(BASE, {"space":"室外"})["plan"]
    assert evaluate(BASE, {"projector":False, "space":"室外"})["plan"]["venue"]["code"] == "C"


def test_incomplete_provider_config(client, monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "example")
    assert "不完整" in chat(client, new(client), START, 502)["detail"]


def test_provider_timeout_preserves_state(client, monkeypatch):
    state = chat(client, new(client), START)
    monkeypatch.setattr(agent, "mode", lambda:"model")
    def timeout():
        raise TimeoutError("sensitive upstream detail")
    monkeypatch.setattr(agent, "get_model", timeout)
    err = chat(client, state, "改成45人", 502)
    assert "超时" in err["detail"] and "sensitive" not in str(err)
    assert client.get("/api/sessions/" + state["id"]).json() == state


def test_chat_completions_protocol(client, monkeypatch):
    """模拟 HTTP 传输，实际使用 ChatOpenAI、create_agent 和注册工具，不调用真实大模型。"""
    queue = [("revise_event", BASE), ("revise_event", {"people":45}),
             ("compare_plans", {}), ("revise_event", {"pack":"基础包"}), ("show_catalog", {})]
    def transport(req):
        assert req.url.path == "/v1/chat/completions"
        body = json.loads(req.content)
        assert body["messages"][0]["role"] == "system"
        assert {t["function"]["name"] for t in body["tools"]} >= {"revise_event","compare_plans","show_catalog"}
        name, args = queue.pop(0)
        msg = {"role":"assistant", "content":None, "tool_calls":[{"id":"test01","type":"function",
               "function":{"name":name,"arguments":json.dumps(args,ensure_ascii=False)}}]}
        return httpx.Response(200,json={"id":"sample","created":1,"model":"mock","object":"chat.completion",
                  "choices":[{"message":msg,"finish_reason":"tool_calls","index":0}]})
    with httpx.Client(transport=httpx.MockTransport(transport)) as mock:
        model = ChatOpenAI(api_key="mock-only",model="mock",base_url="https://example.invalid/v1",
                           http_client=mock,max_retries=0)
        monkeypatch.setattr(agent,"get_model",lambda:model)
        monkeypatch.setattr(agent,"mode",lambda:"model")
        state = new(client)
        for text, total in [(START,460), ("45人",690), ("比较价格",690), ("就基础包吧",465), ("查看价目表",465)]:
            state = chat(client,state,text)
            assert state["plan"]["cost"]["total"] == total
        assert "演示场地" in state["history"][-1]["text"]
        assert not queue
