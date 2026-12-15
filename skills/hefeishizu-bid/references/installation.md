# 安装与更新

用户要安装、检查或更新本 Skill 时读；每个会话第一次启用时的更新检查也按本文。读者是 Agent。用户是投标人员，不一定熟悉命令行，向用户说明时用平白的话。

命令里的 `<本 Skill 的父目录>` 是包含 `hefeishizu-bid/` 的那个 skills 目录，从当前加载的 `SKILL.md` 所在位置往上一层确定。路径可能带空格，引号要留。

## 一、发布在哪里

正式版发布在 GitHub 仓库 `Nanford/Nanford-skills` 的 `skills/hefeishizu-bid` 目录，跟仓库的默认分支走：维护者把新版同步到这个目录并推上去，就是发了新版。测试版不在这里发，只随测试包发给测试人员。

## 二、安装

要用支持 `gh skill` 的 GitHub CLI。先跑 `gh skill --help`，能看到 `install`、`update` 就可以；提示要登录时请用户运行 `gh auth login`。`gh skill` 还是 GitHub 的预览功能，命令以后可能变，以 `gh skill <命令> --help` 的输出为准。

按用户在用的 Agent 选一行，两个都用的两行都跑：

```powershell
# Claude Code 用户级安装
gh skill install Nanford/Nanford-skills skills/hefeishizu-bid --agent claude-code --scope user

# Codex 用户级安装
gh skill install Nanford/Nanford-skills skills/hefeishizu-bid --agent codex --scope user
```

- 安装时 GitHub CLI 把来源仓库和这个目录的版本写进副本 `SKILL.md` 的头部，以后靠它检查更新。不要加 `--pin` 或 `@版本`，固定了版本的副本不参加更新。
- skills 目录里已经有 `hefeishizu-bid/` 的（手动复制的、测试包装的），先按第五节的做法把旧目录挪走，再安装。
- 装好后请用户新开一个对话，再按 `stage-0-init.md` 第零节跑环境自检。

## 三、每个会话的更新检查

处理施组任务时，每个会话第一次启用本 Skill，运行一次只读检查：

```powershell
gh skill update hefeishizu-bid --dir "<本 Skill 的父目录>" --dry-run
```

`--dir` 只查当前加载的这一份，免得查到另一个 Agent 里的同名副本。`--dry-run` 只报告，不改文件。

- **报告有更新**：告诉用户 hefeishizu-bid 有新版，可以回复“更新 hefeishizu-bid”，同时说清第六节对在编项目的影响。不自动更新。
- **已是最新**：不用告诉用户。
- **没装 gh、没有 `gh skill`、离线、输出说这份副本没有来源记录（`has no GitHub metadata`，这时后面那句“up to date”不算数）、或者别的失败**：继续用已加载的版本，最多一句话说明没查成，不反复重试，不为这个劝用户装 GitHub CLI。

同一个会话里不重复检查。

## 四、更新

只在用户明确要求时做。

1. 读当前副本 `SKILL.md` 头部的 `version:`，告诉用户已装的版本。确认这份副本的来源是 `Nanford/Nanford-skills`（看 `--dry-run` 的输出或 `SKILL.md` 头部 GitHub CLI 写下的来源），不是的不更新，告诉用户原因。
2. 按第六节问清有没有正在编的项目。
3. 用户同意后，先把整个 `hefeishizu-bid/` 复制一份到 skills 目录以外留底，例如 `%USERPROFILE%\hefeishizu-bid-备份-<日期>\`（macOS、Linux 用 `~/hefeishizu-bid-备份-<日期>/`）。更新会覆盖 Skill 里的文件，本地改过的会丢。留底不能放在 skills 目录里，它可能被当成第二个同名 Skill 加载。
4. 运行：

   ```powershell
   gh skill update hefeishizu-bid --dir "<本 Skill 的父目录>" --all
   ```

   `--all` 免去终端里的确认提问，只更新 `--dir` 里的副本。不要加 `--force`，除非用户要求把本地改过的文件恢复成发布版。
5. 读更新后 `SKILL.md` 的 `version:`，告诉用户从哪一版换到了哪一版，请用户新开对话载入新版。新版要的 Python 包有变化时，按 `stage-0-init.md` 第零节再跑一次环境自检。

更新只覆盖发布版里有的文件，本地多出来的文件会留下【推断】。新版的 `CHANGELOG.md` 写了删掉某些文件的，改用第五节的做法：旧目录整个挪走，再按第二节重新安装。

## 五、手动复制或测试包装的副本

这样装的副本没有来源记录，第三节的检查会跳过它，第四节的更新也用不上。要改成能检查更新的安装：

1. 征得用户同意后，把旧的 `hefeishizu-bid/` 整个挪到 skills 目录以外，例如 `%USERPROFILE%\hefeishizu-bid-备份-<日期>\`。不要在 skills 目录里改个名字留着。
2. 按第二节安装。

测试人员手里的测试版照测试包里的说明换版本，不从 GitHub 装正式版覆盖它，除非用户要求。

## 六、换版本对在编项目的影响

- 更新只换 Skill 目录，不碰投标工作区，也不碰 `shizu-projects/` 下的项目文件。
- 正在编的项目最好编完再换版本。要中途换的，先看新版 `CHANGELOG.md` 那一节：有的版本会让已确认的内容、已勾的提交前清单条目失效，要重新核对、确认后再往下做。
- 当前会话里已经加载的还是旧版，换完要新开对话。

## 七、卸载

征得用户同意后，删除 `<本 Skill 的父目录>/hefeishizu-bid/`。投标项目在用户的工作区里，不受影响。

GitHub CLI 的说明：[安装](https://cli.github.com/manual/gh_skill_install)、[更新](https://cli.github.com/manual/gh_skill_update)。
