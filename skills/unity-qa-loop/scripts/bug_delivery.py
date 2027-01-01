"""离线核对 BUG 表和群分享回执。仅 archive 写本机清单，不连接钉钉。"""
import argparse
from copy import copy
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZipFile

from audit_sheet import (HEADER, IMAGE_HEADER, LEGACY_HEADER, PROGRESS, bug_cells, cell_images, cells,
                         header, image_value, log_cell, progress_values, verify_tabs, WITH_DESIGN, DESIGN_COLOR,
                         log_label, raw_cell, raw_image, raw_log)
from feature_cases import instant, retest_blocked
from log_evidence import checked_links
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


def book(file, case_sheet=None):
    from openpyxl import load_workbook
    w = load_workbook(file,data_only=False)
    try:
        verify_tabs(w,case_sheet)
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
    sh = book(source,data["source"].get("caseSheet"))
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


def item_case(data):
    config=data.get("caseTemplate")
    if (data.get("source") or {}).get("caseSheet"):
        require(config,"原表含用例页，需核实本轮用例原件后再交付")
    name=data["target"].get("caseSheet")
    require(not config and not name or config and text(name) and config["targetSheet"]==name,
            "请明确用例页及本轮确认的 Excel 原件")
    return name


def compare_cases(old, sh, spec):
    # 按本轮原件定位表头和编号。不可从编号推测行号，也不向用例页增加辅助列。
    from openpyxl.utils import get_column_letter
    def layout(s):
        return (s.max_row,s.max_column,s.freeze_panes,
                s.sheet_format.defaultColWidth,s.sheet_format.defaultRowHeight,
                {str(r) for r in s.merged_cells.ranges},
                {(d.min,d.max):(d.width,d.hidden) for d in s.column_dimensions.values()},
                {n:(d.height,d.hidden) for n,d in s.row_dimensions.items() if d.height or d.hidden})
    require(layout(old)==layout(sh),"用例页范围、合并、冻结或宽高改变")
    ids={}
    mutable=set()
    if spec is not None:
        names=spec["headers"]
        require(names and all(text(n) for n in names) and len(set(names))==len(names)
                and spec["idHeader"] in names,"需要唯一的原始表头和用例编号列")
        heads=[n for n,row in enumerate(old.iter_rows(values_only=True),1)
               if cells(row[:len(names)])==tuple(names)]
        require(len(heads)==1,"原件表头变化或不唯一，重新定位用例页")
        index=names.index(spec["idHeader"])+1
        for n in range(heads[0]+1,old.max_row+1):
            c=old.cell(n,index)
            if c.value is None or str(c.value).strip()=="" or c.data_type=="f":
                continue
            key=str(c.value).strip()
            require(key not in ids,"原件用例编号重复，请重新核对")
            ids[key]=n
        require(ids,"没有可定位的用例编号")
        selected=spec.get("editable",[])
        require(set(selected)<=set(names)-{spec["idHeader"]},"可回填范围只能是核实过的非编号列")
        mutable={(n,names.index(k)+1) for k in selected for n in ids.values()}
    formulas=0
    for i,j in set(old._cells)|set(sh._cells):
        a,b=old.cell(i,j),sh.cell(i,j)
        address=get_column_letter(j)+str(i)
        if a.data_type=="f":
            formulas+=1
        if (i,j) not in mutable or "f" in (a.data_type,b.data_type):
            require((a.value,a.data_type)==(b.value,b.data_type),address+" 用例内容或公式改变")
        require(all(getattr(a,k)==copy(getattr(b,k)) for k in ("font","alignment","fill","border","number_format")),
                address+" 用例格式改变")
    return dict(count=len(ids),rows=ids,formulas=formulas,merged=len(old.merged_cells.ranges))


def verify_cases(data, sh):
    from openpyxl import load_workbook
    name=item_case(data)
    if not name:
        return {}
    spec=data["caseTemplate"]
    original=Path(spec["path"])
    require(original.is_absolute() and hashlib.sha256(original.read_bytes()).hexdigest()==spec["sha256"],
            "用例原件已修订，重新确认表头、版本和编号")
    w=load_workbook(original,data_only=False)
    try:
        result=compare_cases(w[spec["sourceSheet"]],sh.parent[name],spec)
    finally:
        w.close()
    require(hashlib.sha256(original.read_bytes()).hexdigest()==spec["sha256"],"核验期间用例原件有变化")
    return result


