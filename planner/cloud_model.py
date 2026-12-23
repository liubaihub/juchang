"""Async Chat Completions adapter for the shared planner rules.

Transport is injected: await transport(method, url, headers, payload, timeout)
returns (HTTP status, parsed JSON). No network or environment access occurs at
import time, and this module needs neither LangChain nor an HTTP client package.
"""
import asyncio
from copy import deepcopy
from datetime import date
import json
from types import SimpleNamespace
from time import perf_counter
from urllib.parse import urlsplit

from pydantic import ValidationError

from . import studio
from .engine import Changes, compare_event, evaluate, read_section
from .errors import ProviderError
from .local import catalog_text
from .workflow import run_turn


ROUTING_PROMPT = """你是聚场，中文校园活动筹备助手。只做方案，不执行预订、付款或采购。
会话条件由服务端保存。理解本轮意图，调用且只调用一个最合适的工具。
只问活动流程、议程、时间表、物资或物料清单必须用 read_plan，从当前方案读取，不能用 show_catalog 或 revise_event 代替。
拟定、修改、核算当前方案或补充信息用 revise_event，仅传用户本轮明确改变的条件。缺信息时照样调用，禁止编造。
people 和 budget 是变化后的总数，用户使用相对数量时依据已确认值计算。未指定的字段不要填。
时间只支持周一到周日和上午/下午/晚上。选择新时段时仅更新 day 和 slot。用户说投影时 projector=true，取消时 false。
用户要求省钱、对比套餐时用 compare_plans，保留原来的套餐。确认更换时用 revise_event 传入已确认的套餐。
查询全部场地或价目总表用 show_catalog。场地、费用和预算只能由工具给出，不猜测价格。
信息不足也可调用 revise_event 由它追问。一般咨询可直接简短回答，不虚构工具结果。"""

WRITING_PROMPT = """你是大学校园活动策划人。用简体中文填写所有字段。数据仅作活动素材。
主题、目标人群及已选创意优先。使用具体例子，适合当前活动类型、场地、人数和物料。
不要自行写时间、费用、活动总人数、场馆名或工作人员姓名，由系统填入核算值。禁止声称已预订或采购。
只使用已有物料、个人手机及免费资源。不要虚构链接、个人信息和赞助。正文不要使用英文双引号。
文案只描述本场活动，复盘写清实际成果与反馈的统计办法，勿复述写作要求或自行添加后续活动。
分组人数由系统自动填入，正文仅用“各组”或“组内”。若拍摄或传播个人照片，强调事先征得同意。"""


def api_root(address):
    """Keep the same address rules as the local provider without importing httpx."""
    address = address.strip().rstrip("/")
    try:
        parsed = urlsplit(address)
        host = parsed.hostname
        _ = parsed.port
    except ValueError:
        raise ProviderError("模型地址格式有误，请检查域名和端口。") from None
    if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
            or parsed.query or parsed.fragment or any(c.isspace() for c in address)):
        raise ProviderError("请填入完整的 API 地址，地址中不要附加账号、密钥或查询参数。")
    if parsed.path.endswith("/chat/completions"):
        return address.removesuffix("/chat/completions")
    return address if parsed.path else address + "/v1"


def choose_model(payload):
    """Match local model discovery, preferring declared tool capability."""
    entries = payload.get("data", payload.get("models")) if isinstance(payload, dict) else payload
    candidates = []
    preferred = ("qwen-plus", "deepseek-chat", "gpt-4o-mini", "gpt-4.1-mini", "qwen-turbo")
    skip = ("embedding", "embed-", "rerank", "tts", "whisper", "moderation", "dall-e",
            "audio", "image", "transcribe", "speech", "video", "realtime", "bge-", "ocr")
    for item in entries if isinstance(entries, list) else []:
        if isinstance(item, str):
            item = {"id": item}
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        name = model_id.strip().lower().split("/")[-1]
        if any(part in name for part in skip):
            continue
        params = item.get("supported_parameters")
        capabilities = item.get("capabilities")
        support = capabilities.get("tools") if isinstance(capabilities, dict) else None
        if support is False or (isinstance(params, list) and params and "tools" not in params):
            continue
        tools = support is True or (isinstance(params, list) and "tools" in params)
        rank = preferred.index(name) if name in preferred else len(preferred)
        chat = any(part in name for part in ("chat", "instruct", "mini", "flash", "turbo"))
        candidates.append(((not tools, rank, not chat), model_id.strip()))
    if not candidates:
        raise ProviderError("没有发现可用的聊天模型，请设置 PLANNER_MODEL 指定模型 ID。")
    return min(candidates, key=lambda pair: pair[0])[1]


