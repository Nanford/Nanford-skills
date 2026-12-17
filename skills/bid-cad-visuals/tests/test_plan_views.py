"""用合成段落验证正文分配、参考图和标注工具的边界。"""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from plan_views import choose, make_plan, prepare


class ViewPlan(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)/"plan"
        self.spec = json.loads((ROOT/"examples"/"views.json").read_text(encoding="utf-8"))
        self.rows = self.spec["items"]

    def test_whole_crop_change_cut_wait_and_stage(self):
        tasks, pages, rows = make_plan(self.spec)
        self.assertEqual([r["action"] for r in rows],
                         ["clear","small","blocked","blocked","internal","unknown","sequence"])
        self.assertEqual(len(tasks),6)
        self.assertEqual(rows[1]["images"],rows[0]["images"])
        self.assertIn("缺对应剖面",rows[5]["reason"])
        self.assertFalse(rows[5]["images"])
        self.assertEqual(len(pages),4)
        self.assertTrue(pages[rows[1]["board"]]["focus"])
        self.assertIn("剖切",pages[rows[4]["board"]]["labels"][1])
        for task in tasks[1:4]:
            self.assertEqual(task.references,("01-main.png",))
            self.assertIn("同一对象",task.prompt)
            self.assertNotIn(self.spec["facade"],task.prompt)
            self.assertNotIn(self.spec["camera"],task.prompt)
        self.assertEqual(tasks[4].references,())
        self.assertEqual(tasks[5].references,(tasks[4].filename,))
        self.assertNotIn(self.spec["roof"],tasks[4].prompt)

    def test_one_face_merged_and_different_component_preserved(self):
        a=self.rows[2]
        self.spec["items"]=[a,dict(a,show="另核檐口排水方向"),dict(a,area="独立附楼侧")]
        tasks,_,rows=make_plan(self.spec,"approved-main.jpg")
        self.assertEqual(len(tasks),2)
        self.assertEqual(rows[0]["images"],rows[1]["images"])
        self.assertNotEqual(rows[0]["images"],rows[2]["images"])
        self.assertEqual(tasks[0].references,("approved-main.jpg",))
        self.assertIn("另核檐口排水方向",tasks[0].prompt)
        self.assertIn(a["show"],tasks[0].prompt)

    def test_states_conservative_no_hallucinated_image(self):
        cases=[("屋面施工","roof"),("基础布置","foundation"),("外墙侧立面","side"),
               ("檐底仰视","under"),("室内透视","inside"),("室外管网走向","utilities"),
               ("屋顶鸟瞰","roof"),("场区鸟瞰","overhead")]
        for text,angle in cases:
            r=dict(self.rows[2],text=text,section="施工方法")
            self.assertEqual(choose(r)[:2],("blocked",angle))
        self.spec["items"]=[dict(self.rows[0],visibility="auto"),
                            dict(self.rows[2],view_basis=""),dict(self.rows[1],target=""),
                            dict(self.rows[4],detail_basis=""),dict(self.rows[6],stages=[])]
        tasks,pages,rows=make_plan(self.spec)
        self.assertFalse(tasks or pages)
        self.assertTrue(all(x["reason"] and x["action"]=="unknown" for x in rows))
        self.assertEqual(prepare(self.spec,self.out),[])
        self.assertNotIn("## ",(self.out/"image-prompts.md").read_text(encoding="utf-8"))

    def test_no_sensitive_text_or_unrelated_copy(self):
        self.spec.update(object="private-hall",basis="private-plan")
        self.rows[2].update(text="private-body 屋面",source="private-source",view_basis="private-sheet")
        tasks=prepare(self.spec,self.out,gray=True)
        prompt=(self.out/"image-prompts.md").read_text(encoding="utf-8")
        review=(self.out/"review.local.md").read_text(encoding="utf-8")
        self.assertIn("private-body",review)
        self.assertNotIn("private-",prompt)
        for page in self.out.glob("*.html"):
            self.assertNotIn("private-",page.read_text(encoding="utf-8"))
        self.assertTrue(all("黑白灰" in t.prompt for t in tasks))
        with self.assertRaises(FileExistsError):
            prepare(self.spec,self.out)

    def test_phase_sequence_is_independent(self):
        stage=dict(self.rows[-1],stages=[dict(label=f"阶段{n}",show=f"状态{n}") for n in range(1,8)])
        self.spec["items"]=[stage]
        del self.spec["roof"], self.spec["facade"]
        tasks,pages,rows=make_plan(self.spec)
        self.assertEqual([len(p["labels"]) for p in pages.values()],[6,2])
        self.assertEqual(tasks[-1].references,(tasks[0].filename,tasks[-2].filename))
        self.assertEqual(len(rows[0]["images"]),7)

    def test_guard_building_and_inappropriate_references(self):
        with self.assertRaises(ValueError):
            prepare(self.spec,self.out,guides=["1=unused.png"])
        self.rows[1]["object"]="另一栋"
        with self.assertRaisesRegex(ValueError,"楼栋"):
            prepare(self.spec,self.out)
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(find_spec("PIL"),"Pillow 未安装")
    def test_verified_primary_and_direction_reference(self):
        from PIL import Image
        folder=self.out.parent
        original=folder/"private-primary.jpg"
        guide=folder/"private-section.png"
        Image.new("RGB",(80,45),"white").save(original)
        Image.new("RGB",(80,45),"grey").save(guide)
        tasks=prepare(self.spec,self.out,primary=original,guides=[f"3={guide}"])
        self.assertEqual(tasks[0].references,("approved-main.jpg","guide-03.png"))
        self.assertEqual(tasks[1].references,("approved-main.jpg",))
        self.assertNotIn("private-",(self.out/"image-prompts.md").read_text(encoding="utf-8"))
        self.assertEqual((self.out/"approved-main.jpg").read_bytes(),original.read_bytes())
        self.assertEqual((self.out/"guide-03.png").read_bytes(),guide.read_bytes())
        self.assertNotIn("01-main.png",[t.filename for t in tasks])

    def test_rear_need_not_be_the_long_side_and_hidden_layers_need_details(self):
        rear = dict(self.rows[3],text="说明后门位置")
        detail = dict(self.rows[5],text="檐沟防水内部层次")
        self.assertEqual(choose(rear)[:2],("blocked","rear"))
        self.assertIn("大样",choose(detail)[2])
        self.spec["items"]=[rear,detail]
        tasks,_,_=make_plan(self.spec,"approved-main.jpg")
        self.assertEqual(len(tasks),1)
        self.assertNotIn("对侧长立面",tasks[0].prompt)
