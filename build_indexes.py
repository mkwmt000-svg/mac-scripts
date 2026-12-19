#!/usr/bin/env python3
"""ワークスペースの文書フォルダごとに INDEX.md を生成する。

使い方:
  python3 build_indexes.py              # 対象ルート全体を再生成
  python3 build_indexes.py <dir> [...]  # 指定フォルダ（と配下）だけ再生成

各 INDEX.md は「ファイル名 | 1行要約 | サイズ | 更新日」の一覧。
要約は md の最初の見出し、json のキー、csv のヘッダ、jsonl の行数などから機械的に作る。
手で編集しないこと（再生成で上書きされる）。
"""
import os, sys, json, csv, io

HOME = os.path.expanduser("~")
WS = os.path.join(HOME, "workspace")
ROOTS = [
    os.path.join(WS, "projects"),
    os.path.join(WS, "research"),
    os.path.join(WS, "ai-integrations"),
    os.path.join(WS, "custom-connectors"),
]
DOC_EXTS = {".md", ".txt", ".json", ".jsonl", ".csv", ".yaml", ".yml"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build", ".next"}
MAX_READ = 16384
MAX_ENTRIES = 1000


def summarize(path, ext):
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_READ)
        text = raw.decode("utf-8", errors="replace")
    except OSError:
        return "（読めず）"
    if ext == ".md":
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#"):
                return s.lstrip("#").strip()[:110]
            if s:
                return s[:110]
        return "（空）"
    if ext == ".json":
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                keys = list(data.keys())[:5]
                return "JSON dict: " + ", ".join(str(k) for k in keys)
            if isinstance(data, list):
                return f"JSON 配列 {len(data)}件"
            return "JSON"
        except Exception:
            return "JSON（先頭のみ読込）"
    if ext == ".jsonl":
        try:
            with open(path, "rb") as f:
                n = sum(1 for _ in f)
            return f"JSONL {n}行"
        except OSError:
            return "JSONL"
    if ext == ".csv":
        try:
            rdr = csv.reader(io.StringIO(text))
            header = next(rdr, [])
            return "CSV 列: " + ", ".join(header[:5])
        except Exception:
            return "CSV"
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:110]
    return "（空）"


def fmt_size(n):
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}MB"
    if n >= 1_000:
        return f"{n/1_000:.0f}KB"
    return f"{n}B"


def build_dir_index(dirpath):
    entries = []
    try:
        names = sorted(os.listdir(dirpath))
    except OSError:
        return False
    for name in names:
        if name == "INDEX.md":
            continue
        p = os.path.join(dirpath, name)
        if not os.path.isfile(p):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext not in DOC_EXTS:
            continue
        st = os.stat(p)
        import datetime
        mtime = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
        entries.append((name, summarize(p, ext), fmt_size(st.st_size), mtime))
    if not entries:
        return False
    subdirs = []
    for name in names:
        p = os.path.join(dirpath, name)
        if os.path.isdir(p) and name not in SKIP_DIRS and os.path.exists(os.path.join(p, "INDEX.md")):
            subdirs.append(name)
    lines = []
    rel = os.path.relpath(dirpath, HOME)
    lines.append(f"# INDEX — {rel}")
    lines.append("")
    lines.append("このフォルダの文書一覧（build_indexes.py で自動生成。手で編集しない）。")
    lines.append("")
    lines.append("| ファイル | 要約 | サイズ | 更新 |")
    lines.append("|---|---|---|---|")
    for name, summ, size, mtime in entries[:MAX_ENTRIES]:
        summ = summ.replace("|", "｜")
        lines.append(f"| {name} | {summ} | {size} | {mtime} |")
    if len(entries) > MAX_ENTRIES:
        lines.append(f"\n（他 {len(entries)-MAX_ENTRIES} 件は省略）")
    if subdirs:
        lines.append("")
        lines.append("サブフォルダ（各々に INDEX.md あり）: " + ", ".join(d + "/" for d in subdirs))
    out = os.path.join(dirpath, "INDEX.md")
    new = "\n".join(lines) + "\n"
    old = None
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            old = f.read()
    if old != new:
        with open(out, "w", encoding="utf-8") as f:
            f.write(new)
        return True
    return False


