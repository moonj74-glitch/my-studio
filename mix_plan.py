"""VCC-STUDIO-12 mix plan model (v0.1.0, candidate bundle v1.1.0): pure-logic
non-destructive EDITABLE MIX PLAN DRAFT on top of the validated portable
session inspector. NO tkinter in this module, so the whole mix-plan model is
testable headless.

Read-only discipline: the verified vcc-studio-09-v2 inspector model (v0.2.0)
and, through it, the vcc-studio-08-v2 session_preview (v0.2.0) and the
vcc-studio-07-v2 session_manifest (v1.2.0) are IMPORTED read-only
(sys.dont_write_bytecode set; no validation logic is copied or recreated).
The model never writes to a selected package; the only write anywhere is the
explicit user-invoked export of a NEW mix-settings JSON plan OUTSIDE the
selected package (Studio07-v2 exclusive-write convention: immediate ownership
registration, truthful cleanup on failure, no success claim on failure, no
overwrite).

Range rules are REUSED from the validated manifest validation
(sm.GAIN_MIN_DB / sm.GAIN_MAX_DB, sm.PAN_MIN / sm.PAN_MAX, mute/solo
booleans) - not recreated. No DSP, no playback, no mixing engine, no host
control, no copy algorithm: this is a METADATA PLAN only, not a DAW or an
audio mix.

Draft discipline:
- Verified ORIGINAL values (from the validated summary) are retained
  immutable for undo/reset; the editable DRAFT is a separate in-memory copy.
- is_dirty() distinguishes an unsaved editable draft from the verified
  original values; draft rows always show original vs draft side by side.
- reset_track()/reset_all() restore original values (undo/reset).
- The selection changes ONLY deliberately (select_package / the inspector's
  cancel); discarding draft edits never changes the selection.
- export_plan() revalidates the source READ-ONLY at the explicit export
  action and refuses a STALE source (package no longer matches the reviewed
  manifest identity) with a select/review-again prompt; it also refuses an
  output inside the selected package and any existing path.
"""
import copy
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # read-only import: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
IM_DIR = HERE / "vcc-studio-09-v2"
if str(IM_DIR) not in sys.path:
    sys.path.insert(0, str(IM_DIR))
try:
    import inspector_model as im
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified v0.2.0 inspector model from {IM_DIR}: {e}")

sp = im.sp  # verified v0.2.0 preview module (imported read-only, via im)
sm = im.sm  # the verified v1.2.0 manifest module (imported read-only, via sp)

MIXPLAN_VERSION = "0.1.0"
PLAN_FORMAT = "vcc-mix-plan-draft"
PLAN_VERSION = 1
EDITABLE_FIELDS = ("gain_db", "pan", "mute", "solo")


def _key(name):
    return name.casefold() if isinstance(name, str) else name


