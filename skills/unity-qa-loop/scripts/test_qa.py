"""离线演练。使用模拟回执和临时本地 Git 库，不连接 Jenkins、Unity、钉钉和远端仓库。"""
import io
import tempfile
import shutil
from pathlib import Path
import json
import struct
import unittest
from unittest.mock import Mock, patch
import urllib.error

import audit_sheet as sheet
import check_client as verify
import unity_probe as unity
import watch_build as w
import resolve_owner as owner
import check_environment as envcheck


import log_evidence as logs
import session_target as session


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=901, name="901 甲服", test=True),
                     dict(id=902, name="902 乙服", test=True),
                     dict(id=903, name="903 线上", test=False)]

    def test_named_selection_and_override(self):
        old = dict(zone="901", phase="verified", source="branch")
        self.assertEqual(session.target(self.rows, "901", old, "乙服")["zone"], "902")
        self.assertEqual(session.target(self.rows, "901", old, "902 乙服")["action"], "select")
        self.assertEqual(session.target(self.rows, "902", old, "902")["action"], "keep")

    def test_manual_change_replaces_stale_target(self):
        old = dict(zone="901", phase="verified", source="specified")
        self.assertEqual(session.target(self.rows, "902", old),
                         dict(zone="902", source="manual", action="keep"))
        self.assertEqual(session.target(self.rows, "902", old, follow=True)["zone"], "902")
        self.assertEqual(old["zone"], "901")

    def test_not_yet_applied_is_not_a_manual_change(self):
        old = dict(zone="901", phase="saved", source="specified")
        with self.assertRaises(ValueError):
            session.target(self.rows, "902", old)
        self.assertEqual(session.target(self.rows, "902", old, follow=True)["zone"], "902")

    def test_only_verified_branch_test_server(self):
        self.assertEqual(session.target(self.rows, None, branch_zone="902")["source"], "branch")
        for value in ["90", "903", "线上", "未知服", ""]:
            with self.assertRaises(ValueError):
                session.target(self.rows, "901", requested=value)

    def test_ambiguous(self):
        extra = self.rows+[dict(id=908, name="908 乙服", test=True)]
        with self.assertRaises(ValueError):
            session.target(extra, "901", requested="乙服")
        with self.assertRaises(ValueError):
            session.target(self.rows, "901", requested="902", follow=True)

    def test_confirm_checks_actual_server_and_role(self):
        state = dict(zone="901", phase="saved")
        for actual, verified in [("902", True), ("901", False)]:
            with self.assertRaises(ValueError):
                session.confirm(state, actual, verified)
        self.assertEqual(session.confirm(state, "901", True)["phase"], "verified")

    def test_run_scoped_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"a"/"server.json"
            session.write_state(path, dict(zone="901"))
            session.write_state(path, dict(zone="902"))
            self.assertEqual(w.load(path)["zone"],"902")


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)/"project"
        self.log = self.project/"log"
        self.backup = self.log/"backup"
        self.backup.mkdir(parents=True)
        self.out = Path(temp.name)/"evidence"

    def act(self, action="capture", case="QA-001"):
        return logs.evidence(self.project, self.out, case, action)

    def capture(self):
        (self.log/"sample.log").write_bytes(b"sample")
        (self.log/"details.txt").write_bytes(b"ok")
        (self.log/"new.LOG").write_bytes(b"ignore")
        result = self.act()
        for name in ("sample.log","details.txt"):
            shutil.move(self.log/name, self.backup/name)
        return result

    def test_auto_login_rotation_keeps_same_battle_and_hash(self):
        (self.log/"sample.log").write_bytes(b"battleId=71 ready")
        logs.evidence(self.project,self.out,"QA-2","capture","battle-a")
        shutil.move(self.log/"sample.log",self.backup/"sample.log")
        (self.log/"sample.log").write_bytes(b"next login only")
        self.assertEqual(logs.evidence(self.project,self.out,"QA-2","check","battle-a")["phase"],
                         "matched_not_uploaded")
        with self.assertRaises(ValueError):
            logs.evidence(self.project,self.out,"QA-2","check","battle-b")
        (self.backup/"sample.log").write_bytes(b"battleId=72 ready")
        with self.assertRaises(ValueError):
            logs.evidence(self.project,self.out,"QA-2","check","battle-a")

    def test_capture_only_uploadable_logs(self):
        result = self.capture()
        self.assertEqual((result["count"], result["bytes"]), (2,8))
        self.assertEqual(self.act("check")["phase"], "matched_not_uploaded")

    def test_reject_empty_and_all_zero(self):
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.act()
            (self.log/"empty.log").touch()

    def test_reject_changed_same_size(self):
        self.capture()
        (self.backup/"sample.log").write_bytes(b"change")
        with self.assertRaises(ValueError):
            self.act("check")

    def test_reject_changed_batch(self):
        self.capture()
        for name in ("other.log","other.bin"):
            (self.backup/name).write_bytes(b"other")
            with self.assertRaises(ValueError):
                self.act("check")
            (self.backup/name).unlink()
        (self.backup/"sample.log").unlink()
        with self.assertRaises(ValueError):
            self.act("check")

    def test_reject_overwrite_mislabel_and_project_folder(self):
        self.capture()
        with self.assertRaises(ValueError):
            self.act("check", "QA-002")
        (self.log/"more.log").write_bytes(b"next")
        with self.assertRaises(FileExistsError):
            self.act()
        self.out = self.project/"private"
        with self.assertRaises(ValueError):
            self.act()


