"""Windows Unity 本地验收。通过 PID、工程路径和监听端口绑定实例，不依赖窗口焦点。"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import time
import uuid
import zlib


def check(ok, message):
    if not ok:
        raise ValueError(message)


def output(args):
    return subprocess.check_output(args, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=10).decode("utf-8-sig", "replace")


def same_project(expected, line):
    hits = re.findall(r'(?:^|\s)-projectPath\s+(?:"([^"]+)"|(\S+))', line, re.IGNORECASE)
    if len(hits) != 1:
        return False
    actual = Path(hits[0][0] or hits[0][1])
    return actual.is_absolute() and actual.resolve() == Path(expected).resolve()


def listener(rows, pid, port):
    for line in rows.splitlines():
        parts = line.split()
        if (len(parts) == 5 and parts[0].upper() == "TCP" and
                parts[3] == "LISTENING" and parts[-1] == str(pid)):
            host, _, service = parts[1].rpartition(":")
            try:
                addr = ipaddress.ip_address(host.strip("[]"))
            except ValueError:
                continue
            if addr.is_loopback and service == str(port):
                return str(addr)
    return None


def guard(project, pid, port):
    check(os.name == "nt" and pid > 0 and 0 < port < 65536, "仅支持 Windows 本机 Unity 实例")
    ps = ("[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)\n"
          f'$p=Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}"\n'
          'if($p.Name -eq "Unity.exe") { $p.CreationDate.ToUniversalTime().Ticks; $p.CommandLine }')
    stamp, _, cmd = output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]).partition("\n")
    check(stamp.strip().isdigit(), "无法确认 Unity 启动时间")
    check(same_project(project, cmd), "Unity PID 与工程路径不符，请重新绑定")
    host = listener(output(["netstat", "-ano", "-p", "tcp"]), pid, port)
    check(host, "本机监听端口与 Unity PID 不符")
    return host, stamp.strip()


def framed_reply(stream, fmt):
    length = struct.calcsize(fmt)
    raw = stream.read(length)
    check(len(raw) == length, "连接未就绪")
    size, = struct.unpack(fmt, raw)
    check(0 < size <= 16*1024*1024, "响应尺寸异常")
    data = stream.read(size)
    check(len(data) == size, "响应不完整")
    return json.loads(data)


def png_size(path):
    # 仅检查本轮 PNG 的完整性与尺寸，不以此替代人工核对整帧和隐私。
    with path.open("rb") as fp:
        check(fp.read(8)==b"\x89PNG\r\n\x1a\n","截图文件类型异常")
        size=None
        data=False
        while True:
            head=fp.read(8)
            check(len(head)==8,"截图数据不完整")
            n,kind=struct.unpack(">I4s",head)
            check(n<=path.stat().st_size-fp.tell()-4,"截图尚未写完")
            crc=zlib.crc32(kind)
            if size is None:
                check(kind==b"IHDR" and n==13,"截图缺少尺寸")
                body=fp.read(n)
                size=struct.unpack(">II",body[:8])
                crc=zlib.crc32(body,crc)
            else:
                check(kind!=b"IHDR","截图头重复")
                if kind==b"IDAT" and n:
                    data=True
                left=n
                while left:
                    chunk=fp.read(min(left,1024*1024))
                    check(chunk,"截图数据不足")
                    left-=len(chunk)
                    crc=zlib.crc32(chunk,crc)
            check(fp.read(4)==struct.pack(">I",crc),"截图校验失败")
            if kind==b"IEND":
                check(data and n==0 and not fp.read(1),"截图末尾不完整")
                return size


def wait_frame(path, expected, timeout=8):
    end=time.monotonic()+timeout
    last=None
    while time.monotonic()<end:
        try:
            stat=path.stat()
            now=stat.st_size,stat.st_mtime_ns
            if last==now and stat.st_size:
                with path.open("rb") as fp:
                    fp.seek(max(0,stat.st_size-12))
                    finished=fp.read(8)==b"\x00\x00\x00\x00IEND"
                if finished:
                    check(png_size(path)==expected,"截图尺寸与游戏帧不符")
                    return stat.st_size
            last=now
        except (FileNotFoundError,PermissionError):
            last=None
        time.sleep(.08)
    raise ValueError("未收到稳定的完整帧，保留原文件，禁止重发业务操作")


class Unity:
    def __init__(self, project, pid, port):
        self.project = Path(project).resolve()
        self.pid, self.port = pid, port
        self.started = None

    def request(self, port, payload, fmt):
        host, started = guard(self.project, self.pid, port)
        check(self.started is None or self.started == started, "同 PID 的启动时间变化，请重新绑定")
        self.started = started
        data = json.dumps(payload, ensure_ascii=False).encode()
        with socket.create_connection((host, port), 4) as sock:
            sock.settimeout(20)
            with sock.makefile("rb") as fp:
                if fmt == ">Q":
                    check(b"FRAMING=1" in fp.readline(512), "Unity MCP 协议未匹配")
                sock.sendall(struct.pack(fmt, len(data))+data)
                return framed_reply(fp, fmt)

    def bridge(self, op="status", **args):
        ident = uuid.uuid4().hex
        msg = self.request(self.port, dict(id=ident, op=op, args=args), "<I")
        check(msg.get("ok") is True and msg.get("id") == ident, "AIBridge 未成功回复 "+op)
        return msg.get("data")

    def scene(self):
        found = set()
        for entry in (Path.home()/".unity-mcp").glob("unity-mcp-status-*.json"):
            try:
                x = json.loads(entry.read_text(encoding="utf-8-sig"))
                if Path(x["project_path"]).resolve() == self.project/"Assets":
                    found.add(int(x["unity_port"]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        check(len(found) == 1, "无法唯一定位项目对应的 Unity MCP")
        msg = self.request(found.pop(), {"type":"manage_scene", "params":{"action":"get_active"}}, ">Q")
        data = msg.get("result", msg).get("data", {})
        check("name" in data, "MCP 没有返回场景")
        return {key: data.get(key) for key in ("name", "isDirty", "isLoaded")}

    def texts(self, contains):
        data = self.bridge("ui", action="texts", limit=800)
        values = []
        for row in data["texts"]:
            if not row["active"] or contains.lower() not in row["path"].lower():
                continue
            if re.search("token|account|password|login|privatechat|账号|验证码|密码|私聊",
                         row["path"]+row["text"], re.I):
                continue
            values.append({"path":row["path"], "text":re.sub(r"\d{5,}", "***", row["text"][:100])})
        return {"matches":values[:50], "limit_reached":len(values)>50 or data["count"]>=800}

    def capture_frame(self, path):
        path=Path(path).resolve()
        check(path.suffix.lower()==".png" and not path.exists() and self.project not in path.parents
              and Path(__file__).resolve().parents[1] not in path.parents,"请在私有证据目录选用新的 PNG 文件名")
        path.parent.mkdir(parents=True,exist_ok=True)
        state=self.bridge()
        check(state.get("playing") and state.get("lua") and not state.get("compiling")
              and not state.get("paused"),"先等实例可操作")
        # 同实例同帧只申请一次。回执不明时不能补点，也不能再向窗口发截屏。
        code="""
