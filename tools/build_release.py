"""Build the server archive from explicit paths. Never copy the working directory."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "Dockerfile", ".dockerignore", "requirements-runtime.txt",
    "deploy/Caddyfile", "deploy/compose.yaml", "deploy/setup_site.py",
    "deploy/site.env.example", "deploy/部署指南.md",
    *(f"planner/{name}.py" for name in (
        "__init__", "agent", "backup", "catalog", "engine", "errors", "gateway", "interaction", "local",
        "production", "provider", "server", "service", "settings", "storage", "studio", "workflow",
    )),
    *(f"web/{name}" for name in (
        "index.html", "app.js", "client.js", "studio.js", "style.css", "studio.css",
        "campus.svg", "logo.svg", "scene.svg",
    )),
    *(f"web/venues/{letter}.svg" for letter in "ABCDEF"),
)


def build(target):
    for name in FILES:
        path = ROOT / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"缺少文件或不允许打包链接 {name}")
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=9) as output:
        for name in FILES:
            output.write(ROOT / name, name)
    with ZipFile(target) as result:
        if result.testzip() or result.namelist() != list(FILES):
            raise ValueError("部署包完整性校验失败")
        for name in FILES:
            if result.read(name) != (ROOT / name).read_bytes():
                raise ValueError(f"打包时文件已变更 {name}")
    return len(FILES)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="打包聚场网站部署文件，不覆盖已有包")
    parser.add_argument("output", type=Path)
    target = parser.parse_args().output.resolve()
    print(f"已验证 {build(target)} 个部署文件，输出到 {target}")
