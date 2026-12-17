#!/usr/bin/env python3
"""席ダッシュボード集約JSON生成（LLMなし）。

BOARD.md・cases.md・reply-wake台帳・Discord queue.jsonl から
saveSnapshot と同形＋活動ログの集約JSONを作る。
変化検知: ケース部のハッシュ変化で即起床、活動のみの変化は
30分に1回まで起床。それ以外は silent（起床なし）。
パース失敗・件数不整合時は前回JSONを保持し、連続3回で1回だけ起床。
本文・要旨・ID類は集約時点で落とす（活動は誰が・どこで・いつだけ）。
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
HOME = os.path.expanduser("~")
CASES_MD = os.environ.get("SD_CASES", f"{HOME}/workspace/cases/cases.md")
BOARD_MD = os.environ.get("SD_BOARD", f"{HOME}/workspace/cases/BOARD.md")
REPLY = os.environ.get("SD_REPLY", f"{HOME}/hooks/state/reply-wake-registry.json")
QUEUE = os.environ.get("SD_QUEUE", f"{HOME}/workspace/realtime-proto/queue.jsonl")
OUT = os.environ.get("SD_OUT", f"{HOME}/workspace/cases/seat-dashboard-snapshot.json")
STATE = os.environ.get("SD_STATE", f"{HOME}/hooks/state/seat-dashboard.json")
DRY = os.environ.get("HATCH_HOOK_DRY_RUN") == "1"
ACTIVITY_WAKE_MIN_SEC = 30 * 60
ID_RE = re.compile(r"\b\d{17,20}\b")
SEAT_NAMES = {
    "kiritani": "桐谷", "mac": "mac", "main": "main", "sub": "sub",
    "gyoshonin": "行商人", "sease": "Sea", "sea": "Sea",
}


def mask(s, limit):
    return ID_RE.sub("ID省略", s or "")[:limit]


def parse_cases(today):
    text = open(CASES_MD, encoding="utf-8").read()
    cases = []
    for m in re.finditer(r"^### (C-\d+) (.+)$", text, re.M):
        start = m.end()
        nxt = text.find("\n### ", start)
        block = text[start:] if nxt < 0 else text[start:nxt]
        sm = re.search(r"- ステータス：(\w+)", block)
        if not sm or sm.group(1) == "close":
            continue
        status = sm.group(1)
        if status not in ("open", "research", "working", "pending"):
            raise ValueError(f"unknown status {status} in {m.group(1)}")
        sline_m = re.search(r"- ステータス：(.+)$", block, re.M)
        sline = sline_m.group(1) if sline_m else ""
        wm = re.search(r"（待ち先：(.+?)）", sline)
        wait = wm.group(1) if wm else None
        exempt = "対象外" in sline
        dm = re.search(r"期限：([^／]+)", sline)
        due = dm.group(1).strip()[:80] if dm else None
        due_date = None
        if due:
            ddm = re.search(r"(\d{4}-\d{2}-\d{2})", due)
            if ddm:
                due_date = datetime.strptime(ddm.group(1), "%Y-%m-%d").date()
        om = re.search(r"担当：([^／]+)", sline)
        owner = (om.group(1).strip() if om else "?")[:60]
        lm = re.search(r"最終更新：(\d{4}-\d{2}-\d{2})", sline)
        rm = re.search(r"登録：(\d{4}-\d{2}-\d{2})", block)
        if rm:
            registered = datetime.strptime(rm.group(1), "%Y-%m-%d").date()
        elif int(m.group(1)[2:]) >= 50:
            registered = datetime(2026, 12, 2).date()
        else:
            registered = datetime(2026, 12, 1).date()
        judgment = status == "pending" and bool(wait) and "ユーザー" in wait and not exempt
        elapsed = (today - registered).days if (judgment or exempt) else None
        nm = re.search(r"- 次の一手：(.+)$", block, re.M)
        cases.append({
            "caseId": m.group(1),
            "title": mask(m.group(2).strip(), 200),
            "status": status,
            "owner": owner,
            "waitFor": mask(wait, 120) if wait else None,
            "lastUpdated": lm.group(1) if lm else None,
            "elapsedDays": elapsed,
            "due": due,
            "nextAction": mask(nm.group(1).strip() if nm else "", 400),
            "judgment": judgment,
            "overdue": bool(due_date and due_date < today and not exempt
                            and not (due and due.startswith("無期限"))),
        })
    ids = [c["caseId"] for c in cases]
    if not cases or len(ids) != len(set(ids)):
        raise ValueError(f"case count/dup check failed: {len(cases)}")
    return cases


def parse_reply():
    r = json.load(open(REPLY, encoding="utf-8"))
    out = []
    for e in r.get("entries", []):
        out.append({"label": mask(e.get("label", ""), 200), "state": "active",
                    "createdAt": e.get("created_at"), "expiresAt": e.get("expires_at"),
                    "note": mask(e.get("handler", ""), 300)})
    for e in r.get("expired_unfired", []):
        out.append({"label": mask(e.get("label", ""), 200), "state": "expired",
                    "createdAt": e.get("created_at"), "expiresAt": e.get("expires_at"),
                    "note": mask(e.get("handler", ""), 300)})
    return out


def parse_activity(now):
    cutoff = now - timedelta(hours=48)
    events = []
    try:
        with open(QUEUE, encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                    ts = datetime.fromisoformat(ev["discord_ts"])
                except Exception:
                    continue
                if ts < cutoff:
                    continue
                author = SEAT_NAMES.get(ev.get("author", ""), ev.get("author", "?"))
                events.append({
                    "at": ts.astimezone(JST).strftime("%Y-%m-%d %H:%M"),
                    "seat": str(author)[:40],
                    "room": mask(ev.get("channel_name", "?"), 60),
                    "_ts": ts.timestamp(),
                })
    except FileNotFoundError:
        return [], [], None
    events.sort(key=lambda e: e["_ts"])
    events = events[-500:]
    seats = {}
    for e in events:
        s = seats.setdefault(e["seat"], {"seat": e["seat"], "lastAt": e["at"],
                                         "count1h": 0, "count24h": 0, "_last": e["_ts"]})
        s["lastAt"] = e["at"]
        s["_last"] = e["_ts"]
        if e["_ts"] >= (now - timedelta(hours=1)).timestamp():
            s["count1h"] += 1
        if e["_ts"] >= (now - timedelta(hours=24)).timestamp():
            s["count24h"] += 1
    seat_list = sorted(seats.values(), key=lambda s: -s["_last"])
    for s in seat_list:
        del s["_last"]
    log = [{k: e[k] for k in ("at", "seat", "room")} for e in reversed(events[-50:])]
    last_success = events[-1]["at"] if events else None
    return log, seat_list, last_success


def board_generated_at():
    try:
        head = open(BOARD_MD, encoding="utf-8").read(500)
        m = re.search(r"生成：([^\n／]+)", head)
        return m.group(1).strip()[:60] if m else "不明"
    except Exception:
        return "不明"


def h(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def save_state(st):
    if DRY:
        return
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False)
    os.replace(tmp, STATE)


def main():
    now = datetime.now(timezone.utc)
    today = now.astimezone(JST).date()
    st = load_state()
    try:
        cases = parse_cases(today)
        reply = parse_reply()
        activity_log, seat_activity, activity_last = parse_activity(now)
    except Exception as exc:
        st["fail_count"] = st.get("fail_count", 0) + 1
        wake = st["fail_count"] == 3
        save_state(st)
        print(json.dumps({"decision": "wake" if wake else "silent",
                          "reason": f"parse_failure:{exc}", "fail_count": st["fail_count"]},
                         ensure_ascii=False))
        return
    counts = {k: sum(1 for c in cases if c["status"] == k)
              for k in ("open", "research", "working", "pending")}
    snapshot = {
        "schemaVersion": 2,
        "generatedAt": now.astimezone(JST).strftime("%Y-%m-%d %H:%M JST"),
        "boardGeneratedAt": board_generated_at(),
        "totalOpen": len(cases),
        "counts": counts,
        "longestStaleDays": max([c["elapsedDays"] or 0 for c in cases] + [0]),
        "cases": cases,
        "replyWaits": reply,
        "activityLog": activity_log,
        "seatActivity": seat_activity,
        "activityLastAt": activity_last,
        "activityScopeNote": "Discord主要ルームの投稿のみ（全ルーム網羅ではない）。最終活動時刻であり稼働状態ではない。",
    }
    case_hash = h({"cases": cases, "replyWaits": reply})
    activity_hash = h({"seatActivity": seat_activity,
                       "log": activity_log[:10]})
    case_changed = case_hash != st.get("case_hash")
    activity_changed = activity_hash != st.get("activity_hash")
    last_wake = st.get("last_wake_at", 0)
    activity_due = activity_changed and (now.timestamp() - last_wake >= ACTIVITY_WAKE_MIN_SEC)
    # 集約JSONは常に最新化（原子置換＋前回分.bak）
    if not DRY:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        if os.path.exists(OUT):
            try:
                os.replace(OUT, OUT + ".bak")
            except Exception:
                pass
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, ensure_ascii=False)
        os.replace(tmp, OUT)
    decision = "wake" if (case_changed or activity_due) else "silent"
    reason = ("case_changed" if case_changed else
              "activity_changed" if activity_due else "no_change")
    if decision == "wake" and not DRY:
        st["last_wake_at"] = now.timestamp()
    st.update({"case_hash": case_hash, "activity_hash": activity_hash, "fail_count": 0})
    save_state(st)
    print(json.dumps({"decision": decision, "reason": reason,
                      "totalOpen": len(cases), "counts": counts,
                      "judgment": sum(1 for c in cases if c["judgment"]),
                      "overdue": sum(1 for c in cases if c["overdue"]),
                      "activityEvents": len(activity_log),
                      "seatsActive48h": len(seat_activity),
                      "snapshot": OUT}, ensure_ascii=False))


if __name__ == "__main__":
    main()
