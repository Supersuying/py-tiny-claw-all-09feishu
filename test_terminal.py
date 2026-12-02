# test_terminal.py
# 第 9 章 终端模式：离线验证脚本
#
# 作用：在没有网络、没有 DEEPSEEK_API_KEY 的情况下，把终端模式这部分逻辑验证一遍：
#      TerminalReporter 的 4 个方法输出成什么样、run_terminal 的对话循环对不对
#      （空输入跳过、exit 退出、引擎出错不中断）。
#      —— 不调用大模型，不消耗 1 个 token。
#
# 运行方式（在 py-tiny-claw 目录下）：
#     python test_terminal.py
import builtins
import importlib.util
import io
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from internal.engine.reporter import Reporter
from internal.engine.terminal_reporter import TerminalReporter, new_terminal_reporter
from cmd.claw.main import run_terminal


class Checker:
    def __init__(self):
        self.passed = 0
        self.failed = []
        self.groups = 0
        self.warnings = []

    def section(self, title):
        print(f"\n【{title}】")

    def note(self, ok, desc, hint=""):
        if ok:
            print(f"  ✅ {desc}　—— 已有")
        else:
            self.warnings.append(desc)
            print(f"  ⚠️ 未配置：{desc}")
            if hint:
                print(f"          → {hint}")

    def group(self, title):
        self.groups += 1
        print(f"\n【第 {self.groups} 组】{title}")

    def check(self, ok, desc, detail=""):
        if ok:
            self.passed += 1
            print(f"  ✅ {desc}")
        else:
            self.failed.append(desc)
            print(f"  ❌ {desc}" + (f"\n       实际: {detail}" if detail else ""))

    def equal(self, actual, expected, desc):
        self.check(actual == expected, desc, f"{actual!r} != {expected!r}")

    def contains(self, haystack, needle, desc):
        self.check(needle in haystack, desc, f"输出里找不到 {needle!r}")


C = Checker()


def capture(fn, *args, **kwargs):
    """把函数里的 print 收起来，返回它打印的内容。"""
    buf = io.StringIO()
    with redirect_stdout(buf):
        fn(*args, **kwargs)
    return buf.getvalue()


# ============================================================
# 第 0 组（不编号）：环境自检
# ============================================================
C.section("环境自检 —— 终端模式只需要 DEEPSEEK_API_KEY")

C.note(sys.version_info >= (3, 10),
       f"Python 版本 {sys.version.split()[0]}（要求 ≥ 3.10）",
       "去 python.org 装 3.10 以上版本")
C.note(importlib.util.find_spec("openai") is not None,
       "openai 库（调用 DeepSeek 要用）",
       "pip install openai -i https://pypi.org/simple")

env_file = PROJECT_ROOT / ".env"
dotenv = {}
if env_file.exists():
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        dotenv[k.strip()] = v.strip().strip('"').strip("'")

_val = os.getenv("DEEPSEEK_API_KEY") or dotenv.get("DEEPSEEK_API_KEY", "")
C.note(bool(_val) and "你的" not in _val,
       "DEEPSEEK_API_KEY（终端模式只需要这一个）",
       "在 .env 里填 DEEPSEEK_API_KEY=真实值" if not _val
       else ".env 里还是示例值，换成真的")

C.note((PROJECT_ROOT / "workspace" / "README.md").exists(),
       "workspace/README.md（要问的问题就是读它）",
       "在 workspace/ 下放一个 README.md")

_main = (PROJECT_ROOT / "cmd" / "claw" / "main.py").read_text(encoding="utf-8")
_mode = "terminal" if re.search(r'^RUN_MODE\s*=\s*"terminal"', _main, re.M) else "feishu"
print(f"  ℹ️ 当前 RUN_MODE = \"{_mode}\"（终端模式需要 \"terminal\"）")


# ============================================================
# 第 1 组：TerminalReporter 是不是合格的汇报员
# ============================================================
C.group("TerminalReporter 是否实现了 Reporter 的 4 个方法（任务一）")
C.check(Reporter in TerminalReporter.__mro__, "TerminalReporter 继承自 Reporter")
C.equal(TerminalReporter.__abstractmethods__, frozenset(),
        "4 个方法全部实现，能直接实例化")
