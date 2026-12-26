# -*- coding: utf-8 -*-
"""变更记录导出：records.json → 汇总 md + 明细 xlsx

用法：
  python export_changelog.py                          # 用同目录 sync-config.json
  python export_changelog.py --records <path> --out-dir <dir>
  python export_changelog.py --title "变更记录汇总"

输出：
  <out-dir>/变更记录汇总.md     统计 + 按系统分组 + 未提交草稿
  <out-dir>/变更记录_明细.xlsx  全字段、冻结首行、自动筛选、按日期倒序
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict

COLS = [
    ("日期", "date", 16), ("类型", "type", 12), ("系统", "system", 14),
    ("变更内容", "content", 52), ("变更原因", "reason", 32),
    ("配置表", "tablePath", 40), ("分支", "branch", 22),
    ("策划案", "docPath", 40), ("状态", "status", 20),
    ("备注", "note", 20), ("记录人", "planner", 9), ("记录ID", "id", 22),
]


def load_records(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        for k in ("records", "items", "data", "list"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
        else:
            raise SystemExit(f"无法识别的记录结构：{list(data.keys())[:6]}")
    return [r for r in data if isinstance(r, dict)]


def clean(v, limit=None):
    s = "" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ").replace("|", "｜").strip()
    return (s[:limit] + "…") if limit and len(s) > limit else s


def write_xlsx(recs, path):
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("  [跳过 xlsx] 未安装 openpyxl")
        return False

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "变更记录"
    fill = PatternFill("solid", fgColor="DCE6F1")
    for c, (title, _, width) in enumerate(COLS, 1):
        cell = ws.cell(row=1, column=c, value=title)
        cell.font = Font(bold=True, size=10)
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(c)].width = width
    for r, rec in enumerate(recs, 2):
        for c, (_, key, _) in enumerate(COLS, 1):
            cell = ws.cell(row=r, column=c, value=clean(rec.get(key)))
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.font = Font(size=10)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLS))}{len(recs) + 1}"
    ws.row_dimensions[1].height = 24
    wb.save(path)
    return True


def write_md(recs, path, title, source_label):
    by_sys = defaultdict(list)
    for r in recs:
        by_sys[r.get("system") or "未标注"].append(r)

    dates = sorted(r.get("date", "") for r in recs)
    L = [f"# {title}\n"]
    L.append(f"> 来源：`{source_label}`，导出时间按运行时刻。")
    L.append(f"> 共 {len(recs)} 条" + (f"，{dates[0]} ~ {dates[-1]}" if dates else "") +
             f"，覆盖 {len(by_sys)} 个系统。")
    L.append("> 按日期倒序。全字段明细见同目录 `变更记录_明细.xlsx`（可筛选）。\n")

    L.append("## 统计\n")
    L.append("| 维度 | 分布 |")
    L.append("|---|---|")
    book = sum(1 for r in recs if "配置表" in (r.get("type") or ""))
    plan = sum(1 for r in recs if "策划案" in (r.get("type") or ""))
    L.append(f"| 类型 | " + "、".join(
        f"{k or '未填'} {v}" for k, v in Counter(r.get("type") for r in recs).most_common()) + " |")
    L.append(f"| 归类 | 配置表类 {book} 条（{book * 100 // max(len(recs), 1)}%）、策划案类 {plan} 条 |")
    L.append("| 状态 | " + "、".join(
        f"{k or '未填'} {v}" for k, v in Counter(r.get("status") for r in recs).most_common()) + " |")
    L.append("| 系统 | " + "、".join(
        f"{k} {v}" for k, v in Counter(r.get("system") for r in recs).most_common()) + " |")
    L.append("")

    L.append("## 按系统\n")
    for sysname, items in sorted(by_sys.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        L.append(f"### {sysname}（{len(items)} 条）\n")
        L.append("| 日期 | 类型 | 变更内容 | 原因 | 状态 |")
        L.append("|---|---|---|---|---|")
        for r in items:
            L.append("| {} | {} | {} | {} | {} |".format(
                r.get("date", ""), clean(r.get("type")), clean(r.get("content"), 90),
                clean(r.get("reason"), 40) or "—", clean(r.get("status")) or "—"))
        L.append("")

    L.append("## 未提交草稿\n")
    drafts = [r for r in recs if not r.get("status") or "草稿" in (r.get("status") or "")]
    if drafts:
        L.append("| 日期 | 系统 | 变更内容 | 状态 |")
        L.append("|---|---|---|---|")
        for r in drafts:
            L.append("| {} | {} | {} | {} |".format(
                r.get("date", ""), clean(r.get("system")), clean(r.get("content"), 80),
                clean(r.get("status")) or "未填"))
    else:
        L.append("无。")

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.join(os.path.dirname(here), "sync-config.json")

    ap = argparse.ArgumentParser()
    ap.add_argument("--records", help="records.json 路径")
    ap.add_argument("--out-dir", help="输出目录")
    ap.add_argument("--title", default="变更记录汇总")
    ap.add_argument("--config", default=cfg_path)
    a = ap.parse_args()

    cfg = {}
    if os.path.exists(a.config):
        try:
            cfg = json.load(open(a.config, encoding="utf-8"))
        except Exception as e:
            print(f"配置读取失败：{e}")

    records = a.records or cfg.get("records_json")
    out_dir = a.out_dir or cfg.get("changelog_out")
    if not records or not out_dir:
        raise SystemExit("缺少 --records / --out-dir，且 sync-config.json 未提供默认值")
    if not os.path.exists(records):
        raise SystemExit(f"记录文件不存在：{records}")

    recs = load_records(records)
    recs.sort(key=lambda x: x.get("date", ""), reverse=True)
    os.makedirs(out_dir, exist_ok=True)

    md_path = os.path.join(out_dir, f"{a.title}.md")
    xlsx_path = os.path.join(out_dir, "变更记录_明细.xlsx")

    write_md(recs, md_path, a.title, records)
    ok = write_xlsx(recs, xlsx_path)

    drafts = sum(1 for r in recs if not r.get("status") or "草稿" in (r.get("status") or ""))
    print(f"记录 {len(recs)} 条，系统 {len(set(r.get('system') for r in recs))} 个")
    print(f"  汇总 → {md_path}")
    if ok:
        print(f"  明细 → {xlsx_path}")
    print(f"  未提交草稿 {drafts} 条" + ("（建议核对后再提交）" if drafts else ""))


if __name__ == "__main__":
    main()
