"""鮮度・自己記述の警告 (監査ルール21)。

「メンテナンスが必要かもしれない」兆候を、警告レベルで知らせる。
直すかどうかは判断の側に残し、検知だけを機械が担う。
信号は、変わったものと変わっていないものの差で定義できる
ものだけに絞る。

- 文書内の自己整合: 宣言した文書 (ルール20と同じ宣言) の
  「全N項目・全N件」という主張と、文書内の最長の番号付き
  一覧の実数の照合。
- 構成の列挙と実態: プロジェクト INDEX の「フォルダ構成」に
  列挙された名前の実在と、監査ルール.md 第1節の部品一覧と
  実際の部品ファイルの集合の一致。
- 鮮度の乖離: プロジェクト直下の顔ぶれ (ファイル・フォルダの
  集合) が前回から変わったのに、INDEX.md の内容が変わって
  いない場合に警告する。内容の編集では鳴らない。
- 現行ポインタ: GitHub登録の同期元が、実在する配布版の中で
  最新版を指していない場合に警告する。
- 日付つき現況の経年: 「YYYY-MM-DD 時点」と書かれた記述が
  30日を超えたら見直し候補として警告する。ただし、その文書が
  プロジェクトの文書確認台帳 (hidden_files/文書確認台帳.md) に
  確認日つきで登録され、確認日が記述の日付以降かつ30日以内
  なら、確認済みとして警告しない。

トークン予算の整合 (監査ルール24) もこの部品が担う。制度の実体
(スクリプト・状態・日次確認の定義) の記録としての整合を見張り、
スケジューラそのものは見張らない。日次確認の定義は、定期タスク
形式 (crons 配下) とフック形式 (hooks/definitions 配下) の
どちらでもよい。実体のどれか1つでもあれば採用済みとみなし、
設定ファイルでオフにされている場合は一切指摘しない。実体の
欠落・無効化はエラー、状態の鮮度切れは警告とする。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from audit_common import AUDIT_DIR, GOALS_DIR, HOME_DIR, PROJECTS, ROOT, Results
from audit_refs import DECLARE_RE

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
    for project in _projects():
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
    _check_token_budget(res)


BUDGET_HOME = GOALS_DIR / "null" / "hidden_files"
BUDGET_SCRIPT_NAME = "token_budget.sh"
BUDGET_STATE_NAME = "token_budget_state.json"
BUDGET_SETTINGS_NAME = "token_budget_settings.json"
BUDGET_JOB_ID = "token-budget-daily"
HOOK_DEFS = HOME_DIR / "hooks" / "definitions"
CRON_ID_RE = re.compile(r"^id:\s*token-budget-daily\s*$", flags=re.MULTILINE)
CRON_ENABLED_RE = re.compile(r"^enabled:\s*(true|false)\s*$", flags=re.MULTILINE)


def _find_budget_cron() -> tuple[bool, bool]:
    """トークン予算の定期タスク定義を探し、(定義があるか, 有効か) を返す。

    定義ファイル名には時刻キーが含まれ変わりうるため、名前ではなく
    frontmatter の id で照合する (監査ルール第6節の論点への対応)。
    """
    crons = GOALS_DIR / "null" / "crons"
    if not crons.is_dir():
        return (False, False)
    for path in sorted(crons.rglob("*.md")):
        text = _read(path)
        if text is None or not text.startswith("---"):
            continue
        parts = text.split("---", 2)
        head = parts[1] if len(parts) > 1 else ""
        if CRON_ID_RE.search(head):
            m = CRON_ENABLED_RE.search(head)
            return (True, bool(m and m.group(1) == "true"))
    return (False, False)


def _find_budget_hook() -> tuple[bool, bool]:
    """トークン予算のフック定義を探し、(定義があるか, 有効か) を返す。

    フック定義は hooks/definitions/ 配下の JSON で、id が
    token-budget-daily のものを照合する。
    """
    if not HOOK_DEFS.is_dir():
        return (False, False)
    for path in sorted(HOOK_DEFS.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id") == BUDGET_JOB_ID:
            return (True, data.get("enabled") is True)
    return (False, False)


def _check_token_budget(res: Results) -> None:
    """トークン予算制の整合 (ルール24)。

    実体 (スクリプト・状態・日次確認の定義) のどれか1つでもあれば
    制度は採用済みとみなす。どれも無ければ未導入として素通りする。
    設定ファイル (token_budget_settings.json) の enabled が false
    ならオフとして一切指摘しない (利用者の明示設定が最優先)。
    日次確認の定義は定期タスク形式とフック形式のどちらでもよく、
    どちらか一方が有効ならよい。
    """
    script = BUDGET_HOME / BUDGET_SCRIPT_NAME
    state = BUDGET_HOME / BUDGET_STATE_NAME
    settings = BUDGET_HOME / BUDGET_SETTINGS_NAME
    cron_found, cron_enabled = _find_budget_cron()
    hook_found, hook_enabled = _find_budget_hook()

    enabled: bool | None = None
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("enabled"), bool):
                enabled = data["enabled"]
        except (OSError, ValueError):
            res.error(f"[予算] {_disp(settings)}: 設定ファイルが読めません")
    if enabled is False:
        return  # オフ
    adopted = (enabled is True or script.is_file() or state.is_file()
               or cron_found or hook_found)
    if not adopted:
        return  # 未導入

    if not script.is_file():
        res.error(f"[予算] {_disp(script)}: トークン予算のスクリプトがありません")
    state_date: date | None = None
    if not state.is_file():
        res.error(f"[予算] {_disp(state)}: トークン予算の状態ファイルがありません")
    else:
        try:
            data = json.loads(state.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "date" not in data or "mode" not in data:
                raise ValueError("必須キーがありません")
            state_date = date.fromisoformat(str(data["date"]))
        except (OSError, ValueError):
            res.error(f"[予算] {_disp(state)}: 状態ファイルの形式が不正です")
    if state_date is not None:
        age = (datetime.now().date() - state_date).days
        if age >= 2:
            res.warn(f"[予算] {_disp(state)}: 状態ファイルの日付が {age} 日前です"
                     " (日次確認が止まっている可能性)")
    mech_found = cron_found or hook_found
    mech_enabled = (cron_found and cron_enabled) or (hook_found and hook_enabled)
    if not mech_found:
        res.error("[予算] 日次確認の定義 (定期タスク定義またはフック定義、"
                  "id: token-budget-daily) がありません")
    elif not mech_enabled:
        res.error("[予算] 日次確認の定義が無効化されています (enabled: false)")
