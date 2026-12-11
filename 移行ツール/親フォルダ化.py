#!/usr/bin/env python3
"""親フォルダ化マイグレーション (v1 -> v2 配置)。

配置を次の形へ移す:
  旧: workspace/projects/<プロジェクト名_テーマ>/
  新: workspace/projects/<プロジェクト名>/<プロジェクト名_テーマ>/

同じプロジェクトのサイドチャットが、1つの親フォルダにまとまる。

やること:
  1. PROJECT_LIST.md からフォルダとプロジェクト名の対応を読む
  2. 各フォルダを親フォルダの中へ移動する
  3. PROJECT_LIST.md のフォルダ列を相対パスに書き換える
  4. 生きた文書 (MEMORY.md / AGENTS.md / 各 INDEX.md / hidden_files 配下 /
     github/REPO.md) のパス参照を書き換える。履歴文書と files/ 配下の
     成果物は当時の記録として触らない
  5. projects/ 直下に残ったプッシュ同期記録を、対応フォルダの隣
     (親フォルダ直下) へ移す
  6. 定期タスク定義など、スクリプトから書き換えられない場所に旧パスが
     残っていれば、一覧にして知らせる (手作業で更新する)

使い方:
  python3 親フォルダ化.py            # 予行演習 (何が起きるかだけ表示)
  python3 親フォルダ化.py --apply    # 実行

環境変数 MUSE_AUDIT_ROOT で workspace の場所を指定できる
(既定は ~/workspace)。何度実行しても安全で、移行済みのものは飛ばす。
標準ライブラリのみ。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(os.environ.get("MUSE_AUDIT_ROOT", Path.home() / "workspace")).resolve()
PROJECTS = ROOT / "projects"
LIST_FILE = PROJECTS / "PROJECT_LIST.md"
HOME = ROOT.parent
SYNC_SUFFIX = ".muse-github-snapshot-sync.json"


def parse_list() -> dict[str, str]:
    """フォルダ名 -> プロジェクト名。移行済み (相対パス) の行は除く。"""
    mapping: dict[str, str] = {}
    for line in LIST_FILE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| `([^`]+)` \| ([^|]+) \|", line)
        if not m:
            continue
        folder, name = m.group(1), m.group(2).strip()
        if "/" in folder:  # 移行済み、または _archive/
            continue
        mapping[folder] = name
    return mapping


def rewrite_refs(path: Path, mapping: dict[str, str], apply: bool) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    orig = text
    for folder, parent in mapping.items():
        for tail in ("/", "`", " ", "\n"):
            text = text.replace(f"projects/{folder}{tail}",
                                f"projects/{parent}/{folder}{tail}")
    if text != orig:
        if apply:
            path.write_text(text, encoding="utf-8")
        return True
    return False


def main() -> int:
    apply = "--apply" in sys.argv[1:]
    if not LIST_FILE.is_file():
        print(f"PROJECT_LIST.md がありません: {LIST_FILE}")
        return 1
    mapping = parse_list()
    if not mapping:
        print("移行対象がありません (移行済みか、一覧が空です)")
        return 0

    problems = []
    for folder, parent in sorted(mapping.items()):
        if not folder.startswith(parent + "_"):
            problems.append(
                f"{folder}: フォルダ名がプロジェクト名「{parent}」で始まって"
                "いません。プロジェクト名かフォルダ名を先に揃えてください")
        elif not (PROJECTS / folder).is_dir() and not (PROJECTS / parent / folder).is_dir():
            problems.append(f"{folder}: フォルダが実在しません")
    if problems:
        print("移行を止めました。次の不整合を先に直してください:")
        for p in problems:
            print(f"  - {p}")
        return 1

    mode = "実行" if apply else "予行演習 (--apply で実行)"
    print(f"=== 親フォルダ化マイグレーション ({mode}) ===")
    print(f"対象: {len(mapping)} フォルダ / "
          f"{len(set(mapping.values()))} プロジェクト")

    # 1. フォルダ移動
    moved = 0
    for folder, parent in sorted(mapping.items()):
        src, dst = PROJECTS / folder, PROJECTS / parent / folder
        if dst.exists():
            continue
        print(f"  移動: {folder} -> {parent}/{folder}")
        if apply:
            (PROJECTS / parent).mkdir(exist_ok=True)
            shutil.move(str(src), str(dst))
        moved += 1
    print(f"移動: {moved} 件")

    # 2. 一覧のフォルダ列
    text = LIST_FILE.read_text(encoding="utf-8")
    for folder, parent in mapping.items():
        text = text.replace(f"| `{folder}` |", f"| `{parent}/{folder}` |")
    if apply:
        LIST_FILE.write_text(text, encoding="utf-8")
    print("一覧: フォルダ列を相対パスに更新")

    # 3. 生きた文書の参照書き換え
    targets = [HOME / "MEMORY.md", HOME / "AGENTS.md"]
    for folder, parent in mapping.items():
        proj = PROJECTS / parent / folder
        if not proj.is_dir():
            proj = PROJECTS / folder  # 予行演習時は旧位置
        targets.append(proj / "INDEX.md")
        hidden = proj / "hidden_files"
        if hidden.is_dir():
            targets.extend(sorted(hidden.rglob("*.md")))
            targets.extend(sorted(hidden.rglob("*.json")))
        repo = proj / "github" / "REPO.md"
        if repo.exists():
            targets.append(repo)
    changed = [p for p in targets if p.is_file() and rewrite_refs(p, mapping, apply)]
    print(f"参照書き換え: {len(changed)} ファイル")

    # 4. 同期記録を親フォルダ直下へ
    for entry in sorted(PROJECTS.iterdir()):
        if entry.is_file() and entry.name.endswith(SYNC_SUFFIX):
            base = entry.name[: -len(SYNC_SUFFIX)]
            if base in mapping:
                dst = PROJECTS / mapping[base] / entry.name
                print(f"  同期記録: {entry.name} -> {mapping[base]}/")
                if apply:
                    shutil.move(str(entry), str(dst))

    # 5. 手作業が要る場所の検出 (定期タスク定義など)
    manual = []
    for base in (ROOT / "goals", ROOT / "cron.d"):
        if not base.is_dir():
            continue
        for f in base.rglob("*.md"):
            if "crons" not in f.parts and base.name == "goals":
                continue
            try:
                t = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            hits = [folder for folder in mapping if f"projects/{folder}/" in t]
            if hits:
                manual.append((f, hits))
    if manual:
        print("手作業で更新が要る定期タスク定義 (旧パスを含む):")
        for f, hits in manual:
            print(f"  - {f.relative_to(ROOT)}: {', '.join(hits)}")
        print("  保存済み定義はファイル編集では変わりません。"
              "定期タスクの更新手段で本文のパスを直してください。")

    print("完了" if apply else "予行演習おわり。実行するには --apply を付けてください")
    print("移行後はファイル監査を実行し、警告・エラーが無いことを確認してください。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
