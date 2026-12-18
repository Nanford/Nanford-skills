# 图筑 · 施工组织设计配图

## 由当前 Agent 直接出图

可直接向 Agent 提出成图任务，例如“生成一张合成厂房的构件位置示意图，分别标出屋面钢梁、金属屋面板和矩形风管，交付 PNG”。

当前 Agent 负责调用自身的图片生成工具。ChatGPT / Codex 使用 Image Gen，WorkBuddy 使用会话内置的图片生成工具，豆包使用内置的即梦能力。其他平台按当前会话实际提供的工具执行。无需配置第三方生图接口或 API Key。

Agent 从 `image-prompts.md` 逐幅读取缩进的画面提示词，附上已核准的参考图，调用生图工具并检查返回的图片。阶段对照依次使用已核首图和上一阶段图，多视角体量使用轮廓及已核首图。真实工程的图签、项目来源与本地核对记录留在本机。工具不可用、调用失败或缺少授权时，交付已完成的部分并说明缺项。

以下命令用于本地准备素材和核图。单独执行 Python 命令只会生成输入文件，生图调用由运行技能的 Agent 发起。在技能目录用 PowerShell 和 Python 3.10+ 运行，复跑时将 `--out` 换成新目录。

## v0.11 · 同机位场布对比

按下节关联同一份进度计划。两期及以上的全部总览机位通过原图与落点核验后，备图目录自动生成 `site-compare.local.html`。打开即可切换阶段、左右拖动看变化，或查看单图标注。阶段数量、日期、标题和点位取自本标段的核准记录。缺期、裁幅比例不一致时先查看 `review.local.md`。

网页内嵌原始图片，可能含文件元数据。交付前另核脱敏、配色和图幅要求。拖动时应核对不动的地标，机位与构造的真实性仍须读图确认。

## v0.10 · 按进度选场布图，按真实图纸复核

