# test_feishu.py
# 第 9 章：离线验证脚本
#
# 作用：在没有网络、没有 DEEPSEEK_API_KEY、没有飞书 App ID 的情况下，
#      把人写的那部分逻辑（Reporter 接口、引擎的 4 个回调、FeishuBot 的"收"、
#      FeishuReporter 的"发"、加锁）全部验证一遍。
#
#      —— 不调用大模型，不连接飞书，不消耗 1 个 token。
#
# 运行方式（在 py-tiny-claw 目录下）：
#     python test_feishu.py
#
# 全部通过时最后一行是：🎉 全部 8 组、24 项检查通过
import importlib.util
import os
import re
import sys
import threading
import time
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)


# ============================================================
# 第 0 步：如果本机没装 lark-oapi，就注入一个"假飞书 SDK"
#   离线验证的目的就是"不连飞书"，所以完全不需要真的 SDK。
#   有了这层，没配置过飞书环境的同学也能先把逻辑跑通。
#   （装了真 SDK 时会自动使用真的，不会走到这里）
# ============================================================
def _install_lark_stub():
    class _Builder:
        """模拟 SDK 的 builder 模式：.随便什么(值) 都记下来，.build() 返回对象。"""

        def __init__(self, defaults=None):
            self._data = dict(defaults or {})

        def __getattr__(self, name):
            def _setter(value):
                self._data[name] = value
                return self
            return _setter

        def build(self):
            return types.SimpleNamespace(**self._data)

    class _MessageAPI:
        """模拟 client.im.v1.message.create()：不真发请求，只把请求记下来。"""

        def __init__(self):
            self.sent = []          # 断言用：发出去的消息请求都存这里

        def create(self, req):
            self.sent.append(req)
            return types.SimpleNamespace(
                success=lambda: True, code=0, msg="ok")

    class _Client:
        def __init__(self):
            self.app_id = ""
            self.app_secret = ""
            self.im = types.SimpleNamespace(
                v1=types.SimpleNamespace(message=_MessageAPI()))

        @classmethod
        def builder(cls):
            class _ClientBuilder(_Builder):
                def build(self):
                    client = _Client()
                    client.app_id = self._data.get("app_id", "")
                    client.app_secret = self._data.get("app_secret", "")
                    return client
            return _ClientBuilder()

    class _Dispatcher:
        def __init__(self, fn):
            self.fn = fn            # 被测代码注册进来的回调

    class _DispatcherBuilder:
        def __init__(self, encrypt_key="", verify_token=""):
            self._fn = None

        def register_p2_im_message_receive_v1(self, fn):
            self._fn = fn
            return self

        def build(self):
            return _Dispatcher(self._fn)

    class _EventDispatcherHandler:
        @staticmethod
        def builder(encrypt_key="", verify_token=""):
            return _DispatcherBuilder(encrypt_key, verify_token)

    class P2ImMessageReceiveV1:      # noqa: N801  仅用于类型标注
        pass

    class _Request:
        @staticmethod
        def builder():
            return _Builder()

    # 逐个模块对象搭出 lark_oapi 的目录结构
    lark = types.ModuleType("lark_oapi")
    lark.Client = _Client
    lark.EventDispatcherHandler = _EventDispatcherHandler

    api = types.ModuleType("lark_oapi.api")
    api_im = types.ModuleType("lark_oapi.api.im")
    api_im_v1 = types.ModuleType("lark_oapi.api.im.v1")
    api_im_v1.CreateMessageRequest = _Request
    api_im_v1.CreateMessageRequestBody = _Request
    api_im_v1.P2ImMessageReceiveV1 = P2ImMessageReceiveV1
    api_im.v1 = api_im_v1
    api.im = api_im
    lark.api = api

    sys.modules.update({
        "lark_oapi": lark,
        "lark_oapi.api": api,
        "lark_oapi.api.im": api_im,
        "lark_oapi.api.im.v1": api_im_v1,
    })
    return False            # False = 用的是假 SDK


