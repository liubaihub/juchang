"""Run once in deploy/ on a new Linux server. Does not start the website."""
from getpass import getpass
import os
from pathlib import Path
import re
import secrets
import subprocess

HERE = Path(__file__).resolve().parent
IMAGE = "caddy:2.11.9-alpine"


def prepare(folder: Path, domain: str, name: str, password_hash: str):
    if not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain):
        raise ValueError("请填写完整的英文域名，不含 https、端口、路径。")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", name):
        raise ValueError("账号请使用英文、数字、点、下划线或连字符，以英文、数字或下划线开头。")
    if not re.fullmatch(r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}", password_hash):
        raise ValueError("未得到有效的 Caddy 密码哈希。")
    site = folder / "site.env"
    users = folder / "users.caddy"
    if site.exists() or users.exists():
        raise FileExistsError("已有配置，请保留原文件并手动更新。")
    body = (folder / "site.env.example").read_text(encoding="utf-8")
    body = body.replace("PLANNER_DOMAIN=", "PLANNER_DOMAIN=" + domain)
    body = body.replace("PLANNER_PROXY_TOKEN=", "PLANNER_PROXY_TOKEN=" + secrets.token_hex(32))
    with site.open("x", encoding="utf-8") as f:
        f.write(body)
    with users.open("x", encoding="utf-8") as f:
        f.write(name + " " + password_hash + "\n")


def main():
    os.umask(0o077)
    if any((HERE / f).exists() for f in ("site.env", "users.caddy")):
        raise SystemExit("配置已存在，不会覆盖。")
    domain = input("网站域名（如 events.example.com） ").strip().lower()
    user = input("登录账号 ").strip()
    password = getpass("新密码（至少 14 字符，最多 72 字节） ")
    if len(password) < 14 or len(password.encode()) > 72 or password != getpass("再输一次密码 "):
        raise SystemExit("密码长度不符合要求或两次输入不同。")
    proc = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", IMAGE,
                           "caddy", "hash-password", "--algorithm", "bcrypt"],
                          input=(password + "\n").encode(), stdout=subprocess.PIPE, check=True)
    prepare(HERE, domain, user, proc.stdout.decode().strip())
    print("已在 deploy 目录生成 site.env 和 users.caddy。默认使用规则模式，尚未启动服务。")


if __name__ == "__main__":
    main()
