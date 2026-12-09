# 第三章 工具权限钩子（Tool Use Hooks）

第二章把参数校验和权限确认直接写在了主循环的执行路径上，每加一种行为（日志、审计、限流）都要改 `agent_loop`。本章把这些横切逻辑抽成**按事件注册的钩子**：主循环只负责在固定时机"发事件"，具体做什么由 `hooks.py` 决定。

> **对应代码版本**：本章描述的实现对应提交 `f3cc2ce`
> （完整 hash：`f3cc2ce571f5a041d5d5eb233499dc28567a0cc7`，分支 `feature/hook`，提交时间 2026-12-09 23:38）。
>
> 想切到这个版本对照阅读：
>
> ```bash
> git checkout f3cc2ce      # 进入 detached HEAD（分离头指针）状态，只读查看即可
> git checkout feature/hook # 看完后切回分支
> ```

## 3.1 为什么需要钩子

第二章之后，`loop.py` 的一个工具调用分支里塞了三件事：schema 校验、权限判断、执行。想加第四件事（比如把每次调用写进审计日志），只能继续往循环里堆 `if`。

钩子解决的正是这个问题：**主循环只在固定的生命周期节点广播事件，订阅者自由增删**。当前实现覆盖四个节点：

| 事件 | 触发时机 | 参数 | 返回值含义 |
|---|---|---|---|
| `UserPromptSubmit` | 用户输入提交、进入循环之前 | `query: str` | 非 `None` 时短路（当前被 `main.py` 忽略） |
| `PreToolUse` | 每个 `tool_use` 执行之前 | `block`（含 `name` / `input` / `id`） | 非 `None` 视为拒绝原因，跳过执行 |
| `PostToolUse` | 工具执行成功之后 | `block, output` | 当前被忽略（仅用于打印/观测） |
| `Stop` | 模型返回纯文本、准备结束本轮时 | `messages: list` | 非 `None` 时作为新的 user 消息注入并继续循环 |

关键认知：**钩子只是生命周期事件总线，不是权限系统本身**。权限判断是挂在 `PreToolUse` 上的一个订阅者，换掉它不影响其它钩子。

## 3.2 注册表与分发：三十行核心

```python
HOOKS = {
    "UserPromptSubmit": [],
    "PreToolUse": [],
    "PostToolUse": [],
    "Stop": [],
}

def register_hook(event: str, callback):
    HOOKS[event].append(callback)

def trigger_hooks(event: str, *args):
    for callback in HOOKS[event]:
        result = callback(*args)
        if result is not None:
            return result
    return None
```

三个设计点：

1. **事件名是字符串键**，值为回调列表。新增事件只要在 `HOOKS` 里加一个空列表，`trigger_hooks` 不用改；
2. **同一个事件可以注册多个钩子**，按注册顺序依次执行；
3. **首个返回非 `None` 的钩子会短路后续钩子**。这让"拒绝即停"很自然，但也意味着**顺序即优先级**——想让某个钩子永远执行，它必须返回 `None` 且排在前面。

## 3.3 生命周期时序

```mermaid
sequenceDiagram
    participant U as 用户
    participant M as main.py
    participant H as hooks.py
    participant L as loop.py
    participant P as 工具函数

    U->>M: 输入 query
    M->>H: trigger_hooks("UserPromptSubmit", query)
    Note over M,H: 返回值当前被忽略
    M->>L: agent_loop(history)

    L->>H: trigger_hooks("PreToolUse", block)
    alt 返回非 None（拒绝 / 校验失败）
        H-->>L: 原因字符串
        L-->>M: tool_result(Error: 原因, is_error=True)
    else 返回 None
        L->>P: handler(**block.input)
        P-->>L: output
        L->>H: trigger_hooks("PostToolUse", block, output)
        L-->>M: tool_result(output)
    end

    L->>H: trigger_hooks("Stop", messages)
    alt 返回非 None
        H-->>L: 强制继续的文本
        L->>L: 作为 user 消息注入，继续下一轮
    else 返回 None
        L-->>M: 本轮结束
    end
```

主循环侧只有三个调用点：

```python
# 没有 tool_use 时：允许钩子否决"结束"
if not tool_calls:
    force = trigger_hooks("Stop", messages)
    if force:
        messages.append({"role": "user", "content": force})
        continue
    return

# 每个工具调用之前
blocked = trigger_hooks("PreToolUse", block)
if blocked:
    results.append({..., "content": f"Error: {blocked}", "is_error": True})
    continue

# 执行成功之后
output = handler(**block.input)
trigger_hooks("PostToolUse", block, output)
```

## 3.4 当前注册的钩子

`hooks.py` 末尾集中注册，顺序就是执行顺序：

```python
register_hook("UserPromptSubmit", context_inject_hook)
register_hook("Stop", summary_hook)
register_hook("PreToolUse", log_hook)
register_hook("PreToolUse", check_tool_schema_hook)
register_hook("PreToolUse", permission_hook)
register_hook("PostToolUse", large_output_hook)
```

| 钩子 | 事件 | 作用 | 返回 |
|---|---|---|---|
| `context_inject_hook` | UserPromptSubmit | 打印当前工作目录 | `None` |
| `summary_hook` | Stop | 统计本轮会话的 tool_result 数量 | `None` |
| `log_hook` | PreToolUse | 打印工具名和前两个参数预览 | `None` |
| `check_tool_schema_hook` | PreToolUse | 按 `TOOL_SCHEMAS` 校验参数、拦截未知工具 | 错误信息 / `None` |
| `permission_hook` | PreToolUse | deny list 硬拒绝 + 规则命中后 y/N 确认 | 拒绝原因 / `None` |
| `large_output_hook` | PostToolUse | 超大输出告警 | `None` |

