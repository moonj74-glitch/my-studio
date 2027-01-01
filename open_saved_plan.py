"""VCC-STUDIO-15 open-saved-plan flow (v0.1.0, candidate bundle v1.4.0):
pure-logic module, NO tkinter, fully headless-testable.

Adds the "Open saved mix plan" behavior to the shared window on top of the
UNCHANGED v1.3 session_coordinator.SharedSessionCoordinator and the taken-in,
hash-pinned mix_plan_import.py (GPT Programming lead prototype; only its
mix_plan.py discovery line was changed for this bundle - see inventory).

Behavior (per job):
1. Works only when a shared reviewed session is open and both panes are
   consistent, and only on THAT session: the coordinator's shared identity
   package is passed explicitly to the importer; the path recorded inside
   the plan is never followed.
2. The plan is checked COMPLETELY before anything changes (the taken-in
   loader validates format/version, exact reviewed manifest identity,
   export-revalidation metadata, stable track rows, verified originals, all
   editable fields through the existing model setters, changed-state truth,
   and fresh source revalidation, returning a new model only after the whole
   plan passes). A damaged, wrong-session, wrong-revision or dishonest plan
   is refused in plain words and the open draft stays exactly as it was.
3. If the open draft has unsaved changes, the flow asks ONCE: Keep, Cancel,
   or Discard-and-open. Only Discard replaces the draft (and the plan is
   re-validated at decision time - deliberate revalidation).
4. After opening, the on-screen draft values are the plan's, the originals
   remain the session's verified values, and both panes still show the same
   shared session (selection is never touched; consistency is re-checked).
5. The session folder and the saved plan are only read, never written.

The validated plan values are applied to the LIVE mix pane model through its
existing verified setters (the UI holds that model), after the importer has
already proven them valid against the same session identity; every step is
fail-closed with truthful status.
"""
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
    import mix_plan_import as mpi
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the taken-in mix_plan_import module from {HERE}: {e}")

FLOW_VERSION = "0.1.0"
KEEP = "keep"
CANCEL = "cancel"
DISCARD = "discard"


