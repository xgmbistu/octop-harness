# 技术方案：按 `compatibility` 在清单/渲染层过滤平台专属内置技能

> 关联需求：ISS-166 / issue-3ae4aef948e9  
> 基线仓库：`https://github.com/xgmbistu/octop-harness`，基线分支 `main`（从基线拉分支，不直接改基线）  
> 涉及组件：`github.com/octop-harness`（`octop` 侧 `skills_disabled_set` 不在本仓库，不改动）

## 1. 方案概述

### 1.1 问题与根因

内置技能包 `octop_harness/builtin/skills/{en,zh}/` 中有 4 个技能在 `SKILL.md` frontmatter 声明了平台限制：

| 技能 | `compatibility` |
| --- | --- |
| `apple-notes` | `macos only` |
| `apple-reminders` | `macos only — requires Reminders.app and remindctl CLI` |
| `findmy` | `macos only` |
| `imessage` | `macos only` |

但这条声明在运行时没有任何消费点，形成三层断链：

1. **启用判定无平台维度**：`skills_disabled` 缺省为空集，`is_skill_enabled()` 仅比对 slug/display_name，因此 4 项默认 `enabled=True, source=builtin`。
2. **同步/筛选只有语言维度**：`builtin/templates.py::iter_builtin_skills(language)`、`builtin/_sync.py::sync_builtin_skills_to_backend(..., language=...)` 没有平台参数。
3. **渲染层把矛盾信号一并交给模型**：`deepagents` 的 `SkillsMiddleware._format_skills_list()` / `_format_skill_annotations()` 把 `license` 与 `compatibility` 拼进条目，产出 `(License: MIT, Compatibility: macos only)` 的同时附带 `-> Read .../SKILL.md for full instructions`。

后果是**可执行性失真**：description 中的「提醒」/「笔记」等高频中文触发词会诱导 agent 读取 `remindctl` / `memo` / `FindMy.app` 操作说明，在 Linux 上按不存在的 CLI 给出步骤或读取阶段报错。同时这 4 条约占 36 条清单的 818 字符（11.7%），由 `modify_request()` 每轮 append，是每轮固定浪费。

### 1.2 目标

让 `compatibility` 成为运行时真实生效的约束：在**技能清单构建与系统提示渲染阶段**依据当前运行平台过滤，不匹配的技能**不进入**系统提示清单，也不附带 `-> Read ...` 指令。

### 1.3 非目标与明确不做的事

- **不自动写入 `agents.config.skills_disabled`**：平台判断是运行时派生属性，不是用户配置。写配置会把判断固化，导致 macOS 创建的专家迁移到 Linux 后残留用户未设置的禁用项，并使「手动读取某个 macOS 技能说明」需要改配置。
- **不删除后端上已存在的技能文件**：保留磁盘/后端文件，保证跨平台迁移可逆（Linux 上创建的 agent 到 macOS 后无需重新同步即可恢复技能）。
- **不改动 `octop` 侧 `skills_disabled_set` 语义**，不引入平台级全局配置开关或新环境变量。
- **不改成「仅标记 `[unavailable on linux]`」的降级方案**：该方案仍占用每轮上下文，且模型仍可能尝试读取；主方案采用「不进入清单」。

### 1.4 设计原则

- **单一判定源**：新增独立的 `compatibility` 解析/判定模块，供清单层与渲染层共用，避免两处逻辑漂移。
- **严格语法、失败放行（fail-open）**：只识别明确的 `<platform> only` / `only on <platform>` 语法；`compatibility` 是自由文本字段（如 `Requires the gh CLI`），无法识别的格式不隐藏技能，仅记 debug 日志，避免误伤。
- **平台判定运行时动态计算**：以 `platform.system()` 为准，函数接受可注入的 `system` 参数便于测试，不做进程级缓存。

## 2. 现状分析与改动定位

当前存在两条并行的技能可见性链路，必须同时覆盖：

```text
后端存储 _builtin_skills/<slug>/SKILL.md
        │
        ├──▶ skills/catalog.py::list_skill_summaries()      → Dashboard 技能页 / `octop skills list`
        │      读取 skills_disabled + is_skill_enabled()
        │
        └──▶ deepagents SkillsMiddleware._format_skills_list()
               modify_request() 每轮 append 进 system message
               _format_skill_annotations() 解析 frontmatter 输出 license/compatibility + "-> Read ..."
```

若只改 `catalog.py`，系统提示仍会渲染 4 条；若只改同步层，跨平台/历史已同步的 agent 仍会在后端残留文件并被渲染。因此**清单层 + 渲染层双点接入同一个 `is_compatible()`**，同步层保持不动（作为可逆性的保障）。

