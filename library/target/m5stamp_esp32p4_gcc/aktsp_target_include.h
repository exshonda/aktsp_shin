/*
 *  AKTSP
 *      Automotive Kernel Test Suite Package
 *
 *  out.c でインクルードするヘッダファイル (ターゲット依存部分)
 *  (M5Stamp P4 / ESP32-P4, atk2_sc1_shin, GCC)
 */
#ifndef TOPPERS_AKTSP_TARGET_INCLUDE_H
#define TOPPERS_AKTSP_TARGET_INCLUDE_H

/*
 *  additional_test の一部 (interrupts_004 等) は，カーネルの変数
 *  sus_all_cnt / sus_os_cnt を直接読む．out.c は kernel_int.h を取り込む
 *  ので名前の付け替え (kernel_rename.h) が外れている．宣言は kernel_int.h
 *  経由の interrupt.h で kernel_ 付きの名前になっているので，その名前に
 *  向ける (aktsp_implement_include.h の fatal_file_name 等と同じ扱い)．
 */
#define sus_all_cnt		kernel_sus_all_cnt
#define sus_os_cnt		kernel_sus_os_cnt

#endif /* TOPPERS_AKTSP_TARGET_INCLUDE_H */
