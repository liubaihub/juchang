"""Regression checks for multi-part requests and draft preservation."""
import pytest

from planner import agent
from test_planner import START, chat, client, new
from test_studio import Fake, action


def with_draft(client):
    planned = chat(client, new(client), START + "生成完整策划书")
    edited = action(client, planned, "edit", edits={"goal": "保存我的手动修改"})
    return action(client, edited, "check", task=1, done=True)


@pytest.mark.parametrize("text", ["只试算人数改为45人", "人数改为45人，对比套餐"])
def test_trials_keep_current_booking(client, text):
    original = with_draft(client)
    trial = chat(client, original, text)
    pair = trial["history"][-1]
    assert pair["preview_only"] and "690" in pair["text"] and "是否更换" not in pair["text"]
    for key in ("plan", "brief", "studio"):
        assert original[key] == trial[key]
    assert chat(client, trial, "报名增加了15人")["brief"]["people"] == 45


def test_compound_rewrite_in_one_commit(client):
    original = with_draft(client)
    s = chat(client, original, "报名人数改为45人，重新生成活动策划书")
    assert s["version"] == original["version"] + 1
    assert s["plan"]["venue"]["code"] == "B" and s["plan"]["cost"]["total"] == 690
    assert s["studio"]["draft"] and s["studio"]["team"]["done"] == []
    assert [t["name"] for t in s["history"][-1]["trace"]][:2] == ["find_venues", "calculate_budget"]


def test_participants_and_staff_are_separate(client):
    initial = chat(client, new(client), START + "另有3名志愿者，帮我分工")
    assert initial["studio"]["team"]["size"] == 3 and initial["brief"]["people"] == 30
    changed = chat(client, initial, "报名人数改为45人，另外安排4名志愿者分工")
    assert changed["studio"]["team"]["size"] == 4 and changed["brief"]["people"] == 45


def test_edit_does_not_replace_unrelated_copy(client, monkeypatch):
    s = with_draft(client)
    before = s["studio"]
    s = action(client, s, "revise", changes={"budget": 800})
    assert s["studio"] == before and s["plan"]["cost"]["balance"] == 340
    s = chat(client, s, "只修改复盘部分")
    assert s["studio"] == before and "手动校订" in s["history"][-1]["text"]
    monkeypatch.setattr(agent, "mode", lambda: "model")
    monkeypatch.setattr(agent, "get_model", Fake)
    edited = chat(client, s, "仅重写复盘部分，其他不变")
    assert edited["studio"]["draft"] == {**before["draft"], "review": "文本review"}
    assert edited["studio"]["team"] == before["team"]
