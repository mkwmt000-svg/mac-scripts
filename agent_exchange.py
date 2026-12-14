#!/usr/bin/env python3
"""agent_exchange.py - Mac mini agent-exchange hub helper (mac side).

Hub: manabu@macmini:~/agent-exchange/ (via ~/workspace/ssh-mac/ssh_config)

Usage:
  agent_exchange.py put <agent> <localfile>   # deliver into <agent>/inbox/
  agent_exchange.py list [agent]              # list inbox/outbox files
  agent_exchange.py fetch <agent>             # download <agent>/outbox/ files locally
  agent_exchange.py status                    # show every agent's STATUS.md
Agents: kiritani se main sub jouhouya chef travel kuchan
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

SSH_CONFIG = str(Path.home() / "workspace/ssh-mac/ssh_config")
REMOTE_BASE = "agent-exchange"
LOCAL_INCOMING = Path.home() / "workspace/agent-exchange-incoming"
AGENTS = ["kiritani", "se", "main", "sub", "jouhouya", "chef", "travel", "kuchan", "claude2"]
JST = timezone(timedelta(hours=9))


def ssh(args, capture=True):
    return subprocess.run(["ssh", "-F", SSH_CONFIG, "macmini"] + args,
                          capture_output=capture, text=True)


def scp_to(local, remote):
    return subprocess.run(["scp", "-F", SSH_CONFIG, str(local), f"macmini:{remote}"],
                          capture_output=True, text=True)


def scp_from(remote, local):
    return subprocess.run(["scp", "-F", SSH_CONFIG, f"macmini:{remote}", str(local)],
                          capture_output=True, text=True)


def log(action, agent, name):
    entry = {"ts": datetime.now(JST).isoformat(timespec="seconds"),
             "action": action, "agent": agent, "file": name}
    line = json.dumps(entry, ensure_ascii=False)
    subprocess.run(["ssh", "-F", SSH_CONFIG, "macmini",
                    f"cat >> ~/{REMOTE_BASE}/log.jsonl"],
                   input=line + "\n", text=True, capture_output=True)


def cmd_put(agent, localfile):
    if agent not in AGENTS:
        sys.exit(f"unknown agent: {agent}")
    p = Path(localfile)
    if not p.is_file():
        sys.exit(f"no such file: {localfile}")
    r = scp_to(p, f"{REMOTE_BASE}/{agent}/inbox/{p.name}")
    if r.returncode != 0:
        sys.exit(f"scp failed: {r.stderr.strip()}")
    log("put", agent, p.name)
    print(f"delivered: {agent}/inbox/{p.name}")


def cmd_list(agent=None):
    agents = [agent] if agent else AGENTS
    for a in agents:
        r = ssh([f"ls -1 ~/{REMOTE_BASE}/{a}/inbox/ ~/{REMOTE_BASE}/{a}/outbox/ 2>/dev/null"])
        print(f"== {a} ==")
        print(r.stdout.strip() or "(empty)")


def cmd_fetch(agent):
    if agent not in AGENTS:
        sys.exit(f"unknown agent: {agent}")
    dest = LOCAL_INCOMING / agent
    dest.mkdir(parents=True, exist_ok=True)
    r = ssh([f"ls -1 ~/{REMOTE_BASE}/{agent}/outbox/ 2>/dev/null"])
    files = [f for f in r.stdout.splitlines() if f.strip()]
    if not files:
        print(f"{agent}/outbox is empty")
        return
    for f in files:
        rr = scp_from(f"{REMOTE_BASE}/{agent}/outbox/{f}", dest / f)
        if rr.returncode == 0:
            print(f"fetched: {f}")
            log("fetch", agent, f)
        else:
            print(f"FAILED: {f}: {rr.stderr.strip()}")


def cmd_status():
    r = ssh([f"for a in {' '.join(AGENTS)}; do echo \"== $a ==\"; cat ~/{REMOTE_BASE}/$a/STATUS.md; done"])
    print(r.stdout)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "put" and len(sys.argv) == 4:
        cmd_put(sys.argv[2], sys.argv[3])
    elif cmd == "list":
        cmd_list(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "fetch" and len(sys.argv) == 3:
        cmd_fetch(sys.argv[2])
    elif cmd == "status":
        cmd_status()
    else:
        print(__doc__)
        sys.exit(1)
