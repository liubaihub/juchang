"""明确标注的本地规则模式，只识别有限的活动约束。"""
import re
import unicodedata
from datetime import date, timedelta

from .catalog import EVENTS, PACKS, VENUES
from .engine import compare_event, evaluate, LABELS, read_section

DIGITS = dict(zip("零一二三四五六七八九两", [*range(10), 2]))
UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
WEEK = "一二三四五六日"


def cn_number(m):
    total = value = 0
    for c in m.group():
        if c in DIGITS:
            value = DIGITS[c]
        elif c == "万":
            total = (total + value or 1) * 10000
            value = 0
        else:
            total += (value or 1) * UNITS[c]
            value = 0
    return str(total + value)


def extract(text, current):
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    s = re.sub(r"(?<![周期拜])[一二两三四五六七八九十百千万零]+(?=(?:个)?(?:名|人|位|元|块))", cn_number, s)
    patch = {}
    for event in EVENTS:
        if event in s:
            patch["event"] = event
    if re.search("团建|班会|班级聚会", s):
        patch["event"] = "班级团建"
    if "招新" in s:
        patch["event"] = "社团招新"
    if "分享" in s:
        patch["event"] = "分享会"
    if "观影" in s:
        patch["event"] = "观影会"
    day = re.search(r"(?:周|星期|礼拜)([一二三四五六天日1-7])", s)
    if day:
        d = day[1]
        patch["day"] = "周" + (WEEK[int(d) - 1] if d.isdigit() else d.replace("天", "日"))
    for offset, label in enumerate(("今天", "明天", "后天")):
        if label in s:
            patch["day"] = "周" + WEEK[(date.today() + timedelta(days=offset)).weekday()]
    for token, name in (("上午|早上|早晨", "上午"), ("下午|午后", "下午"), ("晚上|晚间|今晚|明晚|周.晚", "晚上")):
        if re.search(token, s):
            patch["slot"] = name
    if "今晚" in s or "明晚" in s:
        patch["day"] = "周" + WEEK[(date.today().weekday() + int("明晚" in s)) % 7]
    for key, pattern, fallback in [
        ("people", r"(-?\d+)(?:个)?(?:人|名|位)", r"(?:人数|报名|参加者)(?:增加到|变成|改为|改成|为|有|到|是|:)?(-?\d+)"),
        ("budget", r"(-?\d+)(?:元|块|人民币)", r"(?:总预算|预算|经费|￥|¥)(?:增加到|变成|改为|改成|为|有|到|是|:|不超过|只有|上限)?(-?\d+)"),
    ]:
        # “从 30 人改到 45 人”要采用变化后的值，不能取第一个数字。
        matches = [*re.finditer(fallback, s), *re.finditer(pattern, s)]
        m = max(matches, key=lambda match: match.start(1), default=None)
        if m:
            value = int(m[1])
            prefix = s[:m.start(1)]
            if key in current and re.search(r"(?:(?:再加|增加|再来|追加|减少|减掉)了?|多了|少了)$", prefix):
                value = current[key] + (-value if re.search(r"(?:减少|减掉|少)了?$", prefix) else value)
            patch[key] = value
    if s.isdigit():
        missing = [k for k in LABELS if k not in current]
        if len(missing) == 1 and missing[0] in ("people", "budget"):
            patch[missing[0]] = int(s)
    if "投影" in s:
        patch["projector"] = not bool(re.search(r"(?:不需要|不要|取消|无需|不用|不要求|不带|可不配)(?:有|配备)?投影|投影(?:取消|不需要|不限)", s))
    if "室内外不限" in s or "场地类型不限" in s:
        patch["space"] = "不限"
    elif "室外" in s or "户外" in s or "露天" in s:
        patch["space"] = "室外"
    elif "室内" in s:
        patch["space"] = "室内"
    if re.search("自动选|最便宜的场地|重新选场地", s):
        patch["venue"] = "自动"
    else:
        for code, v in VENUES.items():
            if v["name"].replace(" ", "") in s or re.search(code + "(?:室|厅|场地)", s, re.I):
                patch["venue"] = code
    compare = bool(re.search("比较|对比|比价|省钱|省一点|省点|便宜点|优化|降本|差价|有哪些套餐|套餐价格", s))
    if not (compare and not re.search("改用|换成|指定|选择", s)):
        for match in re.finditer(r"基础|标准|进阶", s):
            prefix = s[:match.start()]
            if not re.search(r"(?:不|别|不想|不要|不用|不需要|取消)(?:换成|换|用|改用|改成|选择)?$", prefix):
                patch["pack"] = match[0] + "包"
    return patch, compare


def catalog_text():
    return ("演示场地（场租 / 容量）\n" +
            "\n".join(f"{v['name']}　{v['fee']} 元 / {v['seats']} 人" +
                      (" · 可投影" if v["projector"] else " · 室外") for v in VENUES.values()) +
            "\n\n每人物料费\n" + "，".join(f"{p} {v['price']} 元" for p, v in PACKS.items()) +
            "。另按活动类型收取固定物料费。")


def local_turn(text, old):
    current = old["brief"]
    patch, compare = extract(text, current)

    def say(message):
        return dict(brief=current, plan=old["plan"], text=message, trace=[])

    if re.search(r"\d+\.\d+|[0-9]+(?:到|至|[-~])\d+", text):
        return say("本地演示暂不识别小数或范围，请给出明确的整数人数和整元预算。")
    if re.search("场地一览|场地列表|有哪些场地|查看价目|收费标准|物料价格", text):
        return say(catalog_text())
    if not patch and not compare and re.search("不换|别换|不要换|不改|保留原", text):
        return say("已保留原来的要求和方案。可以继续调整人数、预算或时段。")
    if old["plan"] and re.fullmatch(r"(可以|好的?|换吧|确认|同意|是的?|换|更换|确认更换)[。！!]?", text):
        plan = old["plan"]
        viable = [x for x in plan["options"] if x["balance"] >= 0]
        if viable and plan["cost"]["balance"] < 0:
            patch["pack"] = viable[-1]["name"]
        else:
            return say("请明确要修改哪个条件，例如“换成基础包”。")
    if not patch and not compare:
        schedule = bool(re.search("流程|时间表|议程", text))
        supplies = bool(re.search("清单|物料|物资", text))
        if schedule or supplies:
            return read_section(old, "全部" if schedule and supplies else "流程" if schedule else "清单")
    if not patch and not compare and not re.search("预算|多少|当前|重新|查询|场地|方案|费用|记得|继续", text):
        return say("我可以查场地、算预算、比较套餐和安排流程。请告诉我活动类型、星期和时段、人数及预算，例如“周五晚上办 25 人读书会，预算 400 元”。")
    return compare_event(old, patch) if compare else evaluate(current, patch)
