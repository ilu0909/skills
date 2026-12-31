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

from log_evidence import checked_links, location

HEADER = ("编号", "问题", "问题截图", "复现步骤", "实际表现", "LOG地址", "预期表现", "进度", "修复人员")
IMAGE_HEADER = HEADER[:5]+HEADER[6:]
LEGACY_HEADER = IMAGE_HEADER[:2]+IMAGE_HEADER[3:]
HEADERS = (HEADER,IMAGE_HEADER,LEGACY_HEADER)
PROGRESS = ("待处理", "修复中", "待复测", "已通过")
WITH_DESIGN = (*PROGRESS,"设计如此")
DESIGN_COLOR = "#DDE4ED"


def verify_tabs(workbook, case_sheet=None):
    expected=["BUG"]
    if case_sheet:
        if not isinstance(case_sheet,str) or not case_sheet.strip() or case_sheet=="BUG":
            raise ValueError("请指定独立用例页")
        expected.append(case_sheet)
    if sorted(workbook.sheetnames)!=sorted(expected):
        raise ValueError("页签与预期不符，请核实原表，不要自动删除页签")


def progress_values(formula):
    if not isinstance(formula,str):
        return ()
    values=tuple(x.strip() for x in formula.strip().strip('"').split(","))
    return values if values in (PROGRESS,WITH_DESIGN) else ()


def cells(values):
    return tuple("" if v is None else str(v).replace("\r\n", "\n").strip() for v in values)


def header(sh):
    names = cells(sh.cell(1,i).value for i in range(1,len(HEADER)+1))
    for layout in HEADERS:
        if names[:len(layout)]==layout:
            return layout
    raise ValueError("BUG 表头不符，核对 C 列问题截图、F 列 LOG地址、H 列进度和 I 列修复人员")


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
            # 有用例页时必须按 BUG 页的关系 ID 定位，不能取最后一个 worksheet。
            sheets=xml("xl/workbook.xml").findall("{*}sheets/{*}sheet")
            ids=[v for sh in sheets if sh.get("name")=="BUG"
                 for k,v in sh.attrib.items() if k.endswith("}id")]
            paths=[target("xl",r) for r in xml("xl/_rels/workbook.xml.rels")
                   if len(ids)==1 and r.get("Id")==ids[0] and r.get("Type","").endswith("/worksheet")]
            if len(paths)!=1:
                raise ValueError("无法唯一定位 BUG 页")
            nodes = xml(paths[0]).findall(".//{*}c[@vm]")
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


def raw_cell(raw, n, column):
    """核对单格 raw_value 回执。缺范围、失败或未知类型一律不视为空位。"""
    if not isinstance(raw,dict):
        raise ValueError("无有效单格回执")
    obj = raw.get("result",raw.get("data",raw))
    for item in (raw,obj):
        if (not isinstance(item,dict) or item.get("ok") is False or item.get("success") is False
                or item.get("complete") is False or item.get("failures") or item.get("error")
                or item.get("hasMore") or item.get("truncationReasons")):
            raise ValueError("单格回读不完整")
    area = f"{column}{n}:{column}{n}"
    matrix = obj.get("cells")
    if (obj.get("rowIndices")!=[n] or obj.get("colIndices")!=[column]
            or obj.get("returnedRange",area) not in (area,f"{column}{n}")
            or not isinstance(matrix,list) or len(matrix)!=1
            or not isinstance(matrix[0],list) or len(matrix[0])!=1):
        raise ValueError("单格位置与请求不符 "+area)
    cell = matrix[0][0]
    if not isinstance(cell,dict) or cell.get("formula"):
        raise ValueError("单格含公式或类型不明，保留原内容")
    if not cell.get("richText") and not cell.get("hyperlink") and cell.get("value") in (None,"") and not set(cell)-{
            "value","richText","formula","hyperlink","dataValidation","cellStyles","style","cellStyle"}:
        return None
    return cell


