"""双代号日历、工序交集、分区交接、来源隔离及核准后组图。"""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from plan_site import plan
from site_schedule import Schedule
from site_sequence import bind, storyboards


def example(name):
    return json.loads((ROOT/"examples"/name).read_text(encoding="utf-8"))


class Times(unittest.TestCase):
    def setUp(self):
        self.net = example("schedule-plan.json")
        self.listed = {"project_name":"合成", "duration_days":20,
                       "activities":[dict(id=k,name=k,start_day=a,end_day=b)
                                     for k,a,b in [("甲",1,8), ("乙",5,11), ("丙",9,15)]]}

    def test_inclusive_overlap_and_no_three_way_intersection(self):
        s = Schedule(self.listed)
        self.assertEqual(s.common(["甲","乙"]), [(5,8)])
        self.assertEqual(s.common(["乙","丙"]), [(9,11)])
        self.assertFalse(s.common(["甲","乙","丙"]))
        self.listed["activities"][-1]["start_day"] = 8
        self.assertEqual(Schedule(self.listed).common(["甲","乙","丙"]), [(8,8)])

    def test_unordered_network_shutdown_dummy_and_join(self):
        a = self.net["activities"]
        a[4]["to"] = 10
        a.append({"from":10, "to":5, "days":0})
        a.reverse()
        s = Schedule(self.net)
        self.assertEqual(s.common(["W","E"]), [(6,9),(13,21)])
        self.assertEqual(s.common(["F"]), [(47,60)])
        self.assertEqual(len(s.tasks), 6)
        self.assertTrue(any(p["stopped"] and not p["ids"] for p in s.periods))
        self.assertEqual(sum(p["end"]-p["start"]+1 for p in s.periods), 60)

    def test_reject_bad_network_dates_and_durations(self):
        for extra in ({"from":5,"to":2,"days":0}, {"from":3,"to":1,"days":1},
                      {"from":3,"to":8,"days":0}, {"from":2,"to":5,"days":False},
                      {"from":1,"to":3,"days":1,"id":"P","name":"重复"}):
            net = deepcopy(self.net)
            net["activities"].append(extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                Schedule(net)
        for patch in ({"duration_days":59},{"shutdowns":[dict(start_day=51,days=20)]},
                      {"start_date":"2025-02-29"}):
            with self.assertRaises(ValueError):
                Schedule(dict(self.net, **patch))
        self.listed["activities"][0]["end_day"]=21
        with self.assertRaises(ValueError):
            Schedule(self.listed)

    def test_schedule_only_no_prompt_no_overwrite_and_html_escaping(self):
        with TemporaryDirectory() as tmp:
            f, out = Path(tmp)/"p.json", Path(tmp)/"out"
            self.net["project_name"] = "</script><script>alert(1)</script>"
            f.write_text(json.dumps(self.net), encoding="utf-8")
            args = [sys.executable,"-B",str(ROOT/"scripts/plan_site.py"),"--schedule",str(f),"--out",str(out)]
            subprocess.run(args, check=True, capture_output=True)
            self.assertEqual({x.name for x in out.iterdir()},
                             {"periods.local.md","timeline.local.html","schedule.local.json"})
            self.assertNotIn(self.net["project_name"], (out/"timeline.local.html").read_text(encoding="utf-8"))
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode, 0)