def verify_scope(data, *, supplement=False):
    # 多服共表先查整页。服号和版本来自本轮已核实的部署关系，不能从行号或相邻记录推断。
    scope=data["scope"]
    n,bug=data["row"],data["bug"]
    rows=scope["rows"]
    require(text(bug) and type(n) is int and n>=2 and scope["complete"] is True
            and all(text(data[k]) and scope[k]==data[k] for k in ("id","sheetId"))
            and isinstance(rows,list) and type(scope["last"]) is int and len(rows)+1==scope["last"]
            and 2<=n<=len(rows)+2,"需同一 BUG 页从第二行到实际末行的完整回读")
    deployments=scope["deployments"]
    zone=scope["zone"]
    require(isinstance(deployments,dict) and text(zone) and zone in deployments and
            all(text(k) and isinstance(v,list) and v and all(text(ver) for ver in v)
                for k,v in deployments.items()) and scope["version"] in deployments[zone],
            "缺少本轮服标记、当前版本或各服已核实的部署关系")
    def contains(label,value):
        return re.search(r"(?<![a-zA-Z0-9])"+re.escape(label)+r"(?![a-zA-Z0-9])",value) is not None
    def belongs(steps,actual,current=False,source=zone,version=scope["version"]):
        servers={s for s in deployments if contains(s,steps+" "+actual)}
        versions={s for s,labels in deployments.items() if any(contains(v,steps+" "+actual) for v in labels)}
        require(text(steps) and text(actual) and servers==versions=={source}
                and (not current or contains(version,actual)),
                "当前行服标记或版本归属不明、跨服或与本次部署不符，保留原行")
    def normalize(value):
        return re.sub(r"\s+","",value).casefold()
    def symptom(value):
        for label in sorted([k for s,v in deployments.items() for k in [s,*v]],key=len,reverse=True):
            value=re.sub(r"(?<![a-zA-Z0-9])"+re.escape(label)+r"(?![a-zA-Z0-9])","",value)
        return normalize(value).strip("[]【】·：:- ")
    def row(values):
        return isinstance(values,list) and len(values)==len(HEADER) and all(isinstance(v,str) for v in values)
    append=data.get("ranges")==["append"]
    selected=data["expected"] if append else data["before"]["values"]
    require(row(selected) and selected[0]==bug and text(selected[1]),"需提供对应编号的九格记录")
    if supplement:
        item=data["supplement"]
        origin=item["originZone"]
        require(not append and origin!=zone and item["originVersion"] in deployments.get(origin,[])
                and all(item[k] is True for k in ("sameSteps","sameSymptom","reproduced"))
                and text(item["proof"]) and text(item["text"]) and item["text"] not in selected[4]
                and not re.search(r"https?://",item["text"],re.I),"需核实原服同一问题及本服独立复现，不能重复补写")
        belongs(selected[3],selected[4],source=origin,version=item["originVersion"])
        require(contains(item["originVersion"],selected[3]+" "+selected[4]),"缺少原服版本证据")
        require(contains(zone,item["text"]),"补充段须标明本服和当前版本")
        belongs(item["steps"],item["text"],True)
    else:
        belongs(selected[3],selected[4],append)
    matches=[]
    seen=set()
    for i,values in enumerate(rows,2):
        require(row(values),"全表编号、问题及表现须逐行完整读取")
        if not any(values):
            continue
        key=normalize(values[0])
        require(key and key not in seen and text(values[1]) and text(values[4]),"编号重复或问题、实际表现不完整")
        seen.add(key)
        if not append and i==n:
            require(values==selected,"行号已变化或记录已被修改，请按唯一编号重查")
            continue
        if (any(normalize(values[j])==normalize(selected[j]) for j in (0,1,4))
                or (symptom(selected[4]) and symptom(values[4])==symptom(selected[4]))):
            matches.append(i)
    if append:
        require(n==len(rows)+2,"追加位置变化，先重新读取全表")
        require(not matches,"全表命中相同编号、问题或表现，先复核行 "+",".join(map(str,matches)))
    else:
        require(n<len(rows)+2 and rows[n-2]==selected,"未找到当前服对应的原行")
        if "after" in data:
            final=data["after"]["values"]
            require(row(final) and final[0]==bug,"写后核对同一编号")
            if not supplement:
                belongs(final[3],final[4],final[4]!=selected[4])
    return dict(verified=True,bug=bug,row=n,related=matches)


