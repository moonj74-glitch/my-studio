"""VCC-STUDIO-14 shared session selection coordinator (v0.1.0, candidate
bundle v1.3.0): pure-logic module, NO tkinter, fully headless-testable.

Purpose: v1.2's inspector/copy pane and Mix plan panel kept INDEPENDENT
selected sessions, so a user could accidentally copy or export a different
source from the one shown. This coordinator gives the combined tool ONE
shared current reviewed session: both panes always hold the same validated
package identity (resolved path + manifest sha256), and every selection
request - from either pane - goes through this coordinator.

The coordinator REUSES the existing validated models read-only (imported,
never modified or duplicated): CopyModel (inspector/copy pane) and
MixPlanPanelModel over MixPlanModel (mix pane), plus the verified
session_preview validation for read-only pre-validation of proposed
packages.

Selection semantics (explicit, documented):
- request_select() FIRST pre-validates the proposed package read-only. If it
  is unreadable/invalid: plain feedback, status refused, and the current
  valid selection and draft are PRESERVED - no success is claimed.
- Clicking the SAME reviewed session (same resolved path AND same manifest
  sha) changes NOTHING - the unsaved draft is never silently discarded.
- Same resolved path but a DIFFERENT manifest sha (source changed since
  review) ALWAYS prompts: deliberate revalidation is required.
- A different valid package while the mix draft is dirty prompts once
  (keep/cancel/discard); a second request while pending is refused as busy.
- A different valid package while clean switches BOTH panes together.
- resolve_pending("keep") / ("cancel"): abort the switch; current session
  and unsaved draft are preserved.
- resolve_pending("discard"): the ONLY choice that drops unsaved edits, and
  always explicit - the proposed package is RE-VALIDATED at decision time
  (deliberate revalidation), then the draft is reset and both panes switch
  together. If re-validation fails, the current session and draft are
  preserved with a truthful refusal.
- export_plan() / create_copy() / export_preview() carry a fail-closed
  identity guard: they refuse unless BOTH panes currently hold the shared
  reviewed identity, then delegate to the verified models (which re-validate
  the source at action time and refuse stale sources, inside-source paths
  and existing destinations). No auto copying; no output to the selected
  folder; no existing-destination writes.

Metadata tool only: no playback, DSP, host control, audio rendering, network
or screen control.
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
    import copy_model as cm
    import mix_plan_panel as pmp
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified pane models from {HERE}: {e}")

mp = pmp.mp          # the verified mix_plan module (read-only)
sp = mp.sp           # the verified session_preview module (read-only)
sm = mp.sm           # the verified session_manifest module (read-only)

COORDINATOR_VERSION = "0.1.0"
KEEP = "keep"
CANCEL = "cancel"
DISCARD = "discard"


class SharedSessionCoordinator:
    """One shared current reviewed session across the copy pane and the mix
    plan pane. Pure logic over the imported verified models."""

    def __init__(self):
        self.copy_pane = cm.CopyModel()          # inspector/copy pane model
        self.mix_pane = pmp.MixPlanPanelModel()  # mix plan pane model
        self._identity = None    # {"package": resolved str, "manifest_sha256": str}
        self._pending = None     # {"path", "from_pane", "reason", "proposed_sha"}
        self._status_message = ""
        self._status_ok = None

    # ----- shared display state ---------------------------------------------
    def identity(self):
        return dict(self._identity) if self._identity is not None else None

    def status(self):
        return {"message": self._status_message, "ok": self._status_ok}

    def pending_info(self):
        return dict(self._pending) if self._pending is not None else None

    def pane_identities(self):
        """Current identity as held by EACH pane (for consistency display and
        the fail-closed export/copy guard)."""
        out = {}
        cs = self.copy_pane.summary()
        out["copy_pane"] = ({"package": cs["package"], "manifest_sha256": cs["manifest_sha256"]}
                            if cs is not None else None)
        ms = self.mix_pane.session_info()
        out["mix_pane"] = ({"package": ms["package"], "manifest_sha256": ms["manifest_sha256"]}
                           if ms is not None else None)
        return out

    def panes_consistent(self):
        """True when both panes hold exactly the shared reviewed identity
        (resolved package path AND manifest sha - identical builds can share
        a manifest sha, so the path is compared too)."""
        if self._identity is None:
            return False
        panes = self.pane_identities()
        for pane in ("copy_pane", "mix_pane"):
            cur = panes[pane]
            if cur is None:
                return False
            if cur["manifest_sha256"] != self._identity["manifest_sha256"]:
                return False
            try:
                if str(Path(cur["package"]).resolve()) != self._identity["package"]:
                    return False
            except OSError:
                return False
        return True

    def mix_dirty(self):
        return self.mix_pane.dirty()

    def _set_status(self, message, ok):
        self._status_message = message
        self._status_ok = ok

    # ----- selection ----------------------------------------------------------
    def _propose(self, path):
        """Read-only pre-validation of a proposed package. Returns
        (summary, resolved_path) or (None, error_message)."""
        try:
            summary = sp.load_validated_summary(path)
        except (sm.ManifestError, OSError) as e:
            return None, str(e)
        return summary, str(Path(path).resolve())

    def request_select(self, path, from_pane="shared"):
        """Selection request from either pane (or the shared button). Both
        panes change together only after the exact chosen package validates."""
        if self._pending is not None:
            msg = ("a selection change is already awaiting keep/cancel/discard; "
                   "resolve it first")
            self._set_status(msg, False)
            return {"status": "busy", "error": msg}
        summary, resolved_or_err = self._propose(path)
        if summary is None:
            msg = (f"proposed package unreadable/invalid - current selection and "
                   f"draft preserved; nothing was selected: {resolved_or_err}")
            self._set_status(msg, False)
            return {"status": "refused", "error": msg}
        proposed = {"package": resolved_or_err, "manifest_sha256": summary["manifest_sha256"]}
        if self._identity is not None:
            if (proposed["package"] == self._identity["package"]
                    and proposed["manifest_sha256"] == self._identity["manifest_sha256"]):
                msg = ("same reviewed session already current; nothing changed "
                       "(unsaved draft preserved)")
                self._set_status(msg, None)
                return {"status": "same", "message": msg}
            if proposed["package"] == self._identity["package"]:
                # same path, changed source: deliberate revalidation required
                self._pending = {"path": str(path), "from_pane": from_pane,
                                 "reason": "source-changed",
                                 "proposed_sha": proposed["manifest_sha256"]}
                msg = ("source at the current path changed since review "
                       f"(reviewed {self._identity['manifest_sha256'][:12]}..., now "
                       f"{proposed['manifest_sha256'][:12]}...); deliberate "
                       "revalidation required - choose keep/cancel/discard")
                self._set_status(msg, None)
                return {"status": "prompt", "pending": dict(self._pending), "message": msg}
        if self.mix_dirty():
            self._pending = {"path": str(path), "from_pane": from_pane,
                             "reason": "unsaved-draft",
                             "proposed_sha": proposed["manifest_sha256"]}
            msg = (f"unsaved mix plan draft exists ({self.mix_pane.changed_count()} "
                   f"changed track(s)); choose keep/cancel/discard before switching "
                   f"both panes to: {path}")
            self._set_status(msg, None)
            return {"status": "prompt", "pending": dict(self._pending), "message": msg}
        return self._switch(path, proposed, from_pane, discarded=False)

    def _switch(self, path, proposed, from_pane, discarded):
        """Switch BOTH panes to the proposed (already validated) package."""
        res_copy = self.copy_pane.select_package(path)
        if not res_copy.get("ok"):
            self._identity = None  # fail closed
            msg = ("copy pane refused the switch: " + str(res_copy.get("error"))
                   + "; shared identity cleared - re-select deliberately")
            self._set_status(msg, False)
            return {"status": "refused", "error": msg}
        if discarded:
            # explicit discard: reset the mix draft BEFORE selecting so the
            # panel's own clean-select path applies (no double prompt)
            self.mix_pane.reset_all()
        res_mix = self.mix_pane.request_select(path)
        if res_mix.get("status") != "selected":
            self._identity = None  # fail closed
            msg = ("mix pane refused the switch: "
                   + str(res_mix.get("error") or res_mix.get("message"))
                   + "; shared identity cleared - re-select deliberately")
            self._set_status(msg, False)
            return {"status": "refused", "error": msg}
        # verify both panes now hold the proposed identity (path AND sha)
        panes = self.pane_identities()
        for pane in ("copy_pane", "mix_pane"):
            cur = panes[pane]
            if (cur is None
                    or cur["manifest_sha256"] != proposed["manifest_sha256"]
                    or str(Path(cur["package"]).resolve()) != proposed["package"]):
                self._identity = None  # fail closed
                msg = (f"{pane} does not hold the proposed identity after switch; "
                       "shared identity cleared - re-select deliberately")
                self._set_status(msg, False)
                return {"status": "refused", "error": msg}
        self._identity = proposed
        note = "unsaved draft edits discarded (explicit choice); " if discarded else ""
        msg = (f"{note}both panes switched together to the shared reviewed session: "
               f"{proposed['package']} (manifest {proposed['manifest_sha256'][:12]}..., "
               f"requested from {from_pane})")
        self._set_status(msg, True)
        return {"status": "selected", "identity": dict(proposed), "message": msg}

    def resolve_pending(self, choice):
        """Explicit resolution of a pending switch. Only 'discard' drops
        unsaved edits, and only after re-validating the proposed package."""
        if self._pending is None:
            return {"status": "no-pending",
                    "error": "no selection change is awaiting a decision"}
        pend = self._pending
        if choice in (KEEP, CANCEL):
            self._pending = None
            msg = ("selection change cancelled; current shared session and "
                   "unsaved draft preserved" if choice == KEEP else
                   "selection change cancelled; nothing changed (draft preserved)")
            self._set_status(msg, True)
            return {"status": "aborted", "choice": choice, "message": msg}
        if choice == DISCARD:
            self._pending = None
            # deliberate revalidation at decision time
            summary, resolved_or_err = self._propose(pend["path"])
            if summary is None:
                msg = ("discard chosen but the proposed package no longer validates: "
                       + resolved_or_err
                       + "; current shared session and draft preserved")
                self._set_status(msg, False)
                return {"status": "refused", "choice": choice, "message": msg}
            proposed = {"package": resolved_or_err,
                        "manifest_sha256": summary["manifest_sha256"]}
            return self._switch(pend["path"], proposed, pend.get("from_pane", "shared"),
                                discarded=True)
        return {"status": "error",
                "error": f"unknown choice {choice!r}; use keep/cancel/discard"}

    # ----- guarded actions bound to the shared reviewed source ----------------
    def _guard(self, action):
        if self._identity is None:
            self._set_status(f"{action} refused: no shared reviewed session; "
                             "select one first", False)
            return False
        if not self.panes_consistent():
            self._identity = None
            self._set_status(f"{action} refused: pane identities do not match the "
                             "shared reviewed session; shared identity cleared - "
                             "re-select deliberately", False)
            return False
        return True

    def export_plan(self, out_path):
        """Explicit NEW mix-plan JSON export, bound to the shared reviewed
        source (fail-closed identity guard, then the verified model's own
        stale-source/inside-source/existing-destination refusals)."""
        if not self._guard("mix plan export"):
            return {"ok": False, "error": self._status_message}
        res = self.mix_pane.export_plan(out_path)
        if res.get("ok"):
            self._set_status("mix plan exported from the shared reviewed source: "
                             + str(res.get("path")), True)
        else:
            self._set_status("mix plan export refused/failed: "
                             + str(res.get("error")), False)
        return res

    def create_copy(self, dest):
        """Explicit verified session copy, bound to the shared reviewed source."""
        if not self._guard("verified copy"):
            return {"ok": False, "error": self._status_message}
        res = self.copy_pane.create_verified_copy(dest)
        if res.get("ok"):
            self._set_status("verified copy created from the shared reviewed source: "
                             + str(res.get("destination")), True)
        else:
            self._set_status("verified copy refused/failed: "
                             + str(res.get("error")), False)
        return res

    def export_preview(self, out_path):
        """Explicit NEW HTML preview, bound to the shared reviewed source."""
        if not self._guard("preview export"):
            return {"ok": False, "error": self._status_message}
        res = self.copy_pane.export_preview(out_path)
        if res.get("ok"):
            self._set_status("preview exported from the shared reviewed source: "
                             + str(res.get("path")), True)
        else:
            self._set_status("preview export refused/failed: "
                             + str(res.get("error")), False)
        return res
