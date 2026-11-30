# 第一章 mini-agent 的设计与核心实现

本章从零梳理 mini-agent 的整体架构和每一段关键代码，回答三个问题：**程序怎么跑起来、模型怎么"调用"工具、工具结果怎么回到模型**。

> **对应代码版本**：本章描述的实现对应提交 `e70cf36`
> （完整 hash：`e70cf3628502090f0e9d7a64f06b58c4bba34e81`，分支 `master`，提交时间 2026-12-01 01:06），该提交的代码与本章引用的片段完全一致。
>
> 想切到这个版本对照阅读：
>
> ```bash
> git checkout e70cf36      # 进入 detached HEAD（分离头指针）状态，只读查看即可
> git checkout master       # 看完后切回分支
> ```
>
> 注意：`docs/` 目录在该提交**之后**才加入仓库，所以这个提交里并不包含本章文档——引用它是为了定位与文档内容一致的实现代码。后续章节若改动了实现，会在章首另行标注对应的新提交。

## 1.1 这是一个什么程序

mini-agent 是一个最小化的 **tool-use agent（工具调用智能体）**：在终端里输入一个自然语言任务，程序把任务发给 Anthropic 模型；模型本身不能执行命令，它通过结构化的 **tool_use** 请求告诉程序"我想跑这条 shell"；程序在本地执行后把结果作为 **tool_result** 回传；模型拿到结果继续推理，如此往复，直到它认为任务完成、输出纯文本为止。

关键认知：**模型只负责"想"和"决定调用什么"，真正动手的是本地 Python 代码。** 整条链路里没有魔法，有的只是一套严格的消息协议。

## 1.2 目录结构与模块职责

```
mini-agent/
├── pyproject.toml              # 打包配置、依赖声明、命令入口
├── uv.lock                     # 全量依赖的精确锁定文件（需提交 git）
├── .env                        # 真实环境变量/密钥（已被 gitignore，不提交）
├── .env.example                # 环境变量模板（不含密钥，可提交）
└── src/mini_agent/
    ├── __init__.py             # 包标记，仅含文档字符串
    ├── main.py                 # 交互层：REPL 循环、提示符、结果打印
    └── loop.py                 # 核心层：客户端配置、工具定义、agent 循环、shell 执行
```

拆分遵循"交互与逻辑分离"：

| 模块 | 职责 | 不应该做的事 |
|---|---|---|
| `main.py` | 读用户输入、维护 `history`、打印回复 | 不直接碰 API、不执行命令 |
| `loop.py` | 调 API、解析 tool_use、执行工具、回灌结果 | 不管提示符长什么样 |

两个模块通过一个函数签名连接：`main.py` 把整个对话历史 `history` 传给 `agent_loop(messages)`，后者**就地修改**这个列表（append 消息），不返回任何内容。函数退出后，`main.py` 直接从 `history[-1]` 读取最终回复。

## 1.3 入口是怎么接到 `main()` 的

`pyproject.toml` 里声明了命令行入口：

```toml
[project.scripts]
mini-agent = "mini_agent.main:main"
```

格式是 `"包.模块:函数"`。执行 `uv sync` 时，uv 会在 `.venv/bin/mini-agent` 生成一个薄包装脚本，核心就一行 `from mini_agent.main import main` 然后调用它。

两个容易踩的坑：

1. **包内导入必须用绝对路径**。`main.py` 里写 `from mini_agent.loop import agent_loop`，不能写成 `from loop import ...`——后者只有在源码目录里直接跑脚本时碰巧成立，安装成包后会 `ModuleNotFoundError`。
2. **改了入口配置要重新 `uv sync`**。editable 安装只同步代码，入口脚本不会自动重建，必须重新 sync 一次。

三种启动方式等价：`uv run mini-agent`、激活 venv 后 `mini-agent`、`uv run python -m mini_agent.main`。

## 1.4 配置加载：`.env` 与三个环境变量

`loop.py` 在模块顶部完成配置：

```python
load_dotenv(override=True)          # 把项目根目录 .env 的内容注入 os.environ

if os.getenv("ANTHROPIC_API_KEY"):
    os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)   # 两种鉴权互斥，API Key 优先

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]      # 模型 ID，缺失时抛 KeyError
```

| 变量 | 作用 |
|---|---|
| `MODEL_ID` | 使用的模型标识，必填 |
| `ANTHROPIC_API_KEY` | 官方 API 密钥，与下面的 token 二选一 |
| `ANTHROPIC_AUTH_TOKEN` | 接入第三方网关时的 Bearer token；一旦 API Key 存在就主动清除它 |
| `ANTHROPIC_BASE_URL` | 自定义网关地址，留空则走官方端点 |

`.env` 含密钥，必须在 `.gitignore` 中；配套提交一个不含真实值的 `.env.example` 作为模板。注意 `uv run` 本身也会自动加载 `.env`，而程序内部又调了一次 `load_dotenv()`，两条加载路径并存，所以无论用哪种方式启动都能拿到配置。

