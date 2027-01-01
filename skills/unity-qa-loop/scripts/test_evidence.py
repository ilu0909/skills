"""用独立构造的观察记录检查截图、邀请、结算与表格回读。"""
import io
import json
from pathlib import Path
import shutil
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from lupa.lua51 import LuaRuntime

import feature_cases
import log_evidence as logs
import resolve_owner as owner
import unity_probe as probe


def png():
    def chunk(key,content):
        return struct.pack(">I",len(content))+key+content+struct.pack(">I",zlib.crc32(key+content))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,0,0,0,0))+
            chunk(b"IDAT",zlib.compress(b"\0\0"))+chunk(b"IEND",b""))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name).resolve()
        self.a,self.b=(self.folder/name for name in ("a","b"))
        self.a.mkdir()
        self.b.mkdir()

    def test_full_frame_single_request_waits_and_requires_visual_review(self):
        u=probe.Unity(self.a,123,9999)
        path=self.b/"frame.png"
        vm=LuaRuntime()
        vm.execute("""UnityEngine={Time={frameCount=71},Screen={width=1,height=1},
            ScreenCapture={CaptureScreenshot=function(path) save(path) end}}""")
        calls=[]
        def save(name):
            calls.append(Path(name))
            Path(name).write_bytes(png())
        def bridge(op="status",**kwargs):
            if op=="status":
                return dict(playing=True,lua=True)
            self.assertEqual(op,"eval")
            return dict(vm.execute(kwargs["code"]))
        vm.globals().save=save
        with patch.object(u,"bridge",bridge):
            receipt=u.capture_frame(path)
            self.assertEqual(receipt["size"],(1,1))
            self.assertTrue(receipt["review_required"])
            with self.assertRaises(ValueError):
                u.capture_frame(self.b/"second.png")
            with self.assertRaises(ValueError):
                u.capture_frame(path)
        self.assertEqual(calls,[path])

    def test_incomplete_shifted_size_or_corrupt_frame(self):
        path=self.b/"screen.png"
        path.write_bytes(png())
        with self.assertRaises(ValueError):
            probe.wait_frame(path,(10,10),.5)
        for data in (png()[:-1],png()+b"!",png()[:-5]+b"abcde"):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                probe.png_size(path)

    def test_binding_does_not_survive_pid_reuse(self):
        u=probe.Unity(self.a,7,5012)
        u.started="100"
        with patch.object(probe,"guard",return_value=("localhost","101")),patch.object(
                probe.socket,"create_connection") as send:
            with self.assertRaises(ValueError):
                u.bridge()
            send.assert_not_called()

    def test_large_log_batch_and_wrong_content(self):
        expected=17*1024*1024
        source=self.a/"test.log"
        source.write_bytes(b"x"*expected)
        (self.a/"event.txt").write_bytes(b"event")
        for file in self.a.iterdir():
            shutil.copyfile(file,self.b/file.name)
        (self.a/"manifest.json").write_text(json.dumps(dict(case="T",files=logs.batch(self.a))),"utf8")
        (self.a/"upload.json").write_text(json.dumps(dict(case="T",bytes=expected+5,count=2)),"utf8")
        result=logs.compare_download(self.a,self.b,"T")
        self.assertEqual(result,dict(phase="matched_files_only",count=2,bytes=expected+5))
        for data in (b"other",b"more!!",b"less"):
            (self.b/"event.txt").write_bytes(data)
            with self.assertRaises(ValueError):
                logs.compare_download(self.a,self.b,"T")
        (self.b/"event.txt").unlink()
        with self.assertRaises(ValueError):
            logs.compare_download(self.a,self.b,"T")
        for n in (2,4):
            with self.assertRaises(ValueError):
                logs.stream_digest(io.BytesIO(b"abc"),n)

    def seat_receipt(self,reverse=False):
        def frame(second):
            return dict(side="B",role_key="lead",team_key="pair",matching=False,foreground=True,
                        seat=2,member_key="peer",at="2025-01-01T00:00:0%dZ"%second,shot="frame%d"%second,
                        members=[dict(seat=1,member_key="lead",virtual=False,kind="player"),
                                 dict(seat=2,member_key="peer",virtual=True,kind="exclusive")],
                        badge="robot",friendButton=dict(activeInHierarchy=False,visible=False,
                                                        interactable=True,bindings=["onTap"]))
        push=dict(side="A",role_key="friend",receivedBy="B",changedAt="2025-01-01T00:00:02Z",
                  receivedAt="2025-01-01T00:00:03Z",log=dict(event="friend_updated",
                  team_key="pair",seat=2,member_key="peer",isShow=False))
        push["from"],push["to"]=("other","idle") if reverse else ("idle","other")
        return dict(authorized=True,testDeployment=True,controlled=True,mutual_friends=True,passive=True,
                    friendRequestSent=False,before=frame(1),after=frame(4),push=push)

    def review_seat(self,data,direction="join",kind="exclusive",friend=None,hit_test=False):
        meta=dict(feature="组队",round="t",version="v")
        case=dict(id="seat",mode="multi",sides=["B","A"],steps="保持房间，另一端改变状态",
                  check=dict(type="seat_refresh",seat=2,member="peer",kind=kind,room="pair",direction=direction),
                  expect=dict(button_hidden=True,original_badge="robot" if kind=="exclusive" else "clone",badge_kept=True))
        if kind=="player":
            case["check"]["friend"]=friend
            case["expect"]=dict(before_ok=True,after_ok=True,clickable=not friend)
        elif hit_test:
            case["expect"].update(before_ok=True,after_ok=True)
        item=dict(mode="multi",phase="acceptance",at="2025-01-01T01:01:00Z",version="v",
                  evidence={"A":"peer-report","B":"frame-pair"},actual=data)
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results={"seat":item}))

    def test_seat_refresh_join_reset_leave_and_binding_without_click(self):
        for reverse in (False,True):
            data=self.seat_receipt(reverse)
            direction="leave" if reverse else "join"
            self.assertTrue(self.review_seat(data,direction)["all_verified"])
            data["after"]["friendButton"].update(activeInHierarchy=True,visible=True)
            data["push"]["log"]["isShow"]=True
            report=self.review_seat(data,direction)
            self.assertEqual(report["differences"],{"seat":["button_hidden"]})
            observed=report["observations"]["seat"]
            self.assertTrue(observed["clickable"] and observed["badge_kept"] and observed["logged_show"])
            data["after"]["friendButton"].update(bindings=[],interactable=False)
            report=self.review_seat(data,direction)
            self.assertEqual(report["groups"]["差异"],["seat"])
            self.assertFalse(report["observations"]["seat"]["clickable"])
            self.assertTrue(report["observations"]["seat"]["bindings_changed"])

    def test_seat_refresh_demands_same_undisturbed_room_and_real_push(self):
        for target,change in (("",dict(mutual_friends=False)),("",dict(passive=False)),
                              ("",dict(friendRequestSent=True)),("push",dict(side="B")),
                              ("push",dict(to="pair")),("push",dict(receivedAt="2025-01-01T00:00:05Z")),
                              ("after",dict(team_key="other")),("after",dict(matching=True)),
                              ("after",dict(role_key="other")),("after",dict(seat=1)),
                              ("after",dict(shot="frame1")),("after",dict(foreground=False)),
                              ("friendButton",dict(bindings=None)),("log",dict(seat=1))):
            data=self.seat_receipt()
            obj=data["after"][target] if target=="friendButton" else data["push"][target] if target=="log" else data.get(target,data)
            obj.update(change)
            with self.subTest(target=target,change=change):
                self.assertEqual(self.review_seat(data)["groups"]["阻塞"],["seat"])
        self.assertEqual(self.review_seat(self.seat_receipt(),"leave")["groups"]["阻塞"],["seat"])

    def player_seat(self,friend,leave=True):
        data=self.seat_receipt(leave)
        for sample in (data["before"],data["after"]):
            sample["members"][1].update(virtual=False,kind="player",controlled=True,
                                        isFriend=friend,peerFriend=friend)
            sample["badge"]=""
            sample["friendButton"].update(activeInHierarchy=not friend,visible=not friend,hitArea=not friend)
        data["push"]["log"]["isShow"]=not friend
        return data

    def test_same_seat_friend_and_nonfriend_controls(self):
        for leave in (False,True):
            direction="leave" if leave else "join"
            for friend in (False,True):
                data=self.player_seat(friend,leave)
                report=self.review_seat(data,direction,"player",friend)
                self.assertTrue(report["all_verified"])
                self.assertIs(report["observations"]["seat"]["hit_area"],not friend)
                self.assertFalse(data["friendRequestSent"])

    def test_transparent_hotspot_fails_for_exclusive_and_friend(self):
        for kind in ("exclusive","player"):
            data=self.seat_receipt(True) if kind=="exclusive" else self.player_seat(True)
            for slot in ("before","after"):
                data[slot]["friendButton"]["hitArea"]=slot=="after"
            report=self.review_seat(data,"leave",kind,True,True)
            self.assertEqual(report["differences"]["seat"],["after_ok"])
            self.assertTrue(report["observations"]["seat"]["button_hidden"])
            del data["after"]["friendButton"]["hitArea"]
            self.assertEqual(self.review_seat(data,"leave",kind,True,True)["groups"]["阻塞"],["seat"])
        self.assertEqual(self.review_seat(self.seat_receipt(),hit_test=True)["groups"]["阻塞"],["seat"])

    def test_nonfriend_must_remain_usable_after_other_friend_leaves(self):
        for key,value in (("activeInHierarchy",False),("visible",False),("hitArea",False),
                          ("bindings",[]),("interactable",False)):
            data=self.player_seat(False)
            data["after"]["friendButton"][key]=value
            report=self.review_seat(data,"leave","player",False)
            self.assertEqual(report["differences"]["seat"],["after_ok","clickable"])
        data=self.player_seat(False)
        data["before"]["friendButton"]["hitArea"]=False
        self.assertEqual(self.review_seat(data,"leave","player",False)["differences"]["seat"],["before_ok"])

    def test_control_room_identity_and_relation_cannot_change(self):
        for change in (dict(controlled=False),dict(isFriend=True),dict(peerFriend=True),dict(virtual=True),
                       dict(member_key="friend"),dict(seat=3)):
            data=self.player_seat(False)
            data["after"]["members"][1].update(change)
            self.assertEqual(self.review_seat(data,"leave","player",False)["groups"]["阻塞"],["seat"])
        for target,key,val in (("push","role_key","peer"),("after","team_key","new"),(None,"friendRequestSent",True)):
            data=self.player_seat(False)
            (data[target] if target else data)[key]=val
            self.assertEqual(self.review_seat(data,"leave","player",False)["groups"]["阻塞"],["seat"])

    def test_clone_badge_change_is_independent_of_button(self):
        data=self.seat_receipt()
        data["push"].pop("log")
        for sample in (data["before"],data["after"]):
            sample["members"][1].update(kind="clone",owner="owner")
            sample["badge"]="clone"
        data["after"]["badge"]=""
        self.assertEqual(self.review_seat(data,kind="clone")["differences"],{"seat":["badge_kept"]})
        data["after"]["members"][1]["owner"]="other"
        self.assertEqual(self.review_seat(data,kind="clone")["groups"]["阻塞"],["seat"])

    def team_appearance_receipt(self,path="return"):
        original=dict(avatar="old",gender="a")
        edited=dict(avatar="new",gender="b")
        rule=dict(type="appearance_team",path=path,mode="pair",zone="zone",role_key="owner",partner="virtual",**edited)
        def sample(n,room):
            return dict(at="2025-01-01T00:00:0%dZ"%n,proof="frame%d"%n,team_key=room,
                        zone="zone",version="测试版",role_key="owner",partner="virtual",mode="pair")
        def view(n,room,values,action):
            members=[dict(member_key="owner",seat=1,virtual=False),
                     dict(member_key="virtual",seat=2,kind="exclusive",virtual=True,**values)] if room else []
            return dict(sample(n,room),members=members,profile=values.copy(),listing=values.copy(),action=action)
        room="first" if path=="return" else None
        data=dict(testDeployment=True,authorized=True,controlled=True,renameRequested=False,
                  before=view(0,room,original,"before"))
        for phase,n,values in (("edit",1,edited),("restore",4,original)):
            save=dict(sample(n,room),code=0,values=values.copy(),away=room is not None)
            record=view(n+1,room or phase,values,"return" if room else "create")
            data[phase]=dict(save=save,observed=record)
        expect={p+"_"+k:True for p in ("edit","restore") for k in ("profile","listing","seat")}
        return rule,data,expect

    def test_team_appearance_new_team_and_same_team_are_independent(self):
        for path in ("new","return"):
            rule,data,expect=self.team_appearance_receipt(path)
            self.assertTrue(self.review_case(rule,data,expect)["all_verified"])
            data["edit"]["observed"]["action"]="reinvite"
            self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"])

    def test_team_appearance_reinvite_cannot_erase_stale_seat_in_either_direction(self):
        rule,data,expect=self.team_appearance_receipt()
        for phase,n,previous in (("edit",3,data["before"]),("restore",6,data["edit"]["observed"])):
            frame=data[phase]["observed"]
            again=json.loads(json.dumps(frame))
            again.update(proof=phase,action="reinvite",removed=True,at="2025-01-01T00:00:0%dZ"%n)
            data[phase]["reinvite"]=again
            frame["members"][1].update(previous["profile"])
        report=self.review_case(rule,data,expect)
        self.assertEqual(report["differences"]["sample"],["edit_seat","restore_seat"])
        observed=report["observations"]["sample"]
        for p in ("edit","restore"):
            self.assertTrue(observed[p+"_reinvite_seat"] and observed[p+"_listing"])
            self.assertFalse(observed[p+"_seat_avatar"] or observed[p+"_seat_gender"])
        self.assertFalse(any("nickname" in key for key in observed))

    def test_team_appearance_blocks_mixed_rooms_failed_save_and_missing_values(self):
        for key in ("room","failed","missing","owner","away","old","receipt","restore"):
            rule,data,expect=self.team_appearance_receipt()
            step=data["edit"]
            if key=="room":step["observed"]["team_key"]="second"
            if key=="failed":step["save"]["code"]=1
            if key=="missing":del step["observed"]["listing"]["gender"]
            if key=="owner":step["observed"]["members"][1]["member_key"]="unrelated"
            if key=="away":step["save"]["away"]=False
            if key=="old":step["save"]["version"]="上版"
            if key=="receipt":step["observed"]["proof"]=step["save"]["proof"]
            if key=="restore":del data["restore"]
            self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"],key)
        rule,data,expect=self.team_appearance_receipt("new")
        del data["before"]["listing"]
        self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"])
        rule,data,expect=self.team_appearance_receipt()
        rule["nickname"]="new"
        with self.assertRaises(ValueError):
            self.review_case(rule,data,expect)

    def test_team_appearance_only_checks_modified_fields_and_final_restore(self):
        rule,data,expect=self.team_appearance_receipt()
        del rule["gender"]
        data["edit"]["observed"]["listing"].update(avatar="other",gender="a")
        data["restore"]["observed"]["profile"]["avatar"]="new"
        report=self.review_case(rule,data,expect)
        self.assertNotIn("edit_seat_gender",report["observations"]["sample"])
        self.assertEqual(report["differences"]["sample"],["edit_listing","restore_profile"])

    def combo_receipt(self):
        rule=dict(type="combo_skill",part="current",mode="pair",battle_key="game",zone="zone",
                  role_key="owner",partner="mate",template="chosen")
        def template(tid,mode="pair",active=True,skills=None):
            return dict(tid=tid,mode=mode,open=active,comboSkillsTid=skills or [21])
        rows=[template("chosen"),template("closed",active=False,skills=[21,22]),
              template("other","solo",skills=[23,24]),template("available",skills=[23])]
        data=dict(runtime=dict(zone="zone",mode="pair",version="测试版",proof="map",
                               comboTemplates=rows,icons={"21":"one","22":"two"}))
        for n,name in enumerate(("before","pick","loading","bar","settlement","restored")):
            frame=dict(mode="pair",zone="zone",role_key="owner",at="2025-01-01T00:00:0%dZ"%n,proof=name)
            data[name]=frame
            if name in ("before","restored"):
                frame.update(choice="original")
                continue
            frame.update(battle_key="game")
            if name=="bar":
                frame.update(member_key="owner",panel="battle-bar",visible=True,comboSkill=21,icon="one")
                continue
            frame["members"]=[dict(member_key=who) for who in ("mate","owner")]
            if name!="settlement":
                for member in frame["members"]:
                    member.update(controllableUnitList=[dict(comboSkill=21),dict(comboSkill=22)],icon="one")
        data["pick"]["template"]="chosen"
        expect=dict(pick=True,loading=True,bar=True,settlement=True,restored=True)
        return rule,data,expect

    def test_combo_single_shared_id_never_covers_other_subskill(self):
        rule,data,expect=self.combo_receipt()
        report=self.review_case(rule,data,expect)
        self.assertTrue(report["all_verified"])
        self.assertEqual(report["observations"]["sample"]["open_counts"],[1,1])
        rule["part"]="other"
        report=self.review_case(rule,data,expect)
        self.assertEqual(report["groups"]["阻塞"],["sample"])
        self.assertIn("条件不足",report["observations"]["sample"]["blocked"])
        self.assertFalse(report["all_verified"])

    def test_combo_checks_both_slots_icon_bar_and_original_mode(self):
        rule,data,expect=self.combo_receipt()
        data["pick"]["members"][0]["controllableUnitList"][0]["comboSkill"]=22
        data["loading"]["members"][1]["icon"]="different"
        data["bar"]["comboSkill"]=22
        data["settlement"]["members"][0]["icon"]="different"
        data["restored"]["choice"]="changed"
        self.assertEqual(self.review_case(rule,data,expect)["differences"]["sample"],list(expect))

    def test_combo_requires_runtime_and_same_battle(self):
        for key in ("instance","mode","version","closed","template","unit","icon","bar","team","restore"):
            rule,data,expect=self.combo_receipt()
            if key=="instance":data["loading"]["battle_key"]="old"
            if key=="mode":data["runtime"]["mode"]="solo"
            if key=="version":data["runtime"]["version"]="old"
            if key=="closed":data["runtime"]["comboTemplates"][0]["open"]=False
            if key=="template":data["pick"]["template"]="available"
            if key=="unit":data["pick"]["members"][1]["controllableUnitList"]=[]
            if key=="icon":del data["pick"]["members"][0]["icon"]
            if key=="bar":data["bar"]["member_key"]="mate"
            if key=="team":data["settlement"]["members"][1]["member_key"]="other"
            if key=="restore":data["restored"]["mode"]="other"
            self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"],key)

    def test_combo_multiple_subskills_require_current_assignment(self):
        rule,data,expect=self.combo_receipt()
        rule["part"]="other"
        data["runtime"]["comboTemplates"][0]["comboSkillsTid"]=[22,21]
        self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"])
        rule.update(assignment={"owner":21,"mate":22},assignmentProof="actualRules")
        self.assertEqual(self.review_case(rule,data,expect)["differences"]["sample"],["pick","loading"])
        for name in ("pick","loading"):
            mate=data[name]["members"][0]
            mate["controllableUnitList"][0]["comboSkill"]=22
            mate["icon"]="two"
        self.assertTrue(self.review_case(rule,data,expect)["all_verified"])

    def switch_receipts(self,origin="leader",released=False,virtual=False):
        sides=["A","B"]
        rule=dict(type="team_switch",room="pair",leader="lead",subject="guest",origin=origin,
                  target="released" if released else "full")
        teamed=origin!="idle"
        if teamed and not virtual:
            sides.append("C")
            rule["mate"]="friend"
        data=dict(authorized=True,controlled=True,testDeployment=True)
        def at(sec):
            return "2025-01-01T00:00:%02dZ"%sec
        def event(side,sec,**details):
            return dict(side=side,at=at(sec),leader="lead",subject="guest",team_key="pair",invite="one",**details)
        data.update(sent=event("A",2,sent=True),card=event("B",5,visible=True,shot="card"),
                    accept=event("B",7,clicked=True),reply=event("B",7,method="reply-invite",code=0),
                    tip=event("B",7,observed=True,shot="same-second",visible=False,text=""))
        if teamed:
            data["banner"]=event("B",4,shownAt=at(3),expiresAt=at(8),visible=True,clicked=True,
                                 senders=["other","lead"],bound="lead")
        def frame(side,uid,team,sec,members):
            return dict(side=side,role_key=uid,team_key=team,matching=False,capacity=2,
                        at=at(sec),shot=side+str(sec),afterReply=sec==8,
                        members=[dict(seat=i,member_key=m,virtual=m=="bot",
                                      kind="exclusive" if m=="bot" else "player") for i,m in enumerate(members,1)])
        peer="bot" if virtual else "friend"
        original=["guest",peer] if origin=="leader" else [peer,"guest"]
        for key,sec in (("before",1),("ready",6),("final",8)):
            team=["lead","bot"]
            if released and sec>=6:
                team=["lead","guest"] if sec==8 else ["lead"]
            snap=data[key]={"A":frame("A","lead","pair",sec,team)}
            if sec==8 and released:
                snap["B"]=frame("B","guest","pair",sec,team)
            elif teamed:
                snap["B"]=frame("B","guest","old",sec,original)
            else:
                snap["B"]=frame("B","guest",None,sec,[])
            if "C" in sides:
                snap["C"]=frame("C","friend","old",sec,["friend"] if sec==8 and released else original)
        if not released:
            data["reply"]["code"]=11
            data["tip"].update(visible=True,text="队伍人数已满")
        expected=dict(joined=released,target_kept=not released,origin_kept=not released,
                      notice=data["tip"]["text"],code=data["reply"]["code"])
        return rule,data,expected

    def test_switch_keeps_delivery_and_join_separate(self):
        for origin,virtual in (("idle",False),("leader",True),("leader",False),("member",False)):
            for released in (False,True):
                rule,data,expected=self.switch_receipts(origin,released,virtual)
                with self.subTest(origin=origin,virtual=virtual,released=released):
                    self.assertTrue(self.invitation_review(rule,data,expected)["all_verified"])

    def test_zero_reply_with_lost_team_is_a_difference_even_when_no_prompt(self):
        for origin,virtual in (("leader",True),("leader",False),("member",False)):
            rule,data,expected=self.switch_receipts(origin,False,virtual)
            data["reply"]["code"]=0
            data["tip"].update(visible=False,text="")
            data["final"]["B"].update(team_key=None,members=[])
            if not virtual:
                data["final"]["C"].update(team_key=None,members=[])
            report=self.invitation_review(rule,data,expected)
            self.assertEqual(report["groups"]["差异"],["sample"])
            row=report["observations"]["sample"]
            self.assertTrue(row["lost_origin"] and row["target_kept"])
            self.assertFalse(row["joined"])
            self.assertEqual(set(report["differences"]["sample"]),{"origin_kept","code","notice"})

    def test_switch_blocks_stale_banner_wrong_uid_and_missing_proof(self):
        for group,change in (("banner",dict(senders=["lead","lead"])),("banner",dict(bound="other")),
                             ("banner",dict(expiresAt="2025-01-01T00:00:04Z")),("card",dict(visible=False)),
                             ("reply",dict(code=False)),("reply",dict(invite="different")),
                             ("reply",dict(method="sendInvitation")),("tip",dict(observed=False))):
            rule,data,expected=self.switch_receipts()
            data[group].update(change)
            with self.subTest(change=change):
                self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])
        for key,side in (("ready","A"),("before","C"),("final","B")):
            rule,data,expected=self.switch_receipts("member",True)
            if side=="A":
                data[key][side]["members"]=data["before"][side]["members"]
            elif side=="C":
                data[key][side]["team_key"]="other"
            else:
                data[key][side]["afterReply"]=False
            self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])

    def test_switch_requires_both_sides_to_confirm_joining(self):
        rule,data,expected=self.switch_receipts("leader",True)
        data["final"]["B"].update(team_key=None,members=[])
        self.assertIn("joined",self.invitation_review(rule,data,expected)["differences"]["sample"])

    def ranked_receipt(self):
        rule=dict(type="ranked_entry",zone="dev",role_key="guest",partner="bot",mode="rank",gate="ready")
        common=dict(zone="dev",role_key="guest",mode="rank",attempt="new",team_key="one")
        data=dict(common,initProof="ranking",credit=72,requiredCredit=70,creditProof="profile",initialized=True,
                  joined=True,joinedAt="2025-01-01T00:00:00Z",frames=[])
        for sec in (3,6):
            data["frames"].append(dict(common,at="2025-01-01T00:00:0%dZ"%sec,shot="frame%d"%sec,
                                  members=[dict(seat=1,member_key="guest",virtual=False),
                                           dict(seat=2,member_key="bot",kind="exclusive",virtual=True)],
                                  team=dict(active=True,alpha=1,onScreen=True),
                                  space=dict(active=True,alpha=0,onScreen=False)))
        return rule,data,dict(joined=True,team3=True,team6=True,space3=False,space6=False,
                              team_consistent3=True,team_consistent6=True,space_consistent3=True,space_consistent6=True)

    def test_ranked_gate_and_credit_use_current_requirements(self):
        for gate in ("credit","uninitialized"):
            rule,data,expected=self.ranked_receipt()
            data.update(initialized=gate!="uninitialized",credit=68 if gate=="credit" else 70,
                        joined=False,team_key=None,members=[],responseProof="notice",frames=[])
            self.assertEqual(self.review_case(rule,data,expected)["groups"]["阻塞"],["sample"])
            rule["gate"]=gate
            want=dict(joined=False,gate=gate)
            if gate=="uninitialized":
                data["code"]=want["code"]=317
            self.assertTrue(self.review_case(rule,data,want)["all_verified"])

    def test_active_space_with_zero_alpha_and_delayed_overlap(self):
        rule,data,expected=self.ranked_receipt()
        data["credit"]=data["requiredCredit"]
        self.assertTrue(self.review_case(rule,data,expected)["all_verified"])
        data["frames"][1]["space"].update(alpha=1,onScreen=True)
        self.assertEqual(self.review_case(rule,data,expected)["differences"]["sample"],["space6"])
        data["frames"][1]["space"]["onScreen"]=False
        self.assertEqual(self.review_case(rule,data,expected)["differences"]["sample"],["space_consistent6"])

    def test_canvas_missing_wrong_time_or_team_never_counts_as_hidden(self):
        for value in (False,None,-1,"0",2):
            rule,data,expected=self.ranked_receipt()
            data["frames"][0]["space"]["alpha"]=value
            self.assertEqual(self.review_case(rule,data,expected)["groups"]["阻塞"],["sample"])
        for change in (dict(shot="frame3"),dict(team_key="previous"),dict(at="2025-01-01T00:00:05Z"),
                       dict(attempt="other"),dict(members=[])):
            rule,data,expected=self.ranked_receipt()
            data["frames"][1].update(change)
            self.assertEqual(self.review_case(rule,data,expected)["groups"]["阻塞"],["sample"])


    def invitation_frame(self,step,full=False):
        frame=self.seat_receipt()["before"]
        frame.update(capacity=2,selected="partners",at="2025-01-01T00:00:%02dZ"%step,shot="frame%d"%step)
        if full:
            frame["members"][1].update(kind="clone",owner="owner",member_key="copy")
        else:
            frame["members"].pop()
        return frame

    def invitation_review(self,rule,data,expected):
        meta=dict(feature="邀请",round="t",version="v")
        if rule["type"]=="waiting":
            return self.review_case(rule,data,expected)
        sides=["A","B","C"] if rule["type"]!="team_switch" or "mate" in rule else ["A","B"]
        case=dict(id="sample",mode="multi",sides=sides,steps="逐端回读",check=rule,expect=expected)
        item=dict(mode="multi",phase="acceptance",at="2025-01-01T01:01:00Z",version="v",
                  evidence={s:"proof-"+s for s in sides},actual=data)
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results={"sample":item}))

    def retry_receipt(self):
        event="EventTriggerProxy.onPointerClick"
        rule=dict(type="invite_retry",subject="owner",leader="lead",other="rival",
                  room="pair",otherRoom="second",sendEvent=event)
        data=dict(authorized=True,controlled=True,testDeployment=True,before={},after={})
        def time(step):
            return "2025-01-01T00:00:%02dZ"%step
        for side,leader,room in (("B","lead","pair"),("C","rival","second")):
            for key,step in (("before",1),("after",12)):
                team=dict(self.invitation_frame(step,True),side=side,role_key=leader,team_key=room,
                          afterReply=key=="after")
                team["members"][0]["member_key"]=leader
                team["members"][1]["member_key"]="owner"
                data[key][side]=team
        data["after"]["B"]["members"][1]=dict(seat=2,member_key="owner",kind="player",virtual=False)
        kept=dict(leader="lead",team_key="pair",invite="original")
        decline=dict(leader="rival",team_key="second",invite="old")
        new=dict(decline,invite="new")
        for key,step,cards in (("two",2,[kept,decline]),("dialog",4,[decline,kept]),
                               ("one",6,[kept]),("again",8,[new,kept])):
            data[key]=dict(side="A",role_key="owner",at=time(step),shot=key,refusing=key=="dialog",
                           entries=[c.copy() for c in cards],
                           cards=[dict(leader=c["leader"],invite=c["invite"],usable=key!="dialog")
                                          for c in reversed(cards)])
        for key,step,card in (("reject",3,decline),("send",5,decline),("resend",7,new),("accept",9,kept)):
            data[key]=dict(card,side="C" if key=="resend" else "A",at=time(step),subject="owner",handled=True)
        data["send"].update(recipient="rival",forbid=0,control="send",ready=True,listener=event,event=event)
        data["joined"]=dict(side="A",role_key="owner",team_key="pair",at=time(11),afterReply=True)
        return rule,data,dict(counts=[2,1,2],joined=True,replaced_own=True,other_kept=True)

    def test_reinvite_pairs_cards_by_verified_uid_not_position(self):
        rule,data,expected=self.retry_receipt()
        for key in ("two","dialog","one","again"):
            for field in ("entries","cards"):
                data[key][field].reverse()
                self.assertTrue(self.invitation_review(rule,data,expected)["all_verified"])
        for key,value in (("other","lead"),("subject","rival"),("otherRoom","pair"),("sendEvent","")):
            with self.assertRaises(ValueError):
                self.invitation_review(dict(rule,**{key:value}),data,expected)

    def test_reinvite_blocks_uncontrolled_or_stale_cards(self):
        for key,field,index,change in (
                ("two","entries",0,dict(leader="stranger")),("two","cards",0,dict(leader="lead")),
                ("two","entries",1,dict(team_key="pair")),("two","cards",0,dict(invite="original")),
                ("dialog","cards",1,dict(usable=True)),("one","cards",0,dict(usable=False)),
                ("one","entries",0,dict(leader="rival")),("again","cards",0,dict(invite="new"))):
            rule,data,expected=self.retry_receipt()
            data[key][field][index].update(change)
            self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])
        for key,replacement in (("one","replacement"),("again","old")):
            rule,data,expected=self.retry_receipt()
            data[key]["entries"][0]["invite"]=replacement
            data[key]["cards"][-1]["invite"]=replacement
            self.assertFalse(self.invitation_review(rule,data,expected)["all_verified"])

    def test_rejection_dialog_requires_actual_target_and_bound_send(self):
        for key,change in (("reject",dict(leader="lead")),("dialog",dict(refusing=False)),
                           ("send",dict(event="Button.onClick")),("send",dict(listener="Button.onClick")),
                           ("send",dict(ready=False)),("send",dict(recipient="lead")),("send",dict(handled=False)),
                           ("one",dict(refusing=True)),("one",dict(shot="two")),("resend",dict(side="B")),
                           ("resend",dict(invite="old")),("accept",dict(invite="new")),
                           ("accept",dict(at="2025-01-01T00:00:05Z")),("joined",dict(role_key="other"))):
            rule,data,expected=self.retry_receipt()
            data[key].update(change)
            self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])
        rule,data,expected=self.retry_receipt()
        for value in (False,"0",None,1):
            data["send"]["forbid"]=value
            self.assertFalse(self.invitation_review(rule,data,expected)["all_verified"])
        data["send"]["forbid"]=0.0
        self.assertTrue(self.invitation_review(rule,data,expected)["all_verified"])
        for flag in ("controlled","authorized","testDeployment"):
            self.assertFalse(self.invitation_review(rule,dict(data,**{flag:False}),expected)["all_verified"])

    def test_reinvite_rechecks_both_teams_and_real_owner(self):
        for stage,side,change in (("before","B",dict(role_key="rival")),("before","C",dict(matching=True)),
                                  ("after","C",dict(team_key="pair")),("after","B",dict(afterReply=False))):
            rule,data,expected=self.retry_receipt()
            data[stage][side].update(change)
            self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])
        rule,data,expected=self.retry_receipt()
        data["after"]["B"]["members"][1]=data["before"]["B"]["members"][1]
        data["after"]["C"]["members"][1]["owner"]="someone"
        data["joined"]["team_key"]="second"
        self.assertEqual(self.invitation_review(rule,data,expected)["differences"]["sample"],
                         ["joined","replaced_own","other_kept"])

    def waiting_receipt(self):
        rule=dict(type="waiting",subject="peer",room="pair")
        data=dict(waiting=dict(target="peer",team_key="pair",visible=True,shot="frame"))
        expected={}
        data["waiting"]["layers"]=dict(screenText="等待确认",foreground=True,
            image=dict(activeSelf=True,activeInHierarchy=True,visible=True,enabled=True,sprite="wait-icon"),
            label=dict(activeSelf=False,activeInHierarchy=False,visible=False,enabled=True,text="已发出"),
            button=dict(activeInHierarchy=True,visible=True,enabled=True,IsInteractable=False))
        expected.update(waiting_source="image",waiting_sprite="wait-icon",waiting_actionable=False)
        return rule,data,expected

    def test_waiting_uses_visible_image_and_keeps_wording_separate(self):
        rule,data,expected=self.waiting_receipt()
        layers=data["waiting"]["layers"]
        report=self.invitation_review(rule,data,expected)
        self.assertTrue(report["all_verified"])
        self.assertTrue(report["observations"]["sample"]["copy_pending"])
        self.assertNotIn("已发出",json.dumps(report,ensure_ascii=False))
        layers["label"]["text"]="其他隐藏值"
        self.assertTrue(self.invitation_review(rule,data,expected)["all_verified"])
        layers["label"].update(activeSelf=True,activeInHierarchy=True,visible=True,text="等待确认")
        self.assertTrue(self.invitation_review(rule,data,dict(expected,waiting_source="text"))["all_verified"])
        layers["button"]["IsInteractable"]=True
        self.assertEqual(self.invitation_review(rule,data,expected)["differences"]["sample"],
                         ["waiting_source","waiting_actionable"])

    def test_waiting_hidden_text_and_missing_layer_are_not_picture_evidence(self):
        for part,change in (("label",dict(visible=True)),("image",dict(activeInHierarchy=False)),
                            ("image",dict(visible=False)),("image",dict(sprite="")),("button",dict(enabled=None)),
                            ("label",dict(activeSelf=True,activeInHierarchy=True,visible=True))):
            rule,data,expected=self.waiting_receipt()
            data["waiting"]["layers"][part].update(change)
            self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])
        for field in ("screenText","foreground"):
            rule,data,expected=self.waiting_receipt()
            data["waiting"]["layers"].pop(field)
            self.assertFalse(self.invitation_review(rule,data,expected)["all_verified"])
        data["waiting"].pop("layers")
        self.assertEqual(self.invitation_review(rule,data,expected)["groups"]["阻塞"],["sample"])

    def partner_access(self):
        def visit(viewer,card,friend,trace,second,opened):
            return dict(viewer=viewer,owner="X",relation="rel-"+viewer,card=card,paired=True,isFriend=friend,
                        peerFriend=friend,control="查看主页",active=True,handled=True,trace=trace,opened=opened,
                        at="2025-01-01T01:00:%02dZ"%second)
        return dict(owner="X",friendsSaved=True,publicSaved=True,friendsAt="2025-01-01T01:00:01Z",
                    publicAt="2025-01-01T01:00:10Z",
                    guest=dict(visit("Y","card-a",False,"p",3,False),prompt="已隐藏个人信息",kept=True),
                    friend=dict(visit("Z","card-b",True,"q",5,True),destination="X"),
                    old=dict(visit("Y","card-a",False,"r",12,True),destination="X",continuous=True))

    def review_access(self,data,files=None):
        meta=dict(feature="可见范围",round="t",version="v")
        case=dict(id="access",mode="multi",sides=["X","Y","Z"],steps="同一主页比较两种关系，恢复公开后点旧卡",
                  check=dict(type="partner_access"),expect=dict(guest_hidden=True,guest_prompt="已隐藏个人信息",
                  guest_kept=True,friend_entered=True,public_old_entered=True))
        item=dict(mode="multi",phase="acceptance",at="2025-01-01T01:01:00Z",version="v",
                  evidence=files or dict(X="x",Y="y",Z="z"),actual=data)
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results={"access":item}))

    def test_friend_visibility_and_old_card_after_public_restore(self):
        data=self.partner_access()
        self.assertTrue(self.review_access(data)["all_verified"])
        data["old"].update(opened=False,prompt="仍不可见")
        self.assertEqual(self.review_access(data)["differences"]["access"],["public_old_entered"])
        data=self.partner_access()
        data["guest"].update(prompt="旧文案")
        self.assertEqual(self.review_access(data)["differences"]["access"],["guest_prompt"])
        data["guest"].update(opened=True,destination="X",kept=False)
        self.assertIn("guest_hidden",self.review_access(data)["differences"]["access"])
        data=self.partner_access()
        data["friend"]["destination"]="Y"
        self.assertEqual(self.review_access(data)["differences"]["access"],["friend_entered"])

    def test_partner_access_blocks_wrong_roles_and_reused_evidence(self):
        for stage,change in (("old",dict(card="new")),("old",dict(continuous=False)),("guest",dict(paired=False)),
                             ("friend",dict(peerFriend=False)),("guest",dict(isFriend=True)),("old",dict(viewer="Z")),
                             ("friend",dict(trace="p")),("guest",dict(handled=False)),
                             ("old",dict(at="2025-01-01T01:00:02Z"))):
            data=self.partner_access()
            data[stage].update(change)
            with self.subTest(stage=stage,change=change):
                self.assertEqual(self.review_access(data)["groups"]["阻塞"],["access"])
        self.assertEqual(self.review_access(data=self.partner_access(),files=dict(X="x",Y="x",Z="z"))["groups"]["阻塞"],
                         ["access"])

    def threshold_receipt(self):
        def sample(level):
            return dict(relation_key="pair",mutual_friends=True,level=level,threshold=3,
                        samples={s:dict(friend=True,state="paired",open=True,level=level,threshold=3)
                                 for s in ("A","B")})
        def panel(side,opening,second,locked,**extra):
            return dict(side=side,relation="pair",opening=opening,at="2025-01-01T01:00:%02dZ"%second,
                        foreground=True,unobstructed=True,forced=False,shownOpen=True,
                        locked=locked,raycastTarget=not locked,**extra)
        panels=dict(before=panel("B","old",1,True,switch="toggle",canUseFeature=False),
                    held=panel("B","old",35,True,switch="toggle",canUseFeature=True),
                    reopened=panel("B","new",38,False,openedAt="2025-01-01T01:00:37Z"),
                    other=panel("A","fresh",9,False,openedAt="2025-01-01T01:00:08Z"))
        invite=dict(relation="pair",owner="B",viewer="A",offline=True,freeSeat=True,current=True,open=True)
        return dict(authorized=True,development=True,controlled=True,continuous=True,
                    raisedAt="2025-01-01T01:00:02Z",before=sample(2),panels=panels,
                    after=dict(sample(3),step_verified=True,previous_level=2,side="A"),
                    below=dict(invite,level=2,grey=True,notify=True,button=False,at="2025-01-01T00:55:00Z"),
                    reached=dict(invite,level=3,grey=False,notify=False,button=True,at="2025-01-01T01:00:58Z"))

    def review_threshold(self,data,**expect):
        meta=dict(feature="关系",round="t",version="v")
        case=dict(id="new",mode="multi",sides=["B","A"],steps="保留原窗，由对端升一级",
                  check=dict(type="threshold",relation="pair"),expect=expect)
        item=dict(mode="multi",phase="acceptance",at="2025-01-01T01:01:00Z",version="v",
                  evidence={"A":"a","B":"b"},actual=data)
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results={"new":item}))

    def test_threshold_distinguishes_old_panel_lag_from_flag_and_new_windows(self):
        data=self.threshold_receipt()
        checks=dict(before_ready=False,held_ready=True,reopened_ready=True,other_ready=True,
                    below_notify_only=True,below_button=False,reached_button=True)
        result=self.review_threshold(data,**checks)
        self.assertEqual(result["differences"],dict(new=["held_ready"]))
        observed=result["observations"]["new"]
        self.assertTrue(observed["held_only_locked"] and observed["flags"]["before"]["B"])
        self.assertTrue(observed["shown"]["held"] and not observed["raycast"]["held"])
        self.assertEqual(observed["wait_ms"],33000)
        data["panels"]["held"].update(locked=False,raycastTarget=True,at="2025-01-01T01:00:07Z")
        self.assertTrue(self.review_threshold(data,**checks)["all_verified"])
        data["panels"]["held"]["raycastTarget"]=False
        self.assertEqual(self.review_threshold(data,**checks)["differences"],dict(new=["held_ready"]))

    def test_threshold_requires_actual_taps_for_changes_and_owner_for_join(self):
        data=self.threshold_receipt()
        tap=dict(source="ui",handled=True,interactable=True,authorized=True,after=False)
        for result in (self.review_threshold(data,reached_joined=True),self.review_threshold(data,reopened_changed=True)):
            self.assertEqual(result["groups"]["阻塞"],["new"])
        data["panels"]["reopened"]["tap"]=tap
        data["reached"]["tap"]=dict(tap,joined=True,owner="B")
        self.assertTrue(self.review_threshold(data,reached_joined=True,reopened_changed=True)["all_verified"])
        data["reached"]["tap"]["owner"]="C"
        self.assertEqual(self.review_threshold(data,reached_joined=True)["groups"]["差异"],["new"])
        data["panels"]["held"]["tap"]=tap
        self.assertEqual(self.review_threshold(data,held_ready=False)["groups"]["阻塞"],["new"])

    def test_threshold_blocks_unsafe_or_unrelated_samples(self):
        for path,value in (("authorized",False),("development",False),("controlled",False),("continuous",False),
                           ("before.level",1),("after.side","B"),("after.step_verified",False),
                           ("after.samples.A.level",4),("after.relation_key","other"),("after.previous_level",1),
                           ("panels.held.opening","fresh"),("panels.held.forced",True),("panels.held.foreground",False),
                           ("panels.held.unobstructed",False),("panels.other.side","B"),
                           ("panels.reopened.openedAt","2025-01-01T01:00:01Z"),
                           ("below.offline",False),("reached.viewer","B"),("reached.freeSeat",False),
                           ("below.at","2025-01-01T01:00:01Z"),("reached.at","2025-01-01T01:00:30Z")):
            data=self.threshold_receipt()
            parent=data
            parts=path.split(".")
            for key in parts[:-1]:
                parent=parent[key]
            parent[parts[-1]]=value
            with self.subTest(path=path):
                self.assertEqual(self.review_threshold(data,held_ready=False)["groups"]["阻塞"],["new"])

    def switch_receipt(self):
        data=self.threshold_receipt()
        data.pop("below")
        data.pop("reached")
        def sample(t,opened,**extra):
            return dict(side="B",peer="A",relation="pair",third="C",thirdRelation="pair-c",thirdOpen=True,
                        open=opened,peerOpen=opened,at="2025-01-01T01:00:%02dZ"%t,**extra)
        data["panels"]["held"].update(locked=False,raycastTarget=True,
            tap=dict(source="ui",authorized=True,handled=True,interactable=True,confirmed=True,
                     switch="toggle",after=False,at="2025-01-01T01:00:36Z"))
        data["panels"]["reopened"]["shownOpen"]=False
        ui=dict(source="ui",interactable=True,handled=True,confirmed=False,shownOpen=False)
        data["edits"]=dict(thirdEvidence="e3",initial=sample(35,True),saved=sample(36,False),
                           closed=sample(41,False,draft=True,reopened=True,**ui),
                           returned=sample(44,False,visited="pair-c",back=True,**ui),
                           restored=sample(48,True,**dict(ui,confirmed=True,shownOpen=True)))
        return data

    def test_same_switch_confirm_peer_third_unsaved_return_and_restore(self):
        data=self.switch_receipt()
        checks=dict(before_can_use=False,before_locked=True,before_raycast=False,before_ready=False,
                    held_locked=False,held_raycast=True,held_effective=True,held_changed=True,
                    off_saved=True,peer_synced=True,reopened_off=True,third_unchanged=True,
                    closed_matches=True,returned_matches=True,restored_matches=True)
        self.assertTrue(self.review_threshold(data,**checks)["all_verified"])
        for stage,key,expected in (("saved","peerOpen","peer_synced"),("saved","open","off_saved"),
                                   ("saved","thirdOpen","third_unchanged"),("closed","open","closed_matches"),
                                   ("returned","shownOpen","returned_matches"),("restored","peerOpen","restored_matches")):
            data=self.switch_receipt()
            data["edits"][stage][key]=not data["edits"][stage][key]
            with self.subTest(stage=stage,key=key):
                self.assertEqual(self.review_threshold(data,**checks)["differences"],dict(new=[expected]))
        data=self.switch_receipt()
        for key in ("before","after"):
            data[key]["mutual_friends"]=False
            for sample in data[key]["samples"].values():
                sample["friend"]=False
        self.assertTrue(self.review_threshold(data,**checks)["all_verified"])
        data["after"]["samples"]["A"]["friend"]=True
        self.assertEqual(self.review_threshold(data,**checks)["groups"]["阻塞"],["new"])

    def test_switch_blocks_recreated_control_or_unverified_save(self):
        for stage,change in (("held",dict(switch="new")),("before",dict(canUseFeature=None)),
                             ("held",dict(canUseFeature=False)),("held",dict(locked=True)),
                             ("held",dict(raycastTarget=False))):
            data=self.switch_receipt()
            data["panels"][stage].update(change)
            self.assertEqual(self.review_threshold(data,held_effective=True)["groups"]["阻塞"],["new"])
        for stage,change in (("saved",dict(peer="C")),("saved",dict(at="2025-01-01T01:00:59Z")),
                             ("closed",dict(confirmed=True)),("returned",dict(visited="pair")),
                             ("restored",dict(source="service")),("restored",dict(thirdRelation="pair"))):
            data=self.switch_receipt()
            data["edits"][stage].update(change)
            self.assertEqual(self.review_threshold(data,held_effective=True)["groups"]["阻塞"],["new"])
        data=self.switch_receipt()
        data["edits"]["thirdEvidence"]="a"
        self.assertEqual(self.review_threshold(data,held_effective=True)["groups"]["阻塞"],["new"])
        data=self.threshold_receipt()
        data["panels"]["held"].update(locked=False,raycastTarget=True,canUseFeature=False)
        report=self.review_threshold(data,held_ready=True,held_effective=True)
        self.assertEqual(report["differences"],dict(new=["held_effective"]))

    def move_receipt(self):
        seat=dict(unit_key="unit",hero="hero",battle_key="play")
        panel=dict(seat,page="match-view",panelVisible=True,state="ready",battleUI=False,stickActive=True,
                   stickVisible=True,x=5,y=6)
        return dict(zone="zone",role_key="self",controlled=True,authorized=True,testDeployment=True,
                    same_seat=True,action="move",angle=45,receipt="submitted_unverified",delta=[0,1],
                    hidden=dict(seat,at="2025-01-01T00:00:01Z",receipt="stick_hidden",inputSent=False),
                    before=dict(panel,shot="early",at="2025-01-01T00:00:02Z"),
                    history=dict(action="move",role_key="self",unit_key="unit",battle_key="play",angle=45,
                                 at="2025-01-01T00:00:03Z"),
                    after=dict(panel,shot="late",at="2025-01-01T00:00:04Z",y=7))

    def review_move(self,data):
        rule=dict(type="movement",zone="zone",role_key="self",battle_key="play",page="match-view")
        return self.review_case(rule,data,dict(input_observed=True,moved=True))

    def test_summary_false_and_hidden_then_visible_real_move(self):
        data=self.move_receipt()
        report=self.review_move(data)
        self.assertTrue(report["all_verified"])
        self.assertTrue(report["observations"]["sample"]["summary_false"])
        self.assertTrue(report["observations"]["sample"]["waited_for_stick"])
        data.pop("hidden")
        data["after"]["y"]=6
        data["delta"]=[0,0]
        self.assertEqual(self.review_move(data)["differences"],{"sample":["moved"]})

    def test_ready_or_input_receipt_never_substitutes_for_history_and_visibility(self):
        for stage,change in (("before",dict(page="Loading")),("before",dict(panelVisible=False)),
                ("before",dict(stickVisible=False)),("before",dict(stickActive=False)),
                ("after",dict(unit_key="other")),("after",dict(battle_key="earlier")),
                ("after",dict(shot="early")),("after",dict(y=None)),("history",dict(action="attack")),
                ("history",dict(role_key="other")),("history",dict(angle=90)),("hidden",dict(inputSent=True)),
                ("history",dict(at="2025-01-01T00:00:01Z")),("hidden",dict(battle_key="earlier"))):
            data=self.move_receipt()
            data[stage].update(change)
            with self.subTest(stage=stage,change=change):
                self.assertEqual(self.review_move(data)["groups"]["阻塞"],["sample"])
        data=self.move_receipt()
        data.pop("history")
        self.assertEqual(self.review_move(data)["groups"]["阻塞"],["sample"])

    def test_unmet_or_unknown_prerequisites_are_blocked(self):
        meta=dict(feature="对照",round="第二轮",version="版本")
        cond=dict(runtime=True,eligible=True,selected=True,penalty=False)
        spec=dict(meta,cases=[dict(id="a",mode="multi",steps="进入",sides=["a","b"],
                                  preconditions=cond,expect=dict(visible=True))])
        rows=feature_cases.plan(spec)
        result=dict(mode="multi",version="版本",phase="acceptance",at="2025-01-01T04:00:00+08:00",
                    evidence={"a":"left","b":"right"},actual=dict(visible=False))
        for value in (None,dict(cond,penalty=True),dict(cond,runtime=False),dict(cond,selected=False),dict(cond,eligible=1),cond):
            report=dict(meta,results={"a":dict(result,preconditions=value)})
            groups=feature_cases.review(spec,rows,report)["groups"]
            self.assertEqual(groups["差异" if value is cond else "阻塞"],["a"])

    def review_case(self,rule,actual,expect,conditions=None):
        meta=dict(feature="样例",round="本轮",version="测试版")
        case=dict(id="sample",mode="single",steps="已记录的操作",check=rule,expect=expect)
        item=dict(mode="single",phase="acceptance",at="2025-01-01T04:00:00+08:00",
                  version=meta["version"],evidence="proof",actual=actual)
        if conditions:
            case["preconditions"],item["preconditions"]=conditions
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results={"sample":item}))

    def popup(self,reverse=False):
        rule=dict(type="popup",target="offer",opportunity="result")
        keys=dict(session="one",battle="round-a")
        events=[dict(keys,kind=k) for k in ("return","leave")]
        if reverse:
            events.reverse()
        events.append(dict(keys,kind="draw",target="offer",opportunity="result",roll=8,threshold=7,maximum=10))
        return rule,dict(keys,events=events)

    def test_both_return_orders_and_verified_interception(self):
        for reverse in (False,True):
            rule,actual=self.popup(reverse)
            active=self.review_case(rule,actual,{"drawn":True})
            self.assertTrue(active["all_verified"])
            result=active["observations"]["sample"]
            self.assertEqual(result["order"],"leave_first" if reverse else "return_first")
            self.assertEqual(result["outcome"],"miss")
            self.assertTrue(self.review_case(rule,actual,{"shown":True})["groups"]["阻塞"])
        actual["events"][-1].update(kind="intercepted",higher=True,by="prior")
        report=self.review_case(rule,actual,{"drawn":True})
        self.assertEqual(report["observations"]["sample"]["outcome"],"intercepted")
        self.assertEqual(report["groups"]["阻塞"],["sample"])
        actual["events"][-1]["higher"]=False
        self.assertFalse(self.review_case(rule,actual,{"outcome":"intercepted"})["all_verified"])

    def test_draw_not_queued_or_cross_session_and_no_unproved_miss(self):
        for change in (dict(session="two"),dict(battle="different"),dict(kind="queued"),
                       dict(target="other"),dict(opportunity="login"),dict(roll=True),dict(roll=0)):
            rule,actual=self.popup()
            actual["events"][-1].update(change)
            self.assertEqual(self.review_case(rule,actual,{"drawn":True})["groups"]["阻塞"],["sample"])
        rule,actual=self.popup()
        actual["events"].append(actual["events"][-1])
        self.assertFalse(self.review_case(rule,actual,{"drawn":True})["all_verified"])
        rule,actual=self.popup()
        for condition in (None,True):
            report=self.review_case(rule,actual,{"drawn":True},({"suspended":False},{"suspended":condition}))
            self.assertTrue(report["groups"]["阻塞"])

    def test_draw_and_visible_continuation_are_independent(self):
        rule,actual=self.popup()
        event=actual["events"][-1]
        event.update(roll=7)
        self.assertTrue(self.review_case(rule,actual,{"shown":True})["groups"]["阻塞"])
        actual["completed"]=True
        self.assertTrue(self.review_case(rule,actual,{"shown":True})["groups"]["差异"])
        actual["events"].append(dict(event,kind="shown",visible=True))
        self.assertTrue(self.review_case(rule,actual,{"shown":True})["all_verified"])
        event.update(roll=8)
        self.assertTrue(self.review_case(rule,actual,{"shown":True})["groups"]["阻塞"])

    def invitation_receipt(self,login=True):
        keys=dict(session="visit-b")
        kinds=["login"]
        if not login:
            keys["battle"]="round-b"
            kinds=["leave","return"]
        target="welcome" if login else "return-offer"
        event=dict(target=target,opportunity="login" if login else "result")
        trigger=3 if login else 4
        events=[dict(keys,kind=k) for k in kinds]
        events.append(dict(keys,**event,kind="draw",trigger=trigger,roll=3,chance=4,maximum=10,
                           mode=11,playable=True,windowOpen=True,usedCount=2,maximumCount=2,
                           countTarget=target,countBefore=True,decision="limit"))
        return dict(event,type="popup",trigger=trigger),dict(keys,events=events)

    def test_independent_caps_are_not_missing_invitations(self):
        for login in (True,False):
            rule,data=self.invitation_receipt(login)
            report=self.review_case(rule,data,dict(outcome="capped",drawn=True))
            self.assertTrue(report["all_verified"])
            obs=report["observations"]["sample"]
            self.assertEqual([obs[k] for k in ("roll","chance","mode","windowOpen","usedCount","maximumCount")],
                             [3,4,11,True,2,2])
            self.assertEqual(self.review_case(rule,data,{"shown":True})["groups"]["阻塞"],["sample"])
            data["events"][-1].update(countTarget="return-offer" if login else "welcome")
            self.assertEqual(self.review_case(rule,data,{"drawn":True})["groups"]["阻塞"],["sample"])

    def test_repeated_cold_draws_reported_once_per_play_without_changing_verdict(self):
        meta=dict(feature="弹窗",round="demo",version="v")
        rows,results=[],{}
        for i,(play,role,first) in enumerate((("a","me",True),("a","me",True),("b","me",True),
                                             ("b","me",False),("c","other",True),("d","me",False))):
            rule,data=self.invitation_receipt()
            key="draw"+str(i)
            data.update(play=play,role_key=role,firstLogin=first,session=key)
            for event in data["events"]:
                event["session"]=key
            rows.append(dict(id=key,check=rule,mode="single",steps="核对本次登录",expect=dict(outcome="capped")))
            results[key]=dict(mode="single",phase="acceptance",at="2025-01-01T01:01:00Z",version="v",
                              evidence=key,actual=data)
        spec=dict(meta,cases=rows)
        report=feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results=results))
        self.assertTrue(report["all_verified"])
        self.assertEqual(report["repeated_first_rolls"],[["draw0","draw2"]])
        results["draw2"]["actual"]["firstLogin"]=False
        report=feature_cases.review(spec,rows,dict(meta,results=results))
        self.assertNotIn("repeated_first_rolls",report)

    def test_invitation_stops_at_verified_stage_only(self):
        for outcome,values in (("miss",dict(roll=5,decision="miss",mode=None)),
                               ("inactive",dict(windowOpen=False,decision="inactive")),
                               ("unplayable",dict(mode=None,playable=False,decision="unplayable"))):
            rule,data=self.invitation_receipt()
            data["events"][-1].update(values)
            self.assertTrue(self.review_case(rule,data,dict(outcome=outcome))["all_verified"])
            self.assertEqual(self.review_case(rule,data,{"shown":True})["groups"]["阻塞"],["sample"])

    def test_no_leak_from_restarted_session_or_post_display_count(self):
        for values in (dict(roll=True),dict(chance=11),dict(mode=0),dict(usedCount=1),dict(maximumCount=0),
                       dict(countBefore=False),dict(usedCount=True),dict(windowOpen=None),dict(trigger=4),
                       dict(session="previous"),dict(opportunity="result"),dict(battle="stale"),
                       dict(playable=False),dict(decision="eligible"),dict(decision=None)):
            rule,data=self.invitation_receipt()
            data["events"][-1].update(values)
            with self.subTest(values=values):
                self.assertEqual(self.review_case(rule,data,{"outcome":"capped"})["groups"]["阻塞"],["sample"])
        rule,data=self.invitation_receipt()
        data["events"].append(dict(data["events"][-1],kind="shown",visible=True))
        self.assertEqual(self.review_case(rule,data,{"outcome":"capped"})["groups"]["阻塞"],["sample"])

    def test_hit_requires_queue_and_completed_priority_review(self):
        for login in (True,False):
            rule,data=self.invitation_receipt(login)
            draw=data["events"][-1]
            draw.update(roll=4,decision="eligible",usedCount=1)
            data["completed"]=True
            event={k:v for k,v in draw.items() if k in ("target","opportunity","session","battle")}
            self.assertEqual(self.review_case(rule,data,{"shown":True})["groups"]["阻塞"],["sample"])
            data["events"].append(dict(event,kind="queued"))
            self.assertEqual(self.review_case(rule,data,{"shown":True})["groups"]["阻塞"],["sample"])
            data["priorityClear"]=True
            report=self.review_case(rule,data,{"shown":True})
            self.assertEqual(report["groups"]["差异"],["sample"])
            self.assertEqual(report["observations"]["sample"]["outcome"],"hit_unseen")
            data["events"].append(dict(event,kind="shown",visible=True))
            self.assertTrue(self.review_case(rule,data,{"shown":True})["all_verified"])

    def profile_tap(self,page="history",control="portrait",subject="proxy"):
        rule=dict(type="profile",page=page,control=control,subject=subject)
        tap=dict(page=page,control=control,binding="open",type="PointerClick",handled=True,trace="tap-a")
        result=dict(kind="notice",visible=True,text="隐私提示",opened=False,trace="tap-a")
        data=dict(page=page,control=control,subject=subject,active=True,identityVerified=True,battle="sample",
                  owner="owner-a",event=tap,result=result)
        return rule,data

    def test_profile_controls_separate_and_destination_verified(self):
        for page in ("history","score"):
            for control in ("portrait","nickname"):
                for subject in ("proxy","assistant"):
                    rule,data=self.profile_tap(page,control,subject)
                    expect=dict(outcome="notice",notice="隐私提示")
                    self.assertTrue(self.review_case(rule,data,expect)["all_verified"])
                    data["result"].update(kind="profile",owner="owner-a")
                    check=self.review_case(rule,data,expect)
                    self.assertEqual(check["observations"]["sample"]["outcome"],"owner_profile")
                    self.assertEqual(check["groups"]["差异"],["sample"])
                    data["result"]["owner"]="other"
                    self.assertEqual(feature_cases.profile_result(rule,data)["outcome"],"other_profile")
                    del data["result"]["owner"]
                    self.assertEqual(self.review_case(rule,data,expect)["groups"]["阻塞"],["sample"])

    def test_profile_raycast_hidden_or_unrelated_tap_cannot_pass(self):
        rule,data=self.profile_tap()
        for change in (dict(control="nickname"),dict(subject="assistant"),dict(page="score"),dict(active=False),
                       dict(identityVerified=False),dict(event=dict(data["event"],type="Raycast")),
                       dict(event=dict(data["event"],page="score")),
                       dict(event=dict(data["event"],handled=False)),dict(event=dict(data["event"],binding="")),
                       dict(result=dict(data["result"],trace="old")),dict(result=dict(data["result"],opened=True))):
            self.assertTrue(self.review_case(rule,dict(data,**change),{"outcome":"notice"})["groups"]["阻塞"])

    def settlement(self):
        samples={}
        for side,amount in (("host",73),("peer",0)):
            samples[side]=dict(side=side,battle="play",relation="pair",source="battle",visible=True,
                               isolated=True,penalty=True,normal=False,score=0,total=amount,
                               detail=73 if side=="host" else None,at="2025-01-01T01:00:00Z",
                               lobby=dict(side=side,relation="pair",refreshed=True,total=73,
                                          at="2025-01-01T01:00:35Z"))
        return samples

    def check_settlement(self,actual,expect,files=None,kind="settlement",recovery=True):
        meta=dict(feature="样例",round="轮次",version="版本")
        case=dict(id="settle",mode="multi",sides=["host","peer"],steps="结算后返厅",
                  check=dict(type=kind,battle="play",relation="pair"),
                  preconditions=dict(reconnected=recovery,takenOver=recovery),expect=expect)
        item=dict(mode="multi",phase="acceptance",at="2025-01-01T01:01:00Z",version=meta["version"],
                  evidence=files or dict(host="a.json",peer="b.json"),actual=actual,
                  preconditions=dict(reconnected=recovery,takenOver=recovery))
        spec=dict(meta,cases=[case])
        return feature_cases.review(spec,feature_cases.plan(spec),dict(meta,results=dict(settle=item)))

    def test_settlement_total_recovers_without_proving_normal_scores(self):
        values=self.settlement()
        report=self.check_settlement(values,dict(same_total=True,matches_lobby=True,same_lobby=True))
        obs=report["observations"]["settle"]
        self.assertEqual(report["differences"]["settle"],["same_total","matches_lobby"])
        self.assertEqual(obs["missing_detail"],["peer"])
        self.assertEqual(obs["totals"]["peer"],0)
        self.assertEqual(obs["scores"],dict(host=0,peer=0))
        self.assertTrue(obs["same_lobby"])
        self.assertNotIn("normal_scores",obs)
        self.assertTrue(self.check_settlement(values,dict(normal_scores=obs["scores"]))["groups"]["阻塞"])
        values["peer"].update(detail=0,total=73)
        report=self.check_settlement(values,dict(missing_detail=[],same_total=True,matches_lobby=True))
        self.assertTrue(report["all_verified"])
        for row in values.values():
            row.update(penalty=False,normal=True)
        self.assertTrue(self.check_settlement(values,dict(normal_scores=obs["scores"]))["groups"]["阻塞"])
        self.assertTrue(self.check_settlement(values,dict(normal_scores=obs["scores"]),recovery=False)["all_verified"])

    def test_settlement_rejects_gm_crossed_samples_and_missing_fields(self):
        values=self.settlement()
        expect=dict(same_total=True)
        for change in (dict(battle="other"),dict(side="host"),dict(source="gm"),dict(relation="other"),
                       dict(visible=False),dict(isolated=False),dict(score=None),dict(total=False),
                       dict(at=values["peer"]["lobby"]["at"])):
            mixed=dict(values,peer=dict(values["peer"],**change))
            self.assertTrue(self.check_settlement(mixed,expect)["groups"]["阻塞"])
        for change in (dict(side="host"),dict(relation="other"),dict(refreshed=False),dict(total=None)):
            later=dict(values["peer"]["lobby"],**change)
            mixed=dict(values,peer=dict(values["peer"],lobby=later))
            self.assertTrue(self.check_settlement(mixed,expect)["groups"]["阻塞"])
        self.assertTrue(self.check_settlement(values,expect,dict(host="same",peer="same"))["groups"]["阻塞"])
        del values["peer"]["detail"]
        self.assertTrue(self.check_settlement(values,expect)["groups"]["阻塞"])

    def recovery(self):
        def at(t):
            return "2025-01-01T01:00:%02dZ"%t
        def side(key,role,seat):
            def row(t,**change):
                data=dict(side=key,role=role,battle="play",relation="pair",at=at(t),score=0,total=73,
                          detail=73,penalty=True,visible=True)
                return dict(data,**change)
            control=dict(side=key,battle="play",controllingRole=role,seat=seat,running=True,
                         inputState="ready",sameSeat=True,effective=True,spectator=False,replay=False,
                         eventAt=at(7),at=at(11))
            if key=="host":
                control.update(event="reconnect",lostAt=at(4))
            else:
                control.update(event="takeover",originalOwner=role,playerType="robot")
            return dict(role=role,control=control,before=row(1,score=None,penalty=None),
                        resumed=row(12,settled=False,score=None,detail=None if key=="peer" else 73),
                        first=row(21),stable=row(23,source="battle",isolated=True,normal=False),
                        lobby=row(30,refreshed=True))
        return dict(endedAt=at(20),host=side("host","A","left"),peer=side("peer","B","right"))

    def test_recovery_tracks_missing_detail_and_actual_control(self):
        values=self.recovery()
        expect=dict(display_only=True,first_matches=True,same_total=True,matches_lobby=True,
                    same_lobby=True,details_match=True,zero_unchanged=True,missing_on_resume=["peer"])
        report=self.check_settlement(values,expect,kind="recovery")
        self.assertTrue(report["all_verified"])
        actual=report["observations"]["settle"]
        self.assertNotIn("normal_scores",actual)
        self.assertIsNone(actual["history"]["peer"]["resumed"]["detail"])
        self.assertEqual(actual["history"]["peer"]["first"]["detail"],73)
        self.assertTrue(actual["history"]["host"]["stable"]["penalty"])
        self.assertEqual(actual["missing_at_first"],[])
        values["peer"]["first"]["detail"]=None
        self.assertEqual(self.check_settlement(values,dict(missing_at_first=[]),kind="recovery")["groups"]["差异"],
                         ["settle"])
        self.assertTrue(self.check_settlement(values,dict(normal_scores=actual["scores"]),kind="recovery")["groups"]["阻塞"])
        self.assertTrue(self.check_settlement(values,dict(participation=0.5),kind="recovery")["groups"]["阻塞"])
        values["peer"]["first"]["total"]=0
        report=self.check_settlement(values,expect,kind="recovery")
        self.assertEqual(report["differences"]["settle"],["first_matches"])
        values["peer"]["stable"].update(detail=None,total=0)
        report=self.check_settlement(values,expect,kind="recovery")
        self.assertFalse(report["all_verified"])
        for mismatch in ("same_total","zero_unchanged","matches_lobby","details_match"):
            self.assertIn(mismatch,report["differences"]["settle"])

    def test_recovery_requires_both_controls_before_end_and_five_samples(self):
        for stage,change in (("control",dict(seat="left")),("control",dict(originalOwner="other")),
                             ("control",dict(controllingRole="A")),("control",dict(running=False)),
                             ("control",dict(at="2025-01-01T01:00:21Z")),("control",dict(spectator=True)),
                             ("control",dict(sameSeat=False)),("control",dict(inputState="hosted")),
                             ("control",dict(effective=False)),("resumed",dict(settled=True)),
                             ("stable",dict(relation="other")),("first",dict(visible=False)),
                             ("first",dict(battle="previous")),("lobby",dict(role="A"))):
            values=self.recovery()
            values["peer"][stage].update(change)
            with self.subTest(stage=stage,change=change):
                report=self.check_settlement(values,dict(display_only=True),kind="recovery")
                self.assertEqual(report["groups"]["阻塞"],["settle"])
        for stage in ("before","resumed","first","stable","lobby"):
            values=self.recovery()
            del values["host"][stage]["detail"]
            self.assertEqual(self.check_settlement(values,dict(display_only=True),kind="recovery")["groups"]["阻塞"],
                             ["settle"])

    def test_recovery_never_grants_normal_scores_on_relabel(self):
        values=self.recovery()
        for key in ("host","peer"):
            values[key]["stable"].update(penalty=False,normal=True)
        report=self.check_settlement(values,dict(normal_scores=dict(host=0,peer=0)),kind="recovery")
        self.assertEqual(report["groups"]["阻塞"],["settle"])

    def test_room_price_stock_and_actual_debit(self):
        rule=dict(type="ticket",room="private-league")
        item=dict(item="voucher",name="样例票")
        data=dict(testDeployment=True,authorized=True,eligible=True,open=True,priceRefreshed=True,
                  passwordProtected=True,ownerVerified=True,room=rule["room"],others=0,
                  quote=dict(item,choice="ticket",count=2,paid=0),before=dict(item,count=3,balance=50),
                  after=dict(item,count=1,balance=50,paidSpent=0))
        expect=dict(cost_matches=True,no_paid_debit=True)
        self.assertTrue(self.review_case(rule,data,expect)["all_verified"])
        for change in (dict(others=1),dict(room="ordinary"),dict(room="list"),dict(eligible=False),
                       dict(priceRefreshed=False),dict(ownerVerified=False),dict(passwordProtected=False),
                       dict(authorized=False),dict(open=False),dict(testDeployment=False),
                       dict(quote=dict(data["quote"],paid=1)),dict(quote=dict(data["quote"],choice="paid")),
                       dict(before=dict(data["before"],count=1)),dict(after=dict(data["after"],item="other"))):
            self.assertTrue(self.review_case(rule,dict(data,**change),expect)["groups"]["阻塞"])
        for change in (dict(paidSpent=1),dict(count=2),dict(balance=49)):
            actual=dict(data,after={**data["after"],**change})
            self.assertTrue(self.review_case(rule,actual,expect)["groups"]["差异"])

    def test_missing_tab_relist_same_id_and_split_once(self):
        tab=("--node","file","--sheet-id","id")
        parts=[owner.MissingSheet(),dict(sheets=[dict(sheetId="id")]),{},{}]
        with patch.object(owner,"dws",side_effect=parts) as fake,patch.object(owner,"parse_reply",side_effect=[{1:[]},{2:[]}]):
            self.assertEqual(list(owner.read_part(tab,1,2,"I")),[1,2])
            self.assertEqual([row.args[1] for row in fake.call_args_list],["csv-get","+list-sheets","csv-get","csv-get"])
            self.assertEqual([row.args[-1] for row in fake.call_args_list[-2:]],["A1:I1","A2:I2"])
        for responses in ([owner.MissingSheet(),dict(sheets=[dict(sheetId="new")])],
                          [owner.MissingSheet(),dict(sheets=[dict(sheetId="id")]),owner.MissingSheet()]):
            with patch.object(owner,"dws",side_effect=responses), self.assertRaises(ValueError):
                owner.read_part(tab,1,2,"I")

    def test_missing_tab_never_retries_writes(self):
        response=SimpleNamespace(returncode=1,stderr=b"SHEET_NOT_FOUND",stdout=b"")
        with patch.object(owner,"dws_program",return_value="mock"),patch.object(
                owner.subprocess,"run",return_value=response) as run:
            with self.assertRaises(owner.MissingSheet):
                owner.dws("sheet","csv-get")
            with self.assertRaises(ValueError) as result:
                owner.dws("sheet","append")
            self.assertNotIsInstance(result.exception,owner.MissingSheet)
            self.assertEqual(run.call_count,2)


if __name__=="__main__":
    unittest.main()
