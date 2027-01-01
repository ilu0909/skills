"""按功能清单安排测试，核对本轮实测记录。只读输入，不执行清单中的操作。"""
import argparse
import datetime as dt
import hashlib
import json
import math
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


def invitation_gate(rule, draw, result):
    # 次数取当前弹窗判定前的实读值。展示后次数、同类弹窗的计数均不能说明本次被拦截。
    trigger=rule["trigger"]
    require((text(trigger) or type(trigger) is int) and type(draw.get("trigger")) is type(trigger)
            and draw["trigger"]==trigger,"需核对实际触发事件")
    result.update(target=rule["target"],trigger=trigger,roll=draw["roll"],chance=draw["chance"],maximum=draw["maximum"])
    for k in ("mode","windowOpen","usedCount","maximumCount"):
        result[k]=draw.get(k)
    if draw["roll"]>draw["chance"]:
        require(draw.get("decision") in (None,"miss"),"未命中却记录了后续判定")
        return "miss"
    decision=draw.get("decision")
    if decision=="unplayable":
        require(draw.get("playable") is False,"须有本次玩法不可用的实读证据")
        return decision
    mode=draw["mode"]
    require(((type(mode) is int and mode>0) or (text(mode) and mode.strip()!="0")) and draw.get("playable") is True,
            "命中后须确认选出的模式及可玩性")
    if decision=="inactive":
        require(draw.get("windowOpen") is False,"请核实实际开放时段")
        return decision
    require(draw.get("windowOpen") is True and draw.get("countTarget")==rule["target"]
            and draw.get("countBefore") is True and type(draw.get("usedCount")) is int
            and draw["usedCount"]>=0 and type(draw.get("maximumCount")) is int
            and draw["maximumCount"]>0,"须核实开放状态和本条目判定前已用次数、有效上限")
    capped=draw["usedCount"]>=draw["maximumCount"]
    require(decision==("limit" if capped else "eligible"),"次数与实际限制分支不一致")
    return "capped" if capped else None


def popup_result(rule, data):
    # 登录邀请按本次登录关联，战后邀请还须匹配原战局，两者独立判定。
    events=data["events"]
    login=rule["opportunity"]=="login"
    origin="login" if login else "return"
    markers=("login",) if login else ("return","leave")
    require(isinstance(events,list) and events and text(data.get("session"))
            and (data.get("battle") is None if login else text(data.get("battle"))),
            "登录事件单独核实，战后事件须有战局")
    for e in events:
        require(e["session"]==data["session"] and e.get("battle")==data.get("battle"),"混入其他登录或战局")
        if e["kind"] not in markers:
            require(e.get("target")==rule["target"] and e.get("opportunity")==rule["opportunity"],
                    "目标弹窗或触发时机不符")
    kinds=[e["kind"] for e in events]
    require(all(kinds.count(k)==1 for k in markers),"须唯一定位本次登录或回厅与离队事件")
    order="login" if login else ("return_first" if kinds.index("return")<kinds.index("leave") else "leave_first")
    trace=[e for e in events if e["kind"] not in markers]
    require(trace and all(k in markers for k in kinds[:kinds.index(origin)]),"缺少本次触发的处理证据")
    if trace[-1]["kind"]=="intercepted" and all(e["kind"]=="queued" for e in trace[:-1]):
        event=trace[-1]
        require(text(event.get("by")) and event["by"]!=rule["target"] and event.get("higher") is True,
                "未证实优先级拦截")
        return dict(order=order,outcome="intercepted")
    require(sum(e["kind"]=="draw" for e in trace)==1,"抽取缺失或重复，需查原始事件")
    draw=next(e for e in trace if e["kind"]=="draw")
    limited=login or "trigger" in rule or any(k in draw for k in ("chance","usedCount","maximumCount","windowOpen"))
    field="chance" if limited else "threshold"
    require(all(type(draw.get(k)) is int for k in ("roll",field,"maximum"))
            and 1<=draw["roll"]<=draw["maximum"] and 0<=draw[field]<=draw["maximum"],
            "缺少实际抽取值和本版阈值")
    shown=[e for e in trace if e["kind"]=="shown"]
    require(len(shown)<=1 and all(e["kind"] in ("queued","draw","shown") for e in trace),
            "需要单次抽取和独立的展示回执")
    result=dict(order=order,drawn=True)
    if login and "firstLogin" in data:
        require(type(data["firstLogin"]) is bool and text(data.get("play")) and text(data.get("role_key")),
                "冷启动抽样需本端 Play、角色代号和首次登录标记")
        result["first_login"]=data["firstLogin"]
    if limited:
        stopped=invitation_gate(rule,draw,result)
        if stopped:
            require(not shown,"实际拦截与展示记录矛盾，先核对事件归属")
            return dict(result,outcome=stopped)
    elif draw["roll"]>draw["threshold"]:
        require(not shown,"未命中却有展示记录，先排查是否串场")
        return dict(result,outcome="miss")
    if shown:
        require(trace.index(shown[0])>trace.index(draw) and shown[0].get("visible") is True,
                "须回查抽取后真实可见的弹窗")
        return dict(result,outcome="shown",shown=True)
    require(data.get("completed") is True,"抽中后尚未完成展示观察")
    if limited:
        require(kinds.count("queued")==1 and data.get("priorityClear") is True,
                "缺少入队或优先级排查证据，不能据此判漏弹")
    return dict(result,outcome="hit_unseen",shown=False)


def profile_result(rule, data):
    # 头像、昵称及不同页面各自取证。射线命中和点击回调分开记录。
    require(all(data.get(k)==rule[k] for k in ("page","control","subject"))
            and data.get("identityVerified") is True and data.get("active") is True
            and text(data.get("battle")) and text(data.get("owner")),"页面、控件或席位未核实")
    event,result=data["event"],data["result"]
    require(event.get("page")==rule["page"] and event.get("control")==rule["control"]
            and text(event.get("binding"))
            and event.get("type") in ("PointerClick","Button","EventTriggerProxy")
            and event.get("handled") is True,"没有实际点击事件")
    require(text(event.get("trace")) and result.get("trace")==event["trace"]
            and result.get("visible") is True,"点击与前景结果未关联")
    if result["kind"]=="profile":
        require(text(result.get("owner")),"需要核对实际打开的主页归属")
        return dict(outcome="owner_profile" if result["owner"]==data["owner"] else "other_profile",notice=None)
    require(result["kind"]=="notice" and text(result.get("text")) and result.get("opened") is False,
            "须确认实际提示及未跳转")
    return dict(outcome="notice",notice=result["text"])


def partner_access_result(rule, data):
    # 三端别名分别绑定资料主人、非好友搭档、好友搭档。访问权按具体访客核对。
    owner,guest,friend=rule["sides"]
    saved,restored=instant(data["friendsAt"]),instant(data["publicAt"])
    require(data.get("owner")==owner and data.get("friendsSaved") is True and data.get("publicSaved") is True
            and saved<restored,"需同一主人先保存仅好友可见，随后恢复公开")
    restricted,allowed,old=data["guest"],data["friend"],data["old"]
    require(restricted["card"]==old["card"] and restricted["relation"]==old["relation"]
            and restricted["relation"]!=allowed["relation"] and old.get("continuous") is True,
            "需保留同一访客的旧名片，另取好友搭档作对照")
    traces=set()
    for row,viewer,is_friend in ((restricted,guest,False),(allowed,friend,True),(old,guest,False)):
        require(row.get("viewer")==viewer and row.get("owner")==owner and text(row.get("card"))
                and text(row.get("relation")) and row.get("paired") is True
                and row.get("isFriend") is is_friend and row.get("peerFriend") is is_friend,
                "访客、双向好友状态或对应搭档关系不符")
        at=instant(row["at"])
        require((at>=restored if row is old else saved<=at<restored)
                and row.get("control")=="查看主页" and row.get("active") is True and row.get("handled") is True
                and text(row.get("trace")) and row["trace"] not in traces and type(row.get("opened")) is bool,
                "需分别核实保存后的可见名片与点击回执")
        traces.add(row["trace"])
        require(text(row.get("destination")) if row["opened"] else text(row.get("prompt")),
                "请核实实际主页归属或未跳转时的提示")
    require(type(restricted.get("kept")) is bool,"未确认非好友被拦后名片是否保留")
    return dict(guest_hidden=not restricted["opened"],guest_prompt=restricted.get("prompt"),
                guest_kept=restricted["kept"],friend_entered=allowed["opened"] and allowed["destination"]==owner,
                public_old_entered=old["opened"] and old["destination"]==owner)


