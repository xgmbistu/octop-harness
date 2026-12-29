# 实施记录：按 compatibility 过滤平台专属内置技能（ISS-166）

## 改动文件

| 文件 | 改动 |
| --- | --- |
| `src/octop_harness/skills/compatibility.py`（新增） | `normalize_platform()`、`platform_requirement()`、`is_compatible()`；严格识别 `<platform> only` / `only on <platform>`，其余自由文本 fail-open 并记 debug |
| `src/octop_harness/skills/catalog.py` | `list_skill_summaries(..., system=None)` 与 `_collect_skills_from_root` 新增 `system` 透传；汇总新增只读字段 `available` / `unavailable_reason` / `compatibility`；`enabled = is_skill_enabled(...) and available`；`is_skill_enabled()` 保持原签名语义 |
| `src/octop_harness/middleware/skill_filter.py` | `_apply_filter()` 在禁用/白名单过滤前按 `is_compatible(skill.get("compatibility"))` 过滤 `skills_metadata`，使平台不匹配技能不进入系统提示清单，也不产生 `-> Read ...` 指令 |
| `tests/test_skills_compatibility.py`（新增） | 解析/平台矩阵测试、`list_skill_summaries` Linux/Darwin 视图测试、`SkillFilterMiddleware` Linux/Darwin 渲染过滤测试（共 21 例） |

## 未改动（按方案保持）

- `builtin/templates.py`、`builtin/_sync.py`：同步层保持原签名与行为，后端技能文件保留以支持跨平台可逆。
- `is_skill_enabled()`、`skills_disabled` 配置语义及 UI/host 侧 `skills_disabled_set` 均未改动。
- 不写入 `agents.config.skills_disabled`，不删除后端技能文件。

## 验证

```bash
.venv/bin/python -m pytest tests/test_skills_compatibility.py -q
# 21 passed in 0.07s
```

（按任务约束只运行了本改动对应的测试文件，未执行全量 gate。）
