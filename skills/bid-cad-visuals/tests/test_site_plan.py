"""场布机位、跨期参考、资料缺口与本地来源隔离。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))

from plan_site import plan, prepare


def sample():
    return {
        "base": "保留临路侧既有房屋和入口", "basis": "内部定位底图",
        "stages": [
            {"label": label, "source": "内部施工部署", "show": state,
             "route": "从临路入口沿围挡到卸料处", "yard": "卸料处紧邻堆场",
             "details": ["内部备选局部"]}
            for label, state in (("基础", "场内只见基槽"), ("主体", "框架成形"), ("收尾", "铺装恢复"))
        ],
    }


class SitePlan(unittest.TestCase):
    def test_three_angles_per_stage_and_stable_references(self):
        tasks, review = plan(sample(), gray=True)
        self.assertEqual(len(tasks), 9)
        self.assertEqual(len(set(t.prompt for t in tasks)), 9)
        self.assertEqual(tasks[0].references, ())
        self.assertEqual(tasks[2].references, (tasks[0].filename,))
        self.assertEqual(tasks[6].references, (tasks[0].filename, tasks[3].filename))
        self.assertEqual(tasks[7].references, (tasks[0].filename, tasks[6].filename, tasks[1].filename))
        seen = set()
        for i, task in enumerate(tasks):
            self.assertTrue(set(task.references) <= seen)
            seen.add(task.filename)
            self.assertIn("黑白灰", task.prompt)
            self.assertIn(sample()["stages"][i//3]["show"], task.prompt)
            self.assertIn(task.filename, review)
        self.assertNotIn("基槽", tasks[-1].prompt)
        self.assertEqual(len(seen), 9)

    def test_pending_or_missing_stages_never_supply_references(self):
        spec = sample()
        spec["stages"][0]["pending"] = ["图表矛盾"]
        spec["stages"][1]["route"] = "入口位置待核"
        tasks, review = plan(spec)
        self.assertIn("图表矛盾", review)
        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks[0].filename, "site-03-overview.png")
        self.assertEqual(tasks[0].references, ())
        self.assertEqual(tasks[-1].references, (tasks[0].filename,))
        del spec["stages"][2]["yard"]
        self.assertFalse(plan(spec)[0])

    def test_local_sources_stay_local_and_repeated_runs_do_not_overwrite(self):
        with TemporaryDirectory() as folder:
            spec, out = sample(), Path(folder)/"ready"
            prepare(spec, out)
            self.assertIn("内部备选局部", (out/"review.local.md").read_text(encoding="utf-8"))
            self.assertNotIn("内部", (out/"image-prompts.md").read_text(encoding="utf-8"))
            with self.assertRaises(FileExistsError):
                prepare(spec, out)
            spec["pending"] = ["缺总图"]
            held = Path(folder)/"held"
            self.assertFalse(prepare(spec, held))
            self.assertTrue((held/"review.local.md").exists())
            self.assertFalse((held/"image-prompts.md").exists())

    def test_unresolved_text_in_sources_and_routes_holds_only_affected_views(self):
        for key, value in (("route", "东侧入口位置未知"), ("source", "仅供讨论，位置待核")):
            spec = sample()
            spec["stages"][1][key] = value
            tasks, review = plan(spec)
            self.assertEqual(len(tasks), 6)
            self.assertIn("尚未确定", review)
            self.assertNotIn("site-02-", review)
            self.assertFalse(any("site-02-" in ref for t in tasks for ref in t.references))
        spec["basis"] = "总图版次未核实"
        self.assertFalse(plan(spec)[0])

    def test_reject_invalid_stages_and_paths(self):
        for key, value in (("label", "主体"), ("show", "C:\\work\\file.pdf"), ("details", "近景"),
                           ("route", "参照 C:/work/site.pdf"), ("base", "/tmp/plan.png"),
                           ("pending", True), ("yard", "库房\n另起一行")):
            spec = sample()
            row = spec if key == "base" else spec["stages"][0]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                plan(spec)

    def test_guide_example_is_usable(self):
        text = (ROOT/"references"/"field-guide.md").read_text(encoding="utf-8")
        section = text.split("### 分阶段备图操作", 1)[1]
        block = section.split("```json", 1)[1].split("```", 1)[0]
        tasks, _ = plan(json.loads(block))
        self.assertEqual(len(tasks), 3)
