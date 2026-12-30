"""VCC-STUDIO-09 local Studio session inspector UI (tkinter, stdlib only).

Read-only graphical preview of a validated session package, combining the
verified vcc-studio-08-v2 preview (imported read-only through
inspector_model) with a simple desktop workflow. Style follows the
vcc-studio-02-v2 tkinter/mixer UI, but this inspector attaches to NO host,
NO socket and NO mixer: it only displays validated metadata.

Layout: "Open session preview..." (user selects a folder), Cancel, a clearly
marked validation outcome, session tempo/rate/duration, a track list with
frame/time offsets and gain/pan/mute/solo, and an explicit "Create new
preview file..." action (optional; refuses an existing path; enabled only
when a validated session is shown). No edits, no writes to the selected
folder, no playback, no host import, no hidden upload, no overwrites.

Run:  py -3 session_inspector.py            (normal desktop window)
      py -3 session_inspector.py --smoke    (withdrawn/headless construction
                                             smoke only; does NOT claim any
                                             visible rendering was inspected)
"""
import sys
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import inspector_model as im

LIMITATION_TEXT = (
    "Read-only inspector: no playback or sound, no edits, no writes to the "
    "selected folder, no host/DAW import, no network, no upload. Only "
    "metadata validated by the imported vcc-studio-08-v2 v0.2.0 preview "
    "(itself using the vcc-studio-07-v2 v1.2.0 manifest validation) is shown. "
    "An invalid selection is marked INVALID and is never shown as verified "
    "data; Cancel keeps any previous valid preview."
)

STATE_COLORS = {
    im.NO_SELECTION: "#666666",
    im.VALID: "#1a7a34",
    im.INVALID: "#b00020",
}


class InspectorUI:
    def __init__(self, root, model):
        self.root = root
        self.model = model
        root.title("VCC Studio session inspector (read-only preview)")
        root.geometry("980x560")

        top = ttk.Frame(root)
        top.pack(fill="x", padx=8, pady=6)
        ttk.Button(top, text="Open session preview...", command=self._open).pack(side="left", padx=4)
        ttk.Button(top, text="Cancel", command=self._cancel).pack(side="left", padx=4)
        self.export_button = ttk.Button(top, text="Create new preview file...", command=self._export)
        self.export_button.pack(side="left", padx=4)

        self.status_var = tk.StringVar()
        self.status = ttk.Label(root, textvariable=self.status_var, foreground=STATE_COLORS[im.NO_SELECTION],
                                wraplength=940, justify="left")
        self.status.pack(fill="x", padx=8, pady=4)

        sf = ttk.LabelFrame(root, text="Session (validated metadata only)")
        sf.pack(fill="x", padx=8, pady=6)
        self.session_var = tk.StringVar(value="no session selected")
        ttk.Label(sf, textvariable=self.session_var, wraplength=940, justify="left").pack(fill="x", padx=6, pady=4)

        tf = ttk.LabelFrame(root, text="Tracks (frame/time offset, gain/pan/mute/solo)")
        tf.pack(fill="both", expand=True, padx=8, pady=6)
        cols = ("name", "start_frame", "start_text", "frames", "length_text", "gain_db", "pan", "mute", "solo")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", height=10)
        headings = {"name": "Track", "start_frame": "Start frame", "start_text": "Start (time)",
                    "frames": "Frames", "length_text": "Length (time)", "gain_db": "Gain dB",
                    "pan": "Pan", "mute": "Mute", "solo": "Solo"}
        widths = {"name": 160, "start_frame": 90, "start_text": 100, "frames": 90,
                  "length_text": 100, "gain_db": 70, "pan": 60, "mute": 60, "solo": 60}
        for c in cols:
            self.tree.heading(c, text=headings[c])
            self.tree.column(c, width=widths[c], anchor="w")
        self.tree.pack(fill="both", expand=True, padx=6, pady=4)

        ttk.Label(root, text=LIMITATION_TEXT, wraplength=940, justify="left",
                  foreground="#444444").pack(fill="x", padx=8, pady=6)

        self.refresh()

    # ----- actions ---------------------------------------------------------
    def _open(self):
        path = filedialog.askdirectory(parent=self.root, title="Open session preview (folder)")
        if not path:
            return  # user cancelled the dialog: model untouched
        self.model.select_package(path)
        self.refresh()

    def _cancel(self):
        self.model.cancel()
        self.refresh()

    def _export(self):
        if self.model.state != im.VALID:
            self.refresh()
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Create NEW preview file (existing paths are refused)",
            defaultextension=".html", filetypes=[("HTML", "*.html")])
        if not path:
            return
        result = self.model.export_preview(path)
        self.refresh()
        if result.get("ok"):
            self.status_var.set(f"Created new preview file: {result['path']} ({result['bytes']} bytes)")
        else:
            self.status_var.set("Export refused/failed: " + result.get("error", "unknown"))

    # ----- rendering --------------------------------------------------------
    def refresh(self):
        state = self.model.state
        self.status_var.set(self.model.state_label
                            + ("" if state != im.INVALID else ": " + (self.model.error or "")))
        self.status.configure(foreground=STATE_COLORS[state])
        fields = self.model.session_fields()
        if fields is None:
            self.session_var.set("no session selected" if state == im.NO_SELECTION
                                 else "invalid selection - no verified data shown")
        else:
            self.session_var.set(
                f"{fields['format']} v{fields['manifest_version']} | "
                f"tempo {fields['tempo_bpm']} BPM | {fields['sample_rate']} Hz | "
                f"duration {fields['duration_text']} ({fields['duration_frames']} frames) | "
                f"stems verified {fields['stems_verified']} | "
                f"manifest sha256 {fields['manifest_sha256'][:16]}... | "
                f"package {fields['package']}")
        self.tree.delete(*self.tree.get_children())
        for row in self.model.display_rows():
            self.tree.insert("", "end", values=(
                row["name"], row["start_frame"], row["start_text"], row["frames"],
                row["length_text"], row["gain_db"], row["pan"],
                "MUTED" if row["mute"] else "", "SOLO" if row["solo"] else ""))
        # explicit export action only exists for a validated session
        self.export_button.state(["!disabled"] if state == im.VALID else ["disabled"])


