/*
 *  AKTSP
 *      Automotive Kernel Test Suite Package
 *
 *  ターゲット依存テストライブラリ (M5Stamp P4 / ESP32-P4 rev v1.x, atk2_sc1_shin, GCC)
 *
 *  上記の著作権表示とライセンスは AKTSP 本体 (library/common/aktsp_common_lib.c)
 *  と同じ．
 */

#include "aktsp_target_lib.h"
#include "kernel/interrupt.h"
#include "soc/interrupts.h"
#include "soc/clic_reg.h"

/*
 *  割込み番号と割込み源の列挙型の一致 (aktsp_target_lib.h)
 */
_Static_assert(AKTSP_INTNO_A == ETS_H264_DMA2D_OUT_CH0_INTR_SOURCE, "AKTSP_INTNO_A");
_Static_assert(AKTSP_INTNO_B == ETS_H264_DMA2D_OUT_CH1_INTR_SOURCE, "AKTSP_INTNO_B");
_Static_assert(AKTSP_INTNO_C == ETS_H264_DMA2D_OUT_CH2_INTR_SOURCE, "AKTSP_INTNO_C");
_Static_assert(AKTSP_INTNO_D == ETS_H264_DMA2D_OUT_CH3_INTR_SOURCE, "AKTSP_INTNO_D");
_Static_assert(AKTSP_INTNO_E == ETS_H264_DMA2D_OUT_CH4_INTR_SOURCE, "AKTSP_INTNO_E");
_Static_assert(AKTSP_INTNO_F == ETS_H264_DMA2D_IN_CH0_INTR_SOURCE, "AKTSP_INTNO_F");
_Static_assert(AKTSP_INTNO_G == ETS_H264_DMA2D_IN_CH1_INTR_SOURCE, "AKTSP_INTNO_G");
_Static_assert(AKTSP_INTNO_H == ETS_H264_DMA2D_IN_CH2_INTR_SOURCE, "AKTSP_INTNO_H");
_Static_assert(AKTSP_INTNO_I == ETS_H264_DMA2D_IN_CH3_INTR_SOURCE, "AKTSP_INTNO_I");
_Static_assert(AKTSP_INTNO_J == ETS_H264_DMA2D_IN_CH4_INTR_SOURCE, "AKTSP_INTNO_J");
_Static_assert(AKTSP_INTNO_K == ETS_H264_DMA2D_IN_CH5_INTR_SOURCE, "AKTSP_INTNO_K");
_Static_assert(AKTSP_INTNO_L == ETS_H264_REG_INTR_SOURCE, "AKTSP_INTNO_L");
_Static_assert(AKTSP_INTNO_M == ETS_JPEG_INTR_SOURCE, "AKTSP_INTNO_M");
_Static_assert(AKTSP_INTNO_N == ETS_PPA_INTR_SOURCE, "AKTSP_INTNO_N");
_Static_assert(AKTSP_INTNO_HWCNT == ETS_ISP_INTR_SOURCE, "AKTSP_INTNO_HWCNT");

/*
 *  各スタック領域の定義
 */
#ifdef AKTG_USE_SHARE_STACK
DEFINE_VAR_STACK(uint8, aktg_os_stack[AKTSP_OS_STACK_SIZE + AKTSP_BUFFER_STACK_SIZE]);
#if defined(AKTG_STACK_NUM) && (AKTG_STACK_NUM != 0)
DEFINE_VAR_STACK(uint8, aktg_stack[AKTG_STACK_NUM][AKTSP_TASK_STACK_SIZE]);
#endif /* defined(AKTG_STACK_NUM) && (AKTG_STACK_NUM != 0) */
#endif /* AKTG_USE_SHARE_STACK */