# 0.1 先看本机有没有装真的飞书 SDK —— 装了的话顺手做一次"接口对照"
#     注意：这里必须在注入桩模块之前把真类抓下来，否则拿到的就是桩。
REAL_LARK = None
REAL_IM_V1 = None
try:
    import lark_oapi as _real_lark
    from lark_oapi.api.im.v1 import CreateMessageRequest as _RealReq
    from lark_oapi.api.im.v1 import CreateMessageRequestBody as _RealReqBody
    REAL_LARK = _real_lark
    REAL_IM_V1 = ((_RealReq, _RealReqBody))
except ImportError:
    pass

# 0.2 但无论装没装，离线验证一律用桩：
#     装了真 SDK 的话，FeishuReporter.send_msg 会真的往飞书发 HTTP 请求，
#     既慢、又要真凭证、还一定失败（假 App ID）—— 那就不是"离线"了。
_install_lark_stub()

from internal.engine.loop import AgentEngine
from internal.engine.reporter import Reporter
from internal.engine.terminal_reporter import new_terminal_reporter
from internal.feishu.bot import FeishuBot, FeishuReporter
from internal.schema.message import (
    Message, ROLE_ASSISTANT, ToolCall, ToolDefinition,
)
from internal.tools.read_file import ReadFileTool
from internal.tools.registry import new_registry


# ============================================================
# 测试脚手架
# ============================================================
class Checker:
    """极简断言收集器：不中断，跑完一次性汇报。"""

    def __init__(self):
        self.passed = 0
        self.failed = []
        self.groups = 0
        self.warnings = []

    def section(self, title: str):
        """不占编号的分组（用于"还差什么"这类提示，不计入通过/失败）。"""
        print(f"\n【{title}】")

    def note(self, ok: bool, desc: str, hint: str = ""):
        """环境类提示：不通过只算提醒（⚠️），不算代码错误（❌）。
        desc 用名词短语（如 ".env 文件"），✅/未配置 由这里统一加。"""
        if ok:
            print(f"  ✅ {desc}　—— 已有")
        else:
            self.warnings.append(desc)
            print(f"  ⚠️ 未配置：{desc}")
            if hint:
                print(f"          → {hint}")

    def group(self, title: str):
        self.groups += 1
        print(f"\n【第 {self.groups} 组】{title}")

    def check(self, ok: bool, desc: str, detail: str = ""):
        if ok:
            self.passed += 1
            print(f"  ✅ {desc}")
        else:
            self.failed.append(desc)
            print(f"  ❌ {desc}" + (f"\n       实际: {detail}" if detail else ""))

    def equal(self, actual, expected, desc: str):
        self.check(actual == expected, desc,
                   f"{actual!r} != {expected!r}")


C = Checker()


# ============================================================
# 第 0 组（不编号）：环境自检
#   这里的 ⚠️ 不是"代码写错了"，而是"还差什么才能真的连上飞书"。
# ============================================================
C.section("环境自检 —— 代码能不能跑 / 还差什么才能连飞书")

C.note(sys.version_info >= (3, 10),
       f"Python 版本 {sys.version.split()[0]}（要求 ≥ 3.10）",
       "去 python.org 装 3.10 以上版本")

if REAL_LARK is not None:
    try:
        from importlib.metadata import version as _pkg_ver
        ver = _pkg_ver("lark-oapi")
    except Exception:                             # noqa: BLE001
        ver = "?"
    C.note(True, f"飞书 SDK lark-oapi（v{ver}，可以真的连飞书）")
    _req, _req_body = REAL_IM_V1
    api_ok = (hasattr(REAL_LARK, "Client")
              and hasattr(REAL_LARK, "EventDispatcherHandler")
              and hasattr(REAL_LARK, "ws")
              and hasattr(_req, "builder")
              and hasattr(_req_body, "builder"))
    C.note(api_ok,
           "真 SDK 的 Client / EventDispatcherHandler / im.v1 / ws 与 bot.py 用法对得上",
           "SDK 版本太旧，执行 pip install -U lark-oapi")