local frame=UnityEngine.Time.frameCount
if _G.__unity_qa_frame==frame then return {state="duplicate"} end
local screen=UnityEngine.Screen
local result={state="requested",frame=frame,width=screen.width,height=screen.height}
_G.__unity_qa_frame=frame
UnityEngine.ScreenCapture.CaptureScreenshot(%s)
return result
""" % json.dumps(path.as_posix(),ensure_ascii=False)
        receipt=self.bridge("eval",code=code,depth=2,csInvoker=False)
        check(isinstance(receipt,dict) and receipt.get("state")=="requested" and
              type(receipt.get("frame")) is int,"未确认新截图帧，先核实本端回执")
        expected=receipt.get("width"),receipt.get("height")
        check(all(type(x) is int and x>0 for x in expected),"缺少游戏帧尺寸")
        size=wait_frame(path,expected)
        return dict(path=str(path),bytes=size,frame=receipt["frame"],size=expected,review_required=True)

    def screenshot(self, path):
        path = Path(path).resolve()
        check(path.suffix.lower()==".png" and not path.exists() and self.project not in path.parents,
              "请为本轮证据选择工程外未使用的 PNG 文件名")
        path.parent.mkdir(parents=True, exist_ok=True)
        retried = False
        try:
            reply = self.bridge("shot", path=path.as_posix())
        except ValueError as exc:
            # 截图纹理偶尔在帧尾之前不可用。只补拍，绝不重走上一业务步骤。
            if str(exc)!="AIBridge 未成功回复 shot" or path.exists():
                raise
            first = self.bridge()
            self.bridge("wait",frames=2)
            current = self.bridge()
            check(first.get("playing") and current.get("playing") and not current.get("paused")
                  and not current.get("compiling") and first.get("scene")==current.get("scene")
                  and 0<=first.get("frame",-1)<current.get("frame",-1) and not path.exists(),
                  "帧未推进、场景变化或已有证据，先核实现场，不重复业务操作")
            reply = self.bridge("shot",path=path.as_posix())
            retried = True
        with path.open("rb") as fp:
            check(fp.read(8) == b"\x89PNG\r\n\x1a\n" and path.stat().st_size == reply["bytes"],
                  "截图未写完")
        return dict(path=str(path), bytes=reply["bytes"], retried=retried)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status","scene","texts","shot"])
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--contains", default="")
    parser.add_argument("--out")
    parser.add_argument("--full-frame", action="store_true", help="通过支持 Lua 的测试桥获取原生游戏帧")
    a = parser.parse_args()
    u = Unity(a.project, a.pid, a.port)
    if a.action == "status":
        status = u.bridge()
        result = {k:status.get(k) for k in ("playing","paused","compiling","scene","frame","lua","port")}
        result["startedTicks"] = u.started
    elif a.action == "scene":
        result = u.scene()
    elif a.action == "texts":
        result = u.texts(a.contains)
    elif a.action == "shot":
        check(a.out, "需要 --out")
        result = u.capture_frame(a.out) if a.full_frame else u.screenshot(a.out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
