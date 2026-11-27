/*
 * dkb-ps5-recomp — PS5 PIE linker script for PPSA99200.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

INCLUDE ps5-pie.ld

SECTIONS {
    dkb_ovr : {
        PROVIDE_HIDDEN(__start_dkb_ovr = .);
        KEEP(*(dkb_ovr .dkb_ovr))
        PROVIDE_HIDDEN(__stop_dkb_ovr = .);
    } : relro

    dkb_obs : {
        PROVIDE_HIDDEN(__start_dkb_obs = .);
        KEEP(*(dkb_obs .dkb_obs))
        PROVIDE_HIDDEN(__stop_dkb_obs = .);
    } : relro
} INSERT AFTER .data.rel.ro;

PROVIDE(__eh_frame_start = ADDR(.eh_frame));
PROVIDE(__eh_frame_end = ADDR(.eh_frame) + SIZEOF(.eh_frame));
PROVIDE(__eh_frame_hdr_start = ADDR(.eh_frame_hdr));
PROVIDE(__eh_frame_hdr_end = ADDR(.eh_frame_hdr) + SIZEOF(.eh_frame_hdr));
PROVIDE(__dkb_guest_va_limit = 0x8000000000);
