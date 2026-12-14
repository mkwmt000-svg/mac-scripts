#!/usr/bin/env python3
"""discord_batch.py - Discord の読み取り・投稿・検証を1回の実行でまとめて処理する。

会話の中で1件ずつ中継していた Discord 操作（複数ルーム読み取り、複数投稿、
投稿後の再読検証）を、JSON 計画で一括実行するためのツール。

使い方:
    python3 ~/workspace/tools/discord_batch.py plan.json
    cat plan.json | python3 ~/workspace/tools/discord_batch.py
    python3 ~/workspace/tools/discord_batch.py -        # 標準入力から読む

計画フォーマット:
    {"ops": [ <op>, <op>, ... ]}

op の種類:
    {"op": "read", "channel": "<channel_id>", "limit": 20, "as": "label"}
        チャンネルのメッセージ一覧を取得する（id / author username /
        timestamp / content 全文）。limit は任意（既定 20）。
    {"op": "post", "channel": "<channel_id>", "content": "...", "as": "label"}
        投稿し、直後に GET で再読して本文が完全一致するか検証する。
        結果に verify: true/false を含める（文字欠落対策のため必須）。
    {"op": "get", "channel": "<channel_id>", "message": "<message_id>", "as": "label"}
        単一メッセージを取得する。

    "as" は任意のラベルで、結果の対応付けに使う（省略時は op 番号）。

計画の例:
    {"ops": [
      {"op": "read", "channel": "1570434226984321285", "limit": 5, "as": "trade"},
      {"op": "read", "channel": "1579296203303161856", "limit": 5, "as": "ops"},
      {"op": "post", "channel": "1574960558002667521",
       "content": "テスト投稿", "as": "post1"},
      {"op": "get", "channel": "1574960558002667521",
       "message": "1579300000000000000", "as": "one"}
    ]}

出力:
    結果を JSON で標準出力へ出す。
    {"results": [
      {"as": "...", "op": "read", "ok": true, "channel": "...",
       "count": 5, "messages": [{"id": "...", "author": "...",
       "timestamp": "...", "content": "..."}, ...]},
      {"as": "...", "op": "post", "ok": true, "channel": "...",
       "message_id": "...", "verify": true},
      {"as": "...", "op": "read", "ok": false, "channel": "...",
       "error": "..."}
    ]}
    1つの op が失敗しても残りは続行し、失敗は ok: false + error として
    記録する（全体は落とさない）。
"""

import json
import sys

sys.path.insert(0, "/home/hatch/workspace/custom-connectors/custom.discord/bin")
from discord_api import call  # noqa: E402  call(method, path, payload) 位置引数形式


def op_read(op):
    channel = op["channel"]
    limit = int(op.get("limit", 20))
    msgs = call("GET", f"/channels/{channel}/messages?limit={limit}")
    out = []
    for m in msgs:
        out.append({
            "id": m.get("id"),
            "author": (m.get("author") or {}).get("username"),
            "timestamp": m.get("timestamp"),
            "content": m.get("content"),
        })
    return {"count": len(out), "messages": out}


def op_post(op):
    channel = op["channel"]
    content = op["content"]
    m = call("POST", f"/channels/{channel}/messages", {"content": content})
    mid = m.get("id")
    verify = False
    if mid:
        r = call("GET", f"/channels/{channel}/messages/{mid}")
        verify = (r.get("content") == content)
    return {"message_id": mid, "verify": verify}


def op_get(op):
    channel = op["channel"]
    message = op["message"]
    m = call("GET", f"/channels/{channel}/messages/{message}")
    return {"message": {
        "id": m.get("id"),
        "author": (m.get("author") or {}).get("username"),
        "timestamp": m.get("timestamp"),
        "content": m.get("content"),
    }}


HANDLERS = {"read": op_read, "post": op_post, "get": op_get}


def run(plan):
    results = []
    for i, op in enumerate(plan.get("ops", [])):
        label = op.get("as", f"op{i}")
        kind = op.get("op")
        base = {"as": label, "op": kind, "channel": op.get("channel")}
        try:
            handler = HANDLERS.get(kind)
            if handler is None:
                raise ValueError(f"unknown op: {kind}")
            res = handler(op)
            base.update(res)
            base["ok"] = True
            # post は verify が false なら ok でも失敗として分かるよう明示する
            if kind == "post" and not res.get("verify"):
                base["ok"] = False
                base["error"] = "post verify failed: re-read content mismatch"
        except (Exception, SystemExit) as e:  # discord_api は SystemExit を投げる
            base["ok"] = False
            base["error"] = f"{type(e).__name__}: {e}"
        results.append(base)
    return {"results": results}


def main():
    if len(sys.argv) > 1 and sys.argv[1] != "-":
        with open(sys.argv[1], encoding="utf-8") as fh:
            plan = json.load(fh)
    else:
        plan = json.load(sys.stdin)
    print(json.dumps(run(plan), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
