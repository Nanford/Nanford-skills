# 安装与更新

## 一、WorkBuddy 首次安装

在「技能 → 添加技能 → 上传技能」选择正式版 ZIP，启用后新开对话。v1.1.1 起，首次导入后即可在对话里更新。其他支持本地技能的工具也可将完整的 `hefeishizu-bid/` 复制到各自的 `skills/` 目录。环境自检见 `stage-0-init.md` 第零节。检查和更新只用 Python 3.10 或更新版本的标准库，无需 Git、GitHub 账号或 GitHub CLI。

`<skill目录>` 指当前加载的 `SKILL.md` 所在目录，`<本 Skill 的父目录>` 是上一级 `skills` 目录。使用绝对路径，保留引号。Windows 找不到 `python` 时试 `py -3`，macOS、Linux 可用 `python3`。

## 二、发布来源和旧版迁移

正式版来自 [Nanford/Nanford-skills 的 skills/hefeishizu-bid 目录](https://github.com/Nanford/Nanford-skills/tree/main/skills/hefeishizu-bid)。ZIP 安装只比较 `main` 分支该目录 `SKILL.md` 头部的 `metadata.version`。版本号按数字逐段比较，其他技能的改动不触发提示。同版不重装，较低版本不回退。开发版与测试版不参与。

v1.1 及更早的普通 ZIP 没有更新脚本。首次迁移时，经用户同意把旧目录完整备份到 `skills` 以外，再导入一次新版正式 ZIP。已用 GitHub CLI 安装的按第五节操作。不要将两种安装方式叠在同一目录。

## 三、每个会话首次启用时

当前副本头部有 `github-repo` 字段时走第五节。其他副本在每个会话第一次启用技能时运行一次只读检查。只有用户主动要求重新检查时才在同一会话重查。

```powershell
python -X utf8 "<skill目录>/scripts/check_update.py"
```

- 退出码 0 表示无须更新，正常继续。
- 退出码 10 表示发现新版。报出实际版本号和第六节的影响。例如“已安装 v1.1.1，发现 v1.1.2。更新会备份当前技能，项目文件保持原样。正在编制的项目建议完成后再换版。回复‘更新’即可安装，暂时不更新可继续使用当前版。”
- 退出码 2、离线、运行受限或检查失败时继续使用当前版。用户主动查询时如实说明原因，不能把检查失败说成已是最新。
- 用户没有明确同意更新当前技能时，不下载归档、不改动安装目录、不打断施组任务。不能把“更新目录”“更新项目资料”等要求当作同意换版。

## 四、在对话中更新 ZIP 或手动安装的副本

用户针对提示回复“更新”或明确要求更新本技能后，从技能目录以外运行以下命令。将占位符替换为本次提示中的正式版本号，去掉前缀 v。

```powershell
python -X utf8 "<skill目录>/scripts/check_update.py" --update --expected-version "<已确认的版本号>"
```

脚本复查版本，从 GitHub 下载仓库归档，只解出本技能。技能名、版本、更新日志和必要文件核对通过后，保留 WorkBuddy 的 `_user_meta.json` 等顶层平台记录，把旧目录移到 `skills` 的上一层，再将新版放到原位置。只向 GitHub 请求公开文件，不上传项目资料。日常使用不传 `--source`、`--skill-dir` 或 `--backup-dir`。

- 成功后告知新旧版本与备份路径，请用户新开对话。不要继续在已加载旧规则的会话里调用新版脚本。依赖有变化时按 `stage-0-init.md` 自检。
- 线上版本已变化时重新提示，等待用户确认新版本。校验失败或文件被占用时说明原因，不强行覆盖。切换失败时脚本尝试恢复旧目录。若提示自动恢复失败，先保留提示中的备份，按第六节恢复。
- 平台要求授权联网或写入时遵守平台提示。无法联网或没有写入权限时，说明限制，保留当前版本。

## 五、GitHub CLI 安装与更新

可选的用户级安装命令：

```powershell
gh skill install Nanford/Nanford-skills skills/hefeishizu-bid --agent claude-code --scope user
gh skill install Nanford/Nanford-skills skills/hefeishizu-bid --agent codex --scope user
```

选当前工具对应的一行。GitHub CLI 安装的副本保留原有来源跟踪和版本固定设置。每个会话首次启用时只读检查：

```powershell
gh skill update hefeishizu-bid --dir "<本 Skill 的父目录>" --dry-run
```

更新前核对来源为 `Nanford/Nanford-skills` 的 `skills/hefeishizu-bid`，依第三节提示用户。已固定、来源不符时不换版。缺少来源记录、缺少命令或离线时不能据此报告已是最新。用户明确同意后，先把整个旧目录复制到 `skills` 之外留底，再运行：

```powershell
gh skill update hefeishizu-bid --dir "<本 Skill 的父目录>" --all
```

不要自动使用 `--force` 或解除固定。重读版本，报告实际结果。有旧文件需清理时，备份后经用户同意重新安装。详见 GitHub CLI [安装](https://cli.github.com/manual/gh_skill_install)和[更新](https://cli.github.com/manual/gh_skill_update)说明。

## 六、在编项目与恢复

换版只改当前技能，投标工作区和 `shizu-projects/` 保持原样。技能目录内自行改动的文件留在备份中。项目进行中建议完成后换版。中途换版先核对新版 `CHANGELOG.md`，如有确认记录、清单或排版变化，先告知影响，再由用户决定。

要恢复时，确认用户选择的备份和目标目录，把当前副本移到 `skills` 以外，再将完整备份移回原位置并新开对话。卸载前征得用户同意，只移除当前技能目录。
