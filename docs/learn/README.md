# mini-agent 学习文档

本目录是 mini-agent 的配套教程，按"先会跑、再读懂、后改进"的顺序组织。每一章都对应仓库中一个明确的代码状态，建议边读文档边切到对应提交对照源码。

## 章节目录

| 章节 | 文档 | 主题 | 状态 |
|---|---|---|---|
| 第零章 | [00-uv-setup-and-usage.md](./00-uv-setup-and-usage.md) | uv 安装、项目初始化、`uv run` 工作流 | ✅ 已完成 |
| 第一章 | [01-design-and-core-implementation.md](./01-design-and-core-implementation.md) | 整体架构与核心实现（消息协议、agent 循环、工具执行） | ✅ 已完成 |
| 第二章 | 02-robustness.md（计划） | 异常保护、轮次上限、优雅中断、配置延迟初始化 | 📝 计划中 |
| 第三章 | 03-output-and-context.md（计划） | 退出码与截断标记、shell 状态保持、历史上下文管理 | 📝 计划中 |
| 第四章 | 04-safety.md（计划） | 命令执行确认机制、安全边界设计 | 📝 计划中 |

## 阅读顺序建议

1. **第零章**搭好环境，能用 `uv run mini-agent` 启动程序；
2. **第一章**通读一遍建立全貌，重点理解 1.5 节的消息协议和 1.7 节的主循环，再回到源码逐行对照；
3. 第一章末尾（1.11 节）列出的 8 条已知局限，就是后续章节要逐个解决的问题清单。

## 对照源码阅读

第一章描述的实现对应提交 `e70cf36`（完整 hash：`e70cf3628502090f0e9d7a64f06b58c4bba34e81`）：

```bash
git checkout e70cf36      # 切到该版本对照阅读（detached HEAD）
git checkout master       # 读完切回分支
```

注意 `docs/` 目录在该提交之后才加入，因此这个提交里只有实现代码，不含本文档。

## 章节与代码的对应关系

| 代码文件 | 主要在哪个章节讲解 |
|---|---|
| `pyproject.toml` / `uv.lock` | 第零章 |
| `src/mini_agent/main.py`（REPL、提示符） | 第一章 1.3、1.10 节 |
| `src/mini_agent/loop.py`（agent 核心） | 第一章 1.4–1.9 节 |
| `.env` / `.env.example` / `.gitignore` | 第零章 0.8、0.10 节，第一章 1.4 节 |
