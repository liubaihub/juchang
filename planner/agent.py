"""LangChain 模型路由。模型发起工具调用，确定性工具返回最终报价及可展示的记录。"""
import json
import os
from datetime import date
from typing import Literal
from functools import lru_cache

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from openai import APITimeoutError, APIConnectionError

from .engine import Changes, compare_event, evaluate, read_section
from .local import catalog_text
from .provider import ProviderError, api_root, mode, resolve_model
from . import studio
from .workflow import run_turn

PROMPT = """你是聚场，中文校园活动筹备助手。只做方案，不执行预订、付款或采购。
会话条件由服务端保存。理解本轮意图，调用且只调用一个最合适的工具。
只问活动流程、议程、时间表、物资或物料清单必须用 read_plan，从当前方案读取，不能用 show_catalog 或 revise_event 代替。
拟定、修改、核算当前方案或补充信息用 revise_event，仅传用户本轮明确改变的条件。缺信息时照样调用，禁止编造。
people 和 budget 是变化后的总数，用户使用相对数量时依据已确认值计算。未指定的字段不要填。
时间只支持周一到周日和上午/下午/晚上。选择新时段时仅更新 day 和 slot。用户说投影时 projector=true，取消时 false。
用户要求省钱、对比套餐时用 compare_plans，保留原来的套餐。确认更换时用 revise_event 传入已确认的套餐。
查询全部场地或价目总表用 show_catalog。场地、费用和预算只能由工具给出，不猜测价格。
信息不足也可调用 revise_event 由它追问。一般咨询可直接简短回答，不虚构工具结果。"""


@lru_cache(maxsize=1)
def get_model():
    root = api_root(os.environ["PLANNER_BASE_URL"])
    key = os.environ["PLANNER_API_KEY"].strip()
    timeout = float(os.getenv("PLANNER_TIMEOUT", "60"))
    model_id = resolve_model(root, key, min(10, timeout))
    return ChatOpenAI(model=model_id, api_key=key, base_url=root,
                      timeout=timeout, max_retries=0, use_responses_api=False)


def model_turn(text, old, history, model):
    def revise(**kwargs):
        """按本轮条件修改或重新查询活动，返回场地筛选和预算的实际结果。"""
        return evaluate(old["brief"], kwargs)

    def compare(**kwargs):
        """按给定变化重新计算，并对比全部物料套餐，不自动切换。"""
        return compare_event(old, kwargs)

    @tool(return_direct=True)
    def read_plan(section: Literal["流程", "清单", "全部"]) -> dict:
        """查询当前活动的流程或物料清单。同时需要两者时选择全部。"""
        return read_section(old, section)

    @tool(return_direct=True)
    def show_catalog() -> dict:
        """列出教学场地与物料价目表，保留原方案。"""
        return dict(brief=old["brief"], plan=old["plan"], text=catalog_text(), trace=[])

    tools = [tool("revise_event", args_schema=Changes, return_direct=True)(revise),
             tool("compare_plans", args_schema=Changes, return_direct=True)(compare),
             show_catalog, read_plan]
    agent = create_agent(model, tools, system_prompt=PROMPT)
    messages = []
    for pair in history[-5:]:
        if pair.get("route") in ("staff", "check"):
            continue
        messages.extend([HumanMessage(pair["user"]), AIMessage(pair["text"])])
    context = json.dumps(old["brief"], ensure_ascii=False)
    pending = (old.get("plan") or {}).get("recommendation") or "无"
    weekday = "一二三四五六日"[date.today().weekday()]
    messages.append(HumanMessage(f"今天周{weekday}。已确认条件：{context}\n待确认的替代套餐：{pending}\n本轮需求：{text}"))
    response = agent.invoke({"messages": messages}, {"recursion_limit": 5})
    last = response["messages"][-1]
    if isinstance(last, ToolMessage) and last.status == "success":
        result = json.loads(last.content)
        result["route"] = last.name
        decision = next((m for m in reversed(response["messages"]) if isinstance(m, AIMessage)), None)
        if decision:
            result["route_args"] = next((call["args"] for call in decision.tool_calls
                                         if call["id"] == last.tool_call_id), {})
        return result
    if isinstance(last, AIMessage) and isinstance(last.content, str) and last.content.strip() and not last.tool_calls:
        # 普通对话不能直接覆盖经工具核算的预算卡片。
        return dict(brief=old["brief"], plan=old["plan"], text=last.content, trace=[])
    raise ProviderError("模型未返回有效方案，请换一个说法重试。")


def call_model(text, old, history, action, params):
    try:
        model = get_model()
        result = (model_turn(text, old, history, model) if action == "chat"
                  else studio.action_result(action, params, text, old, model))
        result["model"] = model.model_name
    except ProviderError:
        raise
    except (APITimeoutError, TimeoutError):
        raise ProviderError("模型响应超时，已保留原方案。请重试或调高 PLANNER_TIMEOUT。") from None
    except APIConnectionError:
        raise ProviderError("无法连接模型服务，请检查网络后重试。已保留原方案。") from None
    except Exception as exc:
        code = getattr(exc, "status_code", None)
        if code in (401, 403):
            raise ProviderError("模型服务拒绝请求，请检查 API 密钥及模型使用权限。") from None
        if code in (400, 404, 422):
            raise ProviderError("请检查接口地址和模型 ID，并确认该模型支持 Chat Completions 工具调用。") from None
        if code == 429:
            raise ProviderError("模型服务限流或额度不足，请检查额度或稍后重试。") from None
        if code and code >= 500:
            raise ProviderError(f"模型服务暂时异常（HTTP {code}）。已保留原方案，请稍后重试。") from None
        raise ProviderError("模型未能处理请求，已保留原方案。请检查工具兼容性或重试。") from exc

    return result


def turn(text, old, history, action="chat", params=None):
    source = mode()
    if source == "incomplete":
        def incomplete(*args):
            raise ProviderError("模型配置不完整，请在 .env 填写模型地址和 API 密钥，保存后重启。")
        return run_turn(text, old, history, action, params, source, incomplete)
    return run_turn(text, old, history, action, params, source, call_model)
