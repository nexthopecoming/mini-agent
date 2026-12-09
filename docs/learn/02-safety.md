# 第二章 mini-agent 的安全加固：执行前校验与人工确认

本章对应第一章 1.11 节的局限⑤：**黑名单只是尽力拦截，不是安全边界**。目标是在工具真正执行前加一道守卫——先把参数校验泛化到所有工具，再对危险命令硬拒绝，最后对需要人判断的操作做执行前确认。

> **对应代码版本**：本章描述的实现对应提交 `26a9689`
> （完整 hash：`26a9689b32908c237d06d0082c94e2c32df8abcf`，分支 `feat/tool-permission-guard`，提交时间 2026-12-09 00:56），改动集中在 `src/mini_agent/tools.py`（校验与权限模块）与 `src/mini_agent/loop.py`（接入点）。
>
> 想切到这个版本对照阅读：
>
> ```bash
> git checkout 26a9689      # 进入 detached HEAD（分离头指针）状态，只读查看即可
> git checkout feat/tool-permission-guard   # 看完后切回分支
> ```

## 2.1 为什么要做执行前检查

第一章的实现里，防线只有 `run_bash` 内部一行子串匹配：

```python
dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
if any(d in command for d in dangerous):
    return "Error: Dangerous command blocked"
```

它有两个结构性问题：

1. **位置不对**：检查发生在函数内部，意味着"已经决定要执行了"才检查，其它工具（`write_file`、`edit_file`）完全没有对应的守卫；
2. **方式不对**：子串匹配挡不住 `rm -rf ~`、`cat /etc/passwd`、`echo x > ~/.zshrc` 这类真正危险的操作，却能误伤 `echo sudo`、`grep "rm "` 这类无害命令。

因此本章把安全逻辑从"工具内部"上提到"工具执行之前"，形成一个独立的守卫层。

## 2.2 威胁模型：模型能动的手就是工具能做的事

先明确这个守卫层能防什么、不能防什么：

- 模型本身不能执行任何操作，它唯一的动作是发 `tool_use`；
- 所以**模型的能力边界 = 工具集合的能力边界**。只要 `bash` 还在，`cat`、重定向、`curl` 都等于"任意读写 + 任意网络"；
- 守卫层的目标不是让 agent 变安全沙箱，而是**让危险操作在落地前被人看到并有机会拒绝**。

这也解释了为什么必须同时做"硬拒绝"和"人工确认"：前者拦掉明显不该出现的命令，后者把判断权交还给用户。

## 2.3 接入位置：守卫串在 handler 之前

`loop.py` 里每个 `tool_use` 的执行顺序被固定为四步：

```python
for block in tool_calls:
    handler = TOOL_HANDLERS.get(block.name)
    if handler is None:
        ...  # 未知工具：回灌 is_error

    error = check_input(TOOL_SCHEMAS[block.name], block.input)
    if error:
        ...  # 参数非法：回灌 is_error

    if not check_permission(block):
        ...  # 权限拒绝：回灌 is_error

    output = handler(**block.input)
```

完整决策流：

```mermaid
flowchart TD
    A[模型返回 tool_use] --> B{工具名已在 TOOL_HANDLERS?}
    B -- 否 --> E1["is_error: unknown tool"]
    B -- 是 --> C{"check_input：按 schema 校验参数"}
    C -- 失败 --> E2["is_error: 参数错误"]
    C -- 通过 --> D{"check_permission"}
    D -- "DENY_LIST 命中" --> E3["直接拒绝，不询问"]
    D -- "PERMISSION_RULES 命中" --> F["ask_user: y/N 交互确认"]
    F -- "n" --> E4["is_error: permission denied"]
    F -- "y" --> G["执行 handler"]
    D -- "无规则命中" --> G
    G --> H["tool_result 回灌，继续下一轮"]
```

三条路径——未知工具、参数非法、权限拒绝——都遵守第一章 1.5 节的配对协议：**必须补一条 `is_error: true` 的 `tool_result`**，然后 `continue` 跳过执行。跳过的是执行，不是配对义务。

## 2.4 参数校验：`check_input` 由 schema 驱动