def walk(root):
    changed = 0
    for dirpath, dirnames, _filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if build_dir_index(dirpath):
            changed += 1
    return changed


def build_goals_index():
    goals_dir = os.path.join(WS, "goals")
    if not os.path.isdir(goals_dir):
        return False
    lines = ["# INDEX — workspace/goals", "",
             "ゴールごとの概要一覧（build_indexes.py で自動生成。手で編集しない）。", "",
             "| ゴール | GOAL.md の要約 | files/ の文書数 |", "|---|---|---|"]
    for slug in sorted(os.listdir(goals_dir)):
        gdir = os.path.join(goals_dir, slug)
        if not os.path.isdir(gdir):
            continue
        goal_md = os.path.join(gdir, "GOAL.md")
        summ = "（GOAL.md なし）"
        if os.path.exists(goal_md):
            summ = summarize(goal_md, ".md")
        fdir = os.path.join(gdir, "files")
        n = 0
        if os.path.isdir(fdir):
            n = sum(1 for _r, _d, fs in os.walk(fdir) for fn in fs
                    if os.path.splitext(fn)[1].lower() in DOC_EXTS)
        lines.append(f"| {slug} | {summ.replace('|','｜')} | {n} |")
    out = os.path.join(goals_dir, "INDEX.md")
    new = "\n".join(lines) + "\n"
    old = None
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            old = f.read()
    if old != new:
        with open(out, "w", encoding="utf-8") as f:
            f.write(new)
        return True
    return False


def build_master_index():
    lines = ["# INDEX — workspace 全体マップ", "",
             "集めた情報の在りかの一覧（build_indexes.py で自動生成。手で編集しない）。",
             "各エリアのフォルダには、そのフォルダ専用の INDEX.md がある。", "",
             "| エリア | 中身 | 索引 |", "|---|---|---|"]
    areas = [
        ("projects/", "プロジェクトごとの文書・データ（MT5検証、複数AI連携、音声、ドキュメント学習ほか）", "各フォルダの INDEX.md"),
        ("projects/mt5-review/multi-ai-coordination/", "複数AI連携の設計・台帳・無料Claude連携", "INDEX.md"),
        ("projects/mt5-review/multi-ai-coordination/application-exploration/", "収集アイディアの活用探索（アイテムA〜U）", "INDEX.md"),
        ("research/", "外部記事・投稿の収集メモ", "INDEX.md"),
        ("goals/", "ゴールごとの GOAL.md と成果物", "goals/INDEX.md"),
        ("ai-integrations/", "AI連携のルーティング規則など", "INDEX.md"),
        ("custom-connectors/", "自作コネクタの文書", "各フォルダの INDEX.md"),
        ("~/MEMORY.md", "長期記憶（要点と参照先）", "—"),
        ("~/memory/people/ ・ ~/memory/groups/", "人物・グループの記録", "各 INDEX.md"),
    ]
    for a, desc, idx in areas:
        lines.append(f"| {a} | {desc} | {idx} |")
    out = os.path.join(WS, "INDEX.md")
    new = "\n".join(lines) + "\n"
    old = None
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            old = f.read()
    if old != new:
        with open(out, "w", encoding="utf-8") as f:
            f.write(new)
        return True
    return False


def main():
    targets = sys.argv[1:]
    changed = 0
    if targets:
        for t in targets:
            t = os.path.abspath(os.path.expanduser(t))
            if os.path.isdir(t):
                changed += walk(t)
    else:
        for r in ROOTS:
            if os.path.isdir(r):
                changed += walk(r)
        if build_goals_index():
            changed += 1
        if build_master_index():
            changed += 1
    print(f"updated {changed} INDEX.md")


if __name__ == "__main__":
    main()