## 1.5 核心协议：消息只有两种角色

这是理解整个项目最重要的一节。Anthropic Messages API **没有独立的 `tool` 角色**，整条对话只有 `user` 和 `assistant`，工具相关的语义靠 content block 的 `type` 字段区分：

- `assistant`：所有**从模型出来**的内容，包括文本 block 和工具调用请求 block（`tool_use`）
- `user`：所有**送进模型**的内容，包括人类输入和工具执行结果 block（`tool_result`）

工具是模型之外的 Python 代码执行的，它的输出对模型而言是一份新的外部输入，所以工具结果天然属于 `user` 回合。一次完整的工具调用消息序列如下：

```mermaid
sequenceDiagram
    participant U as user 消息流
    participant M as Anthropic 模型
    participant P as 本地 Python 代码

    U->>M: user: "列出当前目录的文件"
    M->>P: assistant: tool_use(id=t1, command="ls")
    Note over P: subprocess 执行命令
    P->>M: user: tool_result(tool_use_id=t1, 输出内容)
    M->>U: assistant: text "目录里有 README.md 和 src/ ..."
```

协议的两条硬性约束：

1. **严格交替**：assistant 之后必须是 user，反之亦然，不能连续两条同角色消息；
2. **一一配对**：每个 `tool_use` 的 `id` 都必须在下一条 user 消息里找到同 `tool_use_id` 的 `tool_result`，少一个就会收到 400 错误。同一轮的多个工具结果可以打包在同一条 user 消息里。

> 对比：OpenAI 的 Chat Completions 用独立的 `"role": "tool"` 表达工具结果，Anthropic 用 `"role": "user"` + `type: "tool_result"` 表达。看教程时不要照搬。

## 1.6 工具定义：给模型的"函数说明书"

模型不会凭空知道能调什么，需要在每次请求里附上工具 schema：

```python
from anthropic.types import ToolParam

TOOLS: list[ToolParam] = [
    {
        "name": "bash",
        "description": "Run a shell command.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"}
            },
            "required": ["command"]
        },
    }
]
```

这就是一份 JSON Schema：工具名、描述、参数结构、必填项。模型据此生成符合 schema 的 `tool_use` block。

`ToolParam` 是 SDK 提供的 TypedDict。加上 `TOOLS: list[ToolParam]` 注解有两个收益：

1. **消除 Pylance 飘红**：没有注解时，变量被推断成宽泛的 `list[dict[str, Unknown]]`，无法匹配 `create()` 要求的 `Iterable[ToolUnionParam]`；
2. **获得定义处校验**：以后在字典里拼错键名（比如写成 `nam`），编辑器会在原地报错。

## 1.7 Agent 主循环逐段拆解

`agent_loop` 是项目的心脏，完整逻辑只有一个 `while True`：

```python
def agent_loop(messages: list):
    while True:
        # ① 把完整历史发给模型，同时附上系统提示和工具列表
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=8000,
        )

        # ② 模型的任何回复都先入历史，assistant 角色
        messages.append({"role": "assistant", "content": response.content})

        # ③ 从回复里筛出工具调用请求
        tool_calls = [b for b in response.content if b.type == "tool_use"]

        # ④ 没有工具调用 = 任务结束，纯文本回复已经在第②步入了历史
        if not tool_calls:
            return

        # ⑤ 逐个执行工具，收集结果
        results = []
        for block in tool_calls:
            ...  # 见 1.8、1.9 节
        # ⑥ 所有结果打包成一条 user 消息回灌，下一轮循环继续
        messages.append({"role": "user", "content": results})
```

循环的终止条件只有一个：**模型这一轮没有返回任何 tool_use**。用 `return` 而不是 `break` 结束，语义上表达"整个任务完成、退出函数"，也能防止以后在循环后追加收尾代码时被意外执行。

注意第②步和第⑥步的角色配合：assistant 消息（含 tool_use）+ user 消息（含 tool_result）严格成对，满足 1.5 节的交替约束。

系统提示在循环外定义，告诉模型运行环境和行为准则：

```python
SYSTEM = (
    f"You are a coding agent at {os.getcwd()}. "
    f"Environment: {ENVIRONMENT_PROMPT}. "
    "Use bash to solve tasks. Act don't explain."
)
```

## 1.8 工具执行：`run_bash`

真正与操作系统打交道的函数：

```python
def run_bash(command: str) -> str:
    # 尽力拦截明显的危险命令（不是安全边界，见 1.10 节）
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"

    try:
        r = subprocess.run(
            command,
            shell=True,              # 交给系统 shell 解释，支持管道、重定向等语法
            capture_output=True,     # stdout/stderr 被捕获而不是直接打到终端
            text=True,               # 输出按 str 解码而非 bytes
            errors="replace",        # 解码不了的字节用占位符替换，不抛异常
            timeout=120,             # 超时杀进程，防止挂死
        )
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"   # 上限 5 万字符
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"
    except (FileNotFoundError, OSError) as e:
        return f"Error: {e}"
```

