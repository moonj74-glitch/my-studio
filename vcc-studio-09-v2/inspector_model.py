"""VCC-STUDIO-09-v2 inspector model (v0.2.0): pure-logic selection/preview
state machine for the local Studio session inspector UI. NO tkinter in this
module, so the whole selection/preview model is testable headless.

Read-only discipline: the verified vcc-studio-08-v2 session_preview (v0.2.0)
and, through it, the vcc-studio-07-v2 session_manifest (v1.2.0) are IMPORTED
read-only (sys.dont_write_bytecode set; no validation logic is copied). The
model never writes to a selected package; the only write anywhere is the
explicit user-invoked export of a NEW preview HTML file OUTSIDE the selected
package, which refuses an existing path (Studio07-v2 exclusive-write
convention).

v0.2.0 repairs (VCC-STUDIO-09-v2 job):
1. export_preview refuses an output path ANYWHERE INSIDE the selected
   package (resolved-path check reusing the Studio08-v2 preview's
   --out-inside-package refusal convention), not merely an existing-path
   check; the GUI default location is not relied on; no existing files are
   touched.
2. export_preview revalidates READ-ONLY at the explicit export action
   against the selected snapshot (fresh imported validation + manifest-sha
   comparison): ordinary metadata/asset revision since selection -> clear
   refusal prompting to select/review again; no silent export of stale
   verified results; the current selection is NOT unexpectedly replaced.
   Cancel from INVALID restores the prior snapshot only with ACCURATE status
   (revalidation on restore; if the restored package no longer validates or
   has changed, the state becomes INVALID with a clear message and export
   stays disabled).
3. select_package also catches ordinary file-read OSError (not only
   ManifestError): plain INVALID/retry feedback, previous valid reference
   preserved per current cancel behavior, export disabled until valid.

States:
  NO_SELECTION - initial; no data displayed; no action possible.
  VALID        - a folder was selected and passed the imported read-only
                 validation; only validated metadata is held/displayed.
  INVALID      - a selection failed validation; clearly marked and NOT
                 representable as verified data (summary() returns None).

Cancel clears no previous valid state: cancel() from INVALID restores the
previous state only after read-only revalidation confirms it is still
accurate; cancel() from VALID keeps it. A new VALID selection replaces the
previous one only because the user deliberately chose another package.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # read-only import: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
SP_DIR = HERE.parent / "vcc-studio-08-v2"
if str(SP_DIR) not in sys.path:
    sys.path.insert(0, str(SP_DIR))
try:
    import session_preview as sp
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified v0.2.0 preview from {SP_DIR}: {e}")

sm = sp.sm  # the verified v1.2.0 manifest module (imported read-only, via sp)

INSPECTOR_VERSION = "0.2.0"

NO_SELECTION = "NO_SELECTION"
VALID = "VALID"
INVALID = "INVALID"

STATE_LABELS = {
    NO_SELECTION: "No session selected - choose a folder to preview (nothing is shown or possible yet)",
    VALID: "Validated session preview (read-only)",
    INVALID: "INVALID SELECTION - not verified data",
}


class InspectorModel:
    """Selection/preview state machine. All methods are pure logic plus the
    imported read-only validation; the only filesystem write is export_preview
    of a NEW file at an explicit user-chosen path OUTSIDE the selected
    package."""

    def __init__(self):
        self._state = NO_SELECTION
        self._summary = None        # current VALID summary (None otherwise)
        self._last_valid = None     # previous VALID summary, kept for cancel
        self._error = None          # INVALID reason (plain message)

    # ----- state accessors -------------------------------------------------
    @property
    def state(self):
        return self._state

    @property
    def state_label(self):
        return STATE_LABELS[self._state]

    @property
    def error(self):
        """Plain invalid-selection reason (None unless state is INVALID)."""
        return self._error

    def summary(self):
        """Current validated summary, or None unless state is VALID. An
        INVALID selection can never be represented as verified data."""
        return self._summary if self._state == VALID else None

    def display_rows(self):
        """Track rows for the UI list; empty unless state is VALID."""
        s = self.summary()
        if s is None:
            return []
        rows = []
        for st in s["stems"]:
            rows.append({
                "name": st["name"],
                "start_frame": st["start_frame"],
                "start_text": sp.format_time(st["start_seconds"]),
                "frames": st["frames"],
                "length_text": sp.format_time(st["seconds"]),
                "gain_db": st["gain_db"],
                "pan": st["pan"],
                "mute": st["mute"],
                "solo": st["solo"],
            })
        return rows

    def session_fields(self):
        """Tempo/rate/duration fields for the UI; None unless VALID."""
        s = self.summary()
        if s is None:
            return None
        return {
            "tempo_bpm": s["tempo_bpm"],
            "sample_rate": s["sample_rate"],
            "duration_frames": s["duration_frames"],
            "duration_text": s["duration_text"],
            "format": s["format"],
            "manifest_version": s["manifest_version"],
            "stems_verified": s["stems_verified"],
            "manifest_sha256": s["manifest_sha256"],
            "package": s["package"],
        }

    # ----- actions ---------------------------------------------------------
    def select_package(self, package_dir):
        """User deliberately chooses a folder. Runs the imported read-only
        v0.2.0 validation. Success -> VALID (replaces any previous valid
        summary, because the user deliberately chose another package).
        Failure (ManifestError OR ordinary file-read OSError, v0.2.0
        repair 3) -> INVALID with a plain retry message; the previous valid
        summary is retained internally for cancel but is NOT displayed as
        current; export stays disabled until valid."""
        try:
            summary = sp.load_validated_summary(package_dir)
        except (sm.ManifestError, OSError) as e:
            self._last_valid = self._summary if self._state == VALID else self._last_valid
            self._state = INVALID
            self._summary = None
            self._error = str(e)
            return {"ok": False, "state": self._state, "error": self._error}
        self._last_valid = self._summary if self._state == VALID else self._last_valid
        self._state = VALID
        self._summary = summary
        self._error = None
        return {"ok": True, "state": self._state}

    def cancel(self):
        """Cancel the current selection. Clears NO previous valid state:
        from INVALID it restores the previous state ONLY WITH ACCURATE
        STATUS (v0.2.0 repair 2): the restored package is revalidated
        read-only first; if it no longer validates or its metadata changed,
        the state becomes INVALID with a clear select/review-again message
        and export stays disabled. From VALID or NO_SELECTION it changes
        nothing."""
        if self._state == INVALID:
            if self._last_valid is not None:
                try:
                    fresh = sp.load_validated_summary(self._last_valid["package"])
                except (sm.ManifestError, OSError) as e:
                    self._state = INVALID
                    self._summary = None
                    self._error = ("previous selection no longer validates; "
                                   "select/review the package again: " + str(e))
                    return {"ok": True, "state": self._state, "error": self._error}
                if fresh["manifest_sha256"] != self._last_valid["manifest_sha256"]:
                    self._state = INVALID
                    self._summary = None
                    self._error = ("previous selection changed since it was valid; "
                                   "select/review the package again")
                    return {"ok": True, "state": self._state, "error": self._error}
                self._state = VALID
                self._summary = fresh
                self._error = None
            else:
                self._state = NO_SELECTION
                self._summary = None
                self._error = None
        return {"ok": True, "state": self._state}

    def export_preview(self, out_path):
        """EXPLICIT user action: create a NEW preview HTML file at out_path.
        Refuses unless state is VALID. v0.2.0 repairs:
        (1) refuses an output path ANYWHERE INSIDE the selected package
            (resolved-path check, Studio08-v2 convention) - the selected
            package is read-only regardless of GUI defaults;
        (2) revalidates the package READ-ONLY at this explicit action and
            compares the fresh manifest identity with the selected snapshot;
            ordinary metadata/asset revision since selection -> clear refusal
            prompting to select/review again; no silent export of stale
            verified results; the current selection is not replaced.
        Also refuses an existing path (exclusive creation, Studio07-v2
        convention: immediate ownership registration, truthful cleanup on
        failure, no success claim on failure)."""
        if self._state != VALID or self._summary is None:
            return {"ok": False, "error": "no validated session selected; nothing exported",
                    "state": self._state}
        out = Path(out_path)
        pkg = Path(self._summary["package"])
        # Repair 1: read-only selected package - refuse output inside it.
        pkg_resolved = pkg.resolve()
        out_resolved = out.resolve()
        if out_resolved == pkg_resolved or pkg_resolved in out_resolved.parents:
            return {"ok": False,
                    "error": ("refusing to write inside the selected package "
                              "(read-only guarantee): " + str(out)),
                    "state": self._state}
        if out.exists():
            return {"ok": False, "error": f"refusing to overwrite existing path: {out}",
                    "state": self._state}
        # Repair 2: revalidate read-only at the explicit export action.
        try:
            fresh = sp.load_validated_summary(pkg)
        except (sm.ManifestError, OSError) as e:
            return {"ok": False,
                    "error": ("package no longer validates since selection; preview NOT "
                              "exported - select/review the package again: " + str(e)),
                    "state": self._state}
        if fresh["manifest_sha256"] != self._summary["manifest_sha256"]:
            return {"ok": False,
                    "error": ("package metadata changed since selection; preview NOT "
                              "exported - select/review the package again"),
                    "state": self._state}
        data = sp.render_html(fresh).encode("utf-8")
        created = []
        try:
            sm._exclusive_write(out, data, created)
        except OSError as e:
            failures = sm._cleanup_created(created)
            note = sm._cleanup_note(failures)
            return {"ok": False,
                    "error": f"export failed: {e}; {note}",
                    "state": self._state}
        return {"ok": True, "path": str(out), "bytes": len(data),
                "state": self._state}