def ticket_result(rule, data):
    # 只核对票券流程的实测记录，无领券、建房、退赛或支付操作。
    require(all(data.get(k) is True for k in ("testDeployment","authorized","eligible","open",
            "priceRefreshed","passwordProtected","ownerVerified")) and data.get("room")==rule["room"]
            and type(data.get("others")) is int and data["others"]==0,"未核实本轮独立测试房和门槛")
    quote,before,after=data["quote"],data["before"],data["after"]
    require(quote.get("choice")=="ticket" and text(quote.get("item")) and text(quote.get("name"))
            and type(quote.get("count")) is int and quote["count"]>0
            and type(quote.get("paid")) is int and quote["paid"]==0,"需要重进后核实的纯门票选项")
    for sample in (before,after):
        require(all(sample.get(k)==quote[k] for k in ("item","name"))
                and all(type(sample.get(k)) is int and sample[k]>=0 for k in ("count","balance")),
                "票券、余额或库存回执异常")
    require(before["count"]>=quote["count"],"创建前票券不足")
    require(type(after.get("paidSpent")) is int and after["paidSpent"]>=0,"需核对实际付费消耗记录")
    return dict(cost_matches=before["count"]-after["count"]==quote["count"],
                no_paid_debit=before["balance"]==after["balance"] and after["paidSpent"]==0)


def settlement_result(rule, data):
    # 本局画面、结算时关系详情和返厅后重查分开。详情没有荣誉字段时须明确记为 null。
    sides=rule["sides"]
    require(isinstance(data,dict) and set(data)==set(sides),"缺少同场双方回执")
    scores,totals,details,lobby={},{},{},{}
    normal=True
    for side in sides:
        sample=data[side]
        later=sample["lobby"]
        require(sample.get("side")==side and sample.get("source")=="battle"
                and sample.get("battle")==rule["battle"] and sample.get("relation")==rule["relation"]
                and later.get("relation")==rule["relation"] and later.get("side")==side,
                "请核实实战场次、实际关系和各端身份")
        require(sample.get("visible") is True and later.get("refreshed") is True
                and instant(sample["at"])<instant(later["at"]) and sample.get("isolated") is True,
                "需核实结算画面、返厅重查及期间无其他场次或调分")
        scores[side],totals[side]=sample["score"],sample["total"]
        details[side],lobby[side]=sample["detail"],later["total"]
        require(all(type(v) is int for v in (scores[side],totals[side],lobby[side]))
                and (details[side] is None or type(details[side]) is int),"无法核实本局分和累计分")
        normal=normal and sample.get("penalty") is False and sample.get("normal") is True
    result=dict(scores=scores,totals=totals,details=details,lobby=lobby,
                same_total=len(set(totals.values()))==1,same_lobby=len(set(lobby.values()))==1,
                matches_lobby=totals==lobby,missing_detail=[k for k in sides if details[k] is None])
    if normal:
        result["normal_scores"]=scores
    return result


def recovery_result(rule, data):
    # 断线重连和代理角色接管分别绑定当前控制者。场次确认前的战前快照只按角色、关系和时间关联。
    sides=rule["sides"]
    end=instant(data["endedAt"])
    stable,history={},{}
    roles=set()
    seats=set()
    for side,event in zip(sides,("reconnect","takeover")):
        record=data[side]
        role,control=record["role"],record["control"]
        require(text(role) and role not in roles and control.get("side")==side
                and control.get("battle")==rule["battle"] and control.get("event")==event
                and control.get("controllingRole")==role and text(control.get("seat"))
                and control["seat"] not in seats and control.get("running") is True
                and control.get("inputState")=="ready" and control.get("sameSeat") is True
                and control.get("effective") is True and control.get("spectator") is False
                and control.get("replay") is False,"需同场两个不同角色均恢复实际控制，有正常输入和效果")
        roles.add(role)
        seats.add(control["seat"])
        started=instant(control["eventAt"])
        require(instant(record["before"]["at"])<started<=instant(control["at"])<end,
                "需在结束对局前确认重连与接管后的控制权")
        if event=="reconnect":
            require(instant(record["before"]["at"])<instant(control["lostAt"])<started,"缺少断线与重连时序")
        else:
            require(control.get("originalOwner")==role,"未核实接管席位原主人")
        previous=None
        history[side]={}
        for stage in ("before","resumed","first","stable","lobby"):
            row=record[stage]
            at=instant(row["at"])
            require(row.get("side")==side and row.get("relation")==rule["relation"]
                    and row.get("role")==role and (previous is None or at>previous)
                    and row.get("battle",rule["battle"] if stage=="before" else None)==rule["battle"],
                    "各阶段角色、关系、场次或采样时序不一致")
            if stage=="resumed":
                require(started<=at<end and row.get("settled") is False,"需恢复后未结算时的独立采样")
            if stage in ("first","stable"):
                require(at>=end and row.get("visible") is True and type(row.get("penalty")) is bool,
                        "需分别确认结算首帧、稳定页和违规状态")
            values={k:row[k] for k in ("total","detail","score","penalty")}
            require(all(values[k] is None or type(values[k]) is int for k in ("total","detail","score"))
                    and (values["penalty"] is None or type(values["penalty"]) is bool),
                    "请分别记录未显示的字段和实际零值")
            history[side][stage]=values
            previous=at
        stable[side]=dict(record["stable"],lobby=record["lobby"])
    result=settlement_result(rule,stable)
    # 即使本局没有处罚，这组重连样本也只能验证展示，不能推导正常奖励或参与时长比例。
    result.pop("normal_scores",None)
    result.update(display_only=True,history=history,
                  first_matches=all(h["first"]["total"]==h["stable"]["total"]
                                    and h["first"]["score"]==h["stable"]["score"] for h in history.values()),
                  details_match=all(h["stable"]["detail"]==h["lobby"]["detail"]==h["stable"]["total"]
                                    for h in history.values()),
                  missing_on_resume=[s for s in sides if history[s]["resumed"]["detail"] is None],
                  missing_at_first=[s for s in sides if history[s]["first"]["detail"] is None])
    if all(h["stable"]["score"]==0 for h in history.values()):
        require(all(type(h["before"]["total"]) is int for h in history.values()),"零分对照缺战前累计")
        result["zero_unchanged"]=all(h["before"]["total"]==h["stable"]["total"]==h["lobby"]["total"]
                                     for h in history.values())
    return result


