---
name: video-understanding
description: 查看游戏录屏、动效样片或用户给定的视频，分析动作、声音、转场时序，比较版本或复核成片。按素材位置选择本地解码或视频连接器。仅做已指定参数的转码、改名或剪切时可以直接操作。
---

# 视频与动效核对

先找用户点名的版本。已有对应的分层源稿时，核对它与成片的关系后直接迭代。只需复查一个问题时，复用已验证的来源和时间点。

## 依素材选工具

- 本地路径、工作区视频或指定离线处理的素材，可以直接使用能读取该文件的本地工具。优先就地查看，保留原片。读取本地视频无需先上传、建立远程引用或重复转码。
- 上传的附件优先使用当前视频连接器返回的引用。若宿主提供 `video_view` 且支持附件指针，可将原指针传给 `source_ref`。分页时保留原参数，使用返回的游标。
- 网络链接通过获准访问的来源解析。网址、文件名不能代替连接器返回的引用。连接器读取本地路径可能上传文件，按用户授权和素材范围选择。
- 某条路径不可用时，改用可读的附件、本地文件或已核实的等价副本。影响结论的证据仍缺失时，交代能确认的部分和具体缺口。

## 按问题取样

时间点明确时直接看附近。找切点可先粗看，再加密关键帧。评审动效可对照事件前、触发瞬间、动作峰值和收稳后的全画幅，细节再看原尺寸局部。核对音画同步时，区分没有音轨、未听取声音和已核实的音频事件。

只分享视频时简述内容。改动效时直接做成片，按需要附关键时间点或交互入口。一次性转场只核对实际衔接处，需要循环的区段才检查首尾。交付前按任务检查成片本身。

## 比较两版录屏

先找两段里同一个可见事件作为起点，分别记下时间戳。比较操作到首次反馈、动作峰值和收尾的相对耗时。帧率不同或可变时用显示时间戳，避免直接比较帧号。

例如旧版点击在 1.20 秒、反馈在 1.40 秒，新版分别在 2.10 和 2.22 秒。两版等待时间为 200 毫秒和 120 毫秒，新版少等 80 毫秒。看不到点击时，只报告画面变化的先后。

## Windows 本地取帧示例

脚本含中文路径时优先在同一 PowerShell 版本中写入和执行。若用 PowerShell 7 写入后交给 Windows PowerShell 5.1 执行，保存 `.ps1` 时用 `-Encoding utf8BOM`。出现路径乱码时先用目标解释器回读脚本并用 `Test-Path -LiteralPath` 核对，避免误判源片丢失。

已有 FFmpeg 可直接用。未加入 PATH 时，下例从已安装的 `imageio_ffmpeg` 取得可执行文件。将 `$source` 和 `$frame` 换成源路径与空闲输出路径。

```powershell
$ff = (Get-Command ffmpeg -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $ff) {
    $ff = python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())"
    if ($LASTEXITCODE -ne 0 -or -not $ff) { throw '未找到 FFmpeg' }
}
& $ff -v error -ss 1.8 -i $source -frames:v 1 -n $frame
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $frame -PathType Leaf)) { throw '未取得新帧，请检查时间点和输出路径' }
```

精确比较以实际帧率或帧时间戳为准。检查解码灰度帧时，`imageio_ffmpeg.read_frames` 可配合 `pix_fmt='gray', bits_per_pixel=8`。

用 FFmpeg 逐帧核对视频时，若提示 `Unrecognized option 'vsync'`，在输出参数处改用 `-fps_mode passthrough`。下面的命令只解码计数，读取末行的 `frame=`，可分别核对原片与样片有无额外补帧或丢帧。

```powershell
& $ff -v info -nostats -i $source -an -fps_mode passthrough -f null -
```
