/*
 *  AKTSP
 *      Automotive Kernel Test Suite Package
 *
 *  ターゲット依存テストライブラリ アセンブリ言語部
 *  (M5Stamp P4 / ESP32-P4, RISC-V RV32, GCC)
 *
 *  上記の著作権表示とライセンスは AKTSP 本体と同じ．
 */

/*
 *  void aktsp_call_with_sp(void *stk, void (*func)(void *), void *arg)
 *
 *  スタックポインタを stk (16 バイト境界に切り下げ) にしてから func(arg) を
 *  呼ぶ．func から戻ったら元のスタックポインタに戻して戻る．
 *  元のスタックポインタと戻り番地は呼出し先保存の s0 / s1 に置く
 *  (呼出し元のスタックに積んでおき，戻ったら取り出す)．
 */
	.section .text.aktsp_call_with_sp, "ax"
	.balign	4
	.globl	aktsp_call_with_sp
	.type	aktsp_call_with_sp, @function
aktsp_call_with_sp:
	addi	sp, sp, -16
	sw		ra, 12(sp)
	sw		s0, 8(sp)
	sw		s1, 4(sp)
	mv		s0, sp
	andi	sp, a0, -16
	mv		s1, a1
	mv		a0, a2
	jalr	s1
	mv		sp, s0
	lw		s1, 4(sp)
	lw		s0, 8(sp)
	lw		ra, 12(sp)
	addi	sp, sp, 16
	ret
	.size	aktsp_call_with_sp, . - aktsp_call_with_sp

/*
 *  void aktsp_exit_task_with_sp(void *stk)
 *
 *  スタックポインタを stk にして，タスクの末尾から戻ったときと同じく
 *  exit_task へ分岐する (スタックポインタ方式のスタックオーバーフロー
 *  を exit_task の中で検出させる)．戻らない．
 */
	.section .text.aktsp_exit_task_with_sp, "ax"
	.balign	4
	.globl	aktsp_exit_task_with_sp
	.type	aktsp_exit_task_with_sp, @function
aktsp_exit_task_with_sp:
	andi	sp, a0, -16
	j		kernel_exit_task
	.size	aktsp_exit_task_with_sp, . - aktsp_exit_task_with_sp