def switch_edits(rule, data, result):
    # 先确认原窗口操作，再按同一关系复查保存、未保存、切换返回和恢复，逐次核对独立关系。
    holder,peer=rule["sides"]
    edits=data["edits"]
    held,reopened=data["panels"]["held"],data["panels"]["reopened"]
    tap=held["tap"]
    require(result["held_effective"] and tap.get("confirmed") is True and tap.get("switch")==held["switch"]
            and tap["after"] is False and held["shownOpen"] is True and "tap" not in reopened,
            "需同一已解锁开关正常切关并确认，重开先核对原值")
    baseline=edits["initial"]
    third=baseline["thirdRelation"]
    require(text(third) and third!=rule["relation"] and text(baseline.get("third"))
            and baseline["third"] not in (holder,peer) and text(edits.get("thirdEvidence")),
            "需另一个受控角色的独立关系和回读")
    previous=instant(held["at"])
    for key in ("initial","saved","closed","returned","restored"):
        row=edits[key]
        when=instant(row["at"])
        require(row.get("side")==holder and row.get("peer")==peer and row.get("relation")==rule["relation"]
                and row.get("thirdRelation")==third and row.get("third")==baseline["third"]
                and all(type(row.get(k)) is bool for k in ("open","peerOpen","thirdOpen"))
                and (when>=previous if key=="initial" else when>previous),
                "需按序核实本人、对端收到的权限及第三人关系")
        if key=="initial":
            require(row["open"] is row["peerOpen"] is True
                    and result["flags"]["after"][holder] is True,"先核实本对关系的初始权限")
        if key=="saved":
            require(previous<=instant(tap["at"])<=when<=instant(reopened["openedAt"]),
                    "需先确认并回读，再重开窗口")
            when=instant(reopened["at"])
        if key in ("closed","returned","restored"):
            require(row.get("source")=="ui" and row.get("interactable") is True and row.get("handled") is True
                    and row.get("confirmed") is (key=="restored") and type(row.get("shownOpen")) is bool,
                    "需核实正常界面操作、是否确认及最终显示值")
        previous=when
    saved,closed,returned,restored=(edits[k] for k in ("saved","closed","returned","restored"))
    require(closed.get("draft") is True and closed.get("reopened") is True
            and returned.get("visited")==third and returned.get("back") is True,
            "需未确认关闭再重开，并切换到其他关系后返回")
    result.update(off_saved=not saved["open"],peer_synced=not saved["peerOpen"],
                  reopened_off=not reopened["shownOpen"],
                  third_unchanged=all(edits[k]["thirdOpen"]==baseline["thirdOpen"]
                                      for k in ("saved","closed","returned","restored")))
    for key,row in (("closed",closed),("returned",returned),("restored",restored)):
        result[key+"_matches"]=all(row[k] is (key=="restored") for k in ("open","peerOpen","shownOpen"))
    if "reached" in data:
        require(instant(data["reached"]["at"])>previous and result["restored_matches"],
                "恢复开放并回读后再做离线邀请对照")


def threshold_result(rule, data):
    # 关系刷新和窗口刷新是两份证据。端别依次为保留窗口端和加级端。
    holder,sender=rule["sides"]
    before,after=data["before"],data["after"]
    target=before["threshold"]
    require(type(target) is int and target>1 and data.get("authorized") is True
            and data.get("development") is True and data.get("controlled") is True,
            "需核实开发服、双方授权及当版开放等级")
    friends=before.get("mutual_friends")
    require(type(friends) is bool,"需明确双端好友状态")
    flags={}
    for key,snapshot,level in (("before",before,target-1),("after",after,target)):
        require(snapshot.get("relation_key")==rule["relation"] and snapshot.get("mutual_friends") is friends
                and type(snapshot.get("level")) is int and snapshot["level"]==level
                and type(snapshot.get("threshold")) is int and snapshot["threshold"]==target,
                "需要同一对关系从门槛前一级到刚好达标的两端回读")
        flags[key]={}
        for side in (holder,sender):
            sample=snapshot["samples"][side]
            require(sample.get("state")=="paired" and sample.get("friend") is friends
                    and type(sample.get("level")) is int and sample["level"]==level
                    and type(sample.get("threshold")) is int and sample["threshold"]==target
                    and type(sample.get("open")) is bool,
                    "双端关系、等级、门槛或开放标志缺失")
            flags[key][side]=sample["open"]
    require(after.get("step_verified") is True and after.get("side")==sender
            and type(after.get("previous_level")) is int and after["previous_level"]==target-1
            and data.get("continuous") is True,
            "需在原窗口持续打开时由另一端只升一级")
    panels=data["panels"]
    start,held,reopened=panels["before"],panels["held"],panels["reopened"]
    raised=instant(data["raisedAt"])
    require(instant(start["at"])<raised<=instant(held["at"])<instant(reopened["at"])
            and raised<=instant(panels["other"]["at"]) and start["opening"]==held["opening"]
            and held["opening"]!=reopened["opening"],"需保留原窗口，记录达标后原窗及重开对照")
    require(text(start.get("switch")) and start["switch"]==held.get("switch")
            and all(type(p.get("canUseFeature")) is bool for p in (start,held)),
            "需同一开关实例及跨级前后实际 canUseFeature 结果")
    result=dict(threshold=target,flags=flags,shown={},wait_ms=round((instant(held["at"])-raised).total_seconds()*1000))
    result["locked"],result["raycast"]={},{}
    for key in ("before","held","reopened","other"):
        panel=panels[key]
        side=sender if key=="other" else holder
        require(panel.get("side")==side and panel.get("relation")==rule["relation"]
                and text(panel.get("opening")) and panel.get("foreground") is True
                and panel.get("unobstructed") is True and panel.get("forced") is False
                and all(type(panel.get(k)) is bool for k in ("shownOpen","locked","raycastTarget")),
                "请核实同一关系的可见窗口、开关和点击状态，禁止强制调用")
        if key in ("other","reopened"):
            earliest=instant(held["at"]) if key=="reopened" else raised
            require(earliest<=instant(panel["openedAt"])<=instant(panel["at"]),"缺少达标后新开窗口的证据")
        result["locked"][key]=panel["locked"]
        result["raycast"][key]=panel["raycastTarget"]
        ready=not panel["locked"] and panel["raycastTarget"]
        result["shown"][key]=panel["shownOpen"]
        result[key+"_ready"]=ready
        if key in ("before","held"):
            result[key+"_can_use"]=panel["canUseFeature"]
            result[key+"_locked"]=panel["locked"]
            result[key+"_raycast"]=panel["raycastTarget"]
            result[key+"_effective"]=ready and panel["canUseFeature"]
        if "tap" in panel:
            tap=panel["tap"]
            require(ready and panel.get("canUseFeature",True) is True and tap.get("authorized") is True and tap.get("interactable") is True
                    and tap.get("handled") is True
                    and tap.get("source")=="ui" and type(tap.get("after")) is bool,
                    "只核对可操作时经授权的正常点击与回读")
            result[key+"_changed"]=tap["after"]!=panel["shownOpen"]
    result["held_only_locked"]=result["locked"]["held"] and result["reopened_ready"] and result["other_ready"]
    if "edits" in data:
        switch_edits(rule,data,result)
    # 主人真正离线的对照另采，开关显示和等级均不作实际入队凭据。
    for key,level in (("below",target-1),("reached",target)):
        if key not in data:
            continue
        invite=data[key]
        when=instant(invite["at"])
        require(when<instant(start["at"]) if key=="below" else when>instant(reopened["at"]),
                "离线对照须在保留窗口前或重开复核后另采")
        require(invite.get("owner")==holder and invite.get("viewer")==sender and invite.get("offline") is True
                and invite.get("relation")==rule["relation"] and type(invite.get("level")) is int
                and invite["level"]==level
                and invite.get("freeSeat") is True and invite.get("open") is True and invite.get("current") is True
                and all(type(invite.get(k)) is bool for k in ("grey","notify","button")),
                "需同一关系、实际离线及可邀请条件下的最新入口证据")
        result[key+"_button"]=invite["button"]
        result[key+"_notify_only"]=invite["grey"] and invite["notify"] and not invite["button"]
        if "tap" in invite:
            tap=invite["tap"]
            require(invite["button"] and tap.get("source")=="ui" and tap.get("interactable") is True
                    and tap.get("authorized") is True and tap.get("handled") is True
                    and type(tap.get("joined")) is bool,"不能绕过邀请入口或按按钮显示推断入队")
            result[key+"_joined"]=tap["joined"] and tap.get("owner")==holder
    return result