注意 `check_tool_schema_hook` 排在 `permission_hook` 之前：参数都不合法的调用不应该先弹权限确认。这是"顺序即优先级"的直接应用。

## 3.5 核心钩子一：schema 校验

```python
def check_tool_schema_hook(block):
    schema = TOOL_SCHEMAS.get(block.name)
    if schema is None:
        return f"Unknown tool '{block.name}'"
    return check_input(schema, block.input)
```

用 `.get()` 而不是下标：模型可能编出不存在的工具名，`KeyError` 会直接杀掉会话。未知工具返回普通错误字符串，由主循环统一包装成 `Error: ...` + `is_error: True` 回灌模型。

## 3.6 核心钩子二：权限判断

```python
def permission_hook(block):
    if block.name == "bash":
        command = block.input.get("command", "")
        for pattern in DENY_LIST:
            if pattern in command:
                print(f"\n\033[31m[blocked] '{pattern}'\033[0m")
                return "Permission denied by deny list"

    # 破坏性命令的确认统一交给 PERMISSION_RULES，避免同一命令被询问两次
    reason = check_rules(block.name, block.input)
    if reason:
        decision = ask_user(block.name, block.input, reason)
        if decision == "deny":
            return "Permission denied by user"
    return None
```

两段职责清晰分离：

- `DENY_LIST`：命中即拒绝，不询问用户；
- `PERMISSION_RULES`：命中后交给 `ask_user` 做 y/N 确认，拒绝才返回原因。

规则数据（`DENY_LIST`、`DESTRUCTIVE`、`PERMISSION_RULES`）、参数校验（`check_input`）和终端交互（`ask_user`）都留在 `tools.py`，`hooks.py` 只负责"在正确时机调用它们"。这保持了工具层与调度层的分离。

## 3.7 如何新增一个钩子

以审计日志为例，只需三步，不用碰 `loop.py`：

```python
def audit_hook(block):
    with open("audit.log", "a", encoding="utf-8") as f:
        f.write(f"{block.name} {block.input}\n")
    return None          # 返回 None 才不会短路后续钩子

register_hook("PreToolUse", audit_hook)
```

需要留意的两个约束：

1. **签名必须匹配事件**：`PreToolUse` 是 `(block)`，`PostToolUse` 是 `(block, output)`，参数个数不对会在运行时 `TypeError`；
2. **位置决定行为**：审计要覆盖所有调用（包括被拒绝的），就注册在 `permission_hook` 之前且返回 `None`；只有想拦截时才返回非 `None`。

## 3.8 与消息协议的衔接

钩子返回拒绝并不抛异常，而是走第二章确立的规则：**补一条 `is_error: True` 的 `tool_result` 再 `continue`**。这样模型能看到拒绝原因并调整方案，同时守住第一章 1.5 节的 `tool_use` / `tool_result` 配对协议。

`Stop` 事件还提供了一种"强制继续"能力：钩子返回文本后，主循环把它作为 user 消息注入并重新请求模型。这可以用于"本轮还有未完成任务，提醒模型继续"，但当前示例中的 `summary_hook` 只统计、不注入。

## 3.9 当前实现的边界

对照 ROADMAP 第 03 章的设计要点，本章只完成了"事件总线 + 两个核心钩子"，以下能力尚未实现：

| 设计要点 | 现状 |
|---|---|
| 结构化决策 `allow / deny / ask` | 只有"返回原因字符串 = 拒绝 / 返回 None = 放行"，确认逻辑硬编码在 `permission_hook` 里 |
| 权限模式（default / acceptEdits / plan / bypassPermissions） | 未实现 |
| 钩子配置化（文件声明规则） | `PERMISSION_RULES` 仍是代码常量 |
| 钩子异常隔离 | 任一钩子抛异常会直接终止 REPL；`trigger_hooks` 遇到未注册事件名会 `KeyError` |
| `UserPromptSubmit` 返回值注入 | `main.py` 调用后丢弃返回值，注入能力实际未接通 |
| `PostToolUse` 多钩子协作 | 只注册了 `large_output_hook`，且阈值 100 万字符高于 `run_bash` 的 5 万截断上限，永远不触发 |

另外几处已知的小问题：`ask_user` 在非交互环境（管道 / CI）下 `input()` 会抛 `EOFError`；`DENY_LIST` 仍是子串匹配，`echo sudo` 会被误杀；`WORKDIR` 在 `tools.py`、`loop.py`、`hooks.py` 各定义了一份。

## 3.10 手工验收清单

```text
1. 正常工具调用         → 打印 [HOOK] 调用信息，结果正常回灌
2. 未知工具名           → 模型收到 Error: Unknown tool '...'，会话不中断
3. 缺必填参数           → 模型收到 Error: missing required parameter(s): ...，不执行
4. 工作区外写文件       → 弹出 [permission] 提示，n 后收到 permission denied
5. bash 提交 sudo       → 直接 [blocked]，不询问
6. bash 提交 rm 命令    → 只询问一次，y 才执行
7. 模型输出纯文本结束   → 打印 [HOOK] Stop 统计，本轮结束
```