给出进度文件即可查看逐日工作与停工窗口。要进一步判断哪些工序能画在同一张图上，按[阶段核查](references/site-standards.md#按进度选择场布表达)关联作业面与资源。

```powershell
python -B .\scripts\plan_site.py --schedule .\examples\schedule-plan.json --out .\outputs\时段核查
python -B .\scripts\plan_site.py --schedule .\examples\schedule-plan.json --spec .\examples\site-sequence.json --audit --out .\outputs\阶段核查
python -B .\scripts\prepare_images.py prepare .\examples\demo-outline.dxf --layer BUILDING --height-m 6.4 --height-source "合成算例" --check-span-m 14.8 9.6 --out .\outputs\轮廓校尺
```

打开 `timeline.local.html` 查看时段，结合 `review.local.md` 确认缺项。以上命令均不联网。投标资料留在本机。已核图像齐备时复用原图和落点组版。历史不带进度配置的场布流程继续可用。

外部图纸、公开样本和建筑材质按[素材来源与批量复测](references/visual-testing.md)分开管理。支持按文件指纹复测 DWG、DXF、PDF、材质和进度计划。示例和发布包均不携带第三方项目图纸。

## v0.9 · 按标段和方向制作场布图

向 Agent 指定项目和用途即可，例如“根据有效招标文件和总平面，核对两个门区当期能否通行。从入口沿路看卸料区，再从作业面反向看材料来向。只生成有依据的方向。”由 Agent 提取每幅图的来源和可见关系，用户无需填写配置。

使用[完整算例](examples/site-standards.json)和[分方向说明](references/site-standards.md#分方向选图与核验)。每阶段按需增加全场、进场、作业、边界、消防、管线机位。同一用途可有多幅，按机位编号独立核图。无北向可改用图面轴，缺精确坐标可按有依据的实物相对方向取景。

```powershell
python -B .\scripts\plan_site.py --spec .\examples\site-standards.json --audit --out .\outputs\机位核对01
```

读取 `review.local.md` 的机位段落，按本阶段实际来源复查。正式项目用新目录和本标段配置，先以 `--guide` 附已核定位图，再按下文核图、标注、入库。新机位名如 `site-01-access-west`。图中点位顺序与已知左右关系反向时，页面暂停导出，脚本拒绝入库。旧版全场补齐方向后另建参考库，既有局部图仍可原样复用。

## v0.8 · 施工场布图制作与核查

按[场布标准与操作说明](references/site-standards.md)核对总体与单位工程平面、临水临电、交通消防及阶段变化。下列命令仅读取[合成算例](examples/site-standards.json)，在新目录生成本地核对单和可打印的运输路线坐标核对图，不调用生图工具或修改参考库。

```powershell
python -B .\scripts\plan_site.py --spec .\examples\site-standards.json --audit --out .\outputs\场布核对01
```

全场配置须有 `scope` 和各期 `checks`。旧版全场配置先补资料，已核原图库保留，新版本另建库。局部复用保留 `local_only: true`。待核阶段不进入生图输入，数值仅筛查所填条件。确认核对单和底图后按下节核图。

## v0.7 · 场布图续图与标注

场布图按工程、分区和版本保留无字原图与标注。原图、机位或依据发生变化时，旧落点不能直接使用。新增机位需要实图对照。仅有备图清单时，先核实定位依据。使用 Python 3.10+，核图需 Pillow 和支持本地文件指纹校验的浏览器。

1. 依照[场布原图与标注](references/field-guide.md#场布原图与标注)填写项目配置。配置、参考库和每轮输出目录分开保存。
2. 已有无字首图时直接核图。没有首图时，用 `--guide` 附上核准的定位参考图，由当前 Agent 生成首图。下面的命令分别演示核图、入库和再次选图。

```powershell
python -B .\scripts\plan_site.py --spec .\outputs\工点\场布.json --check site-01-overview .\outputs\工点\首图.jpg --out .\outputs\工点\核图01
python -B .\scripts\plan_site.py --spec .\outputs\工点\场布.json --approve .\outputs\工点\核图01 --out .\outputs\工点\续图02
python -B .\scripts\plan_site.py --spec .\outputs\工点\场布.json --out .\outputs\工点\复用03
```

核图和入库之间，在 `board.local.html` 载入本次无字图，核验每个圈心与图注，保存 `points.local.json` 到核图目录。复用时在机位同名的 `.local.html` 载入随附原图，核对版面后导出 PNG。命令只处理本地资料与标注，不代替当前 Agent 的图片工具。

## 从工程目录选图

```powershell
python -B .\scripts\project_survey.py "D:\工程\本标段" --out .\outputs\project
python -B .\scripts\project_survey.py ".\历史招标文件" --corpus --out .\outputs\history
```

单工程默认按当前目录整体检索。批量模式把每个一级子目录视为独立工程，跳过回归副本、历史成稿工作区及常见缓存。一个工程含多个专业时，可在单工程命令中加 `--profile garage` 等参数限定选题。可选值见[分专业配图与错例](references/field-guide.md)。

- `plan.local.md` 提供选题、优先核读文件、条款位置和资料缺口。
- `survey.local.json` 保留工程根目录、相对路径、合册目录条目、筛选依据和原文片段。按 `plans` 查图，按 `clues` 查页码或正文段、表行。路径与数量均按文件记录，图幅、版次和实际适用范围需核原件。
- PDF 核读需要 PyMuPDF，DOCX 正文检索需要 python-docx。缺少时可执行 `python -m pip install pymupdf python-docx`。旧版 DOC、表格和压缩包只登记路径。扫描件、特殊字体及非标准目录需看原页。目录检索针对分村、已替换或合册等 PDF 的前四页，识别分行排列的图号和图名。

## 按施组正文编排多视角

用户直接给出施工组织设计、章节或要展示的部位。由Agent读正文和图纸，按一个单体一份配置、一条记录一个施工关系整理。没有完整正文时只用用户指定的问题或明确标明的示例。脚本根据已核可见性、段落用词和图纸依据选择视角，不能自行识别被挡住的构件。

```powershell
python -B .\scripts\plan_views.py --demo --out .\outputs\views-demo
python -B .\scripts\plan_views.py --spec "D:\工程\单体配图.local.json" --out .\outputs\first-plan
python -B .\scripts\plan_views.py --spec "D:\工程\单体配图.local.json" --primary "D:\工程\已核无字主图.jpg" --guide "3=D:\工程\屋面脱敏参考.png" --out .\outputs\checked-plan
```

用[多视角示例](examples/views.json)替换全部示例内容。主图沿用建筑配置，改为 `mode: views`。把不随观察方向变化的主体、屋面和环境分别放入 `base`、`roof`、`setting`。主立面及其机位单独写入 `facade`、`camera`，不复制到背面。地下结构另按施工阶段或专业分组。每条 `items` 写 `section`、`text`、`label`、`source`，分别为章节、段落、图中短标题和本地依据。只把核准的画面信息写入 `show`。原始段落、项目名、图号和来源不传给生图工具。

| visibility | 用途 | 需补充的字段 |
|---|---|---|
| clear | 主图已讲清，跨章节引用 | 可写明首图可见关系 show |
| small | 主图可见，按原图裁切 | show、target，选填 zone、note |
| blocked | 其他方向或独立近景 | show、view_basis。按段落判断角度，也可用 angle 明确指定 |
| internal | 有大样的内部构造 | show、detail_basis。明确层次与剖切范围 |
| sequence | 施工阶段对照 | site 写机位与场地，stages 按计划填写至少两个 label、show |
| auto / unknown | 自动初判或等待核实 | 未填时按文本初判。仅凭章名不决定出图，缺证据或不清楚时留待核 |

`angle` 可用 front、oblique、roof、rear、side、under、inside、overhead、foundation、utilities、near、cut。用 front 表示同面正视，oblique 表示同面斜视。相同方向、可见面和 `area` 的说明共用机位。不同区域或不同距离应分开指定 area。近景、剖切、基础、管线、室内和仰视默认按部位名区分。正式任务无首图时只发出首图及独立阶段组的提示词。传入 `--primary` 后才发出续图提示词。主图与 `--guide` 仅接收已核准的JPEG或PNG，需要Pillow。方向参照序号按原始 items 从1起算，多个段落合并后会一起附给对应镜头。切勿使用带图签、印章和身份信息的原件。

输出 `review.local.md` 逐段列出选图依据、复用关系及待核项；`views.local.json` 保存文件对应关系及已传入参考图的指纹。使用 `image-prompts.md` 逐幅调用内置生图工具，参考图真实格式与建议名不同时使用实际文件。主图未确认前不要生成续图。不同机位对照、主图放大与阶段对照使用各自的本地HTML页面。阶段对照仅引用本组首阶段和上一阶段。终稿分章节使用单图或核准组图，不把图数加到固定值。

### 成套提示词的写法

同组的首图、补图和返修共用[示例中的配置](examples/views.json)。用 `series.shape` 说明形状和尺度，`connections` 说明接地、支承和交接，`materials` 说明材质和纹理，`light` 和 `style` 固定时段、光源方向与摄影风格。`anchors` 逐项定义现场参照和所在位置，`exclude` 只写全组都不该出现的对象。示例值须换成当前单体的已核内容，不补造缺失的工程事实。

每个机位用 `visible`、`hidden` 引用固定参照，在 `show` 中写本图需要讲清的关系。首图只需生成一次。补图首个图像输入必须是同一份已核无字原图。近景、剖切与换机位的允许变化分别控制。阶段组用 `site` 和独立的 `stage_series`，保持场地和相机不动。脚本检查字段覆盖、参照冲突及部分明确的重设指令。自然语言歧义、图纸依据和实际画面还须由Agent复核。

构件总数与可见数分开记录。例如双坡屋顶可填 `series.counts` 为 `{"坡面":2}`，入口视角的 `visible_counts` 为 `{"坡面":1}`。只有越过屋脊能看清远坡时才填2。0表示被遮挡或在画面外。图纸没有确定数量就省略该项，不按估计值强制排布。施工阶段只给各阶段都固定存在的参照填总数。

### 房建整面外观的附加核对

`primary_faces` 依次列主墙与可见端墙。每个 `facades` 条目包含 `label`、`source`、`anchors` 和分层的 `openings`。从室外正对该墙，以整面宽为1，按从左到右列 `[类型, 中心占比, 宽度占比]`，如 `["窗甲",0.2,0.1]`。类型以“门”或“窗”开头，在 `opening_types` 说明分格和外观。实墙写空数组。同层多个门洞在 `access` 下按层依次填写用途。后视和侧视用 `faces` 明确对应墙面，正视只列主墙。近景与节点不强制展开整墙。

运行含 `--primary` 的整面外观计划后，填写输出目录中的 `observations.local.json`。保留任务键，`file` 改为图片相对记录所在目录的路径或绝对路径，`sha256` 填文件实际指纹。逐面手工量取 `wall` 为左墙角横坐标、右墙角横坐标、左端墙高、右端墙高，单位为原图像素。两端量同一对标高。实见 `openings` 按层填 `[类型, 左边缘横坐标, 右边缘横坐标]`。在 `checked` 记录实际看到的分格、支承、方向与相邻参照。用同一配置、首图和方向参考另加 `--observations` 复核到新目录。核对通过的外观对照页只接受相应图片。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath "D:\工程\补图.jpg"
python -B .\scripts\plan_views.py --spec "D:\工程\单体配图.local.json" --primary "D:\工程\已核无字主图.jpg" --guide "3=D:\工程\屋面脱敏参考.png" --observations .\outputs\checked-plan\observations.local.json --out .\outputs\checked-export
```

只对竖线已校正、同一平面两端可辨的图片使用像高比校正。中心偏移超过墙宽的2.5%或较大宽度与较小宽度之比超过1.25时提示复核。两项仅用于筛查效果图漂移，不能作为施工公差。遮挡、折墙或强畸变不能据此判定，改用可核角度。不为通过核对改写实见数据。

## 建筑主图、放大特写和原位节点

要做拟真房屋配图时，先按楼栋查清单，核对同栋图纸，再用外观或原位结构配置。不要将轮廓体量研究用作建筑主图。可直接要求“按本栋图纸和清单做完整建筑效果图，右侧放大檐口、窗框、入口，再单独导出入口局部”。

```powershell
python -B .\scripts\project_survey.py "D:\工程" --building "村民活动中心" --out .\outputs\building
python -B .\scripts\prepare_board.py --spec .\examples\architecture.json --out .\outputs\example-building
python -B .\scripts\prepare_images.py scene --profile housing --view detail --subject "檐口近景" --show "瓦口伸向檐沟，保留坡面和外墙转角" --source "合成示例节点" --out .\outputs\example-eave
```

`--building` 按同名土建清单查找项目名称与特征，兼容常见的1号楼和1#楼。XLS 使用 xlrd，XLSX 使用 openpyxl。缺依赖、同名多版、表头不匹配或表内单体不一致时查原表。单体检索不改变工程图纸索引范围。未指定单体时只登记表格路径。

从 [建筑示例](examples/architecture.json) 复制一份配置。工程依据只放在 `object`、`basis`、`items[].source`，分别填写单体名、整体依据、部位依据。主图只传脱敏后的 `base`、`setting`、`roof`、`facade` 和部位的 `zone`、`show`。各部位默认继承单体，单列 `object` 时必须相同。构件名、引线目标、说明与题注不传给生图工具。

| 视图 view | 用途与必要信息 |
|---|---|
| exterior | 完整建筑外观。用 base 描述比例和机位，roof 描述屋面，facade 描述围护与开口，setting 描述地面和光线 |
| frame | 原位结构。填写 base、roof、setting，核对梁柱接合，不填 facade |
| detail / context | 单处节点或原位构件。填写 base 和 setting，另用 show 写明相邻界面 |
| exploded | 仅在明确要求拆解时使用，填写 base、setting，指定移动部件及连接位置 |

以上均用 `mode: parts`。可选 `caption` 为图题，`assumptions` 写要随图保留的意向范围，`items[].note` 为局部短句。新增视图默认1至3处用 `layout: focus`，4至6处用 `labels`。既有配置沿用原版。排版页载入无字主图，点选目标，调整倍率，核实放大图后填写观察记录并确认。局部取自原始底图，裁框靠边自动内移。切换版式或调倍率后重新确认，分别导出整图、当前局部与落点记录。低清或不可见构造须另做近景。

用 `font` 指定图内中文字体，可选“宋体”或“微软雅黑”。核对本机实际字体，桌面缺字库时浏览器可能替换字体。像素字号随插图尺寸改变，不能视作Word字号承诺。暗标若要求固定字号，将正式标题、图注放在正文中排版，另查标识、配色和页数。

## 核读一份图纸

```powershell
python -B .\scripts\read_drawing.py "D:\工程\排水大样.dwg" --keyword "沟槽" --out .\outputs\trench
python -B .\scripts\read_drawing.py "D:\工程\分村图册.pdf" --page 2 --out .\outputs\index
python -B .\scripts\read_drawing.py "D:\工程\分村图册.pdf" --keyword "泵站" --out .\outputs\find-pump
python -B .\scripts\read_drawing.py "D:\工程\改造平面.pdf" --page 1 --clip 0.05 0.08 0.85 0.88 --gray --out .\outputs\zone
```

**DWG / DXF**　DWG 使用本机 ODA File Converter 转换单份临时副本，默认搜索 Windows 的 `Program Files\ODA`，其他位置用 `--oda` 指定可信程序完整路径。没有转换器时，用本地 CAD 另存 ASCII DXF。DWG 输出中保留 `drawing.dxf`，DXF 输入直接读取原件。模型空间及布局文字分列，`--keyword` 仅筛选文字。省略时索引全部可读文字。外参、嵌套块与代理对象需回 CAD 核对。

**PDF**　用 `--keyword` 按工点名检索全册文字，查 `matches` 中的物理页、目录提示及候选图号，空文字页另列。用 `--page` 查看对应整页，再按阅读器显示方向裁取。物理页从 1 开始。裁框依次为左、上、右、下相对整页的比例，原点在左上角。`--gray` 输出灰度核图样张 `page.local.png`。裁框并不自动清除图内印章和身份信息。

两种输入均写出 `drawing.local.json`，记录原件 SHA-256、文字线索和候选范围或页码、旋转、裁框。坐标边界用图纸原单位，纸空间插入点不能套用到模型空间。

## 三维组图和离线排版

```powershell
python -B .\scripts\prepare_board.py --demo phases --out .\outputs\stages
python -B .\scripts\prepare_board.py --demo parts --out .\outputs\parts
python -B .\scripts\prepare_board.py --demo risks --out .\outputs\risks
python -B .\scripts\prepare_board.py --demo overlap --monochrome --out .\outputs\parallel
python -B .\scripts\prepare_board.py --spec "D:\工程\已核配图.json" --out .\outputs\project-board
```

从 [合成示例](examples/boards.json) 选一个模式的对象，单独另存为 JSON。实际项目替换全部示例内容。每版最多 6 项，阶段对照和穿插施工至少 2 项。只有一处可辨时可单独标注。

| 字段 | 内容 |
|---|---|
| `mode` | `parts` 构件位置，`phases` 阶段对照，`risks` 危大部位，`overlap` 穿插施工 |
| `base` | 经核实的共同场地和机位，写入提示词 |
| `basis` | 总图及清单或计划依据，仅进本地核对单 |
| `window` | 穿插作业共同时间窗，仅进本地核对单 |
| `items` | 按编号列出短标题 `label`、部位 `zone`、画面状态 `show` 和本地依据 `source`。短标题不超过 16 字。`zone` 和 `show` 进入生图提示词，`source` 仅进核对单。 |
| `items[].target` | 引线所指的具体可见对象，例如“相邻两道檩条之间的钢梁腹板”。仅供本地核对。`parts` 必填，旧版 `risks` 和 `overlap` 配置可沿用原画面描述。 |

仅核对已有图片时，直接载入无字原图。阶段对照按计划逐幅载入 PNG 或 JPEG。其余模式共用一幅底图，缺少作业时间交集或移交依据时，只能说明可见部位，不能认定穿插施工。

1. 在 `review.local.md` 核对每个编号对应的出处、分区和目标。参见[构件标注示例](references/field-guide.md#构件标注示例)。
2. 在 `board.local.html` 选择编号并点击目标。放大区显示原始底图，十字中心对应成图的空心圈。记录实际所见和相邻参照后确认。目标被遮挡或落在空隙时重新定位或换用可辨认的局部图。
3. 逐点确认后导出 PNG，保存 `points.local.json`。记录以原图左上角为原点的像素坐标，仅用于追溯引线。移动标记或修改记录会撤销该项确认，更换底图清空所有落点。页面不自动识别构件，导出后还需逐条反查引线。

排版在浏览器本地完成，刷新前先保存。合成示例页的导出图始终带演示标记。

## 准备一幅施工工序示意

以下为合成示例。仅将可公开的画面描述交给 `--subject`、`--show` 和 `--exclude`。图号、版次、页码和答疑位置放在 `--source`。后三类参数可分别重复。

```powershell
python -B .\scripts\prepare_images.py scene --profile interior --subject "室内隔墙改造完成后" --show "新隔墙与保留墙在转角接合" --exclude "已拆墙体" --source "合成示例，装饰平面 A 版第 3 页" --monochrome --out .\outputs\scene-demo
```

输出 `scene.local.json`、`image-prompts.md` 和 `review.md`。本地依据与生图描述分开保存。场景默认 16:9，体量默认 3:2，两者都可用 `--aspect` 指定 16:9、3:2 或 4:3。`--monochrome` 要求黑白灰，不能保证生成结果合规。

## 仅作轮廓研究的单体多视角体量图

```powershell
python -B .\scripts\prepare_images.py demo --out .\outputs\outline-demo
python -B .\scripts\bid_visuals.py inspect "D:\工程\A-01.dxf"
python -B .\scripts\prepare_images.py prepare "D:\工程\A-01.dxf" --layer "建筑外轮廓" --handle "2F1" --height-m 9.6 --height-source "合成示例，A-03 剖面 B 版相对檐高 9.6m" --out .\outputs\massing
```

仅解析不超过 512 MB 的 ASCII DXF 模型空间单条闭合、直线、水平 LWPOLYLINE。多个候选用图层和句柄定位，缺少单位声明时经核实再加 `--unit mm` 等。确认高度的上下基准及来源，不能用图幅、默认单位或楼层数倒推。

核对 `geometry.local.json` 与 `outline-reference.png` 后，Agent 按 `image-prompts.md` 先生成鸟瞰图。依据 `review.md` 验证通过后，再生成低视角与侧轴测图。真实工程的轮廓与提示词须核实平台和输入范围授权。

## 本地验证

```powershell
python -B -m unittest discover -s tests -v
python -B .\scripts\bid_visuals.py demo --out .\outputs\volume-reference
```

交互测试使用本机 Playwright 和浏览器，Windows 使用 Edge，缺少运行环境时跳过。最后一条命令使用 CPU 生成合成模型的三视角核对预览，仅供检查几何。
