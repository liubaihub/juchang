"""可选浏览器回归。用装有 playwright 的解释器启动；应用始终通过项目 .venv 运行。"""
import os
import json
import sys
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
LIVE = "--live" in sys.argv
OUT = ROOT / "实测记录" / "模型界面" if LIVE else ROOT / "验证截图"
if not LIVE and os.getenv("PLANNER_SCREENSHOT_DIR"):
    OUT = Path(os.environ["PLANNER_SCREENSHOT_DIR"])
OUT.mkdir(exist_ok=True, parents=True)
env = os.environ.copy()
if not LIVE:
    env.update(PLANNER_MODEL="", PLANNER_BASE_URL="", PLANNER_API_KEY="",
               PYTHON_DOTENV_DISABLED="1", PLANNER_ENV="local")
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
url = f"http://127.0.0.1:{port}/"


def close_scrolled_dialog(page, screenshot=None):
    body = page.locator("#dialogbody")
    close = page.get_by_role("button", name="关闭窗口", exact=True)
    expect(close).to_be_in_viewport()
    before = close.bounding_box()
    assert body.evaluate("(el) => { el.scrollTop = el.scrollHeight; return el.scrollTop > 0 }")
    assert page.locator("#dialog").evaluate("el => el.scrollTop === 0")
    assert close.bounding_box() == before
    expect(close).to_be_in_viewport()
    if screenshot:
        page.screenshot(path=OUT / screenshot)
    close.click()
    expect(page.locator("#dialog")).not_to_be_visible()