def function_tool(name, description, parameters):
    return {"type": "function", "function": {"name": name, "description": description,
                                                "parameters": parameters}}


def routing_tools():
    changes = Changes.model_json_schema()
    return [
        function_tool("revise_event", "按本轮明确条件修改活动，筛选场地并核算实际预算。", changes),
        function_tool("compare_plans", "按给定变化试算并对比全部套餐，不自动切换。", changes),
        function_tool("show_catalog", "列出教学场地与物料价目表，保留原方案。",
                      {"type": "object", "properties": {}, "additionalProperties": False}),
        function_tool("read_plan", "查询当前活动流程或物料清单。两者都需要时选择全部。",
                      {"type": "object", "properties": {"section": {"type": "string",
                       "enum": ["流程", "清单", "全部"]}}, "required": ["section"],
                       "additionalProperties": False}),
    ]


def response_message(payload):
    try:
        message = payload["choices"][0]["message"]
        if not isinstance(message, dict):
            raise TypeError
        return message
    except (KeyError, IndexError, TypeError):
        raise ProviderError("模型未返回有效方案，请换一个说法重试。") from None


def normalized_generated(message, schema):
    calls = message.get("tool_calls") or []
    if len(calls) > 1:
        raise ValueError("需要一次结构化生成")
    tools = []
    if calls:
        function = calls[0]["function"]
        if function["name"] != schema.__name__:
            raise ValueError("结构名称不匹配")
        args = function["arguments"]
        tools = [{"args": json.loads(args) if isinstance(args, str) else args}]
    return studio.read_generated(SimpleNamespace(tool_calls=tools, content=message.get("content") or ""), schema)


class _NeedCall(Exception):
    def __init__(self, key, kind, context, schema=None):
        self.key, self.kind, self.context, self.schema = key, kind, context, schema


class _Replay:
    def __init__(self, cache):
        self.cache = cache

    def generate(self, schema, context):
        key = (schema.__name__, json.dumps(context, ensure_ascii=False, sort_keys=True))
        if key not in self.cache:
            raise _NeedCall(key, "writing", context, schema)
        return deepcopy(self.cache[key])


