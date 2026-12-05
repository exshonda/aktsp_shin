# M5Stamp P4 (ESP32-P4, atk2_sc1_shin, GCC) で AKTSP を動かす

[atk2_sc1_shin](https://github.com/exshonda/atk2_sc1_shin) の `m5stamp_esp32p4_gcc` ターゲット
(ESP32-P4 rev v1.3，RISC-V，CLIC) に対して，Linux 上で AKTSP のテストプログラムを生成・ビルドし，
実機 (esptool で書き込み，USB-Serial/JTAG のログで判定) とエミュレータ (esp-emulator) で実行する．
`aktb.sh` のメニューは使わない．RH850/F1KM-S1 版 (`../rh850f1kms1_ccrh/`) を雛形にした．

## 前提

- aktsp と ATK2 を並べて置く (`ATK2_DIR` で変更可)
  ```
  aktsp_shin/
  atk2_sc1_shin/     ブランチ esp32p4/phase4 以降 (ENABLE_RETURN_MAIN と下記の修正が要る)
  ```
- riscv32-esp-elf GCC (`~/.espressif/tools/riscv32-esp-elf/esp-14.2.0_20260121`．
  atk2 側の `Makefile.chip` の既定)
- esptool (`~/.espressif/python_env/idf6.1_py3.12_env/bin/python -m esptool`．`ESPTOOL` で変更可)
- Ruby 2.x/3.x (AKTG)，Python 3.10+
- エミュレータ: esp-emulator v1.4.0 (`~/tools/esp-emulator/bin-v1.4.0/esp-emu`)，IDF の
  `esp-rom-elfs` の rev0 ROM，`make-efuse.py` (atk2_sc1_shin `doc/esp32p4_notes.md` 7 章)

## スクリプト

| スクリプト | 役割 |
|---|---|
| `expand_tesry.sh <outdir> <cmy>...` | `.cmy` を個別の YAML に展開 (rh850 版と同じ) |
| `gen_build.sh <outdir> <yaml>...` | AKTG → Makefile 生成 → make．`atk2-sc1_flash.bin`，`expected_count`，`tests` を作る |
| `run_test.py <outdir>...` | 実機に書き込んで実行し，ログで判定 |
| `run_emu.py <outdir>...` | esp-emulator で実行し，同じ判定 |
| `run_suite.sh [--emu] <suite>... [-- <workdir> [<block>]]` | テスト群を一括で生成・ビルド・実行 (`all` で全群) |

```sh
T=library/target/m5stamp_esp32p4_gcc
$T/expand_tesry.sh /tmp/tesry syssrv_test/sc1/task/ActivateTask/normal_tesry/ActivateTask_normal.cmy
$T/gen_build.sh obj/p4/t1 /tmp/tesry/ActivateTask_normal/ActivateTask_normal_000[1-5].yaml
$T/run_test.py obj/p4/t1            # 実機 (MAC 30:ED:A0:EA:98:86．--serial で変更)
$T/run_emu.py obj/p4/t1             # エミュレータ

$T/run_suite.sh all                 # SC1 の全テスト群を実機で (obj/p4suite/<群>/)
$T/run_suite.sh --emu all -- obj/p4emu
```

### ターゲット依存部 (aktsp_target_lib.*)

- **割込みの発生**: 割込み番号 `AKTSP_INTNO_A`〜`N`，`HWCNT` には，誰も使わない周辺 (H264 と
  その DMA，JPEG，PPA，ISP) の割込みマトリクスの割込み源 (95, 96, 100, 115〜126) を当てる．
  cfg がそれを CLIC の線につなぐ．`AktspRaiseInterrupt` は線をエッジ検出にして `IP` を 1 にする
  (レベル検出の線の `IP` は入力に従うので書いても残らない)．`AktspClearIntRequest`
  (ISR の先頭で呼ばれる) が `IP` を 0 にする．線は `kernel_clic_line_tbl` で引く．
- **割込み優先度** (`configure.yaml`): CLIC のレベルは 1〜7 しかない．C2ISR を 1〜5 (既定のまま)，
  C1ISR を `INT_PRI_ISR1_MID` = 6，`INT_PRI_ISR1_HIGH` = 7 にした．`INT_PRI_ISR1_LOW` は
  SC1 のどのテストも使わない (`.cmy` を数えて 0 件) ので，未定義の名前にしてある
  (使われたらコンパイルエラーになる)．
- **C1ISR**: RISC-V 依存部は C1ISR (`C1ISRMain<名前>`) をレジスタを保存した普通の関数として呼ぶ．
  `AKTSP_C1ISR_ENTRY` は `callevel_stat` に `TSYS_ISR1` を立てて本体を呼び，戻したら元に戻す
  (V850 版の `PRE_C1ISR` / `POST_C1ISR` と同じ)．
- **CPU 例外 / プロテクションフック**: `unimp` (不正命令)．RISC-V 依存部は次の命令から再開する．
- **スタックオーバフロー (スタックポインタ方式)**: C のコードの途中でスタックポインタを
  書き換えると局所変数の読み書きが壊れるので，`aktsp_call_with_sp` (アセンブリ) で
  ずらしたスタックポインタの上で関数を呼ぶ．`AKTSP_RETURN_IN_STACK_OVERFLOW_S` は
  スタックポインタをずらして `kernel_exit_task` へ分岐する．
- **スタックサイズ**: タスク 2048，フック分 2048，C2ISR 1 個 512，予備 512 バイト
  (L2MEM の .bss 側は 384KB あるので，共有スタックの本数で減らさない)．
- `aktsp_target_include.h`: additional_test の一部がカーネルの `sus_all_cnt` / `sus_os_cnt` を
  直接読むので，`kernel_` 付きの名前に向ける．
- `AktspInitializeTargetTestLib` は main から呼ばれるたびに `AKTSP: boot <n>` を出す
  (最初の 1 回は USB ホストの再接続を待ってから)．判定はこれでブートを数える．

### gen_build.sh の要点

- Makefile は `atk2_sc1_shin/obj/obj_m5stamp_esp32p4/Makefile` から毎回 sed で生成する．
  **置換が 1 つでも外れたら止める** (変更行数 14 を検査)．加えて，cfg_py の `$ERROR$` の回避
  (標準エラーの `error:` で失敗にする `CFG_CHECK_ERR`) が 4 か所 (pass1/2/3，offset) で
  使われていることを検査する．
- Python 版 cfg は EUC-JP の arxml を読めないので，UTF-8 化したコピーを置く．
- **L2MEM の大きさ**: ロード領域 (`.text`/`.rodata`/`.data`) は約 179KB (`sram_low`)，
  .bss とスタックは 384KB (`sram_high`)．あふれるとリンカが
  `will not fit in region` / `is not within region` / `region ... overflowed` で止まる
  (リンカスクリプトの MEMORY)．syssrv の 100 件のブロックは 150〜178KB で，入らない
  ブロックは `run_suite.sh` が半分に分けて作り直す (SuspendAllInterrupts_error1 等は
  1 件 30KB を超え，6 段まで分かれる)．modistarc は 67 件で約 384KB あった．
- 強制マージ (`AKTG_EXTRA` に `-f`) では `-DENABLE_RETURN_MAIN` を足す．
- `AKTG_CONF` で AKTG の環境設定ファイルを変えられる (additional_test の
  HardwareCounter_N_001_4_2/3 は独自の configure を持つ．`run_suite.sh` が割込み優先度だけ
  P4 用に直したものを作る)．

## 合否判定 (run_test.py / run_emu.py)

AKTSP 本来の判定 (シリアルログの `All check points passed.`) に，ログが欠けた・途中で
リセットした場合を PASS にしないための検査を足した．生のログは `<outdir>/run.log`
(エミュレータは `emu.log`)．

- 書き込み: `esptool --chip esp32p4 --port /dev/serial/by-id/...<MAC>-if00 write-flash 0x2000`．
  ポートは MAC アドレスで決め，自動検出は使わない (別の基板を触らないため)．開く前に `fuser` で
  読み手がいないことを確かめる．`Hash of data verified` が無ければ FAIL．
- 読み取り: 書き込み後のリセットで USB が再接続されるので，切断されたら再接続を待って読み続ける．
  アプリは USB の SOF が約 1000 回進むまで待ってから出力する．
- **マージ**: 次をすべて満たすと PASS
  - `AKTSP: boot` がちょうど 1 回，最初の `AKTSP: boot` より後に ROM のバナー
    (`ESP-ROM:`，`rst:0x`，ブートローダのログ) が無い，出力が始まった後に USB の切断が無い
  - `Check point <n> passed.` が 1 から欠けず重複せず並び，最後が `expected_count`
    (`out.c` の最大のチェックポイント番号)
  - `##` で始まる行 (CheckErcd/CheckAssert の失敗，想定外のチェックポイント，WaitCheckPoint の
    タイムアウト) が無い
  - 全テストについて `<名前>: Start` の次が `<名前>: OK`，`All check points passed.` が 1 回，
    `Kernel Exit...` がある．タイムアウト (既定 120 秒) 前に `Kernel Exit...` が出る
- **強制マージ**: `AKTSP: boot` で区切り，テストごとに `=== <名前> ===`，
  `All check points passed.`，`##` 行が無いこと，チェックポイントが 1 から並び最後が期待値
  (rh850 版と同じ規則で `out.c` から求める: 無条件の合格出力の直前 > 条件付きの合格出力の直前 >
  最大値)．ブート数はテスト数 + 1 (最後のテストの後に main が 1 回呼ぶ)．
- エミュレータは `--console usb-jtag` (標準出力が USB-Serial/JTAG の EP1)，
  `--exit-on "Kernel Exit..."` (マージは target_exit，強制マージは最後に main が出す)，
  `--timeout` で打ち切り．文字列が出ずに終わったら FAIL．

### 判定の陽性対照 (失敗を FAIL にできること)

| 対照 | 結果 |
|---|---|
| 期待値をずらしたテスト (ActivateTask_normal_0001 の post_condition の actcnt 2 → 3) | 実機 FAIL `## Task actcnt Error!! OS : 2, TESRY : 3.`，エミュレータも FAIL |
| `expected_count` を 34 → 35 にずらす | 実機・エミュレータとも FAIL `last checkpoint 34/35` |
| 書き込まずに実行 (`--no-flash`．リセットが起きず何も出ない) | FAIL `AKTSP boot lines: 0 ... TIMEOUT` |
| `run_test.py --selftest <マージのdir> <強制マージのdir>`: PASS した実機のログを，途中で切る・途中でリセット (バナーあり/なし)・`##` 行を足す・チェックポイントを重複/欠落・合格の出力を消す・空にする | 18 通りすべて期待どおり (PASS は元のログだけ) |
| gen_build.sh の置換の検査: 元の Makefile の `APPLNAME = sample1` の空白を変えた ATK2_DIR | `expected 14 changed lines, got 13` で停止 |
| CFG_CHECK_ERR の検査: 元の Makefile から CFG_CHECK_ERR を外した ATK2_DIR | `CFG_CHECK_ERR is used 0 times` で停止 |
| cfg の `$ERROR$`: 既定の configure.yaml (C1ISR 優先度 8) で生成 | pass2 が `error: ... illegal OsIsrInterruptPriority(8)` を出し，終了コードは 0 だが Makefile の検査で `*** cfg reported errors` → make 失敗 |
| L2MEM あふれ | syssrv の 100 件のブロックでリンカが `is not within region 'sram_low'` で失敗し，分割して作り直した |

## 結果 (2026-12-06)

RESULTS_TABLE

## 対象外のテスト群

| テスト群 | 理由 |
|---|---|
| icisr_test，atypical_syssrv_test | sc1-mc / sc3-mc のみ (マルチコア) |
| ioc_test | sc1-mc / sc3 / sc3-mc のみ |
| protection_test/sc3，memory_protection 等 | SC3 |
| check_bugfix (nthookstk) | 非信頼フック用スタック (SC3/マルチコア) の AKTG の修正確認 |
| atypical_hwcounter_test/test*/sc1 | テストごとに，ハードウェアカウンタの現在値を台本どおりに返す専用の `target_hw_counter.c` (nios2 用) に OS 側を差し替える必要がある．P4 用の差し替え版は作っていない (未実施) |
| additional_test/sc1/nontesry_test | TESRY でない手書きのテストで，判定に nios2 用の gdb スクリプトを使う (未実施)．このうち ShutdownOS_E_002_0005 は TESRY 版 (notmerge_tesry) も additional_test にあり，下記のとおり FAIL する |

## 失敗の調べ方

- `run.log` に行ごとの受信時刻がある．`##` 行，最後の `Check point`，`AKTSP: boot` の数を見る．
- 強制マージで 1 件ハングすると，以降のテストは NOT RUN になる (タイムアウトまで待つ)．
  1 件だけのブロックを作り直して確かめる (`gen_build.sh` に YAML を 1〜2 個渡す)．
- OS 側を直すときは，修正前の ATK2 を `ATK2_DIR` に指定して同じ YAML で作り，
  修正前 FAIL / 修正後 PASS を確かめる (git worktree が便利)．