设计要点：**这个函数永远不抛异常**。命令失败、超时、可执行文件不存在，全部转成字符串返回。因为它的产物是要放进 `tool_result` 喂回模型的——让模型看到错误信息并重试，比让 Python 进程崩溃有价值得多。

## 1.9 防御性编程：模型的输入不可信

模型返回的 `block.input` 类型标注是 `dict[str, object]`，**不保证每次都符合 schema**：可能缺 `command` 键，值也可能不是字符串。直接写 `block.input["command"]` 会在异常响应时 `KeyError` 杀掉整个会话。正确做法是校验失败时把错误作为 tool_result 回灌，让模型自我修正：

```python
command = block.input.get("command")
if not isinstance(command, str) or not command.strip():
    print(f"\033[33m<invalid tool input: {block.input!r}>\033[0m")
    results.append({
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": "Error: expected a non-empty string parameter 'command'",
        "is_error": True,          # 协议里的错误标记，模型会据此重新发起合法调用
    })
    continue
```

三个细节：

1. `.get()` 取代下标取值，缺键返回 `None` 而不是抛异常；
2. `isinstance` 同时完成运行时校验和 Pylance 类型窄化，校验通过后 `command` 才被视为 `str`；
3. **即使是错误也必须补一条 tool_result**，否则该 `tool_use_id` 没有配对结果，下一轮 API 请求直接 400。`continue` 跳过的是 shell 执行，不是配对义务。

## 1.10 终端交互：readline 的两组配置

### 1.10.1 输入行为绑定（`loop.py` 顶部）

```python
readline.parse_and_bind('set bind-tty-special-chars off')  # Ctrl-C/Ctrl-D 等交还终端驱动
readline.parse_and_bind('set input-meta on')               # 保留输入字节的高位
readline.parse_and_bind('set output-meta on')              # 允许直接显示高位字节
readline.parse_and_bind('set convert-meta off')            # 不转义成 ESC 序列
```

后三行是成套的 UTF-8 支持：保证中文等多字节字符在输入和回显时不被截断、拆散。第一行保证 Ctrl-C 等终端信号不被 readline 吞掉。整个块包在 `try/except ImportError` 里，Windows 等无 GNU readline 的平台降级为普通 `input()`。

### 1.10.2 彩色提示符（`main.py`）

```python
PROMPT = "\001\033[36m\002 input >> \001\033[0m\002"
```

- `\033[36m` / `\033[0m`：ANSI 颜色码，青色开始 / 重置；
- `\001 ... \002`：readline 的**零宽度区间标记**。颜色码在终端上不占显示宽度却有实际字节，不标记的话 readline 会算错提示符宽度，导致长输入换行时光标错位。这与 bash `PS1` 里的 `\[ ... \]` 是同一机制；
- 无 readline 时切换为纯文本 `" input >> "`，否则 `\001/\002` 会被原样打印成乱码。

## 1.11 当前实现的已知局限

第一章的实现跑通了完整闭环，但有意保持了最小化，以下问题留给后续章节解决：

1. **API 异常无保护**：网络错误、429 限流、鉴权失败会穿透循环终止进程，需要捕获 `anthropic.AnthropicError`；
2. **循环无轮次上限**：模型持续返回 tool_use 时会无限循环，循环内 Ctrl-C 也无法优雅中断；
3. **退出码丢失**：stdout 与 stderr 混合后，模型无法判断命令成败，应把 `returncode` 加入结果；
4. **截断静默**：输出超过 5 万字符被直接切掉，没有截断标记；
5. **黑名单可绕过**：子串匹配挡不住 `rm -rf ~`、变量拼接等写法，它只是尽力拦截，真正的安全边界需要执行前人工确认；
6. **shell 状态不连续**：每次 `subprocess.run` 都是新 shell，`cd`、`export` 不跨命令保留；
7. **历史无限增长**：`history` 全量重发，长会话会触及上下文上限；
8. **导入期硬依赖环境变量**：`MODEL_ID` 缺失时连 import 都失败，不利于测试，需要延迟初始化。

## 1.12 本章小结

mini-agent 的本质是一个**消息状态机**：

```
用户输入
  → user 消息入历史
  → 循环 { 调模型 → assistant 回复入历史 → 有 tool_use?
           是：本地执行 → tool_result 组成 user 消息入历史 → 继续
           否：退出循环 }
  → 打印最后一条 assistant 文本
```

记住三条主线就能自己重写一遍：**两角色 + block 类型的消息协议、assistant/user 严格交替与 id 配对、工具执行结果永不抛异常而是回灌模型。**

下一章将围绕 1.11 的局限展开：异常处理与重试、轮次上限、退出码与截断标记，把"能跑的 demo"推进成"健壮的工具"。
