"""场布核图、换图、入库、跨运行复用和退回。测试截图取自本地页面。"""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from plan_site import prepare


def sample():
    return {
        "basis": "内部底图第 3 页", "base": "临路设一个门区，保留旧墙",
        "landmarks": [
            dict(id="gate", label="门区", note="门口接便道", target="门柱内侧", source="内部点位一"),
            dict(id="wall", label="旧墙", note="墙脚邻便道", target="墙面中段", source="内部点位二"),
        ],
        "stages": [dict(label="基础", source="内部部署", show="基础开挖",
                        route="从门区沿便道进入", yard="料堆与基槽分开")],
    }


class SiteRules(unittest.TestCase):
    def test_compare_excludes_private_records_and_mismatched_crops(self):
        from site_records import comparison_page
        stage = dict(label="工序", show="</script><img>", _snapshot={"day": 2})
        spec = dict(stages=[stage, stage], basis="内部资料")
        config = dict(image_size=[800, 600], marks=[], observation="现场记录")
        files = {"1.png": b"png", "2.jpg": b"jpeg"}
        frames = {"site-01-overview": ("1.png", config)}
        self.assertIsNone(comparison_page(spec, frames, files, False, []))
        log = []
        frames["site-02-overview"] = ("2.jpg", dict(config, image_size=[800, 500]))
        self.assertIsNone(comparison_page(spec, frames, files, False, log))
        self.assertIn("宽高比", log[0])
        frames["site-02-overview"] = ("2.jpg", dict(config, image_size=[799, 600]))
        html = comparison_page(spec, frames, files, False, []).decode("utf-8")
        self.assertIn("data:image/jpeg;base64,", html)
        for private in ("内部资料", "现场记录", stage["show"], "/*DATA*/"):
            self.assertNotIn(private, html)

    def test_anchors_needed_before_generation(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/"new"
            self.assertEqual(prepare(sample(), out), [])
            self.assertFalse((out/"image-prompts.md").exists())
            self.assertIn("--guide", (out/"review.local.md").read_text(encoding="utf-8"))
            spec = sample()
            spec["landmarks"][0]["source"] = "点位待核"
            self.assertEqual(prepare(spec, out/"held"), [])
            self.assertIn("待核", (out/"held/review.local.md").read_text(encoding="utf-8"))
            spec["landmarks"][1]["id"] = "gate"
            with self.assertRaises(ValueError):
                prepare(spec, out/"invalid")


@unittest.skipUnless(find_spec("playwright") and find_spec("PIL"), "需要 Playwright 和 Pillow")
class SiteRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import Error, sync_playwright
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch(channel=os.getenv("BID_CAD_BROWSER") or
                                            ("msedge" if sys.platform == "win32" else None))
        except Error as exc:
            if "doesn't exist" in str(exc) or "not found" in str(exc):
                raise unittest.SkipTest("未安装测试浏览器") from exc
            raise
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = sample()
        self.library = self.root/"library"
        page = self.browser.new_page(viewport={"width": 960, "height": 540})
        self.addCleanup(page.close)
        page.set_default_timeout(5000)
        self.first, self.second = self.root/"场景.jpg", self.root/"另一幅.png"
        for f, color in ((self.first, "teal"), (self.second, "navy")):
            page.set_content(f'<body style="background:linear-gradient(90deg,{color} 50%,tan 50%)">')
            page.screenshot(path=f)
        self.page = page
        page.set_viewport_size({"width": 1200, "height": 1140})

    def make(self, folder, **kwargs):
        return prepare(self.spec, self.root/folder, library=self.library, **kwargs)

    def load(self, name, image, board="board"):
        from playwright.sync_api import expect
        self.page.goto((self.root/name/(board+".local.html")).as_uri())
        upload = self.page.locator("input[type=file]")
        upload.set_input_files(image)
        expect(upload).to_be_enabled()

    def place(self, position):
        canvas = self.page.locator("#board")
        box = canvas.bounding_box()
        canvas.click(position=dict(x=box["width"]*position, y=box["height"]*.476))
        self.page.locator("#observation").fill("对应色块内侧，与另一色块相邻")
        self.page.locator("#confirm").click()

    def download(self, selector, target):
        from playwright.sync_api import expect
        # 先验证核图状态，再独立等待浏览器异步编码和下载，不把两者混成一次超时。
        expect(self.page.locator(selector)).to_be_enabled()
        with self.page.expect_download(timeout=15000) as dl:
            self.page.locator(selector).click()
        dl.value.save_as(target)

    def approve_first(self):
        self.make("first", check=("site-01-overview", self.first))
        folder = self.root/"first"
        self.load("first", self.first)
        self.place(.234)
        self.place(.754)
        self.download("#record", folder/"points.local.json")
        self.download("#save", folder/"before.png")
        return self.make("approved", approve=folder)

    def test_directional_board_rejects_reversed_pixels_and_restores_reference(self):
        from playwright.sync_api import expect
        self.spec = json.loads((ROOT/"examples/site-standards.json").read_text(encoding="utf-8"))
        self.make("view", check=("site-01-overview", self.first))
        self.load("view", self.first)
        self.page.locator("#siteNote").fill("核查左右次序")
        self.page.locator("#siteCheck").select_option("match")
        for x in (.8, .2, .4, .6):
            self.place(x)
        expect(self.page.locator("#record")).to_be_disabled()
        expect(self.page.locator("#status")).to_contain_text("画面左右")
        self.page.locator("#tools button").filter(has_text="南侧入口").click()
        self.place(.09)
        self.download("#record", self.root/"view"/"points.local.json")
        tasks = self.make("reopen", approve=self.root/"view")
        self.assertEqual([t.filename for t in tasks], ["site-01-access.png", "site-01-work.png"])
        self.assertTrue(all(t.references == ("site-01-overview.jpg",) for t in tasks))

    def test_schedule_uses_only_matching_approved_photos_for_three_prints(self):
        from playwright.sync_api import expect
        from PIL import Image
        from site_schedule import Schedule
        def example(name):
            return json.loads((ROOT/"examples"/name).read_text(encoding="utf-8"))
        self.spec = example("site-sequence.json")
        schedule = Schedule(example("schedule-plan.json"))
        page = self.page
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_viewport_size({"width":960, "height":540})
        photos = [self.first, self.second]
        for index, tone in enumerate(("maroon", "purple")):
            path = self.root/f"sample{index}.png"
            page.set_content(f'<body style="background:linear-gradient(90deg,{tone} 50%,tan 50%)">')
            page.screenshot(path=path)
            photos.append(path)
        page.set_viewport_size({"width":1200,"height":1140})
        order = ["site-01-overview","site-02-overview","site-02-inside","site-03-overview"]
        for i, (name, photo) in enumerate(zip(order, photos)):
            key = "check"+str(i)
            self.make(key, schedule=schedule, check=(name, photo))
            self.load(key, photo)
            page.locator("#siteCheck").select_option("match")
            page.locator("#siteNote").fill("测试图块，核查相对顺序和可见性")
            for x in ((.25,.75,.55) if i==2 else (.35,.65,.14,.85)):
                self.place(x)
            folder = self.root/key
            self.download("#record", folder/"points.local.json")
            res = self.make("ok"+str(i), schedule=schedule, approve=folder)
            if i==0:
                self.assertEqual([t.filename for t in res],["site-02-overview.png"])
            if i<3:
                self.assertFalse(list((self.root/("ok"+str(i))).glob("phases-day-*")))
                self.assertFalse((self.root/("ok"+str(i))/"site-compare.local.html").exists())
        self.assertFalse(res)
        self.assertFalse(self.make("reload", schedule=schedule))
        page.goto((self.root/"reload"/"site-compare.local.html").as_uri())
        expect(page.locator("#steps button")).to_have_count(3)
        page.locator("#right").select_option("2")
        page.locator("#reverse").click()
        expect(page.locator("#front")).to_have_attribute("data-index", "2")
        page.locator("#range").fill("73")
        self.assertEqual(page.locator("#visual").evaluate("el=>el.style.getPropertyValue('--cut')"), "73%")
        page.locator("#reverse").click()
        page.locator("#steps button").last.click()
        expect(page.locator("#pins span")).to_have_count(4)
        page.locator("#split").click()
        expect(page.locator("#back")).to_have_attribute("data-index", "0")
        page.set_viewport_size({"width":390,"height":840})
        page.locator("#single").click()
        expect(page.locator("#rows>div")).to_have_count(4)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        page.set_viewport_size({"width":1200,"height":1140})
        for name, indexes in [("phases-day-003",[0,1,3]), ("site-02-inside-overlap",[2]),
                              ("site-02-inside-risks",[2])]:
            page.goto((self.root/"reload"/(name+".local.html")).as_uri())
            first = page.locator("input[type=file]").first
            first.set_input_files(photos[(indexes[0]+1)%4])
            expect(first).to_be_enabled()
            expect(page.locator("#status")).to_contain_text("不一致")
            expect(page.locator("#save")).to_be_disabled()
            expect(page.locator("#review")).to_be_hidden()
            for i,j in enumerate(indexes):
                field = page.locator("input[type=file]").nth(i)
                field.set_input_files(photos[j])
                expect(field).to_be_enabled()
            target = self.root/(name+".png")
            self.download("#save", target)
            with Image.open(target) as image:
                image.load()
                self.assertEqual(image.width, 2400)
            if len(indexes)==1:
                self.assertEqual(page.evaluate("points.filter(p=>p?.confirmed).length"),2)
        self.assertFalse(errors)

    def test_timeline_switches_periods_and_excludes_shutdowns(self):
        from playwright.sync_api import expect
        from site_schedule import Schedule
        s = Schedule(json.loads((ROOT/"examples/schedule-plan.json").read_text(encoding="utf-8")))
        s.write(self.root)
        self.page.goto((self.root/"timeline.local.html").as_uri())
        for k in ["W","E"]:
            self.page.locator(f'input[value="{k}"]').check()
        expect(self.page.locator("#result button")).to_have_count(2)
        self.page.locator("#result button").last.click()
        expect(self.page.locator("#day")).to_have_text("第13天")
        self.page.locator("#prev").click()
        expect(self.page.locator("#current")).to_contain_text("全场停工")
        expect(self.page.locator("#active")).to_be_empty()
        self.page.locator('input[value="F"]').check()
        expect(self.page.locator("#result")).to_contain_text("无共同作业日")
        self.page.set_viewport_size({"width":360,"height":640})
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"),360)

    def test_guide_unlocks_only_first_view(self):
        tasks = self.make("guide", guide=self.first)
        self.assertEqual([t.filename for t in tasks], ["site-01-overview.png"])
        self.assertEqual(tasks[0].references, ("site-guide.jpg",))
        self.assertEqual((self.root/"guide/site-guide.jpg").read_bytes(), self.first.read_bytes())
        self.make("first", guide=self.first, check=("site-01-overview", self.second))
        self.load("first", self.second)
        self.page.locator("#siteNote").fill("旧墙与门区分列道路两侧")
        self.page.locator("#siteCheck").select_option("match")
        self.place(.22)
        self.place(.67)
        self.download("#record", self.root/"first/points.local.json")
        self.make("approved", approve=self.root/"first")
        self.make("again")
        self.assertEqual((self.root/"again/site-guide.jpg").read_bytes(), self.first.read_bytes())
        with self.assertRaisesRegex(ValueError, "定位图与首图依据不一致"):
            self.make("invalid", guide=self.second)

    def test_restore_exact_file_and_identical_annotations(self):
        from playwright.sync_api import expect
        self.approve_first()
        tasks = self.make("again")
        self.assertEqual(len(tasks), 2)
        original = self.root/"again/site-01-overview.jpg"
        self.assertEqual(original.read_bytes(), self.first.read_bytes())
        self.assertTrue(all(t.references == (original.name,) for t in tasks))
        sheet = (self.root/"again/image-prompts.md").read_text(encoding="utf-8")
        self.assertNotIn("内部", sheet)
        self.assertIn("墙脚邻便道", sheet)
        self.load("again", original, "site-01-overview")
        self.download("#save", self.root/"after.png")
        self.assertEqual((self.root/"first/before.png").read_bytes(), (self.root/"after.png").read_bytes())
        upload = self.page.locator("input[type=file]")
        upload.set_input_files(self.second)
        expect(self.page.locator("#status")).to_contain_text("不一致")
        expect(self.page.locator("#save")).to_be_disabled()
        self.spec["stages"][0]["route"] = "改从另一方向进入"
        with self.assertRaisesRegex(ValueError, "依据已变化"):
            self.make("changed")
        self.spec = sample()
        (self.library/original.name).write_bytes(self.second.read_bytes())
        with self.assertRaises(ValueError):
            self.make("swapped")
        self.assertFalse((self.root/"swapped").exists())

    def test_reject_duplicate_and_mismatch_then_verify_partial_view(self):
        from playwright.sync_api import expect
        self.approve_first()
        with self.assertRaisesRegex(ValueError, "相同图片"):
            self.make("dupe", check=("site-01-access", self.first))
        with self.assertRaises(ValueError):
            self.make("no-anchor", check=("site-01-access", self.second), hide=["gate=画外","wall=画外"])
        self.make("new", check=("site-01-access", self.second), hide=["gate=在机位背后"])
        self.load("new", self.second)
        page = self.page
        self.assertTrue(page.locator("#subject").inner_text().startswith("2 旧墙"))
        self.place(.73)
        expect(page.locator("#save")).to_be_disabled()
        page.locator("#siteNote").fill("相邻墙体和便道仍可见")
        page.locator("#siteCheck").select_option("reject")
        expect(page.locator("#record")).to_be_disabled()
        expect(page.locator("#status")).to_contain_text("退回")
        page.locator("#siteCheck").select_option("match")
        folder = self.root/"new"
        path = folder/"points.local.json"
        self.download("#record", path)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["id"], 2)
        for broken in ("wrong-camera", "reject", "outside", "unverified"):
            data = json.loads(json.dumps(saved))
            if broken == "wrong-camera":
                data["site"]["view"] = "site-01-work"
            elif broken == "reject":
                data["comparison"]["result"] = "reject"
            elif broken == "outside":
                data["items"][0]["pixel"]["x"] = 9999
            else:
                data["items"][0]["observation"] = "待核"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                self.make(broken, approve=folder)
        path.write_text(json.dumps(saved), encoding="utf-8")
        tasks = self.make("resume", approve=folder)
        self.assertEqual([t.filename for t in tasks], ["site-01-work.png"])
        self.load("resume", self.second, "site-01-access")
        expect(page.locator("#save")).to_be_enabled()
        self.spec["stages"].append(dict(self.spec["stages"][0], label="主体", show="主体施工"))
        self.assertEqual({t.filename for t in self.make("later")}, {"site-01-work.png","site-02-overview.png"})
