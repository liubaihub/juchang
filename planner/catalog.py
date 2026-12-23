"""教学数据与可独立测试的 LangChain 工具。价格按场次和人数计，金额为整数元。"""
from typing import Literal, get_args


Pack = Literal["基础包", "标准包", "进阶包"]
Type = Literal["分享会", "读书会", "工作坊", "班级团建", "社团招新", "讲座", "观影会", "交流会"]
Slot = Literal["上午", "下午", "晚上"]
Weekday = Literal["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

PACKS = {
    "基础包": {"price": 5, "items": "姓名贴、饮用水"},
    "标准包": {"price": 10, "items": "姓名贴、饮用水、笔记本"},
    "进阶包": {"price": 15, "items": "姓名贴、饮用水、笔记本、纪念徽章"},
}
EVENTS = {
    "分享会": (60, "主题分享", "现场问答"),
    "读书会": (30, "选段共读", "分组讨论"),
    "工作坊": (80, "示范讲解", "分组实操"),
    "班级团建": (60, "团队挑战", "成果分享"),
    "社团招新": (100, "社团展示", "报名交流"),
    "讲座": (60, "嘉宾讲授", "互动答疑"),
    "观影会": (40, "短片放映", "观后交流"),
    "交流会": (50, "嘉宾发言", "自由交流"),
}
# 缺省为可用，仅维护已占用时段。室外和小场地不提供投影。
VENUES = {
    "C": dict(name="林下庭院", seats=50, fee=40, projector=False, outdoor=True,
              location="北区 · 银杏园", busy=["周日下午", "周六晚上"]),
    "D": dict(name="研讨间 D", seats=20, fee=70, projector=True, outdoor=False,
              location="图书馆 · 302", busy=["周六下午", "周三晚上"]),
    "A": dict(name="活动室 A", seats=40, fee=100, projector=True, outdoor=False,
              location="学生活动中心 · 201", busy=["周五晚上", "周二上午"]),
    "B": dict(name="多功能厅 B", seats=60, fee=180, projector=True, outdoor=False,
              location="学生活动中心 · 305", busy=["周三下午", "周日晚上"]),
    "E": dict(name="露天剧场", seats=150, fee=260, projector=False, outdoor=True,
              location="南区 · 草坪广场", busy=["周六上午"]),
    "F": dict(name="报告厅 F", seats=180, fee=380, projector=True, outdoor=False,
              location="综合楼 · 101", busy=["周六下午", "周一上午"]),
}


def available(day, slot, people, projector, space):
    matches, rejected = [], []
    for code, v in VENUES.items():
        reasons = []
        if v["seats"] < people:
            reasons.append(f"仅容纳 {v['seats']} 人")
        if projector and not v["projector"]:
            reasons.append("无投影")
        if space != "不限" and v["outdoor"] != (space == "室外"):
            reasons.append("场地类型不符")
        if day + slot in v["busy"]:
            reasons.append("时段已占用")
        if reasons:
            rejected.append({"name": v["name"], "reasons": reasons})
        else:
            matches.append({"code": code, **{k: v[k] for k in ("name", "fee", "seats", "location", "projector")}})
    return {"matches": sorted(matches, key=lambda x: x["fee"]), "rejected": rejected}


def find_venues(day: Weekday, slot: Slot, people: int, projector: bool,
                space: Literal["室内", "室外", "不限"] = "不限") -> dict:
    """按时间、容量、投影及室内外要求筛选场地，按场租升序给出结果和淘汰原因。"""
    return available(day, slot, people, projector, space)


def costs(venue: str, event: Type, people: int, pack: Pack, budget: int) -> dict:
    rent = VENUES[venue]["fee"]
    fixed = EVENTS[event][0]
    unit = PACKS[pack]["price"]
    total = rent + fixed + unit * people
    return dict(rent=rent, fixed=fixed, unit=unit, materials=unit * people,
                total=total, balance=budget - total)


def alternate_times(day: Weekday, slot: Slot, people: int, projector: bool,
                    space: str, venue: str, event: Type, pack: Pack, budget: int) -> list[dict]:
    """仅改变星期或时段，保留场地偏好和其他要求。优先预算内、当天、同一时段的方案。"""
    days = get_args(Weekday)
    slots = get_args(Slot)
    results = []
    for delta in range(len(days)):
        other_day = days[(days.index(day) + delta) % len(days)]
        for other_slot in slots:
            if not delta and other_slot == slot:
                continue
            matches = available(other_day, other_slot, people, projector, space)["matches"]
            choice = next((v for v in matches if venue in ("自动", v["code"])), None)
            if choice is None:
                continue
            amount = costs(choice["code"], event, people, pack, budget)
            option = dict(day=other_day, slot=other_slot, venue=choice["name"],
                          total=amount["total"], balance=amount["balance"])
            rank = (amount["balance"] < 0, delta > 0, other_slot != slot, delta, amount["total"])
            results.append((rank, option))
    return [item for _, item in sorted(results, key=lambda pair: pair[0])[:2]]


def calculate_budget(venue: str, event: Type, people: int, pack: Pack, budget: int) -> dict:
    """按场地编号、活动类型、人数、套餐和预算核算费用。balance 为负数表示超支。"""
    return costs(venue, event, people, pack, budget)


def compare_packages(venue: str, event: Type, people: int, pack: Pack, budget: int) -> list[dict]:
    """在相同场地、人数与活动类型下比较三个套餐。只提供备选，不能替换用户的选择。"""
    original = costs(venue, event, people, pack, budget)["total"]
    results = []
    for name in PACKS:
        amount = costs(venue, event, people, name, budget)
        results.append(dict(name=name, total=amount["total"], balance=amount["balance"],
                            saving=original - amount["total"]))
    return results


def agenda(event: Type, slot: Slot) -> list[dict]:
    start = {"上午": 9, "下午": 14, "晚上": 19}[slot] * 60
    steps = [(0, "签到与入场"), (10, EVENTS[event][1]), (60, EVENTS[event][2]), (80, "合影与收尾")]
    return [{"time": f"{(start + m) // 60:02d}:{(start + m) % 60:02d}", "task": task}
            for m, task in steps]
