/*
 *  AKTSP
 *      Automotive Kernel Test Suite Package
 *
 *  ターゲット依存テストライブラリ (M5Stamp P4 / ESP32-P4 rev v1.x, atk2_sc1_shin, GCC)
 *
 *  SC1 (シングルコア) 専用．テスト用の割込みは，割込みマトリクスの割込み源の
 *  うちテストの間に要求を出さないもの (誰も使わない H264 とその DMA，JPEG，
 *  PPA，ISP．周辺の割込み許可 INT_ENA は既定の 0 のまま) を割込み番号に使い，CLIC の線の保留 (IP) をソフトウェアで立てて起こす
 *  (aktsp_target_lib.c)．
 *
 *  上記の著作権表示とライセンスは AKTSP 本体 (library/common/aktsp_common_lib.h)
 *  と同じ．
 */

#ifndef TOPPERS_AKTSP_TARGET_LIB_H
#define TOPPERS_AKTSP_TARGET_LIB_H

#include "aktsp_implement_lib.h"
#include "out.h"

/*
 *  テストプログラムではアラーム循環チェックをしない (処理速度向上のため)
 */
#define OMIT_CHECK_CYCLIC_CHAIN

/*
 *  タスクのスタックサイズ (gen_build.sh が -D で変えられる)
 *  RISC-V 依存部は，割込み・例外でタスクのスタックに 160 バイト，割込みの
 *  出口でのディスパッチでさらに 112 バイト積む (arch/riscv_gcc/common/README.md)．
 */
#ifndef AKTSP_TASK_STACK_SIZE
#define AKTSP_TASK_STACK_SIZE	2048U
#endif /* AKTSP_TASK_STACK_SIZE */

/*
 *  フックが使用するスタックサイズ (OS スタックに含める)
 */
#ifndef AKTSP_HOOK_STACK_SIZE
#define AKTSP_HOOK_STACK_SIZE	2048U
#endif /* AKTSP_HOOK_STACK_SIZE */

/*
 *  1 つの C2ISR が使用するスタックサイズ
 *  (ネストした割込みのトラップフレーム 160 バイトを含む)
 */
#ifndef AKTSP_C2ISR_STACK_SIZE
#define AKTSP_C2ISR_STACK_SIZE	512U
#endif /* AKTSP_C2ISR_STACK_SIZE */

#define AKTSP_ICISR_STACK_SIZE	AKTSP_C2ISR_STACK_SIZE

/*
 *  フック，C2ISR 用に用意する合計スタックサイズ (C2ISR は最大 15 個)
 */
#define AKTSP_OS_STACK_SIZE	(MINIMUM_OSTKSZ + AKTSP_HOOK_STACK_SIZE + (AKTSP_C2ISR_STACK_SIZE * 15U))

/*
 *  システムサービス用信頼関数で使用するスタックサイズ (SC3 用．SC1 では未使用)
 */
#define AKTSP_STACK_SIZE_FOR_TFN	32U

/*
 *  C2ISR がスタックオーバーフローした後で，スタックオーバーフローを
 *  検知するまでに使用する予備のスタックサイズ
 *  (スタックポインタ方式の試験では，ここへスタックポインタをずらしてから
 *  関数呼出しとトラップフレーム (160 バイト) を積む)
 */
#define AKTSP_BUFFER_STACK_SIZE	512U

/*
 *  不正な番地，不正なサイズ (SC3 用)
 */
#define AKTSP_INVALID_ADDRESS	0x12345678U
#define AKTSP_INVALID_SIZE		0x12345678U

/*
 *  割込み番号 (正常値)
 *
 *  割込み番号は割込みマトリクスの割込み源の番号
 *  (arch/riscv_gcc/esp32p4/vendor/esp-idf/include/soc/interrupts.h)．
 *  rev v1.x に実在し (割込みマップのレジスタが 0x1fc までの 128 本)，
 *  ブートローダもカーネルも使わない周辺 (H264 とその DMA，JPEG，PPA，ISP)
 *  の割込み源を使う．値は aktsp_target_lib.c で
 *  列挙型と一致することを _Static_assert で確かめる．
 */
#define AKTSP_INTNO_A		115U	/* ETS_H264_DMA2D_OUT_CH0_INTR_SOURCE */
#define AKTSP_INTNO_B		116U	/* ETS_H264_DMA2D_OUT_CH1_INTR_SOURCE */
#define AKTSP_INTNO_C		117U	/* ETS_H264_DMA2D_OUT_CH2_INTR_SOURCE */
#define AKTSP_INTNO_D		118U	/* ETS_H264_DMA2D_OUT_CH3_INTR_SOURCE */
#define AKTSP_INTNO_E		119U	/* ETS_H264_DMA2D_OUT_CH4_INTR_SOURCE */
#define AKTSP_INTNO_F		120U	/* ETS_H264_DMA2D_IN_CH0_INTR_SOURCE */
#define AKTSP_INTNO_G		121U	/* ETS_H264_DMA2D_IN_CH1_INTR_SOURCE */
#define AKTSP_INTNO_H		122U	/* ETS_H264_DMA2D_IN_CH2_INTR_SOURCE */
#define AKTSP_INTNO_I		123U	/* ETS_H264_DMA2D_IN_CH3_INTR_SOURCE */
#define AKTSP_INTNO_J		124U	/* ETS_H264_DMA2D_IN_CH4_INTR_SOURCE */
#define AKTSP_INTNO_K		125U	/* ETS_H264_DMA2D_IN_CH5_INTR_SOURCE */
#define AKTSP_INTNO_L		126U	/* ETS_H264_REG_INTR_SOURCE */
#define AKTSP_INTNO_M		95U		/* ETS_JPEG_INTR_SOURCE */
#define AKTSP_INTNO_N		96U		/* ETS_PPA_INTR_SOURCE */
#define AKTSP_INTNO_HWCNT	100U	/* ETS_ISP_INTR_SOURCE (ハードウェアカウンタ用) */

