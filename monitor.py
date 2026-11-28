"""
雨云 (Rainyun) 洛杉矶一区 VPS 库存监控与自动下单脚本

默认监控：海外 -> 美国洛杉矶 -> 联通大宽带1区 (CU4837) -> Xeon E5v2 入门版
首次运行在弹出的浏览器中手动登录一次，之后自动保存登录态并持续刷新库存。
"""

import asyncio
import json
import random
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from playwright.async_api import Locator, Page, async_playwright

try:
    import winsound
except ImportError:
    winsound = None

# ============ 基础配置（默认即可直接运行，按需修改） ============
TARGET_CPUS = ["E5v2"]           # 目标 CPU，最便宜为 "E5v2"，也可加 "E5v4"、"EPYC"
BROWSER_CHANNEL: str | None = "msedge"  # Windows 用自带 Edge；Chrome 填 "chrome"；自带 Chromium 填 None
INTERVAL_RANGE = (60, 120)       # 随机刷新间隔（秒）
AUTO_BUY = True                  # 有货自动点击「立即购买」->「充值并购买」（仅提醒请改为 False）
WEBHOOK_URL = ""                 # 可选：钉钉 / 企微机器人 Webhook 地址，留空则仅控制台与声音提醒
# ================================================================

URL = "https://app.rainyun.com/apps/rcs/buy"
USER_DATA_DIR = Path(__file__).resolve().parent / "user_data"
TARGET_PLAN = "入门版"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def center_click(locator: Locator) -> None:
    """平滑滚动居中后点击，失败时回退为原生 JS 点击"""
    try:
        await locator.evaluate("el => el.scrollIntoView({ behavior: 'smooth', block: 'center' })")
        await asyncio.sleep(0.2)
        try:
            await locator.click(timeout=1500)
        except Exception:
            await locator.evaluate(
                "el => (el.querySelector('h4') || el.querySelector('.card-body') || el).click()"
            )
        await asyncio.sleep(0.5)
    except Exception:
        pass


async def ensure_login(page: Page) -> None:
    """若处于登录页则等待用户在浏览器中手动完成登录"""
    for _ in range(3):
        if "login" in page.url or "auth" in page.url:
            break
        await asyncio.sleep(0.5)

    if "login" in page.url or "auth" in page.url:
        print("\n" + "=" * 56)
        print("⚠️  请在弹出的浏览器窗口中登录雨云账号")
        print("👉 登录成功后脚本会自动继续，并在本地保存登录态")
        print("=" * 56 + "\n")
        while "login" in page.url or "auth" in page.url:
            await asyncio.sleep(1.5)
        print("✅ 登录成功，正在进入购买页面...")
        await page.goto(URL, wait_until="networkidle", timeout=30000)

    try:
        await page.wait_for_selector(".content-body, button.check-btn", timeout=20000)
    except Exception:
        pass


