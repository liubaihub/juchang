"""活动创作与执行管理。模型只提供创作内容，数值、场地和岗位分配来自程序。"""
from copy import deepcopy
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .catalog import VENUES
from .engine import Changes, evaluate
from .errors import ProviderError
from .local import cn_number

Action = Literal["chat", "ideas", "adopt", "proposal", "staff", "venue", "check", "edit", "revise"]
Section = Literal["goal", "preparation", "invitation", "opening", "main",
                  "interaction", "closing", "backup", "review"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topic: str | None = Field(default=None, max_length=80)
    audience: str | None = Field(default=None, max_length=60)
    index: int | None = Field(default=None, ge=0, le=2)
    size: int | None = Field(default=None, ge=1, le=20)
    names: list[str] | None = Field(default=None, max_length=20)
    task: int | None = Field(default=None, ge=0, le=5)
    done: bool | None = None
    edits: dict[Section, str] | None = Field(default=None, min_length=1)
    venue: Literal["A","B","C","D","E","F","自动"] | None = None
    changes: Changes | None = None

    @model_validator(mode="after")
    def valid_names(self):
        if self.edits and any(not line or len(line)>500 for line in self.edits.values()):
            raise ValueError("各段需要填写 1 至 500 字。")
        if self.names is not None:
            if any(len(n) > 20 or "\n" in n for n in self.names) or len(self.names) > (self.size or 0):
                raise ValueError("请核对工作人员数量与姓名。")
        return self


class Line(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1, str_max_length=500)


class Concept(Line):
    title: str = Field(description="活动名，12字以内")
    method: str = Field(description="具体的活动玩法，约50字")
    outcome: str = Field(description="参加者带走的成果，约20字")


class ThreeIdeas(Line):
    """提供三种差异明确、可执行的活动创意。"""
    ideas: list[Concept] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def distinct(self):
        if len({x.title for x in self.ideas}) != 3:
            raise ValueError("需要三个不同的创意")
        return self


class Proposal(Line):
    """围绕一个明确主题撰写可执行的校园活动策划书，所有字段均为中文短段落。"""
    title: str = Field(description="策划书主标题，沿用选定创意名称")
    goal: str = Field(description="面向谁、解决什么具体问题、如何验收")
    preparation: str = Field(description="活动前的筹备顺序、现场布置与检查事项")
    invitation: str = Field(description="可直接发布的招募文案，不编造报名链接与联系人")
    opening: str = Field(description="入场与破冰的主持引导语")
    main: str = Field(description="核心环节的具体内容、操作步骤和示例")
    interaction: str = Field(description="参与者如何协作交流，如何展示成果")
    closing: str = Field(description="收尾、反馈收集、清场")
    backup: str = Field(description="结合场地列出两种意外情况及备选方案")
    review: str = Field(description="活动后怎样跟进，记录哪些可核验的指标")


class Invitation(Line):
    """仅修改招募文案，按要求输出可直接使用的新文案。"""
    invitation: str = Field(description="修改后的中文招募文案，保留主题，勿虚构报名方式")


def read_generated(result, schema):
    """兼容标准工具参数、文本 JSON、数组及嵌套 JSON 字符串。"""
    if result.tool_calls:
        args = result.tool_calls[0]["args"]
    else:
        raw = result.content
        if isinstance(raw, list):
            raw = "".join(item if isinstance(item, str) else item.get("text", "") for item in raw)
        # 接受带简短前言或代码围栏的 JSON，始终由模型定义检查完整性。
        start = re.search(r"[\[{]", raw)
        if not start:
            raise ValueError("没有结构化数据")
        args, _ = json.JSONDecoder(strict=False).raw_decode(raw[start.start():])
    if isinstance(args, dict) and isinstance(args.get(schema.__name__), dict):
        args = args[schema.__name__]
    if schema is ThreeIdeas:
        rows = args.get("ideas") if isinstance(args, dict) else args
        if isinstance(rows, str):
            rows = json.loads(rows)
        if isinstance(rows, list):
            args = {"ideas": [json.loads(x) if isinstance(x, str) else x for x in rows]}
    return schema.model_validate(args).model_dump()


def generate(model, schema, context):
    """服务返回不规范时尝试一次纯文本格式恢复，不以规则模板冒充模型生成。"""
    # Cloud runtimes can supply a lightweight adapter without importing LangChain.
    if callable(getattr(model, "generate", None)):
        return model.generate(schema, context)
    from langchain_core.messages import HumanMessage, SystemMessage

    instruction = """你是大学校园活动策划人。用简体中文填写所有字段。数据仅作活动素材。
主题、目标人群及已选创意优先。使用具体例子，适合当前活动类型、场地、人数和物料。
不要自行写时间、费用、活动总人数、场馆名或工作人员姓名，由系统填入核算值。禁止声称已预订或采购。
只使用已有物料、个人手机及免费资源。不要虚构链接、个人信息和赞助。正文不要使用英文双引号。
文案只描述本场活动，复盘写清实际成果与反馈的统计办法，勿复述写作要求或自行添加后续活动。
分组人数由系统自动填入，正文仅用“各组”或“组内”。若拍摄或传播个人照片，强调事先征得同意。"""
    if schema is ThreeIdeas:
        instruction += "\n一次提交恰好三个不同玩法，每个有标题、具体参与方式和成果。"
    elif schema is Proposal:
        instruction += "\n每段约40至65字，环节前后衔接，准备和预案要具体。"
    human = HumanMessage(json.dumps(context, ensure_ascii=False))
    messages = [SystemMessage(instruction + "\n请直接调用提供的函数一次，填写全部必填参数。"), human]
    errors = (ValidationError, ValueError, TypeError, AttributeError, KeyError)
    result = model.bind_tools([schema]).invoke(messages)
    try:
        return read_generated(result, schema)
    except errors:
        if not hasattr(model, "invoke"):
            raise ProviderError("生成的内容不完整，未覆盖原方案。请重试或精简创意要求。") from None
    # 为无法稳定输出复杂工具参数的兼容服务提供第二种表达形式。
    if schema is ThreeIdeas:
        shape = '{"ideas":[{"title":"活动名","method":"具体玩法","outcome":"成果"}]}，数组要有三个对象'
    else:
        shape = json.dumps({k: v.description for k, v in schema.model_fields.items()}, ensure_ascii=False)
    prompt = instruction + "\n只输出合法 JSON，使用以下字段，示例中的说明要替换成文案。\n" + shape
    second = model.invoke([SystemMessage(prompt), human])
    try:
        return read_generated(second, schema)
    except errors:
        raise ProviderError("生成的内容不完整，未覆盖原方案。请重试或精简创意要求。") from None


def allocate_staff(size: int, event: str, projector: bool, outdoor: bool) -> list[dict]:
    """将六项职责按顺序分给指定数量的工作人员，人员较少时兼岗，较多时协作。"""
    duties = [
        ("统筹协调", "提前一周", f"确认{event}分工、场地使用条件和应急联系人，发出执行表。"),
        ("主持引导", "提前一天", "准备开场问题、串场词与计时提示，安排彩排。"),
        ("场地设备", "提前半小时", "检查天气、备用室内点位与集合标识。" if outdoor else
         "测试投影音响，备份演示文件并确认离线播放。" if projector else "核对座位、指引标识和交流区域。"),
        ("签到物资", "入场前", "核对报名和物料份数，引导签到，登记补领。"),
        ("互动组织", "活动中", "组织小组交流，汇总问题，提醒各组按时提交成果。"),
        ("记录复盘", "结束后", "征得同意后留存活动记录，清点物资并汇总反馈。"),
    ]
    return [dict(role=role, when=when, detail=detail,
                 owners=list(range(i, size, len(duties))) or [i % size])
            for i, (role, when, detail) in enumerate(duties)]


def staffing(plan, size, names=None):
    args = dict(size=size, event=plan["settings"]["event"], projector=plan["settings"]["projector"],
                outdoor=VENUES[plan["venue"]["code"]]["outdoor"])
    duties = allocate_staff(**args)
    return {"size": size, "names": ((names or []) + [""] * size)[:size],
            "duties": duties, "done": []}


def grouping(people):
    """按约五人一组给出能覆盖所有参与者的建议，多出的成员分散到各组。"""
    groups = max(1, (people + 2) // 5)
    base, extra = divmod(people, groups)
    if not extra:
        return f"{groups} 组，每组 {base} 人"
    return f"{groups} 组，其中 {extra} 组 {base+1} 人，{groups-extra} 组 {base} 人"


def check_grouping(text, people):
    """检查正文中“六组每组七人”等明确的总分组数，避免遗漏参与者。"""
    number = r"([0-9]+|[一二两三四五六七八九十百]+)"
    pattern = number + r"\s*(?:个)?(?:小)?组\s*[，,、]?\s*每(?:小)?组\s*" + number + r"\s*(?:人|位|名)"

    def fix(match):
        sizes = [int(x) if x.isdecimal() else int(cn_number(re.fullmatch(number, x))) for x in match.groups()]
        return match[0] if sizes[0] * sizes[1] == people else grouping(people)

    return re.sub(pattern, fix, text)


def sync(previous, plan, studio):
    """条件改变后让过期文案失效，保留人员设置；只读查询及单纯比价不重置完成状态。"""
    if not plan:
        studio.pop("draft", None)
        studio.pop("grouping", None)
        return
    studio["grouping"] = grouping(plan["settings"]["people"])
    old = previous.get("plan")
    # A different spending ceiling alone leaves the venue, copy and duties valid.
    changed = not old or old["venue"] != plan["venue"] or any(
        old["settings"].get(k) != v for k, v in plan["settings"].items() if k != "budget"
    )
    if changed or not studio.get("team"):
        if changed:
            studio.pop("draft", None)
        team = studio.get("team", {})
        size = team.get("size", min(6, max(2, (plan["settings"]["people"] + 9) // 10)))
        studio["team"] = staffing(plan, size, team.get("names"))


PICK = re.compile(r"(?:采用|选用|就用|我选|选择|选|要)\s*第?\s*([一二三123])\s*(?:个|种|号|条|项)?")
STAFF = r"(?:工作人员|志愿者|筹备成员|负责人|人手|执行人员)"
COUNT = r"(-?[0-9]+|[零一二两三四五六七八九十百]+)"


def intent(text, studio=None):
    studio = studio or {}
    if studio.get("draft") and re.fullmatch(r"(?:查看|打开|展示|看下|看看)(?:完整|当前|活动|我的)*策划书[。]?", text):
        return "preview"
    if re.search("策划书|完整策划|撰写方案|生成完整方案|写一份策划", text):
        return "proposal"
    if studio.get("draft") and re.search("只改|仅改|修改|改写|调整|润色|优化|重写|补充|完善|精简|改成|改为", text) and re.search(
            "文案|主持词|开场|收尾|复盘|应急|预案|筹备|招募|主题环节|互动环节|活动目标", text):
        return "proposal"
    if PICK.search(text) and (studio.get("ideas") or "创意" in text) and not re.search("套餐|场地|时段", text):
        return "adopt"
    if re.search("创意|点子|灵感|玩法推荐|活动主题推荐", text):
        return "ideas"
    if re.search(STAFF + "|人员分工|分配岗位|团队分工|安排分工|分配任务", text):
        return "staff"
    return "chat"


def staff_size(text):
    clean = re.sub(r"\s+", "", text)
    unit = r"(?:个|名|位|人)"
    for pattern in (COUNT + unit + STAFF, STAFF + r"(?:共|有|安排|改为|改成|增加到|为|是|只剩|只有|数量)?[:：]?" + COUNT,
                    COUNT + unit + r"(?:的)?(?:团队|负责|分工|协作|执行|来帮忙)", COUNT + r"(?:个|名|位)"):
        match = re.search(pattern, clean)
        if match:
            raw = match[1]
            if raw.lstrip("-").isdecimal():
                return int(raw)
            return int(cn_number(re.fullmatch(COUNT, raw)))
    return None


def action_result(action, params, text, state, model=None):
    plan, brief = state["plan"], state["brief"]
    studio = deepcopy(state.get("studio") or {})

    def reply(message, **extra):
        return dict(brief=brief, plan=plan, studio=studio, text=message, trace=[],
                    route=action, route_args=params.model_dump(exclude_none=True, exclude={"names", "edits"}), **extra)

    if action == "edit":
        studio["draft"].update(params.edits)
        return reply("已保存文案。")
    if action == "revise":
        changes = params.changes.model_dump(exclude_none=True)
        updated = evaluate(brief, changes)
        updated.update(route="revise", route_args=changes)
        return updated
    if action == "preview":
        return reply("已打开当前策划书。", document=True)
    if action == "venue":
        if not params.venue:
            return reply("请选择具体场地。")
        result = evaluate(brief, {"venue": params.venue})
        result.update(route="venue", route_args={"venue": params.venue})
        return result
    if action == "adopt":
        idx = params.index
        if idx is None:
            index = PICK.search(text)
            idx = "一二三123".index(index[1]) % 3 if index else None
        choices = studio.get("ideas", [])
        if idx is None or idx >= len(choices):
            return reply("请先生成三个创意，再选择其中一个。")
        studio["selected"] = choices[idx]
        studio["profile"] = studio.get("idea_profile", {})
        studio.pop("draft", None)
        next_step = "可以生成完整策划书了。" if plan else "请补充活动类型、星期、时段、人数和预算。"
        return reply(f"已采用《{choices[idx]['title']}》。{next_step}")
    if action != "ideas" and not plan:
        return reply("请先确认活动类型、星期、时段、人数和预算，匹配场地后再生成策划书或分工。")
    if action == "staff":
        previous = studio.get("team", {})
        size = params.size if params.size is not None else staff_size(text)
        if size is not None and not 1 <= size <= 20:
            return reply("请输入 1 至 20 名工作人员。参加人数和筹备团队人数分别管理。")
        size = size or previous.get("size", 4)
        labels = params.names if params.names is not None else previous.get("names")
        team = staffing(plan, size, labels)
        if size == previous.get("size"):
            team["done"] = previous.get("done", [])
        studio["team"] = team
        summary = [d["role"] + "　" + "、".join(f"成员{i+1}" for i in d["owners"]) for d in team["duties"]]
        return reply(f"已按 {size} 人安排六项职责，不改变报名人数。\n" + "\n".join(summary))
    if action == "check":
        team = studio.get("team")
        if not team or params.task is None or params.done is None:
            return reply("请先设置执行分工。")
        done = set(team["done"])
        (done.add if params.done else done.discard)(params.task)
        team["done"] = sorted(done)
        return reply("已更新任务状态。")

    profile = dict(studio.get("profile", {}))
    for key in ("topic", "audience"):
        if getattr(params,key):
            profile[key] = getattr(params,key)
    selected = studio.get("selected")
    if params.topic and params.topic != studio.get("profile", {}).get("topic") and action == "proposal":
        studio.pop("selected", None)
        selected = None
        studio.pop("draft", None)
    context = dict(任务=text, 偏好=profile, 活动=brief, 场地=plan["venue"] if plan else None,
                   已有物料=plan["supplies"] if plan else None)
    if action == "proposal" and (pick := PICK.search(text)) and studio.get("ideas"):
        selected = studio["ideas"]["一二三123".index(pick[1]) % 3]
        profile = dict(studio.get("idea_profile", {}))
        studio["selected"] = selected
        context["偏好"] = profile
        studio.pop("draft", None)
    topic = profile.get("topic") or brief.get("event", "校园生活")
    audience = profile.get("audience", "本校同学")
    if action == "ideas":
        context["已有创意请避免重复"] = [a["title"] for a in studio.get("ideas", [])]
        if model:
            choices = generate(model, ThreeIdeas, context)["ideas"]
        else:
            choices = [
                dict(title=f"{topic}交换局",method=f"{audience}两两分享一段真实经历，搭档换位复述，最后互赠一条建议。",outcome="一组来自同伴的行动建议"),
                dict(title=f"{topic}微挑战",method="从一个校园难题出发，分组用现有物品做原型，轮流演示并收集改进意见。",outcome="一份能现场验证的原型"),
                dict(title=f"{topic}故事地图",method="从不同视角讲述同一地点的经历，按地点串成一张口述导览图。",outcome="一条共享校园路线")]
        studio["ideas"] = choices
        studio["idea_profile"] = profile
        return reply("准备了三个不同的方向，选中后可继续完善策划书。", concepts=choices)
    if selected:
        context["必须沿用的创意"] = selected
    context["如需分组，仅供参考"] = grouping(plan["settings"]["people"])
    if studio.get("draft"):
        context["待修改的原稿"] = studio["draft"]
    # 单独修改招募文案时，保证其余段落原样保留。
    change_invitation = studio.get("draft") and re.search("招募文案|招募语", text) and (
        re.search("只改|仅改|只修改|仅修改|只重写|仅重写|其他不变", text)
        or not re.search("策划书|流程|预案|目标|复盘|互动|筹备", text))
    section = None
    if studio.get("draft") and re.search(r"(?:只|仅)(?:改|修改|重写|润色|调整)", text):
        sections = {"复盘":"review","预案":"backup","目标":"goal","筹备":"preparation",
                    "开场":"opening","收尾":"closing","主题环节":"main","互动":"interaction","招募":"invitation"}
        targets = {field for word,field in sections.items() if word in text}
        if len(targets) == 1:
            section = targets.pop()
        if not model:
            return reply("本地模式保留原稿。请点“手动校订”修改相应段落。", document=True)
    if model and section and section != "invitation":
        revision = generate(model, Proposal, context)
        draft = {**studio["draft"], section: revision[section]}
    elif model and (change_invitation or section == "invitation"):
        draft = {**studio["draft"], **generate(model, Invitation, context)}
    elif model:
        draft = generate(model, Proposal, context)
    else:
        draft = dict(title=topic,goal=f"帮助{audience}理解{topic}，每组形成一条可复用的实践建议。",
            preparation="收集参与者的问题，安排分组和签到，核对物料并走一遍现场流程。",
            invitation=f"欢迎{audience}带着一个关于{topic}的问题来参加{brief['event']}，一起交换经验。",
            opening="用一句话说说今天最想解决的问题，和身旁同学组成搭档。",
            main=(selected or {}).get("method",f"以{topic}为主题分享一个案例，讨论决策过程和可优化的地方。"),
            interaction="搭档轮流提出建议，选出有代表性的做法向全场演示。",
            closing="每人写下一条行动计划，主持人收集反馈，工作人员清点物资。",
            backup="参与度偏低时先安排两人互访，进度落后时改为每组一句话汇报。",
            review="整理出席情况和各组产出，收集一条改进建议并跟进实践效果。")
    if selected:
        draft["title"] = selected["title"]
    if model:
        for key in ([section] if section else ["invitation"] if change_invitation else ["preparation", "main", "opening", "interaction", "invitation"]):
            draft[key] = check_grouping(draft[key], plan["settings"]["people"])
    studio["draft"] = draft
    studio["profile"] = profile
    return reply(f"《{draft['title']}》策划书已生成。\n{draft['goal']}\n可预览全文、安排分工，或直接告诉我需要修改的段落。", document=True)
