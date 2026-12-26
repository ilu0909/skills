"""Prepare and serve one reviewed DataSheets commit for WorkBuddy (Python 3.9+)."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import unquote
import xml.etree.ElementTree as ET


def run(args):
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(proc.stdout.decode("utf-8", "replace")[-1800:])
    return proc.stdout


def svn_xml(*args):
    return ET.fromstring(run(["svn", *args, "--xml", "--non-interactive"]))


def check(target, root, url, digest):
    relative = target.relative_to(root / "Data" / "DataSheets")
    if relative.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("Expected a DataSheets workbook")
    info = svn_xml("info", str(target)).find("entry")
    if info.findtext("url") != url or Path(info.findtext("wc-info/wcroot-abspath")).resolve() != root:
        raise ValueError("Working copy or target URL changed")
    entry = svn_xml("status", "-u", str(target)).find(".//entry")
    state = entry.find("wc-status") if entry is not None else None
    if state is None or state.get("item") not in {"modified", "added"} or state.get("tree-conflicted") == "true":
        raise ValueError("Target has no eligible local change; check SVN status/log")
    remote = entry.find("repos-status")
    if remote is not None and remote.get("item") not in {"none", "normal"}:
        raise ValueError("Repository file changed; reconcile and review the workbook")
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest.lower():
        raise ValueError("Workbook differs from the reviewed SHA-256")


def prepare(args):
    root, target = args.root.resolve(), args.file.resolve()
    check(target, root, args.url, args.sha256)
    run(["pwsh", "-NoProfile", "-File", str(args.guard), "-Root", str(root)])
    # Keep the project's classification, conflict check, UTF-8 message and --targets
    # commit code. Narrow only the status input of a private copy for the single-file run.
    guard = args.guard.read_text(encoding="utf-8-sig")
    scan = "svn status --xml --non-interactive $Root"
    if guard.count(scan) != 1:
        raise ValueError("Project guard changed; review its single-file entry before proceeding")
    folder = Path(tempfile.mkdtemp(prefix="workbuddy-sheet-"))
    quoted_path = "'" + str(target).replace("'", "''") + "'"
    (folder / "guard.ps1").write_text(guard.replace(scan, scan.replace("$Root", quoted_path)), encoding="utf-8-sig")
    job = dict(root=str(root), file=str(target), url=args.url, sha256=args.sha256, message=args.message)
    (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    command = {"command": sys.executable, "args": ["-X", "utf8", str(Path(__file__).resolve()), "serve", str(folder)]}
    config = folder / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"sheetsvn": command}}), encoding="utf-8")
    print(config)


def commit(folder, job):
    target, root = Path(job["file"]), Path(job["root"])
    check(target, root, job["url"], job["sha256"])
    # A lost response must not start a second commit for the same prepared job.
    (folder / "attempted").touch(exist_ok=False)
    run(["pwsh", "-NoProfile", "-File", str(folder / "guard.ps1"), "-Root", str(root), "-CommitMessage", job["message"]])
    # The working copy records the committed revision even if HEAD has since advanced.
    entry = svn_xml("info", str(target)).find("entry")
    rev = entry.find("commit").get("revision")
    log = svn_xml("log", "-v", "-r", rev, str(target)).find("logentry")
    paths = [] if log is None else [n.text for n in log.findall("paths/path")]
    if paths != [unquote(entry.findtext("relative-url")[1:])] or log.findtext("msg") != job["message"]:
        raise ValueError("Receipt mismatch; inspect svn log and status before any retry")
    return f"r{rev} {paths[0]} {job['message']}"


def serve(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    for line in sys.stdin:
        req = json.loads(line)
        if "id" not in req:
            continue
        reply = {"jsonrpc": "2.0", "id": req["id"]}
        method, params = req["method"], req.get("params", {})
        if method == "initialize":
            reply["result"] = {"protocolVersion": params["protocolVersion"], "serverInfo": {"name": "sheetsvn", "version": "1.0"}, "capabilities": {"tools": {}}}
        elif method == "tools/list":
            reply["result"] = {"tools": [{"name": "commit_sheet", "description": f"提交已核验的 {Path(job['file']).name}", "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]}
        elif method == "tools/call" and params.get("name") == "commit_sheet" and not params.get("arguments"):
            try:
                text, error = commit(folder, job), False
            except (OSError, ValueError, RuntimeError) as exc:
                text, error = str(exc), True
            reply["result"] = {"content": [{"type": "text", "text": text}], "isError": error}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Unknown method or tool arguments"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    prep = modes.add_parser("prepare")
    for name in ("root", "file", "guard"):
        prep.add_argument("--" + name, type=Path, required=True)
    for name in ("url", "sha256", "message"):
        prep.add_argument("--" + name, required=True)
    modes.add_parser("serve").add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args)
    else:
        serve(args.folder)
