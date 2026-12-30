"""VCC-STUDIO-16 create-revised-session-copy flow (v0.1.0, candidate bundle
v1.5.0): pure-logic module, NO tkinter, fully headless-testable.

Adds the explicit "Create revised session copy" behavior on top of the
UNCHANGED v1.3 session_coordinator.SharedSessionCoordinator, the UNCHANGED
v1.4 open_saved_plan flow, and the verified imported engines
(session_manifest v1.2.0 build/verify, session_manifest_v2 identity-bound
restore). Nothing is duplicated; every engine is imported read-only
(sys.dont_write_bytecode set).

Behavior (per job):
1. Works only when a shared reviewed session is open and both panes are
   consistent, and only on THAT session: the coordinator's shared identity
   package is passed explicitly to the engines; no path recorded anywhere
   else is ever followed.
2. The CURRENT mix-plan draft (the live mix pane's editable draft values,
   which already passed through the existing model's range-validated
   setters) supplies the gain/pan/mute/solo metadata for the new package.
   The draft is bound to the exact reviewed source: the flow re-validates
   the source read-only at request time and again at confirm time
   (deliberate revalidation), refuses a stale or invalid source, and
   fail-closed refuses if the draft rows do not exactly match the reviewed
   session's tracks (names, paths, start frames).
3. Explicit confirm/cancel: request_create() only pre-validates and asks;
   NOTHING is written until resolve_pending("confirm"), which re-validates
   everything at decision time. resolve_pending("cancel") writes nothing.
4. Execution reuses the existing verified engines exactly as the job
   specifies: the identity-bound restore_package (session_manifest_v2,
   expected_manifest_sha256 = the reviewed manifest sha) makes a separate
   DISPOSABLE STAGING copy (a coherent byte-identical snapshot); then the
   existing verified build_package runs ON THAT STAGING COPY to produce the
   NEW output package at the explicitly chosen destination, carrying the
   draft mix metadata while the audio stems and their timing stay
   byte-identical. The source is never edited and no existing destination
   is ever reused or overwritten (both engines refuse existing
   destinations; the flow also refuses a destination inside the selected
   source, an existing path, or a missing parent folder).
5. Checks at the copy boundary and on the output: source tree hash
   snapshot before any write and re-checked after; output manifest values
   (sample rate, tempo, duration, per-stem path/start_frame/frames/
   size_bytes/sha256) must equal the reviewed source's, per-stem
   gain/pan/mute/solo must equal the draft values exactly, and every output
   stem file's sha256 must equal the source stem's sha256 (audio
   byte-identical). Success is reported ONLY when all checks pass.
6. Cleanup touches only files safely identified as created by this attempt:
   the staging tree is removed only after its manifest sha and file set are
   verified to be this attempt's snapshot; a failed attempt removes the
   output tree only after verifying it is exactly what this attempt's build
   created. Any cleanup failure is reported truthfully (CLEANUP INCOMPLETE
   means no verified success is claimed).
7. The original session and draft remain selected after creating the
   result: selection is never touched, the draft is never reset, and pane
   consistency is re-checked before success is reported.

Unchanged settings are allowed (a clean draft produces a revised copy whose
mix metadata equals the source's). Metadata tool only: this is NOT
rendering or playing the mix - no playback, DSP, host control, audio
rendering, network or screen control.
"""
import hashlib
import json
import shutil
import sys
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

FLOW_VERSION = "0.1.0"
CONFIRM = "confirm"
CANCEL = "cancel"
STAGING_SUFFIX = ".vcc16-staging"
EDITABLE_FIELDS = ("gain_db", "pan", "mute", "solo")


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    """{relative path: sha256} for every file under root (copy-boundary
    snapshot)."""
    root = Path(root)
    return {p.relative_to(root).as_posix(): _sha(p)
            for p in sorted(root.rglob("*")) if p.is_file()}


def _key(name):
    return name.casefold() if isinstance(name, str) else name


