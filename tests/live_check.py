"""按需运行的真实模型验收。使用临时数据库与固定样例，不纳入普通 pytest。"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def exercise(client):
    from planner import agent

    if agent.mode() != "model":
        raise SystemExit("未配置真实模型，停止检测。")
    results = []
    def start():
        response = client.post("/api/sessions")
        response.raise_for_status()
        state = response.json()
        assert not state["brief"] and not state["history"]
        return state

    def check(state, prompt, verify):
        url = f"/api/sessions/{state['id']}/chat"
        begin = time.perf_counter()
        r = client.post(url, json={"text":prompt, "version":state["version"]})
        elapsed = round(time.perf_counter()-begin, 2)
        if r.status_code != 200:
            print(r.status_code, "耗时", elapsed, r.json().get("detail"), flush=True)
            raise SystemExit(1)
        data = r.json()
        item = data["history"][-1]
        assert item["mode"] == "model"
        passed = bool(verify(data, item))
        results.append(dict(prompt=prompt, passed=passed, seconds=elapsed, route=item.get("route"),
                            tools=[step["name"] for step in item["trace"]],
                            brief=data["brief"], text=item["text"][:450]))
        if item.get("route") == "ideas":
            results[-1]["ideas"] = item["concepts"]
        if item.get("document"):
            results[-1]["draft"] = data["studio"]["draft"]
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        return data

    def amount(n):
        return lambda data, _: data["plan"] and data["plan"]["cost"]["total"] == n
    s = start()
    s = check(s, "周六下午办一场30人的分享会，需要投影，预算500元，每人一份标准包。", amount(460))
    s = check(s, "报名增加到45人，其他不变。", lambda d, _: d["plan"] and d["plan"]["cost"]["balance"] == -190 and d["brief"].get("pack")=="标准包")
    s = check(s, "可以，按你刚才推荐的换，别加预算。", amount(465))
    s = check(s, "对比套餐，不要改变我目前的选择。", lambda d, _: d["plan"] and len(d["plan"]["options"]) == 3 and d["brief"].get("pack")=="基础包")
    saved = s["plan"]
    s = check(s, "查看活动流程", lambda d, h: saved and d["plan"] == saved and h.get("route") == "read_plan" and all(a["time"] in h["text"] for a in d["plan"]["agenda"]))
    s = check(s, "列出物料清单", lambda d, h: saved and d["plan"] == saved and h.get("route") == "read_plan" and "45" in h["text"] and "姓名贴" in h["text"] and "饮用水" in h["text"])
    other = start()
    other = check(other, "周五晚上，室内读书会，18人，基础包。", lambda d,h: not d["plan"] and "预算" in h["text"] and d["brief"].get("people")==18 and "budget" not in d["brief"])
    other = check(other, "预算300元", amount(190))
    assert client.get("/api/sessions/"+s["id"]).json() == s
    other = check(other, "给零基础新生推荐三个以科幻小说为主题的读书会创意，重视同伴交流。",
                  lambda d, h: len(h.get("concepts", [])) == 3 and
                  "科幻" in str(h["concepts"]) and d["plan"]["cost"]["total"] == 190)
    chosen = other["studio"]["ideas"][1]["title"]
    other = check(other, "采用第二个创意，围绕科幻小说生成完整策划书，安排新生分组讨论。",
                  lambda d, h: h.get("document") and d["studio"]["draft"]["title"] == chosen
                  and "科幻" in str(d["studio"]["draft"]) and d["plan"]["cost"]["total"] == 190)
    prior = other["studio"]["draft"]
    other = check(other, "只修改招募文案，用“如果你能穿越”开头，其他不变。",
                  lambda d, h: h.get("document") and "如果你能穿越" in d["studio"]["draft"]["invitation"]
                  and d["studio"]["draft"] == {**prior, "invitation":d["studio"]["draft"]["invitation"]}
                  and d["plan"]["cost"]["total"] == 190)
    assert client.get("/api/sessions/"+s["id"]).json() == s
    print("模型", agent.get_model().model_name, "通过", sum(x["passed"] for x in results), "/", len(results))
    output = ROOT / "实测记录"
    output.mkdir(exist_ok=True)
    report = {"time":datetime.now().astimezone().isoformat(timespec="seconds"),
              "model":agent.get_model().model_name,"cases":results}
    (output / "真实模型联调.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return all(x["passed"] for x in results)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["PLANNER_DB"] = str(Path(tmp) / "check.db")
        from fastapi.testclient import TestClient
        from planner.server import app
        with TestClient(app, raise_server_exceptions=False) as client:
            success = exercise(client)
    raise SystemExit(0 if success else 1)