class SiteSequence(unittest.TestCase):
    def setUp(self):
        self.spec = example("site-sequence.json")
        self.schedule = Schedule(example("schedule-plan.json"))
        self.mid = self.spec["stages"][1]
        self.seq = self.spec["sequence"]

    def held(self, issue):
        tasks, review = plan(self.spec, schedule=self.schedule)
        self.assertIn(issue,review)
        self.assertEqual([t.filename for t in tasks], ["site-01-overview.png","site-03-overview.png"])
        self.assertFalse(any("site-02-" in r for t in tasks for r in t.references))

    def test_stage_work_and_cut_are_scoped_and_private(self):
        original = deepcopy(self.spec)
        tasks, review = plan(self.spec, schedule=self.schedule)
        self.assertEqual(len(tasks),4)
        self.assertIn("第13～20天",review)
        self.assertIn("建议取景日为第16天",review)
        self.assertIn("合成剖面 E01",review)
        self.assertIn("西侧临时卸料位已撤除",tasks[3].prompt)
        self.assertNotIn("卸料车按1台",tasks[3].prompt)
        self.assertIn("卸料车按1台",tasks[1].prompt)
        self.assertIn("梁底吊架",tasks[2].prompt)
        self.assertNotIn("梁底吊架",tasks[1].prompt)
        for t in tasks:
            for private in ("合成","S01","第16天","危大清单","第5条","屋面作业部位"):
                self.assertNotIn(private,t.prompt)
        self.assertEqual(self.spec,original)

    def test_held_stages_and_reference_isolation(self):
        self.mid["day"]=11
        self.held("停工日")
        self.mid["day"]=21
        self.held("进退场条件")
        self.mid.pop("day")
        self.mid["activities"]=["P","W"]
        self.held("没有共同作业日")
        self.mid["activities"]=["W","E"]
        self.seq["works"]["F"]["after"]="恢复后的硬化地坪"
        self.mid["retain"]=["F"]
        self.held("完成面")

    def test_resources_and_occupied_area(self):
        east=self.seq["works"]["E"]
        east["use"]["truck"]=1
        self.held("卸料车 同期需求 2")
        del east["use"]["truck"]
        east["use"]["crew"]=3
        self.held("施工人员 同期需求 6")
        east["use"]["crew"]=2
        east["occupies"]=["西侧支路"]
        self.held("独占通道")
        east["occupies"]=[]
        east["zone"]=self.seq["works"]["W"]["zone"]
        self.held("共用作业面")

    def test_missing_evidence_and_conflicting_handover(self):
        item=self.seq["works"]["W"]
        item["handover"]="待核"
        self.held("handover")
        item["handover"]="合成移交记录"
        item["requires"]=["E"]
        self.held("前置")
        item["requires"]=["P"]
        item["show"]="C:/private/site.pdf"
        self.held("本地路径不能进入画面")
        item["show"]="揭开屋面显示内部"
        self.held("cut")
        item["show"]="外架与作业区分开"
        del item["bill"]
        self.held("bill")

    def test_missing_cut_source_does_not_change_other_directions(self):
        del self.mid["cameras"]["inside"]["cut"]["source"]
        tasks,review=plan(self.spec,schedule=self.schedule)
        self.assertEqual(len(tasks),3)
        self.assertTrue(all("inside" not in t.filename for t in tasks))
        self.assertIn("剖切大样",review)
        self.assertIn("专题图所选机位不可用",review)

    def test_pending_risk_is_not_a_work_order(self):
        self.mid["risks"][0]["source"]="待核"
        rows=bind(self.spec,self.schedule)["stages"]
        self.assertNotIn("risks",rows[1]["_snapshot"])
        self.assertEqual(len(rows[1]["_snapshot"]["overlap"]),2)
        self.assertIn("索引待核",plan(self.spec,schedule=self.schedule)[1])

    def test_missing_schedule_mismatch_and_forged_input(self):
        with self.assertRaisesRegex(ValueError,"schedule"):
            plan(self.spec)
        with self.assertRaisesRegex(ValueError,"预填"):
            plan(bind(self.spec,self.schedule),schedule=self.schedule)
        self.seq["sha256"]="different"
        with self.assertRaisesRegex(ValueError,"版次"):
            plan(self.spec,schedule=self.schedule)
        del self.seq["sha256"]
        self.seq["project"]="另一项目"
        with self.assertRaisesRegex(ValueError,"工程名称"):
            plan(self.spec,schedule=self.schedule)

    def test_compose_only_verified_views_same_pin_different_time(self):
        spec=bind(self.spec,self.schedule)
        frames={}
        log=[]
        self.assertFalse(list(storyboards(spec,frames,False,log)))
        for index,row in enumerate(spec["stages"],1):
            for key in row["cameras"]:
                view=f"site-{index:02d}-{key}"
                marks=[dict(key=ref, note=ref, pixel=dict(x=i*70+30,y=105))
                       for i,ref in enumerate(row["cameras"][key]["visible"])]
                frames[view]=(view+".jpg",{"site":{"sha256":view},"marks":marks})
        out=dict(storyboards(spec,frames,True,log))
        self.assertEqual(len(out),3)
        risk=out["site-02-inside-risks.local.html"]
        self.assertEqual(risk["filenames"],["site-02-inside.jpg"])
        self.assertEqual([r["no"] for r in risk["schedule"]["entries"]],[2,5])
        self.assertIn("不表示风险同时发生",risk["schedule"]["foot"])
        self.assertEqual(out["site-02-inside-overlap.local.html"]["schedule"]["day"],16)
        phases=out["phases-day-003.local.html"]
        self.assertEqual([e["day"] for e in phases["schedule"]["entries"]],[3,16,55])
        self.assertEqual(phases["hashes"],["site-01-overview","site-02-overview","site-03-overview"])
        self.assertNotIn("合成图",json.dumps(out,ensure_ascii=False))
        del frames["site-02-overview"]
        self.assertFalse(any(k.startswith("phases") for k,v in storyboards(spec,frames,False,log)))
