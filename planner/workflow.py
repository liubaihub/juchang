"""Shared preparation for messages that combine an event change with a follow-up action."""
from copy import deepcopy
import re
from time import perf_counter

from . import studio
from .engine import Changes, as_preview, evaluate
from .local import extract, local_turn

STAFF_COUNT = (
    studio.COUNT + r"\s*(?:个|名|位|人)\s*" + studio.STAFF
    + "|" + studio.STAFF + r"\s*(?:共|有|安排|改为|改成|增加到|为|是|只有)?\s*" + studio.COUNT + r"\s*(?:个|名|位|人)?"
)


def prepare(text, old, action):
    """Compute against the new constraints first, without persisting an intermediate state."""
    if action not in {"ideas", "proposal", "staff"}:
        return old, None
    activity = re.sub(STAFF_COUNT, "", text)
    if action == "staff":
        activity = re.sub(studio.COUNT + r"\s*(?:个|名|位|人)\s*(?:分工|负责|协作|执行)", "", activity)
    fields, _ = extract(activity.replace("零基础", ""), old["brief"])
    if old.get("plan"):
        # A creative brief may mention people, prices or equipment as prose.
        # Only explicit changes to the booking should be applied here.
        if not re.search("改成|改为|换成|改到|调至|改至|增加|减少|报名|参加人数|换到|预算调整", activity):
            return old, None
        if "包" not in activity:
            fields.pop("pack", None)
        fields = {k: v for k, v in fields.items() if old["plan"]["settings"].get(k) != v}
    if not fields:
        return old, None
    update = evaluate(old["brief"], fields)
    art = deepcopy(old.get("studio") or {})
    studio.sync(old, update["plan"], art)
    update["studio"] = art
    return {**old, **update}, update


def run_turn(text, old, history, action, params, source, call_model=None):
    """Evaluate one turn using the shared rules and an optional model adapter."""
    start = perf_counter()
    params = params or studio.Options()
    update = None
    preview = False
    if action == "chat":
        preview = bool(re.search(r"仅试算|只试算|试算一下|不要修改原方案|只做试算", text))
        action = "chat" if preview else studio.intent(text, old.get("studio"))
        old, update = prepare(text, old, action)
        if update and not update["plan"] and action != "ideas":
            update.update(mode="direct", elapsed_ms=round((perf_counter() - start) * 1000))
            return update
    if action in ("adopt", "staff", "check", "venue", "preview", "edit", "revise") or action == "proposal" and not old.get("plan"):
        source = "direct"
    # 直接提交非法人数的请求不必发送给模型，避免工具校验失败后模型自行改数。
    invalid_count = re.fullmatch(r"(?:人数|报名人数)?(?:改成|改为|变成|为|是)?\s*(-?\d+)\s*(?:人|位)[。！!]?", text)
    if invalid_count:
        Changes(people=int(invalid_count[1]))
    if source in ("local", "direct"):
        result = local_turn(text, old) if action == "chat" else studio.action_result(action, params, text, old)
    else:
        result = call_model(text, old, history, action, params)
    if preview and not result.get("preview_only"):
        result = as_preview(old, result)
    if update:
        result["trace"] = update["trace"] + result["trace"]
        if update["plan"]:
            result["text"] = update["text"] + "\n" + result["text"]
    result["mode"] = source
    if action != "chat" or old.get("studio") or result.get("plan"):
        result.setdefault("studio", deepcopy(old.get("studio") or {}))
        studio.sync(old, result.get("plan"), result["studio"])
    result["elapsed_ms"] = round((perf_counter() - start) * 1000)
    return result
