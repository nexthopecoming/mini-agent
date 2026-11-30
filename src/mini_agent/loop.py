import os
import subprocess

try:
    import readline
    # 不让 readline 接管终端特殊控制字符（Ctrl-C 中断、Ctrl-Z 挂起、Ctrl-D EOF 等），
    # 使其交由终端驱动按系统默认方式处理
    readline.parse_and_bind('set bind-tty-special-chars off')
    # 允许输入高位字节（不剥除第 8 位），保证 UTF-8 多字节字符（如中文）能完整读入
    readline.parse_and_bind('set input-meta on')
    # 允许直接显示高位字节，而不是转义成 M-x 形式，保证中文等字符正常回显
    readline.parse_and_bind('set output-meta on')
    # 不把高位字符转换为 ESC + ASCII 转义序列，避免破坏 UTF-8 多字节字符
    readline.parse_and_bind('set convert-meta off')
except ImportError:
    # Windows 等没有 GNU readline 的平台上忽略，输入功能降级为普通 input()
    pass

from anthropic import Anthropic
from anthropic.types import ToolParam
from dotenv import load_dotenv

load_dotenv(override=True)

if os.getenv("ANTHROPIC_API_KEY"):
    os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

client = Anthropic(
    base_url=os.getenv("ANTHROPIC_BASE_URL")
)

MODEL = os.environ["MODEL_ID"]

ENVIRONMENT_PROMPT = (
    "Windows: the base tool runs through cmd.exe, use cmd.exe syntax, not Unix-style Bash or PowerShell syntax"
    if os.name == "nt" else "Unix-like: the bash tool runs the system shell"
)

# 系统Schema
SYSTEM = (
    f"You are a coding agent at {os.getcwd()}. Environment: {ENVIRONMENT_PROMPT}. "
    "Use bash to solve tasks. Act don't explain."
)

# 注册工具，tools 是一个列表，每个工具是一个字典，包含 name、description、input_schema 等信息，ToolParam 是工具参数的类型定义
TOOLS: list[ToolParam] = [
    {
        "name": "bash",
        "description": "Run a shell command.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"} # 输入参数和类型
            },
            "required": ["command"] #必须要输入的参数
        },
    }
]

# 执行 bash 工具
def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"

    try:
        r = subprocess.run(command, shell=True, cwd=os.getcwd(), capture_output=True, text=True, errors="replace", timeout=120)
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired: # 超时时间
        return "Error: Timeout (120s)"
    except (FileNotFoundError, OSError) as e: # 兜底错误
        return f"Error: {e}"
    
# agent loop，循环调用模型，直到没有工具调用为止
# anthropic 要求是assistant 和 user 交替出现，不能连续两次 assistant，所以每次工具调用后要把结果作为 user 消息回传给模型
def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages, tools=TOOLS, max_tokens=8000
        )

        messages.append({"role": "assistant", "content": response.content})

        tool_calls = [
            block for block in response.content if block.type == "tool_use"
        ]

        if not tool_calls:
            return

        results = []
        for block in tool_calls:
            # 模型返回的 input 不保证合法：用 .get() 取值并做类型校验，
            # 异常时把错误作为 tool_result 回传给模型自我修正，而不是让进程崩溃
            command = block.input.get("command")
            if not isinstance(command, str) or not command.strip():
                print(f"\033[33m<invalid tool input: {block.input!r}>\033[0m")
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": "Error: expected a non-empty string parameter 'command'",
                        "is_error": True,
                    }
                )
                continue

            print(f"\033[33m$ {command}\033[0m")
            output = run_bash(command)
            print(output[:200])
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": output,
                }
            )
        messages.append({"role": "user", "content": results})