def movement_result(rule, data):
    # 战斗摘要可能落后于实屏。只认同一受控席位、可见控件、输入历史和实测位移。
    before,after=data["before"],data["after"]
    require(all(data.get(k) is True for k in ("authorized","testDeployment","controlled","same_seat"))
            and all(data.get(k)==rule[k] for k in ("zone","role_key"))
            and data.get("action")=="move" and data.get("receipt")=="submitted_unverified"
            and type(data.get("angle")) is int and 0<=data["angle"]<360,
            "需同一测试服的受控角色和本次移动回执")
    def identity(row):
        return (row.get("battle_key")==rule["battle_key"] and text(row.get("unit_key"))
                and row["unit_key"]==before["unit_key"] and text(row.get("hero")) and row["hero"]==before["hero"])
    require(all(identity(row) and row.get("state")=="ready" and row.get("page")==rule["page"]
                and row.get("panelVisible") is True and text(row.get("shot")) for row in (before,after))
            and before["shot"]!=after["shot"] and before.get("stickActive") is True
            and before.get("stickVisible") is True,"需同场实际战斗页、同一单位和可见摇杆")
    if "hidden" in data:
        hidden=data["hidden"]
        require(identity(hidden) and hidden.get("receipt")=="stick_hidden"
                and hidden.get("inputSent") is False and instant(hidden["at"])<instant(before["at"]),
                "摇杆未出现时只等待，重查同场同席后再输入")
    entry=data["history"]
    require(entry.get("action")=="move" and entry.get("angle")==data["angle"]
            and entry.get("role_key")==rule["role_key"] and entry.get("battle_key")==rule["battle_key"]
            and entry.get("unit_key")==before["unit_key"]
            and instant(before["at"])<=instant(entry["at"])<instant(after["at"]),
            "未找到本次控制席位、方向和时段对应的实际输入历史")
    require(all(type(r.get(k)) in (int,float) and math.isfinite(r[k]) for r in (before,after) for k in ("x","y")),
            "本模式缺少有效坐标，按对应玩法另核操作效果")
    delta=[round(after[k]-before[k],3) for k in ("x","y")]
    require(data.get("delta")==delta,"移动前后坐标与回执不一致")
    return dict(input_observed=True,moved=any(delta),summary_false=before.get("battleUI") is False,
                waited_for_stick="hidden" in data)


def lineup(row):
    seats={}
    members=set()
    require(isinstance(row.get("members"),list),"缺少当前成员清单")
    for m in row["members"]:
        require(isinstance(m,dict),"成员回执格式错误")
        seat,member=m.get("seat"),m.get("member_key")
        require(type(seat) is int and seat>0 and seat not in seats and type(m.get("virtual")) is bool
              and isinstance(member,str) and member.strip() and member not in members,"成员、席位或类型不明")
        members.add(member)
        seats[seat]=m
    require(any(not m["virtual"] and m["member_key"]==row.get("role_key") for m in seats.values()),
          "找不到本轮本人席位")
    return seats


def seat_refresh_result(rule, data):
    # 被观察端全程不操作。将好友自己的队伍变化与当前房间同一席位分开取证。
    viewer,peer=rule["sides"]
    first,last,push=data["before"],data["after"],data["push"]
    require(all(data.get(k) is True for k in ("authorized","testDeployment","controlled","mutual_friends"))
            and data.get("passive") is True and data.get("friendRequestSent") is False,
            "观察端与队外触发端须互为受控好友，观察端不操作，不实际发好友申请")
    require(push.get("side")==peer and push.get("receivedBy")==viewer and text(push.get("role_key"))
            and push["role_key"] not in (first.get("role_key"),rule["member"])
            and push.get("from")!=push.get("to") and all(text(push.get(k)) for k in ("from","to"))
            and rule["room"] not in (push["from"],push["to"])
            and instant(first["at"])<instant(push["changedAt"])<=instant(push["receivedAt"])<=instant(last["at"]),
            "需另一好友独立变更状态和本端收到对应推送的前后记录")
    direction=rule["direction"]
    require((direction=="join" and push["from"]=="idle") or (direction=="leave" and push["to"]=="idle"),
            "需按实际方向分开核实好友组队和离队")
    seat=rule["seat"]
    human=rule["kind"]=="player"
    require(type(seat) is int and seat>0 and rule["kind"] in ("exclusive","clone","player")
            and first.get("shot")!=last.get("shot") and first.get("role_key")!=rule["member"],
            "需明确另一成员、席位和不同的两帧")
    if human:
        require(type(rule.get("friend")) is bool,"请区分席上真人好友与非好友")
    hit_test=human or any("hitArea" in s["friendButton"] for s in (first,last))
    for sample in (first,last):
        require(sample.get("side")==viewer and sample.get("role_key")==first["role_key"]
                and sample.get("team_key")==rule["room"] and sample.get("matching") is False
                and sample.get("foreground") is True and text(sample.get("shot")),
                "需原观察端在未匹配的同房前景独立截图")
        seats=lineup(sample)
        member=seats.get(seat)
        require(len(seats)==2 and member and member["virtual"]==(not human) and member["member_key"]==rule["member"]
                and member.get("kind")==rule["kind"] and type(sample.get("seat")) is int and sample["seat"]==seat
                and sample.get("member_key")==rule["member"],"需核实双人房实际成员和对应席位控件")
        if human:
            require(member.get("controlled") is True and member.get("isFriend") is rule["friend"]
                    and member.get("peerFriend") is rule["friend"],"席上受控真人须双向核实好友关系")
        if rule["kind"]=="clone":
            require(text(member.get("owner")) and member["owner"]==lineup(first)[seat].get("owner"),
                    "代理角色主人缺失或席位归属已变化")
        btn=sample["friendButton"]
        require(all(type(btn.get(k)) is bool for k in ("activeInHierarchy","visible","interactable"))
                and isinstance(btn.get("bindings"),list) and all(text(v) for v in btn["bindings"])
                and (not hit_test or type(btn.get("hitArea")) is bool)
                and isinstance(sample.get("badge"),str),"缺少好友按钮层级、可见性、命中范围、绑定或角标实读值")
    original=first["friendButton"]
    if not human and not hit_test:
        require(not original["activeInHierarchy"] and not original["visible"] and text(first["badge"]),
                "基线须为隐藏加好友按钮且角标可见，先单独核实初始表现")
    btn=last["friendButton"]
    shown=btn["activeInHierarchy"] and btn["visible"]
    result=dict(button_hidden=not btn["activeInHierarchy"] and not btn["visible"],
                visible=btn["visible"],active=btn["activeInHierarchy"],interactable=btn["interactable"],
                bound=bool(btn["bindings"]),bindings_changed=original["bindings"]!=btn["bindings"],
                clickable=shown and btn["interactable"] and bool(btn["bindings"]),
                original_badge=first["badge"],badge=last["badge"],badge_kept=first["badge"]==last["badge"])
    if hit_test:
        # 只读射线和事件归属，不执行点击。透明热区与仅挂有回调的隐藏节点分开判断。
        def control_ok(b):
            if human and not rule["friend"]:
                return (b["activeInHierarchy"] and b["visible"] and b["interactable"]
                        and bool(b["bindings"]) and b["hitArea"])
            return not b["activeInHierarchy"] and not b["visible"] and not b["hitArea"]
        result.update(hit_area=btn["hitArea"],clickable=result["clickable"] and btn["hitArea"],
                      before_ok=control_ok(original),after_ok=control_ok(btn))
    if "log" in push:
        row=push["log"]
        require(row.get("event")=="friend_updated" and row.get("team_key")==rule["room"]
                and row.get("seat")==seat and row.get("member_key")==rule["member"]
                and type(row.get("isShow")) is bool,"日志未对应本次推送的原席位")
        result["logged_show"]=row["isShow"]
    return result


def invite_roster(rule, sample):
    require(sample.get("side")==rule["sides"][0] and sample.get("role_key")==rule["leader"]
            and sample.get("team_key")==rule["room"] and sample.get("matching") is False
            and type(sample.get("capacity")) is int and sample["capacity"]==2,
            "需同一观察端、原双人队和未匹配状态")
    seats=lineup(sample)
    require(set(seats) in ({1},{1,2}) and seats[1]["member_key"]==rule["leader"]
            and all(m.get("kind") in (("exclusive","clone") if m["virtual"] else ("player",))
                    and (m["kind"]!="clone" or text(m.get("owner"))) for m in seats.values()),
            "需核实队长、成员类型、实际席号与代理角色主人")
    return seats.get(2)


