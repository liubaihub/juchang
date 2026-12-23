"""两种交互模式共享的业务约束、变更合并与工具记录。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .catalog import (Pack, Type, Slot, Weekday, PACKS, VENUES, agenda,
                      find_venues, calculate_budget, compare_packages, alternate_times)


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: Type | None = None
    day: Weekday | None = None
    slot: Slot | None = None
    people: int | None = Field(default=None, ge=1, le=10000)
    budget: int | None = Field(default=None, ge=0, le=10000000)
    projector: bool | None = None
    pack: Pack | None = None
    space: Literal["室内", "室外", "不限"] | None = None
    venue: Literal["A", "B", "C", "D", "E", "F", "自动"] | None = None


LABELS = dict(event="活动类型", day="星期几", slot="时段（上午、下午或晚上）",
              people="参加人数", budget="总预算")
DEFAULTS = dict(projector=False, pack="标准包", space="不限", venue="自动")


def read_section(state: dict, section: str) -> dict:
    """只读已保存的内容，流程和清单不能重跑预算或改写已比较的套餐。"""
    plan = state.get("plan")
    if not plan:
        missing = [title for key, title in LABELS.items() if key not in state["brief"]]
        text = ("还没有可查看的方案。请补充" + "、".join(missing) + "。" if missing
                else "当前条件下没有匹配的场地，请先调整场地或时段。")
    else:
        s, c = plan["settings"], plan["cost"]
        lines = [f"{s['day']}{s['slot']} · {s['people']} 人{s['event']} · {plan['venue']['name']}"]
        if section in ("流程", "全部"):
            lines.append("建议活动流程")
            lines.extend(f"{step['time']}　{step['task']}" for step in plan["agenda"])
        if section in ("清单", "全部"):
            lines.append(f"物料清单 · {s['pack']} {s['people']} 份（每份 {c['unit']} 元）")
            lines.extend(f"• {name} × {s['people']}" for name in plan["supplies"].split("、"))
            lines.extend(["• 签到表、活动海报", f"个人物料 {c['materials']} 元，固定物料 {c['fixed']} 元，合计 {c['materials'] + c['fixed']} 元（不含场租）。"])
        text = "\n".join(lines)
    return dict(brief=state["brief"], plan=plan, text=text, trace=[])


def evaluate(previous: dict, changes: dict, compare=False) -> dict:
    """所有结果来自实际执行。未确认的备选不会写入会话条件。"""
    updates = Changes.model_validate(changes).model_dump(exclude_none=True)
    if compare and all(k in previous for k in LABELS):
        updates.pop("pack", None)
    brief = {**previous, **updates}
    trace = []

    def run(tool, args):
        result = tool(**args)
        trace.append(dict(name=tool.__name__, args=args, result=result))
        return result

    def reply(text, plan=None):
        return dict(brief=brief, plan=plan, text=text, trace=trace)

    missing = [title for key, title in LABELS.items() if key not in brief]
    if missing:
        return reply("还需要确认" + "、".join(missing) + "。可以直接补充这些信息，我会保留已给出的条件。")
    b = {**DEFAULTS, **brief}
    criteria = {k: b[k] for k in ("day", "slot", "people", "projector", "space")}
    venues = run(find_venues, criteria)
    choices = venues["matches"]
    selected = next((x for x in choices if b["venue"] in ("自动", x["code"])), None)
    if not selected:
        if b["venue"] != "自动":
            reason = next(x["reasons"] for x in venues["rejected"] if x["name"] == VENUES[b["venue"]]["name"])
            text = f"指定场地{VENUES[b['venue']]['name']}无法使用（{'、'.join(reason)}）。"
            if choices:
                return reply(text + f"同一时段可选{choices[0]['name']}。回复“自动选场地”重新匹配。")
        else:
            text = f"{b['day']}{b['slot']}没有满足 {b['people']} 人及当前设备条件的场地。"
        # 容量、设备都不合适时，换时间也无解，无需调用备选时段工具。
        eligible = any(row["reasons"] == ["时段已占用"] and
                       (b["venue"] == "自动" or row["name"] == VENUES[b["venue"]]["name"])
                       for row in venues["rejected"])
        if eligible:
            options = run(alternate_times, b)
            if options:
                text += "\n保留人数、设备和套餐，还可以选："
                for o in options:
                    over = f"（超支 {-o['balance']} 元）" if o["balance"] < 0 else "（预算内）"
                    text += f"\n{o['day']}{o['slot']} · {o['venue']} · {o['total']} 元{over}"
                return reply(text + "\n当前时段还没改，选定后再更新。")
        if b["projector"] and b["space"] == "室外":
            return reply(text + "演示场地中室外没有投影。可改为室内，或取消投影要求。")
        return reply(text + "仅换时间仍无法满足要求，请调整场地、人数或设备条件。")
    request = {k: b[k] for k in ("event", "people", "pack", "budget")}
    request["venue"] = selected["code"]
    cost = run(calculate_budget, request)
    balance = cost["balance"]
    alternatives = run(compare_packages, request) if balance < 0 or compare else []
    plan = dict(venue=selected, cost=cost, settings=b, matches=choices,
                options=alternatives, agenda=agenda(b["event"], b["slot"]),
                supplies=PACKS[b["pack"]]["items"], recommendation=None)
    title = f"{b['day']}{b['slot']} · {b['people']} 人{b['event']}"
    desc = f"{title}，{selected['name']} 可容纳 {selected['seats']} 人。"
    if b["projector"]:
        desc += "配有投影。"
    desc += f"\n{b['pack']}方案共 {cost['total']} 元，"
    if balance < 0:
        desc += f"超支 {-balance} 元。"
        viable = [x for x in alternatives if x["balance"] >= 0]
        if viable:
            option = viable[-1]
            plan["recommendation"] = option["name"]
            desc += f"\n换成{option['name']}可降至 {option['total']} 元，余 {option['balance']} 元。是否更换？"
        else:
            desc += f"最便宜的基础包方案也需要 {alternatives[0]['total']} 元。可以提高预算或调整人数。"
    else:
        desc += f"还剩 {balance} 元。"
    if compare:
        desc += "\n套餐比价（不更改当前选择）\n" + "，".join(f"{o['name']} {o['total']} 元" for o in alternatives) + "。"
    if "pack" not in brief:
        desc += "\n暂按标准包估算，可指定基础包或进阶包。"
    return reply(desc, plan)


def as_preview(old, result):
    """Keep the calculated explanation and tool trace outside the active plan."""
    result.update(brief=old["brief"], plan=old["plan"], preview_only=True)
    result["text"] = "以下仅为试算，当前方案未变。\n" + result["text"].replace("是否更换？", "")
    return result


def compare_event(old, changes):
    result = evaluate(old["brief"], changes, compare=True)
    if old.get("plan") and result["brief"] != old["brief"]:
        return as_preview(old, result)
    return result
