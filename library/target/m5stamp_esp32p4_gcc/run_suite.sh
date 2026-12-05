#!/bin/bash
#
#  SC1 のテスト群をまとめて生成・ビルド・実行する (M5Stamp P4 / ESP32-P4)
#
#  usage: run_suite.sh [--emu] <suite>... [-- <workdir> [<block size>]]
#    <suite>      syssrv | modistarc | stack_monitoring | cpu_exception_merge |
#                 cpu_exception_notmerge | illegal_terminate_task |
#                 illegal_terminate_c2isr | add_merge | add_notmerge |
#                 add_stack_monitoring | add_illegal_terminate_task |
#                 add_hwcounter (= add_hwcounter_2 add_hwcounter_3) | all
#    --emu        実機ではなく esp-emulator で実行する (run_emu.py)
#    <workdir>    作業ディレクトリ (既定: <aktsp>/obj/p4suite)．<workdir>/<suite>/ に作る
#    <block size> 1 つのロードモジュールに入れるテスト数 (既定: 100)．
#                 L2MEM (ロード領域 約 179KB) に入らないブロックは半分に分けて作り直す
#
#  AKTG のオプションは aktb.sh (scripts/*.sh) が各テスト群に与えるものに合わせる
#  (rh850f1kms1_ccrh/run_suite.sh と同じ)．マージ不可能 (notmerge) なテストは
#  強制マージ (AKTG -f，ENABLE_RETURN_MAIN) で 1 つのロードモジュールにまとめ，
#  .cmy ごとにブロックを分ける (OS 構成がロードモジュールで共通になるため)．
#  additional_test は aktb.sh の対象外なので，同じ種類のテスト群の設定を使う．
#
#  環境変数: ATK2_DIR, AKTSP_CDEFS (gen_build.sh)，P4_SERIAL (run_test.py)
#  BUILD_PARALLEL ブロックの並列ビルド数 (既定: 4)
#  EXCLUDE        この拡張正規表現に一致する "type: ..." を含む YAML を除く
#  RUN_TIMEOUT    1 ブロックの実行のタイムアウト秒 (既定: 120)
#  COVERAGE       空でなければカバレッジ計測用にビルドする (gen_build.sh)
#  COV_OPENOCD    実行時にカバレッジを取る: OpenOCD の Tcl ポート (HOST:PORT．P4_SERIAL と
#                 同じボードにつないだもの)．run_test.py --coverage に渡す
#  SKIP_BUILD     空でなければビルドしない (前回のビルドのブロックを実行する)
#  SKIP_RUN       空でなければ実行しない (ビルドだけ)
#  (カバレッジ計測用のビルドで 1 件でも L2MEM に入らないテストは，計装するファイルを
#   半分ずつにした 2 つのビルド <block>c1 / <block>c2 で測る (COV_SPLIT))
#
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
AKTSP=$(cd "$HERE/../../.." && pwd)
GREP=/usr/bin/grep

RUNNER=$HERE/run_test.py
RUNNER_ARGS=()
if [ "${1:-}" = "--emu" ]; then RUNNER=$HERE/run_emu.py; shift; fi
if [ -n "${COV_OPENOCD:-}" ]; then
  [ "$RUNNER" = "$HERE/run_test.py" ] || { echo "COV_OPENOCD: only for the board (not --emu)"; exit 1; }
  RUNNER_ARGS=(--coverage "$COV_OPENOCD")
