# 第零章 开发环境准备：uv 安装与项目初始化

本篇面向第一次接触 uv 的读者，讲清三件事：**怎么装 uv、怎么用它初始化一个 Python 项目、`uv run` 到底做了什么**，最后给出从零复现 mini-agent 的完整命令序列。

## 0.1 uv 是什么

uv 是 Astral 出品的 Python 工具链（Rust 编写），用一个命令替代了过去一整套工具：

| 传统工具 | uv 中的对应 |
|---|---|
| pyenv | `uv python install/list`（管理 Python 解释器本身） |
| venv / virtualenv | 自动创建和管理 `.venv` |
| pip | `uv pip` / `uv add` / `uv sync`（安装依赖） |
| pip-tools / poetry 的 lock | `uv.lock`（依赖锁定与复现） |
| pipx | `uvx`（一次性运行 CLI 工具） |

核心特点：快、默认行为统一、一条命令覆盖"解释器 → 虚拟环境 → 依赖 → 运行"全流程。

## 0.2 安装 uv

macOS 上两种常用方式（本机使用 Homebrew 方式，版本 0.13.7）：

```bash
# 方式一：Homebrew
brew install uv

# 方式二：官方安装脚本（Linux/macOS 通用）
curl -LsSf https://astral.sh/uv/install.sh | sh
```

验证安装：

```bash
uv --version
# uv 0.13.7 (Homebrew 2026-11-03 aarch64-apple-darwin)
```

升级用 `uv self update`（官方脚本安装）或 `brew upgrade uv`（Homebrew 安装）。

## 0.3 初始化一个新项目

mini-agent 使用的是**可安装包的 src 布局**，对应初始化命令：

```bash
uv init --package mini-agent
cd mini-agent
```

`--package` 是关键参数：它会生成一个带 `pyproject.toml`、可以被构建和安装的包项目（而不是只有一个脚本的松散目录）。生成结果：

```
mini-agent/
├── .python-version          # 固定本项目使用的 Python 版本
├── README.md
├── pyproject.toml           # 项目元信息、依赖、构建后端、命令入口
└── src/
    └── mini_agent/
        └── __init__.py      # 包标记，含一个示例函数
```

`uv init` 的几种形态按需选择：

| 参数 | 产物 | 适用场景 |
|---|---|---|
| `--app`（默认） | 应用项目 | 自己运行的程序、服务 |
| `--package` | src 布局的可安装包 | 需要命令入口、要被安装/发布（本项目用这个） |
| `--lib` | 库项目骨架 | 发布到 PyPI 给别人 import |
| `--bare` | 只有一个 `pyproject.toml` | 手动搭结构 |
| `--script` | 单个 `.py` 文件 + 内联依赖 | 一次性脚本 |

## 0.4 Python 解释器管理

uv 可以直接下载和管理 Python 版本，不需要系统自带 Python：

```bash
uv python install 3.12     # 下载安装 CPython 3.12
uv python list             # 查看本机可用的所有解释器
```

初始化时 uv 会生成 `.python-version` 文件（本项目内容就是 `3.12`），之后所有 uv 命令自动选用对应解释器；`pyproject.toml` 里的 `requires-python = ">=3.12"` 则声明兼容性约束。两者配合：**`.python-version` 定实际用哪个，`requires-python` 定允许的范围**。

## 0.5 添加依赖：一条命令完成四件事

```bash
uv add anthropic
```

这一条命令背后自动完成：

1. 如果 `.venv` 不存在，自动创建虚拟环境；
2. 把 `anthropic>=...` 写入 `pyproject.toml` 的 `dependencies`；
3. 解析完整依赖树，生成/更新 `uv.lock`（钉死每个包的精确版本和哈希）；
4. 把包装进 `.venv`。

本项目的依赖对应：

```bash
uv add anthropic python-dotenv
```

> 注意：mini-agent 当前 `pyproject.toml` 里写的是 `dotenv`，那是一个 1.8KB 的空壳转发包，真正的库叫 `python-dotenv`（两者都提供 `from dotenv import load_dotenv`）。新项目请直接依赖 `python-dotenv`。

其他常用依赖操作：

