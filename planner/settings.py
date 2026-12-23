"""运行配置。开发模式使用本地配置，部署时只接收容器环境变量。"""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from math import isfinite

from dotenv import load_dotenv

from .provider import mode, api_root

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    database: Path
    production: bool = False
    domain: str = ""
    proxy_token: str = field(default="", repr=False)
    writes_per_minute: int = 40
    parallelism: int = 4

    def __post_init__(self):
        if not 1 <= self.parallelism <= 32 or not 1 <= self.writes_per_minute <= 600:
            raise ValueError("并发数应为 1 至 32，每分钟写请求上限应为 1 至 600")
        if self.production:
            labels = self.domain.split(".")
            if len(labels) < 2 or len(self.domain)>253 or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                for part in labels
            ):
                raise ValueError("PLANNER_DOMAIN 需要完整域名，不带协议、路径或端口")
            if not re.fullmatch(r"[a-f0-9]{64}", self.proxy_token):
                raise ValueError("部署模式需要单独生成的 PLANNER_PROXY_TOKEN（64 位小写十六进制）")

    @classmethod
    def from_env(cls):
        env = os.getenv("PLANNER_ENV", "local")
        if env not in {"local", "production"}:
            raise ValueError("PLANNER_ENV 只能为 local 或 production")
        production = env == "production"
        if not production:
            load_dotenv(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
        else:
            if not os.getenv("PLANNER_DB"):
                raise ValueError("生产环境需要指定 PLANNER_DB")
            if mode() == "incomplete":
                raise ValueError("请完整配置模型地址和密钥，或全部留空")
            if mode() == "model" and not api_root(os.environ["PLANNER_BASE_URL"]).startswith("https://"):
                raise ValueError("生产环境的模型地址需使用 HTTPS")
        timeout = float(os.getenv("PLANNER_TIMEOUT", "60"))
        if not isfinite(timeout) or not 0 < timeout <= 300:
            raise ValueError("PLANNER_TIMEOUT 需大于 0 且不超过 300 秒")
        return cls(
            database=Path(os.getenv("PLANNER_DB", ROOT / "runtime" / "campus.db")),
            production=production,
            domain=os.getenv("PLANNER_DOMAIN", "").strip().lower(),
            proxy_token=os.getenv("PLANNER_PROXY_TOKEN", ""),
            writes_per_minute=int(os.getenv("PLANNER_WRITES_PER_MINUTE", "40")),
            parallelism=int(os.getenv("PLANNER_PARALLELISM", "4")),
        )