def waiting_layers(sample):
    # 同帧核对实际显示层。图片上的字由看图记录，隐藏文本只用于解释取值差异。
    layers=sample["layers"]
    image,label,button=layers["image"],layers["label"],layers["button"]
    require(sample.get("visible") is True and text(sample.get("shot")) and text(layers.get("screenText"))
            and layers.get("foreground") is True,"需对应等待帧和画面上实际可读的文字")
    for layer in (image,label):
        require(all(type(layer.get(k)) is bool for k in ("activeSelf","activeInHierarchy","enabled","visible"))
                and (not layer["activeInHierarchy"] or layer["activeSelf"])
                and (not layer["visible"] or (layer["activeInHierarchy"] and layer["enabled"])),
                "显示层与节点激活或组件状态不符")
    require(image["activeInHierarchy"] and text(image.get("sprite")) and isinstance(label.get("text"),str),
            "需确认 Waiting 的激活层级、图片名和子文本状态")
    if label["visible"]:
        require(label["text"]==layers["screenText"],"可见文本与截图不符，先复核同帧内容")
    else:
        require(image["visible"],"缺少能说明画面文字的可见层")
    flags=("activeInHierarchy","visible","enabled","IsInteractable")
    require(all(type(button.get(k)) is bool for k in flags) and button["activeInHierarchy"],
            "需核实同一邀请按钮及其可交互状态")
    return dict(waiting_source="text" if label["visible"] else "image",waiting_sprite=image["sprite"],
                waiting_actionable=all(button[k] for k in flags),
                copy_pending=not label["visible"] and text(label["text"]) and label["text"]!=layers["screenText"])


def invite_inbox(sample, rooms):
    # 数据表与实际卡片可以反序。按已核验 UID 逐条对应，并保留同一队重邀前后的不同邀请。
    entries,items=sample["entries"],sample["cards"]
    require(all(isinstance(x,list) and len(x)==len(rooms) for x in (entries,items)),"邀请数量或对应卡片数不符")
    cards={}
    for entry in entries:
        uid=entry["leader"]
        require(uid in rooms and uid not in cards and entry.get("team_key")==rooms[uid]
                and text(entry.get("invite")),"存在非本轮队长、重复邀请或队号不符")
        cards[uid]=entry["invite"]
    require(len(set(cards.values()))==len(cards),"须区分两队邀请")
    seen=set()
    for item in items:
        uid=item["leader"]
        require(uid in cards and uid not in seen and item.get("invite")==cards[uid]
                and item.get("usable") is (not sample["refusing"]),
                "需按邀请人逐张核实实际绑定和弹窗前后的可操作性")
        seen.add(uid)
    return cards


def invite_retry_result(rule, data):
    owner,first,second=rule["sides"]
    subject,keep,retry=rule["subject"],rule["leader"],rule["other"]
    rooms={keep:rule["room"],retry:rule["otherRoom"]}
    require(all(data.get(k) is True for k in ("authorized","controlled","testDeployment")),
            "只处理本轮三个已核实的测试角色")
    def inbox(key,refusing=False):
        sample=data[key]
        require(sample.get("side")==owner and sample.get("role_key")==subject
                and sample.get("refusing") is refusing and text(sample.get("shot")),
                "必须由同一主人逐次核实卡片和拒绝弹窗")
        return invite_inbox(sample,{keep:rooms[keep]} if key=="one" else rooms)
    def action(key,side,leader,invite):
        row=data[key]
        require(row.get("side")==side and row.get("subject")==subject and row.get("leader")==leader
                and row.get("team_key")==rooms[leader] and row.get("invite")==invite
                and row.get("handled") is True,"动作未生效或未对应本轮原卡、重邀卡和角色")
    order=("two","reject","dialog","send","one","resend","again","accept","joined")
    times=[instant(data[k]["at"]) for k in order]
    require(times==sorted(times) and len({data[k]["shot"] for k in ("two","dialog","one","again")})==4,
            "须按两卡、拒绝确认、剩余一卡、重邀和接受顺序独立取证")
    cards=inbox("two")
    action("reject",owner,retry,cards[retry])
    require(inbox("dialog",True)==cards,"拒绝理由弹窗遮挡期间须核实原两卡仍在")
    send=data["send"]
    action("send",owner,retry,cards[retry])
    require(send.get("recipient")==retry and type(send.get("forbid")) in (int,float) and send["forbid"]==0
            and send.get("control")=="send" and send.get("ready") is True
            and send.get("listener")==send.get("event")==rule["sendEvent"],
            "须核实拒绝收件人、数字 0 不屏蔽和发送按钮的实际绑定事件")
    remaining=inbox("one")
    require(remaining=={keep:cards[keep]},"确认拒绝后须恢复未拒绝的原卡")
    again=inbox("again")
    require(again[keep]==cards[keep] and again[retry] not in cards.values(),"重邀须新增一张卡并保留另一队原卡")
    action("resend",second,retry,again[retry])
    action("accept",owner,keep,cards[keep])
    joined=data["joined"]
    require(joined.get("side")==owner and joined.get("role_key")==subject
            and text(joined.get("team_key")) and joined.get("afterReply") is True,
            "需主人接受原卡后的实际队号")
    result=dict(counts=[len(cards),len(remaining),len(again)],joined=joined["team_key"]==rooms[keep])
    for side,leader in ((first,keep),(second,retry)):
        target=dict(sides=[side],leader=leader,room=rooms[leader])
        before,after=data["before"][side],data["after"][side]
        clone=invite_roster(target,before)
        require(clone and clone["kind"]=="clone" and clone["owner"]==subject
                and instant(before["at"])<=times[0] and instant(after["at"])>=instant(data["accept"]["at"])
                and after.get("afterReply") is True,"需两队同一主人代理角色和接受后的成员回执")
        last=invite_roster(target,after)
        if leader==keep:
            result["replaced_own"]=bool(last and last["kind"]=="player" and last["member_key"]==subject)
        else:
            result["other_kept"]=bool(last and last["kind"]=="clone" and last["owner"]==subject
                                      and last["member_key"]==clone["member_key"])
    return result



def waiting_result(rule, data):
    sample=data["waiting"]
    require(sample.get("target")==rule["subject"] and sample.get("team_key")==rule["room"],
            "请确认原队伍和对应目标")
    return waiting_layers(sample)


def appearance_team_result(rule, data):
    # 原队返回和重新建队分开取证。重邀只是定位刷新时机，不能替代重邀前的席位。
    fields=[k for k in ("avatar","gender") if k in rule]
    same=rule["path"]=="return"
    require(all(data.get(k) is True for k in ("authorized","testDeployment","controlled"))
            and data.get("renameRequested") is False,"需受控测试角色，改名请单列")
    before=data["before"]
    last=None
    shots=set()
    result={}
    def sample(row):
        nonlocal last
        at=instant(row["at"])
        require((last is None or last<at) and all(row[k]==rule[k] for k in ("zone","role_key","partner","version"))
                and text(row["proof"]) and row["proof"] not in shots,"请依次核实同版、同服、同一角色和成员的独立回执")
        last=at
        shots.add(row["proof"])
    def seat(row):
        seats=lineup(row)
        pick=[m for m in seats.values() if m["member_key"]==rule["partner"]]
        require(text(row["team_key"]) and row["mode"]==rule["mode"] and len(pick)==1
                and pick[0]["virtual"] and pick[0]["kind"]=="exclusive","未确认当前队伍和专属席位")
        return pick[0]
    def compare(row,target,key):
        views=dict(profile=row["profile"],listing=row["listing"],seat=seat(row))
        for name,values in views.items():
            require(all(text(values.get(k)) for k in fields),"资料、列表或席位字段不完整")
            result[key+"_"+name]=all(values[k]==target[k] for k in fields)
            for k in fields:
                result[key+"_"+name+"_"+k]=values[k]==target[k]
    sample(before)
    original=before["profile"]
    require(all(text(original.get(k)) and before["listing"][k]==original[k]!=rule[k] for k in fields),
            "修改前先核实资料和列表，仅验收确实改动的字段")
    room=before["team_key"]
    if same:
        first=seat(before)
        require(all(first[k]==original[k] for k in fields),"原队修改前的资料不一致")
    else:
        require(room is None and before["members"]==[],"新队对照需先确认未组队")
    for phase,target in (("edit",rule),("restore",original)):
        step=data[phase]
        save,observed=step["save"],step["observed"]
        sample(save)
        require(type(save["code"]) is int and save["code"]==0 and all(save["values"][k]==target[k] for k in fields),
                "需核对本次实际提交值和保存成功回码，保存失败另测")
        sample(observed)
        if save["team_key"] is not None:
            require(room and save["team_key"]==room==observed["team_key"] and save["away"] is True
                    and observed["action"]=="return","需暂离后直接返回原队的记录")
        else:
            require(not same and save["away"] is False and observed["action"]=="create"
                    and observed["team_key"]!=room,"需保存后新建队伍，不能复用旧队或重邀结果")
            room=observed["team_key"]
        compare(observed,target,phase)
        if "reinvite" in step:
            again=step["reinvite"]
            sample(again)
            require(again["team_key"]==room and again["action"]=="reinvite" and again["removed"] is True,
                    "移出重邀须在同一队伍复核")
            compare(again,target,phase+"_reinvite")
    return result


