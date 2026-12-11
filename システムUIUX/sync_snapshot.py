"""システムUI/UX生成。

ワークスペースの構成・台帳・監査結果を自動認識してスナップショット
JSONに集約し、閲覧プログラム（viewer_template.html）に埋め込んだ
単一HTMLを生成する。生成したHTMLを開くだけで確認できる。
サーバーもスペースも不要。標準ライブラリのみ。

使い方: python3 sync_snapshot.py [--no-audit] [--out PATH]
        [--viewer-out PATH] [--no-viewer]
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HOME = Path.home()
WORKSPACE = HOME / "workspace"
PROJECTS = WORKSPACE / "projects"
GOALS = WORKSPACE / "goals"

TEXT_EXTS = {
    ".md", ".txt", ".json", ".py", ".js", ".ts", ".html", ".css",
    ".yaml", ".yml", ".toml", ".sh", ".csv", ".xml", ".ini", ".cfg",
}
INLINE_LIMIT = 32 * 1024          # 1ファイルの本文埋め込み上限
INLINE_TOTAL_LIMIT = 4 * 1024 * 1024
CHILDREN_LIMIT = 40              # 1フォルダに列挙する子の上限
DEPTH_LIMIT = 4
COLLAPSE_DIRS = {".git", "venv", ".venv", "node_modules", "__pycache__"}

_inline_total = 0


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _maybe_text(path: Path, size: int, priority: bool = False) -> str | None:
    global _inline_total
    if size > INLINE_LIMIT and not priority:
        return None
    if path.suffix.lower() not in TEXT_EXTS and path.name not in {".gitignore"}:
        return None
    if _inline_total + size > INLINE_TOTAL_LIMIT and not priority:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    _inline_total += len(text.encode("utf-8"))
    return text


def scan_tree(path: Path, depth: int = 0) -> dict:
    """フォルダを再帰的に走査し、件数・容量・更新時刻と子の一覧を返す。"""
    node: dict = {"name": path.name, "type": "dir", "bytes": 0, "files": 0,
                  "mtime": None, "children": []}
    try:
        entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name))
    except OSError:
        return node
    latest = 0.0
    listed = 0
    for entry in entries:
        try:
            st = entry.stat()
        except OSError:
            continue
        if entry.is_dir() and not entry.is_symlink():
            child = scan_tree(entry, depth + 1) if depth < DEPTH_LIMIT else None
            if child is None or entry.name in COLLAPSE_DIRS:
                sub = _dir_stats(entry)
                child = {"name": entry.name, "type": "dir", "collapsed": True,
                         "bytes": sub[0], "files": sub[1],
                         "mtime": _iso(sub[2]) if sub[2] else None}
            node["bytes"] += child["bytes"]
            node["files"] += child["files"]
            latest = max(latest, st.st_mtime)
            if listed < CHILDREN_LIMIT:
                node["children"].append(child)
                listed += 1
        elif entry.is_file() or entry.is_symlink():
            size = st.st_size if entry.is_file() else 0
            node["bytes"] += size
            node["files"] += 1
            latest = max(latest, st.st_mtime)
            if listed < CHILDREN_LIMIT:
                child = {"name": entry.name, "type": "file", "bytes": size,
                         "mtime": _iso(st.st_mtime)}
                text = _maybe_text(entry, size)
                if text is not None:
                    child["text"] = text
                node["children"].append(child)
                listed += 1
    if len(entries) > listed:
        node["truncated"] = len(entries) - listed
    node["mtime"] = _iso(latest) if latest else None
    return node


def _dir_stats(path: Path) -> tuple[int, int, float]:
    total = count = 0
    latest = 0.0
    for p in path.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                st = p.stat()
                total += st.st_size
                count += 1
                latest = max(latest, st.st_mtime)
        except OSError:
            continue
    return total, count, latest


def parse_project_list() -> dict[str, dict]:
    entries: dict[str, dict] = {}
    list_file = PROJECTS / "PROJECT_LIST.md"
    if not list_file.is_file():
        return entries
    for line in list_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] in ("フォルダ", "") or set(cells[0]) <= {"-", " "}:
            continue
        if len(cells) != 6:
            continue
        folder = cells[0].strip("`").rstrip("/")
        goals = []
        for m in re.finditer(r"([^（；]+)（(goal_[0-9a-f]+)）", cells[4]):
            goals.append({"name": m.group(1).strip(), "id": m.group(2)})
        entries[folder] = {"name": cells[1], "chat": cells[2],
                           "chat_id": cells[3], "goals": goals,
                           "status": cells[5]}
    return entries


def parse_registry() -> list[dict]:
    systems: list[dict] = []
    registry = None
    for cand in sorted(PROJECTS.glob("*/*/hidden_files/追加システム台帳.md")):
        registry = cand
        break
    if registry is None:
        return systems
    declarations: dict[str, str] = {}
    for decl in PROJECTS.glob("*/*/hidden_files/宣言/*.md"):
        text = decl.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^- 名前：(.+)$", text, flags=re.MULTILINE)
        if m:
            declarations[m.group(1).strip()] = text
    for line in registry.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] in ("名前", "") or set(cells[0]) <= {"-", " "} or len(cells) != 7:
            continue
        systems.append({
            "name": cells[0], "kind": cells[1], "location": cells[2],
            "signal": cells[3], "rules": cells[4], "owner": cells[5],
            "status": cells[6],
            "declaration": declarations.get(cells[0]),
        })
    return systems


def run_audit() -> dict:
    audit = WORKSPACE / "監査コード" / "audit_file_storage.py"
    result: dict = {"ok": None, "warn": None, "error": None,
                    "run_at": _iso(datetime.now().timestamp()),
                    "findings": []}
    if not audit.is_file():
        return result
    proc = subprocess.run([sys.executable, str(audit)],
                          capture_output=True, text=True, encoding="utf-8")
    for line in proc.stdout.splitlines():
        m = re.match(r"--- OK (\d+) / WARN (\d+) / ERROR (\d+)", line)
        if m:
            result["ok"], result["warn"], result["error"] = (
                int(m.group(1)), int(m.group(2)), int(m.group(3)))
        elif line.startswith(("WARN  ", "ERROR ")):
            level = "warn" if line.startswith("WARN") else "error"
            text = line[6:].strip()
            pm = re.search(r"projects/[^/]+/([^/]+)/", text)
            result["findings"].append({
                "level": level, "text": text,
                "project": pm.group(1) if pm else None})
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-audit", action="store_true")
    parser.add_argument("--out", default=None)
    parser.add_argument("--viewer-out", default=None)
    parser.add_argument("--no-viewer", action="store_true")
    args = parser.parse_args()

    listed = parse_project_list()
    audit = {"ok": None, "warn": None, "error": None, "run_at": None,
             "findings": []} if args.no_audit else run_audit()
    findings_by_project: dict[str, list] = {}
    for f in audit["findings"]:
        if f["project"]:
            findings_by_project.setdefault(f["project"], []).append(f)

    projects = []
    total_bytes = total_files = 0
    if PROJECTS.is_dir():
        folders = [inner for parent in sorted(PROJECTS.iterdir())
                   if parent.is_dir() and parent.name != "_archive"
                   for inner in sorted(parent.iterdir()) if inner.is_dir()]
        for folder in folders:
            tree = scan_tree(folder)
            total_bytes += tree["bytes"]
            total_files += tree["files"]
            index = folder / "INDEX.md"
            info = listed.get(f"{folder.parent.name}/{folder.name}", {})
            projects.append({
                "folder": folder.name,
                "parent": folder.parent.name,
                "path": f"projects/{folder.parent.name}/{folder.name}",
                "name": info.get("name", folder.name),
                "chat": info.get("chat"),
                "chat_id": info.get("chat_id"),
                "status": info.get("status", "不明"),
                "goals": info.get("goals", []),
                "bytes": tree["bytes"], "files": tree["files"],
                "mtime": tree["mtime"],
                "findings": findings_by_project.get(folder.name, []),
                "index_text": _maybe_text(index, index.stat().st_size,
                                          priority=True) if index.is_file() else None,
                "tree": tree,
            })

    goals = []
    if GOALS.is_dir():
        for slug_dir in sorted(p for p in GOALS.iterdir() if p.is_dir()):
            goal_md = slug_dir / "GOAL.md"
            if not goal_md.is_file():
                continue
            text = _maybe_text(goal_md, goal_md.stat().st_size, priority=True)
            name = slug_dir.name
            gid = None
            if text:
                m = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
                if m:
                    name = m.group(1).strip()
                m = re.search(r"Goal ID: (\S+)", text)
                if m:
                    gid = m.group(1)
            gbytes, gfiles, gmtime = _dir_stats(slug_dir)
            goals.append({
                "slug": slug_dir.name, "name": name, "id": gid,
                "bytes": gbytes, "files": gfiles,
                "mtime": _iso(gmtime) if gmtime else None, "goal_text": text,
                "projects": [p["folder"] for p in projects
                             if any(g["id"] == gid for g in p["goals"])],
            })

    roots = {}
    for label, path in [("監査コード", WORKSPACE / "監査コード"),
                        ("出典監査コード", WORKSPACE / "出典監査コード"),
                        ("本棚", HOME / "本棚")]:
        if path.is_dir():
            roots[label] = scan_tree(path)
    always = []
    for name in ("AGENTS.md", "MEMORY.md", "USER.md", "SOUL.md",
                 "IDENTITY.md", "TOOLS.md", "PROACTIVE_PREFERENCES.md"):
        p = HOME / name
        if p.is_file():
            always.append({"name": name, "bytes": p.stat().st_size,
                           "mtime": _iso(p.stat().st_mtime),
                           "text": _maybe_text(p, p.stat().st_size,
                                               priority=True)})

    snapshot = {
        "generated_at": _iso(datetime.now().timestamp()),
        "audit": audit,
        "totals": {"projects": len(projects), "goals": len(goals),
                   "bytes": total_bytes, "files": total_files},
        "systems": parse_registry(),
        "projects": projects,
        "goals": goals,
        "roots": roots,
        "always_loaded": always,
    }
    out = Path(args.out) if args.out else (
        Path(__file__).resolve().parents[2]
        / "hidden_files" / "システムUIUX_snapshot.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, ensure_ascii=False)
    out.write_text(payload, encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB, "
          f"projects={len(projects)} goals={len(goals)} "
          f"systems={len(snapshot['systems'])} "
          f"audit OK={audit['ok']} WARN={audit['warn']} ERROR={audit['error']})")
    if not args.no_viewer:
        template = Path(__file__).resolve().parent / "viewer_template.html"
        b64 = base64.b64encode(
            gzip.compress(payload.encode("utf-8"))).decode("ascii")
        html = template.read_text(encoding="utf-8").replace(
            "__SNAPSHOT_B64__", b64)
        viewer = Path(args.viewer_out) if args.viewer_out else (
            out.parent / "システムUIUX.html")
        viewer.write_text(html, encoding="utf-8")
        print(f"wrote {viewer} ({viewer.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
