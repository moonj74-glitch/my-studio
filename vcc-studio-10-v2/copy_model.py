"""VCC-STUDIO-10-v2 copy model (v0.2.0): pure-logic "Create verified session
copy" action for the local Studio session inspector. NO tkinter in this
module, so the whole copy flow is testable headless.

v0.2.0 repairs (VCC-STUDIO-10-v2 job, confirmed session-copy identity):
1. create_verified_copy passes the reviewed snapshot's manifest sha as
   expected_manifest_sha256 to the ISOLATED SUCCESSOR engine
   (session_manifest_v2.py in this directory: the tested vcc-studio-07-v2
   restore engine plus one narrow, backward-compatible optional
   expected-identity binding, diff-verified confined). The engine confirms
   the captured source manifest identity equals the reviewed identity BEFORE
   creating the destination, so an ordinary source revision at the copy
   boundary is refused and no new/unreviewed source can be copied under the
   existing confirmation.
2. Success is claimed ONLY when the returned contract actually verifies:
   engine ok, destination verified (restored_verify.ok), original
   preservation, snapshot identity equal to the reviewed sha,
   snapshot_matches_expected true, plus an independent read-only re-check
   that the destination manifest sha equals the reviewed sha. Any contract
   mismatch -> truthful failure status, no misleading count; nothing is
   deleted that was not created by that attempt.

Read-only reuse discipline (no duplicate validation or copy engine):
- the tested vcc-studio-09-v2 inspector model v0.2.0 is IMPORTED read-only
  (sys.path insert, sys.dont_write_bytecode=True) and provides the selection/
  validation state (itself importing the vcc-studio-08-v2 preview v0.2.0 and
  the vcc-studio-07-v2 manifest v1.2.0 read-only);
- the copy itself is delegated to the isolated successor engine
  (session_manifest_v2.py in this directory: the tested vcc-studio-07-v2
  restore_package plus the narrow optional expected-identity binding;
  verify-first, coherent snapshot capture, exclusive writes, staged
  verification, originals-unchanged claim, truthful cleanup,
  existing-destination refusal).

The explicit action create_verified_copy(dest):
  (a) requires a VALID current selection (no action without it);
  (b) refuses an EXISTING destination (contents preserved);
  (c) refuses a destination ANYWHERE INSIDE the selected source package
      (resolved-path check; the source is read-only);
  (d) revalidates READ-ONLY that the selected source still matches the
      reviewed snapshot (fresh imported validation + manifest-sha comparison
      with the cached summary); ordinary revision since selection -> clear
      refusal prompting reselect/review;
  (e) delegates to sm.restore_package and reports success ONLY with the
      verified destination and preserved source;
  (f) retains the original selection (the new copy is NOT auto-opened);
  (g) on failure returns a clear truthful error with NO misleading copy
      count (no stems_restored/success fields on failure).
cancel_copy() leaves all data and selection unchanged. Nothing happens
unless create_verified_copy is explicitly called.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # read-only import: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
IM_DIR = HERE.parent / "vcc-studio-09-v2"
if str(IM_DIR) not in sys.path:
    sys.path.insert(0, str(IM_DIR))
try:
    import inspector_model as im
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the tested v0.2.0 inspector model from {IM_DIR}: {e}")

sm = im.sm  # the verified v1.2.0 manifest module (imported read-only, via im)
sp = im.sp  # the verified v0.2.0 preview module (imported read-only, via im)

# VCC-STUDIO-10-v2: the isolated successor copy of the tested restore engine
# (vcc-studio-07-v2 session_manifest v1.2.0 + one narrow, backward-compatible
# optional expected-identity binding), imported from THIS directory; shared
# prior sources are untouched.
try:
    import session_manifest_v2 as smv
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the isolated successor engine from {HERE}: {e}")

COPY_VERSION = "0.2.0"


class CopyModel:
    """Wraps the tested inspector model (delegation) and adds the explicit
    verified-copy action. The inspector interface (state, summary, fields,
    rows, select/cancel/export) is delegated unchanged so the existing UI
    keeps working against this model."""

    def __init__(self, inspector=None):
        self.inspector = inspector if inspector is not None else im.InspectorModel()
        self.last_copy_result = None

    # ----- delegated inspector interface ------------------------------------
    @property
    def state(self):
        return self.inspector.state

    @property
    def state_label(self):
        return self.inspector.state_label

    @property
    def error(self):
        return self.inspector.error

    def summary(self):
        return self.inspector.summary()

    def session_fields(self):
        return self.inspector.session_fields()

    def display_rows(self):
        return self.inspector.display_rows()

    def select_package(self, package_dir):
        return self.inspector.select_package(package_dir)

    def cancel(self):
        return self.inspector.cancel()

    def export_preview(self, out_path):
        return self.inspector.export_preview(out_path)

    # ----- explicit verified-copy action -------------------------------------
    def cancel_copy(self):
        """Cancel the copy action: leaves ALL data and the selection
        unchanged (no destination is created, no state is touched)."""
        return {"ok": True, "cancelled": True, "state": self.inspector.state,
                "note": "copy cancelled; selection and data unchanged"}

    def create_verified_copy(self, dest_dir):
        """EXPLICIT user-confirmed action: create a verified portable session
        copy of the currently selected (VALID) package at a NEW destination
        folder OUTSIDE the source. See module docstring for (a)-(g)."""
        insp = self.inspector
        if insp.state != im.VALID or insp.summary() is None:
            return {"ok": False,
                    "error": "no validated session selected; nothing copied",
                    "state": insp.state}
        summary = insp.summary()
        pkg = Path(summary["package"])
        dest = Path(dest_dir)
        # (b) existing destination refused (contents preserved)
        if dest.exists():
            return {"ok": False,
                    "error": f"refusing to use existing destination (contents preserved): {dest}",
                    "state": insp.state}
        # (c) destination anywhere inside the selected source refused
        pkg_resolved = pkg.resolve()
        dest_resolved = dest.resolve()
        if dest_resolved == pkg_resolved or pkg_resolved in dest_resolved.parents:
            return {"ok": False,
                    "error": ("refusing to copy inside the selected source package "
                              "(source is read-only): " + str(dest)),
                    "state": insp.state}
        # (d) revalidate read-only against the reviewed snapshot
        try:
            fresh = sp.load_validated_summary(pkg)
        except (sm.ManifestError, OSError) as e:
            return {"ok": False,
                    "error": ("source no longer validates since review; copy NOT "
                              "performed - reselect/review the package again: " + str(e)),
                    "state": insp.state}
        if fresh["manifest_sha256"] != summary["manifest_sha256"]:
            return {"ok": False,
                    "error": ("source metadata changed since review; copy NOT "
                              "performed - reselect/review the package again"),
                    "state": insp.state}
        # (e) delegate to the isolated successor engine, binding the copy to the
        # user-reviewed manifest identity (VCC-STUDIO-10-v2 repair 1): the engine
        # confirms the captured source manifest equals the reviewed identity
        # BEFORE creating the destination, so an ordinary revision at the copy
        # boundary is refused and no new/unreviewed source can be copied under
        # the existing confirmation.
        expected_sha = summary["manifest_sha256"]
        try:
            result = smv.restore_package(pkg, dest, expected_manifest_sha256=expected_sha)
        except (sm.ManifestError, smv.ManifestError, OSError) as e:
            # (g) truthful failure: clear error, NO misleading copy count
            self.last_copy_result = {"ok": False, "error": str(e), "state": insp.state}
            return {"ok": False,
                    "error": "verified copy failed: " + str(e),
                    "state": insp.state}
        # (f) VCC-STUDIO-10-v2 repair 2: claim success ONLY when the returned
        # contract actually verifies - engine ok, destination verified, original
        # preserved, snapshot identity equal to the reviewed sha, plus an
        # independent read-only re-check of the destination manifest. Any
        # contract mismatch -> truthful failure status, no misleading count;
        # nothing is deleted that was not created by this attempt.
        contract_problems = []
        if result.get("ok") is not True:
            contract_problems.append("engine did not report ok")
        if result.get("restored_verify", {}).get("ok") is not True:
            contract_problems.append("destination verification not reported ok")
        if result.get("original_package_preserved") is not True:
            contract_problems.append("original preservation not reported")
        if result.get("snapshot_manifest_sha256") != expected_sha:
            contract_problems.append("snapshot identity differs from the reviewed manifest")
        if result.get("snapshot_matches_expected") is not True:
            contract_problems.append("snapshot_matches_expected not true")
        try:
            dest_manifest_sha = smv.sha256_file(dest / smv.MANIFEST_NAME)
        except OSError as e:
            dest_manifest_sha = None
            contract_problems.append(f"destination manifest unreadable: {e}")
        if dest_manifest_sha is not None and dest_manifest_sha != expected_sha:
            contract_problems.append("destination manifest identity differs from the reviewed manifest")
        if contract_problems:
            msg = ("copy result contract mismatch; no success claimed: "
                   + "; ".join(contract_problems))
            self.last_copy_result = {"ok": False, "error": msg, "state": insp.state}
            return {"ok": False, "error": msg, "state": insp.state}
        # success only with verified destination + preserved source + exact
        # reviewed snapshot; original selection retained (not auto-opened)
        self.last_copy_result = {
            "ok": True,
            "status": result.get("status"),
            "source_package": result.get("source_package"),
            "destination": result.get("destination"),
            "snapshot_manifest_sha256": result.get("snapshot_manifest_sha256"),
            "expected_manifest_sha256": expected_sha,
            "snapshot_matches_expected": True,
            "stems_copied": result.get("stems_restored"),
            "destination_verified": result.get("restored_verify", {}).get("ok", False),
            "original_package_preserved": result.get("original_package_preserved", False),
            "state": insp.state,
            "selection_retained": insp.summary()["package"] if insp.summary() else None,
        }
        return self.last_copy_result
