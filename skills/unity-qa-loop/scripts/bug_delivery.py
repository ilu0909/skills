"""离线核对 BUG 表和群分享回执。仅 archive 写本机清单，不连接钉钉。"""
import argparse
from copy import copy
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZipFile

from audit_sheet import (HEADER, IMAGE_HEADER, LEGACY_HEADER, PROGRESS, bug_cells, cell_images,
                         header, image_value, log_cell)
from watch_build import load, require


def text(value):
    return isinstance(value,str) and bool(value.strip())


def sheet_id(item, feature):
    require(item.get("type")=="axls", "需要钉钉原生电子表格 axls。请提供原表链接或选择新建电子表格")
    require(item.get("feature")==feature and text(item.get("name")), "未核实为同一功能的表")
    require(text(item.get("id")), "缺少解析链接后实际表格 ID")
    return item["id"]


def plan(data):
    feature = data.get("feature")
    intent = data.get("intent","new")
    require(type(data.get("newRound",True)) is bool, "需要明确轮次标记")
    if data.get("newRound",True):
        require(intent!="reuse", "新一轮不得在旧表续写，请按新建处理")
        intent = "new"
    require(text(feature) and intent in ("new","reuse","continue"), "请确认功能和本轮建表意图")
    old = data.get("source")
    if old is not None:
        sheet_id(old,feature)
        return "copy" if intent=="new" else "reuse"
    require(intent=="new", "续测或复用时须先确认本轮表")
    require(data.get("noTemplate") is True, "先检查同功能旧表，不能默认当作没有模板")
    return "create"


def target(data, mode):
    current = data["target"]
    node = sheet_id(current,data["feature"])
    require(current["name"]==data["name"], "实际表名与本轮目标不符")
    if mode=="copy":
        old = data["source"]["id"]
        require(old!=node and data.get("copyFrom")==old and data.get("createdId")==node,
                "副本与源表未分离或复制回执不符，禁止清空")
    elif mode=="reuse":
        require(node==data["source"]["id"], "指定复用的表格不符")
    else:
        require(data.get("createdId")==node, "新建回执与目标不符")
    return node


def book(file):
    from openpyxl import load_workbook
    w = load_workbook(file,data_only=False)
    try:
        require(w.sheetnames==["BUG"], "只允许一个 BUG 页，请核对模板")
        sh = w["BUG"]
        header(sh)
        return sh
    finally:
        w.close()


def content(sh):
    # 遍历实际存储的单元格，包含隐藏行列、公式、超链接、批注和旁列备注。
    result = {}
    for cell in sh._cells.values():
        note = cell.comment.text if cell.comment else None
        link = cell.hyperlink if cell.hyperlink else None
        if cell.value is not None or note is not None or link:
            result[cell.coordinate] = (cell.value,note,link.target if link else None,
                                       link.location if link else None)
    return result


def media(file):
    # 不依赖 Pillow。单元格图片或浮图都可能未被 openpyxl 载入。
    with ZipFile(file) as z:
        return sorted(hashlib.sha256(z.read(p)).hexdigest() for p in z.namelist()
                      if p.startswith("xl/media/") and not p.endswith("/"))


def regression(data, source):
    require(data["source"].get("exportId")==data["source"]["id"] and data["source"].get("complete") is True,
            "重点回归清单必须来自同一功能旧表的完整导出")
    sh = book(source)
    names = header(sh)
    images = cell_images(source) if names!=LEGACY_HEADER else {}
    rows = []
    for n in sorted({c.row for c in sh._cells.values() if c.row>1 and c.column<=len(names)}):
        row = bug_cells((sh.cell(n,i) for i in range(1,len(names)+1)),images)
        if any(row):
            item = dict(zip(names,row))
            # 可定位地址仅随受限原始导出留存，不向清单或新表转抄旧链接。
            if item.get("LOG地址"):
                item["LOG地址"] = "见原表 F"+str(n)
            rows.append(item)
    return dict(sourceId=data["source"]["id"],sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                cases=rows)


