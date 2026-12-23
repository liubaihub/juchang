"""用一条固定的演示消息检查真实服务与工具调用，不读取会话数据库。"""
from pathlib import Path

from dotenv import load_dotenv

from . import agent


def check() -> int:
    if agent.mode() != "model":
        print("请先在实训项目的 .env 中填写 PLANNER_BASE_URL 和 PLANNER_API_KEY。")
        return 1
    sample = "周六下午办一场30人分享会，需要投影，预算500元，标准包。请调用工具核算。"
    try:
        result = agent.turn(sample, {"brief": {}, "plan": None}, [])
    except agent.ProviderError as error:
        print("联调未通过。", error)
        return 1
    print("当前模型", agent.get_model().model_name)
    calls = [step["name"] for step in result["trace"]]
    plan = result.get("plan")
    if not plan or not {"find_venues", "calculate_budget"}.issubset(calls):
        print("服务已响应，但未完成预期工具调用。请确认模型支持工具调用。")
        return 1
    print("实际执行", " → ".join(calls))
    if plan["cost"]["total"] != 460 or plan["venue"]["code"] != "A":
        print("工具已经执行，但活动室或总额不符合样例预期，请检查模型对条件的识别。")
        return 1
    print("联调通过。30 人分享会，活动室 A，总计 460 元。")
    return 0


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig", interpolate=False)
    raise SystemExit(check())