```bash
uv add --dev ruff pytest   # 开发依赖，进 [dependency-groups]，生产环境不装
uv remove anthropic        # 移除依赖并同步更新 lock
uv sync                    # 按 uv.lock 精确安装（clone 项目后第一步）
uv sync --frozen           # CI 用：lock 与 pyproject 不一致就报错，绝不偷偷更新
uv lock --upgrade          # 在约束范围内刷新所有包到最新版本
```

## 0.6 `pyproject.toml` 与 `uv.lock` 的分工

两个文件回答不同的问题，**都要提交 git**（`.venv` 不提交）：

- `pyproject.toml`：人手维护的**需求声明**，写的是宽松约束，如 `anthropic>=2.14.0`；
- `uv.lock`：uv 自动生成的**解析结果**，记录全量依赖树（本项目 2 个直接依赖 → 锁定 20 个包）的精确版本和哈希。

有了 lock，任何人在任何机器上 `uv sync` 装出来的环境逐字节一致。只声明不锁定，就会出现"在我机器上能跑"的版本漂移问题。

## 0.7 `uv run`：在项目环境里运行

这是日常使用频率最高的命令：

```bash
uv run python -c "print('hello')"   # 用项目 .venv 里的 python
uv run pytest                       # 运行 venv 中安装的工具
uv run mini-agent                   # 运行 pyproject 里声明的命令入口
```

`uv run <命令>` 执行前会做两件事：

1. **环境自检**：确认 `.venv` 存在且与 lock 同步，缺了就自动补装；
2. **自动加载 `.env`**：把项目根目录 `.env` 的环境变量注入进程（可用 `--no-env-file` 关闭，或 `--env-file 路径` 指定别的文件）。mini-agent 正是靠这个特性，在 `uv run mini-agent` 时自动拿到 `MODEL_ID` 等配置。

与之相关的 `uvx` 用于**一次性运行**未安装的 CLI 工具，用完即走、不污染项目依赖：

```bash
uvx ruff check src/        # 临时下载 ruff 做代码检查
```

## 0.8 从零复现 mini-agent 的完整序列

**场景 A：在新机器上拉取已有项目**

```bash
git clone <repo> mini-agent
cd mini-agent
uv sync                                   # 按 uv.lock 建 .venv 并安装全部依赖
cp .env.example .env                      # 准备环境变量文件
# 编辑 .env，填入 MODEL_ID、ANTHROPIC_AUTH_TOKEN、ANTHROPIC_BASE_URL
uv run mini-agent                         # 启动；输入 q 或 exit 退出
```

**场景 B：从零搭建一模一样的骨架**

```bash
uv init --package mini-agent
cd mini-agent
uv add anthropic python-dotenv            # 生成 pyproject + uv.lock + .venv
mkdir -p src/mini_agent                   # 已有，按需添加模块
# 在 pyproject.toml 中声明命令入口：
#   [project.scripts]
#   mini-agent = "mini_agent.main:main"
uv sync                                   # 入口改动后必须重新 sync 生成 .venv/bin/mini-agent
uv run mini-agent
```

## 0.9 常用命令速查表

| 操作 | 命令 |
|---|---|
| 初始化包项目 | `uv init --package <名称>` |
| 安装 Python | `uv python install 3.12` |
| 加运行时依赖 | `uv add <包名>` |
| 加开发依赖 | `uv add --dev <包名>` |
| 按 lock 同步环境 | `uv sync` |
| 升级锁定版本 | `uv lock --upgrade` |
| 运行项目内命令 | `uv run <命令>` |
| 一次性运行外部工具 | `uvx <工具>` |
| 查看依赖树 | `uv tree` |

## 0.10 新手常见坑

1. **改了 `pyproject.toml` 的入口或依赖后命令不生效**：重新跑一次 `uv sync`，入口脚本和环境才会重建。
2. **找不到自己装的命令**：全局 `python` 不在项目环境里，统一用 `uv run ...`，或先 `source .venv/bin/activate`。
3. **`.env` 不生效**：确认文件在项目根目录；用 `uv run --no-env-file` 可排查是否是加载问题。
4. **提交了不该提交的文件**：`.venv/`、`.env` 必须进 `.gitignore`；`uv.lock` 反而要提交。
5. **包内导入报错 `No module named 'xxx'`**：src 布局下模块间导入要带包名，写 `from mini_agent.loop import agent_loop`，不能写 `from loop import ...`。

环境就绪后，进入[第一章](./01-design-and-core-implementation.md)看 mini-agent 的架构与核心实现。