fi
suites=()
while [ $# -gt 0 ] && [ "$1" != "--" ]; do suites+=("$1"); shift; done
[ "${1:-}" = "--" ] && shift
W=${1:-$AKTSP/obj/p4suite}
mkdir -p "$W"; W=$(cd "$W" && pwd)    # gen_build.sh は出力先へ cd するので絶対パスにする
BLOCK=${2:-100}
[ ${#suites[@]} -gt 0 ] || { sed -n '4,15p' "$0"; exit 1; }
if [ "${suites[0]}" = all ]; then
  suites=(syssrv modistarc stack_monitoring cpu_exception_merge cpu_exception_notmerge
          illegal_terminate_task illegal_terminate_c2isr
          add_merge add_notmerge add_stack_monitoring add_illegal_terminate_task
          add_hwcounter_2 add_hwcounter_3)
fi

# OS 機能の設定: aktb.sh の SC1 の場合と同じ
OFF="--stack_monitoring false --use_get_serviceid false --use_parameter_access false --return_status STANDARD"
SM="--stack_monitoring true --stackfault_detection false --stack_share true"
ADD=additional_test/sc1

preset()
{
  CONF=$HERE/configure.yaml
  case $1 in
    syssrv)                  SRC=(syssrv_test/sc1); EXTRA= ;;
    modistarc)               SRC=(modistarc/sc1); EXTRA=$OFF ;;
    stack_monitoring)        SRC=(protection_test/sc1/stack_monitoring/notmerge_tesry)
                             EXTRA="-f $SM --use_get_serviceid false --use_parameter_access false --return_status STANDARD" ;;
    cpu_exception_merge)     SRC=(protection_test/sc1/cpu_exception/merge_tesry); EXTRA=$OFF ;;
    cpu_exception_notmerge)  SRC=(protection_test/sc1/cpu_exception/notmerge_tesry); EXTRA="-f $OFF" ;;
    illegal_terminate_task)  SRC=(error_test/sc1/illegal_terminate_task)
                             EXTRA="-f $SM --use_get_serviceid true --use_parameter_access false --return_status STANDARD" ;;
    illegal_terminate_c2isr) SRC=(error_test/sc1/illegal_terminate_c2isr)
                             EXTRA="-f $SM --use_get_serviceid true --use_parameter_access false --return_status STANDARD" ;;
    # additional_test (aktb.sh の対象外): 同じ種類のテスト群の設定を使う
    add_merge)               SRC=($(cd "$AKTSP" && find $ADD/syssrv_test $ADD/other_test -type d -name merge_tesry | sort))
                             EXTRA= ;;
    add_notmerge)            SRC=($(cd "$AKTSP" && find $ADD/syssrv_test $ADD/other_test -type d -name notmerge_tesry | sort))
                             EXTRA="-f" ;;
    add_stack_monitoring)    SRC=($ADD/protection_test/stack_monitoring/notmerge_tesry)
                             EXTRA="-f $SM --use_get_serviceid false --use_parameter_access false --return_status STANDARD" ;;
    add_illegal_terminate_task) SRC=($ADD/error_test/illegal_terminate_task/notmerge_tesry)
                             EXTRA="-f $SM --use_get_serviceid true --use_parameter_access false --return_status STANDARD" ;;
    add_hwcounter_2|add_hwcounter_3)
      # 独自の configure を持つ 2 本 (HardwareCounter_N_001_4_2/3)．割込み優先度だけ
      # P4 用に直した configure で，強制マージで作る
      local c=${1##*_}
      local cfgsrc=$AKTSP/$ADD/other_test/hardware_counter/notmerge_tesry_configure/configure/HardwareCounter_N_001_4_${c}_configure.yaml
      mkdir -p "$W/$1"
      CONF=$W/$1/configure.yaml
      sed -e 's/^  INT_PRI_ISR1_HIGH   : 8$/  INT_PRI_ISR1_HIGH   : 7/' -e 's/^  INT_PRI_ISR1_MID    : 7$/  INT_PRI_ISR1_MID    : 6/' \
          -e 's/^  INT_PRI_ISR1_LOW    : 6$/  INT_PRI_ISR1_LOW    : AKTSP_INT_PRI_ISR1_LOW_NOT_AVAILABLE/' \
          "$cfgsrc" > "$CONF"
      [ "$(diff "$cfgsrc" "$CONF" | $GREP -c '^>')" -eq 3 ] \
        || { echo "$1: configure conversion failed ($cfgsrc)"; exit 1; }
      SRC=($ADD/other_test/hardware_counter/notmerge_tesry_configure/HardwareCounter_N_001_4_$c.cmy)
      EXTRA="-f" ;;
    *) echo "unknown suite: $1"; exit 1 ;;
  esac
}