/*
 *  割込み番号 (異常値)
 */
#define AKTSP_INVALID_INTNO	200U	/* ターゲットでサポートしていない割込み番号 */
#define AKTSP_NOT_SET_INTNO	1U		/* 割込み属性が設定されていない割込み番号 (LP_WDT) */

/*
 *  割込み優先度 (check_library 等のスクラッチプログラム用)
 *  CLIC のレベルは 1〜7．C1ISR は C2ISR より高いレベルにする
 *  (configure.yaml の INT_PRI_* も同じ方針)
 */
#define AKTSP_INT_PRI_ISR1	7U
#define AKTSP_INT_PRI_HIGH	4U
#define AKTSP_INT_PRI_MID	3U
#define AKTSP_INT_PRI_LOW	2U

/*
 *  タイムアウト用変数
 *  [for (i = 0; i < AKTSP_BUSY_LOOP; i++) × AKTSP_LOOP_COUNT]
 */
#define AKTSP_BUSY_LOOP		1000U
#define AKTSP_LOOP_COUNT	50000U

/*
 *  ObjectType の不正な ID
 */
#define AKTSP_INVALID_OBJ_TYPE_NUM	7

/*
 *  各スタック領域の宣言 (SC1，シングルコア)
 */
#ifdef AKTG_USE_SHARE_STACK

/* OS/割込み用スタック (スタックモニタリングテスト実施時の割込み用バッファ領域を含む) */
extern DEFINE_VAR_STACK(uint8, aktg_os_stack[AKTSP_OS_STACK_SIZE + AKTSP_BUFFER_STACK_SIZE]);

/* タスク用スタック (スタックモニタリングテスト実施時は 1 つ余分に確保される) */
#if defined(AKTG_STACK_NUM) && (AKTG_STACK_NUM != 0)
extern DEFINE_VAR_STACK(uint8, aktg_stack[AKTG_STACK_NUM][AKTSP_TASK_STACK_SIZE]);
#endif /* defined(AKTG_STACK_NUM) && (AKTG_STACK_NUM != 0) */

/* OS/割込み用スタックの先頭番地 */
#define AKTSP_OS_STACK_ADDRESS		(aktg_os_stack + AKTSP_BUFFER_STACK_SIZE)

/* スタックオーバーフロー対象アドレス */
#define AKTSP_TASK_STACK_ADDRESS	aktg_stack[1]

#endif /* AKTG_USE_SHARE_STACK */

/*
 *  スタックポインタを stk にしてから func(arg) を呼ぶ (aktsp_target_asm.S)
 *  func から戻ったらスタックポインタを元に戻す．スタックポインタ方式の
 *  スタックオーバーフローの試験で，C のコードがずらしたスタックポインタで
 *  局所変数を読まないようにするために使う
 */
extern void aktsp_call_with_sp(void *stk, void (*func)(void *), void *arg);

/*
 *  スタックポインタ方式により，スタックオーバーフローを発生させて
 *  即 return する処理 (引数にスタックの先頭番地，サイズを与える)
 *  テスト対象はタスクのみなので exit_task へ分岐する
 */
extern void aktsp_exit_task_with_sp(void *stk) __attribute__((noreturn));
#define AKTSP_RETURN_IN_STACK_OVERFLOW_S(stk, sz)	\
	aktsp_exit_task_with_sp((void *)(stk))

/*
 *  マジックナンバー方式により，スタックオーバーフローを発生させて
 *  即 return する処理 (引数にスタックの先頭番地，サイズを与える)
 */
#define AKTSP_RETURN_IN_STACK_OVERFLOW_M(stk, sz)	\
	stk[0] = (uint8)~(stk[0]);						\
	return;

/*
 *  C1ISR 出入り口処理
 *
 *  RISC-V 依存部は，C1ISR の関数 (C1ISRMain<名前>) をレジスタを保存した
 *  うえで普通の関数として呼ぶ (カーネルの状態には触れない)．AKTSP の
 *  C1ISR からのシステムサービス呼出しのチェックが働くよう，ここで
 *  callevel_stat に TSYS_ISR1 を立ててから本体を呼び，戻ったら元に戻す
 *  (V850 依存部の PRE_C1ISR/POST_C1ISR と同じ扱い．aktsp_target_lib.c)．
 */
extern void aktsp_c1isr_call(void (*entity)(void));
#define AKTSP_C1ISR_ENTRY(C1ISRName, EntityFuncName)	\
	extern void EntityFuncName(void);					\
	extern void C1ISRMain ## C1ISRName(void);			\
	void C1ISRMain ## C1ISRName(void)					\
	{													\
		aktsp_c1isr_call(&EntityFuncName);				\
	}

#endif /* TOPPERS_AKTSP_TARGET_LIB_H */
