# ilu0909 的 Agent Skills

按任务选一个目录，先读 `SKILL.md`。需要脚本或参考资料时，再复制整个目录。

## 常用流程

- **验收新功能**　先走查界面和异常分支，再对录屏定位触发时刻，最后在目标构建复测。
- **核对版本差异**　先按行键找出差异、判断版本归属，确认范围后再逐表提交。
- **定位旧版本**　先核对进程和资源，再检查打包内容。只排查时无需重新部署。

## 技能目录

| 技能 | 适合处理的问题 |
| --- | --- |
| [游戏体验设计（UX · UE · UI）](skills/game-experience-design/SKILL.md) | 走查玩家体验，梳理交互与异常分支，设计界面、原型和动效 |
| [视频与动效核对](skills/video-understanding/SKILL.md) | 逐帧检查触发时刻、动作峰值、转场和循环衔接 |
| [配置跨分支审计](skills/config-sync-audit/SKILL.md) | 按工作表、行键和字段区分漏同步与版本规划差异，导出变更汇总 |
| [配置表 SVN 提交](skills/config-sheet-commit/SKILL.md) | 核对工作簿差异、锁和提交范围，按单文件回读修订记录 |
| [WorkBuddy 协作](skills/workbuddy-delegate/SKILL.md) | 分配批量核对和创作初稿，追踪会话，独立验收产物 |
| [CodeBuddy 协作](skills/codebuddy-delegate/SKILL.md) | 按开发任务选择模型，指定工作目录、可修改范围和验证方法 |
| [变更记录工具发布](skills/change-record-tool-release/SKILL.md) | 检查 pywebview 应用打包、资源一致性和更新后的启动状态 |
| [PyInstaller 打包诊断](skills/pyinstaller-exe-av-blocked/SKILL.md) | 排查产物缺失、误报和旧代码，核验自建包中的版本标记 |
| [Unity 功能验收与自动复测](skills/unity-qa-loop/SKILL.md) | 按钉钉分工表分配修复人员，跟踪提交和 Jenkins 测试构建，在 Unity 回归并回写 BUG 表 |

## 使用方法

下载或克隆仓库，将 `skills/` 下需要的整个子目录复制到客户端的技能目录。例如在 Codex 中使用 `~/.codex/skills/game-experience-design/SKILL.md`。保留子目录中的脚本和参考资料，已有同名技能时先比较差异。重新打开会话后点名调用。

> 用 $game-experience-design 根据这两张截图画出组队邀请流程，补充拒绝、超时和重复邀请的返回路径。缺失画面标为待补。

> 用 $config-sync-audit 只读比较两个版本的奖励表。按活动 ID 和档位联合定位，列出变化字段和判断版本归属的依据。

## 环境与授权

- 视频取帧示例使用 FFmpeg。设计工具和素材由使用者按需提供。
- 两个协作脚本使用 PowerShell 和对应 CLI。先核对本机登录状态、模型与工具权限，确认所选服务可以接收本次材料。
- 变更记录导出脚本使用 Python，生成 Excel 明细需要 openpyxl。复制 `sync-config.example.json` 为本地配置后填写自己的路径，也可直接传入输入和输出参数。
- SVN 提交流程依赖适配的工作副本和项目提供的范围检查脚本。先只读检查，写入、提交和部署均须获得对应授权。仓库不包含业务数据、账号配置、项目源码或发布程序。
