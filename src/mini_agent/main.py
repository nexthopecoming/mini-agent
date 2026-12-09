from mini_agent.loop import agent_loop
from mini_agent.hooks import trigger_hooks

# readline 存在时用彩色提示符：\001...\002 包裹 ANSI 转义序列，
# 告知 readline 这些字节不占显示宽度，避免长输入换行时光标错位；
# 无 readline 的平台（如 Windows）退回纯文本提示符，避免控制字符被原样打印
try:
    import readline  # noqa: F401
    PROMPT = "\001\033[36m\002 input >> \001\033[0m\002"
except ImportError:
    PROMPT = " input >> "


def main():
    print("Agent loop")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            query = input(PROMPT)
        except (EOFError, KeyboardInterrupt):
            break

        if not query.strip():
            continue

        if query.strip().lower() in ("q", "exit"):
            break

        trigger_hooks("UserPromptSubmit", query)
        history.append({"role": "user", "content": query})
        agent_loop(history)

        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if getattr(block, "type", None) == "text":
                    print(block.text)

        print()

if __name__ == "__main__":
    main()