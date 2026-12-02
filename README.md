# py-tiny-claw-all

「AI 智能体开发基础」课程第 9 章的两个实验：**飞书集成** 与 **终端模式**。

一个用 Python 从零手写的 Agent 引擎，不依赖任何 Agent 框架，自己实现主循环、工具系统、
Provider 抽象和 Reporter 汇报机制。

---

## 一、两次实验做了什么

| 实验 | 做了什么 | 关键文件 |
|------|----------|----------|
| **实验五 · 飞书集成** | 把引擎干的活汇报到飞书：`FeishuBot` 收消息、`FeishuReporter` 发消息，每条消息开一个线程并加锁 | `internal/feishu/bot.py`<br>`internal/engine/reporter.py`<br>`internal/engine/loop.py` |
| **实验六 · 终端模式** | 换一个汇报员：`TerminalReporter` 把同样的过程打印到终端，引擎一行不改 | `internal/engine/terminal_reporter.py`<br>`cmd/claw/main.py` |

两章的实验报告在 **`实验报告/`** 目录里（`.docx` 和 `.md` 各一份）。

---

## 二、目录结构

```text
py-tiny-claw-all/
├── README.md
├── requirements.txt
├── .gitignore                       # 已忽略 .env / workspace / __pycache__
├── .env.example                     # 密钥模板（复制成 .env 再填）
├── check.bat                        # 双击跑两个离线验证脚本
├── start_bot.bat                    # 双击启动（飞书或终端，看 RUN_MODE）
├── test_feishu.py                   # 实验五 离线验证（37 项，0 token）
├── test_terminal.py                 # 实验六 离线验证（33 项，0 token）
├── cmd/
│   └── claw/main.py                 # 入口：装配引擎 + RUN_MODE 分流
├── internal/
│   ├── engine/
│   │   ├── reporter.py              # 汇报员"岗位说明书"（4 个抽象方法）
│   │   ├── loop.py                  # 主循环：4 个关键时刻通知汇报员
│   │   └── terminal_reporter.py     # 实验六：打印到终端
│   ├── feishu/bot.py                # 实验五：FeishuBot + FeishuReporter + 加锁
│   ├── provider/                    # DeepSeek / 智谱 / Claude
│   ├── schema/message.py            # 内部统一消息格式
│   └── tools/                       # read_file / write_file / edit_file / bash
├── workspace/README.md              # 测试用文件（Agent 读它）
└── 实验报告/
    ├── 实验五-飞书集成实验报告.docx / .md
    ├── 实验六-终端模式实验报告.docx / .md
    └── assets/                      # 报告里的两张飞书聊天截图
```

---

## 三、怎么跑

### 1. 装依赖

```bash
pip install -r requirements.txt
```

> 如果 pip 默认源报 `No matching distribution found`，换官方源：
> `pip install -r requirements.txt -i https://pypi.org/simple`

### 2. 配密钥

把 `.env.example` 复制成 `.env`，填上真实值：

```ini
DEEPSEEK_API_KEY=sk-...
FEISHU_APP_ID=cli_...
FEISHU_APP_SECRET=...
```

`.env` 已在 `.gitignore` 里，不会被提交。`main.py` 启动时自动读取。

- 跑**飞书模式**：三个都要
- 跑**终端模式**：只要 `DEEPSEEK_API_KEY`

### 3. 离线验证（不花钱，1 秒）

```bash
python test_feishu.py      # 实验五：37 项
python test_terminal.py    # 实验六：33 项
```

也可以直接双击 `check.bat`，两个脚本会依次跑完。

### 4. 切换运行模式

打开 `cmd/claw/main.py`，改这一行：

```python
RUN_MODE = "feishu"      # 飞书机器人
# RUN_MODE = "terminal"  # 本地终端对话
```

然后：

```bash
python cmd/claw/main.py
```

或者双击 `start_bot.bat`。

### 5. 飞书模式的前置配置

首次使用需要在 [飞书开放平台](https://open.feishu.cn/) 的开发者后台：

1. 创建**企业自建应用** → 记下 App ID / App Secret
2. **添加应用能力** → 机器人
3. **权限管理** → 开通 `im:message`、`im:message:send_as_bot`、
   `im:message.p2p_msg:readonly`、`im:message.group_at_msg:readonly`
4. 先把程序跑起来（出现 `🚀 ...正在通过长连接接收事件...`），
   再回后台「事件与回调」选**使用长连接接收事件**、添加**接收消息**，
   最后「版本管理与发布」发布版本

> 这里用**长连接**而不是教材里的 Webhook：由本机主动连飞书，
> 不需要公网 IP / ngrok，普通电脑就能跑。

---

## 四、这个引擎长什么样

一条消息的旅程：

```text
用户在飞书发消息 ──> FeishuBot 收消息（取出文字和 chat_id）──开新线程──> 引擎干活
                                                                         │
同一个聊天窗口看到过程 <── FeishuReporter 按 chat_id 发回 <── 关键时刻通知 on_xxx
```

终端模式只把"出口"换掉：

```text
                 ┌──> FeishuReporter   ──send_msg──> 飞书聊天窗口
引擎（一行不改）──┤
                 └──> TerminalReporter ──print─────> 终端
```

引擎 `loop.py` 里没有任何 `print`，也没有一行飞书代码 —— 它只在 4 个时刻调用
`reporter.on_thinking()` / `on_message()` / `on_tool_call()` / `on_tool_result()`。
发到哪里，由传进来的汇报员决定。