def combo_skill_result(rule, data):
    # 从本次实际开放的玩法模板取技能。双方可由同端同场记录核对，战斗栏只看本人。
    owner,partner=rule["role_key"],rule["partner"]
    runtime=data["runtime"]
    require(runtime["version"]==rule["version"] and runtime["zone"]==rule["zone"]
            and runtime["mode"]==rule["mode"] and text(runtime["proof"]),"先核实当前服、玩法和实机模板")
    templates={}
    for row in runtime["comboTemplates"]:
        if row["mode"]!=rule["mode"]:
            continue
        require(type(row["open"]) is bool,"开放状态不明")
        if not row["open"]:
            continue
        ids=row["comboSkillsTid"]
        require(text(row["tid"]) and row["tid"] not in templates and isinstance(ids,list)
                and ids and all(type(n) is int and n>0 for n in ids),"开放模板或技能列表不完整")
        templates[row["tid"]]=ids
    require(rule["template"] in templates and data["pick"]["template"]==rule["template"],
            "当前玩法未开放所选模板或实际选用模板不符")
    ids=templates[rule["template"]]
    if rule["part"]=="other":
        require(len(set(ids))>1,"条件不足，所选开放模板只有一种技能，未覆盖另一子技能")
    if len(set(ids))==1:
        expected={owner:ids[0],partner:ids[0]}
    else:
        expected=rule.get("assignment",{})
        require(set(expected)=={owner,partner} and all(type(n) is int and n in ids for n in expected.values())
                and len(set(expected.values()))==2 and text(rule.get("assignmentProof")),
                "多技能须按当版分配依据明确双方技能，不能按列表顺序猜测")
    icons={who:runtime["icons"][str(tid)] for who,tid in expected.items()}
    require(all(text(x) for x in icons.values()),"缺少实际技能图标对照")
    stages=("before","pick","loading","bar","settlement","restored")
    last=None
    proofs=set()
    result=dict(open_counts=[len(v) for v in templates.values()],skill_count=len(ids))
    for name in stages:
        frame=data[name]
        at=instant(frame["at"])
        require((last is None or last<at) and all(frame[k]==rule[k] for k in ("mode","role_key","zone"))
                and text(frame["proof"]) and frame["proof"] not in proofs,"需按原玩法逐阶段独立取证")
        proofs.add(frame["proof"])
        last=at
        if name in ("before","restored"):
            require(text(frame["choice"]),"缺少原组合技或恢复回读")
            continue
        require(frame["battle_key"]==rule["battle_key"],"不同对局不能拼接组合技证据")
        if name=="bar":
            require(frame["panel"]=="battle-bar" and frame["visible"] is True and frame["member_key"]==owner,
                    "核实本人实战技能栏")
            rows=[frame]
        else:
            rows=frame["members"]
            require(len(rows)==2 and {m["member_key"] for m in rows}=={owner,partner},"需同场双人席位")
        ok=True
        for m in rows:
            who=m["member_key"]
            if name=="settlement":
                # 有些结算页仅能互证同局双方。不能替没有展示的技能补值。
                if (("comboSkill" in m and m["comboSkill"]!=expected[who])
                        or ("icon" in m and m["icon"]!=icons[who])):
                    ok=False
                continue
            if name in ("pick","loading"):
                units=m["controllableUnitList"]
                require(isinstance(units,list) and units,"缺少该席位首个可控单位")
                skill=units[0]["comboSkill"]
            else:
                skill=m["comboSkill"]
            require(type(skill) is int and skill>0 and text(m["icon"]),"缺少实际组合技或可见图标")
            if skill!=expected[who] or m["icon"]!=icons[who]:
                ok=False
        result[name]=ok
    result["restored"]=data["restored"]["choice"]==data["before"]["choice"]
    return result


def team_switch_result(rule, data):
    # 分开核对发卡、收卡、原队变化和实际入队。邀请回执只作本次响应记录。
    sender,receiver,*others=rule["sides"]
    leader,subject,room=rule["leader"],rule["subject"],rule["room"]
    teamed=rule["origin"]!="idle"
    require(all(data.get(k) is True for k in ("authorized","controlled","testDeployment")),
            "只核验本轮已授权测试角色")
    trace=data["sent"]["invite"]
    def event(key,side):
        row=data[key]
        require(text(trace) and row["invite"]==trace and row["side"]==side and row["leader"]==leader
                and row["subject"]==subject and row["team_key"]==room,"发卡、收卡与回包须对应同一次邀请")
        return instant(row["at"])
    sent=event("sent",sender)
    card=event("card",receiver)
    accept=event("accept",receiver)
    reply=event("reply",receiver)
    require(sent<=card<=accept<=reply and data["sent"]["sent"] is True
            and data["card"]["visible"] is True and text(data["card"]["shot"])
            and data["accept"]["clicked"] is True and data["reply"]["method"]=="reply-invite"
            and type(data["reply"]["code"]) is int,"缺少按时序确认的邀请卡、同意操作或对应回码")
    if teamed:
        banner=data["banner"]
        opened=event("banner",receiver)
        require(sent<=instant(banner["shownAt"])<=opened<=card and opened<instant(banner["expiresAt"])
                and banner["visible"] is True and banner["clicked"] is True and isinstance(banner["senders"],list)
                and banner["senders"].count(leader)==1 and banner["bound"]==leader,
                "需在提示有效期内按唯一受控邀请人打开对应邀请卡")
    tip=data["tip"]
    require(accept<=event("tip",receiver) and tip["observed"] is True and text(tip["shot"])
            and tip["shot"]!=data["card"]["shot"] and isinstance(tip["text"],str)
            and tip["visible"] is bool(tip["text"].strip()),"未核实同意后的实际提示，漏拍不能作无提示")

    def roster(row):
        if row["team_key"] is None:
            require(row["members"]==[],"无队时须确认成员为空")
            return None,()
        require(text(row["team_key"]),"缺少队号")
        seats=lineup(row)
        return row["team_key"],tuple(sorted((i,m["member_key"],m["virtual"]) for i,m in seats.items()))
    def frame(key):
        snap=data[key]
        roles={sender:leader,receiver:subject}
        if others:
            roles[others[0]]=rule["mate"]
        for side,role in roles.items():
            row=snap[side]
            require(row["side"]==side and row["role_key"]==role and text(row["shot"]),
                    "需逐端回读原角色及成员席位")
            when=instant(row["at"])
            if key=="before":
                require(when<=sent,"发卡前先记录两队")
            elif key=="ready":
                require(card<=when<=accept,"同意前须重新核实空位")
            else:
                require(when>=reply and row["afterReply"] is True,"须在对应回包后重新核队伍")
        target=invite_roster(rule,snap[sender])
        origin=roster(snap[receiver])
        peer=roster(snap[others[0]]) if others else None
        return target,origin,peer
    full,old,peer=frame("before")
    seat,ready,partner=frame("ready")
    final,received,other=frame("final")
    require(full and full["member_key"]!=subject and full.get("owner")!=subject and old==ready and peer==partner,
            "需原满队与队外真人。本人替换自己分身另测，原队不能提前变化")
    if teamed:
        require(text(old[0]) and old[0]!=room and len(old[1])==2 and {x[0] for x in old[1]}=={1,2},
                "未核实受邀人原双人队")
        pos=0 if rule["origin"]=="leader" else 1
        require(old[1][pos][1]==subject and not old[1][pos][2],"队长或队员身份不符")
        mate=old[1][1-pos]
        require((mate[2] and not others and pos==0) or
                (not mate[2] and others and mate[1]==rule["mate"] and peer==old),
                "原队友为真人时须单独核实其队号和席位")
    else:
        require(old==(None,()),"空闲对照不能已有队伍")
    def same(m):
        return bool(m and all(m.get(k)==full.get(k) for k in ("kind","owner","member_key","virtual")))
    released=rule["target"]=="released"
    require((seat is None) if released else same(seat),"发卡后至同意前的席位变化与用例不符")
    joined=bool(final and final["kind"]=="player" and final["member_key"]==subject
                and received==roster(data["final"][sender]))
    kept=received==old and other==peer
    return dict(code=data["reply"]["code"],notice=tip["text"],joined=joined,origin_kept=kept,
                target_kept=same(final),lost_origin=teamed and not kept and not joined)


