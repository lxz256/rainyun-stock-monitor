# 雨云洛杉矶一区 VPS 监控与自动下单脚本

之前用的机场不太稳，一直想换一个来着。这几天听某大佬说，他用雨云美国洛杉矶 VPS 搭建代理（没专门买住宅 IP），Claude Code 已经稳定用了半年多，遂着手更换。

既然仅用来做代理，当然越便宜越好。查了下他家最便宜的是`美国洛杉矶一区 + Xeon® E5v2 + 1C1G + 普通 IP` 合 **21 元/月**，年付 **7 折**，加上消费返利，算下来合计**不到 13 元/月**——13 块就能拥有一个固定 IP 的稳定代理，比自己买机场划算多了。。。

但有个问题，他家洛杉矶一区总缺货，所以让 AI 写了个自动监控下单脚本，刷了一天多就买到了 O(∩_∩)O

> 有同样需求的小伙伴可以通过我的推广链接注册（我有推广积分，你有**首月 5 折**优惠）：
>
> 👉 [**`https://www.rainyun.com/MTMxMDQyNg==_`**](<https://www.rainyun.com/MTMxMDQyNg==_>)

---

## 使用指南

### 1. 安装依赖（需 Python 3.10+）

```bash
pip install -r requirements.txt
```

> Windows 默认直接调用系统自带的 Edge，无需额外下载浏览器。
>
> 如果是 macOS / Linux 或想用 Playwright 自带 Chromium，把 `monitor.py` 里的 `BROWSER_CHANNEL` 改为 `None` 后执行一次 `python -m playwright install chromium`。

### 2. 直接运行

```bash
python monitor.py
```

- 首次运行会在弹出的浏览器停在登录页，**手动登录一次雨云账号**即可，后续自动记住登录态。
- 默认每 1~2 分钟自动刷新一次洛杉矶一区 `E5v2` 入门版库存；检测到有货后会**声音提醒 + 自动点击「立即购买」或「充值并购买」**，并保留浏览器窗口等你扫码支付。

### 3. 可选修改（不改也能直接跑）

打开 [monitor.py](monitor.py) 顶部即可按需调整：

- `TARGET_CPUS`：默认 `["E5v2"]`（最便宜），也可改成 `["E5v2", "E5v4", "EPYC"]` 同时蹲多款。
- `AUTO_BUY`：默认 `True`；如果只想监控提醒不想自动点击下单，改为 `False`。
- `WEBHOOK_URL`：可选填钉钉 / 企业微信机器人 Webhook 地址，有货时顺带发消息提醒。

