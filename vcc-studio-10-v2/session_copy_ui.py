"""VCC-STUDIO-10 session copy UI: the existing inspector (imported READ-ONLY
from vcc-studio-09-v2) plus an explicit "Create verified session copy..."
action. tkinter stdlib only; attaches to NO host, socket or mixer.

The copy flow: user picks a parent location and a NEW folder name, sees the
visible source/destination, and must explicitly confirm; cancel (dialog
dismissed or confirmation declined) leaves all data and the selection
unchanged. The button is enabled only when a validated session is shown.
Success is reported only with a verified destination and preserved source;
the original selection is retained (the copy is not auto-opened). Refusals
and failures are shown truthfully in the status line.

Run:  py -3 session_copy_ui.py                 (normal desktop window)
      py -3 session_copy_ui.py --smoke <pkg>   (withdrawn/headless
                                                construction smoke only;
                                                does NOT claim any visible
                                                rendering was inspected)
"""
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path

sys.dont_write_bytecode = True  # read-only imports: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
IM_DIR = HERE.parent / "vcc-studio-09-v2"
for p in (str(HERE), str(IM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import session_inspector as si      # the tested inspector UI (read-only import)
import inspector_model as im         # the tested v0.2.0 model (read-only import)
import copy_model as cm              # this candidate's pure-logic copy model

COPY_LIMITATION_TEXT = (
    "Verified session copy: a safe local portable copy, NOT a real DAW import. "
    "The source package is read-only; the destination must be a NEW folder "
    "outside the source; existing destinations are refused and preserved. The "
    "source is revalidated against the reviewed snapshot before copying; if it "
    "changed, the copy is refused with a reselect/review prompt. Success is "
    "reported only with a verified destination and preserved source; the "
    "original selection is retained."
)


class CopyInspectorUI(si.InspectorUI):
    """Extends the tested inspector UI with the explicit copy action.
    `model` is a CopyModel (delegates the inspector interface)."""

    def __init__(self, root, model):
        super().__init__(root, model)
        cf = ttk.LabelFrame(root, text="Verified session copy (explicit action; source read-only)")
        cf.pack(fill="x", padx=8, pady=6)
        self.copy_dest_var = tk.StringVar(value="no destination chosen")
        ttk.Label(cf, textvariable=self.copy_dest_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.copy_button = ttk.Button(cf, text="Create verified session copy...",
                                      command=self._copy)
        self.copy_button.pack(side="left", padx=6, pady=4)
        self.copy_status_var = tk.StringVar(value="")
        ttk.Label(cf, textvariable=self.copy_status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        ttk.Label(cf, text=COPY_LIMITATION_TEXT, wraplength=940, justify="left",
                  foreground="#444444").pack(fill="x", padx=6, pady=2)
        self.refresh()

    def refresh(self):
        super().refresh()
        # guard: super().__init__ calls refresh before copy_button exists
        if hasattr(self, "copy_button"):
            state = self.model.state
            self.copy_button.state(["!disabled"] if state == im.VALID else ["disabled"])

    def _copy(self):
        if self.model.state != im.VALID:
            self.refresh()
            return
        src = self.model.summary()["package"]
        parent = filedialog.askdirectory(
            parent=self.root, title="Choose parent location for the NEW copy folder")
        if not parent:
            return  # cancel: nothing changes
        name = simpledialog.askstring(
            "New copy folder",
            "Name for the NEW destination folder (must not already exist):",
            parent=self.root)
        if not name:
            return  # cancel: nothing changes
        dest = str(Path(parent) / name)
        self.copy_dest_var.set(f"source (read-only): {src}   ->   destination (NEW): {dest}")
        ok = messagebox.askyesno(
            "Confirm verified session copy",
            f"Source (read-only):\n{src}\n\nDestination (NEW folder):\n{dest}\n\n"
            "Create the verified session copy?",
            parent=self.root)
        if not ok:
            self.model.cancel_copy()
            self.copy_status_var.set("Copy cancelled; selection and data unchanged.")
            self.copy_dest_var.set("no destination chosen")
            return
        result = self.model.create_verified_copy(dest)
        if result.get("ok"):
            self.copy_status_var.set(
                f"VERIFIED COPY CREATED: {result['destination']} "
                f"({result['stems_copied']} stems; destination verified; source preserved). "
                "Original selection retained.")
        else:
            self.copy_status_var.set("Copy refused/failed: " + result.get("error", "unknown"))
        self.refresh()


def smoke(pkg_arg):
    """Withdrawn/headless construction smoke: builds the real extended UI
    against a withdrawn root (no window shown), drives the CopyModel through
    NO_SELECTION/VALID, performs a real verified copy to a NEW temp
    destination outside the source, and checks widget configuration and
    status text. Does NOT inspect visible rendering and says so."""
    import tempfile
    try:
        root = tk.Tk()
    except Exception as e:
        print(f"SMOKE UNAVAILABLE: cannot create a tkinter root: {e}")
        print("No visible UI is claimed; only the headless model tests ran.")
        return 2
    try:
        root.withdraw()
        model = cm.CopyModel()
        ui = CopyInspectorUI(root, model)
        root.update_idletasks()
        checks = []
        checks.append(("initial copy button disabled", "disabled" in ui.copy_button.state()))
        model.select_package(pkg_arg)
        ui.refresh()
        root.update_idletasks()
        checks.append(("VALID: copy button enabled", "disabled" not in ui.copy_button.state()))
        # real verified copy to a NEW temp destination outside the source
        tmp = Path(tempfile.mkdtemp(prefix="vcc-studio-10-smoke-"))
        dest = tmp / "copy-dest"
        result = model.create_verified_copy(dest)
        checks.append(("verified copy succeeded", bool(result.get("ok"))))
        checks.append(("destination verified", bool(result.get("destination_verified"))))
        checks.append(("source preserved", bool(result.get("original_package_preserved"))))
        checks.append(("selection retained", Path(result.get("selection_retained") or "") == Path(pkg_arg)))
        checks.append(("dest manifest matches source",
                       (dest / im.sm.MANIFEST_NAME).read_bytes()
                       == (Path(pkg_arg) / im.sm.MANIFEST_NAME).read_bytes()))
        # cancel leaves everything unchanged
        before = model.summary()["manifest_sha256"]
        model.cancel_copy()
        checks.append(("cancel keeps selection", model.summary()["manifest_sha256"] == before))
        # existing destination refused
        res2 = model.create_verified_copy(dest)
        checks.append(("existing destination refused", not res2.get("ok")))
        # inside-source destination refused
        res3 = model.create_verified_copy(Path(pkg_arg) / "inside-copy")
        checks.append(("inside-source destination refused", not res3.get("ok")))
        checks.append(("inside-source nothing created", not (Path(pkg_arg) / "inside-copy").exists()))
        ok = all(c[1] for c in checks)
        for name, passed in checks:
            print(("PASS " if passed else "FAIL ") + name)
        print("SMOKE RESULT: " + ("PASS" if ok else "FAIL"))
        print("Note: withdrawn construction smoke only; no visible rendering was inspected or claimed.")
        return 0 if ok else 1
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def main(argv):
    if "--smoke" in argv:
        i = argv.index("--smoke")
        pkg = argv[i + 1] if i + 1 < len(argv) else None
        if not pkg:
            print("usage: py -3 session_copy_ui.py --smoke <package_dir>", file=sys.stderr)
            return 2
        return smoke(pkg)
    root = tk.Tk()
    model = cm.CopyModel()
    CopyInspectorUI(root, model)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
