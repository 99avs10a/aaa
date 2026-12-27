# 可分享样例（100% 合成）

本目录提供不依赖大文件即可审阅的最小样例：

- `visits_sample.csv`：MedFlow Synth v1 生成，`rows=500`，`seed=20251012`，UTF-8，49,332 字节；
  SHA-256 `2361c1240200afa5d034d35865cd274ff6c9a0b37b5d09b28891919f4d5bcbd2`。
- `visits_sample.meta.json`：生成器版本、seed、行数、哈希与各类缺陷注入分支计数。
- `expected_tables/`：用最终 v1.0.0 管线对该样例实际运行后的 9 个期望指标 CSV（UTF-8-SIG，可直接用 Excel 打开）。

## 样例实测摘要

| 阶段 | 行数 |
|---|---:|
| 原始合成记录 | 500 |
| 技术隔离（E01–E07） | 14（2.80%） |
| 技术有效 clean | 486 |
| 其中已完成 completed | 462 |
| 业务排除（已取消/退号/未到诊） | 24 |

科室完成量第一为 **呼吸内科 62 人次（13.42%）**，12 个科室全部有量。完整结果见
`expected_tables/department_visits.csv`、`quality_rejections.csv` 等。

## 自行复跑并比对

在仓库根目录执行：

```powershell
python -m medflow etl --input data/sample/visits_sample.csv --db build/sample_check.sqlite3 --artifacts build/sample_check_out
```

然后把 `build/sample_check_out/tables/*.csv` 与 `data/sample/expected_tables/` 同名文件比较，应逐字节一致
（除路径/耗时外，指标完全确定）。也可对小样例生成看板：

```powershell
python -m medflow dashboard --db build/sample_check.sqlite3 --out build/sample_check_out/dashboard.html
```

> 注意：`tests/fixtures/golden_raw.csv` 是另一份**人工构造**的 37 行规则测试夹具（期望计数也是手算/独立 oracle），
> 与本目录随机生成的 500 行样例用途不同。所有记录均为合成数据，不含真实个人信息。

