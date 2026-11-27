#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ccsw 回归测试（无第三方依赖）。

运行:
    python3 -m unittest discover -s tests -v
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CCSW = ROOT / "ccsw"

CLAUDE_LIVE = {
    "model": "live-model",
    "effortLevel": "high",
    "permissions": {"allow": ["Bash"]},
    "statusLine": {"type": "command", "command": "x"},
    "env": {
        "http_proxy": "http://proxy:1",
        "API_TIMEOUT_MS": "600000",
        "ANTHROPIC_BASE_URL": "https://old.example",
        "ANTHROPIC_AUTH_TOKEN": "old-token",
        "ANTHROPIC_MODEL": "old-model",
        "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "262144",
        "AWS_REGION": "us-east-1",
    },
}

AGY_LIVE = {"model": "Orchestrator (Neon)", "statusLine": {"enabled": True}}


class CcswTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ccsw-test-"))
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".gemini" / "antigravity-cli").mkdir(parents=True)
        (self.home / ".gemini" / "config").mkdir(parents=True)
        self.claude_settings = self.home / ".claude" / "settings.json"
        self.claude_settings.write_text(json.dumps(CLAUDE_LIVE, indent=2))
        self.agy_settings = self.home / ".gemini" / "antigravity-cli" / "settings.json"
        self.agy_settings.write_text(json.dumps(AGY_LIVE, indent=2))
        self.stub_log = self.tmp / "agy.log"
        stub = self.tmp / "bin" / "agy"
        stub.parent.mkdir()
        stub.write_text(
            "#!/bin/sh\n"
            "{\n"
            "  echo \"ARGS:$*\"\n"
            "  echo \"KEY:${GEMINI_API_KEY-<unset>}\"\n"
            "  echo \"BASE:${GOOGLE_GEMINI_BASE_URL-<unset>}\"\n"
            "} >> \"$STUB_LOG\"\n"
        )
        stub.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("CCSW_", "GEMINI_", "GOOGLE_GEMINI_"))}
        self.env.update({
            "HOME": str(self.home),
            "PATH": f"{stub.parent}:{os.environ['PATH']}",
            "STUB_LOG": str(self.stub_log),
            "CCSW_TOMBSTONE_TTL": "2",
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def ccsw(self, *args, expect=0, extra_env=None):
        env = dict(self.env)
        env.update(extra_env or {})
        proc = subprocess.run([sys.executable, str(CCSW), *map(str, args)],
                              capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(proc.returncode, expect,
                         f"ccsw {' '.join(map(str, args))}\n"
                         f"stdout={proc.stdout}\nstderr={proc.stderr}")
        return proc

    def store(self):
        return json.loads((self.home / ".cc-switch" / "config.json").read_text())

    def live(self):
        return json.loads(self.claude_settings.read_text())

    def agy_live(self):
        return json.loads(self.agy_settings.read_text())

    def stub_lines(self):
        return self.stub_log.read_text().strip().splitlines()

    # -- Claude ----------------------------------------------------------
    def test_claude_switch_semantics(self):
        self.ccsw("init")
        self.ccsw("add", "--name", "A", "--id", "a",
                  "--base-url", "https://a.example", "--auth-token", "sk-a",
                  "--model", "m-a", "--env", "CLAUDE_CODE_DISABLE_ARTIFACT=1")
        self.ccsw("add", "--name", "B", "--id", "b",
                  "--base-url", "https://b.example", "--auth-token", "sk-b",
                  "--model", "m-b")

        self.ccsw("use", "a")
        live = self.live()
        env = live["env"]
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://a.example")
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "sk-a")
        self.assertEqual(env["ANTHROPIC_MODEL"], "m-a")
        self.assertEqual(env["CLAUDE_CODE_DISABLE_ARTIFACT"], "1")
        self.assertNotIn("model", live)                                  # floor 顶层被清
        self.assertNotIn("AWS_REGION", env)                              # 旧凭据被删
        self.assertEqual(env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], "")      # 墓碑
        self.assertEqual(env["http_proxy"], "http://proxy:1")            # 用户键保留
        self.assertEqual(env["API_TIMEOUT_MS"], "600000")
        self.assertEqual(live["permissions"], {"allow": ["Bash"]})
        self.assertEqual(live["effortLevel"], "high")

        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        self.assertNotIn("CLAUDE_CODE_MAX_CONTEXT_TOKENS", self.live()["env"])

        self.ccsw("use", "b")
        env = self.live()["env"]
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://b.example")
        self.assertEqual(env.get("CLAUDE_CODE_DISABLE_ARTIFACT"), "")    # A 的独有字段墓碑
        self.assertEqual(env["http_proxy"], "http://proxy:1")

        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        env = self.live()["env"]
        self.assertNotIn("CLAUDE_CODE_DISABLE_ARTIFACT", env)
        self.assertEqual(self.store()["claude"]["current"], "b")

        self.ccsw("use", "official")
        env = self.live()["env"]
        self.assertEqual(env.get("ANTHROPIC_BASE_URL"), "")              # 官方卡：路由键墓碑
        self.assertEqual(env.get("ANTHROPIC_MODEL"), "")
        self.assertEqual(env["http_proxy"], "http://proxy:1")
        self.assertEqual(self.live()["permissions"], {"allow": ["Bash"]})
        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        env = self.live()["env"]
        for key in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL"):
            self.assertNotIn(key, env)

        again = self.ccsw("use", "official")
        self.assertIn("变更: 无", again.stdout)                          # 幂等

        self.assertEqual(self.store()["version"], 2)
        backups = list((self.home / ".claude").glob("settings.json.ccsw-backup-*"))
        self.assertGreaterEqual(len(backups), 3)

    def test_claude_bad_json_is_never_overwritten(self):
        self.ccsw("init")
        self.ccsw("add", "--name", "A", "--id", "a", "--base-url", "https://a.example",
                  "--auth-token", "sk-a", "--model", "m-a")
        self.claude_settings.write_text("not json\n")
        proc = self.ccsw("use", "a", expect=1)
        self.assertIn("不是合法 JSON", proc.stderr)
        self.assertEqual(self.claude_settings.read_text(), "not json\n")

    def test_claude_unknown_provider(self):
        self.ccsw("init")
        proc = self.ccsw("use", "nope", expect=1)
        self.assertIn("找不到供应商", proc.stderr)

    # -- Antigravity -----------------------------------------------------
    def test_agy_official_and_key_cards(self):
        self.ccsw("agy", "init")
        store = self.store()
        self.assertEqual(store["agy"]["current"], "default")
        self.assertEqual(store["agy"]["providers"]["default"]["category"], "official")
        self.assertEqual(
            store["agy"]["providers"]["default"]["settingsConfig"]["config"]["model"]["name"],
            "Orchestrator (Neon)")
        original = self.agy_settings.read_bytes()

        self.ccsw("agy", "add", "--name", "Relay", "--id", "relay",
                  "--api-key", "sk-r", "--endpoint", "https://relay.example",
                  "--model", "Orchestrator (Neon)")
        self.ccsw("agy", "use", "relay")

        profile = self.home / ".cc-switch" / "agy" / "relay"
        prof_settings = json.loads((profile / "antigravity-cli" / "settings.json").read_text())
        self.assertEqual(prof_settings,
                         {"modelProvider": "gemini", "model": "Orchestrator (Neon)"})
        self.assertEqual(os.readlink(profile / "config"),
                         str(self.home / ".gemini" / "config"))
        self.assertEqual(self.agy_settings.read_bytes(), original)   # 官方配置未被写

        self.ccsw("agy", "run", "relay", "--", "--print", "hi")
        lines = self.stub_lines()
        self.assertIn(f"ARGS:--gemini_dir={profile} --print hi", lines)
        self.assertIn("KEY:sk-r", lines)
        self.assertIn("BASE:https://relay.example", lines)

        self.ccsw("agy", "run", "default", "--", "--version",
                  extra_env={"GEMINI_API_KEY": "fromrc",
                             "GOOGLE_GEMINI_BASE_URL": "https://rc.example"})
        lines = self.stub_lines()
        self.assertIn("ARGS:--model=Orchestrator (Neon) --version", lines)
        self.assertIn("KEY:fromrc", lines)                 # 官方卡继承环境（同源码）
        self.assertIn("BASE:https://rc.example", lines)

    def test_agy_key_without_endpoint_unsets_base(self):
        self.ccsw("agy", "init")
        self.ccsw("agy", "add", "--name", "KeyOnly", "--id", "keyonly",
                  "--api-key", "sk-k", "--model", "Gemini 4 Neon (High)")
        self.ccsw("agy", "run", "keyonly", "--", "--version",
                  extra_env={"GEMINI_API_KEY": "rc",
                             "GOOGLE_GEMINI_BASE_URL": "https://rc.example"})
        tail = self.stub_lines()[-3:]
        self.assertIn(f"ARGS:--gemini_dir={self.home / '.cc-switch' / 'agy' / 'keyonly'} --version", tail)
        self.assertIn("KEY:sk-k", tail)
        self.assertIn("BASE:<unset>", tail)

    def test_agy_validation(self):
        self.ccsw("agy", "init")
        self.ccsw("agy", "add", "--name", "Bad", "--id", "bad",
                  "--endpoint", "https://x.example", expect=1)
        self.ccsw("agy", "add", "--name", "Bad2", "--id", "bad2",
                  "--official", "--api-key", "sk", expect=1)
        self.ccsw("agy", "add", "--name", "Bad3", "--id", "bad3",
                  "--api-key", "a\nb", expect=1)

    def test_agy_unsafe_id_uses_hashed_dir(self):
        self.ccsw("agy", "init")
        self.ccsw("agy", "add", "--name", "反重力", "--id", "反重力",
                  "--api-key", "sk-z", "--endpoint", "https://z.example")
        self.ccsw("agy", "use", "反重力")
        dirs = [p.name for p in (self.home / ".cc-switch" / "agy").iterdir()]
        self.assertEqual(len(dirs), 1)
        self.assertNotEqual(dirs[0], "反重力")
        self.assertRegex(dirs[0], r"[0-9a-f]{16}$")

    def test_agy_remove_keeps_profile(self):
        self.ccsw("agy", "init")
        self.ccsw("agy", "add", "--name", "Relay", "--id", "relay",
                  "--api-key", "sk-r", "--endpoint", "https://relay.example")
        self.ccsw("agy", "use", "relay")
        self.ccsw("agy", "remove", "relay")
        self.assertTrue((self.home / ".cc-switch" / "agy" / "relay").is_dir())
        self.assertEqual(self.store()["agy"]["current"], "")


if __name__ == "__main__":
    unittest.main()
