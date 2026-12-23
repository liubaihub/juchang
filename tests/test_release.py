"""Keep deployment artifacts independent of desktop settings, accounts and databases."""
import re
from zipfile import ZipFile

import pytest

from deploy.setup_site import prepare
from tools.build_release import build


def test_site_archive_is_complete_and_excludes_private_files(tmp_path):
    target = tmp_path / "site.zip"
    count = build(target)
    with ZipFile(target) as z:
        names = set(z.namelist())
        assert len(names) == count
        assert {"Dockerfile", ".dockerignore", "deploy/compose.yaml", "deploy/setup_site.py",
                "deploy/部署指南.md", "planner/production.py", "planner/backup.py"} <= names
        for name in names:
            assert name.startswith(("web/", "planner/", "deploy/")) or name in {
                "Dockerfile", ".dockerignore", "requirements-runtime.txt"}
            assert not name.endswith((".db", ".sqlite", ".env", ".pyc", "users.caddy", ".zip"))
        assets = re.findall(r'(?:href|src)="\./([^"]+)"', z.read("web/index.html").decode())
        assert assets and all("web/" + path in names for path in assets)
    with pytest.raises(FileExistsError):
        build(target)


def test_first_site_configuration_will_not_overwrite_an_existing_site(tmp_path):
    target = tmp_path / "site.zip"
    build(target)
    with ZipFile(target) as z:
        z.extract("deploy/site.env.example", tmp_path)
    folder = tmp_path / "deploy"
    dummy_hash = "$2a$12$" + "a" * 53
    with pytest.raises(ValueError):
        prepare(folder, "https://example.org/path", "teacher", dummy_hash)
    prepare(folder, "events.example.org", "teacher", dummy_hash)
    before = (folder / "site.env").read_text(encoding="utf-8")
    assert re.search("PLANNER_PROXY_TOKEN=[a-f0-9]{64}", before)
    assert "PLANNER_DOMAIN=events.example.org" in before
    with pytest.raises(FileExistsError):
        prepare(folder, "other.example.org", "student", dummy_hash)
    assert (folder / "site.env").read_text(encoding="utf-8") == before
    assert (folder / "users.caddy").read_text(encoding="utf-8") == "teacher " + dummy_hash + "\n"
