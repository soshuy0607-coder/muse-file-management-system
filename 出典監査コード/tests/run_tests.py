"""出典監査のテスト。合成ホームにコードの写しとフィクスチャを置いて実行する。

使い方: python3 tests/run_tests.py
各ケースは独立した合成ホームを作り直す。標準ライブラリのみ。
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
CODE_FILES = ["source_common.py", "registry_tool.py", "check_sources.py"]

SYS_PROMPT = """# prompt

## Safety

Safety text.

## Security

Security text.
"""

DOC = """# 規約の認定と出典

## 核

核の文です。

## 出典

出典の文です。
"""

TARGET = """# 対象文書

## 制約

第一の段落です。

第二の段落です。
"""


class Case:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.code = self.home / "workspace" / "出典監査コード"
        self.code.mkdir(parents=True)
        for name in CODE_FILES:
            shutil.copy(CODE_DIR / name, self.code / name)
        (self.home / "workspace" / "system").mkdir(parents=True)
        (self.home / "workspace" / "system" / "system_prompt.md").write_text(SYS_PROMPT, encoding="utf-8")
        (self.home / "本棚").mkdir()
        (self.home / "本棚" / "規約.md").write_text(DOC, encoding="utf-8")
        (self.home / "対象.md").write_text(TARGET, encoding="utf-8")
        self.user_id = None
        self.doc_id = None
        self.sysref_id = None

    def cleanup(self):
        self.tmp.cleanup()

    def tool(self, *args, stdin=None, expect_ok=True):
        r = subprocess.run(
            [sys.executable, str(self.code / "registry_tool.py"), *args],
            input=stdin, capture_output=True, text=True)
        if expect_ok and r.returncode != 0:
            raise AssertionError(f"registry_tool {args} が失敗: {r.stdout} {r.stderr}")
        return r

    def check(self):
        return subprocess.run(
            [sys.executable, str(self.code / "check_sources.py")],
            capture_output=True, text=True)

    def registry(self):
        return json.loads((self.code / "出典登録簿.json").read_text(encoding="utf-8"))

    def save_registry(self, data):
        (self.code / "出典登録簿.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def setup_base(self):
        self.tool("init")
        r = self.tool("add-user", "--chat", "chat-1", "--message", "msg-1",
                      "--level", "1", "--timestamp", "2026-11-22T13:04:00+09:00",
                      stdin="ユーザーの決定文です。")
        self.user_id = r.stdout.strip()
        r = self.tool("add-doc", "--path", "本棚/規約.md", "--section", "## 核")
        self.doc_id = r.stdout.strip()
        r = self.tool("add-sysref", "--anchor", "## Safety")
        self.sysref_id = r.stdout.strip()
        self.tool("declare", "--path", "対象.md", "--section", "## 制約")
        self.tool("link", "--source", self.user_id, "--path", "対象.md",
                  "--section", "## 制約", "--paragraph", "1")
        self.tool("link", "--source", self.doc_id, "--path", "対象.md",
                  "--section", "## 制約", "--paragraph", "2")
        return self


def expect(cond, detail, output=""):
    if not cond:
        raise AssertionError(f"{detail}\n--- check output ---\n{output}")


def case_ok(c: Case):
    c.setup_base()
    r = c.check()
    expect(r.returncode == 0 and "指摘なし" in r.stdout, "正常系で指摘が出た", r.stdout + r.stderr)


def case_missing_id(c: Case):
    c.setup_base()
    reg = c.registry()
    bad = dict(reg["links"][0])
    bad["source_id"] = "SRC-0099"
    reg["links"].append(bad)
    c.save_registry(reg)
    r = c.check()
    expect(r.returncode == 1 and "存在しない出典ID" in r.stdout, "P1エラーが出ない", r.stdout)


def case_sysref_linked(c: Case):
    c.setup_base()
    reg = c.registry()
    bad = dict(reg["links"][0])
    bad["source_id"] = c.sysref_id
    reg["links"].append(bad)
    c.save_registry(reg)
    r = c.check()
    expect(r.returncode == 1 and "参照記録（R種）を出典として紐付けています" in r.stdout, "P2エラーが出ない", r.stdout)


def case_superseded_linked(c: Case):
    c.setup_base()
    r = c.tool("add-doc", "--path", "本棚/規約.md", "--section", "## 出典")
    new_id = r.stdout.strip()
    c.tool("supersede", "--id", c.user_id, "--by", new_id)
    r = c.check()
    expect("差し替え済みの出典を指しています" in r.stdout, "P3警告が出ない", r.stdout)


def case_unlinked_paragraph(c: Case):
    c.setup_base()
    p = c.home / "対象.md"
    p.write_text(TARGET + "\n第三の段落です。\n", encoding="utf-8")
    r = c.check()
    expect(r.returncode == 1 and "段落3に紐付けのある出典がありません" in r.stdout, "P4エラーが出ない", r.stdout)


def case_doc_drift(c: Case):
    c.setup_base()
    p = c.home / "本棚" / "規約.md"
    p.write_text(DOC.replace("核の文です。", "核の文が変わりました。"), encoding="utf-8")
    r = c.check()
    expect("原文の節が登録時から変わっています" in r.stdout, "P5警告が出ない", r.stdout)


def case_anchor_gone(c: Case):
    c.setup_base()
    p = c.home / "本棚" / "規約.md"
    p.write_text(DOC.replace("## 核\n", "## 核（改題）\n"), encoding="utf-8")
    r = c.check()
    expect(r.returncode == 1 and "が原文にありません" in r.stdout, "P5エラーが出ない", r.stdout)


def case_target_gone(c: Case):
    c.setup_base()
    p = c.home / "対象.md"
    p.write_text(TARGET.replace("\n第二の段落です。\n", "\n"), encoding="utf-8")
    r = c.check()
    expect(r.returncode == 1 and "所在記録の段落が現在の文書にありません" in r.stdout, "所在喪失エラーが出ない", r.stdout)


def case_target_moved(c: Case):
    c.setup_base()
    p = c.home / "対象.md"
    p.write_text(TARGET.replace("## 制約\n", "## 制約\n\n先頭に挿入された段落です。\n"), encoding="utf-8")
    r = c.check()
    expect("所在記録の段落が移動しています" in r.stdout, "移動の警告が出ない", r.stdout)


def case_quote_tampered(c: Case):
    c.setup_base()
    reg = c.registry()
    for e in reg["entries"]:
        if e["id"] == c.user_id:
            e["quote"] = "書き換えられた文です。"
    c.save_registry(reg)
    r = c.check()
    expect(r.returncode == 1 and "quote のハッシュが登録値と一致しません" in r.stdout, "P6エラーが出ない", r.stdout)


def case_not_declared(c: Case):
    c.setup_base()
    (c.home / "対象外.md").write_text("# 対象外\n\n## 制約\n\n紐付けのない段落です。\n", encoding="utf-8")
    r = c.check()
    expect(r.returncode == 0 and "指摘なし" in r.stdout, "宣言外の文書で発動した", r.stdout + r.stderr)


def case_sysref_reregistered(c: Case):
    c.setup_base()
    p = c.home / "workspace" / "system" / "system_prompt.md"
    p.write_text(SYS_PROMPT.replace("Safety text.", "Safety text changed."), encoding="utf-8")
    c.tool("add-sysref", "--anchor", "## Safety")
    r = c.check()
    expect(r.returncode == 0 and "指摘なし" in r.stdout, "R種再登録後は指摘なしのはず", r.stdout + r.stderr)


def case_superseded_doc_drift(c: Case):
    c.setup_base()
    r = c.tool("add-doc", "--path", "本棚/規約.md", "--section", "## 出典")
    new_id = r.stdout.strip()
    c.tool("supersede", "--id", c.doc_id, "--by", new_id)
    p = c.home / "本棚" / "規約.md"
    p.write_text(DOC.replace("核の文です。", "核の文が変わりました。"), encoding="utf-8")
    r = c.check()
    expect("変わっています" not in r.stdout, "差し替え済みのB種はP5対象外のはず", r.stdout)


def case_registry_missing(c: Case):
    c.setup_base()
    (c.code / "出典登録簿.json").unlink()
    r = c.check()
    expect(r.returncode == 1 and "登録簿がありません" in r.stdout, "登録簿なしのエラーが出ない", r.stdout)


def case_list_and_paragraphs(c: Case):
    c.setup_base()
    r = c.tool("paragraphs", "--path", "対象.md", "--section", "## 制約")
    expect("段落1: 第一の段落です。" in r.stdout and "段落2: 第二の段落です。" in r.stdout,
           "paragraphs の段落番号表示が不正", r.stdout)
    r = c.tool("list")
    expect(c.user_id in r.stdout and c.doc_id in r.stdout and c.sysref_id in r.stdout
           and "declare 対象.md ## 制約" in r.stdout,
           "list に登録内容が出ていない", r.stdout)
    expect("ユーザーの決定文です" not in r.stdout and "核の文です" not in r.stdout,
           "list が原文本文を含んでいる", r.stdout)


CASES = [
    ("sources_ok", case_ok),
    ("sources_missing_id", case_missing_id),
    ("sources_sysref_linked", case_sysref_linked),
    ("sources_superseded_linked", case_superseded_linked),
    ("sources_unlinked_paragraph", case_unlinked_paragraph),
    ("sources_doc_drift", case_doc_drift),
    ("sources_anchor_gone", case_anchor_gone),
    ("sources_target_gone", case_target_gone),
    ("sources_target_moved", case_target_moved),
    ("sources_quote_tampered", case_quote_tampered),
    ("sources_not_declared", case_not_declared),
    ("sources_registry_missing", case_registry_missing),
    ("sources_sysref_reregistered", case_sysref_reregistered),
    ("sources_superseded_doc_drift", case_superseded_doc_drift),
    ("sources_list_and_paragraphs", case_list_and_paragraphs),
]


def main():
    passed = failed = 0
    for name, fn in CASES:
        c = Case()
        try:
            fn(c)
            print(f"PASS {name}")
            passed += 1
        except Exception as e:
            print(f"FAIL {name}: {e}")
            failed += 1
        finally:
            c.cleanup()
    print(f"テスト：{passed} passed / {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
