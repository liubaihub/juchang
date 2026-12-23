"""Cloud adapter checks use recorded HTTP shapes without contacting a model service."""
import asyncio
from copy import deepcopy
import json

import pytest

from planner import studio
from planner.cloud_model import CloudModel
from planner.engine import evaluate
from planner.errors import ProviderError


BASE = dict(event="分享会", day="周六", slot="下午", people=30, budget=500,
            pack="标准包", projector=True)
MODEL = "test-chat-model"


def message(content=None, *, tool=None, arguments=None):
    result = {"content": content}
    if tool:
        result["tool_calls"] = [{"id": "call-test", "type": "function", "function": {
            "name": tool, "arguments": json.dumps(arguments, ensure_ascii=False),
        }}]
    return {"choices": [{"message": result}]}


class RecordedTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    async def __call__(self, method, url, headers, payload, timeout):
        self.requests.append(deepcopy(dict(method=method, url=url, headers=headers,
                                           payload=payload, timeout=timeout)))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response if isinstance(response, tuple) else (200, response)


def adapter(transport):
    return CloudModel("https://model.example/v1", "test-key", transport, model=MODEL)


def planned():
    result = evaluate({}, BASE)
    state = dict(id="a" * 32, version=4, title="分享会", brief=result["brief"],
                 plan=result["plan"], studio={})
    studio.sync({"plan": None}, state["plan"], state["studio"])
    return state


def proposal(prefix="新稿"):
    return {key: prefix + key for key in studio.Proposal.model_fields}


def test_model_tool_arguments_drive_real_business_tools():
    transport = RecordedTransport(message(tool="revise_event", arguments={"people": 45}))
    before = planned()
    result = asyncio.run(adapter(transport).turn("报名人数增加到45人，其他不变", before, []))
    assert result["route"] == "revise_event"
    assert result["route_args"] == {"people": 45}
    assert result["plan"]["cost"]["total"] == 690
    assert result["plan"]["venue"]["code"] == "B"
    assert result["brief"]["people"] == 45
    assert before["plan"]["cost"]["total"] == 460
    assert result["mode"] == "model" and result["model"] == MODEL
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request["url"] == "https://model.example/v1/chat/completions"
    assert {tool["function"]["name"] for tool in request["payload"]["tools"]} == {
        "revise_event", "compare_plans", "read_plan", "show_catalog"}


def test_comparison_keeps_booking_and_checks_real_prices():
    transport = RecordedTransport(message(tool="compare_plans", arguments={"people": 45}))
    before = planned()
    result = asyncio.run(adapter(transport).turn("只试算人数改为45人，对比套餐", before, []))
    assert result["preview_only"]
    assert result["plan"] == before["plan"]
    assert result["brief"] == before["brief"]
    assert "690" in result["text"]


@pytest.mark.parametrize("response", [
    message(tool="revise_event", arguments={"people": 0}),
    message(tool="invent_reservation", arguments={}),
    {"choices": []},
])
def test_invalid_model_result_raises_without_mutating_previous(response):
    transport = RecordedTransport(response)
    before = planned()
    snapshot = deepcopy(before)
    with pytest.raises(ProviderError):
        asyncio.run(adapter(transport).turn("更新活动", before, []))
    assert before == snapshot


def test_plain_chat_cannot_replace_computed_budget():
    transport = RecordedTransport(message("欢迎继续完善活动，预算应以核算结果为准。"))
    before = planned()
    result = asyncio.run(adapter(transport).turn("你好", before, []))
    assert result["plan"] == before["plan"]
    assert result["brief"] == before["brief"]
    assert result["trace"] == []


def test_routing_uses_read_plan_and_omits_staff_history():
    transport = RecordedTransport(message(tool="read_plan", arguments={"section": "清单"}))
    before = planned()
    before["studio"]["team"]["names"] = ["名单保密甲", "名单保密乙", "名单保密丙"]
    history = [
        {"route": "revise_event", "user": "周六30人分享会", "text": "核算460元"},
        {"route": "staff", "user": "工作人员是名单保密甲", "text": "名单保密乙负责主持"},
    ]
    result = asyncio.run(adapter(transport).turn("查看物料清单", before, history))
    assert result["route"] == "read_plan" and result["route_args"] == {"section": "清单"}
    assert result["plan"] == before["plan"]
    assert "物料清单" in result["text"]
    sent = json.dumps(transport.requests[0]["payload"], ensure_ascii=False)
    assert "名单保密" not in sent
    assert "核算460元" in sent