C.check(isinstance(new_terminal_reporter(), TerminalReporter),
        "new_terminal_reporter() 返回 TerminalReporter 实例")


# ============================================================
# 第 2 组：on_thinking
# ============================================================
C.group("on_thinking：慢思考提示")
out = capture(new_terminal_reporter().on_thinking)
C.contains(out, "思考中", "打印了「思考中」")
C.check(out.strip() != "", "有实际输出")


# ============================================================
# 第 3 组：on_tool_call —— 工具名、参数转义、150 字截断
# ============================================================
C.group("on_tool_call：工具名 + 参数（转义换行、超长截断）")
rep = new_terminal_reporter()

out = capture(rep.on_tool_call, "read_file", '{"path": "README.md"}')
C.contains(out, "[🛠️ 调用工具] read_file", "打印了工具名")
C.contains(out, '参数: {"path": "README.md"}', "打印了参数（前面 4 个空格）")

# 换行符要转义成一行，否则终端里会被撑成好几行
out = capture(rep.on_tool_call, "write_file", '{"content": "第一行\n第二行"}')
C.check("第一行\\n第二行" in out, "参数里的换行符被转义成 \\n（保持一行）",
        f"实际输出: {out!r}")

# 超长参数只留前 150 个字符
long_args = '{"content": "' + "a" * 400 + '"}'
out = capture(rep.on_tool_call, "write_file", long_args)
shown = out.split("参数: ", 1)[1].strip()
C.equal(len(shown), 150 + len("... (已截断)"), "超过 150 字时截断")
C.check(shown.endswith("... (已截断)"), "截断后带 '... (已截断)' 标记")

# 刚好不超过 150 字时不截断
short_args = '{"content": "' + "a" * 100 + '"}'
out = capture(rep.on_tool_call, "write_file", short_args)
C.check("已截断" not in out, "不超过 150 字时不截断")


# ============================================================
# 第 4 组：on_tool_result
# ============================================================
C.group("on_tool_result：成功只报一句，失败带错误内容")
out = capture(rep.on_tool_result, "read_file", "很长的文件内容……", False)
C.contains(out, "[✅ 执行成功] read_file", "成功时打印「执行成功」")
C.check("很长的文件内容" not in out, "成功时不打印完整输出（防刷屏）")

out = capture(rep.on_tool_result, "bash", "command not found", True)
C.contains(out, "[❌ 执行失败] bash", "失败时打印「执行失败」")
C.contains(out, "错误: command not found", "失败时把错误内容也打印出来")

out = capture(rep.on_tool_result, "bash", "", True)
C.contains(out, "[❌ 执行失败] bash", "result 为空时仍打印工具名")
C.check("错误:" not in out, "result 为空时不打印空的『错误:』")


# ============================================================
# 第 5 组：on_message
# ============================================================
C.group("on_message：空内容不打印，非空原样打印")
out = capture(rep.on_message, "")
C.equal(out, "", "content 为空字符串时一个字都不打印")

out = capture(rep.on_message, "README.md 里是一份项目说明。")
C.contains(out, "🤖 Agent 回复:", "打印了「Agent 回复」标题")
C.contains(out, "README.md 里是一份项目说明。", "回答内容原样打印")


# ============================================================
# 第 6 组：run_terminal 的对话循环
# ============================================================
C.group("run_terminal：空输入跳过、exit 退出、同一个引擎换个汇报员（任务二）")


class FakeEngine:
    """假引擎：不调模型，只记录"被谁用什么问题调用了"。"""

    def __init__(self, boom_on=None):
        self.prompts = []
        self.reporters = []
        self.boom_on = boom_on or set()

    def run(self, prompt, reporter):
        self.prompts.append(prompt)
        self.reporters.append(reporter)
        if len(self.prompts) in self.boom_on:
            raise RuntimeError("模拟模型 API 调用失败")
        reporter.on_tool_call("read_file", '{"path": "README.md"}')
        reporter.on_tool_result("read_file", "内容", False)
        reporter.on_message("README.md 里写的是项目说明。")