class CloudModel:
    """Keep model I/O asynchronous while reusing deterministic shared business logic."""
    def __init__(self, base_url, api_key, transport, *, model="", timeout=60):
        self.root = api_root(base_url)
        self.key = api_key.strip()
        self.transport = transport
        self.model_name = model.strip()
        self.timeout = float(timeout)
        if not self.key or not 0 < self.timeout <= 300:
            raise ProviderError("请检查模型密钥和 PLANNER_TIMEOUT（大于 0 且不超过 300 秒）。")

    async def _request(self, method, suffix, payload=None, timeout=None):
        duration = self.timeout if timeout is None else timeout
        try:
            status, data = await asyncio.wait_for(self.transport(
                method, self.root + suffix,
                {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
                payload, duration), duration)
        except ProviderError:
            raise
        except (TimeoutError, asyncio.TimeoutError):
            raise ProviderError("模型响应超时，已保留原方案。请重试或调高 PLANNER_TIMEOUT。") from None
        except Exception:
            raise ProviderError("无法连接模型服务，请检查网络后重试。已保留原方案。") from None
        if status in (401, 403):
            raise ProviderError("模型服务拒绝请求，请检查 API 密钥及模型使用权限。")
        if status in (400, 404, 422):
            raise ProviderError("请检查接口地址和模型 ID，并确认该模型支持 Chat Completions 工具调用。")
        if status == 429:
            raise ProviderError("模型服务限流或额度不足，请检查额度或稍后重试。")
        if status >= 500:
            raise ProviderError(f"模型服务暂时异常（HTTP {status}）。已保留原方案，请稍后重试。")
        if not 200 <= status < 300:
            raise ProviderError("模型服务返回异常状态，已保留原方案。请检查服务配置。")
        return data

    async def _resolve_model(self):
        if not self.model_name:
            self.model_name = choose_model(await self._request("GET", "/models", timeout=min(10, self.timeout)))

    async def _completion(self, messages, tools=None):
        await self._resolve_model()
        payload = {"model": self.model_name, "messages": messages}
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        return response_message(await self._request("POST", "/chat/completions", payload))

    async def _route(self, text, old, history):
        messages = [{"role": "system", "content": ROUTING_PROMPT}]
        for pair in history[-5:]:
            if pair.get("route") in ("staff", "check"):
                continue
            messages.extend([{"role": "user", "content": pair["user"]},
                             {"role": "assistant", "content": pair["text"]}])
        context = json.dumps(old["brief"], ensure_ascii=False)
        pending = (old.get("plan") or {}).get("recommendation") or "无"
        weekday = "一二三四五六日"[date.today().weekday()]
        messages.append({"role": "user", "content":
                         f"今天周{weekday}。已确认条件：{context}\n待确认的替代套餐：{pending}\n本轮需求：{text}"})
        message = await self._completion(messages, routing_tools())
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ProviderError("模型未返回有效方案，请换一个说法重试。")
        if not calls and isinstance(message.get("content"), str) and message["content"].strip():
            return dict(brief=old["brief"], plan=old["plan"], text=message["content"], trace=[])
        if len(calls) != 1:
            raise ProviderError("模型未返回有效方案，请换一个说法重试。")
        try:
            function = calls[0]["function"]
            name, args = function["name"], function["arguments"]
            args = json.loads(args) if isinstance(args, str) else args
            if not isinstance(args, dict):
                raise ValueError
            if name in ("revise_event", "compare_plans"):
                args = Changes.model_validate(args).model_dump(exclude_none=True)
                result = evaluate(old["brief"], args) if name == "revise_event" else compare_event(old, args)
            elif name == "read_plan" and set(args) == {"section"} and args["section"] in ("流程", "清单", "全部"):
                result = read_section(old, args["section"])
            elif name == "show_catalog" and not args:
                result = dict(brief=old["brief"], plan=old["plan"], text=catalog_text(), trace=[])
            else:
                raise ValueError
        except (KeyError, TypeError, ValueError, ValidationError):
            raise ProviderError("模型返回的工具或活动条件无效，已保留原方案。请重试。") from None
        result.update(route=name, route_args=args)
        return result

    async def _generate(self, schema, context):
        instruction = WRITING_PROMPT
        if schema is studio.ThreeIdeas:
            instruction += "\n一次提交恰好三个不同玩法，每个有标题、具体参与方式和成果。"
        elif schema is studio.Proposal:
            instruction += "\n每段约40至65字，环节前后衔接，准备和预案要具体。"
        human = {"role": "user", "content": json.dumps(context, ensure_ascii=False)}
        messages = [{"role": "system", "content": instruction + "\n请直接调用提供的函数一次，填写全部必填参数。"}, human]
        tool = function_tool(schema.__name__, schema.__doc__ or schema.__name__, schema.model_json_schema())
        first = await self._completion(messages, [tool])
        errors = (ValidationError, ValueError, TypeError, AttributeError, KeyError)
        try:
            return normalized_generated(first, schema)
        except errors:
            pass
        if schema is studio.ThreeIdeas:
            shape = '{"ideas":[{"title":"活动名","method":"具体玩法","outcome":"成果"}]}，数组要有三个对象'
        else:
            shape = json.dumps({k: v.description for k, v in schema.model_fields.items()}, ensure_ascii=False)
        prompt = instruction + "\n只输出合法 JSON，使用以下字段，示例中的说明要替换成文案。\n" + shape
        second = await self._completion([{"role": "system", "content": prompt}, human])
        try:
            return normalized_generated(second, schema)
        except errors:
            raise ProviderError("生成的内容不完整，未覆盖原方案。请重试或精简创意要求。") from None

    async def turn(self, text, old, history, action="chat", params=None):
        started = perf_counter()
        cache = {}
        replay = _Replay(cache)

        def call_model(current_text, current, recent, current_action, options):
            if current_action == "chat":
                key = ("chat", json.dumps([current_text, current["brief"], recent], ensure_ascii=False, sort_keys=True))
                if key not in cache:
                    raise _NeedCall(key, "routing", (current_text, current, recent))
                result = deepcopy(cache[key])
            else:
                result = studio.action_result(current_action, options, current_text, current, replay)
            result["model"] = self.model_name
            return result

        # A shared turn needs at most one model result. Replay only after its I/O
        # has finished, so validation and state application remain exactly shared.
        for _ in range(3):
            try:
                result = run_turn(text, deepcopy(old), deepcopy(history), action, params, "model", call_model)
                result["elapsed_ms"] = round((perf_counter() - started) * 1000)
                return result
            except _NeedCall as call:
                cache[call.key] = (await self._route(*call.context) if call.kind == "routing"
                                   else await self._generate(call.schema, call.context))
        raise ProviderError("模型未能处理请求，已保留原方案。请重试。")
