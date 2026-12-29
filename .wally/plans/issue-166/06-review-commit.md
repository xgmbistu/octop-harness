<!-- sop-section:commit -->
# 06. Commit

> **目的**：提交代码 + 推送远端 + 创建 MR。
> **输入**：全部产物 + UT/IT/Docs/Review 结果
> **输出**：commit + MR

---

## 0. 前置条件

### 0.1 环境释放
| 环境 | 是否释放 |
|------|---------|
| 测试环境 / 临时资源 | ✅ 无长驻测试环境或临时资源占用，无需释放 |

### 0.2 交付前核对
| 检查项 | 是否完成 |
|--------|---------|
| 00-overview.md 与阶段产物已更新 | ✅ 已更新至 03-implement.md，计划产物齐全 |
| 测试与审查结论已记录 | ✅ 单元测试 21 passed，实施/文档结论已记录 |

## 1. 执行顺序

| 步骤 | 动作 | 说明 |
|------|------|------|
| 1 | 写 commit message | 按 §3 模板定稿 |
| 2 | 更新 00-overview.md | 同步任务总览 |
| 3 | git add | 仅暂存本次相关文件 |
| 4 | git commit | 一个 MR 一个 commit（铁律） |
| 5 | git push + 创建 MR | 推送远端并创建 MR |
| 6 | 更新已有 MR | 需要整理提交时，按 §2 核对并发起确认 |

> **边界点 A（内容锁定）**：git commit 后，除非走 amend 流程，否则不再改代码。
> **边界点 B（MR 锁定）**：整理已有 MR 的提交需要先确认 06，再逐项确认 Git 操作。

## 2. 整理提交并更新已有 MR

- 压缩多个提交时，单独调用 `git -C <仓库绝对路径> reset --soft <基线完整 SHA>`。确认后检查暂存内容并生成新的交付提交。
- 单独调用 `git -C <仓库绝对路径> ls-remote --heads origin refs/heads/<工作分支>` 查询远端旧 SHA。
- 单独调用 `git -C <仓库绝对路径> push --no-follow-tags --recurse-submodules=no --force-with-lease=refs/heads/<工作分支>:<远端旧 SHA> origin <当前 HEAD 完整 SHA>:refs/heads/<工作分支>`，核对确认卡上的工作分支以及变更前后的提交。
- Bash 工具调用前将占位参数替换为实际值。远端旧 SHA 为空时，使用普通推送创建工作分支。远端已经变化时，先检查差异，再重新发起确认。

## 3. 本次实际 Commit

### commit message
```
fix(skills): filter incompatible builtin skills by platform

Consume the SKILL.md `compatibility` frontmatter at runtime so skills
declaring `macos only` no longer enter the system prompt skill list on
Linux, while keeping backend skill files and `skills_disabled` untouched.

Add `skills/compatibility.py` for parsing and platform matching,
expose `available`/`unavailable_reason`/`compatibility` in catalog
summaries, and filter incompatible entries in `SkillFilterMiddleware`
before annotation and `-> Read ...` rendering.

--bug=#166
Co-authored-by: Wally <wally.woa.com>
```

**type 取值**：
| type | 含义 |
|------|------|
| feat | 新功能 |
| fix | 修复 bug |
| refactor | 重构（不改变行为） |
| docs | 文档 |
| test | 测试 |
| chore | 构建/工具 |
| perf | 性能 |

**subject 规则**：祈使句、小写开头、≤50 字符、不以句号结尾。

### 变更文件清单
| 文件/组件 | 分支 | 说明 |
|-----------|------|------|
| `src/octop_harness/skills/compatibility.py`（新增） | feature/issue-166 | 新增 `normalize_platform()` / `platform_requirement()` / `is_compatible()`，严格识别 `<platform> only` / `only on <platform>`，其余自由文本 fail-open 并记 debug 日志 |
| `src/octop_harness/skills/catalog.py` | feature/issue-166 | `list_skill_summaries()` 与 `_collect_skills_from_root()` 增加 `system` 透传；汇总新增只读字段 `available` / `unavailable_reason` / `compatibility`；`enabled = is_skill_enabled(...) and available`，`is_skill_enabled()` 语义不变 |
| `src/octop_harness/middleware/skill_filter.py` | feature/issue-166 | `_apply_filter()` 在禁用/白名单过滤前按 `is_compatible(skill.get("compatibility"))` 过滤 `skills_metadata`，使平台不匹配技能不进入系统提示清单，也不产生 `-> Read ...` 指令 |
| `tests/test_skills_compatibility.py`（新增） | feature/issue-166 | 解析/平台矩阵测试、`list_skill_summaries` Linux/Darwin 视图测试、`SkillFilterMiddleware` 渲染过滤测试，共 21 例 |
| `builtin/templates.py` / `builtin/_sync.py` | feature/issue-166 | 按方案保持未改动：同步层签名与行为不变，后端技能文件保留以支持跨平台可逆 |
| `agents.config.skills_disabled` 相关配置语义 | feature/issue-166 | 按方案保持未改动：不自动写入平台 slug，不删除后端技能文件 |

### MR 信息
| 组件 | MR 链接 |
|------|---------|
| github.com/octop-harness（分支 `feature/issue-166`） | https://github.com/xgmbistu/octop-harness/pull/2 |

---

## 反例与原则

❌ 一个 MR 塞多个不相关 commit
❌ subject 写成中文 / 大写开头 / 超过 50 字符 / 以句号结尾
❌ 直接 --force 推送
✅ commit message 精炼准确，body 说明 why + what
✅ 变更清单与 commit 内容一一对应

---

## 完成标志

- [x] 前置条件核对完成（环境释放 / 产物与测试核对）
- [x] commit message 规范（type/scope/subject/body 齐全）
- [x] 一个 MR 一个 commit
- [x] 变更文件清单完整
- [x] MR 已创建并记录链接
<!-- /sop-section:commit -->