class WatchTests(unittest.TestCase):
    def setUp(self):
        clean = patch.dict(w.os.environ,{"UNITY_QA_JENKINS_USER":"","UNITY_QA_JENKINS_API_TOKEN":""})
        clean.start()
        self.addCleanup(clean.stop)
        self.p = w.load(Path(__file__).resolve().parents[1]/"assets/profile.example.json")
        w.verify_profile(self.p)
        self.base = {"client":"a","server":"b","cpp":"c","svn":12}
        self.heads = self.base.copy()
        self.status = dict(number=7, building=False, result="SUCCESS", queued=None)
        self.st = {"seen":self.base.copy(), "number":7, "history":[]}
        self.ci = Mock()
        self.ci.info.side_effect = lambda:(self.status.copy(),self.p["params"])
        self.ci.submit.return_value = 42
        self.ci.locate.return_value = None
        self.save = Mock()
        self.delta = Mock(side_effect=lambda p,b,h,d:{k:[v] for k,v in h.items() if b[k]!=v})

    def tick(self, armed=True, probe=None):
        w.cycle(self.p, None, self.st, self.ci, self.save, lambda:armed,
                probe or (lambda p:self.heads.copy()), self.delta)

    def test_observe_and_arm(self):
        self.tick()
        self.heads["server"] = "b1"
        self.tick(False)
        self.assertIn("server",self.st["pending"]["changes"])
        self.ci.submit.assert_not_called()
        self.tick()
        self.tick()
        self.ci.submit.assert_called_once()
        self.assertEqual(self.st["ticket"]["queue"],42)
        self.assertFalse(self.st["history"])

    def test_merge_pending_queue_and_busy(self):
        self.status["queued"]=93
        self.heads["server"]="b1"
        self.tick()
        self.status.update(building=False,queued=93)
        self.heads["cpp"]="c1"
        self.tick()
        self.ci.submit.assert_not_called()
        self.status["queued"]=None
        self.tick()
        self.ci.submit.assert_called_once()
        self.assertEqual(self.st["ticket"]["changes"],{"server":["b1"],"cpp":["c1"]})

    def test_ignore_bot(self):
        self.heads["svn"]=13
        self.delta.side_effect=lambda *a:{}
        self.tick()
        self.ci.submit.assert_not_called()
        self.assertEqual(self.st["seen"]["svn"],13)
        self.assertTrue(w.automated(self.p,"Jenkins@ci","build"))
        self.assertTrue(w.automated(self.p,"builder","[Jenkins][Build] 8"))
        self.assertFalse(w.automated(self.p,"user","fix: Jenkins notification"))

    def test_mixed_svn(self):
        text = ('<log><logentry revision="13"><author>dev</author><msg>change</msg></logentry>'
                '<logentry revision="14"><author>jenkins</author><msg>build</msg></logentry></log>')
        with patch.object(w,"svn",return_value=text):
            self.assertEqual(w.changes(self.p,self.base,dict(self.base,svn=14),None),{"svn":[13]})
            with self.assertRaises(ValueError):
                w.changes(self.p,self.base,dict(self.base,svn=15),None)

    def monitor(self):
        w.cycle(self.p,None,self.st,self.ci,self.save,lambda:True)

    def mock_heads(self, svn_revision=12):
        self.st["seen"].update({key:value*40 for key,value in self.base.items() if key!="svn"})
        self.heads = self.st["seen"].copy()
        self.rev = svn_revision
        def read(*args,cwd):
            key = next(k for k,v in self.p["repos"].items() if v==cwd)
            if self.heads[key] is None:
                raise w.subprocess.TimeoutExpired("git",35)
            return self.heads[key]+"\trefs/heads/"+self.p["branch"]
        def svn(project,*args):
            if args[-1]=="relative-url":
                return self.p["svn_relative"]
            if self.rev is None:
                raise w.subprocess.TimeoutExpired("svn",35)
            if args[0]=="log":
                return '<log><logentry revision="13"><author>dev</author><msg>change</msg></logentry></log>'
            return str(self.rev)
        for name,fn in (("run",read),("svn",svn),("git_inputs",lambda p,k,b,h,d,r:[h])):
            hook=patch.object(w,name,side_effect=fn)
            setattr(self,name+"_mock",hook.start())
            self.addCleanup(hook.stop)

    def test_timeout_on_svn_preserves_git_and_catches_up_once(self):
        self.mock_heads(None)
        with self.assertRaises(w.subprocess.TimeoutExpired):
            w.heads(self.p)
        for i in range(4):
            self.heads["server"]=str(i)*40
            self.monitor()
        self.assertEqual(self.st["unavailable"]["svn"]["attempts"],4)
        self.assertEqual(self.st["seen"]["svn"],12)
        self.assertEqual(self.st["seen"]["server"],"3"*40)
        self.assertEqual(len(self.st["pending"]["changes"]["server"]),4)
        self.ci.submit.assert_not_called()
        self.st=json.loads(json.dumps(self.st))
        self.rev=13
        self.monitor()
        self.assertNotIn("unavailable",self.st)
        self.assertEqual(self.st["ticket"]["changes"]["svn"],[13])
        self.assertEqual(self.st["ticket"]["heads"]["svn"],13)
        self.assertIn("13:13",self.svn_mock.call_args_list[-3].args)
        self.monitor()
        self.ci.submit.assert_called_once()

    def test_git_timeout_does_not_lose_svn_or_other_git(self):
        self.mock_heads(13)
        self.heads.update(client=None,server="d"*40)
        self.monitor()
        self.assertEqual(self.st["seen"]["client"],"a"*40)
        self.assertEqual(self.st["pending"]["changes"],{"server":["d"*40],"svn":[13]})
        self.ci.submit.assert_not_called()
        self.heads["client"]="e"*40
        self.monitor()
        self.assertEqual(self.st["ticket"]["changes"]["client"],["e"*40])
        self.ci.submit.assert_called_once()

    def test_timeout_in_history_and_second_check(self):
        self.mock_heads(13)
        self.heads["server"]="e"*40
        read=self.svn_mock.side_effect
        def fail_log(project,*args):
            if args[0]=="log":
                raise TimeoutError()
            return read(project,*args)
        self.svn_mock.side_effect=fail_log
        self.monitor()
        self.assertEqual(self.st["unavailable"]["svn"]["stage"],"history")
        self.assertEqual(self.st["seen"]["svn"],12)
        self.svn_mock.side_effect=[self.p["svn_relative"],"13",read(None,"log"),self.p["svn_relative"],TimeoutError()]
        self.monitor()
        self.assertEqual(self.st["unavailable"]["svn"]["stage"],"head")
        self.assertEqual(self.st["seen"]["svn"],13)
        self.ci.submit.assert_not_called()
        self.svn_mock.side_effect=read
        self.monitor()
        self.ci.submit.assert_called_once()

    def test_outage_preserves_ticket_and_external_build(self):
        self.mock_heads(None)
        self.st["ticket"]=dict(queue=27,changes={},heads=self.st["seen"])
        self.monitor()
        self.ci.locate.assert_called_once()
        self.status["number"]=8
        self.ci.locate.return_value=dict(number=8,building=False,result="SUCCESS")
        self.monitor()
        self.assertEqual(self.st["history"][0]["number"],8)
        self.rev=13
        self.monitor()
        self.assertEqual(self.st["held"]["possible"],8)
        self.ci.submit.assert_not_called()

    def test_svn_wrong_branch_never_treated_as_source_timeout(self):
        self.mock_heads()
        self.svn_mock.side_effect=None
        self.svn_mock.return_value="^/other"
        with self.assertRaisesRegex(ValueError,"分支不同"):
            self.monitor()
        self.assertNotIn("unavailable",self.st)
        self.ci.submit.assert_not_called()

    def test_timeout_restore_and_reconcile(self):
        self.heads["client"]="a1"
        self.ci.submit.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.tick()
        self.st=json.loads(json.dumps(self.st))
        self.tick()
        self.assertIn("held",self.st)
        self.ci.submit.assert_called_once()
        self.ci.locate.return_value=dict(number=8,building=True,result=None)
        w.resolve(self.st,self.ci,8)
        self.status["number"]=8
        self.tick()
        self.assertFalse(self.st["history"])
        self.ci.locate.return_value=dict(number=8,building=False,result="SUCCESS")
        self.tick()
        self.assertEqual(self.st["history"][0]["event"],"candidate")
        self.ci.submit.assert_called_once()

    def test_external_build_not_auto_pass(self):
        self.heads["cpp"]="c1"
        self.status["number"]=8
        self.tick()
        self.assertEqual(self.st["held"]["reason"],"external")
        self.assertFalse(self.st["history"])
        self.ci.submit.assert_not_called()
        self.status["queued"]=99
        with self.assertRaises(ValueError):
            w.resolve(self.st,self.ci,0)

    def test_drift_between_polls(self):
        self.tick(probe=Mock(side_effect=[dict(self.heads,svn=13),dict(self.heads,svn=14)]))
        self.ci.submit.assert_not_called()
        self.assertEqual(self.st["pending"]["heads"]["svn"],13)

    def test_failure_while_a_new_commit_arrives(self):
        self.heads["client"]="a2"
        self.tick()
        self.status.update(number=8,building=True)
        self.ci.locate.return_value=dict(number=8,building=True,result=None)
        self.heads["server"]="b2"
        self.tick()
        self.ci.locate.return_value=dict(number=8,building=False,result="FAILURE")
        self.status.update(number=8,building=False,result="FAILURE")
        self.tick()
        self.assertEqual(self.st["history"][0]["event"],"failed")
        self.assertEqual(self.st["pending"]["changes"],{"server":["b2"]})
        self.tick()
        self.assertEqual(self.ci.submit.call_count,2)

    def test_overlap_success_needs_proof(self):
        self.heads["client"]="a1"
        self.tick()
        self.heads["server"]="b2"
        self.status.update(number=8,building=True)
        self.ci.locate.return_value=dict(number=8,building=True,result=None)
        self.tick()
        self.ci.locate.return_value=dict(number=8,building=False,result="SUCCESS")
        self.status.update(building=False,result="SUCCESS")
        self.tick()
        self.tick()
        self.assertEqual(self.st["held"]["possible"],8)
        self.ci.submit.assert_called_once()
        w.resolve(self.st,self.ci,8)
        self.assertEqual(len(self.st["history"]),1)
        self.assertEqual(self.st["history"][0]["changes"]["server"],["b2"])
        self.tick()
        self.ci.submit.assert_called_once()

    def test_initial_build_active(self):
        self.st["job"]=dict(self.status,building=True)
        self.heads["cpp"]="c2"
        self.tick()
        self.assertEqual(self.st["held"]["possible"],7)
        self.ci.submit.assert_not_called()
        w.resolve(self.st,self.ci,0)
        self.tick()
        self.ci.submit.assert_called_once()

    def test_build_number_rollback(self):
        self.heads["server"]="b3"
        self.status["number"]=6
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(self.st["seen"], self.base)
        self.ci.submit.assert_not_called()

    def test_verify_job_options(self):
        ci=w.Jenkins(self.p)
        choices=[dict(name=k,choices=[v]) for k,v in self.p["params"].items()]
        payload=dict(buildable=True,displayName="开发分支（qa-feature）",queueItem={"id":42},
                     lastBuild={"number":8, "building":True},
                     property=[dict(parameterDefinitions=choices)])
        ci.get=Mock(return_value=payload)
        info, args=ci.info()
        self.assertEqual(info["queued"],42)
        self.assertEqual(args, self.p["params"])
        payload["displayName"]="开发分支（qa-feature-other）"
        with self.assertRaises(ValueError):
            ci.info()
        payload["displayName"]="开发分支（qa-feature）"
        choices[0]["choices"]=[]
        with self.assertRaises(ValueError):
            ci.info()

    def test_bad_destination(self):
        for k,v in [("branch","master"),("zone","15"),("params",{"BuildAppExt":"device"}),
                    ("jenkins","https://example.invalid/job/one/build?delay=0sec")]:
            with self.assertRaises(ValueError):
                w.verify_profile(dict(self.p,**{k:v}))

    def test_queue_404_lookup_and_wrong_parameters(self):
        ci = w.Jenkins(self.p)
        missing = urllib.error.HTTPError("mock",404,"expired",{},None)
        job = {"number":8,"queueId":42,"building":False,"result":"SUCCESS",
               "actions":[{"parameters":[{"name":k,"value":v} for k,v in self.p["params"].items()]}]}
        ci.get=Mock(side_effect=[missing,{"builds":[{"number":8,"queueId":42}]},job])
        self.assertEqual(ci.locate({"queue":42,"after":7})["number"],8)
        for invalid in (dict(job,queueId=41),dict(job,actions=[])):
            ci.get=Mock(return_value=invalid)
            with self.assertRaises(ValueError):
                ci.locate({"queue":42,"after":7,"number":8})

    def test_submit_and_cutoff(self):
        ci=w.Jenkins(self.p)
        ci.get=Mock(return_value={"crumbRequestField":"Jenkins-Crumb","crumb":"offline"})
        ci.op=Mock()
        with self.assertRaises(ValueError):
            ci.submit(self.p["params"],lambda:False)
        ci.op.open.assert_not_called()
        from unittest.mock import MagicMock
        reply=MagicMock()
        reply.__enter__.return_value=reply
        reply.status=201
        reply.getheader.return_value="/queue/item/21/"
        ci.op.open.return_value=reply
        self.assertEqual(ci.submit(self.p["params"],lambda:True),21)
        request=ci.op.open.call_args.args[0]
        self.assertEqual(request.method,"POST")
        self.assertEqual(w.url.parse_qs(request.data.decode())["BuildAppExt"],["不打包"])
        reply.getheader.return_value="https://other.invalid/queue/item/21/"
        with self.assertRaises(ValueError):
            ci.submit(self.p["params"],lambda:True)