else:
    C.note(False,
           "飞书 SDK lark-oapi（没装就连不了飞书，但不影响代码检查）",
           "pip install lark-oapi -i https://pypi.org/simple")

C.note(importlib.util.find_spec("openai") is not None,
       "openai 库（调用 DeepSeek 要用）",
       "pip install openai -i https://pypi.org/simple")

# .env 与三个密钥
env_file = PROJECT_ROOT / ".env"
dotenv = {}
if env_file.exists():
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        dotenv[k.strip()] = v.strip().strip('"').strip("'")

C.note(env_file.exists(),
       "项目根目录的 .env（存放三个密钥，不会提交到 GitHub）",
       "把 .env.example 复制成 .env，再把三个值填进去")

_KEY_DESC = {
    "DEEPSEEK_API_KEY": "DEEPSEEK_API_KEY（DeepSeek 的 API Key）",
    "FEISHU_APP_ID": "FEISHU_APP_ID（飞书应用的 App ID，cli_ 开头）",
    "FEISHU_APP_SECRET": "FEISHU_APP_SECRET（飞书应用的 App Secret）",
}
for _key, _desc in _KEY_DESC.items():
    _val = os.getenv(_key) or dotenv.get(_key, "")
    _looks_real = bool(_val) and "你的" not in _val and "xxxx" not in _val.lower()
    C.note(_looks_real, _desc,
           f"在 .env 里补上 {_key}=真实值" if not _val
           else f".env 里 {_key} 还是示例值，换成真的")

C.note((PROJECT_ROOT / "workspace" / "README.md").exists(),
       "workspace/README.md（消息 1 要读它）",
       "在 workspace/ 下放一个 README.md，内容随便写几句")

_main_py = (PROJECT_ROOT / "cmd" / "claw" / "main.py").read_text(encoding="utf-8")
_mode = "terminal" if re.search(r'^RUN_MODE\s*=\s*"terminal"', _main_py, re.M) else "feishu"
print(f"  ℹ️ 当前 RUN_MODE = \"{_mode}\""
      f"（连飞书用 feishu，只本地调试用 terminal）")


class RecordingReporter(Reporter):
    """记录型汇报员：把引擎的每次通知按顺序记下来，供断言使用。"""

    def __init__(self):
        self.events = []

    def on_thinking(self):
        self.events.append(("thinking",))

    def on_tool_call(self, tool_name: str, args: str):
        self.events.append(("tool_call", tool_name, args))

    def on_tool_result(self, tool_name: str, result: str, is_error: bool):
        self.events.append(("tool_result", tool_name, result, is_error))

    def on_message(self, content: str):
        self.events.append(("message", content))


class ScriptedProvider:
    """假模型：按剧本返回，绝不联网。

    第 1 轮：先说一句话，再要求调 read_file
    第 2 轮：不再调工具 -> 引擎判定任务完成
    """

    def __init__(self, tool_name="read_file", arguments='{"path": "README.md"}'):
        self.turn = 0
        self.calls = []                      # 记录每轮拿到的工具数量
        self.tool_name = tool_name
        self.arguments = arguments

    def generate(self, msgs, available_tools):
        self.turn += 1
        self.calls.append(len(available_tools or []))
        if self.turn == 1:
            return Message(
                role=ROLE_ASSISTANT,
                content="我先读一下 README.md 的内容。",
                tool_calls=[ToolCall(id="call_001",
                                     name=self.tool_name,
                                     arguments=self.arguments)],
            )
        return Message(role=ROLE_ASSISTANT, content="README.md 里写的是……")


