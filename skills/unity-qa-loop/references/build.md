# 提交、打版和工程更新

## 监控启动与恢复

先确认使用开发测试流水线，Jenkins 的 `BranchExt` 精确对应 Git 分支和服号，`BuildAppExt` 为「不打包」。触发该任务仍然是一次真实打版。切换 job、需要安装包或只想查版本时先调整任务范围。不要把测试 job 误当生产发布。脚本只支持这套参数接口，其他项目先核实各自机制。

1. 确认三个 Git 路径各自的 origin 归属。不要用本机当前分支推断远端头。`svn info --show-item relative-url` 应与配置一致。读上次运行目录、进程、远端历史及当前 Jenkins 在途队列，确认有没有已经提交但未验收的版本。初次建基线记录当前远端，不追发之前的提交。首轮要补测已有版本，另按下方步骤找对应构建。
2. `--probe` 只查远端与 job。`--init` 只建本地新基线。`--watch` 默认只观察。仅在用户已要求自动打版、目标和截止时间都已确认后才加 `--auto-build`。一次性测试不要自行设一个夜间监控任务。
3. 使用 SKILL.md 的变量。下例 `$until` 取用户要求的截止时间，含时区，如 `2027-01-02T07:00:00+08:00` 这种格式。用实际日期。`$run` 用无空格或已正确引用的绝对路径。

```powershell
$watch = "$skill/scripts/watch_build.py"
$target = @('--profile',$qaProfile,'--run-dir',$run)
& $py -B -X utf8 $watch @target --probe
# 仅全新轮次运行下一行，失败先核实，续跑跳过。
& $py -B -X utf8 $watch @target --init
# 前台观察。要做其他测试时用可保留的后台命令会话。
& $py -B -X utf8 $watch @target --watch --until $until
```

自动打版时用下面这一种启动，和上面的前台监控二选一。后台启动不打开控制台，记录实际 PID、状态文件和 stderr。执行环境不支持跨回合驻留时保持会话运行，按用户要求安排唤醒并在结束时取消本轮新增的唤醒。

```powershell
$argsWatch = @('-B','-X','utf8',('"' + $watch + '"'),'--profile',('"' + $qaProfile + '"'),'--run-dir',('"' + $run + '"'),'--watch','--auto-build','--until',$until)
$worker = Start-Process -FilePath $py -ArgumentList $argsWatch -WindowStyle Hidden -PassThru -RedirectStandardError "$run/observer.err"
$worker.Id
Get-Content -LiteralPath "$run/builds.jsonl" -Tail 8 -Encoding UTF8
Get-Content -LiteralPath "$run/build-last-ok"
$state = Get-Content -LiteralPath "$run/build-state.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$state.history | Select-Object -Last 3
```

## 每次唤醒做什么

