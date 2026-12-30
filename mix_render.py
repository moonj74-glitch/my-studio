"""VCC-STUDIO-17 offline synthetic mix render proof (v0.1.0, candidate bundle
v1.6.0): pure-logic module, NO tkinter, fully headless-testable.

Bounded audio-engine proof with SYNTHETIC material only (impulses, tones,
silence) - no real recordings, no playable protected music, no listening
claim. Built on top of the UNCHANGED v1.3 session_coordinator, the UNCHANGED
v1.5 create_revised_copy flow discipline, and the verified imported engines
(session_manifest v1.2.0, session_manifest_v2 identity-bound restore).

What it does (per job):
- Works only when a shared reviewed session is open and both panes are
  consistent, and only on THAT session. The source is re-validated read-only
  at request time and again at confirm time (deliberate revalidation);
  stale/invalid sources are refused. The current mix draft must match the
  reviewed tracks exactly (name/path/start frame).
- Acquires a disposable coherent reviewed snapshot with the identity-bound
  verified restore (session_manifest_v2.restore_package with
  expected_manifest_sha256 = the reviewed manifest sha) into a separate
  staging folder, and renders FROM THAT SNAPSHOT. The selected source
  package is never written; its tree hash is snapshotted before and
  re-checked after; the staging tree is removed only after its identity is
  verified (cleanup touches only files verifiably created by this attempt).
- Reads stem WAVs with the Python stdlib wave module plus the verified
  manifest RIFF parser (sm.wav_info) only (no dependency install, no
  external tool). Supported: integer PCM (format tag 1), 1 or 2 channels,
  sample widths 1/2/3/4 bytes; and IEEE float32 (format tag 3, 32-bit -
  the format of the bundled synthetic demo stems, which the existing
  verified reader parses), with every sample checked finite. Anything
  else - float64, other format tags (incl. extensible), more than 2
  channels, compressed formats, non-finite float samples, sample-rate
  mismatch with the reviewed manifest, frame-count mismatch, or a stem
  whose sha256 no longer matches the manifest - is REFUSED with a clear
  message. Each stem's file sha256 is verified against the manifest at
  the render boundary, and the format tag is checked EXPLICITLY (never
  assumed from the stdlib wave module's behavior).
- Mixes at the reviewed session sample rate with frame-accurate placement
  (stem frame i lands at bus frame start_frame + i) and EXACT duration
  (output frames = manifest duration_frames).
- Applies the current draft's metadata per stem: gain_db (amplitude factor
  10^(gain_db/20)), pan, mute, solo, plus an optional EXPLICIT user-selected
  common gain trim (dB, applied equally to every stem).

Documented ordinary conventions (no DSP effect code copied or recreated):
- Pan law: constant-power. theta = (pan + 1) * pi/4; left coefficient =
  cos(theta), right coefficient = sin(theta). pan=-1 -> (1, 0) hard left;
  pan=0 -> (sqrt(2)/2, sqrt(2)/2) center; pan=+1 -> (0, 1) hard right.
- Mono stem: its single channel feeds BOTH bus channels through the pan
  coefficients (center = equal power in both channels).
- Stereo stem: left channel feeds the left bus through the left coefficient,
  right channel feeds the right bus through the right coefficient
  (constant-power balance; center preserves the stereo image at equal power).
- mute: the stem contributes nothing. solo: when at least one stem is soloed,
  ONLY soloed stems contribute (ordinary solo semantics); muted stems never
  contribute.
- Output format: 16-bit PCM stereo at the session sample rate, exactly
  duration_frames frames.

Clipping discipline (never silent):
- The mix is computed in float64. The peak absolute sample is measured. If
  the peak exceeds 16-bit full scale (32767/32768), the render is REFUSED
  with the measured peak and useful level feedback - unless the user
  explicitly chose a common gain trim, in which case the trim is applied and
  the check runs again. Samples are NEVER silently clipped, limited or
  normalized; the pre-write peak check makes the written file deterministic.
- All bus samples are checked finite before write.

Write discipline:
- Explicit user-chosen NEW .wav destination OUTSIDE the selected package
  (resolved-path check), parent folder must exist, existing paths refused,
  exclusive creation only ('xb' via the verified _exclusive_write
  convention). NOTHING is written until an explicit Confirm, which
  re-validates everything at decision time; Cancel writes nothing.
- After writing, the output is re-opened and verified (channels, sample
  width, rate, exact frame count) and the peak is re-measured from the
  WRITTEN file; the output sha256 is reported. Any failure is reported
  truthfully and cleans up only files verifiably created by this attempt.

Limits (honest): this is a bounded offline proof on synthetic material. No
EQ, compressor, mastering, generation, pitch shift, real-time playback, no
radio-ready / true-peak / LUFS / listening claim, no DAW/host session, no
network, no screen control. CLI entry (LAUNCH.py mixrender); no GUI button
in this candidate (optional per job; CLI + pure-logic model first).
v1.8.0 bundle note (VCC-STUDIO-19): the confirm-time revalidation is split
out as capture_confirmed_snapshot() (TK MAIN THREAD ONLY - it reads
coordinator/pane state) and the render itself as execute_captured_snapshot()
(worker-safe: uses ONLY the captured confirmed snapshot, no coordinator,
pane or Tk access from the worker thread). resolve_pending("confirm") keeps
its exact v1.7 behavior by composing capture + execute + the main-thread
post-render selection check (_coord_selection_check). The GUI
(shared_session_ui v1.8) captures on Confirm, renders in a worker thread,
and re-checks the shared selection on the main thread before
publish-by-rename. DSP, frame counts, gain/trim handling and the
no-implicit-normalization discipline are UNCHANGED from v1.7.0.
"""
import hashlib
import io
import json
import math
import shutil
import struct
import sys
import wave
from pathlib import Path

