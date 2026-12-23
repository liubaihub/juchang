import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from planner import agent
from planner.engine import evaluate, read_section
from planner.local import local_turn

BASE = dict(event="分享会", day="周六", slot="下午", people=45, budget=500,
            pack="基础包", projector=True)


class Model(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        assert "read_plan" in [tool.name for tool in tools]
        return self


def invoke(old, route, args):
    model = Model(responses=[AIMessage("", tool_calls=[
        {"name": route, "args": args, "id": "turn-1"}])])
    return agent.model_turn("查看当前方案", old, [], model)


@pytest.mark.parametrize(("section","keywords"), [
    ("流程", ["14:00", "14:10", "15:00", "15:20", "现场问答"]),
    ("清单", ["姓名贴 × 45", "饮用水 × 45", "285 元", "不含场租"]),
    ("全部", ["14:00", "饮用水 × 45"]),
])
def test_read_only_route(section, keywords):
    old = evaluate(BASE, {}, compare=True)
    reply = invoke(old, "read_plan", {"section": section})
    assert reply["plan"] == old["plan"] and reply["brief"] == BASE
    assert reply["route_args"] == {"section": section}
    assert not reply["trace"] and all(s in reply["text"] for s in keywords)
    assert "笔记本" not in reply["text"]


def test_no_plan_does_not_invent_supplies():
    result = read_section({"plan":None, "brief":{"event":"读书会"}}, "清单")
    assert "总预算" in result["text"] and "姓名贴" not in result["text"]


def test_alternative_slot_and_cost():
    unavailable = evaluate(BASE, {"people":61})
    assert unavailable["plan"] is None and unavailable["brief"]["slot"] == "下午"
    trace = unavailable["trace"]
    assert [s["name"] for s in trace] == ["find_venues", "alternate_times"]
    options = trace[-1]["result"]
    assert [o["slot"] for o in options] == ["上午","晚上"]
    for o in options:
        assert o["day"] == "周六" and o["balance"] == -245
        result = local_turn("改到" + o["day"] + o["slot"] + "，其他要求不变。", unavailable)
        assert result["plan"]["cost"]["total"] == o["total"] == 745
        assert result["plan"]["venue"]["name"] == o["venue"] == "报告厅 F"
        assert result["brief"]["projector"] and result["brief"]["people"] == 61


@pytest.mark.parametrize("change", [{"people":181}, {"space":"室外"}, {"venue":"A"}])
def test_switching_time_cannot_fix_capacity_or_projector(change):
    out = evaluate(BASE, change)
    assert out["plan"] is None
    assert not any(s["name"] == "alternate_times" for s in out["trace"])


def test_keep_locked_room():
    out = evaluate(BASE, {"venue":"F", "people":61})
    assert out["plan"] is None
    assert all(s["venue"] == "报告厅 F" for s in out["trace"][-1]["result"])


def test_compare_never_changes_existing_package():
    out = invoke(evaluate(BASE, {}), "compare_plans", {"pack":"进阶包"})
    assert out["brief"]["pack"] == "基础包"
    assert [o["total"] for o in out["plan"]["options"]] == [465, 690, 915]


def test_agree_matches_recommendation():
    over = evaluate(BASE, {"budget":700,"pack":"进阶包"})
    assert over["plan"]["recommendation"] == "标准包"
    accepted = local_turn("确认", over)
    assert accepted["brief"]["pack"] == "标准包"


@pytest.mark.parametrize("text", ["人数改成0人","-1人","报名人数为10001位"])
def test_bad_count_is_rejected_before_model(monkeypatch, text):
    monkeypatch.setattr(agent, "mode", lambda: "model")
    monkeypatch.setattr(agent, "get_model", lambda: pytest.fail("unexpected model call"))
    with pytest.raises(ValidationError):
        agent.turn(text, evaluate(BASE, {}), [])
