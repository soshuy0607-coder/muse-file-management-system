"""監査コードのテストケース集。

各ケースは、検証用の小さな環境 (フィクスチャ) を組み立て、そこへ
現在の監査コードを複写して実行し、出力と終了コードを確かめる。
実データには依存しない (テストは再現可能であること)。

ケースの関数名がそのままケース名になる。各ケースは対象部品を
targets に持ち、実行係はその部品が変わったケースだけを再実行する。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[1]  # 監査コード/

INDEX_TEXT = """# テスト_サンプル

- プロジェクト名：テスト
- サイドチャット名：テスト_サンプル
- チャットID：chat-id-0001
- 担当ゴール：テストゴール（goal_test000000001）
"""

LIST_TEXT = """# プロジェクト一覧

| フォルダ | プロジェクト名 | チャット名 | チャットID | 担当ゴール | 状態 |
|---|---|---|---|---|---|
| `テスト/テスト_サンプル` | テスト | テスト_サンプル | chat-id-0001 | テストゴール（goal_test000000001） | 進行中 |
"""

GOAL_TEXT = """# テストゴール

Goal ID: goal_test000000001

担当プロジェクト：{テスト}
"""

AGENTS_TEXT = """# AGENTS.md (テスト用)

## 本棚の目次 (agents棚)
本棚フォルダ：本棚/agents
種別 | 題名 | 場所 | 要約 | 合図
本 | テスト本 | 本棚/agents/テスト本.md | テスト用の本 | テスト
"""

REPO_TEXT = """# GitHub登録

- リポジトリ：owner/test-repo
- URL：https://github.com/owner/test-repo
- 既定ブランチ：main
- 公開範囲：private
- 同期元：files
- 履歴：../../../監査コード
"""


class Ctx:
    """1ケース分の検証環境と、監査の実行係。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.workspace = self.home / "workspace"
        self.project = self.workspace / "projects" / "テスト" / "テスト_サンプル"
        self._build()

    def _build(self) -> None:
        ws = self.workspace
        audit_dir = ws / "監査コード"
        (audit_dir / "checks").mkdir(parents=True)
        (audit_dir / "audit_file_storage.py").write_bytes(
            (CODE_ROOT / "audit_file_storage.py").read_bytes())
        (audit_dir / "監査ルール.md").write_bytes(
            (CODE_ROOT / "監査ルール.md").read_bytes())
        for part in (CODE_ROOT / "checks").glob("*.py"):
            (audit_dir / "checks" / part.name).write_bytes(part.read_bytes())
        (audit_dir / ".git").mkdir()  # 履歴の照合先 (中身は空でよい)
        (audit_dir / "tests").mkdir()
        for part in (CODE_ROOT / "tests").glob("*.py"):
            (audit_dir / "tests" / part.name).write_bytes(part.read_bytes())
        (self.home / "AGENTS.md").write_text(AGENTS_TEXT, encoding="utf-8")
        shelf = self.home / "本棚" / "agents"
        shelf.mkdir(parents=True)
        (shelf / "テスト本.md").write_text("# テスト本\n", encoding="utf-8")
        (ws / "projects").mkdir()
        (ws / "projects" / "_archive").mkdir()
        (ws / "projects" / "PROJECT_LIST.md").write_text(LIST_TEXT, encoding="utf-8")
        for d in ("files", "inputs", "hidden_files"):
            (self.project / d).mkdir(parents=True)
        (self.project / "INDEX.md").write_text(INDEX_TEXT, encoding="utf-8")
        (self.project / "chat.json").write_text(
            json.dumps({"chat_name": "テスト_サンプル", "chat_id": "chat-id-0001"}),
            encoding="utf-8")
        goal_dir = ws / "goals" / "test-goal"
        goal_dir.mkdir(parents=True)
        (goal_dir / "GOAL.md").write_text(GOAL_TEXT, encoding="utf-8")
        named = goal_dir / "テストゴール"
        named.mkdir()
        os.symlink("../GOAL.md", named / "GOAL.md")

    def run(self, verbose: bool = False) -> tuple[int, str]:
        env = {**os.environ, "MUSE_AUDIT_ROOT": str(self.workspace)}
        argv = [sys.executable, str(self.workspace / "監査コード" / "audit_file_storage.py")]
        if verbose:
            argv.append("--verbose")
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env=env)
        return proc.returncode, proc.stdout + proc.stderr

    # --- 検証の小道具 ---
    def expect(self, problems: list[str], code: int, out: str,
               want_code: int, *needles: str) -> None:
        if code != want_code:
            problems.append(f"終了コードが {code} (期待: {want_code})")
        for needle in needles:
            if needle not in out:
                problems.append(f"出力に「{needle}」がありません")

    def add_github(self) -> Path:
        gh = self.project / "github"
        gh.mkdir()
        (gh / "REPO.md").write_text(REPO_TEXT, encoding="utf-8")
        return gh


# --- 正常系 ---

