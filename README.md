# cc-switch-cli（`ccsw`）

[CC Switch](https://github.com/farion1231/cc-switch) 的**无图形界面命令行实现**，用于在 SSH / 无桌面环境中管理：

- **Claude Code** —— 供应商（API 中转/官方登录）切换，直接改写 `~/.claude/settings.json`
- **Antigravity CLI（`agy` / 反重力）** —— 官方登录卡与第三方 Key 卡的配置与启动
- **多 Antigravity 账号** —— 账号收录、切号、额度查询，以及**额度耗尽自动切换 / 重置切回主账号 / 启动前预检**（upstream 只有手动切号，自动轮换是本项目增强）
- **环境检测** —— `ccsw detect` 扫描已装 AI CLI/版本、Claude/agy 登录态、常见 Key 环境变量（脱敏）与 CC Switch 存储摘要，并给出导入建议
- **终端仪表盘** —— `ccsw tui` 用 curses 在一个界面里查看/切换供应商、agy 卡与账号，刷新额度

供应商存储与 CC Switch 兼容：`~/.cc-switch/config.json`（`MultiAppConfig` v2，0600）。
切换语义对齐 CC Switch **v4.0.44** 源码（见[语义对照](#语义对照upstream-v4044)）。

- 纯 Python 3 标准库，单文件，无第三方依赖
- 写盘前自动备份（`settings.json.ccsw-backup-<时间戳>`）
- agy Key 卡的 Key 只经环境变量传给子进程：不写盘、不进命令行
- 本工具是独立的第三方实现，与 CC Switch 作者无关；行为规则参考其 MIT 许可源码重新实现

## 环境要求

- Python 3.10+
- Linux / macOS（用到 `fcntl`、符号链接；不支持 Windows）

## 安装

```bash
git clone https://github.com/fire-emblem/cc-switch-cli.git
install -m 755 cc-switch-cli/ccsw ~/.local/bin/ccsw
ccsw --help
```

确保 `~/.local/bin` 在 `PATH` 中。

## 快速开始：Claude Code

```bash
# 1. 用当前 settings.json 初始化供应商库（含 live-snapshot 与 official 两张卡）
ccsw init

# 2. 添加供应商（第三方中转）
ccsw add --name DeepSeek --base-url https://api.deepseek.com/anthropic \
     --auth-token sk-xxx --model deepseek-chat \
     --env CLAUDE_CODE_DISABLE_ARTIFACT=1

# 或把当前 shell 里的 ANTHROPIC_* 环境变量抓成一张卡
ccsw add --name 当前环境 --from-env

# 3. 查看/预览/切换
ccsw list
ccsw diff DeepSeek     # 预览会写入的变更（敏感值打码，不写盘）
ccsw use DeepSeek      # 写 settings.json（自动备份）
ccsw current
```

> 注意：`ccsw` 只改 `settings.json`；shell 里 export 的 `ANTHROPIC_*` 变量仍会覆盖/影响新会话。
> 要让 `ccsw` 完整接管，请把这些 export 从 shell 配置中移除。

## 快速开始：Antigravity CLI（agy / 反重力）

```bash
# 1. 从真实 ~/.gemini/antigravity-cli/settings.json 导入官方登录卡
ccsw agy init

# 2. 按官方登录启动（模型以 --model 传给本次会话）
ccsw agy run default
ccsw agy run default -- --dangerously-skip-permissions   # 透传 agy 参数

# 3. 第三方 Key 卡（中转需兼容 Gemini 协议）
ccsw agy add --name Relay --api-key sk-xxx \
     --endpoint https://relay.example --model "Gemini 3.8 Flash (Medium)"
ccsw agy use Relay
ccsw agy run Relay

# 4. 多账号与额度（官方登录）
ccsw agy account capture --primary   # 收录当前登录账号为主账号
#   换另一个 Google 账号登录 agy 后，再 capture 一次即可添加
ccsw agy quota                       # 查询当前账号额度（agy -p /usage）
ccsw agy auto                        # 5h 额度耗尽时自动切到有额度的账号
ccsw agy auto --watch --interval 300 # 常驻监听；主账号重置后自动切回

# 5. 环境检测与终端仪表盘
ccsw detect                          # AI CLI/版本、登录态、Key(脱敏)、存储摘要
ccsw tui                             # 交互式仪表盘（1/2/3/4 切换面板，Tab 循环）
```

模型显示名可用 `agy models` 查询（第一列是 CLI 别名，**第二列**才是可写入配置的显示名）。

## 命令参考

### Claude Code

| 命令 | 说明 |
|---|---|
| `ccsw init [--force]` | 用当前 live 配置初始化供应商库 |
| `ccsw list` / `ls` | 列出供应商（`*` 为当前） |
| `ccsw current` | 当前供应商及 live 一致性 |
| `ccsw show <ref> [--reveal]` | 查看供应商配置（默认隐藏敏感值） |
| `ccsw diff <ref>` | 预览切换改动（不写盘） |
| `ccsw use <ref>` / `switch` | 切换供应商（备份 + 写 settings.json） |
| `ccsw add --name ...` | 添加供应商（支持 `--file`、`--from-env` 与各类 env 快捷参数） |
| `ccsw remove <ref>` / `rm` | 删除供应商（不改 live） |
| `ccsw path` | 显示存储/目标文件路径 |

`<ref>` 可以是供应商 id 或完整名称。

### 通用

| 命令 | 说明 |
|---|---|
| `ccsw detect [--json]` | 环境检测：AI CLI/版本、登录态、Key（脱敏）、存储摘要与建议 |
| `ccsw tui` | 终端仪表盘（只读 + 基础切换操作，需交互终端） |

### Antigravity CLI

| 命令 | 说明 |
|---|---|
| `ccsw agy init [--force]` | 从真实 agy settings 导入官方卡（仅当有 `model`） |
| `ccsw agy list` / `ls` | 列出 agy 供应商 |
| `ccsw agy current` | 当前卡及模式（官方 / Key / 原生） |
| `ccsw agy show <ref> [--reveal]` | 查看配置（默认隐藏敏感值） |
| `ccsw agy add --name ...` | 添加卡：`--api-key`/`--endpoint`/`--model`/`--official`/`--file` |
| `ccsw agy use <ref>` | 设为当前卡（Key 卡会准备私有目录） |
| `ccsw agy run [--no-auto] <ref> [-- 参数...]` | 按该卡启动 agy；官方卡默认启动前预检额度 |
| `ccsw agy remove <ref>` | 删除卡（**保留**私有目录与会话记录） |
| `ccsw agy account capture [--label N] [--primary]` | 收录 agy 当前登录账号 |
| `ccsw agy account list` / `ls` | 列出已收录账号与缓存额度 |
| `ccsw agy account use [--force] <ref>` | 切换 agy 登录账号（会先收录当前账号） |
| `ccsw agy account primary <ref>` | 设为主账号（重置后切回目标） |
| `ccsw agy account remove <ref>` | 从账号库删除（不影响 agy 登录） |
| `ccsw agy quota [--json] [--account <ref>]` | 查询官方额度（`agy -p /usage`） |
| `ccsw agy auto [--dry-run] [--watch] ...` | 按额度自动切换账号 |

## 切换语义（Claude Code）

镜像 upstream `live/floor.rs`、`live/project/claude.rs`、`services/provider/claude_direct.rs`：

- **关键字段（floor）**：请求地址、凭据、模型名、协议选择器等。切换时全部清空，再写目标供应商的。
  - 顶层：`model`、`apiKeyHelper`、`fallbackModel`、`modelOverrides` 等
  - `env`：`ANTHROPIC_*`、`AWS_*`、`VERTEX_REGION_*` 前缀、`CLAUDE_CODE_USE_*` 协议选择器、`CLAUDE_CODE_SKIP_*_AUTH` 等
- **供应商独有字段**：上游兼容开关与窗口值。切入时写入；切走时只删「上一家带进来、值没被改过」的。
- **墓碑（hot unset）**：运行中的 Claude Code 会把 `env` 增量合并进进程，删键不会让旧值失效。
  因此切换时把这些键先写成 `""`（约 10 秒后自动删除），让开着的会话立即丢弃旧值。
  延迟可用 `CCSW_TOMBSTONE_TTL` 调整；崩溃残留会在下次运行本工具时自动清理。
- **残留清理**：旧预设写入的有害窗口值（如 `CLAUDE_CODE_MAX_CONTEXT_TOKENS=262144`）会被清除。
- **用户键**：`hooks`、`permissions`、`statusLine`、`http_proxy` 等不在 floor 里的键**原样保留**。

## 切换语义（Antigravity）

镜像 upstream `agy_config.rs`、`services/provider/agy_direct.rs`：

- **官方登录卡**（`category: official`）：**不写**真实 `settings.json`（仅启动时以 `--model=<显示名>` 生效）。
- **Key 卡**（`settingsConfig.env.GEMINI_API_KEY` 非空）：
  - 私有目录 `~/.cc-switch/agy/<供应商目录名>/` 下写 `antigravity-cli/settings.json`
    （`{"modelProvider":"gemini","model":"<显示名>"}`，0600，**不含 Key**）
  - `config` 软链接到共享的 `~/.gemini/config`（MCP、Skills、提示词共享）
  - 启动：`agy --gemini_dir=<私有目录>`，`GEMINI_API_KEY` / `GOOGLE_GEMINI_BASE_URL`
    仅通过环境变量传入这一个进程；卡上没填端点时清除同名环境变量
- 校验：值必须是单行字符串；填了端点必须有 Key；无 Key 按原生登录处理。
- 不安全的供应商 id（非 `[A-Za-z0-9_.-]`）会按 upstream 规则转成 `<前缀>-<16位哈希>` 目录名，保证跨版本稳定。

## 多 Antigravity 账号与额度自动切换

上述语义对应 upstream 的「授权中心」与额度查询。upstream **没有**自动切换逻辑，本工具补充了：

- **账号收录与切号**：agy 只有一份全局登录。本工具按 upstream 的授权中心语义，把每个账号的整份凭据保存在
  `~/.cc-switch/headless/agy-accounts.json`（0600），切号 = 原子覆盖 agy 的登录存储。
  本仓库按 Linux 的 agy 文件存储实现：`~/.gemini/antigravity-cli/antigravity-oauth-token`；
  macOS/Windows 的钥匙串存储暂不支持。
- **额度查询**：镜像 upstream，运行 `agy -p /usage --output-format json`（清掉 `GEMINI_API_KEY` /
  `GOOGLE_GEMINI_BASE_URL`，避免 agy 改走 Key 模式），解析 Gemini 组与 Claude/GPT 组的 5h / 每周额度。
  与 upstream 相同，**只有当前登录的账号能查**；其他账号只能看上次缓存或按重置时间推断。
- **自动切换**（`ccsw agy auto`）：
  - 触发：当前卡片模型所属分组的 **5h 额度耗尽**（`--min-remaining` 可提前到剩余低于阈值）；
  - 候选：默认「切换 + 查额度」逐個探测，选到真正可用的账号（`--no-probe` 则只看缓存）；
  - 切回：主账号的 5h 重置时间过后自动探测并切回（`--no-switch-back` 可关闭）；
  - 启动前预检：`ccsw agy run` 启动官方卡前快速检查（缓存新鲜且可用则 0 额外耗时），
    `--no-auto` 可跳过；
  - 常驻：`ccsw agy auto --watch --interval 300`；
  - 安全：记录/切号前会先收录当前 live 令牌（保住续期后的 token）；检测到**同一 HOME 下运行中的 agy**
    时默认拒绝切换（`--force` 强制）。运行中的会话不会热切号，续期可能把旧令牌写回。
- 额度缓存 TTL 默认 120 秒（`CCSW_AGY_QUOTA_TTL`），过期后重新查询。

## 环境检测（ccsw detect）

只读扫描当前用户环境，输出四类信息与操作建议：

- **AI CLI**：`claude`、`codex`、`gemini`、`agy`、`opencode`、`grok`、`qwen`、`crush`、`kimi`、`dsh`、`pi` 是否安装及 `--version`；
- **登录态**：Claude Code（`oauthAccount` 身份、凭据文件是否存在）、agy（登录令牌邮箱）、当前供应商/卡片；
- **环境变量**：`ANTHROPIC_*`、`OPENAI_API_KEY`、`GEMINI_API_KEY`、`GOOGLE_API_KEY`、`DEEPSEEK_API_KEY` 等 Key **只显示是否设置与长度，不显示值**；模型/地址类非敏感变量显示值；
- **存储摘要**：供应商库、agy 账号库、令牌路径、当前指针、运行中的 agy 进程。

`--json` 输出结构化结果。检测不读取其他用户/其他 HOME，也不读取 Key 明文。

## 终端仪表盘（ccsw tui）

需在交互终端（TTY）运行，4 个面板：

1. **Claude 供应商** —— 当前供应商与列表；Enter 切换
2. **agy 卡** —— 官方/Key 卡；Enter 设为当前卡，`g` 直接启动 agy
3. **agy 账号** —— 多账号、主账号标记；Enter 切换登录账号
4. **额度** —— 当前账号的 5h/每周额度与重置倒计时；`r` 在后台线程刷新（约 8 秒，不阻塞界面）

`↑↓/jk` 选择、`Tab`/`1-4` 切面板、`Enter` 执行、`d` 打开检测结果、`q` 退出。
切换前会检查运行中的 agy 并在状态栏显示错误；编辑配置等复杂操作仍走命令行。

## 环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `CCSW_STORE` | `~/.cc-switch/config.json` | 供应商库路径 |
| `CCSW_CLAUDE_SETTINGS` | `~/.claude/settings.json`（兼容旧 `claude.json`） | Claude 切换目标 |
| `CCSW_STATE_DIR` | `~/.cc-switch/headless` | 本工具辅助状态（锁、墓碑标记） |
| `CCSW_TOMBSTONE_TTL` | `10` | 墓碑删除延迟（秒） |
| `CCSW_AGY_SETTINGS` | `~/.gemini/antigravity-cli/settings.json` | 真实 agy 配置（只读） |
| `CCSW_AGY_CONFIG_DIR` | `~/.gemini/config` | agy 共享配置目录（软链目标） |
| `CCSW_AGY_PROFILES` | `~/.cc-switch/agy` | agy Key 卡私有目录的上级目录 |
| `CCSW_AGY_TOKEN` | `~/.gemini/antigravity-cli/antigravity-oauth-token` | agy 官方登录令牌（切号目标） |
| `CCSW_AGY_ACCOUNTS` | `~/.cc-switch/headless/agy-accounts.json` | 多账号凭据库 |
| `CCSW_AGY_QUOTA_TTL` | `120` | 额度缓存有效期（秒） |

## 语义对照（upstream v4.0.44）

| upstream 文件 | 对应规则 |
|---|---|
| `src-tauri/src/provider.rs` | `Provider` / `ProviderManager` 结构与 JSON 字段 |
| `src-tauri/src/app_config.rs` | `MultiAppConfig` v2（`{"version":2,"claude":{...},"agy":{...}}`） |
| `src-tauri/src/database/migration.rs` | CC Switch 首次启动从 `config.json` 迁移进 SQLite 的条件与字段 |
| `src-tauri/src/live/floor.rs` | Claude 关键字段 / 独有字段清单 |
| `src-tauri/src/live/project/claude.rs` | 投影、墓碑、残留清理 |
| `src-tauri/src/services/provider/claude_direct.rs` | 切换写盘流程、墓碑 TTL |
| `src-tauri/src/agy_config.rs` | agy 私有目录、`--gemini_dir`、软链、目录名哈希 |
| `src-tauri/src/services/provider/agy_direct.rs` | 官方卡 / Key 卡判定与启动参数 |

## 安全说明

- 供应商库与写出的配置均为 **0600**；每次写 `settings.json` 前创建备份。
- agy Key 卡的 Key 不写入任何文件、不出现在命令行参数里，只经环境变量传给一次启动。
- `show` 默认对含 `TOKEN`/`KEY`/`SECRET`/`PASSWORD`/`AUTH` 的值打码，`--reveal` 才显示原文。
- 若曾运行 CC Switch GUI：它会把 `config.json` 迁移进 `cc-switch.db` 并归档 JSON，
  此后 GUI 与 `ccsw` 的存储不再同步。

## 已知限制

- 不支持 Windows。
- Claude 切换只管理 `settings.json`；shell 导出的同名变量优先级更高。
- Antigravity Key 卡要求上游兼容 **Gemini 协议**，不能把任意 OpenAI/Anthropic 端点当作 Gemini 使用。
- Antigravity 账号切换按 Linux 的**文件令牌**实现；macOS/Windows 的系统钥匙串存储暂不支持。
- 额度只能查「当前登录」的账号（upstream 同款限制）；其他账号依赖上次缓存 + 切换探测。
- 检测到同一 HOME 下运行中的 agy 时默认拒绝切号（`--force` 强制）；运行中的会话不会热切号。
- `detect` 只扫描当前用户已知位置和内置工具清单，不扫描其他用户/其他 HOME、不读取 Key 明文。
- `tui` 需要交互终端，只提供展示与基础切换；新增/编辑配置仍用命令行。
- 没有实现 CC Switch 的代理/故障转移、用量统计、MCP/Skills 管理等功能。

## License

MIT，见 [LICENSE](LICENSE)。行为规则参考 [farion1231/cc-switch](https://github.com/farion1231/cc-switch)（MIT，Copyright (c) 2025 Jason Young）。