def feed_inputs(lines):
    """把一行行输入伪装成用户敲键盘。"""
    it = iter(lines)
    builtins.input = lambda prompt="": next(it)


_origin_input = builtins.input
try:
    eng = FakeEngine()
    feed_inputs(["帮我看一下 README.md", "", "exit"])
    out = capture(run_terminal, eng)

    C.equal(eng.prompts, ["帮我看一下 README.md"],
            "空输入被跳过，只把真问题交给了引擎")
    C.contains(out, "💻 终端模式已启动", "启动时打印了提示")
    C.contains(out, "[🛠️ 调用工具] read_file", "过程由 TerminalReporter 打印到终端")
    C.contains(out, "🤖 Agent 回复:", "最终回答打印出来了")
    C.check(isinstance(eng.reporters[0], TerminalReporter),
            "交给引擎的汇报员是 TerminalReporter")

    # quit 也能退出
    eng2 = FakeEngine()
    feed_inputs(["退出测试", "quit"])
    capture(run_terminal, eng2)
    C.equal(eng2.prompts, ["退出测试"], "输入 quit 同样能退出循环")

    # 引擎出错：打印错误但继续问下一个问题
    eng3 = FakeEngine(boom_on={1})
    feed_inputs(["第一条", "第二条", "exit"])
    out3 = capture(run_terminal, eng3)
    C.contains(out3, "❌ Agent 运行崩溃", "引擎出错时打印错误提示")
    C.equal(eng3.prompts, ["第一条", "第二条"],
            "第一句出错后没有退出，第二句照常执行")

    # Ctrl+D / EOF 也要能退出，不能抛异常
    def _raise_eof(prompt=""):
        raise EOFError

    builtins.input = _raise_eof
    try:
        capture(run_terminal, FakeEngine())
        C.check(True, "捕获 EOFError（Ctrl+D）后正常退出，不抛异常")
    except Exception as e:                                # noqa: BLE001
        C.check(False, "捕获 EOFError（Ctrl+D）后正常退出，不抛异常", str(e))
finally:
    builtins.input = _origin_input


# ============================================================
# 第 7 组：RUN_MODE 切换
# ============================================================
C.group("RUN_MODE：两种模式只差一个字符串（任务二 ①②③）")
C.check(re.search(r'^RUN_MODE\s*=\s*"(feishu|terminal)"', _main, re.M) is not None,
        "main.py 里有 RUN_MODE 这一行")
C.check('if RUN_MODE == "terminal":' in _main,
        "main() 里按 RUN_MODE 分派到 run_terminal")
C.check("from internal.engine.terminal_reporter import new_terminal_reporter" in _main,
        "main.py 开头导入了 new_terminal_reporter")
C.check("eng.run(prompt, reporter)" in _main,
        "run_terminal 里调用的是 eng.run(prompt, reporter)（引擎没改）")


# ============================================================
# 汇总
# ============================================================
print("\n" + "=" * 60)
print(f"代码检查：{C.passed + len(C.failed)} 项，通过 {C.passed} 项")
if C.failed:
    print("未通过：")
    for name in C.failed:
        print("  -", name)
    print("=" * 60)
    sys.exit(1)

print(f"🎉 全部 {C.groups} 组、{C.passed} 项代码检查通过")
print("（本脚本没有调用大模型，消耗 0 token）")

if C.warnings:
    print(f"\n⚠️  另有 {len(C.warnings)} 项环境提醒（不影响代码正确性）：")
    for w in C.warnings:
        print("  -", w)
    print("\n补齐上面的密钥，把 RUN_MODE 改成 \"terminal\"，就能跑真实对话：")
else:
    print("\n环境已配齐，可以把 RUN_MODE 改成 \"terminal\" 跑真实对话了：")
print("    python cmd/claw/main.py")
print("=" * 60)
