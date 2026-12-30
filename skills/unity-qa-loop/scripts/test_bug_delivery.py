"""只在临时目录核对模拟表格、权限和处理回执。"""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, PatternFill

import bug_delivery as delivery
import resolve_owner as owner
from watch_build import load


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.data = load(Path(__file__).resolve().parents[1]/"assets/delivery.example.json")
        self.old,self.file,self.archive = (folder/x for x in ("old.xlsx","new.xlsx","priority.json"))
        w = Workbook()
        sh = w.active
        sh.title = "BUG"
        sh.append(delivery.HEADER)
        sh.freeze_panes = "B2"
        sh.column_dimensions["D"].width = 30
        sh["A1"].fill = PatternFill("solid",fgColor="ABCDEF")
        for n,state in enumerate(delivery.PROGRESS,2):
            sh.row_dimensions[n].height = 64
            for i in range(2,6):
                sh.cell(n,i).alignment = Alignment(wrap_text=True)
            sh.cell(n,6).alignment = Alignment(horizontal="center",vertical="center")
        w.save(self.file)
        for n,state in enumerate(delivery.PROGRESS,2):
            sh.cell(n,1).value = "T-"+str(n)
            sh.cell(n,2).value = "问题"+str(n)
            sh.cell(n,6).value = state
        sh["K9"] = "旧说明"
        w.save(self.old)
        self.check("archive")

    def check(self,stage):
        return delivery.check(self.data,stage,self.file,self.old,self.archive)

    def reject(self,stage="check"):
        with self.assertRaises(ValueError):
            self.check(stage)

    def test_cli_plan_and_review(self):
        receipt = self.file.with_name("receipt.json")
        receipt.write_text(json.dumps(self.data),encoding="utf-8")
        outcomes = self.file.with_name("results.json")
        outcomes.write_text(json.dumps(dict(sourceId=self.data["source"]["id"],results={})),encoding="utf-8")
        def run(stage,*args):
            return json.loads(subprocess.check_output([sys.executable,"-B","-X","utf8",delivery.__file__,
                                                      stage,"--receipt",str(receipt),*map(str,args)]))
        self.assertEqual(run("plan")["mode"],"copy")
        report = run("review","--source",self.old,"--archive",self.archive,"--outcomes",outcomes)
        self.assertEqual(len(report["groups"]["未测"]),4)
        self.assertFalse(report["complete"])

    def test_new_round_and_priority(self):
        self.assertEqual(self.check("plan")["mode"],"copy")
        self.assertEqual([x["进度"] for x in load(self.archive)["cases"]],list(delivery.PROGRESS))
        self.reject("archive")
        self.check("check")
        self.data.update(intent="continue")
        self.assertEqual(self.check("plan")["mode"],"copy")
        self.data.update(intent="reuse")
        self.reject("plan")
        self.data.update(newRound=False,target=self.data["source"],name=self.data["source"]["name"])
        self.file.write_bytes(self.old.read_bytes())
        self.assertEqual(self.check("check")["mode"],"reuse")
        self.reject("before-clear")
        self.data["target"]["type"]="adoc"
        self.reject("plan")

    def test_all_old_issues_accounted_for(self):
        report = dict(sourceId="old-sheet",results={
            "T-2":dict(status="通过",version="v2",evidence="case2"),
            "T-3":dict(status="阻塞",reason="环境未就绪"),
            "T-5":dict(status="复现",version="v2",evidence="case5")})
        data = delivery.review(load(self.archive),report)
        self.assertEqual(data["total"],4)
        self.assertFalse(data["complete"])
        self.assertEqual(data["groups"]["复现"],["T-5"])
        self.assertEqual(data["groups"]["未测"],["T-4"])
        del report["results"]["T-5"]["evidence"]
        with self.assertRaises(ValueError):
            delivery.review(load(self.archive),report)

    def test_no_template(self):
        self.data.pop("source")
        self.reject("plan")
        self.data["noTemplate"]=True
        self.assertEqual(self.check("check")["mode"],"create")
        self.reject("before-clear")

    def test_copy_guards(self):
        self.reject("before-clear")
        self.file.write_bytes(self.old.read_bytes())
        self.check("before-clear")
        self.reject()
        self.data["target"]["id"]="old-sheet"
        self.reject("before-clear")
        self.data["target"]["id"]="new-sheet"
        self.archive.write_text("{}",encoding="utf-8")
        self.reject("before-clear")

    def test_mismatched_receipts(self):
        for key,val in (("type","adoc"),("type","able"),("feature","其他"),("id","old-sheet"),
                        ("name","非本轮"),("complete",False),("empty",False),("exportId","old-sheet")):
            with self.subTest(key=key),patch.dict(self.data["target"],{key:val}):
                self.reject("share")
        for key,val in (("last",4),("multi",True),("continuous",False),("options",[])):
            with patch.dict(self.data["target"]["dropdown"],{key:val}):
                self.reject()

    def test_side_notes_and_layout(self):
        original = self.file.read_bytes()
        for change in (lambda sh:setattr(sh["H1"],"value","备注"),
                       lambda sh:setattr(sh["X40"],"value","=1"),
                       lambda sh:setattr(sh["I55"],"comment",Comment("遗漏","QA")),
                       lambda sh:setattr(sh,"freeze_panes","A12"),
                       lambda sh:setattr(sh.column_dimensions["D"],"width",12),
                       lambda sh:setattr(sh.row_dimensions[3],"height",3),
                       lambda sh:setattr(sh["A1"],"fill",PatternFill()),
                       lambda sh:setattr(sh["B2"],"alignment",Alignment()),
                       lambda sh:setattr(sh["F5"],"alignment",Alignment(horizontal="left")),
                       lambda sh:sh.parent.create_sheet("旧页")):
            self.file.write_bytes(original)
            w = load_workbook(self.file)
            change(w.active)
            w.save(self.file)
            w.close()
            self.reject("share")

    def test_group_permissions_and_delivery(self):
        self.check("share")
        share = self.data["share"]
        for key,val in (("matches",["a","b"]),("authorized",False),("attempted",True),
                        ("notify",True),("historyComplete",False),("resolvedId","old-sheet")):
            with patch.dict(share,{key:val}):
                self.reject("share")
        member = share["acl"]["members"][0]
        for key,val in (("type","USER"),("id","wrong"),("roleId","MANAGER")):
            with patch.dict(member,{key:val}):
                self.reject("share")
        member["roleId"]="READER"
        self.reject("share")
        share.update(role="READER")
        self.reject("share")
        share["readOnlyRequested"]=True
        self.check("share")
        msg = dict(id="m",group=share["group"],url=share["url"],resolvedId="new-sheet")
        share.update(attempted=True,messageId="m",messages=[msg])
        self.check("sent")
        self.reject("share")
        for field in msg:
            with patch.dict(msg,{field:"other"}):
                self.reject("sent")
        share["messages"].append(deepcopy(msg))
        self.reject("sent")


