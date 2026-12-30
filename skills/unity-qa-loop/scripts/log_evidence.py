"""在工程外留存上一轮客户端日志，校验下一次登录可上传的备份。全程离线。"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shutil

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
