# 数字用户库

在 AI 对话里发 2–12 款产品或包装图，500 个数字画像会在本轮场景下各选一款。你会得到每款的票数、占比、优点、问题和改进建议，以及一份带图的 Excel 排名。每次发起新评选都从零票开始。

**[下载可直接安装的 digital-consumer-panel.zip](https://github.com/miaomiao636/digital-consumer-panel/releases/latest/download/digital-consumer-panel.zip)**。访问私有仓库需要先登录有权限的 GitHub 账号。已在飞书「产品开发部门工具」下载同名附件的同事可以直接安装。

## 安装

**Codex**　把 ZIP 拖入对话，说「请把压缩包里的数字用户库安装成我的个人 Skill」。装好后新开一个对话，输入 `$digital-consumer-panel` 就能选中。手动安装时，将含 `SKILL.md` 的整个 `digital-consumer-panel` 文件夹放入以下位置。

| 系统 | 个人技能目录 |
| --- | --- |
| macOS / Linux | `~/.agents/skills/` |
| Windows | `%USERPROFILE%\.agents\skills\` |

如果下载的是 GitHub 的 **Code → Download ZIP**，先解压外层源码包，再取里面的 `digital-consumer-panel` 文件夹。Codex 需要能读取图片文件并运行 Python 3.9 或更高版本，Windows 可使用 `py -3`。技能使用 Python 标准库和当前 AI 工具的模型，无需另配模型密钥。[Codex 技能说明](https://learn.chatgpt.com/docs/build-skills)

**Claude**　在支持自定义技能的账号中启用代码执行与文件创建，进入 **Customize → Skills → + → Create skill → Upload a skill**，选上面下载的安装 ZIP，启用后在新对话发图。[Claude 技能说明](https://support.claude.com/en/articles/12512180-use-skills-in-claude)

## 开始选款

把候选图片发到同一条对话，可直接写：

> 用数字用户库评选这几款包装。通勤时在手机上只能点开一款，看看 500 个画像怎么选。给我带图排名和每款最值得改的一点。

同一款的正反面只算一款。可把场景换成线下货架选购、送礼等，也可比较不同产品。模型看本次图片，依据每个画像的关注点逐人选择。满 500 张有效票后，输出一张「包装排名」表。票数用于比较此次场景下的模拟首选，真实顾客偏好需单独验证。