## 3. 总体设计

### 3.1 新增模块 `octop_harness/skills/compatibility.py`

职责：解析 `SKILL.md` 的 `compatibility` 文本，判断是否与当前平台匹配。

```python
# 示意实现，最终以仓库风格为准
import logging
import platform
import re

logger = logging.getLogger(__name__)

_ALIASES = {
    "darwin": "macos", "macos": "macos", "mac": "macos", "osx": "macos",
    "linux": "linux", "windows": "windows", "win": "windows", "win32": "windows",
}
_PLATFORM = r"(?:macos|linux|windows|darwin|osx|mac|win)"
_ONLY_PREFIX = re.compile(
    rf"^\s*(?P<platforms>{_PLATFORM}(?:\s*[,/]\s*{_PLATFORM})*)\s+only\b", re.I
)
_ONLY_SUFFIX = re.compile(
    rf"^\s*only\s+(?:on\s+|for\s+)?(?P<platforms>{_PLATFORM}(?:\s*[,/]\s*{_PLATFORM})*)\b", re.I
)
_SENTINEL = re.compile(r"\b(?:macos|linux|windows|darwin)\b", re.I)


def normalize_platform(system: str | None = None) -> str:
    raw = (system or platform.system()).strip().lower()
    return _ALIASES.get(raw, raw)


def platform_requirement(compatibility: str | None) -> frozenset[str] | None:
    """返回允许运行的平台集合；None 表示无平台限制（含无法识别的自由文本）。"""
    if not compatibility or not isinstance(compatibility, str):
        return None
    first_line = compatibility.strip().splitlines()[0]
    # 截掉 "— requires Reminders.app and remindctl CLI" 这类补充说明
    head = re.split(r"\s*[—–;]\s*", first_line, maxsplit=1)[0].strip()
    for pattern in (_ONLY_PREFIX, _ONLY_SUFFIX):
        match = pattern.match(head)
        if match:
            raw = re.split(r"\s*[,/]\s*", match.group("platforms"))
            return frozenset(_ALIASES[p.strip().lower()] for p in raw)
    if _SENTINEL.search(head):
        logger.debug("Unrecognized compatibility grammar, fail-open: %r", compatibility)
    return None


def is_compatible(compatibility: str | None, *, system: str | None = None) -> bool:
    required = platform_requirement(compatibility)
    if not required:
        return True
    return normalize_platform(system) in required
```

设计要点：

- 4 个真实声明均命中 `_ONLY_PREFIX`：`macos only — requires ...` 先按 `—` 截断再匹配。
- 支持后续可能出现的 `linux only`、`only on macOS`、`macos, linux only` 等写法，无需改代码。
- `yaml.safe_load` 解析 frontmatter（若项目已有 frontmatter 解析器则复用，不重复造轮子）；YAML 异常按「无约束」处理并记 debug。
- 兼容性文本取自 `SKILL.md` frontmatter，与 deepagents 渲染注解的是同一份字段，保证判定和展示一致。

### 3.2 语义定义

清单摘要新增只读派生字段（不写回配置）：

| 字段 | 含义 |
| --- | --- |
| `available: bool` | `is_compatible(compatibility)` 的结果 |
| `unavailable_reason: str \| None` | 不匹配时为 `"platform_incompatible"`，否则 `None` |
| `compatibility: str \| None` | 透传 frontmatter 原值（便于 Dashboard 解释原因） |

`enabled` 的语义由「仅看 `skills_disabled`」扩展为：

```python
enabled = is_skill_enabled(slug=..., display_name=..., skills_disabled=...) and available
```

`skills_disabled` 配置本身**完全不变**；`is_skill_enabled()` 函数签名与语义保持不变，平台限制在调用方叠加。

### 3.3 数据流

```text
SKILL.md frontmatter.compatibility
        │
        ▼
skills/compatibility.py::is_compatible(..., system=platform.system())
        ├──▶ catalog.list_skill_summaries()  → available=False → enabled=False（不进入启用清单）
        └──▶ SkillsMiddleware 渲染前         → 跳过该条目（无注解、无 "-> Read ..."）
        
后端文件 _builtin_skills/<slug>/SKILL.md 保持原样，不做删除、不写 skills_disabled
```

## 4. 改动点

### 4.1 `octop_harness/skills/compatibility.py`（新增）

如 §3.1，提供 `normalize_platform()`、`platform_requirement()`、`is_compatible()`；配套单元测试 `tests/skills/test_compatibility.py`。

