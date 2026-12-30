# VCC Studio local session tool - bundle candidate v1.8.0 (VCC-STUDIO-19)

A single portable, private, local-only bundle of the existing validated VCC
Studio session tool chain, with the non-destructive **editable mix plan
draft** (v1.1.0) and now a simple **Tk "Mix plan" panel** (v1.2.0).
Candidate version **1.8.0** (successor to v1.7.0 / VCC-STUDIO-18, v1.6.0 / VCC-STUDIO-17, v1.5.0 / VCC-STUDIO-16, v1.4.0 / VCC-STUDIO-15, v1.3.0 / VCC-STUDIO-14, v1.2.0 / VCC-STUDIO-13, v1.1.0 / VCC-STUDIO-12 and v1.0.0 /
VCC-STUDIO-11, all preserved byte-identical and untouched). This is a
runnable local candidate - **not** an install approval, final product, host
test, or user acceptance.

## What is new in v1.8.0

The confirmed render now runs in a **worker thread** so the shared window
keeps handling ordinary repaint/status during a slow render
(shared_session_ui.py v1.8 + mix_render.py v0.2.0 capture/execute split).

- Confirm captures the confirmed snapshot on the Tk main thread (the same
  deliberate revalidation as v1.7); the worker renders using ONLY that
  snapshot - no coordinator/pane/Tk access from the worker thread.
- The main thread polls a result queue via `root.after` (no reentrant
  `update()`), re-checks the shared selection, and publishes by rename only
  after verification; the `".inprogress"` temp-name rule is unchanged.
- While the render owns its confirmed snapshot, every interactive control in
  the window is disabled and every shared handler is guarded - session and
  draft changes are blocked until the render finishes.
- Truthful running feedback (elapsed seconds), success, refusal and failure
  statuses; **no in-flight cancel** - the status says honestly that the
  render must finish before closing; unexpected worker exceptions produce a
  truthful failure and the busy state is always cleared.
- mix_render.py DSP, frame counts, gain/trim and no-implicit-normalization
  behavior unchanged: `resolve_pending` composes the same steps, and v1.7.0
  and v1.8.0 CLI renders of the same input are byte-identical (verified).
- No new CLI mode. Same limits as v1.7.0: synthetic material only, no
  listening/sound-quality claim, no network, screen control, install, ZIP,
  upload, publishing or spending.

## What is new in v1.7.0

ONE **"Render test mix..."** button in the shared window (shared_session_ui.py
v1.7), wired to the **existing MixRenderFlow exactly as it is** - mix_render.py
stays byte-identical to v1.6.0; no second copy of the mixing code.

- Enabled only while a reviewed session is open and both panes agree;
  otherwise off with a plain sentence saying why.
- The person chooses a NEW .wav name; one confirm panel then shows the
  session, the length, the tracks that will sound (after mute/solo), the
  gain trim and the file to be written. **Cancel writes nothing.**
- Too loud: refused in plain words with the measured peak and the trim that
  would fit; the person types a trim and presses Try again. Never lowered
  silently.
- While rendering the window clearly says busy; a second press cannot start
  another render. The UI renders to a `".inprogress"` temporary name and
  publishes by rename only after the flow verifies the file, and a close
  guard refuses window-close while busy - closing mid-render can never leave
  a half-written WAV that looks finished.
- After the render: file, length, measured peak, and that nobody has
  listened to it.
- Keyboard: buttons are in the Tab order with the toolkit's space-key
  activation binding (verified headlessly; the visible focus ring itself is
  not inspected - withdrawn smoke only, a visible keyboard pass remains a
  human check).
- No new CLI mode (v1.6.0 `mixrender` unchanged). Same limits as v1.6.0:
  synthetic material only, no listening/sound-quality claim, no network,
  screen control, install, ZIP, upload, publishing or spending.

## What is new in v1.6.0

Bounded **offline synthetic mix render proof** (mix_render.py, pure logic, no
tkinter; `mixrender` CLI mode): renders the current draft mix of the shared
reviewed session to an explicit **NEW .wav** outside the source package.
Synthetic material only (impulses/tones/silence, incl. the bundled demo
stems) - no real recordings, no listening claim.