def ranked_entry_result(rule, data):
    # 先分流排位初始化和信用门槛，再核同次建队的两个画面。未读到透明度时不得补零。
    require(data["role_key"]==rule["role_key"] and data["zone"]==rule["zone"] and data["mode"]==rule["mode"]
            and text(data["attempt"]) and type(data["initialized"]) is bool and text(data["creditProof"])
            and text(data["initProof"])
            and all(type(data[k]) is int and data[k]>=0 for k in ("credit","requiredCredit"))
            and type(data["joined"]) is bool,"需同一目标的排位初始化、当前信誉、当版要求与建队回执")
    reason="uninitialized" if not data["initialized"] else (
        "credit" if data["credit"]<data["requiredCredit"] else "ready")
    require(reason==rule["gate"],"本次初始化或信誉条件与用例不符，不能判入队后的画面")
    result=dict(gate=reason,joined=data["joined"])
    if not data["joined"]:
        require(data["team_key"] is None and data["members"]==[] and text(data["responseProof"]),
                "未建队须核对空队伍和实际拦截回执")
        if "code" in data:
            require(type(data["code"]) is int,"返回码须为实际数值")
            result["code"]=data["code"]
        return result
    require(text(data["team_key"]) and text(data["joinedAt"]) and len(data["frames"])==2,"需同队的两次独立观察")
    shots=set()
    for sec,frame in zip((3,6),data["frames"]):
        require(all(frame[k]==data[k] for k in ("role_key","zone","mode","attempt","team_key"))
                and sec<=(instant(frame["at"])-instant(data["joinedAt"])).total_seconds()<sec+1
                and text(frame["shot"]) and frame["shot"] not in shots,
                "按同次入队后 3 秒、6 秒独立取证")
        seats=lineup(frame)
        require(set(seats)=={1,2} and seats[1]["member_key"]==rule["role_key"]
                and seats[2]["virtual"] and seats[2]["kind"]=="exclusive"
                and seats[2]["member_key"]==rule["partner"],"需核实本次排位队的双方和专属席位")
        shots.add(frame["shot"])
        for key in ("team","space"):
            panel=frame[key]
            require(type(panel["active"]) is bool and type(panel["onScreen"]) is bool,
                    "需分别核实面板激活及实际画面")
            if panel["active"]:
                alpha=panel["alpha"]
                require(type(alpha) in (int,float) and 0<=alpha<=1,"未读到有效 CanvasGroup.alpha，重新核实组件")
            else:
                alpha=None
            result[key+str(sec)]=panel["onScreen"]
            result[key+"_alpha"+str(sec)]=alpha
            result[key+"_consistent"+str(sec)]=(panel["active"] and alpha>0)==panel["onScreen"]
    return result


def client_build_status(spec, report):
    # 构建、部署和本端就绪分别取证。只看本轮已有回执，不连接工程或服务器。
    target = spec["clientBuild"]
    revision = target["revision"]
    batch = report.get("clientBuild",{})
    deploy = batch.get("deploy",{})
    expected = dict(zone=target["zone"],branch=target["branch"],revision=revision,
                    build=spec["deployment"],version=spec["version"])
    matched = text(deploy.get("proof")) and all(deploy.get(k)==v for k,v in expected.items())
    deployed = matched and deploy.get("result")=="SUCCESS" and deploy.get("serverReady") is True
    included = matched and deploy.get("fixIncluded") is True
    clients = {}
    for side,entry in batch.get("clients",{}).items():
        sync = entry.get("sync",{})
        runtime = entry.get("runtime",{})
        low,high = sync.get("low"),sync.get("high")
        updated = (sync.get("phase")=="verified" and sync.get("branch")==target["branch"]
                   and text(sync.get("uuid")) and type(low) is int and type(high) is int
                   and low==high==sync.get("revision")==revision and isinstance(sync.get("actual"),dict)
                   and isinstance(sync.get("files"),dict) and isinstance(sync.get("keys"),list)
                   and all(text(sync["files"].get(k,{}).get("after")) for k in sync["keys"]))
        if "copy" in entry:
            copy = entry["copy"]
            updated = (updated and copy.get("phase")=="copy_verified" and copy.get("revision")==revision
                       and copy.get("branch")==target["branch"] and copy.get("keys")==sync["keys"]
                       and copy.get("checked")==len(sync["files"]))
        running = (all(runtime.get(k)==v for k,v in expected.items()) and text(runtime.get("proof"))
                   and runtime.get("resourcesVerified") is True and runtime.get("side")==side)
        current = dict(low=low,high=high,updated=updated,runtime_verified=running,
                       ready=deployed and included and updated and running)
        if sync.get("phase")=="blocked":
            current.update(reason=sync.get("reason","sync_blocked"),retry=False)
            current["codes"] = [code for code in sync.get("codes",[]) if text(code)
                                and len(code)==7 and code[0]=="E" and code[1:].isdigit()]
        clients[side] = current
    return dict(build=spec["deployment"],zone=target["zone"],target=revision,deployed=deployed,
                fix_included=included,clients=clients)


def retest_blocked(item):
    return (item.get("phase") in ("replay","virtual","blocked","preparation")
            or item.get("liveFrame") is False or item.get("close_allowed") is False or text(item.get("blocked")))


CHECKS={"popup":popup_result,"profile":profile_result,"ticket":ticket_result,
        "settlement":settlement_result,"threshold":threshold_result,
        "partner_access":partner_access_result,"recovery":recovery_result,
        "seat_refresh":seat_refresh_result,"invite_retry":invite_retry_result,
        "team_switch":team_switch_result,"ranked_entry":ranked_entry_result,
        "appearance_team":appearance_team_result,"combo_skill":combo_skill_result,
        "waiting":waiting_result,"movement":movement_result}
MULTI_SIDES={"settlement":2,"threshold":2,"partner_access":3,"recovery":2,
             "seat_refresh":2,"invite_retry":3,"team_switch":2}