sys.dont_write_bytecode = True  # read-only imports: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
for _sub in ("vcc-studio-10-v2", "vcc-studio-09-v2", "vcc-studio-08-v2", "vcc-studio-07-v2"):
    _p = str(HERE / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
try:
    import mix_plan as mp
    import session_manifest_v2 as smv
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified engines from {HERE}: {e}")

sp = mp.sp           # the verified session_preview module (read-only)
sm = mp.sm           # the verified session_manifest module (read-only)

FLOW_VERSION = "0.2.0"  # v1.8.0 bundle: capture/execute split for worker-thread GUI renders
CONFIRM = "confirm"
CANCEL = "cancel"
STAGING_SUFFIX = ".vcc17-staging"
EDITABLE_FIELDS = ("gain_db", "pan", "mute", "solo")
OUTPUT_SAMPWIDTH = 2          # 16-bit PCM output
OUTPUT_CHANNELS = 2           # stereo bus
FULL_SCALE = 32767.0 / 32768.0  # 16-bit full scale (positive peak)
SUPPORTED_SAMPWIDTHS = (1, 2, 3, 4)


class RenderError(Exception):
    """Fail-closed render error with a useful message."""


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    root = Path(root)
    return {p.relative_to(root).as_posix(): _sha(p)
            for p in sorted(root.rglob("*")) if p.is_file()}


def _key(name):
    return name.casefold() if isinstance(name, str) else name


def pan_coefficients(pan):
    """Documented constant-power pan law. Returns (left, right)."""
    theta = (pan + 1.0) * math.pi / 4.0
    return math.cos(theta), math.sin(theta)


def _decode_pcm(raw: bytes, sampwidth: int, channels: int, format_tag: int = 1):
    """Decode frames to per-channel float lists. Integer PCM (tag 1):
    8-bit unsigned (offset 128), 16/24/32-bit signed little-endian, scaled
    to [-1, 1]. IEEE float32 (tag 3): struct-unpacked, every sample checked
    finite (non-finite refused)."""
    if format_tag == 3:
        n = len(raw) // 4
        vals = struct.unpack(f"<{n}f", raw[: n * 4])
        for v in vals:
            if not math.isfinite(v):
                raise RenderError("non-finite float sample in stem; render refused")
        chans = [[] for _ in range(channels)]
        for i, v in enumerate(vals):
            chans[i % channels].append(v)
        return chans
    n_frames = len(raw) // (sampwidth * channels)
    chans = [[] for _ in range(channels)]
    if sampwidth == 1:
        for i in range(n_frames):
            base = i * channels
            for c in range(channels):
                chans[c].append((raw[base + c] - 128) / 128.0)
    elif sampwidth == 2:
        for i in range(n_frames):
            base = i * 2 * channels
            for c in range(channels):
                off = base + c * 2
                v = int.from_bytes(raw[off:off + 2], "little", signed=True)
                chans[c].append(v / 32768.0)
    elif sampwidth == 3:
        for i in range(n_frames):
            base = i * 3 * channels
            for c in range(channels):
                off = base + c * 3
                b = raw[off:off + 3]
                v = int.from_bytes(b + (b"\xff" if b[2] & 0x80 else b"\x00"), "little", signed=True)
                chans[c].append(v / 8388608.0)
    else:  # sampwidth == 4
        for i in range(n_frames):
            base = i * 4 * channels
            for c in range(channels):
                off = base + c * 4
                v = int.from_bytes(raw[off:off + 4], "little", signed=True)
                chans[c].append(v / 2147483648.0)
    return chans


def read_stem_wav(path: Path, expect_rate: int, expect_frames: int, expect_sha: str):
    """Read and validate one stem WAV. Format validation reuses the verified
    manifest RIFF parser (sm.wav_info): integer PCM (tag 1, 8/16/24/32-bit)
    and IEEE float32 (tag 3, 32-bit) are supported; every other tag
    (float64, extensible, ...) is REFUSED clearly. The tag is checked
    EXPLICITLY - newer stdlib wave versions open float files, so support
    must never be assumed from wave.open succeeding."""
    if _sha(path) != expect_sha:
        raise RenderError(f"stem {path.name}: sha256 does not match the reviewed manifest "
                          f"(source changed at the render boundary); render refused")
    try:
        info = sm.wav_info(path)
    except sm.ManifestError as e:
        raise RenderError(f"stem {path.name}: {e}; render refused")
    tag = info["format_tag"]
    channels = info["channels"]
    bits = info["bits_per_sample"]
    if channels not in (1, 2):
        raise RenderError(f"stem {path.name}: {channels} channels not supported "
                          f"(mono/stereo only); render refused")
    if tag == 1:
        if bits % 8 != 0 or bits // 8 not in SUPPORTED_SAMPWIDTHS:
            raise RenderError(f"stem {path.name}: sample width {bits} bits not supported; "
                              f"render refused")
        sampwidth = bits // 8
    elif tag == 3:
        if bits != 32:
            raise RenderError(f"stem {path.name}: float WAV with {bits} bits not supported "
                              f"(only 32-bit float); render refused")
        sampwidth = 4
    else:
        raise RenderError(f"stem {path.name}: unsupported WAV format tag {tag} (only "
                          f"integer PCM tag 1 and float32 tag 3 are supported); render "
                          f"refused")
    if info["sample_rate"] != expect_rate:
        raise RenderError(f"stem {path.name}: sample rate {info['sample_rate']} does not "
                          f"match the reviewed session rate {expect_rate}; render refused")
    if info["frames"] != expect_frames:
        raise RenderError(f"stem {path.name}: frame count {info['frames']} does not match "
                          f"the reviewed manifest ({expect_frames}); render refused")
    try:
        w = wave.open(str(path), "rb")
    except wave.Error as e:
        raise RenderError(f"stem {path.name}: unsupported WAV format ({e}); "
                          f"render refused")
    except OSError as e:
        raise RenderError(f"stem {path.name}: unreadable ({e}); render refused")
    try:
        if (w.getnchannels() != channels or w.getsampwidth() != sampwidth
                or w.getframerate() != expect_rate or w.getnframes() != expect_frames
                or w.getcomptype() != "NONE"):
            raise RenderError(f"stem {path.name}: stdlib wave parameters disagree with "
                              f"the verified RIFF parse; render refused")
        raw = w.readframes(expect_frames)
    finally:
        w.close()
    if len(raw) != expect_frames * sampwidth * channels:
        raise RenderError(f"stem {path.name}: truncated data chunk; render refused")
    return _decode_pcm(raw, sampwidth, channels, format_tag=tag)


def _encode_output_wav(left, right, rate: int) -> bytes:
    """Encode the stereo float bus to 16-bit PCM WAV bytes (stdlib wave)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(OUTPUT_CHANNELS)
        w.setsampwidth(OUTPUT_SAMPWIDTH)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(len(left)):
            for x in (left[i], right[i]):
                v = int(round(x * 32767.0))
                if v > 32767 or v < -32768:
                    # defense in depth behind the pre-write peak check: never
                    # silently clip - fail truthfully instead
                    raise RenderError(f"sample {x!r} exceeds 16-bit range at encode time; "
                                      f"render refused (nothing silently clipped)")
                frames += v.to_bytes(2, "little", signed=True)
        w.writeframes(bytes(frames))
    return buf.getvalue()


class MixRenderFlow:
    """Pure-logic offline synthetic mix render flow over a
    SharedSessionCoordinator."""

    def __init__(self, coord):
        self.coord = coord
        self._pending = None   # {"out", "trim_db", "source_package", "reviewed_manifest_sha256"}
        self._status_message = ""
        self._status_ok = None

    def status(self):
        return {"message": self._status_message, "ok": self._status_ok}

    def pending_info(self):
        return dict(self._pending) if self._pending is not None else None

    def _set_status(self, message, ok):
        self._status_message = message
        self._status_ok = ok

    # ----- pre-validation (read-only; request AND confirm time) --------------
    def _guard(self):
        ident = self.coord.identity()
        if ident is None or not self.coord.panes_consistent():
            self._set_status("mix render refused: no shared reviewed session open (or panes "
                             "inconsistent); open a session in the shared window first", False)
            return None
        return ident

    def _precheck(self, out_path, trim_db, ident):
        """Full read-only pre-validation. Returns (fresh_summary, draft_map)
        or (None, None) with status set. NO writes anywhere."""
        out = Path(out_path)
        pkg = Path(ident["package"])
        if out.suffix.lower() != ".wav":
            self._set_status(f"mix render refused: destination must be a .wav path: {out}",
                             False)
            return None, None
        if out.exists():
            self._set_status(f"mix render refused: destination already exists (contents "
                             f"preserved, nothing written): {out}", False)
            return None, None
        if not out.parent.is_dir():
            self._set_status(f"mix render refused: destination parent folder does not exist "
                             f"(nothing written): {out.parent}", False)
            return None, None
        try:
            pkg_resolved = pkg.resolve()
            out_resolved = out.resolve()
        except OSError as e:
            self._set_status(f"mix render refused: cannot resolve paths: {e}", False)
            return None, None
        if out_resolved == pkg_resolved or pkg_resolved in out_resolved.parents:
            self._set_status("mix render refused: destination is inside the selected source "
                             "package (source is read-only; nothing written): " + str(out),
                             False)
            return None, None
        if trim_db is not None:
            if isinstance(trim_db, bool) or not isinstance(trim_db, (int, float)) \
                    or not math.isfinite(trim_db):
                self._set_status(f"mix render refused: trim must be a finite number of dB, "
                                 f"got {trim_db!r}", False)
                return None, None
        try:
            fresh = sp.load_validated_summary(pkg)
        except (sm.ManifestError, OSError) as e:
            self._set_status("mix render refused: source no longer validates since review; "
                             "nothing written - select/review the package again: " + str(e),
                             False)
            return None, None
        if fresh["manifest_sha256"] != ident["manifest_sha256"]:
            self._set_status("mix render refused: source metadata changed since review (stale "
                             "source); nothing written - select/review the package again",
                             False)
            return None, None
        rows = self.coord.mix_pane.rows()
        stems = fresh["stems"]
        if len(rows) != len(stems):
            self._set_status("mix render refused: the mix draft does not match the reviewed "
                             "session's tracks (draft identity mismatch); nothing written - "
                             "re-select/review the session", False)
            return None, None
        draft_map = {}
        for r, s in zip(rows, stems):
            if (_key(r["name"]) != _key(s["name"]) or r["path"] != s["path"]
                    or r["start_frame"] != s["start_frame"]):
                self._set_status("mix render refused: the mix draft rows do not match the "
                                 "reviewed session's tracks (name/path/start frame mismatch); "
                                 "nothing written - re-select/review the session", False)
                return None, None
            draft_map[_key(s["name"])] = {f: r["draft"][f] for f in EDITABLE_FIELDS}
        return fresh, draft_map

    # ----- request / confirm-cancel ------------------------------------------
    def request_render(self, out_path, trim_db=None):
        """User asks to render the current draft mix to a NEW .wav at
        out_path. Only pre-validates (read-only) and asks for explicit
        confirmation; NOTHING is written here."""
        ident = self._guard()
        if ident is None:
            return {"ok": False, "error": self._status_message}
        if self._pending is not None:
            msg = "a mix render is already awaiting confirm/cancel; resolve it first"
            self._set_status(msg, False)
            return {"ok": False, "status": "busy", "error": msg}
        fresh, draft_map = self._precheck(out_path, trim_db, ident)
        if fresh is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        self._pending = {"out": str(out_path), "trim_db": trim_db,
                         "source_package": ident["package"],
                         "reviewed_manifest_sha256": ident["manifest_sha256"]}
        changed = sum(1 for r in self.coord.mix_pane.rows() if r["changed"])
        trim_text = ("none" if trim_db is None else f"{trim_db} dB common trim (explicit)")
        msg = (f"confirm offline synthetic mix render: NEW destination {out_path} | source "
               f"(read-only) {ident['package']} (manifest {ident['manifest_sha256'][:12]}...) | "
               f"mix metadata from the current draft ({changed} changed track(s)) | "
               f"trim: {trim_text} | output 16-bit PCM stereo at {fresh['sample_rate']} Hz, "
               f"exactly {fresh['duration_frames']} frames | constant-power pan | if the mix "
               f"would clip it is REFUSED with level feedback (never silently clipped) | "
               f"synthetic proof only - no listening/radio-ready/LUFS claim. Choose Confirm "
               f"or Cancel - nothing is written until Confirm.")
        self._set_status(msg, None)
        return {"ok": False, "status": "confirm", "pending": dict(self._pending),
                "message": msg, "changed_tracks": changed}

    def resolve_pending(self, choice):
        """Explicit resolution. 'cancel' writes nothing. 'confirm' re-validates
        EVERYTHING at decision time (deliberate revalidation) and only then
        executes."""
        if self._pending is None:
            return {"ok": False, "status": "no-pending",
                    "error": "no mix render is awaiting a decision"}
        pend = self._pending
        if choice == CANCEL:
            self._pending = None
            msg = "mix render cancelled; nothing was written, selection and draft unchanged"
            self._set_status(msg, True)
            return {"ok": True, "status": "aborted", "choice": choice, "message": msg}
        if choice != CONFIRM:
            return {"ok": False, "status": "error",
                    "error": f"unknown choice {choice!r}; use confirm/cancel"}
        cap = self.capture_confirmed_snapshot()
        if not cap.get("ok"):
            return cap
        snap = cap["snapshot"]
        return self._execute(Path(snap["out"]), snap["trim_db"], snap["ident"],
                             snap["fresh"], snap["draft_map"],
                             selection_check=self._coord_selection_check)

    # ----- v1.8 capture / execute split (worker-thread GUI renders) ----------
    def _coord_selection_check(self, reviewed_sha):
        """Main-thread post-render selection check - the exact v1.7 step-8
        reads, returned as None (untouched) or "changed". Used by
        resolve_pending so its behavior keeps the v1.7 semantics."""
        ident = self.coord.identity()
        if (ident is None or ident["manifest_sha256"] != reviewed_sha
                or not self.coord.panes_consistent()):
            return "changed"
        return None

    def capture_confirmed_snapshot(self):
        """v1.8: the confirm-time revalidation, split out of resolve_pending so
        a GUI can capture the confirmed snapshot ON THE TK MAIN THREAD (this
        method reads coordinator/pane state - never call it from a worker)
        and then render in a worker that uses ONLY this snapshot. Refusal
        dicts are identical to the v1.7 confirm branch."""
        if self._pending is None:
            return {"ok": False, "status": "no-pending",
                    "error": "no mix render is awaiting a decision"}
        pend = self._pending
        self._pending = None
        ident = self._guard()
        if ident is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        if (ident["package"] != pend["source_package"]
                or ident["manifest_sha256"] != pend["reviewed_manifest_sha256"]):
            self._set_status("mix render refused: the shared reviewed session changed while "
                             "the confirmation was pending; nothing written - start again "
                             "deliberately", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        fresh, draft_map = self._precheck(pend["out"], pend["trim_db"], ident)
        if fresh is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        return {"ok": True, "status": "captured",
                "snapshot": {"out": pend["out"], "trim_db": pend["trim_db"],
                             "ident": dict(ident), "fresh": fresh,
                             "draft_map": {k: dict(v) for k, v in draft_map.items()}}}

    def execute_captured_snapshot(self, snap):
        """v1.8 worker-thread entry point: renders using ONLY the captured
        confirmed snapshot - NO coordinator/pane/Tk access from this thread.
        The flow step-8 selection check is delegated to the caller (the GUI
        main thread re-checks the shared selection before publishing);
        selection_retained reports the package captured at confirm time."""
        return self._execute(Path(snap["out"]), snap["trim_db"], snap["ident"],
                             snap["fresh"], snap["draft_map"],
                             selection_check=None,
                             selection_retained=snap["ident"]["package"])

    # ----- execution (the only writing path) ----------------------------------
    def _execute(self, out, trim_db, ident, fresh, draft_map,
                 selection_check=None, selection_retained=None):
        pkg = Path(ident["package"])
        reviewed_sha = ident["manifest_sha256"]
        staging = out.parent / (out.name + STAGING_SUFFIX)
        if staging.exists():
            self._set_status(f"mix render refused: staging path already exists (nothing "
                             f"written): {staging}", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        source_before = _tree(pkg)
        if _sha(pkg / sm.MANIFEST_NAME) != reviewed_sha:
            self._set_status("mix render refused: source manifest identity changed before the "
                             "copy boundary; nothing written", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        src_manifest = json.loads((pkg / sm.MANIFEST_NAME).read_text(encoding="utf-8"))
        stems = src_manifest["stems"]
        rate = src_manifest["sample_rate"]
        duration = src_manifest["duration_frames"]
        staging_created = False
        out_created = False
        created = []
        try:
            # 1. identity-bound disposable coherent reviewed snapshot
            smv.restore_package(pkg, staging, expected_manifest_sha256=reviewed_sha)
            staging_created = True
            # 2. render FROM THE SNAPSHOT (source package never read for audio)
            any_solo = any(draft_map[_key(s["name"])]["solo"] for s in stems)
            left = [0.0] * duration
            right = [0.0] * duration
            mixed = 0
            for s in stems:
                d = draft_map[_key(s["name"])]
                if d["mute"]:
                    continue
                if any_solo and not d["solo"]:
                    continue
                chans = read_stem_wav(staging / s["path"], rate, s["frames"], s["sha256"])
                gain_db = d["gain_db"] + (trim_db if trim_db is not None else 0.0)
                g = 10.0 ** (gain_db / 20.0)
                gl, gr = pan_coefficients(d["pan"])
                start = s["start_frame"]
                if len(chans) == 1:
                    mono = chans[0]
                    for i, x in enumerate(mono):
                        v = x * g
                        left[start + i] += v * gl
                        right[start + i] += v * gr
                else:
                    sl, sr = chans
                    for i in range(len(sl)):
                        left[start + i] += sl[i] * g * gl
                        right[start + i] += sr[i] * g * gr
                mixed += 1
            # 3. finite + peak measurement; clip refusal (never silent)
            peak = 0.0
            for bus in (left, right):
                for x in bus:
                    if not math.isfinite(x):
                        raise RenderError("non-finite sample produced by the mix; render "
                                          "refused (no file written)")
                    ax = abs(x)
                    if ax > peak:
                        peak = ax
            if peak > FULL_SCALE:
                raise RenderError(
                    f"mix would clip: measured peak {peak:.6f} exceeds 16-bit full scale "
                    f"({FULL_SCALE:.6f}); no file written and nothing was clipped or "
                    f"normalized - choose an explicit common gain trim (e.g. --trim -6) or "
                    f"lower the draft gains and render again")
            # 4. write: explicit NEW destination, exclusive creation only
            data = _encode_output_wav(left, right, rate)
            sm._exclusive_write(out, data, created)
            out_created = True
            # 5. verify the WRITTEN file: format, exact frames, re-measured peak
            with wave.open(str(out), "rb") as w:
                v_channels = w.getnchannels()
                v_width = w.getsampwidth()
                v_rate = w.getframerate()
                v_frames = w.getnframes()
                raw = w.readframes(v_frames)
            problems = []
            if v_channels != OUTPUT_CHANNELS:
                problems.append(f"output channels {v_channels} != {OUTPUT_CHANNELS}")
            if v_width != OUTPUT_SAMPWIDTH:
                problems.append(f"output sample width {v_width} != {OUTPUT_SAMPWIDTH}")
            if v_rate != rate:
                problems.append(f"output rate {v_rate} != session rate {rate}")
            if v_frames != duration:
                problems.append(f"output frames {v_frames} != exact duration {duration}")
            written_peak = 0.0
            for i in range(0, len(raw), 2):
                v = int.from_bytes(raw[i:i + 2], "little", signed=True)
                ax = abs(v) / 32768.0
                if ax > written_peak:
                    written_peak = ax
            if written_peak > FULL_SCALE:
                problems.append(f"written peak {written_peak:.6f} exceeds full scale")
            # 6. source unchanged re-check at the copy boundary
            if _tree(pkg) != source_before:
                problems.append("source package changed during the render; "
                                "originals-unchanged claim refused")
            elif _sha(pkg / sm.MANIFEST_NAME) != reviewed_sha:
                problems.append("source manifest identity changed during the render")
            if problems:
                raise RenderError("output/source checks failed: " + "; ".join(problems))
            # 7. staging cleanup - only after identity verification
            cleanup_note = self._remove_staging(staging, reviewed_sha, stems)
            if cleanup_note is not None:
                self._set_status("mix render completed at " + str(out) + " and passed all "
                                 "checks, BUT staging cleanup was incomplete: "
                                 + cleanup_note + " - no verified success is claimed", False)
                return {"ok": False, "status": "cleanup-incomplete",
                        "error": self._status_message, "output": str(out),
                        "output_verified": True}
            # 8. selection and draft untouched (main-thread check; in the
            # v1.8 worker path selection_check is None and the GUI main
            # thread performs the equivalent check before publishing)
            if selection_check is not None and selection_check(reviewed_sha) is not None:
                self._set_status("mix render completed but the shared session state changed "
                                 "unexpectedly; re-select deliberately", False)
                return {"ok": False, "status": "failed", "error": self._status_message}
            out_sha = _sha(out)
            peak_dbfs = 20.0 * math.log10(written_peak) if written_peak > 0 else float("-inf")
            msg = (f"offline synthetic mix render created and verified: {out} | 16-bit PCM "
                   f"stereo at {rate} Hz, exactly {duration} frames | {mixed} stem(s) mixed "
                   f"(solo active: {any_solo}) | measured peak {written_peak:.6f} "
                   f"({peak_dbfs:.2f} dBFS, sample peak only - no true-peak/LUFS/listening "
                   f"claim) | source preserved (manifest {reviewed_sha[:12]}...) | staging "
                   f"snapshot removed | original session and draft still selected | "
                   f"synthetic proof only")
            self._set_status(msg, True)
            return {"ok": True, "status": "rendered", "message": msg,
                    "output": str(out), "output_sha256": out_sha,
                    "frames": v_frames, "channels": v_channels, "sample_rate": v_rate,
                    "sampwidth": v_width,
                    "peak": written_peak, "peak_dbfs": peak_dbfs,
                    "stems_mixed": mixed, "solo_active": any_solo,
                    "trim_db": trim_db,
                    "source_manifest_sha256": reviewed_sha,
                    "source_preserved": True, "staging_removed": True,
                    "selection_retained": (selection_retained if selection_retained is not None
                                           else self.coord.identity()["package"])}
        except Exception as e:
            # truthful failure: clean up ONLY what this attempt verifiably created
            notes = []
            if created:
                failures = sm._cleanup_created([p for p in created if p.is_file()])
                note = sm._cleanup_note(failures)
                if failures:
                    notes.append("output cleanup: " + note)
            if staging_created or staging.exists():
                note = self._remove_staging(staging, reviewed_sha, stems)
                if note:
                    notes.append("staging cleanup: " + note)
            detail = str(e)
            if notes:
                detail += " | " + " | ".join(notes)
            elif not out_created and not staging_created and not out.exists() \
                    and not staging.exists():
                detail += " | no files were created by this attempt (refused before any write)"
            else:
                detail += " | cleanup complete: only files created by this attempt were removed"
            self._set_status("mix render failed (truthful failure, no success claimed): "
                             + detail, False)
            return {"ok": False, "status": "failed", "error": self._status_message}

    # ----- safe staging removal (identity-verified, own files only) -----------
    def _remove_staging(self, staging, reviewed_sha, stems):
        try:
            if not staging.is_dir():
                return None
            if _sha(staging / sm.MANIFEST_NAME) != reviewed_sha:
                return (f"staging manifest identity does not match this attempt's snapshot; "
                        f"left in place: {staging}")
            expected = {sm.MANIFEST_NAME} | {s["path"] for s in stems}
            if set(_tree(staging)) != expected:
                return (f"staging tree does not match this attempt's snapshot file set; "
                        f"left in place: {staging}")
            for s in stems:
                if _sha(staging / s["path"]) != s["sha256"]:
                    return (f"staging stem {s['path']} does not match the snapshot; left in "
                            f"place: {staging}")
            shutil.rmtree(staging)
            if staging.exists():
                return f"staging removal incomplete; left in place: {staging}"
            return None
        except OSError as e:
            return f"staging removal failed ({e}); left in place: {staging}"
