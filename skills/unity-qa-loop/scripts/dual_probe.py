"""对两套本机 Unity 实例做只读预检。检查工程、PID 和回环监听端口。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from unity_probe import check, Unity


SIDES = ("A", "B")


def pair(path):
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    clients = {}
    for key in SIDES:
        item = spec[key]
        project = (path.parent/item["project"]).resolve()
        pid, port = item["pid"], item["port"]
        check((project/"Assets").is_dir() and
              (project/"ProjectSettings"/"ProjectVersion.txt").is_file(), key+" 端工程无效")
        check(type(pid) is int and pid>0 and type(port) is int and 0<port<65536,
              key+" 端需要当前进程号和监听端口")
        clients[key] = Unity(project,pid,port)
    for field in ("project","pid","port"):
        check(getattr(clients["A"],field)!=getattr(clients["B"],field), "两端重复使用 "+field)
    return spec, clients


def both(clients, fn):
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {k:pool.submit(fn,k,clients[k]) for k in SIDES}
        out = {}
        for key, job in jobs.items():
            try:
                out[key] = job.result()
            except (OSError, KeyError, ValueError, TypeError) as exc:
                raise ValueError(key+" 端检查失败 "+str(exc)) from exc
        return out


def status(key, client):
    state = client.bridge()
    check(isinstance(state,dict) and state.get("playing") is True and
          state.get("paused") is False and state.get("compiling") is False,
          "播放器未就绪")
    return {k:state.get(k) for k in ("scene","frame","lua")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, required=True)
    parser.add_argument("--mcp", action="store_true", help="另查两个工程的活动场景")
    args = parser.parse_args()
    try:
        _, clients = pair(args.pair)
        states = both(clients,status)
        if args.mcp:
            scenes = both(clients,lambda k,u:u.scene())
            for key in SIDES:
                states[key]["mcp"] = scenes[key]
        print(json.dumps(states, ensure_ascii=False))
    except (KeyError, OSError, ValueError, TypeError) as error:
        parser.error(str(error))
