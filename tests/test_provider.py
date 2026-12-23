import json
from functools import partial

import httpx
import pytest

from planner import agent, check_model, provider


@pytest.fixture(autouse=True)
def options(monkeypatch):
    agent.get_model.cache_clear()
    for key in ("MODEL", "BASE_URL", "API_KEY"):
        monkeypatch.setenv("PLANNER_" + key, "")
    yield
    agent.get_model.cache_clear()


def test_config_requires_only_address_and_key(monkeypatch):
    assert agent.mode() == "local"
    assert check_model.check() == 1
    monkeypatch.setenv("PLANNER_BASE_URL", "https://example.invalid")
    assert agent.mode() == "incomplete"
    monkeypatch.setenv("PLANNER_API_KEY", "test-only")
    assert agent.mode() == "model"


@pytest.mark.parametrize(("address", "root"), [
    ("https://example.invalid/", "https://example.invalid/v1"),
    ("https://example.invalid/v1", "https://example.invalid/v1"),
    ("https://example.invalid/api/v3/chat/completions/", "https://example.invalid/api/v3"),
    ("http://localhost:8000/chat/completions", "http://localhost:8000"),
])
def test_normalize(address, root):
    assert provider.api_root(address) == root


@pytest.mark.parametrize("address", ["example.invalid", "https://", "https://example.invalid/v1?key=X"])
def test_bad_address(address):
    with pytest.raises(agent.ProviderError):
        provider.api_root(address)


def test_model_eligibility():
    models = [{"id":"embedding-v1"}, {"id":"chat-a", "capabilities":{"tools":False}},
              {"id":"chat-b"}, {"id":"chat-c", "supported_parameters":["tools"]}]
    assert provider.choose_model({"data":models}) == "chat-c"
    assert provider.choose_model({"models":["image-1", "small-chat"]}) == "small-chat"
    with pytest.raises(agent.ProviderError, match="PLANNER_MODEL"):
        provider.choose_model({"data":models[:2]})


def test_explicit_skips_list(monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "my-model")
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("unexpected request"))
    assert provider.resolve_model("https://example.invalid/v1", "test-only", 5) == "my-model"


@pytest.mark.parametrize(("code", "hint"), [(401, "认证"), (404, "PLANNER_MODEL"), (429, "限流")])
def test_sanitized_errors(monkeypatch, code, hint):
    def get(url, **kwargs):
        return httpx.Response(code, request=httpx.Request("GET", url), text="private-response")
    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(agent.ProviderError, match=hint) as err:
        provider.resolve_model("https://example.invalid/v1", "test-only", 2)
    assert "private-response" not in str(err.value)
    assert "test-only" not in str(err.value)


def test_two_field_integration(monkeypatch, capsys):
    calls = []
    monkeypatch.setenv("PLANNER_BASE_URL", "https://example.invalid/v1/chat/completions")
    monkeypatch.setenv("PLANNER_API_KEY", "test-only")

    def service(req):
        assert req.headers["authorization"] == "Bearer test-only"
        calls.append(req.url.path)
        if req.method == "GET":
            return httpx.Response(200, json={"data":[{"id":"embed-1"}, {"id":"test-chat"}]})
        body = json.loads(req.content)
        assert body["model"] == "test-chat"
        assert len(body["messages"]) == 2
        args = dict(event="分享会", day="周六", slot="下午", people=30,
                    budget=500, projector=True, pack="标准包")
        msg = {"role":"assistant", "content":None, "tool_calls":[{"id":"test","type":"function",
               "function":{"name":"revise_event","arguments":json.dumps(args)}}]}
        return httpx.Response(200,json={"id":"sample","created":1,"model":"test-chat","object":"chat.completion",
                    "choices":[{"message":msg,"finish_reason":"tool_calls","index":0}]})

    with httpx.Client(transport=httpx.MockTransport(service)) as client:
        monkeypatch.setattr(httpx, "get", client.get)
        monkeypatch.setattr(agent, "ChatOpenAI", partial(agent.ChatOpenAI, http_client=client))
        assert check_model.check() == 0
        assert agent.get_model().model_name == "test-chat"
    assert calls == ["/v1/models", "/v1/chat/completions"]
    output = capsys.readouterr().out
    assert "test-only" not in output
    assert "460" in output and "calculate_budget" in output