def compare_template(old, sh, last):
    from openpyxl.utils import get_column_letter, coordinate_to_tuple
    names = header(old)
    mapped = {i:HEADER.index(label)+1 for i,label in enumerate(names,1)}
    require(old.freeze_panes, "原模板未冻结首行，先核对模板")
    row,col = coordinate_to_tuple(old.freeze_panes)
    # 冻结的是左侧原有字段。插在冻结区内时边界跟随原列右移。
    if names==LEGACY_HEADER and col>3:
        col += 1
    if names!=HEADER and col>6:
        col += 1
    require(sh.freeze_panes==get_column_letter(col)+str(row), "冻结位置改变")
    for name in ("defaultRowHeight","defaultColWidth","baseColWidth"):
        require(getattr(old.sheet_format,name)==getattr(sh.sheet_format,name), "默认宽高改变")
    def width(sheet, index):
        for dim in sheet.column_dimensions.values():
            if dim.min<=index<=dim.max:
                return dim.width,dim.hidden
        return sheet.sheet_format.defaultColWidth,False
    def heights(sheet):
        return {k:(v.height,v.hidden) for k,v in sheet.row_dimensions.items() if v.height or v.hidden}
    require(heights(old)==heights(sh), "行高或隐藏行改变")
    for col,dest in mapped.items():
        require(width(old,col)==width(sh,dest), HEADER[dest-1]+"列宽或隐藏范围改变")
    require(not width(sh,3)[1], "问题截图列不能隐藏")
    require(not width(sh,6)[1], "LOG地址列不能隐藏")
    def lists(sheet, col, n):
        return [v.formula1 for v in sheet.data_validations.dataValidation
                if v.type=="list" and sheet.cell(n,col).coordinate in v.cells]
    for n in range(1,last+1):
        if n>1:
            previous,actual = lists(old,len(names),n),lists(sh,len(HEADER),n)
            require(bool(previous)==bool(actual),f"I{n} 修复人员列原有输入方式改变")
            if previous and all(s and s.startswith('"') for s in previous):
                require(previous==actual,f"I{n} 修复人员选项已变化")
        for col,dest in mapped.items():
            a,b = old.cell(n,col),sh.cell(n,dest)
            require(a.font==copy(b.font) and a.fill==copy(b.fill), f"{b.coordinate} 字体或颜色改变")
            require(a.alignment.wrap_text==b.alignment.wrap_text, f"{b.coordinate} 换行改变")


def dropdown(item, last, column):
    # 列由源表表头确定。副本必须按迁移后的 H 列单独回读。
    rule = item["dropdown"]
    require(rule.get("column")==column, "进度下拉应在 "+column+" 列")
    require(rule["first"]==2 and rule["last"]>=last and rule.get("continuous") is True
            and rule.get("multi") is False, "进度下拉不连续、范围不足或开启多选")
    options = rule["options"]
    require([o["value"] for o in options]==list(PROGRESS), "进度应为四档单选")
    require(all(re.fullmatch("#[0-9a-fA-F]{6}",o["color"]) for o in options), "进度颜色缺失")
    return [o["color"].lower() for o in options]


def owner_dropdown(item, last, column):
    rule = item.get("ownerDropdown") or {}
    require(rule.get("column")==column and rule.get("first")==2 and rule.get("last",0)>=last
            and rule.get("continuous") is True and rule.get("multi") is False,
            "请核对 "+column+" 列修复人员下拉、覆盖范围和单选设置")
    options = rule.get("options",[])
    require(options and all(text(o.get("value")) and o["value"] not in PROGRESS for o in options)
            and len({o["value"] for o in options})==len(options), "修复人员下拉选项缺失、重复或与进度混用")
    return {o["value"]:o.get("color") for o in options}


def check_members(data):
    # 已明确授权调整的目标群仍由 group_check 按实际回执核对。
    share = data.get("share",{})
    def members(item):
        acl = item.get("acl",{})
        require(acl.get("complete") is True and acl.get("node")==item["id"]
                and isinstance(acl.get("members"),list), "请完整核对源表及副本的成员权限")
        return sorted((m["type"],m["id"],m["roleId"]) for m in acl["members"]
                      if m["roleId"]!="OWNER" and not (share.get("authorized") is True
                      and m["type"]=="CONVERSATION" and m["id"]==share.get("group")))
    require(members(data["source"])==members(data["target"]), "副本成员或权限发生变化，先按授权核实")


def empty_table(sh, file, names):
    allowed = {f"{c}1":(v,None,None,None) for c,v in zip("ABCDEFGHI",names)}
    require(content(sh)==allowed, "残留旧问题、备注、链接或公式")
    require(not sh._images and not sh._charts and not media(file), "副本中有旧附件或图表")


