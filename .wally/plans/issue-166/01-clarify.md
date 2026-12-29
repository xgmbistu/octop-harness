# 01. Clarify

> **目的**：把模糊想法澄清为可执行需求。本阶段聚焦 **背景 / 目标 / 风险点**。
> **输入**：用户原始描述 / 关联链接
> **输出**：下列栏目填写完整后，才能进入方案设计

## 1. 背景 (Context)

- 需求标题：[bug] 非 macOS 平台默认启用 macOS 专属内置技能：compatibility 已声明但运行时未被消费

需求描述：## What happened

内置技能包（`octop_harness/builtin/skills/{en,zh}/`）里混有 **4 个平台绑定技能**，它们的 `SKILL.md`
frontmatter 自己声明了平台限制：

```yaml
# apple-notes
compatibility: macos only

# apple-reminders
compatibility: macos only — requires Reminders.app and remindctl CLI

# findmy
compatibility: macos only

# imessage
compatibility: macos only
```

但在非 macOS 实例上：

1. **它们默认启用**。禁用集来自 `config_json.skills_disabled`，缺省即空集；只要没显式写入这 4 个 slug，
   清单就判定为启用（`enabled=True`、`source=builtin`）。这条可由代码直接推出、不依赖某个实例的当前配置：

   ```python
   # octop/infra/agents/manager.py:157
   def skills_disabled_set(cfg):
       raw = cfg.get("skills_disabled")
       if isinstance(raw, list):
           return {str(x) for x in raw}
       return set()          # ← 未设置 = 空禁用集

   # octop_harness/skills/catalog.py
   def is_skill_enabled(*, slug, display_name, skills_disabled):
       return slug not in skills_disabled and display_name not in skills_disabled
   ```
2. **它们被渲染进系统提示**。技能清单由 `deepagents` 的 `SkillsMiddleware._format_skills_list()` 生成，
   `_format_skill_annotations()` 会把 `license` 与 `compatibility` 一并拼进条目，实际渲染为：

   ```
   - **apple-reminders**: 通过 remindctl 在 macOS 上管理 Apple Reminders……（License: MIT, Compatibility: macos only）
     -> Read `.../_builtin_skills/<skill>/SKILL.md` for full instructions
   ```

   即：平台明确告诉模型「这个只在 macOS 可用」，同时把「去读它」的指令一起给了模型。
3. **`compatibility` 在整个 harness 包里没有任何消费点**。可复算：

   ```bash
   # 在已安装的 octop_harness 包内执行
   grep -rn "compatibility" --include=*.py .
   # → 命中项全部是无关的英文注释（media/base.py、manager.py 的
   #   "backward compatibility"、backends/__init__.py 的 S3 注释等），
   #   没有任何一处读取 SKILL.md 的 compatibility 字段。
   ```

4. **内置技能的筛选维度只有语言，没有平台**。`builtin/templates.py::iter_builtin_skills(language)`
   与 `builtin/_sync.py::sync_builtin_skills_to_backend(..., language=...)` 只接受 `language`
   （`en` / `zh` + 文件级 fallback），签名里没有平台参数。

由此产生的实际后果不是「多一点上下文」，而是**可执行性失真**：这 4 个技能的 description 里写着
「提及『提醒』/『提醒我』/『笔记』时触发」，而这些触发词在中文对话里出现频率很高；一旦命中，agent
会去读一份 `remindctl` / `memo` / `FindMy.app` 的操作说明 —— 这些命令在 Linux 上不存在，agent 要么
拿到文件访问结果后按不存在的 CLI 给出操作步骤，要么在读取阶段就撞到错误。

补充量级（可自行复算）：这 4 条在技能清单里共 **818 字符**，约占该实例全部 36 条技能清单（6971 字符）的
**11.7%**；清单由 `modify_request()` 每轮 append 进 system message，属每轮固定开销。

## Expected behavior

希望 `compatibility` 字段被真正消费，**在技能清单构建 / 渲染阶段按当前运行平台过滤**，例如：

- 内置技能同步（`sync_builtin_skills_to_backend`）或清单汇总（`skills/catalog.py::list_skill_summaries`）时
  读取每个 `SKILL.md` 的 `compatibility`，与 `platform.system()` 比对，不匹配的**不进入**系统提示的技能清单；
- 或退一步：仍保留在磁盘上，但在清单里标记为 `[unavailable on linux]` 且不给 `-> Read ...` 指令；

明确**不建议**的做法：自动往 `agents.config.skills_disabled` 里写这些 slug。那会把平台判断固化成
用户配置，跨平台迁移（macOS 上建的专家拿到 Linux 跑）会留下用户没设过的残留项，也让「用户想读某个
macOS 技能的说明」变成需要先改配置。过滤应发生在清单/渲染层，保持配置可逆。

## Steps to reproduce

1. 在非 macOS 平台（本机为 Debian 13 x86_64 容器）安装 `octop` + `octop-harness`。
2. 不设置任何 `skills_disabled`（保持默认 `null`），新建一个 agent 或使用任意内置 agent。
3. 查看该 agent 的技能清单（Dashboard 技能页、或 `octop skills list --agent <id>`）：
   上述 4 项 `enabled=True`（`source=builtin`）。
