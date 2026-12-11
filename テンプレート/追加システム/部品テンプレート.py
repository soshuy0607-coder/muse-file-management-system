"""〈システム名〉 (独自追加システム)。

このファイルを監査コードの checks/audit_<名前>.py として置くと、
入口が自動で発見して実行する。本体コードの編集は要らない。
宣言 (所有プロジェクトの hidden_files/宣言/<システム名>.md) と
台帳への登録も忘れずに行うこと (監査ルール.md 第8節)。

入口関数は次のどちらか (または両方) を持つ:
- check(res, ctx): 全体照合。監査のたびに1回呼ばれる。
- check_project(res, ctx, project): プロジェクト単体。増分監査の
  省略と問題の引き継ぎに乗り、変化のあったプロジェクトについて
  だけ呼ばれる。

ctx は本体が渡す文脈 (disk: 相対パス→プロジェクトフォルダ、
prev_fresh / new_fresh: 鮮度比較材料の対応表、now: 実行時刻)。
結果は res.ok / res.warn / res.error で報告する。指摘の行頭には
[〈種別〉] のような分類タグを付け、プロジェクトに帰属する指摘は
行にプロジェクト名を含めること (担当チャットへの派遣の条件)。
"""

from __future__ import annotations

from pathlib import Path

from audit_common import PROJECTS, ROOT, Results

ADDON = {"name": "〈システム名〉", "order": 100}


def check(res: Results, ctx) -> None:
    # 全体照合の例: 実体の存在確認。宣言や任意フォルダが無い
    # 環境では静かに素通りする (任意参加方式)。
    entity = ROOT / "〈実体の場所〉"
    if not entity.exists():
        return
    res.ok("[〈種別〉] 〈システム名〉: 実体を確認")


def check_project(res: Results, ctx, project: Path) -> None:
    # プロジェクト単体の例: 合図のあるプロジェクトだけ照合する。
    signal = project / "hidden_files" / "〈合図ファイル〉"
    if not signal.is_file():
        return
    res.ok(f"[〈種別〉] {project.name}: 合図を確認")
