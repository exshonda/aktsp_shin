#!/bin/bash
#
#  AKTSP テストプログラムの生成とビルド (M5Stamp P4 / ESP32-P4, atk2_sc1_shin, GCC)
#
#  usage: gen_build.sh <outdir> <yaml>...
#
#  <yaml> は展開済みの TESRY データ (expand_tesry.sh で .cmy から作る)．
#  <outdir> に out.c/out.h/out.arxml (AKTG 生成物)，Makefile，atk2-sc1 (ELF)，
#  atk2-sc1_flash.bin (フラッシュの 0x2000 番地から書くイメージ)，
#  expected_count (最終チェックポイント番号)，tests (実行順のテスト名) を作る．
#
#  環境変数:
#    ATK2_DIR    ATK2 のソースツリー (既定: aktsp と並べて置いた ../atk2_sc1_shin)
#    MAKE_JOBS   make の並列数 (既定: 8)
#    FUNC_INTERRUPT/FUNC_HARDWARE_COUNTER/FUNC_PROTECTION_HOOK  AKTG の同名オプション (既定: true)
#    AKTG_EXTRA  AKTG への追加オプション (-f を含むと強制マージ: -DENABLE_RETURN_MAIN を足す)
#    AKTSP_CDEFS コンパイラへの追加定義 (既定: スタックサイズを自動で決める．下記)
#    AKTG_CONF   AKTG の環境設定ファイル (既定: このディレクトリの configure.yaml)
#    COVERAGE    空でなければカバレッジ計測用にビルドする (ATK2 の
#                arch/riscv_gcc/esp32p4/coverage/Makefile.cov を Makefile の末尾で読む．
#                カーネル側の C を gcov で計装し，トレースの書き込み先と
#                アセンブリの命令一覧 atk2-sc1.lst を作る．テスト側のコードは計装しない)
#    COV_SPLIT   1 か 2 (COVERAGE のとき): 計装するファイルを前半か後半に絞る (Makefile.cov)
#    COV_GCOV_FLAGS  計装オプション (Makefile.cov の既定は行・分岐・条件)
#    CPU_EXC_INSN32  1 なら CPU 例外を 32 ビットの不正命令で起こす
#                (-DAKTSP_CPU_EXCEPTION_INSN32．aktsp_target_lib.c．既定は 16 ビットの c.unimp)
#
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
AKTSP=$(cd "$HERE/../../.." && pwd)
ATK2_DIR=$(cd "${ATK2_DIR:-$AKTSP/../atk2_sc1_shin}" && pwd)
AKTSP_CDEFS_USER=${AKTSP_CDEFS:-}
FUNC_INTERRUPT=${FUNC_INTERRUPT:-true}
FUNC_HARDWARE_COUNTER=${FUNC_HARDWARE_COUNTER:-true}
FUNC_PROTECTION_HOOK=${FUNC_PROTECTION_HOOK:-true}
AKTG_EXTRA=${AKTG_EXTRA:-}
AKTG_CONF=${AKTG_CONF:-$HERE/configure.yaml}
BASE_MAKEFILE=$ATK2_DIR/obj/obj_m5stamp_esp32p4/Makefile
GREP=/usr/bin/grep      # シェル関数 (ugrep への委譲) を避ける