# ============================================================
# 第 1 组：Reporter 抽象类
# ============================================================
C.group("Reporter 抽象类（任务一）")
abstract_names = sorted(Reporter.__abstractmethods__)
C.equal(abstract_names,
        sorted({"on_thinking", "on_tool_call", "on_tool_result", "on_message"}),
        "4 个抽象方法都声明了")

try:
    Reporter()                     # 抽象类不允许直接实例化
    C.check(False, "Reporter 不能直接实例化")
except TypeError:
    C.check(True, "Reporter 不能直接实例化（缺方法就报 TypeError）")


# ============================================================
# 第 2 组：两个子类都是合格的汇报员
# ============================================================
C.group("TerminalReporter / FeishuReporter 是否实现了 4 个方法（任务三）")
terminal_reporter_cls = new_terminal_reporter().__class__
C.check(Reporter in terminal_reporter_cls.__mro__,
        "TerminalReporter 继承自 Reporter")
C.equal(terminal_reporter_cls.__abstractmethods__, frozenset(),
        "TerminalReporter 4 个方法全部实现")
C.equal(FeishuReporter.__abstractmethods__, frozenset(),
        "FeishuReporter 4 个方法全部实现")


# ============================================================
# 第 3 组：引擎在关键时刻通知汇报员（任务二）
# ============================================================
C.group("引擎的 4 个回调（任务二：loop.py）")

WORKSPACE = PROJECT_ROOT / "workspace"
WORKSPACE.mkdir(exist_ok=True)
readme = WORKSPACE / "README.md"
LONG_TEXT = "py-tiny-claw 是一个用 Python 从零手写的 Agent 引擎。" * 20   # 远超 200 字
if not readme.exists() or len(readme.read_text(encoding="utf-8")) < 300:
    readme.write_text(LONG_TEXT + "\n", encoding="utf-8")

registry = new_registry()
registry.register(ReadFileTool(str(WORKSPACE)))

provider = ScriptedProvider()
engine = AgentEngine(provider, registry, str(WORKSPACE), enable_thinking=False)
recorder = RecordingReporter()
engine.run("帮我看一下 README.md", recorder)

kinds = [e[0] for e in recorder.events]
C.equal(kinds, ["message", "tool_call", "tool_result", "message"],
        "回调顺序：on_message -> on_tool_call -> on_tool_result -> on_message")
C.equal(recorder.events[0][1], "我先读一下 README.md 的内容。",
        "第 1 个 on_message 拿到的是模型的原话")
C.equal(recorder.events[1][1], "read_file", "on_tool_call 拿到工具名")
C.equal(recorder.events[1][2], '{"path": "README.md"}',
        "on_tool_call 拿到原始 JSON 参数")

result_text = recorder.events[2][2]
C.equal(len(result_text), 200 + len("... (已截断)"),
        "on_tool_result 把超长输出截断到 200 字")
C.check(result_text.endswith("... (已截断)"), "截断后带 '... (已截断)' 标记")
C.equal(recorder.events[2][3], False, "on_tool_result 的 is_error 为 False")
C.equal(recorder.events[3][1], "README.md 里写的是……",
        "第 2 个 on_message 是任务完成后的最终回答")

# 不传汇报员时（reporter=None）必须能正常跑完，不能因为回调报错
engine2 = AgentEngine(ScriptedProvider(), registry, str(WORKSPACE), False)
try:
    engine2.run("再看一次", None)
    C.check(True, "reporter 传 None 时引擎照常跑完（有判空）")
except Exception as e:                                   # noqa: BLE001
    C.check(False, "reporter 传 None 时引擎照常跑完（有判空）", str(e))


# ============================================================
# 第 4 组：慢思考阶段触发 on_thinking
# ============================================================
C.group("慢思考阶段的 on_thinking")
p3 = ScriptedProvider()
engine3 = AgentEngine(p3, registry, str(WORKSPACE), True)
rec3 = RecordingReporter()
engine3.run("随便问问", rec3)
C.equal([e[0] for e in rec3.events][0], "thinking",
        "enable_thinking=True 时第一个回调是 on_thinking")