@unittest.skipUnless(shutil.which("git"),"未安装 Git，不能验收提交监听")
class GitHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {k:v for k,v in w.os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="file",GIT_CONFIG_GLOBAL=w.os.devnull,GIT_CONFIG_NOSYSTEM="1")
        clean = patch.dict(w.os.environ,env,clear=True)
        clean.start()
        cls.addClassCleanup(clean.stop)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        cls.repo = cls.root/"local.git"
        w.run("git","init","--bare",str(cls.repo))
        w.run("git","config","uploadpack.allowFilter","true",cwd=cls.repo)
        script = []
        def commit(branch,mark,parent,path,value,author="qa"):
            script.extend([f"commit refs/heads/{branch}",f"mark :{mark}",
                           f"committer {author} <user@example.invalid> 1700000000 +0000",
                           "data 3","fix"])
            if parent:
                script.append(f"from :{parent}")
            if value is None:
                script.append("D "+path)
            else:
                script.extend(["M 100644 inline "+path,"data "+str(len(value.encode())),value])
            script.append("")
        commit("base",1,0,"original","base")
        # 旧侧 20 个独立变更，新侧反序重放后再增加两个真正的改动。
        for i in range(20):
            commit("old",i+2,i+1,"file"+str(i),"original")
            commit("reordered",i+22,i+21 if i else 1,"file"+str(19-i),"original")
        commit("fix",42,41,"file1","changed")
        commit("qa-feature",43,42,"original",None)
        commit("bot",44,41,"bot-only","output","Jenkins")
        commit("mixed",45,43,"generated","data","Jenkins")
        commit("dropped",46,1,"file1","original")
        commit("unrelated",47,0,"original","base")
        commit("later",48,21,"file2","original ")
        commit("both",49,48,"bot-only","output","Jenkins")
        commit("space",50,41,"file2","original ")
        for i in range(300):
            commit("long",51+i,50+i if i else 21,"file3",str(i))
        commit("binary",351,41,"new.bin","\x00\x01")
        w.subprocess.run(["git","fast-import","--quiet"],input=("\n".join(script)+"\n").encode(),
                         cwd=cls.repo,check=True,capture_output=True,timeout=30)
        cls.refs = {name:sha for sha,name in (line.split() for line in w.run(
            "git","for-each-ref","--format=%(objectname) %(refname:short)","refs/heads",cwd=cls.repo).splitlines())}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.p = w.load(Path(__file__).resolve().parents[1]/"assets/profile.example.json")
        self.p.update(branch="qa-feature",repos={"server":self.repo})
        self.st = {"seen":{"server":self.refs["old"],"svn":1},"number":1,"history":[]}
        self.ci = Mock()
        self.ci.info.return_value = (dict(number=1,building=False,queued=None),{})
        self.ci.submit.return_value = 88
        self.ci.locate.return_value = None
        self.events = []

    def tick(self, branch, allowed=True):
        current = dict(server=self.refs[branch],svn=1)
        w.cycle(self.p,self.folder,self.st,self.ci,lambda event,**data:self.events.append((event,data)),
                lambda:allowed,lambda p:current)

    def test_rewrite_real_changes_once(self):
        self.tick("qa-feature")
        self.assertEqual(self.events[0][0],"git-history")
        proof = self.events[0][1]
        self.assertEqual((proof["kind"],proof["left"],proof["right"],proof["files"]),("rewrite",20,22,2))
        self.assertEqual(proof["bases"],[self.refs["base"]])
        self.assertEqual(set(self.st["ticket"]["changes"]["server"]),{self.refs["fix"],self.refs["qa-feature"]})
        self.st = json.loads(json.dumps(self.st))
        self.tick("qa-feature")
        self.ci.submit.assert_called_once()

    def test_only_reorder_and_then_new_input(self):
        self.tick("reordered")
        self.tick("reordered")
        proof = self.events[0][1]
        self.assertEqual(proof["kind"],"same-tree")
        self.assertEqual(proof["oldTree"],proof["newTree"])
        self.assertEqual(self.st["seen"]["server"],self.refs["reordered"])
        self.assertNotIn("pending",self.st)
        self.ci.submit.assert_not_called()
        self.tick("fix")
        self.assertEqual(self.st["ticket"]["changes"],{"server":[self.refs["fix"]]})

    def test_return_to_ancestor_and_missing_inputs(self):
        for name in ("base","unrelated","dropped"):
            with self.subTest(name=name):
                before = json.dumps(self.st)
                with self.assertRaisesRegex(ValueError,"保留原水位"):
                    self.tick(name)
                self.assertEqual(before,json.dumps(self.st))
                self.assertEqual(self.events[-1][1]["decision"],"review")
                self.ci.submit.assert_not_called()

    def test_pending_survives_reorder_and_failed_poll(self):
        self.st["seen"]["server"]=self.refs["base"]
        self.tick("old",False)
        self.tick("reordered",False)
        pending = json.dumps(self.st["pending"])
        with self.assertRaises(ValueError):
            self.tick("base")
        self.assertEqual(json.dumps(self.st["pending"]),pending)
        self.tick("reordered")
        self.assertEqual(len(self.st["ticket"]["changes"]["server"]),20)
        self.assertEqual(self.st["ticket"]["heads"]["server"],self.refs["reordered"])
        self.ci.submit.assert_called_once()

    def test_reorder_keeps_active_ticket(self):
        self.st["seen"]["server"]=self.refs["base"]
        self.tick("old")
        ticket = json.dumps(self.st["ticket"])
        self.tick("reordered")
        self.assertNotIn("pending",self.st)
        self.assertEqual(json.dumps(self.st["ticket"]),ticket)
        self.ci.submit.assert_called_once()

    def test_ignore_generated_changes_in_rewrite(self):
        self.tick("bot")
        self.ci.submit.assert_not_called()
        self.assertEqual(self.events[0][1]["decision"],"skip")

    def test_rewritten_bot_does_not_hide_changes(self):
        self.tick("mixed")
        self.assertEqual(set(self.st["ticket"]["changes"]["server"]),{self.refs["fix"],self.refs["qa-feature"]})

    def test_fast_forward_keeps_human_commit(self):
        self.tick("both")
        self.assertEqual(self.st["ticket"]["changes"]["server"],[self.refs["later"]])

    def test_whitespace_change_is_real(self):
        self.tick("space")
        self.assertEqual(self.st["ticket"]["changes"]["server"],[self.refs["space"]])

    def test_binary_change_is_real(self):
        self.tick("binary")
        self.assertEqual(self.st["ticket"]["changes"]["server"],[self.refs["binary"]])

    def shallow(self):
        local = self.folder/"shallow.git"
        w.run("git","clone","--bare","--depth=1","--branch","qa-feature",self.repo.as_uri(),str(local))
        self.p["repos"]["server"] = local
        return local

    def test_shallow_recovery_only_in_private_cache(self):
        local = self.shallow()
        before = (local/"shallow").read_bytes()
        self.tick("qa-feature")
        self.assertEqual((local/"shallow").read_bytes(),before)
        self.assertFalse((local/"FETCH_HEAD").exists())
        self.assertEqual(self.events[0][1]["depth"],256)
        self.assertEqual(self.events[0][1]["kind"],"rewrite")
        self.ci.submit.assert_called_once()

    def test_shallow_history_missing_does_not_advance(self):
        self.shallow()
        self.st["seen"]["server"]="f"*40
        with self.assertRaisesRegex(ValueError,"保留原水位"):
            self.tick("qa-feature")
        self.assertEqual(self.st["seen"]["server"],"f"*40)
        self.assertEqual(self.events[-1][1]["decision"],"review")
        self.ci.submit.assert_not_called()

    def test_branch_moved_during_fetch(self):
        self.shallow()
        with self.assertRaisesRegex(ValueError,"远端提交改变"):
            self.tick("space")
        self.assertEqual(self.st["seen"]["server"],self.refs["old"])
        self.ci.submit.assert_not_called()

    def test_deepen_without_changing_source(self):
        local = self.shallow()
        self.p["branch"]="long"
        self.tick("long")
        self.assertEqual(len(self.st["ticket"]["changes"]["server"]),300)
        self.assertEqual(self.events[0][1]["depth"],1024)
        self.assertTrue((local/"shallow").is_file())
        self.assertFalse((local/"FETCH_HEAD").exists())
        self.ci.submit.assert_called_once()

    def test_local_old_head_when_remote_has_only_rewrite(self):
        local,remote = self.folder/"old.git",self.folder/"new.git"
        for dest,branch in ((local,"old"),(remote,"qa-feature")):
            w.run("git","clone","--bare","--single-branch","--branch",branch,self.repo.as_uri(),str(dest))
        w.run("git","remote","set-url","origin",remote.as_uri(),cwd=local)
        self.p["repos"]["server"]=local
        self.tick("qa-feature")
        self.assertEqual(w.run("git","rev-parse","HEAD",cwd=local),self.refs["old"])
        self.assertFalse((local/"FETCH_HEAD").exists())
        self.assertEqual(self.events[0][1]["kind"],"rewrite")
        self.assertEqual(self.events[0][1]["files"],2)
        self.ci.submit.assert_called_once()

    def test_incomplete_second_repository_preserves_both_heads(self):
        self.p["repos"]["client"]=self.repo
        self.st["seen"]["client"]=self.refs["old"]
        current = dict(server=self.refs["qa-feature"],client=self.refs["base"],svn=1)
        before = json.dumps(self.st)
        with self.assertRaisesRegex(ValueError,"保留原水位"):
            w.cycle(self.p,self.folder,self.st,self.ci,Mock(),lambda:True,lambda p:current)
        self.assertEqual(json.dumps(self.st),before)
        self.ci.submit.assert_not_called()

    def test_svn_and_rewrite_share_one_request(self):
        current = dict(server=self.refs["qa-feature"],svn=2)
        xml = '<log><logentry revision="2"><author>qa</author><msg>fix</msg></logentry></log>'
        with patch.object(w,"svn",return_value=xml):
            w.cycle(self.p,self.folder,self.st,self.ci,Mock(),lambda:True,lambda p:current)
        self.assertEqual(self.st["ticket"]["changes"]["svn"],[2])
        self.assertEqual(len(self.st["ticket"]["changes"]["server"]),2)
        self.ci.submit.assert_called_once()


