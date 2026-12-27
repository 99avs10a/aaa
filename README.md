# MedFlow Insight · 基于医疗大数据的临床分析系统

> 江西水利电力大学《实习（实训）任务书》· 题号 **04** · 合成数据教学项目 · 软件 **v1.0.0** · 报告模板填充版 **v1.1.1（2026年10月教学模拟稿）**

MedFlow Insight 是一个**零第三方运行时依赖、完全离线可复现**的临床就诊量分析系统：确定性生成 100 万行
合成门急诊记录 → 流式校验/归一/隔离/去重 → SQLite 单文件数仓 → 9 个分析集市 → 自包含 HTML/SVG 临床看板。

**核心验收**：“用合成记录展示科室就诊量”已由主看板、SQLite 集市、UTF-8-SIG CSV、独立参考实现四方对账。

## 一眼看结果（正式实测，seed=20251012）

| 指标 | 实测值 |
|---|---:|
| 原始合成记录 | 1,000,000 行（98,405,737 字节，SHA-256 `bf202a78…f5cff`） |
| 技术清洗通过 | 972,488 行（通过率 97.2488%） |
| 硬规则隔离 | 27,512 行（拒绝率 2.7512%） |
| 业务排除（已取消/退号/未到诊） | 58,634 行 |
| **计入科室就诊量（已完成、去重）** | **913,854 人次** |
| 覆盖科室 / 活跃日 | 12 个 / 365 天 |
| 日均就诊量 / 次均费用 | 2,503.7 人次/日 / ¥322.44 |
| 科室就诊量第一 | 呼吸内科 107,239 人次（11.73%） |
| 峰值月 / 谷值月 | 12 月 89,302 人次 / 6 月 67,950 人次，峰谷差 +31.4% |
| 端到端耗时（生成+ETL+看板） | 32.0227 s（生成 4.8187 s，ETL 26.5962 s） |
| 数仓体积 / 看板体积 | 211.46 MB / 104,032 字节 |

完整 12 科室结果见 [artifacts/tables/department_visits.csv](artifacts/tables/department_visits.csv) 与
[离线看板](artifacts/dashboard/index.html)（双击即开，无需服务器/网络）。截图见
[科室就诊量核心视图](docs/evidence/screenshots/02_dashboard_kpi_core.png) 与 [全页看板](docs/evidence/screenshots/01_dashboard_full.png)。

## 30 秒复现

运行环境：Windows / Linux / macOS，CPython **≥3.11**（实测 CPython 3.13.1，Windows 11 AMD64，SQLite 3.45.3）。
**无需 `pip install`、无需虚拟环境、无需联网、无需数据库服务。**

```powershell
cd medflow-insight
python -m medflow all                         # 生成 100 万行 → ETL → 看板 → 证据，实测约 32 秒
python -m unittest discover -s tests -v       # 37 项测试，实测约 1.9 秒
```

其他入口：

```powershell
python -m medflow generate --rows 500 --seed 20251012 --out data/sample/demo.csv
python -m medflow etl --input data/sample/demo.csv --db build/demo.sqlite3 --artifacts build/demo_out
python -m medflow dashboard --db build/demo.sqlite3 --out build/demo_out/dashboard.html
python -m medflow --help
python experiments/benchmark_engines.py       # DR-01：SQLite 流式全流程 vs pandas 内存原型
python experiments/scaling_retest.py          # 预登记预测下的 25万/50万/200万复测
```

`all` 会覆盖默认的 `data/raw/`（可再生）、`build/medflow.sqlite3`（可再生）与 `artifacts/`；原始数据、数仓、临时文件
均已写入 `.gitignore`。详细步骤与故障排查见 [运行说明](docs/06-运行说明.md)。

## 项目结构

```text
medflow-insight/
├─ medflow/                      # 生产源码（仅标准库）
│  ├─ constants.py               # 科室画像/别名/枚举/拒绝码/年龄分组：口径唯一来源
│  ├─ generator.py               # MedFlow Synth v1 确定性合成器 + 可数缺陷注入
│  ├─ cleaning.py                # 流式硬规则 E01–E07、软质量归未知、保留最早有效记录
│  ├─ pipeline.py                # 清洗落库、对账不变量、索引/集市、原子发布、证据
│  ├─ analytics.py               # 9 个集市导出 UTF-8-SIG CSV
│  ├─ dashboard.py + assets/     # 自包含 HTML + 内联 SVG + 内联 CSS
│  ├─ cli.py / __main__.py       # generate / etl / dashboard / all
│  └─ sql/marts.sql              # CTE/窗口函数/顺序扫描优化的声明式集市 SQL
├─ experiments/                  # DR-01 引擎对比、扩展性/变更条件复测
├─ tests/                        # unittest：37 项；黄金样例、边界、独立 oracle、端到端、CLI/看板
├─ data/sample/                  # 可分享 500 行合成样例 + 期望指标表（已提交）
├─ artifacts/                    # 正式 100 万行产物：看板、CSV、JSON 证据（已提交）
├─ docs/                         # 需求/总体/详细设计、测试/AI/进度/运行/复用记录、学校模板实训报告
├─ docs/reference/               # 原任务书副本、学校《实训报告模板》规范化底本
├─ docs/report/                  # 最终报告（学校模板填充版 DOCX/PDF）与设计风格归档稿
├─ project-management/           # GitHub 的本地离线等效：结构化 Issue/Milestone 台账
├─ requirements.txt              # 运行时空依赖声明
├─ requirements-dev.txt          # 仅重建 DOCX 报告可选依赖 python-docx
├─ CHANGELOG.md / LICENSE
```