def studio_checks(page):
    page.locator(".tabs [data-panel=budget]").click()
    page.locator(".legend [data-slice='2']").click()
    expect(page.locator(".donut")).to_contain_text("48.4%")
    expect(page.locator(".barRow")).to_have_count(3)
    expect(page.locator(".usage")).to_contain_text("93%")
    page.screenshot(path=OUT / "10-预算分析.png")
    page.locator("#compose [data-act=ideas]").click()
    form = page.locator("#creativeForm")
    form.locator("[name=topic]").fill("校园手机摄影")
    form.locator("[name=audience]").fill("零基础大一新生")
    form.locator("[name=focus]").fill("用手机拍摄校园光影，鼓励同伴互评，不增加预算")
    form.locator("button").click()
    expect(page.locator(".ideas article").first.or_(page.locator("#failure:visible"))).to_be_visible()
    assert not page.locator("#failure").is_visible(), page.locator("#failureMsg").inner_text()
    expect(page.locator(".ideas article")).to_have_count(3)
    chosen = page.locator(".ideas article b").nth(1).inner_text()[2:].strip()
    page.screenshot(path=OUT / "11-创意工坊.png")
    page.locator("[data-idea='1']").click()
    expect(page.locator(".message").last).to_contain_text("已采用")
    expect(page.locator(".overview")).to_contain_text(chosen)
    page.locator("#tips [data-act=staff]").click()
    form = page.locator("#staffForm")
    form.locator("[name=size]").fill("4")
    form.locator("[name=members]").fill("小禾、阿川、可乐、星野")
    form.locator("button").click()
    expect(page.locator("[data-task]")).to_have_count(6)
    task = page.locator("[data-task='0']")
    expect(task).to_contain_text("小禾")
    task.click()
    expect(task).to_have_attribute("aria-pressed", "true")
    page.screenshot(path=OUT / "12-执行分工.png")
    page.reload()
    page.locator(".tabs [data-panel=team]").click()
    expect(task).to_have_attribute("aria-pressed", "true")
    page.locator("#tips [data-act=document]").click()
    expect(page.locator("#creativeForm [name=topic]")).to_have_value("校园手机摄影")
    page.locator("#creativeForm [name=focus]").fill("请给出校园光影的拍摄示例，安排同伴互评")
    page.locator("#creativeForm button").click()
    paper = page.locator(".paper")
    expect(paper.or_(page.locator("#failure:visible"))).to_be_visible()
    assert not page.locator("#failure").is_visible(), page.locator("#failureMsg").inner_text()
    expect(paper).to_be_visible()
    expect(paper.locator("section")).to_have_count(10)
    for term in [chosen, "465", "小禾", "已完成", "零基础大一新生", "周六下午", "45 人", "9 组，每组 5 人", "复盘与跟进"]:
        expect(paper).to_contain_text(term)
    page.screenshot(path=OUT / "13-完整策划书.png")
    pdf = OUT.parent / "校园活动策划书示例.pdf" if LIVE else (
        OUT / "打印检查.pdf" if os.getenv("PLANNER_SCREENSHOT_DIR") else ROOT / "runtime" / "打印检查.pdf")
    pdf.parent.mkdir(exist_ok=True)
    page.pdf(path=pdf, prefer_css_page_size=True, print_background=True)
    assert pdf.stat().st_size > 10000
    expect(page.locator("#printCopy")).to_have_count(0)
    with page.expect_download() as dl:
        page.locator(".paperActions [data-act=export]").click()
    content = dl.value.path().read_text(encoding="utf-8-sig")
    assert all(x in content for x in [chosen, "465", "星野", "已完成", "招募文案", "应急预案"])
    if LIVE:
        session = page.request.get(url + "api/sessions/" + page.evaluate("localStorage.session")).json()
        calls = [h for h in session["history"] if h.get("route") in ("ideas","proposal")]
        assert len(calls) == 2 and all(h.get("model") and h["mode"] == "model" for h in calls)
        record = dict(requests=[{k:h[k] for k in ("model","user","route","elapsed_ms")} for h in calls],
                      choices=calls[0]["concepts"], selected=chosen, cost=session["plan"]["cost"],
                      size=session["studio"]["team"]["size"], done=session["studio"]["team"]["done"])
        (OUT.parent / "创意与分工联调.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print([(h["model"], h["route"], h["elapsed_ms"]) for h in calls], flush=True)
        (OUT.parent / "校园活动策划书示例.md").write_text(content, encoding="utf-8")
    page.locator(".paperActions [data-act=edit]").click()
    edit = page.locator("#editPaper")
    expect(edit.locator("textarea")).to_have_count(9)
    update = "活动后记录到场率、作品提交量和互评完成率，仅在取得许可后展示作品。"
    edit.locator("textarea[name=review]").fill(update)
    page.screenshot(path=OUT / "15-手动校订.png")
    edit.locator("button[type=submit]").click()
    expect(paper).to_contain_text(update)
    expect(paper).to_contain_text("465")
    page.keyboard.press("Escape")
    page.reload()
    page.locator("#tips [data-act=document]").click()
    expect(paper).to_contain_text(update)
    expect(paper).to_contain_text(chosen)
    if not LIVE:
        page.set_viewport_size({"width": 1280, "height": 700})
        close_scrolled_dialog(page, "16-策划书滚到底部.png")
        page.locator("#tips [data-act=document]").click()
        assert page.locator("#dialogbody").evaluate("el => el.scrollTop === 0")
        page.locator(".paperActions [data-act=edit]").click()
        close_scrolled_dialog(page)
        page.set_viewport_size({"width": 390, "height": 700})
        page.locator("#tips [data-act=document]").click()
        close_scrolled_dialog(page, "17-手机策划书底部.png")
        page.set_viewport_size({"width": 1440, "height": 1120})
    else:
        page.keyboard.press("Escape")
    print("Creative and team checks passed", flush=True)


def check_long_session(page):
    state = page.request.post(url + "api/sessions", data={}).json()
    endpoint = url + "api/sessions/" + state["id"] + "/chat"
    for number in range(33):
        text = "周六下午30人分享会，预算500元，标准包" if number == 0 else "查看活动流程"
        result = page.request.post(endpoint, headers={"X-Planner-Delta":"1"},
                                   data={"version": number, "text": text})
        assert result.ok and len(result.json()["history"]) == 1
    page.evaluate("id => localStorage.setItem('session', id)", state["id"])
    page.reload()
    expect(page.locator(".user")).to_have_count(30)
    page.locator("[data-act=earlier]").click()
    expect(page.locator(".user")).to_have_count(33)
    expect(page.locator(".sum")).to_contain_text("400")
    page.locator("#compose [data-act='form']").click()
    expect(page.locator("[name=device]")).to_have_value("无需投影")
    page.locator("[name=budget]").fill("550")
    page.locator("#briefForm button").click()
    expect(page.locator(".user")).to_have_count(34)
    expect(page.locator(".sum")).to_contain_text("400")
    page.reload()
    expect(page.locator(".user")).to_have_count(30)
    expect(page.locator(".user").last).to_contain_text("550")
    for _ in range(51):
        assert page.request.post(url + "api/sessions", data={}).ok
    page.reload()
    expect(page.locator(".user").last).to_contain_text("550")
    active = page.locator("#sessions button.active")
    expect(active).to_have_attribute("data-id", state["id"])
    page.locator("[data-act=more-sessions]").click()
    expect(page.locator("[data-act=more-sessions]")).to_have_count(0)
    expect(page.locator("#sessions [data-id='" + state["id"] + "']")).to_have_count(1)
    print("Session and history pagination, delta update and projector defaults passed", flush=True)


def check(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 960}, device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(6000)
    expect.set_options(timeout=145000 if LIVE else 6000)
    page.goto(url)
    expect(page.locator("#mode")).to_have_text("大模型模式" if LIVE else "本地规则模式")
    page.screenshot(path=OUT / "01-策划工作台.png")
    page.set_viewport_size({"width": 1440, "height": 1120})
    page.locator("[data-example='0']").click()
    expect(page.locator(".sum")).to_contain_text("460")
    if not LIVE:
        page.route("**/chat", lambda route: route.fulfill(status=502, json={"detail":"模拟模型超时"}), times=1)
    page.locator("#input").fill("报名增加到45人，其他不变。")
    page.locator("#input").press("Enter")
    if not LIVE:
        expect(page.locator("#failure")).to_contain_text("模拟模型超时")
        expect(page.locator("#input")).to_have_value("报名增加到45人，其他不变。")
        expect(page.locator(".sum")).to_contain_text("460")
        page.locator("#retry").click()
    expect(page.locator(".sum")).to_contain_text("190")
    page.screenshot(path=OUT / "02-多轮调整.png")
    page.locator(".log>summary").last.click()
    log = page.locator(".log").last
    expect(log).to_contain_text("find_venues")
    expect(log).to_contain_text("calculate_budget")
    expect(log).to_contain_text("compare_packages")
    if LIVE:
        expect(log).to_contain_text("revise_event")
    page.locator(".user").last.evaluate("e=>e.scrollIntoView({block:'start'})")
    page.screenshot(path=OUT / "03-自定义工具.png")
    page.locator("#tips button").first.click()
    expect(page.locator(".sum")).to_contain_text("465")
    page.screenshot(path=OUT / "04-确认基础包.png")
    with page.expect_download() as dl:
        page.locator("#export").click()
    assert "465" in dl.value.path().read_text(encoding="utf-8")
    page.locator("#new").click()
    expect(page.locator("#details")).to_contain_text("0 / 5")
    page.locator("[data-example='1']").click()
    expect(page.locator(".sum")).to_contain_text("190")
    page.locator(".venue").click()
    expect(page.locator(".room")).to_have_count(6)
    page.screenshot(path=OUT / "14-场地库.png")
    page.locator("#kind").select_option("projector")
    page.locator("#seats").fill("40")
    page.locator("#slot").select_option("周六下午")
    expect(page.locator(".room")).to_have_count(2)
    page.locator("[data-room=B]").click()
    expect(page.locator(".sum")).to_contain_text("300")
    page.locator("#sessions button", has_text="分享会").first.click()
    expect(page.locator(".sum")).to_contain_text("465")
    page.reload()
    expect(page.locator(".sum")).to_contain_text("465")
    expect(page.locator(".user")).to_have_count(3)
    page.screenshot(path=OUT / "05-历史会话恢复.png")
    studio_checks(page)
    page.locator("#sidebar [data-act='catalog']").click()
    expect(page.locator("dialog")).to_contain_text("场地与价目表")
    close_scrolled_dialog(page)
    page.locator("#compose [data-act='form']").click()
    page.locator("[name='people']").fill("61")
    page.locator("#briefForm button").click()
    expect(page.locator("#details")).to_contain_text("没有匹配")
    expect(page.locator(".time-option")).to_have_count(2)
    page.screenshot(path=OUT / "09-备选时段.png")
    page.locator("#input").fill("人数改成0人")
    page.locator("#input").press("Enter")
    expect(page.locator("#notice")).to_contain_text("人数")
    page.screenshot(path=OUT / "06-异常输入.png")
    page.locator(".time-option").first.click()
    expect(page.locator(".sum")).to_contain_text("745")
    expect(page.locator(".overview")).to_contain_text("报告厅 F")
    expect(page.locator(".overview")).to_contain_text("周六上午")
    expect(page.locator("#tips [data-act=document]")).to_contain_text("生成策划书")
    print("Desktop checks passed", flush=True)
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    page.locator("[data-act='menu']").click()
    page.locator("#new").click()
    expect(page.locator(".samples")).to_be_visible()
    page.screenshot(path=OUT / "07-手机工作台.png")
    page.locator("[data-example='0']").click()
    expect(page.locator(".message")).to_contain_text("460")
    page.locator("[data-act='plan']").click()
    expect(page.locator(".sum")).to_be_visible()
    page.screenshot(path=OUT / "08-手机方案.png")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    if not LIVE:
        page.set_viewport_size({"width": 1280, "height": 760})
        check_long_session(page)
    assert not errors, errors
    print("Browser checks passed:", OUT)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        env["PLANNER_DB"] = str(Path(tmp) / "browser.sqlite")
        server = subprocess.Popen(
            [ROOT / ".venv/Scripts/python.exe", "run.py", "--no-browser", "--port", str(port)],
            env=env, cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            opener = build_opener(ProxyHandler({}))
            for i in range(100):
                try:
                    with opener.open(url + "api/config", timeout=1):
                        break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("测试服务未启动")
                    time.sleep(.15)
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                try:
                    check(browser)
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=12)
