"""出典登録ツール。

登録簿（出典登録簿.json）と宣言（監査対象宣言.json）への書き込みはこのツールだけが行う。
AIはポインタ（チャットID＋メッセージID／ファイルパス＋節見出し＋段落番号）の指定だけを行い、
原文はツールが一次記録からそのまま取り込む。標準ライブラリのみ。
"""

import argparse
import sys

import source_common as sc


def _fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(2)


def _require_registry(cdir):
    reg = sc.load_registry(cdir)
    if reg is None:
        _fail("登録簿がありません。先に init を実行してください")
    return reg


def _require_declaration(cdir):
    decl = sc.load_declaration(cdir)
    if decl is None:
        _fail("宣言ファイルがありません。先に init を実行してください")
    return decl


def _alloc_id(reg):
    sid = f"SRC-{reg['next_id']:04d}"
    reg["next_id"] += 1
    return sid


def _normalize_quote(raw: str) -> str:
    lines = raw.split("\n")
    while lines and lines[-1].strip() == "":
        lines.pop()
    while lines and lines[0].strip() == "":
        lines.pop(0)
    return "\n".join(lines)


def cmd_init(args):
    cdir = sc.code_dir()
    if sc.registry_path(cdir).exists() or sc.declaration_path(cdir).exists():
        _fail("登録簿または宣言ファイルが既にあります")
    sc.save_json_atomic(sc.registry_path(cdir), {"version": 1, "next_id": 1, "entries": [], "links": []})
    sc.save_json_atomic(sc.declaration_path(cdir), {"version": 1, "targets": []})
    print("登録簿と宣言ファイルを作成しました")


def cmd_add_user(args):
    cdir = sc.code_dir()
    reg = _require_registry(cdir)
    raw = sys.stdin.read()
    quote = _normalize_quote(raw)
    if not quote:
        _fail("標準入力から発言原文が得られませんでした")
    for e in reg["entries"]:
        if e.get("kind") == "user" and e.get("chat_id") == args.chat and e.get("message_id") == args.message:
            _fail(f"同じ発言が既に登録されています: {e['id']}")
    sid = _alloc_id(reg)
    reg["entries"].append({
        "id": sid, "kind": "user", "level": args.level,
        "chat_id": args.chat, "message_id": args.message,
        "timestamp": args.timestamp,
        "quote": quote, "quote_sha256": sc.sha256_text(quote),
        "registered_at": sc.now_iso(), "status": "active",
    })
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print(sid)


def cmd_add_doc(args):
    cdir = sc.code_dir()
    home = sc.home_root()
    reg = _require_registry(cdir)
    text = sc.read_text(sc.resolve_path(home, args.path))
    section_text = sc.extract_section(text, args.section)
    for e in reg["entries"]:
        if e.get("kind") == "doc" and e.get("path") == args.path and e.get("section") == args.section and e.get("status") == "active":
            _fail(f"同じ節が既に登録されています: {e['id']}")
    sid = _alloc_id(reg)
    reg["entries"].append({
        "id": sid, "kind": "doc", "level": args.level,
        "path": args.path, "section": args.section,
        "text": section_text, "text_sha256": sc.sha256_text(section_text),
        "registered_at": sc.now_iso(), "status": "active",
    })
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print(sid)


def cmd_add_sysref(args):
    cdir = sc.code_dir()
    home = sc.home_root()
    reg = _require_registry(cdir)
    path = args.path or sc.DEFAULT_SYSREF_PATH
    text = sc.read_text(sc.resolve_path(home, path))
    section_text = sc.extract_section(text, args.anchor)
    digest = sc.sha256_text(section_text)
    for e in reg["entries"]:
        if e.get("kind") == "sysref" and e.get("path") == path and e.get("anchor") == args.anchor and e.get("text_sha256") == digest:
            _fail(f"同じ参照記録が既に登録されています: {e['id']}")
    sid = _alloc_id(reg)
    reg["entries"].append({
        "id": sid, "kind": "sysref",
        "path": path, "anchor": args.anchor,
        "text_sha256": digest,
        "extracted_at": sc.now_iso(),
    })
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print(sid)


def cmd_link(args):
    cdir = sc.code_dir()
    home = sc.home_root()
    reg = _require_registry(cdir)
    entry = sc.entry_by_id(reg, args.source)
    if entry is None:
        _fail(f"出典が存在しません: {args.source}")
    if entry.get("kind") == "sysref":
        _fail("参照記録（R種）は出典ではないため、所在記録の紐付け先にできません")
    if entry.get("status") == "superseded":
        print(f"警告: {args.source} は差し替え済みです（後継 {entry.get('superseded_by')}）", file=sys.stderr)
    text = sc.read_text(sc.resolve_path(home, args.path))
    section_text = sc.extract_section(text, args.section)
    paragraphs = sc.split_paragraphs(section_text)
    if args.paragraph < 1 or args.paragraph > len(paragraphs):
        _fail(f"段落番号が範囲外です: {args.paragraph}（節内の段落は {len(paragraphs)} 件）")
    ptext = paragraphs[args.paragraph - 1]
    phash = sc.sha256_text(ptext)
    for link in reg["links"]:
        if (link.get("status", "active") == "active"
                and link.get("source_id") == args.source
                and link.get("target_path") == args.path
                and link.get("target_section") == args.section
                and link.get("paragraph_sha256") == phash):
            _fail("同じ所在記録が既にあります")
    reg["links"].append({
        "source_id": args.source,
        "target_path": args.path,
        "target_section": args.section,
        "paragraph_index": args.paragraph,
        "paragraph_text": ptext,
        "paragraph_sha256": phash,
        "registered_at": sc.now_iso(),
        "status": "active",
    })
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print(f"所在記録を登録しました: {args.source} → {args.path} {args.section} 段落{args.paragraph}")