[ $# -ge 2 ] || { echo "usage: $0 <outdir> <yaml>..."; exit 1; }
out=$1; shift
yamls=()
for y in "$@"; do yamls+=("$(cd "$(dirname "$y")" && pwd)/$(basename "$y")"); done

mkdir -p "$out"; cd "$out"
rm -f out.c out.h out.arxml atk2-sc1 atk2-sc1_flash.bin expected_count tests built_yamls aktg_exclusion_list.txt

# AKTG (SC1, シングルコア)．割込み優先度は P4 用の configure.yaml
# (CLIC のレベルは 1〜7 なので，C1ISR を 6, 7 に下げてある)
if ! ruby "$AKTSP/tools/aktg/bin/aktg.rb" -p -c "$AKTG_CONF" \
     --scalability_class SC1 --core_num 1 --use_multi_core false \
     --func_interrupt "$FUNC_INTERRUPT" --func_hardware_counter "$FUNC_HARDWARE_COUNTER" \
     --func_protection_hook "$FUNC_PROTECTION_HOOK" $AKTG_EXTRA \
     --out_file_name out "${yamls[@]}" > aktg.log 2>&1; then
  echo "AKTG failed (see $out/aktg.log)"; exit 1
fi
if [ -s aktg_exclusion_list.txt ]; then
  echo "excluded by AKTG:"; cat aktg_exclusion_list.txt
fi

# スタックサイズ: 指定がなければ，タスク 2048 バイト，フック分 2048 バイト
# (L2MEM の .bss 側は 384KB あるので，共有スタックの本数で減らす必要はない)
if [ -n "$AKTSP_CDEFS_USER" ]; then
  AKTSP_CDEFS=$AKTSP_CDEFS_USER
else
  AKTSP_CDEFS="-DAKTSP_TASK_STACK_SIZE=2048U -DAKTSP_HOOK_STACK_SIZE=2048U"
fi
# CPU 例外を起こす命令を 32 ビットにする (RISC-V 依存部の 32 ビット命令の後の再開を通す)
if [ "${CPU_EXC_INSN32:-}" = 1 ]; then AKTSP_CDEFS="$AKTSP_CDEFS -DAKTSP_CPU_EXCEPTION_INSN32"; fi
# 強制マージ (AKTG -f): シャットダウン後に main へ戻して次のテストを StartOS する
case " $AKTG_EXTRA " in *" -f "*) AKTSP_CDEFS="$AKTSP_CDEFS -DENABLE_RETURN_MAIN" ;; esac
echo "$AKTSP_CDEFS" > aktsp_cdefs

# ATK2 の Python 版 cfg は EUC-JP の arxml を読めないので UTF-8 化する
# (vpath の先頭が . なので，ここに置いたものが優先される)
for f in out.arxml "$AKTSP/library/common/aktsp_implementation_data_types.arxml"; do
  iconv -f EUC-JP -t UTF-8 "$f" | sed '1s/encoding="EUC-JP"/encoding="UTF-8"/' > "$(basename "$f").tmp"
done
mv out.arxml.tmp out.arxml
mv aktsp_implementation_data_types.arxml.tmp aktsp_implementation_data_types.arxml

# サンプル用の Makefile からテスト用の Makefile を作る
sed \
 -e "s|^SRCDIR = \.\./\.\.\$|SRCDIR = $ATK2_DIR\nAKTSP = $AKTSP|" \
 -e 's|^CFGNAME = sample1$|CFGNAME = out aktsp_implementation_data_types|' \
 -e 's|^OMIT_HW_COUNTER =$|OMIT_HW_COUNTER = true|' \
 -e 's|^APPLNAME = sample1$|APPLNAME = out|' \
 -e 's|^APPLDIR  = \$(SRCDIR)/sample$|APPLDIR  = .\nAKTSP_LIBDIRS = $(AKTSP)/library/common $(AKTSP)/library/implement/atk2 $(AKTSP)/library/target/m5stamp_esp32p4_gcc|' \
 -e 's|^APPL_DIR = \$(APPLDIR) \$(SRCDIR)/library$|APPL_DIR = $(APPLDIR) $(SRCDIR)/library $(AKTSP_LIBDIRS)|' \
 -e 's|^APPL_ASMOBJS =$|APPL_ASMOBJS = aktsp_target_asm.o|' \
 -e 's|^APPL_COBJS = \$(APPLNAME)\.o$|APPL_COBJS = $(APPLNAME).o aktsp_common_lib.o aktsp_implement_lib.o aktsp_target_lib.o|' \
 -e 's|^INCLUDES := \$(INCLUDES) \$(foreach dir,\$(APPLDIR),-I\$(dir))$|INCLUDES := $(INCLUDES) $(foreach dir,$(APPLDIR) $(AKTSP_LIBDIRS),-I$(dir))|' \
 "$BASE_MAKEFILE" > Makefile
cat >> Makefile <<'MK'

# AKTSP 向けの追加定義 (gen_build.sh が make の引数で渡す)
CDEFS := $(CDEFS) $(AKTSP_CDEFS)
MK
# 置換が 1 つでも外れると黙ってサンプルをビルドしてしまうので，全件当たったことを確かめる
nsub=$(diff "$BASE_MAKEFILE" Makefile | $GREP -c '^>' || true)
if [ "$nsub" -ne 14 ]; then
  echo "Makefile generation: expected 14 changed lines, got $nsub ($BASE_MAKEFILE changed?)"; exit 1