### 4.2 `octop_harness/skills/catalog.py`（核心改动）

在 `list_skill_summaries()` 汇总每条技能时读取其 `SKILL.md` frontmatter 的 `compatibility`，调用 `is_compatible()` 计算 `available` / `unavailable_reason`，并将 `enabled` 与 `available` 取交集。

- 保持 `is_skill_enabled()` 不变，确保已有调用方和外部配置语义不破坏。
- 返回结构对现有字段（`slug`、`display_name`、`enabled`、`source`）向后兼容，仅**新增**字段；Dashboard / `octop skills list` 可据此展示「平台不可用」而非「用户已禁用」。
- 对无 `compatibility` 字段的技能零行为变化；frontmatter 解析失败按 fail-open 处理。
- 若 catalog 已有 frontmatter 解析逻辑，直接复用其解析器取 `compatibility`，不重复读文件。

### 4.3 系统提示渲染层接入（权威过滤点）

在 harness 对 `deepagents` `SkillsMiddleware` 的封装处（或项目内对应的技能清单构建/中间件实现）接入过滤：在 `_format_skills_list()` 生成条目之前，对每个条目的 `compatibility` 调用 `is_compatible()`，不匹配则 `continue` 跳过。

- 这是**权威过滤点**：即使后端存在历史同步文件、用户手动上传的技能，或同步发生在 macOS 而运行在 Linux，只要当前运行平台不匹配就不会进入 system message。
- 过滤发生在条目格式化之前，因此不会残留 `(License, Compatibility)` 注解，也不会生成 `-> Read ...` 指令，彻底消除矛盾信号。
- 若 `SkillsMiddleware` 为外部依赖且无法直接覆写，采用其子类/包装器覆盖 `_format_skills_list()`（或在 `modify_request()` 前对技能源目录条目做过滤），避免 fork 依赖。

### 4.4 `octop_harness/builtin/templates.py` 与 `builtin/_sync.py`（本阶段不改，保留可选扩展）

- 本阶段保持 `iter_builtin_skills(language)`、`sync_builtin_skills_to_backend(..., language=...)` 签名和行为不变，以确保跨平台迁移可逆（后端文件始终存在，运行时按当前平台动态决定可见性）。
- 若后续需要降低后端存储/同步体积，可增加**可选**参数 `platform: str | None = None` 在同步时跳过不兼容技能；但需同步评估「Linux 创建、macOS 运行」场景须触发重新同步，因此不作为本期必选项。

### 4.5 不改动项

- `octop/infra/agents/manager.py::skills_disabled_set`：不在本仓库，且无需改动。
- `agents.config.skills_disabled`：任何路径均不写入平台相关 slug。

## 5. 风险与缓解

| 风险 | 影响 | 缓解措施 |
| --- | --- | --- |
| 自由文本 `compatibility` 被误判为平台限制，导致正常技能消失 | 中 | 严格限定 `<platform> only` / `only on <platform>` 语法；其余格式 fail-open 并记 debug；用真实 4 个 SKILL.md + 其余全部内置技能做回归快照 |
| 清单层与渲染层逻辑漂移（Dashboard 显示启用、系统提示却没有，或反之） | 高 | 两层共用 `is_compatible()`；增加一致性测试，断言「渲染清单 == catalog 中 `enabled=True` 且 `source=builtin` 的集合」 |
| 历史已同步的 macOS 技能残留在后端被误渲染 | 中 | 渲染层作为权威过滤点，不依赖同步时是否过滤；不强制删除用户/后端文件 |
| 执行沙箱与宿主机平台不一致（如 Linux 宿主机调度 macOS 执行器） | 中 | 本期按需求以 `platform.system()` 为准；`system` 参数可注入，后续若引入执行后端平台信息，可从同一入口切换，无需改调用方 |
| `enabled` 语义扩展影响下游统计/告警 | 低 | 新增 `unavailable_reason` 区分「平台不可用」与「用户禁用」；下游若只关心用户禁用可直接读 `skills_disabled`；发布说明中明确语义变化 |
| frontmatter YAML 格式异常或大文件解析开销 | 低 | 使用 `yaml.safe_load`（不执行任意代码），异常 fail-open；仅解析 `---` 头部，23~30 个技能文件开销可忽略 |
| macOS 上创建的专家迁移到 Linux 后又迁回 macOS | 低 | 配置未变、文件保留，平台判定每次动态执行，迁回后 4 个技能自动恢复 |

## 6. 验证思路

### 6.1 验收标准（对应 CP-001-1，待确认）