def test_structured_generation_retries_json_once_and_preserves_staff_privacy():
    ideas = {"ideas": [{"title": f"摄影创意{i}", "method": f"手机摄影玩法{i}",
                         "outcome": f"摄影成果{i}"} for i in range(3)]}
    transport = RecordedTransport(message("不符合结构的第一稿"),
                                  message(json.dumps(ideas, ensure_ascii=False)))
    before = planned()
    before["studio"]["team"]["names"] = ["保密成员甲", "保密成员乙", "保密成员丙"]
    history = [{"route": "staff", "user": "名单保密成员甲", "text": "分工保密成员乙"}]
    result = asyncio.run(adapter(transport).turn("想三个摄影创意", before, history, "ideas",
                                                 studio.Options(topic="校园摄影")))
    assert result["studio"]["ideas"] == ideas["ideas"]
    assert result["studio"]["team"]["names"] == before["studio"]["team"]["names"]
    assert len(transport.requests) == 2
    payloads = json.dumps([r["payload"] for r in transport.requests], ensure_ascii=False)
    assert "保密成员" not in payloads
    assert "校园摄影" in payloads


def test_two_invalid_drafts_raise_and_leave_existing_draft_intact():
    transport = RecordedTransport(message("invalid-first"), message("invalid-second"))
    before = planned()
    before["studio"]["draft"] = proposal("手动保留")
    snapshot = deepcopy(before)
    with pytest.raises(ProviderError):
        asyncio.run(adapter(transport).turn("重新生成策划书", before, [], "proposal"))
    assert len(transport.requests) == 2
    assert before == snapshot


def test_compound_booking_change_generates_against_new_plan_once():
    transport = RecordedTransport(message(tool="Proposal", arguments=proposal()))
    before = planned()
    before["studio"]["draft"] = proposal("旧稿")
    before["studio"]["team"]["done"] = [2]
    snapshot = deepcopy(before)
    result = asyncio.run(adapter(transport).turn("报名人数改为45人，重新生成活动策划书", before, []))
    assert result["brief"]["people"] == 45
    assert result["plan"]["cost"]["total"] == 690
    assert result["studio"]["draft"] == proposal()
    assert result["studio"]["team"]["done"] == []
    assert len(transport.requests) == 1
    context = json.loads(transport.requests[0]["payload"]["messages"][-1]["content"])
    assert context["活动"]["people"] == 45
    assert context["场地"]["code"] == "B"
    assert "待修改的原稿" not in context
    assert before == snapshot


@pytest.mark.parametrize(("text", "schema", "generated", "changed"), [
    ("只修改招募文案，其他不变", "Invitation", {"invitation": "用提问开始的新招募文案"}, "invitation"),
    ("仅重写复盘部分，其他不变", "Proposal", proposal(), "review"),
])
def test_partial_revision_preserves_every_other_section(text, schema, generated, changed):
    transport = RecordedTransport(message(tool=schema, arguments=generated))
    before = planned()
    before["studio"]["draft"] = proposal("手动校订")
    before["studio"]["team"]["done"] = [1, 3]
    snapshot = deepcopy(before)
    result = asyncio.run(adapter(transport).turn(text, before, [], "proposal"))
    assert result["studio"]["draft"] == {**before["studio"]["draft"], changed: generated[changed]}
    assert result["studio"]["team"] == before["studio"]["team"]
    assert before == snapshot


def test_timeout_is_sanitized_and_keeps_previous_state():
    transport = RecordedTransport(TimeoutError("secret-url-or-key-must-not-leak"))
    before = planned()
    snapshot = deepcopy(before)
    with pytest.raises(ProviderError) as error:
        asyncio.run(adapter(transport).turn("继续更新活动", before, []))
    assert "超时" in str(error.value) and "保留" in str(error.value)
    assert "secret-url-or-key" not in str(error.value)
    assert before == snapshot


@pytest.mark.parametrize("status", [401, 429, 503])
def test_provider_http_errors_do_not_expose_response_or_credentials(status):
    transport = RecordedTransport((status, {"error": "private-upstream-detail test-key"}))
    with pytest.raises(ProviderError) as error:
        asyncio.run(adapter(transport).turn("继续更新", planned(), []))
    assert "private-upstream-detail" not in str(error.value)
    assert "test-key" not in str(error.value)


def test_staff_changes_are_processed_without_model_or_transmitting_names():
    transport = RecordedTransport()
    before = planned()
    result = asyncio.run(adapter(transport).turn("安排工作人员", before, [], "staff",
        studio.Options(size=2, names=["保密甲", "保密乙"])))
    assert result["studio"]["team"]["names"] == ["保密甲", "保密乙"]
    assert result["plan"] == before["plan"]
    assert not transport.requests