# ブロックのビルド．L2MEM に入らなければ半分に分けて作り直す (b012 -> b012a, b012b)
build_block()
{
  local list=$1 dir=$2 log=$3
  if MAKE_JOBS=4 AKTG_CONF="$CONF" AKTG_EXTRA="$EXTRA" "$HERE/gen_build.sh" "$dir" $(cat "$list") > "$log" 2>&1; then
    return 0
  fi
  # (カバレッジ計測用のビルドでは，.bss の後に取るトレースの書き込み先が 64KB に
  #  満たないときもリンカが止まる．同じく分ける)
  if $GREP -q -E "will not fit in region|region .* overflowed|is not within region|trace buffer is smaller than 64KB" "$dir/make.log" 2>/dev/null \
     && [ "$(wc -l < "$list")" -gt 1 ]; then
    local n=$(( ($(wc -l < "$list") + 1) / 2 ))
    head -n "$n" "$list" > "$list.a"; tail -n +"$((n + 1))" "$list" > "$list.b"
    echo "split: $(basename "$dir") ($(wc -l < "$list") -> $n + $(wc -l < "$list.b")) (L2MEM overflow)" >> "$log"
    rm -rf "$dir"
    # 片方が失敗してももう片方は作る (失敗した YAML は run_one_suite が数える)
    local st=0
    build_block "$list.a" "${dir}a" "${log%.log}a.log" || st=1
    build_block "$list.b" "${dir}b" "${log%.log}b.log" || st=1
    return $st
  fi
  # カバレッジ計測用: 1 件でも入らないときは，計装するファイルを前半と後半に分けた
  # 2 つのビルド (b012c1, b012c2) にする (同じテストを 2 回実行し，結果を足す)
  if [ -n "${COVERAGE:-}" ] && [ -z "${COV_SPLIT:-}" ] && [ "$(wc -l < "$list")" -eq 1 ] \
     && $GREP -q -E "will not fit in region|region .* overflowed|is not within region|trace buffer is smaller than 64KB" "$dir/make.log" 2>/dev/null; then
    echo "split instrumentation: $(basename "$dir") -> c1 + c2 (L2MEM overflow with 1 test)" >> "$log"
    rm -rf "$dir"
    local st=0
    COV_SPLIT=1 build_block "$list" "${dir}c1" "${log%.log}c1.log" || st=1
    COV_SPLIT=2 build_block "$list" "${dir}c2" "${log%.log}c2.log" || st=1
    return $st
  fi
  echo "build failed: $(basename "$dir") (see $log)"
  return 1
}
export -f build_block
export HERE GREP

