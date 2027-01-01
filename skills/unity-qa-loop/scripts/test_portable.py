"""只用临时目录和合成消息验证换机依赖，不需要启动编辑器。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import dual_probe
import feature_cases as cases
import virtual_smoke


class PortableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="双端 QA ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root/"pair.json"
        self.spec = {}
        for i,key in enumerate(dual_probe.SIDES):
            project = self.root/("客户端 "+key)
            (project/"Assets").mkdir(parents=True)
            (project/"ProjectSettings").mkdir()
            (project/"ProjectSettings"/"ProjectVersion.txt").write_text("test",encoding="utf-8")
            self.spec[key] = dict(project=project.name, pid=i+1, port=18000+i)

    def pair(self):
        self.config.write_text(json.dumps(self.spec),encoding="utf-8-sig")
        return dual_probe.pair(self.config)[1]

    def test_separate_projects(self):
        clients = self.pair()
        self.assertEqual(dual_probe.both(clients,lambda k,u:u.project.name),
                         {"A":"客户端 A","B":"客户端 B"})

    def test_same_endpoint(self):
        for field in ("project","pid","port"):
            with self.subTest(field=field):
                original = self.spec["B"][field]
                self.spec["B"][field] = self.spec["A"][field]
                with self.assertRaises(ValueError):
                    self.pair()
                self.spec["B"][field] = original

    def test_unconfigured(self):
        self.spec["B"]["port"] = 0
        with self.assertRaises(ValueError):
            self.pair()

    def test_blocked_peer(self):
        clients = self.pair()
        for key, u in clients.items():
            u.bridge = Mock(return_value=dict(playing=True,paused=key=="B",compiling=False))
        with self.assertRaisesRegex(ValueError,"B "):
            dual_probe.both(clients,dual_probe.status)

    def test_real_lua_engines(self):
        result = virtual_smoke.verify(19,15)
        self.assertEqual(result["checks"],30)
        self.assertEqual(result["versions"],["Lua 5.1","Lua 5.4"])

    def test_serial_three_instances_and_secondary_dirty_scene(self):
        project = self.root/"客户端 C"
        (project/"Assets").mkdir(parents=True)
        (project/"ProjectSettings").mkdir()
        (project/"ProjectSettings"/"ProjectVersion.txt").write_text("test",encoding="utf-8")
        self.spec["C"] = dict(project=project.name,pid=3,port=18002)
        for key in ("pid","port","project"):
            before = self.spec["C"][key]
            self.spec["C"][key]=self.spec["A"][key]
            with self.assertRaises(ValueError):
                dual_probe.pair(self.config,self.spec,("A","B","C"))
            self.spec["C"][key]=before
        clients = dual_probe.pair(self.config,self.spec,("A","B","C"))[1]
        calls = []
        scenes = [True,False,True,False]
        def read(key,op="status",**args):
            calls.append(key)
            if op=="cs":
                return 2 if args["path"].endswith(".sceneCount") else False
            if op=="batch":
                self.assertEqual(len(args["ops"]),4)
                return [dict(ok=True,data=x) for x in scenes]
            self.assertEqual(op,"status")
            return dict(scene="Boot",port=clients[key].port,playing=key!="C",paused=False,compiling=False)
        for key,u in clients.items():
            u.bridge = lambda *a,k=key,**kw:read(k,*a,**kw)
            u.scene = Mock(return_value=dict(name="Boot",isLoaded=True,isDirty=False))
        result = dual_probe.serial(clients,"C")
        self.assertEqual(calls,sorted(calls))
        self.assertTrue(result["C"]["checked_for_close"])
        self.assertFalse(result["A"]["checked_for_close"])
        scenes[3]=True
        with self.assertRaisesRegex(ValueError,"未保存"):
            dual_probe.serial(clients,"C")
        with self.assertRaisesRegex(ValueError,"Play"):
            dual_probe.serial(clients,"B")
        calls.clear()
        clients["B"].scene.return_value["isLoaded"]=False
        with self.assertRaisesRegex(ValueError,"B "):
            dual_probe.serial(clients)
        self.assertNotIn("C",calls)

    def recovery_receipt(self):
        identity=dict(project="client",branch="trial",pid=7,startedTicks="123",mcpPort=8010)
        state=dict(identity,mcpOwned=True,mcpReady=True,compiling=False,updating=False,reloading=False,paused=False)
        dest=dict(scene="Lobby",panel="Main",role_key="user",zone="zone")
        return dict(controlled=True,existingInstance=True,settingsChanged=False,extraLaunches=0,
                    expected=dict(identity,**dest,bootScene="Boot",port=8011),
                    before=dict(state,port=8011,scene="Boot",playing=False,changingPlay=False,clean=True,
                                loggedIn=False,inBattle=False,bridgeListening=False,otherBridgePorts=[],
                                shortcutReadable=True),
                    refresh=dict(via="MCP",pid=7,mcpPort=8010,scope="scripts",compile="request",
                                 count=1,reloadComplete=True,bridgeReadyBeforePlay=True),
                    afterPlay=dict(state,**dest,port=8011,rebound=False,portOwned=True,bridgeListening=True,
                                   lua=True,playing=True,panelVisible=True,testDeployment=True,
                                   verified_user=True,frames=[5,8]))

    def test_recovery_preflight_and_rebound_are_separate(self):
        data=self.recovery_receipt()
        result=dual_probe.review_recovery(data)
        self.assertEqual(result,dict(phase="play_verified",port_changed=False))
        data["afterPlay"].update(port=8012,rebound=True)
        self.assertTrue(dual_probe.review_recovery(data)["port_changed"])
        data.pop("afterPlay")
        data.pop("refresh")
        self.assertTrue(dual_probe.review_recovery(data)["live_recheck_required"])

    def test_recovery_blocks_live_editor_shared_shortcuts_or_redundant_refresh(self):
        for field,change in (("before",dict(bridgeListening=True)),("before",dict(otherBridgePorts=[8012])),
                ("before",dict(shortcutReadable=False)),("before",dict(compiling=True)),
                ("before",dict(clean=False)),("before",dict(playing=True)),("before",dict(inBattle=True)),
                ("before",dict(mcpOwned=False)),("before",dict(branch="old")),("before",dict(scene="Other")),
                ("before",dict(project="other")),("refresh",dict(count=2)),("refresh",dict(via="desktop")),
                ("refresh",dict(scope="all")),("refresh",dict(bridgeReadyBeforePlay=False))):
            data=self.recovery_receipt()
            data[field].update(change)
            with self.subTest(field=field,change=change),self.assertRaises(ValueError):
                dual_probe.review_recovery(data)
        for change in (dict(extraLaunches=1),dict(controlled=False),dict(settingsChanged=True)):
            with self.assertRaises(ValueError):
                dual_probe.review_recovery(dict(self.recovery_receipt(),**change))

    def test_recovery_play_needs_matching_instance_active_panel_and_frames(self):
        for change in (dict(port=8012),dict(pid=9),dict(startedTicks="999"),dict(portOwned=False),
                       dict(bridgeListening=False),dict(mcpPort=3000),dict(role_key="someone"),
                       dict(zone="other"),dict(scene="Boot"),dict(panel="Dialog"),dict(panelVisible=False),
                       dict(verified_user=False),dict(playing=False),dict(lua=False),dict(frames=[5,5]),
                       dict(reloading=True),dict(testDeployment=False),dict(bootError="startup"),dict(tickError="tick")):
            data=self.recovery_receipt()
            data["afterPlay"].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):
                dual_probe.review_recovery(data)

    def test_serial_stops_on_domain_reload(self):
        u = self.pair()["A"]
        u.scene=Mock(return_value=dict(name="Boot",isLoaded=True,isDirty=False))
        state=dict(scene="Boot",port=u.port,playing=False,paused=False,compiling=False)
        u.bridge=Mock(side_effect=[dict(state,domain="1"),False,dict(state,domain="2")])
        with self.assertRaisesRegex(ValueError,"已改变"):
            dual_probe.serial({"A":u})


class FeatureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="功能 QA ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tag = dict(feature="物品合成",version="v2",round="R1")
        self.spec = dict(self.tag,cases=[],notBefore="2026-01-02T00:00:00+08:00")
        self.report = dict(self.tag,results={})

    def add(self,key,mode,**kwargs):
        row = dict(id=key,steps="合成一件",expect={"count":1},mode=mode,**kwargs)
        self.spec["cases"].append(row)
        item = dict(mode=mode,version="v2",phase="acceptance",at=self.spec["notBefore"],
                    evidence="sample.json",actual={"count":1})
        self.report["results"][key] = item
        return item

    def review(self):
        return cases.review(self.spec,cases.plan(self.spec),self.report,self.root)

    def test_priority_matches_only_previous_feature(self):
        self.add("new","single")
        self.add("again","server",old="T-1")
        self.spec["sourceId"]="previous"
        old = dict(sourceId="previous",cases=[{"编号":"T-1","进度":"已通过"}])
        self.assertEqual([x["id"] for x in cases.plan(self.spec,old)],["again","new"])
        with self.assertRaises(ValueError):
            cases.plan(self.spec,dict(old,sourceId="unrelated"))
        old["cases"].append({"编号":"T-2"})
        with self.assertRaises(ValueError):
            cases.plan(self.spec,old)

    def test_single_server_config_and_multiple_roles(self):
        for mode in ("single","server","config"):
            self.add(mode,mode)
        self.assertTrue(self.review()["all_verified"])
        item = self.add("trade","multi",sides=["buyer","seller"])
        item["evidence"]={"buyer":"a"}
        self.assertEqual(self.review()["groups"]["阻塞"],["trade"])
        item["evidence"]["seller"]="b"
        self.assertTrue(self.review()["all_verified"])
        item["actual"]={"count":True}
        self.assertEqual(self.review()["differences"],{"trade":["count"]})

    def test_preparation_is_separate(self):
        x = self.add("claim","single")
        x["at"]="2026-01-01T15:59:59Z"
        self.assertEqual(self.review()["groups"]["仅准备"],["claim"])
        x.update(at=self.spec["notBefore"],phase="preparation")
        self.assertFalse(self.review()["all_verified"])
        x["phase"]="acceptance"
        self.spec["deployment"]="build-2"
        self.assertEqual(self.review()["groups"]["阻塞"],["claim"])
        x["deployment"]="build-2"
        self.assertTrue(self.review()["all_verified"])
        for change in (dict(feature="商城"),dict(round="R0"),dict(version="v1")):
            with self.assertRaises(ValueError):
                cases.review(self.spec,cases.plan(self.spec),dict(self.report,**change))
        x["phase"]="virtual"
        with self.assertRaises(ValueError):
            self.review()

    def build_receipt(self):
        target=dict(zone="dev",branch="^/demo",revision=14)
        self.spec.update(deployment="build-2",clientBuild=target)
        actual=dict(target,build="build-2",version="v2")
        deploy=dict(actual,result="SUCCESS",serverReady=True,fixIncluded=True,proof="deployment")
        runtime=dict(actual,side="A",resourcesVerified=True,proof="runtime")
        sync=dict(phase="verified",branch="^/demo",uuid="repo",low=14,high=14,revision=14,
                  actual={},files={"target.lua":dict(after="checked")},keys=["target.lua"])
        self.report["clientBuild"]=dict(deploy=deploy,clients={"A":dict(sync=sync,runtime=runtime)})
        item=self.add("case","single")
        item.update(side="A",frames={"A":"current"},deployment="build-2")
        return deploy,sync,runtime,item

    def test_deployed_and_auth_blocked_are_separate(self):
        deploy,sync,runtime,item=self.build_receipt()
        sync.clear()
        sync.update(phase="blocked",target=14,low=10,high=10,reason="svn_authentication",codes=["E215004"],retry=False)
        del self.report["clientBuild"]["clients"]["A"]["runtime"]
        self.add("server","server").update(deployment="build-2")
        report=self.review()
        self.assertTrue(report["clientBuild"]["deployed"] and report["clientBuild"]["fix_included"])
        client=report["clientBuild"]["clients"]["A"]
        self.assertEqual((client["high"],client["ready"],client["retry"]),(10,False,False))
        self.assertEqual(client["codes"],["E215004"])
        self.assertEqual(report["groups"]["阻塞"],["case"])
        self.assertEqual(report["groups"]["通过"],["server"])
        self.assertFalse(report["all_verified"] or report["observations"]["case"]["close_allowed"])

    def test_whole_revision_target_and_runtime_are_required(self):
        deploy,sync,runtime,item=self.build_receipt()
        self.assertTrue(self.review()["all_verified"])
        for group,field,value in ((deploy,"serverReady",False),(deploy,"build","build-3"),(deploy,"fixIncluded",False),
                                  (sync,"low",10),(sync,"high",15),(sync,"phase","plan"),(sync,"branch","^/other"),
                                  (sync,"files",{}),(runtime,"version","v1"),(runtime,"resourcesVerified",False),
                                  (runtime,"side","B"),(runtime,"zone","other"),(item,"frames",{})):
            old=group[field]
            group[field]=value
            with self.subTest(field=field):
                self.assertEqual(self.review()["groups"]["阻塞"],["case"])
            group[field]=old
        sync.clear()
        sync.update(revision=14,files={"target.lua":dict(match=True)})
        self.assertFalse(self.review()["clientBuild"]["clients"]["A"]["updated"])

    def test_replay_never_replaces_a_live_frame(self):
        deploy,sync,runtime,item=self.build_receipt()
        for flags in (dict(phase="replay",version="v1"),dict(phase="acceptance",version="v2",liveFrame=False)):
            item.update(flags)
            report=self.review()
            self.assertEqual(report["groups"]["阻塞"],["case"])
            sample=report["observations"]["case"]
            self.assertFalse(sample["close_allowed"] or sample["liveFrame"])
            self.assertIn("没有本轮实际画面",sample["blocked"])

    def test_other_client_copy_needs_its_own_runtime_and_receipt(self):
        deploy,sync,runtime,item=self.build_receipt()
        extra=self.add("pair","multi",sides=["A","B"])
        extra.update(deployment="build-2",frames={"A":"a","B":"b"},evidence={"A":"one","B":"two"})
        clients=self.report["clientBuild"]["clients"]
        self.assertEqual(self.review()["groups"]["阻塞"],["pair"])
        copy=dict(phase="copy_verified",revision=14,branch="^/demo",checked=1,keys=sync["keys"])
        clients["B"]=dict(sync=sync,runtime=dict(runtime,side="B",proof="other"),copy=copy)
        self.assertTrue(self.review()["all_verified"])
        copy["checked"]=0
        self.assertEqual(self.review()["groups"]["阻塞"],["pair"])
        copy["checked"]=1
        extra["frames"]["B"]="a"
        self.assertEqual(self.review()["groups"]["阻塞"],["pair"])

    def test_actual_values_from_saved_output(self):
        item = self.add("reward","config",read={"count":{"path":["items",0,"num"]}})
        self.assertFalse(self.review()["all_verified"])
        file = self.root/item["evidence"]
        file.write_text('{"items":[{"num":2}]}',encoding="utf-8")
        self.assertEqual(self.review()["groups"]["差异"],["reward"])
        row = self.spec["cases"][0]
        row.update(mode="single",read={"label":{"control":"Panel/Count"}},expect={"label":"2"})
        item["mode"]="single"
        data = dict(matches=[dict(path="Panel/Count",text="2")],limit_reached=False)
        file.write_text(json.dumps(data),encoding="utf-8")
        self.assertTrue(self.review()["all_verified"])
        data["matches"]*=2
        file.write_text(json.dumps(data),encoding="utf-8")
        self.assertEqual(self.review()["groups"]["阻塞"],["reward"])

    def test_virtual_independent_feature(self):
        (self.root/"cost.lua").write_text("return {cost=function(n) return n*2 end}",encoding="utf-8")
        for key,version,arg in (("A","5.1",1),("B","5.4",2),("C","5.4",2)):
            self.add(key,"virtual",lua=version,module="cost.lua",method="cost",args=[arg])
            self.spec["cases"][-1]["expect"]={"return":2}
        self.spec["cases"][-1]["method"]="missing"
        self.spec.pop("notBefore")
        rows = cases.plan(self.spec)
        result = cases.replay(self.spec,rows,self.root)
        review = cases.review(self.spec,rows,result)
        self.assertFalse(review["all_verified"])
        self.assertEqual(review["groups"]["虚拟通过"],["A"])
        self.assertEqual(review["groups"]["虚拟差异"],["B"])
        self.assertEqual(review["groups"]["阻塞"],["C"])

    def test_settings_without_game_or_bridge(self):
        self.spec["feature"]=self.report["feature"]="语言设置"
        self.add("language","single",read={"label":{"path":["window","heading"]}})
        row = self.spec["cases"][0]
        row.update(steps="切换语言后关闭并重新打开设置",expect={"label":"设置"})
        file = self.root/"sample.json"
        file.write_text(json.dumps({"window":{"heading":"设置"}}),encoding="utf-8")
        self.assertTrue(self.review()["all_verified"])
        file.write_text(json.dumps({"window":{"heading":"Settings"}}),encoding="utf-8")
        self.assertEqual(self.review()["groups"]["差异"],["language"])
        with self.assertRaises(ValueError):
            cases.replay(self.spec,cases.plan(self.spec),self.root)


if __name__ == "__main__":
    unittest.main()