class MixPlanModel:
    """Editable mix plan draft state machine. Pure logic plus the imported
    read-only validation; the only filesystem write is export_plan of a NEW
    JSON file at an explicit user-chosen path OUTSIDE the selected package."""

    def __init__(self):
        self._inspector = im.InspectorModel()
        self._originals = None        # {key: {field: value}} verified originals
        self._rows = None             # stable row identity (name/path/start_frame/...)
        self._draft = None            # {key: {field: value}} editable in-memory draft
        self._draft_manifest_sha = None  # reviewed identity the draft belongs to

    # ----- delegated inspector interface -----------------------------------
    @property
    def state(self):
        return self._inspector.state

    @property
    def state_label(self):
        return self._inspector.state_label

    @property
    def error(self):
        return self._inspector.error

    def summary(self):
        return self._inspector.summary()

    def display_rows(self):
        return self._inspector.display_rows()

    def session_fields(self):
        return self._inspector.session_fields()

    # ----- draft lifecycle ---------------------------------------------------
    def _init_draft(self, summary):
        """Initialize originals + draft from a freshly validated summary."""
        originals = {}
        rows = []
        for idx, st in enumerate(summary["stems"]):
            k = _key(st["name"])
            originals[k] = {f: st[f] for f in EDITABLE_FIELDS}
            rows.append({
                "row": idx,
                "key": k,
                "name": st["name"],
                "path": st["path"],
                "start_frame": st["start_frame"],
                "start_seconds": st["start_seconds"],
                "frames": st["frames"],
                "seconds": st["seconds"],
                "asset_sha256": st["sha256"],
            })
        self._originals = originals
        self._rows = rows
        self._draft = copy.deepcopy(originals)
        self._draft_manifest_sha = summary["manifest_sha256"]

    def _clear_draft(self):
        self._originals = None
        self._rows = None
        self._draft = None
        self._draft_manifest_sha = None

    def _current(self):
        """Current validated summary iff the draft belongs to it; else None.
        Fail closed: a draft never applies to a different reviewed identity."""
        s = self._inspector.summary()
        if s is None or self._draft is None:
            return None
        if self._draft_manifest_sha != s["manifest_sha256"]:
            return None
        return s

    def select_package(self, package_dir):
        """User deliberately chooses a folder (selection changes only here or
        via the inspector's deliberate cancel). On success the draft is
        re-initialized from the newly verified originals; on failure the
        previous draft is retained but every edit/export stays refused while
        the state is not VALID."""
        res = self._inspector.select_package(package_dir)
        if res.get("ok"):
            self._init_draft(self._inspector.summary())
        return res

    def cancel(self):
        """Deliberate selection cancel, delegated to the inspector (which
        revalidates on restore). If the restored valid identity no longer
        matches the draft, the draft is cleared fail-closed."""
        res = self._inspector.cancel()
        if self._inspector.summary() is not None and self._current() is None:
            self._clear_draft()
            res = dict(res)
            res["draft_cleared"] = True
            res["draft_note"] = ("restored selection no longer matches the draft's "
                                 "reviewed identity; draft cleared - select/review again")
        return res

    # ----- draft accessors ---------------------------------------------------
    def is_dirty(self):
        """True when the unsaved editable draft differs from the verified
        original values."""
        if self._draft is None or self._originals is None:
            return False
        return self._draft != self._originals

    def original_values(self, name):
        """Verified ORIGINAL values for a track (immutable reference)."""
        if self._originals is None:
            return None
        return copy.deepcopy(self._originals.get(_key(name)))

    def draft_values(self, name):
        """Current editable DRAFT values for a track (None if unknown)."""
        if self._draft is None:
            return None
        return copy.deepcopy(self._draft.get(_key(name)))

    def draft_rows(self):
        """Rows with stable identity plus original vs draft values side by
        side; empty unless a valid selection with a matching draft exists."""
        if self._current() is None:
            return []
        rows = []
        for r in self._rows:
            k = r["key"]
            orig = self._originals[k]
            draft = self._draft[k]
            rows.append({
                "row": r["row"],
                "name": r["name"],
                "path": r["path"],
                "start_frame": r["start_frame"],
                "original": dict(orig),
                "draft": dict(draft),
                "changed": draft != orig,
            })
        return rows

    # ----- edits (validated, reusing the manifest range rules) --------------
    def _find(self, name):
        if self._current() is None:
            return None, ("no validated session selected (or draft identity mismatch); "
                          "select/review a package first")
        k = _key(name)
        if k not in self._draft:
            valid = sorted(r["name"] for r in self._rows)
            return None, f"unknown track {name!r}; valid tracks: {valid}"
        return k, None

    def _set_field(self, name, field, value):
        k, err = self._find(name)
        if err:
            return {"ok": False, "error": err}
        if field in ("gain_db", "pan"):
            if isinstance(value, bool) or not sm._is_finite_number(value):
                return {"ok": False,
                        "error": f"{field} must be a finite number, got {value!r}"}
            lo, hi = (sm.GAIN_MIN_DB, sm.GAIN_MAX_DB) if field == "gain_db" else (sm.PAN_MIN, sm.PAN_MAX)
            if not (lo <= value <= hi):
                return {"ok": False,
                        "error": (f"{field} {value!r} outside the validated range "
                                  f"[{lo}, {hi}] (rule reused from manifest validation)")}
        else:  # mute / solo
            if not isinstance(value, bool):
                return {"ok": False, "error": f"{field} must be a boolean, got {value!r}"}
        self._draft[k][field] = value
        return {"ok": True, "track": name, "field": field, "value": value,
                "dirty": self.is_dirty()}

    def set_gain(self, name, value_db):
        return self._set_field(name, "gain_db", value_db)

    def set_pan(self, name, value):
        return self._set_field(name, "pan", value)

    def set_mute(self, name, value):
        return self._set_field(name, "mute", value)

    def set_solo(self, name, value):
        return self._set_field(name, "solo", value)

    def reset_track(self, name):
        """Undo: restore one track's draft to its verified original values."""
        k, err = self._find(name)
        if err:
            return {"ok": False, "error": err}
        self._draft[k] = copy.deepcopy(self._originals[k])
        return {"ok": True, "track": name, "dirty": self.is_dirty()}

    def reset_all(self):
        """Undo all: restore every draft track to verified original values.
        The selection is NOT changed (selection changes only deliberately)."""
        if self._current() is None:
            return {"ok": False,
                    "error": "no validated session selected (or draft identity mismatch)"}
        self._draft = copy.deepcopy(self._originals)
        return {"ok": True, "dirty": self.is_dirty()}

    # ----- explicit export of a NEW mix-settings JSON plan -------------------
    def export_plan(self, out_path):
        """EXPLICIT user action: create a NEW mix-settings JSON plan at
        out_path. Refuses unless a valid selection with a matching draft
        exists; refuses an output ANYWHERE INSIDE the selected package
        (resolved-path check); refuses an existing path (no overwrite);
        revalidates the source READ-ONLY at this action and refuses a STALE
        source (manifest identity changed since review) with a
        select/review-again prompt. Write uses the verified exclusive-write +
        truthful cleanup convention; no success claim on failure. The plan
        references the exact reviewed manifest hash and stable stem
        row/path with original vs draft values. Metadata plan only."""
        s = self._current()
        if s is None:
            return {"ok": False,
                    "error": ("no validated session selected with a matching draft; "
                              "nothing exported - select/review a package first"),
                    "state": self.state}
        out = Path(out_path)
        pkg = Path(s["package"])
        pkg_resolved = pkg.resolve()
        out_resolved = out.resolve()
        if out_resolved == pkg_resolved or pkg_resolved in out_resolved.parents:
            return {"ok": False,
                    "error": ("refusing to write inside the selected package "
                              "(read-only guarantee): " + str(out)),
                    "state": self.state}
        if out.exists():
            return {"ok": False, "error": f"refusing to overwrite existing path: {out}",
                    "state": self.state}
        # Stale-source refusal: read-only revalidation at the explicit action.
        try:
            fresh = sp.load_validated_summary(pkg)
        except (sm.ManifestError, OSError) as e:
            return {"ok": False,
                    "error": ("package no longer validates since review; mix plan NOT "
                              "exported - select/review the package again: " + str(e)),
                    "state": self.state}
        if fresh["manifest_sha256"] != s["manifest_sha256"]:
            return {"ok": False,
                    "error": ("package metadata changed since review (stale source); mix "
                              "plan NOT exported - select/review the package again"),
                    "state": self.state}
        tracks = []
        for r in self._rows:
            k = r["key"]
            orig = self._originals[k]
            draft = self._draft[k]
            tracks.append({
                "row": r["row"],
                "name": r["name"],
                "path": r["path"],
                "start_frame": r["start_frame"],
                "start_seconds": r["start_seconds"],
                "frames": r["frames"],
                "asset_sha256": r["asset_sha256"],
                "original": dict(orig),
                "draft": dict(draft),
                "changed": draft != orig,
            })
        plan = {
            "format": PLAN_FORMAT,
            "version": PLAN_VERSION,
            "generator": f"VCC-STUDIO-12 mix_plan.py {MIXPLAN_VERSION} (candidate bundle v1.1.0)",
            "plan_kind": ("metadata-only mix settings draft; NOT a DAW session; no audio "
                          "rendered or modified; no playback, DSP or host control"),
            "source_package": str(pkg),
            "reviewed_manifest_sha256": s["manifest_sha256"],
            "export_revalidation": {
                "manifest_sha256": fresh["manifest_sha256"],
                "matches_reviewed": True,
            },
            "session": {
                "format": s["format"],
                "manifest_version": s["manifest_version"],
                "tempo_bpm": s["tempo_bpm"],
                "sample_rate": s["sample_rate"],
                "duration_frames": s["duration_frames"],
                "duration_text": s["duration_text"],
                "stems_verified": s["stems_verified"],
            },
            "unsaved_editable_draft": self.is_dirty(),
            "tracks": tracks,
        }
        data = (json.dumps(plan, indent=2) + "\n").encode("utf-8")
        created = []
        try:
            sm._exclusive_write(out, data, created)
        except OSError as e:
            failures = sm._cleanup_created(created)
            note = sm._cleanup_note(failures)
            return {"ok": False,
                    "error": f"export failed: {e}; {note}",
                    "state": self.state}
        import hashlib
        return {"ok": True, "path": str(out), "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "reviewed_manifest_sha256": s["manifest_sha256"],
                "tracks": len(tracks),
                "changed_tracks": sum(1 for t in tracks if t["changed"]),
                "unsaved_editable_draft": self.is_dirty(),
                "state": self.state}
