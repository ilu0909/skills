"""本机 Unity 实例只读预检。默认检查双端，也可按工程逐端核实启动和关闭条件。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from unity_probe import check, Unity


SIDES = ("A", "B")


def pair(path, spec=None, sides=SIDES):
    if spec is None:
        spec = json.loads(path.read_text(encoding="utf-8-sig"))
    clients = {}
    for key in sides:
        check(len(key)==1 and key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" and key not in clients, "需要唯一端别")
        item = spec[key]
        project = (path.parent/item["project"]).resolve()
        pid, port = item["pid"], item["port"]
        check((project/"Assets").is_dir() and
              (project/"ProjectSettings"/"ProjectVersion.txt").is_file(), key+" 端工程无效")
        check(type(pid) is int and pid>0 and type(port) is int and 0<port<65536,
              key+" 端需要当前进程号和监听端口")
        clients[key] = Unity(project,pid,port)
    for field in ("project","pid","port"):
        check(len({getattr(u,field) for u in clients.values()})==len(clients), "多端重复使用 "+field)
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


def serial(clients, closing=None):
    """逐端查两种接口。退出前额外检查目标端全部已加载场景，不发送窗口事件。"""
    check(clients and (not closing or closing in clients), "缺少本轮目标实例")
    result = {}
    for key in sorted(clients,key=lambda k:k==closing):
        u = clients[key]
        state = u.bridge()
        scene = u.scene()
        check(state.get("port")==u.port and state.get("compiling") is False
              and state.get("paused") is False and type(state.get("playing")) is bool
              and not state.get("bootError") and not state.get("tickError")
              and scene.get("isLoaded") is True and state.get("scene") and scene["name"]==state["scene"]
              and u.bridge("cs",path="UnityEditor.EditorApplication.isUpdating") is False,
              key+" 端端口、编译、导入或场景未就绪")
        if key==closing:
            check(not state["playing"] and scene.get("isDirty") is False and
                  u.bridge("cs",path="UnityEditor.EditorApplication.isPlayingOrWillChangePlaymode") is False,
                  key+" 端请先核对 Play 与未保存的修改")
            manager = "UnityEngine.SceneManagement.SceneManager."
            count = u.bridge("cs",path=manager+"sceneCount")
            check(type(count) is int and 0<count<=256, key+" 端场景列表不明")
            paths = [f"{manager}GetSceneAt({i}).{field}" for i in range(count) for field in ("isLoaded","isDirty")]
            rows = u.bridge("batch",ops=[dict(op="cs",args=dict(path=p)) for p in paths])
            check(len(rows)==len(paths) and all(r.get("ok") is True and r.get("data") is (i%2==0)
                  for i,r in enumerate(rows)), key+" 端有场景未加载、未保存或检查不全")
            check(u.bridge("cs",path=manager+"sceneCount")==count, key+" 端场景数量已变化")
        again = u.bridge()
        check(all(again.get(k)==state.get(k) for k in ("domain","port","playing","compiling","paused","scene"))
              and not again.get("bootError") and not again.get("tickError"), key+" 端状态已改变")
        result[key] = dict(scene=state["scene"],playing=state["playing"],checked_for_close=key==closing)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, required=True)
    parser.add_argument("--mcp", action="store_true", help="另查两个工程的活动场景")
    parser.add_argument("--serial",nargs="+",help="按顺序预检已启动的端，如 A B C，不启动或关闭工程")
    parser.add_argument("--before-close",help="同时检查指定端已停 Play 且无脏场景，需与 --serial 同用")
    args = parser.parse_args()
    try:
        if args.before_close and not args.serial:
            parser.error("关闭前须用 --serial 指定所有在用端")
        _, clients = pair(args.pair,sides=args.serial or SIDES)
        if args.serial:
            print(json.dumps(serial(clients,args.before_close),ensure_ascii=False))
            raise SystemExit(0)
        states = both(clients,status)
        if args.mcp:
            scenes = both(clients,lambda k,u:u.scene())
            for key in SIDES:
                states[key]["mcp"] = scenes[key]
        print(json.dumps(states, ensure_ascii=False))
    except (KeyError, OSError, ValueError, TypeError) as error:
        parser.error(str(error))
