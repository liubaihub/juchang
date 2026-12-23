"""The common API message and state update rules."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from .studio import Action, Options


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)
    version: int = Field(ge=0)
    action: Action = "chat"
    params: Options = Field(default_factory=Options)


class InvalidAction(Exception):
    pass


def validate_action(msg, previous):
    studio = previous.get("studio", {})
    if msg.action == "edit" and (not msg.params.edits or not studio.get("draft")):
        raise InvalidAction("请先生成策划书再提交修改内容。")
    if msg.action == "check" and (msg.params.task is None or msg.params.done is None
                                  or not previous.get("plan") or not studio.get("team")):
        raise InvalidAction("请先确认分工，并指定任务与完成状态。")
    if msg.action == "revise" and not msg.params.changes:
        raise InvalidAction("请填写要更新的活动条件。")


def session_title(previous, state, text):
    b = state["brief"]
    if state["studio"].get("draft"):
        return state["studio"]["draft"]["title"][:28]
    if b.get("event"):
        return b["event"] + (" · " + b["day"] + b.get("slot", "") if b.get("day") else "")
    return previous["title"] if previous["version"] else text[:14]


def apply_result(previous, msg, result):
    state = {k: result.pop(k) for k in ("brief", "plan")}
    state["studio"] = result.pop("studio", {})
    # Read-only turns must not hide pending time choices.
    options = next((item["result"] for item in result["trace"]
                    if item["name"] == "alternate_times"), None)
    if not state["plan"] and options is None and state["brief"] == previous["brief"]:
        options = previous.get("time_options")
    if result.get("preview_only"):
        options = previous.get("time_options")
    if options and not state["plan"]:
        state["time_options"] = options
    title = session_title(previous, state, msg.text)
    result.update(user=msg.text, time=datetime.now().isoformat(timespec="microseconds"))
    entry = None if msg.action in ("check", "edit") else result
    return state, title, entry
