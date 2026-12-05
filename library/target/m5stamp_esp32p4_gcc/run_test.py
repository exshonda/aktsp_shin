#!/usr/bin/env python3
"""gen_build.sh で作ったテストを M5Stamp P4 (ESP32-P4) の実機で実行し，ログで合否を判定する．

usage: run_test.py [--serial MAC] [--timeout SEC] [--no-flash] <outdir>...

書込みは esptool (フラッシュの 0x2000 番地から atk2-sc1_flash.bin)．書込み後の
リセットで USB が再接続されるので，再接続を待ってから USB-Serial/JTAG の
ログを読む．ポートは /dev/serial/by-id の MAC アドレスで決める (自動検出は
使わない．別の基板を触らないため)．

判定 (judge_merge / judge_forced) は「全部そろっていること」を確かめる:
  - 最初のリセット (書込み直後) 以外に USB の切断・ROM のバナーが無い
  - "AKTSP: boot <n>" (main から呼ばれるテストライブラリの初期化) の回数が
    予定どおり (マージ 1 回，強制マージはテスト数 + 1 回)
  - "Check point <n> passed." が 1 から欠けずに順に並ぶ
  - "## " で始まる行 (CheckErcd/CheckAssert の失敗，想定外のチェックポイント) が無い
  - マージ: 全テストの "<名前>: Start" / "<名前>: OK" と，最後に
    "Check point <expected_count> passed." "All check points passed." "Kernel Exit..."
  - 強制マージ: テストごとに "All check points passed." があり，最後の
    チェックポイント番号が out.c から求めた期待値 (forced_merge_plan) と一致
ログが途中で切れた (タイムアウト) ときは FAIL．生のログは <outdir>/run.log に残す．

--coverage HOST:PORT (カバレッジ計測．gen_build.sh を COVERAGE=1 で作ったもの):
  書込みの後，OpenOCD (Tcl ポート HOST:PORT．--serial と同じボードにつないでおく)
  でリセットして _start で止め，トレースを開始してからシリアルを開いて再開する
  (atk2_sc1_shin の utils/esp32p4/cov_session.py)．判定の後で止めて，トレースの
  残りと gcov のカウンタを <outdir>/cov/ に読み出し，再開する．<outdir>/cov/ は
  atk2_sc1_shin の utils/coverage/cov_report.py の入力になる．
  OpenOCD のリセットでは USB は再接続されないので，ROM のバナーは
  シリアルを開く前に出て，ログには入らない．
"""

from __future__ import annotations

import argparse
import errno
import os
import re
import select
import shutil
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path

DEFAULT_MAC = os.environ.get("P4_SERIAL", "30:ED:A0:EA:98:86")
ESPTOOL = os.environ.get(
    "ESPTOOL",
    os.path.expanduser("~/.espressif/python_env/idf6.1_py3.12_env/bin/python") + " -m esptool")
FLASH_OFFSET = "0x2000"
HERE = Path(__file__).resolve().parent
ATK2_DIR = Path(os.environ.get("ATK2_DIR", HERE / "../../../../atk2_sc1_shin")).resolve()

# リセットを示す行 (ROM のバナー，ブートローダのログ)
RESET_RE = re.compile(r"ESP-ROM:|^rst:0x|^I \(\d+\) boot")


def by_id(mac: str) -> str:
    return f"/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_{mac}-if00"