4. 在同一实例发起一次会话，观察系统提示中的技能清单：这 4 条各自带有
   `(License: MIT, Compatibility: macos only)` 注解与 `-> Read .../SKILL.md for full instructions` 指令。
5. 用一句包含「提醒我」的话触发技能选择，观察 agent 是否尝试使用 `remindctl` 路径。

## Environment

- `octop-harness` version: 1.0.5
- Python version: 3.12
- OS: Debian GNU/Linux 13 (trixie), x86_64, Linux 6.12.57 (Docker container)
- Provider / model: 与本文无关 —— 观察点位于技能清单构建与系统提示渲染阶段，先于模型调用

## Logs / screenshots

`octop_harness/builtin/skills/zh/` 内共 23 个技能目录（以 1.0.5 包为准；线上 main 已多出若干条目），
其中 4 个为 `macos only`：

```
apple-notes  apple-reminders  findmy  imessage
```

`compatibility` 消费点排查（同 §What happened 第 3 条）：

```bash
$ grep -rn "compatibility" --include=*.py /path/to/site-packages/octop_harness
media/base.py:32:        inherit :class:`BaseMediaProvider` for HTTP client and compatibility helpers.
media/base.py:84:    as a compatibility convenience for direct adapter callers.
manager.py:40:# Re-export for backward compatibility.
middleware/bootstrap.py:56:    is kept for API compatibility but no longer gates completion.
backends/__init__.py:542:        directly instead of boto3 to avoid S3 addressing-style compatibility issues.
llm/factory.py:805:            # for maximum compatibility.
# （无任何一处读取 SKILL.md 的 compatibility 字段）
```

来源：GitHub

外部链接：https://github.com/TencentCloud/octop-harness/issues/135

平台需求单号：ISS-166

平台需求记录：issue-3ae4aef948e9

## 2. 目标 (Goal)

**主要目标**：
-

**明确不做**：
- 不改无关模块，不扩本次未点名的范围

**成功指标（可验证）**：
| 指标 | 当前值 | 目标值 | 验证方式 |
|------|-------|-------|---------|
|  |  |  |  |

## 3. 风险点

| # | 风险 | 严重度 | 缓解 / 兜底 |
|---|------|-------|------------|
|  |  | 🟡 中 |  |

## 4. 待确认问题 (Open Questions)

| # | 问题 | 结论 | 决策人 |
|---|------|------|-------|
|  | 已在交互澄清中关闭 | ready | 用户 |

## 5. 关联 (References)

- 关联 Issue：未关联
- 涉及组件：

| # | 组件 | 仓库 | 基线 | 范围 |
|---|------|------|------|------|
| 1 | `github.com/octop-harness` | `https://github.com/xgmbistu/octop-harness` | `main` |  |

---

## 6. 需求澄清报告

# 需求分析报告

## 结论

**需求要做的事：** 需求标题：[bug] 非 macOS 平台默认启用 macOS 专属内置技能：compatibility 已声明但运行时未被消费

需求描述：## What happened

内置技能包（`octop_harness/builtin/skills/{en,zh}/`）里混有 **4 个平台绑定技能**，它们的 `SKILL.md`
frontmatter 自己声明了平台限制：

```yaml
# apple-notes
compatibility: macos only

# apple-reminders
compatibility: macos only — requires Reminders.app and remindctl CLI

# findmy
compatibility: macos only

# imessage
compatibility: macos only
```

但在非 macOS 实例上：

1. **它们默认启用**。禁用集来自 `config_json.skills_disabled`，缺省即空集；只要没显式写入这 4 个 slug，
清单就判定为启用（`enabled=True`、`source=builtin`）。这条可由代码直接推出、不依赖某个实例的当前配置：

```python
# octop/infra/agents/manager.py:157
def skills_disabled_set(cfg):
raw = cfg.get("skills_disabled")
if isinstance(raw, list):
return {str(x) for x in raw}
return set() # ← 未设置 = 空禁用集

# octop_harness/skills/catalog.py
def is_skill_enabled(*, slug, display_name, skills_disabled):
return slug not in skills_disabled and display_name not in skills_disabled
```
2. **它们被渲染进系统提示**。技能清单由 `deepagents` 的 `SkillsMiddleware._format_skills_list()` 生成，
`_format_skill_annotations()` 会把 `license` 与 `compatibility` 一并拼进条目，实际渲染为：