async def lock_la_zone1(page: Page) -> bool:
    """锁定：海外 -> 美国洛杉矶 -> 联通大宽带1区 (CU4837)"""
    try:
        await page.wait_for_selector("button.check-btn", timeout=20000)
        await asyncio.sleep(0.5)

        # 1. 选海外
        overseas = page.locator("button.check-btn").filter(has_text="海外").first
        if not await overseas.is_visible():
            return False
        if "active" not in (await overseas.get_attribute("class") or ""):
            await center_click(overseas)
            await asyncio.sleep(0.5)

        # 2. 选美国洛杉矶
        la_card = page.locator("div.check-card").filter(
            has=page.locator("h4.region-card-title", has_text="美国洛杉矶")
        ).first
        if not await la_card.is_visible():
            la_card = page.locator("div.check-card[id*='us-la']").first
        await la_card.wait_for(state="visible", timeout=10000)

        if "active" not in (await la_card.get_attribute("class") or ""):
            la_title = la_card.locator("h4.region-card-title, .appcard-textarea").first
            await center_click(la_title if await la_title.is_visible() else la_card)
            await asyncio.sleep(0.5)

        # 3. 切换到一区 (CU4837)
        la_text = await la_card.inner_text()
        is_zone1 = any(k in la_text for k in ("一区", "CU4837", "美国一区")) and not any(
            k in la_text for k in ("二区", "CMI", "9929")
        )
        if not is_zone1:
            await la_card.locator(".vs__dropdown-toggle, svg.feather-chevron-down").last.click()
            await asyncio.sleep(0.4)

            option = page.locator("li[role='option'], .vs__dropdown-option, .dropdown-item").filter(
                has_text="CU4837"
            ).first
            if not await option.is_visible():
                option = page.locator("li[role='option'], .vs__dropdown-option, .dropdown-item").filter(
                    has_text="一区"
                ).first
            if await option.is_visible():
                await option.evaluate(
                    """el => {
                        for (const evt of ['mousedown', 'mouseup', 'click']) {
                            el.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true }));
                        }
                    }"""
                )
                await asyncio.sleep(0.5)

        # 4. 校验确已落在一区（防二区误报）
        la_text_after = await la_card.inner_text()
        if any(k in la_text_after for k in ("二区", "CMI", "9929")):
            print("  ⚠️ 仍处于洛杉矶二区，本轮重试锁定...")
            return False
        if await page.locator("div.check-card").filter(has_text="E5").count() == 0:
            print("  ⚠️ 未检测到一区 E5 处理器，本轮重试锁定...")
            return False

        return True
    except Exception as e:
        print(f"  ❌ 锁定区域异常: {e}")
        return False


async def check_cpu_stock(page: Page, cpu_kw: str) -> tuple[bool, str]:
    """切换指定 CPU 并检测入门版库存"""
    try:
        cpu_card = page.locator("div.check-card").filter(
            has=page.locator("h4.machine-card-title", has_text=cpu_kw)
        ).first
        if not await cpu_card.is_visible():
            cpu_card = page.locator("div.check-card").filter(has_text=cpu_kw).first
        if not await cpu_card.is_visible():
            return False, f"{cpu_kw:<6} | 未找到该 CPU 卡片"

        if "active" not in (await cpu_card.get_attribute("class") or ""):
            await center_click(cpu_card)

        plan_title = page.locator("h4.plan-card-title, h4").filter(has_text=TARGET_PLAN).first
        if not await plan_title.is_visible():
            return False, f"{cpu_kw:<6} | 套餐数据加载中..."

        plan_card = page.locator("div.check-card").filter(has=plan_title).first
        await plan_card.evaluate("el => el.scrollIntoView({ behavior: 'smooth', block: 'center' })")
        text = await plan_card.inner_text()

        price = next((line.strip() for line in text.splitlines() if "¥" in line or "￥" in line), "价格待查")
        sold_out = (await plan_card.locator(".none-stock").count() > 0) or any(
            k in text for k in ("已售空", "售罄", "缺货", "SOLD")
        )
        if sold_out:
            return False, f"{cpu_kw:<6} | {TARGET_PLAN} ({price}): [已售空]"

        if "¥" in text or "￥" in text:
            if AUTO_BUY and "active" not in (await plan_card.get_attribute("class") or ""):
                await plan_card.click()
            return True, f"{cpu_kw:<6} | {TARGET_PLAN} ({price}): 【🔥 有现货！】"

        return False, f"{cpu_kw:<6} | {TARGET_PLAN}: 状态待确认"
    except Exception as e:
        return False, f"{cpu_kw:<6} | 检测异常: {e}"


async def auto_buy(page: Page) -> bool:
    """自动点击「立即购买」与弹窗中的「充值并购买」"""
    print("\n🛒 检测到现货，正在自动下单...")
    try:
        buy_btn = page.locator("button.purchase-submit, button.btn-success").filter(has_text="立即购买").first
        if not await buy_btn.is_visible():
            buy_btn = page.locator("button:has-text('立即购买')").first
        await buy_btn.wait_for(state="visible", timeout=6000)
        await buy_btn.evaluate("el => el.scrollIntoView({ behavior: 'smooth', block: 'center' })")
        await buy_btn.click()
        await asyncio.sleep(1.0)

        recharge_btn = page.locator("button.btn-success, button").filter(has_text="充值并购买").first
        try:
            await recharge_btn.wait_for(state="visible", timeout=8000)
            await recharge_btn.click()
            await asyncio.sleep(1.5)
            print("  ✅ 已点击「充值并购买」，请在浏览器中扫码支付！")
        except Exception:
            print("  ℹ️ 未弹出充值确认窗（可能余额充足已直接下单）")
        return True
    except Exception as e:
        print(f"  ❌ 自动下单异常: {e}")
        return False