def cmd_unlink(args):
    cdir = sc.code_dir()
    reg = _require_registry(cdir)
    found = None
    for link in reg["links"]:
        if (link.get("status", "active") == "active"
                and link.get("source_id") == args.source
                and link.get("target_path") == args.path
                and link.get("target_section") == args.section
                and link.get("paragraph_index") == args.paragraph):
            found = link
            break
    if found is None:
        _fail("該当する所在記録がありません")
    found["status"] = "revoked"
    found["revoked_at"] = sc.now_iso()
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print("所在記録を取り消しました")


def cmd_declare(args):
    cdir = sc.code_dir()
    home = sc.home_root()
    decl = _require_declaration(cdir)
    text = sc.read_text(sc.resolve_path(home, args.path))
    sc.extract_section(text, args.section)  # 対象節の存在を登録時点で確認する
    for t in decl["targets"]:
        if t.get("path") == args.path and t.get("section") == args.section:
            _fail("同じ宣言が既にあります")
    decl["targets"].append({"path": args.path, "section": args.section})
    sc.save_json_atomic(sc.declaration_path(cdir), decl)
    print(f"宣言を登録しました: {args.path} {args.section}")


def cmd_supersede(args):
    cdir = sc.code_dir()
    reg = _require_registry(cdir)
    old = sc.entry_by_id(reg, args.id)
    new = sc.entry_by_id(reg, args.by)
    if old is None:
        _fail(f"出典が存在しません: {args.id}")
    if new is None:
        _fail(f"後継の出典が存在しません: {args.by}")
    if old.get("kind") == "sysref":
        _fail("参照記録（R種）には差し替えの概念がありません")
    if old.get("status") == "superseded":
        _fail(f"{args.id} は既に差し替え済みです")
    old["status"] = "superseded"
    old["superseded_by"] = args.by
    sc.save_json_atomic(sc.registry_path(cdir), reg)
    print(f"{args.id} を差し替え済みにしました（後継 {args.by}）")


def cmd_refresh(args):
    cdir = sc.code_dir()
    home = sc.home_root()
    reg = _require_registry(cdir)
    ok = changed = missing = 0
    sysref_latest = {}
    for e in reg["entries"]:
        if e.get("kind") == "sysref":
            sysref_latest[(e.get("path"), e.get("anchor"))] = e.get("id")
    for e in reg["entries"]:
        if e.get("kind") == "doc" and e.get("status") == "superseded":
            continue
        if e.get("kind") == "sysref" and sysref_latest.get((e.get("path"), e.get("anchor"))) != e.get("id"):
            continue
        if e.get("kind") == "doc":
            label = f"{e['id']} doc {e['path']} {e['section']}"
            path, anchor = e["path"], e["section"]
        elif e.get("kind") == "sysref":
            label = f"{e['id']} sysref {e['path']} {e['anchor']}"
            path, anchor = e["path"], e["anchor"]
        else:
            continue
        try:
            current = sc.extract_section(sc.read_text(sc.resolve_path(home, path)), anchor)
        except sc.SourceError as ex:
            print(f"MISSING {label}: {ex}")
            missing += 1
            continue
        if sc.sha256_text(current) == e["text_sha256"]:
            print(f"OK {label}")
            ok += 1
        else:
            print(f"CHANGED {label}: 原文の節が登録時から変わっています")
            changed += 1
    for link in reg["links"]:
        if link.get("status", "active") != "active":
            continue
        label = f"link {link['source_id']} → {link['target_path']} {link['target_section']} 段落{link['paragraph_index']}"
        try:
            section_text = sc.extract_section(
                sc.read_text(sc.resolve_path(home, link["target_path"])), link["target_section"])
            paragraphs = sc.split_paragraphs(section_text)
        except sc.SourceError as ex:
            print(f"MISSING {label}: {ex}")
            missing += 1
            continue
        hashes = [sc.sha256_text(p) for p in paragraphs]
        if link["paragraph_sha256"] not in hashes:
            print(f"GONE {label}: 対象段落が現在の文書にありません")
            missing += 1
        elif hashes.index(link["paragraph_sha256"]) + 1 != link["paragraph_index"]:
            print(f"MOVED {label}: 現在は段落{hashes.index(link['paragraph_sha256']) + 1}")
            changed += 1
        else:
            print(f"OK {label}")
            ok += 1
    print(f"refresh: OK {ok} / CHANGED {changed} / MISSING {missing}")


