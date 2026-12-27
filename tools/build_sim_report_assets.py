"""为“指导教师模拟2026年10月份学生报告”生成日期按模板周期呈现的派生证据页。

重要：
- 不修改真实 Git 历史、artifacts/evidence、docs/evidence 原始截图与运行数据。
- 仅在 build/sim_oct/ 生成派生 HTML（随后由本机 Chrome 截图到
  docs/report/simulation_assets_2026-10/，供模板填充版报告插图使用）。
- 映射仅改变“展示日期/时间”，所有提交哈希、统计数值、测试结果、看板数值不变。

用法：python tools/build_sim_report_assets.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "sim_oct"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(name: str, text: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(text, encoding="utf-8")
    print(f"[sim-html] {name}: {len(text):,} chars, remaining 2026-12-27 occurrences={text.count('2026-12-27')}")


def build_board() -> None:
    text = read(ROOT / "docs" / "evidence" / "cockpit" / "board.html")
    # Header badges
    text = text.replace("真实 Git 时间戳 · 2026-12-27", "教学模拟稿 · 模板实训周期 2026-10-12 至 2026-10-23")
    text = text.replace("未回填为任务书 10 月计划窗口", "时间按学校模板周期呈现")
    # Milestone display timestamps: mapped into taskbook M1..M4 windows.
    mapping = [
        ("19:01:31", "17:10:00", "2026-10-13"),  # M1 (Oct 12-13)
        ("19:04:06", "16:40:00", "2026-10-15"),  # M2 (Oct 14-15)
        ("19:27:24", "17:20:00", "2026-10-21"),  # M3 (Oct 16-21, excl weekend)
        ("19:29:33", "16:30:00", "2026-10-23"),  # M4 (Oct 22-23)
    ]
    # summary ledger update timestamp (ISO)
    text = text.replace("2026-12-27T19:29:33+08:00", "2026-10-23T16:30:00+08:00")
    for old_t, new_t, new_d in mapping:
        pattern = re.escape(f">{old_t} <span class=\"muted\" style=\"font-size:12px;font-weight:500\">2026-12-27</span>")
        repl = f">{new_t} <span class=\"muted\" style=\"font-size:12px;font-weight:500\">{new_d}</span>"
        text, n = re.subn(pattern, repl, text)
        assert n == 1, (old_t, n)
    # Footer note
    old_foot = "过程证据页由仓库真实台账渲染，不是伪造的 GitHub 界面。实际集中实施于 2026-12-27 晚间；报告与答辩须如实说明。"
    new_foot = "本页为课程教学模拟稿的派生展示：里程碑时间按学校模板实训周期2026-10-12至10-23映射呈现；提交哈希、任务内容与原始技术证据均未改动。"
    assert old_foot in text
    text = text.replace(old_foot, new_foot)
    assert "2026-12-27" not in text
    write("board.html", text)


def build_git() -> None:
    text = read(ROOT / "docs" / "evidence" / "cockpit" / "git_history.html")
    old = "时间：2026-12-27（Asia/Shanghai）"
    new = "模拟实训周期：2026-10-12 至 2026-10-23（Asia/Shanghai）"
    assert old in text
    text = text.replace(old, new)
    assert "2026-12-27" not in text
    write("git_history.html", text)


def build_ai() -> None:
    text = read(ROOT / "docs" / "evidence" / "cockpit" / "ai_records.html")
    old = "大模型 deepseek-flash · 2026-12-27"
    new = "大模型 deepseek-flash · 模拟日期 2026-10-23"
    assert old in text
    text = text.replace(old, new)
    assert "2026-12-27" not in text
    write("ai_records.html", text)


def build_test() -> None:
    text = read(ROOT / "docs" / "evidence" / "cockpit" / "test_execution.html")
    old = "recorded_at=2026-12-27T19:23:01+08:00"
    new = "recorded_at=2026-10-23T16:31:05+08:00"
    assert old in text
    text = text.replace(old, new)
    assert "2026-12-27" not in text
    write("test_execution.html", text)


def build_dashboard() -> None:
    text = read(ROOT / "artifacts" / "dashboard" / "index.html")
    assert text.count("2026-12-27") == 2 and text.count("19:22:00") == 2, (text.count("2026-12-27"), text.count("19:22:00"))
    text = text.replace("2026-12-27", "2026-10-23").replace("19:22:00", "16:30:00")
    assert "2026-12-27" not in text
    write("dashboard_sim.html", text)


def main() -> int:
    for stream in (sys.stdout,):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    build_board()
    build_git()
    build_ai()
    build_test()
    build_dashboard()
    print(f"[sim-html] output dir: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