class TimeoutTests(unittest.TestCase):
    @patch.object(owner,"dws_program",return_value="dws.exe")
    @patch.object(owner.os,"name","nt")
    @patch.object(owner.shutil,"which",return_value="pwsh.exe")
    @patch.object(subprocess,"run")
    def test_sheet_timeout_preserves_original_read(self,run,which,program):
        timeout=subprocess.TimeoutExpired("dws",45)
        for verb in ("info","csv-get"):
            args=["sheet",verb,"--node","示例 空格 & ?a=1","--sheet-id","demo"]
            if verb=="csv-get":
                args.extend(["--range","A7:G7"])
            run.reset_mock()
            run.side_effect=[timeout,subprocess.CompletedProcess([],0,b'{"result":{"ok":true}}')]
            self.assertEqual(owner.dws(*args),{"ok":True})
            first,second=run.call_args_list
            self.assertEqual(second.args[0][0],"pwsh.exe")
            self.assertEqual(json.loads(second.kwargs["input"]),first.args[0])
            self.assertNotIn(args[3],second.args[0][-1])
        run.reset_mock()
        run.side_effect=[timeout,subprocess.CompletedProcess([],124)]
        with self.assertRaisesRegex(ValueError,"两次读取超时"):
            owner.dws("sheet","info")
        self.assertEqual(run.call_count,2)
        run.reset_mock()
        run.side_effect=timeout
        with self.assertRaises(subprocess.TimeoutExpired):
            owner.dws("sheet","append")
        self.assertEqual(run.call_count,1)

    @patch.object(owner,"dws_program",return_value="dws")
    @patch.object(subprocess,"run")
    def test_read_retry(self,run,program):
        timeout = subprocess.TimeoutExpired("dws",45)
        run.side_effect = [timeout,subprocess.CompletedProcess([],0,b'{"result":{"n":1}}')]
        self.assertEqual(owner.dws("sheet","+list-sheets"),{"n":1})
        self.assertEqual([a.kwargs["timeout"] for a in run.call_args_list],[45,75])
        run.reset_mock()
        run.side_effect = timeout
        with self.assertRaises(ValueError):
            owner.dws("sheet","csv-get")
        self.assertEqual(run.call_count,2)
        run.reset_mock()
        with self.assertRaises(subprocess.TimeoutExpired):
            owner.dws("sheet","range","update")
        self.assertEqual(run.call_count,1)


if __name__=="__main__":
    unittest.main()
