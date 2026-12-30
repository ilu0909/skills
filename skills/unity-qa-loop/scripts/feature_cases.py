"""按功能清单安排测试，核对本轮实测记录。只读输入，不执行清单中的操作。"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path

from watch_build import load, require


def text(s):
    return isinstance(s,str) and bool(s.strip())


def instant(value):
    t = dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    require(t.tzinfo is not None,"时间须包含时区")
    return t


def pure_lua(root, case):
    # 每例加载受信工作副本的独立 Lua 模块。清单仅选择方法和数据，不拼接执行字符串。
    from lupa import lua51, lua54
    source = (root/case["module"]).resolve()
    require(source.is_relative_to(root) and source.suffix==".lua" and source.is_file(),"模块不在本轮目录")
    raw = source.read_bytes()
    version = case.get("lua","5.1")
    require(version in ("5.1","5.4") and text(case["method"]),"需要 Lua 版本和导出方法")
    require(set(case["expect"])=={"return"} and isinstance(case.get("args",[]),list),
            "纯逻辑回放需要参数数组和 return 预期")
    lib = lua51 if version=="5.1" else lua54
    vm = lib.LuaRuntime(unpack_returned_tuples=True,register_eval=False,register_builtins=False,
                       max_memory=16*1024*1024)
    invoke = vm.eval("""
    function(source, method, ...)
        local env={math=math,string=string,table=table,type=type,pairs=pairs,ipairs=ipairs,
                   select=select,tonumber=tonumber,tostring=tostring,assert=assert,error=error}
        local loader
        if setfenv then loader=setfenv(assert(loadstring(source)),env)
        else loader=assert(load(source,'case','t',env)) end
        debug.sethook(function() error('step limit') end,'',500000)
        local module=loader()
        assert(type(module)=='table' and type(module[method])=='function','missing exported method')
        return module[method](...)
    end
    """)
    args = [vm.table_from(x,recursive=True) if isinstance(x,(list,dict)) else x for x in case.get("args",[])]
    result = invoke(raw.decode("utf-8-sig"),case["method"],*args)
    json.dumps(result,allow_nan=False)
    return {"return":result},hashlib.sha256(raw).hexdigest()


def replay(spec, rows, root):
    require(root and root.is_dir(),"请指定已核对版本的本地源码目录")
    results = {}
    for row in rows:
        if row["mode"]!="virtual":
            continue
        info = dict(mode="virtual",phase="virtual",version=spec["version"],
                    at=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
        try:
            actual,digest = pure_lua(root.resolve(),row)
            info.update(actual=actual,evidence=row["module"]+"@"+digest)
        except Exception as exc:
            info["blocked"] = type(exc).__name__+" "+str(exc).split("\n")[0][:160]
        results[row["id"]] = info
    require(results,"本清单没有虚拟用例，不自动运行其他功能")
    return dict(feature=spec["feature"],round=spec["round"],version=spec["version"],results=results)


def plan(spec, archive=None):
    for field in ("feature","round","version"):
        require(text(spec.get(field)), "缺少本轮 "+field)
    if spec.get("notBefore"):
        instant(spec["notBefore"])
    require(isinstance(spec.get("cases"),list) and spec["cases"],"请按本次功能提供用例")
    ids,old = set(),set()
    for row in spec["cases"]:
        key = row.get("id")
        require(text(key) and key not in ids,"用例编号缺失或重复")
        ids.add(key)
        require(row.get("mode") in ("single","multi","server","config","virtual"),"请明确执行方式 "+key)
        require(text(row.get("steps")) and isinstance(row.get("expect"),dict) and row["expect"],
                "缺少操作或预期 "+key)
        if row["mode"]=="multi":
            sides = row.get("sides")
            require(isinstance(sides,list) and len(sides)>=2 and all(text(k) for k in sides)
                    and len(set(sides))==len(sides),"多端用例需要不同的端别 "+key)
        if "old" in row:
            require(text(row["old"]),"旧编号无效 "+key)
            old.add(row["old"])
    if archive is not None or old or spec.get("sourceId"):
        require(archive and text(spec.get("sourceId")) and spec["sourceId"]==archive.get("sourceId"),
                "请核对同功能旧表和本轮清单")
        original = [x["编号"] for x in archive["cases"]]
        require(len(original)==len(set(original)) and old==set(original),
                "旧问题需全部关联到本轮用例，请核实缺失或多出的旧编号")
    return sorted(spec["cases"],key=lambda row:"old" not in row)


def snapshot(row, evidence, root):
    # 从当前轮留存的 JSON 原文取值。文本控件必须在本次完整采样中唯一。
    values = {}
    for field,probe in row["read"].items():
        ref = evidence[probe["side"]] if row["mode"]=="multi" else evidence
        path = (root/ref).resolve()
        require(path.is_relative_to(root) and path.suffix.lower()==".json","回执必须在本轮记录目录内")
        value = load(path)
        if "control" in probe:
            require(value.get("limit_reached") is False,"控件采样不完整")
            hits = [r["text"] for r in value["matches"] if r["path"]==probe["control"]]
            require(len(hits)==1 and "***" not in hits[0] and len(hits[0])<100,"控件不唯一或文本被截断")
            value = hits[0]
        else:
            require(isinstance(probe["path"],list) and probe["path"],"缺少回执字段路径")
            for k in probe["path"]:
                value = value[k]
        values[field] = value
    return values


def review(spec, rows, report, root=None):
    require(all(report.get(k)==spec[k] for k in ("feature","round","version")),"功能、轮次或版本不符")
    results = report["results"]
    require(isinstance(results,dict) and set(results)<={r["id"] for r in rows},"存在本轮清单外的记录")
    groups = {k:[] for k in ("通过","差异","阻塞","未测","仅准备","虚拟通过","虚拟差异")}
    differences = {}
    for row in rows:
        key = row["id"]
        item = results.get(key)
        if item is None:
            groups["未测"].append(key)
            continue
        if item.get("phase")=="preparation":
            groups["仅准备"].append(key)
            continue
        if text(item.get("blocked")):
            groups["阻塞"].append(key)
            continue
        require(item.get("mode")==row["mode"] and item.get("version")==spec["version"],
                "执行方式或实测版本不符 "+key)
        virtual = row["mode"]=="virtual"
        require(item.get("phase")==("virtual" if virtual else "acceptance"),"证据阶段不符 "+key)
        when = instant(item["at"])
        if spec.get("notBefore") and when<instant(spec["notBefore"]):
            groups["仅准备"].append(key)
            continue
        if not virtual and spec.get("deployment") and item.get("deployment")!=spec["deployment"]:
            groups["阻塞"].append(key)
            continue
        evidence = item.get("evidence")
        actual = item.get("actual")
        if row["mode"]=="multi":
            ready = isinstance(evidence,dict) and all(text(evidence.get(s)) for s in row["sides"])
        else:
            ready = text(evidence)
        if ready and not virtual and "read" in row:
            try:
                actual = snapshot(row,evidence,root)
            except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):
                ready = False
        if not ready or not isinstance(actual,dict) or not set(row["expect"])<=set(actual):
            groups["阻塞"].append(key)
            continue
        mismatch = [k for k,v in row["expect"].items() if
                    json.dumps(v,sort_keys=True)!=json.dumps(actual[k],sort_keys=True)]
        if mismatch:
            differences[key] = mismatch
        groups[("虚拟" if virtual else "")+("差异" if mismatch else "通过")].append(key)
    return dict(groups=groups,differences=differences,all_verified=len(groups["通过"])==len(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("plan","review","replay"))
    p.add_argument("--cases",type=Path,required=True)
    p.add_argument("--archive",type=Path)
    p.add_argument("--observations",type=Path)
    p.add_argument("--root",type=Path,help="仅供 replay 使用的本轮受信 Lua 源码目录")
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    try:
        spec = load(a.cases)
        rows = plan(spec,load(a.archive) if a.archive else None)
        data = dict(feature=spec["feature"],round=spec["round"],version=spec["version"])
        if a.action=="plan":
            data.update(spec,cases=rows)
        elif a.action=="replay":
            data.update(replay(spec,rows,a.root))
            data.update(review(spec,rows,data))
        else:
            require(a.observations,"需要本轮实测记录")
            data.update(review(spec,rows,load(a.observations),a.observations.resolve().parent))
        require(a.out.suffix.lower()==".json" and not a.out.exists(),"指定本轮独立的 JSON 输出路径")
        with a.out.open("x",encoding="utf-8") as fp:
            json.dump(data,fp,ensure_ascii=False,indent=2,allow_nan=False)
        print(json.dumps(data.get("groups",{"cases":len(rows)}),ensure_ascii=False))
        if a.action=="replay":
            return 2 if data["groups"]["阻塞"] else int(bool(data["groups"]["虚拟差异"] or data["groups"]["仅准备"]))
        if a.action=="review" and not data["all_verified"]:
            return 2 if any(data["groups"][s] for s in ("阻塞","未测","仅准备")) else 1
        return 0
    except (OSError,KeyError,TypeError,ValueError,AttributeError) as exc:
        p.error(str(exc))


if __name__=="__main__":
    raise SystemExit(main())
