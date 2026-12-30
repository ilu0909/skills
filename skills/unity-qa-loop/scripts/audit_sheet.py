"""核验钉钉的 BUG 工作簿导出和 csv-get 回读，只读。"""
import argparse
from collections import Counter
import csv
import hashlib
import io
import itertools
import json
from pathlib import Path
import posixpath
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

HEADER = ("编号", "问题", "问题截图", "复现步骤", "实际表现", "预期表现", "进度", "修复人员")
LEGACY_HEADER = HEADER[:2]+HEADER[3:]
PROGRESS = ("待处理", "修复中", "待复测", "已通过")


def cells(values):
    return tuple("" if v is None else str(v).replace("\r\n", "\n").strip() for v in values)


def header(sh):
    names = cells(sh.cell(1,i).value for i in range(1,len(HEADER)+1))
    if names==HEADER:
        return HEADER
    if names[:7]==LEGACY_HEADER:
        return LEGACY_HEADER
    raise ValueError("BUG 表头不符，核对 C 列问题截图、G 列进度和 H 列修复人员")


def image_value(value):
    # 原样保留图片标识。csv-get 可能只返回占位符或空串，不能据此认定可覆盖。
    return value in ("[图片]","[image]","[Image]") or bool(re.fullmatch(
        r'=(?:_xlfn\.)?(?:DISPIMG|IMAGE)\(\s*"[^"\r\n]+"(?:\s*,\s*(?:\d+|"[^"]*"))*\s*\)',
        value,re.I))


def cell_images(file):
    """只认工作表中有完整本地图片引用的单元格。openpyxl 可能只读出 #VALUE!。"""
    with ZipFile(file) as z:
        def xml(path):
            return ET.fromstring(z.read(path))
        def target(base, rel):
            if rel.get("TargetMode","Internal")!="Internal":
                raise ValueError("图片指向外部文件")
            return posixpath.normpath(posixpath.join(base,rel.attrib["Target"])).lstrip("/")
        def at(items,index,base=0):
            i = int(index)-base
            if not 0<=i<len(items):
                raise ValueError("图片索引超出范围")
            return items[i]
        if "xl/metadata.xml" not in z.namelist():
            return {}
        try:
            parts = {r.attrib["Type"].rsplit("/",1)[-1]:target("xl",r)
                     for r in xml("xl/_rels/workbook.xml.rels") if r.get("TargetMode")!="External"}
            if parts["sheetMetadata"]!="xl/metadata.xml":
                return {}
            meta = xml(parts["sheetMetadata"])
            types = meta.findall("{*}metadataTypes/{*}metadataType")
            values = meta.findall("{*}valueMetadata/{*}bk")
            blocks = meta.findall("{*}futureMetadata[@name='XLRICHVALUE']/{*}bk")
            structs = xml(parts["rdRichValueStructure"]).findall("{*}s")
            rich = xml(parts["rdRichValue"]).findall("{*}rv")
            links = xml(parts["richValueRel"]).findall("{*}rel")
            folder,relfile = posixpath.split(parts["richValueRel"])
            relations = {r.attrib["Id"]:r for r in xml(folder+"/_rels/"+relfile+".rels")
                         if r.get("Type","").endswith("/image")}
            nodes = xml(parts["worksheet"]).findall(".//{*}c[@vm]")
        except (KeyError,ValueError,ET.ParseError):
            return {}
        found = {}
        for node in nodes:
            address = node.get("r","")
            if not re.fullmatch(r"C[1-9]\d*",address) or node.find("{*}f") is not None:
                continue
            try:
                # vm 和元数据类型从 1 开始。块、结构、图片关系下标从 0 开始。
                block = at(values,node.attrib["vm"],1)
                rc, = [r for r in block.findall("{*}rc")
                       if at(types,r.attrib["t"],1).get("name")=="XLRICHVALUE"]
                ref, = at(blocks,rc.attrib["v"]).findall(".//{*}rvb")
                record = at(rich,ref.attrib["i"])
                structure = at(structs,record.attrib["s"])
                if structure.get("t")!="_localImage":
                    continue
                keys = [k.get("n") for k in structure.findall("{*}k")]
                key = keys.index("_rvRel:LocalImageIdentifier")
                link = at(links,record.findall("{*}v")[key].text)
                rid = link.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
                path = target(folder,relations[rid])
                if not path.startswith("xl/media/"):
                    continue
                data = z.read(path)
                if (data.startswith((b"\x89PNG\r\n\x1a\n",b"\xff\xd8\xff",b"GIF87a",b"GIF89a",b"BM"))
                        or data[:4]==b"RIFF" and data[8:12]==b"WEBP"):
                    found[address] = hashlib.sha256(data).hexdigest()
            except (IndexError,KeyError,ValueError,TypeError):
                continue
        return found


def bug_cells(row, images):
    return cells("[图片]" if c.coordinate in images else c.value for c in row)


