# internal/tools/bash.py
# 对应 Go 版: internal/tools/bash.go
# 第 6 章：bash 工具 —— Agent 最强大的"万能手"，可以执行任意 shell 命令。
import json
import subprocess

from internal.schema.message import ToolDefinition
from internal.tools.registry import BaseTool


def _decode(raw) -> str:
    """把子进程的原始字节解成字符串，兼容 Windows 的中文 GBK 输出。

    顺序很有讲究：先 utf-8（Linux/macOS、Git Bash 下的多数命令都是它），
    失败再 gbk（Windows 原生程序），都失败才用 utf-8 + replace 兜底，
    保证任何情况下都返回 str，不会把异常抛给上层。
    """
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class BashTool(BaseTool):
    def __init__(self, work_dir: str):
        self.work_dir = work_dir

    def name(self) -> str:
        return "bash"

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name(),
            description="在当前工作区执行任意的 bash 命令。支持链式命令(如 &&)。返回标准输出(stdout)和标准错误(stderr)。",
            input_schema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "要执行的 bash 命令",
                    },
                },
                "required": ["command"],
            },
        )

    def execute(self, args: str) -> str:
        try:
            input_args = json.loads(args)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"参数解析失败: {e}") from e

        # 30 秒超时保护，防止模型执行的命令把引擎挂死（对应 Go 的 context.WithTimeout）
        #
        # 这里刻意不用 text=True：Windows 下 ipconfig / systeminfo 这类命令输出的是
        # GBK 编码，text=True 会用 UTF-8 去解码，reader 线程里抛 UnicodeDecodeError，
        # 于是 proc.stdout 变成 None，后面 None + str 直接 TypeError 崩掉。
        # 所以先拿原始字节，在 _decode 里按 utf-8 → gbk 顺序尝试，实在不行再容错替换。
        try:
            proc = subprocess.run(
                ["bash", "-c", input_args.get("command", "")],
                cwd=self.work_dir,
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired as e:
            # stdout/stderr 合并输出（对应 Go 的 CombinedOutput）
            partial = _decode(e.stdout) + _decode(e.stderr)
            return partial + "\n[警告: 命令执行超时(30s)，已被系统强制终止。]"

        output_str = _decode(proc.stdout) + _decode(proc.stderr)

        if proc.returncode != 0:
            return f"执行报错: exit status {proc.returncode}\n输出:\n{output_str}"

        if output_str == "":
            return "命令执行成功，无终端输出。"

        MAX_LEN = 8000
        if len(output_str) > MAX_LEN:
            return f"{output_str[:MAX_LEN]}\n\n...[终端输出过长，已截断至前 {MAX_LEN} 字节]..."

        return output_str