def cmd_list(args):
    """登録簿と宣言の一覧を、原文本文を含めずに表示する（棚卸しの突き合わせ用）。"""
    cdir = sc.code_dir()
    reg = _require_registry(cdir)
    decl = sc.load_declaration(cdir)
    for e in reg["entries"]:
        kind = e.get("kind")
        if kind == "user":
            print(f"{e['id']} user level={e.get('level')} status={e.get('status', 'active')} "
                  f"chat_id={e.get('chat_id')} message_id={e.get('message_id')} "
                  f"timestamp={e.get('timestamp')}")
        elif kind == "doc":
            print(f"{e['id']} doc level={e.get('level')} status={e.get('status', 'active')} "
                  f"path={e.get('path')} section={e.get('section')}")
        elif kind == "sysref":
            print(f"{e['id']} sysref path={e.get('path')} anchor={e.get('anchor')} "
                  f"extracted_at={e.get('extracted_at')}")
        else:
            print(f"{e.get('id')} {kind}")
    for link in reg["links"]:
        print(f"link {link.get('status', 'active')} {link.get('source_id')} -> "
              f"{link.get('target_path')} {link.get('target_section')} "
              f"段落{link.get('paragraph_index')}")
    if decl is None:
        print("declare: 宣言ファイルがありません")
    else:
        for t in decl["targets"]:
            print(f"declare {t.get('path')} {t.get('section')}")
    print(f"entries {len(reg['entries'])} / links {len(reg['links'])} / "
          f"targets {len(decl['targets']) if decl else 0}")


def cmd_paragraphs(args):
    """節内の段落番号と冒頭を表示する（link の段落番号を決めるため）。"""
    home = sc.home_root()
    text = sc.read_text(sc.resolve_path(home, args.path))
    section_text = sc.extract_section(text, args.section)
    paragraphs = sc.split_paragraphs(section_text)
    if not paragraphs:
        print("段落はありません")
        return
    for i, ptext in enumerate(paragraphs, start=1):
        head = " / ".join(line.strip() for line in ptext.strip().split("\n"))
        if len(head) > 160:
            head = head[:160] + "…"
        print(f"段落{i}: {head}")


def cmd_verify(args):
    cdir = sc.code_dir()
    reg = _require_registry(cdir)
    errors = sc.verify_registry(reg)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        raise SystemExit(1)
    print(f"登録簿の自己整合に問題はありません（entries {len(reg['entries'])} / links {len(reg['links'])}）")


def main(argv=None):
    parser = argparse.ArgumentParser(description="出典登録ツール")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="空の登録簿と宣言ファイルを作る").set_defaults(fn=cmd_init)

    p = sub.add_parser("add-user", help="ユーザーの発言をA種として登録する（原文は標準入力）")
    p.add_argument("--chat", required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--level", required=True, type=int, choices=[1, 2])
    p.add_argument("--timestamp", required=True, help="発言日時（ISO 8601）")
    p.set_defaults(fn=cmd_add_user)

    p = sub.add_parser("add-doc", help="文書の節をB種として登録する")
    p.add_argument("--path", required=True)
    p.add_argument("--section", required=True)
    p.add_argument("--level", type=int, default=2, choices=[2])
    p.set_defaults(fn=cmd_add_doc)

    p = sub.add_parser("add-sysref", help="system_prompt.md の節をR種（参照記録）として登録する")
    p.add_argument("--anchor", required=True)
    p.add_argument("--path", default=None)
    p.set_defaults(fn=cmd_add_sysref)

    p = sub.add_parser("link", help="所在記録を登録する")
    p.add_argument("--source", required=True)
    p.add_argument("--path", required=True)
    p.add_argument("--section", required=True)
    p.add_argument("--paragraph", required=True, type=int)
    p.set_defaults(fn=cmd_link)

    p = sub.add_parser("unlink", help="所在記録を取り消す")
    p.add_argument("--source", required=True)
    p.add_argument("--path", required=True)
    p.add_argument("--section", required=True)
    p.add_argument("--paragraph", required=True, type=int)
    p.set_defaults(fn=cmd_unlink)

    p = sub.add_parser("declare", help="監査対象宣言に対象を登録する")
    p.add_argument("--path", required=True)
    p.add_argument("--section", required=True)
    p.set_defaults(fn=cmd_declare)

    p = sub.add_parser("supersede", help="出典を差し替え済みにする")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.set_defaults(fn=cmd_supersede)

    sub.add_parser("refresh", help="B種・R種・所在記録を現在のファイルと比べ直す").set_defaults(fn=cmd_refresh)
    sub.add_parser("verify", help="登録簿の自己整合を検証する").set_defaults(fn=cmd_verify)
    sub.add_parser("list", help="登録簿と宣言の一覧を表示する（原文本文は含めない）").set_defaults(fn=cmd_list)

    p = sub.add_parser("paragraphs", help="節内の段落番号と冒頭を表示する")
    p.add_argument("--path", required=True)
    p.add_argument("--section", required=True)
    p.set_defaults(fn=cmd_paragraphs)

    args = parser.parse_args(argv)
    try:
        args.fn(args)
    except sc.SourceError as e:
        _fail(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
