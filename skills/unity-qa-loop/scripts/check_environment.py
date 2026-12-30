"""离线检查所选 Python、命令和 Unity 工程接入文件。不会安装、登录或发起构建。"""
import argparse
from importlib import import_module
import json
from pathlib import Path
import shutil
import sys

from watch_build import load, verify_profile


def inspect(project=None, profile=None):
    report = {}
    def add(item, present, hint):
        report[item] = {"state":"OK" if present else "MISSING", "detail":hint}

    add("python",sys.version_info >= (3,10),sys.version.split()[0])
    for exe in ("git","svn","dws","node","npm","uv","uvx","rg","powershell.exe","netstat"):
        add(exe, bool(shutil.which(exe)), "PATH")
    for name in ("openpyxl","lupa.lua51","lupa.lua54"):
        try:
            module = import_module(name)
            info = (module.__version__ if name=="openpyxl"
                    else module.LuaRuntime().eval("_VERSION"))
            add(name,True,info)
        except (ImportError,OSError,AttributeError,RuntimeError):
            add(name,False,"检查本解释器的 requirements.txt 依赖")
    if profile:
        cfg = load(profile)
        verify_profile(cfg)
        add("profile",True,"分支、服号和打版参数格式")
        project = Path(cfg["project"])
        for k,folder in cfg["repos"].items():
            add("repo."+k,(Path(folder)/".git").exists(),"仅检查工作副本")
        section = cfg.get("assignment",{})
        add("assignment",all(section.get(k) for k in ("source_url","tab","feature")),
            "仅检查分工配置项")
    if project:
        version = project/"ProjectSettings"/"ProjectVersion.txt"
        editor = next((s.partition(":")[2].strip() for s in
                       (version.read_text(encoding="utf-8-sig").splitlines() if version.is_file() else [])
                       if s.startswith("m_EditorVersion:")), "")
        add("unity",bool(editor),editor or "检查 Unity 工程根目录")
        manifest = project/"Packages"/"manifest.json"
        packages = load(manifest).get("dependencies",{}) if manifest.is_file() else {}
        source = packages.get("com.coplaydev.unity-mcp","")
        present = bool(source)
        if source.startswith("file:"):
            present = (manifest.parent/source[5:]/"package.json").is_file()
        add("unity-mcp",present,"检查项目包声明及本地包，需另验握手")
        bridge = project/"Assets"/"Editor"/"AIBridge"
        files = ["AIBridgeJson.cs","AIBridgeOps.cs","AIBridgeServer.cs"]
        missing = [name for name in files if not (bridge/name).is_file()]
        add("AIBridge",not missing,",".join(missing) or "组件存在，需另验监听")
    for name in ("Jira / DWS 登录与读写权限","Git / SVN 认证","Jenkins 读取与构建权限","Unity 实例与桥接"):
        report[name] = {"state":"NOT_CHECKED","detail":"按 README 分步联验"}
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    opts = ap.add_mutually_exclusive_group()
    opts.add_argument("--project",type=Path)
    opts.add_argument("--profile",type=Path)
    ap.add_argument("--strict",action="store_true",help="本地检查含可选项，缺任一项返回 1")
    a = ap.parse_args()
    result = inspect(a.project,a.profile)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if a.strict and any(v["state"]=="MISSING" for v in result.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError,KeyError,ValueError,TypeError,AttributeError) as exc:
        raise SystemExit(type(exc).__name__+"，核对配置与工程文件")