def inspect_table(data, mode, file, source=None):
    sh = book(file)
    require(header(sh)==HEADER, "七、八列旧表只读，须在新副本补齐 C 问题截图和 F LOG地址")
    item = data["target"]
    require(item.get("complete") is True and item.get("exportId")==item["id"],
            "须从同一表格完整回读并导出")
    require(sh.freeze_panes and re.fullmatch("[A-Z]+2",sh.freeze_panes), "首行未冻结")
    last = data["last"]
    require(type(last) is int and 2<=last<=1048576, "需覆盖全部预设行")
    if mode!="reuse":
        require(item.get("empty") is True, "未完整确认表体和旁列为空")
        empty_table(sh,file,HEADER)
    colors = dropdown(item,last,"H")
    owners = owner_dropdown(item,last,"I") if item.get("ownerDropdown") else {}
    if mode=="copy":
        old = book(source)
        names = header(old)
        require(last>=max((c.row for c in old._cells.values() if c.column<=len(names) and c.value is not None),
                          default=1), "检查范围未覆盖旧问题行")
        old_last = data["source"]["dropdown"]["last"]
        require(last>=old_last, "检查范围未覆盖模板进度列")
        require(colors==dropdown(data["source"],old_last,"ABCDEFGHI"[names.index("进度")]),
                "四档下拉颜色与模板不一致")
        require(bool(owners)==bool(data["source"].get("ownerDropdown")), "请保留原表修复人员的输入方式")
        if owners:
            prior = owner_dropdown(data["source"],old_last,"ABCDEFGHI"[names.index("修复人员")])
            require(all(k in owners and owners[k]==v for k,v in prior.items()), "修复人员选项或颜色改变")
        compare_template(old,sh,last)
        check_members(data)
    rules = [v for v in sh.data_validations.dataValidation if v.type=="list"]
    images = cell_images(file) if mode=="reuse" else {}
    for n in range(2,last+1):
        shot = sh.cell(n,3)
        require(not shot.hyperlink and (shot.coordinate in images or shot.value is None or
                shot.data_type=="f" and image_value(str(shot.value))), f"C{n} 应留空或插入单元格图片")
        log_cell(sh.cell(n,6))
        f = sh.cell(n,8)
        require((f.alignment.horizontal,f.alignment.vertical)==("center","center"),
                f"H{n} 未水平垂直居中")
        require(all(sh.cell(n,i).alignment.wrap_text for i in (2,4,5,7)), f"第 {n} 行正文未换行")
        for rule in rules:
            column = "H" if all(t in (rule.formula1 or "") for t in PROGRESS) else "I"
            require(not any(f"{col}{n}" in rule.cells for col in "ABCDEFGHI" if col!=column),
                    "进度和修复人员下拉应分别位于 H 和 I")


def group_check(data, mode, node, sent):
    share = data["share"]
    group = share["group"]
    require(share.get("authorized") is True and text(group) and share.get("matches")==[group],
            "需要明确分享授权和唯一的目标群 ID")
    require(share.get("notify") is False, "授权不得额外通知")
    role = share.get("role","EDITOR")
    require(role in ("EDITOR","READER"), "核实协作所需权限")
    require(share.get("readOnlyRequested",False) is (role=="READER"), "只读须与用户明确要求一致")
    if mode=="copy":
        old = share["previous"]
        require(old["node"]==data["source"]["id"] and old["group"]==group and
                old.get("role") in ("EDITOR","READER","MANAGER","NONE"), "未核实同群旧表权限")
    acl = share["acl"]
    require(acl.get("node")==node and acl.get("complete") is True, "群权限回读不完整或不属于本表")
    roles = [m["roleId"] for m in acl["members"] if m.get("type")=="CONVERSATION" and m.get("id")==group]
    require(roles==[role], "目标群实际权限与要求不符，应为 "+role)
    if mode=="copy":
        check_members(dict(data,target=dict(data["target"],acl=acl)))
    link = share["url"]
    parts = urlsplit(link)
    require(parts.scheme=="https" and parts.hostname and
            parts.hostname==share.get("approvedHost") and share["resolvedId"]==node, "群链接未解析到目标表格")
    messages = share["messages"]
    require(share.get("historyComplete") is True and share.get("historyGroup")==group
            and isinstance(messages,list), "需回查目标群本轮完整发送记录")
    if not sent:
        require(share.get("attempted") is False and not messages, "已发、已尝试或结果不明，先回查，不重复发送")
        return
    require(share.get("attempted") is True and len(messages)==1, "缺少唯一群消息，请核查原回执")
    m = messages[0]
    require(text(m.get("id")) and m["id"]==share["messageId"] and m["group"]==group
            and m["url"]==link and m["resolvedId"]==node, "消息、群、链接或表格 ID 不一致")


