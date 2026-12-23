"""创意、分工和交付文档均与指定会话绑定，普通测试不访问外部服务。"""
import json
from types import SimpleNamespace

import pytest

from planner import agent, studio
from planner.engine import evaluate
from test_planner import BASE, START, client, new, chat


def action(client, state, name, status=200, **params):
    url = f"/api/sessions/{state['id']}/chat"
    response = client.post(url, json={"text":"前端操作", "version":state["version"],
                                      "action":name, "params":params})
    assert response.status_code == status, response.text
    return response.json()


@pytest.mark.parametrize("size", [1, 2, 4, 6, 7, 20])
def test_everyone_has_work(size):
    team = studio.staffing(evaluate({}, BASE)["plan"], size)
    assert len(team["duties"]) == 6
    assert "投影" in team["duties"][2]["detail"]
    ids = [num for d in team["duties"] for num in d["owners"]]
    counts = [ids.count(i) for i in range(size)]
    assert set(ids) == set(range(size)) and max(counts)-min(counts) <= 1


def test_group_headcount_and_mismatch():
    assert studio.grouping(45) == "9 组，每组 5 人"
    assert studio.grouping(18) == "4 组，其中 2 组 5 人，2 组 4 人"
    assert studio.check_grouping("桌椅按六组每组七人摆放", 45) == "桌椅按9 组，每组 5 人摆放"
    assert studio.check_grouping("分成3组，每组6人", 18) == "分成3组，每组6人"
    assert studio.check_grouping("每组派两名代表", 18) == "每组派两名代表"


def test_duties_fit_venue():
    plan = evaluate(BASE, {"projector": False, "space":"室外"})["plan"]
    assert "检查天气" in studio.staffing(plan, 4)["duties"][2]["detail"]


@pytest.mark.parametrize(("text","size"), [
    ("45人参加，另有4名志愿者",4), ("安排十二名工作人员",12),
    ("工作人员改为五人",5), ("志愿者有20人",20), ("安排两人分工",2),
    ("总共45名学生，志愿者有3位",3), ("没有给出人数，请分配岗位",None)])
def test_team_size(text, size):
    assert studio.staff_size(text) == size


@pytest.mark.parametrize("fields", [
    {"size":0}, {"size":21}, {"size":1, "names":["一","二"]}, {"task":6},
    {"topic":"A"*81}, {"size":1, "names":["A"*21]}, {"index":3}])
def test_invalid_options_do_not_write(client, fields):
    s = new(client)
    action(client, s, "staff", 422, **fields)
    assert client.get("/api/sessions/"+s["id"]).json() == s


def test_creative_first_and_saved_preview(client):
    s = action(client, new(client), "ideas", topic="校园摄影", audience="新生")
    ideas = s["studio"]["ideas"]
    assert len({i["title"] for i in ideas}) == 3 and not s["plan"]
    s = chat(client, s, "我选第二个创意")
    assert s["studio"]["selected"] == ideas[1]
    s = chat(client, s, START)
    s = chat(client, s, "写一份完整策划书")
    original = s["studio"]["draft"]
    assert original["title"] == ideas[1]["title"] and "新生" in original["goal"]
    assert s["plan"]["cost"]["total"] == 460
    s = chat(client, s, "查看策划书")
    assert s["history"][-1]["route"] == "preview" and original == s["studio"]["draft"]
    assert studio.intent("帮我润色招募文案", s["studio"]) == "proposal"
    assert "studio" not in new(client)


def test_task_persistence_conflict_and_reset(client):
    s = chat(client, new(client), START)
    s = action(client, s, "staff", size=2, names=["甲", "乙"])
    s = action(client, s, "proposal", topic="社团经验")
    checked = action(client, s, "check", task=4, done=True)
    action(client, s, "check", 409, task=2, done=True)
    assert checked["history"] == s["history"] and checked["version"] == s["version"] + 1
    assert client.get("/api/sessions/"+s["id"]).json() == checked
    checked = action(client, checked, "check", task=4, done=True)
    assert checked["studio"]["team"]["done"] == [4]
    same = chat(client, checked, "对比套餐")
    assert same["studio"] == checked["studio"]
    same = action(client, same, "check", task=4, done=False)
    assert not same["studio"]["team"]["done"]
    changed = action(client, same, "venue", venue="B")
    assert changed["plan"]["cost"]["total"] == 540
    assert "draft" not in changed["studio"] and changed["studio"]["team"]["names"] == ["甲", "乙"]
    changed = chat(client, changed, "30人参加，另有4名志愿者，帮我分工")
    assert changed["studio"]["team"]["size"] == 4
    assert changed["plan"]["settings"]["people"] == 30


def test_one_message_and_missing_requirements(client):
    s = chat(client, new(client), START + "生成完整策划书")
    assert s["studio"]["draft"] and s["plan"]["cost"]["total"] == 460
    s = chat(client, new(client), "周六下午30人分享会，写一份策划书")
    assert s["brief"]["people"] == 30 and not s["plan"]
    assert "总预算" in s["history"][-1]["text"]
    s = chat(client, s, "预算500元，生成完整策划书")
    assert s["studio"]["draft"]


