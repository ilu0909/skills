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
import log_evidence as logs
import resolve_owner as owner
from watch_build import load


class BlockedReviewTests(unittest.TestCase):
    def test_replay_and_sync_failure_do_not_close_issues(self):
        snapshot=dict(sourceId="source",cases=[{"编号":"T-1"}])
        for flags in (dict(phase="replay"),dict(liveFrame=False),dict(close_allowed=False),
                      dict(phase="blocked"),dict(blocked="本机未更新")):
            row=dict(flags,status="通过",version="sample",evidence="old")
            outcomes=dict(sourceId="source",results={"T-1":row})
            for label in ("通过","复现","设计如此"):
                row.update(status=label,reason="旧记录")
                with self.assertRaisesRegex(ValueError,"工程阻塞"):
                    delivery.review(snapshot,outcomes)
            row.update(status="阻塞",reason="等待实机")
            self.assertEqual(delivery.review(snapshot,outcomes)["groups"]["阻塞"],["T-1"])
            with self.assertRaisesRegex(ValueError,"保留原 BUG"):
                delivery.verify_retest(dict(flags,changes={"H":"已通过"}))


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.data = load(Path(__file__).resolve().parents[1]/"assets/delivery.example.json")
        self.data["source"]["dropdown"]["column"]="H"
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
            for i in (2,4,5,7):
                sh.cell(n,i).alignment = Alignment(wrap_text=True)
            sh.cell(n,8).alignment = Alignment(horizontal="center",vertical="center")
        w.save(self.file)
        for n,state in enumerate(delivery.PROGRESS,2):
            sh.cell(n,1).value = "T-"+str(n)
            sh.cell(n,2).value = "问题"+str(n)
            sh.cell(n,8).value = state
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

    def test_case_sheet_uses_original_ids_and_preserves_layout(self):
        w=load_workbook(self.file)
        sh=w.create_sheet("测试用例",0)
        sh.merge_cells("A1:B1")
        sh["A1"]="回归"
        sh["A4"],sh["B4"]="编号","结果"
        sh["A8"],sh["B8"]=88,"待验证"
        sh["B10"]="=COUNTA(B5:B8)"
        sh.column_dimensions["B"].width=24
        sh.row_dimensions[8].height=39
        sh.freeze_panes="B5"
        original=self.file.with_name("original.xlsx")
        w.save(original)
        sh["B8"]="符合"
        w.save(self.file)
        self.data["target"]["caseSheet"]=sh.title
        self.data["caseTemplate"]=dict(path=str(original),sha256=delivery.hashlib.sha256(original.read_bytes()).hexdigest(),
            sourceSheet=sh.title,targetSheet=sh.title,headers=["编号","结果"],idHeader="编号",editable=["结果"])
        expected=dict(count=1,rows={"88":8},formulas=1,merged=1)
        self.assertEqual(self.check("cases"),expected)
        self.check("check")
        with self.assertRaises(ValueError):
            audit.read_excel(self.file)
        audit.read_excel(self.file,case_sheet=sh.title)
        for cell,value in (("A8",89),("B10","=42"),("C8","新增"),("A4","编号2"),("B8","=1")):
            v=sh[cell].value
            sh[cell]=value
            w.save(self.file)
            self.reject("cases")
            sh[cell]=v
        for k in ("width","merge","height","freeze"):
            changed=load_workbook(original)
            sheet=changed[sh.title]
            if k=="width":
                sheet.column_dimensions["B"].width=30
            elif k=="merge":
                sheet.unmerge_cells("A1:B1")
            elif k=="height":
                sheet.row_dimensions[8].height=35
            else:
                sheet.freeze_panes=None
            changed.save(self.file)
            self.reject("cases")
            changed.close()
        w.save(original)
        self.reject("cases")

    def log_receipt(self):
        rule=deepcopy(self.data["target"]["dropdown"])
        rule.update(first=7,last=7)
        pic=dict(type="image",resourceId="photo",width=64,height=32)
        before=dict(id="table",sheetId="bugs",row=7,dropdown=rule,
                    values=["T-7","测试","","步骤","一","","预期","待复测","甲"],
                    image=dict(rowIndices=[7],colIndices=["C"],cells=[[dict(richText=dict(texts=[pic]))]]),
                    log=dict(rowIndices=[7],colIndices=["F"],cells=[[{}]]))
        after=deepcopy(before)
        link=dict(type="link",text="查看日志",link="https://files.example.test/batch/test.log")
        after["log"]["cells"]=[[dict(richText=dict(texts=[link]))]]
        after["values"][5]=link["text"]
        return dict(id="table",sheetId="bugs",bug="T-7",row=7,before=before,after=after,ranges=["F7"])

    def content_receipt(self,append=True):
        data=self.log_receipt()
        read=data["before" if append else "after"]
        photo=read.pop("image")
        read.update(at="2025-01-01T00:00:03Z",unique=True,
                    image=dict(rowIndices=[7],colIndices=["C"],cells=[[{}]]))
        old=deepcopy(read)
        old["at"]="2025-01-01T00:00:01Z"
        if append:
            old["values"]=[""]*9
            old["unique"]=False
        else:
            old["values"][4]="旧文字"
        final=deepcopy(read)
        final.update(at="2025-01-01T00:00:05Z",image=photo)
        data.update(before=old,after=read,ranges=["append" if append else "E7"],expected=read["values"][:],
                    writtenAt="2025-01-01T00:00:02Z")
        return data,dict(range="C7",writtenAt="2025-01-01T00:00:04Z",after=final)

    def test_append_or_extend_read_then_image_with_blank_csv(self):
        for append in (True,False):
            data,step=self.content_receipt(append)
            self.assertTrue(delivery.check(data,"content")["image_empty"])
            data["imageWrite"]=step
            self.assertTrue(delivery.check(data,"image")["image_present"])
            step["after"]["values"][2]="[图片]"
            self.assertTrue(delivery.check(data,"image")["verified"])
            with self.assertRaises(ValueError):
                delivery.check(data,"content")

    def test_image_write_refuses_race_and_lost_evidence(self):
        for change in ("overlap","early","same","sheet","row","lost","overwrite","wide","text","link",
                       "color","duplicate","progress","id","first","newtext"):
            data,step=self.content_receipt(False)
            data["imageWrite"]=step
            final=step["after"]
            if change=="overlap":
                step["writtenAt"]=data["after"]["at"]
            elif change=="early":
                step["writtenAt"]=data["writtenAt"]
            elif change=="same":
                final["at"]=step["writtenAt"]
            elif change=="sheet":
                final["sheetId"]="another"
            elif change=="row":
                final["row"]=8
            elif change=="lost":
                final["image"]["cells"]=[[{}]]
            elif change=="overwrite":
                data["before"]["image"]=data["after"]["image"]=final["image"]
            elif change=="wide":
                step["range"]="C7:H7"
            elif change=="link":
                final["log"]["cells"][0][0]["richText"]["texts"][0]["link"]+="x"
            elif change=="color":
                final["dropdown"]["colorValueMap"]["待处理"]="#123456"
            elif change=="duplicate":
                final["unique"]=False
            elif change=="first":
                data["after"]["image"]=final["image"]
            elif change=="newtext":
                data["after"]["values"][4]="未确认"
            else:
                final["values"][dict(text=4,progress=7,id=0)[change]]="变化"
            with self.subTest(change=change),self.assertRaises(ValueError):
                delivery.check(data,"image")

    def test_content_does_not_replace_existing_image_or_log(self):
        data,step=self.content_receipt(False)
        data["before"]["image"]=data["after"]["image"]=step["after"]["image"]
        self.assertFalse(delivery.check(data,"content")["image_empty"])
        data,step=self.content_receipt(True)
        data["before"]["image"]=step["after"]["image"]
        with self.assertRaises(ValueError):
            delivery.check(data,"content")

    def test_log_fill_single_cell_preserves_native_image_and_five_colors(self):
        data=self.log_receipt()
        links={"T-7":"https://files.example.test/batch/test.log"}
        self.assertTrue(delivery.check(data,"log",links=links)["verified"])
        for key in ("url","overlap","overwrite","image","color","four","owner","id","status","title"):
            trial=deepcopy(data)
            snap=trial["after"]
            if key=="url":
                snap["log"]["cells"][0][0]["richText"]["texts"][0]["link"]+="other"
            elif key=="overlap":
                trial["ranges"]=["E7:H7"]
            elif key=="overwrite":
                trial["before"]["log"]=snap["log"]
            elif key=="image":
                snap["image"]["cells"]=[[{}]]
            elif key=="color":
                snap["dropdown"]["options"][0]["color"]=snap["dropdown"]["colorValueMap"]["待处理"]="#012345"
            elif key=="four":
                snap["dropdown"]["options"].pop()
                del snap["dropdown"]["colorValueMap"]["设计如此"]
            else:
                snap["values"][dict(owner=8,id=0,status=7,title=5)[key]]="其他"
            with self.subTest(key=key),self.assertRaises(ValueError):
                delivery.check(trial,"log",links=links)
        with self.assertRaises(ValueError):
            delivery.check(data,"log",links={"T-8":links["T-7"]})

    def test_retest_verifies_individual_cells_and_five_options(self):
        def raw(col,part):
            return dict(rowIndices=[7],colIndices=[col],cells=[[dict(richText=dict(texts=[part]))]])
        rule=self.data["target"]["dropdown"]
        rule["last"]=20
        before=dict(id="table",sheetId="bugs",row=7,
                    values=["T-7","测试","","步骤","一","查看日志","预期","待复测","甲"],
                    image=raw("C",dict(type="image",resourceId="photo",width=64,height=32)),
                    log=raw("F",dict(type="link",text="查看日志",link="https://files.example.test/batch/test.log")),
                    dropdown=rule)
        after=deepcopy(before)
        after["values"][4]="二"
        after["values"][7]="设计如此"
        data=dict(id="table",sheetId="bugs",bug="T-7",row=7,includeDesign=True,before=before,after=after,
                  changes={"E":"二","H":"设计如此"},ranges=["E7","H7"])
        self.assertTrue(delivery.verify_retest(data)["verified"])
        for change in ("wide","lost","image","url","owner","color","multi","four","id","sheet"):
            other=deepcopy(data)
            snap=other["after"]
            if change=="wide":
                other["ranges"]=["E7:H7"]
            elif change=="lost":
                snap["log"]["cells"]=[[{}]]
            elif change=="image":
                snap["image"]["cells"][0][0]["richText"]["texts"][0]["resourceId"]="other"
            elif change=="url":
                snap["log"]["cells"][0][0]["richText"]["texts"][0]["link"]="https://files.example.test/batch/other.log"
            elif change=="owner":
                snap["values"][8]="乙"
            elif change=="color":
                snap["dropdown"]["colorValueMap"]["设计如此"]="#FFFFFF"
            elif change=="multi":
                snap["dropdown"]["multi"]=True
            elif change=="four":
                snap["dropdown"]["options"].pop()
                del snap["dropdown"]["colorValueMap"]["设计如此"]
                snap["values"][7]=other["changes"]["H"]="已通过"
            elif change=="id":
                snap["values"][0]="T-8"
            else:
                snap["sheetId"]="other"
            with self.subTest(change=change), self.assertRaises(ValueError):
                delivery.verify_retest(other)

    def shared_receipt(self,append=False):
        data,step=self.content_receipt(append)
        rows=[["T-"+str(i),"问题"+str(i),"","乙服 重现","乙版 故障"+str(i),"","正常","待处理","甲"]
              for i in range(2,7)]
        for values in (data["expected"],data["after"]["values"],step["after"]["values"]):
            values[3:5]=["甲服 邀请","甲新版 换队异常"]
        if not append:
            before=data["before"]["values"]
            before[3:5]=["甲服 邀请","甲旧版 旧记录"]
            rows.append(before[:])
        data.update(multiServer=True,scope=dict(id="table",sheetId="bugs",complete=True,
                    zone="甲服",version="甲新版",deployments={"甲服":["甲新版","甲旧版"],"乙服":["乙版"]},
                    rows=rows,last=len(rows)+1))
        return data,step

    def test_shared_table_rechecks_whole_page_then_only_same_server(self):
        data,step=self.shared_receipt()
        data["scope"]["rows"][0][1]=data["before"]["values"][1]
        self.assertEqual(delivery.check(data,"scope")["related"],[2])
        self.assertTrue(delivery.check(data,"content")["verified"])
        data["imageWrite"]=step
        self.assertTrue(delivery.check(data,"image")["verified"])
        self.data["target"]["dropdown"]["last"]=20
        data["after"]["dropdown"]=self.data["target"]["dropdown"]
        data["before"]["dropdown"]=self.data["target"]["dropdown"]
        data.update(includeDesign=True,changes={"E":data["expected"][4]})
        self.assertTrue(delivery.check(data,"retest")["verified"])

    def supplement_receipt(self,old=True):
        data,_=self.shared_receipt()
        data["scope"].update(zone="乙服",version="乙版")
        values=data["before"]["values"]
        before=self.log_receipt()["after" if old else "before"]
        if not old:
            values[5]=""
        values[4]="甲旧版 换队异常"
        data["scope"]["rows"][-1]=values[:]
        before.update(values=values[:],actual=dict(rowIndices=[7],colIndices=["E"],cells=[[dict(value=values[4])]]))
        data["supplement"]=dict(originZone="甲服",originVersion="甲旧版",sameSteps=True,sameSymptom=True,
                                reproduced=True,steps="乙服 邀请",proof="new-evidence",text="乙服 乙版 再次换队异常")
        link=deepcopy(self.log_receipt()["after"]["log"]["cells"][0][0]["richText"]["texts"][0])
        link["link"]=link["link"].replace("test.log","again.log")
        extra="\n"+data["supplement"]["text"]
        after=deepcopy(before)
        parts=[dict(type="text",text=values[4]+extra+(" " if old else ""))]
        if old:
            parts.append(link)
        after["actual"]["cells"]=[[dict(richText=dict(texts=parts))]]
        after["values"][4]="".join(p["text"] for p in parts)
        data.update(before=before,after=after,ranges=["E7"])
        if not old:
            filled=deepcopy(after)
            filled["values"][5]=link["text"]
            filled["log"]["cells"]=[[dict(richText=dict(texts=[link]))]]
            data["logFill"]=dict(after=filled,ranges=["F7"])
        return data,{data["bug"]:link["link"]}

    def test_supplement_keeps_original_server_and_verified_log(self):
        for old in (True,False):
            data,links=self.supplement_receipt(old)
            with self.assertRaises(ValueError):
                delivery.check(data,"scope")
            self.assertTrue(delivery.check(data,"supplement",links=links)["verified"])
            if not old:
                data["logFill"]["after"]["values"][4]="原文丢失"
                with self.assertRaises(ValueError):
                    delivery.check(data,"supplement",links=links)

    def test_cross_server_supplement_rejects_overwrite_or_unproven_match(self):
        for key in ("photo","original","prefix","link","progress","moved","version","steps","symptom",
                    "missing","written","blank","old","status","server","verified"):
            data,links=self.supplement_receipt()
            after=data["after"]
            item=data["supplement"]
            pieces=after["actual"]["cells"][0][0]["richText"]["texts"]
            if key=="photo":after["image"]["cells"]=[[{}]]
            if key=="original":after["log"]["cells"]=[[{}]]
            if key=="prefix":
                pieces[0]["text"]="新文字"
                after["values"][4]="新文字"+pieces[1]["text"]
            if key=="link":pieces[1]["link"]+="x"
            if key=="progress":after["values"][7]="已通过"
            if key=="moved":data["scope"]["rows"].reverse()
            if key=="version":item["originVersion"]="甲新版"
            if key=="steps":item["sameSteps"]=False
            if key=="symptom":item["sameSymptom"]=False
            if key=="missing":item["reproduced"]=False
            if key=="written":data["ranges"]=["E7:H7"]
            if key=="blank":item["proof"]=""
            if key=="old":item["text"]="甲服 甲新版 换队异常"
            if key=="status":after["dropdown"]["multi"]=True
            if key=="server":data["scope"]["zone"]="甲服"
            if key=="verified":links={}
            with self.subTest(key=key),self.assertRaises(ValueError):
                delivery.check(data,"supplement",links=links)

    def test_shared_table_blocks_unverified_mixed_shifted_or_wrong_build(self):
        for key in ("other","mixed","shifted","version","truncated","sheet","omitted","stale","incomplete"):
            data,_=self.shared_receipt()
            scope=data["scope"]
            if key in ("other","mixed"):
                values=data["before"]["values"]
                values[3:5]=["乙服 操作","乙版 事件" if key=="other" else "甲旧版 事件"]
                scope["rows"][-1]=values[:]
            elif key=="shifted":
                scope["rows"].reverse()
            elif key=="version":
                data["after"]["values"][4]="甲旧版 记录"
            elif key=="truncated":
                scope["rows"].pop(1)
            elif key=="sheet":
                scope["sheetId"]="other"
            elif key=="omitted":
                del data["scope"]
            elif key=="stale":
                scope["rows"][-1][1]="标题已改"
            else:
                scope["complete"]=False
            with self.subTest(key=key),self.assertRaises(ValueError):
                delivery.check(data,"content")

    def test_new_rows_cannot_duplicate_other_servers_by_id_title_or_symptom(self):
        data,step=self.shared_receipt(True)
        self.assertTrue(delivery.check(data,"content")["verified"])
        data["imageWrite"]=step
        self.assertTrue(delivery.check(data,"image")["verified"])
        for col,value in ((0,"T-7"),(1," 测 试 "),(4,"乙版 换队异常")):
            trial=deepcopy(data)
            trial["scope"]["rows"][0][col]=value
            with self.subTest(col=col),self.assertRaises(ValueError):
                delivery.check(trial,"scope")
            with self.assertRaises(ValueError):
                delivery.check(trial,"image")

    def test_non_adjacent_progress_reference_and_rich_cells(self):
        data,_=self.shared_receipt()
        before=data["before"]
        before["values"][5]="查看日志"
        before["log"]=self.log_receipt()["after"]["log"]
        before["image"]=self.log_receipt()["before"]["image"]
        data["scope"]["rows"][-1]=before["values"][:]
        data["after"]=deepcopy(before)
        data["current"]=dict(id="table",sheetId="bugs",bug="T-7",row=7,dropdown=deepcopy(before["dropdown"]))
        ref=deepcopy(data["current"])
        ref.update(row=3,bug="T-3")
        ref["dropdown"].update(first=3,last=3)
        data["reference"]=ref
        self.assertTrue(delivery.check(data,"progress")["verified"])
        for key in ("neighbor","image","link","wrong-sheet"):
            trial=deepcopy(data)
            if key=="neighbor":
                ref=trial["reference"]
                ref.update(row=6,bug="T-6")
                ref["dropdown"].update(first=6,last=6)
                ref["dropdown"]["options"].pop()
                del ref["dropdown"]["colorValueMap"]["设计如此"]
            elif key=="wrong-sheet":
                trial["reference"]["sheetId"]="other"
            else:
                trial["after"]["image" if key=="image" else "log"]["cells"]=[[{}]]
            with self.subTest(key=key),self.assertRaises(ValueError):
                delivery.check(trial,"progress")

    def test_progress_compares_new_row_to_actual_single_select(self):
        def cell(row):
            rule=deepcopy(self.data["target"]["dropdown"])
            rule.update(first=row,last=row)
            rule["options"][0]["color"]=rule["colorValueMap"]["待处理"]="#123456"
            rule["options"][-1]["color"]=rule["colorValueMap"]["设计如此"]="#ACCDEF"
            return dict(id="table",sheetId="sheet",row=row,bug="T-"+str(row),dropdown=rule)
        data=dict(id="table",sheetId="sheet",row=7,bug="T-7",reference=cell(6),current=cell(7))
        self.assertTrue(delivery.check(data,"progress")["verified"])
        for change in ("four","map","color","fifth","multi","loc","column","sheet","bug","same","source"):
            trial=deepcopy(data)
            current=trial["current"]
            rule=current["dropdown"]
            if change in ("four","source"):
                if change=="source":
                    rule=trial["reference"]["dropdown"]
                rule["options"].pop()
                del rule["colorValueMap"]["设计如此"]
            elif change=="map":
                rule.pop("colorValueMap")
            elif change=="color":
                rule["options"][0]["color"]=rule["colorValueMap"]["待处理"]="#123457"
            elif change=="fifth":
                rule["options"][-1]["color"]=rule["colorValueMap"]["设计如此"]="#DDE4ED"
            elif change=="multi":
                rule["multi"]=True
            elif change=="loc":
                rule["last"]=20
            elif change=="column":
                rule["column"]="G"
            elif change=="sheet":
                current["sheetId"]="other"
            elif change=="bug":
                current["bug"]="T-6"
            else:
                trial["reference"]=cell(7)
            with self.subTest(change=change),self.assertRaises(ValueError):
                delivery.check(trial,"progress")

    def test_new_round_and_priority(self):
        self.assertEqual(self.check("plan")["mode"],"copy")
        self.assertEqual([x["进度"] for x in load(self.archive)["cases"]],list(delivery.PROGRESS))
        self.reject("archive")
        self.check("check")
        self.data.update(intent="continue")
        self.assertEqual(self.check("plan")["mode"],"copy")
        self.data.update(intent="reuse")
        self.reject("plan")
        self.data.update(newRound=False,includeDesign=False,target=self.data["source"],name=self.data["source"]["name"])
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

    def test_design_decision_keeps_its_own_evidence(self):
        state=dict(status="设计如此",version="v3",evidence="当前行为")
        info=dict(sourceId="old-sheet",results={"T-2":state})
        with self.assertRaises(ValueError):
            delivery.review(load(self.archive),info)
        state["reason"]="需求方确认本版本适用"
        summary=delivery.review(load(self.archive),info)
        self.assertEqual(summary["groups"]["设计如此"],["T-2"])
        self.assertEqual(summary["groups"]["通过"],[])
        self.assertEqual(summary["groups"]["复现"],[])

    def test_mixed_dropdown_rows_and_case_sheet(self):
        w=load_workbook(self.old)
        sh=w["BUG"]
        w.create_sheet("测试用例",0)
        for n,items in ((2,delivery.WITH_DESIGN),(3,delivery.PROGRESS)):
            rule=DataValidation(type="list",formula1='"'+",".join(items)+'"')
            sh.add_data_validation(rule)
            rule.add("H2" if n==2 else "H3:H5")
        sh["H2"]="设计如此"
        w.save(self.file)
        rows,issues=audit.read_excel(self.file,case_sheet="测试用例")
        self.assertEqual(rows[2][7],"设计如此")
        self.assertTrue(any(s.startswith("H3 ") for s in issues))
        self.assertFalse(any(s.startswith("H2 ") for s in issues))
        w.close()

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
        for change in (lambda sh:setattr(sh["J1"],"value","备注"),
                       lambda sh:setattr(sh["X40"],"value","=1"),
                       lambda sh:setattr(sh["I55"],"comment",Comment("遗漏","QA")),
                       lambda sh:setattr(sh,"freeze_panes","A12"),
                       lambda sh:setattr(sh.column_dimensions["D"],"width",12),
                       lambda sh:setattr(sh.row_dimensions[3],"height",3),
                       lambda sh:setattr(sh["A1"],"fill",PatternFill()),
                       lambda sh:setattr(sh["B2"],"alignment",Alignment()),
                       lambda sh:setattr(sh["H5"],"alignment",Alignment(horizontal="left")),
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

    def test_eight_column_source_only_inserts_f_after_clear(self):
        source = self.file.with_name("eight.xlsx")
        clean = self.file.with_name("cleared.xlsx")
        archive = self.file.with_name("eight.json")
        w = load_workbook(self.file)
        sh = w.active
        sh.delete_cols(6)
        self.assertEqual(audit.header(sh),audit.IMAGE_HEADER)
        w.save(clean)
        sh["A2"],sh["B2"],sh["C2"],sh["F2"],sh["G2"],sh["H2"] = (
            "T-2","八列",'=DISPIMG("demo",1)',"正常","待复测","甲")
        w.save(source)
        w.close()
        self.data["source"]["dropdown"]["column"]="G"
        def check(stage,path):
            return delivery.check(self.data,stage,path,source,archive)
        check("archive",clean)
        item=load(archive)["cases"][0]
        self.assertTrue(audit.image_value(item["问题截图"]))
        self.assertNotIn("LOG地址",item)
        self.assertEqual(item["预期表现"],"正常")
        self.assertEqual(check("before-insert",clean)["insertBefore"],"F")
        check("check",self.file)
        for stage,path in (("check",clean),("before-insert",self.file)):
            with self.assertRaises(ValueError):
                check(stage,path)
        clean.write_bytes(source.read_bytes())
        with self.assertRaises(ValueError):
            check("before-insert",clean)

    def test_owner_dropdown_and_log_column_are_protected(self):
        self.reject("before-insert")
        self.check("check")
        dropdown=dict(first=2,last=5,multi=False,continuous=True,options=[dict(value="甲"),dict(value="乙")])
        self.data["source"]["ownerDropdown"]=dict(dropdown,column="I")
        self.reject()
        self.data["target"]["ownerDropdown"]=dict(dropdown,column="I")
        self.check("check")
        for key,value in (("column","H"),("last",4),("continuous",False),("options",[]),
                          ("options",[dict(value="甲")]),("options",[dict(value="待处理")])):
            with patch.dict(self.data["target"]["ownerDropdown"],{key:value}):
                self.reject()
        w=load_workbook(self.file)
        w.active.column_dimensions["F"].hidden=True
        w.save(self.file)
        w.close()
        self.reject()

    def test_keep_optional_existing_owner_validation(self):
        old,new=load_workbook(self.old),load_workbook(self.file)
        rule=DataValidation(type="list",formula1='"甲,乙"')
        rule.add("I2:I5")
        old.active.add_data_validation(rule)
        with self.assertRaisesRegex(ValueError,"输入方式改变"):
            delivery.compare_template(old.active,new.active,5)
        new.active.add_data_validation(deepcopy(rule))
        delivery.compare_template(old.active,new.active,5)
        old.close()
        new.close()

    def test_old_log_not_in_new_regression_text(self):
        w=load_workbook(self.old)
        w.active["F2"]="https://logs.example.invalid/files/test.log?token=private"
        w.save(self.old)
        w.close()
        archive=delivery.regression(self.data,self.old)
        self.assertEqual(archive["cases"][0]["LOG地址"],"见原表 F2")
        self.assertNotIn("private",json.dumps(archive))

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
        sh.append(["T-2","问题","#VALUE!","步骤\n二","实际","","预期","待复测","甲"])
        sh.append(["T-3","问题",None,"步骤","实际","","预期","待处理","乙"])
        rule = DataValidation(type="list",formula1='"'+",".join(delivery.PROGRESS)+'"')
        rule.add("H2:H3")
        sh.add_data_validation(rule)
        for n in (2,3):
            sh.cell(n,8).alignment = Alignment(horizontal="center",vertical="center")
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
        reply = dict(hasMore=False,returnedRange="A1:I2",rowIndices=[1,2],colIndices=list("ABCDEFGHI"),
                     csv="[row=1] "+",".join(audit.HEADER)+'\n[row=2] T-2,问题,,"步骤\n二",实际,,预期,待复测,甲\n')
        actual = audit.parse_reply(reply,"A1:I2")[2]
        self.assertTrue(audit.same_row(rows[2],actual))
        for i in (2,4,5,6,7,8):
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

    def test_timeout_checks_original_row_and_resource_before_any_retry(self):
        self.embed()
        rows,_=audit.read_excel(self.file)
        def confirm(bid,raw):
            return audit.check_image(self.file,rows,bid,raw,self.original,expected_row=2)
        self.assertTrue(confirm("T-2",self.raw)["original_checked"])
        with self.assertRaises(ValueError):
            audit.check_image(self.file,rows,"T-2",self.raw,self.original,expected_row=3)
        for reply in (dict(self.raw,cells=[[{}]]),dict(self.raw,complete=False),
                      dict(self.raw,rowIndices=[3]),deepcopy(self.raw)):
            if reply==self.raw:
                del reply["cells"][0][0]["richText"]["texts"][0]["resourceId"]
            with self.assertRaises(ValueError):
                confirm("T-2",reply)
        self.original.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            confirm("T-2",self.raw)

    def test_raw_proof_cannot_be_inferred_from_csv(self):
        for cell in (None,dict(value="URL"),dict(richText=dict(texts=[None])),
                     dict(richText=dict(texts=[dict(type="image",resourceId="id")]))):
            with self.assertRaises(ValueError):
                audit.raw_image(dict(self.raw,cells=[[cell]]),2)
        for key,value in (("success",False),("hasMore",True),("returnedRange","G2:G2"),("rowIndices",[3])):
            with self.assertRaises(ValueError):
                audit.raw_image(dict(self.raw,**{key:value}),2)


class LogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root/"batch"
        self.portal = "https://logs.example.invalid"
        self.url = self.portal+"/records/241"
        self.issue = "T-2"
        self.profile,self.proof = (self.root/x for x in ("private.json","proof.json"))
        self.profile.write_text(json.dumps(dict(log_portal=self.portal,log_directory=self.portal+"/files/")),encoding="utf-8")
        project=self.root/"test"
        (project/"log").mkdir(parents=True)
        event = "12:13:14 error in sample"
        data = event.encode("utf-8")
        (project/"log"/"test.log").write_bytes(data)
        (project/"log"/"events.log").write_bytes(b"sample diagnostic")
        (project/"log"/"frame.txt").write_bytes(b"sample frame")
        summary = logs.evidence(project,self.folder,"batch-A","capture")
        def when(n):
            return f"2026-01-01T12:13:{n:02d}+08:00"
        manifest=self.folder/"manifest.json"
        manifest.write_text(json.dumps(dict(load(manifest),captured=when(26))),encoding="utf-8")
        summary.update(attempted_at=when(30),finished_at=when(40))
        (self.folder/"upload.json").write_text(json.dumps(summary),encoding="utf-8")
        self.record = dict(url=self.url,resolvedUrl=self.url,restricted=True,matches=1,issue=self.issue,
                           files=load(manifest)["files"],
                           kind="record",id="241",name="test.log",bytes=len(data),projectVerified=True,
                           deviceVerified=True,uploadedAt=when(31),event=event,eventAt=when(14))
        self.item = dict(folder="batch",batch="batch-A",start=when(10),end=when(20),event=event,record=self.record)
        self.write()

    def write(self):
        self.proof.write_text(json.dumps({self.issue:self.item}),encoding="utf-8")

    def test_battle_link_requires_unique_directory_and_bound_event(self):
        manifest=self.folder/"manifest.json"
        manifest.write_text(json.dumps(dict(load(manifest),battle_key="match-a")),encoding="utf-8")
        self.record.update(battle_key="match-a",directoryMatches=1)
        self.item["battle"]=dict(key="match-a",tag="sample")
        self.write()
        self.assertEqual(logs.checked_links(self.profile,self.proof),{self.issue:self.url})
        for record,scope in ((dict(battle_key="old"),{}),(dict(directoryMatches=2),{}),
                             (dict(directoryMatches=True),{}),({},dict(key="other")),({},dict(tag="another"))):
            with patch.dict(self.record,record),patch.dict(self.item["battle"],scope),self.assertRaises(ValueError):
                logs.checked_link(self.portal,self.folder,self.issue,self.item)

    def test_battle_offsets_keep_late_event_and_exclude_neighbours(self):
        file=self.root/"window.log"
        start,end="开始 battleId=71","结束 battleId=71"
        header="上场 PopupEvent 抽取\r\n".encode()
        chunk=("\r\n".join([start]+["PopupEvent 等待"]*55+["PopupEvent 抽取",end])+"\r\n").encode()
        file.write_bytes(header+chunk+header)
        scope=dict(tag="battleId=71",startLine=start,endLine=end,startOffset=len(header),endOffset=len(header+chunk))
        self.assertEqual(len(logs.window_events(file,scope,"PopupEvent")),56)
        self.assertTrue(logs.battle_event(file,"抽取",scope))
        self.assertFalse(logs.battle_event(file,"等待",scope))
        self.assertFalse(logs.battle_event(file,"上场",scope))
        for edit in (dict(startOffset=1),dict(endOffset=len(header+chunk)-1),dict(tag="battleId=7"),
                     dict(startOffset=False),dict(endOffset=len(header+chunk+header)),dict(startLine="其他 battleId=71")):
            with self.assertRaises(ValueError):
                logs.battle_event(file,"抽取",dict(scope,**edit))
        file.write_bytes(header+chunk.replace(b"PopupEvent",b"battleId=712",1)+header)
        with self.assertRaisesRegex(ValueError,"混有其他战局"):
            logs.battle_event(file,"抽取",scope)
        del scope["endOffset"]
        with self.assertRaises(ValueError):
            logs.battle_event(file,"抽取",scope)

    def test_battle_event_does_not_cross_sessions_or_match_shorter_id(self):
        file=self.root/"multiple.log"
        a,b="start battleId=71","end battleId=71"
        scope=dict(tag="battleId=71",startLine=a,endLine=b)
        file.write_text("battleId=710 failure\n"+a+"\nready\n"+b,encoding="utf-8")
        self.assertFalse(logs.battle_event(file,"failure",dict(tag=scope["tag"])))
        self.assertFalse(logs.battle_event(file,"failure",scope))
        self.assertTrue(logs.battle_event(file,"ready",scope))
        file.write_text(a+"\nready\nready\n"+b,encoding="utf-8")
        self.assertFalse(logs.battle_event(file,"ready",scope))
        file.write_text(a+"\nready\n"+b+"\n"+a+"\n"+b,encoding="utf-8")
        self.assertFalse(logs.battle_event(file,"ready",scope))

    def test_record_file_and_exact_id(self):
        for kind,path in (("record","/records/241"),("file","/files/test.log"),("record","/detail?id=241")):
            url=self.portal+path
            with patch.dict(self.record,dict(kind=kind,url=url,resolvedUrl=url)):
                self.write()
                self.assertEqual(logs.checked_links(self.profile,self.proof),{self.issue:url})

    def test_reject_portal_guessed_path_secrets_and_wrong_origin(self):
        for url in (self.portal,self.portal+"/",self.portal+"/records/24",self.url+"?token=private",
                    self.url+"?id=241&sign=secret",self.url+"#fragment",self.url.replace("https:","http:"),
                    self.url.replace("logs.","user:password@logs."),self.portal+".other/records/241",
                    self.portal+"/%2E%2E/241",self.portal+"/session/241",self.url+"?key=private"):
            with self.subTest(url=url),patch.dict(self.record,dict(url=url,resolvedUrl=url)),self.assertRaises(ValueError):
                logs.checked_link(self.portal,self.folder,self.issue,self.item)

    def test_hfs_parentheses_cross_day_and_all_file_hashes(self):
        directory = self.portal+"/sample%20%28QA%29/"
        url=directory+"test.log"
        self.profile.write_text(json.dumps(dict(log_portal=self.portal,log_directory=directory)),encoding="utf-8")
        upload=self.folder/"upload.json"
        attempt=dict(load(upload),attempted_at="2026-01-02T00:00:04+08:00",finished_at="2026-01-02T00:00:09+08:00")
        upload.write_text(json.dumps(attempt),encoding="utf-8")
        self.record.update(url=url,resolvedUrl=url,kind="file",uploadedAt="2026-01-02T00:00:05+08:00")
        self.write()
        self.assertEqual(logs.checked_links(self.profile,self.proof),{self.issue:url})
        for bad in (self.portal+"/other/test.log",directory+"other/test.log",directory+"%2Ftest.log"):
            with patch.dict(self.record,dict(url=bad,resolvedUrl=bad)),self.assertRaises(ValueError):
                logs.checked_link(directory,self.folder,self.issue,self.item)
        self.record["files"]["events.log"]["sha256"]="0"*64
        self.write()
        with self.assertRaises(ValueError):
            logs.checked_links(self.profile,self.proof)

    def test_cross_check_file_and_both_time_windows(self):
        for key,value in (("event","other"),("eventAt",self.record["uploadedAt"]),("matches",2),
                          ("uploadedAt",self.record["eventAt"]),("name","new.log"),("bytes",1),
                          ("issue","T-3"),("restricted",False),("resolvedUrl",self.portal),
                          ("projectVerified",False),("deviceVerified",False),("eventAt","2026-01-01T12:13:14")):
            with self.subTest(key=key),patch.dict(self.record,{key:value}),self.assertRaises(ValueError):
                logs.checked_link(self.portal,self.folder,self.issue,self.item)
        with patch.dict(self.item,{"event":"absent"}),patch.dict(self.record,{"event":"absent"}),self.assertRaises(ValueError):
            logs.checked_link(self.portal,self.folder,self.issue,self.item)
        path = self.folder/"test.log"
        path.write_bytes(path.read_bytes().replace(b"error",b"other"))
        with self.assertRaises(ValueError):
            logs.checked_links(self.profile,self.proof)

    def test_log_cell_and_readback(self):
        raw = dict(rowIndices=[2],colIndices=["F"],returnedRange="F2:F2",cells=[[{}]])
        self.assertEqual(audit.raw_log(raw,2),("",""))
        raw["cells"]=[[dict(value=self.url,hyperlink=dict(url=self.url))]]
        self.assertEqual(audit.raw_log(raw,2),(self.url,self.url))
        for cell in ({"richText":{"texts":[{}]}},{"value":self.url,"hyperlink":self.portal},{"formula":"=1"}):
            with self.assertRaises(ValueError):
                audit.raw_log(dict(raw,cells=[[cell]]),2)
        w=Workbook()
        c=w.active["F2"]
        c.value=self.url
        c.hyperlink=self.portal
        with self.assertRaises(ValueError):
            audit.log_cell(c)
        c.hyperlink=self.url
        self.assertEqual(audit.log_cell(c),self.url)
        w.close()

    def test_single_rich_link_needs_csv_raw_excel_and_backend(self):
        text = "查看日志 · 01/02 00:01（B端）"
        part = dict(type="link",subType="path",text=text,link=self.url)
        raw = dict(rowIndices=[2],colIndices=["F"],returnedRange="F2:F2",
                   cells=[[dict(richText=dict(texts=[part]))]])
        self.assertEqual(audit.raw_log(raw,2),(text,self.url))
        row=("T-2","问题","","步骤","实际",text,"预期","待复测","甲")
        rows={1:audit.HEADER,2:row}
        self.assertEqual(audit.audit(rows)["logs_pending"],[self.issue])
        self.assertFalse(audit.audit(rows)["issues"])
        w=Workbook()
        c=w.active["F2"]
        c.value=text
        c.hyperlink=self.url
        targets={2:audit.log_cell(c)}
        w.close()
        args=dict(links={self.issue:self.url},raw_logs={self.issue:raw},log_targets=targets)
        self.assertFalse(audit.audit(rows,**args)["issues"])
        for field,value in (("raw_logs",{}),("log_targets",{}),("log_targets",{2:self.url+"0"}),("links",{})):
            self.assertTrue(audit.audit(rows,**dict(args,**{field:value}))["issues"])
        for field,value in (("link",self.url+"0"),("text","查看日志"),("type","text"),("subType","other")):
            with patch.dict(part,{field:value}):
                self.assertTrue(audit.audit(rows,**args)["issues"])
        raw["cells"][0][0]["richText"]["texts"].append(part)
        with self.assertRaises(ValueError):
            audit.raw_log(raw,2)

    def test_csv_layouts_and_assignment_width(self):
        for layout,col in zip(audit.HEADERS,"IHG"):
            fields = dict(zip(audit.HEADER,("T-2","问题","","步骤","实际",self.url,"预期","待复测","甲")))
            row = [fields[key] for key in layout]
            raw = dict(returnedRange="A1:"+col+"2",rowIndices=[1,2],colIndices=list("ABCDEFGHI"[:len(row)]),
                       hasMore=False,csv="[row=1] "+",".join(layout)+"\n[row=2] "+",".join(row))
            path = self.root/"reply.json"
            path.write_text(json.dumps(raw),encoding="utf-8")
            rows = audit.read_csv_reply(path)
            report = audit.audit(rows,links={self.issue:self.url} if col=="I" else None)
            if col!="I":
                self.assertTrue(audit.audit(rows,links={self.issue:self.url})["issues"])
            self.assertEqual(report["issues"],[])
            self.assertEqual(report["legacy_read_only"],col!="I")
            self.assertEqual(report["candidates"][0]["id"],"T-2")
            if col=="I":
                self.assertEqual(audit.audit(rows)["logs_pending"],["T-2"])
                self.assertTrue(audit.audit(rows,links={})["issues"])
                self.assertTrue(audit.audit({1:layout,2:tuple(row[:5]+[self.url+"?token=fake"]+row[6:])})["issues"])
            if col!="G":
                self.assertTrue(audit.same_row(tuple(row[:2]+["[图片]"]+row[3:]),rows[2]))
            with self.assertRaises(ValueError):
                audit.parse_reply(dict(raw,colIndices=raw["colIndices"][:-1]),raw["returnedRange"])

    def test_log_cli_preflight_and_postcheck_do_not_print_address(self):
        xlsx,reply,cell = (self.root/name for name in ("test.xlsx","csv.json","cell.json"))
        for value,expected in (("",False),(self.url,True),(self.url+"1",False)):
            w = Workbook()
            sh = w.active
            sh.title = "BUG"
            row = ["T-2","问题","","步骤","实际",value,"预期","待复测","甲"]
            sh.append(audit.HEADER)
            sh.append(row)
            for col,names in (("H",delivery.PROGRESS),("I",("甲","乙"))):
                rule = DataValidation(type="list",formula1='"'+",".join(names)+'"')
                rule.add(col+"2")
                sh.add_data_validation(rule)
            sh["H2"].alignment=Alignment(horizontal="center",vertical="center")
            w.save(xlsx)
            w.close()
            raw = dict(returnedRange="A1:I2",rowIndices=[1,2],colIndices=list("ABCDEFGHI"),
                       hasMore=False,csv="[row=1] "+",".join(audit.HEADER)+"\n[row=2] "+",".join(row))
            reply.write_text(json.dumps(raw),encoding="utf-8")
            cell.write_text(json.dumps(dict(rowIndices=[2],colIndices=["F"],cells=[[dict(value=value)]])),encoding="utf-8")
            proc=subprocess.run([sys.executable,"-B","-X","utf8",audit.__file__,"--profile",str(self.profile),
                                 "--log-proof",str(self.proof),"--log-id","T-2","--log-raw",str(cell),
                                 "--xlsx",str(xlsx),"--reply",str(reply)],capture_output=True,encoding="utf-8")
            self.assertNotIn(self.portal,proc.stdout+proc.stderr)
            self.assertEqual(proc.returncode,int(value.endswith("2411")),proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["log"],dict(cell="F2",present=bool(value),matched=expected))

    def test_log_write_and_raw_read_have_different_shapes(self):
        guide=(Path(__file__).resolve().parents[1]/"references/dingtalk.md").read_text(encoding="utf-8")
        self.assertIn("$value = @{type='richText';texts=@($part)}",guide)
        self.assertNotIn("@{type='richText';richText=",guide)
        part=dict(type="link",subType="path",text="查看日志",link=self.url)
        cell=dict(type="richText",texts=[part])
        sample=dict(rowIndices=[2],colIndices=["F"],cells=[[cell]])
        with self.assertRaises(ValueError):
            audit.raw_log(sample,2)
        sample["cells"]=[[dict(richText=dict(texts=cell["texts"]))]]
        self.assertEqual(audit.raw_log(sample,2),("查看日志",self.url))

    def test_realistic_rich_link_and_native_image_in_same_export(self):
        # 共用合成的原生单元格图片。进度四档，修复人员普通文本。
        image = ImageTests("test_rich_image_and_empty_csv")
        image.setUp()
        self.addCleanup(image.doCleanups)
        text = "查看日志 · 01/01 12:13（B端）"
        w = load_workbook(image.file)
        sh = w.active
        sh.freeze_panes="B2"
        sh["F2"]=text
        sh["F2"].hyperlink=self.url
        sh.data_validations.dataValidation.clear()
        for n in range(2,41):
            rule=DataValidation(type="list",formula1='"'+",".join(delivery.PROGRESS)+'"')
            rule.add(f"H{n}")
            sh.add_data_validation(rule)
        w.save(image.file)
        w.close()
        image.embed()
        row = ["T-2","问题","","步骤\n二","实际",text,"预期","待复测","甲"]
        raw = dict(rowIndices=[2],colIndices=["F"],returnedRange="F2:F2",
                   cells=[[dict(richText=dict(texts=[dict(type="link",subType="path",text=text,link=self.url)]))]])
        targets={}
        rows,issues=audit.read_excel(image.file,targets)
        self.assertEqual(issues,[])
        self.assertTrue(audit.same_row(rows[2],tuple(row)))
        self.assertTrue(audit.check_image(image.file,rows,self.issue,image.raw,image.original)["original_checked"])
        links=logs.checked_links(self.profile,self.proof)
        result=audit.audit(rows,links=links,raw_logs={self.issue:raw},log_targets=targets)
        self.assertEqual(result["issues"],[])
        self.assertEqual(result["logs_pending"],[])
        self.assertEqual(result["candidates"],[dict(id="T-2",row=2,status="待复测")])
        self.assertNotIn(self.url,json.dumps(result))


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
