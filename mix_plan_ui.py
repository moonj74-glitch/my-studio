"""VCC-STUDIO-13 Tk "Mix plan" panel VIEW (candidate bundle v1.2.0): a thin
tkinter widget layer over the pure-logic mix_plan_panel.MixPlanPanelModel,
which wraps the already verified mix_plan.MixPlanModel. tkinter stdlib only;
attaches to NO host, socket, mixer or audio device.

The panel shows the selected session and, per track, the VERIFIED ORIGINAL
values vs the current unsaved DRAFT values side by side, with labeled
gain/pan entries, mute/solo checkbuttons, per-track Apply and Reset, global
Reset all, and an explicit "Export mix plan..." action (NEW JSON file only).
The unsaved-draft state and changed-track count are always displayed.
A deliberate selection change while the draft is dirty shows a
keep/cancel/discard prompt; no choice is ever made silently and only an
explicit "Discard" drops unsaved edits. Validation errors and export
refusals (stale source, inside-source, existing destination) are shown
truthfully in the status line - success is shown only on real success.

Metadata plan only: NO playback, NO DSP, NO host control, NO audio
rendering. The selected package is read-only.

Run:  py -3 mix_plan_ui.py                 (normal desktop window)
      py -3 mix_plan_ui.py --smoke <pkg>   (narrow withdrawn/headless
                                            construction smoke only; does
                                            NOT claim visible rendering was
                                            inspected; no screen control)
"""
import sys
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path

sys.dont_write_bytecode = True  # read-only imports: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE / "vcc-studio-09-v2")):
    if p not in sys.path:
        sys.path.insert(0, p)

import mix_plan_panel as pmp   # the pure-logic panel model (no tkinter inside)

MIX_LIMITATION_TEXT = (
    "Mix plan draft: metadata only - NOT a DAW, NOT an audio mix. No playback, "
    "no DSP, no host control, no audio rendering. The selected package is "
    "read-only; export writes a NEW mix-settings JSON outside the source and "
    "refuses stale sources, inside-source paths and existing destinations. "
    "Original (verified) values are never overwritten; the draft is unsaved "
    "until you explicitly export. Selection changes with unsaved edits prompt "
    "keep/cancel/discard - nothing is dropped silently."
)