def verified_row(data):
    # 对照两次独立回读。只有单格写入能避免空对象破坏原生图片或富文本链接。
    before,after=data["before"],data["after"]
    n=data["row"]
    require(type(n) is int and n>=2 and text(data.get("id")) and text(data.get("sheetId")),"缺少本轮定位")
    require(text(data.get("bug")) and type(data.get("includeDesign",False)) is bool,"缺少问题编号或状态口径无效")
    for snap in (before,after):
        require(isinstance(snap.get("values"),list) and snap["id"]==data["id"] and snap["sheetId"]==data["sheetId"] and snap["row"]==n and
                len(snap["values"])==len(HEADER) and snap["values"][0]==data["bug"],"回读文件、行号或编号不符")
    a,b=before["values"],after["values"]
    require(raw_image(before["image"],n)==raw_image(after["image"],n),"C 列原图或尺寸变化")
    return n,a,b


def verify_content(data, with_image):
    # 追加九格或续写 E 后独立回读。补图仅与这一时点比较，不再要求 C 为空。
    n,bug=data["row"],data["bug"]
    require(type(n) is int and n>=2 and all(text(data.get(k)) for k in ("id","sheetId","bug")),
            "需核实表、页签、行号和唯一编号")
    def cells_at(snap):
        values=snap["values"]
        require(all(snap.get(k)==data[k] for k in ("id","sheetId","row"))
                and isinstance(values,list) and len(values)==len(HEADER) and all(isinstance(v,str) for v in values)
                and raw_log(snap["log"],n)[0]==values[5],"表格、行号、九格或日志显示值不符")
        return values
    old,read=data["before"],data["after"]
    a,b=cells_at(old),cells_at(read)
    require(instant(old["at"])<instant(data["writtenAt"])<instant(read["at"])
            and b[0]==bug and read.get("unique") is True and b==data["expected"]
            and raw_image(old["image"],n)==raw_image(read["image"],n)
            and raw_log(old["log"],n)==raw_log(read["log"],n),"先独立回读文字、原图和日志，再决定是否补图")
    if data["ranges"]==["append"]:
        require(not any(a) and raw_image(old["image"],n) is None and b[2]==b[5]==""
                and text(b[1]) and text(b[4]) and b[7] in WITH_DESIGN,"新增前须核实空行，追加仅写文字")
    else:
        require(data["ranges"]==["E"+str(n)] and old.get("unique") is True and text(b[4])
                and a==b[:4]+[a[4]]+b[5:],"续写时仅允许更改同一编号 E 格")
    empty=not b[2] and raw_image(read["image"],n) is None
    if not with_image:
        require("imageWrite" not in data,"文字核对必须在补图之前独立完成")
        return dict(bug=bug,row=n,verified=True,image_empty=empty)
    step=data["imageWrite"]
    final=step["after"]
    c=cells_at(final)
    require(empty and step["range"]=="C"+str(n) and final.get("unique") is True
            and instant(read["at"])<instant(step["writtenAt"])<instant(final["at"]),
            "原截图格非空、位置变化或未先回读文字，停止写入")
    require(raw_image(final["image"],n) is not None and (not c[2] or image_value(c[2]))
            and c==b[:2]+[c[2]]+b[3:] and raw_log(read["log"],n)==raw_log(final["log"],n),
            "截图未核实、链接或其他列变化，勿重发")
    colors=dropdown(read,n,"H",single=True)
    require(tuple(colors)==WITH_DESIGN and b[7] in colors and colors==dropdown(final,n,"H",single=True),
            "进度单选或五档颜色发生变化")
    return dict(bug=bug,row=n,verified=True,image_present=True)


