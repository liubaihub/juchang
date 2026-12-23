"""从 OpenAI 兼容服务获取模型 ID。只在首次使用模型时请求列表。"""
import os
from urllib.parse import urlsplit

import httpx


from .errors import ProviderError


def mode():
    url, key, model = (os.getenv("PLANNER_" + k, "").strip()
                       for k in ("BASE_URL", "API_KEY", "MODEL"))
    if url and key:
        return "model"
    return "incomplete" if url or key or model else "local"


def api_root(address: str) -> str:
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


def choose_model(payload) -> str:
    """优先考虑声明支持工具调用的聊天模型，列表只提供 ID 时按名称筛选。"""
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
        raise ProviderError("没有发现可用的聊天模型，请在 .env 中取消 PLANNER_MODEL 行的注释并指定模型 ID。")
    return min(candidates, key=lambda pair: pair[0])[1]


def resolve_model(root: str, key: str, timeout: float) -> str:
    explicit = os.getenv("PLANNER_MODEL", "").strip()
    if explicit:
        return explicit
    try:
        response = httpx.get(root + "/models", headers={"Authorization": "Bearer " + key},
                             timeout=timeout, follow_redirects=False)
        if response.status_code == 401:
            raise ProviderError("模型服务未通过认证，请检查 API 密钥及对应的服务地址。")
        if response.status_code == 429:
            raise ProviderError("模型列表查询被限流，请稍后重试或检查服务额度。")
        response.raise_for_status()
        return choose_model(response.json())
    except (httpx.HTTPStatusError, ValueError):
        raise ProviderError("无法获取模型列表。请核对 API 地址，或在 .env 中启用 PLANNER_MODEL 指定模型 ID。") from None
    except httpx.RequestError:
        raise ProviderError("连接模型列表接口失败或超时，请检查地址和网络。") from None