- Works only when a shared reviewed session is open and both panes are
  consistent, only on that session; source re-validated read-only at request
  AND confirm time (stale/invalid refused); draft must match the reviewed
  tracks exactly; **nothing is written until an explicit Confirm** (Cancel
  writes nothing; the CLI requires `--confirm`).
- Acquires a disposable coherent reviewed snapshot via the identity-bound
  verified `restore_package` (expected manifest sha = reviewed identity) and
  renders FROM THAT SNAPSHOT; the source package is never written (tree hash
  snapshotted before/after); staging removed only after identity verification.
- Stdlib-only reading (verified RIFF parser + `wave` module): integer PCM
  (tag 1, 8/16/24/32-bit, mono/stereo) and IEEE float32 (tag 3, 32-bit - the
  demo stems' format) with every sample checked finite; float64, other tags,
  >2 channels, rate/frame/hash mismatches all refused clearly. The format
  tag is checked explicitly, never assumed from `wave.open` succeeding.
- Documented **constant-power pan law** (theta = (pan+1)*pi/4; left=cos,
  right=sin; center = sqrt(2)/2 both), frame-accurate placement
  (stem frame i -> bus frame start_frame+i), exact duration (output frames =
  manifest duration_frames), draft gain (10^(dB/20)) / pan / mute / solo
  (only soloed stems sound when any is soloed) plus an optional explicit
  common `--trim dB`.
- Output: 16-bit PCM stereo at the session sample rate. **Clip discipline:**
  the float64 mix peak is measured; if it exceeds 16-bit full scale
  (32767/32768) the render is REFUSED with the measured peak and level
  feedback unless an explicit common trim was chosen - samples are never
  silently clipped, limited or normalized (the encoder also hard-fails
  rather than clamp). The written file is re-opened and verified (format,
  exact frames, re-measured peak) and its sha256 reported.
- CLI: `py LAUNCH.py mixrender <package_dir> <out.wav> [--set name:field=value ...] [--trim dB] --confirm`
  (rc 0 rendered / 2 refused; nothing written without `--confirm`).
- No GUI button in this candidate (optional per job; CLI + pure-logic model
  first). No EQ/compressor/mastering/generation/pitch/real-time playback;
  no radio-ready/true-peak/LUFS/listening claim; no network, screen control,
  installation, ZIP, upload, publication or spending.

## What is new in v1.5.0

Explicit **"Create revised session copy"** (create_revised_copy.py, pure logic,
no tkinter; shared-window button + `revcopy` CLI mode): from the current
validated shared session and its reviewed mix-plan draft, produces a **NEW**
portable session package carrying the draft gain/pan/mute/solo metadata while
the audio stems and their timing stay **byte-identical**. Metadata only - this
is **not** rendering or playing the mix.

- Works only when a shared reviewed session is open and both panes are
  consistent, and only on that session; the source is re-validated read-only
  at request time and again at confirm time (stale/invalid source refused).
- The draft must match the reviewed session's tracks exactly (name/path/start
  frame); unchanged settings are allowed.
- **Nothing is written until an explicit Confirm** (Cancel writes nothing);
  Confirm re-validates everything at decision time.
- Reuses the existing verified engines: the identity-bound `restore_package`
  (session_manifest_v2, expected manifest sha = the reviewed identity) makes a
  separate **disposable staging copy**, then the verified `build_package` runs
  on that staging copy to produce the new output. The source is never edited;
  no existing destination is reused or overwritten; destinations inside the
  source or with a missing parent are refused.
- Checks at the copy boundary and on the output: source tree hash snapshot
  before/after; output sample rate, tempo, duration, per-stem path/start
  frame/frames/size/sha256 equal the source's; per-stem mix fields equal the
  draft values exactly; every output stem file's sha256 equals the source
  stem's (audio byte-identical). Success is reported only when all checks pass.
- Cleanup touches only files verifiably created by the attempt (staging tree
  identity-checked before removal); any cleanup failure is reported truthfully
  and no verified success is claimed.
- The original session and draft remain selected after creating the result.
- CLI: `py LAUNCH.py revcopy <package_dir> <new_dest_dir> [--set name:field=value ...] --confirm`
  (explicit `--confirm` required; nothing written without it).

## What is new in v1.4.0

