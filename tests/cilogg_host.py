"""A private, isolated CILogg host for the pack tests. Standard library only.

The host is a copy of the given CILogg build in a temporary directory, with its own settings
directory, started offscreen. Only the process started here is terminated; a CILogg the user runs
is never touched.

Isolation: CILogg's command client reaches the instance registered under its own application
name, which is the executable's file name. The copy is named cilogg-pack-<uuid>.exe, so its
commands can reach only an instance of that exact name. Before the host starts, a probe under
that name must find no instance; after the host starts, every command goes to it.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

RUNTIME_DIRECTORIES = (
    "platforms", "styles", "imageformats", "iconengines", "tls",
    "networkinformation", "translations", "resources", "sqldrivers", "python_runtime",
)


def _copy_runtime(source: Path, destination: Path) -> None:
    for path in source.iterdir():
        name = path.name.lower()
        if path.is_file() and (name.endswith((".dll", ".qm", ".rcc", ".so", ".dylib"))
                               or name in ("cilogg_grep", "cilogg_grep.exe")):
            shutil.copy2(path, destination / path.name)
    for name in RUNTIME_DIRECTORIES:
        if (source / name).is_dir():
            shutil.copytree(source / name, destination / name, symlinks=True)


class Host:
    """One isolated CILogg host, started offscreen with empty settings."""

    def __init__(self, cilogg: Path, tshark: Path = None, text2pcap: Path = None):
        self.cilogg = cilogg.resolve(strict=True)
        self.tshark = tshark.resolve(strict=True) if tshark else None
        self.text2pcap = text2pcap.resolve(strict=True) if text2pcap else None
        self.directory = None
        self.process = None
        self.log = None

    def __enter__(self):
        try:
            self._start()
        except BaseException:
            # __exit__ does not run when __enter__ raises: stop the host and remove the copy.
            self.__exit__(None, None, None)
            raise
        return self

    def _probe(self) -> int:
        return subprocess.run(
            [str(self.executable), "command", "--action", "get_info", "--require-running",
             "--timeout-ms", "1000"], capture_output=True, env=self.environment,
            timeout=15).returncode

    def _start(self):
        self.directory = Path(tempfile.mkdtemp(prefix="cilogg-pack-"))
        payload = self.directory / "app"
        payload.mkdir()
        self.executable = payload / ("cilogg-pack-" + uuid.uuid4().hex + self.cilogg.suffix)
        shutil.copy2(self.cilogg, self.executable)
        _copy_runtime(self.cilogg.parent, payload)
        (payload / "cilogg.conf").write_text(
            "[General]\nversion=1\nversionchecker.enabled=false\n", encoding="utf-8")
        home = self.directory / "settings"
        home.mkdir()
        self.environment = dict(os.environ, CILOGG_AUTOMATION="1", QT_QPA_PLATFORM="offscreen",
                                APPDATA=str(home), LOCALAPPDATA=str(home),
                                XDG_CONFIG_HOME=str(home))
        if self._probe() == 0:  # an explicit check: it must survive python -O
            raise RuntimeError("An instance already answers under the private name; not starting")
        log_path = self.directory / "host.log"
        self.log = log_path.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            [str(self.executable), "--multi", "-d", "4", "-platform", "offscreen", "--new-session"],
            env=self.environment, stdout=self.log, stderr=self.log)
        deadline = time.monotonic() + 60
        while "Klogg instance" not in log_path.read_text(encoding="utf-8", errors="replace"):
            if self.process.poll() is not None:
                raise RuntimeError("The isolated CILogg host exited during startup")
            if time.monotonic() > deadline:
                raise RuntimeError("The isolated CILogg host did not start")
            time.sleep(0.05)
        while self._probe() != 0:
            if self.process.poll() is not None:
                raise RuntimeError("The isolated CILogg host exited during startup")
            if time.monotonic() > deadline:
                raise RuntimeError("The isolated CILogg host never answered")
            time.sleep(0.1)
        if self.tshark and self.text2pcap:
            # TShark with no Lua of its own: whatever decodes comes from the installed packs.
            self.command("set_preview_decoder", {
                "enabled": True, "allowExternalLua": True,
                "tshark": str(self.tshark), "text2pcap": str(self.text2pcap), "lua": [],
                "defaultDissector": "", "inputEncoding": "utf8",
                "previewRoutes": {}, "protocolRoutes": {}})

    def __exit__(self, *_):
        try:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    try:
                        self.process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        pass  # still report the original error; the copy is removed below
        finally:
            if self.log:
                self.log.close()
            if self.directory and not os.environ.get("CILOGG_PACK_KEEP"):
                shutil.rmtree(self.directory, ignore_errors=True)

    def cli(self, *arguments) -> tuple:
        """(exit code, JSON answer) of one `cilogg command` call to this host."""
        result = subprocess.run(
            [str(self.executable), "command", "--require-running", *arguments],
            capture_output=True, encoding="utf-8", env=self.environment, timeout=60)
        try:
            payload = json.loads(result.stdout) if result.stdout.strip() else {}
        except ValueError:
            payload = {"error": result.stdout.strip()}
        if not payload and result.stderr.strip():
            payload = {"error": result.stderr.strip()}
        return result.returncode, payload

    def command(self, action: str, request: dict) -> dict:
        path = self.directory / ("request-" + uuid.uuid4().hex + ".json")
        path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        _, payload = self.cli("--action", action, "--json-file", str(path))
        return payload

    def wait_job(self, job: str, timeout: float = 120) -> dict:
        """The final state of a plugin job, or the last state seen when it does not finish."""
        deadline = time.monotonic() + timeout
        while True:
            _, status = self.cli("--action", "get_plugin_job", "--plugin-job-id", str(job))
            state = status.get("state") or status.get("job", {}).get("state")
            if state in ("succeeded", "completed", "failed", "cancelled") \
                    or time.monotonic() > deadline:
                return dict(status, state=state)
            time.sleep(0.5)
