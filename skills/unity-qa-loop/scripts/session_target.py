"""按本轮指令和登录界面确定验收服，不覆盖个人配置或构建参数。"""
import argparse
import hashlib
import json
from pathlib import Path
import re

from watch_build import load, require


def number(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", str(value)))


def key_for(zone, ident):
    if not number(ident):
        return None
    return hashlib.sha256((str(zone)+"/"+str(ident)).encode()).hexdigest()[:20]


def unique(servers, value):
    value = str(value or "").strip()
    require(value, "缺少服务器编号或名称")
    numeric = value.isascii() and value.isdecimal()
    rows = [r for r in servers if (str(r["id"]) == value if numeric else
            value in (r["name"].strip(), re.sub(r"^\d+\s+", "", r["name"].strip())))]
    require(len(rows) == 1, "客户端没有唯一匹配的测试服，按最新完整名称或服号重查")
    r = rows[0]
    zone = str(r["id"])
    require(re.fullmatch(r"[1-9][0-9]*", zone) and
            sum(str(a["id"]) == zone for a in servers) == 1, "列表服号异常或重复")
    require(r.get("test") is True, "该条目未核实为测试环境")
    return zone


def target(servers, current, previous=None, requested=None, follow=False, branch_zone=None):
    require(sum((requested is not None, follow, branch_zone is not None)) <= 1, "本次只选一种来源")
    current = str(current) if current is not None else None
    if requested is not None:
        zone, source = unique(servers, requested), "specified"
    elif follow:
        zone, source = unique(servers, current), "manual"
    elif branch_zone is not None:
        zone, source = unique(servers, branch_zone), "branch"
    elif previous and previous["phase"] in ("saved", "pending"):
        zone, source = unique(servers, previous["zone"]), previous["source"]
        require(current == zone, "切换尚未核验。若使用者另选了服，按最新选择重新绑定")
    elif previous and current == str(previous["zone"]):
        zone, source = unique(servers, current), previous["source"]
    else:
        zone, source = unique(servers, current), "manual" if previous else "current"
    return dict(zone=zone, source=source, action="keep" if current == zone else "select")


def confirm(state, actual_zone, verified_user):
    require(str(actual_zone) == state["zone"], "实际登录服与本轮目标不同，暂停操作")
    require(verified_user is True, "尚未核对该服的测试角色")
    return dict(state, phase="verified")


def started_ticks(value):
    require(isinstance(value,str) and re.fullmatch(r"[1-9][0-9]{0,18}",value),
            "缺少有效的 Unity 启动时间，按原实例兼容流程核对或重新绑定")
    return value


def write_state(path, data):
    if data.get("phase")=="verified":
        started_ticks(data.get("startedTicks"))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".new")
    with tmp.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    tmp.replace(path)


def options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--target", help="这次明确指定的服号或完整名称")
    group.add_argument("--follow", action="store_true", help="使用者已手动选择并保存")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--servers", required=True, type=Path, help="本机当次读取的 id、name、test 数组")
    parser.add_argument("--current", required=True)
    options(parser)
    a = parser.parse_args()
    result = target(load(a.servers), a.current, requested=a.target, follow=a.follow)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, TypeError) as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