```
- **apple-reminders**: 通过 remindctl 在 macOS 上管理 Apple Reminders……（License: MIT, Compatibility: macos only）
-> Read `.../_builtin_skills//SKILL.md` for full instructions
```

即：平台明确告诉模型「这个只在 macOS 可用」，同时把「去读它」的指令一起给了模型。
3. **`compatibility` 在整个 harness 包里没有任何消费点**。可复算：

```bash
# 在已安装的 octop_harness 包内执行
grep -rn "compatibility" --include=*.py .
# → 命中项全部是无关的英文注释（media/base.py、manager.py 的
# "backward compatibility"、backends/__init__.py 的 S3 注释等），
# 没有任何一处读取 SKILL.md 的 compatibility 字段。
```

4. **内置技能的筛选维度只有语言，没有平台**。`builtin/templates.py::iter_builtin_skills(language)`
与 `builtin/_sync.py::sync_builtin_skills_to_backend(..., language=...)` 只接受 `language`
（`en` / `zh` + 文件级 fallback），签名里没有平台参数。

由此产生的实际后果不是「多一点上下文」，而是**可执行性失真**：这 4 个技能的 description 里写着
「提及『提醒』/『提醒我』/『笔记』时触发」，而这些触发词在中文对话里出现频率很高；一旦命中，agent
会去读一份 `remindctl` / `memo` / `FindMy.app` 的操作说明 —— 这些命令在 Linux 上不存在，agent 要么
拿到文件访问结果后按不存在的 CLI 给出操作步骤，要么在读取阶段就撞到错误。

补充量级（可自行复算）：这 4 条在技能清单里共 **818 字符**，约占该实例全部 36 条技能清单（6971 字符）的
**11.7%**；清单由 `modify_request()` 每轮 append 进 system message，属每轮固定开销。

## Expected behavior

希望 `compatibility` 字段被真正消费，**在技能清单构建 / 渲染阶段按当前运行平台过滤**，例如：

- 内置技能同步（`sync_builtin_skills_to_backend`）或清单汇总（`skills/catalog.py::list_skill_summaries`）时
读取每个 `SKILL.md` 的 `compatibility`，与 `platform.system()` 比对，不匹配的**不进入**系统提示的技能清单；
- 或退一步：仍保留在磁盘上，但在清单里标记为 `[unavailable on linux]` 且不给 `-> Read ...` 指令；

明确**不建议**的做法：自动往 `agents.config.skills_disabled` 里写这些 slug。那会把平台判断固化成
用户配置，跨平台迁移（macOS 上建的专家拿到 Linux 跑）会留下用户没设过的残留项，也让「用户想读某个
macOS 技能的说明」变成需要先改配置。过滤应发生在清单/渲染层，保持配置可逆。

## Steps to reproduce

1. 在非 macOS 平台（本机为 Debian 13 x86_64 容器）安装 `octop` + `octop-harness`。
2. 不设置任何 `skills_disabled`（保持默认 `null`），新建一个 agent 或使用任意内置 agent。
3. 查看该 agent 的技能清单（Dashboard 技能页、或 `octop skills list --agent `）：
上述 4 项 `enabled=True`（`source=builtin`）。
4. 在同一实例发起一次会话，观察系统提示中的技能清单：这 4 条各自带有
`(License: MIT, Compatibility: macos only)` 注解与 `-> Read .../SKILL.md for full instructions` 指令。
5. 用一句包含「提醒我」的话触发技能选择，观察 agent 是否尝试使用 `remindctl` 路径。

## Environment

- `octop-harness` version: 1.0.5
- Python version: 3.12
- OS: Debian GNU/Linux 13 (trixie), x86_64, Linux 6.12.57 (Docker container)
- Provider / model: 与本文无关 —— 观察点位于技能清单构建与系统提示渲染阶段，先于模型调用

## Logs / screenshots

`octop_harness/builtin/skills/zh/` 内共 23 个技能目录（以 1.0.5 包为准；线上 main 已多出若干条目），
其中 4 个为 `macos only`：

```
apple-notes apple-reminders findmy imessage
```

`compatibility` 消费点排查（同 §What happened 第 3 条）：

```bash
$ grep -rn "compatibility" --include=*.py /path/to/site-packages/octop_harness
media/base.py:32: inherit :class:`BaseMediaProvider` for HTTP client and compatibility helpers.
media/base.py:84: as a compatibility convenience for direct adapter callers.
manager.py:40:# Re-export for backward compatibility.
middleware/bootstrap.py:56: is kept for API compatibility but no longer gates completion.
backends/__init__.py:542: directly instead of boto3 to avoid S3 addressing-style compatibility issues.
llm/factory.py:805: # for maximum compatibility.
# （无任何一处读取 SKILL.md 的 compatibility 字段）
```

来源：GitHub

外部链接：https://github.com/TencentCloud/octop-harness/issues/135

平台需求单号：ISS-166

平台需求记录：issue-3ae4aef948e9

正文还缺下面这些可核对的业务结果，补齐后才能进入方案设计。

## TAPD 需求原文

这次任务没有 TAPD 链接，只能根据任务标题判断。

## 仓库与基线

下面是需求澄清已经选定的仓库和基线。这份报告只补充需求判断，不替换基线。

1. **github.com/octop-harness**
   - 仓库：`https://github.com/xgmbistu/octop-harness`
   - 基线：`main`
   - 说明：后续方案和编码从该基线拉分支，不直接修改基线。

需要澄清 **1** 项。

## 澄清要点

### CP-001-1 缺少可核对的验收标准

原文没有写验收、完成标准或预期结果，澄清后无法判断做完没有。

请确认：请补充怎样算这次需求完成，验收时看哪些业务结果。

## 参考知识库

来源：Knot / vstation知识库

这次没有召回到可引用的条目。
