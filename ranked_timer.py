#!/usr/bin/python3 -I
"""Install as a root-owned, fixed-purpose sudo command on the collector host."""

import fcntl
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

TIMER = "brawl-ranked.timer"
DIRECTORY = Path("/etc/systemd/system/brawl-ranked.timer.d")


def systemctl(*args):
    return subprocess.check_output(
        ["/usr/bin/systemctl", *args],
        text=True,
        env={"LC_ALL": "C", "TZ": "UTC", "PATH": "/usr/bin:/bin"},
    ).strip()


def status():
    props = dict(
        line.split("=", 1)
        for line in systemctl(
            "show",
            "--all",
            TIMER,
            "-p",
            "TimersCalendar",
            "-p",
            "ActiveState",
            "-p",
            "NextElapseUSecRealtime",
        ).splitlines()
    )
    match = re.search(r"OnCalendar=\*-\*-\* \*:00/(\d+):00 ;", props["TimersCalendar"])
    if not match or props["TimersCalendar"].count("OnCalendar=") != 1:
        raise RuntimeError("Unexpected calendar")
    active = props["ActiveState"] == "active"
    value = props["NextElapseUSecRealtime"]
    due = None
    if active and value and value != "n/a":
        date = datetime.strptime(value, "%a %Y-%m-%d %H:%M:%S UTC")
        due = int(date.replace(tzinfo=timezone.utc).timestamp())
    return {"minutes": int(match[1]), "active": active, "due": due}


def control(action):
    if action == "status":
        return status()
    state = status()
    if action == "run":
        systemctl("start", "--no-block", "brawl-ranked.service")
    elif action in ("pause", "resume"):
        systemctl("disable" if action == "pause" else "enable", "--now", TIMER)
    elif action in ("5", "6", "10", "12", "15", "20", "30"):
        DIRECTORY.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=DIRECTORY, delete=False) as file:
            file.write(f"[Timer]\nOnCalendar=\nOnCalendar=*-*-* *:00/{action}:00\n")
        Path(file.name).replace(DIRECTORY / "90-discord.conf")
        systemctl("daemon-reload")
        if state["active"]:
            systemctl("restart", TIMER)
    else:
        raise ValueError("Unsupported action")
    return status()


if __name__ == "__main__":
    with open("/run/brawl-ranked-control.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        [command] = sys.argv[1:]
        print(json.dumps(control(command)))