def raw_image(raw, n):
    """核对单格 raw_value 回执。缺范围、失败或未知富文本一律不视为空位。"""
    if not isinstance(raw,dict):
        raise ValueError("无有效的截图回执")
    obj = raw.get("result",raw.get("data",raw))
    for item in (raw,obj):
        if (not isinstance(item,dict) or item.get("ok") is False or item.get("success") is False
                or item.get("complete") is False or item.get("failures") or item.get("error")
                or item.get("hasMore") or item.get("truncationReasons")):
            raise ValueError("截图单格回读不完整")
    area = f"C{n}:C{n}"
    matrix = obj.get("cells")
    if (obj.get("rowIndices")!=[n] or obj.get("colIndices")!=["C"]
            or obj.get("returnedRange",area) not in (area,f"C{n}")
            or not isinstance(matrix,list) or len(matrix)!=1
            or not isinstance(matrix[0],list) or len(matrix[0])!=1):
        raise ValueError("截图位置与请求不符 "+area)
    cell = matrix[0][0]
    if not isinstance(cell,dict) or cell.get("formula") or cell.get("hyperlink"):
        raise ValueError("截图格类型不明，保留原内容")
    rich = cell.get("richText") or {}
    texts = rich.get("texts") if isinstance(rich,dict) else None
    if not rich and cell.get("value") in (None,"") and not set(cell)-{
            "value","richText","formula","hyperlink","dataValidation","cellStyles","style","cellStyle"}:
        return None
    if (not isinstance(texts,list) or len(texts)!=1 or not isinstance(texts[0],dict)
            or texts[0].get("type")!="image"):
        raise ValueError("截图格含未知内容，禁止覆盖")
    image = texts[0].get("image",texts[0])
    if not isinstance(image,dict):
        raise ValueError("未取得图片资源")
    resource = image.get("resourceId")
    width,height = image.get("width"),image.get("height")
    if not isinstance(resource,str) or not resource.strip() or not all(
            type(x) in (int,float) and x>0 for x in (width,height)):
        raise ValueError("图片资源或尺寸未核实，保留原图")
    return resource,width,height


def check_image(file, rows, bid, raw, original=None, before=None):
    hits = [i for i,row in rows.items() if i>1 and row[0]==bid]
    if rows.get(1)!=HEADER or len(hits)!=1:
        raise ValueError("需八列表及唯一问题编号")
    n = hits[0]
    proof = raw_image(raw,n)
    if before is not None and proof!=raw_image(before,n):
        raise ValueError("原图或显示尺寸改变，请核实该行")
    if bool(rows[n][2])!=bool(proof):
        raise ValueError("原生图片与导出不一致，请核实后再操作")
    if original and (not proof or cell_images(file).get(f"C{n}")!=hashlib.sha256(original.read_bytes()).hexdigest()):
        raise ValueError("导出图片与本次原图不符，禁止覆盖")
    return dict(cell=f"C{n}",present=bool(proof),original_checked=bool(original),
                dimensions=list(proof[1:]) if proof else [])


def parse_reply(raw, area):
    """分工表和旧 BUG 表读 A:G，本轮 BUG 表读 A:H。按请求范围核实完整列。"""
    match = re.fullmatch(r"A([1-9]\d*):([GH])([1-9]\d*)", area)
    if not match or int(match[1])>int(match[3]):
        raise ValueError("需要 A:G 或 A:H 的连续范围")
    columns = list("ABCDEFGH" if match[2]=="H" else "ABCDEFG")
    if raw.get("ok") is False:
        raise ValueError("钉钉读取失败")
    if (raw.get("success") is False or raw.get("complete") is False or raw.get("failures")
            or raw.get("hasMore") is True or raw.get("truncationReasons")):
        raise ValueError("钉钉读取失败")
    obj = raw.get("result", raw.get("data", raw))
    if (obj.get("success") is False or obj.get("complete") is False or obj.get("failures")
            or obj.get("hasMore") is not False or obj.get("truncationReasons")
            or obj.get("colIndices") != columns
            or obj.get("returnedRange") != area):
        raise ValueError("需要完整的 "+area+" 回读，检查分页、范围和截断")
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
        if row in result or not int(match[1])<=row<=int(match[3]) or len(values)!=len(columns):
            raise ValueError("CSV 重复行或列数异常")
        result[row] = values
    if list(result) != obj["rowIndices"]:
        raise ValueError("回读行号不符")
    return result


