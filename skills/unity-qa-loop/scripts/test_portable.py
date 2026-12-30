"""只用临时目录和合成消息验证换机依赖，不需要启动编辑器。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import dual_probe
import virtual_smoke


class PortableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="双端 QA ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root/"pair.json"
        self.spec = {}
        for i,key in enumerate(dual_probe.SIDES):
            project = self.root/("客户端 "+key)
            (project/"Assets").mkdir(parents=True)
            (project/"ProjectSettings").mkdir()
            (project/"ProjectSettings"/"ProjectVersion.txt").write_text("test",encoding="utf-8")
            self.spec[key] = dict(project=project.name, pid=i+1, port=18000+i)

    def pair(self):
        self.config.write_text(json.dumps(self.spec),encoding="utf-8-sig")
        return dual_probe.pair(self.config)[1]

    def test_separate_projects(self):
        clients = self.pair()
        self.assertEqual(dual_probe.both(clients,lambda k,u:u.project.name),
                         {"A":"客户端 A","B":"客户端 B"})

    def test_same_endpoint(self):
        for field in ("project","pid","port"):
            with self.subTest(field=field):
                original = self.spec["B"][field]
                self.spec["B"][field] = self.spec["A"][field]
                with self.assertRaises(ValueError):
                    self.pair()
                self.spec["B"][field] = original

    def test_unconfigured(self):
        self.spec["B"]["port"] = 0
        with self.assertRaises(ValueError):
            self.pair()

    def test_blocked_peer(self):
        clients = self.pair()
        for key, u in clients.items():
            u.bridge = Mock(return_value=dict(playing=True,paused=key=="B",compiling=False))
        with self.assertRaisesRegex(ValueError,"B "):
            dual_probe.both(clients,dual_probe.status)

    def test_real_lua_engines(self):
        result = virtual_smoke.verify(19,15)
        self.assertEqual(result["checks"],30)
        self.assertEqual(result["versions"],["Lua 5.1","Lua 5.4"])


if __name__ == "__main__":
    unittest.main()
