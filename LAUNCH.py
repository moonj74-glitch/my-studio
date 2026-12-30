"""LAUNCH.py - single entry point for the VCC Studio local session tool
bundle, candidate v1.8.0 (VCC-STUDIO-19).

Portable, private, local-only. No network, no install, no upload, no release.
Works from ANY working directory with an installed Python 3 (stdlib only;
tkinter needed only for the optional UI modes).

v1.8.0 (VCC-STUDIO-19) makes the confirmed render run in a WORKER THREAD so the
shared window keeps handling ordinary repaint/status during a slow render:
Confirm captures the confirmed snapshot on the Tk main thread
(mix_render.capture_confirmed_snapshot - the same deliberate revalidation as
v1.7), the worker renders using ONLY that snapshot
(mix_render.execute_captured_snapshot - no coordinator/pane/Tk access from the
worker thread), and the main thread polls a result queue via root.after (no
reentrant update()), re-checks the shared selection and publishes by rename
only after verification. While the render owns its confirmed snapshot every
interactive control in the window is disabled and every shared handler is
guarded, so session/draft changes are blocked; there is NO in-flight cancel -
the status says honestly that the render must finish before closing;
unexpected worker exceptions produce a truthful failure and the busy state is
always cleared. mix_render.py keeps its exact v1.7 DSP, frame-count, gain/trim
and no-implicit-normalization behavior (resolve_pending composes the same
steps; v1.7.0 and v1.8.0 CLI renders of the same input are byte-identical -
verified). No new CLI mode.

v1.7.0 adds ONE "Render test mix..." button to the shared window (shared_session_ui.py
v1.7), wired to the EXISTING MixRenderFlow exactly as it is (mix_render.py stays
byte-identical to v1.6.0 - no second copy of the mixing code). The button is enabled
only while a reviewed session is open and both panes agree (otherwise off with a
plain why-sentence); one confirm panel shows session, length, sounding tracks,
gain trim and file before anything is written (Cancel writes nothing); too-loud
mixes are refused in plain words with the measured peak and a fitting trim the
person can type and retry (never lowered silently); the window says busy while
rendering and a second press cannot start another render; the UI renders to a
".inprogress" temp name and publishes by rename only after verification, with a
close guard while busy, so closing mid-render never leaves a half-written WAV
that looks finished; after the render it shows file, length, measured peak and
that nobody has listened. No new CLI mode (mixrender from v1.6.0 is unchanged).

v1.6.0 adds a bounded OFFLINE SYNTHETIC MIX RENDER PROOF (mix_render.py, pure
logic, no tkinter) plus a mixrender CLI mode: renders the current draft mix of
the shared reviewed session to an explicit NEW .wav outside the source, from an
identity-bound disposable snapshot, using only the Python stdlib wave module
(integer PCM mono/stereo, sample widths 1-4; unsupported formats refused
clearly). Documented constant-power pan law, frame-accurate placement, exact
duration, draft gain/pan/mute/solo plus an optional explicit common trim. If
the mix would clip it is REFUSED with measured level feedback (never silently
clipped or normalized). Synthetic material only; no listening/radio-ready/LUFS
claim; no DSP effects, no real-time playback, no network. Nothing is written
until an explicit confirm (--confirm required in the CLI).

v1.5.0 adds an explicit "Create revised session copy" flow
(create_revised_copy.py, pure logic, no tkinter) plus a shared-window button
and a revcopy CLI mode: from the current validated shared session and its
reviewed mix-plan draft it produces a NEW portable session package carrying
the draft gain/pan/mute/solo metadata while audio stems and timing stay
byte-identical (metadata only - not rendering or playing the mix). It reuses
the identity-bound restore_package for a separate disposable staging copy,
then the verified build_package on that copy; the source is never edited, no
existing destination is reused, destinations inside the source are refused,
and nothing is written until an explicit confirm (which re-validates
everything at decision time); the original session and draft remain selected.

v1.4.0 adds an "Open saved mix plan..." button to the shared window
(open_saved_plan.py flow over the taken-in, hash-pinned mix_plan_import.py,
whose only change is how it finds mix_plan.py inside this bundle): opens a
saved plan into the current shared session's draft only after complete
validation (damaged/wrong-session/wrong-revision plans refused in plain words,
draft untouched), with a keep/cancel/discard prompt when the draft is dirty
(only an explicit Discard replaces it, after re-validation); the plan's recorded
path is never followed; session and plan are read-only.

v1.3.0 adds a SHARED SESSION SELECTION COORDINATOR (session_coordinator.py,
pure logic, no tkinter) plus a shared window (shared_session_ui.py): ONE shared
current reviewed session across the inspector/copy pane and the Mix plan pane.
Selection from either pane goes through the coordinator - the proposed package is
pre-validated read-only (invalid/missing source gives plain feedback and preserves
the current session and draft), both panes switch together only after validation,
a dirty mix draft prompts keep/cancel/discard (only an explicit Discard drops
edits), clicking the same reviewed session changes nothing, a source changed since
review requires deliberate revalidation, and export/copy/preview carry a fail-closed
identity guard binding the shared reviewed source. Pane-level Select buttons are
disabled in the shared window.

v1.2.0 adds a simple Tk "Mix plan" panel (mix_plan_ui.py) over the pure-logic
panel model (mix_plan_panel.py), which wraps the already verified v1.1.0
mix_plan.py model (imported read-only; nothing duplicated). The panel shows
the selected session and ORIGINAL vs DRAFT values per track, labeled gain/pan
inputs, mute/solo toggles, reset track/all, unsaved-draft state + changed
count, a keep/cancel/discard prompt on selection change with unsaved edits
(never silently drops changes), truthful validation/error and export-refusal
status, and an explicit NEW mix-plan JSON export. Metadata plan only.

v1.1.0 added the non-destructive EDITABLE MIX PLAN DRAFT (mix_plan.py):
select a verified session, adjust GAIN dB / PAN / MUTE / SOLO per track in an
in-memory draft, reset, or explicitly export a NEW separate mix-settings JSON
plan referencing the exact reviewed manifest hash and stable stem row/path.
Metadata plan only - no playback, no DSP, no host; the original package,
existing previews and copied projects are left untouched.

Usage:
  py LAUNCH.py verify                     hash-pinned inventory check + import
                                          resolution probe + demo workflow
  py LAUNCH.py preview <package_dir> [--out PATH]
                                          validated session metadata + track
                                          list; optional NEW HTML preview
                                          (refuses existing/inside-package)
  py LAUNCH.py copy <package_dir> <dest>  explicit verified session copy to a
                                          NEW destination outside the source
                                          (reviewed-identity bound)
  py LAUNCH.py mixplan show <package_dir>
                                          verified original values + draft status
  py LAUNCH.py mixplan export <package_dir> <out.json> [--set name:field=value ...]
                                          apply in-memory draft edits, then
                                          explicitly export a NEW mix plan
                                          (refuses stale source, inside-source
                                          and existing destinations)
  py LAUNCH.py mixplan demo [outdir]      mix plan draft + export on the
                                          bundled synthetic demo session
  py LAUNCH.py mixui                      Tk window: existing inspector/copy UI
                                          plus the new Mix plan panel
  py LAUNCH.py mixsmoke <package_dir>     narrow withdrawn/headless Mix plan
                                          panel smoke only (no visible UI claimed)
  py LAUNCH.py sharedui                   Tk window with ONE shared reviewed
                                          session across both panes (v1.3)
  py LAUNCH.py sharedsmoke <package_dir>  narrow withdrawn/headless shared
                                          window smoke only (v1.3)
  py LAUNCH.py openplan <package_dir> <plan.json>
                                          headless open-saved-plan flow on an
                                          explicit session (v1.4)
  py LAUNCH.py revcopy <package_dir> <new_dest_dir> [--set name:field=value ...] --confirm
                                          explicit create-revised-session-copy
                                          (metadata only; --confirm required,
                                          nothing written without it) (v1.5)
  py LAUNCH.py mixrender <package_dir> <out.wav> [--set name:field=value ...] [--trim dB] --confirm
                                          bounded offline synthetic mix render
                                          proof (stdlib wave only; --confirm
                                          required, nothing written without
                                          it; clip refused with feedback) (v1.6)
  py LAUNCH.py demo [outdir]             preview + copy + mix plan operations
                                          on the bundled synthetic demo session
  py LAUNCH.py ui                        extended inspector UI (tkinter)
  py LAUNCH.py smoke <package_dir>       withdrawn/headless UI smoke only

NOT implemented in this candidate: real DAW/mixer attachment, recording,
playback, host import, or any audio rendering/mixing. The mix plan is a
metadata draft only. The existing mock and MIDI prototypes remain separate
stage work. See README.md.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # keep the bundle read-only at runtime

BUNDLE = Path(__file__).resolve().parent
MODULE_DIRS = ["vcc-studio-10-v2", "vcc-studio-09-v2",
               "vcc-studio-08-v2", "vcc-studio-07-v2"]
for _sub in MODULE_DIRS:
    _p = str(BUNDLE / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)
if str(BUNDLE) not in sys.path:
    sys.path.insert(0, str(BUNDLE))


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _load_inventory() -> dict:
    return json.loads((BUNDLE / "bundle-inventory.json").read_text(encoding="utf-8"))


def cmd_verify() -> int:
    inv = _load_inventory()
    problems = []
    # 1. hash-pinned inventory vs actual bundle files
    for rel, meta in inv["files"].items():
        p = BUNDLE / rel
        if not p.is_file():
            problems.append(f"missing: {rel}")
            continue
        actual = _sha(p)
        if actual != meta["sha256"]:
            problems.append(f"hash mismatch: {rel} (expected {meta['sha256'][:12]}..., actual {actual[:12]}...)")
    # 2. import resolution probe: every module must load from INSIDE the bundle
    import inspector_model as im_probe
    import copy_model as cm_probe
    import session_preview as sp_probe
    import session_manifest as sm_probe
    import session_manifest_v2 as smv_probe
    import mix_plan as mp_probe
    import mix_plan_panel as pmp_probe
    import mix_plan_ui as mui_probe
    import session_coordinator as sc_probe
    import shared_session_ui as ssui_probe
    import mix_plan_import as mpi_probe
    import open_saved_plan as osp_probe
    import create_revised_copy as crc_probe
    import mix_render as mr_probe
    for mod in (im_probe, cm_probe, sp_probe, sm_probe, smv_probe, mp_probe, pmp_probe, mui_probe, sc_probe, ssui_probe, mpi_probe, osp_probe, crc_probe, mr_probe):
        f = Path(mod.__file__).resolve()
        if BUNDLE.resolve() not in f.parents:
            problems.append(f"module resolved outside bundle: {mod.__name__} -> {f}")
    # 3. demo workflow into a fresh temp dir (all operations, source unchanged)
    import tempfile
    demo_pkg = BUNDLE / "demo" / "demo-package"
    demo_before = {str(p.relative_to(demo_pkg)): _sha(p)
                   for p in sorted(demo_pkg.rglob("*")) if p.is_file()}
    with tempfile.TemporaryDirectory(prefix="vcc-studio-12-verify-") as td:
        out = Path(td) / "run"
        out.mkdir()
        rc = _run_demo(demo_pkg, out, quiet=True)
        if rc != 0:
            problems.append("demo workflow failed")
    demo_after = {str(p.relative_to(demo_pkg)): _sha(p)
                  for p in sorted(demo_pkg.rglob("*")) if p.is_file()}
    if demo_before != demo_after:
        problems.append("demo source package changed during verify")
    if problems:
        for p in problems:
            print("FAIL " + p)
        print("VERIFY RESULT: FAIL")
        return 1
    print("inventory hashes OK:", len(inv["files"]), "files")
    print("imports resolve inside bundle: OK")
    print("demo workflow OK (preview + copy + mix plan); demo source unchanged")
    print("VERIFY RESULT: PASS")
    return 0


def _print_session(model) -> None:
    f = model.session_fields()
    if f is None:
        print("no validated session selected")
        return
    print(f"format {f['format']} v{f['manifest_version']} | tempo {f['tempo_bpm']} BPM | "
          f"{f['sample_rate']} Hz | duration {f['duration_text']} ({f['duration_frames']} frames) | "
          f"stems verified {f['stems_verified']}")
    print(f"manifest sha256 {f['manifest_sha256']}")
    print(f"package {f['package']}")
    for row in model.display_rows():
        print(f"  track {row['name']}: start frame {row['start_frame']} ({row['start_text']}), "
              f"length {row['length_text']}, gain {row['gain_db']} dB, pan {row['pan']}, "
              f"mute={row['mute']}, solo={row['solo']}")


def _print_draft_rows(model) -> None:
    for r in model.draft_rows():
        o, d = r["original"], r["draft"]
        mark = "CHANGED" if r["changed"] else "same"
        print(f"  track {r['name']} (row {r['row']}, path {r['path']}, start frame {r['start_frame']}):")
        print(f"    original (verified): gain {o['gain_db']} dB, pan {o['pan']}, mute={o['mute']}, solo={o['solo']}")
        print(f"    draft    (unsaved):  gain {d['gain_db']} dB, pan {d['pan']}, mute={d['mute']}, solo={d['solo']}  [{mark}]")
    print(f"  unsaved editable draft: {model.is_dirty()}")


def _run_demo(demo_pkg: Path, out: Path, quiet: bool = False) -> int:
    import copy_model as cm
    model = cm.CopyModel()
    res = model.select_package(demo_pkg)
    if not res.get("ok"):
        print("demo select failed:", res.get("error"))
        return 1
    if not quiet:
        _print_session(model)
    # operation 1: export a NEW HTML preview outside the selected package
    preview_path = out / "preview.html"
    res_preview = model.export_preview(preview_path)
    if not res_preview.get("ok"):
        print("demo preview export failed:", res_preview.get("error"))
        return 1
    # operation 2: create a separate verified copy (reviewed-identity bound)
    copy_dest = out / "session-copy"
    res_copy = model.create_verified_copy(copy_dest)
    if not res_copy.get("ok"):
        print("demo verified copy failed:", res_copy.get("error"))
        return 1
    # operation 3 (v1.1.0): editable mix plan draft + explicit NEW plan export
    import mix_plan as mp
    mix = mp.MixPlanModel()
    res = mix.select_package(demo_pkg)
    if not res.get("ok"):
        print("demo mix plan select failed:", res.get("error"))
        return 1
    first = mix.draft_rows()[0]["name"]
    res = mix.set_gain(first, -6.0)
    if not res.get("ok"):
        print("demo mix plan edit failed:", res.get("error"))
        return 1
    res = mix.set_pan(first, 0.5)
    if not res.get("ok"):
        print("demo mix plan edit failed:", res.get("error"))
        return 1
    plan_path = out / "mix-plan.json"
    res = mix.export_plan(plan_path)
    if not res.get("ok"):
        print("demo mix plan export failed:", res.get("error"))
        return 1
    if not quiet:
        print(f"preview exported: {preview_path} ({res_preview.get('bytes', '?')} bytes) sha256 {_sha(preview_path)}")
        print(f"verified copy: {copy_dest} status {res_copy.get('status')} "
              f"stems {res_copy.get('stems_copied')} destination_verified={res_copy.get('destination_verified')} "
              f"source_preserved={res_copy.get('original_package_preserved')}")
        print(f"copy manifest sha256 {_sha(copy_dest / 'session-manifest.json')} "
              f"(source {_sha(demo_pkg / 'session-manifest.json')})")
        print(f"selection retained: {res_copy.get('selection_retained')}")
        print(f"mix plan exported: {plan_path} ({res['bytes']} bytes) sha256 {res['sha256']}")
        print(f"  reviewed manifest sha256 {res['reviewed_manifest_sha256']}")
        print(f"  tracks {res['tracks']}, changed {res['changed_tracks']}, "
              f"unsaved_editable_draft={res['unsaved_editable_draft']}")
        _print_draft_rows(mix)
    return 0


def _parse_set(spec: str):
    """Parse name:field=value into (name, field, value). Fields: gain_db, pan
    (finite numbers), mute, solo (true/false)."""
    if ":" not in spec or "=" not in spec:
        raise ValueError(f"bad --set {spec!r}; expected name:field=value")
    name, rest = spec.split(":", 1)
    field, raw = rest.split("=", 1)
    field = field.strip()
    if field in ("gain_db", "pan"):
        try:
            value = float(raw)
        except ValueError:
            raise ValueError(f"bad numeric value in --set {spec!r}")
    elif field in ("mute", "solo"):
        low = raw.strip().lower()
        if low not in ("true", "false"):
            raise ValueError(f"bad boolean value in --set {spec!r}; use true/false")
        value = low == "true"
    else:
        raise ValueError(f"bad field in --set {spec!r}; use gain_db/pan/mute/solo")
    return name, field, value


def _apply_sets(mix, specs):
    for spec in specs:
        name, field, value = _parse_set(spec)
        fn = {"gain_db": mix.set_gain, "pan": mix.set_pan,
              "mute": mix.set_mute, "solo": mix.set_solo}[field]
        res = fn(name, value)
        if not res.get("ok"):
            print(f"edit refused ({spec}): {res.get('error')}", file=sys.stderr)
            return False
        print(f"draft edit: {name} {field} = {value}")
    return True


def main(argv) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "verify":
        return cmd_verify()
    if cmd == "preview":
        if len(argv) < 2:
            print("usage: py LAUNCH.py preview <package_dir> [--out PATH]", file=sys.stderr)
            return 2
        import inspector_model as im
        model = im.InspectorModel()
        res = model.select_package(argv[1])
        if not res.get("ok"):
            print("preview refused:", res.get("error"), file=sys.stderr)
            return 2
        _print_session(model)
        if "--out" in argv:
            i = argv.index("--out")
            if i + 1 >= len(argv):
                print("error: --out requires a path", file=sys.stderr)
                return 2
            out = argv[i + 1]
            res = model.export_preview(out)
            if not res.get("ok"):
                print("export refused:", res.get("error"), file=sys.stderr)
                return 2
            print(f"preview exported: {res['path']} ({res['bytes']} bytes) sha256 {_sha(Path(res['path']))}")
        return 0
    if cmd == "copy":
        if len(argv) < 3:
            print("usage: py LAUNCH.py copy <package_dir> <new_dest_dir>", file=sys.stderr)
            return 2
        import copy_model as cm
        model = cm.CopyModel()
        res = model.select_package(argv[1])
        if not res.get("ok"):
            print("copy refused:", res.get("error"), file=sys.stderr)
            return 2
        _print_session(model)
        res = model.create_verified_copy(argv[2])
        if not res.get("ok"):
            print("copy refused/failed:", res.get("error"), file=sys.stderr)
            return 2
        print(f"VERIFIED COPY CREATED: {res['destination']} status {res['status']} "
              f"stems {res['stems_copied']} destination_verified={res['destination_verified']} "
              f"source_preserved={res['original_package_preserved']} "
              f"snapshot_matches_expected={res['snapshot_matches_expected']}")
        print(f"selection retained: {res['selection_retained']}")
        return 0
    if cmd == "mixplan":
        if len(argv) < 2:
            print("usage: py LAUNCH.py mixplan show <package_dir> | "
                  "mixplan export <package_dir> <out.json> [--set name:field=value ...] | "
                  "mixplan demo [outdir]", file=sys.stderr)
            return 2
        sub = argv[1]
        import mix_plan as mp
        if sub == "show":
            if len(argv) < 3:
                print("usage: py LAUNCH.py mixplan show <package_dir>", file=sys.stderr)
                return 2
            mix = mp.MixPlanModel()
            res = mix.select_package(argv[2])
            if not res.get("ok"):
                print("mixplan refused:", res.get("error"), file=sys.stderr)
                return 2
            _print_session(mix)
            print("verified ORIGINAL values vs current editable draft:")
            _print_draft_rows(mix)
            return 0
        if sub == "export":
            if len(argv) < 4:
                print("usage: py LAUNCH.py mixplan export <package_dir> <out.json> "
                      "[--set name:field=value ...]", file=sys.stderr)
                return 2
            pkg, out = argv[2], argv[3]
            specs = []
            rest = argv[4:]
            i = 0
            while i < len(rest):
                if rest[i] == "--set":
                    if i + 1 >= len(rest):
                        print("error: --set requires name:field=value", file=sys.stderr)
                        return 2
                    specs.append(rest[i + 1])
                    i += 2
                else:
                    print(f"error: unexpected argument {rest[i]!r}", file=sys.stderr)
                    return 2
            mix = mp.MixPlanModel()
            res = mix.select_package(pkg)
            if not res.get("ok"):
                print("mixplan refused:", res.get("error"), file=sys.stderr)
                return 2
            _print_session(mix)
            if specs and not _apply_sets(mix, specs):
                return 2
            print("draft before export (original vs unsaved draft):")
            _print_draft_rows(mix)
            res = mix.export_plan(out)
            if not res.get("ok"):
                print("mix plan export refused/failed:", res.get("error"), file=sys.stderr)
                return 2
            print(f"MIX PLAN EXPORTED: {res['path']} ({res['bytes']} bytes) sha256 {res['sha256']}")
            print(f"  reviewed manifest sha256 {res['reviewed_manifest_sha256']}")
            print(f"  tracks {res['tracks']}, changed {res['changed_tracks']}, "
                  f"unsaved_editable_draft={res['unsaved_editable_draft']}")
            print("  metadata plan only - no audio was rendered or modified")
            return 0
        if sub == "demo":
            demo_pkg = BUNDLE / "demo" / "demo-package"
            out = Path(argv[2]) if len(argv) >= 3 else BUNDLE / "out" / "mixplan-demo-run"
            if out.exists():
                print(f"refusing existing output dir: {out}", file=sys.stderr)
                return 2
            out.mkdir(parents=True)
            mix = mp.MixPlanModel()
            res = mix.select_package(demo_pkg)
            if not res.get("ok"):
                print("demo select failed:", res.get("error"), file=sys.stderr)
                return 2
            _print_session(mix)
            first = mix.draft_rows()[0]["name"]
            second = mix.draft_rows()[1]["name"] if len(mix.draft_rows()) > 1 else None
            if not _apply_sets(mix, [f"{first}:gain_db=-6.0", f"{first}:pan=0.5"]
                               + ([f"{second}:mute=true"] if second else [])):
                return 2
            print("draft before export (original vs unsaved draft):")
            _print_draft_rows(mix)
            plan_path = out / "mix-plan.json"
            res = mix.export_plan(plan_path)
            if not res.get("ok"):
                print("demo mix plan export failed:", res.get("error"), file=sys.stderr)
                return 2
            print(f"MIX PLAN EXPORTED: {res['path']} ({res['bytes']} bytes) sha256 {res['sha256']}")
            print(f"  reviewed manifest sha256 {res['reviewed_manifest_sha256']}")
            print(f"  tracks {res['tracks']}, changed {res['changed_tracks']}, "
                  f"unsaved_editable_draft={res['unsaved_editable_draft']}")
            return 0
        print(f"unknown mixplan subcommand: {sub}", file=sys.stderr)
        return 2
    if cmd == "demo":
        demo_pkg = BUNDLE / "demo" / "demo-package"
        if len(argv) >= 2:
            out = Path(argv[1])
        else:
            out = BUNDLE / "out" / "demo-run"
        if out.exists():
            print(f"refusing existing output dir: {out}", file=sys.stderr)
            return 2
        out.mkdir(parents=True)
        return _run_demo(demo_pkg, out)
    if cmd == "ui":
        import session_copy_ui as sui
        import copy_model as cm
        root = __import__("tkinter").Tk()
        model = cm.CopyModel()
        sui.CopyInspectorUI(root, model)
        root.mainloop()
        return 0
    if cmd == "mixui":
        import session_copy_ui as sui
        import copy_model as cm
        import mix_plan_panel as pmp
        import mix_plan_ui as mui
        root = __import__("tkinter").Tk()
        root.title("VCC Studio v1.2 - inspector/copy + Mix plan draft (metadata only)")
        sui.CopyInspectorUI(root, cm.CopyModel())
        mui.MixPlanPanel(root, pmp.MixPlanPanelModel())
        root.mainloop()
        return 0
    if cmd == "mixsmoke":
        if len(argv) < 2:
            print("usage: py LAUNCH.py mixsmoke <package_dir>", file=sys.stderr)
            return 2
        import mix_plan_ui as mui
        return mui.smoke(argv[1])
    if cmd == "sharedui":
        import session_coordinator as sc
        import shared_session_ui as ssui
        root = __import__("tkinter").Tk()
        ssui.SharedSessionWindow(root, sc.SharedSessionCoordinator())
        root.mainloop()
        return 0
    if cmd == "sharedsmoke":
        if len(argv) < 2:
            print("usage: py LAUNCH.py sharedsmoke <package_dir>", file=sys.stderr)
            return 2
        import shared_session_ui as ssui
        return ssui.smoke(argv[1])
    if cmd == "openplan":
        if len(argv) < 3:
            print("usage: py LAUNCH.py openplan <package_dir> <plan.json>", file=sys.stderr)
            return 2
        import session_coordinator as sc
        import open_saved_plan as osp
        coord = sc.SharedSessionCoordinator()
        r = coord.request_select(argv[1], from_pane="openplan CLI")
        if r.get("status") != "selected":
            print("openplan refused:", r.get("error") or r.get("message"), file=sys.stderr)
            return 2
        flow = osp.OpenSavedPlanFlow(coord)
        res = flow.request_open(argv[2])
        if res.get("status") == "prompt":
            print("openplan: draft is dirty; refusing to prompt headless - reset or use the shared window", file=sys.stderr)
            return 2
        if not res.get("ok"):
            print("openplan refused:", res.get("error") or flow.status()["message"], file=sys.stderr)
            return 2
        print("OPENED:", res.get("message"))
        print("manifest_sha256:", res.get("manifest_sha256"))
        print("dirty:", res.get("dirty"), "changed_tracks:", res.get("changed_tracks"))
        return 0
    if cmd == "mixrender":
        if len(argv) < 3:
            print("usage: py LAUNCH.py mixrender <package_dir> <out.wav> [--set name:field=value ...] [--trim dB] --confirm", file=sys.stderr)
            return 2
        if "--confirm" not in argv:
            print("mixrender refused: explicit --confirm required (nothing written); "
                  "choose the destination deliberately or use the shared window", file=sys.stderr)
            return 2
        import session_coordinator as sc
        import mix_render as mr
        coord = sc.SharedSessionCoordinator()
        r = coord.request_select(argv[1], from_pane="mixrender CLI")
        if r.get("status") != "selected":
            print("mixrender refused:", r.get("error") or r.get("message"), file=sys.stderr)
            return 2
        specs = []
        trim_db = None
        rest = argv[3:]
        i = 0
        try:
            while i < len(rest):
                a = rest[i]
                if a == "--set":
                    i += 1
                    while i < len(rest) and rest[i] not in ("--set", "--trim", "--confirm"):
                        specs.append(rest[i])
                        i += 1
                    continue
                if a == "--trim":
                    i += 1
                    if i >= len(rest):
                        raise ValueError("--trim requires a dB value")
                    trim_db = float(rest[i])
                    i += 1
                    continue
                if a == "--confirm":
                    i += 1
                    continue
                raise ValueError(f"unexpected argument {a!r}")
        except ValueError as e:
            print(f"mixrender refused: {e}", file=sys.stderr)
            return 2
        if specs:
            try:
                ok_sets = _apply_sets(coord.mix_pane.model, specs)
            except ValueError as e:
                print(f"mixrender refused: {e}", file=sys.stderr)
                return 2
            if not ok_sets:
                return 2
        flow = mr.MixRenderFlow(coord)
        res = flow.request_render(argv[2], trim_db=trim_db)
        if res.get("status") != "confirm":
            print("mixrender refused:", res.get("error") or flow.status()["message"], file=sys.stderr)
            return 2
        res = flow.resolve_pending("confirm")
        if not res.get("ok"):
            print("mixrender failed/refused:", res.get("error") or flow.status()["message"], file=sys.stderr)
            return 2
        print("RENDERED:", res.get("message"))
        print("output:", res.get("output"))
        print("output_sha256:", res.get("output_sha256"))
        print("frames:", res.get("frames"), "channels:", res.get("channels"),
              "sample_rate:", res.get("sample_rate"))
        print("peak:", res.get("peak"), "peak_dbfs:", res.get("peak_dbfs"))
        print("stems_mixed:", res.get("stems_mixed"), "solo_active:", res.get("solo_active"),
              "trim_db:", res.get("trim_db"))
        print("source_preserved:", res.get("source_preserved"),
              "staging_removed:", res.get("staging_removed"))
        return 0
    if cmd == "revcopy":
        if len(argv) < 3:
            print("usage: py LAUNCH.py revcopy <package_dir> <new_dest_dir> [--set name:field=value ...] --confirm", file=sys.stderr)
            return 2
        if "--confirm" not in argv:
            print("revcopy refused: explicit --confirm required (nothing written); "
                  "choose the destination deliberately or use the shared window", file=sys.stderr)
            return 2
        import session_coordinator as sc
        import create_revised_copy as crc
        coord = sc.SharedSessionCoordinator()
        r = coord.request_select(argv[1], from_pane="revcopy CLI")
        if r.get("status") != "selected":
            print("revcopy refused:", r.get("error") or r.get("message"), file=sys.stderr)
            return 2
        if "--set" in argv:
            i = argv.index("--set")
            specs = [s for s in argv[i + 1:] if s not in ("--set", "--confirm")]
            try:
                ok_sets = _apply_sets(coord.mix_pane.model, specs) if specs else True
            except ValueError as e:
                print(f"revcopy refused: {e}", file=sys.stderr)
                return 2
            if not ok_sets:
                return 2
        flow = crc.CreateRevisedCopyFlow(coord)
        res = flow.request_create(argv[2])
        if res.get("status") != "confirm":
            print("revcopy refused:", res.get("error") or flow.status()["message"], file=sys.stderr)
            return 2
        res = flow.resolve_pending("confirm")
        if not res.get("ok"):
            print("revcopy failed/refused:", res.get("error") or flow.status()["message"], file=sys.stderr)
            return 2
        print("CREATED:", res.get("message"))
        print("destination:", res.get("destination"))
        print("output_manifest_sha256:", res.get("output_manifest_sha256"))
        print("source_manifest_sha256:", res.get("source_manifest_sha256"))
        print("changed_tracks:", res.get("changed_tracks"), "stems:", res.get("stems"))
        print("audio_byte_identical:", res.get("audio_byte_identical"),
              "source_preserved:", res.get("source_preserved"),
              "staging_removed:", res.get("staging_removed"))
        return 0
    if cmd == "smoke":
        if len(argv) < 2:
            print("usage: py LAUNCH.py smoke <package_dir>", file=sys.stderr)
            return 2
        import session_copy_ui as sui
        return sui.smoke(argv[1])
    print(f"unknown command: {cmd}", file=sys.stderr)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