第一章的校验写死了 `command`，导致 `read_file` 等工具被误判为非法输入。现在校验统一放到 `tools.py`，按每个工具自己的 `input_schema` 检查：

```python
def check_input(schema: dict, data: object) -> str | None:
    """按工具的 input_schema 校验参数，合法返回 None，否则返回错误信息。"""
    if not isinstance(data, dict):
        return "parameters must be an object"
    props = schema.get("properties", {})
    missing = [key for key in schema.get("required", []) if key not in data]
    if missing:
        return f"missing required parameter(s): {', '.join(missing)}"
    for key, value in data.items():
        if key not in props:
            return f"unknown parameter: {key}"
        expected = props[key].get("type")
        if expected == "string" and not isinstance(value, str):
            return f"parameter '{key}' must be a string"
        if expected == "integer" and not isinstance(value, int):
            return f"parameter '{key}' must be an integer"
    return None
```

`loop.py` 只用一行把它接进去：

```python
TOOL_SCHEMAS = {tool["name"]: tool["input_schema"] for tool in TOOLS}

error = check_input(TOOL_SCHEMAS[block.name], block.input)
```

好处是**校验规则和工具定义同源**：以后新增工具只要写进 `TOOLS`，校验自动生效，不会再出现"某个工具的参数被另一套规则检查"的问题。

## 2.5 硬拒绝：`DENY_LIST`

对于明确不该执行、也没必要询问用户的命令，直接拒绝：

```python
DENY_LIST = ["rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if=", "> /dev/sda"]

def check_deny_list(command: str) -> str | None:
    for pattern in DENY_LIST:
        if pattern in command:
            return f"Blocked: '{pattern}' is on the deny list"
    return None
```

它只作用于 `bash`，且在交互确认**之前**生效——命中即拒绝，不浪费一次用户输入。

配套的 `contains_destructive_command` 用正则识别"命令位置上出现的 `rm` / `del`"：

```python
DESTRUCTIVE_COMMAND_WORD = re.compile(
    r"(?i)(?:^|[;&|()\n])\s*(?:rm|del)(?=\s|$|[;&|()])"
)

def contains_destructive_command(command: str) -> bool:
    return bool(DESTRUCTIVE_COMMAND_WORD.search(command))
```

## 2.6 交互确认：`PERMISSION_RULES`

需要人判断的操作不直接拒绝，而是先问。规则被组织成一个可遍历的列表，每条规则声明"作用于哪些工具、什么条件触发、提示什么"：

```python
PERMISSION_RULES = [
    {
        "tools": ["read_file", "write_file", "edit_file"],
        "check": lambda args: not (WORKDIR / args.get("path", "")).resolve()
                              .is_relative_to(WORKDIR),
        "message": "Writing outside workspace",
    },
    {
        "tools": ["bash"],
        "check": lambda args: contains_destructive_command(args.get("command", ""))
                              or any(kw in args.get("command", "")
                                     for kw in ["rm ", "> /etc/", "chmod 777"]),
        "message": "Potentially destructive command",
    },
]
```

| 规则 | 触发条件 | 意图 |
|---|---|---|
| 工作区越界 | 解析后的路径不在 `WORKDIR` 下 | 阻止读写工作区之外的文件 |
| 破坏性命令 | 出现 `rm`/`del` 命令或重定向到 `/etc`、`chmod 777` | 把删除、系统配置修改交给用户拍板 |

匹配逻辑很短：

```python
def check_rules(tool_name: str, args: dict) -> str | None:
    for rule in PERMISSION_RULES:
        if tool_name in rule["tools"] and rule["check"](args):
            return rule["message"]
    return None
```

命中后由 `ask_user` 做一次 y/N 确认：

```python
def ask_user(tool_name: str, args: dict, reason: str) -> str:
    print(f"\n\033[33m[permission] {reason}\033[0m")
    print(f"   Tool: {tool_name}({args})")
    choice = input("   Allow? [y/N] ").strip().lower()
    return "allow" if choice in ("y", "yes") else "deny"
```

## 2.7 编排：`check_permission`

`check_permission` 把上述两段串起来，并作为 `loop.py` 的唯一入口：