def case_healthy(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    if any(line.startswith("ERROR ") for line in out.splitlines()):
        problems.append("正常系なのに ERROR 行があります")
    return problems


# --- 入口まわり (直置き・監査構造・サイズ) ---

def case_root_loose_file(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.workspace / "loose.txt").write_text("x", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[直置き]")
    return problems


def case_projects_sync_record_ok(ctx: Ctx) -> list[str]:
    # 同期元がプロジェクトフォルダ自身の同期記録は親フォルダ直下が定位置
    problems: list[str] = []
    rec = ctx.project.parent / (ctx.project.name + ".muse-github-snapshot-sync.json")
    rec.write_text("[]", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    return problems


def case_projects_sync_record_stray(ctx: Ctx) -> list[str]:
    # 基名と一致するプロジェクトが無い同期記録もどきは従来どおり直置きエラー
    problems: list[str] = []
    rec = ctx.project.parent / "存在しない_プロジェクト.muse-github-snapshot-sync.json"
    rec.write_text("[]", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[直置き]")
    return problems


def case_agents_oversize(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    agents = ctx.home / "AGENTS.md"
    agents.write_text(agents.read_text(encoding="utf-8") + "あ" * 3100, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "WARN  [サイズ]")
    return problems


# --- プロジェクト単体 ---

def case_project_bad_name(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    ctx.project.rename(ctx.project.parent / "テストサンプル")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[命名]")
    return problems


def case_project_missing_dir(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "inputs").rmdir()
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[構成]")
    return problems


def case_project_stray_file(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "memo.txt").write_text("x", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[直置き]")
    return problems


def case_project_stray_dir(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "謎フォルダ").mkdir()
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "想定外のフォルダ")
    return problems


def case_project_symlink(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    os.symlink("INDEX.md", ctx.project / "files" / "link.md")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[想定外]")
    return problems


def case_index_missing_label(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    text = (ctx.project / "INDEX.md").read_text(encoding="utf-8")
    (ctx.project / "INDEX.md").write_text(
        text.replace("- チャットID：chat-id-0001\n", ""), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[INDEX]")
    return problems


def case_index_broken_encoding(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "INDEX.md").write_bytes(b"\xff\xfe broken")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[読込]")
    return problems


def case_chat_name_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    text = (ctx.project / "INDEX.md").read_text(encoding="utf-8")
    (ctx.project / "INDEX.md").write_text(
        text.replace("テスト_サンプル", "別の名前_テーマ"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[チャット名]")
    return problems


def case_chat_json_broken(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "chat.json").write_text("{invalid json", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "chat.json が読めません")
    return problems


def case_chat_json_broken_encoding(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "chat.json").write_bytes(b"\xff\xfe broken")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "chat.json が読めません")
    return problems


def case_ambiguous_filename(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "files" / "final.txt").write_text("x", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "WARN  [ファイル名]")
    return problems


# --- 一覧・ゴールとの照合 ---

def case_list_row_missing(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    text = (ctx.workspace / "projects" / "PROJECT_LIST.md").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if "テスト_サンプル" not in ln]
    (ctx.workspace / "projects" / "PROJECT_LIST.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[一覧]")
    return problems


def case_list_malformed_row(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    path = ctx.workspace / "projects" / "PROJECT_LIST.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        " | テストゴール（goal_test000000001） | 進行中 |", " | 進行中 |"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "行形式が想定と違います")
    return problems


def case_list_status_invalid(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    path = ctx.workspace / "projects" / "PROJECT_LIST.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        " | 進行中 |", " | 保留中 |"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "状態欄「保留中」")
    return problems


def case_list_archived_flag_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "chat.json").write_text(
        json.dumps({"chat_name": "テスト_サンプル", "chat_id": "chat-id-0001",
                    "archived": True}),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "archived=true が一覧の状態欄「進行中」と一致しません")
    return problems


def case_list_archived_flag_not_bool(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "chat.json").write_text(
        json.dumps({"chat_name": "テスト_サンプル", "chat_id": "chat-id-0001",
                    "archived": "yes"}),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "archived は真偽値でなければなりません")
    return problems


def case_list_archived_flag_ok(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "chat.json").write_text(
        json.dumps({"chat_name": "テスト_サンプル", "chat_id": "chat-id-0001",
                    "archived": False}),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    return problems


def case_list_archive_folder_status_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    dest = ctx.workspace / "projects" / "_archive" / "テスト_サンプル"
    ctx.project.rename(dest)
    path = ctx.workspace / "projects" / "PROJECT_LIST.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "`テスト/テスト_サンプル`", "`_archive/テスト_サンプル`"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "_archive 配下のプロジェクトの状態欄は「アーカイブ」")
    return problems


def case_goal_assignment_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    path = ctx.workspace / "projects" / "PROJECT_LIST.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "テストゴール（goal_test000000001）", "なし"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[ゴール]")
    return problems


def case_goal_dir_without_goalmd(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.workspace / "goals" / "ghost").mkdir()
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[ゴール構造]")
    return problems


def case_goal_named_folder_missing(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    named = ctx.workspace / "goals" / "test-goal" / "テストゴール"
    (named / "GOAL.md").unlink()
    named.rmdir()
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[ゴール構造]")
    return problems


# --- GitHub登録・リリース件数 ---

def case_github_url_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    # URL だけをずらす (リポジトリ欄は元のまま)
    (gh / "REPO.md").write_text(REPO_TEXT.replace(
        "https://github.com/owner/test-repo", "https://github.com/owner/other-repo"),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[GitHub]")
    return problems


def case_github_bad_visibility(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    (gh / "REPO.md").write_text(REPO_TEXT.replace("private", "社内"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[GitHub]")
    return problems


def case_github_stray_file(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    (gh / "memo.txt").write_text("x", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[GitHub]")
    return problems


def case_github_history_missing(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    (gh / "REPO.md").write_text(REPO_TEXT.replace("- 履歴：../../../監査コード\n", ""), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "「履歴：」の記載がありません")
    return problems


def case_github_history_not_a_repo(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    (gh / "REPO.md").write_text(REPO_TEXT.replace("- 履歴：../../../監査コード", "- 履歴：files"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "Git リポジトリではありません")
    return problems


def _set_pending(ctx: Ctx, count: int) -> None:
    ctx.add_github()
    items = "".join(f"- 改良{i}\n" for i in range(1, count + 1))
    (ctx.project / "hidden_files" / "リリース予定.md").write_text(
        "# リリース予定\n\n" + items, encoding="utf-8")


def case_release_pending_boundary(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _set_pending(ctx, 15)
    code, out = ctx.run(verbose=True)
    ctx.expect(problems, code, out, 0, "未配布の改良 15 件")
    if "WARN  [リリース]" in out:
        problems.append("15件ちょうどなのに警告が出ています")
    return problems


def case_release_pending_over(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _set_pending(ctx, 16)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "WARN  [リリース]")
    return problems


# --- 配布物の整合 ---

def _add_distribution(ctx: Ctx, version_text: str = "1.0.0", extra_file: bool = False) -> None:
    folder = ctx.project / "files" / "配布版_v1.0.0"
    folder.mkdir()
    (folder / "VERSION").write_text(version_text + "\n", encoding="utf-8")
    (folder / "CHANGELOG.md").write_text("## [1.0.0]\n\n- 初版\n", encoding="utf-8")
    (folder / "README.md").write_text("# 配布\n", encoding="utf-8")
    if extra_file:
        (folder / "EXTRA.md").write_text("x", encoding="utf-8")
    zpath = ctx.project / "files" / "テスト製品_v1.0.0.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for name in ("VERSION", "CHANGELOG.md", "README.md"):
            z.write(folder / name, f"配布版_v1.0.0/{name}")


def case_release_pending_broken_encoding(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    ctx.add_github()
    (ctx.project / "hidden_files" / "リリース予定.md").write_bytes(b"\xff\xfe broken")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[読込]")
    return problems


def _add_declared_doc(ctx: Ctx, body: str) -> None:
    (ctx.project / "hidden_files" / "メモ.md").write_text(body, encoding="utf-8")


def case_refs_missing_path(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_declared_doc(ctx, "# メモ\n\n参照チェック：対象\n\n参照は `存在しない場所/資料.md` です。\n")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "参照先が見つかりません")
    return problems


def case_refs_missing_name(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_declared_doc(ctx, "# メモ\n\n参照チェック：対象\n\n設定は MISSING_REFERENCE_TOKEN で決まります。\n")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "他に現れない名前です")
    return problems


def case_refs_exempt(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_declared_doc(ctx, "# メモ\n\n参照チェック：対象\n参照チェック対象外：存在しない場所/資料.md、MISSING_REFERENCE_TOKEN\n\n参照は `存在しない場所/資料.md` と MISSING_REFERENCE_TOKEN です。\n")
    code, out = ctx.run()
    if "参照先が見つかりません" in out or "他に現れない名前です" in out:
        problems.append("対象外に宣言した参照が警告されました")
    return problems


def case_refs_ok(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_declared_doc(ctx, "# メモ\n\n参照チェック：対象\n\n参照は `監査コード/checks/audit_common.py` と MUSE_AUDIT_ROOT です。\n")
    code, out = ctx.run()
    if "参照先が見つかりません" in out or "他に現れない名前です" in out:
        problems.append("実在する参照が警告されました")
    return problems


def case_size_total_over(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    body = "# MEMORY\n\n" + "".join("- これは短い項目です。要点だけを書きます。\n" for _ in range(700))
    (ctx.home / "MEMORY.md").write_text(body, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "総量が目安")
    return problems


def case_size_entry_over(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.home / "MEMORY.md").write_text("# MEMORY\n\n- " + "あ" * 3500 + "\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "長すぎる項目があります")
    return problems


MGMT_INDEX_TEXT = """# ファイル管理システム_監査システム管理

- プロジェクト名：ファイル管理システム
- サイドチャット名：ファイル管理システム_監査システム管理
- チャットID：chat-id-0002
- 担当ゴール：なし
"""


def case_size_autocopy(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    snap_dir = ctx.home / "本棚" / "MEMORYスナップショット"
    body = "# MEMORY\n\n" + "".join("- これは短い項目です。要点だけを書きます。\n" for _ in range(700))
    (ctx.home / "MEMORY.md").write_text(body, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "総量が目安", "自動コピーを保存しました")
    copies = list(snap_dir.glob("自動コピー_MEMORY_*.md")) if snap_dir.is_dir() else []
    if len(copies) != 1:
        problems.append(f"自動コピーが1件ではありません ({len(copies)}件)")
    elif copies[0].read_text(encoding="utf-8") != body:
        problems.append("自動コピーの内容が MEMORY.md と一致しません")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "自動コピーは保存済み（同一内容）")
    copies = list(snap_dir.glob("自動コピー_MEMORY_*.md")) if snap_dir.is_dir() else []
    if len(copies) != 1:
        problems.append(f"同一内容のコピーが重複しました ({len(copies)}件)")
    return problems


def _add_mgmt_project(ctx: Ctx) -> Path:
    proj = ctx.workspace / "projects" / "ファイル管理システム" / "ファイル管理システム_監査システム管理"
    for d in ("files", "inputs", "hidden_files"):
        (proj / d).mkdir(parents=True, exist_ok=True)
    (proj / "INDEX.md").write_text(MGMT_INDEX_TEXT, encoding="utf-8")
    (proj / "chat.json").write_text(
        json.dumps({"chat_name": "ファイル管理システム_監査システム管理",
                    "chat_id": "chat-id-0002"}), encoding="utf-8")
    list_path = ctx.workspace / "projects" / "PROJECT_LIST.md"
    if "chat-id-0002" not in list_path.read_text(encoding="utf-8"):
        list_path.write_text(
            LIST_TEXT + "| `ファイル管理システム/ファイル管理システム_監査システム管理` | ファイル管理システム | ファイル管理システム_監査システム管理 | chat-id-0002 | なし | 進行中 |\n",
            encoding="utf-8")
    return proj


def case_anchor_check(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    proj = _add_mgmt_project(ctx)
    hidden = proj / "hidden_files"
    snap_dir = ctx.home / "本棚" / "MEMORYスナップショット"
    snap_dir.mkdir(parents=True)
    (snap_dir / "2026-11-06_MEMORY圧縮前_全文.md").write_text(
        "# MEMORY\n\n- テスト項目：検証は D999 と D998 で確定し、"
        "goal_deadbeef42 と『消えた本』を扱う。\n", encoding="utf-8")
    (ctx.project / "hidden_files" / "保持メモ.md").write_text(
        "確定事項：D998 はこちらに残っている。\n", encoding="utf-8")
    (ctx.home / "MEMORY.md").write_text(
        "# MEMORY\n\n- 現在の項目だけが残っている。\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[痕跡]", "D999", "goal_deadbeef42")
    warn_lines = [ln for ln in out.splitlines() if "[痕跡]" in ln and "WARN" in ln]
    if any("D998" in ln for ln in warn_lines):
        problems.append("正の置き場に残っている D998 が欠落として警告されました")
    (hidden / "メモリ破棄台帳.md").write_text(
        "# メモリ破棄台帳\n\n## 登録\n\n"
        "- D999：テスト用のダミー（2026-11-06）\n"
        "- goal_deadbeef42：テスト用のダミー（2026-11-06）\n"
        "- 『消えた本』：テスト用のダミー（2026-11-06）\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "確認できました")
    if any("[痕跡]" in ln and "WARN" in ln for ln in out.splitlines()):
        problems.append("破棄台帳へ登録したのに痕跡の警告が残りました")
    return problems


def case_distribution_readme_version_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_distribution(ctx)
    dist = ctx.project / "files" / "配布版_v1.0.0"
    (dist / "README.md").write_text("# ファイル管理システム 配布版 v0.9.0\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "README の版表記")
    return problems


def case_refs_mention_not_declared(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n「参照チェック：対象」と宣言した文書だけが照合されます。\n\n- `存在しない.md` への参照\n", encoding="utf-8")
    code, out = ctx.run()
    if code != 0:
        problems.append(f"終了コードが {code} (期待: 0)")
    if "参照先が見つかりません" in out or "他に現れない名前です" in out:
        problems.append("宣言していない文書が参照チェックされました")
    return problems


def case_fresh_index_listing_missing(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    index = ctx.project / "INDEX.md"
    index.write_text(index.read_text(encoding="utf-8") + "\n## フォルダ構成\n\n- `files/` — 成果物\n- `存在しない/` — 説明\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "フォルダ構成に載っている")
    return problems


def case_fresh_self_count_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n参照チェック：対象\n\n全3項目あります。\n\n1. ひとつ\n2. ふたつ\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "主張と")
    return problems


def case_fresh_pointer_stale(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    gh = ctx.add_github()
    (gh / "REPO.md").write_text(REPO_TEXT.replace("- 同期元：files", "- 同期元：files/配布版_v1.0.0"), encoding="utf-8")
    for version in ("v1.0.0", "v1.1.0"):
        folder = ctx.project / "files" / f"配布版_{version}"
        folder.mkdir()
        (folder / "README.md").write_text("x", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "より新しい配布版")
    return problems


def case_fresh_stale_dated(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n現況（2020-01-01 時点）です。\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "2020-01-01")
    return problems


def case_fresh_dated_archived_project(ctx: Ctx) -> list[str]:
    # アーカイブ済みプロジェクトの日付つき記述は履歴として警告しない
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n現況（2020-01-01 時点）です。\n", encoding="utf-8")
    list_file = ctx.workspace / "projects" / "PROJECT_LIST.md"
    list_file.write_text(
        list_file.read_text(encoding="utf-8").replace("進行中", "アーカイブ"),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    if "2020-01-01" in out:
        problems.append("アーカイブ済みなのに鮮度警告が出ています")
    return problems


def _write_ledger(ctx: Ctx, confirmed: str) -> None:
    (ctx.project / "hidden_files" / "文書確認台帳.md").write_text(
        "# 文書確認台帳\n\n"
        "| 対象文書 | 更新日 | 確認日 | 確認結果 |\n"
        "|---|---|---|---|\n"
        f"| hidden_files/メモ.md | 2020-01-01 | {confirmed} | 確認した |\n",
        encoding="utf-8")


def case_fresh_dated_confirmed(ctx: Ctx) -> list[str]:
    from datetime import date
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n現況（2020-01-01 時点）です。\n", encoding="utf-8")
    _write_ledger(ctx, date.today().isoformat())
    code, out = ctx.run()
    if code != 0:
        problems.append(f"終了コードが {code} (期待: 0)")
    if "2020-01-01" in out:
        problems.append("確認台帳で確認済みの文書に鮮度警告が出ました")
    return problems


def case_fresh_dated_confirmation_stale(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.project / "hidden_files" / "メモ.md").write_text(
        "# メモ\n\n現況（2020-01-01 時点）です。\n", encoding="utf-8")
    _write_ledger(ctx, "2020-06-01")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "2020-01-01")
    return problems


def _add_budget(ctx: Ctx, *, state_date: str | None = None,
                cron_enabled: bool = True, settings: str | None = None,
                with_state: bool = True, with_cron: bool = True) -> None:
    goal_dir = ctx.workspace / "goals" / "null"
    hidden = goal_dir / "hidden_files"
    hidden.mkdir(parents=True)
    (goal_dir / "GOAL.md").write_text(
        "# nullゴール\n\nGoal ID: goal_null000000001\n\n担当プロジェクト：なし\n",
        encoding="utf-8")
    named = goal_dir / "nullゴール"
    named.mkdir()
    os.symlink("../GOAL.md", named / "GOAL.md")
    (hidden / "token_budget.sh").write_text("#!/bin/bash\n# テスト用\n", encoding="utf-8")
    if with_state:
        (hidden / "token_budget_state.json").write_text(
            json.dumps({"date": state_date, "mode": "NORMAL"}), encoding="utf-8")
    if with_cron:
        cron_dir = goal_dir / "crons" / "daily"
        cron_dir.mkdir(parents=True)
        (cron_dir / "token-budget-daily__daily@083742.md").write_text(
            "---\nid: token-budget-daily\ntitle: トークン予算の日次確認\n"
            f"enabled: {'true' if cron_enabled else 'false'}\n"
            "owner: goal:null\nmode: task\n---\n本文\n", encoding="utf-8")
    if settings is not None:
        (hidden / "token_budget_settings.json").write_text(settings, encoding="utf-8")


def case_budget_ok(ctx: Ctx) -> list[str]:
    from datetime import date
    problems: list[str] = []
    _add_budget(ctx, state_date=date.today().isoformat())
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    if "[予算]" in out:
        problems.append("揃っているのにトークン予算の指摘が出ました")
    return problems


def case_budget_missing_state(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_budget(ctx, with_state=False)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "状態ファイルがありません")
    return problems


def case_budget_stale_state(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_budget(ctx, state_date="2020-01-01")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "日次確認が止まっている可能性")
    return problems


def case_budget_disabled(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_budget(ctx, with_state=False, with_cron=False,
                settings='{"enabled": false}')
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    if "[予算]" in out:
        problems.append("オフ設定なのにトークン予算の指摘が出ました")
    return problems


def case_budget_cron_disabled(ctx: Ctx) -> list[str]:
    from datetime import date
    problems: list[str] = []
    _add_budget(ctx, state_date=date.today().isoformat(), cron_enabled=False)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "無効化されています")
    return problems


def _add_budget_hook(ctx: Ctx, enabled: bool) -> None:
    defs = ctx.home / "hooks" / "definitions"
    defs.mkdir(parents=True)
    (defs / "token-budget-daily.json").write_text(
        json.dumps({"id": "token-budget-daily", "enabled": enabled}),
        encoding="utf-8")


def case_budget_hook_ok(ctx: Ctx) -> list[str]:
    from datetime import date
    problems: list[str] = []
    _add_budget(ctx, state_date=date.today().isoformat(), with_cron=False)
    _add_budget_hook(ctx, True)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    if "[予算]" in out:
        problems.append("フック形式で揃っているのにトークン予算の指摘が出ました")
    return problems


def case_budget_hook_disabled(ctx: Ctx) -> list[str]:
    from datetime import date
    problems: list[str] = []
    _add_budget(ctx, state_date=date.today().isoformat(), with_cron=False)
    _add_budget_hook(ctx, False)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "無効化されています")
    return problems


def case_fresh_structure_divergence(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    ctx.run()  # 基準の状態を作る
    ctx.add_github()
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "構成が変わりましたが")
    return problems


def case_fresh_parts_list_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    doc = ctx.workspace / "監査コード" / "監査ルール.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace("`audit_shelf.py`", "`audit_shelf_OLD.py`", 1), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "部品一覧")
    return problems


def case_distribution_ok(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_distribution(ctx)
    code, out = ctx.run(verbose=True)
    ctx.expect(problems, code, out, 0, "[配布]")
    return problems


def case_distribution_version_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_distribution(ctx, version_text="9.9.9")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[配布]")
    return problems


def case_distribution_zip_mismatch(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _add_distribution(ctx, extra_file=True)
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[配布]")
    return problems


# --- 本棚 ---

def case_shelf_unregistered(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    (ctx.home / "本棚" / "agents" / "未登録.md").write_text("# 未登録\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[本棚]")
    return problems


# --- 増分監査 ---

def case_incremental_skip_and_carry(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[全件]")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "省略 1/1件")
    # 壊すと再検査されて検出される
    text = (ctx.project / "INDEX.md").read_text(encoding="utf-8")
    (ctx.project / "INDEX.md").write_text(
        text.replace("テスト_サンプル", "別の名前_テーマ"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[チャット名]")
    # 変化なしの次回は、再検査せずに問題が引き継がれる
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "前回検出・変化なしのため再検査を省略")
    # 直すと再検査されて解消する
    text = (ctx.project / "INDEX.md").read_text(encoding="utf-8")
    (ctx.project / "INDEX.md").write_text(
        text.replace("別の名前_テーマ", "テスト_サンプル"), encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    return problems


def case_incremental_state_corrupt(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0)
    state = ctx.workspace / "監査コード" / ".audit-state.json"
    state.write_text("garbage{", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[全件]")
    try:
        json.loads(state.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        problems.append("状態ファイルが作り直されていません")
    return problems


def case_incremental_code_change(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0)
    part = ctx.workspace / "監査コード" / "checks" / "audit_shelf.py"
    part.write_text(part.read_text(encoding="utf-8") + "\n# touch\n", encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "監査コードが変わったため")
    return problems



# --- 追加システム (宣言・台帳・自動発見: ルール25) ---

_BUILTIN_ADDONS = [
    ("本棚システム", "audit_shelf.py"),
    ("メモリ管理", "audit_memory.py"),
    ("GitHub配布管理", "audit_github.py"),
    ("文書品質", "audit_docs.py"),
    ("トークン予算制", "audit_budget.py"),
]

_SAMPLE_MODULE = """\"\"\"サンプル追加システム (テスト用)。\"\"\"
from __future__ import annotations
from audit_common import Results

ADDON = {"name": "サンプル", "order": 90}


def check(res: Results, ctx) -> None:
    res.ok("[サンプル] 部品が動いています")
"""


def _write_declaration(ctx: Ctx, name: str, kind: str, part: str,
                       missing: str = "エラー") -> None:
    decl_dir = ctx.project / "hidden_files" / "宣言"
    decl_dir.mkdir(parents=True, exist_ok=True)
    (decl_dir / f"{name}.md").write_text(
        f"# {name} 宣言\n\n"
        f"- 名前：{name}\n- 種別：{kind}\n- 監査部品：{part}\n"
        f"- 有効化の合図：常時\n- 必要な実体：テスト\n"
        f"- 欠落時の扱い：{missing}\n- 所有：テスト_サンプル\n",
        encoding="utf-8")


def _write_registry(ctx: Ctx, extra_rows: list[tuple[str, str]]) -> None:
    rows = [("ファイル監査システム本体", "本体")]
    rows += [(name, "推奨追加") for name, _ in _BUILTIN_ADDONS]
    rows += extra_rows
    lines = ["# 追加システム台帳", "",
             "| 名前 | 種別 | 実体の場所 | 有効化の合図 | 担当監査項目 | 所有 | 状態 |",
             "|---|---|---|---|---|---|---|"]
    for name, kind in rows:
        lines.append(f"| {name} | {kind} | テスト | 常時 | テスト | テスト_サンプル | 有効 |")
    (ctx.project / "hidden_files" / "追加システム台帳.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    for name, part in _BUILTIN_ADDONS:
        _write_declaration(ctx, name, "推奨追加", part)


def case_addon_discovery_ok(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [("サンプル", "独自追加")])
    _write_declaration(ctx, "サンプル", "独自追加", "audit_sample.py")
    (ctx.workspace / "監査コード" / "checks" / "audit_sample.py").write_text(
        _SAMPLE_MODULE, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "判定: 問題なし")
    code, out = ctx.run(verbose=True)
    ctx.expect(problems, code, out, 0, "[サンプル] 部品が動いています",
               "[追加システム] サンプル: 宣言と台帳が一致")
    return problems


def case_addon_undeclared_module(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [])
    (ctx.workspace / "監査コード" / "checks" / "audit_sample.py").write_text(
        _SAMPLE_MODULE, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "対応する宣言がありません")
    return problems


def case_addon_declaration_without_row(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [])
    _write_declaration(ctx, "サンプル", "独自追加", "なし")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "台帳に登録がありません")
    return problems


def case_addon_row_without_declaration(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [("サンプル", "独自追加")])
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "宣言がありません")
    return problems


def case_addon_missing_module(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [("サンプル", "独自追加"), ("予備", "独自追加")])
    _write_declaration(ctx, "サンプル", "独自追加", "audit_missing.py")
    _write_declaration(ctx, "予備", "独自追加", "audit_reserve.py",
                       missing="対象外")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "宣言の部品 audit_missing.py が")
    if "audit_reserve.py" in out and "ERROR" in out.split("audit_reserve.py")[0][-40:]:
        problems.append("対象外のはずの部品欠落がエラーになっています")
    return problems


def case_addon_per_project_carry(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_registry(ctx, [("サンプル", "独自追加")])
    _write_declaration(ctx, "サンプル", "独自追加", "audit_sample.py")
    module = _SAMPLE_MODULE.replace(
        "def check(res: Results, ctx) -> None:\n    res.ok(\"[サンプル] 部品が動いています\")",
        "def check_project(res: Results, ctx, project) -> None:\n"
        "    res.warn(f\"[サンプル] {project.name}: 合図があります\")")
    (ctx.workspace / "監査コード" / "checks" / "audit_sample.py").write_text(
        module, encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "WARN  [サンプル] テスト_サンプル")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0,
               "[サンプル] テスト_サンプル: 合図があります (前回検出・変化なしのため再検査を省略)")
    return problems



def case_parent_layout(ctx: Ctx) -> list[str]:
    # 親フォルダ直下のファイルと、親名で始まらない内側フォルダはエラー
    problems: list[str] = []
    (ctx.project.parent / "loose.txt").write_text("x", encoding="utf-8")
    stray = ctx.project.parent / "別の名前_テーマ"
    for d in ("files", "inputs", "hidden_files"):
        (stray / d).mkdir(parents=True)
    (stray / "INDEX.md").write_text(
        INDEX_TEXT.replace("テスト_サンプル", "別の名前_テーマ"), encoding="utf-8")
    (stray / "chat.json").write_text(
        json.dumps({"chat_name": "別の名前_テーマ", "chat_id": "chat-id-0009"}),
        encoding="utf-8")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "親フォルダ直下", "親フォルダ名「テスト」で始まっていません")
    return problems

# --- オンオフ細分化 (監査設定.json) ---

def _write_settings(ctx: Ctx, data) -> None:
    path = ctx.project / "hidden_files" / "監査設定.json"
    path.write_text(data if isinstance(data, str)
                    else json.dumps(data, ensure_ascii=False), encoding="utf-8")


def case_settings_system_disabled(ctx: Ctx) -> list[str]:
    # 本棚を壊しても、システムを無効化すれば対象外になり明示される
    problems: list[str] = []
    (ctx.home / "本棚" / "agents" / "未登録.md").write_text("# 未登録\n", encoding="utf-8")
    _write_settings(ctx, {"systems": {"本棚システム": False}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[設定] 本棚システム: 無効化中", "判定: 問題なし")
    if "ERROR  [本棚]" in out:
        problems.append("無効化したシステムのエラーが出ています")
    return problems


def case_settings_rule_off(ctx: Ctx) -> list[str]:
    # ルール8 (曖昧なファイル名) を無効化すると警告が抑制され明示される
    problems: list[str] = []
    (ctx.project / "files" / "final.txt").write_text("x", encoding="utf-8")
    _write_settings(ctx, {"rules": {"8": "off"}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[設定] ルール8: 無効化中")
    if "WARN  [ファイル名]" in out:
        problems.append("無効化したルールの警告が出ています")
    return problems


def case_settings_rule_warn_downgrade(ctx: Ctx) -> list[str]:
    # ルール9 (一覧照合) を警告へ降格するとエラーにならない
    problems: list[str] = []
    text = (ctx.workspace / "projects" / "PROJECT_LIST.md").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if "テスト_サンプル" not in ln]
    (ctx.workspace / "projects" / "PROJECT_LIST.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    _write_settings(ctx, {"rules": {"9": "warn"}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "WARN  [一覧]", "[設定] ルール9: 警告へ降格中")
    if "ERROR  [一覧]" in out:
        problems.append("降格したルールのエラーが出ています")
    return problems


def case_settings_exclusion(ctx: Ctx) -> list[str]:
    # 特定プロジェクトだけルール8の対象外にする (理由必須)
    problems: list[str] = []
    (ctx.project / "files" / "final.txt").write_text("x", encoding="utf-8")
    _write_settings(ctx, {"exclusions": [
        {"rule": 8, "project": "テスト_サンプル", "reason": "旧作品のため"}]})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "対象外 (理由: 旧作品のため)")
    if "WARN  [ファイル名]" in out:
        problems.append("除外したプロジェクトの警告が出ています")
    return problems


def case_settings_exclusion_no_reason(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_settings(ctx, {"exclusions": [{"rule": 8, "project": "テスト_サンプル"}]})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[設定]", "reason がありません")
    return problems


def case_settings_unknown_system(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_settings(ctx, {"systems": {"存在しないシステム": False}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[設定]", "知らないシステム名です")
    return problems


def case_settings_unknown_rule(ctx: Ctx) -> list[str]:
    problems: list[str] = []
    _write_settings(ctx, {"rules": {"99": "off"}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[設定]", "知らないルール番号です")
    return problems


def case_settings_broken_json(ctx: Ctx) -> list[str]:
    # 壊れた設定はエラーになり、設定は適用されない (問題が隠れない)
    problems: list[str] = []
    (ctx.project / "files" / "final.txt").write_text("x", encoding="utf-8")
    _write_settings(ctx, "{壊れたJSON")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 1, "[設定]", "WARN  [ファイル名]")
    return problems


def case_settings_change_forces_full(ctx: Ctx) -> list[str]:
    # 設定を変えると増分監査の省略をやり直す (全件監査に倒れる)
    problems: list[str] = []
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[全件]")
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "省略 1/1件")
    _write_settings(ctx, {"rules": {"8": "off"}})
    code, out = ctx.run()
    ctx.expect(problems, code, out, 0, "[全件]")
    return problems


# ケース名 -> (関数, 対象部品)。common は全ケース共通で暗黙に対象。
CASES: dict[str, tuple] = {
    "healthy": (case_healthy, ["check_project", "cross", "shelf", "entry", "state"]),
    "root_loose_file": (case_root_loose_file, ["entry"]),
    "projects_sync_record_ok": (case_projects_sync_record_ok, ["entry"]),
    "projects_sync_record_stray": (case_projects_sync_record_stray, ["entry"]),
    "agents_oversize": (case_agents_oversize, ["entry"]),
    "project_bad_name": (case_project_bad_name, ["check_project"]),
    "project_missing_dir": (case_project_missing_dir, ["check_project"]),
    "project_stray_file": (case_project_stray_file, ["check_project"]),
    "project_stray_dir": (case_project_stray_dir, ["check_project"]),
    "project_symlink": (case_project_symlink, ["check_project"]),
    "index_missing_label": (case_index_missing_label, ["check_project"]),
    "index_broken_encoding": (case_index_broken_encoding, ["check_project"]),
    "chat_name_mismatch": (case_chat_name_mismatch, ["check_project"]),
    "chat_json_broken": (case_chat_json_broken, ["check_project"]),
    "chat_json_broken_encoding": (case_chat_json_broken_encoding, ["check_project"]),
    "ambiguous_filename": (case_ambiguous_filename, ["check_project"]),
    "list_row_missing": (case_list_row_missing, ["cross"]),
    "list_malformed_row": (case_list_malformed_row, ["cross"]),
    "list_status_invalid": (case_list_status_invalid, ["cross", "entry"]),
    "list_archived_flag_mismatch": (case_list_archived_flag_mismatch, ["cross", "entry"]),
    "list_archived_flag_not_bool": (case_list_archived_flag_not_bool, ["cross", "entry"]),
    "list_archived_flag_ok": (case_list_archived_flag_ok, ["cross", "entry"]),
    "list_archive_folder_status_mismatch": (case_list_archive_folder_status_mismatch, ["cross", "entry"]),
    "goal_assignment_mismatch": (case_goal_assignment_mismatch, ["cross"]),
    "goal_dir_without_goalmd": (case_goal_dir_without_goalmd, ["entry"]),
    "goal_named_folder_missing": (case_goal_named_folder_missing, ["entry"]),
    "github_url_mismatch": (case_github_url_mismatch, ["github"]),
    "github_bad_visibility": (case_github_bad_visibility, ["github"]),
    "github_stray_file": (case_github_stray_file, ["github"]),
    "github_history_missing": (case_github_history_missing, ["github"]),
    "github_history_not_a_repo": (case_github_history_not_a_repo, ["github"]),
    "release_pending_boundary": (case_release_pending_boundary, ["github"]),
    "release_pending_over": (case_release_pending_over, ["github"]),
    "release_pending_broken_encoding": (case_release_pending_broken_encoding, ["github"]),
    "refs_missing_path": (case_refs_missing_path, ["docs"]),
    "refs_missing_name": (case_refs_missing_name, ["docs"]),
    "refs_exempt": (case_refs_exempt, ["docs"]),
    "refs_ok": (case_refs_ok, ["docs"]),
    "size_total_over": (case_size_total_over, ["memory"]),
    "size_entry_over": (case_size_entry_over, ["memory"]),
    "size_autocopy": (case_size_autocopy, ["memory"]),
    "anchor_check": (case_anchor_check, ["memory"]),
    "distribution_readme_version_mismatch": (case_distribution_readme_version_mismatch, ["github"]),
    "refs_mention_not_declared": (case_refs_mention_not_declared, ["docs"]),
    "fresh_index_listing_missing": (case_fresh_index_listing_missing, ["docs"]),
    "fresh_self_count_mismatch": (case_fresh_self_count_mismatch, ["docs"]),
    "fresh_pointer_stale": (case_fresh_pointer_stale, ["docs"]),
    "fresh_stale_dated": (case_fresh_stale_dated, ["docs"]),
    "fresh_dated_archived_project": (case_fresh_dated_archived_project, ["docs"]),
    "fresh_dated_confirmed": (case_fresh_dated_confirmed, ["docs"]),
    "fresh_dated_confirmation_stale": (case_fresh_dated_confirmation_stale, ["docs"]),
    "budget_ok": (case_budget_ok, ["budget"]),
    "budget_missing_state": (case_budget_missing_state, ["budget"]),
    "budget_stale_state": (case_budget_stale_state, ["budget"]),
    "budget_disabled": (case_budget_disabled, ["budget"]),
    "budget_cron_disabled": (case_budget_cron_disabled, ["budget"]),
    "budget_hook_ok": (case_budget_hook_ok, ["budget"]),
    "budget_hook_disabled": (case_budget_hook_disabled, ["budget"]),
    "fresh_structure_divergence": (case_fresh_structure_divergence, ["docs", "state"]),
    "fresh_parts_list_mismatch": (case_fresh_parts_list_mismatch, ["docs"]),
    "distribution_ok": (case_distribution_ok, ["github"]),
    "distribution_version_mismatch": (case_distribution_version_mismatch, ["github"]),
    "distribution_zip_mismatch": (case_distribution_zip_mismatch, ["github"]),
    "shelf_unregistered": (case_shelf_unregistered, ["shelf"]),
    "incremental_skip_and_carry": (case_incremental_skip_and_carry, ["state", "entry"]),
    "incremental_state_corrupt": (case_incremental_state_corrupt, ["state", "entry"]),
    "incremental_code_change": (case_incremental_code_change, ["state", "entry", "shelf"]),
    "addon_discovery_ok": (case_addon_discovery_ok, ["addons", "entry"]),
    "addon_undeclared_module": (case_addon_undeclared_module, ["addons"]),
    "addon_declaration_without_row": (case_addon_declaration_without_row, ["addons"]),
    "addon_row_without_declaration": (case_addon_row_without_declaration, ["addons"]),
    "addon_missing_module": (case_addon_missing_module, ["addons"]),
    "addon_per_project_carry": (case_addon_per_project_carry, ["addons", "state"]),
    "parent_layout": (case_parent_layout, ["entry"]),
    "settings_system_disabled": (case_settings_system_disabled, ["settings", "addons", "shelf"]),
    "settings_rule_off": (case_settings_rule_off, ["settings", "check_project"]),
    "settings_rule_warn_downgrade": (case_settings_rule_warn_downgrade, ["settings", "cross"]),
    "settings_exclusion": (case_settings_exclusion, ["settings", "check_project"]),
    "settings_exclusion_no_reason": (case_settings_exclusion_no_reason, ["settings"]),
    "settings_unknown_system": (case_settings_unknown_system, ["settings", "addons"]),
    "settings_unknown_rule": (case_settings_unknown_rule, ["settings"]),
    "settings_broken_json": (case_settings_broken_json, ["settings", "check_project"]),
    "settings_change_forces_full": (case_settings_change_forces_full, ["settings", "state", "entry"]),
}
