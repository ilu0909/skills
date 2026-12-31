"""以钉钉分工表为准，Jira 仅作辅助。默认只查，明确 --apply 时仅补原 BUG 表单个空白的修复人员。"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.parse as url
import urllib.request as http

from audit_sheet import HEADER, PROGRESS, image_value, parse_reply, raw_image, raw_log
from watch_build import NoRedirect, load, require


def dws_program():
    if os.name != "nt":
        return "dws"
    direct = shutil.which("dws.exe")
    if direct:
        return direct
    # npm 全局安装的 PATH 可能只有 cmd 包装器。直接传参给官方包的原生程序。
    shim = shutil.which("dws.cmd")
    if shim:
        root = Path(shim).parent
        modules = root.parent if root.name == ".bin" else root/"node_modules"
        binary = modules/"dingtalk-workspace-cli"/"vendor"/"dws.exe"
        if binary.is_file():
            return str(binary)
    raise ValueError("未找到钉钉 CLI 原生程序，请核对 npm 安装和 PATH")


# 参数按 JSON 传入，不把表格链接或范围拼进脚本。仅启动原程序的两种只读查询。
SHEET_READ = r"""
$ErrorActionPreference = "Stop"
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
if ($request[1] -cne "sheet" -or $request[2] -cnotin @("info","csv-get")) { exit 2 }
$start = [Diagnostics.ProcessStartInfo]::new($request[0])
$start.UseShellExecute = $false
foreach ($arg in $request[1..($request.Count-1)]) { $start.ArgumentList.Add($arg) }
$reader = [Diagnostics.Process]::Start($start)
if (-not $reader.WaitForExit(68000)) {
    $reader.Kill($true)
    exit 124
}
exit $reader.ExitCode
"""


class MissingSheet(ValueError):
    pass


def sheet_missing(message):
    return isinstance(message,str) and bool(re.search(
        r"\b(?:sheet[ _-]?not[ _-]?found|sheet[ _-]?not[ _-]?exist)\b|找不到页签|工作表不存在|页签不存在",message,re.I))


def dws(*args):
    env = {k:v for k,v in os.environ.items() if not k.startswith("UNITY_QA_")}
    cmd = [dws_program(), *args, "--format", "json"]
    reads = (("profile","list"),("auth","status"),("drive","info"),("sheet","+list-sheets"),
             ("sheet","info"),("sheet","csv-get"))
    # 只读超时可再开一次独立进程。写入由 fill 回读原行确认，不能重发。
    for timeout in (45,75):
        try:
            fallback = (timeout==75 and args[:2] in (("sheet","info"),("sheet","csv-get"))
                        and os.name=="nt" and shutil.which("pwsh.exe"))
            if fallback:
                raw = subprocess.run([fallback,"-NoProfile","-NonInteractive","-Command",SHEET_READ],
                                     input=json.dumps(cmd).encode("ascii"),capture_output=True,
                                     env=env,timeout=timeout)
                require(raw.returncode!=124, "DWS 两次读取超时，核实账号和原表，缩小范围后只读复查")
            else:
                raw = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=timeout)
            break
        except subprocess.TimeoutExpired:
            if args[:2] not in reads and args[:3]!=("sheet","range","read"):
                raise
            require(timeout==45, "DWS 两次读取超时，请留存范围并核对原表")
    sheet_read=args[:2] in (("sheet","info"),("sheet","csv-get"))
    if sheet_read and raw.returncode and any(sheet_missing((getattr(raw,k,b"") or b"").decode("utf-8","replace"))
                                             for k in ("stdout","stderr")):
        raise MissingSheet("只读请求未找到原页签")
    require(raw.returncode == 0, "DWS 操作未确认，按同一账号核对权限与结果，不自动重试写入")
    obj = json.loads(raw.stdout.decode("utf-8-sig"))
    data = obj.get("result", obj.get("data", obj))
    for v in (obj, data):
        if sheet_read and isinstance(v,dict) and (v.get("ok") is False or v.get("success") is False or v.get("error")):
            if any(sheet_missing(str(v.get(k,""))) for k in ("message","error","code","errorCode")):
                raise MissingSheet("只读请求未找到原页签")
        require(isinstance(v, dict) and v.get("ok") is not False and v.get("success") is not False
                and v.get("complete") is not False and not v.get("failures") and not v.get("hasMore")
                and not v.get("truncationReasons") and not v.get("error")
                and v.get("outcome", "success") == "success", "DWS 操作失败或结果不完整")
    return data


def account():
    profiles = [p for p in dws("profile", "list")["profiles"] if p.get("isOrgCurrent") is True]
    require(len(profiles)==1 and profiles[0].get("isCurrent") is True,
            "请先切到唯一的当前组织账号")
    if profiles[0].get("status") == "expired":
        state = dws("auth","status","--profile",profiles[0]["profile"])
        require(state.get("authenticated") is True, "当前钉钉账号需重新授权")
    else:
        require(profiles[0].get("status") == "active", "当前钉钉账号需重新授权")
    return tuple(profiles[0][k] for k in ("profile","corpId","userId"))


def sheet_target(link, title):
    path = url.urlsplit(link)
    require(path.scheme == "https" and path.hostname and path.hostname.endswith(".dingtalk.com")
            and not path.username and not path.password and not path.port,
            "请核对钉钉电子表格链接")
    if path.path.startswith("/i/nodes/"):
        info = dws("drive","info","--node",link)
        require(info.get("extension") == "axls", "请先按钉钉节点规则解析到真实 axls 链接")
    else:
        require(path.path.startswith("/spreadsheetv2/"), "需要钉钉电子表格直链")
    tabs = dws("sheet","+list-sheets","--node",link)["sheets"]
    hits = [t["sheetId"] for t in tabs if t["title"] == title]
    require(len(hits) == 1, "无法唯一确认页签，请检查本轮版本")
    return ("--node",link,"--sheet-id",hits[0])


def confirm_sheet(target):
    require(len(target)==4 and target[::2]==("--node","--sheet-id") and target[3],
            "需先确定文件和页签 ID")
    tabs=dws("sheet","+list-sheets","--node",target[1])["sheets"]
    require(sum(t.get("sheetId")==target[3] for t in tabs)==1,"原页签不存在或不唯一，停止回读")


def read_part(target, start, end, column="G", recover=True):
    area = f"A{start}:{column}{end}"
    try:
        reply = dws("sheet","csv-get",*target,"--range",area)
    except MissingSheet:
        if not recover:
            raise
        confirm_sheet(target)
        mid=(start+end)//2
        rows=read_part(target,start,mid,column,False)
        if mid<end:
            rows.update(read_part(target,mid+1,end,column,False))
        return rows
    rows = parse_reply(reply, area)
    require(list(rows) == list(range(start,end+1)), "回读缺行，请核对范围")
    return rows


def rows_of(target, column="G"):
    try:
        info=dws("sheet","info",*target)
    except MissingSheet:
        confirm_sheet(target)
        info=dws("sheet","info",*target)
    last = int(info["nonEmptyRange"]["lastRow"])
    require(last > 0, "空页签")
    rows = {}
    for first in range(1,last+1,150):
        rows.update(read_part(target,first,min(first+149,last),column))
    return rows


def compact(s):
    return "".join(s.split())


def select(rows, feature, keys=(), title=None):
    headers = [(n, row) for n,row in rows.items() if "jira_id" in row]
    require(len(headers) == 1, "没有唯一 jira_id 表头")
    head, cols = headers[0]
    names = ("jira_id","内容","策划/美术","前端","后端")
    require(all(cols.count(k) == 1 for k in names), "分工表列不匹配，需核对列名")
    index = [cols.index(k) for k in names]
    require(bool(feature.strip()), "未指定功能范围")
    found = {}
    for num,row in rows.items():
        if num <= head:
            continue
        key, summary, planner, client, server = (row[j] for j in index)
        if keys and key not in keys:
            continue
        if title and compact(title) != compact(summary):
            continue
        if not compact(re.sub(r"^【(前端|后端)】", "", summary)).startswith(compact(feature)):
            continue
        # 工单未建时仍可按唯一的功能标题分配。
        if not re.fullmatch("[A-Z][A-Z0-9_]*-[0-9]+",key):
            require(not keys, "Jira 编号不完整，请按功能标题查表")
            key = f"row:{num}"
        require(key not in found, "分工表编号重复 "+key)
        found[key] = (num,summary,planner,client,server)
    require(found and (not keys or set(keys)==set(found)) and (not title or len(found)==1),
            "没有唯一对应的功能单，请核对版本、功能名和编号")
    for key in found:
        if not key.startswith("row:"):
            require(sum(row[index[0]]==key for row in rows.values()) == 1, "分工表编号重复 "+key)
        elif title:
            require(sum(compact(row[index[1]])==compact(title) for row in rows.values())==1,
                    "功能标题重复")
    return found


def jira_fetch(cfg):
    base = cfg["jira_base"].rstrip("/")
    addr = url.urlsplit(base)
    require(addr.hostname and not addr.username and not addr.password and not addr.query
            and not addr.fragment, "Jira 地址不合法")
    require(addr.scheme == "https", "环境凭据仅用于 HTTPS")
    credential = os.environ.get("UNITY_QA_JIRA_PAT")
    require(credential, "请先设置 Jira 只读访问凭据")
    op = http.build_opener(http.ProxyHandler({}), NoRedirect())

    def issue(key):
        require(re.fullmatch("[A-Z][A-Z0-9_]*-[0-9]+",key), "非法 Jira 编号")
        endpoint = base+"/rest/api/2/issue/"+key+"?fields=summary,assignee,status&expand=changelog"
        request = http.Request(endpoint, headers={"Authorization":"Bearer "+credential,
                                                  "Accept":"application/json"})
        with op.open(request,timeout=15) as response:
            data = json.load(response)
        require(data.get("key") == key, "Jira 编号不符")
        return data
    return issue


def person(name):
    require(re.fullmatch(r"(?:[\w·.-]+|[A-Za-z.-]+(?: [A-Za-z.-]+)+)", name) and name not in
            ("待定","待确认","待分配","未分配","无","暂无","-","待补"), "分工人为空、多人或不明确")
    return name


def lookup(key, row, role):
    num, title, planner, client, server = row
    if role == "config":
        column, name = "策划/美术",planner
    elif title.startswith("【前端】"):
        column, name = "前端",client
    elif title.startswith("【后端】"):
        column, name = "后端",server
    elif bool(client) != bool(server):
        column, name = ("前端",client) if client else ("后端",server)
    else:
        raise ValueError("请核实功能单端别")
    return dict(key=key if not key.startswith("row:") else "", row=num, title=title,
                column=column, owner=person(name), reason="按当版在线分工表")


def jira_note(item, jira):
    fields = jira["fields"]
    if jira["key"] != item["key"] or compact(fields["summary"]) != compact(item["title"]):
        return "工单编号或标题有差异，以表为准"
    current = (fields.get("assignee") or {}).get("displayName","").strip()
    if current == item["owner"]:
        return "当前经办人一致"
    if fields["status"]["name"] == "待确认":
        log = jira.get("changelog",{})
        history = log.get("histories",[])
        if log.get("startAt",0)==0 and log.get("total")==len(history):
            changes = [(h.get("created",""),i) for h in history for i in h["items"]
                       if i.get("field")=="assignee"]
            if changes and (len(changes)==1 or all(t for t,_ in changes)):
                stamp,last = max(changes,key=lambda x:x[0])
                if (sum(t==stamp for t,_ in changes)==1 and last.get("fromString")==item["owner"]
                        and last.get("toString")==current):
                    return "已转交确认，转交前经办人一致"
    return "经办人不同或尚未更新，以表为准"


def resolve(found, fetch=None, role="auto"):
    result = []
    for key,row in found.items():
        try:
            item = lookup(key,row,role)
        except ValueError as exc:
            item = dict(key="" if key.startswith("row:") else key,row=row[0],title=row[1],
                        owner="",reason="待核对 "+str(exc))
        if fetch and item["key"]:
            try:
                jira = fetch(key)
                if item["owner"]:
                    item["jira"] = jira_note(item,jira)
                elif jira["key"]==key and compact(jira["fields"]["summary"])==compact(item["title"]):
                    item["jira"] = "仅供核对，不能自动填入"
                    item["candidate"] = (jira["fields"].get("assignee") or {}).get("displayName","")
            except (ValueError, KeyError, TypeError, AttributeError, OSError):
                item["jira"] = "工单不可用，以在线表为准"
                fetch = None
        result.append(item)
    return result


def screenshot(target, n):
    reply = dws("sheet","range","read",*target,"--range",f"C{n}:C{n}","--value-render-option","raw_value")
    return raw_image(reply,n)


def log_address(target, n):
    reply = dws("sheet","range","read",*target,"--range",f"F{n}:F{n}","--value-render-option","raw_value")
    return raw_log(reply,n)


def fill(target, bug, problem, value, identity):
    # 版本分工表仍查 A:G。只在本轮九列 BUG 表补 I，旧表永不写入。
    rows = rows_of(target,"I")
    require(rows.get(1)==HEADER, "目标须为九列 BUG 表，七、八列旧表只读")
    hits = [n for n,row in rows.items() if row[0] == bug]
    require(len(hits)==1 and hits[0]>1, "BUG 编号不唯一或不存在")
    n = hits[0]
    before = rows[n]
    require(len(before)==len(HEADER) and before[1]==problem and before[7] in PROGRESS[:-1],
            "请核对问题标题和 H 列进度")
    if before[8]:
        return dict(bug=bug, written=False, reason="已有修复人员，保留原值")
    image = screenshot(target,n)
    require(not before[2] or (image and image_value(before[2])), "截图格与原始回读不符，请核实")
    log = log_address(target,n)
    require(log[0]==before[5], "日志地址与原始回读不符，请核实")
    require(account()==identity and read_part(target,1,1,"I")[1]==HEADER
            and read_part(target,n,n,"I")[n]==before, "账号、表头或原行已变化，重新核对")
    try:
        dws("sheet","range","update",*target,"--range",f"I{n}","--values",
            json.dumps([[person(value)]],ensure_ascii=False))
    except (ValueError, subprocess.SubprocessError):
        # 写入回执丢失时只读核验，禁止补发。
        pass
    require(account()==identity and read_part(target,n,n,"I")[n]==before[:8]+(value,)
            and screenshot(target,n)==image and log_address(target,n)==log,
            "写入未确认，请人工核对原行，勿重复写")
    return dict(bug=bug, written=True, cell=f"I{n}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--profile",type=Path,required=True)
    ap.add_argument("--check-jira",action="store_true",help="补查 Jira，结果不覆盖在线分工表")
    pick = ap.add_mutually_exclusive_group(required=True)
    pick.add_argument("--key",action="append",help="Jira 功能单编号，可重复")
    pick.add_argument("--title",help="含端别的功能单完整标题")
    pick.add_argument("--all",action="store_true",help="只读核对本功能的分工")
    ap.add_argument("--role",choices=["auto","config"],default="auto")
    ap.add_argument("--bug",help="需补填的 BUG 编号")
    ap.add_argument("--problem",help="目标 BUG 的问题列原文")
    ap.add_argument("--apply",action="store_true",help="仅补填一个未分配的 BUG")
    a = ap.parse_args()
    require(not a.apply or (not a.all and a.bug and a.problem and len(a.key or [])<=1),
            "补填需要单一功能单、BUG 编号和完整问题标题")
    profile = load(a.profile)
    cfg = profile["assignment"]
    identity = account()
    source = sheet_target(cfg["source_url"],cfg["tab"])
    found = select(rows_of(source),cfg["feature"],a.key,a.title)
    matches = resolve(found,role=a.role)
    if a.check_jira or any(not i["owner"] for i in matches):
        try:
            fetch = jira_fetch(cfg)
        except (OSError,KeyError,AttributeError,ValueError,TypeError):
            for item in matches:
                item["jira"] = "未接通，请核对本机 Jira 配置"
        else:
            if a.check_jira:
                matches = resolve(found,fetch,a.role)
            else:
                gaps = {k:row for (k,row),i in zip(found.items(),matches) if not i["owner"]}
                pending = iter(resolve(gaps,fetch,a.role))
                matches = [i if i["owner"] else next(pending) for i in matches]
    require(account()==identity, "账号已变化，请重新核对")
    result = dict(tab=cfg["tab"],matches=matches)
    if a.apply and len(matches)==1 and matches[0]["owner"]:
        dest = profile["sheet"]
        require(dest["title"]=="BUG" and cfg["source_url"].split("?")[0]!=dest["url"].split("?")[0],
                "请分开配置分工表和 BUG 表")
        require(re.fullmatch(re.escape(dest["prefix"])+r"-\d+",a.bug), "BUG 前缀或编号不符")
        target = sheet_target(dest["url"],dest["title"])
        require(source[-1]!=target[-1] or cfg["tab"]!="BUG", "不能改分工表")
        result["update"] = fill(target,a.bug,a.problem,matches[0]["owner"],identity)
    print(json.dumps(result,ensure_ascii=False))
    if not all(r["owner"] for r in matches):
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if type(exc) is ValueError else
                         f"{type(exc).__name__} {getattr(exc, 'code', '')}，请核对当前组织、分工表和 Jira 权限")