def verify_supplement(data, links):
    # 跨服同一现象只补本轮版本的实测。原截图、原文、已有日志和进度均保留。
    verify_scope(data,supplement=True)
    n,a,b=verified_row(data)
    item=data["supplement"]
    before,after=data["before"],data["after"]
    url=links.get(data["bug"])
    original=raw_log(before["log"],n)
    require(text(url) and original==raw_log(after["log"],n) and original[0]==a[5]
            and url!=original[1] and data["ranges"]==["E"+str(n)] and a[:4]+a[5:]==b[:4]+b[5:],
            "只补 E，保留原图、原日志、进度和其他字段，另核本次实测日志")
    require(dropdown(before,n,"H",single=True)==dropdown(after,n,"H",single=True),
            "原行进度选项或颜色变化")
    def parts(snap):
        cell=raw_cell(snap["actual"],n,"E")
        require(cell and not cell.get("hyperlink"),"请回读实际表现原文和原有链接")
        values=cell.get("richText",{}).get("texts") or [dict(type="text",text=cell.get("value"))]
        require(isinstance(values,list) and all(isinstance(p,dict) and p.get("type") in ("text","link")
                and isinstance(p.get("text"),str) for p in values)
                and "".join(p["text"] for p in values)==snap["values"][4],"实际表现与原始回读不一致")
        return values
    first,current=parts(before),parts(after)
    addition="\n"+item["text"]
    if original[1]:
        # F 已有原服日志时，新版本段末的短标题指向新日志，不能替换 F。
        last=current[-1]
        require(last.get("type")=="link" and last.get("subType","path")=="path"
                and log_label(last["text"]) and last.get("link")==url and "logFill" not in data,
                "新版本需保留核过的独立日志链接")
        addition+=" "
        current=current[:-1]
    else:
        fill=data["logFill"]
        verify_log_fill(dict(data,before=after,after=fill["after"],ranges=fill["ranges"]),links)
        require(parts(fill["after"])==current,"单独补 F 后实际表现变化")
    # 普通文本可被合并为一段。原有富文本与其中每个链接须原样保留。
    require(current==first+[dict(type="text",text=addition)] or
            first==[dict(type="text",text=a[4])] and current==[dict(type="text",text=a[4]+addition)],
            "仅允许在原有记录后分版本补充实测")
    return dict(bug=data["bug"],row=n,verified=True)


def verify_log_fill(data, links):
    # LOG地址单独补写。CSV 的显示标题不代表真实链接，空白截图格也可能含原图。
    n,a,b=verified_row(data)
    before,after=data["before"],data["after"]
    require(data["ranges"]==["F"+str(n)] and not a[5] and raw_log(before["log"],n)==("",""),
            "只允许单格补空白日志，已有内容先核对，勿重复写")
    display,url=raw_log(after["log"],n)
    require(text(display) and text(url) and display!=url and links.get(data["bug"])==url
            and b==a[:5]+[display]+a[6:],"日志目标、标题或其他列与核验记录不一致")
    first=dropdown(before,n,"H",single=True)
    current=dropdown(after,n,"H",single=True)
    require(tuple(first)==WITH_DESIGN and first==current and b[7] in current,
            "五档进度、单选或原有配色不符")
    return dict(bug=data["bug"],row=n,verified=True)


def verify_retest(data):
    require(not retest_blocked(data),
            "回放或工程阻塞时保留原 BUG 及待复测状态")
    n,a,b=verified_row(data)
    before,after=data["before"],data["after"]
    require(raw_log(before["log"],n)==raw_log(after["log"],n) and raw_log(after["log"],n)[0]==a[5]==b[5],
            "F 列地址或显示文字变化")
    first=dropdown(before,n,"H")
    current=dropdown(after,n,"H")
    require(a[7] in first and b[7] in current and all(current.get(k)==v for k,v in first.items()),
            "原有状态或配色丢失")
    if data.get("includeDesign") is True:
        require(tuple(current)==WITH_DESIGN,"未继承五档进度")
    expected=list(a)
    edits=data["changes"]
    require(edits and set(edits)<={"E","H"} and all(text(v) for v in edits.values()),"复测仅改 E、H")
    require(data["ranges"]==[k+str(n) for k in ("E","H") if k in edits],"每次只能写单格，按 E、H 顺序分开提交")
    for k,value in edits.items():
        expected[ord(k)-ord("A")]=value
    require(b==expected,"写回结果或其他列发生变化，请核对原件，勿重复写")
    return dict(bug=data["bug"],row=n,verified=True)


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