class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.key="DEMO-17"
        self.name="【前端】示例功能-战斗端支持"
        self.rows={2:("序号","类别","jira_id","内容","策划/美术","前端","后端"),
                   5:("1","功能",self.key,self.name,"甲","乙","")}
        self.jira={"key":self.key,"fields":{"summary":self.name,"assignee":{"displayName":"乙"},
                                           "status":{"name":"开启"}}}
        self.bug=("QA-07","显示不全","[图片]","复现","实际","https://logs.example.invalid/records/12","预期","待处理","")
        log = patch.object(owner,"log_address",return_value=(self.bug[5],self.bug[5]))
        self.log_address = log.start()
        self.addCleanup(log.stop)

    def resolve(self,role="auto"):
        todo = owner.select(self.rows,"示例功能-",title=self.name)
        return owner.resolve(todo,lambda key:self.jira,role)[0]["owner"]

    def handoff(self):
        self.jira["fields"].update(assignee={"displayName":"甲"},status={"name":"待确认"})
        change={"field":"assignee","fromString":"乙","toString":"甲"}
        self.jira["changelog"]={"histories":[{"items":[change]}],"total":1}

    def test_npm_windows_cli(self):
        shim = str(Path.cwd()/"npm"/"dws.cmd")
        native = type(Path.cwd())
        with patch.object(owner.os,"name","nt"), patch.object(owner,"Path",native), \
             patch.object(owner.shutil,"which",side_effect=[None,shim]), \
             patch.object(native,"is_file",return_value=True):
            self.assertTrue(owner.dws_program().endswith(str(native("vendor")/"dws.exe")))

    def test_refresh_only_selected(self):
        p=dict(profile="demo",corpId="org",userId="me",isOrgCurrent=True,isCurrent=True,status="expired")
        with patch.object(owner,"dws",side_effect=[dict(profiles=[p]),dict(authenticated=True)]) as call:
            self.assertEqual(owner.account(),("demo","org","me"))
            call.assert_called_with("auth","status","--profile","demo")
        with patch.object(owner,"dws",return_value=dict(profiles=[p,p])),self.assertRaises(ValueError):
            owner.account()

    def test_front_battle_and_config(self):
        self.assertEqual(self.resolve(),"乙")
        self.assertEqual(self.resolve("config"),"甲")

    def test_back(self):
        self.name="【后端】示例功能-匹配"
        self.rows[5]=("1","功能",self.key,self.name,"甲","乙","丙")
        self.jira["fields"].update(summary=self.name,assignee={"displayName":"丙"})
        self.assertEqual(self.resolve(),"丙")

    def test_handoff(self):
        self.handoff()
        self.assertEqual(self.resolve(),"乙")
        self.jira["changelog"]["total"]=3
        self.assertEqual(self.resolve(),"乙")
        self.jira["changelog"]["total"]=1
        self.jira["changelog"]["histories"][0]["items"][0]["fromString"]="丙"
        self.assertEqual(self.resolve(),"乙")

    def test_table_first_and_unfiled(self):
        self.rows[5] = ("1","功能","",self.name,"甲","乙","")
        todo = owner.select(self.rows,"示例功能-",title=self.name)
        fetch = Mock(side_effect=AssertionError)
        item = owner.resolve(todo,fetch)[0]
        self.assertEqual((item["owner"],item["key"]),("乙",""))
        fetch.assert_not_called()

    def test_ambiguous_only_suggest(self):
        self.rows[5] = ("1","功能",self.key,self.name,"甲","甲、乙","")
        todo = owner.select(self.rows,"示例功能-",[self.key])
        item=owner.resolve(todo,lambda key:self.jira)[0]
        self.assertEqual(item["owner"],"")
        self.assertEqual(item["candidate"],"乙")

    def test_table_override(self):
        self.jira["fields"]["assignee"]["displayName"]="丙"
        todo=owner.select(self.rows,"示例功能-",[self.key])
        self.assertIn("以表为准",owner.resolve(todo,lambda key:self.jira)[0]["jira"])
        self.handoff()
        self.assertIn("转交前",owner.resolve(todo,lambda key:self.jira)[0]["jira"])

    def test_no_guess(self):
        self.jira["fields"]["assignee"]["displayName"]="丙"
        self.assertEqual(self.resolve(),"乙")
        self.jira["fields"].update(summary="另一个标题",assignee={"displayName":"乙"})
        self.assertEqual(self.resolve(),"乙")
        with self.assertRaises(ValueError):
            owner.select({**self.rows,9:self.rows[5]},"示例功能-",[self.key])
        with self.assertRaises(ValueError):
            owner.select(self.rows,"其他功能-",[self.key])
        for name in ("","甲、乙","甲 乙","甲/乙","未分配","=A1"):
            with self.assertRaises(ValueError):
                owner.person(name)

    def test_preserve_existing_and_duplicate(self):
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug[:-1]+("丙",)}), \
             patch.object(owner,"dws") as write:
            self.assertFalse(owner.fill((),*self.bug[:2],"乙",1)["written"])
            write.assert_not_called()
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug,4:self.bug}), \
             self.assertRaises(ValueError):
            owner.fill((),*self.bug[:2],"乙",1)

    def test_fill_only_i_and_readback(self):
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug}), \
             patch.object(owner,"screenshot",return_value=("pic",192,102)) as image, \
             patch.object(owner,"account",return_value=1), \
             patch.object(owner,"read_part",side_effect=[{1:sheet.HEADER},{3:self.bug},{3:self.bug[:-1]+("乙",)}]), \
             patch.object(owner,"dws") as write:
            self.assertTrue(owner.fill((),*self.bug[:2],"乙",1)["written"])
            write.assert_called_once_with("sheet","range","update","--range","I3","--values",'[["乙"]]')
            self.assertEqual(image.call_count,2)
            self.assertEqual(self.log_address.call_count,2)

    def test_assignment_rechecks_log_even_when_csv_looks_unchanged(self):
        for receipts,writes in (([("","")],0),([(self.bug[5],self.bug[5]),(self.bug[5],"other")],1)):
            self.log_address.side_effect=receipts
            with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug}), \
                 patch.object(owner,"screenshot",return_value=("pic",192,102)), \
                 patch.object(owner,"account",return_value=1), \
                 patch.object(owner,"read_part",side_effect=[{1:sheet.HEADER},{3:self.bug},{3:self.bug[:-1]+("乙",)}]), \
                 patch.object(owner,"dws") as write,self.assertRaises(ValueError):
                owner.fill((),*self.bug[:2],"乙",1)
            self.assertEqual(write.call_count,writes)

    def test_empty_csv_cannot_hide_a_changed_screenshot(self):
        row=self.bug[:2]+("",)+self.bug[3:]
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:row}), \
             patch.object(owner,"screenshot",side_effect=[("pic",192,102),None]), \
             patch.object(owner,"account",return_value=1), \
             patch.object(owner,"read_part",side_effect=[{1:sheet.HEADER},{3:row},{3:row[:-1]+("乙",)}]), \
             patch.object(owner,"dws") as write,self.assertRaisesRegex(ValueError,"勿重复写"):
            owner.fill((),*row[:2],"乙",1)
        self.assertEqual(write.call_count,1)

    def test_read_native_image_separately(self):
        value=dict(rowIndices=[3],colIndices=["C"],returnedRange="C3:C3",cells=[[{}]])
        with patch.object(owner,"dws",return_value=value) as read:
            self.assertIsNone(owner.screenshot((),3))
            read.assert_called_once_with("sheet","range","read","--range","C3:C3","--value-render-option","raw_value")

    def test_timeout_only_reconciles_exact_row(self):
        after=self.bug[:-1]+("乙",)
        for value in (after,self.bug,("QA-08",)+after[1:]):
            with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug}), \
                 patch.object(owner,"screenshot",return_value=("pic",192,102)), \
                 patch.object(owner,"account",return_value=1), \
                 patch.object(owner,"read_part",side_effect=[{1:sheet.HEADER},{3:self.bug},{3:value}]), \
                 patch.object(owner,"dws",side_effect=owner.subprocess.TimeoutExpired("dws",45)) as write:
                if value==after:
                    self.assertTrue(owner.fill((),*self.bug[:2],"乙",1)["written"])
                else:
                    with self.assertRaisesRegex(ValueError,"勿重复写"):
                        owner.fill((),*self.bug[:2],"乙",1)
                self.assertEqual(write.call_count,1)

    def test_changed_while_assigning(self):
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug}), \
             patch.object(owner,"screenshot",return_value=("pic",192,102)), \
             patch.object(owner,"account",return_value=1), \
             patch.object(owner,"read_part",side_effect=[{1:sheet.HEADER},{3:self.bug[:-1]+("丙",)}]), \
             patch.object(owner,"dws") as write:
            with self.assertRaises(ValueError):
                owner.fill((),*self.bug[:2],"乙",1)
            write.assert_not_called()

    def test_legacy_sheet_and_header_drift_cannot_be_written(self):
        for names in (sheet.LEGACY_HEADER,sheet.LEGACY_HEADER+("",""),sheet.IMAGE_HEADER,sheet.IMAGE_HEADER+("",)):
            with patch.object(owner,"rows_of",return_value={1:names,3:self.bug}), \
                 patch.object(owner,"dws") as write,self.assertRaises(ValueError):
                owner.fill((),*self.bug[:2],"乙",1)
            write.assert_not_called()
        with patch.object(owner,"rows_of",return_value={1:sheet.HEADER,3:self.bug}), \
             patch.object(owner,"screenshot",return_value=("pic",192,102)), \
             patch.object(owner,"account",return_value=1), \
             patch.object(owner,"read_part",return_value={1:sheet.LEGACY_HEADER}), \
             patch.object(owner,"dws") as write,self.assertRaises(ValueError):
            owner.fill((),*self.bug[:2],"乙",1)
        write.assert_not_called()

    def test_incomplete_and_unavailable(self):
        with patch.object(owner,"dws",return_value={"colIndices":list("ABCDEFG"),"csv":"",
                "rowIndices":[],"returnedRange":"A2:G3","hasMore":False}),self.assertRaises(ValueError):
            owner.read_part((),2,3)
        todo=owner.select(self.rows,"示例功能-",[self.key])
        self.assertEqual(owner.resolve(todo,Mock(side_effect=TimeoutError))[0]["owner"],"乙")

    def test_empty_or_wrong_jira(self):
        self.jira["fields"]["assignee"]=None
        self.assertEqual(self.resolve(),"乙")
        self.jira["key"]="DEMO-18"
        self.assertEqual(self.resolve(),"乙")


