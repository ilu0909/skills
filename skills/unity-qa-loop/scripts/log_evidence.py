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
        digest = hashlib.sha256()
        with f.open("rb") as src:
            for data in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(data)
        after = f.stat()
        require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                "仍有日志写入，等写入结束再留存")
        result[f.name] = dict(bytes=before.st_size, sha256=digest.hexdigest())
    require(sum(f["bytes"] for f in result.values()) > 0, "没有有效日志，不能凭按钮认定上传成功")
    return result


def evidence(project, out, case, action):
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
        with manifest.open("x", encoding="utf-8") as dest:
            json.dump(data, dest, ensure_ascii=False, indent=2)
        state = "captured"
    else:
        require(action == "check" and manifest.is_file() and plain(manifest), "需要本次留存清单")
        data = load(manifest)
        require(data["case"] == case and data["project"] == str(project), "批号或工程不符")
        files = data["files"]
        require(batch(root/"backup") == files == batch(out, active=True),
                "备份与留存内容不一致，先查重启次数、文件变化和其他端日志")
        state = "matched_not_uploaded"
    return dict(case=case, phase=state, count=len(files),
                bytes=sum(row["bytes"] for row in files.values()))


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
    parser.add_argument("action", choices=["capture", "check"])
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case", required=True)
    a = parser.parse_args()
    print(json.dumps(evidence(a.project, a.out, a.case, a.action), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