/*
 *  テストライブラリ初期化 (ターゲット依存部)．main から StartOS の前に呼ばれる
 *
 *  リセット後の最初の 1 回は，USB ホストの再接続を待ってから出力する
 *  (リセット直後の約 1 秒は USB が再接続中で，出力が失われる)．
 *  .bss と .data の初期化を確かめる (V850 版と同じ)．
 *  呼ばれるたびに "AKTSP: boot <n>" を出す．強制マージでは main に戻って
 *  テストごとに呼ばれるので，run_test.py はこれでブートを数える．
 */
uint32 aktsp_bss_init_check;
uint32 aktsp_data_init_check = 0x4E434553U;
static uint32 aktsp_boot_count;

void
AktspInitializeTargetTestLib(void)
{
	if (aktsp_boot_count == 0U) {
		(void) esp32p4_usj_wait_host(USJ_WAIT_FRAMES, USJ_WAIT_SPIN_LIMIT);
		if (aktsp_bss_init_check != 0U) {
			AktspOutputLog_0("## bss init error !!");
			while (1) {
			}
		}
		if (aktsp_data_init_check != 0x4E434553U) {
			AktspOutputLog_0("## data init error !!");
			while (1) {
			}
		}
	}
	aktsp_boot_count++;
	AktspOutputLog_1("AKTSP: boot %d", (sintptr) aktsp_boot_count);
}

void
AktspInitializeTargetTestLibEachCore(void)
{
}

/*
 *  割込み番号から CLIC の線を求める (割り当てがなければ 0)
 *  対応表 kernel_clic_line_tbl は cfg が生成する (arch/riscv_gcc/common/prc.tf)
 */
static uint32
aktsp_intno_to_line(InterruptNumberType intno)
{
	if (!VALID_INTNO(intno)) {
		return(0U);
	}
	return((uint32) clic_line_tbl[intno - TMIN_INTNO]);
}

/*
 *  CLIC の線の各バイト (IP / IE / ATTR / CTL) の番地
 */
#define AKTSP_CLIC_IP(line)		((volatile uint8 *) BYTE_CLIC_INT_IP_REG(line))
#define AKTSP_CLIC_ATTR(line)	((volatile uint8 *) BYTE_CLIC_INT_ATTR_REG(line))

/*
 *  ATTR: M モード (bit7:6 = 3)，エッジ (trig[0] = 1)，立ち上がり，非ベクタ
 */
#define AKTSP_CLIC_ATTR_M_EDGE	((uint8) ((CLIC_INT_ATTR_MODE_V << 6) | (1U << BYTE_CLIC_INT_ATTR_TRIG_S)))

/*
 *  割込みの発生
 *
 *  テスト用の割込み源は要求を出さないので，CLIC の線の保留 (IP) を
 *  ソフトウェアで立てる．レベル検出の線では IP は入力に従い書いても
 *  保持されないため，線をエッジ検出にしてから立てる (エッジ検出の線の
 *  IP はソフトウェアで書ける．ESP-IDF の FMP3 移植と同じ方式)．
 *  カーネルは StartOS で線を設定し直す (レベル検出に戻す) ので，毎回
 *  エッジにする．IP を読み戻してから戻る (割込みの受付までは待たない)．
 */
void
AktspRaiseInterrupt(InterruptNumberType intno)
{
	uint32 line = aktsp_intno_to_line(intno);

	if (line == 0U) {
		return;
	}
	*AKTSP_CLIC_ATTR(line) = AKTSP_CLIC_ATTR_M_EDGE;
	*AKTSP_CLIC_IP(line) = 1U;
	(void) *AKTSP_CLIC_IP(line);
}

/*
 *  割込み要求のクリア (ISR の先頭で呼ばれる)
 *  非ベクタ (SHV = 0) のエッジ検出の線の IP は，割込みを受け付けても
 *  消えないので，ここで消す
 */
void
AktspClearIntRequest(InterruptNumberType intno)
{
	uint32 line = aktsp_intno_to_line(intno);

	if (line == 0U) {
		return;
	}
	*AKTSP_CLIC_IP(line) = 0U;
	(void) *AKTSP_CLIC_IP(line);
}