- 检查当前时间、进程、`build-last-ok`、`builds.jsonl` 和 `build-state.json`。默认 45 秒查一次提交。连续几轮心跳过旧时先查日志、网络和 PID，不能根据进程存在推断持续正常。独立记录最后一次 **实际用例** 和 BUG 回写时间。
- `seen` 仅表示已见。`git ls-remote origin refs/heads/<branch>` 比对三个远端，`git log 旧..新` 看中间所有提交。缺对象时脚本只在本轮目录建隔离裸库拉提交历史，不切开发者分支。历史被重写、深度不够或 SVN 版本回退时须核实断点。SVN 按目标分支 `last-changed-revision` 与 `log --xml` 判断，按配置过滤自动账号或消息前缀。混有人为改动时保留人工部分，别因最后一条是构建回写丢整批。
- `pending` 表示新提交待打。已排队或正在打版先等，同一批未发提交可合成一次。POST 前复查队列和远端，保存 `held` 再请求。按 [环境配置](../README.md) 核对权限。匿名会话携带 crumb，HTTPS API Token 模式绑定站点。POST `buildWithParameters?delay=0sec`，检查 HTTP 201 和队列 Location。只访问已确认的测试 job，不跟随跳转，不保存 cookie 或凭据。若环境需认证按现有授权入口登录，禁止绕过登录、权限或 CSRF。
- `ticket` 按 `queue/item/<ID>/api/json` 找 `executable.number`，再按构建号核对 queueId 和实际 parameters。队列过期用 job 的 builds 反查 queueId。`history` 中 `event=candidate` 表示该构建成功，仍须核实覆盖范围。`failed` 包括失败、取消和不稳定，记录原因，不更新为失败版，不自动连发。
- `held` 持续存在时停止重复 POST。可能是别人已打版、进程被打断或请求超时。先查任务参数、队列、构建时间、控制台和实际提交。核实已有构建能覆盖时绑定它，尚未分配编号就等。确认原请求未被受理或已有版确定不含本批，才显式恢复待发。如果有更新的构建，先以只观察模式续跑并核实最新编号。
- 需要停观察器时在 `$run` 写 `stop-build`，等该进程退出，不取消 Jenkins 上的任务。恢复时先把标记改名归档，再用原配置和原目录启动 `--watch`。核实 `held` 时，先停本轮观察器再运行 `& $py -B -X utf8 $watch @target --resolve-build $number`。正数绑定已复核的构建，0 只恢复待发，本命令不会 POST。再启动观察。发现 403、重复监控、跨机器并发或三次轮询错误，先查现场再恢复。
- 构建期间有后续提交时单独保留。用实际检出的提交核实覆盖关系，未包含的才再发。若本批各改动已被在途构建覆盖，用正数构建号绑定回执，脚本会把同一个构建的覆盖记录合并。若只覆盖部分，记录已覆盖的提交。核实没有其他在途任务后只为遗漏的改动补打一次。不能凭时间或 # 更大认定覆盖。

## 版本核对、更新和复测

1. 按 `history` 逐个处理尚未验收的成功候选。核构建详情的 job、参数、提交和目标服部署结果。按目标 SVN 分支 `svn log -v --xml` 查同构建号的打版记录、路径和产物。看 Git 祖先关系与改动文件。服务端纯代码提交可能没有客户端差异，仍查服务器部署证据。构建号、Git SHA、SVN 修订和服不是同一个编号。无可靠映射保留待复测。
2. 不打断对局。等结算、战绩、邮件等证据采集完成并离队，确认没有未保存编辑。先停止 Play，关本工程编辑器，检查 `svn status --xml`、本地改动、树冲突、切换路径及目标版本差异。不得覆盖个人编辑，不做 revert、reset 或清缓存来强行通过。经用户要求更新工程后用明确修订更新，PowerShell 每条外部命令检查 `$LASTEXITCODE`，失败不继续。示例中的 `$revision` 和 `$clientSHA` 必须来自已核实构建。

```powershell
$wc = $cfg.project
svn info --show-item relative-url $wc
svn status --xml $wc
svn diff --summarize -r "BASE:$revision" $wc
# 上述证据检查通过后再执行
svn update --non-interactive --accept postpone -r $revision $wc
if ($LASTEXITCODE -ne 0) { throw '更新未完成' }
svn status --xml $wc
svn info --show-item revision $wc
& $py -B -X utf8 "$skill/scripts/check_client.py" --profile $qaProfile --revision $revision --client $clientSHA --file $relativePath
```

3. 再查冲突和混合版本。对照变更列表重复传 `--file`，支持 `--repo` 指向已有完整对象的本地 Git 仓库。对比工具只做同路径文件核对，文本统一 CRLF，二进制原字节。另对照表导出、预加载清单、资源与实际客户端读到的配置。若改 C# 核对重编译结果，涉及战斗库核对实际加载 DLL 和版本，不能只看 JSON。
4. 双开时 B 可能是无 SVN 的独立副本。确认它是可更新的测试副本，在停机后只同步已验证变动及必要依赖并复核 SHA，不在副本做错误的 SVN update，不共用 Library、Temp、锁或日志。启动新进程，按 [Unity 操作](unity.md) 复核两端。不要把改表、代码合入、打版完成、工程更新、实机通过混为同一步。
5. 本轮在 `$run/run<构建号>/` 保留已核对来源、受影响编号、证据位置和回读结果。每次重入对照 `history` 与验收记录，成功未测项继续补验。若部署已经被下一版替代，核实新版包含修复，按实际运行版标注，旧版不补写通过。
