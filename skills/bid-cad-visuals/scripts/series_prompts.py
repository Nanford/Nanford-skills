"""同一组图共用可见事实和画面风格。各机位仅描述本次任务与遮挡。"""
import re

from architecture import visual_text

FIELDS = {"shape":"轮廓与比例", "connections":"支承与连接", "materials":"材质与构造尺度",
          "light":"光照与天气", "style":"成像风格"}
CHANGES = {
    "camera": "相机移动，主体不动。只改变观察位置和由此产生的透视、遮挡与反射",
    "detail": "只靠近目标，保留母体和相邻界面，纹理与接缝随真实倍率放大",
    "cut": "只在指定范围剖开，按大样显示层次，切口之外保持原状",
    "stage": "固定机位、焦距、地块边界和背景，仅按计划改变当前阶段的施工状态",
    "first": "建立本组唯一无字基准画面，完整交代已核主体、空间层次与接地关系",
}
# 只处理明确的重设指令。普通描述和否定句仍交由 Agent 结合资料逐项判断。
RESET = re.compile(
    r"镜像(?:整栋|画面|建筑|主体|首图)|翻转(?:画面|主体|建筑)|(?:转动|旋转)(?:整栋|建筑|主体)|"
    r"(?:改成|改为|换成|替换为|重新设计|重做|更换|变成|调换|增加|新增|加装|删掉|移除|移动|改变)"
    r"(?:一[个座排扇樘层道组处]|所有|整体|新的|原有|原来的|另一种|同款|相邻|额外的|第二|几|的|[深浅红蓝灰黑白色]){0,4}"
    r"(?:建筑|主体|轮廓|楼层|层数|开间|梁柱|柱网|结构|墙|门|窗|屋顶|屋面|坡顶|檐口|"
    r"雨篷|坡道|台阶|管线|管道|基础|设备|支架|栏杆|铺装|道路|地坪|材质|材料|颜色|色调|背景|环境|风格|天气|季节|光源|光照|夜景|黄昏|白模|白底|玻璃幕墙)")
NEGATED = re.compile(r"(?:不|勿|无须|禁止|不得|严禁|不要|避免|不能|不应|切勿|无需|不可|别|不允许)(?:再|随意|擅自|自行|额外|直接|任意|主动|继续|进行|改成|改为|换成|变成|替换为)*$")
STAGE_RESET = re.compile(
    r"(?:移动|切换|改变|转动|旋转|更换|调整)(?:拍摄|相机|摄影)?(?:机位|镜头|焦距|视角|场地边界|光源|光照|天气|风格)|"
    r"(?:改成|改为|换成|切换到)(?:鸟瞰|俯视|仰视|近景|特写|夜景|黄昏|白模|手绘|插画)")


def fixed(spec):
    group = spec.get("series", {})
    if not isinstance(group, dict):
        raise ValueError("series 须为全组共用的描述")
    extra = set(group) - set(FIELDS) - {"anchors", "exclude", "counts"}
    if extra:
        raise ValueError("未知的共用属性 " + "、".join(sorted(extra)))
    anchors = group.get("anchors", {})
    counts = group.get("counts", {})
    exclude = group.get("exclude", [])
    if not isinstance(anchors, dict) or not isinstance(exclude, list):
        raise ValueError("anchors 用部位名与关系组成的对象，exclude 用列表")
    lines = [title+"为"+visual_text(group[k]) for k,title in FIELDS.items() if k in group]
    if not isinstance(counts, dict) or any(type(n) is not int or n < 1 for n in counts.values()):
        raise ValueError("counts 只记录已核实的构件总数，须为正整数")
    if counts:
        lines.append("实体总数为"+"、".join(f"{visual_text(k)}共{n}个" for k,n in counts.items())+
                     "。总数包括被遮挡及画面外的部分，严禁为凑数平移、复制或透视遮挡物")
    if anchors:
        lines.append("固定参照仅用于定位，画面外或被遮住的部分不强行展示")
        lines.extend(visual_text(k)+"位于"+visual_text(v) for k,v in anchors.items())
    if exclude:
        lines.append("全组排除"+"、".join(visual_text(s) for s in exclude))
        if (set(counts) | set(anchors)) & set(exclude):
            raise ValueError("同一对象不能同时作为固定参照和全组排除项")
    return "。".join(lines)