def log_label(value):
    # CSV 只保留显示文字。不得据此认定已经收到日志或猜测目标链接。
    return isinstance(value,str) and re.fullmatch(
        r"查看日志(?:\s*·\s*[\d./: -]{4,24}(?:[（(][A-Z]端[）)])?)?",value) and not re.search(r"\d{7}",value)


def raw_log(raw, n):
    cell = raw_cell(raw,n,"F")
    if cell is None:
        return "",""
    display = cell.get("value")
    link = cell.get("hyperlink")
    if isinstance(link,dict):
        link = link.get("link") or link.get("url") or link.get("target")
    rich = cell.get("richText")
    if rich:
        parts = rich.get("texts") if isinstance(rich,dict) else None
        if (cell.get("hyperlink") or not isinstance(parts,list) or len(parts)!=1 or not isinstance(parts[0],dict)
                or parts[0].get("type")!="link" or parts[0].get("subType","path")!="path"
                or display not in (None,"",parts[0].get("text"))):
            raise ValueError("请核实唯一日志链接与显示文字")
        display,link = parts[0].get("text"),parts[0].get("link")
    if not link and not rich and not cell.get("hyperlink"):
        link = display
    if not display or not link or display!=link and not log_label(display):
        raise ValueError("日志格内容或链接不明，禁止覆盖")
    location(link)
    return display,link


def raw_image(raw, n):
    cell = raw_cell(raw,n,"C")
    if cell is None:
        return None
    if cell.get("hyperlink"):
        raise ValueError("截图格类型不明，保留原内容")
    rich = cell.get("richText") or {}
    texts = rich.get("texts") if isinstance(rich,dict) else None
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


def check_image(file, rows, bid, raw, original=None, before=None, expected_row=None):
    hits = [i for i,row in rows.items() if i>1 and row[0]==bid]
    if rows.get(1) not in (HEADER,IMAGE_HEADER) or len(hits)!=1:
        raise ValueError("需要问题截图列及唯一问题编号")
    n = hits[0]
    if expected_row is not None and expected_row!=n:
        raise ValueError("原上传行与当前编号不符，请分别核对原格和新行，禁止重发")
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
    """分工表读 A:G，BUG 表按实际表头读 A:G、A:H 或 A:I。"""
    match = re.fullmatch(r"A([1-9]\d*):([GHI])([1-9]\d*)", area)
    if not match or int(match[1])>int(match[3]):
        raise ValueError("需要 A:G、A:H 或 A:I 的连续范围")
    columns = list("ABCDEFGHI"[:ord(match[2])-ord("A")+1])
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
    if not re.fullmatch(r"A1:[GHI]\d+", area):
        raise ValueError("需要完整的 A1:I末行 回读，旧表只读 A1:G末行或 A1:H末行")
    result = parse_reply(raw, area)
    if result.get(1) not in HEADERS:
        raise ValueError("回读行号或表头不符")
    return {n:r for n,r in result.items() if any(r)}


def log_cell(cell):
    if cell.value is None and not cell.hyperlink:
        return ""
    url = cell.hyperlink.target if cell.hyperlink else cell.value
    if (cell.data_type=="f" or cell.hyperlink and cell.hyperlink.location or
            url!=cell.value and not log_label(cell.value)):
        raise ValueError("LOG地址不得使用公式或与显示内容不一致的链接")
    location(url)
    return url


