"""在工程外留存上一轮客户端日志，校验下一次登录可上传的备份。全程离线。"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shutil
from urllib.parse import parse_qsl, unquote, urlsplit

from watch_build import load, require


def plain(path):
    # Windows 的目录联接也要拒绝，避免读到另一份工程。
    return not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 1024)


def stream_digest(stream, size):
    # 上限取本地原件的实际字节数。多读一个字节只用于检测超长响应。
    require(type(size) is int and size>=0,"缺少原始文件大小")
    digest=hashlib.sha256()
    remaining=size
    while remaining:
        data=stream.read(min(1024*1024,remaining))
        require(data and len(data)<=remaining,"日志长度与原件不符")
        digest.update(data)
        remaining-=len(data)
    require(stream.read(1)==b"","日志超出原件大小")
    return digest.hexdigest()


def batch(folder, active=False):
    require(folder.is_dir() and plain(folder), "缺少真实日志目录")
    result = {}
    for f in sorted(folder.iterdir()):
        require(plain(f), "目录包含链接，先核对日志来源")
        if f.is_dir():
            continue
        if not f.name.endswith((".txt", ".log")):
            require(active, "备份包含本次清单外文件，不得整批上传")
            continue
        require(f.is_file(), "日志类型异常")
        before = f.stat()
        with f.open("rb") as src:
            digest = stream_digest(src,before.st_size)
        after = f.stat()
        require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                "仍有日志写入，等写入结束再留存")
        result[f.name] = dict(bytes=before.st_size, sha256=digest)
    require(sum(f["bytes"] for f in result.values()) > 0, "没有有效日志，不能凭按钮认定上传成功")
    return result


def evidence(project, out, case, action, battle_key=None):
    if battle_key is not None:
        require(isinstance(battle_key,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}",battle_key),
                "仅用本场核实的战局代号")
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", case), "仅使用 BUG 编号或本次批号")
    project = project.resolve(strict=True)
    root = project/"log"
    require(root.is_dir() and plain(root), "缺少工程日志目录，或目录为链接")
    out = out.resolve()
    for d in (out, *out.parents):
        require(d not in (project, Path(__file__).resolve().parents[1]) and
                not any((d/name).exists() for name in (".git", ".svn", "SKILL.md")),
                "证据须存放在工程、Skill 和版本库外的私人目录")
    manifest = out/"manifest.json"
    if action == "capture":
        files = batch(root, active=True)
        out.mkdir(parents=True, exist_ok=False)
        for name in files:
            shutil.copyfile(root/name, out/name)
        require(batch(out) == files == batch(root, active=True), "源文件在留存中变化，请另存新批次")
        data = dict(case=case, project=str(project), files=files,
                    captured=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
        if battle_key is not None:
            data["battle_key"]=battle_key
        with manifest.open("x", encoding="utf-8") as dest:
            json.dump(data, dest, ensure_ascii=False, indent=2)
        state = "captured"
    else:
        require(action == "check" and manifest.is_file() and plain(manifest), "需要本次留存清单")
        data = load(manifest)
        require(data["case"] == case and data["project"] == str(project), "批号或工程不符")
        require(battle_key is None or battle_key==data.get("battle_key"),"战局与留存批次不符")
        files = data["files"]
        require(batch(root/"backup") == files == batch(out, active=True),
                "备份与留存内容不一致，先查重启次数、文件变化和其他端日志")
        state = "matched_not_uploaded"
    return dict(case=case, phase=state, count=len(files),
                bytes=sum(row["bytes"] for row in files.values()))


def compare_download(folder, received, case):
    """核实已获准下载到独立私有目录的完整批次。仅输出数量，不输出文件名或链接。"""
    require(folder.is_dir() and received.is_dir() and plain(folder) and plain(received) and
            not folder.resolve().is_relative_to(received.resolve()) and
            not received.resolve().is_relative_to(folder.resolve()),"使用独立的原件和回读目录")
    require(plain(folder/"manifest.json") and plain(folder/"upload.json"),"缺少留存与上传回执")
    manifest,attempt=load(folder/"manifest.json"),load(folder/"upload.json")
    files=manifest["files"]
    require(manifest["case"]==attempt["case"]==case and batch(folder,active=True)==files
            and attempt["count"]==len(files) and attempt["bytes"]==sum(v["bytes"] for v in files.values()),
            "批次与留存不符")
    require({p.name for p in received.iterdir()}==files.keys(),"下载的批次文件不完整或有额外内容")
    for name,entry in files.items():
        file=received/name
        require(plain(file) and file.is_file() and file.stat().st_nlink==1
                and file.stat().st_size==entry["bytes"],"回读文件非独立原件或大小不符")
        with file.open("rb") as fp:
            require(stream_digest(fp,entry["bytes"])==entry["sha256"],"下载文件与原件摘要不符")
    return dict(phase="matched_files_only",count=len(files),bytes=attempt["bytes"])


def location(url):
    # 只接受文件或记录的稳定链接。不要把地址、签名或日志原文带到错误信息中。
    require(isinstance(url,str) and not re.search(r"[\s\\#\x00-\x1f\x7f]",url), "日志链接格式不符")
    page = urlsplit(url)
    require(page.scheme in ("http","https") and page.hostname and "@" not in page.netloc
            and "%" not in page.netloc, "不可使用凭据链接")
    path = unquote(page.path,errors="strict")
    parts = path.strip("/").split("/")
    require(not re.search(r"(?i)%2f",page.path) and
            all(re.fullmatch(r"[\w. ()-]+",x) and x not in (".","..") and
                not re.search(r"(?i)^(token|access_token|auth|signature|session|key)(?:[._-]|$)",x)
                for x in parts), "请核对日志记录路径")
    query = parse_qsl(page.query,keep_blank_values=True)
    require(not query or len(query)==1 and query[0][0] in ("id","recordId","fileId")
            and re.fullmatch(r"[\w-]{1,80}",query[0][1]), "日志地址不得携带令牌或临时参数")
    require(query or len(parts)>1 or bool(re.search(r"\.(log|txt)$",path)),
            "不能使用查询首页")
    return page,query[0][1] if query else parts[-1]


def window_events(path, scope, event):
    # 字节偏移按同一份封存原件计算。逐行扫完整区间，仅返回位置，不外带日志正文。
    start,end=scope["startOffset"],scope["endOffset"]
    markers=scope["startLine"],scope["endLine"]
    tag=scope["tag"]
    require(type(start) is int and type(end) is int and 0<=start<end<=path.stat().st_size,
            "请核对原件和同场字节范围")
    require(all(isinstance(v,str) and v.strip() and not any(c in v for c in "\r\n")
                for v in (*markers,tag,event)) and markers[0]!=markers[1],"缺少同场起止行或特征事件")
    first,last=(s.encode("utf-8") for s in markers)
    key=re.compile(rb"(?<![\w-])"+re.escape(tag.encode("utf-8"))+rb"(?![\w-])")
    require(key.search(first) and key.search(last),"同场边界与战局标记不符")
    # 日志同段出现其他战局标记时，不将交错事件归给当前战局。
    field,sep,_=tag.rpartition("=")
    marker=re.compile(rb"(?<![\w-])"+re.escape((field+sep).encode("utf-8"))) if field and sep else None
    hits=[]
    needle=event.encode("utf-8")
    with path.open("rb") as stream:
        if start:
            stream.seek(start-1)
            require(stream.read(1)==b"\n","起点不在行首")
        while stream.tell()<end:
            pos=stream.tell()
            line=stream.readline()
            raw=line.rstrip(b"\r\n")
            require(line and stream.tell()<=end and (raw==first)==(pos==start)
                    and (raw==last)==(stream.tell()==end),"同场边界缺失、重复或日志已变化")
            if marker:
                require(all(key.match(raw,m.start()) for m in marker.finditer(raw)),"区间内混有其他战局")
            if needle in raw:
                hits.append(pos)
    return hits


def battle_event(path, event, scope):
    # 同一批可能有多场。提供偏移时不能退回整份日志检索。
    if "startOffset" in scope or "endOffset" in scope:
        require(all(k in scope for k in ("startOffset","endOffset","startLine","endLine","tag")),
                "同场起止偏移及原文须成对提供")
        return len(window_events(path,scope,event))==1
    tag=scope.get("tag")
    end=scope.get("endLine")
    require(isinstance(tag,str) and tag.strip() and not any(c in tag for c in "\r\n")
            and (end is None or isinstance(end,str) and end.strip() and tag in end
                 and not any(c in end for c in "\r\n")),"需同场的实际日志标记")
    key=re.compile(rb"(?<![\w-])"+re.escape(tag.encode("utf-8"))+rb"(?![\w-])")
    with path.open("rb") as stream:
        if end is None:
            return sum(1 for line in stream if key.search(line) and event.encode("utf-8") in line)==1
        start=scope["startLine"]
        require(isinstance(start,str) and tag in start and start!=end
                and all(key.search(s.encode("utf-8")) for s in (start,end)),"需唯一的同场起止行")
        marks=[start.encode("utf-8"),end.encode("utf-8")]
        first=last=hits=0
        for n,line in enumerate(stream,1):
            raw=line.rstrip(b"\r\n")
            if raw==marks[0]:
                if first or last:
                    return False
                first=n
            if first and not last and event.encode("utf-8") in raw:
                hits+=1
            if raw==marks[1]:
                if last or not first:
                    return False
                last=n
        return 0<first<last and hits==1


def checked_link(portal, folder, bid, proof):
    """核对原始留存、上传尝试和后台详情回读。仅在本地比较，不请求日志平台。"""
    def when(value):
        instant = dt.datetime.fromisoformat(value)
        require(instant.utcoffset() is not None, "时间须包含时区")
        return instant

    record = proof["record"]
    url = record["url"]
    page,key = location(url)
    base = urlsplit(portal)
    require((base.scheme,base.hostname,base.port)==(page.scheme,page.hostname,page.port) and
            not base.query and not base.fragment and "@" not in base.netloc
            and url.rstrip("/")!=portal.rstrip("/") and record["resolvedUrl"]==url
            and record["restricted"] is True and type(record["matches"]) is int
            and record["matches"]==1 and record["issue"]==bid,
            "请核实本问题唯一的受限后台详情")
    require(plain(folder) and plain(folder/"manifest.json") and plain(folder/"upload.json"),
            "需要同一批次的本地留存及上传回执")
    manifest,upload = load(folder/"manifest.json"),load(folder/"upload.json")
    files = manifest["files"]
    name = record["name"]
    require(manifest["case"]==upload["case"]==proof["batch"] and
            record["projectVerified"] is True and record["deviceVerified"] is True and
            upload["count"]==len(files) and upload["bytes"]==sum(x["bytes"] for x in files.values())
            and name in files and batch(folder,active=True)==files==record["files"] and
            type(record["bytes"]) is int and record["bytes"]==files[name]["bytes"]>0,
            "核对批次、项目、设备、文件名、大小与留存摘要")
    if record["kind"]=="file":
        require(not page.query and key==name and
                unquote(page.path)==unquote(base.path).rstrip("/")+"/"+name,
                "文件必须来自获准的单一目录")
    else:
        require(record["kind"]=="record" and key==record["id"] and re.fullmatch(r"[\w-]{1,80}",key)
                and unquote(page.path).startswith(unquote(base.path).rstrip("/")+"/"),
                "链接未定位到后台回读的记录")
    require(when(proof["start"])<=when(record["eventAt"])<=when(proof["end"])<=when(manifest["captured"])
            <=when(upload["attempted_at"])<=when(record["uploadedAt"])<=when(upload["finished_at"]),
            "复现、留存、上传及后台时间不一致")
    event = proof["event"]
    require(isinstance(event,str) and event.strip() and event==record["event"] and
            not any(c in event for c in "\r\n"), "缺少匹配的特征事件")
    if "battle_key" in manifest or "battle" in proof:
        scope=proof["battle"]
        require(manifest.get("battle_key") and manifest["battle_key"]==scope.get("key")==record.get("battle_key")
                and type(record.get("directoryMatches")) is int and record["directoryMatches"]==1
                and battle_event(folder/name,event,scope),"无法确认唯一的同设备时段目录和同场事件")
    else:
        with (folder/name).open("rb") as stream:
            require(any(event.encode("utf-8") in line for line in stream), "原始日志缺少特征事件")
    return url


def checked_links(profile, proof):
    try:
        config = load(profile)
        portal = config["log_portal"]
        directory = config.get("log_directory",portal)
        require(urlsplit(directory)[:2]==urlsplit(portal)[:2], "请核实日志目录来源")
        return {bid:checked_link(directory if item["record"]["kind"]=="file" else portal,
                                 proof.parent/item["folder"],bid,item)
                for bid,item in load(proof).items()}
    except (ValueError,KeyError,TypeError,AttributeError,OSError,OverflowError):
        raise ValueError("LOG地址未核验，检查私有配置、留存批次、后台记录和两个时段") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["capture", "check", "compare"])
    parser.add_argument("--project", type=Path)
    parser.add_argument("--received", type=Path,help="已获准下载到本机的独立批次目录")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--battle-key",help="同场战局代号，供 capture 和 check 核实")
    a = parser.parse_args()
    if a.action=="compare":
        require(a.received and not a.project and not a.battle_key,"compare 仅使用 --received 和 --out 两个本地目录")
        result=compare_download(a.out,a.received,a.case)
    else:
        require(a.project and not a.received,"需提供工程路径")
        result=evidence(a.project,a.out,a.case,a.action,a.battle_key)
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