class AuthTests(unittest.TestCase):
    def test_jenkins_origin(self):
        origin="https://ci.example.invalid"
        conf={"jenkins":origin+"/job/test/"}
        env={"UNITY_QA_JENKINS_USER":"test","UNITY_QA_JENKINS_API_TOKEN":"fake",
             "UNITY_QA_JENKINS_ORIGIN":origin}
        with patch.dict(w.os.environ,env):
            ci=w.Jenkins(conf)
            self.assertTrue(ci.auth)
            with self.assertRaises(ValueError):
                w.Jenkins({"jenkins":"http://ci.example.invalid/job/test/"})
            with self.assertRaises(ValueError):
                w.Jenkins({"jenkins":"https://other.invalid/job/test/"})
            with self.assertRaises(ValueError):
                ci.get("https://other.invalid/")

    def test_env_offline(self):
        with patch.object(w.http,"build_opener",side_effect=AssertionError), \
             patch.object(w.subprocess,"run",side_effect=AssertionError):
            result=envcheck.inspect(Path.cwd()/"example_absent")
            self.assertEqual(result["AIBridge"]["state"],"MISSING")
            self.assertEqual(result["Jenkins 读取与构建权限"]["state"],"NOT_CHECKED")


class UnityTests(unittest.TestCase):
    def test_ownership(self):
        project=Path.cwd()/"sample"/"游戏 A"
        line=f'Unity.exe -projectPath "{project}" -logFile "test.log"'
        self.assertTrue(unity.same_project(project,line))
        self.assertFalse(unity.same_project(project.parent/"游戏",line))
        self.assertFalse(unity.same_project(project,line+f' -projectPath "{project.parent / "other"}"'))
        self.assertFalse(unity.same_project(Path.cwd()/"Runtime","Unity.exe -projectPath Runtime"))
        net="TCP   [::1]:5000    [::]:0    LISTENING    1234"
        self.assertTrue(unity.listener(net,1234,5000))
        self.assertFalse(unity.listener(net,234,5000))
        self.assertFalse(unity.listener(net,1234,5001))

    def test_frames(self):
        for fmt in ("<I",">Q"):
            packet=struct.pack(fmt,2)+b"{}"
            self.assertEqual(unity.framed_reply(io.BytesIO(packet),fmt),{})
            with self.assertRaises(ValueError):
                unity.framed_reply(io.BytesIO(packet[:-1]),fmt)

    def test_digests(self):
        self.assertEqual(verify.digest(b"a\r\n","a.lua"),verify.digest(b"a\n","a.lua"))
        self.assertNotEqual(verify.digest(b"a\r\n","a.png"),verify.digest(b"a\n","a.png"))


class SheetTests(unittest.TestCase):
    def test_multiline_and_gap(self):
        reply={"colIndices":list("ABCDEFG"),"rowIndices":[1,3],"returnedRange":"A1:G3","hasMore":False,
               "csv":"[row=1] "+",".join(sheet.LEGACY_HEADER)+'\n[row=3] QA-07,"错,误","先按\n再点",失败,成功,待处理,甲、乙'}
        fake=Mock()
        fake.read_text.return_value=json.dumps(reply)
        rows=sheet.read_csv_reply(fake)
        self.assertEqual(rows[3][2],"先按\n再点")
        self.assertEqual(sheet.audit(rows,owners=["乙"])["candidates"][0]["row"],3)
        self.assertTrue(sheet.audit({**rows,4:rows[3]})["issues"])
        fake.read_text.return_value=json.dumps(dict(reply,hasMore=True))
        with self.assertRaises(ValueError):
            sheet.read_csv_reply(fake)


if __name__=="__main__":
    unittest.main(verbosity=2)