def review(snapshot, outcomes):
    ids = [r[HEADER[0]] for r in snapshot["cases"]]
    require(all(ids) and len(ids)==len(set(ids)), "旧编号缺失或重复，请核实旧表并人工关联")
    require(outcomes.get("sourceId")==snapshot["sourceId"], "回归结果来源不符")
    rows = outcomes["results"]
    require(isinstance(rows,dict) and set(rows)<=set(ids), "仅按旧表编号记录重点回归")
    groups = {label:[] for label in ("复现","通过","阻塞","未测")}
    for key in ids:
        row = rows.get(key,{"status":"未测"})
        label = row["status"]
        require(label in groups, "回归结论不明 "+key)
        if label in ("通过","复现"):
            require(text(row.get("version")) and text(row.get("evidence")), "缺少本轮版本或证据 "+key)
        if label=="阻塞":
            require(text(row.get("reason")), "缺少阻塞原因 "+key)
        groups[label].append(key)
    return dict(total=len(ids),groups=groups,complete=not(groups["阻塞"] or groups["未测"]))


def check(data, stage, file=None, source=None, archive=None, outcomes=None):
    mode = plan(data)
    result = {"type":"axls","mode":mode,"stage":stage}
    if stage=="plan":
        return result
    if mode=="copy":
        require(source and archive and source.resolve()!=archive.resolve(), "需原表导出和本地重点回归清单")
        snapshot = regression(data,source)
        if stage=="archive":
            require(not archive.exists(), "清单已存在，不能覆盖")
            with archive.open("x",encoding="utf-8") as stream:
                json.dump(snapshot,stream,ensure_ascii=False,indent=2)
            return dict(result,count=len(snapshot["cases"]))
        require(load(archive)==snapshot, "旧表或重点回归清单有变动，请复核")
        if stage=="review":
            require(outcomes, "需要本轮私有回归结果")
            return dict(result,**review(snapshot,load(outcomes)))
    node = target(data,mode)
    require(file and (not source or file.resolve()!=source.resolve()), "需独立的目标表导出")
    if stage in ("before-clear","before-insert"):
        require(mode=="copy", "禁止清空复用表或原表")
        require(data["target"].get("exportId")==node and data["target"].get("complete") is True,
                "复制后须完整回读副本，核对导出来源")
        old,sh = book(source),book(file)
        if stage=="before-insert":
            names = header(sh)
            require(header(old)!=HEADER and len(header(old))<=len(names)<len(HEADER),
                    "只允许在七、八列模板的新副本中依次补缺列")
            empty_table(sh,file,names)
            return dict(result,insertBefore="C" if names==LEGACY_HEADER else "F",length=1)
        require(content(old)==content(sh) and media(source)==media(file) and cell_images(source)==cell_images(file),
                "副本与旧表内容或图片不同，先核对并发修改")
        return dict(result,columns=len(header(old)))
    require(stage in ("check","share","sent"), "阶段不适用于当前表格")
    inspect_table(data,mode,file,source)
    if stage in ("share","sent"):
        group_check(data,mode,node,stage=="sent")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("stage",choices=("plan","archive","before-clear","before-insert","check","share","sent","review"))
    p.add_argument("--receipt",type=Path,required=True,help="按钉钉操作页整理的本轮私有回读")
    p.add_argument("--source",type=Path,help="已核实旧表的 XLSX 导出")
    p.add_argument("--archive",type=Path,help="本机重点回归清单 JSON")
    p.add_argument("--xlsx",type=Path,help="当前目标表的独立 XLSX 导出")
    p.add_argument("--outcomes",type=Path,help="按旧编号填写的本轮回归结果 JSON")
    a = p.parse_args()
    print(json.dumps(check(load(a.receipt),a.stage,a.xlsx,a.source,a.archive,a.outcomes),ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError) as exc:
        raise SystemExit(str(exc) if type(exc) is ValueError else "缺少或无法读取回执、清单或导出表，请检查本轮证据")
