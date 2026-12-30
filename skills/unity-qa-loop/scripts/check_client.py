"""只读核对 Unity 工作副本和指定客户端 Git 对象。输出是文件证据，不能证明运行版本。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from watch_build import load, require, svn


def digest(data, filename):
    if Path(filename).suffix.lower() in {".cs", ".lua", ".txt", ".json", ".xml"}:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def compare(project, repo, commit, filenames):
    require(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", commit), "请用该构建对应的完整 Git SHA")
    files = {}
    for filename in filenames:
        f = Path(filename)
        require(not f.is_absolute() and ".." not in f.parts and ":" not in filename
                and (project/f).resolve().is_relative_to(project), "仅支持项目内相对路径")
        key = f.as_posix()
        blob = subprocess.check_output(["git", "-C", repo, "show", commit+":"+key],
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
        files[key] = {"git":digest(blob,key), "local":digest((project/f).read_bytes(),key)}
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--profile", required=True, type=Path)
    ap.add_argument("--revision", required=True, type=int)
    ap.add_argument("--client", required=True)
    ap.add_argument("--repo", type=Path, help="包含目标 Git 对象的本地仓库或隔离裸库")
    ap.add_argument("--file", required=True, action="append")
    args = ap.parse_args()
    p = load(args.profile)
    project = Path(p["project"]).resolve()
    require(svn(project, "info", "--show-item", "relative-url") == p["svn_relative"], "SVN 分支不符")
    require(svn(project, "info", "--show-item", "revision") == str(args.revision), "SVN 版本不符")
    files = compare(project, args.repo or p["repos"]["client"], args.client, args.file)
    for name, hashes in files.items():
        f = project/name
        hashes["revision"] = svn(f, "info", "--show-item", "revision")
        hashes["path_ok"] = svn(f, "info", "--show-item", "relative-url") == p["svn_relative"]+"/"+name
        hashes["match"] = (hashes["path_ok"] and hashes["revision"] == str(args.revision)
                           and hashes["git"] == hashes["local"])
    print(json.dumps({"revision":args.revision, "client":args.client, "files":files}, ensure_ascii=False))
    if not all(item["match"] for item in files.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("无法读取当前 SVN 元数据或指定 Git 对象，请核对分支、仓库和文件")
    except ValueError as error:
        raise SystemExit(str(error))
