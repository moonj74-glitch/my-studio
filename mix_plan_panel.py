"""VCC-STUDIO-13 mix plan PANEL model (v0.1.0, candidate bundle v1.2.0):
pure-logic state model for the Tk "Mix plan" panel. NO tkinter in this
module, so the whole panel behavior is testable headless.

The panel model wraps the ALREADY VERIFIED mix_plan.MixPlanModel (v0.1.0,
imported read-only - no model or validation logic is duplicated) and adds
only panel concerns: text-input parsing with truthful error status, an
unsaved-draft display state (dirty flag + changed count), a deliberate
selection-change prompt (keep/cancel/discard) that NEVER silently drops
changes, and truthful status messages for export refusals (stale source,
inside-source, existing destination) without misleading success claims.

Selection-change prompt semantics (explicit, documented):
- request_select() while the draft is dirty does NOT change the session or
  the draft; it stores a pending request and returns status "prompt".
- resolve_pending("keep")   - abort the pending switch; current session and
  unsaved draft edits are KEPT.
- resolve_pending("cancel") - abort the pending switch; nothing changes
  (draft edits kept). Same safe outcome as keep; distinct dialog intent.
- resolve_pending("discard") - the ONLY choice that drops unsaved edits, and
  always explicit: the draft is discarded and the pending selection PROCEEDS
  (the new session's draft is initialized from its own verified originals).
- request_select() while clean proceeds immediately with no prompt.

Status discipline: every refusal sets status ok=False with the real reason;
a success status is set only when the underlying verified model returned
ok=True. No misleading status is ever shown.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # read-only imports: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
try:
    import mix_plan as mp
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified mix_plan model from {HERE}: {e}")

PANEL_VERSION = "0.1.0"
KEEP = "keep"
CANCEL = "cancel"
DISCARD = "discard"


class MixPlanPanelModel:
    """Pure-logic panel state over the verified MixPlanModel."""

    def __init__(self):
        self.model = mp.MixPlanModel()
        self._status_message = ""
        self._status_ok = None       # None = informational, True/False = result
        self._pending = None         # {"path": str} awaiting keep/cancel/discard
        self._input_errors = {}      # casefold track name -> last input error

    # ----- display state ---------------------------------------------------
    def session_info(self):
        """Validated session fields for display, or None when not VALID."""
        f = self.model.session_fields()
        return dict(f) if f is not None else None

    def rows(self):
        """Track rows: stable identity + original vs draft + changed flag."""
        return self.model.draft_rows()

    def dirty(self):
        return self.model.is_dirty()

    def changed_count(self):
        return sum(1 for r in self.rows() if r["changed"])

    def status(self):
        return {"message": self._status_message, "ok": self._status_ok}

    def pending_info(self):
        return dict(self._pending) if self._pending is not None else None

    def input_error(self, track):
        return self._input_errors.get(str(track).casefold())

    def _set_status(self, message, ok):
        self._status_message = message
        self._status_ok = ok

    def _find_row(self, track):
        rows = self.rows()
        if not rows:
            return None, "no validated session selected; select a session first"
        k = str(track).casefold()
        for r in rows:
            if r["name"].casefold() == k:
                return r, None
        return None, (f"unknown track {track!r}; valid tracks: "
                      f"{[r['name'] for r in rows]}")

    # ----- edits through panel inputs (validated; invalid stays unchanged) --
    def _apply_number_text(self, track, text, field, setter):
        row, err = self._find_row(track)
        if err:
            self._set_status(err, False)
            return {"ok": False, "error": err}
        key = row["name"].casefold()
        try:
            value = float(str(text).strip())
        except (ValueError, TypeError):
            msg = f"{field} input {text!r} is not a number; draft unchanged"
            self._input_errors[key] = msg
            self._set_status(msg, False)
            return {"ok": False, "error": msg}
        res = setter(row["name"], value)
        if not res.get("ok"):
            msg = str(res.get("error")) + "; draft unchanged"
            self._input_errors[key] = msg
            self._set_status(msg, False)
            return {"ok": False, "error": msg}
        self._input_errors.pop(key, None)
        self._set_status(f"{row['name']}: {field} draft set to {value} (unsaved editable draft)", True)
        return res

    def apply_gain_text(self, track, text):
        return self._apply_number_text(track, text, "gain_db", self.model.set_gain)

    def apply_pan_text(self, track, text):
        return self._apply_number_text(track, text, "pan", self.model.set_pan)

    def set_mute_value(self, track, value):
        row, err = self._find_row(track)
        if err:
            self._set_status(err, False)
            return {"ok": False, "error": err}
        res = self.model.set_mute(row["name"], bool(value))
        if res.get("ok"):
            self._set_status(f"{row['name']}: mute draft set to {bool(value)} (unsaved editable draft)", True)
        else:
            self._set_status(str(res.get("error")) + "; draft unchanged", False)
        return res

    def set_solo_value(self, track, value):
        row, err = self._find_row(track)
        if err:
            self._set_status(err, False)
            return {"ok": False, "error": err}
        res = self.model.set_solo(row["name"], bool(value))
        if res.get("ok"):
            self._set_status(f"{row['name']}: solo draft set to {bool(value)} (unsaved editable draft)", True)
        else:
            self._set_status(str(res.get("error")) + "; draft unchanged", False)
        return res

    def reset_track(self, track):
        row, err = self._find_row(track)
        if err:
            self._set_status(err, False)
            return {"ok": False, "error": err}
        res = self.model.reset_track(row["name"])
        if res.get("ok"):
            self._input_errors.pop(row["name"].casefold(), None)
            self._set_status(f"{row['name']}: draft reset to verified original values", True)
        return res

    def reset_all(self):
        res = self.model.reset_all()
        if res.get("ok"):
            self._input_errors.clear()
            self._set_status("all drafts reset to verified original values; selection unchanged", True)
        else:
            self._set_status(str(res.get("error")), False)
        return res

    # ----- deliberate selection change with unsaved-edits prompt ------------
    def request_select(self, path):
        """User asks to select a session. While the draft is dirty this NEVER
        changes the session or the draft: it stores a pending request and
        returns status 'prompt' for an explicit keep/cancel/discard choice."""
        if self._pending is not None:
            msg = ("a selection change is already awaiting keep/cancel/discard; "
                   "resolve it first")
            self._set_status(msg, False)
            return {"status": "busy", "error": msg}
        if self.model.is_dirty():
            self._pending = {"path": str(path)}
            msg = (f"unsaved draft edits exist ({self.changed_count()} changed track(s)); "
                   f"choose keep/cancel/discard before selecting: {path}")
            self._set_status(msg, None)
            return {"status": "prompt", "pending": dict(self._pending), "message": msg}
        res = self.model.select_package(path)
        if res.get("ok"):
            self._input_errors.clear()
            self._set_status(f"session selected: {path}", True)
            return {"status": "selected", "result": res}
        self._set_status("selection refused: " + str(res.get("error")), False)
        return {"status": "refused", "result": res}

    def resolve_pending(self, choice):
        """Explicit resolution of a pending selection change. Only 'discard'
        drops unsaved edits, and only because the user explicitly chose it."""
        if self._pending is None:
            return {"status": "no-pending",
                    "error": "no selection change is awaiting a decision"}
        path = self._pending["path"]
        if choice in (KEEP, CANCEL):
            self._pending = None
            msg = ("selection change cancelled; current session and unsaved draft "
                   "edits kept" if choice == KEEP else
                   "selection change cancelled; nothing changed (draft edits kept)")
            self._set_status(msg, True)
            return {"status": "aborted", "choice": choice, "message": msg}
        if choice == DISCARD:
            self._pending = None
            res = self.model.select_package(path)
            if res.get("ok"):
                self._input_errors.clear()
                msg = (f"unsaved draft edits discarded (explicit choice); "
                       f"new session selected: {path}")
                self._set_status(msg, True)
                return {"status": "selected", "choice": choice, "result": res, "message": msg}
            msg = ("discard chosen but the new selection failed validation: "
                   + str(res.get("error"))
                   + "; no new session selected (previous valid selection retained "
                     "internally for deliberate cancel-restore)")
            self._set_status(msg, False)
            return {"status": "refused", "choice": choice, "result": res, "message": msg}
        return {"status": "error",
                "error": f"unknown choice {choice!r}; use keep/cancel/discard"}

    def cancel_selection(self):
        """Deliberate selection cancel, delegated to the verified inspector
        discipline (revalidates on restore)."""
        res = self.model.cancel()
        if res.get("ok"):
            self._set_status(f"selection cancel processed; state {self.model.state}", True)
        else:
            self._set_status(str(res.get("error")), False)
        return res

    # ----- explicit export with truthful status ------------------------------
    def export_plan(self, out_path):
        """Explicit NEW mix-plan JSON export via the verified model. Status is
        set truthfully: success only when the model returned ok=True; every
        refusal (stale source, inside-source, existing destination, no valid
        selection) is shown with its real reason and ok=False."""
        res = self.model.export_plan(out_path)
        if res.get("ok"):
            self._set_status(
                f"MIX PLAN EXPORTED: {res['path']} ({res['bytes']} bytes, sha256 "
                f"{res['sha256'][:12]}...); reviewed manifest "
                f"{res['reviewed_manifest_sha256'][:12]}...; changed tracks "
                f"{res['changed_tracks']}/{res['tracks']}; metadata plan only - "
                f"no audio rendered or modified", True)
        else:
            self._set_status("export refused/failed: " + str(res.get("error")), False)
        return res