def check_no_reader(dev: str) -> None:
    """他のプロセスがポートを開いていないこと (fuser) を確かめる．"""
    real = os.path.realpath(dev)
    r = subprocess.run(["fuser", real], capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        raise RuntimeError(f"{real} is in use by pid {r.stdout.strip()} (fuser)")


def flash(dev: str, image: Path, log: Path) -> None:
    cmd = ESPTOOL.split() + ["--chip", "esp32p4", "--port", dev, "write-flash",
                             FLASH_OFFSET, str(image)]
    with open(log, "w") as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise RuntimeError(f"esptool failed rc={r.returncode} (see {log})")
    text = log.read_text(errors="replace")
    if "Hash of data verified" not in text:
        raise RuntimeError(f"esptool did not verify the image (see {log})")


class Reader:
    """USB-Serial/JTAG を読む．切断されたら再接続を待って読み続け，切断を記録する．"""

    def __init__(self, dev: str) -> None:
        self.dev = dev
        self.fd: int | None = None
        self.buf = b""
        self.lines: list[tuple[float, str]] = []
        self.events: list[tuple[float, str]] = []
        self.t0 = time.monotonic()

    def now(self) -> float:
        return time.monotonic() - self.t0

    def _open(self) -> bool:
        if not os.path.exists(self.dev):
            return False
        try:
            fd = os.open(self.dev, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            tty.setraw(fd)
            attr = termios.tcgetattr(fd)
            attr[2] &= ~termios.HUPCL      # 閉じても DTR/RTS を動かさない (リセットしない)
            termios.tcsetattr(fd, termios.TCSANOW, attr)
        except termios.error:
            pass
        self.fd = fd
        self.events.append((self.now(), "open"))
        return True

    def _close(self, why: str) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
            self.events.append((self.now(), why))

    def poll(self, dt: float) -> None:
        if self.fd is None:
            if not self._open():
                time.sleep(min(dt, 0.02))
                return
        r, _, _ = select.select([self.fd], [], [], dt)
        if not r:
            if not os.path.exists(self.dev):
                self._close("disconnect")
            return
        try:
            data = os.read(self.fd, 4096)
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return
            self._close(f"disconnect({errno.errorcode.get(e.errno, e.errno)})")
            return
        if not data:
            self._close("disconnect(eof)")
            return
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.lines.append((self.now(), line.decode("ascii", "replace").rstrip("\r")))

    def close(self) -> None:
        self._close("close")


def read_until(reader: Reader, done, timeout: float, linger: float) -> bool:
    """done(lines) が真になるか timeout まで読む．真になったら linger 秒読み足す．"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        reader.poll(0.05)
        if done([l for _, l in reader.lines]):
            stop = time.monotonic() + linger
            while time.monotonic() < stop:
                reader.poll(0.05)
            return True
    return False


CP_RE = re.compile(r"^Check point (\d+) passed\.$")
BOOT_RE = re.compile(r"^AKTSP: boot (\d+)$")


def common_problems(lines: list[str]) -> list[str]:
    """リセットの痕跡 (最初の "AKTSP: boot" より後の ROM のバナー等) と "##" の行．
    最初の起動のバナーは，エミュレータでは見え，実機では USB の再接続中で失われる．
    """
    probs = []
    first = next((i for i, l in enumerate(lines) if BOOT_RE.match(l)), len(lines))
    resets = [l for l in lines[first:] if RESET_RE.search(l)]
    if resets:
        probs.append(f"reset banner x{len(resets)}: {resets[0]!r}")
    errs = [l for l in lines if l.startswith("##")]
    if errs:
        probs.append(f"{len(errs)} error line(s): {errs[0]!r}")
    return probs


def disconnects_after_output(reader: Reader) -> list[str]:
    """出力が始まった後の切断 (= 実行中のリセット) を返す．"""
    if not reader.lines:
        return []
    t_first = reader.lines[0][0]
    return [f"{e} at {t:.1f}s" for t, e in reader.events
            if e.startswith("disconnect") and t > t_first]


def judge_merge(outdir: Path, reader: Reader, finished: bool) -> tuple[bool, str]:
    lines = [l for _, l in reader.lines]
    expected = int((outdir / "expected_count").read_text().strip())
    tests = (outdir / "tests").read_text().split()
    probs = common_problems(lines)
    probs += [f"USB {d}" for d in disconnects_after_output(reader)]
    boots = [l for l in lines if BOOT_RE.match(l)]
    if len(boots) != 1:
        probs.append(f"AKTSP boot lines: {len(boots)} (expected 1)")
    cps = [int(m.group(1)) for m in map(CP_RE.match, lines) if m]
    if cps != list(range(1, len(cps) + 1)):
        bad = next(i for i, c in enumerate(cps) if c != i + 1)
        probs.append(f"checkpoint sequence broken at #{bad + 1}: got {cps[bad]}")
    last = cps[-1] if cps else 0
    if last != expected:
        probs.append(f"last checkpoint {last}/{expected}")
    # "<名前>: Start" の次の Start/OK 行が同じ名前の OK であること (テストの完了)
    # 実行順は out.c 中の出現順と同じとは限らないので，集合として比べる
    events = [(l[:-len(": Start")], "S") if l.endswith(": Start") else (l[:-len(": OK")], "O")
              for l in lines if l.endswith(": Start") or l.endswith(": OK")]
    oked = [n for (n, k), nxt in zip(events, events[1:] + [("", "")])
            if k == "S" and nxt == (n, "O")]
    if sorted(oked) != sorted(tests) or len(events) != 2 * len(tests):
        started = [n for n, k in events if k == "S"]
        nxt = started[-1] if started else (tests[0] if tests else "?")
        probs.append(f"tests OK {len(oked)}/{len(tests)} (last started {nxt})")
    if lines.count("All check points passed.") != 1:
        probs.append(f"'All check points passed.' x{lines.count('All check points passed.')}")
    if "Kernel Exit..." not in lines:
        probs.append("no 'Kernel Exit...'")
    if not finished:
        probs.append("TIMEOUT")
    ok = not probs
    detail = f"{len(oked)}/{len(tests)} tests, check point {last}/{expected}"
    return ok, detail + ("" if ok else " | " + "; ".join(probs))


def forced_merge_plan(out_c: Path) -> list[tuple[str, int]]:
    """強制マージの out.c から，実行順のテスト ID と各テストの最終チェックポイントを得る．
    (rh850f1kms1_ccrh/run_test.py と同じ規則．README の「強制マージ」参照)
    """
    text = out_c.read_bytes().decode("euc_jp", "replace")
    order = re.findall(r'AktspOutputLog_0\("\\n=== (\S+) ==="\)', text)
    if not order:
        raise ValueError("forced merge: test order not found in out.c")
    id_re = re.compile("|".join(re.escape(t) for t in sorted(order, key=len, reverse=True)))
    cp_re = re.compile(r"\bAktsp(?:CheckPoint|CheckFinish)\((\d+)\)")
    best: dict[str, int] = {}
    finish: dict[str, int] = {}
    cfinish: dict[str, int] = {}
    last: dict[str, int] = {}
    # テストが 1 件だけのとき，AKTG はオブジェクト名にテスト ID を付けない
    # (TASK1 等) ので，ファイル全体をそのテストのものとして数える
    current = order[0] if len(order) == 1 else None
    prev = ""
    for line in text.splitlines():
        conditional = prev.strip().startswith("if (state == AK_TRUE)")
        if line.strip():
            prev = line
        m = id_re.search(line)
        if m and not (m.end() < len(line) and (line[m.end()].isdigit())):
            current = m.group(0)
        if current is None:
            continue
        c = cp_re.search(line)
        if c and int(c.group(1)) > 0:
            best[current] = max(best.get(current, 0), int(c.group(1)))
            last[current] = int(c.group(1))
        if 'AktspOutputLog_0("All check points passed.")' in line and current in last:
            d = cfinish if conditional else finish
            d[current] = max(d.get(current, 0), last[current])
    return [(t, finish.get(t, cfinish.get(t, best.get(t, 0)))) for t in order]


def judge_forced(outdir: Path, reader: Reader, finished: bool) -> tuple[bool, str]:
    lines = [l for _, l in reader.lines]
    plan = forced_merge_plan(outdir / "out.c")
    probs = common_problems([l for l in lines if not l.startswith("##")])
    probs += [f"USB {d}" for d in disconnects_after_output(reader)]
    # "AKTSP: boot n" ごとに区切る (n = 1..len(plan) がテスト，最後の 1 回は終了)
    sections: list[list[str]] = []
    for l in lines:
        if BOOT_RE.match(l):
            sections.append([])
        elif sections:
            sections[-1].append(l)
    fails = []
    npass = 0
    for i, (name, exp) in enumerate(plan):
        if i >= len(sections):
            fails.append(f"{name}: NOT RUN")
            continue
        sec = sections[i]
        cps = [int(m.group(1)) for m in map(CP_RE.match, sec) if m]
        why = []
        if f"=== {name} ===" not in sec:
            why.append("test header missing")
        if cps != list(range(1, len(cps) + 1)):
            why.append(f"checkpoint sequence {cps[:8]}")
        if not cps or cps[-1] != exp:
            why.append(f"last checkpoint {cps[-1] if cps else 0}/{exp}")
        if "All check points passed." not in sec:
            why.append("no 'All check points passed.'")
        errs = [l for l in sec if l.startswith("##")]
        if errs:
            why.append(errs[0])
        if why:
            fails.append(f"{name}: " + "; ".join(why))
        else:
            npass += 1
    if len(sections) != len(plan) + 1:
        probs.append(f"AKTSP boot lines: {len(sections)} (expected {len(plan) + 1})")
    if not finished:
        probs.append("TIMEOUT")
    ok = npass == len(plan) and not probs
    detail = f"forced merge {npass}/{len(plan)}"
    if probs:
        detail += " | " + "; ".join(probs)
    if fails:
        detail += "\n    " + "\n    ".join(fails[:20])
        if len(fails) > 20:
            detail += f"\n    ... ({len(fails)} failures)"
    return ok, detail


def is_forced(outdir: Path) -> bool:
    return "ENUM_AKTG_FORCE_MERGE_bootcnt" in (outdir / "out.c").read_bytes().decode("euc_jp", "replace")


def cov_module():
    sys.path.insert(0, str(ATK2_DIR / "utils" / "esp32p4"))
    import cov_session   # noqa: E402  (atk2_sc1_shin 側の道具)
    import trace_ocd     # noqa: E402
    return cov_session, trace_ocd


def wait_device(dev: str, timeout: float) -> None:
    """書込み後のリセットで USB が再接続されるのを待つ (開けるようになるまで)．"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(dev):
            try:
                fd = os.open(dev, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
                os.close(fd)
                return
            except OSError:
                pass
        time.sleep(0.1)
    raise RuntimeError(f"{dev} did not come back within {timeout}s")


def cov_start(outdir: Path, dev: str, mac: str, openocd: str):
    """OpenOCD でリセットして _start で止め，トレースを開始し，シリアルを開いてから
    再開する．(セッション, Reader, やり直した回数) を返す．
    トレースのエンコーダが詰まっていたら (書き込みが進まない) チップ全体を
    リセットして 1 回だけやり直す (atk2_sc1_shin doc/esp32p4_notes.md 14.4 節)．"""
    cs, to = cov_module()
    cov = outdir / "cov"
    for attempt in range(2):
        if cov.exists():
            shutil.rmtree(cov)
        sess = cs.CovSession(openocd, str(outdir / "atk2-sc1"), str(cov), mac)
        # 書込み後のリセットの直後は OpenOCD がつなぎ直している最中のことがある
        for i in range(10):
            try:
                sess.prepare()
                break
            except (cs.CovError, SystemExit, OSError) as e:
                if i == 9:
                    raise RuntimeError(f"coverage: prepare failed: {e}")
                time.sleep(1.0)
        reader = None
        try:
            sess.arm()
            # 再開する前にシリアルを開く (以後の出力を取りこぼさない)
            reader = Reader(dev)
            t0 = time.monotonic()
            while not reader._open():
                if time.monotonic() - t0 > 20:
                    raise RuntimeError(f"cannot open {dev}")
                time.sleep(0.05)
            sess.go()
            return sess, reader, attempt
        except SystemExit as e:
            sess.abort()
            if reader is not None:
                reader.close()
            raise RuntimeError(f"coverage: {e}")
        except cs.CovError as e:
            sess.abort()
            if reader is not None:
                reader.close()
            if attempt == 0 and "chip-reset" in str(e):
                print(f"  coverage: {e} -> chip reset and retry", flush=True)
                to.chip_reset(sess.ocd)
                time.sleep(3.0)
                wait_device(dev, 20.0)
                continue
            raise RuntimeError(f"coverage: {e}")
    raise RuntimeError("coverage: trace encoder stuck after chip reset")


def run_one(outdir: Path, dev: str, timeout: float, do_flash: bool,
            mac: str = "", openocd: str | None = None) -> tuple[bool, str]:
    forced = is_forced(outdir)
    if forced:
        nboot = len(forced_merge_plan(outdir / "out.c")) + 1
        done = lambda ls: sum(1 for l in ls if BOOT_RE.match(l)) >= nboot
    else:
        done = lambda ls: "Kernel Exit..." in ls
    check_no_reader(dev)
    t0 = time.monotonic()
    if do_flash:
        flash(dev, outdir / "atk2-sc1_flash.bin", outdir / "flash.log")
    sess = None
    cov_note = ""
    if openocd:
        wait_device(dev, 20.0)
        sess, reader, retried = cov_start(outdir, dev, mac, openocd)
        if retried:
            sess.run["chip_reset_retry"] = retried
    else:
        reader = Reader(dev)
    try:
        finished = read_until(reader, done, timeout, linger=1.0)
    finally:
        reader.close()
        if sess is not None:
            sess.abort()
    elapsed = time.monotonic() - t0
    with open(outdir / "run.log", "w") as f:
        for t, e in reader.events:
            f.write(f"[{t:8.3f}] <{e}>\n")
        for t, l in reader.lines:
            f.write(f"[{t:8.3f}] {l}\n")
    ok, detail = (judge_forced if forced else judge_merge)(outdir, reader, finished)
    if sess is not None:
        # 止めて，トレースの残りと gcov のカウンタを読む (判定の後．テストは終わっている)
        try:
            cov_ok = sess.finish()
        except (SystemExit, Exception) as e:   # noqa: BLE001  計測の失敗は判定と別に報告する
            cov_ok = False
            sess.run["error"] = repr(e)
        tm = sess.run.get("trace_meta", {})
        sess.write_run(block=str(outdir), verdict="PASS" if ok else "FAIL",
                       detail=detail.splitlines()[0], serial_lines=len(reader.lines))
        cov_note = (f" [cov {'ok' if cov_ok else 'NG'}: trace {tm.get('bytes')} bytes, "
                    f"max/poll {tm.get('max_delta')}, gcov rc {sess.run.get('gcov_from_mem', {}).get('rc')}]")
    return ok, f"{detail} ({elapsed:.1f}s){cov_note}"


class LogView:
    """run.log から読み戻したログ (判定関数に渡す)．"""

    def __init__(self, lines: list[str]) -> None:
        self.lines = [(float(i), l) for i, l in enumerate(lines)]
        self.events: list[tuple[float, str]] = []


def load_run_log(outdir: Path) -> list[str]:
    out = []
    for l in (outdir / "run.log").read_text(errors="replace").splitlines():
        m = re.match(r"^\[\s*[0-9.]+\] (.*)$", l)
        if m and not m.group(1).startswith("<"):
            out.append(m.group(1))
    return out


def selftest(merge_dir: Path, forced_dir: Path) -> int:
    """判定の陽性対照: PASS した実機のログを壊して，FAIL になることを確かめる．"""
    def mutate(lines: list[str], kind: str) -> list[str]:
        ls = list(lines)
        cps = [i for i, l in enumerate(ls) if CP_RE.match(l)]
        mid = cps[len(cps) // 2]
        if kind == "pass":
            return ls
        if kind == "truncated":            # 途中で切れた (出力が止まった)
            return ls[:mid]
        if kind == "reset":                # 途中でリセットして最初からやり直した
            boot = [l for l in ls if BOOT_RE.match(l)][0]
            return ls[:mid] + ["ESP-ROM:esp32p4-eco2-20240710", "rst:0x7 (HP_SYS_HP_WDT_RESET)", boot] + ls[mid - 3:]
        if kind == "reboot_silent":        # バナー無しで "AKTSP: boot" からやり直した
            boot = [l for l in ls if BOOT_RE.match(l)][0]
            return ls[:mid] + [boot] + ls
        if kind == "error_line":           # CheckAssert の失敗
            return ls[:mid] + ["## Assertion `ercd == E_OK' failed at out.c:1."] + ls[mid:]
        if kind == "dup_checkpoint":       # 同じチェックポイントを 2 回通った
            return ls[:mid] + [ls[mid]] + ls[mid:]
        if kind == "skip_checkpoint":      # チェックポイントが 1 つ欠けた
            return ls[:mid] + ls[mid + 1:]
        if kind == "no_all_passed":        # 合格の出力が無い (最初の 1 つを消す)
            i = ls.index("All check points passed.")
            return ls[:i] + ls[i + 1:]
        if kind == "empty":
            return []
        raise ValueError(kind)

    lines_m, lines_f = load_run_log(merge_dir), load_run_log(forced_dir)
    ng = 0
    for kind in ["pass", "truncated", "reset", "reboot_silent", "error_line", "dup_checkpoint",
                 "skip_checkpoint", "no_all_passed", "empty"]:
        for d, lines, judge in ((merge_dir, lines_m, judge_merge), (forced_dir, lines_f, judge_forced)):
            ls = mutate(lines, kind)
            finished = kind not in ("truncated", "empty")
            ok, detail = judge(d, LogView(ls), finished)
            want = kind == "pass"
            mark = "ok" if ok == want else "WRONG"
            ng += ok != want
            print(f"[{mark}] {kind:16s} {judge.__name__:12s} -> {'PASS' if ok else 'FAIL'}: {detail.splitlines()[0][:100]}")
    print("selftest:", "all verdicts as expected" if ng == 0 else f"{ng} WRONG verdict(s)")
    return 0 if ng == 0 else 1


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        return selftest(Path(sys.argv[2]), Path(sys.argv[3]))
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default=DEFAULT_MAC, help="MAC address in /dev/serial/by-id")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--no-flash", action="store_true", help="do not write (positive control)")
    ap.add_argument("--coverage", metavar="HOST:PORT",
                    help="OpenOCD Tcl port of the same board: collect gcov counters and trace into <outdir>/cov")
    ap.add_argument("outdirs", nargs="+", type=Path)
    args = ap.parse_args()
    dev = by_id(args.serial)
    if not os.path.exists(dev):
        print(f"ERROR: {dev} not found")
        return 2
    npass = 0
    for d in args.outdirs:
        try:
            ok, detail = run_one(d, dev, args.timeout, not args.no_flash, args.serial, args.coverage)
        except (RuntimeError, OSError, ValueError) as e:
            ok, detail = False, f"ERROR {type(e).__name__}: {e}"
        npass += ok
        print(f"{'PASS' if ok else 'FAIL'} {d}: {detail}", flush=True)
    print(f"{npass}/{len(args.outdirs)} passed")
    return 0 if npass == len(args.outdirs) else 1


if __name__ == "__main__":
    sys.exit(main())
