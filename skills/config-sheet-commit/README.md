# 配置表 SVN 提交使用说明

用于检查 DataSheets 变更，准备单表提交，回读提交记录。适合有项目工作副本和提交权限的配置负责人，也可以只做只读检查。

## 安装

1. 将整个 `config-sheet-commit` 文件夹复制到 Codex 的个人 Skill 目录。如设置了 `CODEX_HOME`，放到其下的 `skills` 目录。Windows 默认示例为 `%USERPROFILE%\.codex\skills\config-sheet-commit`。
2. 如果只想让某个项目使用，可放在项目的 `.agents/skills/config-sheet-commit/`。确认复制后的文件夹直接包含 `SKILL.md` 和 `agents/`。
3. 在 Codex 新会话输入 `$config-sheet-commit`。如未出现，检查文件夹层级，必要时重启 Codex。

## 本机准备

| 需要准备 | 用途 |
| --- | --- |
| 目标版本的 SVN 工作副本及本机可用的 `svn` | 查分支、文件状态和提交日志。要连接仓库时使用自己的账号权限。 |
| 目标配置表及其变更说明 | 确认本次涉及的文件、Sheet、ID 或字段。 |
| 项目要求的范围守卫和单文件提交入口 | 由所属项目提供。先找到守卫的检查模式和允许的提交流程。 |
| Windows 上的 Excel | 需要保存配置表时供项目批准的 COM 流程使用。只核对 SVN 状态时可直接用 SVN。 |

## 第一次使用

在目标项目的 Codex 会话中，把分支、工作副本和表的实际路径填入下面的例句。

> 用 $config-sheet-commit 做提交前检查。目标分支是 master，工作副本在 C:\example\master，目标表是 Data\DataSheets 下的实际表文件。检查本次文件、锁、冲突和提交范围，给出一条中文备注。先只做只读检查。

按项目规则确定提交人和范围。仅在指定 WorkBuddy 提交时使用[单表提交工具](references/workbuddy-svn.md)。收到修订号后，继续核对远端记录。

> 用 $config-sheet-commit 回读这个 revision，核对目标表路径、中文备注和锁状态。

出现分支不符、锁被占用、守卫缺失、同表有其他改动或提交入口会带上其他文件时，把检查结果交给配置负责人处理。
