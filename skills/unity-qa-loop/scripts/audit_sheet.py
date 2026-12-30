"""核验钉钉的 BUG 工作簿导出和 csv-get 回读，只读。"""
import argparse
from collections import Counter
import csv
import io
import itertools
import json
from pathlib import Path
import re

HEADER = ("编号", "问题", "复现步骤", "实际表现", "预期表现", "进度", "修复人员")
PROGRESS = ("待处理", "修复中", "待复测", "已通过")


def cells(values):
    return tuple("" if v is None else str(v).replace("\r\n", "\n").strip() for v in values)


def parse_reply(raw, area):
    """按指定七列范围解析电子表格和分工表，共用截断与跨行文本检查。"""
    if raw.get("ok") is False:
        raise ValueError("钉钉读取失败")
    if (raw.get("success") is False or raw.get("complete") is False or raw.get("failures")
            or raw.get("hasMore") is True or raw.get("truncationReasons")):
        raise ValueError("钉钉读取失败")
    obj = raw.get("result", raw.get("data", raw))
    if (obj.get("success") is False or obj.get("complete") is False or obj.get("failures")
            or obj.get("hasMore") is not False or obj.get("truncationReasons")
            or obj.get("colIndices") != list("ABCDEFG")
            or obj.get("returnedRange") != area):
        raise ValueError("需要完整的 A:G 回读，检查分页、范围和截断")
    # csv-get 在每条记录的首字段外加行标。保留跨行字段中的换行。
    result = {}
    stream = io.StringIO(obj["csv"], newline="")
    while True:
        first = stream.readline()
        if not first:
            break
        label = re.match(r"\[row=(\d+)\] ", first)
        if not label:
            raise ValueError("CSV 行标缺失")
        row = int(label[1])
        records = itertools.chain([first[label.end():]], stream)
        values = cells(next(csv.reader(records, strict=True)))
        if row in result or len(values) != 7:
            raise ValueError("CSV 重复行或列数异常")
        result[row] = values
    if list(result) != obj["rowIndices"]:
        raise ValueError("回读行号不符")
    return result


def read_csv_reply(file):
    raw = json.loads(file.read_text(encoding="utf-8-sig"))
    area = raw.get("result", raw.get("data", raw)).get("returnedRange","")
    if not re.fullmatch(r"A1:G\d+", area):
        raise ValueError("需要完整的 A1:G末行 回读")
    result = parse_reply(raw, area)
    if result.get(1) != HEADER:
        raise ValueError("回读行号或表头不符")
    return {n:r for n,r in result.items() if any(r)}


def read_excel(file):
    from openpyxl import load_workbook
    w = load_workbook(file, data_only=False)
    try:
        if w.sheetnames != ["BUG"]:
            raise ValueError("页签与预期不符，请核实原表，不要自动删除页签")
        sh = w["BUG"]
        rows, issues = {}, []
        rules = sh.data_validations.dataValidation
        if any(sh.cell(1, i).value for i in range(8, sh.max_column+1)):
            issues.append("表头存在额外列")
        for n, row in enumerate(sh.iter_rows(min_col=1, max_col=7), 1):
            data = cells(c.value for c in row)
            if not any(data):
                continue
            rows[n] = data
            if n == 1:
                continue
            f = row[5]
            if (f.alignment.horizontal, f.alignment.vertical) != ("center", "center"):
                issues.append(f"F{n} 未水平垂直居中")
            options = [v.formula1 for v in rules if v.type=="list" and f.coordinate in v.cells]
            if not options or not any(all(s in (v or "") for s in PROGRESS) for v in options):
                issues.append(f"F{n} 请核对四档下拉或引用范围")
        if rows.get(1) != HEADER:
            raise ValueError("导出表头不符")
        return rows, issues
    finally:
        w.close()


def audit(rows, owners=(), ids=()):
    index, issues, total, queue = {}, [], Counter(), []
    for n, row in sorted(rows.items()):
        if n == 1:
            continue
        bid, name, steps, actual, expected, status, owner = row
        if not all(row) or status not in PROGRESS:
            issues.append(f"第 {n} 行缺字段或进度非法")
        if bid in index:
            issues.append(f"第 {n} 行与第 {index[bid]} 行编号重复")
        index[bid] = n
        total[status] += 1
        if status == "待复测" or bid in ids or set(owners).intersection(re.split("[、，,/；; ]+",owner)):
            queue.append({"id":bid,"row":n,"status":status})
    if set(ids)-index.keys():
        issues.append("指定编号未找到 "+", ".join(sorted(set(ids)-index.keys())))
    return {"count":sum(total.values()),"status":dict(total),"candidates":queue,"issues":issues}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xlsx", type=Path)
    ap.add_argument("--reply", type=Path, help="dws sheet csv-get --format json 原始返回")
    ap.add_argument("--owner", action="append", default=[])
    ap.add_argument("--id", action="append", default=[])
    args = ap.parse_args()
    if not args.xlsx and not args.reply:
        ap.error("至少使用 --xlsx 或 --reply")
    rows, warnings = read_excel(args.xlsx) if args.xlsx else ({},[])
    if args.reply:
        snapshot = read_csv_reply(args.reply)
        if args.xlsx:
            for n in sorted(rows.keys() | snapshot.keys()):
                if rows.get(n) != snapshot.get(n):
                    warnings.append(f"第 {n} 行快照不一致，请回读后再写")
        rows = snapshot
    out = audit(rows, args.owner, args.id)
    out["issues"].extend(warnings)
    out["style_checked"] = bool(args.xlsx)
    print(json.dumps(out, ensure_ascii=False))
    if out["issues"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
