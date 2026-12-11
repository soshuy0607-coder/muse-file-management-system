"""文書品質 (推奨追加システム: 監査ルール20・21)。

- 参照チェック (ルール20): 宣言した文書について、参照先パスの実在と、
  他の文書・コードに現れない名前への警告。書き手の誤認 (実在しない
  仕組みやファイルへの言及) に次回の監査で気づけるようにする。
  仕様上の語彙として書く参照などは、文書中の「参照チェック対象外：」
  の行に列挙して宣言できる。状態ファイルは実行時に生成されるため
  実在として扱う。
- 鮮度・自己記述 (ルール21): 「メンテナンスが必要かもしれない」兆候を
  警告レベルで知らせる。直すかどうかは判断の側に残し、検知だけを
  機械が担う。信号は、変わったものと変わっていないものの差で
  定義できるものだけに絞る (自己整合の主張と実数の照合、列挙と
  実態の一致、鮮度の乖離、現行ポインタ、日付つき現況の経年)。
  日付つき記述は、プロジェクトの文書確認台帳に確認日つきで登録
  されていれば、確認済みとして警告しない。

どちらも警告のみ。意味の正しさまでは確認しない。
追加システム部品として自動発見で実行される (監査ルール.md 第8節)。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from audit_common import AUDIT_DIR, GOALS_DIR, HOME_DIR, LIST_FILE, PROJECTS, ROOT, Results
from audit_cross import parse_project_list

ADDON = {"name": "文書品質", "order": 30}

DECLARE_RE = re.compile(r"^\s*参照チェック[:：]\s*対象\s*$", re.MULTILINE)
EXEMPT_RE = re.compile(r"参照チェック対象外[:：]\s*(.+)")
SPAN_RE = re.compile(r"`([^`\n]+)`")
TOKEN_RE = re.compile(r"[A-Z][A-Z0-9]*_[A-Z0-9_]+")
SKIP_CHARS = (" ", "<", ">", "*", "…", "#", "://", "{", "}")
EXTS = (".md", ".py", ".json", ".zip", ".txt", ".csv")
GENERATED = {"監査コード/.audit-state.json", "監査コード/.test-state.json"}
GENERATED_NAMES = {Path(g).name for g in GENERATED}
# システムが定める構造上のファイル名 (語彙として常に実在扱いにする)
STRUCTURAL_NAMES = {"INDEX.md", "chat.json", "PROJECT_LIST.md", "GOAL.md",
                    "REPO.md", "監査ルール.md"}


def _target_docs() -> list:
    docs = []
    rules = AUDIT_DIR / "監査ルール.md"
    if rules.is_file():
        docs.append(rules)
    if PROJECTS.is_dir():
        docs.extend(sorted(PROJECTS.rglob("*.md")))
    if GOALS_DIR.is_dir():
        docs.extend(sorted(GOALS_DIR.glob("*/GOAL.md")))
    return docs


def _corpus_texts() -> list:
    """名前参照の「他に現れるか」を判定する側の文書群。

    (パス, 本文) の一覧。テストコードは意図的な偽物を含むため
    入れない。配布版フォルダ内の文書は写しなので入れない。
    """
    texts = []

    def add(path) -> None:
        try:
            texts.append((path, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            pass

    add(AUDIT_DIR / "audit_file_storage.py")
    if (AUDIT_DIR / "checks").is_dir():
        for part in sorted((AUDIT_DIR / "checks").glob("*.py")):
            add(part)
    rules = AUDIT_DIR / "監査ルール.md"
    if rules.is_file():
        add(rules)
    if PROJECTS.is_dir():
        for doc in sorted(PROJECTS.rglob("*.md")):
            if any(part.startswith("配布版_v") for part in doc.parts):
                continue
            add(doc)
    if GOALS_DIR.is_dir():
        for goal_md in sorted(GOALS_DIR.glob("*/GOAL.md")):
            add(goal_md)
    for top in sorted(HOME_DIR.glob("*.md")):
        add(top)
    return texts


def _all_basenames() -> set:
    names = set()
    for base in (ROOT, HOME_DIR):
        if base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    names.add(path.name)
    return names


def _path_exists(span: str, doc_dir) -> bool:
    if span.startswith("~/"):
        return (HOME_DIR / span[2:]).exists()
    if span.startswith("workspace/"):
        rest = span[len("workspace/"):]
        return (ROOT / rest).exists() or rest in GENERATED
    if span in GENERATED:
        return True
    return any((base / span).exists() for base in (doc_dir, ROOT, HOME_DIR))


def _is_path_candidate(span: str) -> bool:
    if any(char in span for char in SKIP_CHARS):
        return False
    if "/" in span:
        return span.endswith(EXTS) or span.endswith("/")
    return span.endswith(EXTS)


def check_references(res: Results) -> None:
    """宣言した文書の参照チェック (パス参照と名前参照)。"""
    corpus = _corpus_texts()
    basenames = _all_basenames()
    for doc in _target_docs():
        try:
            text = doc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not DECLARE_RE.search(text):
            continue
        exemptions = set()
        for match in EXEMPT_RE.finditer(text):
            for item in re.split(r"[、,，\s]+", match.group(1).strip()):
                item = item.strip("`")
                if item:
                    exemptions.add(item)
        try:
            disp = doc.relative_to(ROOT).as_posix()
        except ValueError:
            disp = doc.name
        problems = 0
        for span in sorted(set(SPAN_RE.findall(text))):
            if span in exemptions or not _is_path_candidate(span):
                continue
            if "/" in span:
                found = _path_exists(span, doc.parent)
            else:
                found = (span in basenames or span in STRUCTURAL_NAMES
                         or span in GENERATED_NAMES)
            if not found:
                problems += 1
                res.warn(f"[参照] {disp}: 参照先が見つかりません: {span}")
        for token in sorted(set(TOKEN_RE.findall(text))):
            if token in exemptions:
                continue
            if not any(token in other for path, other in corpus if path != doc):
                problems += 1
                res.warn(f"[参照] {disp}: 他に現れない名前です: {token}")
        if problems == 0:
            res.ok(f"[参照] {disp}: 参照に問題なし")


CLAIM_RE = re.compile(r"全(\d+)(?:項目|件)")
NUMBERED_RE = re.compile(r"^(\d+)[.．]\s", flags=re.MULTILINE)
DATED_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*時点")
SYNC_RE = re.compile(r"^-\s*同期元[:：]\s*(.+)$", flags=re.MULTILINE)
DIST_RE = re.compile(r"配布版_v(\d+)\.(\d+)\.(\d+)$")
STALE_DAYS = 30
LEDGER_REL = Path("hidden_files") / "文書確認台帳.md"
CELL_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _disp(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _projects() -> list[Path]:
    if not PROJECTS.is_dir():
        return []
    return [p for p in sorted(PROJECTS.iterdir())
            if p.is_dir() and p.name != "_archive"]


def _check_self_counts(res: Results, doc: Path, text: str) -> None:
    claims = {int(n) for n in CLAIM_RE.findall(text)}
    if not claims:
        return
    numbers = [int(n) for n in NUMBERED_RE.findall(text)]
    longest = run = 0
    expect = 1
    for n in numbers:
        run = run + 1 if n == expect else (1 if n == 1 else 0)
        expect = n + 1
        longest = max(longest, run)
    if longest == 0:
        return
    for claim in sorted(claims):
        if claim != longest:
            res.warn(f"[鮮度] {_disp(doc)}: 「全{claim}」の主張と、文書内の"
                     f"項目数 {longest} が一致しません")


def _check_index_listing(res: Results, project: Path) -> None:
    text = _read(project / "INDEX.md")
    if text is None:
        return
    section = None
    current: list[str] = []
    for line in text.splitlines():
        if re.match(r"^#{1,4}\s", line):
            if section is not None:
                break
            if "フォルダ構成" in line:
                section = current
            continue
        if section is not None:
            section.append(line)
    if section is None:
        return
    tokens = []
    for line in section:
        if line.lstrip().startswith("- "):
            found = re.search(r"`([^`\n]+)`", line)
            if found:
                tokens.append(found.group(1))
    for token in sorted(set(tokens)):
        if token in (".", ".."):
            continue
        target = project / token
        ok = target.is_dir() if token.endswith("/") else target.exists()
        if not ok:
            res.warn(f"[鮮度] {project.name}: INDEX のフォルダ構成に載っている"
                     f" {token} が実在しません")


def _check_parts_list(res: Results) -> None:
    text = _read(AUDIT_DIR / "監査ルール.md")
    if text is None or "## 1." not in text or "## 2." not in text:
        return
    section = text.split("## 1.", 1)[1].split("## 2.", 1)[0]
    listed = set(re.findall(r"`([A-Za-z_]+\.py)`", section))
    actual = {"audit_file_storage.py"}
    for sub in ("checks", "tests"):
        folder = AUDIT_DIR / sub
        if folder.is_dir():
            actual |= {p.name for p in folder.glob("*.py")}
    for name in sorted(actual - listed):
        res.warn(f"[鮮度] 監査ルール.md 第1節の部品一覧に {name} が載っていません")
    for name in sorted(listed - actual):
        res.warn(f"[鮮度] 監査ルール.md 第1節の部品一覧にある {name} が実在しません")


def _check_divergence(res: Results, prev_bases: dict, cur_bases: dict) -> None:
    for rel, cur in cur_bases.items():
        prev = prev_bases.get(rel)
        if not prev or not cur:
            continue
        if set(prev.get("top", [])) == set(cur.get("top", [])):
            continue
        if prev.get("index") == cur.get("index"):
            name = rel.split("/")[-1]
            res.warn(f"[鮮度] {name}: プロジェクト直下の構成が変わりましたが"
                     f" INDEX.md は更新されていません (見直し候補)")


def _check_sync_pointer(res: Results, project: Path) -> None:
    repo_file = project / "github" / "REPO.md"
    text = _read(repo_file)
    if text is None:
        return
    match = SYNC_RE.search(text)
    if not match:
        return
    source = match.group(1).strip()
    dist = DIST_RE.search(source)
    if not dist:
        return
    current = tuple(int(x) for x in dist.groups())
    files_dir = project / "files"
    if not files_dir.is_dir():
        return
    versions = []
    for folder in files_dir.glob("配布版_v*"):
        found = DIST_RE.search(folder.name)
        if folder.is_dir() and found:
            versions.append((tuple(int(x) for x in found.groups()), folder.name))
    if not versions:
        return
    newest = max(versions)
    if newest[0] > current:
        res.warn(f"[鮮度] {project.name}: 同期元 ({source}) より新しい"
                 f"配布版 {newest[1]} があります")


def _load_confirmations(project: Path) -> dict[str, date]:
    """文書確認台帳から、対象文書ごとの最新の確認日を読み取る。

    台帳はプロジェクトの hidden_files/文書確認台帳.md に置く表で、
    1列目が対象文書 (プロジェクト相対パス)、3列目が確認日
    (セル内の最初の YYYY-MM-DD を読む)。同じ文書に複数の行が
    あれば最も新しい確認日を採る。台帳が読めない・行の形式が
    合わない場合はその行を無視する (登録なしとして扱い、
    警告側に倒す)。
    """
    text = _read(project / LEDGER_REL)
    found: dict[str, date] = {}
    if text is None:
        return found
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        target = cells[0].strip("`")
        match = CELL_DATE_RE.search(cells[2])
        if not target or not match:
            continue
        try:
            confirmed = date.fromisoformat(match.group(1))
        except ValueError:
            continue
        if target not in found or confirmed > found[target]:
            found[target] = confirmed
    return found


def _dated_warnings(res: Results, doc: Path, text: str,
                    confirmed: date | None, today: date) -> None:
    for found in sorted(set(DATED_RE.findall(text))):
        try:
            stated = date.fromisoformat(found)
        except ValueError:
            continue
        age = (today - stated).days
        if age <= STALE_DAYS:
            continue
        if (confirmed is not None and stated <= confirmed <= today
                and (today - confirmed).days <= STALE_DAYS):
            continue  # 確認台帳で確認済み (確認から30日は再確認不要)
        res.warn(f"[鮮度] {_disp(doc)}: 「{found} 時点」の記述が"
                 f" {age} 日経過しています (見直し候補)")


def _check_dated(res: Results) -> None:
    today = datetime.now().date()
    rules = AUDIT_DIR / "監査ルール.md"
    if rules.is_file():
        text = _read(rules)
        if text is not None:
            _dated_warnings(res, rules, text, None, today)
    archived: set[str] = set()
    list_text = _read(LIST_FILE)
    if list_text is not None:
        archived = {folder for folder, row in parse_project_list(list_text).items()
                    if row.get("status") == "アーカイブ"}
    for project in _projects():
        if project.name in archived:
            continue  # アーカイブ済みの日付つき記述は履歴であり、鮮度の対象外
        confirmations = _load_confirmations(project)
        for doc in sorted(project.rglob("*.md")):
            text = _read(doc)
            if text is None:
                continue
            rel = doc.relative_to(project).as_posix()
            _dated_warnings(res, doc, text, confirmations.get(rel), today)
    if GOALS_DIR.is_dir():
        for doc in sorted(GOALS_DIR.glob("*/GOAL.md")):
            text = _read(doc)
            if text is not None:
                _dated_warnings(res, doc, text, None, today)


def check_freshness(res: Results, prev_fps: dict, cur_fps: dict) -> None:
    """鮮度・自己記述の警告 (ルール21)。prev/cur は鮮度比較材料の対応表。"""
    rules = AUDIT_DIR / "監査ルール.md"
    declared = []
    if rules.is_file():
        declared.append(rules)
    for project in _projects():
        declared.extend(sorted(project.rglob("*.md")))
    if GOALS_DIR.is_dir():
        declared.extend(sorted(GOALS_DIR.glob("*/GOAL.md")))
    for doc in declared:
        text = _read(doc)
        if text is not None and DECLARE_RE.search(text):
            _check_self_counts(res, doc, text)
    for project in _projects():
        _check_index_listing(res, project)
        _check_sync_pointer(res, project)
    _check_parts_list(res)
    _check_divergence(res, prev_fps, cur_fps)
    _check_dated(res)


def check(res: Results, ctx) -> None:
    check_references(res)
    check_freshness(res, ctx.prev_fresh, ctx.new_fresh)
