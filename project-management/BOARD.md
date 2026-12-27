# MedFlow Insight 项目看板

> 更新时间：2026-12-27T19:29:33+08:00 · 管理工具：Git + 仓库内结构化 Issue/Milestone 台账（GitHub 的本地离线等效管理工具）

## 里程碑

| 里程碑 | 任务 | 任务书计划窗口 | 状态 | 实际完成时间 | 验收条件 |
|---|---|---|---|---|---|
| M1 | 选题、调研、立项与 AI 试用 | 10.12–10.13 | ✅ Done | 2026-12-27T19:01:31+08:00 | 仓库有初始提交，样例可读，需求有预期结果 |
| M2 | 需求评审、总体与详细设计 | 10.14–10.15 | ✅ Done | 2026-12-27T19:04:06+08:00 | 两份设计可查，能用样例走通流程 |
| M3 | 实现、集成、测试和修正 | 10.16–10.21（不含周末） | ✅ Done | 2026-12-27T19:27:24+08:00 | 核心流程可运行，有改动差异和回归记录 |
| M4 | 发布、复现、报告和答辩 | 10.22–10.23 | ✅ Done | 2026-12-27T19:29:33+08:00 | 从交付版本复跑成功，能定位证据并现场修改 |

## Issues（14 项）

| ID | 标题 | 里程碑 | 优先级 | 状态 | 标签 | 证据 |
|---|---|---|---|---|---|---|
| MF-001 | 解析任务书，冻结题号04范围、用户、输入输出与验收条件 | M1 | P0 | ✅ Done | requirements | project-management/charter.md; git:b6440f2 |
| MF-002 | 盘点本机离线工具链并确定零第三方依赖技术路线 | M1 | P0 | ✅ Done | architecture, risk | project-management/charter.md; docs/04-AI协作记录.md#DR-01; artifacts/evidence/benchmark_engines.json |
| MF-003 | 编写确定性合成就诊记录生成器与可分享样例 | M1 | P0 | ✅ Done | data, feature | git:47f5872; medflow/generator.py; data/sample/; tests/test_generator.py |
| MF-004 | 编写需求规格与总体设计文档 | M2 | P0 | ✅ Done | docs | docs/01-总体设计文档.md; git:24dd89e |
| MF-005 | 编写详细设计文档（数据字典、清洗规则、指标口径） | M2 | P0 | ✅ Done | docs | docs/02-详细设计文档.md; git:24dd89e |
| MF-006 | 实现流式清洗、隔离表与 SQLite 数仓构建 | M3 | P0 | ✅ Done | etl, feature | git:61cf90c,af9b382; medflow/cleaning.py; medflow/pipeline.py; medflow/sql/marts.sql |
| MF-007 | 实现科室就诊量等分析集市与 CSV/JSON 导出 | M3 | P0 | ✅ Done | analytics | medflow/analytics.py; artifacts/tables/*.csv; artifacts/evidence/data_quality.json |
| MF-008 | 完成关键改动：按业务口径仅统计已完成就诊并增加双口径对账 | M3 | P0 | ✅ Done | key-change | git:2e06b2a; docs/07-关键改动说明.md; docs/evidence/test_record.txt |
| MF-009 | 实现离线自包含 SVG 临床分析看板 | M3 | P1 | ✅ Done | dashboard, feature | medflow/dashboard.py; medflow/assets/dashboard.css; artifacts/dashboard/index.html; docs/evidence/screenshots/ |
| MF-010 | 编写并运行黄金样例、独立对账、端到端测试 | M3 | P0 | ✅ Done | testing | tests/; docs/evidence/test_record.txt (Ran 37 tests, OK) |
| MF-011 | 完成 SQLite 流式与 pandas 内存方案的实测对比 | M3 | P1 | ✅ Done | experiment, performance | experiments/benchmark_engines.py; artifacts/evidence/benchmark_engines.json |
| MF-012 | 整理两次 AI 协作决策记录与建议验证/变更复测 | M4 | P0 | ✅ Done | ai-record | docs/04-AI协作记录.md; docs/evidence/prediction_before_retest.json; docs/evidence/scaling_retest_before_optimization.json; artifacts/evidence/scaling_retest.json; artifacts/evidence/optimization_retest.json |
| MF-013 | 制作进度看板、运行截图与实训报告（首页附任务书） | M4 | P0 | ✅ Done | report, evidence | docs/report/大数据综合实训报告_题号04.docx; docs/report/大数据综合实训报告_题号04.pdf; docs/evidence/screenshots/ |
| MF-014 | 从干净状态按 runbook 复跑、核对交付清单并发布 v1.0.0 | M4 | P0 | ✅ Done | release, reproducibility | git tag v1.0.0; docs/evidence/test_record.txt; artifacts/evidence/run_metrics.json; docs/06-运行说明.md |

## 说明

实际集中实施于系统时间 2026-12-27；Git 时间戳真实，未回填为任务书10月计划窗口。未使用真实 GitHub，采用 Git+仓库内台账等效离线管理。

机器可读台账：`board.json`；详细进度日志：`docs/05-进度与里程碑.md`。