def verify_progress(data):
    # 新行可能只继承四项。与同页实读的五档单选逐项比，不预设原四色。
    reference,current=data["reference"],data["current"]
    n=data["row"]
    require(type(n) is int and n>=2 and text(data.get("id")) and text(data.get("sheetId"))
            and text(data.get("bug")),"缺少新增行定位")
    for snap in (reference,current):
        require(snap["id"]==data["id"] and snap["sheetId"]==data["sheetId"]
                and snap["dropdown"].get("colorValueMap"),"须同页回读两格及颜色映射")
    require(type(reference["row"]) is int and 2<=reference["row"]!=n and current["row"]==n
            and current["bug"]==data["bug"],"参考行、当前行或问题编号不符")
    previous=dropdown(reference,reference["row"],"H",single=True)
    new=dropdown(current,n,"H",single=True)
    require(tuple(previous)==WITH_DESIGN,"请先核实同页含设计如此的参考行")
    require(new==previous,"新行缺项或颜色不符，核对原五档后仅补本行并重读")
    return dict(bug=data["bug"],row=n,verified=True)


def dropdown(item, last, column, single=False):
    # 列由源表表头确定。副本必须按迁移后的 H 列单独回读。
    rule = item["dropdown"]
    require(rule.get("column")==column, "进度下拉应在 "+column+" 列")
    if single:
        require(rule["first"]==rule["last"]==last and rule.get("multi") is False,"请核对当行进度单格和单选")
    else:
        require(rule["first"]==2 and rule["last"]>=last and rule.get("continuous") is True
                and rule.get("multi") is False, "进度下拉不连续、范围不足或开启多选")
    options = rule["options"]
    values=tuple(o["value"] for o in options)
    require(values in (PROGRESS,WITH_DESIGN),"进度选项缺失或顺序不一致")
    require(all(re.fullmatch("#[0-9a-fA-F]{6}",o["color"]) for o in options), "进度颜色缺失")
    colors={o["value"]:o["color"].upper() for o in options}
    if "colorValueMap" in rule or values==WITH_DESIGN:
        actual=rule.get("colorValueMap")
        require(isinstance(actual,dict) and
                ({k:str(v).upper() for k,v in actual.items()}==colors or
                 len(actual)==len(colors) and {v:str(k).upper() for k,v in actual.items()}==colors),
                "请从同格 options.colorValueMap 核对所有进度色值")
    return colors


