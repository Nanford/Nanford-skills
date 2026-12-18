"""同标段按视线出图，反向、遮挡、证据、跨期与入库校验。"""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from plan_site import plan
from site_records import board, verify_points


class Cameras(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT/"examples/site-standards.json").read_text(encoding="utf-8"))
        self.stage = self.spec["stages"][0]
        self.cams = self.stage["cameras"]

    def reverse(self):
        view = dict(self.cams["overview"], eye=[45, 120], aim=[45, 30], station="北侧场外高位",
                    focus="从卸料位向场内看，保持卸料路径与坑边分开")
        self.cams["north-wide"] = view
        return view

    def test_reverse_same_layout_and_multiple_views_per_role(self):
        self.reverse()
        tasks, report = plan(self.spec)
        self.assertEqual(len(tasks), 4)
        self.assertEqual(tasks[-1].filename, "site-01-north-wide.png")
        self.assertEqual(tasks[-1].references, (tasks[0].filename,))
        self.assertIn("画面左侧为南侧入口，右侧为东侧出口", tasks[0].prompt)
        self.assertIn("画面左侧为东侧出口，右侧为南侧入口", tasks[-1].prompt)
        self.assertIn("约180°", tasks[-1].prompt)
        self.assertIn("东侧出口在右侧画外", tasks[1].prompt)
        self.assertIn("示例补遗", report)
        for t in tasks:
            self.assertNotIn("示例", t.prompt)
            self.assertNotIn("[45,", t.prompt)
        self.assertTrue(all(self.spec["base"] in t.prompt for t in tasks))

    def test_empty_bid_placeholder_does_not_release_a_full_site(self):
        self.cams["access"]["focus"] = "按实际情况"
        tasks, review = plan(self.spec)
        self.assertEqual(len(tasks), 2)
        self.assertIn("可见关系须给出", review)
        self.spec["frame"]["tender"] = "按招标文件"
        self.assertFalse(plan(self.spec)[0])

    def test_two_access_views_do_not_inherit_each_others_references(self):
        self.cams["second-gate"] = dict(self.cams["access"], station="东侧开口外",
            target="东侧环路", eye=[130, 45], aim=[80, 45], visible=["out", "pit"],
            hidden={"in": "南口在取景界外", "bay": "北侧卸料位在画外"},
            focus="仅核东界出场段与基坑之间的隔离", exclude="增开入口、占道堆料")
        self.spec["stages"].append(dict(deepcopy(self.stage), label="下一期"))
        tasks, _ = plan(self.spec)
        self.assertEqual(len(tasks), 8)
        self.assertEqual(tasks[-1].references, ("site-01-overview.png", "site-02-overview.png",
                                                "site-01-second-gate.png"))
        self.assertIn("从东侧朝西", tasks[-1].prompt)

    def test_missing_evidence_affects_only_that_view_and_does_not_poison_references(self):
        self.spec["stages"].append(dict(deepcopy(self.stage), label="第二期"))
        self.cams["access"]["source"] = "入口待核"
        tasks, review = plan(self.spec)
        self.assertIn("待核机位 access", review)
        self.assertEqual(len(tasks), 5)
        self.assertFalse(any("site-01-access" in str(t) for t in tasks))
        self.cams["overview"]["pending"] = ["底图冲突"]
        self.assertEqual([t.filename[:7] for t in plan(self.spec)[0]], ["site-02"]*3)
        self.spec["frame"]["tender"] = ""
        self.assertFalse(plan(self.spec)[0])

    def test_wrong_side_missing_and_duplicate_cameras(self):
        self.cams["work"]["eye"] = [45, 47]
        self.cams["duplicate"] = deepcopy(self.cams["access"])
        tasks, report = plan(self.spec)
        self.assertEqual(len(tasks), 2)
        self.assertIn("不在机位前方", report)
        self.assertIn("重复取景", report)
        del self.cams["access"]["hidden"]
        self.assertIn("未说明可见", plan(self.spec)[1])
        self.cams["access"]["hidden"] = {"pit": "遮挡"}
        with self.assertRaisesRegex(ValueError, "同时列入"):
            plan(self.spec)

    def test_drift_or_new_view_and_adverse_input(self):
        other = deepcopy(self.stage)
        other["label"] = "第二期"
        self.spec["stages"].append(other)
        other["cameras"]["access"]["eye"] = [15, -35]
        tasks, review = plan(self.spec)
        self.assertEqual(len(tasks), 5)
        self.assertIn("跨期改变方向", review)
        other["cameras"]["south-gate"] = other["cameras"].pop("access")
        tasks, _ = plan(self.spec)
        self.assertEqual(tasks[-1].references, ("site-01-overview.png", "site-02-overview.png"))
        self.cams["access"]["exclude"] = "C:/private/图.pdf"
        with self.assertRaisesRegex(ValueError, "可外发"):
            plan(self.spec)

    def test_relative_mode_and_no_guessing(self):
        self.spec["frame"]["axes"] = "right-up"
        self.assertIn("朝图上看", plan(self.spec)[0][0].prompt)
        self.spec["frame"]["axes"] = "relative"
        for c in self.cams.values():
            del c["eye"], c["aim"]
        self.cams["overview"]["left_right"] = ["in", "out"]
        self.assertIn("不推测方位", plan(self.spec)[0][0].prompt)
        self.cams["work"]["left_right"] = ["in", "bay"]
        with self.assertRaisesRegex(ValueError, "left_right"):
            plan(self.spec)

    def test_hidden_alignment_mirror_and_basis(self):
        task = plan(self.spec)[0][1]
        def config():
            return board(self.spec, task, False, {}, "digest", {"ref.png": "digest2"})
        cfg = config()
        self.assertEqual([c["id"] for c in cfg["cues"]], [1, 3, 4])
        with self.assertRaisesRegex(ValueError, "必见点"):
            board(self.spec, task, False, {"in": "画外"}, "digest", {})
        items = [dict(c, label=label, pixel={"x": j*20, "y": 15}, observation="对应实物中心及路肩")
                 for j, (c, label) in enumerate(zip(cfg["cues"], cfg["labels"]))]
        record = dict(site=cfg["site"], mode="site", width=100, height=60, items=items,
                      comparison=dict(result="match", note="入口在左，基坑在右"))
        verify_points(record, cfg, (100, 60))
        items[0]["pixel"]["x"] = 70
        with self.assertRaisesRegex(ValueError, "左右"):
            verify_points(record, cfg, (100, 60))
        self.cams["work"]["source"] += "新依据"
        self.assertEqual(config()["site"]["basis"], cfg["site"]["basis"])
        self.cams["access"]["source"] += "修订"
        self.assertNotEqual(config()["site"]["basis"], cfg["site"]["basis"])
