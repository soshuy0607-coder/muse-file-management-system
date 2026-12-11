"""トークン予算制 (推奨追加システム: 監査ルール24)。

制度の実体 (スクリプト・状態・日次確認の定義) の記録としての整合を
見張り、スケジューラそのものは見張らない。日次確認の定義は、定期タスク
形式 (crons 配下) とフック形式 (hooks/definitions 配下) のどちらでも
よい。実体のどれか1つでもあれば採用済みとみなし、設定ファイルでオフに
されている場合は一切指摘しない。実体の欠落・無効化はエラー、状態の
鮮度切れは警告とする。
追加システム部品として自動発見で実行される (監査ルール.md 第8節)。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime

from audit_common import GOALS_DIR, HOME_DIR, ROOT, Results

ADDON = {"name": "トークン予算制", "order": 40}


def _disp(path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def _read(path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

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


def check(res: Results, ctx) -> None:
    _check_token_budget(res)