class OpenSavedPlanFlow:
    """Pure-logic 'Open saved mix plan' flow over a SharedSessionCoordinator."""

    def __init__(self, coord):
        self.coord = coord
        self._pending = None   # {"plan_path": str} awaiting keep/cancel/discard
        self._status_message = ""
        self._status_ok = None

    def status(self):
        return {"message": self._status_message, "ok": self._status_ok}

    def pending_info(self):
        return dict(self._pending) if self._pending is not None else None

    def _set_status(self, message, ok):
        self._status_message = message
        self._status_ok = ok

    def _guard(self):
        ident = self.coord.identity()
        if ident is None or not self.coord.panes_consistent():
            self._set_status("open refused: no shared reviewed session open (or panes "
                             "inconsistent); open a session in the shared window first", False)
            return None
        return ident

    def _validate(self, plan_path, ident):
        """Complete pre-validation via the taken-in loader, on the SHARED
        session only. Returns the validated new model or None (status set)."""
        try:
            validated = mpi.load_mix_plan(ident["package"], plan_path)
            if validated.summary()["manifest_sha256"] != ident["manifest_sha256"]:
                raise mpi.PlanImportError("session changed since review; re-select it first")
        except mpi.PlanImportError as e:
            self._set_status(f"saved mix plan refused: {e}; the open draft is unchanged", False)
            return None
        return validated

    def request_open(self, plan_path):
        """User asks to open a saved mix plan into the current shared session."""
        ident = self._guard()
        if ident is None:
            return {"ok": False, "error": self._status_message}
        if self._pending is not None:
            msg = "an open is already awaiting keep/cancel/discard; resolve it first"
            self._set_status(msg, False)
            return {"ok": False, "status": "busy", "error": msg}
        validated = self._validate(plan_path, ident)
        if validated is None:
            return {"ok": False, "status": "refused", "error": self._status_message}
        if self.coord.mix_dirty():
            self._pending = {"plan_path": str(plan_path)}
            msg = (f"unsaved draft edits exist ({self.coord.mix_pane.changed_count()} changed "
                   f"track(s)); choose keep/cancel/discard-and-open before opening: {plan_path}")
            self._set_status(msg, None)
            return {"ok": False, "status": "prompt", "pending": dict(self._pending),
                    "message": msg}
        return self._apply(plan_path, validated, ident)

    def resolve_pending(self, choice):
        """Explicit resolution of a pending open. Only 'discard' replaces the
        draft, and only after re-validating the plan at decision time."""
        if self._pending is None:
            return {"ok": False, "status": "no-pending",
                    "error": "no open is awaiting a decision"}
        plan_path = self._pending["plan_path"]
        if choice in (KEEP, CANCEL):
            self._pending = None
            msg = ("open cancelled; current draft edits kept" if choice == KEEP else
                   "open cancelled; nothing changed (draft edits kept)")
            self._set_status(msg, True)
            return {"ok": True, "status": "aborted", "choice": choice, "message": msg}
        if choice == DISCARD:
            self._pending = None
            ident = self._guard()
            if ident is None:
                return {"ok": False, "status": "refused", "error": self._status_message}
            # deliberate revalidation at decision time
            validated = self._validate(plan_path, ident)
            if validated is None:
                return {"ok": False, "status": "refused", "error": self._status_message}
            return self._apply(plan_path, validated, ident, discarded=True)
        return {"ok": False, "status": "error",
                "error": f"unknown choice {choice!r}; use keep/cancel/discard"}

    def _apply(self, plan_path, validated, ident, discarded=False):
        """Apply the validated plan draft values to the LIVE mix pane model
        through its existing verified setters; fail closed with truthful
        status on any inconsistency."""
        panel = self.coord.mix_pane
        live = panel.model
        setters = (("gain_db", live.set_gain), ("pan", live.set_pan),
                   ("mute", live.set_mute), ("solo", live.set_solo))
        for row in validated.draft_rows():
            name = row["name"]
            draft = row["draft"]
            for field, setter in setters:
                res = setter(name, draft[field])
                if not res.get("ok"):
                    self._set_status(
                        f"open failed while applying validated values for {name}.{field}: "
                        f"{res.get('error')}; draft may be partially updated - reset or "
                        "re-open deliberately", False)
                    return {"ok": False, "status": "failed", "error": self._status_message}
        # verify the live draft now equals the plan draft exactly
        live_rows = {r["name"]: r["draft"] for r in panel.rows()}
        plan_rows = {r["name"]: r["draft"] for r in validated.draft_rows()}
        if live_rows != plan_rows:
            self._set_status("open failed verification: live draft does not match the "
                             "validated plan values; reset or re-open deliberately", False)
            return {"ok": False, "status": "failed", "error": self._status_message}
        # verify both panes still hold the same shared session (selection untouched)
        if not self.coord.panes_consistent():
            self._set_status("open completed but pane consistency check failed; "
                             "re-select deliberately", False)
            return {"ok": False, "status": "failed", "error": self._status_message}
        if self.coord.identity()["manifest_sha256"] != ident["manifest_sha256"]:
            self._set_status("open completed but the shared identity changed unexpectedly; "
                             "re-select deliberately", False)
            return {"ok": False, "status": "failed", "error": self._status_message}
        note = "unsaved draft edits replaced (explicit discard); " if discarded else ""
        msg = (f"{note}saved mix plan opened into the current draft: {plan_path} | "
               f"on-screen draft values are the plan's; originals remain the session's "
               f"verified values; both panes still on the shared session "
               f"(manifest {ident['manifest_sha256'][:12]}...); session and plan read-only")
        self._set_status(msg, True)
        return {"ok": True, "status": "opened", "message": msg,
                "manifest_sha256": ident["manifest_sha256"],
                "dirty": self.coord.mix_dirty(),
                "changed_tracks": self.coord.mix_pane.changed_count()}