run_one_suite()
{
  local s=$1
  preset "$s"
  D=$W/$s
  mkdir -p "$D"; D=$(cd "$D" && pwd)
  echo "=== $s (${SRC[*]}) AKTG_EXTRA='$EXTRA'"
  local t0=$(date +%s)
  if [ -z "${SKIP_BUILD:-}" ]; then

  # 1. .cmy を展開
  rm -rf "$D/tesry"
  local cmys=()
  for src in "${SRC[@]}"; do cmys+=($(find "$AKTSP/$src" -name '*.cmy' | sort)); done
  "$HERE/expand_tesry.sh" "$D/tesry" "${cmys[@]}" > "$D/expand.log"

  # 2. 対象を選ぶ
  if [ -n "${EXCLUDE:-}" ]; then
    find "$D/tesry" -name '*.yaml' | sort | while read -r f; do
      $GREP -q -a -E "type: ($EXCLUDE)\b" "$f" || echo "$f"
    done > "$D/selected.list"
  else
    find "$D/tesry" -name '*.yaml' | sort > "$D/selected.list"
  fi
  echo "selected $(wc -l < "$D/selected.list") / $(find "$D/tesry" -name '*.yaml' | wc -l) yaml"

  # 3. ブロックに分けてビルド
  rm -rf "$D"/block.* "$D"/b[0-9][0-9][0-9]* "$D"/build_*.log
  case " $EXTRA " in
    *" -f "*)  # 強制マージ: .cmy (展開先ディレクトリ) ごとに分ける
      local i=0 g t
      for g in $(sed 's|/[^/]*$||' "$D/selected.list" | sort -u); do
        $GREP "^$g/" "$D/selected.list" | split -l "$BLOCK" -d -a 3 - "$D/tmpblock."
        for t in "$D"/tmpblock.*; do mv "$t" "$D/block.$(printf %03d $i)"; i=$((i + 1)); done
      done ;;
    *) split -l "$BLOCK" -d -a 3 "$D/selected.list" "$D/block." ;;
  esac
  ls "$D"/block.[0-9][0-9][0-9] | CONF="$CONF" EXTRA="$EXTRA" xargs -P "${BUILD_PARALLEL:-4}" -I{} bash -c \
    'b={}; n=${b##*.}; build_block "$b" "$0/b$n" "$0/build_$n.log" || true' "$D"
  else
    [ -f "$D/selected.list" ] || { echo "SKIP_BUILD: $D has not been built"; exit 1; }
  fi
  local t1=$(date +%s)

  # 4. 実行 (ビルドに失敗したブロックは FAIL として数える)
  local dirs=() b n d found
  : > "$D/build_fail.log"
  for b in "$D"/block.[0-9][0-9][0-9]; do
    n=${b##*.}
    found=0
    for d in "$D"/b"$n" "$D"/b"$n"[abc]*; do
      if [ -f "$d/atk2-sc1_flash.bin" ]; then dirs+=("$d"); found=1; fi
    done
    [ $found -eq 1 ] || echo "FAIL $D/b$n: build failed (see $D/build_$n.log)" | tee -a "$D/build_fail.log"
  done
  # ビルドできなかった YAML (1 件でも L2MEM に入らない等) を数える．
  # ブロック単位の成否だけでは，分割した片方の失敗が見えない
  # (計装を 2 つに分けたテストは 2 つのブロックに入るので重複を除く)
  cat /dev/null $(for d in "${dirs[@]}"; do echo "$d/built_yamls"; done) | sort -u > "$D/built.list"
  sort "$D/selected.list" | comm -23 - "$D/built.list" > "$D/not_built.list"
  echo "built $(wc -l < "$D/built.list") / $(wc -l < "$D/selected.list") yaml" | tee "$D/build_count.log"
  if [ -s "$D/not_built.list" ]; then
    echo "NOT BUILT ($(wc -l < "$D/not_built.list") yaml): $(sed 's|.*/||; s|\.yaml$||' "$D/not_built.list" | tr '\n' ' ')" | tee -a "$D/build_count.log"
  fi
  if [ -n "${SKIP_RUN:-}" ]; then
    echo "SKIP_RUN: $s built (${#dirs[@]} blocks)"
  elif [ ${#dirs[@]} -gt 0 ]; then
    "$RUNNER" "${RUNNER_ARGS[@]}" --timeout "${RUN_TIMEOUT:-120}" "${dirs[@]}" | tee "$D/run.log" || true
  fi
  local t2=$(date +%s)
  echo "time: build $((t1 - t0))s, run $((t2 - t1))s${SKIP_BUILD:+ (SKIP_BUILD)}${SKIP_RUN:+ (SKIP_RUN)}" | tee -a "$D/time.log"
}

for s in "${suites[@]}"; do
  case $s in
    add_hwcounter) run_one_suite add_hwcounter_2; run_one_suite add_hwcounter_3 ;;
    *) run_one_suite "$s" ;;
  esac
done