## 关键设计

1. **口径唯一**：就诊量 = 通过硬规则 E01–E06、按 `visit_id` 保留最早有效记录且 `status='已完成'` 的就诊数。
   已取消/退号/未到诊保留在事实表供审计，但不计入就诊量与费用。软质量字段（年龄/性别/医保）异常归入“未知”，不丢量。
2. **全链路对账**：`raw = clean + rejected`、`clean = completed + excluded`、`Σ拒绝原因 = rejected`、
   `Σ科室就诊量 = completed`，任一失败管线抛错、看板拒绝渲染。
3. **可复核**：固定 seed 两次生成 SHA-256 相同；金额整数分存储；CSV 导出一律 UTF-8-SIG；运行证据含环境、输入哈希、阶段耗时、行数。
4. **独立验证**：黄金样例 37 行人工预期 + `tests/reference_oracle.py` 独立重写规则，与生产实现对 12,000 行样本的
   清洗、拒绝码、科室完成量逐项一致。
5. **有取舍的性能优化**：SQLite 全流程比 pandas 原型慢约 5.1 倍但峰值内存约一半且零依赖；
   大样本下发现集市聚合误走二级索引回表，显式 `NOT INDEXED` 后 200 万行 ETL 从 76.82 s 降到 55.92 s（−27.21%）。
6. **真实 AI 记录**：两次决策记录、比较两种协作方案、保留一次性能预测失准与优化复测全过程，不伪造聊天/GitHub 截图。

## 交付文档索引

| 文档 | 内容 |
|---|---|
| [实训报告（DOCX）](docs/report/大数据综合实训报告_题号04.docx) · [PDF](docs/report/大数据综合实训报告_题号04.pdf) | **按学校《实训报告模板》填充、并按指导教师要求呈现为“2026年10月份学生报告”教学模拟稿的最终版**：25页，保留手写体封面/七段结构/手写评阅页；正文宋体小四1.5倍行距、四边距2cm；目录真实页码、7张截图、10张正文表；正文与进度日期统一按模板实训周期2026-10-12至10-23呈现并标注“教学模拟稿”，数据/测试/结论与原始证据不变；全文中文约9145字（含表格）、小结体会约2074字 |
| [学校模板填充说明](docs/09-学校模板填充说明.md) | 旧版`.doc`只读修复、模板保留项/替换项、格式标准落实、重建与核验 |
| [设计风格版归档稿](docs/report/archive/大数据综合实训报告_题号04_设计风格版.pdf) | 早期AI设计风格报告（44页、首页附任务书、强调色标题、真实时间戳）；仅作历史对照，提交以学校模板填充版为准 |
| [报告派生插图（2026-10教学模拟）](docs/report/simulation_assets_2026-10/) | 由真实证据页按模板周期映射日期后重新渲染；原始真实截图仍保留在 `docs/evidence/screenshots/` 未被修改 |
| [总体设计文档](docs/01-总体设计文档.md) | 用户、可检验需求、架构、技术选型、规模、隐私风险 |
| [详细设计文档](docs/02-详细设计文档.md) | 合成模型、字段字典、E01–E07、数仓/集市、看板、复杂度 |
| [测试记录](docs/03-测试记录.md) | 37 项用例清单、黄金样例逐行预期、实测结果与回归 |
| [AI 协作记录](docs/04-AI协作记录.md) | 两方案比较、工具/智能体/模型、DR-01/DR-02、建议验证与失准复盘 |
| [进度与里程碑](docs/05-进度与里程碑.md) | 计划 vs 实际、阻碍与处理、Issue 台账、提交/标签映射 |
| [运行说明](docs/06-运行说明.md) | 环境、命令、产物、从干净状态复跑、常见问题 |
| [关键改动说明](docs/07-关键改动说明.md) | diff、测试、设计理由、供本人答辩复核的代码解释 |
| [复用、引用与依赖清单](docs/08-复用引用与依赖清单.md) | 第三方依赖为零的证明、可选文档工具、引用出处 |
| [项目看板 JSON](project-management/board.json) | 14 个 Issue、M1–M4 状态与证据链接 |

## 数据伦理声明

本项目全部患者、就诊、费用、科室流量均为 **MedFlow Synth v1 算法合成的教学数据**，不含任何真实患者信息、姓名、证件或联系方式。
费用/年龄分布/季节因子是教学参数，合成规律不能用于推断真实医院运营或疾病流行，不得用于临床决策、医院绩效或真实流行病学结论。
若未来接入授权脱敏真实数据，须先完成合规评审并替换生成层，保留清洗与审计框架。

## 许可

项目原创代码采用 [MIT License](LICENSE)。第三方运行时依赖为 0；报告重建仅使用本机随环境提供的 `python-docx`，详见依赖清单。最终报告使用学校《实训报告模板》填充；桌面原件未被修改，规范化模板底本随 `docs/reference/` 提交。