def read_csv_reply(file):
    raw = json.loads(file.read_text(encoding="utf-8-sig"))
    area = raw.get("result", raw.get("data", raw)).get("returnedRange","")
    if not re.fullmatch(r"A1:[GH]\d+", area):
        raise ValueError("需要完整的 A1:H末行 回读，旧表只读 A1:G末行")
    result = parse_reply(raw, area)
    if result.get(1) not in (HEADER,LEGACY_HEADER):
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
        names = header(sh)
        images = cell_images(file) if names==HEADER else {}
        if any(sh.cell(1, i).value for i in range(len(names)+1, sh.max_column+1)):
            issues.append("表头存在额外列")
        for n, row in enumerate(sh.iter_rows(min_col=1, max_col=len(names)), 1):
            data = bug_cells(row,images)
            if not any(data):
                continue
            rows[n] = data
            if n == 1:
                continue
            if names==HEADER and (row[2].hyperlink or data[2] and row[2].coordinate not in images and
                                  (row[2].data_type!="f" or not image_value(data[2]))):
                issues.append(f"C{n} 请核对单元格图片，不写文本或链接")
            f = row[names.index("进度")]
            if (f.alignment.horizontal, f.alignment.vertical) != ("center", "center"):
                issues.append(f"{f.coordinate} 未水平垂直居中")
            options = [v.formula1 for v in rules if v.type=="list" and f.coordinate in v.cells]
            if not options or not any(all(s in (v or "") for s in PROGRESS) for v in options):
                issues.append(f"{f.coordinate} 请核对四档下拉或引用范围")
            if names==HEADER and any(v.type=="list" and all(s in (v.formula1 or "") for s in PROGRESS)
                                     and any(f"{c}{n}" in v.cells for c in "CFH") for v in rules):
                issues.append(f"第 {n} 行进度下拉应只在 G 列")
        return rows, issues
    finally:
        w.close()


def audit(rows, owners=(), ids=()):
    index, issues, total, queue = {}, [], Counter(), []
    names = rows.get(1)
    if names not in (HEADER,LEGACY_HEADER):
        raise ValueError("需按实际表头区分本轮表与旧表")
    for n, row in sorted(rows.items()):
        if n == 1:
            continue
        if len(row)!=len(names):
            raise ValueError(f"第 {n} 行列数与表头不符")
        fields = dict(zip(names,row))
        bid,status,owner = fields["编号"],fields["进度"],fields["修复人员"]
        shot = fields.get("问题截图")
        if shot and not image_value(shot):
            issues.append(f"C{n} 仅允许留空或单元格图片")
        if not all(fields[k] for k in LEGACY_HEADER) or status not in PROGRESS:
            issues.append(f"第 {n} 行缺字段或进度非法")
        if bid in index:
            issues.append(f"第 {n} 行与第 {index[bid]} 行编号重复")
        index[bid] = n
        total[status] += 1
        if status == "待复测" or bid in ids or set(owners).intersection(re.split("[、，,/；; ]+",owner)):
            queue.append({"id":bid,"row":n,"status":status})
    if set(ids)-index.keys():
        issues.append("指定编号未找到 "+", ".join(sorted(set(ids)-index.keys())))
    return {"count":sum(total.values()),"status":dict(total),"candidates":queue,"issues":issues,
            "legacy_read_only":names==LEGACY_HEADER}


def same_row(exported, reply):
    if exported==reply:
        return True
    # 仅对导出明确为单元格图片、CSV 无法表达原图片的情形兼容。
    return bool(exported and reply and len(exported)==len(reply)==8 and
                exported[:2]==reply[:2] and exported[3:]==reply[3:] and image_value(exported[2])
                and reply[2] in ("","[图片]","[image]","[Image]"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xlsx", type=Path)
    ap.add_argument("--reply", type=Path, help="dws sheet csv-get --format json 原始返回")
    ap.add_argument("--owner", action="append", default=[])
    ap.add_argument("--id", action="append", default=[])
    ap.add_argument("--image-id",help="唯一 BUG 编号，用于核实该行的原生截图")
    ap.add_argument("--image-raw",type=Path,help="C 单格 range read 的 raw_value 回执")
    ap.add_argument("--image-before",type=Path,help="回填前同一格的回执，用于核实原图未变")
    ap.add_argument("--original",type=Path,help="按本轮原图字节核对导出图片")
    args = ap.parse_args()
    if not args.xlsx and not args.reply:
        ap.error("至少使用 --xlsx 或 --reply")
    rows, warnings = read_excel(args.xlsx) if args.xlsx else ({},[])
    image = None
    if args.image_id or args.image_raw or args.image_before or args.original:
        if not (args.xlsx and args.image_id and args.image_raw):
            ap.error("核实截图需要 --xlsx、--image-id 和 --image-raw")
        def load(path):
            return json.loads(path.read_text(encoding="utf-8-sig")) if path else None
        image = check_image(args.xlsx,rows,args.image_id,load(args.image_raw),args.original,
                            load(args.image_before))
    if args.reply:
        snapshot = read_csv_reply(args.reply)
        if args.xlsx:
            for n in sorted(rows.keys() | snapshot.keys()):
                if not same_row(rows.get(n),snapshot.get(n)):
                    warnings.append(f"第 {n} 行快照不一致，请回读后再写")
        rows = snapshot
    out = audit(rows, args.owner, args.id)
    if image:
        out["image"] = image
    out["issues"].extend(warnings)
    out["style_checked"] = bool(args.xlsx)
    print(json.dumps(out, ensure_ascii=False))
    if out["issues"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
