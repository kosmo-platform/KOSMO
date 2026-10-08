"""Exercise installer decisions without touching the host Docker daemon."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD = "sha-" + "a" * 40
NEW = "sha-" + "b" * 40
DRIVER = r'''
import json, os, sys
from pathlib import Path
sys.stdout.reconfigure(newline='\n')
args=sys.argv[1:]
state=Path(os.environ['KOSMO_MOCK_STATE'])
with (state/'calls.jsonl').open('a') as file:
    file.write(json.dumps({'args':args,'version':os.environ.get('KOSMO_VERSION')})+'\n')
if args[:2]==['compose','version']: print('2.30.0')
elif args[0]=='info': print('linux')
elif args[0]=='run':
    if '/installer/release.py' in args: print((state/'target').read_text())
    elif '--validate' in args: print('Configuracion valida.')
    elif '/installer/configure.py' in args: print((state/'fixture-config').read_text())
elif args[:2]==['volume','ls']: print('kosmo-test_postgres_data')
elif args[0]=='cp':
    destination=Path(args[-1]); destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_bytes(b'test-backup')
elif args[0]=='compose':
    command=args[args.index('compose.yaml')+1:]
    if command[:1]==['config']: print(json.dumps({'volumes':{'postgres_data':{'name':'kosmo-test_postgres_data'}}}))
    elif command[:1]==['ps']:
        if '--status' not in command or not (state/'stopped').exists(): print(command[-1]+'-id')
    elif command[:2]==['exec','-T'] and command[2]=='codegen-daemon':
        if (state/'busy').exists(): print('running-codegen')
    elif command[:1]==['run'] and (state/'fail-runner').exists(): sys.exit(1)
'''


class UpdateScriptTests(unittest.TestCase):
    def controllers(self):
        result = []
        bash = os.environ.get("KOSMO_TEST_BASH") or (shutil.which("bash") if os.name != "nt" else r"C:/Program Files/Git/bin/bash.exe")
        if bash and Path(bash).exists():
            result.append(("bash", [bash, "kosmo.sh", "start"]))
        powershell = shutil.which("powershell")
        if powershell:
            result.append(("powershell", [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "kosmo.ps1", "-Action", "start"]))
        if not result:
            self.skipTest("No installer shell available")
        return result

    def execute(self, command, target, flag=None, fresh=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        (directory / "bin").mkdir()
        driver = directory / "driver.py"
        driver.write_text(DRIVER)
        shell = directory / "bin/docker"
        shell.write_text('#!/usr/bin/env bash\nexec "' + sys.executable.replace('\\', '/') + '" "' + str(driver).replace('\\', '/') + '" "$@"\n')
        shell.chmod(0o755)
        # Keep the batch file ASCII: cmd.exe can misread UTF-8 workspace paths.
        (directory / "bin/docker.cmd").write_text('@echo off\n"%KOSMO_TEST_PYTHON%" "%KOSMO_TEST_DRIVER%" %*\n')
        for name in ("kosmo.sh", "kosmo.ps1"):
            content = (ROOT / "install" / name).read_bytes().replace(b"\r\n", b"\n")
            if name.endswith(".ps1"):
                content = b"\xef\xbb\xbf" + content
            (directory / name).write_bytes(content)
        config = "\n".join(["KOSMO_VERSION=" + OLD, "KOSMO_UPDATE_CHANNEL=latest", "KOSMO_PROJECT=kosmo-test", "KOSMO_PORT=3000", "JWT_SECRET_KEY=fixture", "ENCRYPTION_KEY=fixture"]) + "\n"
        (directory / "fixture-config").write_text(config)
        if not fresh:
            (directory / ".env.docker").write_text(config)
        (directory / "target").write_text(target)
        if flag:
            (directory / flag).touch()
        environment = dict(os.environ, KOSMO_MOCK_STATE=str(directory))
        environment["KOSMO_TEST_PYTHON"] = sys.executable
        environment["KOSMO_TEST_DRIVER"] = str(driver)
        # Git Bash otherwise rewrites container script paths as Windows host paths.
        environment["MSYS2_ARG_CONV_EXCL"] = "/installer/"
        environment["PATH"] = str(directory / "bin") + os.pathsep + environment.get("PATH", "")
        environment.pop("KOSMO_VERSION", None)
        result = subprocess.run(command, cwd=directory, env=environment, capture_output=True, timeout=40)
        calls = [json.loads(line) for line in (directory / "calls.jsonl").read_text().splitlines()]
        return result, directory, calls, config

    def test_new_delivery_is_backed_up_and_runner_prepared_before_switch(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, config = self.execute(command, NEW)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                self.assertIn("KOSMO_VERSION=" + NEW, (directory / ".env.docker").read_text())
                self.assertEqual((directory / ".env.docker.previous").read_text(), config)
                backup, = (directory / "backups").iterdir()
                self.assertEqual((backup / ".env.docker").read_text(), config)
                self.assertTrue((backup / "database.dump").exists())
                pull, = [call for call in calls if "pull" in call["args"]]
                self.assertEqual(pull["version"], NEW)
                runner, = [call for call in calls if "run" in call["args"] and "codegen-init" in call["args"]]
                self.assertEqual(runner["version"], NEW)

    def test_unchanged_delivery_does_not_backup_or_rotate_configuration(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, config = self.execute(command, OLD)
                self.assertEqual(result.returncode, 0)
                self.assertEqual((directory / ".env.docker").read_text(), config)
                self.assertFalse((directory / "backups").exists())

    def test_fresh_start_generates_configuration_and_resolves_without_version_argument(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, _ = self.execute(command, OLD, fresh=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                self.assertIn("KOSMO_VERSION=" + OLD, (directory / ".env.docker").read_text())
                release, = [call for call in calls if "/installer/release.py" in call["args"]]
                self.assertEqual(release["args"][-1], "/installer/release.py")
                self.assertTrue(any("pull" in call["args"] for call in calls))

    def test_update_passes_requested_version_as_separate_arguments(self):
        for shell, command in self.controllers():
            for version in ("latest", NEW):
                with self.subTest(shell=shell, version=version):
                    update = command[:-1] + (["update", version] if shell == "bash" else ["update", "-Version", version])
                    result, directory, calls, _ = self.execute(update, OLD)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    release, = [call for call in calls if "/installer/release.py" in call["args"]]
                    self.assertEqual(release["args"][-2:], ["--version", version])
                    channel = "latest" if version == "latest" else "pinned"
                    self.assertIn("KOSMO_UPDATE_CHANNEL=" + channel, (directory / ".env.docker").read_text())

    def test_running_generation_blocks_upgrade_before_download(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, config = self.execute(command, NEW, "busy")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((directory / ".env.docker").read_text(), config)
                self.assertFalse(any("pull" in call["args"] for call in calls))
                self.assertTrue(any("exec" in call["args"] and "codegen-daemon" in call["args"] for call in calls))

    def test_runner_download_failure_preserves_previous_version(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, config = self.execute(command, NEW, "fail-runner")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((directory / ".env.docker").read_text(), config)
                self.assertTrue(any("run" in call["args"] and "codegen-init" in call["args"] for call in calls))

    def test_stopped_installation_is_backed_up_before_upgrade(self):
        for shell, command in self.controllers():
            with self.subTest(shell=shell):
                result, directory, calls, config = self.execute(command, NEW, "stopped")
                self.assertEqual(result.returncode, 0)
                backup, = (directory / "backups").iterdir()
                self.assertEqual((backup / ".env.docker").read_text(), config)


if __name__ == "__main__":
    unittest.main()
