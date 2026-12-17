"""核对成套提示词、首图、实见洞口和图片替换。"""
import json
import sys
import unittest
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from facades import measure, opening_prompt
from plan_views import make_plan, prepare
from series_prompts import common, shot


class Series(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.spec = json.loads((ROOT / "examples/views.json").read_text(encoding="utf-8"))
        self.rows = self.spec["items"]

    def test_same_facts_different_cameras_and_stages(self):
        tasks, _, _ = make_plan(self.spec)
        shared = common(self.spec)
        for task in tasks[:4]:
            self.assertEqual(task.prompt.count(shared), 1)
            self.assertIn("【物理约束】", task.prompt)
            self.assertIn("【本图允许变化】", task.prompt)
        self.assertIn("只在指定范围剖开", tasks[3].prompt)
        self.assertIn("【本机位不可见】平台", tasks[2].prompt)
        for task in tasks[4:]:
            self.assertNotIn(self.spec["roof"], task.prompt)
            self.assertIn(self.rows[-1]["stage_series"]["light"], task.prompt)
            self.assertIn("仅按计划改变", task.prompt)

    def test_non_building_no_opening_table(self):
        spec = dict(mode="views", object="合成井室", basis="示例纵剖面", view="context",
                    base="井筒与两侧道路", setting="阴天路面",
                    series={"connections":"接管连入井壁", "anchors":{"井盖":"路面与井筒交界处"}},
                    items=[dict(section="道路恢复", text="俯视路面", label="路面高差",
                                show="井口与恢复面衔接", source="合成平面", view_basis="合成详图",
                                visibility="blocked", angle="overhead", visible=["井盖"])])
        tasks, _, _ = make_plan(spec, "approved-main.jpg")
        self.assertEqual(tasks[0].references, ("approved-main.jpg",))
        self.assertIn("接管连入井壁", tasks[0].prompt)
        self.assertIn("【必须可见】井盖", tasks[0].prompt)
        self.assertNotIn("双扇门", tasks[0].prompt)

    def test_no_redesign_in_one_camera(self):
        for change in ("旋转主体", "改为夜景", "更换材质", "改成玻璃幕墙", "四坡屋面", "三层建筑"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                shot(self.spec, [dict(show=change)], "camera")
        self.assertIn("不要旋转主体", shot(self.spec, [dict(show="不要旋转主体，不增加屋顶设备")], "camera"))
        with self.assertRaisesRegex(ValueError, "重设"):
            shot(self.spec, [dict(light="改为夜景")], "camera")

    def test_missing_or_conflicting_anchor(self):
        for row in (dict(visible=["未知参照"]), dict(visible=["平台"], hidden=["平台"])):
            with self.assertRaises(ValueError):
                shot(self.spec, [row], "camera")
        r = self.rows[2]
        self.spec["items"] = [r, dict(r, visible=["后墙高窗"], hidden=[])]
        with self.assertRaisesRegex(ValueError, "既可见"):
            make_plan(self.spec, "approved-main.jpg")

    def test_total_is_not_the_number_in_frame(self):
        tasks, _, _ = make_plan(self.spec)
        self.assertIn("坡面共2个", tasks[0].prompt)
        self.assertIn("坡面仅1个", tasks[0].prompt)
        self.assertIn("坡面仅2个", tasks[1].prompt)
        for count in (-1, True, 1.5, 3):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "可见数"):
                shot(self.spec, [dict(visible_counts={"坡面":count})], "camera")
        one = dict(visible_counts={"坡面":1})
        with self.assertRaisesRegex(ValueError, "冲突"):
            shot(self.spec, [one, dict(visible_counts={"坡面":2})], "camera")
        with self.assertRaisesRegex(ValueError, "既可见"):
            shot(self.spec, [one, dict(hidden=["坡面"])], "camera")

    def test_stage_changes_do_not_move_camera(self):
        data = dict(base="固定路段",series=dict(counts={"路灯":4}))
        allowed = shot(data, [dict(show="新增管线，不改变机位", visible_counts={"路灯":2})], "stage")
        self.assertIn("路灯仅2个", allowed)
        for text in ("改为夜景", "移动机位", "改变焦距", "调整拍摄视角"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "施工状态"):
                shot(data, [dict(show=text)], "stage")
        self.assertIn("不得改成四坡屋顶", shot(self.spec,[dict(show="不得改成四坡屋顶")],"camera"))

    def test_only_real_primary_releases_supplements(self):
        tasks = prepare(self.spec, self.root / "first")
        self.assertEqual([t.filename for t in tasks if not t.filename.startswith("series-")], ["01-main.png"])
        self.assertFalse(list((self.root / "first").glob("views-*.html")))
        self.spec["items"] = [dict(self.rows[3], faces=["entry"]), dict(self.rows[3], faces=["missing"])]
        tasks, _, rows = make_plan(self.spec, "approved-main.jpg")
        self.assertFalse(tasks)
        self.assertTrue(all(r["action"] == "unknown" for r in rows))

    def test_doors_by_destination_and_wall_piers(self):
        entry = self.spec["facades"]["entry"]
        slots = entry["openings"]["一层"]
        slots[0][0] = "门甲"
        with self.assertRaisesRegex(ValueError, "多个门洞"):
            opening_prompt(self.spec, ["entry"])
        entry["access"] = {"一层":["次入口通往阅览区", "门厅入口"]}
        self.assertIn("2个门洞", opening_prompt(self.spec, ["entry"]))
        slots[0][1] = .45
        with self.assertRaisesRegex(ValueError, "墙垛"):
            opening_prompt(self.spec, ["entry"])

    def test_pixel_positions_corrected_for_perspective(self):
        def project(u):
            return 1000 * 1.5 * u / (1 + .5*u)
        slots = [[typ, project(x-w/2), project(x+w/2)]
                 for typ, x, w in self.spec["facades"]["entry"]["openings"]["一层"]]
        record = dict(wall=[0,1000,300,200], openings={"一层":slots}, checked="核过分格与平台")
        basis = measure(self.spec, "entry", record, (1000,500))
        self.assertAlmostEqual(basis["一层"][1][1], .5)
        for bad in (slots[:-1], slots+[slots[0]], list(reversed(slots)),
                    [slots[0],["窗甲",450,600],slots[-1]],
                    [slots[0],["门甲",380,490],slots[-1]],
                    [slots[0],["门甲",570,610],slots[-1]]):
            with self.assertRaises(ValueError):
                measure(self.spec, "entry", dict(record, openings={"一层":bad}), (1000,500), basis)

    @unittest.skipUnless(find_spec("PIL"), "需要 Pillow")
    def test_proof_binds_source_and_view_files(self):
        from PIL import Image
        self.spec["items"] = [self.rows[0], dict(self.rows[2], angle="front", visible=["平台"])]
        main = self.root / "source.jpg"
        front = self.root / "front.png"
        Image.new("RGB", (1100,300), "gray").save(main)
        Image.new("RGB", (1100,300), "white").save(front)
        prepare(self.spec, self.root / "check", primary=main)
        sheet = self.root / "check/observations.local.json"
        obs = json.loads(sheet.read_text(encoding="utf-8"))
        self.assertIn('"pending": true', (sheet.parent / "views-01.local.html").read_text(encoding="utf-8"))
        for key, path in (("approved-main.jpg", main), ("02-front.png", front)):
            item = obs[key]
            item.update(file=str(path), sha256=sha256(path.read_bytes()).hexdigest().upper())
            item["faces"]["entry"] = dict(wall=[0,1000,200,200], checked="合成读数",
                    openings={"一层":[["窗甲",130,250],["门甲",420,580],["窗甲",750,870]]})
            if path == main:
                item["faces"]["end"] = dict(wall=[1000,1100,200,200], checked="实墙", openings={"一层":[]})
        sheet.write_text(json.dumps(obs), encoding="utf-8")
        prepare(self.spec, self.root / "ready", primary=main, observations=sheet)
        html = (self.root / "ready/views-01.local.html").read_text(encoding="utf-8")
        self.assertIn('"pending": false', html)
        self.assertIn(sha256(front.read_bytes()).hexdigest(), html)
        Image.new("RGB", (1100,300), "black").save(front)
        with self.assertRaisesRegex(ValueError, "不一致"):
            prepare(self.spec, self.root / "fail", primary=main, observations=sheet)
        self.assertFalse((self.root / "fail").exists())