def plan(spec, archive=None):
    for field in ("feature","round","version"):
        require(text(spec.get(field)), "缺少本轮 "+field)
    if spec.get("notBefore"):
        instant(spec["notBefore"])
    if "clientBuild" in spec:
        target = spec["clientBuild"]
        require(text(spec.get("deployment")) and isinstance(target,dict) and text(target.get("zone"))
                and text(target.get("branch")) and target["branch"].startswith("^/")
                and type(target.get("revision")) is int and target["revision"]>0,
                "工程复测需构建标识、目标服、SVN 分支和构建修订")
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
        if "check" in row:
            rule=row["check"]
            require(row["mode"]!="virtual" and isinstance(rule,dict) and rule.get("type") in CHECKS,
                    "实测检查方式无效 "+key)
            if rule["type"] in MULTI_SIDES:
                count=MULTI_SIDES[rule["type"]]
                if rule["type"]=="team_switch" and "mate" in rule:
                    count+=1
                require(row["mode"]=="multi" and len(sides)==count,
                        "需按对照角色分别指定各端 "+key)
            fields={"popup":("target","opportunity"),"profile":("page","control","subject"),
                    "ticket":("room",),"settlement":("battle","relation"),"threshold":("relation",),
                    "partner_access":(),"recovery":("battle","relation"),
                    "seat_refresh":("room","member","kind","direction"),
                    "team_switch":("room","leader","subject","origin","target"),
                    "ranked_entry":("zone","role_key","partner","mode","gate"),
                    "waiting":("room","subject"),
                    "invite_retry":("subject","leader","other","room","otherRoom","sendEvent"),
                    "appearance_team":("zone","role_key","partner","mode","path"),
                    "combo_skill":("zone","role_key","partner","mode","battle_key","template","part"),
                    "movement":("zone","role_key","battle_key","page")}
            if rule["type"]=="popup" and rule.get("opportunity")=="login":
                require(text(rule.get("trigger")) or type(rule.get("trigger")) is int,
                        "登录邀请须指定本轮触发事件 "+key)
            if rule["type"]=="seat_refresh":
                require(type(rule.get("seat")) is int and rule["seat"]>0 and rule.get("direction") in ("join","leave")
                        and rule.get("kind") in ("exclusive","clone","player"),
                        "需指定实际观察席位、成员类型、组队或离队 "+key)
                if rule["kind"]=="player":
                    require(type(rule.get("friend")) is bool and {"before_ok","after_ok"}<=set(row["expect"]),
                            "真人对照须指定好友关系并核对推送前后两帧 "+key)
            require(all(text(rule.get(k)) for k in fields[rule["type"]]),"实测检查范围不完整 "+key)
            if rule["type"]=="team_switch":
                require(rule["origin"] in ("idle","leader","member") and rule["target"] in ("full","released")
                        and rule["leader"]!=rule["subject"] and {"joined","origin_kept","target_kept","notice"}<=set(row["expect"]),
                        "须指定发卡时原队身份、同意时是否腾位并核对双方队伍 "+key)
                if "mate" in rule:
                    require(rule["origin"]!="idle" and text(rule["mate"])
                            and rule["mate"] not in (rule["leader"],rule["subject"]),"原真人队友需要独立端 "+key)
                else:
                    require(rule["origin"]!="member","真人队员缺少原队长的观察端 "+key)
            if rule["type"] in ("appearance_team","combo_skill"):
                require(row["mode"]=="single" and rule["role_key"]!=rule["partner"],"需指定本人和另一席位 "+key)
                if rule["type"]=="appearance_team":
                    fields=[k for k in ("avatar","gender") if k in rule]
                    require(rule["path"] in ("return","new") and fields and all(text(rule[k]) for k in fields)
                            and "nickname" not in rule and all(p+"_"+v in row["expect"]
                            for p in ("edit","restore") for v in ("profile","listing","seat")),
                            "需分别验原队或新队的资料、列表、席位及恢复结果，不代验昵称 "+key)
                else:
                    require(rule["part"] in ("current","other") and
                            {"pick","loading","bar","settlement","restored"}<=set(row["expect"]),
                            "按当前技能和另一子技能分项核对选人至恢复 "+key)
            if rule["type"]=="ranked_entry":
                require(row["mode"]=="single" and rule["gate"] in ("uninitialized","credit","ready")
                        and type(row["expect"].get("joined")) is bool
                        and rule["partner"]!=rule["role_key"],"需指定排位前置条件和实际入队预期 "+key)
            if rule["type"]=="invite_retry":
                require(len({rule[k] for k in ("subject","leader","other")})==3 and rule["room"]!=rule["otherRoom"]
                        and rule["sendEvent"] in ("EventTriggerProxy.onPointerClick","Button.onClick")
                        and {"joined","replaced_own","other_kept"}<=set(row["expect"]),
                        "多队邀请须指定三名角色、两个队号并核对主人和两队最终席位 "+key)
        if "preconditions" in row:
            conditions=row["preconditions"]
            require(row["mode"]!="virtual" and isinstance(conditions,dict) and conditions and
                    all(text(k) and v is not None for k,v in conditions.items()),"请核对实测前置条件 "+key)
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
    observations = {}
    first_rolls = {}
    require("clientBuild" in spec or "clientBuild" not in report,"回执含工程版本，须先核对本轮目标")
    build = client_build_status(spec,report) if "clientBuild" in spec else None
    for row in rows:
        key = row["id"]
        item = results.get(key)
        if item is None:
            groups["未测"].append(key)
            continue
        if item.get("phase")=="preparation":
            groups["仅准备"].append(key)
            continue
        if text(item.get("blocked")) or item.get("phase")=="blocked" or item.get("close_allowed") is False:
            observations[key]=dict(blocked=item.get("blocked") or "本轮实测阻塞，保留待复测",close_allowed=False)
            groups["阻塞"].append(key)
            continue
        if row["mode"]!="virtual" and (item.get("phase")=="replay" or item.get("liveFrame") is False):
            observations[key]=dict(blocked="仅回放已有记录，没有本轮实际画面，保留待复测",
                                   phase="replay",liveFrame=False,close_allowed=False)
            groups["阻塞"].append(key)
            continue
        if build and row["mode"] in ("single","multi"):
            sides = row["sides"] if row["mode"]=="multi" else [item.get("side")]
            frames = item.get("frames",{})
            if not all(text(side) and build["clients"].get(side,{}).get("ready") for side in sides):
                observations[key]=dict(blocked="部署、本机整版更新或运行版本未核实，保留待复测",close_allowed=False)
                groups["阻塞"].append(key)
                continue
            if (not isinstance(frames,dict) or not all(text(frames.get(side)) for side in sides)
                    or len({frames[side] for side in sides})!=len(sides)):
                observations[key]=dict(blocked="缺少各端本轮实际画面，保留待复测",close_allowed=False)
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
        # 前置条件须另有实测值，不能拿结果倒推是否满足。
        if "preconditions" in row:
            observed=item.get("preconditions")
            ready=ready and isinstance(observed,dict) and all(
                k in observed and json.dumps(observed[k],sort_keys=True)==json.dumps(v,sort_keys=True)
                for k,v in row["preconditions"].items())
        if ready and "check" in row:
            rule=row["check"]
            try:
                if rule["type"] in ("appearance","appearance_team","combo_skill"):
                    rule=dict(rule,version=spec["version"])
                if rule["type"] in MULTI_SIDES:
                    rule=dict(rule,sides=row["sides"])
                    require(len(set(evidence[s] for s in rule["sides"]))==len(rule["sides"]),"各端需分别取证")
                if rule["type"]=="threshold" and isinstance(actual,dict) and "edits" in actual:
                    require(actual["edits"].get("thirdEvidence") not in evidence.values(),"第三人关系须另取证")
                sample=actual
                actual=CHECKS[rule["type"]](rule,sample)
                if rule["type"]=="popup" and actual.get("first_login") is True:
                    # 同一 Play 的多条验收项只记一次。重复首抽仅作采样提示。
                    group=(sample["role_key"],rule["target"],rule["trigger"],actual["chance"],actual["maximum"],actual["roll"])
                    first_rolls.setdefault(group,{}).setdefault(sample["play"],key)
                # 旧清单的简版结算仍能核对累计值，同场重连和接管时也不计入正常奖励。
                if rule["type"]=="settlement":
                    conditions=item.get("preconditions",{})
                    if conditions.get("reconnected") is True and conditions.get("takenOver") is True:
                        actual.pop("normal_scores",None)
                        actual["display_only"]=True
                observations[key]={k:v for k,v in actual.items() if k!="notice"}
            except (KeyError,TypeError,ValueError,AttributeError) as exc:
                observations[key]=dict(blocked=str(exc) if isinstance(exc,ValueError) else "缺少对应回执")
                ready=False
        if not ready or not isinstance(actual,dict) or not set(row["expect"])<=set(actual):
            groups["阻塞"].append(key)
            continue
        mismatch = [k for k,v in row["expect"].items() if
                    json.dumps(v,sort_keys=True)!=json.dumps(actual[k],sort_keys=True)]
        if mismatch:
            differences[key] = mismatch
        groups[("虚拟" if virtual else "")+("差异" if mismatch else "通过")].append(key)
    result=dict(groups=groups,differences=differences,all_verified=len(groups["通过"])==len(rows))
    if build:
        result["clientBuild"]=build
    if observations:
        result["observations"]=observations
    repeated=[list(ids.values()) for ids in first_rolls.values() if len(ids)>1]
    if repeated:
        result["repeated_first_rolls"]=repeated
    return result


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
