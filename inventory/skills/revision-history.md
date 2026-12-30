# Skills 重要修订记录

本表汇总有证据可查的项目结构调整和主要 Skill 更新，按日期倒序排列，最新记录在最上方。它是里程碑摘要，不替代各维护源的完整 Git 历史；每条尽量附上提交号或当时的登记记录。

| 日期 | 项目结构与治理 | Skill 修订/迁移 | 依据/证据 |
|---|---|---|---|
| 2026-12-30 | 按用户要求卸载第三方技能 `ccbaga-network` 并移除登记（策略合计 144 → 143 项，第三方 16 项，启用 122 项、`global` 101 项）；人读总表同步重生。 | 更新 `dsh-bridge-custom-tunnel`（HTML 入口页补 `Cache-Control: no-store`、补充 DSH 0.4.0-alpha.1 升级核查记录）与 `lark-shared`（新增“多应用 / 多租户诊断”）；同步补登两项指纹。 | 本次会话提交；`ccbaga-network` 目录 10 个文件删除，登记表与总表同步，指纹复核通过。 |
| 2026-12-30 | 按用户要求卸载并删除 2 项第一方全局技能（策略合计 146 → 144 项，第一方维护 129 → 127 项，启用 125 → 123 项）：`chatgpt-web-bridge`、`cnb-push`；未保留退役备份。 | `cnb-git` 将 `cnb-push` 的推送脚本内化为内置 `scripts/cnb-push.sh` 并更新调用与说明；两项技能的维护目录与公共池/宿主入口均已移除。 | 本次会话在 worktree `dsh-67e8b786-b04d` 执行并提交。 |
| 2026-12-26 | 修复 Windows 下单元测试 13 项失败与 `cn` 守护误报 | `test_restore_bundle_safety.py` 改用 `sys.executable` 替代硬编码 `python3`（PowerShell/CMD PATH 下 `python3` 落到 `WindowsApps` 商店占位 stub 退出 9009）并统一 UTF-8 子进程编码；`restore-bundle.py` 输出改 `target.as_posix()` 消除 Windows 反斜杠路径断言差异、`load_config` 叠加本机覆盖、JSON 显式 UTF-8；`test_wizard_template_safety.py` 新增 `find_bash()` 回退定位真实 Git Bash，并显式传 `input=""` 强制非交互管道 stdin（修复 PowerShell ConPTY 继承控制台句柄使 `-t 0` 为真、误入交互分支拉起外部进程的问题），mock 日志路径改用 `as_posix()` 消除假阴性；`manage-skills.py` 多处 `read_text`/`write_text` 固定 UTF-8；`cn` 守护修复相对源路径受 CWD 影响与 `project:` 在 Windows 展开错误，新增本机未挂载项目工作空间跳过与明示（`skipped_unmounted_projects`）及 `cn_exempt_reason` 非空理由豁免机制（用于 REA 上游英文自校验，写入 `skill-policy.local.json`）。新增 7 项守护防假绿灯测试，全套 94 项单测在 Bash 与默认沙箱 PowerShell 原生环境下均 `OK`（exit 0）。 | 双环境 `python -m unittest discover -s tests`（94 tests OK）；`manage-skills.py check` 计数保持 `OK=362, CHANGE=0, CONFLICT=1, MISSING=147, UNMANAGED=4`。 |
| 2026-12-26 | Windows 本机彻底清除 `agnes-ai-generation-skill` 残留与归档备份（含移除脚本、归档 manifest），并清理 `tools/add_repo_column.py` 残留来源映射；`.workbuddy/skills/dsh-source-upgrade` 合并后统一为链接 | `dsh-source-upgrade` 将 WorkBuddy 旧副本独有的 Windows 实战段落并入 `my-skills/dsh-source-upgrade/SKILL.md`（git 化 `DSH_CLIENT_COMMIT_HASH`、pnpm 可选依赖/离线约束、`unconfig-core` 补丁代码、10-30 分片下载/沙箱写策略差异/EPERM host-client 根因/lefthook/旧树清理速率与 1576 文件误删恢复护栏、11-03 primary-runtime 镜像与 Electron 三坑、11-04 bat CRLF/NSIS 卸载/reg.exe 黑名单、12-06 完整直启命令与 CDP 验收）；同步更新 `source-manifest.json` 哈希，四端入口统一指向维护源。 | `source-manifest.json` 更新记录与 SHA-256；PowerShell 下 `manage-skills.py apply` / `check` 验证。 |
| 2026-12-26 | Windows 本机（Chris-WinNB）快进同步 GitHub `origin/main`（`8df3195` → `4f6b777`，11 个提交）；主干 `skill-policy.json` 与远端完全一致，本机 REA 登记（公共池源 + 四根 `excluded_agent_roots`）迁入 `skill-policy.local.json` 叠加；`dsh-bridge-custom-tunnel` 本地早期草稿让位给远端完整版（含静态缓存、单活与重启自检），旧草稿已完整备份。 | 远端新增 `ccbaga-network`、`multica-swas-deploy`，更新 `dsh-source-upgrade`（含三端流程与 Windows 参考合并版）、`ask-matt`、`pr`、`typesafe-ai` 等；`.workbuddy/skills/dsh-source-upgrade` 因含大量未并入仓库的 Windows 独有实战记录，按规则保留为 CONFLICT 不覆盖。 | `git merge --ff-only origin/main`；备份目录 `~/.local/share/agent-skills/backups/pre-github-sync-20261226-150404/`（24 个本地文件 SHA-256 校验一致）。 || 2026-12-06 | 无结构变化；`dsh-source-upgrade` 的人读中文描述同步补充实战覆盖点。 | `dsh-source-upgrade` 合并保留原治理框架（目标分路、现状核对、重启/配置对齐、故障模式、完成说明），新增「Windows 源码升级实战参考」章节：gh-proxy tarball、pnpm 10.x 回归规避、unconfig-core 补丁、构建 NODE_OPTIONS 清空、三入口校验、`prepare:primary-runtime` 新版 CLI、Electron 直启与 CDP 验收；全部标注为历史线索、须按当前证据核实。 | 本次本地用户级 skill 与仓库治理版合并；升级报告 `D:/workspace/_dsh-artifacts-2026-12-06/DSH升级报告-0.2.3-alpha.4.md`。 |
| 2026-12-06 | 按上游逐个更新 9 项可同步第三方 skill 的正文（保留本地中文 description 与溯源 frontmatter）；清单「最新更新」列同步 10 项（含 bottleneck-hunter 去重修正）。 | 更新：`handoff`、`pr`、`writing-great-skills`、`typesafe-ai`、`eli5`、`baoyu-comic`、`frontend-design`、`video-production`、`hatch-pet`；`bottleneck-hunter` 应用上游重复段落删除。保持本地：`neat-freak`、`ask-matt`、`implement-spec`、`retro`（中文深度定制，上游为英文且依赖外部 tracker/PR 流程）。跳过：`remotion-video-production`（本地兼容别名层，上游已并入 video-production）、`reverse-engineer-anything`（ZCode 维护，description 故意保留英文）。 | 上游仓库 depth-1 克隆于 `/tmp/skill-upstream-20261206`；更新前备份 `/tmp/skill-update-backup-20261206`；`manage-skills.py cn` 退出码 1（124 项中文，2 项既有英文：`sts2-gawain-regression-recovery`、`reverse-engineer-anything`）；bridge dry/apply CHANGE 0；尚未提交。 |
| 2026-12-06 | 按用户要求彻底移除 `agnes-ai-generation-skill` 登记：删除 `skill-policy.json` 中的 retired 策略项与 reference 映射，人读总表由脚本重生（策略合计 145 → 144 项，第一方 128 → 127，已退役 8 → 7）。 | 移除技能本体残留：`~/.local/share/agent-skills/references/agnes-ai-generation-skill` 与 `retired/20261016/agnes-ai-generation-skill` 移入系统废纸篓（删除前备份 8 文件/72KB 至 `/tmp/agnes-removal-backup-20261206`）；`bridge.py apply` 后未恢复，公共池与 claude/codex/workbuddy/openclaw/hermes 六端均无残留。 | 本轮会话扫描与桥接输出（OK 516 / CHANGE 0 / CONFLICT 3 / MISSING 0）；JSON 校验通过；尚未提交。 |
| 2026-12-06 | 把 `mg-video-studio` 从 report 项目级提升为用户级：实体迁入公共池 `~/.agents/skills/mg-video-studio`，`~/.codex`、`~/.claude`、`~/.workbuddy` 建目录联接；项目侧 `.agents/skills` 实体与 `.claude/skills` 联接一并移除，避免同名双份。 | 登记（本机覆盖）为 `third-party` / `global` / `transition`：15 种风格选择 → 台词确认 → 第三方 TTS/数字人 → WhisperX 对齐 → V1/V2/V3 全流程，四端入口共用同一份 68 文件实体。 | 指纹 `5f676d6a…`（迁移前后一致）；`plan`/`check` 均 OK 345、SOURCE 97、CHANGE 8 未变；`tests/test_local_overlay.py` 6 项通过。 |
| 2026-12-05 | 新增本机覆盖机制：`inventory/skill-policy.local.json`（不入库，`.gitignore` 已排除）叠加 `projects` 与 `skills`，主干 `skill-policy.json` 不为某台机器的路径让步；覆盖里的未支持顶层键直接报错。 | 本机安装 `mg-video-studio`（`third-party` / `report` / `active`）：15 种 MG 风格样片选择 → 台词确认 → 第三方 TTS/数字人 → WhisperX 对齐 → V1/V2/V3 全流程；含 15 份风格提示词、离线选择页与 124 MB 上游源码包。 | 指纹 `5f676d6a…`；本机 `plan`/`check` 均 OK 343、SOURCE 97；移除覆盖后回到 OK 341、SOURCE 96 且无该技能任何行（等价另一台机器的表现）；`tests/test_local_overlay.py` 6 项通过，全量测试维持既有 26 failures / 20 errors。 |
| 2026-10-24 | 登记 `reverse-engineer-anything` 为第三方过渡项，固定 REA 官方包 `rea-agents@6.7.0` 的已安装指纹。 | 为 Codex、Claude Code、Cursor、Qoder、WorkBuddy、ZCode 接入 REA MCP 与随包工作流；由于修改上游描述会使 REA 技能身份变为 stale，安装副本保留英文原文并在中文描述表提供译文。 | 官方安装器 dry-run/apply；`rea doctor` 定向检查显示六端注册和技能身份 aligned。 |
| 2026-10-19 | 当前工作区策略基于 `origin/main@8df3195`（143 项、105 条 reference，含 PR #12 与 PR #15 已合入项），新增 REA 后为 144 项、105 条 reference；已恢复 PR #12 的五项技能及 PR #15 的 `research-report-generator`。 | 登记第三方过渡技能 `reverse-engineer-anything`（REA）：rea-agents 6.7.0、skill v42、207 tools；MCP 仅注册在 ZCode；上游含内容哈希自校验，description 保留英文原文。 | 当前工作区 `inventory/skill-policy.json` 与生成总表；尚未提交 |
| 2026-10-18 | 新增 1 项 `first-party/global/active` 登记；策略合计 143 项、第一方维护 128 项，`reference_copies` 仍为 105 条，人读总表按脚本重新生成。 | 入池 `research-report-generator`：按五条铁律输出 8 章节用户调研报告并套用内置 HTML 模板；纯 prompt 与模板资产，无脚本、网络与凭据依赖。 | `a0f9721`（CNB 合并请求 #3）；本地按仓库算法复核指纹 `51275c7e…` 与目录内容一致。 |
| 2026-10-17 | 将此前暂缓的 5 项登记为 `first-party/global/active`，并为每项保留一份带指纹的原版只读 reference；维护源与旧参考分开恢复。 | 修订并纳入 `improve-codebase-architecture`、`prototype`、`pr`、`retro`、`setup-pre-commit` 五个完整包；架构审阅默认给出有证据的设计建议，仅按明确实施请求进入实现。 | 五项维护源、原版 SHA-256 与本轮策略/来源记录；四项已审阅提交 `af24122`、`4acfdfa`、`02ef22c`、`651f9ac`。 |
| 2026-10-17 | 人读目录重整：总表改名为 `skills-summary.md`；中文描述、来源档案、重要修订拆到 `inventory/skills/`，总表从机器 JSON 生成。 | 来源登记版式优化，并补录此前可查的结构与 Skill 更新里程碑。 | 本轮目录与文档修订 |
| 2026-10-16 | 扩大项目级维护范围，登记演示、金融、Gawain/AUTOTEST 来源并保留原件参考；3 项退役、5 项本机待讨论技能留在发布范围之外。 | 内化及调整多项第一方 Skill；新增 `chatgpt-web-bridge`；13 项演示技能与 20 项金融技能迁入各自项目范围，`test-report-html` 同时映射到 Gawain 与 AUTOTEST。 | `0719846`、`498e011`、`5d1df54` |
| 2026-10-15 | 细化第一方 Skill 治理规则和定点修正。 | 修订 `agent-skill-bridge`、`leader` 及多项第一方 Skills；新增 DSH 升级/访问恢复和工作区收敛能力。 | `4dd008c`、`dd01b57` |
| 2026-10-10 | 明确跨项目工作流的维护职责。 | `requirements-analysis` 改由 workflow-manager 维护并直接分发；本仓保留历史副本，不再作为其维护源。 | `a37d22a` |
| 2026-10-08 | 将项目技能与全局技能分开管理。 | `execution-plan` 改为 dev-flow 项目级技能，旧用户级副本退出公共入口并保留。 | `inventory/skills/descriptions-zh.md` 历史更新记录 |
| 2026-10-06 | 继续登记上游新增与退役状态。 | 引入 `implement-spec`、`retro`、`pr`；退役上游已移除的 `resolving-merge-conflicts`；`ppt-master` 从 v4.5.0 升至 v6.6.0。 | `f3a3f85`；旧版本更新记录 |
| 2026-10-05 | 修复技能中文守护与管理命令的错误判定。 | 9 项 Matt Pocock 技能和 `neat-freak` 对齐上游；`agent-skill-bridge` 的中文守护从误报通过改为校验退出码。 | `0f85a8b`、`6eb259d` |
| 2026-10-04 | 修复 Windows 目录联接入口检查。 | 新增第三方 `typesafe-ai`，经安全审计后纳入。 | `7543393`；旧版本更新记录 |
| 2026-09-21 | 清单继续记录上游对齐与来源变化。 | 对齐第三方上游、恢复中文描述，并移除 `claude-handoff`。 | `4ff1ac7` |
| 2026-09-16 | 继续按项目责任维护技能。 | 新增 `cnb-git`、`cnb-push`，并迭代 `execution-plan`、`requirements-analysis`。 | `3037869` |
| 2026-09-14–15 | 按生命周期和责任拆分项目/用户级技能；登记 `wf-*` 生成技能。 | 退役 `construction-bootstrap`、`dev-workflow-2-0`；将 `diagnosing-bugs` 调整为参考项，由 `wf-diagnose` 承接诊断职责。 | `010c0d4`、`2299c96`；旧版本更新记录 |
| 2026-09-09 | 建立声明式 `skill-policy.json`、管理脚本和人读生命周期表，作为技能入口管理基础。 | 同批补齐 5 个第一方 Skill，并调整 `agent-skill-bridge` 的管理职责。 | `b6933e4` |
| 2026-09-06 | 人工清单拆成第一方、第三方、参考三块，并增加范围列和 PPT 项目级标记；加固刷新脚本以保护排版。 | 分类与范围信息开始在表格中显式呈现。 | `6e3f5ad`、`b2bed7a` |
| 2026-09-05 | 尚未引入统一机器策略。 | `requirements-analysis` 调整为产出“已定义”任务的需求定义 Skill。 | `52e63c5` |
| 2026-09-04 | 同步自有 Skill 与清单。 | 多项自有 Skill 内容更新。 | `29cc3e9` |
| 2026-08-25 | 重新梳理第三方 Skill 清单。 | 更新自有 Skill，并核对第三方技能及来源。 | `88f8b9f` |
| 2026-08-24 | 补充并核对第三方来源记录。 | 新增 `eli5`、`video-production`、`remotion-video-production`、`to-questionnaire`、`wait-what`、`wizard`；校正多项来源归属，并移除 4 项 STS2 项目技能记录。 | `53e77a7`；当期中文描述表更新记录 |
| 2026-08-18–22 | 继续按技能职责调整维护内容。 | 更新 `requirements-analysis`、`dev-workflow-2-0` 和 `agent-skill-bridge`。 | [中文描述表历史更新记录](descriptions-zh.md) |
| 2026-08-15 | 清单继续以同步快照维护。 | 更新自有 Skill 与清单。 | `655a038` |
| 2026-08-13 | 延续集中清单与技能同步，形成多次分批修订。 | 更新当时的自有 Skill 与公共池内容。 | `a8192d8`、`8d19794`、`6923bdf`、`bc5cac9`、`9b1943e` |
| 2026-08-12 | 建立集中管理自有 Skills 与公共 Skills 清单。 | 开始集中维护自有 Skill 和共享技能来源/更新时间信息。 | `a00458c` |

## 记录约定

- 记录来源确认/更正、参考版本更新、生命周期或维护源变更，以及明显改变使用流程的修订。
- 按项目级重要里程碑记录，不要求把每次小改动都复制到本表；完整细节以对应技能维护仓库的 Git 历史为准。
- “创建日期”与“首次纳入当前仓库”分开记录；Git 首次提交只证明入档时间。
- 未有证据的日期标为“未记录”，不根据文件时间戳或推测补齐。
- 子表链接指向相应技能目录或提交；未完成的核实注明状态和缺少的证据。