```python
def check_permission(block) -> bool:
    if block.name == "bash":
        reason = check_deny_list(block.input.get("command", ""))
        if reason:
            print(f"\n\033[31m[blocked] {reason}\033[0m")
            return False

    reason = check_rules(block.name, block.input)
    if reason:
        decision = ask_user(block.name, block.input, reason)
        if decision == "deny":
            return False
    return True
```

语义是**默认放行、命中规则才干预**：没有规则覆盖的调用（如工作区内读文件）不会被额外打扰，这也和 ROADMAP 中"只读命令自动放行"的方向一致。

## 2.8 与消息协议的衔接

拒绝不是抛异常，而是回一条错误结果：

```python
if not check_permission(block):
    results.append({
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": f"Error: permission denied for {block.name}",
        "is_error": True,
    })
    continue
```

这样模型能看到"被拒绝了"以及原因所在的工具名，从而换方案，而不是让进程崩溃或对话 400。

## 2.9 当前实现的已知缺陷

本章实现可用，但离"完备"还有距离，以下问题按优先级记录：

| 级别 | 问题 | 说明 |
|---|---|---|
| 高 | `ask_user` 无异常兜底 | 非交互环境（管道、CI）下 `input()` 抛 `EOFError`，会直接终止进程；应捕获后按 deny 处理，`KeyboardInterrupt` 同理 |
| 高 | `bash` 可绕过文件边界 | 文件工具限制在 `WORKDIR`，但 `bash` 可用 `cat` / 重定向读写任意路径，当前只靠 `> /etc/`、`> /dev/` 两个关键词 |
| 中 | 规则误杀 | `DENY_LIST` 用子串匹配，`echo sudo`、`grep "rm "` 会被拦截或触发确认 |
| 中 | 危险命令名单重复 | `run_bash` 内部仍保留一份 `dangerous` 列表，与 `DENY_LIST` 内容不一致，应统一到一处 |
| 中 | `WORKDIR` 重复定义 | `tools.py` 与 `loop.py` 各定义一次，`loop.py` 那份无引用，属死代码 |
| 低 | 确认提示打印完整参数 | `write_file` 会把整篇内容（可能含密钥）刷到终端，建议截断展示 |
| 低 | `run_read` 的 `limit` 语义 | `0` 被当作假值忽略，负数会触发异常切片 |
| 低 | 文案不准确 | 读文件越界时也提示 "Writing outside workspace" |

对应 ROADMAP 中本章尚未落地的任务：`a`（本会话不再询问）选项、只读命令白名单分级，目前都还没有实现。

## 2.10 三层安全认知

学习这一章最容易被误解的地方，是把"加了几条规则"当成"变安全了"。需要分清三层：

1. **黑名单不是安全边界**。子串匹配可以被变量拼接（`r""m`）、别名、脚本文件轻松绕过，它的价值是"降低手滑概率"，不是"防恶意"；
2. **人工确认只是 human-in-the-loop**。用户在场才有意义；一旦无人值守（CI、后台任务），确认环节要么被跳过，要么阻塞，和沙箱无关；
3. **真正的隔离靠操作系统**：专用低权限用户、容器、macOS 的 Seatbelt（`sandbox-exec`）等，把"能读写什么"交给内核而不是字符串匹配。

本章实现的是第 1、2 层；第 3 层不在 mini-agent 的范围内，但需要知道它的存在，才不会对守卫层产生错误的信任。

## 2.11 手工验收清单

```text
1. 工作区内读文件         → 直接返回内容，无提示
2. 工作区外读文件         → 出现 [permission] 提示，n 后模型收到 permission denied
3. bash 提交 rm -rf 命令  → 出现确认提示，y 才执行
4. bash 提交 sudo 命令    → 直接打印 [blocked]，不询问
5. 模型传错参数（缺 path） → 收到 is_error 的 tool_result，进程不崩溃
6. 拒绝任意一条后         → 会话继续，模型能换方案
```

与第一章 1.11 节的局限对照：本章只解决了"执行前确认"这一层，① ⑧ 留给第 04 章（健壮性），③④⑥⑦ 留给第 05 章（输出与上下文）。下一章（第 03 章）会把这里的 `PERMISSION_RULES` 泛化成可插拔的 allow / deny / ask 钩子链。
