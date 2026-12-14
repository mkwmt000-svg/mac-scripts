#!/usr/bin/env python3
"""Sync mac's custom skills to the shared Drive skill library.

Creates (once) the folder スキルライブラリ under Drive エージェント連携,
one subfolder per skill under ~/workspace/custom-skills/, uploads every
file (subfolders preserved), and (re)generates INDEX.md in the library.

Idempotent for folders: existing folders are reused by name. Files are
uploaded as new versions only when missing; re-running uploads duplicates,
so check the log. Intended to be run deliberately, not on a timer.
"""
import json
import subprocess
import sys
from pathlib import Path

CLI = "/opt/hatch/bin/hatch_gws_cli"
PARENT_ID = "1tor7lkkP_AQiWh5TuQQX-OCeqwy7zyzz"  # エージェント連携
LIBRARY_NAME = "スキルライブラリ"
SKILLS_DIR = Path.home() / "workspace/custom-skills"
INDEX_LOCAL = Path.home() / "workspace/projects/skill-library/INDEX.md"
FOLDER_MIME = "application/vnd.google-apps.folder"


def run(*args):
    out = subprocess.run([CLI, "drive", *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"{args[:3]} failed: {out.stderr or out.stdout}")
    # CLI appends retrieved_at; parse the JSON body
    text = out.stdout
    start = text.find("{")
    return json.loads(text[start:])


def find_child(parent_id, name, folder=None):
    q = f"'{parent_id}' in parents and name = '{name}' and trashed = false"
    if folder is True:
        q += f" and mimeType = '{FOLDER_MIME}'"
    res = run("files", "list", "--params", json.dumps({"q": q, "fields": "files(id,name,mimeType)"}))
    files = res.get("files", [])
    return files[0] if files else None


def ensure_folder(parent_id, name):
    found = find_child(parent_id, name, folder=True)
    if found:
        return found["id"], False
    res = run("files", "create", "--json", json.dumps(
        {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}))
    return res["id"], True


def upload(local_path: Path, parent_id, name=None):
    args = ["+upload", str(local_path), "--parent", parent_id]
    if name:
        args += ["--name", name]
    return run(*args)


def parse_yaml(skill_dir: Path):
    title, desc = "", ""
    y = skill_dir / "skill.yaml"
    if y.exists():
        for line in y.read_text(encoding="utf-8").splitlines():
            if line.startswith("title:"):
                title = line.split(":", 1)[1].strip().strip('"')
            elif line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip('"')
    return title, desc


def main():
    library_id, created = ensure_folder(PARENT_ID, LIBRARY_NAME)
    print(f"library id={library_id} created={created}")
    rows = []
    for skill_dir in sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()):
        name = skill_dir.name
        folder_id, _ = ensure_folder(library_id, name)
        files = sorted(f for f in skill_dir.rglob("*") if f.is_file())
        uploaded = 0
        for f in files:
            rel = f.relative_to(skill_dir)
            parent = folder_id
            for part in rel.parts[:-1]:
                parent, _ = ensure_folder(parent, part)
            if find_child(parent, f.name) is None:
                upload(f, parent)
                uploaded += 1
        title, desc = parse_yaml(skill_dir)
        import datetime
        mtime = max(f.stat().st_mtime for f in files)
        day = datetime.date.fromtimestamp(mtime).isoformat()
        rows.append((name, title, desc, len(files), day))
        print(f"{name}: {len(files)} files, {uploaded} uploaded")
    # INDEX.md
    lines = [
        "# スキルライブラリ 索引",
        "",
        "エージェント連携の共有スキル置き場。1スキル＝1フォルダで格納する。",
        "mac のスキルの正本は mac の ~/workspace/custom-skills/ で、ここはその共有写し。",
        "他の席が作ったスキルは、ここに置いたものが共有の正本になる（索引の作者欄に席名を書く）。",
        "",
        "| スキル名 | タイトル | 要約 | 作者 | ファイル数 | 更新日 |",
        "|---|---|---|---|---|---|",
    ]
    for name, title, desc, n, day in rows:
        summary = desc[:90] + ("…" if len(desc) > 90 else "")
        summary = summary.replace("|", "｜")
        lines.append(f"| {name} | {title} | {summary} | mac | {n} | {day} |")
    lines += [
        "",
        "## 追加・更新のルール（全席共通）",
        "- フォルダ名はスキル名（英小文字のスネークケース）。必須ファイルは SKILL.md と skill.yaml（name／title／description／category を書く）。",
        "- 追加・更新した席が、この INDEX.md に行を追加・更新する（要約は1行、作者は自分の席名）。",
        "- 他の席のスキルを上書き・削除しない。直したい時は作者の席へ連絡する。",
        "- トークン・パスワード等の秘密情報をスキルに含めない。",
        "- 文面の強さの使い分け：安全系スキルは強い命令文でよい。判断系スキルは理由（why）を書いて判断に委ねる。",
        "",
    ]
    INDEX_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    INDEX_LOCAL.write_text("\n".join(lines), encoding="utf-8")
    existing = find_child(library_id, "INDEX.md")
    if existing is None:
        upload(INDEX_LOCAL, library_id, name="INDEX.md")
        print("INDEX.md uploaded (new)")
    else:
        res = run("files", "update", "--params", json.dumps({"fileId": existing["id"]}),
                  "--upload", str(INDEX_LOCAL))
        print("INDEX.md updated")
    print(f"library_id={library_id}")


if __name__ == "__main__":
    main()
