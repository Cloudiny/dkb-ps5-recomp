/*
 * dkb-ps5-recomp — PS5 SDL3 clipboard shim header.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_PS5_SDL_CLIPBOARD_H
#define DKB_PS5_SDL_CLIPBOARD_H

#include <stdbool.h>

#ifndef SDLCALL
#define SDLCALL
#endif

#ifdef __cplusplus
extern "C" {
#endif

bool SDLCALL SDL_SetClipboardText(const char *text);
char * SDLCALL SDL_GetClipboardText(void);
bool SDLCALL SDL_HasClipboardText(void);

#ifdef __cplusplus
}
#endif

#endif /* DKB_PS5_SDL_CLIPBOARD_H */
