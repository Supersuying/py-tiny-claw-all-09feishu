# py-tiny-claw 项目说明

> 这是第 9 章实验的工作区示例文件。Agent 会读取它，然后告诉你里面写了什么。

## 这是什么

py-tiny-claw 是一个用 Python 从零手写的 Agent 引擎，不依赖任何 Agent 框架。
它自己实现了四件事：

1. **主循环**：想 → 调工具 → 看结果 → 再想，直到模型不再请求工具；
2. **工具系统**：`read_file`、`write_file`、`edit_file`、`bash` 四个原语工具；
3. **Provider 抽象**：把 DeepSeek / 智谱 / Claude 的协议差异挡在接口后面；
4. **Reporter 汇报**：引擎只管干活，干活的过程交给"汇报员"决定发到哪里。

## 第 9 章加进来的部分

| 文件 | 作用 |
|------|------|
| `internal/engine/reporter.py` | 汇报员"岗位说明书"，规定 4 个方法 |
| `internal/engine/loop.py` | 在 4 个关键时刻通知汇报员 |
| `internal/feishu/bot.py` | `FeishuBot` 负责收，`FeishuReporter` 负责发 |
| `internal/engine/terminal_reporter.py` | 另一个汇报员：打印到终端 |
| `test_feishu.py` | 离线验证脚本，不花一个 token |

## 一条消息的旅程

用户发消息 → `FeishuBot` 取出文字和 `chat_id` → 开新线程 → 引擎干活 →
每到关键时刻调用 `FeishuReporter.on_xxx` → 消息回到同一个聊天窗口。

## 版本

第 9 章 · 飞书集成版，对应 `py-tiny-claw-all-09feishu`。
