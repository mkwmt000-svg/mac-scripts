#!/usr/bin/env python3
"""Threads follow helper (self-made).

threads-cli has no follow command, so following itself is done in the
live browser (threads.com, signed in as the target profile).
This helper does everything around that step:

  plan   : check which target usernames exist on Threads and which are
           already followed (via threads-cli following), print the
           remaining list to follow in the browser.
  verify : re-read the following list and report which targets are now
           followed / still missing.

Usage:
  python3 threads_follow.py plan   <account_id> <usernames...>
  python3 threads_follow.py verify <account_id> <usernames...>

account_id: Threads account FBID from `threads-cli accounts`
            (mac72928 = 17841462911308004 as of 2026-12-07)
State: none. threads-cli reads are the source of truth.
Stop rule: if threads-cli returns 429, stop and report; do not retry.
"""
import json
import subprocess
import sys

CLI = "/opt/hatch/bin/threads-cli"


def run(args):
    p = subprocess.run([CLI] + args, capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        print(f"ERROR running {' '.join(args)}: {p.stderr.strip()[:300]}")
        if "429" in (p.stdout + p.stderr):
            print("RATE_LIMITED: stop all Threads calls for now.")
            sys.exit(2)
        return None
    try:
        return json.loads(p.stdout)
    except Exception:
        print(f"ERROR: unparseable output from {' '.join(args)}")
        return None


def following_usernames(account_id):
    # NOTE: for the brand-new mac72928 account, threads-cli cannot resolve
    # its own user_id (profile returns []), so `following` without
    # --user-id fails. In that case return None = unknown, and let the
    # browser report be the verification source.
    names = set()
    after = None
    while True:
        args = ["following", "--account-id", account_id, "--first", "50"]
        if after:
            args += ["--after", after]
        p = subprocess.run([CLI] + args, capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            if "Could not resolve" in p.stderr:
                print("following list: unavailable (own user_id unresolved via CLI)")
                return None
            print(f"ERROR running {' '.join(args)}: {p.stderr.strip()[:300]}")
            return None
        data = json.loads(p.stdout)
        rows = data.get("following") or data.get("users") or data.get("profiles") or []
        for r in rows:
            u = r.get("username")
            if u:
                names.add(u.lower())
        page = data.get("page_info") or {}
        if not page.get("has_next_page"):
            break
        after = page.get("end_cursor")
        if not after:
            break
    return names


def exists_on_threads(account_id, username):
    data = run(["user-profile", "--account-id", account_id, "--username", username])
    if data is None:
        return None
    profs = data.get("profiles") or []
    return len(profs) > 0


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    mode, account_id, targets = sys.argv[1], sys.argv[2], [t.lstrip("@") for t in sys.argv[3:]]
    followed = following_usernames(account_id)
    if followed is not None:
        print(f"currently following {len(followed)} accounts")
    for t in targets:
        if followed is not None and t.lower() in followed:
            print(f"{t}: already_following")
        elif mode == "plan":
            ex = exists_on_threads(account_id, t)
            print(f"{t}: {'to_follow' if ex else 'not_found_on_threads'}")
        else:  # verify
            print(f"{t}: NOT_followed")


if __name__ == "__main__":
    main()
