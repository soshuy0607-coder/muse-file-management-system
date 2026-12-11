"""出典チェック（工程チェックP1〜P6）の専用入口。

登録簿・宣言・原典・対象文書を読むだけで、何にも書かない。
判定するのは工程の正誤だけであり、判断の中身の正誤は判定しない。
指摘（エラーまたは警告）があれば終了コード1。標準ライブラリのみ。
"""

import sys

import source_common as sc


def main():
    cdir = sc.code_dir()
    home = sc.home_root()
    findings = []  # (severity, message)

    def err(msg):
        findings.append(("ERROR", msg))

    def warn(msg):
        findings.append(("WARN", msg))

    try:
        decl = sc.load_declaration(cdir)
    except sc.SourceError as e:
        print(f"ERROR [出典] 宣言が読めません: {e}")
        return 1
    try:
        reg = sc.load_registry(cdir)
    except sc.SourceError as e:
        print(f"ERROR [出典] 登録簿が読めません: {e}")
        return 1

    targets = decl["targets"] if decl else []
    if reg is None:
        if targets:
            print("ERROR [出典] 宣言がありますが、登録簿がありません")
            return 1
        print("出典チェック：未導入（登録簿がありません）")
        return 0

    # P6 登録簿の自己整合
    for e in sc.verify_registry(reg):
        err(e)

    # P5（出典側）B種・R種の原文の同一性
    # 差し替え済みのB種は対象外（後継を照合する）。R種は同一アンカーの最新の記録だけを対象とする
    # （原文が変わるたびに新しい参照記録を足す運用のため、古い記録は履歴として残す）。
    sysref_latest = {}
    for e in reg["entries"]:
        if e.get("kind") == "sysref":
            sysref_latest[(e.get("path"), e.get("anchor"))] = e.get("id")
    for entry in reg["entries"]:
        if entry.get("kind") == "doc":
            if entry.get("status") == "superseded":
                continue
            path, anchor = entry["path"], entry["section"]
        elif entry.get("kind") == "sysref":
            if sysref_latest.get((entry.get("path"), entry.get("anchor"))) != entry.get("id"):
                continue
            path, anchor = entry["path"], entry["anchor"]
        else:
            continue
        try:
            current = sc.extract_section(sc.read_text(sc.resolve_path(home, path)), anchor)
        except sc.SourceError as ex:
            err(f"{entry['id']}: {ex}（対象: {path}）")
            continue
        if sc.sha256_text(current) != entry["text_sha256"]:
            warn(f"{entry['id']}: 原文の節が登録時から変わっています")

    # 所在記録：P1 実在／P2 種別／P3 鮮度／P5（所在側）同一性
    for link in reg["links"]:
        if link.get("status", "active") != "active":
            continue
        sid = link.get("source_id")
        entry = sc.entry_by_id(reg, sid)
        if entry is None:
            err(f"所在記録: 存在しない出典IDを指しています: {sid}")
            continue
        if entry.get("kind") == "sysref":
            err(f"所在記録: 参照記録（R種）を出典として紐付けています: {sid}")
        elif entry.get("status") == "superseded":
            warn(f"所在記録: 差し替え済みの出典を指しています: {sid}（後継 {entry.get('superseded_by')}）")
        label = f"{link['target_path']} 節「{link['target_section']}」段落{link['paragraph_index']}"
        try:
            section_text = sc.extract_section(
                sc.read_text(sc.resolve_path(home, link["target_path"])), link["target_section"])
            paragraphs = sc.split_paragraphs(section_text)
        except sc.SourceError as ex:
            err(f"所在記録: {label}: {ex}")
            continue
        hashes = [sc.sha256_text(p) for p in paragraphs]
        if link["paragraph_sha256"] not in hashes:
            err(f"所在記録: {label}: 所在記録の段落が現在の文書にありません")
        elif hashes.index(link["paragraph_sha256"]) + 1 != link["paragraph_index"]:
            warn(f"所在記録: {label}: 所在記録の段落が移動しています: "
                 f"登録時段落{link['paragraph_index']} → 現在段落{hashes.index(link['paragraph_sha256']) + 1}")

    # P4 段落の紐付け必須
    active_links = [l for l in reg["links"] if l.get("status", "active") == "active"]
    for target in targets:
        path, anchor = target["path"], target["section"]
        try:
            section_text = sc.extract_section(sc.read_text(sc.resolve_path(home, path)), anchor)
            paragraphs = sc.split_paragraphs(section_text)
        except sc.SourceError as ex:
            err(f"{path}: {ex}")
            continue
        for i, ptext in enumerate(paragraphs, start=1):
            phash = sc.sha256_text(ptext)
            linked = any(
                l.get("target_path") == path
                and l.get("target_section") == anchor
                and l.get("paragraph_sha256") == phash
                and sc.entry_by_id(reg, l.get("source_id")) is not None
                and sc.entry_by_id(reg, l.get("source_id")).get("kind") != "sysref"
                for l in active_links
            )
            if not linked:
                head = ptext.replace("\n", " ")[:40]
                err(f"{path}: 制約節「{anchor}」段落{i}に紐付けのある出典がありません: {head}")

    if findings:
        for sev, msg in findings:
            print(f"{sev} [出典] {msg}")
        n_err = sum(1 for s, _ in findings if s == "ERROR")
        n_warn = sum(1 for s, _ in findings if s == "WARN")
        print(f"出典チェック：ERROR {n_err} / WARN {n_warn}")
        return 1
    print("出典チェック：指摘なし")
    return 0


if __name__ == "__main__":
    sys.exit(main())
