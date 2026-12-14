#!/usr/bin/env python3
"""MEMORY.md <-> topics edge (reference) state manager.

Design (approved 2026-12-08, revised integration of Gemini/Claude round 1+2):
- Single source of truth: values live only in ~/memory/topics/*.md.
  MEMORY.md holds summaries + reference markers only (no value duplication).
- The ledger (~/memory/topics/edge-ledger.json) holds per-marker state:
  topic file, last existence check, last value check, flags.
- Write-time flag: after editing a topic file, run `flag --file <topic>`
  to mark every marker pointing into it as needs-recheck; the script
  lists the MEMORY.md lines, and the caller stamps them with the file
  edit tool (MEMORY.md is not writable from the shell).
- Access log: append-only ~/memory/topics/access-log.jsonl, one line per
  topic open performed for a judgment (recorded via `log-open`).
- Weekly audit is diff-driven: `audit-data` lists only moved items
  (flagged / topic file changed since last audit / accessed / expiring),
  follows replacement chains, and after value checks `verify` clears flags.
"""
import argparse, json, os, re, sys
from datetime import datetime, timezone, timedelta

HOME = os.path.expanduser("~")
MEM = os.path.join(HOME, "MEMORY.md")
TOPICS = os.path.join(HOME, "memory", "topics")
LEDGER = os.path.join(TOPICS, "edge-ledger.json")
ALOG = os.path.join(TOPICS, "access-log.jsonl")
JST = timezone(timedelta(hours=9))

PREFIX2FILE = {
    "T": "trade-rules.md", "K": "kronos.md", "C": "collaboration-drive.md",
    "A": "agents-seats.md", "CS": "cases.md", "I": "infrastructure.md",
    "L": "life-family.md", "W": "workflow.md", "AI": "ai-integrations.md",
    "M": "money-plans.md",
}
MARKER_RE = re.compile(r"〔→(CS|AI|[TKCAILWM])(\d+)〕")
FLAG_SUFFIX = "〔要再確認〕"

def now_jst():
    return datetime.now(JST).strftime("%Y-%m-%dT%H:%M%S%z")

def load_ledger():
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as f:
            return json.load(f)
    return {"markers": {}, "last_audit_at": None}

def save_ledger(led):
    tmp = LEDGER + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(led, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, LEDGER)

def scan_markers():
    """Return {marker: {"file": topicfile, "line": summary line text}}."""
    out = {}
    with open(MEM, encoding="utf-8") as f:
        for line in f:
            for m in MARKER_RE.finditer(line):
                key = m.group(1) + m.group(2)
                out[key] = {"file": PREFIX2FILE[m.group(1)],
                            "line": line.strip()}
    return out

def section_exists(topicfile, num):
    path = os.path.join(TOPICS, topicfile)
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        return re.search(r"^## #%s " % re.escape(num), f.read(), re.M) is not None

def cmd_init(_):
    led = load_ledger()
    markers = scan_markers()
    today = datetime.now(JST).strftime("%Y-%m-%d")
    missing = []
    for key, info in markers.items():
        num = re.search(r"(\d+)$", key).group(1)
        ok = section_exists(info["file"], num)
        if not ok:
            missing.append(key)
        e = led["markers"].setdefault(key, {})
        e["file"] = info["file"]
        e.setdefault("flags", [])
        e["last_existence_check"] = today
        e.setdefault("last_value_check", None)
        e.setdefault("last_opened", None)
    led["markers"] = {k: led["markers"][k] for k in markers}
    save_ledger(led)
    print(json.dumps({"markers": len(markers), "missing_sections": missing},
                     ensure_ascii=False))
    return 1 if missing else 0

def cmd_flag(args):
    led = load_ledger()
    target = os.path.basename(args.file)
    hit = [k for k, e in led["markers"].items() if e["file"] == target]
    for k in hit:
        if "needs-recheck" not in led["markers"][k]["flags"]:
            led["markers"][k]["flags"].append("needs-recheck")
    save_ledger(led)
    lines = []
    with open(MEM, encoding="utf-8") as f:
        for line in f:
            for m in MARKER_RE.finditer(line):
                if m.group(1) + m.group(2) in hit:
                    lines.append(line.strip())
                    break
    print(json.dumps({"flagged_markers": hit,
                      "stamp_with_edit_tool": lines,
                      "instruction": "Append the recheck suffix to each listed MEMORY.md line via the file edit tool (this script cannot write MEMORY.md directly)."},
                     ensure_ascii=False))

