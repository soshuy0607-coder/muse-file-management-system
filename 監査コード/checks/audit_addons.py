"""追加システム部品の自動発見と、宣言・台帳の照合 (本体: 監査ルール25)。

追加システムの監査部品は checks/ に audit_<名前>.py の形で置き、
モジュール直下に ADDON = {"name": システム名, "order": 実行順} と、
次のどちらか (または両方) の入口関数を持つ:

- check(res, ctx): 全体照合。監査のたびに1回呼ばれる。
- check_project(res, ctx, project): プロジェクト単体。増分監査の
  省略と問題の引き継ぎに乗り、変化のあったプロジェクトについて
  だけ呼ばれる。

ctx は本体が渡す文脈 (disk: 相対パス→プロジェクトフォルダ、
prev_fresh / new_fresh: 鮮度比較材料の対応表、now: 実行時刻)。
部品を置くこと自体が接続であり、本体コードの編集は要らない。

宣言は各システムの正であり、置き場所は所有プロジェクトの
hidden_files/宣言/<システム名>.md。台帳 (管理プロジェクトの
hidden_files/追加システム台帳.md) は索引で、宣言と台帳の一致を
ルール25が見張る。台帳が無い環境では照合を行わない (任意参加)。
詳細は監査ルール.md 第8節。
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from audit_common import AUDIT_DIR, PROJECTS, Results

REGISTRY_NAME = "追加システム台帳.md"
DECL_DIR = Path("hidden_files") / "宣言"
FIELD_RE = re.compile(r"^-\s*([^：:]+)[：:]\s*(.*)$")
ADDON_KINDS = ("推奨追加", "独自追加")
# 台帳が無い環境でシステムを無効化したときの担当ルールの控え。
# 台帳がある環境では台帳の「担当監査項目」が正で、こちらは使わない。
KNOWN_ADDON_RULES = {
    "本棚システム": {15},
    "メモリ管理": {14, 22, 23},
    "GitHub配布管理": {16, 17, 19},
    "文書品質": {20, 21},
    "トークン予算制": {24},
}


class Ctx:
    """追加システム部品へ渡す文脈。本体が段階的に埋める。"""

    def __init__(self, now):
        self.now = now
        self.disk: dict[str, Path] = {}
        self.prev_fresh: dict = {}
        self.new_fresh: dict = {}


class Addon:
    def __init__(self, filename: str, name: str, order: int, module):
        self.filename = filename
        self.name = name
        self.order = order
        self.module = module

    @property
    def check(self):
        return getattr(self.module, "check", None)

    @property
    def check_project(self):
        return getattr(self.module, "check_project", None)


def discover_addons(res: Results) -> list[Addon]:
    """checks/ の部品を読み込み、ADDON を持つものを実行順に返す。

    読み込めない部品はエラーとして報告し、残りは続行する。
    """
    addons: list[Addon] = []
    checks_dir = AUDIT_DIR / "checks"
    if not checks_dir.is_dir():
        return addons
    for path in sorted(checks_dir.glob("audit_*.py")):
        try:
            module = importlib.import_module(path.stem)
        except Exception as exc:  # 部品の不具合で監査全体を止めない
            res.error(f"[追加システム] 部品 {path.name} が読み込めません: {exc!r}")
            continue
        spec = getattr(module, "ADDON", None)
        if not isinstance(spec, dict) or not spec.get("name"):
            continue  # 本体の部品 (ADDON を持たない)
        addons.append(Addon(path.name, str(spec["name"]),
                            int(spec.get("order", 100)), module))
    addons.sort(key=lambda a: (a.order, a.filename))
    return addons


def _parse_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        m = FIELD_RE.match(line.strip())
        if m:
            fields[m.group(1).strip()] = m.group(2).strip()
    return fields


def _load_declarations(res: Results) -> dict[str, dict[str, str]]:
    """宣言 (hidden_files/宣言/*.md) を名前→項目で返す。"""
    decls: dict[str, dict[str, str]] = {}
    if not PROJECTS.is_dir():
        return decls
    for path in sorted(PROJECTS.glob(f"*/*/{DECL_DIR.as_posix()}/*.md")):
        try:
            fields = _parse_fields(path.read_text(encoding="utf-8"))
        except OSError:
            res.error(f"[追加システム] 宣言が読めません: {path.relative_to(PROJECTS)}")
            continue
        name = fields.get("名前", "")
        if not name:
            res.error(f"[追加システム] 宣言に「名前」がありません: "
                      f"{path.relative_to(PROJECTS)}")
            continue
        if name in decls:
            res.error(f"[追加システム] {name}: 宣言が複数あります")
            continue
        decls[name] = fields
    return decls


def _load_registry(res: Results) -> dict[str, dict[str, str]] | None:
    """台帳を名前→行で返す。台帳が無ければ None (照合しない)。"""
    if not PROJECTS.is_dir():
        return None
    candidates = sorted(PROJECTS.glob(f"*/*/hidden_files/{REGISTRY_NAME}"))
    if not candidates:
        return None
    if len(candidates) > 1:
        res.error("[追加システム] 追加システム台帳が複数あります: "
                  + "、".join(str(p.relative_to(PROJECTS)) for p in candidates))
        return None
    try:
        lines = candidates[0].read_text(encoding="utf-8").splitlines()
    except OSError:
        res.error("[追加システム] 追加システム台帳が読めません")
        return None
    rows: dict[str, dict[str, str]] = {}
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 7 or cells[0] in ("名前", "---") or set(cells[0]) <= {"-"}:
            continue
        rows[cells[0]] = {"名前": cells[0], "種別": cells[1],
                          "実体の場所": cells[2], "有効化の合図": cells[3],
                          "担当監査項目": cells[4], "所有": cells[5],
                          "状態": cells[6]}
    return rows


def check_registry(res: Results, addons: list[Addon], settings=None) -> None:
    """25. 追加システムの宣言と台帳の照合。

    宣言が正、台帳は索引。台帳が無い環境は対象外 (任意参加)。
    設定 (監査設定.json) で無効化されたシステムは照合の対象外とし、
    「無効化中」として明示する。知らないシステム名の指定はエラー。
    """
    registry = _load_registry(res)
    decls = _load_declarations(res) if registry is not None else {}
    disabled: set[str] = set()
    if settings is not None and settings.systems:
        known = set(decls) | set(registry or {}) | {a.name for a in addons}
        for name in sorted(settings.systems):
            row = (registry or {}).get(name)
            if row is not None and row["種別"] == "本体":
                res.error(f"[設定] {name}: 本体は無効化できません")
                settings.systems[name] = True
            elif name not in known:
                res.error(f"[設定] {name}: 知らないシステム名です "
                          "(宣言・台帳・部品のいずれにもありません)")
                settings.systems[name] = True
        disabled = set(settings.disabled_systems())
        for name in sorted(disabled):
            res.ok(f"[設定] {name}: 無効化中 (監査設定.json)")
            row = (registry or {}).get(name)
            # 担当ルールの指摘自体も対象外にする (増分監査で
            # 引き継いだ前回の問題が残らないように)
            if row is not None:
                settings.disabled_rules.update(
                    int(n) for n in re.findall(r"ルール(\d+)", row["担当監査項目"]))
            else:
                settings.disabled_rules.update(KNOWN_ADDON_RULES.get(name, set()))
    if registry is None:
        return
    by_file = {a.filename: a for a in addons}
    declared_files: set[str] = set()

    for name, decl in sorted(decls.items()):
        if name in disabled:
            part = decl.get("監査部品", "なし")
            if part not in ("", "なし"):
                declared_files.add(part)
            continue
        row = registry.get(name)
        if row is None:
            res.error(f"[追加システム] {name}: 宣言があるのに台帳に登録がありません")
            continue
        if decl.get("種別") and decl["種別"] != row["種別"]:
            res.error(f"[追加システム] {name}: 種別が宣言「{decl['種別']}」と"
                      f"台帳「{row['種別']}」で一致しません")
            continue
        part = decl.get("監査部品", "なし")
        if part in ("", "なし"):
            res.ok(f"[追加システム] {name}: 宣言と台帳が一致 (部品なし)")
            continue
        declared_files.add(part)
        addon = by_file.get(part)
        if addon is None:
            if decl.get("欠落時の扱い") == "対象外":
                res.ok(f"[追加システム] {name}: 部品 {part} は未導入 (対象外)")
            else:
                res.error(f"[追加システム] {name}: 宣言の部品 {part} が"
                          "checks/ にありません")
            continue
        if addon.name != name:
            res.error(f"[追加システム] {name}: 部品 {part} の名前が"
                      f"「{addon.name}」で宣言と一致しません")
            continue
        res.ok(f"[追加システム] {name}: 宣言と台帳が一致 (部品 {part})")

    for name, row in sorted(registry.items()):
        if name in disabled:
            continue
        if row["種別"] in ADDON_KINDS and name not in decls:
            res.error(f"[追加システム] {name}: 台帳に登録があるのに宣言がありません")

    for addon in addons:
        if addon.name in disabled:
            continue
        if addon.filename not in declared_files:
            res.error(f"[追加システム] {addon.name}: 部品 {addon.filename} に"
                      "対応する宣言がありません")
