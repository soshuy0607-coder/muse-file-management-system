"""オンオフ細分化の設定 (監査設定.json) の読み取りと結果への適用。

外部利用者の部分利用 (部品取り) に対応するため、監査のオンオフを
3層の粒度で切り替えられるようにする (設計は管理プロジェクトの
オンオフ細分化_設計.md、仕様は監査ルール.md 第8節):

1. システム単位: "systems": {システム名: false} で追加システムを
   無効化する。無効なシステムの部品は実行せず、宣言・台帳の照合
   (ルール25) でも対象外とする。
2. 監査項目単位: "rules": {"20": "warn", "21": "off"} で
   ルール番号ごとに無効化・警告への降格を指定する。指摘への
   ルール番号の付与はタグ→番号の対応表 (rule_of) で吸収し、
   既存の指摘文は変えない。
3. 対象範囲: "exclusions": [{"rule": 21, "project": 名前,
   "reason": 理由}] で特定プロジェクトだけを項目の対象外にする。
   理由は必須。

設定ファイルの置き場は管理プロジェクトの hidden_files/監査設定.json
(projects/*/*/hidden_files/ から探す。台帳と同じ探し方)。
無ければ全て有効で、現行と同一結果になる。形式不正・知らない
システム名・知らないルール番号は監査エラーにして設定の腐敗を
検出する。無効化・降格・除外は結果に明示し、黙って消えない。

制御は結果の集計側 (Results) に寄せ、各チェックの実装には触らない。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from audit_common import PROJECTS, Results

SETTINGS_NAME = "監査設定.json"
RULE_MIN, RULE_MAX = 1, 25
RULE_MODES = ("on", "warn", "off")

# タグ → ルール番号の対応表。タグだけでは決まらないもの
# (直置き・構成・サイズ) は rule_of の中で文面から振り分ける。
_TAG_RULES = {
    "命名": 3, "INDEX": 6, "チャット名": 7, "ファイル名": 8,
    "一覧": 9, "ゴール": 10, "ゴール表記": 11, "ゴール構造": 12,
    "監査構造": 13, "本棚": 15, "GitHub": 16, "リリース": 17,
    "想定外": 18, "配布": 19, "参照": 20, "鮮度": 21, "痕跡": 23,
    "予算": 24, "追加システム": 25,
}
_TAG_RE = re.compile(r"^\[([^\]]+)\]")


def rule_of(msg: str) -> int | None:
    """指摘文のタグ (と文面) からルール番号を決める。

    番号を持たない指摘 (読込・状態・省略・全件・設定など) は None
    で、オンオフの対象外 (常に出る)。
    """
    m = _TAG_RE.match(msg)
    if not m:
        return None
    tag = m.group(1)
    if tag == "直置き":
        if "workspace直下" in msg:
            return 1
        if "projects直下" in msg or "親フォルダ直下" in msg:
            return 2
        return 5
    if tag == "構成":
        if "想定外のフォルダ" in msg:
            return 18
        if "projects/ がありません" in msg or "親フォルダにプロジェクトがありません" in msg:
            return 2
        return 4
    if tag == "サイズ":
        return 14 if "AGENTS.md" in msg else 22
    return _TAG_RULES.get(tag)


class Settings:
    """監査設定。既定 (設定なし) は全て有効で現行と同一。"""

    def __init__(self) -> None:
        self.present = False
        self.systems: dict[str, bool] = {}
        self.rules: dict[int, str] = {}
        self.exclusions: list[dict] = []
        # 無効なシステムの担当ルール (台帳から決まる。check_registry が埋める)。
        # 部品を実行しないだけでは増分監査で引き継いだ前回の問題が残るため、
        # そのルールの指摘自体も対象外にする。
        self.disabled_rules: set[int] = set()
        self.fingerprint = ""
        # 明示のための集計
        self.suppressed: dict[int, int] = {}
        self.downgraded: dict[int, int] = {}
        self.excluded: dict[int, int] = {}

    def system_enabled(self, name: str) -> bool:
        return self.systems.get(name, True)

    def disabled_systems(self) -> list[str]:
        return sorted(n for n, on in self.systems.items() if not on)

    def _excluded(self, rule: int, msg: str) -> bool:
        for ex in self.exclusions:
            if ex["rule"] != rule:
                continue
            p = ex["project"]
            if (f"] {p}:" in msg or f"] {p}/" in msg or f"/{p}:" in msg
                    or f"/{p}/" in msg or f" {p}:" in msg or f"「{p}」" in msg):
                return True
        return False

    def apply(self, level: str, msg: str) -> str | None:
        """指摘1件に設定を適用し、出してよい水準を返す (None は抑制)。"""
        rule = rule_of(msg)
        if rule is None:
            return level
        if rule in self.disabled_rules:
            self.suppressed[rule] = self.suppressed.get(rule, 0) + 1
            return None
        mode = self.rules.get(rule, "on")
        if mode == "off":
            self.suppressed[rule] = self.suppressed.get(rule, 0) + 1
            return None
        if self._excluded(rule, msg):
            self.excluded[rule] = self.excluded.get(rule, 0) + 1
            return None
        if mode == "warn" and level == "error":
            self.downgraded[rule] = self.downgraded.get(rule, 0) + 1
            return "warn"
        return level

    def summary_lines(self) -> list[str]:
        """無効化・降格・除外の明示行 (黙って消えないための歯止め)。"""
        lines: list[str] = []
        for rule in sorted(r for r, m in self.rules.items() if m == "off"):
            lines.append(f"[設定] ルール{rule}: 無効化中 "
                         f"(抑制 {self.suppressed.get(rule, 0)}件)")
        for rule in sorted(r for r, m in self.rules.items() if m == "warn"):
            lines.append(f"[設定] ルール{rule}: 警告へ降格中 "
                         f"(降格 {self.downgraded.get(rule, 0)}件)")
        for ex in self.exclusions:
            lines.append(f"[設定] ルール{ex['rule']}: プロジェクト"
                         f"「{ex['project']}」を対象外 (理由: {ex['reason']}) "
                         f"(抑制 {self.excluded.get(ex['rule'], 0)}件)")
        return lines


def _is_rule_number(value) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and RULE_MIN <= value <= RULE_MAX)


def load_settings(res: Results) -> Settings:
    """監査設定.json を読む。無ければ既定 (全て有効)。

    形式が不正な場合はエラーとして報告し、設定は一切適用しない
    (壊れた設定で問題が隠れる側に倒さない)。知らないシステム名の
    検証は、宣言・台帳・部品が揃う check_registry 側で行う。
    """
    settings = Settings()
    if not PROJECTS.is_dir():
        return settings
    candidates = sorted(PROJECTS.glob(f"*/*/hidden_files/{SETTINGS_NAME}"))
    if not candidates:
        return settings
    if len(candidates) > 1:
        res.error("[設定] 監査設定.json が複数あります: "
                  + "、".join(str(p.relative_to(PROJECTS)) for p in candidates))
        return settings
    path = candidates[0]
    settings.present = True
    try:
        raw = path.read_bytes()
    except OSError:
        res.error("[設定] 監査設定.json が読めません")
        return settings
    # 設定が変わったら増分監査の省略判断をやり直すため指紋に混ぜる
    settings.fingerprint = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        res.error(f"[設定] 監査設定.json の形式が不正です: {exc}")
        return settings

    problems: list[str] = []
    if not isinstance(data, dict):
        problems.append("最上位はオブジェクトであること")
        data = {}
    for key in data:
        if key not in ("systems", "rules", "exclusions"):
            problems.append(f"知らない項目「{key}」があります")

    systems = data.get("systems", {})
    if not isinstance(systems, dict):
        problems.append("systems はオブジェクトであること")
        systems = {}
    for name, on in systems.items():
        if not isinstance(on, bool):
            problems.append(f"systems の「{name}」は true / false であること")

    rules = data.get("rules", {})
    if not isinstance(rules, dict):
        problems.append("rules はオブジェクトであること")
        rules = {}
    parsed_rules: dict[int, str] = {}
    for key, mode in rules.items():
        if not (isinstance(key, str) and key.isdigit()
                and RULE_MIN <= int(key) <= RULE_MAX):
            problems.append(f"rules の「{key}」は知らないルール番号です "
                            f"(有効範囲 {RULE_MIN}〜{RULE_MAX})")
        elif mode not in RULE_MODES:
            problems.append(f"rules のルール{key} は on / warn / off の"
                            f"いずれかであること (現在: {mode!r})")
        else:
            parsed_rules[int(key)] = mode

    exclusions = data.get("exclusions", [])
    if not isinstance(exclusions, list):
        problems.append("exclusions は配列であること")
        exclusions = []
    parsed_exclusions: list[dict] = []
    for i, ex in enumerate(exclusions):
        if not isinstance(ex, dict):
            problems.append(f"exclusions[{i}] はオブジェクトであること")
            continue
        before = len(problems)
        for key in ex:
            if key not in ("rule", "project", "reason"):
                problems.append(f"exclusions[{i}] に知らない項目「{key}」があります")
        if not _is_rule_number(ex.get("rule")):
            problems.append(f"exclusions[{i}] の rule は知らないルール番号です "
                            f"(有効範囲 {RULE_MIN}〜{RULE_MAX})")
        if not (isinstance(ex.get("project"), str) and ex["project"].strip()):
            problems.append(f"exclusions[{i}] の project がありません")
        if not (isinstance(ex.get("reason"), str) and ex["reason"].strip()):
            problems.append(f"exclusions[{i}] の reason がありません (理由は必須)")
        if len(problems) == before:
            parsed_exclusions.append({
                "rule": ex["rule"],
                "project": ex["project"].strip(),
                "reason": ex["reason"].strip(),
            })

    if problems:
        for problem in problems:
            res.error(f"[設定] 監査設定.json: {problem}")
        return settings
    settings.systems = dict(systems)
    settings.rules = parsed_rules
    settings.exclusions = parsed_exclusions
    return settings
