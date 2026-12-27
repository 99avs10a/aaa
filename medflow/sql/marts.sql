-- MedFlow Insight 分析集市（SQLite 3.45+）
-- 统一指标口径：仅 status = '已完成' 且 is_completed = 1 的技术有效去重就诊记录计入“就诊量”。
-- 已取消 / 退号 / 未到诊保留在 fact_visit 中用于审计，但不进入任何就诊量/费用集市。
--
-- 查询计划说明（实测优化）：集市是一次性全表聚合，而二级索引只覆盖 department/is_completed 或
-- visit_date/is_completed，不含 fee_cents 等聚合列。若允许走索引，SQLite 会为每行回表随机读取，
-- 200 万行实测使 indexes_and_marts 从线性退化为约 4.3 倍增长。这里显式 NOT INDEXED 强制顺序扫描，
-- 索引仍保留给后续按科室/日期过滤的交互查询使用。

DROP TABLE IF EXISTS mart_department_visits;
CREATE TABLE mart_department_visits AS
WITH completed AS (
    SELECT * FROM fact_visit NOT INDEXED WHERE is_completed = 1
),
dept AS (
    SELECT department,
           COUNT(*) AS visits,
           SUM(fee_cents) AS total_fee_cents,
           CAST(ROUND(AVG(fee_cents)) AS INTEGER) AS avg_fee_cents
    FROM completed
    GROUP BY department
),
monthly AS (
    SELECT department, substr(visit_date, 1, 7) AS month, COUNT(*) AS c
    FROM completed
    GROUP BY department, substr(visit_date, 1, 7)
),
peak_ranked AS (
    SELECT department, month, c,
           ROW_NUMBER() OVER (PARTITION BY department ORDER BY c DESC, month ASC) AS rn
    FROM monthly
),
peaks AS (
    SELECT department, month AS peak_month, c AS peak_month_visits
    FROM peak_ranked WHERE rn = 1
)
SELECT ROW_NUMBER() OVER (ORDER BY d.visits DESC, d.department ASC) AS dept_rank,
       d.department,
       d.visits,
       ROUND(d.visits * 100.0 / (SELECT SUM(visits) FROM dept), 2) AS share_pct,
       d.total_fee_cents,
       d.avg_fee_cents,
       p.peak_month,
       p.peak_month_visits
FROM dept d JOIN peaks p ON p.department = d.department;

DROP TABLE IF EXISTS mart_monthly_visits;
CREATE TABLE mart_monthly_visits AS
SELECT substr(visit_date, 1, 7) AS month,
       COUNT(*) AS visits,
       ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS share_pct,
       COUNT(DISTINCT visit_date) AS active_days,
       ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT visit_date), 1) AS avg_daily_visits,
       SUM(fee_cents) AS total_fee_cents
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY substr(visit_date, 1, 7)
ORDER BY month;

DROP TABLE IF EXISTS mart_monthly_department;
CREATE TABLE mart_monthly_department AS
SELECT substr(visit_date, 1, 7) AS month,
       department,
       COUNT(*) AS visits
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY substr(visit_date, 1, 7), department
ORDER BY month, department;

DROP TABLE IF EXISTS mart_daily_visits;
CREATE TABLE mart_daily_visits AS
SELECT visit_date,
       COUNT(*) AS visits,
       SUM(fee_cents) AS total_fee_cents
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY visit_date
ORDER BY visit_date;

DROP TABLE IF EXISTS mart_hourly_visits;
CREATE TABLE mart_hourly_visits AS
SELECT CAST(substr(visit_time, 1, 2) AS INTEGER) AS hour,
       COUNT(*) AS visits,
       ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS share_pct,
       COUNT(DISTINCT visit_date) AS active_days,
       ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT visit_date), 1) AS avg_visits_per_active_day
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY CAST(substr(visit_time, 1, 2) AS INTEGER)
ORDER BY hour;

DROP TABLE IF EXISTS mart_age_groups;
CREATE TABLE mart_age_groups AS
WITH groups(age_group, sort_order) AS (
    VALUES ('少年儿童（0–14岁）', 1),
           ('青年（15–34岁）', 2),
           ('中年（35–59岁）', 3),
           ('老年（≥60岁）', 4),
           ('年龄未知', 5)
),
observed AS (
    SELECT age_group, COUNT(*) AS visits
    FROM fact_visit NOT INDEXED
    WHERE is_completed = 1
    GROUP BY age_group
)
SELECT g.age_group,
       g.sort_order,
       COALESCE(o.visits, 0) AS visits,
       ROUND(COALESCE(o.visits, 0) * 100.0 / (SELECT COUNT(*) FROM fact_visit NOT INDEXED WHERE is_completed = 1), 2) AS share_pct
FROM groups g
LEFT JOIN observed o ON o.age_group = g.age_group
ORDER BY g.sort_order;

DROP TABLE IF EXISTS mart_gender_visits;
CREATE TABLE mart_gender_visits AS
SELECT gender,
       COUNT(*) AS visits,
       ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS share_pct
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY gender
ORDER BY visits DESC, gender ASC;

DROP TABLE IF EXISTS mart_insurance_visits;
CREATE TABLE mart_insurance_visits AS
SELECT insurance_type,
       COUNT(*) AS visits,
       ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS share_pct,
       CAST(ROUND(AVG(fee_cents)) AS INTEGER) AS avg_fee_cents
FROM fact_visit NOT INDEXED
WHERE is_completed = 1
GROUP BY insurance_type
ORDER BY visits DESC, insurance_type ASC;

DROP TABLE IF EXISTS mart_kpis;
CREATE TABLE mart_kpis AS
WITH completed AS (
    SELECT * FROM fact_visit NOT INDEXED WHERE is_completed = 1
),
tot AS (
    SELECT COUNT(*) AS total_visits,
           COUNT(DISTINCT department) AS departments_with_visits,
           COUNT(DISTINCT visit_date) AS active_days,
           SUM(fee_cents) AS total_fee_cents,
           CAST(ROUND(AVG(fee_cents)) AS INTEGER) AS avg_fee_cents
    FROM completed
),
top AS (
    SELECT department, COUNT(*) AS v
    FROM completed
    GROUP BY department
    ORDER BY v DESC, department ASC
    LIMIT 1
),
peak AS (
    SELECT substr(visit_date, 1, 7) AS month, COUNT(*) AS v
    FROM completed
    GROUP BY substr(visit_date, 1, 7)
    ORDER BY v DESC, month ASC
    LIMIT 1
)
SELECT tot.total_visits,
       tot.departments_with_visits,
       tot.active_days,
       ROUND(tot.total_visits * 1.0 / tot.active_days, 1) AS avg_daily_visits,
       tot.total_fee_cents,
       tot.avg_fee_cents,
       top.department AS busiest_department,
       top.v AS busiest_department_visits,
       peak.month AS peak_month,
       peak.v AS peak_month_visits
FROM tot, top, peak;

DROP TABLE IF EXISTS etl_reject_stats;
CREATE TABLE etl_reject_stats AS
SELECT reject_code, COUNT(*) AS rejected_rows
FROM quarantine_visit
GROUP BY reject_code
ORDER BY reject_code;

ANALYZE;