建议以以下可核对的业务结果作为完成标准：

1. **Linux 默认实例**：`skills_disabled` 保持 `null` 时，`apple-notes`、`apple-reminders`、`findmy`、`imessage` 在技能清单中 `enabled=False`（`unavailable_reason=platform_incompatible`），且**不出现在**系统提示的技能清单中，无对应 `(Compatibility: macos only)` 注解与 `-> Read ...` 指令。
2. **清单体积**：Linux 默认实例系统提示技能清单由 36 条降为 32 条，减少约 818 字符（11.7%）。
3. **平台对称性**：在 macOS（或 `system="Darwin"`）下，4 个技能 `enabled=True, source=builtin` 且正常渲染，与改造前一致。
4. **配置不变性**：改造前后、以及跨平台切换前后，`agents.config.skills_disabled` 完全一致，无自动写入的 slug。
5. **触发词行为**：Linux 会话输入「提醒我明天开会」，agent 不尝试调用 `remindctl` 或读取这 4 个技能的 `SKILL.md`。
6. **一致性**：Dashboard 技能页 / `octop skills list` 的启用集合与系统提示渲染集合一致。

### 6.2 单元测试

- `platform_requirement` / `is_compatible` 用例矩阵：
  - 4 个真实声明（含 `— requires Reminders.app and remindctl CLI` 的补充说明）→ `{"macos"}`
  - `macos only`、`MACOS ONLY`、`Only on macOS`、`macos, linux only` → 按预期集合
  - `None` / `""` / `Requires remindctl CLI` / `Requires macOS and POSIX` → `None`（fail-open，`True`）
  - `system` 分别注入 `"Darwin"`、`"Linux"`、`"Windows"`、`"darwin"`、大小写变体
- `catalog.list_skill_summaries()`：分别以 `system="Linux"` / `"Darwin"` 调用，断言 `enabled`、`available`、`unavailable_reason`、`skills_disabled` 未变。
- 渲染层测试：构造含 4 个 macOS 技能 + 若干普通技能的后端目录，断言 Linux 下输出条目不含这 4 个 slug 及 `-> Read`，Darwin 下全部保留。

### 6.3 集成与端到端验证

1. **基线复现（Debian 13 / Python 3.12）**：安装 `octop` + `octop-harness 1.0.5`，保持 `skills_disabled=null`，记录改造前清单条目数、字符数、4 个技能的 `enabled/source` 作为基线。
2. **改造后同环境复算**：执行 `octop skills list --agent <id>`，核对 4 项 `enabled=False`；发起会话，从 system message 中核对 4 个 slug 完全消失，清单字符数减少约 818。
3. **显式禁用回归**：给某 agent 显式设置 `skills_disabled` 包含其他 slug，验证 `skills_disabled` 过滤仍生效且未追加平台 slug。
4. **跨平台迁移**：同一 agent 在 `system="Darwin"` 与 `system="Linux"` 下反复求值，验证 4 项可见性随平台切换且 `agents.config` 字节级不变。
5. **历史后端文件**：在后端保留 `_builtin_skills/apple-reminders/SKILL.md`，Linux 下确认仍不进入系统提示（验证渲染层权威过滤）。
6. **用户自定义技能**：上传一个 `compatibility: macos only` 的自定义技能，Linux 下同样不渲染，验证规则统一作用于内置与非内置技能。
7. **回归范围**：其余 32 条内置技能逐条对比改造前后清单文本完全一致；`is_skill_enabled()` 原有单测全部通过。

## 7. 实施顺序与回滚

1. 新增 `compatibility.py` 与单元测试（独立、零行为变化）。
2. 接入 `catalog.py`，补充清单层测试。
3. 接入渲染层，补充渲染与一致性测试。
4. 端到端复算与回归，更新发布说明（注明 `enabled` 语义扩展与新增只读字段）。

**回滚**：改动集中在新增模块与两处过滤调用，回退对应提交即可恢复原行为；不产生持久化配置或数据迁移，无需数据回滚。若需临时观察/灰度，可在过滤点临时关闭调用（不加用户可见开关），避免留下长期配置面。

## 8. 待确认事项

- **CP-001-1**：§6.1 的验收标准是否符合预期（尤其是「不进入清单」采用硬过滤，而非 `[unavailable on linux]` 软标记；以及是否要求 Dashboard 对 `unavailable_reason=platform_incompatible` 展示专门文案）。
- **自定义技能范围**：平台过滤是否同样适用于用户上传的非内置技能（本方案默认适用，因渲染层统一判定）。