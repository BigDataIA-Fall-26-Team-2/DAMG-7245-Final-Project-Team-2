"""Exercise the real rollout script with temporary files and simulated host commands."""
import os
from pathlib import Path
import shutil
import subprocess
import pytest


@pytest.mark.skipif(not shutil.which("bash"), reason="requires Bash")
@pytest.mark.parametrize("running,configured,expected", [
    ("api", True, "--env-file .env up"), ("api", False, None), ("", False, " down"),
])
def test_failed_first_rollout(tmp_path, running, configured, expected):
    script = Path("deploy/rollout.sh").read_text().replace("app=/opt/read-the-loans", f'app="{tmp_path}"')
    if configured:
        (tmp_path / ".env").write_text("RTL_API_IMAGE=old\n")
    commands = {
        "flock": "exit 0",
        "aws": "echo CLERK_ISSUER=test; echo CLERK_AUTHORIZED_PARTIES=test",
        "docker": """echo "$*" >> calls
case " $* " in
  *" ps "*) echo "$RUNNING";;
  *" .env up "*) exit 0;;
  *" up "*) exit 1;;
esac""",
    }
    for name, body in commands.items():
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o700)
    image = "nandavarapus/read-the-loans@sha256:" + "a" * 64
    result = subprocess.run(["bash", "-s", "--", image, image], input=script, text=True,
                            env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RUNNING": running})
    assert result.returncode != 0
    calls = (tmp_path / "calls").read_text()
    if expected:
        assert expected in calls.splitlines()[-1]
    else:
        assert " up " not in calls and " pull" not in calls
    if running:
        assert " down" not in calls
    if configured:
        assert (tmp_path / ".env").read_text() == "RTL_API_IMAGE=old\n"
