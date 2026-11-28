#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ccsw 回归测试（无第三方依赖）。

运行:
    python3 -m unittest discover -s tests -v
"""

import fcntl
import json
import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from datetime import datetime, timedelta, timezone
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

STUB = r'''#!/usr/bin/env python3
import json, os, sys, time

args = sys.argv[1:]
token_path = os.environ.get("CCSW_AGY_TOKEN") or os.path.expanduser(
    "~/.gemini/antigravity-cli/antigravity-oauth-token")


def email():
    try:
        with open(token_path) as f:
            return json.load(f).get("id_token_email") or ""
    except Exception:
        return ""


if ("--print" in args or "-p" in args) and "/usage" in args:
    fixture = os.path.join(os.environ.get("STUB_QUOTA_DIR", ""), email() + ".json")
    if os.path.exists(fixture):
        sys.stdout.write(open(fixture).read())
        sys.exit(0)
    sys.exit(1)

if "--sleep" in args:
    time.sleep(float(os.environ.get("STUB_SLEEP", "5")))
    sys.exit(0)

with open(os.environ["STUB_LOG"], "a") as f:
    f.write("EMAIL:%s\n" % email())
    f.write("ARGS:%s\n" % " ".join(args))
    f.write("KEY:%s\n" % os.environ.get("GEMINI_API_KEY", "<unset>"))
    f.write("BASE:%s\n" % os.environ.get("GOOGLE_GEMINI_BASE_URL", "<unset>"))
'''


def iso_in(seconds: int) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def quota_doc(gem_5h=1.0, gem_week=1.0, gem_reset=None, p_5h=1.0, p_week=1.0, p_reset=None):
    def bucket(bucket_id, window, remaining, reset):
        return {"id": bucket_id, "window": window,
                "remaining_fraction": remaining, "reset_time": reset}

    return {
        "status": "SUCCESS",
        "command": {"name": "usage", "data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                bucket("gemini-weekly", "weekly", gem_week, iso_in(3600)),
                bucket("gemini-5h", "5h", gem_5h, gem_reset or iso_in(3600)),
            ]},
            {"name": "Claude and GPT models", "buckets": [
                bucket("3p-weekly", "weekly", p_week, iso_in(3600)),
                bucket("3p-5h", "5h", p_5h, p_reset or iso_in(3600)),
            ]},
        ]}},
    }


class CcswTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ccsw-test-"))
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".gemini" / "antigravity-cli").mkdir(parents=True)
        (self.home / ".gemini" / "config").mkdir(parents=True)
        self.quota_dir = self.tmp / "quota"
        self.quota_dir.mkdir()
        self.claude_settings = self.home / ".claude" / "settings.json"
        self.claude_settings.write_text(json.dumps(CLAUDE_LIVE, indent=2))
        self.agy_settings = self.home / ".gemini" / "antigravity-cli" / "settings.json"
        self.agy_settings.write_text(json.dumps(AGY_LIVE, indent=2))
        self.agy_token = self.home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        self.stub_log = self.tmp / "agy.log"
        stub = self.tmp / "bin" / "agy"
        stub.parent.mkdir()
        stub.write_text(STUB)
        stub.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("CCSW_", "GEMINI_", "GOOGLE_GEMINI_"))}
        self.env.update({
            "HOME": str(self.home),
            "PATH": f"{stub.parent}:{os.environ['PATH']}",
            "STUB_LOG": str(self.stub_log),
            "STUB_QUOTA_DIR": str(self.quota_dir),
            "CCSW_AGY_TOKEN": str(self.agy_token),
            "CCSW_TOMBSTONE_TTL": "2",
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def ccsw(self, *args, expect=0, extra_env=None):
        env = dict(self.env)
        env.update(extra_env or {})
        proc = subprocess.run([sys.executable, str(CCSW), *map(str, args)],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, expect,
                         f"ccsw {' '.join(map(str, args))}\n"
                         f"stdout={proc.stdout}\nstderr={proc.stderr}")
        return proc

    def store(self):
        return json.loads((self.home / ".cc-switch" / "config.json").read_text())

    def live(self):
        return json.loads(self.claude_settings.read_text())

    def accounts(self):
        return json.loads((self.home / ".cc-switch" / "headless" / "agy-accounts.json").read_text())

    def live_email(self):
        return json.loads(self.agy_token.read_text()).get("id_token_email")

    def stub_lines(self):
        return self.stub_log.read_text().strip().splitlines()

    def write_token(self, email):
        self.agy_token.write_text(json.dumps({
            "token": {"access_token": "at-" + email, "token_type": "Bearer",
                      "refresh_token": "rt-" + email,
                      "expiry": "2030-01-01T00:00:00Z", "expires_in": 3599},
            "auth_method": "oauth",
            "id_token_email": email,
        }, indent=2))
        os.chmod(self.agy_token, 0o600)

    def write_quota(self, email, **kwargs):
        (self.quota_dir / f"{email}.json").write_text(json.dumps(quota_doc(**kwargs)))

    def setup_two_accounts(self):
        self.write_token("a@example.com")
        self.ccsw("agy", "account", "capture", "--primary")
        self.write_token("b@example.com")
        self.ccsw("agy", "account", "capture")
        self.ccsw("agy", "account", "use", "a@example.com")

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
        self.assertNotIn("model", live)
        self.assertNotIn("AWS_REGION", env)
        self.assertEqual(env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], "")
        self.assertEqual(env["http_proxy"], "http://proxy:1")
        self.assertEqual(env["API_TIMEOUT_MS"], "600000")
        self.assertEqual(live["permissions"], {"allow": ["Bash"]})
        self.assertEqual(live["effortLevel"], "high")

        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        self.assertNotIn("CLAUDE_CODE_MAX_CONTEXT_TOKENS", self.live()["env"])

        self.ccsw("use", "b")
        env = self.live()["env"]
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://b.example")
        self.assertEqual(env.get("CLAUDE_CODE_DISABLE_ARTIFACT"), "")
        self.assertEqual(env["http_proxy"], "http://proxy:1")

        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        env = self.live()["env"]
        self.assertNotIn("CLAUDE_CODE_DISABLE_ARTIFACT", env)
        self.assertEqual(self.store()["claude"]["current"], "b")

        self.ccsw("use", "official")
        env = self.live()["env"]
        self.assertEqual(env.get("ANTHROPIC_BASE_URL"), "")
        self.assertEqual(env.get("ANTHROPIC_MODEL"), "")
        self.assertEqual(env["http_proxy"], "http://proxy:1")
        self.assertEqual(self.live()["permissions"], {"allow": ["Bash"]})
        self.ccsw("_sweep", extra_env={"CCSW_TOMBSTONE_TTL": "0"})
        env = self.live()["env"]
        for key in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL"):
            self.assertNotIn(key, env)

        again = self.ccsw("use", "official")
        self.assertIn("变更: 无", again.stdout)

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

    # -- Antigravity 供应商卡 --------------------------------------------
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
        self.assertEqual(self.agy_settings.read_bytes(), original)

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
        self.assertIn("KEY:fromrc", lines)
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

    # -- 多账号与额度 ----------------------------------------------------
    def test_agy_account_capture_list_use(self):
        self.write_token("a@example.com")
        self.ccsw("agy", "account", "capture", "--primary")
        self.write_token("b@example.com")
        self.ccsw("agy", "account", "capture")
        store = self.accounts()
        self.assertEqual(store["primary"], "a@example.com")
        self.assertEqual(store["current"], "b@example.com")
        self.assertEqual(set(store["accounts"]), {"a@example.com", "b@example.com"})

        out = self.ccsw("agy", "account", "list").stdout
        self.assertIn("a@example.com", out)
        self.assertIn("b@example.com", out)

        self.ccsw("agy", "account", "use", "a@example.com")
        self.assertEqual(self.live_email(), "a@example.com")
        self.assertEqual(self.accounts()["current"], "a@example.com")

        again = self.ccsw("agy", "account", "use", "a@example.com")
        self.assertIn("已经是该账号", again.stdout)

        self.ccsw("agy", "account", "remove", "b@example.com")
        self.assertEqual(set(self.accounts()["accounts"]), {"a@example.com"})

    def test_agy_quota_query_and_cache(self):
        self.write_token("a@example.com")
        self.write_quota("a@example.com", gem_5h=0.47, gem_week=0.47,
                         p_5h=0.15, p_week=0.15)
        out = self.ccsw("agy", "quota").stdout
        self.assertIn("agy 额度", out)
        self.assertIn("Gemini", out)
        data = json.loads(self.ccsw("agy", "quota", "--json").stdout)
        self.assertFalse(data["cached"])
        buckets = {tier["bucket"] for tier in data["tiers"]}
        self.assertIn("gemini-5h", buckets)
        self.assertIn("3p-5h", buckets)
        cached = self.accounts()["accounts"]["a@example.com"]["lastQuota"]
        self.assertTrue(cached["tiers"])

    def test_agy_auto_switches_on_exhaustion(self):
        self.setup_two_accounts()
        self.write_quota("a@example.com", gem_5h=0.0, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.8, gem_week=0.6)
        proc = self.ccsw("agy", "auto")
        self.assertIn("已自动切换账号", proc.stdout)
        self.assertEqual(self.live_email(), "b@example.com")
        self.assertEqual(self.accounts()["current"], "b@example.com")

    def test_agy_auto_switches_back_after_reset(self):
        self.setup_two_accounts()
        self.ccsw("agy", "account", "use", "b@example.com")
        store = self.accounts()
        store["accounts"]["a@example.com"]["lastQuota"] = {
            "queriedAt": int(time.time() * 1000),
            "tiers": [
                {"bucket": "gemini-5h", "group": "gemini", "window": "5h",
                 "remaining": 0.0, "resetsAt": iso_in(-60)},
                {"bucket": "gemini-weekly", "group": "gemini", "window": "weekly",
                 "remaining": 0.5, "resetsAt": iso_in(3600)},
            ],
        }
        (self.home / ".cc-switch" / "headless" / "agy-accounts.json").write_text(
            json.dumps(store))
        self.write_quota("a@example.com", gem_5h=0.9, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.3, gem_week=0.4)
        proc = self.ccsw("agy", "auto")
        self.assertIn("已自动切回", proc.stdout)
        self.assertEqual(self.live_email(), "a@example.com")

    def test_agy_auto_switches_back_after_weekly_reset(self):
        self.setup_two_accounts()
        self.ccsw("agy", "account", "use", "b@example.com")
        store = self.accounts()
        store["accounts"]["a@example.com"]["lastQuota"] = {
            "queriedAt": int(time.time() * 1000),
            "tiers": [
                {"bucket": "gemini-5h", "group": "gemini", "window": "5h",
                 "remaining": 0.9, "resetsAt": iso_in(3600)},
                {"bucket": "gemini-weekly", "group": "gemini", "window": "weekly",
                 "remaining": 0.0, "resetsAt": iso_in(-60)},
            ],
        }
        (self.home / ".cc-switch" / "headless" / "agy-accounts.json").write_text(
            json.dumps(store))
        self.write_quota("a@example.com", gem_5h=0.9, gem_week=0.6)
        self.write_quota("b@example.com", gem_5h=0.8, gem_week=0.5)
        proc = self.ccsw("agy", "auto")
        self.assertIn("已自动切回", proc.stdout)
        self.assertEqual(self.live_email(), "a@example.com")

    def test_agy_auto_restores_when_no_account_usable(self):
        self.setup_two_accounts()
        self.write_quota("a@example.com", gem_5h=0.0, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.0, gem_week=0.6)
        proc = self.ccsw("agy", "auto")
        self.assertIn("所有账号", proc.stdout)
        self.assertEqual(self.live_email(), "a@example.com")

    def test_agy_auto_dry_run_does_not_switch(self):
        self.setup_two_accounts()
        self.write_quota("a@example.com", gem_5h=0.0, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.8, gem_week=0.6)
        proc = self.ccsw("agy", "auto", "--dry-run")
        self.assertIn("建议切换", proc.stdout)
        self.assertEqual(self.live_email(), "a@example.com")

    def test_agy_switch_refuses_while_running(self):
        self.setup_two_accounts()
        sleep_dir = self.tmp / "sleepbin"
        sleep_dir.mkdir()
        fake = sleep_dir / "agy"
        shutil.copy2("/bin/sleep", fake)
        proc = subprocess.Popen([str(fake), "10"], env=self.env)
        try:
            time.sleep(0.2)
            failed = self.ccsw("agy", "account", "use", "b@example.com", expect=1)
            self.assertIn("运行中的 agy", failed.stderr)
            self.ccsw("agy", "account", "use", "b@example.com", "--force")
            self.assertEqual(self.live_email(), "b@example.com")
        finally:
            proc.kill()
            proc.wait()

    def test_agy_run_preflight_switches_then_launches(self):
        self.ccsw("agy", "init")
        self.setup_two_accounts()
        self.write_quota("a@example.com", gem_5h=0.0, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.8, gem_week=0.6)
        self.ccsw("agy", "run", "default", "--", "--version")
        lines = self.stub_lines()
        self.assertIn("EMAIL:b@example.com", lines)
        self.assertIn("ARGS:--model=Orchestrator (Neon) --version", lines)
        self.assertEqual(self.live_email(), "b@example.com")

    def test_agy_run_no_auto_skips_preflight(self):
        self.ccsw("agy", "init")
        self.setup_two_accounts()
        self.write_quota("a@example.com", gem_5h=0.0, gem_week=0.5)
        self.write_quota("b@example.com", gem_5h=0.8, gem_week=0.6)
        self.ccsw("agy", "run", "--no-auto", "default", "--", "--version")
        self.assertEqual(self.live_email(), "a@example.com")

    # -- detect / tui ----------------------------------------------------
    def test_detect_json_never_leaks_secrets(self):
        self.ccsw("agy", "init")
        proc = self.ccsw("detect", "--json",
                         extra_env={"ANTHROPIC_AUTH_TOKEN": "topsecret-value",
                                    "DEEPSEEK_API_KEY": "deep-secret"})
        self.assertNotIn("topsecret-value", proc.stdout)
        self.assertNotIn("deep-secret", proc.stdout)
        data = json.loads(proc.stdout)
        self.assertIn("tools", data)
        self.assertIn("claudeLogin", data)
        self.assertIn("state", data)
        self.assertIn("env", data)
        tool_names = {tool["command"] for tool in data["tools"]}
        self.assertIn("claude", tool_names)
        self.assertIn("agy", tool_names)
        token = next(item for item in data["env"]["secrets"]
                     if item["name"] == "ANTHROPIC_AUTH_TOKEN")
        self.assertTrue(token["set"])
        self.assertEqual(token["length"], len("topsecret-value"))
        self.assertNotIn("value", token)
        self.assertIn("agyToken", data["state"]["paths"])

    def test_detect_human_sections(self):
        out = self.ccsw("detect").stdout
        for section in ("AI CLI", "Claude Code", "Antigravity CLI",
                        "环境变量", "存储", "建议"):
            self.assertIn(section, out)

    def test_tui_requires_tty(self):
        proc = self.ccsw("tui", expect=1)
        self.assertIn("交互终端", proc.stderr)

    def test_tui_starts_and_quits(self):
        try:
            master, slave = pty.openpty()
        except OSError:
            self.skipTest("pty unavailable")
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 110, 0, 0))
            env = dict(self.env)
            env["TERM"] = "xterm-256color"
            proc = subprocess.Popen([sys.executable, str(CCSW), "tui"],
                                    stdin=slave, stdout=slave, stderr=slave,
                                    env=env, close_fds=True)
            os.close(slave)
            time.sleep(1.0)
            screen = b""
            while select.select([master], [], [], 0.1)[0]:
                try:
                    screen += os.read(master, 65536)
                except OSError:
                    break
            os.write(master, b"q")
            try:
                code = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                self.fail("ccsw tui did not quit on q")
            self.assertEqual(code, 0)
            text = screen.decode("utf-8", "ignore")
            self.assertIn("ccsw", text)
            self.assertIn("agy", text)
        finally:
            try:
                os.close(master)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
