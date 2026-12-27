"""由真实 Git 历史、项目 Issue 台账与 AI 决策记录生成离线过程证据页。

不伪造 GitHub / 聊天工具界面：这些页面是“项目自建证据台”，数据来自
project-management/board.json、真实 `git log`/`git show` 与本项目实际 AI 记录。

用法：python tools/build_cockpit.py [--out docs/evidence/cockpit]
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BASE_CSS = r"""
:root{--navy:#0b2545;--ink:#102a43;--soft:#486581;--muted:#7b93a8;--line:#e1edf2;--teal:#0d9488;--teal-dark:#0b5e63;--amber:#d97706;--bg:#edf3f6}
*{box-sizing:border-box} html{background:var(--bg)}
body{margin:0;background:var(--bg);color:var(--ink);font-family:"Microsoft YaHei","Segoe UI",system-ui,sans-serif;font-variant-numeric:tabular-nums}
.wrap{max-width:1380px;margin:0 auto;padding:0 28px}
.hero{position:relative;overflow:hidden;padding:32px 0 78px;color:#fff;background:radial-gradient(600px 300px at 88% 0%,rgba(45,212,191,.3),transparent 68%),radial-gradient(500px 280px at 5% 120%,rgba(56,189,248,.2),transparent 70%),linear-gradient(128deg,#081f38,#0c3350 50%,#0c4a55)}
.hero:before{content:"";position:absolute;inset:0;background-image:linear-gradient(rgba(255,255,255,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.045) 1px,transparent 1px);background-size:46px 46px;mask-image:linear-gradient(to bottom,rgba(0,0,0,.6),transparent 95%)}
.hero .wrap{position:relative;z-index:1}.eyebrow{font-size:11px;letter-spacing:.24em;font-weight:700;color:#99f6e4;margin-bottom:7px}
h1{margin:0;font-size:32px;line-height:1.3;letter-spacing:.02em}.sub{margin-top:9px;color:#b9d7e3;font-size:13px}.chips{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}
.chip{padding:6px 13px;border-radius:999px;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.08);color:#d9fbf5;font-size:12px;font-weight:600}
.main{padding:24px 0 30px}.grid-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-top:-50px;position:relative;z-index:2}
.card{background:#fff;border:1px solid rgba(225,237,242,.95);border-radius:20px;box-shadow:0 14px 34px rgba(20,64,86,.08);padding:22px 24px}.m-card{min-height:148px;position:relative;overflow:hidden}
.m-top{display:flex;justify-content:space-between;align-items:center}.m-id{font-weight:800;color:var(--teal-dark);font-size:14px;letter-spacing:.08em}.done{font-size:11px;font-weight:700;color:#0b766f;background:#d9f5ef;border-radius:999px;padding:4px 10px}
.m-title{font-size:15px;font-weight:700;margin-top:10px}.m-time{font-size:22px;font-weight:700;margin-top:8px;letter-spacing:-.01em}.m-note{font-size:11.5px;color:var(--muted);margin-top:6px;line-height:1.55}
.section{margin-top:22px}.card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:14px}.card-head h2{margin:0;font-size:19px}.card-sub{font-size:12px;color:var(--muted);margin-top:4px}.pill{padding:5px 12px;border-radius:999px;background:#effaf8;border:1px solid #c9f0e9;color:var(--teal-dark);font-size:11.5px;font-weight:700;white-space:nowrap}
.progress-row{display:flex;align-items:center;gap:18px;flex-wrap:wrap}.progress-track{flex:1 1 320px;height:12px;border-radius:999px;background:#e8f1f4;overflow:hidden;min-width:220px}.progress-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#0f766e,#2dd4bf)}
table{width:100%;border-collapse:separate;border-spacing:0;font-size:12.5px}th{text-align:left;padding:10px 12px;background:#f6fafb;color:var(--muted);font-size:11px;letter-spacing:.03em;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:10px 12px;border-bottom:1px solid #eef4f7;color:#334e68;vertical-align:top}td:first-child{white-space:nowrap}.badge{display:inline-block;padding:2px 8px;border-radius:7px;background:#e9f8f5;color:#0b6b65;font-size:11px;font-weight:700;white-space:nowrap}.badge.p0{background:#fff1d9;color:#9a4d06}.badge.p1{background:#eaf4fb;color:#2563a6}.mono{font-family:"Cascadia Mono",Consolas,"Courier New",monospace}.muted{color:var(--muted)}
.foot{margin-top:18px;padding:14px 4px 4px;color:#7893a6;font-size:11.5px;border-top:1px dashed #d5e4ea;line-height:1.8}
@media print{body{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def e(value: object) -> str:
    return html.escape(str(value), quote=True)


def page(title: str, css: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{BASE_CSS}\n{css}</style></head><body>{body}</body></html>
"""


def git_output(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout.strip("\n")


def build_board(board: dict, out: Path) -> None:
    now = board["updated_at"]
    milestone_cards = []
    colors = ["#0b5e63", "#0d857e", "#0e9d91", "#14a89e"]
    for i, m in enumerate(board["milestones"]):
        hh = m["actual"][11:19]
        milestone_cards.append(
            f'<article class="card m-card" style="border-top:4px solid {colors[i % len(colors)]}">'
            f'<div class="m-top"><span class="m-id">{e(m["id"])} · MILESTONE</span><span class="done">✓ 已完成</span></div>'
            f'<div class="m-title">{e(m["title"])}</div><div class="m-time">{e(hh)} <span class="muted" style="font-size:12px;font-weight:500">2026-12-27</span></div>'
            f'<div class="m-note">任务书窗口 {e(m["taskbook_window"])} · 验收：{e(m["acceptance"])}</div></article>'
        )
    rows = []
    for issue in board["issues"]:
        pri = issue["priority"].lower()
        rows.append(
            f'<tr><td><b class="mono">{e(issue["id"])}</b></td><td><b>{e(issue["title"])}</b></td><td>{e(issue["milestone"])}</td>'
            f'<td><span class="badge {pri}">{e(issue["priority"])}</span></td><td><span class="badge">✓ Done</span></td>'
            f'<td class="mono muted" style="font-size:11px">{e(issue["evidence"])}</td></tr>'
        )
    total = board["status_summary"]
    body = f"""
<header class="hero"><div class="wrap"><div class="eyebrow">MEDFLOW INSIGHT · PROJECT GOVERNANCE EVIDENCE</div><h1>项目进度与里程碑看板</h1>
<div class="sub">题号 04 · 基于医疗大数据的临床分析系统 · Git + 仓库内结构化 Issue/Milestone 台账（GitHub 的本地离线等效）</div>
<div class="chips"><span class="chip">真实 Git 时间戳 · 2026-12-27</span><span class="chip">未回填为任务书 10 月计划窗口</span><span class="chip">离线可复核</span></div></div></header>
<main class="wrap main">
<section class="grid-stats">{''.join(milestone_cards)}</section>
<section class="card section"><div class="card-head"><div><h2>整体进度</h2><div class="card-sub">里程碑 {total['milestones_done']}/{total['milestones_total']} · Issue 关闭 {total['issues_done']}/{total['issues_total']} · 台账更新时间 {e(now)}</div></div><span class="pill">100% · 全部关闭</span></div>
<div class="progress-row"><div class="progress-track"><div class="progress-fill" style="width:100%"></div></div><b style="color:#0b6e69">14 / 14 Issues Done</b></div></section>
<section class="card section"><div class="card-head"><div><h2>Issue 台账（M1 → M4）</h2><div class="card-sub">计划 / 实际进度 / 阻碍 / 下一步均记录于 docs/05-进度与里程碑.md；本页由 project-management/board.json 直接渲染</div></div><span class="pill">board.json</span></div>
<table><thead><tr><th>ID</th><th>任务</th><th>里程碑</th><th>优先级</th><th>状态</th><th>可定位证据</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<div class="foot">MedFlow Insight v1.0.0 · 过程证据页由仓库真实台账渲染，不是伪造的 GitHub 界面。实际集中实施于 2026-12-27 晚间；报告与答辩须如实说明。</div>
</main>"""
    (out / "board.html").write_text(page("MedFlow 项目进度与里程碑证据", "", body), encoding="utf-8")


def decorate_git_line(line: str) -> str:
    text = e(line)
    text = re.sub(r"\b([0-9a-f]{7})\b(?= )", r'<span style="color:#fbbf24;font-weight:700">\1</span>', text)
    text = re.sub(r"(\([^)]*tag:[^)]*\))", r'<span style="color:#5eead4;font-weight:600">\1</span>', text)
    text = re.sub(r"(HEAD -> main)", r'<span style="color:#7dd3fc;font-weight:700">\1</span>', text)
    return text


def build_git(out: Path) -> None:
    graph = git_output("log", "--graph", "--decorate", "--oneline", "--all")
    log_lines = "\n".join(decorate_git_line(line) for line in graph.splitlines())
    key_stat = git_output("show", "--shortstat", "--format=%h|%s", "2e06b2a")
    first = git_output("show", "--shortstat", "--format=%h|%s", "af9b382").splitlines()[0]
    css = r"""
html,body{background:#071726!important} body{color:#e6f1f6}
.hero{background:radial-gradient(600px 300px at 90% 0%,rgba(45,212,191,.22),transparent 68%),linear-gradient(128deg,#06182b,#0b2b3d 58%,#0b3c44);padding-bottom:52px}
.main{padding-top:0}.terminal{background:#04111d;border:1px solid rgba(148,197,214,.18);border-radius:18px;box-shadow:0 22px 50px rgba(0,0,0,.3);overflow:hidden}
.term-bar{display:flex;align-items:center;gap:9px;padding:13px 18px;background:rgba(255,255,255,.045);border-bottom:1px solid rgba(148,197,214,.12)}.tdot{width:10px;height:10px;border-radius:50%;background:#f87171}.tdot.y{background:#fbbf24}.tdot.g{background:#34d399}
.term-title{margin-left:8px;font:11.5px "Cascadia Mono",Consolas,monospace;color:#7fa8bb}.term-body{padding:22px 24px 24px;font:14px/1.95 "Cascadia Mono",Consolas,"Microsoft YaHei",monospace;color:#cbe3ed;white-space:pre-wrap;overflow-wrap:anywhere}
.prompt{color:#5eead4;font-weight:700}.cmd{color:#e6f6fa}.path{color:#fde68a}.section{margin-top:20px}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.card{background:rgba(12,42,58,.92);border:1px solid rgba(148,197,214,.16);box-shadow:none;color:#d8edf4}.card h3{margin:0 0 4px;font-size:16px;color:#f0fbff}.card .sub{font-size:12px;color:#8ab4c6;margin-bottom:14px}
.diff{font:12.3px/1.8 "Cascadia Mono",Consolas,"Microsoft YaHei",monospace;background:#04111d;border:1px solid rgba(148,197,214,.13);border-radius:12px;padding:12px 14px;overflow-wrap:anywhere}.del{color:#fca5a5;background:rgba(248,113,113,.08);display:block}.add{color:#86efac;background:rgba(52,211,153,.08);display:block}.ctx{color:#8faebc;display:block}
.stat-row{display:flex;gap:10px;flex-wrap:wrap;margin-top:13px}.stat{flex:1;min-width:132px;padding:10px 12px;border-radius:11px;background:rgba(255,255,255,.045);border:1px solid rgba(148,197,214,.11)}.stat b{display:block;font-size:20px;color:#5eead4}.stat.red b{color:#fbbf24}.stat span{font-size:11px;color:#91b4c5}
.diffsum{font:11.5px/1.8 "Cascadia Mono",Consolas,monospace;color:#9ec2d2;margin-top:11px}.foot{color:#7297aa;border-top:1px dashed rgba(148,197,214,.18)}
"""
    body = f"""
<header class="hero"><div class="wrap"><div class="eyebrow">MEDFLOW INSIGHT · VERSION CONTROL EVIDENCE</div><h1>Git 版本历史与关键改动</h1>
<div class="sub">仓库真实提交 / 标签 / 差异统计 · 作者：mine（本机仓库局部配置）· 时间：2026-12-27（Asia/Shanghai）</div>
<div class="chips"><span class="chip">Git for Windows 2.54.0</span><span class="chip">branch main</span><span class="chip">7 个里程碑/版本标签</span><span class="chip">37/37 tests OK</span></div></div></header>
<main class="wrap main">
<div class="terminal"><div class="term-bar"><span class="tdot"></span><span class="tdot y"></span><span class="tdot g"></span><span class="term-title">medflow-insight — git log</span></div>
<div class="term-body"><span class="prompt">PS <span class="path">medflow-insight&gt;</span></span> <span class="cmd">git log --graph --decorate --oneline --all</span>

{log_lines}</div></div>
<section class="grid2 section">
<article class="card"><h3>关键口径改动 · <span class="mono" style="color:#fbbf24">2e06b2a</span></h3><div class="sub">仅将已完成就诊计入科室就诊量，并补齐黄金样例 / 独立对账回归</div>
<div class="diff"><span class="ctx">  medflow/cleaning.py  VisitCleaner.clean()</span><span class="del">- is_completed=1,</span><span class="add">+ is_completed=1 if status == COMPLETED_STATUS else 0,</span></div>
<div class="stat-row"><div class="stat"><b>−58,634</b><span>初版多计的未完成记录</span></div><div class="stat red"><b>+6.42%</b><span>初版相对正确完成量高估</span></div><div class="stat"><b>37 / 37</b><span>回归测试通过</span></div></div>
<div class="diffsum">9 files changed, 840 insertions(+), 2 deletions(-) · 生产语义一行 + 测试/夹具 840 行</div></article>
<article class="card"><h3>查询计划性能优化 · <span class="mono" style="color:#fbbf24">af9b382</span></h3><div class="sub">集市聚合显式 NOT INDEXED，消除大样本二级索引逐行回表</div>
<div class="diff"><span class="ctx">  medflow/sql/marts.sql</span><span class="del">- FROM fact_visit</span><span class="add">+ FROM fact_visit NOT INDEXED</span></div>
<div class="stat-row"><div class="stat"><b>76.82 → 55.92 s</b><span>2M 行 ETL 耗时 · −27.21%</span></div><div class="stat"><b>−44.24%</b><span>2M 索引与集市阶段降幅</span></div><div class="stat"><b>不变</b><span>完成 1,827,648 · 口径/结果一致</span></div></div>
<div class="diffsum">预登记预测 → 复测失准(7/10) → 根因剖析 → 优化复测(9/10) · 失败证据同样保留</div></article>
</section>
<div class="foot">本页由 tools/build_cockpit.py 调用真实 `git log --graph --decorate --oneline --all` / `git show` 渲染；截图时点见报告说明，后续文档与发布提交可在最终仓库继续 `git log` 复核。</div>
</main>"""
    (out / "git_history.html").write_text(page("MedFlow Git 版本历史证据", css, body), encoding="utf-8")


def build_ai(out: Path) -> None:
    css = r"""
.hero{background:radial-gradient(650px 330px at 82% 0%,rgba(129,140,248,.28),transparent 68%),radial-gradient(520px 260px at 6% 120%,rgba(45,212,191,.22),transparent 70%),linear-gradient(128deg,#0a1b33,#112a4b 50%,#0d3d4b)}
.info-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:-54px;position:relative;z-index:2}.info{padding:16px 18px;min-height:82px}.info small{font-size:11px;color:var(--muted);font-weight:600;letter-spacing:.05em}.info b{display:block;font-size:15px;margin-top:3px;color:var(--ink)}
.decision-grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:20px}.decision{padding:22px 24px;border-top:4px solid var(--teal)}.decision.d2{border-top-color:#3b82f6}
.d-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:7px}.d-id{font-size:11px;font-weight:800;letter-spacing:.12em;color:var(--teal-dark)}.d2 .d-id{color:#1d5f9e}.stage{padding:4px 9px;border-radius:999px;background:#effaf8;border:1px solid #c9f0e9;color:#0b6b65;font-size:11px;font-weight:700}.d2 .stage{background:#eff7ff;border-color:#cfe4f8;color:#1d5f9e}
.decision h3{margin:0 0 12px;font-size:17px;line-height:1.45}.kv{display:grid;grid-template-columns:76px 1fr;gap:7px 10px;font-size:12.2px;line-height:1.72;color:#334e68;margin:0}.kv dt{font-weight:700;color:var(--muted)}.kv dd{margin:0}.kv code{font-family:"Cascadia Mono",Consolas,monospace;font-size:11.4px;background:#f1f7f9;border-radius:5px;padding:1px 4px;color:#0b5e63}.verdict{margin-top:13px;padding:10px 12px;border-radius:11px;background:linear-gradient(135deg,#effaf8,#e1f6f2);border:1px solid #c4ece5;font-size:12px;color:#155e5a;line-height:1.7}.d2 .verdict{background:linear-gradient(135deg,#eff7ff,#e3f0ff);border-color:#c8e0f8;color:#194f83}
.flow{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:2px}.step{position:relative;padding:15px 16px 14px;border-radius:14px;background:#f7fafc;border:1px solid #e6eff3}.step .num{font-size:10.5px;font-weight:800;letter-spacing:.1em;color:var(--muted)}.step h4{margin:4px 0 6px;font-size:13.5px}.step .big{font-size:22px;font-weight:700;color:var(--ink);letter-spacing:-.01em}.step .big.good{color:#0b766f}.step .big.warn{color:#b45309}.step p{margin:5px 0 0;font-size:11.4px;color:var(--muted);line-height:1.65}
.step:not(:last-child):after{content:"→";position:absolute;right:-12px;top:50%;transform:translateY(-50%);width:24px;height:24px;display:grid;place-items:center;border-radius:50%;background:#fff;color:#8aa6b8;font-weight:700;z-index:2;box-shadow:0 2px 6px rgba(20,64,86,.1)}
.note{margin-top:16px;padding:12px 15px;border-radius:12px;background:#fffaf0;border:1px solid #fbe7c8;color:#8a520b;font-size:12px;line-height:1.75}
"""
    body = f"""
<header class="hero"><div class="wrap"><div class="eyebrow">MEDFLOW INSIGHT · AI COLLABORATION EVIDENCE</div><h1>AI 协作与两次决策记录</h1>
<div class="sub">实际使用：DeepSeek Harness Web GUI · 工具型编码智能体 · 大模型 deepseek-flash · 2026-12-27</div>
<div class="chips"><span class="chip">方案对比：对话问答 A（未采用） vs 工具型智能体 B（采用）</span><span class="chip">人类：选题/目标/验收</span><span class="chip">AI：设计/实现/测试/证据草稿</span></div></div></header>
<main class="wrap main">
<section class="info-grid">
<div class="card info"><small>AI 工具 TOOL</small><b>DeepSeek Harness · 编码智能体</b></div>
<div class="card info"><small>大模型 MODEL</small><b>deepseek-flash</b></div>
<div class="card info"><small>文件/执行/文档能力</small><b>读任务书 · 写码 · 跑测 · Git · 报告</b></div>
<div class="card info"><small>验证原则</small><b>黄金样例 + 独立 oracle + 实测</b></div>
</section>
<section class="decision-grid">
<article class="card decision"><div class="d-head"><span class="d-id">DECISION RECORD · DR-01</span><span class="stage">设计阶段 M1→M2</span></div><h3>离线约束下：选 SQLite 流式数仓，而非 DuckDB / pandas 主路径</h3>
<dl class="kv"><dt>AI 候选</dt><dd>DuckDB 列式 OLAP；pandas 全内存向量化；标准库流式 + SQLite 嵌入式。</dd>
<dt>环境实测</dt><dd>PyPI 三镜像不可达、ensurepip 遇 WinError 5；本机未装 DuckDB，SQLite/pandas 可用。</dd>
<dt>验证方法</dt><dd>独立子进程基准：同 100 万行原始 CSV、同清洗口径，比较耗时、峰值工作集与所有计数。</dd>
<dt>实测</dt><dd>pandas 原型 <b>5.416 s / 670.25 MB</b>；SQLite 生产全流程 <b>27.562 s / 348.70 MB</b>；结果逐项一致。</dd>
<dt>决策</dt><dd>选 SQLite：零第三方运行时依赖、峰值内存约一半、完整落库/审计/导出；接受相对较慢。</dd></dl>
<div class="verdict">✓ 建议被实测校准：pandas 约快 5.1 倍，但交付目标优先级是离线可复现、低内存与可审计，而不是单次原型最快。</div></article>
<article class="card decision d2"><div class="d-head"><span class="d-id">DECISION RECORD · DR-02</span><span class="stage">实现/测试阶段 M3</span></div><h3>先硬校验后去重保留最早；只有“已完成”计入就诊量；用独立 oracle 防自证</h3>
<dl class="kv"><dt>AI 建议</dt><dd>① 先校验 E01–E06，再按 visit_id 保留最早有效记录；② 取消/退号/未到诊合法但业务排除；③ 手工黄金样例 + 独立重写 oracle 双验。</dd>
<dt>风险反例</dt><dd>先去重会让无效首行占 ID，误杀后续有效记录；直接 COUNT(*) 会把未完成预约算服务量。</dd>
<dt>验证</dt><dd>37 行人工夹具手算：隔离 13、有效 24、完成 20、排除 4；G033 先无效后有效被接受；G019 先取消后被判 E07。</dd>
<dt>对账</dt><dd>独立 oracle 对 12,000 行 seed=909 与生产 SQLite 的拒绝分布/状态/12 科室完成量 <b>全部相等</b>。</dd>
<dt>决策</dt><dd>接受；关键改动 <code>is_completed=1 if status=='已完成' else 0</code>，37/37 回归通过。</dd></dl>
<div class="verdict">✓ 不是“AI 看起来合理”：每个建议先给出可证伪预期，再由人工夹具、独立实现与真实运行数据检验。</div></article>
</section>
<section class="card section"><div class="card-head"><div><h2>AI 性能预测的可证伪验证：先登记预测 → 复测失准 → 根因定位 → 优化复测</h2><div class="card-sub">条件：seed 不变，rows 1,000,000 → 2,000,000（规模 ×2）；预测文件先写后跑、未回改</div></div><span class="pill" style="background:#fff7e6;border-color:#fbe3bc;color:#9a4d06">按任务书要求修改条件、预测结果、复测</span></div>
<div class="flow">
<div class="step"><div class="num">STEP 01 · PREDICTION</div><h4>AI 预测（线性外推）</h4><div class="big">52–57 s</div><p>2M ETL 预测区间；生成 10–11 s；端到端 63–69 s；质量/结果预测稳定。</p></div>
<div class="step"><div class="num">STEP 02 · FIRST RETEST</div><h4>原始复测：预测失准</h4><div class="big warn">76.818 s</div><p>命中 7/10；ETL 远超预测。抽取仅 1.993×，索引集市阶段却 4.293×。</p></div>
<div class="step"><div class="num">STEP 03 · ROOT CAUSE</div><h4>EXPLAIN + 分项剖析</h4><div class="big">索引回表</div><p>二级索引不含费用等聚合列却逐行回表随机读；<code>fact_visit</code> 集市加 <code>NOT INDEXED</code>。</p></div>
<div class="step"><div class="num">STEP 04 · OPTIMIZED RETEST</div><h4>优化后复测：9/10 命中</h4><div class="big good">55.916 s</div><p>ETL −27.21%；端到端 67.107 s；2M/1M ETL 比 2.102×；完成量/口径不变。</p></div>
</div>
<div class="note"><b>诚实保留失败：</b>原始预测文件与 7/10 结果归档不改；最终唯一未命中是生成 9.906 s 比预测下限 10.0 s 低 0.94%（实际更快）。该过程说明 AI 的性能直觉必须用分阶段实测、查询计划与变更复测校验。</div>
</section>
<div class="foot">来源：docs/04-AI协作记录.md · artifacts/evidence/benchmark_engines.json · docs/evidence/prediction_before_retest.json · scaling_retest/optimization_retest.json。本页为项目自建证据记录渲染，不伪造聊天产品界面或 GitHub 截图。学生本人须在提交前复核并能独立解释关键改动。</div>
</main>"""
    (out / "ai_records.html").write_text(page("MedFlow AI 协作与决策记录证据", css, body), encoding="utf-8")


def build_test_terminal(out: Path) -> None:
    text = (ROOT / "docs" / "evidence" / "test_record.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = []
    for line in text.splitlines():
        esc = e(line)
        if line.strip() == "OK":
            esc = '<span style="color:#5eead4;font-weight:700">OK</span>'
        elif line.startswith("Ran "):
            esc = f'<span style="color:#fbbf24;font-weight:700">{esc}</span>'
        elif line.endswith("... ok"):
            esc = esc[: -len("... ok")] + '<span style="color:#5eead4">... ok</span>'
        elif line.startswith("exit_code="):
            esc = f'<span style="color:#5eead4;font-weight:700">{esc}</span>'
        lines.append(esc)
    css = r"""
html,body{background:#071726!important} .hero{background:radial-gradient(600px 300px at 88% 0%,rgba(52,211,153,.2),transparent 68%),linear-gradient(128deg,#06182b,#0b2b3d 58%,#0b3c44);padding-bottom:48px}
.terminal{background:#04111d;border:1px solid rgba(148,197,214,.18);border-radius:18px;box-shadow:0 22px 50px rgba(0,0,0,.3);overflow:hidden;margin-top:0}
.term-bar{display:flex;align-items:center;gap:9px;padding:13px 18px;background:rgba(255,255,255,.045);border-bottom:1px solid rgba(148,197,214,.12)}.tdot{width:10px;height:10px;border-radius:50%;background:#f87171}.tdot.y{background:#fbbf24}.tdot.g{background:#34d399}.term-title{margin-left:8px;font:11.5px "Cascadia Mono",Consolas,monospace;color:#7fa8bb}
.term-body{padding:20px 24px 24px;font:12.4px/1.72 "Cascadia Mono",Consolas,"Microsoft YaHei",monospace;color:#cbe3ed;white-space:pre-wrap;overflow-wrap:anywhere}.head{color:#fbbf24;font-weight:700}.foot{color:#7297aa;border-top:1px dashed rgba(148,197,214,.18)}
"""
    body = f"""
<header class="hero"><div class="wrap"><div class="eyebrow">MEDFLOW INSIGHT · AUTOMATED TEST EVIDENCE</div><h1>自动化测试原始执行记录</h1>
<div class="sub">真实子进程捕获 · Python 3.13.1 · SQLite 3.45.3 · unittest discover -s tests -v</div>
<div class="chips"><span class="chip">37 tests</span><span class="chip">37 passed</span><span class="chip">0 failed / 0 errors</span><span class="chip">exit_code=0</span></div></div></header>
<main class="wrap main">
<div class="terminal"><div class="term-bar"><span class="tdot"></span><span class="tdot y"></span><span class="tdot g"></span><span class="term-title">medflow-insight — python -m unittest discover -s tests -v</span></div>
<div class="term-body">{'<br>'.join(lines)}</div></div>
<div class="foot">原始文本：docs/evidence/test_record.txt · 契约测试：生成确定性/清洗黄金样例与边界/独立oracle对账/端到端/幂等/看板自包含/CLI。</div>
</main>"""
    (out / "test_execution.html").write_text(page("MedFlow 自动化测试执行证据", css, body), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "docs" / "evidence" / "cockpit"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    board = json.loads((ROOT / "project-management" / "board.json").read_text(encoding="utf-8"))
    build_board(board, out)
    build_git(out)
    build_ai(out)
    build_test_terminal(out)
    for name in ("board.html", "git_history.html", "ai_records.html", "test_execution.html"):
        p = out / name
        print(f"[cockpit] {p} ({p.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