def owner_dropdown(item, last, column):
    rule = item.get("ownerDropdown") or {}
    require(rule.get("column")==column and rule.get("first")==2 and rule.get("last",0)>=last
            and rule.get("continuous") is True and rule.get("multi") is False,
            "请核对 "+column+" 列修复人员下拉、覆盖范围和单选设置")
    options = rule.get("options",[])
    require(options and all(text(o.get("value")) and o["value"] not in WITH_DESIGN for o in options)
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
    sh = book(file,item_case(data))
    require(header(sh)==HEADER, "七、八列旧表只读，须在新副本补齐 C 问题截图和 F LOG地址")
    verify_cases(data,sh)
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
    if data.get("includeDesign") is True:
        require(tuple(colors)==WITH_DESIGN,"新表缺设计如此")
    if mode=="create" and "设计如此" in colors:
        require(colors["设计如此"]==DESIGN_COLOR,"新模板设计如此颜色不符")
    owners = owner_dropdown(item,last,"I") if item.get("ownerDropdown") else {}
    if mode=="copy":
        old = book(source,data["source"].get("caseSheet"))
        names = header(old)
        require(last>=max((c.row for c in old._cells.values() if c.column<=len(names) and c.value is not None),
                          default=1), "检查范围未覆盖旧问题行")
        old_last = data["source"]["dropdown"]["last"]
        require(last>=old_last, "检查范围未覆盖模板进度列")
        old_colors=dropdown(data["source"],old_last,"ABCDEFGHI"[names.index("进度")])
        require(all(colors.get(k)==v for k,v in old_colors.items()),"原进度下拉丢失或色值变化")
        if "设计如此" in colors and "设计如此" not in old_colors:
            require(colors["设计如此"]==DESIGN_COLOR,"模板新增的设计如此颜色不符")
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
            if f.coordinate in rule.cells:
                require(progress_values(rule.formula1)==tuple(colors),"导出进度选项与实际回执不符 "+f.coordinate)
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
    groups = {label:[] for label in ("复现","通过","设计如此","阻塞","未测")}
    for key in ids:
        row = rows.get(key,{"status":"未测"})
        label = row["status"]
        require(label in groups, "回归结论不明 "+key)
        if label=="设计如此":
            require(text(row.get("reason")), "缺少需求确认依据 "+key)
        if label in ("通过","复现","设计如此"):
            require(not retest_blocked(row),"回放或工程阻塞不能作为本轮实测结论 "+key)
            require(text(row.get("version")) and text(row.get("evidence")), "缺少本轮版本或证据 "+key)
        if label=="阻塞":
            require(text(row.get("reason")), "缺少阻塞原因 "+key)
        groups[label].append(key)
    return dict(total=len(ids),groups=groups,complete=not(groups["阻塞"] or groups["未测"]))


def check(data, stage, file=None, source=None, archive=None, outcomes=None, links=None):
    if stage=="scope":
        return verify_scope(data)
    if stage=="supplement":
        require(links,"需要核实过的本服日志")
        return verify_supplement(data,links)
    if stage in ("content","image","log","retest","progress") and ("scope" in data or data.get("multiServer")):
        require("scope" in data,"多服共表须先核实整页编号和服归属")
        verify_scope(data)
        if stage=="progress":
            n,a,b=verified_row(data)
            require(a==b and raw_log(data["before"]["log"],n)==raw_log(data["after"]["log"],n)
                    and data["after"]["dropdown"]==data["current"]["dropdown"],
                    "补进度后九格、原图或日志变化，或未回读当前下拉")
    if stage in ("content","image"):
        return verify_content(data,stage=="image")
    if stage=="log":
        require(links,"需要核实过的后台日志链接")
        return verify_log_fill(data,links)
    if stage=="progress":
        return verify_progress(data)
    if stage=="retest":
        return verify_retest(data)
    if stage=="cases":
        require(file and item_case(data),"请提供本轮表导出和用例原件")
        return verify_cases(data,book(file,item_case(data)))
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
        case=data["source"].get("caseSheet")
        old,sh = book(source,case),book(file,case)
        if case:
            compare_cases(old.parent[case],sh.parent[case],None)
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
    p.add_argument("stage",choices=("plan","archive","before-clear","before-insert","check","share","sent","review","cases","scope","supplement","retest","progress","log","content","image"))
    p.add_argument("--receipt",type=Path,required=True,help="按钉钉操作页整理的本轮私有回读")
    p.add_argument("--source",type=Path,help="已核实旧表的 XLSX 导出")
    p.add_argument("--archive",type=Path,help="本机重点回归清单 JSON")
    p.add_argument("--xlsx",type=Path,help="当前目标表的独立 XLSX 导出")
    p.add_argument("--outcomes",type=Path,help="按旧编号填写的本轮回归结果 JSON")
    p.add_argument("--profile",type=Path,help="log、supplement 使用本轮私有日志配置")
    p.add_argument("--proof",type=Path,help="log、supplement 使用逐问题日志凭据")
    a = p.parse_args()
    with_logs=a.stage in ("log","supplement")
    require((a.profile and a.proof) if with_logs else not (a.profile or a.proof),
            "log 和 supplement 必须同时指定 --profile 和 --proof，其他步骤不使用")
    links=checked_links(a.profile,a.proof) if with_logs else None
    print(json.dumps(check(load(a.receipt),a.stage,a.xlsx,a.source,a.archive,a.outcomes,links),ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError) as exc:
        raise SystemExit(str(exc) if type(exc) is ValueError else "缺少或无法读取回执、清单或导出表，请检查本轮证据")