class MixPlanPanel:
    """Tk view for MixPlanPanelModel. `panel` is a MixPlanPanelModel."""

    def __init__(self, root, panel):
        self.root = root
        self.panel = panel
        outer = ttk.LabelFrame(
            root, text="Mix plan draft (metadata only; source read-only; no playback/DSP/host)")
        outer.pack(fill="x", padx=8, pady=6)
        self.outer = outer

        self.session_var = tk.StringVar(value="no session selected")
        ttk.Label(outer, textvariable=self.session_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)

        btn_row = ttk.Frame(outer)
        btn_row.pack(fill="x", padx=6, pady=2)
        self.select_button = ttk.Button(btn_row, text="Select session...",
                                        command=self._select)
        self.select_button.pack(side="left", padx=4)
        self.reset_all_button = ttk.Button(btn_row, text="Reset all drafts",
                                           command=self._reset_all)
        self.reset_all_button.pack(side="left", padx=4)
        self.export_button = ttk.Button(btn_row, text="Export mix plan...",
                                        command=self._export)
        self.export_button.pack(side="left", padx=4)

        self.tracks_frame = ttk.Frame(outer)
        self.tracks_frame.pack(fill="x", padx=6, pady=2)
        self.track_widgets = []

        self.dirty_var = tk.StringVar(value="unsaved draft: False | changed tracks: 0")
        ttk.Label(outer, textvariable=self.dirty_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.status_var = tk.StringVar(value="")
        ttk.Label(outer, textvariable=self.status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)

        # pending keep/cancel/discard prompt (hidden unless a switch is pending)
        self.pending_frame = ttk.LabelFrame(outer, text="Unsaved edits - choose explicitly")
        self.pending_var = tk.StringVar(value="")
        ttk.Label(self.pending_frame, textvariable=self.pending_var,
                  wraplength=940, justify="left").pack(fill="x", padx=6, pady=2)
        proow = ttk.Frame(self.pending_frame)
        proow.pack(fill="x", padx=6, pady=2)
        self.keep_button = ttk.Button(proow, text="Keep (stay, keep edits)",
                                      command=lambda: self._resolve("keep"))
        self.keep_button.pack(side="left", padx=4)
        self.cancel_button = ttk.Button(proow, text="Cancel (abort switch)",
                                        command=lambda: self._resolve("cancel"))
        self.cancel_button.pack(side="left", padx=4)
        self.discard_button = ttk.Button(proow, text="Discard (drop edits, switch)",
                                         command=lambda: self._resolve("discard"))
        self.discard_button.pack(side="left", padx=4)

        ttk.Label(outer, text=MIX_LIMITATION_TEXT, wraplength=940, justify="left",
                  foreground="#444444").pack(fill="x", padx=6, pady=2)
        self.refresh()

    # ----- event handlers (thin: delegate to the panel model) ----------------
    def _select(self):
        path = filedialog.askdirectory(parent=self.root, title="Select a session package folder")
        if not path:
            return  # cancel: nothing changes
        self.panel.request_select(path)
        self.refresh()

    def _resolve(self, choice):
        self.panel.resolve_pending(choice)
        self.refresh()

    def _reset_all(self):
        self.panel.reset_all()
        self.refresh()

    def _export(self):
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export NEW mix plan JSON (outside the source)",
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not path:
            return  # cancel: nothing changes
        self.panel.export_plan(path)
        self.refresh()

    def _apply_track(self, name, gain_var, pan_var, mute_var, solo_var):
        if (self.panel.apply_gain_text(name, gain_var.get())["ok"]
                and self.panel.apply_pan_text(name, pan_var.get())["ok"]):
            self.panel.set_mute_value(name, mute_var.get())
            self.panel.set_solo_value(name, solo_var.get())
        self.refresh()

    def _reset_track(self, name):
        self.panel.reset_track(name)
        self.refresh()

    # ----- rendering ----------------------------------------------------------
    def refresh(self):
        info = self.panel.session_info()
        if info is None:
            self.session_var.set("no session selected (or selection invalid) - use Select session...")
        else:
            self.session_var.set(
                f"package: {info['package']} | manifest sha256: {info['manifest_sha256']} | "
                f"tempo {info['tempo_bpm']} BPM | {info['sample_rate']} Hz | "
                f"duration {info['duration_text']} | stems verified {info['stems_verified']}")
        # rebuild track rows from panel state
        for w in self.track_widgets:
            w["frame"].destroy()
        self.track_widgets = []
        for r in self.panel.rows():
            f = ttk.LabelFrame(self.tracks_frame, text=f"track {r['name']} (row {r['row']})")
            f.pack(fill="x", padx=4, pady=2)
            o, d = r["original"], r["draft"]
            original_var = tk.StringVar(value=(
                f"ORIGINAL (verified): gain {o['gain_db']} dB | pan {o['pan']} | "
                f"mute {o['mute']} | solo {o['solo']} | path {r['path']} | start frame {r['start_frame']}"))
            ttk.Label(f, textvariable=original_var, wraplength=900, justify="left").pack(fill="x", padx=4)
            draft_var = tk.StringVar(value=(
                f"DRAFT (unsaved): gain {d['gain_db']} dB | pan {d['pan']} | "
                f"mute {d['mute']} | solo {d['solo']} | changed: {r['changed']}"))
            ttk.Label(f, textvariable=draft_var, wraplength=900, justify="left").pack(fill="x", padx=4)
            edit = ttk.Frame(f)
            edit.pack(fill="x", padx=4, pady=2)
            ttk.Label(edit, text="gain dB:").pack(side="left")
            gain_var = tk.StringVar(value=str(d["gain_db"]))
            gain_entry = ttk.Entry(edit, textvariable=gain_var, width=8)
            gain_entry.pack(side="left", padx=2)
            ttk.Label(edit, text="pan:").pack(side="left")
            pan_var = tk.StringVar(value=str(d["pan"]))
            pan_entry = ttk.Entry(edit, textvariable=pan_var, width=8)
            pan_entry.pack(side="left", padx=2)
            mute_var = tk.BooleanVar(value=bool(d["mute"]))
            mute_check = ttk.Checkbutton(edit, text="mute", variable=mute_var)
            mute_check.pack(side="left", padx=2)
            solo_var = tk.BooleanVar(value=bool(d["solo"]))
            solo_check = ttk.Checkbutton(edit, text="solo", variable=solo_var)
            solo_check.pack(side="left", padx=2)
            apply_button = ttk.Button(
                edit, text="Apply track",
                command=lambda n=r["name"], g=gain_var, p=pan_var, m=mute_var, s=solo_var:
                    self._apply_track(n, g, p, m, s))
            apply_button.pack(side="left", padx=4)
            reset_button = ttk.Button(
                edit, text="Reset track",
                command=lambda n=r["name"]: self._reset_track(n))
            reset_button.pack(side="left", padx=4)
            err = self.panel.input_error(r["name"])
            err_var = tk.StringVar(value=("input error: " + err) if err else "")
            ttk.Label(f, textvariable=err_var, wraplength=900, justify="left",
                      foreground="#aa0000").pack(fill="x", padx=4)
            self.track_widgets.append({
                "frame": f, "name": r["name"], "original_var": original_var,
                "draft_var": draft_var, "gain_var": gain_var, "gain_entry": gain_entry,
                "pan_var": pan_var, "pan_entry": pan_entry, "mute_var": mute_var,
                "mute_check": mute_check, "solo_var": solo_var, "solo_check": solo_check,
                "apply_button": apply_button, "reset_button": reset_button,
                "err_var": err_var,
            })
        self.dirty_var.set(
            f"unsaved draft: {self.panel.dirty()} | changed tracks: {self.panel.changed_count()}")
        st = self.panel.status()
        self.status_var.set(st["message"])
        # export enabled only with a valid selection
        valid = info is not None
        self.export_button.state(["!disabled"] if valid else ["disabled"])
        self.reset_all_button.state(["!disabled"] if valid else ["disabled"])
        # pending prompt visibility
        pend = self.panel.pending_info()
        if pend is not None:
            self.pending_var.set(
                f"Unsaved draft edits exist. Requested selection: {pend['path']}. "
                f"Choose Keep / Cancel / Discard - nothing is dropped silently.")
            if not self.pending_frame.winfo_manager():
                self.pending_frame.pack(fill="x", padx=6, pady=4, after=self.tracks_frame)
        else:
            if self.pending_frame.winfo_manager():
                self.pending_frame.pack_forget()


def smoke(pkg_arg):
    """Narrow withdrawn/headless construction smoke: builds the real panel
    against a withdrawn root (no window shown), drives the panel model through
    select/edit/invalid/prompt/export/refusal flows, and checks widget
    configuration and status text. Does NOT inspect visible rendering, says
    so, and uses no screen control."""
    import hashlib
    import json
    import shutil
    import tempfile

    def sha(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    def tree(root):
        return {str(p.relative_to(root)): sha(p)
                for p in sorted(Path(root).rglob("*")) if p.is_file()}

    try:
        root = tk.Tk()
    except Exception as e:
        print(f"SMOKE UNAVAILABLE: cannot create a tkinter root: {e}")
        print("No visible UI is claimed; only the headless panel-model tests ran.")
        return 2
    try:
        root.withdraw()
        panel = pmp.MixPlanPanelModel()
        ui = MixPlanPanel(root, panel)
        root.update_idletasks()
        checks = []

        def check(name, cond):
            checks.append((name, bool(cond)))

        pkg = Path(pkg_arg).resolve()
        pkg_before = tree(pkg)
        check("initial: export disabled", "disabled" in ui.export_button.state())
        check("initial: no session shown", "no session" in ui.session_var.get())

        r = panel.request_select(str(pkg))
        ui.refresh()
        root.update_idletasks()
        check("select: status selected", r.get("status") == "selected")
        check("select: export enabled", "disabled" not in ui.export_button.state())
        rows = panel.rows()
        check("select: rows shown", len(ui.track_widgets) == len(rows) and len(rows) >= 1)
        check("select: draft clean", panel.dirty() is False and panel.changed_count() == 0)
        w0 = ui.track_widgets[0]
        check("widget: labeled gain entry", isinstance(w0["gain_entry"], ttk.Entry))
        check("widget: labeled pan entry", isinstance(w0["pan_entry"], ttk.Entry))
        check("widget: mute checkbutton", isinstance(w0["mute_check"], ttk.Checkbutton))
        check("widget: solo checkbutton", isinstance(w0["solo_check"], ttk.Checkbutton))
        check("widget: original label", "ORIGINAL" in w0["original_var"].get())
        check("widget: draft label", "DRAFT" in w0["draft_var"].get())
        check("widget: apply/reset buttons",
              isinstance(w0["apply_button"], ttk.Button) and isinstance(w0["reset_button"], ttk.Button))

        name0 = rows[0]["name"]
        res = panel.apply_gain_text(name0, "-6")
        ui.refresh()
        check("edit: valid gain applied", res.get("ok") and panel.changed_count() == 1)
        check("edit: dirty displayed", "True" in ui.dirty_var.get())
        before_gain = panel.rows()[0]["draft"]["gain_db"]
        res = panel.apply_gain_text(name0, "abc")
        ui.refresh()
        check("invalid: non-number refused", not res.get("ok"))
        check("invalid: draft unchanged", panel.rows()[0]["draft"]["gain_db"] == before_gain)
        check("invalid: error status truthful",
              panel.status()["ok"] is False and "not a number" in panel.status()["message"])
        check("invalid: error shown in row", "input error" in ui.track_widgets[0]["err_var"].get())
        res = panel.apply_gain_text(name0, "99")
        check("invalid: out-of-range refused",
              not res.get("ok") and panel.rows()[0]["draft"]["gain_db"] == before_gain)
        if len(rows) > 1:
            res = panel.set_mute_value(rows[1]["name"], not rows[1]["draft"]["mute"])
            check("edit: mute toggle applied", res.get("ok") and panel.changed_count() == 2)
        panel.reset_track(name0)
        check("reset: track reset", panel.rows()[0]["changed"] is False)
        panel.reset_all()
        check("reset: all clean", panel.dirty() is False)

        # deliberate selection change with unsaved edits -> prompt
        tmp = Path(tempfile.mkdtemp(prefix="vcc-studio-13-smoke-"))
        other = tmp / "other-pkg"
        shutil.copytree(pkg, other)
        panel.apply_gain_text(name0, "-6")
        r = panel.request_select(str(other))
        ui.refresh()
        root.update_idletasks()
        check("prompt: dirty select prompts", r.get("status") == "prompt")
        check("prompt: pending frame shown", bool(ui.pending_frame.winfo_manager()))
        check("prompt: session unchanged", panel.session_info()["package"] == str(pkg))
        check("prompt: draft unchanged", panel.dirty() is True)
        res = panel.resolve_pending("keep")
        ui.refresh()
        check("prompt: keep aborts, edits kept",
              res.get("status") == "aborted" and panel.dirty() is True
              and panel.session_info()["package"] == str(pkg))
        check("prompt: pending frame hidden after keep", not ui.pending_frame.winfo_manager())
        r = panel.request_select(str(other))
        res = panel.resolve_pending("cancel")
        check("prompt: cancel aborts, edits kept",
              res.get("status") == "aborted" and panel.dirty() is True)
        r = panel.request_select(str(other))
        res = panel.resolve_pending("discard")
        ui.refresh()
        check("prompt: discard proceeds explicitly",
              res.get("status") == "selected" and panel.dirty() is False)
        check("prompt: new session active", panel.session_info()["package"] == str(other))

        # export correct NEW json + truthful refusal statuses
        out = tmp / "plan.json"
        first = panel.rows()[0]["name"]
        panel.apply_gain_text(first, "-6")
        res = panel.export_plan(str(out))
        ui.refresh()
        check("export: ok", res.get("ok") and out.is_file())
        plan = json.loads(out.read_text(encoding="utf-8"))
        check("export: reviewed manifest referenced",
              plan["reviewed_manifest_sha256"] == sha(other / "session-manifest.json"))
        check("export: draft values in plan",
              plan["tracks"][0]["draft"]["gain_db"] == -6.0)
        check("export: status truthful success", panel.status()["ok"] is True
              and "MIX PLAN EXPORTED" in panel.status()["message"])
        res = panel.export_plan(str(out))
        check("export: existing path refused truthfully",
              not res.get("ok") and panel.status()["ok"] is False
              and "EXPORTED" not in panel.status()["message"])
        sneaky = other / "sneaky.json"
        res = panel.export_plan(str(sneaky))
        check("export: inside-source refused",
              not res.get("ok") and not sneaky.exists())
        # stale source on a dedicated copy (main pkg stays untouched)
        stale = tmp / "stale-pkg"
        shutil.copytree(pkg, stale)
        panel2 = pmp.MixPlanPanelModel()
        panel2.request_select(str(stale))
        mpath = stale / "session-manifest.json"
        data = json.loads(mpath.read_text(encoding="utf-8"))
        data["tempo_bpm"] = 140.0
        mpath.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        stale_out = tmp / "stale-plan.json"
        res = panel2.export_plan(str(stale_out))
        check("export: stale source refused truthfully",
              not res.get("ok") and panel2.status()["ok"] is False
              and "select/review" in panel2.status()["message"]
              and not stale_out.exists()
              and "EXPORTED" not in panel2.status()["message"])

        check("source: main package byte-unchanged", tree(pkg) == pkg_before)
        shutil.rmtree(tmp, ignore_errors=True)

        failed = [n for n, ok in checks if not ok]
        for n, ok in checks:
            print(("PASS " if ok else "FAIL ") + n)
        print(f"SMOKE RESULT: {'PASS' if not failed else 'FAIL'} ({len(checks) - len(failed)}/{len(checks)})")
        print("Withdrawn construction smoke only - no visible rendering inspected, no screen control.")
        return 0 if not failed else 1
    finally:
        try:
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--smoke":
        sys.exit(smoke(sys.argv[2]))
    root = tk.Tk()
    root.title("VCC Studio - Mix plan draft (metadata only)")
    panel = pmp.MixPlanPanelModel()
    MixPlanPanel(root, panel)
    root.mainloop()
