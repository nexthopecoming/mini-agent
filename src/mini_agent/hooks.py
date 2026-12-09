from mini_agent.tools import TOOL_SCHEMAS, check_input, PERMISSION_RULES, ask_user, DENY_LIST
from pathlib import Path

WORKDIR = Path.cwd()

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

def check_rules(tool_name: str, args: dict) -> str | None:
    for rule in PERMISSION_RULES:
        if tool_name in rule["tools"] and rule["check"](args):
            return rule["message"]
    return None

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

def check_tool_schema_hook(block):
    schema = TOOL_SCHEMAS.get(block.name)
    if schema is None:
        return f"Unknown tool '{block.name}'"
    return check_input(schema, block.input)

def log_hook(block):
    args_preview = str(list(block.input.values())[:2])[:60]
    print(f"\033[90m[HOOK] {block.name}({args_preview})\033[0m")
    return None

def large_output_hook(block, output):
    if len(str(output)) > 1000000:
        print(f"\033[33m[HOOK] Large output from {block.name}: {len(str(output))} chars\033[0m")
    return None

def context_inject_hook(query:str):
    print(f"\033[90m[HOOK] UserPromptSubmit: working in {WORKDIR}\033[0m")
    return None

def summary_hook(messages: list):
    tool_count = sum(1 for m in messages 
            for b in (m.get("content") if isinstance(m.get("content"), list) else [])   
            if isinstance(b, dict) and b.get("type") == "tool_result")
    print(f"\033[90m[HOOK] Stop: session used {tool_count} tool calls\033[0m")
    return None

register_hook("UserPromptSubmit", context_inject_hook)
register_hook("Stop", summary_hook)
register_hook("PreToolUse", log_hook)
register_hook("PreToolUse", check_tool_schema_hook)
register_hook("PreToolUse", permission_hook)
register_hook("PostToolUse", large_output_hook)



