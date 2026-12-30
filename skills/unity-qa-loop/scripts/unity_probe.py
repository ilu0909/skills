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
import uuid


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
          'if($p.Name -eq "Unity.exe") { $p.CommandLine }')
    cmd = output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps])
    check(same_project(project, cmd), "Unity PID 与工程路径不符，请重新绑定")
    host = listener(output(["netstat", "-ano", "-p", "tcp"]), pid, port)
    check(host, "本机监听端口与 Unity PID 不符")
    return host


def framed_reply(stream, fmt):
    length = struct.calcsize(fmt)
    raw = stream.read(length)
    check(len(raw) == length, "连接未就绪")
    size, = struct.unpack(fmt, raw)
    check(0 < size <= 16*1024*1024, "响应尺寸异常")
    data = stream.read(size)
    check(len(data) == size, "响应不完整")
    return json.loads(data)


class Unity:
    def __init__(self, project, pid, port):
        self.project = Path(project).resolve()
        self.pid, self.port = pid, port

    def request(self, port, payload, fmt):
        host = guard(self.project, self.pid, port)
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

    def screenshot(self, path):
        path = Path(path).resolve()
        check(path.suffix.lower()==".png" and not path.exists() and self.project not in path.parents,
              "请为本轮证据选择工程外未使用的 PNG 文件名")
        path.parent.mkdir(parents=True, exist_ok=True)
        reply = self.bridge("shot", path=path.as_posix())
        with path.open("rb") as fp:
            check(fp.read(8) == b"\x89PNG\r\n\x1a\n" and path.stat().st_size == reply["bytes"],
                  "截图未写完")
        return dict(path=str(path), bytes=reply["bytes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status","scene","texts","shot"])
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--contains", default="")
    parser.add_argument("--out")
    a = parser.parse_args()
    u = Unity(a.project, a.pid, a.port)
    if a.action == "status":
        status = u.bridge()
        result = {k:status.get(k) for k in ("playing","paused","compiling","scene","frame","lua","port")}
    elif a.action == "scene":
        result = u.scene()
    elif a.action == "texts":
        result = u.texts(a.contains)
    elif a.action == "shot":
        check(a.out, "需要 --out")
        result = u.screenshot(a.out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
