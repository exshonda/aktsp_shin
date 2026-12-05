#!/usr/bin/env python3
"""2 回の run_suite.sh の結果をテストごとの合否で比べる．

usage: compare_results.py <workdir A> <workdir B> [<suite>...]

ブロックの分け方が違っても (カバレッジ計測用のビルドは L2MEM に入らず細かく
分かれる) 比べられるように，各ブロックの生のログ (<block>/run.log) から
テストごとの合否を求め，テスト名で突き合わせる．
  - マージ: "<名前>: Start" の次が "<名前>: OK" で，その間に "##" の行が無ければ PASS
    (ブロック全体の判定が FAIL でも，そこまでのテストは PASS と数える)
  - 強制マージ: run_test.py の judge_forced がテストごとに出す失敗の一覧に無ければ PASS
  - ログが無い (ビルドできなかった・実行していない) テストは NOT RUN
ブロック全体の判定 (run_test.py) が PASS のブロックの数も出す．
終了コード: 0 = すべてのテストの合否が同じ．
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_test  # noqa: E402


def block_results(d: Path) -> tuple[dict[str, str], bool | None]:
    tests = (d / "tests").read_text().split() if (d / "tests").exists() else []
    if not (d / "run.log").exists():
        return {t: "NOT RUN" for t in tests}, None
    lines = run_test.load_run_log(d)
    view = run_test.LogView(lines)
    if run_test.is_forced(d):
        ok, detail = run_test.judge_forced(d, view, True)
        failed = {l.strip().split(":", 1)[0] for l in detail.splitlines()[1:]}
        res = {t: ("FAIL" if t in failed else "PASS") for t, _ in run_test.forced_merge_plan(d / "out.c")}
        return res, ok
    ok, _ = run_test.judge_merge(d, view, "Kernel Exit..." in lines)
    res = {t: "NOT RUN" for t in tests}
    cur, bad = None, False
    for l in lines:
        if l.endswith(": Start"):
            cur, bad = l[:-len(": Start")], False
        elif l.startswith("##"):
            bad = True
        elif cur and l == f"{cur}: OK":
            res[cur] = "FAIL" if bad else "PASS"
            cur = None
    for t in res:
        if res[t] == "NOT RUN" and any(l == f"{t}: Start" for l in lines):
            res[t] = "FAIL"
    return res, ok


def suite_results(w: Path, suite: str):
    res: dict[str, str] = {}
    nblk = Counter()
    for d in sorted((w / suite).glob("b[0-9][0-9][0-9]*")):
        if not (d / "atk2-sc1_flash.bin").exists():
            continue
        r, ok = block_results(d)
        nblk["PASS" if ok else ("NOT RUN" if ok is None else "FAIL")] += 1
        for t, v in r.items():
            if t in res and res[t] != v:
                v = f"{res[t]}/{v}"
            res[t] = v
    return res, nblk


def main() -> int:
    a, b = Path(sys.argv[1]), Path(sys.argv[2])
    suites = sys.argv[3:] or sorted(p.name for p in a.iterdir() if (p / "selected.list").exists())
    ndiff = 0
    tot = {"A": Counter(), "B": Counter()}
    print(f"A = {a}\nB = {b}")
    print(f"{'suite':<28} {'A tests (P/F/N)':>18} {'A blocks':>9} {'B tests (P/F/N)':>18} {'B blocks':>9}  diff")
    for s in suites:
        ra, ba = suite_results(a, s)
        rb, bb = suite_results(b, s)
        ca, cb = Counter(ra.values()), Counter(rb.values())
        tot["A"].update(ca)
        tot["B"].update(cb)
        diffs = sorted(t for t in set(ra) | set(rb) if ra.get(t, "ABSENT") != rb.get(t, "ABSENT"))
        ndiff += len(diffs)
        fmt = lambda c: f"{c['PASS']}/{c['FAIL']}/{c['NOT RUN']}"
        print(f"{s:<28} {fmt(ca):>18} {sum(ba.values()):>9} {fmt(cb):>18} {sum(bb.values()):>9}  {len(diffs)}")
        for t in diffs[:20]:
            print(f"    {t}: A {ra.get(t, 'ABSENT')}  B {rb.get(t, 'ABSENT')}")
        for t in sorted(k for k, v in ra.items() if v != "PASS")[:5]:
            print(f"    (A not PASS) {t}: {ra[t]}")
        for t in sorted(k for k, v in rb.items() if v != "PASS")[:5]:
            print(f"    (B not PASS) {t}: {rb[t]}")
    fa, fb = tot["A"], tot["B"]
    print(f"total A: PASS {fa['PASS']} FAIL {fa['FAIL']} NOT RUN {fa['NOT RUN']}; "
          f"B: PASS {fb['PASS']} FAIL {fb['FAIL']} NOT RUN {fb['NOT RUN']}; differing tests {ndiff}")
    return 0 if ndiff == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