def common(spec, stage=False):
    """同状态的各幅图复用逐字相同的段落，避免每次重述主体。"""
    facts = [visual_text(spec["base"])]
    if not stage and spec.get("roof"):
        facts.append(visual_text(spec["roof"]))
    if spec.get("setting"):
        facts.append(visual_text(spec["setting"]))
    group = fixed(spec)
    if group:
        facts.append(group)
    geometry = "固定场地比例和轴网，当前阶段以外的变化不入画" if stage else "保持比例、轴网、构件数量与连接"
    return ("【全组固定】" + "。".join(facts) +
            "。按同一实体的三维位置理解左右与前后，不随屏幕方向调换。" + geometry + "。"
            "同一表面延续材质色调、纹理尺度与接缝走向。保持场地边界、季节、天气、世界坐标下的光向、"
            "曝光、白平衡与成像风格。只呈现当前阶段和视野内有依据的部分")


def shot(spec, rows, mode, camera="", *, keep=True):
    """单张只指定可见关系。拒绝跨镜头覆盖同一对象的共同事实。"""
    group = spec.get("series", {})
    fixed(spec)
    counts = group.get("counts", {})
    names_in_group = set(group.get("anchors", {})) | set(counts)
    in_frame = {}
    show, hidden, seen = [], [], []
    for row in rows:
        conflicts = set(row) & (set(FIELDS) | {"series", "base", "roof", "facade", "setting", "primary_faces",
                                            "facades", "opening_types", "anchors", "exclude", "counts"})
        if conflicts:
            raise ValueError("单幅不能重设全组属性 " + "、".join(sorted(conflicts)))
        for key, refs in (("visible", seen), ("hidden", hidden)):
            names = row.get(key, [])
            if not isinstance(names, list) or any(not isinstance(n, str) or n not in names_in_group for n in names):
                raise ValueError(f"{key} 仅可引用本组已核参照物")
            refs.extend(names)
        subset = row.get("visible_counts", {})
        if not isinstance(subset, dict):
            raise ValueError("visible_counts 须按构件名填写可见数")
        for name,n in subset.items():
            if name not in counts or type(n) is not int or not 0 <= n <= counts[name]:
                raise ValueError(f"{name} 可见数须在0与已核实体总数之间")
            if name in in_frame and in_frame[name] != n:
                raise ValueError(f"同一机位的{name}可见数冲突，请分开机位")
            in_frame[name] = n
            (seen if n else hidden).append(name)
        if row.get("show"):
            desc = visual_text(row["show"])
            if mode == "stage" and any(not NEGATED.search(desc[:m.start()]) for m in STAGE_RESET.finditer(desc)):
                raise ValueError("阶段对照只改变施工状态，不能改变机位、环境或风格")
            if keep and mode != "stage":
                for change in RESET.finditer(desc):
                    if not NEGATED.search(desc[:change.start()]):
                        raise ValueError("单幅描述要求改变固定对象，先回查资料或另分一组：" + change.group())
                for signatures in (("单层","两层","三层","四层"), ("双坡","四坡","平屋顶")):
                    known = spec["base"] if "单层" in signatures else spec.get("roof", "")
                    if any(x in known for x in signatures):
                        for value in signatures:
                            if value in known:
                                continue
                            pattern = value + (r"(?:建筑|楼房|住宅|厂房|楼体|房屋|主体)" if "单层" in signatures else r"(?:屋顶|屋面|顶)?")
                            if any(not NEGATED.search(desc[:m.start()]) for m in re.finditer(pattern, desc)):
                                raise ValueError("本图描述与共用层数或屋顶形式冲突，请核实 " + value)
            show.append(desc)
    if set(seen) & set(hidden):
        raise ValueError("同一机位要求同一参照既可见又不可见，请分开机位")
    if mode == "stage" and camera == "":
        camera = "沿用本组首幅的视线和裁切"
    parts = ["【本图允许变化】"+CHANGES[mode]]
    if camera:
        parts.append(visual_text(camera))
    if seen:
        parts.append("【必须可见】"+"、".join(dict.fromkeys(seen)))
    if any(in_frame.values()):
        parts.append("【本机位实际可见数】"+"、".join(f"{k}仅{n}个" for k,n in in_frame.items() if n)
                     +"，其余保持原位并自然遮挡或出画")
    if hidden:
        parts.append("【本机位不可见】"+"、".join(dict.fromkeys(hidden))+"，不平移补画，不用透明或镜像展示")
    if show:
        parts.append("【本图重点】"+"。".join(dict.fromkeys(show)))
    return "。".join(parts)


def continuity_checks():
    return [
        "第一张先核图纸与常识。对齐空间比例、支承落点、构件交接、高差、通行与材料尺度。",
        "逐一核实本机位应见与被遮挡的参照。不得挪动实体迁就构图，所有续图第一张参考均为同一组的核准首图。",
        "并排核对不变项，检查形体、构造、完工状态、色材、光向、环境、焦距观感与处理风格。只接受本图声明的变化。",
        "走样时附首图并指出具体差异重新生成。基准图改动后，重新检查所有引用它的画面、裁区与标注。",
    ]