C.equal(p3.calls[0], 0,
        "Thinking 阶段不挂工具（generate 收到 None -> 0 个工具）")
C.equal(provider.calls[0], 1,
        "（对照）enable_thinking=False 时跳过慢思考，直接挂工具行动")


# ============================================================
# 第 5 组：FeishuBot 的"收"—— 拆消息
# ============================================================
C.group('FeishuBot 的"收"（任务三 3.1）')
os.environ.setdefault("FEISHU_APP_ID", "cli_offline_test")
os.environ.setdefault("FEISHU_APP_SECRET", "offline_secret")


class FakeEngine:
    """假引擎：只记录"谁在什么时候跑了我"，用来验证线程与加锁。"""

    def __init__(self, sleep=0.0):
        self.runs = []
        self.sleep = sleep
        self._active = 0
        self.max_active = 0            # 最大并发数：>1 说明锁没生效
        self._guard = threading.Lock()

    def run(self, prompt, reporter):
        with self._guard:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            if self.sleep:
                time.sleep(self.sleep)
            self.runs.append(prompt)
        finally:
            with self._guard:
                self._active -= 1


fake_engine = FakeEngine()
bot = FeishuBot(fake_engine)
dispatcher = bot.get_event_dispatcher()

C.check(hasattr(dispatcher, "fn") and dispatcher.fn is not None,
        "事件分发器注册了「接收消息」回调")


def make_event(text: str, msg_type: str = "text", chat_id: str = "oc_offline_001"):
    msg = types.SimpleNamespace(
        message_type=msg_type,
        content='{"text": "%s"}' % text,
        chat_id=chat_id,
    )
    return types.SimpleNamespace(event=types.SimpleNamespace(message=msg))


# 5.1 非文本消息被忽略
dispatcher.fn(make_event("", msg_type="image"))
time.sleep(0.05)
C.equal(len(fake_engine.runs), 0, "图片等非文本消息被忽略，不交给引擎")

# 5.2 群聊 @ 标记被去掉，并开线程交给引擎
dispatcher.fn(make_event("@_user_1 帮我看一下 README.md"))
time.sleep(0.15)
C.equal(fake_engine.runs, ["帮我看一下 README.md"],
        "去掉 @_user_1 标记后交给引擎")

# 5.3 chat_id 被记录（汇报员要发回同一个窗口）
captured = {}

class SpyReporter(FeishuReporter):
    def __init__(self, client, chat_id):
        super().__init__(client, chat_id)
        captured["chat_id"] = chat_id

original_reporter = FeishuReporter
import internal.feishu.bot as bot_module
bot_module.FeishuReporter = SpyReporter
dispatcher.fn(make_event("第二条", chat_id="oc_offline_888"))
time.sleep(0.15)
C.equal(captured.get("chat_id"), "oc_offline_888",
        "每条消息的 chat_id 都正确传给了汇报员")
bot_module.FeishuReporter = original_reporter


# ============================================================
# 第 6 组：FeishuReporter 的"发"—— 4 个 on_xxx 发了什么
# ============================================================
C.group('FeishuReporter 的"发"（任务三 3.2）')
reporter = FeishuReporter(client=bot.client, chat_id="oc_offline_001")
sent_api = bot.client.im.v1.message.sent
sent_api.clear()

reporter.on_thinking()
reporter.on_tool_call("read_file", '{"path": "README.md"}')
reporter.on_tool_result("read_file", "文件内容……", False)
reporter.on_tool_result("bash", "command not found", True)
reporter.on_message("最终回答")

texts = [r.request_body.content for r in sent_api]   # 每条消息的 content（JSON 字符串）
C.equal(len(texts), 5, "5 次通知 -> 发出 5 条飞书消息")
C.check("模型正在慢思考" in texts[0], "on_thinking 发出「正在慢思考」")
C.check("read_file" in texts[1] and "README.md" in texts[1],
        "on_tool_call 发出工具名 + 参数")