/*
 *  割込み要求のキャンセル
 */
void
AktspCancelIntRequest(InterruptNumberType intno)
{
	AktspClearIntRequest(intno);
}

/*
 *  プロテクションフック起動 (CPU 例外による)
 */
void
AktspRaiseProtectionHook(void)
{
	AktspRaiseCPUException();
}

/*
 *  プロテクションフック初期処理 (不要)
 */
void
AktspProtectionHookInit(void)
{
}

/*
 *  プロテクションフックにおけるデバッグ用関数 (ターゲット依存)
 *  RISC-V 依存部が記録した，最後の CPU 例外の mcause / mepc / mtval
 */
void
AktspProtectionHookTargetDebug(StatusType FatalError)
{
	AktspOutputLog_3("exc mcause:0x%x mepc:0x%x mtval:0x%x",
					 (sintptr) prc_exc_mcause, (sintptr) prc_exc_mepc,
					 (sintptr) prc_exc_mtval);
}

/*
 *  スタックオーバーフロー発生 (タスク系システムサービス発行時)
 */
static void
aktsp_issue_action(void *arg)
{
	const AktspStackOverflowRefInfo info = (const AktspStackOverflowRefInfo) arg;
	StatusType ercd = E_OK;

	switch (info->stk_action) {
	case AK_SOA_ACTIVATE_TASK:
		ercd = ActivateTask(info->stk_task);
		break;
	case AK_SOA_TERMINATE_TASK:
		ercd = TerminateTask();
		break;
	case AK_SOA_CHAIN_TASK:
		ercd = ChainTask(info->stk_task);
		break;
	case AK_SOA_SCHEDULE:
		ercd = Schedule();
		break;
	case AK_SOA_SET_EVENT:
		ercd = SetEvent(info->stk_task, info->stk_event);
		break;
	case AK_SOA_WAIT_EVENT:
		ercd = WaitEvent(info->stk_event);
		break;
	case AK_SOA_RELEASE_RESOURCE:
		ercd = ReleaseResource(info->stk_resource);
		break;
	default:
		CheckAssert(FALSE);
		break;
	}

	/* エラー発生等によりディスパッチしなかった場合に備えて assert */
	CheckAssert(ercd == E_OK);
}

void
AktspRaiseTaskStackOverflowByDispatch(uint8* stk, MemorySizeType size, const AktspStackOverflowRefInfo info)
{
	if (info->stk_mode == AK_SMM_MAGIC_NUMBER) {
		/* マジックナンバー領域を変更する */
		stk[0] = (uint8)~(stk[0]);
		aktsp_issue_action((void *) info);
	}
	else {
		/*
		 *  スタックポインタを先頭へずらしてシステムサービスを呼ぶ
		 *  (先頭からは他のタスクのスタックか，予備の領域となっている)
		 */
		aktsp_call_with_sp(stk, &aktsp_issue_action, (void *) info);
	}
}

/*
 *  スタックオーバーフロー発生 (割込み発生時)
 */
static void
aktsp_raise_and_wait(void *arg)
{
	const AktspStackOverflowRefInfo info = (const AktspStackOverflowRefInfo) arg;

	/* 割込み発生時にスタックオーバーフロー検出 */
	AktspRaiseInterrupt(info->stk_intno);

	/* 割込みが即座に発生しない場合に備えビジーウェイト */
	AktspBusyWait();
}

void
AktspRaiseTaskStackOverflowByInterrupt(uint8* stk, MemorySizeType size, const AktspStackOverflowRefInfo info)
{
	if (info->stk_mode == AK_SMM_MAGIC_NUMBER) {
		stk[0] = (uint8)~(stk[0]);
		aktsp_raise_and_wait((void *) info);
	}
	else {
		aktsp_call_with_sp(stk, &aktsp_raise_and_wait, (void *) info);
	}
}

