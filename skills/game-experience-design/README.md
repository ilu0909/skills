# 游戏体验设计（UX · UE · UI）使用说明

按玩家目标评审体验，梳理交互路径，设计或修改界面、可点击原型和动效。可以只做其中一项。

用词示例见[界面与动效用词](references/界面用词.md)。[体验评审与示例](references/experience-review.md)可独立使用。需要时搭配 `finesse-term` 查词，或搭配 [apple-design-skill](https://github.com/dickwu/apple-design-skill)（`$apple-design`）核对平台细节。录屏检查可搭配 `video-understanding`。

## 安装

1. 将整个 `game-experience-design` 文件夹复制到 Codex 的个人技能目录，例如 `~/.codex/skills/game-experience-design/`。已有同名目录时先核对版本，避免重复安装。
2. 如果只想让某个项目使用，可放在项目的 `.agents/skills/game-experience-design/`。确认 `SKILL.md`、`references/` 和 `agents/` 在同一层。
3. 在 Codex 新会话输入 `$game-experience-design`。如未出现，检查文件夹层级，必要时重启 Codex。[Codex 本地 Skill 文档](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

## 准备材料

- 提供策划案或需求说明，标出系统、版本、入口和这次要评审的操作。已有交互稿可以一并提供。
- 要沿用游戏界面时，附上可使用的实机截图，说明每张图的页面与状态。关键画面缺失时，可先出标注草稿。
- 如有交付格式、画幅或目录要求，直接写在提示里。HTML 原型用本地浏览器预览。独立文件可按交付说明打开，依赖项目预览服务的版本按其启动说明访问。

## 第一次使用

> 用 $game-experience-design 根据附件的组队方案做一张截图式交互流程图。画出房间码输入、成功、失败和取消返回。只用我提供的实机截图，缺少的页面请标为待补。

> 用 $game-experience-design 把这份方案做成可点击 HTML 原型。沿用提供的界面素材，演示主流程和一个异常分支，交付 HTML 并说明已验证的路径。

只需要梳理规则时，也可指定 Mermaid 流程图。评审或开发对格式有要求时，可指定 PNG、SVG 或可编辑源文件。

## 体验评审示例

> 用 $game-experience-design 对照[新手引导与操作复验](references/onboarding.md)检查第一关。玩家知道目标吗？能判断何时、在哪儿、怎么操作吗？能看懂结果吗？失误后能自己修正吗？换个情境，撤掉教学提示后还能独立完成吗？请区分画面证据和有待试玩的判断。

> 用 $game-experience-design 检查这组兑换界面。先看玩家能否在确认前看清消耗，再看返回后选中项是否保留。只有截图时，标出需要操作原型才能确认的部分。

> 用 $game-experience-design 把「对方同意才弹一下」写成可以验收的动效说明，明确谁看到反馈、何时触发，以及重复通知如何处理。