C.check(texts[2] == '{"text": "✅ 执行成功 (read_file)"}',
        "成功时只发「执行成功」，不发完整输出（防刷屏）")
C.check("执行报错" in texts[3] and "command not found" in texts[3],
        "失败时把错误内容一起发出来")
C.check(texts[4] == '{"text": "最终回答"}', "on_message 原样转发模型回答")
C.check(all(r.request_body.receive_id == "oc_offline_001" for r in sent_api),
        "所有消息都发回同一个 chat_id（receive_id）")
C.check(all(r.receive_id_type == "chat_id" for r in sent_api),
        "receive_id_type 都是 chat_id（按会话 ID 定位窗口）")
C.check(all(r.request_body.msg_type == "text" for r in sent_api),
        "消息类型都是 text")


# ============================================================
# 第 7 组：加锁 —— 同一时刻只有一个 engine.run()
# ============================================================
C.group("加锁：并发两条消息不会同时改工作目录（PPT 第五部分）")
C.check(isinstance(getattr(bot, "run_lock", None), type(threading.Lock())),
        "FeishuBot.__init__ 里创建了 self.run_lock")

locked_engine = FakeEngine(sleep=0.2)
bot2 = FeishuBot(locked_engine)
d2 = bot2.get_event_dispatcher()

t1 = threading.Thread(target=d2.fn, args=(make_event("任务 A"),))
t2 = threading.Thread(target=d2.fn, args=(make_event("任务 B"),))
t1.start(); t2.start()
t1.join(); t2.join()

# 回调只是"开了线程就返回"，真正的 engine.run() 在两个后台线程里排队跑，
# 所以这里轮询等它们都跑完（最多等 3 秒），不能只 sleep 固定时间。
deadline = time.time() + 3
while len(locked_engine.runs) < 2 and time.time() < deadline:
    time.sleep(0.02)

C.equal(locked_engine.max_active, 1,
        "两个任务同时到达时，engine.run() 的最大并发数为 1")
C.equal(sorted(locked_engine.runs), ["任务 A", "任务 B"],
        "两个任务都执行了，只是排队，没有丢消息")


# ============================================================
# 第 8 组：四条"约定"
# ============================================================
C.group("整体不变量（防手误）")
import inspect

sig = inspect.signature(AgentEngine.run)
C.equal(list(sig.parameters), ["self", "user_prompt", "reporter"],
        "AgentEngine.run() 的签名是 run(self, user_prompt, reporter)")
C.check("Reporter" in str(sig.parameters["reporter"].annotation),
        "reporter 参数的类型标注是 Reporter | None")
C.check(Path("internal/engine/reporter.py").exists(), "reporter.py 存在")
C.check(Path("internal/feishu/bot.py").exists(), "bot.py 存在")


# ============================================================
# 汇总
# ============================================================
print("\n" + "=" * 60)
print(f"飞书 SDK 环境：{'真 lark-oapi 已安装' if REAL_LARK else '未安装 lark-oapi'}"
      f"（本次离线验证统一用桩，不会真的发消息）")
print(f"代码检查：{C.passed + len(C.failed)} 项，通过 {C.passed} 项")
if C.failed:
    print("未通过：")
    for name in C.failed:
        print("  -", name)
    print("=" * 60)
    sys.exit(1)

print(f"🎉 全部 {C.groups} 组、{C.passed} 项代码检查通过")
print("（本脚本没有调用大模型、没有连接飞书，消耗 0 token）")

if C.warnings:
    print(f"\n⚠️  另有 {len(C.warnings)} 项环境提醒（不影响代码正确性）：")
    for w in C.warnings:
        print("  -", w)
    print("\n补齐上面这些（尤其是 .env 里的三个密钥），才能跑下面这条去连飞书：")
else:
    print("\n环境已配齐，可以真正连飞书了：")
print("    python cmd/claw/main.py")
print("=" * 60)