/*
 *  スタックオーバーフロー発生 (多重割込み発生時)
 */
void
AktspRaiseIsrStackOverflowByInterrupt(uint8* stk, MemorySizeType size, const AktspStackOverflowRefInfo info)
{
#ifdef CFG_USE_STACKMONITORING
	if (info->stk_mode == AK_SMM_MAGIC_NUMBER) {
		stk[0] = (uint8)~(stk[0]);
		aktsp_raise_and_wait((void *) info);
	}
	else {
		/* スタック残量チェック方式: スタックポインタを残量ぎりぎりにずらす */
		stk += intinib_table[info->stk_isrid].remain_stksz;
		aktsp_call_with_sp(stk, &aktsp_raise_and_wait, (void *) info);
	}
#endif /* CFG_USE_STACKMONITORING */
}

/*
 *  スタックオーバーフロー発生 (割込みリターン時)
 */
void
AktspRaiseIsrStackOverflowByReturn(uint8* stk, MemorySizeType size)
{
	stk[0] = (uint8)~(stk[0]);
}

/*
 *  スタックオーバーフロー発生 (信頼関数リターン時．SC3 用)
 */
void
AktspRaiseTfnStackOverflowByReturn(uint8 *stk, MemorySizeType size)
{
	stk[0] = (uint8)~(stk[0]);
}

/*
 *  CPU 例外発生 (不正命令)
 *  RISC-V 依存部は，例外を起こした命令の次 (16bit / 32bit を見分ける) から
 *  再開する
 *
 *  既定は 16 ビットの c.unimp．AKTSP_CPU_EXCEPTION_INSN32 を定義すると
 *  (gen_build.sh の CPU_EXC_INSN32=1)，32 ビットの不正命令
 *  csrrw x0, cycle, x0 (0xc0001073．-march に C が無いときの unimp) にする．
 *  RISC-V 依存部が 32 ビット命令を 16 ビットと誤って 2 バイトだけ進めると，
 *  上位 16 ビット 0xc000 (c.sw s0, 0(s0)) から再開する．s0 を作業領域に
 *  向けておき，そこが書き換わっていたらもう一度 c.unimp で例外を起こす
 *  (プロテクションフックが 2 回呼ばれ，テストが FAIL する)．
 */
#ifdef AKTSP_CPU_EXCEPTION_INSN32
static uint32 aktsp_cpu_exc_scratch;
#endif /* AKTSP_CPU_EXCEPTION_INSN32 */

void
AktspRaiseCPUException(void)
{
#ifndef AKTSP_CPU_EXCEPTION_INSN32
	__asm__ volatile ("unimp" ::: "memory");
#else /* AKTSP_CPU_EXCEPTION_INSN32 */
	__asm__ volatile (
		"	addi	sp, sp, -16\n"
		"	sw		s0, 0(sp)\n"
		"	mv		s0, %0\n"
		"	sw		zero, 0(s0)\n"
		"	.4byte	0xc0001073\n"			/* csrrw x0, cycle, x0 */
		"	lw		t0, 0(s0)\n"
		"	beqz	t0, 1f\n"
		"	.2byte	0x0000\n"				/* c.unimp */
		"1:\n"
		"	lw		s0, 0(sp)\n"
		"	addi	sp, sp, 16\n"
		:: "r" (&aktsp_cpu_exc_scratch) : "t0", "memory");
#endif /* AKTSP_CPU_EXCEPTION_INSN32 */
}

/*
 *  C1ISR の本体の呼出し (AKTSP_C1ISR_ENTRY から)
 *  callevel_stat に TSYS_ISR1 を立てて本体を呼び，戻ったら元に戻す
 */
void
aktsp_c1isr_call(void (*entity)(void))
{
	uint16 saved = callevel_stat;

	callevel_stat = saved | TSYS_ISR1;
	entity();
	callevel_stat = saved;
}