def read_excel(file, log_targets=None, case_sheet=None):
    from openpyxl import load_workbook
    w = load_workbook(file, data_only=False)
    try:
        verify_tabs(w,case_sheet)
        sh = w["BUG"]
        rows, issues = {}, []
        rules = sh.data_validations.dataValidation
        current=None
        names = header(sh)
        images = cell_images(file) if names!=LEGACY_HEADER else {}
        if any(sh.cell(1, i).value for i in range(len(names)+1, sh.max_column+1)):
            issues.append("表头存在额外列")
        for n, row in enumerate(sh.iter_rows(min_col=1, max_col=len(names)), 1):
            data = bug_cells(row,images)
            if n>1 and names==HEADER:
                try:
                    url = log_cell(row[5])
                    if log_targets is not None:
                        log_targets[n] = url
                except ValueError:
                    issues.append(f"F{n} 请核对受限日志链接")
            if not any(data):
                continue
            rows[n] = data
            if n == 1:
                continue
            if names!=LEGACY_HEADER and (row[2].hyperlink or data[2] and row[2].coordinate not in images and
                                  (row[2].data_type!="f" or not image_value(data[2]))):
                issues.append(f"C{n} 请核对单元格图片，不写文本或链接")
            f = row[names.index("进度")]
            if (f.alignment.horizontal, f.alignment.vertical) != ("center", "center"):
                issues.append(f"{f.coordinate} 未水平垂直居中")
            options = [v.formula1 for v in rules if v.type=="list" and f.coordinate in v.cells]
            values=progress_values(options[0]) if len(options)==1 else ()
            if not values or (f.value and f.value not in values) or (current and values!=current):
                issues.append(f"{f.coordinate} 请核对进度单选、选项是否漏继承或引用范围")
            current=current or values
            if any(v.type=="list" and all(s in (v.formula1 or "") for s in PROGRESS)
                   and any(c.coordinate in v.cells for c in row if c!=f) for v in rules):
                issues.append(f"第 {n} 行进度下拉应只在 {f.column_letter} 列")
        return rows, issues
    finally:
        w.close()


def audit(rows, owners=(), ids=(), links=None, raw_logs=None, log_targets=None):
    index, issues, total, queue = {}, [], Counter(), []
    names = rows.get(1)
    if names not in HEADERS:
        raise ValueError("需按实际表头区分本轮表与旧表")
    pending = []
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
        display = fields.get("LOG地址")
        if display:
            try:
                if not log_label(display):
                    location(display)
            except ValueError:
                issues.append(f"F{n} 仅允许留空或受限日志链接")
            if links is None:
                pending.append(bid)
            elif not matching_log(n,display,links.get(bid),(raw_logs or {}).get(bid),log_targets):
                issues.append(f"F{n} 与后台、单格或导出记录不一致")
        elif names==HEADER and links is not None and bid in links:
            issues.append(f"F{n} 有核验记录但未读到日志链接")
        if not all(fields[k] for k in LEGACY_HEADER) or status not in WITH_DESIGN:
            issues.append(f"第 {n} 行缺字段或进度非法")
        if bid in index:
            issues.append(f"第 {n} 行与第 {index[bid]} 行编号重复")
        index[bid] = n
        total[status] += 1
        if status == "待复测" or bid in ids or set(owners).intersection(re.split("[、，,/；; ]+",owner)):
            queue.append({"id":bid,"row":n,"status":status})
    if set(ids)-index.keys():
        issues.append("指定编号未找到 "+", ".join(sorted(set(ids)-index.keys())))
    if links is not None and (names!=HEADER or set(links)-index.keys()):
        issues.append("日志回执与本轮九列表的编号不匹配")
    return {"count":sum(total.values()),"status":dict(total),"candidates":queue,"issues":issues,
            "legacy_read_only":names!=HEADER,"logs_pending":pending}


def same_row(exported, reply):
    if exported==reply:
        return True
    # 仅对导出明确为单元格图片、CSV 无法表达原图片的情形兼容。
    return bool(exported and reply and len(exported)==len(reply) in (8,9) and
                exported[:2]==reply[:2] and exported[3:]==reply[3:] and image_value(exported[2])
                and reply[2] in ("","[图片]","[image]","[Image]"))


