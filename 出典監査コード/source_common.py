"""出典監査の共通部品。

節の切り出し・段落の切り出し・ハッシュ計算・登録簿と宣言の読み取りだけを持つ。
判断も書き込み（登録簿と宣言の保存を除く低水準の原子置換）も、ここでは行わない。
登録ツールと出典チェックが同じ関数を使うことで、取り出し方のずれを防ぐ。
標準ライブラリのみ。
"""

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

REGISTRY_NAME = "出典登録簿.json"
DECLARATION_NAME = "監査対象宣言.json"
DEFAULT_SYSREF_PATH = "workspace/system/system_prompt.md"


class SourceError(Exception):
    """工程上の失敗（ファイルなし、アンカーなし、形式不正など）。"""


def code_dir() -> Path:
    return Path(__file__).resolve().parent


def home_root() -> Path:
    env = os.environ.get("SOURCE_AUDIT_HOME")
    if env:
        return Path(env).resolve()
    # コードフォルダは <home>/workspace/出典監査コード に置く前提。
    return code_dir().parent.parent


def registry_path(cdir: Path) -> Path:
    return cdir / REGISTRY_NAME


def declaration_path(cdir: Path) -> Path:
    return cdir / DECLARATION_NAME


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_path(home: Path, rel: str) -> Path:
    return home / rel


def read_text(path: Path) -> str:
    if not path.is_file():
        raise SourceError(f"ファイルがありません: {path}")
    return path.read_text(encoding="utf-8")


_HEADING_RE = re.compile(r"^(#{1,6})(\s|$)")


def _heading_level(line: str):
    m = _HEADING_RE.match(line)
    if not m:
        return None
    return len(m.group(1))


def _normalize_block(lines):
    """末尾の空行を取り除き、末尾に改行を1つ付けたテキストにする。"""
    out = list(lines)
    while out and out[-1].strip() == "":
        out.pop()
    if not out:
        return ""
    return "\n".join(out) + "\n"


def extract_section(text: str, anchor: str) -> str:
    """見出し行の完全一致で節を切り出す（実装草案 第4.1節の仕様）。

    0件なら「節なし」、2件以上なら「一意に特定できない」として SourceError。
    """
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == anchor]
    if not hits:
        raise SourceError(f"節「{anchor}」が原文にありません")
    if len(hits) > 1:
        raise SourceError(f"節「{anchor}」が一意に特定できません（{len(hits)}件）")
    idx = hits[0]
    level = _heading_level(anchor)
    if level is None:
        raise SourceError(f"アンカーが見出し行ではありません: {anchor}")
    end = len(lines)
    for i in range(idx + 1, len(lines)):
        lv = _heading_level(lines[i])
        if lv is not None and lv <= level:
            end = i
            break
    return _normalize_block(lines[idx:end])


def split_paragraphs(section_text: str):
    """節テキスト（見出し行を含む）から段落テキストのリストを作る（第4.2節）。

    段落は、見出し行を除いた本文を1行以上の空行で区切ったブロック。
    返り値の各要素は末尾に改行1つで正規化された段落テキスト。
    """
    lines = section_text.split("\n")
    body = lines[1:] if lines else []
    blocks = []
    cur = []
    for line in body:
        if line.strip() == "":
            if cur:
                blocks.append(cur)
                cur = []
        else:
            cur.append(line)
    if cur:
        blocks.append(cur)
    result = []
    for block in blocks:
        text = _normalize_block(block)
        if text:
            result.append(text)
    return result


def load_json(path: Path):
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        raise SourceError(f"読めません: {path}: {e}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise SourceError(f"JSONとして壊れています: {path}: {e}")


def load_registry(cdir: Path):
    """登録簿を読む。無い場合は None。形式が壊れていれば SourceError。"""
    path = registry_path(cdir)
    if not path.is_file():
        return None
    data = load_json(path)
    if not isinstance(data, dict):
        raise SourceError("登録簿の形式が不正です（オブジェクトではありません）")
    if not isinstance(data.get("entries"), list) or not isinstance(data.get("links"), list):
        raise SourceError("登録簿の形式が不正です（entries/links がありません）")
    if not isinstance(data.get("next_id"), int):
        raise SourceError("登録簿の形式が不正です（next_id がありません）")
    return data


def load_declaration(cdir: Path):
    """宣言を読む。無い場合は None。形式が壊れていれば SourceError。"""
    path = declaration_path(cdir)
    if not path.is_file():
        return None
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        raise SourceError("宣言の形式が不正です（targets がありません）")
    return data


def save_json_atomic(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def entry_by_id(registry, entry_id):
    for entry in registry["entries"]:
        if entry.get("id") == entry_id:
            return entry
    return None


def verify_registry(registry):
    """登録簿の自己整合（P6）の検証。エラーメッセージのリストを返す。"""
    errors = []
    ids = set()
    for entry in registry["entries"]:
        eid = entry.get("id")
        if not eid:
            errors.append("IDのないエントリがあります")
            continue
        if eid in ids:
            errors.append(f"{eid}: IDが重複しています")
        ids.add(eid)
        kind = entry.get("kind")
        if kind == "user":
            quote = entry.get("quote")
            if not isinstance(quote, str) or "quote_sha256" not in entry:
                errors.append(f"{eid}: quote／quote_sha256 がありません")
            elif sha256_text(quote) != entry["quote_sha256"]:
                errors.append(f"{eid}: quote のハッシュが登録値と一致しません")
            for field in ("chat_id", "message_id", "timestamp", "registered_at"):
                if not entry.get(field):
                    errors.append(f"{eid}: 必須項目 {field} がありません")
        elif kind == "doc":
            text = entry.get("text")
            if not isinstance(text, str) or "text_sha256" not in entry:
                errors.append(f"{eid}: text／text_sha256 がありません")
            elif sha256_text(text) != entry["text_sha256"]:
                errors.append(f"{eid}: text のハッシュが登録値と一致しません")
            for field in ("path", "section", "registered_at"):
                if not entry.get(field):
                    errors.append(f"{eid}: 必須項目 {field} がありません")
        elif kind == "sysref":
            if entry.get("text") or entry.get("quote"):
                errors.append(f"{eid}: 参照記録（R種）が本文を保持しています")
            for field in ("path", "anchor", "text_sha256", "extracted_at"):
                if not entry.get(field):
                    errors.append(f"{eid}: 必須項目 {field} がありません")
        else:
            errors.append(f"{eid}: 種別が不正です: {kind}")
    for link in registry["links"]:
        sid = link.get("source_id")
        label = f"所在記録（{sid} → {link.get('target_path')}）"
        if not sid or sid not in ids:
            errors.append(f"{label}: 紐付け先の出典が登録簿にありません")
        ptext = link.get("paragraph_text")
        if not isinstance(ptext, str) or "paragraph_sha256" not in link:
            errors.append(f"{label}: paragraph_text／paragraph_sha256 がありません")
        elif sha256_text(ptext) != link["paragraph_sha256"]:
            errors.append(f"{label}: paragraph_text のハッシュが登録値と一致しません")
        for field in ("target_path", "target_section", "paragraph_index", "registered_at"):
            if link.get(field) in (None, ""):
                errors.append(f"{label}: 必須項目 {field} がありません")
    return errors
