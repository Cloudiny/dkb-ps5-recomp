# Experimental Bananza frame timing

Bananza 1.0.0 can adjust game timing to measured frame duration. This is
experimental and off by default. In **Display → Frame rate**, enable **Allow higher frame rates**
and restart once. The same setting is `DKB_REALTIME=1`
in the environment, or `realtime = 1` in `dkb.ini`.
With it enabled, the frame rate limit, including **Monitor refresh**,
applies cap changes without restarting. The default cap remains 60 FPS. TotK
retains its existing on-by-default timing setting.
Numeric caps in configuration accept 30 through 360; this is an experimental
range, not a claim that all rates or scenes have been validated.

**Match monitor** (`fps_limit = match`) divides the monitor's rate by the
smallest whole number that brings it to the ceiling or below: 72 FPS on a
144 Hz monitor, 82.5 on 165 Hz, 120 on 240 Hz, and the monitor's own rate at 60
or 120 Hz (`frame_rate.c` `match_hz`). Each frame then stays on screen for the
same number of refreshes. **Monitor refresh** on a 144 Hz monitor is held to the
120 FPS ceiling, so frames stay for one or two refreshes in turn, which judders
on a monitor without variable refresh (G-Sync, FreeSync). The menu shows the
rate it gives. The idea is Super Odyssey's "Match display".

Without the real-time step the game counts 60 Hz vsync ticks. When the
monitor's rate divided by a whole number is within 0.5% of 60 (59.94 Hz,
119.88 Hz), the ticks and the present pacer run at that rate instead
(`gfx_window.c` `gfx_vsync_hz`, logged as `gfx: vsync at 59.940 Hz`): ticks at
exactly 60 on a 59.94 Hz monitor made one frame more than it shows every
16.7 s, which mailbox drops and FIFO queues as a frame of latency. The game
then runs 0.1% slower. Monitors at 60.000, 144 Hz or with variable refresh keep 60.

The host measures presentation intervals using a five-frame average.
The Bananza controller receives a rounded FPS value, while seven clock producers
receive the precise floating-point step. Their existing pause, time-scale and
seconds-conversion logic remains in place. The maximum step is 1/15 second;
long stalls can still slow simulation. No rendering interpolation or frame
generation is added. CPU and GPU performance determine the achievable rate.

With the real-time step the pacer holds Bananza to a ceiling whatever the limit
(`DKB_REALTIME_MAX_FPS`, default 120; 30 to 240 sets it, `0` or anything above
240 means 240). The ceiling cannot be lifted: issue #411's reporter played the
3.2.0 Emerald Rush challenge through at ceilings of 144, 180, 200, 220 and 240
FPS, and crashed in the draw-record merge job (`main+0xa68f80`) only with no
ceiling, although that run averaged fewer FPS than the 200 FPS ceiling. Without
a minimum step very short frames (a level transition) hand the game steps of
1 to 4 ms. The default minimum dynamic step is 1/120 s. If a late present catches up and
its five-frame average falls below the minimum, the simulation advances by
the minimum and deducts the extra time from later, longer steps. The
fixed-step
diagnostic still uses 1/60 s.

The controller's `+0x40` field is its chosen present interval: the native path
stores it at `1eadec`, computes `60 / interval`, and passes it through `1ead2c`
to `1eaed0`. Keep that interval unchanged, including values above 1; the host's
`runtime/nvn_api_obj.c` `present_period` already uses the selected cap when
real-time timing is enabled. No scene-specific interval policy is assumed.
At the rate hook `1ead24`, `x8` is dead: the next call at `1ead28` targets
`1eaf30`, whose first instruction overwrites `w8` before any read of `x8`.

## Validation

- Patch generation checks all original instruction words against base 1.0.0.
- `python tests/dkb_frame_rate_test.py --cc <clang>` checks the lifted replacement
  instructions on synthetic registers, stack and controller memory, including
  fractional rates and preserved present intervals 1 through 4, at O0 and O2:
  12,456 cases per build, zero failures.
- A local Unicorn check independently executes all eight replacement sequences
  at twelve rates: 96 cases, zero failures.
- Review revision, Windows, Ryzen 7 9800X3D, RTX 5090, 240 Hz display:
  a 60-second save-load and scripted cave run with no timing opt-in exited
  successfully; the log confirmed `realtime off` and original game timing.
- A 72-second opt-in run switched 60 → 120 → 240 → 30 → 45 → 60 → Monitor refresh
  (239.984 Hz) → 60 through the live settings API without restarting and exited
  successfully. At the 240 cap, short cave samples achieved about 184–193 FPS;
  settled simulation/wall-time ratios there were 0.996–1.002. The native present
  interval remained 1 in this run; preservation of values 2–4 is covered by the
  synthetic test, not a cutscene playtest.
- Targets were tested through 240 FPS to match the available display; higher
  rates were not validated. Gameplay remains performance-limited: the tester
  reports difficulty sustaining above approximately 120 FPS on this system.
  The short automated observations above do not establish a performance gain.
- The clean player build passes `--selftest` and `--probe-cfg`.

This is not fully qualified arbitrary-frame-rate support. Earlier prototype
tests measured about 139.6 degrees at 60 FPS and 147.5 degrees at higher FPS
for a one-second full-stick camera turn. This discrepancy remains unresolved;
input sampling and the camera's frame-based smoothing need
further isolation. Jumping and movement were exercised, but jump trajectories,
destruction physics, cutscenes, audio synchronization and long-session stability
have not been established equivalent across rates. No test establishes sustained
240 FPS gameplay in the cave.

## Related work

[Bananza PR #80](https://github.com/Lucas-blip-png/dkb-pc-recomp/pull/80) is an
existing proposal for smoothing simulation at 10–60 FPS. Its controller location
helped locate the original timing path; this experiment uses the repository's
switchable patch table and precise host clock instead of modifying NSO loading.
No implementation code from that PR was copied.

[TotK's frame timing](https://github.com/valentderah/totk-pc-recomp/blob/main/runtime/frame_rate.c)
provides the inherited host pacer. Its current upstream implementation documents
physics failures with steps shorter than 1/240 second. Those TotK-specific limits
are a reference for testing, not evidence of Bananza's safe limits.
