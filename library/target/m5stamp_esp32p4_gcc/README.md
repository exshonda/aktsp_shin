# M5Stamp P4 (ESP32-P4, atk2_sc1_shin, GCC) で AKTSP を動かす

[atk2_sc1_shin](https://github.com/exshonda/atk2_sc1_shin) の `m5stamp_esp32p4_gcc` ターゲット
(ESP32-P4 rev v1.3，RISC-V，CLIC) に対して，Linux 上で AKTSP のテストプログラムを生成・ビルドし，
実機 (esptool で書き込み，USB-Serial/JTAG のログで判定) とエミュレータ (esp-emulator) で実行する．
`aktb.sh` のメニューは使わない．RH850/F1KM-S1 版 (`../rh850f1kms1_ccrh/`) を雛形にした．

## 前提

- aktsp と ATK2 を並べて置く (`ATK2_DIR` で変更可)
  ```
  aktsp_shin/
  atk2_sc1_shin/     ブランチ esp32p4/phase4 以降 (ENABLE_RETURN_MAIN と下記の修正が要る．カバレッジは esp32p4/phase6 以降)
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
| `compare_results.py <workdirA> <workdirB> [<suite>...]` | 2 つの実行のテストごとの合否を比べる (計装の有無で合否が変わらないことの確認) |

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
- **CPU 例外 / プロテクションフック**: `unimp` (不正命令．16 ビットの `c.unimp` になる)．
  RISC-V 依存部は次の命令から再開する．`CPU_EXC_INSN32=1` でビルドすると 32 ビットの
  不正命令 `csrrw x0, cycle, x0` (0xc0001073．cycle は読み出し専用) にする (下の
  「CPU 例外を 32 ビット命令で起こす」)．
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
  ブロックは `run_suite.sh` が半分に分けて作り直す (SuspendAllInterrupts_error1 を含む
  ブロックは 6 段まで分かれた)．modistarc は 67 件で約 384KB あった．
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

atk2_sc1_shin の esp32p4/phase4 (下記の修正をすべて入れた版) で `run_suite.sh all` を実機
(M5Stamp P4，rev v1.3) とエミュレータで流した結果．テスト数は AKTG が展開した後の数
(YAML 1 個が `_1`, `_2` の複数テストになることがある)．時間はビルドと実行 (書き込みを含む) の
実時間．ブロックは 1 つのロードモジュール (L2MEM に入らなければ分割した後の数)．

| テスト群 | YAML | ビルド | ブロック | テスト | PASS | FAIL | 方式 | 実機の時間 | エミュレータ |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| syssrv | 7,178 | 7,178 | 127 | 7,247 | 7,247 | 0 | マージ | ビルド 286s / 実行 655s | ビルド 332s / 実行 1147s |
| modistarc | 67 | 66 | 6 | 66 | 66 | 0 | マージ | ビルド 42s / 実行 26s | ビルド 43s / 実行 54s |
| stack_monitoring | 240 | 240 | 16 | 240 | 240 | 0 | 強制マージ | ビルド 8s / 実行 73s | ビルド 10s / 実行 144s |
| cpu_exception_merge | 9 | 9 | 1 | 9 | 9 | 0 | マージ | ビルド 2s / 実行 4s | ビルド 1s / 実行 9s |
| cpu_exception_notmerge | 53 | 53 | 4 | 53 | 53 | 0 | 強制マージ | ビルド 2s / 実行 18s | ビルド 3s / 実行 36s |
| illegal_terminate_task | 3,240 | 3,240 | 58 | 3,240 | 3,240 | 0 | 強制マージ | ビルド 83s / 実行 316s | ビルド 103s / 実行 525s |
| illegal_terminate_c2isr | 84 | 84 | 4 | 84 | 84 | 0 | 強制マージ | ビルド 3s / 実行 18s | ビルド 3s / 実行 36s |
| add_merge | 124 | 124 | 10 | 126 | 126 | 0 | マージ | ビルド 323s / 実行 51s | ビルド 308s / 実行 90s |
| add_notmerge | 155 | 155 | 16 | 166 | 165 | 1 | 強制マージ | ビルド 8s / 実行 72s | ビルド 9s / 実行 144s |
| add_stack_monitoring | 8 | 8 | 1 | 8 | 8 | 0 | 強制マージ | ビルド 1s / 実行 5s | ビルド 1s / 実行 9s |
| add_illegal_terminate_task | 2 | 2 | 2 | 2 | 2 | 0 | 強制マージ | ビルド 1s / 実行 9s | ビルド 2s / 実行 18s |
| add_hwcounter_2 | 3 | 3 | 1 | 3 | 3 | 0 | 強制マージ | ビルド 1s / 実行 4s | ビルド 1s / 実行 9s |
| add_hwcounter_3 | 3 | 3 | 3 | 3 | 3 | 0 | 強制マージ | ビルド 80s / 実行 16s | ビルド 79s / 実行 27s |
| **合計** | **11,166** | **11,165** | **249** | **11,247** | **11,246** | **1** | | **35 分 7 秒** | **52 分 23 秒** |

- **FAIL 1 件: additional_test の ShutdownOS_E_002_0005** (実機・エミュレータとも)．ShutdownHook の
  中で `ShutdownOS(E_OK)` を呼び，それが戻って次のチェックポイントを通ることを期待するテスト．
  ATK2 1.4.2 のカーネル共通部 (`kernel/osctl_manage.c` の `ShutdownOS`) は，呼べない処理単位からの
  呼出しも `E_OS_SHUTDOWN_FATAL` としてシャットダウンを続ける (ShutdownHook は 2 度呼ばない) ので，
  `Check point 1` の後に `Kernel Shutdown...` になる．additional_test には同名の手書きテスト
  (`nontesry_test/syssrv_test/ShutdownOS/ShutdownOS_E_002_0005`，nios2 の gdb で判定) があり，
  TESRY 版は AKTG の生成コードでは判定できない形になっている．**P4 移植の不具合ではない**
  (カーネル共通部の仕様と，テストの期待の違い．OS 側は変更していない)．
- **実行不可 1 件: ActivateTask_modistarc_0003**．1 件だけでロード領域を約 270KB (-O2．-Os でも
  約 230KB) 使い，L2MEM のロード領域 (約 179KB) に入らない．`NOT BUILT` として数える．
- 実機とエミュレータの結果は同じ (全テストの合否が一致)．

### 見つけて直した不具合

AKTSP の初回の実行 (修正前) で見つかり，atk2_sc1_shin (ブランチ esp32p4/phase4) で直したもの．
どれも修正前の版で FAIL，修正後の版で PASS を実機で確かめた (`ATK2_DIR` に修正前の木を指定して
同じ YAML で作り比べた)．詳細は atk2_sc1_shin の `doc/esp32p4_notes.md` 11 章．

| commit | 不具合 (P4 移植) | 修正前 (実機) | 修正後 (実機) |
|---|---|---|---|
| f734798 | 割込みの許可・禁止で CLIC の保留 (IP) を消していた | syssrv の 2 ブロック FAIL (DisableInterruptSource_nml_1_0002，nml_2_0037 で `AktspWaitCheckPoint` のタイムアウト．ブロックの残り 146 件は未実行) | 108/108，100/100 PASS (エミュレータも同じ) |
| b8d51b3 | スタックモニタリングが無効だと `kernel_ostk` が `--gc-sections` で消える | modistarc，cpu_exception (merge/notmerge) が pass3 の cfg_py の例外でビルドできない | ビルドでき PASS |
| 8bf7868 | C2ISR から戻ったときに OS スタックのマジックナンバーを調べていなかった | stack_monitoring NM_4 の 14 件，illegal_terminate_c2isr の 28 件，additional stack_monitoring_005 の 2 件が FAIL (`## Unexpected check point`) | すべて PASS |
| 4bd489e | 例外の処理中の例外で CPU がロックアップ (MEXSTATUS.EXPT_VLD) | additional EnableAllInterrupts_N_002_0018 でハング (後続 8 件未実行)，cpu_exception notmerge の 2 ブロックがハング | PASS．入口の対策だけを外すと再びハング |
| 4bd489e | 例外の処理中からのシャットダウン後 `return_main` の `mret` で mil が戻らない (強制マージ用に本フェーズで足した `return_main` の不具合) | cpu_exception notmerge で C1ISR の例外の次のテストの割込みが入らない (8 件 FAIL) | PASS |
| 71b5720 | 割込みマトリクスの切り離しで v1.x に無い割込み源 128〜135 の番地 (CLOCK_GATE 等) に書いていた (潜在) | テストへの影響なし．`REG_CLK_EN` が 1 → 0 | 1 のまま |

テスト側 (このディレクトリ) で直したもの: additional_test が `sus_all_cnt` を直接読むための
`aktsp_target_include.h`，分割の片方の失敗で残りを作らなかった `run_suite.sh` (modistarc が 67 件中
2 件しか実行されないのに `1/1 passed` と出ていた)，テストが 1 件の強制マージのブロックの期待値，
`run_emu.py` が `make emu-image` でプログラムを作り直していた (ENABLE_RETURN_MAIN の無いバイナリに
なり，強制マージの 2 件目以降が走らなかった．判定は FAIL にしていた)．

## カバレッジ (フェーズ 6，2026-12-06)

atk2_sc1_shin の gcov (C) とトレースエンコーダ (アセンブリ) のカバレッジを，全テスト群で取る．
仕組みと検証は atk2_sc1_shin の `arch/riscv_gcc/esp32p4/coverage/README.md` 8 章と
`doc/esp32p4_notes.md` 15 章．atk2_sc1_shin は esp32p4/phase6 以降が要る．

```sh
# 台ごとに OpenOCD を起動しておく (atk2 側 README 3.1 節．tcl ポートを台ごとに変える)
COVERAGE=1 COV_OPENOCD=127.0.0.1:6666 $T/run_suite.sh syssrv -- obj/p6cov
# 2 台で分担するとき: ビルドだけ先に (SKIP_RUN=1)，実行は台ごとに群を分ける (SKIP_BUILD=1)
COVERAGE=1 SKIP_RUN=1 $T/run_suite.sh all -- obj/p6cov
P4_SERIAL=30:ED:A0:EA:95:48 COVERAGE=1 SKIP_BUILD=1 COV_OPENOCD=127.0.0.1:6766 $T/run_suite.sh illegal_terminate_task -- obj/p6cov
# 合否が計装なしと同じか
$T/compare_results.py obj/p4final obj/p6cov
```

- `gen_build.sh` (`COVERAGE=1`): 生成した Makefile の末尾で atk2 側の `Makefile.cov` を
  include する．`COV_SPLIT=1|2` で計装する翻訳単位を前半・後半に絞る．`COV_GCOV_FLAGS` で
  計装のオプションを変えられる (既定は条件カバレッジ付き)．
- `run_test.py --coverage HOST:PORT`: 書き込みの後，OpenOCD でトレースを開始してから実行し，
  判定の後に gcov のカウンタとトレースを `<block>/cov/` に読み出す．`run.log` の最後の行に
  `[cov ok: trace N bytes, ...]` を出す (読み出しの失敗は `cov NG`)．
- `run_suite.sh`: 計装でロード領域に入らないブロックはフェーズ 4 と同じく半分に分ける．
  YAML 1 個でも入らないときは `<block>c1` / `<block>c2` の 2 ビルド (`COV_SPLIT`) にして
  同じテストを 2 回流す．

結果 (実機 2 台): 281 ブロックすべて `cov ok`．合否はフェーズ 4 (計装なし) と全件一致
(11,246 PASS / 1 FAIL，差 0 件)．フェーズ 4 より増えたブロック: syssrv 127 → 146，
illegal_terminate_task 58 → 64，add_merge 10 → 14 (うち `c1`/`c2` 6)，add_hwcounter_3 3 → 6
(すべて `c1`/`c2`)．ActivateTask_modistarc_0003 はフェーズ 4 と同じく実行していない．

| | AKTSP 全体 | sample1 だけ |
|---|---:|---:|
| C 行 | 1,575/1,631 (96.6%) | 1,183/1,727 (68.5%) |
| C 分岐 | 720/777 (92.7%) | 415/789 (52.6%) |
| C 条件 | 703/784 (89.7%) | 413/780 (52.9%) |
| C 関数 | 102/106 | 96/127 |
| アセンブリ 命令 | 796/821 (97.0%) | 652/760 (85.8%) |

## CPU 例外を 32 ビット命令で起こす (CPU_EXC_INSN32，フェーズ 7，2026-12-06)

既定の `RAISE_CPU_EXCEPTION` は 16 ビットの `c.unimp` なので，RISC-V 依存部の「32 ビット命令の
次から再開する」経路 (atk2 の `prc_support.S` 628) を通らない．共通の YAML は変えずに，
ターゲット依存部の `AktspRaiseCPUException` が起こす命令だけを 32 ビットにする選択肢を足した．

```sh
CPU_EXC_INSN32=1 $T/run_suite.sh cpu_exception_merge cpu_exception_notmerge -- obj/p7insn32
CPU_EXC_INSN32=1 $T/run_suite.sh --emu cpu_exception_merge cpu_exception_notmerge -- obj/p7insn32emu
```

- 命令は `csrrw x0, cycle, x0` (0xc0001073．読み出し専用の CSR への書き込み)．存在しない CSR
  (`csrrw x0, 0x000, x0`) は実機では例外になるがエミュレータ (esp-emulator v1.4.0) ではならない
  ので使わない．依存部が 2 バイトしか進めないと上位 16 ビット 0xc000 (`c.sw s0, 0(s0)`) から
  再開するので，`s0` を作業領域に向けておき，書き換わっていたら `c.unimp` でもう一度例外を
  起こす (フックが 2 回呼ばれてテストが FAIL する) 作り．
- 結果: 実機・エミュレータとも cpu_exception_merge 9/9，cpu_exception_notmerge 53/53 PASS．
  カバレッジ付きの実機では 628 が 9 回 (16 ビットの版は 0 回．例外の入口の回数は両方 9 回)．
- 陽性対照: atk2 の写しで 628 を消すと，`CPU_EXC_INSN32=1` では cpu_exception_merge が
  `## Unexpected check point 2.` で 0/9，既定 (16 ビット) では 9/9 PASS．
- 命令の取り出しの例外 (`exc_fatal`) と StartOS 前の例外は，AKTSP の YAML ・ログの判定では
  扱えないので atk2 側の試験プログラム `target/m5stamp_esp32p4_gcc/exc_test/` で通した
  (atk2 の `doc/esp32p4_notes.md` 16 章)．

フェーズ 7 では atk2 の `start.S` を直した (StartOS 前の例外の入口) ので，全テスト群を
カバレッジ付きで流し直した (atk2 esp32p4/phase7)．281 ブロックすべて `cov ok`，合否は
フェーズ 6 と全件同じ (11,246 PASS / 1 FAIL，差 0 件)．add_merge の IncrementCounter_N_004 系
3 件の `c2` はフェーズ 6 と同じく条件カバレッジなしで作り直した (`COV_SPLIT=2
COV_GCOV_FLAGS="--coverage -fprofile-info-section" gen_build.sh ...`)．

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