fi
# cfg_py は .tf の $ERROR$ で終了コード 0 を返す．元の Makefile の回避
# (標準エラーの "error:" で失敗にする CFG_CHECK_ERR) が生きていることを確かめる
nchk=$($GREP -c 'CFG_CHECK_ERR)$' Makefile || true)
if [ "$nchk" -ne 4 ]; then
  echo "Makefile generation: CFG_CHECK_ERR is used $nchk times, expected 4 (pass1/2/3, offset)"; exit 1
fi

# カバレッジ計測用 (置換の行数の検査の後で足す)
COV_MK=$ATK2_DIR/arch/riscv_gcc/esp32p4/coverage/Makefile.cov
if [ -n "${COVERAGE:-}" ]; then
  [ -f "$COV_MK" ] || { echo "COVERAGE: $COV_MK not found (ATK2_DIR older than esp32p4/phase6?)"; exit 1; }
  echo 'include $(SRCDIR)/arch/riscv_gcc/esp32p4/coverage/Makefile.cov' >> Makefile
fi

# AKTSP_CDEFS の変更は依存関係に現れないので，常に全体を作り直す
make clean > /dev/null 2>&1 || true
if ! make -j"${MAKE_JOBS:-8}" AKTSP_CDEFS="$AKTSP_CDEFS" > make.log 2>&1; then
  echo "make failed (see $out/make.log)"
  $GREP -E "/ld: |: error:|\*\*\* " make.log | head || true
  exit 1
fi
[ -f atk2-sc1 ] && [ -f atk2-sc1_flash.bin ] || { echo "atk2-sc1 / atk2-sc1_flash.bin not built"; exit 1; }
# 生成物が今回のビルドのものであること (make clean で消えているはず)
[ atk2-sc1_flash.bin -nt out.c ] || { echo "atk2-sc1_flash.bin is older than out.c"; exit 1; }
if [ -n "${COVERAGE:-}" ]; then
  # 計装されたこと: 命令一覧と .gcno があり，ELF に gcov_info の表がある
  ngcno=$(find objs -name '*.gcno' -newer out.c | wc -l)
  [ -s atk2-sc1.lst ] && [ "$ngcno" -gt 0 ] \
    || { echo "COVERAGE: atk2-sc1.lst or objs/*.gcno missing ($ngcno gcno)"; exit 1; }
fi

# 最終チェックポイント = out.c 中の最大のチェックポイント番号
max=$(iconv -f EUC-JP -t UTF-8 out.c | $GREP -o -E 'Aktsp(CheckPoint|CheckFinish)\([0-9]+\)' | $GREP -o -E '[0-9]+' | sort -n | tail -1 || true)
[ -n "$max" ] || { echo "no checkpoint in out.c"; exit 1; }
echo "$max" > expected_count
# 実行順のテスト名 (マージ: "<名前>: Start"，強制マージ: "=== <名前> ===")
iconv -f EUC-JP -t UTF-8 out.c | sed -n -e 's/^.*AktspOutputLog_0("\\n=== \([A-Za-z0-9_]*\) ===").*$/\1/p' > tests
if [ ! -s tests ]; then
  iconv -f EUC-JP -t UTF-8 out.c | sed -n -e 's/^.*AktspOutputLog_0("\([A-Za-z0-9_]*\): Start").*$/\1/p' > tests
fi

# メモリの使用量 (リンカが MEMORY の領域を超えたら失敗する)
sz=$("$HOME/.espressif/tools/riscv32-esp-elf/esp-14.2.0_20260121/riscv32-esp-elf/bin/riscv32-esp-elf-size" -A atk2-sc1 \
     | awk '$1==".text"||$1==".rodata"||$1==".data"||$1==".gcov_info"{l+=$2} $1==".bss"||$1==".stack"{b+=$2} $1==".trace_buf"{t=$2}
            END{printf "load=%d bss=%d", l, b; if (t) printf " trace_buf=%d", t}')
# このロードモジュールに入れた YAML (run_suite.sh が全件ビルドできたかを数える)
printf '%s\n' "${yamls[@]}" > built_yamls
echo "built: $out/atk2-sc1 ($sz, $AKTSP_CDEFS${COVERAGE:+, coverage${COV_SPLIT:+ split $COV_SPLIT/2}})"
echo "expected_count: $(cat expected_count), tests: $(wc -l < tests)"
