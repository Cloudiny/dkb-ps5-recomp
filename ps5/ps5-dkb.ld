/*
 * dkb-ps5-recomp — PS5 PIE linker script for PPSA99200.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

INCLUDE ps5-pie.ld

PROVIDE(__eh_frame_start = ADDR(.eh_frame));
PROVIDE(__eh_frame_end = ADDR(.eh_frame) + SIZEOF(.eh_frame));
PROVIDE(__eh_frame_hdr_start = ADDR(.eh_frame_hdr));
PROVIDE(__eh_frame_hdr_end = ADDR(.eh_frame_hdr) + SIZEOF(.eh_frame_hdr));
PROVIDE(__dkb_guest_va_limit = 0x8000000000);
