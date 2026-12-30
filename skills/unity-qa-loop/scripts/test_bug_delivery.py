"""只在临时目录核对模拟表格、权限和处理回执。"""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import bug_delivery as delivery
import audit_sheet as audit
import resolve_owner as owner
from watch_build import load


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.data = load(Path(__file__).resolve().parents[1]/"assets/delivery.example.json")
        self.data["source"]["dropdown"]["column"]="G"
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
            for i in (2,4,5,6):
                sh.cell(n,i).alignment = Alignment(wrap_text=True)
            sh.cell(n,7).alignment = Alignment(horizontal="center",vertical="center")
        w.save(self.file)
        for n,state in enumerate(delivery.PROGRESS,2):
            sh.cell(n,1).value = "T-"+str(n)
            sh.cell(n,2).value = "问题"+str(n)
            sh.cell(n,7).value = state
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
                       lambda sh:setattr(sh["G5"],"alignment",Alignment(horizontal="left")),
                       lambda sh:sh.parent.create_sheet("旧页")):
            self.file.write_bytes(original)
            w = load_workbook(self.file)
            change(w.active)
            w.save(self.file)
            w.close()
            self.reject("share")

    def test_insert_c_in_cleared_copy_only(self):
        source = self.file.with_name("seven.xlsx")
        cleared = self.file.with_name("cleared.xlsx")
        archive = self.file.with_name("legacy.json")
        w = Workbook()
        sh = w.active
        sh.title = "BUG"
        sh.append(delivery.LEGACY_HEADER)
        sh.freeze_panes = "B2"
        sh.column_dimensions["C"].width = 30
        sh["A1"].fill = PatternFill("solid",fgColor="ABCDEF")
        for n in range(2,6):
            sh.row_dimensions[n].height = 64
            for i in (2,3,4,5):
                sh.cell(n,i).alignment = Alignment(wrap_text=True)
            sh.cell(n,6).alignment = Alignment(horizontal="center",vertical="center")
        w.save(cleared)
        for i,v in enumerate(("T-1","问题","步骤","实际","预期","已通过","乙"),1):
            sh.cell(2,i).value = v
        w.save(source)
        w.close()
        self.data["source"]["dropdown"]["column"]="F"
        def check(stage,file=None):
            return delivery.check(self.data,stage,file,source,archive)
        check("archive")
        self.assertEqual(load(archive)["cases"][0]["复现步骤"],"步骤")
        self.assertTrue(audit.audit(audit.read_excel(source)[0])["legacy_read_only"])
        duplicate = self.file.with_name("clone.xlsx")
        duplicate.write_bytes(source.read_bytes())
        self.assertEqual(check("before-clear",duplicate)["columns"],7)
        for path in (duplicate,self.file,source):
            with self.assertRaises(ValueError):
                check("before-insert",path)
        self.assertEqual(check("before-insert",cleared)["insertBefore"],"C")
        with self.assertRaises(ValueError):
            check("check",cleared)
        check("check",self.file)
        self.assertEqual(source.read_bytes(),duplicate.read_bytes())

    def test_permissions_dropdown_and_orphan_media(self):
        for part,stage in (("target","check"),("share","share")):
            with patch.dict(self.data[part]["acl"],{"members":[]}),self.subTest(part=part):
                self.reject(stage)
        with patch.dict(self.data["target"]["dropdown"],{"column":"F"}):
            self.reject()
        w = load_workbook(self.file)
        rule = DataValidation(type="list",formula1='"'+",".join(delivery.PROGRESS)+'"')
        rule.add("F2:F5")
        w.active.add_data_validation(rule)
        w.save(self.file)
        self.reject()
        w.active.data_validations.dataValidation.clear()
        w.save(self.file)
        w.close()
        self.check("check")
        with ZipFile(self.file,"a") as z:
            z.writestr("xl/media/leftover.png",b"old")
        self.reject()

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


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name)/"images.xlsx"
        self.original = self.file.with_suffix(".png")
        self.original.write_bytes(b"\x89PNG\r\n\x1a\nexample")
        w = Workbook()
        sh = w.active
        sh.title = "BUG"
        sh.append(audit.HEADER)
        sh.append(["T-2","问题","#VALUE!","步骤\n二","实际","预期","待复测","甲"])
        sh.append(["T-3","问题",None,"步骤","实际","预期","待处理","乙"])
        rule = DataValidation(type="list",formula1='"'+",".join(delivery.PROGRESS)+'"')
        rule.add("G2:G3")
        sh.add_data_validation(rule)
        for n in (2,3):
            sh.cell(n,7).alignment = Alignment(horizontal="center",vertical="center")
        w.save(self.file)
        w.close()
        self.raw = dict(rowIndices=[2],colIndices=["C"],returnedRange="C2:C2",
                        cells=[[dict(richText=dict(texts=[dict(type="image",resourceId="sample",
                                                               width=192,height=102)]))]])

    def embed(self,vm=1,external=False,missing=False):
        # 人工构造元数据引用链，不依赖用户截图、测试环境或网络。
        with ZipFile(self.file) as z:
            parts = {key:z.read(key) for key in z.namelist()}
        key = "xl/worksheets/sheet1.xml"
        parts[key] = parts[key].replace(b'r="C2"',f'r="C2" vm="{vm}"'.encode())
        links = ""
        for kind,name,payload in (
                ("sheetMetadata","metadata.xml",'<metadata><metadataTypes><metadataType name="XLRICHVALUE"/>'
                 '</metadataTypes><futureMetadata name="XLRICHVALUE"><bk><rvb i="0"/></bk></futureMetadata>'
                 '<valueMetadata><bk><rc t="1" v="0"/></bk></valueMetadata></metadata>'),
                ("rdRichValue","richData/values.xml",'<rvData><rv s="0"><v>0</v></rv></rvData>'),
                ("rdRichValueStructure","richData/structure.xml",'<rvStructures><s t="_localImage">'
                 '<k n="_rvRel:LocalImageIdentifier"/></s></rvStructures>'),
                ("richValueRel","richData/links.xml",'<richValueRels xmlns:r="http://schemas.openxmlformats.org/'
                 'officeDocument/2006/relationships"><rel r:id="r1"/></richValueRels>')):
            links += f'<Relationship Id="{kind}" Type="https://example.invalid/{kind}" Target="{name}"/>'
            parts["xl/"+name] = payload
        key = "xl/_rels/workbook.xml.rels"
        parts[key] = parts[key].replace(b"</Relationships>",links.encode()+b"</Relationships>")
        mode = "External" if external else "Internal"
        parts["xl/richData/_rels/links.xml.rels"] = (
            '<Relationships><Relationship Id="r1" Type="https://example.invalid/image" '
            f'TargetMode="{mode}" Target="../media/mock.png"/></Relationships>')
        if not missing:
            parts["xl/media/mock.png"] = self.original.read_bytes()
        with ZipFile(self.file,"w") as z:
            for key,value in parts.items():
                z.writestr(key,value)

    def test_rich_image_and_empty_csv(self):
        self.embed()
        rows,warnings = audit.read_excel(self.file)
        self.assertEqual(warnings,[])
        self.assertEqual(rows[2][2],"[图片]")
        self.assertEqual(rows[3][2],"")
        report = audit.audit(rows,owners=["乙"])
        self.assertEqual(report["issues"],[])
        self.assertEqual([x["id"] for x in report["candidates"]],["T-2","T-3"])
        reply = dict(hasMore=False,returnedRange="A1:H2",rowIndices=[1,2],colIndices=list("ABCDEFGH"),
                     csv="[row=1] "+",".join(audit.HEADER)+'\n[row=2] T-2,问题,,"步骤\n二",实际,预期,待复测,甲\n')
        actual = audit.parse_reply(reply,"A1:H2")[2]
        self.assertTrue(audit.same_row(rows[2],actual))
        for i in (2,4,6,7):
            self.assertFalse(audit.same_row(rows[2],actual[:i]+("异",)+actual[i+1:]))

    def test_plain_errors_are_not_pictures(self):
        rows,warnings = audit.read_excel(self.file)
        self.assertTrue(warnings and audit.audit(rows)["issues"])
        self.assertFalse(audit.same_row(rows[2],rows[2][:2]+("",)+rows[2][3:]))
        self.embed(vm=2)
        self.assertFalse(audit.cell_images(self.file))

    def test_external_picture_not_accepted(self):
        self.embed(external=True)
        self.assertFalse(audit.cell_images(self.file))

    def test_missing_media_not_accepted(self):
        self.embed(missing=True)
        self.assertFalse(audit.cell_images(self.file))

    def test_image_is_bound_to_the_issue(self):
        self.embed()
        rows,_ = audit.read_excel(self.file)
        result = audit.check_image(self.file,rows,"T-2",self.raw,self.original,self.raw)
        self.assertEqual(result["dimensions"],[192,102])
        self.original.write_bytes(b"other")
        with self.assertRaises(ValueError):
            audit.check_image(self.file,rows,"T-2",self.raw,self.original)
        with self.assertRaises(ValueError):
            audit.check_image(self.file,rows,"T-3",self.raw)
        for field,value in (("resourceId","other"),("width",100),("height",50)):
            before = deepcopy(self.raw)
            before["cells"][0][0]["richText"]["texts"][0][field]=value
            with self.assertRaises(ValueError):
                audit.check_image(self.file,rows,"T-2",self.raw,before=before)
        empty = dict(self.raw,cells=[[{}]])
        with self.assertRaises(ValueError):
            audit.check_image(self.file,rows,"T-2",empty)
        empty.update(rowIndices=[3],returnedRange="C3:C3")
        self.assertFalse(audit.check_image(self.file,rows,"T-3",empty)["present"])

    def test_raw_proof_cannot_be_inferred_from_csv(self):
        for cell in (None,dict(value="URL"),dict(richText=dict(texts=[None])),
                     dict(richText=dict(texts=[dict(type="image",resourceId="id")]))):
            with self.assertRaises(ValueError):
                audit.raw_image(dict(self.raw,cells=[[cell]]),2)
        for key,value in (("success",False),("hasMore",True),("returnedRange","G2:G2"),("rowIndices",[3])):
            with self.assertRaises(ValueError):
                audit.raw_image(dict(self.raw,**{key:value}),2)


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