def test_unavailable_venue_discards_outdated_proposal(client):
    s = chat(client, new(client), START)
    s = action(client, s, "proposal")
    s = chat(client, s, "改为61人")
    assert s["plan"] is None and "draft" not in s["studio"]
    assert len(s["history"][-1]["trace"][-1]["result"]) == 2


class Fake:
    model_name = "test-generator"

    def __init__(self, output=None):
        self.output = output

    def bind_tools(self, tools):
        self.schema, = tools
        return self

    def invoke(self, messages):
        self.context = json.loads(messages[-1].content)
        if self.output is not None:
            return SimpleNamespace(tool_calls=[], content=self.output)
        args = {k: "文本"+k for k in self.schema.model_fields}
        return SimpleNamespace(tool_calls=[{"args": args, "name": self.schema.__name__}])


def test_no_roster_in_remote_request_and_keep_draft_on_error(client, monkeypatch):
    s = chat(client, new(client), START)
    s = action(client, s, "staff", size=2, names=["仅本机可见甲","仅本机可见乙"])
    fake = Fake()
    monkeypatch.setattr(agent, "mode", lambda: "model")
    monkeypatch.setattr(agent, "get_model", lambda: fake)
    s = action(client, s, "proposal", topic="摄影")
    assert fake.schema is studio.Proposal
    assert "仅本机" not in str(fake.context) + str(s["history"])
    assert s["studio"]["draft"]["title"] == "文本title"
    fake.output = "{}"
    action(client, s, "proposal", 502)
    assert client.get("/api/sessions/"+s["id"]).json() == s


def test_focus_edit_preserves_other_fields(client, monkeypatch):
    s = chat(client, new(client), START)
    s = action(client, s, "ideas", topic="科幻小说", audience="全校书友")
    s = chat(client, s, "采用第二个创意，生成完整策划书")
    before = s["studio"]["draft"]
    assert before["title"] == s["studio"]["ideas"][1]["title"]
    fake = Fake()
    monkeypatch.setattr(agent, "mode", lambda: "model")
    monkeypatch.setattr(agent, "get_model", lambda: fake)
    edited = chat(client, s, "只修改招募文案，其他不变。")
    assert fake.schema is studio.Invitation
    assert edited["studio"]["draft"] == {**before, "invitation":"文本invitation"}
    assert edited["plan"] == s["plan"]
    monkeypatch.setattr(agent, "get_model", lambda: pytest.fail("查看已有文案不应调用模型"))
    assert chat(client, edited, "看看活动策划书")["studio"] == edited["studio"]


def test_local_copyediting_is_versioned(client, monkeypatch):
    s = chat(client, new(client), START)
    action(client, s, "edit", 422, edits={"goal":"新目标"})
    s = action(client, s, "proposal")
    monkeypatch.setattr(agent, "mode", lambda: "model")
    monkeypatch.setattr(agent, "get_model", lambda: pytest.fail("手动校订不应调用模型"))
    for invalid in ({"cost":"9"}, {"review":" "}, {"goal":"a"*501}, {}):
        action(client, s, "edit", 422, edits=invalid)
    edited = action(client, s, "edit", edits={"invitation":"欢迎新同学", "closing":"合影前征询同意"})
    assert edited["plan"] == s["plan"] and edited["history"] == s["history"]
    assert edited["studio"]["draft"] == {**s["studio"]["draft"], "invitation":"欢迎新同学", "closing":"合影前征询同意"}
    action(client, s, "edit", 409, edits={"review":"过期的改动"})


def test_recover_json_after_invalid_tool_response():
    ideas = [{"title": str(i), "method":"玩法", "outcome":"成果"} for i in range(3)]

    class Unstable(Fake):
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(tool_calls=[], content="缺少结构")
            return SimpleNamespace(tool_calls=[], content="以下是结果\n```json\n"+json.dumps(ideas)+"\n```")

    model = Unstable()
    assert studio.generate(model, studio.ThreeIdeas, {}) == {"ideas": ideas}
    assert model.calls == 2
    wrapped = SimpleNamespace(tool_calls=[{"args":{"ideas":json.dumps(ideas)}}])
    assert studio.read_generated(wrapped, studio.ThreeIdeas) == {"ideas": ideas}


def test_structured_text_and_duplicate_detection():
    ideas = [{"title": str(i), "method": "操作","outcome": "结果"} for i in range(3)]
    raw = json.dumps({"ideas": ideas})
    assert studio.generate(Fake(raw), studio.ThreeIdeas, {})["ideas"] == ideas
    ideas[-1] = ideas[0]
    with pytest.raises(studio.ProviderError):
        studio.generate(Fake(json.dumps({"ideas": ideas})), studio.ThreeIdeas, {})
