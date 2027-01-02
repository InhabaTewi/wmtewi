"""R13-09-W01 chapter 15: real Chromium checks of the QQ management Web against the isolated R13-09 Core.

Every step drives the production /tewi/ build through the browser; the Core API is only read to confirm
that a UI action was persisted, and to restore the synthetic policy afterwards. Real QQ outbound stays on
the synthetic contract sink; only synthetic 190000xxxx identities are used.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

import r13_09_w01_real_acceptance as d
from r13_09_w01_lib import Core, secret

WEB = "http://127.0.0.1:25347/tewi/"
CHROMIUM = Path(os.environ["LOCALAPPDATA"]) / "ms-playwright" / "chromium-1243" / "chrome-win64" / "chrome.exe"
SHOTS = d.EVIDENCE / "ch15-screens"
BIND_QQ = "1900008009"


class WebRecorder:
    def __init__(self) -> None:
        self.cases: list[dict] = []
        self.started = d.now_iso()

    def run(self, case_id: str, title: str, page: Page, action) -> None:
        began = time.time()
        try:
            detail = action() or ""
            result, reason = "PASS", str(detail)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded as evidence
            result, reason = "FAIL", f"{type(exc).__name__}: {exc}"[:600]
            traceback.print_exc()
        shot = SHOTS / f"{case_id}.png"
        try:
            page.screenshot(path=str(shot), full_page=False)
        except Exception:  # noqa: BLE001
            shot = None
        self.cases.append({"id": case_id, "title": title, "result": result, "detail": reason,
                           "duration_s": round(time.time() - began, 2), "screenshot": shot.name if shot else None})
        print(case_id, result, title, "|", reason[:160], flush=True)

    def save(self) -> None:
        counts = {key: sum(case["result"] == key for case in self.cases) for key in ("PASS", "FAIL")}
        path = d.EVIDENCE / "ch15-web.json"
        path.write_text(json.dumps({"phase": "ch15-web", "started": self.started, "finished": d.now_iso(),
                                    "browser": "chromium-1243 headless", "web": WEB, "counts": counts,
                                    "cases": self.cases}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("ch15-web", counts, "->", path, flush=True)


def login(page: Page, username: str, password: str) -> None:
    page.goto(WEB)
    page.get_by_label("用户名或邮箱").fill(username)
    page.get_by_label("密码", exact=True).fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page.get_by_role("button", name="退出登录")).to_be_visible(timeout=15000)


def open_qq(page: Page) -> None:
    page.get_by_role("button", name="对话实验室").click()
    page.get_by_role("button", name="QQ 运行配置").click()
    expect(page.get_by_label("QQ 通道状态")).to_be_visible(timeout=15000)


def status_value(page: Page, label: str) -> str:
    return page.get_by_label("QQ 通道状态").locator(f"dt:text-is('{label}') + dd").inner_text()


def safety_checkbox(page: Page, text: str):
    return page.get_by_label("QQ 安全策略").locator("label", has_text=text).locator("input[type=checkbox]")


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    core = Core()
    accounts = d.users()
    original_policy = core.http.get("/admin/dialogue-lab/qq-channel/policy", headers=core.admin).json()
    rec = WebRecorder()

    def policy() -> dict:
        return core.http.get("/admin/dialogue-lab/qq-channel/policy", headers=core.admin).json()

    def group_policy(group_id: str) -> dict:
        rows = core.http.get("/admin/dialogue-lab/qq-channel/groups", headers=core.admin).json()
        return next(row for row in rows if row["group_id"] == group_id)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROMIUM), headless=True)
        try:
            user_page = browser.new_page(viewport={"width": 1280, "height": 900})
            user_page.set_default_timeout(15000)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.set_default_timeout(15000)

            rec.run("W01", "管理员登录", page, lambda: login(page, "r1309-admin", secret("r1309-admin-password")))

            def normal_user_nav():
                login(user_page, accounts["c"]["username"], accounts["c"]["password"])
                assert user_page.get_by_role("button", name="对话实验室").count() == 0
                return "no 对话实验室 nav for user c"
            rec.run("W02", "普通用户无QQ管理入口", user_page, normal_user_nav)

            def normal_user_direct():
                user_page.goto(WEB + "#/dialogue-lab/qq")
                user_page.reload()
                expect(user_page.get_by_role("button", name="退出登录")).to_be_visible()
                assert user_page.get_by_label("QQ 通道状态").count() == 0
                headers = d.web(core, "c")
                status = core.http.get("/admin/dialogue-lab/qq-channel/policy", headers=headers).status_code
                assert status in (401, 403), status
                return f"direct hash shows no QQ panel; admin policy API -> {status}"
            rec.run("W03", "普通用户直达链接与API权限", user_page, normal_user_direct)

            rec.run("W04", "QQ管理入口", page, lambda: open_qq(page))

            def bot_status():
                assert status_value(page, "入站") == "已启用"
                assert status_value(page, "推理").startswith("允许")
                return f"入站={status_value(page, '入站')} 推理={status_value(page, '推理')}"
            rec.run("W05", "机器人状态", page, bot_status)

            def napcat_status():
                napcat = status_value(page, "NapCat")
                assert status_value(page, "真实 QQ 登录") == "否"
                assert page.get_by_role("button", name="启动并显示二维码").is_disabled()
                return f"NapCat={napcat}; 真实QQ登录=否; QR start disabled without authorization"
            rec.run("W06", "NapCat状态", page, napcat_status)

            def sink():
                value = status_value(page, "外发目标")
                assert value == "合成契约捕获（不连接真实 QQ）", value
                return value
            rec.run("W07", "外发目标为合成契约", page, sink)

            def private_config():
                select = page.get_by_label("QQ 安全策略").get_by_label("模型模式")
                expect(select).to_have_value("LOCAL_ONLY")
                text = page.get_by_label("QQ 安全策略").locator("p").first.inner_text()
                assert "LOCAL_ONLY" in text
                return text
            rec.run("W08", "私聊配置(模型模式)", page, private_config)

            def group_config():
                expect(safety_checkbox(page, "启用群聊")).to_be_checked()
                text = page.get_by_label("QQ 安全策略").locator("p").first.inner_text()
                assert "群聊：开启" in text
                return text
            rec.run("W09", "群聊配置", page, group_config)

            def choose(group_id: str):
                page.get_by_label("选择群").select_option(group_id)
                expect(page.get_by_label("群策略编辑")).to_be_visible()

            def independent():
                choose(d.G1)
                first = page.get_by_label("回复模式").input_value()
                choose(d.G2)
                second = page.get_by_label("回复模式").input_value()
                assert (first, second) == ("mention_or_keyword", "mention"), (first, second)
                return f"G1={first} G2={second}"
            rec.run("W10", "群组独立策略", page, independent)

            def allowlist():
                choose(d.G2)
                text = page.get_by_label("群策略编辑").locator(".status-copy").inner_text()
                masked = text.split("当前白名单：")[1].split("·")[0].strip()
                assert masked != "无" and len(masked.split("，")) == 4, text
                assert d.GU[0] not in text, "allowlist must be masked"
                return text
            rec.run("W11", "白名单(脱敏展示)", page, allowlist)

            def save_group(group_id: str, *, mode: str | None = None, cooldown: int | None = None,
                           block: str = "", allow: str = "") -> dict:
                choose(group_id)
                if mode:
                    page.get_by_label("回复模式").select_option(mode)
                if cooldown is not None:
                    page.get_by_label("冷却秒数").fill(str(cooldown))
                page.get_by_label("用户白名单").fill(allow)
                page.get_by_label("用户黑名单").fill(block)
                page.get_by_role("button", name="保存群策略").click()
                expect(page.get_by_text("群策略已保存并写入审计。")).to_be_visible()
                return group_policy(group_id)

            def blocklist():
                saved = save_group(d.G3, block=d.GU[5])
                assert len(saved["user_blocklist_masked"]) == 1, saved
                assert d.GU[5] not in page.get_by_label("群策略编辑").inner_text(), "blocklist must be masked"
                return {k: saved.get(k) for k in ("user_blocklist_masked", "reply_mode", "cooldown_seconds")}
            rec.run("W12", "黑名单", page, blocklist)

            def reply_mode():
                saved = save_group(d.G3, mode="mention", block=d.GU[5])
                assert saved["reply_mode"] == "mention", saved
                restored = save_group(d.G3, mode="mention_or_keyword", block=d.GU[5])
                assert restored["reply_mode"] == "mention_or_keyword"
                return "G3 mention -> restored mention_or_keyword"
            rec.run("W13", "回复模式", page, reply_mode)

            def cooldown():
                saved = save_group(d.G3, cooldown=5, block=d.GU[5])
                assert saved["cooldown_seconds"] == 5, saved
                restored = save_group(d.G3, cooldown=0, block=d.GU[5])
                assert restored["cooldown_seconds"] == 0
                return "G3 cooldown 5 -> restored 0"
            rec.run("W14", "冷却时间", page, cooldown)

            def batch_window():
                box = page.get_by_label("合并窗口毫秒")
                box.fill("1200")
                page.get_by_role("button", name="保存合并参数").click()
                expect(page.get_by_text("消息合并参数已保存。")).to_be_visible()
                assert policy()["batch_window_ms"] == 1200
                box.fill(str(original_policy["batch_window_ms"]))
                page.get_by_role("button", name="保存合并参数").click()
                expect(page.get_by_text("消息合并参数已保存。")).to_be_visible()
                assert policy()["batch_window_ms"] == original_policy["batch_window_ms"]
                return f"1200 -> restored {original_policy['batch_window_ms']}"
            rec.run("W15", "消息合并窗口", page, batch_window)

            def limit(label: str, key: str, value: int):
                def action():
                    field = page.get_by_label("QQ 安全策略").get_by_label(label)
                    field.fill(str(value))
                    page.get_by_role("button", name="保存回复限额").click()
                    expect(page.get_by_text("QQ 安全策略已保存", exact=False)).to_be_visible()
                    assert policy()[key] == value
                    field.fill(str(original_policy[key]))
                    page.get_by_role("button", name="保存回复限额").click()
                    page.wait_for_timeout(800)
                    assert policy()[key] == original_policy[key]
                    return f"{value} -> restored {original_policy[key]}"
                return action
            rec.run("W16", "每分钟限制", page, limit("每分钟回复上限", "per_minute_reply_limit", 29))
            rec.run("W17", "每日限制", page, limit("每日回复上限", "daily_reply_limit", 2999))

            def bind_identity():
                binding = page.get_by_label("QQ 身份绑定")
                if binding.get_by_role("button", name="撤销绑定").count():
                    binding.get_by_role("button", name="撤销绑定").click()
                    expect(binding.get_by_text("未绑定", exact=False)).to_be_visible()
                binding.get_by_role("button", name="创建 10 分钟绑定码").click()
                code = binding.locator("code").inner_text().split()[-1]
                sent = d.post(d.private(BIND_QQ, d.mid(), f"/bind {code}"))
                binding.get_by_role("button", name="确认绑定").click(timeout=20000)
                expect(binding.get_by_text("已绑定", exact=False)).to_be_visible()
                assert BIND_QQ not in binding.inner_text(), "bound QQ must be masked"
                return f"channel ack={sent['body'].get('action')}; {binding.locator('p').first.inner_text()}"
            rec.run("W18", "QQ身份绑定", page, bind_identity)

            def unbind_identity():
                binding = page.get_by_label("QQ 身份绑定")
                binding.get_by_role("button", name="撤销绑定").click()
                expect(binding.get_by_text("未绑定", exact=False)).to_be_visible()
                current = core.http.get("/admin/dialogue-lab/qq-channel/bindings/current", headers=core.admin).json()
                assert not current.get("is_bound"), current
                return binding.locator("p").first.inner_text()
            rec.run("W19", "解除绑定", page, unbind_identity)

            events = page.get_by_label("QQ 消息事件")

            def chat_records():
                page.reload()
                open_qq(page)
                rows = events.locator("p")
                expect(rows.first).to_be_visible()
                deadline = time.monotonic() + 10
                while rows.count() < 5 and time.monotonic() < deadline:
                    page.wait_for_timeout(250)
                assert rows.count() >= 5, rows.count()
                return f"{rows.count()} masked events; first={rows.first.inner_text()[:90]}"
            rec.run("W20", "聊天记录", page, chat_records)

            traces = page.get_by_label("QQ 消息轨迹")

            def trace_filter(decision: str | None, contains: str | None = None):
                def action():
                    page.get_by_label("轨迹筛选").select_option(decision or "")
                    page.wait_for_timeout(1200)
                    items = traces.locator("li")
                    expect(items.first).to_be_visible()
                    texts = [items.nth(index).inner_text() for index in range(min(items.count(), 5))]
                    if decision:
                        assert all(f"· {decision} ·" in text for text in texts), texts
                    if contains:
                        assert any(contains in text for text in texts), texts
                    return f"{items.count()} traces; sample={texts[0][:120]}"
                return action
            rec.run("W21", "事件轨迹", page, trace_filter(None))

            def model_source():
                text = events.inner_text()
                assert "模型 gpu-pool" in text, text[:300]
                return "events show 模型 gpu-pool"
            rec.run("W22", "模型来源", page, model_source)
            rec.run("W23", "忽略原因", page, trace_filter("ignored"))
            rec.run("W24", "失败原因", page, trace_filter("failed"))

            def outbound():
                text = events.inner_text()
                assert " · sent" in text, text[:300]
                assert status_value(page, "外发目标").startswith("合成契约捕获")
                return "events show outbound sent to the synthetic contract sink"
            rec.run("W25", "模拟出站结果", page, outbound)

            stop_box = safety_checkbox(page, "紧急停止")

            def emergency_stop():
                page.get_by_label("轨迹筛选").select_option("")
                # The checkbox is controlled by the saved policy, so it only flips after the PATCH returns.
                stop_box.click()
                expect(stop_box).to_be_checked()
                expect(page.get_by_text("QQ 安全策略已保存", exact=False)).to_be_visible()
                page.get_by_role("button", name="刷新状态").click()
                expect(page.get_by_label("QQ 通道状态").get_by_text("紧急停止中", exact=False)).to_be_visible()
                sent = d.post(d.private(d.QC, d.mid(), "紧急停止期间的合成消息"))
                assert not sent["body"].get("message"), sent["body"]
                return f"推理={status_value(page, '推理')}; channel action={sent['body'].get('action')}"
            rec.run("W26", "紧急停止", page, emergency_stop)

            def stop_persisted():
                page.reload()
                open_qq(page)
                expect(stop_box).to_be_checked()
                assert policy()["emergency_stop"] is True
                return "checked after reload and in Core policy"
            rec.run("W27", "停止状态持久化", page, stop_persisted)

            def reenable():
                stop_box.click()
                expect(stop_box).not_to_be_checked()
                expect(page.get_by_text("QQ 安全策略已保存", exact=False)).to_be_visible()
                page.get_by_role("button", name="刷新状态").click()
                expect(page.get_by_label("QQ 通道状态").locator("dt:text-is('推理') + dd")).to_have_text("允许")
                sent = d.post(d.private(d.QC, d.mid(), "恢复后请回复一句合成问候"))
                assert sent["body"].get("message"), sent["body"]
                return f"reply after re-enable: {sent['body']['message'][:60]}"
            rec.run("W28", "重新启用模拟服务", page, reenable)

            simulation = page.get_by_label("QQ 隔离模拟")

            def simulate(button: str):
                def action():
                    with page.expect_response(lambda r: r.url.endswith("/qq-channel/simulate")) as info:
                        simulation.get_by_role("button", name=button).click()
                    body = info.value.json()
                    status = simulation.get_by_role("status")
                    expect(status).to_contain_text(body["reason"])
                    expect(status).to_contain_text(f"记忆范围 {body['memory_scope']}")
                    if button == "模拟群聊":
                        assert body["memory_scope"] != "qq-private-session", body
                    return {"ui": status.inner_text(), "api": body}
                return action
            rec.run("W29", "合成私聊测试", page, simulate("模拟私聊"))
            rec.run("W30", "合成群聊测试", page, simulate("模拟群聊"))

            def refresh_restore():
                page.goto(WEB + "#/dialogue-lab/qq")
                page.reload()
                expect(page.get_by_label("QQ 通道状态")).to_be_visible()
                return page.url
            rec.run("W31", "刷新恢复", page, refresh_restore)

            def mobile():
                mobile_page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                mobile_page.set_default_timeout(15000)
                try:
                    login(mobile_page, "r1309-admin", secret("r1309-admin-password"))
                    mobile_page.goto(WEB + "#/dialogue-lab/qq")
                    mobile_page.reload()
                    expect(mobile_page.get_by_label("QQ 通道状态")).to_be_visible()
                    overflow = mobile_page.evaluate(
                        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    mobile_page.screenshot(path=str(SHOTS / "W32-mobile.png"), full_page=True)
                    assert overflow <= 1, f"horizontal overflow {overflow}px"
                    return f"390x844 horizontal overflow={overflow}px"
                finally:
                    mobile_page.close()
            rec.run("W32", "移动端基础布局", page, mobile)
        finally:
            browser.close()
            restore = {key: original_policy[key] for key in (
                "emergency_stop", "batch_window_ms", "per_minute_reply_limit", "daily_reply_limit")}
            core.policy(**restore)
            rec.save()


if __name__ == "__main__":
    main()