def cmd_verify(args):
    """After a value-level recheck of one marker: clear its flag + stamp."""
    led = load_ledger()
    key = args.marker
    if key not in led["markers"]:
        print("unknown marker", key); return 1
    e = led["markers"][key]
    e["flags"] = [f for f in e["flags"] if f != "needs-recheck"]
    e["last_value_check"] = datetime.now(JST).strftime("%Y-%m-%d")
    save_ledger(led)
    print(json.dumps({"verified": key,
                      "unstamp_with_edit_tool": "Remove the recheck suffix from the MEMORY.md line containing this marker via the file edit tool."},
                     ensure_ascii=False))

def cmd_log_open(args):
    entry = {"ts": now_jst(), "marker": args.marker, "purpose": args.purpose}
    with open(ALOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    led = load_ledger()
    if args.marker in led["markers"]:
        led["markers"][args.marker]["last_opened"] = entry["ts"]
        save_ledger(led)
    print(json.dumps(entry, ensure_ascii=False))

def cmd_audit_data(_):
    led = load_ledger()
    markers = scan_markers()
    last = led.get("last_audit_at")
    changed_files = {}
    for fn in sorted(set(e["file"] for e in led["markers"].values())):
        p = os.path.join(TOPICS, fn)
        mt = datetime.fromtimestamp(os.path.getmtime(p), JST).strftime("%Y-%m-%dT%H:%M%S%z")
        if last is None or mt > last:
            changed_files[fn] = mt
    flagged = [k for k, e in led["markers"].items() if e["flags"]]
    in_changed = [k for k, e in led["markers"].items() if e["file"] in changed_files]
    accessed = []
    if os.path.exists(ALOG):
        with open(ALOG, encoding="utf-8") as f:
            for line in f:
                try:
                    accessed.append(json.loads(line)["marker"])
                except Exception:
                    pass
    # Replacement chains: detail sections mentioning a superseding item.
    chains = {}
    for key, e in led["markers"].items():
        num = re.search(r"(\d+)$", key).group(1)
        path = os.path.join(TOPICS, e["file"])
        with open(path, encoding="utf-8") as f:
            text = f.read()
        m = re.search(r"^## #%s .*?(?=^## #|\Z)" % re.escape(num), text, re.M | re.S)
        if m and ("置き換え" in m.group(0) or "置換" in m.group(0) or "superseded" in m.group(0)):
            chains[key] = "detail mentions replacement; follow to the end of the chain"
    moved = sorted(set(flagged) | set(in_changed) | set(accessed))
    print(json.dumps({
        "last_audit_at": last,
        "changed_topic_files": changed_files,
        "flagged": flagged,
        "accessed_since_start": sorted(set(accessed)),
        "replacement_chain_notes": chains,
        "moved_markers_to_value_check": moved,
        "total_markers": len(markers),
    }, ensure_ascii=False, indent=1))

def cmd_mark_audited(_):
    led = load_ledger()
    led["last_audit_at"] = now_jst()
    save_ledger(led)
    print(json.dumps({"last_audit_at": led["last_audit_at"]}, ensure_ascii=False))

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p = sub.add_parser("flag"); p.add_argument("--file", required=True)
    p = sub.add_parser("verify"); p.add_argument("--marker", required=True)
    p = sub.add_parser("log-open"); p.add_argument("--marker", required=True)
    p.add_argument("--purpose", default="")
    sub.add_parser("audit-data")
    sub.add_parser("mark-audited")
    args = ap.parse_args()
    return {"init": cmd_init, "flag": cmd_flag, "verify": cmd_verify,
            "log-open": cmd_log_open, "audit-data": cmd_audit_data,
            "mark-audited": cmd_mark_audited}[args.cmd](args) or 0

if __name__ == "__main__":
    sys.exit(main())
