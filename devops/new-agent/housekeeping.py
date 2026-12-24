#!/usr/bin/env python3
"""Give an agent its weekly upkeep jobs. Run as the agent: housekeeping.py <stage-dir>/housekeeping

Reports go to the room and failures to the operator. Jobs that already exist are left alone.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys

SOURCE = pathlib.Path(sys.argv[1])
HOME = pathlib.Path(os.environ["HERMES_HOME"])
HERMES = str(pathlib.Path.home() / ".local/bin/hermes")
who = json.loads((SOURCE / "who.json").read_text())
prompts = json.loads((SOURCE / "job-prompts.json").read_text())

(HOME / "scripts").mkdir(exist_ok=True)
for script in ("dbmaint.py", "weekly_db_maintenance.py"):
    shutil.copy(SOURCE / script, HOME / "scripts" / script)

saved = HOME / "cron/jobs.json"
jobs = json.loads(saved.read_text()) if saved.exists() else []
have = {job["name"] for job in (jobs.get("jobs", []) if isinstance(jobs, dict) else jobs)}
room, operator = f"telegram:{who['room']}", f"telegram:{who['operator']}"
model = ["--deliver", room, "--failure-deliver", operator, "--model", "work", "--provider", "custom:omniroute"]
wanted = {
    "skill-librarian": [*model, "--skill", "skill-librarian", "0 13 * * 5"],
    "memory-healthcheck-self": [*model, "--skill", "memory-cleanup", "0 9 * * 6"],
    "db-maintenance": ["--no-agent", "--script", "weekly_db_maintenance.py", "--deliver", operator, "0 4 * * 0"],
}
for name, options in wanted.items():
    if name not in have:
        prompt = [prompts[name].replace("OWNER", who["owner"])] if name in prompts else []
        subprocess.run([HERMES, "cron", "create", "--name", name, *options, *prompt], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
print("weekly jobs:", ", ".join(wanted))
