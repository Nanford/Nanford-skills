"""全场依据、消防适用条件、运输相交、旧局部库与核对模式。"""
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
from site_records import board
from site_routes import route_sheet
from site_standards import intersects


class SiteStandards(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT/"examples/site-standards.json").read_text(encoding="utf-8"))
        self.stage = self.spec["stages"][0]
        self.data = self.stage["checks"]
        self.fire = self.data["fire"]

    def held(self, reason):
        tasks, review = plan(self.spec)
        self.assertFalse(tasks)
        self.assertIn(reason, review)

    def test_stage_check_is_private_and_becomes_part_of_approved_basis(self):
        tasks, review = plan(self.spec)
        self.assertEqual(len(tasks), 3)
        for task in tasks:
            self.assertIn(self.data["layout"], task.prompt)
            self.assertNotIn("P01", task.prompt)
            self.assertNotIn("示例", task.prompt)
            self.assertNotIn("4.5", task.prompt)
        self.assertIn("外墙最近边线", review)
        self.assertIn("第 5.6 节", review)
        def signature():
            return board(self.spec, tasks[0], False, {}, "photo", {})["site"]["basis"]
        original = signature()
        self.fire["width_m"] = 4
        self.assertNotEqual(signature(), original)
        self.spec["scope"] = "overall"
        self.assertIn("第 4.6 节", plan(self.spec)[1])

    def test_missing_stage_evidence_does_not_become_a_reference(self):
        other = deepcopy(self.stage)
        other["label"] = "后续作业"
        self.spec["stages"].append(other)
        self.data["water"]["source"] = "待核"
        self.data["environment"]["result"] = "不适用"
        del self.data["power"]
        tasks, review = plan(self.spec)
        self.assertIn("排放去向的依据尚未确定", review)
        self.assertIn("不适用的原因", review)
        self.assertIn("缺 power", review)
        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks[0].filename, "site-02-overview.png")
        self.assertEqual(tasks[0].references, ())
        self.assertFalse(any("site-01" in r for t in tasks for r in t.references))

    def test_fire_access_and_turnaround(self):
        self.fire.update(gates=0)
        self.held("出入口数")
        self.fire.update(gates=1, mode="external", external_review="外部道路复核单")
        self.held("单出入口")
        self.fire.update(mode="loop")
        self.held("受限条件")
        self.fire.update(single_reason="其余三侧均无接路条件", width_m=4, clear_m=4)
        self.assertEqual(len(plan(self.spec)[0]), 3)
        self.fire.update(mode="end", height_m=100, end_review="长边布置及救援复核单", turn_m=[12, 11.9])
        self.held("回车场不足")
        self.fire["turn_m"] = [12, 12]
        self.assertNotIn("不宜小于 18", plan(self.spec)[1])
        self.fire["height_m"] = 101
        tasks, review = plan(self.spec)
        self.assertTrue(tasks)
        self.assertIn("不宜小于 18", review)
        self.fire.update(gates=2, mode="external", external_review="")
        self.held("周边道路满足")

    def test_clearance_and_invalid_measurements(self):
        self.fire.update(width_m=3.99, clear_m=3.5)
        self.held("净宽不足")
        self.held("净空高度不足")
        for value in (True, "5", float("nan"), float("inf"), None):
            self.fire["width_m"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan(self.spec)
        self.fire.update(width_m=4, clear_m=4)
        self.fire["to_buildings"] = self.fire.pop("to_building")
        with self.assertRaisesRegex(ValueError, "未识别的 fire 字段"):
            plan(self.spec)
        self.fire["to_building"] = self.fire.pop("to_buildings")
        self.data["layout"] = "C:/local/drawing.pdf"
        with self.assertRaises(ValueError):
            plan(self.spec)

    def test_gap_category_boundaries(self):
        gap = self.fire["to_building"][0]
        for kind, limit in (("other", 6), ("hazard", 15), ("combustible", 10), ("hot_work", 10)):
            gap.update(kind=kind, gap_m=limit)
            self.assertTrue(plan(self.spec)[0])
            gap["gap_m"] -= .01
            self.held(f"不足 {limit} m")
        gap["kind"] = "temporary_pair"
        self.held("临设之间另查表")

    def test_route_diagonal_touch_and_unverified_geometry(self):
        self.data["geometry"]["path_m"] = [[10, 0], [45, 30], [45, 61]]
        self.held("第 1 段触及或穿过「基坑及防护范围」")
        box = [0, 0, 10, 10]
        for a, b, result in (((2, 2), (3, 3), True), ((-1, 1), (1, -1), True),
                             ((0, -1), (0, 11), True), ((-2, 0), (-1, 0), False),
                             ((9, 12), (12, 9), False), ((11, 2), (11, 11), False)):
            self.assertEqual(intersects(a, b, box), result)
            self.assertEqual(intersects(b, a, box), result)
        self.data["geometry"]["blocks_m"]["基坑"] = [1, 2, 1, 3]
        with self.assertRaises(ValueError):
            plan(self.spec)
        del self.data["geometry"]
        self.assertIn("无坐标筛查记录", plan(self.spec)[1])

    def test_local_does_not_invent_access_or_certify_a_plan(self):
        self.spec["local_only"] = True
        with self.assertRaises(ValueError):
            plan(self.spec)
        del self.spec["scope"], self.stage["checks"], self.spec["frame"], self.stage["cameras"]
        tasks, review = plan(self.spec)
        self.assertEqual([t.filename for t in tasks], ["site-01-overview.png", "site-01-work.png"])
        self.assertIn("未核全场", review)
        self.stage["angles"] = ["overview", "access"]
        self.held("局部范围不能推演")

    def test_same_landmark_id_cannot_point_at_different_subjects(self):
        other = deepcopy(self.stage)
        other["label"] = "后续作业"
        other["landmarks"][0]["label"] = "木工棚"
        self.spec["stages"].append(other)
        with self.assertRaisesRegex(ValueError, "不同名称"):
            plan(self.spec)

    def test_route_sheet_marks_the_same_conflict_and_escapes_source(self):
        geo = self.data["geometry"]
        geo["path_m"] = [[10, 0], [45, 61]]
        geo["source"] = "<script>secret</script>"
        self.held("第 1 段触及或穿过「基坑及防护范围」")
        page = route_sheet(self.spec)
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("第 1 段 · 触及或穿过基坑及防护范围", page)
        self.assertNotIn("中心线未触及", page)

    def test_cli_audit_is_read_only_and_new_whole_site_defaults_to_checks(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = root/"site.json"
            library = spec.with_suffix(".site.local")
            library.mkdir()
            (library/"site-01-overview.jpg").write_bytes(b"untouched")
            def run(name, *flags):
                spec.write_text(json.dumps(self.spec), encoding="utf-8")
                out = root/name
                subprocess.run([sys.executable, "-B", str(ROOT/"scripts/plan_site.py"), "--spec",
                                str(spec), "--out", str(out), *flags], check=True, capture_output=True)
                names = {"review.local.md"}
                if "--audit" in flags:
                    names.add("routes.local.html")
                    sheet = (out/"routes.local.html").read_text(encoding="utf-8")
                    self.assertIn("中心线未触及所列矩形", sheet)
                    self.assertIn("基坑及防护范围", sheet)
                self.assertEqual({p.name for p in out.iterdir()}, names)
                return (out/"review.local.md").read_text(encoding="utf-8")
            self.assertIn("本次仅核对资料", run("audit", "--audit"))
            self.assertEqual((library/"site-01-overview.jpg").read_bytes(), b"untouched")
            del self.spec["scope"], self.stage["checks"], self.spec["landmarks"], self.stage["landmarks"], self.spec["frame"], self.stage["cameras"]
            self.assertIn("缺图纸范围", run("draft", "--library", str(root/"fresh")))
