# mini-agent 学习文档

本目录是 mini-agent 的配套教程，按"先会跑、再读懂、后改进"的顺序组织。每一章都对应仓库中一个明确的代码状态，建议边读文档边切到对应提交对照源码。

## 章节目录

| 章节 | 文档 | 主题 | 状态 |
|---|---|---|---|
| 第零章 | [00-uv-setup-and-usage.md](./00-uv-setup-and-usage.md) | uv 安装、项目初始化、`uv run` 工作流 | ✅ 已完成 |
| 第一章 | [01-design-and-core-implementation.md](./01-design-and-core-implementation.md) | 整体架构与核心实现（消息协议、agent 循环、工具执行） | ✅ 已完成 |
| 第二章 | [02-safety.md](./02-safety.md) | 执行前校验、命令确认与安全边界设计 | ✅ 已完成 |
| 第三章 | [03-permission-hooks.md](./03-permission-hooks.md) | 生命周期钩子、权限钩子链 | ✅ 已完成 |
| 第四章 | 04-robustness.md（计划） | 异常保护、轮次上限、优雅中断、配置延迟初始化 | 📝 计划中 |
| 第五章 | 05-output-and-context.md（计划） | 退出码与截断标记、shell 状态保持、历史上下文管理 | 📝 计划中 |
| 第 06–18 章 | [ROADMAP.md](./ROADMAP.md) 第二部分 | 计划模式、上下文压缩、记忆、技能、子代理/团队、工作流、任务调度、MCP、外壳、目标循环（13 个进阶设计章节） | 📝 规划中 |

> 后续任务拆解、第二部分（第 06–18 章）的目标 / 前置依赖 / 设计要点 / 最小交付和进度跟踪见 [ROADMAP.md](./ROADMAP.md)。

## 阅读顺序建议

1. **第零章**搭好环境，能用 `uv run mini-agent` 启动程序；
2. **第一章**通读一遍建立全貌，重点理解 1.5 节的消息协议和 1.7 节的主循环，再回到源码逐行对照；
3. 第一章末尾（1.11 节）列出的 8 条已知局限，就是后续章节要逐个解决的问题清单。

## 对照源码阅读

每章对应的代码提交、完整 hash 与 `git checkout` 对照命令统一写在**该章章首的引用块**里，不在本索引重复维护。例如第一章对应提交 `e70cf36`，翻到[第一章章首](./01-design-and-core-implementation.md)即可看到完整的切换命令和注意事项。

## 章节与代码的对应关系

| 代码文件 | 主要在哪个章节讲解 |
|---|---|
| `pyproject.toml` / `uv.lock` | 第零章 |
| `src/mini_agent/main.py`（REPL、提示符） | 第一章 1.3、1.10 节 |
| `src/mini_agent/loop.py`（agent 核心） | 第一章 1.4–1.9 节，第三章 |
| `src/mini_agent/tools.py`（工具、参数校验、权限规则） | 第二章、第三章 |
| `src/mini_agent/hooks.py`（生命周期钩子） | 第三章 |
| `.env` / `.env.example` / `.gitignore` | 第零章 0.8、0.10 节，第一章 1.4 节 |