def smoke():
    """Withdrawn/headless construction smoke. Builds the real UI against a
    withdrawn root (no window is shown), drives the model through
    NO_SELECTION/VALID/INVALID states, and checks widget configuration.
    This does NOT inspect visible rendering and says so."""
    try:
        root = tk.Tk()
    except Exception as e:
        print(f"SMOKE UNAVAILABLE: cannot create a tkinter root: {e}")
        print("No visible UI is claimed; only the headless model tests ran.")
        return 2
    try:
        root.withdraw()
        model = im.InspectorModel()
        ui = InspectorUI(root, model)
        root.update_idletasks()
        checks = []
        checks.append(("initial NO_SELECTION status", "No session selected" in ui.status_var.get()))
        checks.append(("initial export disabled", "disabled" in ui.export_button.state()))
        checks.append(("initial track list empty", len(ui.tree.get_children()) == 0))
        # valid package
        pkg = Path(sys.argv[2]) if len(sys.argv) > 2 else None
        if pkg is not None:
            model.select_package(pkg)
            ui.refresh()
            root.update_idletasks()
            checks.append(("VALID status shown", ui.model.state == im.VALID))
            checks.append(("export enabled when VALID", "disabled" not in ui.export_button.state()))
            checks.append(("track rows shown", len(ui.tree.get_children()) == len(model.display_rows())))
            # invalid selection marks INVALID and hides verified data
            model.select_package(pkg / "does-not-exist")
            ui.refresh()
            root.update_idletasks()
            checks.append(("INVALID marked", "INVALID" in ui.status_var.get()))
            checks.append(("no verified data when INVALID", len(ui.tree.get_children()) == 0))
            checks.append(("export disabled when INVALID", "disabled" in ui.export_button.state()))
            # cancel restores previous valid state
            model.cancel()
            ui.refresh()
            root.update_idletasks()
            checks.append(("cancel restores VALID", ui.model.state == im.VALID))
            checks.append(("cancel restores rows", len(ui.tree.get_children()) > 0))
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
        return smoke()
    root = tk.Tk()
    model = im.InspectorModel()
    InspectorUI(root, model)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
