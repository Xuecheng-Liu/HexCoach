# HexCoach · 美服海克斯大乱斗（ARAM: Mayhem）全自动战术助手

[English](./README.md) | **简体中文**

专为 **海克斯大乱斗（ARAM: Mayhem）** 定制的本地全自动选牌、单卡重随（Reroll）与阵容克制决策工具，支持 **单显示器（零切屏语音播报 / 手机平板副屏）** 与 **双显示器** 两种用法。原生兼容 **美服海外简中（`zh_MY`）、繁中（`zh_TW`）、国服简中（`zh_CN`）与英文（`en_US`）** 客户端。

📖 **详细图文操作说明与常见问题请查阅：[使用指南.md](./使用指南.md)**｜**单屏透明 Overlay 方案规划：[docs/overlay-plan.md](./docs/overlay-plan.md)**

## 核心特性

1. **单屏 / 双屏全自动 + 语音播报（零切屏、零干扰）**：
   - 游戏设为 **无边框（Borderless）** 安心对局（纯只读截图 + 官方本地接口，零注入、零内存读取、不掉帧）。
   - **双屏用法**：副屏实时展示评级与克制面板，耳机同步语音播报。
   - **单屏用法**：激活语音后把浏览器留在后台（不要关闭），选海克斯时**无需切屏**，直接听耳机指令锁卡/刷牌；也可通过 `--host 0.0.0.0 --no-browser` 启动，在同一 Wi-Fi 下用手机或平板打开网页查看胜率面板。
2. **自动同步双方 10 人阵容 & 选人替补席推荐**：
   - 选人阶段通过本地 LCU 接口读取当前阵容与替补席（Bench），按单英雄胜率 + 阵容缺口（补前排 / 补 AD·AP 平衡）自动排序。
   - 对局中通过 Riot 官方本地只读接口 `127.0.0.1:2999` 自动同步我方 5 人与敌方 5 人英雄，实时生成克制诊断标签。
3. **四语种低负载 OCR + 被动光标选牌记忆**：
   - 单线程 `RapidOCR` + 缩略图差分检测（画面静止时几乎 0 开销），同时识别 `zh_MY` / `zh_TW` / `zh_CN` / `en_US` 海克斯卡名，自动过滤属性碎片。
   - 选牌弹窗关闭时，根据关闭前光标实际停留/点击的卡槽自动记录本局已拿海克斯，并在后续轮次计算体系协同加分与机制冲突扣分（如《返璞归真》封印大招预警）。
4. **海克斯大乱斗专属单槽重随期望（Per-Slot Reroll EV）引擎**：
   - 针对本模式“每轮每槽独立 1 次免费刷新、不跨轮保留”的规则，精确计算保底留卡 + 其余槽免费冲上限的联合超越概率与最后一刷净期望（`+EV`），直接给出 `天花板神卡 · 直接锁`、`保底锁住 · 先别刷`、`免费刷这张冲上限`、`搏最后一刷 (+EV)` 等明确指令。
5. **全自动增量热更新 + 美服大版本首日衔接**：
   - 启动时秒加载本地缓存，后台异步通过 4KB `SHA-256` 清单与 HTTP `ETag` 增量检查更新；长驻期间**仅在非对局闲时**每 6 小时自动巡检并原子热替换。
   - 遇到美服比统计库早更新 1~2 天的大版本首日，自动拉取 CommunityDragon 最新四语种海克斯译名保障新卡 OCR 正常识别，并加密至每 1 小时追更统计库；副屏右上角亦提供 **`🔄 检查更新`** 一键刷新按钮。
6. **本地 RTX 4070 VTuber 语音播报（IndexTTS-2.5 + GPT-SoVITS v2Pro 双引擎离线语音包）**：
   - 预置 **`🌸 东雪莲`（GPT-SoVITS v2Pro 微调权重）、`🐱 永雏塔菲`、`🦈 七海Nana7mi`、`🩶 灰泽满`、`🎀 阿梓`、`🍵 奶绿`** 6 位主播参考干声与专属人设台词，支持实时语速调节（`0.85x–1.1x`），也可将任意 5~10 秒干声放入 `voices/custom/` 自动添加自定义角色。
   - 打游戏期间直接毫秒级拼接本地预生成的 `.wav` 片段，**0% 显存占用、0 延迟**；副屏一键生成全量离线语音包（支持断点续传），可选开启「缺词现合」（120 秒空闲自动卸载释放显存）。
   - 预合成语音包与离线数据缓存可直接从 [GitHub Releases](https://github.com/Xuecheng-Liu/HexCoach/releases) 下载并解压到仓库根目录即用。

## 一键启动

1. 将游戏内视频模式设为 **无边框（Borderless）**。
2. *（可选）* 从 [GitHub Releases](https://github.com/Xuecheng-Liu/HexCoach/releases) 下载预生成的语音包与离线数据，解压到仓库根目录（**0 显存占用，无需独立显卡或安装本地 TTS 模型**即可播放 VTuber 语音）：
   ```powershell
   Expand-Archive .\hexcoach-voice-packs.zip -DestinationPath . -Force
   Expand-Archive .\hexcoach-data-cache.zip -DestinationPath . -Force
   ```
3. 双击运行 **`start.bat`**（或在终端执行 `.\.venv\Scripts\python.exe -m hextool`）。
4. 打开 `http://127.0.0.1:8765`，点击一次右上角 **`🔊 试听/激活语音`** 即可开始游戏：
   - **双屏用户**：将网页拖到副屏查看实时面板。
   - **单屏用户**：将网页留在后台（别关掉），直接听耳机播报操作，全程无需切屏。

数据日常会自动在后台增量热更新，常用命令行参数：

```powershell
.\.venv\Scripts\python.exe -m hextool --host 0.0.0.0 --no-browser  # 允许同一局域网下的手机/平板作为副屏访问
.\.venv\Scripts\python.exe -m hextool --sync-only                  # 极速增量检查更新后退出
.\.venv\Scripts\python.exe -m hextool --sync                       # 强制全量重下并启动
```

## 数据来源与致谢

- 海克斯大乱斗对局胜率与核心三件套统计数据：[czgreat/aramhex-data](https://github.com/czgreat/aramhex-data)（CC BY-NC 4.0，仅供个人非商业使用）
- 多语种海克斯 ID 映射参考：[czgreat/aramhex](https://github.com/czgreat/aramhex)（MIT）
- 英雄基础属性、定位与 CDN 头像图标：Riot Data Dragon & CommunityDragon

## 开源协议

- 本项目源代码采用 **[MIT License](./LICENSE)** 开源。
- 运行时自动拉取的统计数据来自 [czgreat/aramhex-data](https://github.com/czgreat/aramhex-data)，遵循其 **CC BY-NC 4.0** 协议（仅供个人非商业使用）。
- 可选的本地 TTS 引擎、模型权重与第三方参考干声各自遵循其原始许可与版权归属，仅限个人学习与非商业娱乐使用。
