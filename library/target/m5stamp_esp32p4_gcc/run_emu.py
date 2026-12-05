#!/usr/bin/env python3
"""gen_build.sh で作ったテストを esp-emulator (esp-emu) で実行し，ログで合否を判定する．

usage: run_emu.py [--timeout SEC] <outdir>...

実機用の run_test.py と同じ判定 (judge_merge / judge_forced) を使う．
  - イメージ: フラッシュ全体 (0 番地から 16MB) を esptool merge-bin で作る
    (<outdir>/atk2-sc1_emu.bin．判定の後に消す．make は呼ばない)
  - ROM: IDF の esp-rom-elfs の rev0 ROM，eFuse: v1.3 (毎回作り直す．
    エミュレータが終了時に書き戻すため)．doc/esp32p4_notes.md 7 章
  - --console usb-jtag: 標準出力が USB-Serial/JTAG (EP1) の出力になる
  - --exit-on "Kernel Exit...": マージは target_exit が，強制マージは最後の
    テストの後に main が出す．出たらエミュレータが終了コード 0 で終わる
  - --timeout: 出なければ打ち切る (判定は FAIL)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_test  # noqa: E402

HOME = Path.home()
ESP_EMU = os.environ.get("ESP_EMU", str(HOME / "tools/esp-emulator/bin-v1.4.0/esp-emu"))
ESP_EMU_ROM = os.environ.get("ESP_EMU_ROM",
                             str(HOME / ".espressif/tools/esp-rom-elfs/20241011/esp32p4_rev0_rom.elf"))
MAKE_EFUSE = os.environ.get("ESP_EMU_MAKE_EFUSE", str(HOME / "tools/esp-emulator/tools/make-efuse.py"))
EXIT_ON = "Kernel Exit..."
ATK2_DIR = Path(os.environ.get("ATK2_DIR", Path(__file__).resolve().parents[4] / "atk2_sc1_shin"))


class EmuLog:
    """run_test の判定関数に渡すための，実機の Reader と同じ形のログ．"""

    def __init__(self, lines: list[tuple[float, str]]) -> None:
        self.lines = lines
        self.events: list[tuple[float, str]] = []


def run_one(outdir: Path, timeout: float, keep_image: bool) -> tuple[bool, str]:
    forced = run_test.is_forced(outdir)
    # フラッシュ全体のイメージは，gen_build.sh が作ったアプリイメージ (atk2-sc1.bin) から
    # esptool merge-bin で作る．make emu-image は使わない (ソースが gen_build.sh の後で
    # 変わっていると，AKTSP_CDEFS 無しで作り直してしまう．2026-12-06 に実際に起きた:
    # ENABLE_RETURN_MAIN の無いバイナリができ，強制マージの 2 件目以降が走らなかった)
    app = outdir / "atk2-sc1.bin"
    if not app.exists():
        raise RuntimeError(f"{app} not found (run gen_build.sh)")
    boot = ATK2_DIR / "target/m5stamp_esp32p4_gcc/boot"
    image = outdir / "atk2-sc1_emu.bin"
    image.unlink(missing_ok=True)
    r = subprocess.run(run_test.ESPTOOL.split() + [
        "--chip", "esp32p4", "merge-bin", "-o", str(image), "--flash-mode", "dio",
        "--flash-freq", "80m", "--flash-size", "16MB", "--pad-to-size", "16MB",
        "0x2000", str(boot / "bootloader.bin"), "0x8000", str(boot / "partition-table.bin"),
        "0x10000", str(app)], capture_output=True)
    if r.returncode != 0 or not image.exists():
        raise RuntimeError(f"merge-bin failed: {r.stdout.decode('utf-8', 'replace').strip()[-200:]}")
    efuse = outdir / "emu.efuse"
    subprocess.run(["python3", "-I", MAKE_EFUSE, "--chip", "esp32p4", "--chip-rev", "1.3",
                    "-o", str(efuse)], check=True, capture_output=True)
    cmd = [ESP_EMU, "--chip", "esp32p4", "--firmware", str(image), "--rom", ESP_EMU_ROM,
           "--efuse", str(efuse), "--console", "usb-jtag",
           "--exit-on", EXIT_ON, "--timeout", f"{timeout:g}s"]
    t0 = time.monotonic()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                       timeout=timeout + 60)
    elapsed = time.monotonic() - t0
    out = p.stdout.decode("ascii", "replace")
    lines = [(0.0, l.rstrip("\r")) for l in out.split("\n")]
    if lines and lines[-1][1] == "":
        lines.pop()
    with open(outdir / "emu.log", "w") as f:
        f.write(f"# {' '.join(cmd)}\n# rc={p.returncode}\n")
        f.write(out)
        f.write("\n# stderr\n" + p.stderr.decode("utf-8", "replace"))
    # --exit-on で終わったか (終了コード 0 かつ文字列あり)．--timeout でも 0 で
    # 終わることがあるので，文字列の有無も見る
    finished = p.returncode == 0 and any(l == EXIT_ON or l.endswith(EXIT_ON) for _, l in lines)
    log = EmuLog(lines)
    if forced:
        ok, detail = run_test.judge_forced(outdir, log, finished)
    else:
        ok, detail = run_test.judge_merge(outdir, log, finished)
    if not keep_image:
        image.unlink(missing_ok=True)
    return ok, f"{detail} (emu rc={p.returncode}, {elapsed:.1f}s)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--keep-image", action="store_true")
    ap.add_argument("outdirs", nargs="+", type=Path)
    args = ap.parse_args()
    npass = 0
    for d in args.outdirs:
        try:
            ok, detail = run_one(d, args.timeout, args.keep_image)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            ok, detail = False, f"ERROR {type(e).__name__}: {e}"
        npass += ok
        print(f"{'PASS' if ok else 'FAIL'} {d}: {detail}", flush=True)
    print(f"{npass}/{len(args.outdirs)} passed")
    return 0 if npass == len(args.outdirs) else 1


if __name__ == "__main__":
    sys.exit(main())