class CreateRevisedCopyFlow:
    """Pure-logic 'Create revised session copy' flow over a
    SharedSessionCoordinator."""

    def __init__(self, coord):
        self.coord = coord
        self._pending = None   # {"dest", "source_package", "reviewed_manifest_sha256"}
        self._status_message = ""
        self._status_ok = None

    def status(self):
        return {"message": self._status_message, "ok": self._status_ok}

    def pending_info(self):
        return dict(self._pending) if self._pending is not None else None

    def _set_status(self, message, ok):
        self._status_message = message
        self._status_ok = ok

    # ----- pre-validation (read-only; used at request AND confirm time) -----
    def _guard(self):
        ident = self.coord.identity()
        if ident is None or not self.coord.panes_consistent():
            self._set_status("revised copy refused: no shared reviewed session open (or "
                             "panes inconsistent); open a session in the shared window first",
                             False)
            return None
        return ident

    def _precheck(self, dest_dir, ident):
        """Full read-only pre-validation. Returns (fresh_summary, draft_map)
        or (None, None) with status set. NO writes anywhere."""
        dest = Path(dest_dir)
        pkg = Path(ident["package"])
        # destination: explicit NEW folder outside the selected source
        if dest.exists():
            self._set_status(f"revised copy refused: destination already exists (contents "
                             f"preserved, nothing written): {dest}", False)
            return None, None
        if not dest.parent.is_dir():
            self._set_status(f"revised copy refused: destination parent folder does not "
                             f"exist (nothing written): {dest.parent}", False)
            return None, None
        try:
            pkg_resolved = pkg.resolve()
            dest_resolved = dest.resolve()
        except OSError as e:
            self._set_status(f"revised copy refused: cannot resolve paths: {e}", False)
            return None, None
        if dest_resolved == pkg_resolved or pkg_resolved in dest_resolved.parents:
            self._set_status("revised copy refused: destination is inside the selected "
                             "source package (source is read-only; nothing written): "
                             + str(dest), False)
            return None, None
        # source revalidation (read-only) + stale-source refusal
        try:
            fresh = sp.load_validated_summary(pkg)
        except (sm.ManifestError, OSError) as e:
            self._set_status("revised copy refused: source no longer validates since "
                             "review; nothing written - select/review the package again: "
                             + str(e), False)
            return None, None
        if fresh["manifest_sha256"] != ident["manifest_sha256"]:
            self._set_status("revised copy refused: source metadata changed since review "
                             "(stale source); nothing written - select/review the package "
                             "again", False)
            return None, None
        # draft bound to the exact reviewed source: rows must match tracks exactly
        rows = self.coord.mix_pane.rows()
        stems = fresh["stems"]
        if len(rows) != len(stems):
            self._set_status("revised copy refused: the mix draft does not match the "
                             "reviewed session's tracks (draft identity mismatch); nothing "
                             "written - re-select/review the session", False)
            return None, None
        draft_map = {}
        for r, s in zip(rows, stems):
            if (_key(r["name"]) != _key(s["name"]) or r["path"] != s["path"]
                    or r["start_frame"] != s["start_frame"]):
                self._set_status("revised copy refused: the mix draft rows do not match "
                                 "the reviewed session's tracks (name/path/start frame "
                                 "mismatch); nothing written - re-select/review the session",
                                 False)
                return None, None
            draft_map[_key(s["name"])] = {f: r["draft"][f] for f in EDITABLE_FIELDS}
        return fresh, draft_map

    # ----- request / confirm-cancel ------------------------------------------
    def request_create(self, dest_dir):
        """User asks to create a revised session copy at dest_dir. Only
        pre-validates (read-only) and asks for explicit confirmation; NOTHING
        is written here."""
        ident = self._guard()
        if ident is None:
            return {"ok": False, "error": self._status_message}
        if self._pending is not None:
            msg = "a revised copy is already awaiting confirm/cancel; resolve it first"
            self._set_status(msg, False)
            return {"ok": False, "status": "busy", "error": msg}
        fresh, draft_map = self._precheck(dest_dir, ident)
        if fresh is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        self._pending = {"dest": str(dest_dir),
                         "source_package": ident["package"],
                         "reviewed_manifest_sha256": ident["manifest_sha256"]}
        changed = sum(1 for r in self.coord.mix_pane.rows() if r["changed"])
        msg = (f"confirm create revised session copy: NEW destination {dest_dir} | source "
               f"(read-only) {ident['package']} (manifest {ident['manifest_sha256'][:12]}...) | "
               f"mix metadata from the current draft ({changed} changed track(s); unchanged "
               f"settings allowed) | audio stems and timing stay byte-identical | metadata "
               f"only - no audio rendered or played. Choose Confirm or Cancel - nothing is "
               f"written until Confirm.")
        self._set_status(msg, None)
        return {"ok": False, "status": "confirm", "pending": dict(self._pending),
                "message": msg, "changed_tracks": changed}

    def resolve_pending(self, choice):
        """Explicit resolution. 'cancel' writes nothing. 'confirm' re-validates
        EVERYTHING at decision time (deliberate revalidation) and only then
        executes."""
        if self._pending is None:
            return {"ok": False, "status": "no-pending",
                    "error": "no revised copy is awaiting a decision"}
        pend = self._pending
        if choice == CANCEL:
            self._pending = None
            msg = "revised copy cancelled; nothing was written, selection and draft unchanged"
            self._set_status(msg, True)
            return {"ok": True, "status": "aborted", "choice": choice, "message": msg}
        if choice != CONFIRM:
            return {"ok": False, "status": "error",
                    "error": f"unknown choice {choice!r}; use confirm/cancel"}
        self._pending = None
        # deliberate revalidation at decision time
        ident = self._guard()
        if ident is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        if (ident["package"] != pend["source_package"]
                or ident["manifest_sha256"] != pend["reviewed_manifest_sha256"]):
            self._set_status("revised copy refused: the shared reviewed session changed "
                             "while the confirmation was pending; nothing written - start "
                             "again deliberately", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        fresh, draft_map = self._precheck(pend["dest"], ident)
        if fresh is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        return self._execute(Path(pend["dest"]), ident, fresh, draft_map)

    # ----- execution (the only writing path) ----------------------------------
    def _execute(self, dest, ident, fresh, draft_map):
        pkg = Path(ident["package"])
        reviewed_sha = ident["manifest_sha256"]
        staging = dest.parent / (dest.name + STAGING_SUFFIX)
        if staging.exists():
            self._set_status(f"revised copy refused: staging path already exists (nothing "
                             f"written): {staging}", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        # copy-boundary snapshot of the source BEFORE any write
        source_before = _tree(pkg)
        if _sha(pkg / sm.MANIFEST_NAME) != reviewed_sha:
            self._set_status("revised copy refused: source manifest identity changed before "
                             "the copy boundary; nothing written", False)
            return {"ok": False, "status": "refused", "error": self._status_message}
        # full source manifest records (the validated summary omits size_bytes)
        src_manifest = json.loads((pkg / sm.MANIFEST_NAME).read_text(encoding="utf-8"))
        stems = src_manifest["stems"]
        expected_out_files = {sm.MANIFEST_NAME} | {s["path"] for s in stems}
        dest_created = False
        staging_created = False
        try:
            # 1. identity-bound disposable staging copy (existing verified engine)
            smv.restore_package(pkg, staging, expected_manifest_sha256=reviewed_sha)
            staging_created = True
            # 2. existing verified build ON the staging copy -> NEW output package
            #    carrying the draft mix metadata (audio copied byte-identical)
            stem_sources = [{
                "name": s["name"],
                "src": staging / s["path"],
                "gain_db": draft_map[_key(s["name"])]["gain_db"],
                "pan": draft_map[_key(s["name"])]["pan"],
                "mute": draft_map[_key(s["name"])]["mute"],
                "solo": draft_map[_key(s["name"])]["solo"],
                "start_frame": s["start_frame"],
            } for s in stems]
            build = sm.build_package(stem_sources, dest,
                                     tempo_bpm=fresh["tempo_bpm"],
                                     sample_rate=fresh["sample_rate"])
            dest_created = True
            # 3. output checks: manifest values + byte-identical audio
            problems = []
            out_verify = sm.verify_package(dest)
            out_manifest = json.loads((dest / sm.MANIFEST_NAME).read_text(encoding="utf-8"))
            if out_manifest["sample_rate"] != fresh["sample_rate"]:
                problems.append("output sample_rate differs from the reviewed source")
            if out_manifest["tempo_bpm"] != fresh["tempo_bpm"]:
                problems.append("output tempo_bpm differs from the reviewed source")
            if out_manifest["duration_frames"] != fresh["duration_frames"]:
                problems.append("output duration_frames differs from the reviewed source")
            out_by_name = {_key(s["name"]): s for s in out_manifest["stems"]}
            for s in stems:
                o = out_by_name.get(_key(s["name"]))
                if o is None:
                    problems.append(f"output missing stem {s['name']!r}")
                    continue
                for f in ("path", "start_frame", "frames", "size_bytes", "sha256"):
                    if o[f] != s[f]:
                        problems.append(f"output stem {s['name']!r} field {f} differs from "
                                        f"the reviewed source")
                d = draft_map[_key(s["name"])]
                for f in EDITABLE_FIELDS:
                    if o[f] != d[f]:
                        problems.append(f"output stem {s['name']!r} mix field {f} does not "
                                        f"equal the draft value")
                if _sha(dest / s["path"]) != s["sha256"]:
                    problems.append(f"output stem {s['name']!r} audio bytes differ from the "
                                    f"source (not byte-identical)")
            if set(_tree(dest)) != expected_out_files:
                problems.append("output package contains unexpected files")
            # 4. source unchanged re-check at the copy boundary
            if _tree(pkg) != source_before:
                problems.append("source package changed during the operation; "
                                "originals-unchanged claim refused")
            else:
                try:
                    sm.verify_package(pkg)
                except sm.ManifestError as e:
                    problems.append(f"source no longer verifies after the operation: {e}")
                if _sha(pkg / sm.MANIFEST_NAME) != reviewed_sha:
                    problems.append("source manifest identity changed during the operation")
            if problems:
                raise RuntimeError("output/source checks failed: " + "; ".join(problems))
            # 5. cleanup of the disposable staging copy - only after verifying it
            #    is exactly this attempt's snapshot
            cleanup_note = self._remove_staging(staging, reviewed_sha, stems)
            if cleanup_note is not None:
                # staging could not be safely removed: truthful, no success claim
                self._set_status("revised copy completed at " + str(dest) + " and passed all "
                                 "checks, BUT staging cleanup was incomplete: "
                                 + cleanup_note + " - no verified success is claimed", False)
                return {"ok": False, "status": "cleanup-incomplete",
                        "error": self._status_message, "output": str(dest),
                        "output_verified": True}
            # 6. selection and draft must be untouched
            if (self.coord.identity() is None
                    or self.coord.identity()["manifest_sha256"] != reviewed_sha
                    or not self.coord.panes_consistent()):
                self._set_status("revised copy created but the shared session state changed "
                                 "unexpectedly; re-select deliberately", False)
                return {"ok": False, "status": "failed", "error": self._status_message}
            changed = sum(1 for r in self.coord.mix_pane.rows() if r["changed"])
            out_sha = _sha(dest / sm.MANIFEST_NAME)
            msg = (f"revised session copy created and verified: {dest} | mix metadata from "
                   f"the current draft ({changed} changed track(s)) | audio stems and timing "
                   f"byte-identical to the source | source preserved (manifest "
                   f"{reviewed_sha[:12]}...) | staging copy removed | original session and "
                   f"draft still selected | metadata only - no audio rendered or played")
            self._set_status(msg, True)
            return {"ok": True, "status": "created", "message": msg,
                    "destination": str(dest),
                    "output_manifest_sha256": out_sha,
                    "source_manifest_sha256": reviewed_sha,
                    "output_verify": out_verify,
                    "changed_tracks": changed,
                    "stems": len(stems),
                    "audio_byte_identical": True,
                    "source_preserved": True,
                    "staging_removed": True,
                    "selection_retained": self.coord.identity()["package"]}
        except Exception as e:
            # truthful failure: clean up ONLY what this attempt verifiably created
            notes = []
            if dest_created or dest.exists():
                note = self._remove_output(dest, expected_out_files)
                if note:
                    notes.append("output cleanup: " + note)
            if staging_created or staging.exists():
                note = self._remove_staging(staging, reviewed_sha, stems)
                if note:
                    notes.append("staging cleanup: " + note)
            detail = str(e)
            if notes:
                detail += " | " + " | ".join(notes)
            elif not dest_created and not staging_created and not dest.exists() and not staging.exists():
                detail += " | no files were created by this attempt (refused before any write)"
            else:
                detail += " | cleanup complete: only files created by this attempt were removed"
            self._set_status("revised copy failed (truthful failure, no success claimed): "
                             + detail, False)
            return {"ok": False, "status": "failed", "error": self._status_message}

    # ----- safe removal helpers (identity-verified, own files only) -----------
    def _remove_staging(self, staging, reviewed_sha, stems):
        """Remove the disposable staging tree ONLY if it is verifiably this
        attempt's snapshot copy. Returns None on successful removal, else a
        truthful note (and leaves the tree in place)."""
        try:
            if not staging.is_dir():
                return None  # already gone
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

    def _remove_output(self, dest, expected_out_files):
        """Remove a failed attempt's output tree ONLY if it is verifiably what
        this attempt's build created. Returns None on successful removal, else
        a truthful note."""
        try:
            if not dest.exists():
                return None
            if not dest.is_dir():
                return f"output path is not a directory; left in place: {dest}"
            if set(_tree(dest)) != expected_out_files:
                return (f"output tree does not match this attempt's build file set; left in "
                        f"place: {dest}")
            shutil.rmtree(dest)
            if dest.exists():
                return f"output removal incomplete; left in place: {dest}"
            return None
        except OSError as e:
            return f"output removal failed ({e}); left in place: {dest}"
