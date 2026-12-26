# 游戏 UE、原型与动效使用说明

按评审目标制作或修改游戏界面、流程图、可点击原型和动效样片。改已有内容时，给出对应文件或版本和需要变化的部分即可。

## 搭配其他技能使用

界面用词见[用词说明](references/界面用词.md)，视频检查可搭配同级的 `video-understanding`。可以直接改稿，遇到需要查词、取帧或对照的步骤再选用对应工具。

## 在其他环境安装

1. 将整个 `game-ue-prototype` 文件夹复制到 Codex 的个人 Skill 目录。Windows 常用路径为 `%USERPROFILE%\.agents\skills\game-ue-prototype`。
2. 如果只想让某个项目使用，可放在项目的 `.agents/skills/game-ue-prototype/`。确认 `SKILL.md`、`references/` 和 `agents/` 在同一层。
3. 在 Codex 新会话输入 `$game-ue-prototype`。如未出现，检查文件夹层级，必要时重启 Codex。[Codex 本地 Skill 文档](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

## 准备材料

- 提供策划案或需求说明，标出系统、版本、入口和这次要评审的操作。已有交互稿可以一并提供。
- 要沿用游戏界面时，附上可使用的实机截图，说明每张图的页面与状态。关键画面缺失时，可先出标注草稿。
- 如有交付格式、画幅或目录要求，直接写在提示里。HTML 原型用本地浏览器预览。独立文件可按交付说明打开，依赖项目预览服务的版本按其启动说明访问。

## 第一次使用

> 用 $game-ue-prototype 根据附件的组队方案做一张截图式交互流程图。画出房间码输入、成功、失败和取消返回。只用我提供的实机截图，缺少的页面请标为待补。

> 用 $game-ue-prototype 把这份方案做成可点击 HTML 原型。沿用提供的界面素材，演示主流程和一个异常分支，交付 HTML 并说明已验证的路径。

只需要梳理规则时，也可指定 Mermaid 流程图。交付复用给评审或开发有格式要求时，可指定 PNG、SVG 或可编辑源文件。