def notify(items: list[str], bought: bool) -> None:
    """控制台提醒 + 跨平台声音提醒 + 可选 Webhook 推送"""
    action = "已自动点击下单，请前往浏览器确认/扫码支付！" if bought else "请立即前往浏览器下单！"
    print("\n" + "🔥" * 28)
    print("🚨 雨云洛杉矶一区检测到现货！")
    for item in items:
        print(f"  👉 {item}")
    print(f"  {action}")
    print(f"🔗 {URL}")
    print("🔥" * 28 + "\n")

    if WEBHOOK_URL:
        content = (
            f"🚨【雨云洛杉矶一区到货提醒】\n"
            f"规格：\n" + "\n".join(f"• {x}" for x in items) + "\n"
            f"状态：{action}\n"
            f"时间：{now_str()}\n"
            f"链接：{URL}"
        )
        payload = json.dumps(
            {"msgtype": "text", "text": {"content": content}, "title": "雨云到货提醒", "content": content},
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            WEBHOOK_URL, data=payload, headers={"Content-Type": "application/json; charset=utf-8"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                print(f"✅ Webhook 通知已发送 (HTTP {resp.status})")
        except Exception as e:
            print(f"⚠️ Webhook 发送失败: {e}")

    for _ in range(5):
        if winsound is not None:
            try:
                winsound.Beep(1200, 400)
                continue
            except Exception:
                try:
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                except Exception:
                    pass
        else:
            print("\a", end="", flush=True)
        time.sleep(0.4)


async def run() -> None:
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 56)
    print("  雨云洛杉矶一区 VPS 库存监控")
    print(f"  监控 CPU: {' / '.join(TARGET_CPUS)} | 套餐: {TARGET_PLAN}")
    print(f"  刷新间隔: {INTERVAL_RANGE[0]}-{INTERVAL_RANGE[1]} 秒 | 自动下单: {'开启' if AUTO_BUY else '关闭'}")
    print("=" * 56)

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            channel=BROWSER_CHANNEL,
            headless=False,
            ignore_default_args=["--enable-automation"],
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--disk-cache-size=33554432",
                "--disable-application-cache",
                "--disable-breakpad",
                "--disable-component-update",
            ],
            viewport={"width": 1400, "height": 900},
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(URL, wait_until="networkidle", timeout=30000)
            await ensure_login(page)

            print("🚀 开始库存巡检（按 Ctrl+C 退出）...\n")
            round_num = 0
            while True:
                round_num += 1
                if not await lock_la_zone1(page):
                    await asyncio.sleep(5)
                    continue

                print(f"--- [{now_str()}] 第 {round_num:03d} 轮检测 ---")
                available: list[str] = []
                for cpu in TARGET_CPUS:
                    in_stock, desc = await check_cpu_stock(page, cpu)
                    print(f"  • {desc}")
                    if in_stock:
                        available.append(desc)
                        if AUTO_BUY:
                            break
                    await asyncio.sleep(0.3)

                if available:
                    bought = await auto_buy(page) if AUTO_BUY else False
                    notify(available, bought)
                    print("🛑 已停止监控并保留浏览器窗口，关闭窗口后程序退出。")
                    while context.pages and not context.pages[0].is_closed():
                        await asyncio.sleep(2)
                    break

                wait_s = random.randint(*INTERVAL_RANGE)
                print(f"⏳ 等待 {wait_s} 秒后刷新...\n")
                await asyncio.sleep(wait_s)

                try:
                    await page.reload(wait_until="networkidle", timeout=30000)
                    await ensure_login(page)
                except Exception as e:
                    print(f"  ⚠️ 刷新异常，稍后重试: {e}")
                    await asyncio.sleep(3)
        finally:
            await context.close()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("\n👋 已退出监控。")
        sys.exit(0)
