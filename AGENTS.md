# 技能治理项目约定

全局协作规则见 `~/.config/agent-policy/AGENTS.md`；本文件只补充本项目约定。

- 目标：第一方入口负责完整执行，第三方逐步转为参考，专业能力进入项目工作空间；恢复后不倒退。
- 机器正式登记为 `inventory/skill-policy.json`；人读总表为 `inventory/skills-summary.md`，由 `python3 scripts/build_skills_summary.py` 从 JSON 生成。人读子表按职责放在 `inventory/skills/`：`descriptions-zh.md` 维护中文描述，`provenance.md` 维护出处和上游版本，`revision-history.md` 记录重要修订。人读文件不得冒充机器登记权威。
- 机器独有的项目路径与项目级技能写 `inventory/skill-policy.local.json`（不入库，`.gitignore` 已排除），由 `scripts/manage-skills.py` 在读取主干时叠加：`projects` 按键合并，`skills` 按 name 覆盖或追加，其他顶层键报错。主干登记表不为单机路径让步；人读总表仍只反映主干。
- 允许围绕当前请求修改 my-skills、my-plugins、overrides、inventory、scripts、tools 和相应说明；不改无关业务代码、凭据、其他助手独有配置。
- M1 Requirements Analysis 由 workflow-manager 维护并直接安装到用户级技能目录；M3 Execution Plan 由 dev-flow 维护为项目级 Skill；M2 单任务交付继续由 workflow-manager 蓝图生成。本仓不登记、不镜像、不分发 M1 或 M3。遗留的 `inventory/history/requirements-analysis/content/` 仅作历史副本保留，不在此编辑或安装。
- 第一方入口连接各自维护源；未审阅的本机差异须保留。参考、退役和备份放在发现目录外。定点第三方修正仅适配登记的原版本，遇到上游变化先报告。
- 规则文字或安装行为调整属于编程治理工作：明确范围→内部验证→呈交验收。用户对两轮审阅调整的现有授权是本次范围基线，不逐文件重复确认。
- 验证：`python3 -m unittest discover -s tests`；`python3 scripts/manage-skills.py plan`；应用后 `python3 scripts/manage-skills.py check`；核对新会话可见目录与未验证限制。管理检查不是每个创作工具的业务验收。
- 不自动提交、推送或发布；明确授权后只处理已审阅的指定文件。备份与生成检查报告不进入版本库。

## 分支保护与发布（2026-10-06 起）

- `main` 已启用 GitHub ruleset `main-pr-gate`（id `24555832`）：禁止删除、禁止强推、**变更必须经 PR 合入**。
- 绕过主体：`RepositoryRole=5`（maintain，本机账号 `crystepj-max`）为 `always` 放行——保证维护者不会被锁死，但也意味着**门禁只约束第三方/自动化推送，不约束维护者本人**。这是有意设计：单人维护仓强制自审无意义。
- 发布前先 `git fetch origin`；远端有他人提交时 `git pull --rebase origin main` 再推，冲突逐条人工判定，不强推 main（除清理自身探测提交）。
- `scripts/sync.sh` 在无暂存内容时静默 `exit 0`（不报错、不推送）。若提交后 `git status -sb` 仍显示 `[ahead N]`，说明推送未发生，需手动 `git push origin HEAD:main` 复核。
- CNB 镜像为单向 GitHub → CNB（`.github/workflows/mirror-cnb.yml`，`on: push` 触发、`contents: read`、推 `cnb.cool/chris.ai/my-agent-skills`），**不受 GitHub 分支保护约束**，是异步的；推送后需 `git fetch cnb` 核对两端 sha 一致，镜像落后 1～2 个提交属正常。
- 临时验证分支用完必须删除：`gh pr merge --delete-branch` 在 gh 2.100.0（2026-10-17 实测）**会**删除远端分支——2026-10-06 记录的「不会删除」已不成立，按版本差异处理，不要把它当作既定事实。合并后仍用 `git ls-remote --heads origin <branch>` 复核：确有残留才需要 `git push origin --delete <branch>`，最后 `git remote prune origin` 清本地过期追踪引用。若探测提交已进 main，需 force-with-lease 回退并**同步修正 CNB 镜像**（镜像在 GitHub 侧已触发过，会快进到错误状态）。
- 规则集查询用 `gh api repos/<owner>/<repo>/rulesets/<id> --jq ...`；直接对 `.../rulesets` 列表用 `[.rules[].type]` 会因列表项无 `rules` 字段而报 `cannot iterate over: null`，须逐条取。