def matching_log(n, display, expected, raw, targets):
    if not expected:
        return False
    if raw is None:
        return targets is None and display==expected
    try:
        text,url = raw_log(raw,n)
    except ValueError:
        return False
    return text==display and url==expected and targets is not None and targets.get(n)==url


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xlsx", type=Path)
    ap.add_argument("--case-sheet",help="经核实的附带用例页名称，格式另用 bug_delivery cases 核对")
    ap.add_argument("--reply", type=Path, help="dws sheet csv-get --format json 原始返回")
    ap.add_argument("--owner", action="append", default=[])
    ap.add_argument("--id", action="append", default=[])
    ap.add_argument("--image-id",help="唯一 BUG 编号，用于核实该行的原生截图")
    ap.add_argument("--image-row",type=int,help="发图前的原行号，写图超时回查时防止行号漂移")
    ap.add_argument("--image-raw",type=Path,help="C 单格 range read 的 raw_value 回执")
    ap.add_argument("--image-before",type=Path,help="回填前同一格的回执，用于核实原图未变")
    ap.add_argument("--original",type=Path,help="按本轮原图字节核对导出图片")
    ap.add_argument("--profile",type=Path,help="含获准日志后台入口的本机配置")
    ap.add_argument("--log-proof",type=Path,help="本轮按编号整理的私有后台详情回执")
    ap.add_argument("--log-id",help="对照单条日志回执，检查导出与回读中的 F 格")
    ap.add_argument("--log-raw",type=Path,help="F 单格 range read 的 raw_value 回执")
    args = ap.parse_args()
    if not args.xlsx and not args.reply:
        ap.error("至少使用 --xlsx 或 --reply")
    targets = {} if args.xlsx else None
    rows, warnings = read_excel(args.xlsx,targets,args.case_sheet) if args.xlsx else ({},[])
    image = None
    if args.image_id or args.image_row is not None or args.image_raw or args.image_before or args.original:
        if not (args.xlsx and args.image_id and args.image_raw):
            ap.error("核实截图需要 --xlsx、--image-id 和 --image-raw")
        def load(path):
            return json.loads(path.read_text(encoding="utf-8-sig")) if path else None
        image = check_image(args.xlsx,rows,args.image_id,load(args.image_raw),args.original,
                            load(args.image_before),args.image_row)
    if args.reply:
        snapshot = read_csv_reply(args.reply)
        if args.xlsx:
            for n in sorted(rows.keys() | snapshot.keys()):
                if not same_row(rows.get(n),snapshot.get(n)):
                    warnings.append(f"第 {n} 行快照不一致，请回读后再写")
        rows = snapshot
    if (bool(args.profile)!=bool(args.log_proof) or bool(args.log_raw)!=bool(args.log_proof)
            or (args.log_id or args.log_raw) and not (args.xlsx and args.reply and args.log_proof)):
        ap.error("核实日志需要 --profile、--log-proof、--xlsx、--reply 和 --log-raw")
    links = checked_links(args.profile,args.log_proof) if args.log_proof else None
    raw = json.loads(args.log_raw.read_text(encoding="utf-8-sig")) if args.log_raw else None
    if args.log_raw and not isinstance(raw,dict):
        ap.error("核实日志需要原始单格回执或按编号整理的回执对象")
    out = audit(rows,args.owner,args.id,links if not args.log_id else None,raw,targets)
    if args.log_id:
        hits = [n for n,r in rows.items() if n>1 and r[0]==args.log_id]
        if rows[1]!=HEADER or len(hits)!=1 or args.log_id not in links:
            ap.error("需九列表、唯一问题编号和对应日志回执")
        n = hits[0]
        actual = rows[n][5]
        matched = matching_log(n,actual,links[args.log_id],raw,targets)
        if matched:
            out["logs_pending"].remove(args.log_id)
        elif actual or targets.get(n)!="" or raw_log(raw,n)!=("",""):
            warnings.append(f"F{n} 原始回执、导出或记录不符，禁止覆盖")
        out["log"] = dict(cell=f"F{n}",present=bool(actual),matched=matched)
    if image:
        out["image"] = image
    out["issues"].extend(warnings)
    out["style_checked"] = bool(args.xlsx)
    print(json.dumps(out, ensure_ascii=False))
    if out["issues"]:
        raise SystemExit(1)


if __name__=="__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc))
