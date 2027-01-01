"""Git/SVN → Jenkins. 输出候选构建，不更新工程、不写 BUG 表。"""
import argparse
import base64
import datetime as dt
import hashlib
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse as url
import urllib.request as http
import xml.etree.ElementTree as ET


def require(ok, why):
    if not ok:
        raise ValueError(why)


def load(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def stamp():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class SvnAuthenticationError(ValueError):
    # 只留原因和错误码，不记录含仓库地址、用户名的诊断原文。
    def __init__(self, codes):
        self.codes = codes
        super().__init__("SVN 身份验证失败，停止自动重试，保留工作副本和待复测状态 "+" ".join(codes))


def check_svn_auth(raw):
    if not raw:
        return
    message = raw if isinstance(raw,str) else raw.decode("utf-8","replace")
    codes = list(dict.fromkeys(re.findall(r"\bE\d{6}\b",message)))
    # E170013 也可能仅表示连接失败，不能单凭外层错误判定账号失效。
    pattern = r"\bauthentication\s+failed\b|身份验证失败|身份认证失败|认证失败|身份验证未通过"
    if ("E215004" in codes or re.search(pattern,message,re.I)
            or isinstance(raw,bytes) and re.search(pattern,raw.decode("gbk","replace"),re.I)):
        raise SvnAuthenticationError(codes) from None


def run(*args, cwd=None, timeout=35, objects=None):
    env = {k:v for k,v in os.environ.items() if not k.startswith("UNITY_QA_")}
    for name in ("GIT_DIR","GIT_COMMON_DIR","GIT_WORK_TREE","GIT_INDEX_FILE","GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES","GIT_SHALLOW_FILE"):
        env.pop(name,None)
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1")
    if objects:
        env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(objects)
    is_svn = args[0]=="svn"
    try:
        output = subprocess.check_output(args, cwd=cwd, stdin=subprocess.DEVNULL,
                                         stderr=subprocess.PIPE if is_svn else subprocess.DEVNULL,
                                         timeout=timeout,env=env).decode("utf-8-sig")
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
        if is_svn:
            check_svn_auth(exc.stderr)
        raise
    # Git 原始路径末尾可能有空格，无标题提交的最后一个字段也要保留。
    return output.rstrip("\r\n") if args[0]=="git" else output.strip()


def verify_profile(p):
    branch = p["branch"]
    require(re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", branch) and ".." not in branch, "分支名无效")
    require(p["repos"] and "svn" not in p["repos"] and
            all(re.fullmatch(r"[\w-]+", k) for k in p["repos"]), "Git 仓库名无效")
    require(p["svn_relative"].endswith("/"+branch), "SVN 与分支不符")
    job = url.urlsplit(p["jenkins"])
    require(job.scheme in ("http", "https") and job.hostname and not job.username
            and not job.password and not job.query and not job.fragment and
            re.fullmatch(r"(?:/job/[^/]+)+/", job.path), "须提供完整的测试 job 根地址")
    require(p["params"] == {"BranchExt": f'{branch}({p["zone"]})',
                            "BuildAppExt": "不打包"}, "只支持指定测试分支和服的不打包流程")
    require(re.fullmatch(r"\d+", str(p["zone"])), "测试服编号无效")


def svn(project, *args):
    return run("svn", *args, "--non-interactive", project)


def heads(p, before=None, unavailable=None):
    verify_profile(p)
    h = {}
    def read(key):
        if key=="svn":
            project = p["project"]
            require(svn(project, "info", "--show-item", "relative-url") == p["svn_relative"],
                    "SVN 工作副本分支不同")
            return int(svn(project, "info", "-r", "HEAD", "--show-item", "last-changed-revision"))
        repo = p["repos"][key]
        ref = "refs/heads/"+p["branch"]
        sha, actual = run("git", "ls-remote", "--exit-code", "origin", ref, cwd=repo).split()
        require(actual == ref and re.fullmatch("[0-9a-f]{40,64}", sha), "远端分支异常")
        return sha
    for key in (*p["repos"],"svn"):
        try:
            h[key] = read(key)
        except (subprocess.TimeoutExpired,TimeoutError):
            if unavailable is None or not before or key not in before:
                raise
            unavailable[key] = "head"
            h[key] = before[key]
    return h


def automated(p, author, title):
    return (author.partition("@")[0].lower() in {x.lower() for x in p["automation_authors"]}
            or any(s and title.strip().lower().startswith(s.lower()) for s in p["automation_prefixes"]))


class MissingHistory(ValueError):
    pass


def rewritten_inputs(git, old, new, human, proof):
    # 按树对象的文件模式、对象 ID 和路径比，保留空白、二进制及删除差异，不下载文件内容。
    flags = ("--raw", "--no-abbrev", "--no-renames", "--no-ext-diff", "--no-textconv",
             "--no-color", "--ignore-submodules=none")
    def target(line):
        meta, path = line.split("\t",1)
        _, mode, _, oid, _ = meta.split()
        return path, (mode,oid)

    net = dict(target(line) for line in git("diff",*flags,old,new,"--").splitlines())
    require(net, "树有变化但未读到文件差异")
    proof["files"] = len(net)
    lines = git("log","--left-right","--format=%m%H","--diff-merges=first-parent","--no-notes",
                "--no-show-signature",*flags,old+"..."+new,"--")
    previous, right = set(), []
    side, sha = None, None
    for line in lines.splitlines():
        if not line:
            continue
        if line[0] in "<>":
            side, sha = line[0], line[1:]
        elif line.startswith(":"):
            require(side, "文件差异缺少所属提交")
            path, result = target(line)
            if path in net:
                if side=="<":
                    previous.add(line)
                else:
                    right.append((sha,line,path,result))
    # 只重放旧改动的提交不算新增。旧侧单方面消失的内容不能据新侧提交推断打版。
    represented, inputs = set(), set()
    for sha,line,path,result in right:
        if line not in previous:
            if result==net[path]:
                represented.add(path)
            if sha in human:
                inputs.add(sha)
    proof["unexplained"] = len(net)-len(represented)
    require(not proof["unexplained"], "重排后存在无法归属新提交的文件差异，核实是否撤回旧改动")
    return [sha for sha in human if sha in inputs]


def git_history(p, git, old, new, proof):
    shallow = git("rev-parse","--is-shallow-repository")=="true"
    try:
        bases = git("merge-base","--all",old,new).splitlines()
    except subprocess.CalledProcessError as e:
        if e.returncode!=1:
            raise
        if shallow:
            raise MissingHistory("浅库缺共同祖先") from None
        raise ValueError("新旧提交没有共同祖先") from None
    proof["bases"] = bases
    require(len(bases)==1, "无法唯一确认共同祖先")
    base = bases[0]
    left, right = [], {}
    lines = git("log","--left-right","--format=%m%H%x09%an%x09%s","--no-notes",
                "--no-show-signature","--no-color",old+"..."+new,"--")
    for line in lines.splitlines():
        ref,author,title = line.split("\t",2)
        require(ref[0] in "<>", "无法确认提交方向")
        if ref[0]=="<":
            left.append(ref[1:])
        else:
            right[ref[1:]] = not automated(p,author,title)
    proof.update(left=len(left),right=len(right))
    if shallow:
        path = Path(git("rev-parse","--path-format=absolute","--git-path","shallow"))
        if set(path.read_text(encoding="ascii").splitlines()).intersection(set(left)|set(right)):
            raise MissingHistory("提交区间跨越浅库边界")
    old_tree,new_tree = git("log","--no-walk=unsorted","--format=%T","--no-notes",
                            "--no-show-signature",old,new,"--").splitlines()
    proof.update(oldTree=old_tree,newTree=new_tree)
    require(new!=base and right, "远端已回退到旧提交")
    human = [sha for sha in right if right[sha]]
    if base==old:
        proof["kind"] = "fast-forward"
        return human
    require(left, "非快进历史缺失旧侧提交")
    if old_tree==new_tree:
        proof.update(kind="same-tree",files=0)
        return []
    proof["kind"] = "rewrite"
    return rewritten_inputs(git,old,new,human,proof)


def git_inputs(p, key, old, new, folder, report=None):
    repo = p["repos"][key]
    proof = dict(repo=key,old=old,new=new,depth=0)

    def local(*args):
        return run("git",*args,cwd=repo)

    def compare():
        try:
            return git_history(p,local,old,new,proof)
        except (subprocess.CalledProcessError,MissingHistory):
            pass
        # 仅读开发者仓库。完整库可提供已从远端移走的旧对象，浅库不能借用其截断历史。
        require(folder is not None, "缺少隔离历史目录")
        cache = Path(folder)/(key+".git")
        remote = local("remote","get-url","origin")
        require(not remote.startswith("-") and not
                (remote.startswith(("https:", "http:")) and "@" in url.urlsplit(remote).netloc),
                "请使用凭据管理器配置仓库")
        require(cache.resolve()==Path(folder).resolve()/cache.name and cache.resolve()!=Path(repo).resolve(),
                "历史缓存须在本轮目录内且与开发者仓库分离")
        if not cache.exists():
            run("git","init","--bare","--object-format="+("sha256" if len(new)==64 else "sha1"),str(cache))
        objects = None
        if local("rev-parse","--is-shallow-repository")=="false":
            path = Path(local("rev-parse","--path-format=absolute","--git-path","objects"))
            if not any((path/"pack").glob("*.promisor")):
                objects = path

        def cached(*args):
            return run("git",*args,cwd=cache,objects=objects,timeout=120 if args[0]=="fetch" else 35)

        require(cached("rev-parse","--is-bare-repository")=="true", "请使用独立裸库")
        for depth in (256,1024):
            proof["depth"] = depth
            fetch = ("fetch","--depth="+str(depth),"--filter=blob:none","--no-tags",remote)
            cached(*fetch,"refs/heads/"+p["branch"])
            require(cached("rev-parse","FETCH_HEAD")==new, "拉取期间远端提交改变，请重新观察")
            try:
                return git_history(p,cached,old,new,proof)
            except (subprocess.CalledProcessError,MissingHistory):
                # 旧提交可能已经不在新分支的可达范围内，单独补旧侧历史。
                try:
                    cached(*fetch,old)
                    return git_history(p,cached,old,new,proof)
                except (subprocess.CalledProcessError,MissingHistory):
                    continue
        raise MissingHistory("限定深度内无法核实完整的提交区间")

    try:
        require(all(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})",s) for s in (old,new))
                and len(old)==len(new) and old!=new, "请核对新旧 Git 提交")
        ids = compare()
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        why = str(e) if isinstance(e,ValueError) else "Git 历史或文件树未能完整读取"
        if report:
            report(dict(proof,decision="review",reason=why))
        if isinstance(e,(OSError,subprocess.SubprocessError)):
            raise
        raise ValueError(f"{key} {why}，保留原水位") from None
    if report:
        report(dict(proof,decision="changed" if ids else "skip",inputs=ids))
    return ids


def changes(p, before, now, folder, report=None):
    require(before.keys() == now.keys() and before["svn"] <= now["svn"], "来源变更或修订回退")
    result = {}
    for key in p["repos"]:
        if before[key] != now[key]:
            ids = git_inputs(p, key, before[key], now[key], folder, report)
            if ids:
                result[key] = ids
    if now["svn"] != before["svn"]:
        xml = svn(p["project"], "log", "--xml", "-r", f'{before["svn"]+1}:{now["svn"]}')
        entries = ET.fromstring(xml).findall("logentry")
        require(entries and max(int(e.get("revision")) for e in entries) == now["svn"],
                "分支日志不完整，保留原水位")
        ids = [int(e.get("revision")) for e in entries if not automated(
            p, e.findtext("author") or "", e.findtext("msg") or "")]
        if ids:
            result["svn"] = ids
    return result


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Jenkins:
    def __init__(self, p):
        self.p, self.job = p, p["jenkins"]
        self.root = self.job.split("/job/")[0]
        self.op = http.build_opener(http.ProxyHandler({}), NoRedirect(), http.HTTPCookieProcessor(CookieJar()))

        user = os.getenv("UNITY_QA_JENKINS_USER")
        key = os.getenv("UNITY_QA_JENKINS_API_TOKEN")
        self.auth = bool(user or key)
        if self.auth:
            require(user and key and ":" not in user and self.root.startswith("https://")
                    and self.root == os.getenv("UNITY_QA_JENKINS_ORIGIN"),
                    "Jenkins 认证需完整环境变量并绑定同一 HTTPS 站点")
            basic = base64.b64encode((user+":"+key).encode()).decode("ascii")
            self.op.addheaders = [("Authorization","Basic "+basic)]

    def get(self, loc, tree=None):
        require(loc.startswith(self.root+"/"), "禁止跨站请求")
        u = loc+"api/json"
        if tree:
            u += "?"+url.urlencode({"tree": tree})
        with self.op.open(u, timeout=12) as r:
            return json.load(r)

    def info(self):
        q = self.get(self.job, "displayName,buildable,queueItem[id],lastBuild[number,building,result],"
                     "property[parameterDefinitions[name,choices,defaultParameterValue[value]]]")
        require(q.get("buildable") and ("("+self.p["branch"]+")") in q["displayName"].replace("（","(").replace("）",")"), "Job 与分支不符或不可用")
        fields = {x["name"]: x for group in q["property"] for x in group.get("parameterDefinitions", [])}
        for k, v in self.p["params"].items():
            require(v in fields[k]["choices"], "Jenkins 无对应选项 "+k)
        args = {}
        last = q.get("lastBuild") or {}
        return {"number": last.get("number", 0), "building": last.get("building", False),
                "queued": (q.get("queueItem") or {}).get("id"), "result": last.get("result")}, args | self.p["params"]

    def submit(self, args, allowed):
        headers = {}
        if not self.auth:
            crumb = self.get(self.root+"/crumbIssuer/")
            require(crumb["crumbRequestField"] == "Jenkins-Crumb", "请核对 Jenkins CSRF 配置")
            headers["Jenkins-Crumb"] = crumb["crumb"]
        req = http.Request(self.job+"buildWithParameters?delay=0sec", data=url.urlencode(args).encode(),
                           headers=headers, method="POST")
        require(allowed(), "已到截止时间或已停止")
        with self.op.open(req, timeout=20) as response:
            loc = url.urljoin(self.root, response.getheader("Location", ""))
            m = re.fullmatch(re.escape(self.root)+r"/queue/item/(\d+)/?", loc)
            require(response.status == 201 and m, "提交回执不明确")
            return int(m[1])

    def locate(self, ticket):
        if ticket.get("number"):
            number = ticket["number"]
        else:
            qid = ticket["queue"]
            try:
                item = self.get(self.root+f"/queue/item/{qid}/", "id,cancelled,executable[number]")
                require(item["id"] == qid, "队列 ID 不匹配")
                if item.get("cancelled"):
                    return {"result": "CANCELLED", "building": False}
                number = (item.get("executable") or {}).get("number")
                if number is None:
                    return None
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                rows = self.get(self.job, "builds[number,queueId]{0,60}")["builds"]
                found = [x["number"] for x in rows if x.get("queueId") == qid]
                require(len(found) == 1, "队列过期且未唯一找到构建，先查 Jenkins")
                number = found[0]
        b = self.get(self.job+f"{number}/", "number,queueId,building,result,actions[parameters[name,value]]")
        require(b["number"] == number and number > ticket["after"] and
                ("queue" not in ticket or b.get("queueId") == ticket["queue"]), "构建归属不符")
        params = {i["name"]: i.get("value") for a in b["actions"] for i in a.get("parameters", [])}
        require(all(params.get(k) == v for k, v in self.p["params"].items()), "实际打版参数不匹配")
        return {k: b.get(k) for k in ("number", "queueId", "building", "result")}

def cycle(p, folder, st, ci, save, allowed, source=None, diff=None):
    missing = {}
    def sample():
        return source(p) if source else heads(p,st["seen"],missing)
    current = sample()
    q, _ = ci.info()
    previous = st["number"]
    was_building = st.get("job", {}).get("building")
    require(q["number"] >= previous, "构建编号回退，核实 Jenkins 任务")
    before = st["seen"]
    require(before.keys()==current.keys() and before["svn"]<=current["svn"], "来源变更或修订回退")
    delta, proofs = {}, []
    after = previous-1 if q["number"] == previous and (was_building or q["building"]) else previous
    def gaps():
        old = st.get("unavailable",{})
        if missing:
            st["unavailable"] = {k:dict(stage=stage,head=st["seen"][k],
                                        since=old.get(k,{}).get("since",stamp()),
                                        after=old.get(k,{}).get("after",after),
                                        attempts=old.get(k,{}).get("attempts",0)+1)
                                 for k,stage in missing.items()}
            save("source-timeout",sources=st["unavailable"])
        else:
            st.pop("unavailable",None)
        restored = sorted(old.keys()-missing.keys())
        if restored:
            save("source-restored",sources=restored,heads=st["seen"])

    if st["seen"] != current:
        def report(proof):
            proofs.append(proof)
            save("git-history", **proof)
        if diff is not None:
            delta = diff(p,before,current,folder)
        else:
            # 超时只保留该来源的原水位。历史冲突、回退和分支不符仍按整批暂停。
            for key in current:
                if current[key]==before[key]:
                    continue
                try:
                    delta.update(changes(p,before,dict(before,**{key:current[key]}),folder,report))
                except (subprocess.TimeoutExpired,TimeoutError):
                    missing[key] = "history"
                    current[key] = before[key]
    st.update(number=q["number"], poll=stamp(), job=q)
    if before!=current:
        st["seen"] = current
        if delta:
            # 在构建期间观察到的提交可能已经被流水线检出。先保留该号供人工核对。
            for k in delta:
                after = min(after,st.get("unavailable",{}).get(k,{}).get("after",after))
            pending = st.setdefault("pending", {"after": after, "changes": {}})
            pending["after"] = min(after,pending["after"])
            pending["heads"] = current
            for k, ids in delta.items():
                pending["changes"][k] = list(dict.fromkeys(pending["changes"].get(k,[])+ids))
            save("remote", changes=delta)
        else:
            # 尚未提交的构建改用同树的新头，在途和已完成构建仍保留原始凭据。
            pending = st.get("pending")
            for proof in proofs:
                if (pending and proof["kind"]=="same-tree"
                        and pending["heads"].get(proof["repo"])==proof["old"]):
                    pending["heads"] = dict(pending["heads"],**{proof["repo"]:proof["new"]})
            if any(proof["kind"]=="same-tree" for proof in proofs):
                save("history-realigned",heads=current)
            else:
                save("automation-output-ignored")
    if st.get("pending") and st.get("unavailable") and not missing:
        st["pending"]["heads"] = current
    gaps()
    save("poll")
    if "ticket" in st:
        ticket = st["ticket"]
        status = ci.locate(ticket)
        if status:
            if status.get("number"):
                ticket["number"] = status["number"]
            if not status.get("building") and status.get("result"):
                event = "candidate" if status["result"] == "SUCCESS" else "failed"
                if "pending" in st and status.get("number"):
                    follow = st["pending"]
                    if event == "candidate":
                        follow["after"] = min(follow["after"], status["number"]-1)
                    else:
                        follow["after"] = max(follow["after"], status["number"])
                record = dict(st.pop("ticket"), **status, ended=stamp(), event=event)
                st["history"].append(record)
                save(event, build=status)
            else:
                save("building", build=status)
        return
    if missing or "held" in st or "pending" not in st:
        return
    pending = st["pending"]
    if q["queued"] is not None or q["building"]:
        return
    if q["number"] > pending["after"]:
        st["held"] = dict(st.pop("pending"), reason="external", possible=q["number"])
        save("check-existing-build", number=q["number"])
        return
    if not allowed():
        return
    fresh_heads = sample()
    if missing:
        gaps()
        return
    if fresh_heads != current:
        return
    fresh, args = ci.info()
    if fresh != q or not allowed():
        return
    st["held"] = dict(st.pop("pending"), reason="uncertain", submitted=stamp())
    save("before-post")
    qid = ci.submit(args, allowed)
    st["ticket"] = dict(st.pop("held"), queue=qid)
    save("triggered", queue=qid)


def resolve(st, ci, number):
    held = st["held"]
    if number > 0:
        ticket = dict(held, number=number)
        result = ci.locate(ticket)
        known = next((entry for entry in st["history"] if entry.get("number")==number), None)
        if known:
            require(result["result"] == "SUCCESS" and known["event"]=="candidate", "已有构建未成功")
            for key, ids in held["changes"].items():
                known["changes"][key] = list(dict.fromkeys(known["changes"].get(key, [])+ids))
            known["verified_overlap"] = held["heads"]
        else:
            st["ticket"] = ticket
    else:
        info, _ = ci.info()
        require(info["queued"] is None and not info["building"], "还有在途任务")
        require(info["number"] == st["number"], "构建号已变化，请先只读观察并核对新增版本")
        newer = st.get("pending", {})
        changeset = {k: list(v) for k, v in held["changes"].items()}
        for k, v in newer.get("changes", {}).items():
            changeset.setdefault(k, []).extend(v)
        st["pending"] = dict(after=info["number"], heads=st["seen"], changes=changeset)
    del st["held"]


def exclusive(file):
    f = file.open("a+b")
    f.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--profile", type=Path, required=True)
    ap.add_argument("--run-dir", type=Path, required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="只读查询远端分支和 job")
    group.add_argument("--init", action="store_true", help="以当前远端为基线，绝不追发旧版")
    group.add_argument("--watch", action="store_true", help="持续观察，有 --auto-build 才提交")
    group.add_argument("--resolve-build", type=int, help="核实后绑定构建号，确认未受理才用 0 恢复待发")
    ap.add_argument("--auto-build", action="store_true")
    ap.add_argument("--until", help="含时区的 ISO 8601 截止时间")
    ap.add_argument("--interval", type=int, default=45)
    a = ap.parse_args()
    require(not a.auto_build or a.watch, "仅 --watch 可以自动打版")
    folder = a.run_dir.resolve()
    p = load(a.profile)
    verify_profile(p)
    ci = Jenkins(p)
    key = hashlib.sha256(json.dumps({k: p[k] for k in ("branch", "zone", "project", "repos",
        "svn_relative", "jenkins", "params")}, sort_keys=True).encode()).hexdigest()
    state = folder/"build-state.json"
    if a.probe:
        print(json.dumps({"remote": heads(p), "jenkins": ci.info()[0],
                          "params": p["params"]}, ensure_ascii=False))
        return
    folder.mkdir(parents=True, exist_ok=True)
    # 同一用户、同一流水线只能有一个写入者，跨日期目录也互斥。
    locks = Path.home()/".codex"/"unity-qa-loop"/"locks"
    locks.mkdir(parents=True, exist_ok=True)
    handle = exclusive(locks/(hashlib.sha256(p["jenkins"].encode()).hexdigest()+".lock"))

    def save(event, **info):
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf8")
        tmp.replace(state)
        if event != "poll":
            with (folder/"builds.jsonl").open("a", encoding="utf8") as out:
                print(json.dumps(dict(at=stamp(), event=event, **info), ensure_ascii=False), file=out)

    if a.init:
        require(not state.exists(), "已有基线，请检查状态并续跑")
        q = ci.info()[0]
        st = dict(key=key, seen=heads(p), history=[], number=q["number"], job=q, started=stamp())
        save("baseline", heads=st["seen"], job=q)
        return
    require(state.exists(), "请先 --init 或提供上轮目录")
    st = load(state)
    require(st["key"] == key, "原监控目标改变，请核实原任务")
    if a.resolve_build is not None:
        require("held" in st and a.resolve_build >= 0, "无待核对的回执或构建号非法")
        resolve(st, ci, a.resolve_build)
        save("reconciled", number=a.resolve_build)
        return
    deadline = dt.datetime.fromisoformat(a.until or "")
    require(deadline.tzinfo and deadline.timestamp() > time.time() and a.interval >= 15,
            "请提供未来截止时间及时区，轮询间隔至少 15 秒")
    stop = folder/"stop-build"

    def remaining():
        return max(0, deadline.timestamp()-time.time())

    def allowed():
        return a.auto_build and remaining() > 25 and not stop.exists()

    save("start", pid=os.getpid(), auto=a.auto_build, until=a.until)
    errors = 0
    while remaining() > 0 and not stop.exists():
        try:
            cycle(p, folder, st, ci, save, allowed)
            if not st.get("unavailable"):
                (folder/"build-last-ok").write_text(st["poll"], encoding="utf8")
            errors = 0
        except SvnAuthenticationError as e:
            st = load(state)
            save("svn-auth-failed", codes=e.codes, retry=False)
            raise
        except Exception as e:
            errors += 1
            st = load(state)
            save("error", kind=type(e).__name__, code=getattr(e, "code", None),
                 message=str(e)[:150] if isinstance(e, ValueError) else None)
            if errors >= 3 or "held" in st or isinstance(e, ValueError):
                raise ValueError("观察暂停，请查 builds.jsonl、在途任务及原基线") from None
        time.sleep(min(a.interval, remaining()))
    save("stop", pending=bool(st.get("pending") or st.get("held") or st.get("ticket")))
    handle.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else
                         f"{type(exc).__name__} {getattr(exc, 'code', '')}，核对配置、访问和锁")