- `mix_plan_import.py`: taken in from GPT Programming lead's hash-pinned
  prototype (source sha256 967a73b9...; bundle copy sha256 differs only by
  ONE line - how it finds mix_plan.py: bundle root instead of
  studio-v1.2-baseline; diff-verified). Validates a saved mix plan
  completely (format/version, exact reviewed manifest identity, stable
  track rows, verified originals, all editable fields via the existing
  setters, changed-state truth, fresh source revalidation) and returns a
  new model only after the whole plan passes.
- `open_saved_plan.py` (flow v0.1.0, pure logic, no tkinter): the "Open
  saved mix plan" behavior over the UNCHANGED v1.3 coordinator - works only
  when a shared session is open and both panes consistent, only on that
  session (the plan's recorded path is never followed); refuses damaged/
  wrong-session/wrong-revision plans in plain words with the draft
  untouched; prompts keep/cancel/discard-and-open once when the draft is
  dirty (only Discard replaces it, after re-validation); applies the
  validated values to the live pane model via its existing setters and
  re-checks pane consistency. Session and plan are read-only.
- `shared_session_ui.py` v1.4: adds the "Open saved mix plan..." button,
  its own keep/cancel/discard prompt frame and status line to the shared
  window; `test_mix_plan_import.py` (GPT's tests, byte-identical) is
  included so his 8 import tests can be re-run against this bundle.
- `LAUNCH.py` v1.4: new `openplan <package_dir> <plan.json>` headless CLI
  mode; verify probe extended.

## What is new in v1.3.0

- `session_coordinator.py` (coordinator v0.1.0): **pure logic, no tkinter** -
  the whole shared-selection behavior is headless-testable. It reuses the
  existing validated models read-only (CopyModel for the inspector/copy pane,
  MixPlanPanelModel over MixPlanModel for the mix pane) and gives the combined
  tool **ONE shared current reviewed session** (resolved path + manifest sha256).
  Selection from either pane goes through the coordinator: the proposed package
  is pre-validated read-only (invalid/missing source gives plain feedback and
  preserves the current session and draft - no success claimed); both panes
  switch together only after validation; a dirty mix draft prompts
  **keep/cancel/discard** (only an explicit Discard drops edits, after
  re-validating the proposed package at decision time); clicking the same
  reviewed session changes nothing (draft preserved); a same-path source
  changed since review always prompts (deliberate revalidation); export,
  copy and preview carry a **fail-closed identity guard** binding the shared
  reviewed source (they refuse unless both panes hold the shared identity).
- `shared_session_ui.py`: the shared window - a header with the shared identity,
  pane-consistency indicator, coordinator status, ONE shared Select button,
  a keep/cancel/discard prompt frame and guarded action buttons (export mix
  plan / verified copy / preview, all binding the shared source), above the
  existing pane views (constructed unmodified over the coordinator's pane
  models) whose pane-level Select buttons are disabled so the coordinator is
  the only selection entry point.
- `LAUNCH.py` v1.3: new modes `sharedui` (the shared window) and `sharedsmoke`
  (narrow withdrawn shared-window smoke).

## What is new in v1.2.0

- `mix_plan_panel.py` (panel model v0.1.0): **pure logic, no tkinter** - the
  whole panel behavior is headless-testable. It wraps the already verified
  `mix_plan.MixPlanModel` (imported read-only; no model or validation logic
  duplicated) and adds only panel concerns: text-input parsing with truthful
  error status, unsaved-draft display state (dirty flag + changed count), a
  deliberate selection-change prompt, and truthful export-refusal status.
- `mix_plan_ui.py`: the thin Tk view. Shows the selected session and, per
  track, **ORIGINAL (verified) vs DRAFT (unsaved)** values side by side, with
  labeled gain/pan entries, mute/solo checkbuttons, per-track Apply/Reset,
  global Reset all, and an explicit **Export mix plan...** action (NEW JSON
  file only). Always displays the unsaved-draft state and changed-track
  count. A selection change while the draft is dirty shows a
  **keep / cancel / discard** prompt - nothing is dropped silently; only an
  explicit Discard drops unsaved edits (and then the switch proceeds).
  Validation errors and export refusals (stale source, inside-source,
  existing destination) are shown truthfully; success is shown only on real
  success.
- `LAUNCH.py` v1.2: new modes `mixui` (one Tk window with the existing
  inspector/copy UI plus the Mix plan panel) and `mixsmoke <package_dir>`
  (narrow withdrawn/headless panel smoke only).

**Metadata plan only.** This is NOT a DAW and NOT an audio mix: no playback,
no mixing DSP, no host control, no audio rendering. The selected package is
read-only; export writes a NEW mix-settings JSON outside the source.

## Requirements

- An installed Python 3 (developed and verified on Python 3.15; the modules
  use only the standard library).
- tkinter (usually included with Python on Windows) - needed ONLY for the
  `ui` / `mixui` / `smoke` / `mixsmoke` modes. The CLI modes need no GUI.
- No installs, no network, no accounts, no telemetry. Everything runs locally.

## Quick start

Run from ANY working directory (paths below assume the bundle root):

```
py LAUNCH.py verify                 # hash-pinned inventory + import probe + demo workflow
py LAUNCH.py demo <outdir>          # preview + copy + mix plan on the bundled synthetic demo session
py LAUNCH.py preview <package_dir> [--out preview.html]
py LAUNCH.py copy <package_dir> <new_dest_dir>
py LAUNCH.py mixplan show <package_dir>
py LAUNCH.py mixplan export <package_dir> <out.json> [--set name:gain_db=-6] [--set name:pan=0.5] [--set name:mute=true] [--set name:solo=false]
py LAUNCH.py mixplan demo <outdir>  # mix plan draft + export on the bundled demo session
py LAUNCH.py mixui                  # Tk window: existing inspector/copy UI + Mix plan panel
py LAUNCH.py mixsmoke <package_dir> # narrow withdrawn panel smoke only
py LAUNCH.py sharedui                  # Tk window: ONE shared reviewed session across both panes
py LAUNCH.py sharedsmoke <package_dir> # narrow withdrawn shared-window smoke only
py LAUNCH.py openplan <package_dir> <plan.json> # headless open-saved-plan flow (v1.4)
py LAUNCH.py ui                     # extended inspector UI (tkinter window)
py LAUNCH.py smoke <package_dir>    # withdrawn/headless UI smoke only
```

Exact launcher path in this scratch location:
`C:\Users\jason\.vibe\scratch\5af1f46e-4ca5-46ea-bee8-a9aebd026693\vcc-studio-15-v1.4.0\LAUNCH.py`

## Selection-change prompt semantics (v1.2.0)

- Selecting a session while the draft is **clean** proceeds immediately.
- Selecting a session while the draft is **dirty** does NOT change the
  session or the draft; it shows a prompt requiring an explicit choice:
  - **Keep** - abort the switch; current session and unsaved edits kept.
  - **Cancel** - abort the switch; nothing changes (edits kept).
  - **Discard** - the only choice that drops unsaved edits, always explicit;
    the switch then proceeds and the new session's draft starts from its own
    verified originals.

## Mix plan JSON format (exported plan)

Same format as v1.1.0: `format: "vcc-mix-plan-draft"`, `version: 1`,
`reviewed_manifest_sha256` (exact manifest hash at review time),
`export_revalidation` (fresh hash at export, must match), `session` fields,
`unsaved_editable_draft`, and per-track rows with stable identity
(row/name/path/start_frame/asset sha256) plus `original` vs `draft` values
and a `changed` flag.

## Limits (honest)

- No real DAW/mixer attachment, recording, playback, host import, or audio
  rendering/mixing in this candidate; the mix plan is metadata only. Existing
  mock and MIDI prototypes remain separate stage work.
- In the `mixui` window (v1.2 behavior, retained) the Mix plan panel and the
  existing inspector/copy UI keep independent selections; use `sharedui`
  (v1.3) for the single shared reviewed session. In the shared window the
  pane-level Select buttons are disabled; pane-level Cancel buttons remain
  (they operate within each pane model's own discipline and do not change
  the shared identity while VALID).
- Withdrawn construction smoke only - no visible rendering was inspected or
  claimed by either seat; no screen control.
- Synthetic demo data only; no real tracks, recordings, or personal data.
- Local-only: no network, no install, no upload, no release; runnable local
  candidate, not install approval or user acceptance.
