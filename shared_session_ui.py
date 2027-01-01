"""VCC-STUDIO-14 shared-session window VIEW (candidate bundle v1.3.0): thin
tkinter layer over the pure-logic session_coordinator.SharedSessionCoordinator.
tkinter stdlib only; attaches to NO host, socket, mixer or audio device.

The window gives the combined tool ONE shared current reviewed session:
- a shared header showing the current reviewed identity (package + manifest
  sha256), whether both panes are consistent, the coordinator status, ONE
  shared "Select session (shared)..." button, a keep/cancel/discard prompt
  frame, and guarded action buttons (export mix plan / verified copy /
  preview) that bind the shared reviewed source;
- below it, the EXISTING pane views (CopyInspectorUI and MixPlanPanel,
  constructed unmodified over the coordinator's pane models) for display and
  editing. Their pane-level SELECT buttons are disabled (with an explanatory
  label) so the coordinator is the only selection entry point - both panes
  can only ever hold the shared reviewed session.

Metadata tool only: no playback, DSP, host control, audio rendering, network
or screen control. The selected package is read-only.

v1.4.0 adds the "Open saved mix plan..." button (open_saved_plan.py flow over
the taken-in mix_plan_import.py): opens a saved plan into the current shared
session's draft only after complete validation, with a keep/cancel/discard
prompt when the draft is dirty; the session and the plan are read-only.

v1.5.0 adds the "Create revised session copy (mix metadata only - no audio
rendered)..." button (create_revised_copy.py flow over the UNCHANGED
coordinator and the verified imported engines): an explicit confirm/cancel
request that reuses the identity-bound restore_package for a disposable
staging copy and the verified build_package on that copy to produce a NEW
portable session package carrying the current draft's gain/pan/mute/solo
metadata while audio stems and timing stay byte-identical; the source is
never edited, existing/inside-source destinations are refused, nothing is
written until Confirm (which re-validates everything at decision time),
and the original session and draft remain selected. Metadata only - not
rendering or playing the mix.

v1.7.0 adds ONE "Render test mix..." button to the shared window, wired to the
EXISTING MixRenderFlow (mix_render.py) exactly as it is - no second copy of the
mixing code (mix_render.py stays byte-identical to v1.6.0). The button is enabled
only while a reviewed session is open and both panes agree; otherwise it is off
and a plain sentence says why. The person chooses a NEW .wav name; before anything
is written one confirm panel shows the session, the length, the tracks that will
sound (after mute/solo), the gain trim and the file to be written; Cancel writes
nothing. A too-loud mix is refused in plain words with the measured peak and the
trim that would fit; the person may type a trim and press Try again - the level is
never lowered silently. While rendering the window clearly says busy and a second
press cannot start another render. The UI renders to a ".inprogress" temporary
name and publishes by rename only after the flow verifies the file, and a close
guard refuses window-close while busy - so closing during a render can never
leave a half-written WAV that looks finished. After the render the panel shows
the file, its length and its measured peak, and says nobody has listened to it.

Run:  py -3 shared_session_ui.py                 (normal desktop window)
      py -3 shared_session_ui.py --smoke <pkg>   (narrow withdrawn/headless
                                                  construction smoke only;
                                                  no visible rendering claimed)
v1.8.0 (VCC-STUDIO-19): the confirmed render now runs in a WORKER THREAD
so the shared window keeps handling ordinary repaint/status during a slow
render. Confirm captures the confirmed snapshot on the Tk main thread
(mix_render.capture_confirmed_snapshot - the same deliberate revalidation
as v1.7); the worker renders using ONLY that snapshot
(mix_render.execute_captured_snapshot - no coordinator/pane/Tk access from
the worker thread); the main thread polls a queue via root.after (NO
reentrant update()), re-checks the shared selection, and publishes by
rename only after verification. While the render owns its confirmed
snapshot every interactive control in the window is disabled and every
shared handler is guarded, so session/draft changes are blocked. There is
NO in-flight cancel: the status says honestly that the render must finish
before closing. Unexpected worker exceptions produce a truthful failure
status and the busy state is always cleared. mix_render.py DSP,
frame-count, gain/trim and no-implicit-normalization behavior is unchanged
(resolve_pending composes the same steps); confirm/cancel-before-work,
no-overwrite and .inprogress verify/publish rules are preserved.
"""
import sys
import os
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path

sys.dont_write_bytecode = True  # read-only imports: no .pyc writes anywhere

HERE = Path(__file__).resolve().parent
for _sub in ("vcc-studio-10-v2", "vcc-studio-09-v2", "vcc-studio-08-v2", "vcc-studio-07-v2"):
    _p = str(HERE / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import session_coordinator as sc
import session_copy_ui as sui
import mix_plan_ui as mui
import open_saved_plan as osp
import create_revised_copy as crc
import mix_render as mrd

RENDER_IDLE_TEXT = (
    "Press Render test mix... to choose a NEW .wav file. This panel confirms the "
    "session, length, sounding tracks, gain trim and file before anything is "
    "written. Cancel writes nothing.")

PANE_SELECT_BUTTON_TEXTS = {"Open session preview...", "Select session..."}

SHARED_LIMITATION_TEXT = (
    "One shared reviewed session for both panes. Selection from either pane "
    "goes through the shared coordinator: the proposed package is validated "
    "first (invalid/missing source gives plain feedback and preserves the "
    "current session and draft); a dirty mix draft prompts keep/cancel/"
    "discard (only an explicit Discard drops edits); clicking the same "
    "reviewed session changes nothing; a source changed since review requires "
    "deliberate revalidation. Export/copy/preview bind the shared reviewed "
    "source and refuse on identity mismatch. Metadata only - no playback, "
    "DSP, host or audio rendering; the selected package is read-only."
)


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


INTERACTIVE_CLASSES = {"TButton", "TEntry", "TCheckbutton", "TCombobox",
                       "TScale", "TSpinbox", "TMenubutton", "Treeview", "Text",
                       "Entry", "Button", "Checkbutton", "Scale", "Listbox",
                       "Menubutton"}


class SharedSessionWindow:
    """Tk view for SharedSessionCoordinator."""

    def __init__(self, root, coord):
        self.root = root
        self.coord = coord
        self.flow = osp.OpenSavedPlanFlow(coord)
        self.rev_flow = crc.CreateRevisedCopyFlow(coord)
        self.render_flow = mrd.MixRenderFlow(coord)
        self._render_final = None
        self._render_temp = None
        self._render_busy = False
        self._render_retry_available = False
        self._render_queue = None
        self._render_thread = None
        self._busy_saved_states = None
        self._render_started = None
        root.title("VCC Studio v1.8 - shared reviewed session (metadata only)")

        header = ttk.LabelFrame(root, text="Shared reviewed session (one selection for both panes)")
        header.pack(fill="x", padx=8, pady=6)
        self.header = header
        self.identity_var = tk.StringVar(value="no shared reviewed session selected")
        ttk.Label(header, textvariable=self.identity_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.consistency_var = tk.StringVar(value="both panes consistent: n/a")
        ttk.Label(header, textvariable=self.consistency_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        row = ttk.Frame(header)
        row.pack(fill="x", padx=6, pady=2)
        self.select_button = ttk.Button(row, text="Select session (shared)...",
                                        command=self._select)
        self.select_button.pack(side="left", padx=4)
        self.export_plan_button = ttk.Button(row, text="Export mix plan (shared source)...",
                                             command=self._export_plan)
        self.export_plan_button.pack(side="left", padx=4)
        self.copy_button = ttk.Button(row, text="Create verified copy (shared source)...",
                                      command=self._copy)
        self.copy_button.pack(side="left", padx=4)
        self.preview_button = ttk.Button(row, text="Create new preview (shared source)...",
                                         command=self._preview)
        self.preview_button.pack(side="left", padx=4)
        self.open_plan_button = ttk.Button(row, text="Open saved mix plan...",
                                           command=self._open_plan)
        self.open_plan_button.pack(side="left", padx=4)
        self.rev_button = ttk.Button(row, text="Create revised session copy (mix metadata only - no audio rendered)...",
                                     command=self._rev_copy)
        self.rev_button.pack(side="left", padx=4)
        self.render_button = ttk.Button(row, text="Render test mix...",
                                        command=self._render_click)
        self.render_button.pack(side="left", padx=4)
        self.status_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)

        self.pending_frame = ttk.LabelFrame(header, text="Selection change - choose explicitly")
        self.pending_var = tk.StringVar(value="")
        ttk.Label(self.pending_frame, textvariable=self.pending_var,
                  wraplength=940, justify="left").pack(fill="x", padx=6, pady=2)
        proow = ttk.Frame(self.pending_frame)
        proow.pack(fill="x", padx=6, pady=2)
        self.keep_button = ttk.Button(proow, text="Keep (stay current)",
                                      command=lambda: self._resolve("keep"))
        self.keep_button.pack(side="left", padx=4)
        self.cancel_button = ttk.Button(proow, text="Cancel (abort switch)",
                                        command=lambda: self._resolve("cancel"))
        self.cancel_button.pack(side="left", padx=4)
        self.discard_button = ttk.Button(proow, text="Discard edits and change",
                                         command=lambda: self._resolve("discard"))
        self.discard_button.pack(side="left", padx=4)

        self.open_status_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.open_status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.open_pending_frame = ttk.LabelFrame(header, text="Open saved mix plan - choose explicitly")
        self.open_pending_var = tk.StringVar(value="")
        ttk.Label(self.open_pending_frame, textvariable=self.open_pending_var,
                  wraplength=940, justify="left").pack(fill="x", padx=6, pady=2)
        oprow = ttk.Frame(self.open_pending_frame)
        oprow.pack(fill="x", padx=6, pady=2)
        self.open_keep_button = ttk.Button(oprow, text="Keep (stay, keep edits)",
                                           command=lambda: self._resolve_open("keep"))
        self.open_keep_button.pack(side="left", padx=4)
        self.open_cancel_button = ttk.Button(oprow, text="Cancel (abort open)",
                                             command=lambda: self._resolve_open("cancel"))
        self.open_cancel_button.pack(side="left", padx=4)
        self.open_discard_button = ttk.Button(oprow, text="Discard edits and open",
                                              command=lambda: self._resolve_open("discard"))
        self.open_discard_button.pack(side="left", padx=4)

        self.rev_status_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.rev_status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.rev_pending_frame = ttk.LabelFrame(header, text="Create revised session copy - confirm or cancel (metadata only)")
        self.rev_pending_var = tk.StringVar(value="")
        ttk.Label(self.rev_pending_frame, textvariable=self.rev_pending_var,
                  wraplength=940, justify="left").pack(fill="x", padx=6, pady=2)
        rprow = ttk.Frame(self.rev_pending_frame)
        rprow.pack(fill="x", padx=6, pady=2)
        self.rev_confirm_button = ttk.Button(rprow, text="Confirm create revised copy (metadata only)",
                                             command=lambda: self._resolve_rev("confirm"))
        self.rev_confirm_button.pack(side="left", padx=4)
        self.rev_cancel_button = ttk.Button(rprow, text="Cancel (nothing written)",
                                            command=lambda: self._resolve_rev("cancel"))
        self.rev_cancel_button.pack(side="left", padx=4)

        self.render_status_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.render_status_var, wraplength=940,
                  justify="left").pack(fill="x", padx=6, pady=2)
        self.render_why_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.render_why_var, wraplength=940,
                  justify="left", foreground="#444444").pack(fill="x", padx=6, pady=2)
        self.render_frame = ttk.LabelFrame(header, text="Render test mix - confirm before anything is written")
        self.render_info_var = tk.StringVar(value=RENDER_IDLE_TEXT)
        ttk.Label(self.render_frame, textvariable=self.render_info_var,
                  wraplength=940, justify="left").pack(fill="x", padx=6, pady=2)
        rtrimrow = ttk.Frame(self.render_frame)
        rtrimrow.pack(fill="x", padx=6, pady=2)
        ttk.Label(rtrimrow, text="Gain trim dB (optional, e.g. -6):").pack(side="left", padx=4)
        self.render_trim_entry = ttk.Entry(rtrimrow, width=10)
        self.render_trim_entry.pack(side="left", padx=4)
        rbtnrow = ttk.Frame(self.render_frame)
        rbtnrow.pack(fill="x", padx=6, pady=2)
        self.render_confirm_button = ttk.Button(rbtnrow, text="Confirm render",
                                                command=lambda: self._render_resolve("confirm"))
        self.render_confirm_button.pack(side="left", padx=4)
        self.render_cancel_button = ttk.Button(rbtnrow, text="Cancel (nothing written)",
                                               command=lambda: self._render_resolve("cancel"))
        self.render_cancel_button.pack(side="left", padx=4)
        self.render_retry_button = ttk.Button(rbtnrow, text="Try again with this trim",
                                              command=self._render_retry)
        self.render_retry_button.pack(side="left", padx=4)
        self.render_frame.pack(fill="x", padx=6, pady=4)

        ttk.Label(header, text=SHARED_LIMITATION_TEXT, wraplength=940, justify="left",
                  foreground="#444444").pack(fill="x", padx=6, pady=2)

        # existing pane views over the coordinator's pane models (unmodified)
        self.copy_ui = sui.CopyInspectorUI(root, coord.copy_pane)
        self.mix_ui = mui.MixPlanPanel(root, coord.mix_pane)
        # disable pane-level SELECT buttons: the coordinator is the only
        # selection entry point in this window
        self.disabled_pane_buttons = []
        for w in _walk(root):
            try:
                if w.winfo_class() == "TButton" and w.cget("text") in PANE_SELECT_BUTTON_TEXTS:
                    w.state(["disabled"])
                    self.disabled_pane_buttons.append(w.cget("text"))
            except Exception:
                pass
        self.pane_note_var = tk.StringVar(value=(
            "pane-level Select buttons are disabled in this window - selection is "
            "shared; use the shared Select button above (disabled here: "
            + ", ".join(sorted(set(self.disabled_pane_buttons))) + ")"))
        ttk.Label(root, textvariable=self.pane_note_var, wraplength=940,
                  justify="left", foreground="#444444").pack(fill="x", padx=8, pady=2)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.refresh()

    # ----- v1.8 worker render plumbing (main thread <-> worker thread) -----
    def _render_guard(self):
        """True (and status set) when a render is busy - blocks every shared-
        window handler while the render owns its confirmed snapshot."""
        if self._render_busy:
            self.render_status_var.set(
                "A render is running in a worker and owns its confirmed snapshot - "
                "session and draft changes are blocked until it finishes; the render "
                "must finish before closing (no in-flight cancel).")
            return True
        return False

    def _busy_block_controls(self):
        """Disable every interactive widget in the window while a render owns
        its confirmed snapshot (v1.8). Prior states are captured once per widget
        (by pathname) for restore; widgets rebuilt during the busy period are
        captured when first seen and disabled again."""
        if self._busy_saved_states is None:
            self._busy_saved_states = {}
        for w in _walk(self.root):
            try:
                if w.winfo_class() in INTERACTIVE_CLASSES:
                    key = str(w)
                    if key not in self._busy_saved_states:
                        self._busy_saved_states[key] = (w, bool(w.instate(["disabled"])))
                    w.state(["disabled"])
            except Exception:
                pass

    def _busy_unblock_controls(self):
        """Restore pre-busy widget states and let the pane views rebuild their
        rows with correct states (main thread only)."""
        saved = self._busy_saved_states or {}
        self._busy_saved_states = None
        for w, st in saved.values():
            try:
                if w.winfo_exists():
                    w.state(["disabled"] if st else ["!disabled"])
            except Exception:
                pass
        for pane in (getattr(self, "copy_ui", None), getattr(self, "mix_ui", None)):
            try:
                if pane is not None:
                    pane.refresh()
            except Exception:
                pass

    def _render_worker_main(self, snap):
        """WORKER THREAD: renders using ONLY the captured confirmed snapshot.
        No Tk, coordinator or pane access from this thread. Any unexpected
        exception becomes a truthful failure result; the queue always gets
        exactly one result so the busy state can never stick."""
        try:
            res = self.render_flow.execute_captured_snapshot(snap)
        except BaseException as e:
            res = {"ok": False, "status": "failed",
                   "error": ("render worker hit an unexpected exception: " + repr(e)
                             + " - truthful failure, no success claimed; nothing "
                             "published; the busy state is cleared")}
        self._render_queue.put(res)

    def _render_poll(self):
        """MAIN THREAD (root.after): keeps the event loop responsive while the
        worker renders; applies the result when it arrives."""
        if self._render_queue is None:
            return
        try:
            res = self._render_queue.get_nowait()
        except queue.Empty:
            if self._render_busy:
                elapsed = ""
                if self._render_started is not None:
                    elapsed = " (running %.1fs)" % (time.monotonic() - self._render_started)
                self.render_status_var.set(
                    "Rendering in a worker" + elapsed + " - the window stays responsive; "
                    "session and draft changes are blocked; no in-flight cancel - the "
                    "render must finish before closing.")
                self.root.after(50, self._render_poll)
            return
        self._render_queue = None
        self._render_finish(res)

    def _render_finish(self, res):
        """MAIN THREAD: post-render handling for the worker path and for
        immediate refusals - selection re-check, publish-by-rename only after
        verification, truthful status. Never leaves the busy state stuck."""
        self._render_busy = False
        self._render_thread = None
        self._render_started = None
        self._busy_unblock_controls()
        if res.get("ok"):
            # main-thread equivalent of the flow step-8 selection check
            # (delegated to the GUI in the worker path)
            ident_now = self.coord.identity()
            reviewed = res.get("source_manifest_sha256")
            if (ident_now is None
                    or ident_now.get("manifest_sha256") != reviewed
                    or not self.coord.panes_consistent()):
                temp = self._render_temp
                self.render_status_var.set(
                    "Render completed and verified at " + str(temp)
                    + " but the shared session state changed unexpectedly; re-select "
                    "deliberately - nothing published; the verified file remains at "
                    + str(temp))
                self._render_retry_available = False
                self.refresh()
                return
            final = Path(self._render_final)
            temp = Path(self._render_temp)
            if final.exists():
                self.render_status_var.set("Render completed and verified, but the chosen file appeared meanwhile - nothing overwritten; the verified file remains at " + str(temp))
            else:
                try:
                    if temp.is_symlink() or mrd._sha(temp) != res["output_sha256"]:
                        raise OSError("temporary audio changed since verification")
                    if os.name == "nt":
                        os.rename(temp, final)  # Windows refuses an existing target
                    else:
                        os.link(temp, final)  # POSIX rename could overwrite a new take
                        if temp.samefile(final):
                            temp.unlink()
                    self.render_status_var.set(
                        "Rendered: " + str(final)
                        + " | length " + str(res.get("frames")) + " frames at "
                        + str(res.get("sample_rate")) + " Hz"
                        + " | measured peak " + format(res.get("peak"), ".6f")
                        + " (" + format(res.get("peak_dbfs"), ".2f")
                        + " dBFS, sample peak only)"
                        + " | nobody has listened to this file - no listening or sound-quality claim.")
                except OSError as e:
                    self.render_status_var.set(f"Publication failed or incomplete: {e}. Check {temp} and {final}.")
            self._render_final = None
            self._render_temp = None
            self._render_retry_available = False
            self.render_info_var.set(RENDER_IDLE_TEXT)
        else:
            err = res.get("error") or self.render_flow.status()["message"]
            m = re.search(r"measured peak ([0-9.]+)", err)
            fit = res.get("fitting_trim")
            if m and fit is not None:
                peak = float(m.group(1))
                self.render_status_var.set(
                    err + " | In plain words: the mix would be too loud (measured peak "
                    + format(peak, ".6f") + "); a gain trim of about " + format(fit, ".1f")
                    + " dB would fit - type it in the trim box and press Try again. "
                    + "The level is never lowered silently.")
                self._render_retry_available = True
            else:
                self.render_status_var.set("Render refused/failed: " + err)
                self._render_retry_available = False
        self.refresh()

    # ----- event handlers (thin: delegate to the coordinator) -----------------
    def _select(self):
        if self._render_guard():
            return
        path = filedialog.askdirectory(parent=self.root,
                                       title="Select the shared reviewed session (folder)")
        if not path:
            return  # cancel: nothing changes
        self.coord.request_select(path, from_pane="shared button")
        self.refresh()

    def _resolve(self, choice):
        if self._render_guard():
            return
        self.coord.resolve_pending(choice)
        self.refresh()

    def _export_plan(self):
        if self._render_guard():
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export NEW mix plan JSON (shared source, outside it)",
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not path:
            return
        self.coord.export_plan(path)
        self.refresh()

    def _copy(self):
        if self._render_guard():
            return
        parent = filedialog.askdirectory(parent=self.root,
                                         title="Choose parent for the NEW copy folder (shared source)")
        if not parent:
            return
        from tkinter import simpledialog, messagebox
        name = simpledialog.askstring("New copy folder",
                                      "Name for the NEW destination folder (must not exist):",
                                      parent=self.root)
        if not name:
            return
        dest = str(Path(parent) / name)
        ok = messagebox.askyesno("Confirm verified copy (shared source)",
                                 f"Shared reviewed source (read-only):\n"
                                 f"{self.coord.identity()['package'] if self.coord.identity() else '?'}\n\n"
                                 f"Destination (NEW folder):\n{dest}\n\nCreate the verified copy?",
                                 parent=self.root)
        if not ok:
            return
        self.coord.create_copy(dest)
        self.refresh()

    def _preview(self):
        if self._render_guard():
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Create NEW preview HTML (shared source, outside it)",
            defaultextension=".html", filetypes=[("HTML", "*.html")])
        if not path:
            return
        self.coord.export_preview(path)
        self.refresh()

    def _open_plan(self):
        if self._render_guard():
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Open a saved mix plan JSON (read-only)",
            filetypes=[("JSON", "*.json")])
        if not path:
            return  # cancel: nothing changes
        self.flow.request_open(path)
        self.refresh()

    def _resolve_open(self, choice):
        if self._render_guard():
            return
        self.flow.resolve_pending(choice)
        self.refresh()

    def _rev_copy(self):
        if self._render_guard():
            return
        parent = filedialog.askdirectory(parent=self.root,
                                         title="Choose parent for the NEW revised copy folder (metadata only)")
        if not parent:
            return
        from tkinter import simpledialog
        name = simpledialog.askstring("New revised copy folder",
                                      "Name for the NEW destination folder (must not exist; outside the source):",
                                      parent=self.root)
        if not name:
            return
        dest = str(Path(parent) / name)
        self.rev_flow.request_create(dest)
        self.refresh()

    def _resolve_rev(self, choice):
        if self._render_guard():
            return
        self.rev_flow.resolve_pending(choice)
        self.refresh()

    def _render_click(self):
        if self._render_busy or self.render_flow.pending_info() is not None:
            self.render_status_var.set("Render busy - a render is already running or awaiting Confirm/Cancel; a second press cannot start another render.")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Choose a NEW .wav file name for the test mix (must not exist)",
            defaultextension=".wav", filetypes=[("WAV audio", "*.wav")])
        if not path:
            return
        self._render_begin(path)

    def _render_begin(self, final_path):
        if self._render_guard():
            return
        raw = self.render_trim_entry.get().strip()
        trim = None
        if raw:
            try:
                trim = float(raw)
            except ValueError:
                self.render_status_var.set("Render not started: trim " + repr(raw) + " is not a number - type a dB value like -6 or leave the box empty.")
                return
        final = Path(final_path)
        if final.exists():
            self.render_status_var.set("Render refused: the chosen file already exists (its contents are preserved) - choose a new file name. Nothing was written.")
            return
        temp = final.with_name(final.stem + ".inprogress" + final.suffix)
        if temp.exists():
            self.render_status_var.set("Render refused: the temporary name " + str(temp) + " already exists - choose a new file name. Nothing was written.")
            return
        self._render_final = str(final)
        self._render_temp = str(temp)
        self._render_retry_available = False
        res = self.render_flow.request_render(str(temp), trim_db=trim)
        if res.get("status") == "confirm":
            self._render_show_confirm()
        else:
            self.render_status_var.set("Render refused: " + (res.get("error") or self.render_flow.status()["message"]))
        self.refresh()

    def _render_show_confirm(self):
        ident = self.coord.identity()
        info = self.coord.mix_pane.session_info()
        rows = self.coord.mix_pane.rows()
        any_solo = any(r["draft"]["solo"] for r in rows)
        audible = [r["name"] for r in rows
                   if not r["draft"]["mute"] and (not any_solo or r["draft"]["solo"])]
        pend = self.render_flow.pending_info() or {}
        trim = pend.get("trim_db")
        if info:
            length = (str(info.get("duration_frames")) + " frames ("
                      + str(info.get("duration_text")) + ") at "
                      + str(info.get("sample_rate")) + " Hz")
        else:
            length = "unknown"
        self.render_info_var.set(
            "Session: " + (ident["package"] if ident else "?")
            + " (manifest " + (ident["manifest_sha256"][:12] if ident else "?") + "...)"
            + "\nLength: " + length
            + "\nTracks that will sound (after mute/solo): "
            + (", ".join(audible) if audible else "(none - the mix would be silent)")
            + "\nGain trim: " + ("none" if trim is None else str(trim) + " dB")
            + "\nFile to be written: " + str(self._render_final)
            + "\nNothing is written until Confirm. Cancel writes nothing.")

    def _render_resolve(self, choice):
        if self._render_busy:
            self.render_status_var.set("A render is running in a worker - there is no in-flight cancel; the render must finish before closing. Confirm/Cancel apply only before the render starts.")
            return
        pend = self.render_flow.pending_info()
        if pend is None:
            self.render_status_var.set("No render is awaiting a decision.")
            return
        if choice == "cancel":
            self.render_flow.resolve_pending("cancel")
            self._render_final = None
            self._render_temp = None
            self._render_retry_available = False
            self.render_status_var.set("Render cancelled - nothing was written; the session and draft are unchanged.")
            self.render_info_var.set(RENDER_IDLE_TEXT)
            self.refresh()
            return
        cap = self.render_flow.capture_confirmed_snapshot()
        if not cap.get("ok"):
            self._render_finish(cap)
            return
        snap = cap["snapshot"]
        self._render_busy = True
        self._render_started = time.monotonic()
        self.render_status_var.set(
            "Rendering in a worker - the window stays responsive; session and draft "
            "changes are blocked while the render owns its confirmed snapshot; there is "
            "no in-flight cancel - the render must finish before closing; a second press "
            "cannot start another render.")
        self._busy_block_controls()
        self._render_queue = queue.Queue()
        self._render_thread = threading.Thread(target=self._render_worker_main,
                                               args=(snap,), daemon=True)
        self._render_thread.start()
        self.root.after(50, self._render_poll)

    def _render_retry(self):
        if self._render_busy or self.render_flow.pending_info() is not None:
            return
        if not self._render_final:
            self.render_status_var.set("Nothing to retry - choose a file with Render test mix... first.")
            return
        self._render_begin(self._render_final)

    def _on_close(self):
        if self._render_busy:
            self.render_status_var.set("A render is in progress in a worker - please wait for it to finish before closing (there is no in-flight cancel). The file is written under a .inprogress name and only renamed after it is verified, so closing now could never leave a half-written WAV that looks finished.")
            return
        self.root.destroy()

    # ----- rendering ------------------------------------------------------------
    def refresh(self):
        ident = self.coord.identity()
        if ident is None:
            self.identity_var.set("no shared reviewed session selected")
        else:
            self.identity_var.set(
                f"shared reviewed session: {ident['package']} | manifest sha256: "
                f"{ident['manifest_sha256']}")
        consistent = self.coord.panes_consistent()
        self.consistency_var.set(f"both panes consistent with shared identity: {consistent}")
        st = self.coord.status()
        self.status_var.set(st["message"])
        valid = ident is not None and consistent
        for b in (self.export_plan_button, self.copy_button, self.preview_button, self.rev_button):
            b.state(["!disabled"] if valid else ["disabled"])
        pend = self.coord.pending_info()
        if pend is not None:
            self.pending_var.set(
                f"Requested selection: {pend['path']} (from {pend.get('from_pane', '?')}; "
                f"reason: {pend.get('reason', '?')}). Choose Keep / Cancel / Discard - "
                "nothing is dropped silently.")
            if not self.pending_frame.winfo_manager():
                self.pending_frame.pack(fill="x", padx=6, pady=4)
        else:
            if self.pending_frame.winfo_manager():
                self.pending_frame.pack_forget()
        # open saved mix plan (v1.4) state
        ost = self.flow.status()
        self.open_status_var.set(ost["message"])
        self.open_plan_button.state(["!disabled"] if valid else ["disabled"])
        opend = self.flow.pending_info()
        if opend is not None:
            self.open_pending_var.set(
                f"Unsaved draft edits exist. Requested plan: {opend['plan_path']}. "
                "Choose Keep / Cancel / Discard-and-open - only Discard replaces the draft.")
            if not self.open_pending_frame.winfo_manager():
                self.open_pending_frame.pack(fill="x", padx=6, pady=4)
        else:
            if self.open_pending_frame.winfo_manager():
                self.open_pending_frame.pack_forget()
        # create revised session copy (v1.5) state
        rst = self.rev_flow.status()
        self.rev_status_var.set(rst["message"])
        rpend = self.rev_flow.pending_info()
        if rpend is not None:
            self.rev_pending_var.set(
                f"Requested NEW destination: {rpend['dest']}. Source (read-only): "
                f"{rpend['source_package']}. Mix metadata comes from the current draft; "
                "audio stays byte-identical; metadata only - no audio rendered or played. "
                "Choose Confirm or Cancel - nothing is written until Confirm.")
            if not self.rev_pending_frame.winfo_manager():
                self.rev_pending_frame.pack(fill="x", padx=6, pady=4)
        else:
            if self.rev_pending_frame.winfo_manager():
                self.rev_pending_frame.pack_forget()
        # render test mix (v1.7) state
        rpend = self.render_flow.pending_info()
        rvalid = valid and not self._render_busy and rpend is None
        self.render_button.state(["!disabled"] if rvalid else ["disabled"])
        if not valid:
            self.render_why_var.set("Render test mix is off: no shared reviewed session is open, or the two panes do not agree - open a reviewed session in the shared window first.")
        elif self._render_busy:
            self.render_why_var.set("Render test mix is off while a render is running (the window says busy).")
        elif rpend is not None:
            self.render_why_var.set("Render test mix is off while a render awaits Confirm/Cancel in the panel below.")
        else:
            self.render_why_var.set("")
        rbtn = ["!disabled"] if (rpend is not None and not self._render_busy) else ["disabled"]
        self.render_confirm_button.state(rbtn)
        self.render_cancel_button.state(rbtn)
        self.render_retry_button.state(["!disabled"] if (self._render_retry_available and not self._render_busy and rpend is None) else ["disabled"])
        # refresh the existing pane views over the same pane models (skipped
        # while a render is busy: pane rows rebuild enabled, so the busy block
        # re-disables every interactive control instead)
        if not self._render_busy:
            try:
                self.copy_ui.refresh()
            except Exception:
                pass
            try:
                self.mix_ui.refresh()
            except Exception:
                pass
        else:
            self._busy_block_controls()


def smoke(pkg_arg):
    """Narrow withdrawn/headless construction smoke for the shared window:
    builds the real window against a withdrawn root (no window shown), drives
    the coordinator through select/edit/prompt/switch/guard flows, and checks
    widget configuration and status text. Does NOT inspect visible rendering,
    says so, and uses no screen control."""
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
        print("No visible UI is claimed; only the headless coordinator tests ran.")
        return 2
    try:
        root.withdraw()
        coord = sc.SharedSessionCoordinator()
        win = SharedSessionWindow(root, coord)
        def pump_until_idle(timeout_s=60.0):
            """v1.8: drive the withdrawn root event loop until the worker render
            finishes (also proves the loop stays responsive during renders)."""
            deadline = time.monotonic() + timeout_s
            while win._render_busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            return not win._render_busy

        root.update_idletasks()
        checks = []

        def check(name, cond):
            checks.append((name, bool(cond)))

        pkg = Path(pkg_arg).resolve()
        pkg_before = tree(pkg)
        check("initial: no shared identity shown", "no shared" in win.identity_var.get())
        check("initial: guarded buttons disabled",
              all("disabled" in b.state() for b in
                  (win.export_plan_button, win.copy_button, win.preview_button)))
        check("initial: render button disabled", "disabled" in win.render_button.state())
        check("initial: render why sentence present",
              "off" in win.render_why_var.get().lower())
        pane_selects = [w for w in _walk(root)
                        if w.winfo_class() == "TButton"
                        and w.cget("text") in PANE_SELECT_BUTTON_TEXTS]
        check("widget: pane select buttons disabled",
              len(pane_selects) >= 2
              and all("disabled" in w.state() for w in pane_selects))

        r = coord.request_select(str(pkg), from_pane="smoke")
        win.refresh()
        root.update_idletasks()
        check("select: status selected", r.get("status") == "selected")
        ident = coord.identity()
        check("select: identity set", ident is not None)
        check("select: both panes same identity", coord.panes_consistent())
        check("select: header shows sha", ident["manifest_sha256"] in win.identity_var.get())
        check("select: guarded buttons enabled",
              all("disabled" not in b.state() for b in
                  (win.export_plan_button, win.copy_button, win.preview_button)))

        # mix edit via the mix pane model (as the pane UI does)
        name0 = coord.mix_pane.rows()[0]["name"]
        res = coord.mix_pane.apply_gain_text(name0, "-6")
        win.refresh()
        check("edit: mix draft dirty", res.get("ok") and coord.mix_dirty())

        # dirty switch from the COPY pane prompts once
        tmp = Path(tempfile.mkdtemp(prefix="vcc-studio-14-smoke-"))
        other = tmp / "other-pkg"
        shutil.copytree(pkg, other)
        # make 'other' a genuinely different session (different tempo)
        mpath = other / "session-manifest.json"
        data = json.loads(mpath.read_text(encoding="utf-8"))
        data["tempo_bpm"] = 132.0
        mpath.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        r = coord.request_select(str(other), from_pane="copy pane")
        win.refresh()
        root.update_idletasks()
        check("prompt: dirty switch prompts once", r.get("status") == "prompt")
        r2 = coord.request_select(str(other), from_pane="mix pane")
        check("prompt: second request busy", r2.get("status") == "busy")
        check("prompt: pending frame shown", bool(win.pending_frame.winfo_manager()))
        check("prompt: identity unchanged", coord.identity()["manifest_sha256"] == ident["manifest_sha256"])
        check("prompt: draft preserved", coord.mix_dirty())
        res = coord.resolve_pending("keep")
        win.refresh()
        check("prompt: keep aborts, draft kept",
              res.get("status") == "aborted" and coord.mix_dirty()
              and coord.identity()["manifest_sha256"] == ident["manifest_sha256"])
        check("prompt: pending frame hidden", not win.pending_frame.winfo_manager())
        coord.request_select(str(other), from_pane="copy pane")
        res = coord.resolve_pending("cancel")
        check("prompt: cancel aborts, draft kept",
              res.get("status") == "aborted" and coord.mix_dirty())
        coord.request_select(str(other), from_pane="mix pane")
        res = coord.resolve_pending("discard")
        win.refresh()
        check("prompt: discard synchronizes both panes",
              res.get("status") == "selected" and coord.panes_consistent()
              and not coord.mix_dirty())
        new_ident = coord.identity()
        check("prompt: new identity is other pkg",
              new_ident["manifest_sha256"] == sha(other / "session-manifest.json"))
        panes = coord.pane_identities()
        check("prompt: both panes hold new sha",
              panes["copy_pane"]["manifest_sha256"] == new_ident["manifest_sha256"]
              and panes["mix_pane"]["manifest_sha256"] == new_ident["manifest_sha256"])

        # same reviewed session click changes nothing (draft preserved)
        coord.mix_pane.apply_gain_text(name0, "-6")
        r = coord.request_select(str(other), from_pane="shared button")
        check("same: same session no-op", r.get("status") == "same" and coord.mix_dirty())
        coord.mix_pane.reset_all()

        # same path but source changed since review -> deliberate revalidation prompt
        mpath2 = other / "session-manifest.json"
        data2 = json.loads(mpath2.read_text(encoding="utf-8"))
        data2["tempo_bpm"] = 140.0
        mpath2.write_text(json.dumps(data2, indent=2) + "\n", encoding="utf-8")
        r = coord.request_select(str(other), from_pane="shared button")
        check("revalidate: changed source prompts",
              r.get("status") == "prompt" and coord.pending_info()["reason"] == "source-changed")
        res = coord.resolve_pending("keep")
        check("revalidate: keep preserves reviewed identity",
              res.get("status") == "aborted"
              and coord.identity()["manifest_sha256"] == new_ident["manifest_sha256"])

        # invalid / missing source: plain feedback, current preserved
        r = coord.request_select(str(tmp / "does-not-exist"), from_pane="shared button")
        check("invalid: missing source refused",
              r.get("status") == "refused" and coord.identity() is not None
              and coord.status()["ok"] is False)
        bad = tmp / "bad-pkg"
        bad.mkdir()
        (bad / "session-manifest.json").write_text("{not json", encoding="utf-8")
        r = coord.request_select(str(bad), from_pane="shared button")
        check("invalid: corrupt source refused with plain feedback",
              r.get("status") == "refused" and coord.identity() is not None
              and "preserved" in coord.status()["message"])

        # guarded export binds the shared reviewed source
        # (restore 'other' to a valid state first: re-select via discard flow)
        coord.request_select(str(other), from_pane="shared button")
        coord.resolve_pending("discard")  # revalidates changed source, switches
        out = tmp / "plan.json"
        res = coord.export_plan(str(out))
        check("guard: export ok on consistent panes", res.get("ok") and out.is_file())
        plan = json.loads(out.read_text(encoding="utf-8"))
        check("guard: plan binds shared source sha",
              plan["reviewed_manifest_sha256"] == coord.identity()["manifest_sha256"])
        # identity mismatch behind the coordinator's back -> guard refuses
        third = tmp / "third-pkg"
        shutil.copytree(pkg, third)
        coord.copy_pane.select_package(str(third))  # direct pane select (bypass)
        check("guard: inconsistency detected", not coord.panes_consistent())
        res = coord.export_plan(str(tmp / "plan2.json"))
        check("guard: export refused on mismatch",
              not res.get("ok") and coord.identity() is None
              and not (tmp / "plan2.json").exists())
        check("guard: status truthful", coord.status()["ok"] is False)

        # --- open saved mix plan flow (v1.4) ---
        r = coord.request_select(str(pkg), from_pane="smoke")
        check("open: session re-established", r.get("status") == "selected")
        check("open: button enabled with shared session",
              "disabled" not in win.open_plan_button.state())
        plan_path = tmp / "open-plan.json"
        coord.mix_pane.apply_gain_text(name0, "-6")
        res = coord.export_plan(str(plan_path))
        check("open: plan exported for reopen test", res.get("ok"))
        plan_sha_before = sha(plan_path)
        coord.mix_pane.reset_all()
        r = win.flow.request_open(str(plan_path))
        win.refresh()
        check("open: clean draft opens directly", r.get("ok") and r.get("status") == "opened")
        check("open: on-screen values are the plan's",
              coord.mix_pane.rows()[0]["draft"]["gain_db"] == -6.0)
        check("open: originals are the session's",
              coord.mix_pane.rows()[0]["original"]["gain_db"] == -3.0)
        check("open: both panes still consistent", coord.panes_consistent())
        check("open: plan file read-only", sha(plan_path) == plan_sha_before)
        coord.mix_pane.apply_gain_text(name0, "-12")
        r = win.flow.request_open(str(plan_path))
        win.refresh()
        root.update_idletasks()
        check("open: dirty open prompts once", r.get("status") == "prompt")
        r2 = win.flow.request_open(str(plan_path))
        check("open: second request busy", r2.get("status") == "busy")
        check("open: open prompt frame shown", bool(win.open_pending_frame.winfo_manager()))
        res = win.flow.resolve_pending("keep")
        win.refresh()
        check("open: keep preserves draft",
              res.get("status") == "aborted"
              and coord.mix_pane.rows()[0]["draft"]["gain_db"] == -12.0)
        win.flow.request_open(str(plan_path))
        res = win.flow.resolve_pending("cancel")
        check("open: cancel preserves draft",
              res.get("status") == "aborted"
              and coord.mix_pane.rows()[0]["draft"]["gain_db"] == -12.0)
        win.flow.request_open(str(plan_path))
        res = win.flow.resolve_pending("discard")
        win.refresh()
        check("open: discard applies plan values",
              res.get("ok") and coord.mix_pane.rows()[0]["draft"]["gain_db"] == -6.0)
        check("open: open prompt frame hidden", not win.open_pending_frame.winfo_manager())
        other_plan = tmp / "other-plan.json"
        coord2 = sc.SharedSessionCoordinator()
        coord2.request_select(str(other), from_pane="smoke")
        coord2.mix_pane.apply_gain_text(name0, "-9")
        coord2.export_plan(str(other_plan))
        r = win.flow.request_open(str(other_plan))
        check("open: wrong-session plan refused",
              (not r.get("ok")) and r.get("status") == "refused")
        check("open: draft kept after refusal",
              coord.mix_pane.rows()[0]["draft"]["gain_db"] == -6.0)
        check("open: refusal status truthful", win.flow.status()["ok"] is False)
        bad_plan = tmp / "bad-plan.json"
        bad_plan.write_text("{not json", encoding="utf-8")
        r = win.flow.request_open(str(bad_plan))
        check("open: damaged plan refused",
              (not r.get("ok")) and win.flow.status()["ok"] is False)
        check("open: draft kept after damaged refusal",
              coord.mix_pane.rows()[0]["draft"]["gain_db"] == -6.0)
        check("open: plan still read-only after all opens", sha(plan_path) == plan_sha_before)
        check("open: both panes still consistent after opens", coord.panes_consistent())

        # --- create revised session copy flow (v1.5) ---
        check("revcopy: shared session still open", coord.identity() is not None)
        check("revcopy: button enabled with shared session",
              "disabled" not in win.rev_button.state())
        check("revcopy: button label says metadata only",
              "metadata only" in win.rev_button.cget("text").lower()
              and "no audio rendered" in win.rev_button.cget("text").lower())
        rev_dest = tmp / "revised-copy"
        r = win.rev_flow.request_create(str(rev_dest))
        win.refresh()
        root.update_idletasks()
        check("revcopy: request asks for explicit confirm", r.get("status") == "confirm")
        check("revcopy: request writes nothing", not rev_dest.exists())
        check("revcopy: confirm frame shown", bool(win.rev_pending_frame.winfo_manager()))
        r2 = win.rev_flow.request_create(str(tmp / "revised-copy-2"))
        check("revcopy: second request busy", r2.get("status") == "busy")
        res = win.rev_flow.resolve_pending("cancel")
        win.refresh()
        check("revcopy: cancel writes nothing",
              res.get("status") == "aborted" and not rev_dest.exists())
        check("revcopy: confirm frame hidden after cancel",
              not win.rev_pending_frame.winfo_manager())
        r = win.rev_flow.request_create(str(rev_dest))
        res = win.rev_flow.resolve_pending("confirm")
        win.refresh()
        check("revcopy: confirm creates verified revised copy",
              res.get("ok") and res.get("status") == "created")
        check("revcopy: output manifest exists",
              (rev_dest / "session-manifest.json").is_file())
        out_m = json.loads((rev_dest / "session-manifest.json").read_text(encoding="utf-8"))
        src_m = json.loads((pkg / "session-manifest.json").read_text(encoding="utf-8"))
        check("revcopy: audio byte-identical",
              [o["sha256"] for o in out_m["stems"]] == [s["sha256"] for s in src_m["stems"]])
        check("revcopy: draft metadata carried",
              next(s for s in out_m["stems"] if s["name"] == name0)["gain_db"] == -6.0)
        check("revcopy: staging removed",
              not (tmp / "revised-copy.vcc16-staging").exists())
        check("revcopy: source still selected and consistent",
              coord.panes_consistent()
              and coord.identity()["manifest_sha256"] == sha(pkg / "session-manifest.json"))
        r = win.rev_flow.request_create(str(rev_dest))
        check("revcopy: existing destination refused", r.get("status") == "refused")
        r = win.rev_flow.request_create(str(pkg / "inside-rev"))
        check("revcopy: inside-source refused", r.get("status") == "refused")
        check("revcopy: no writes inside source", not (pkg / "inside-rev").exists())

        # --- render test mix button (v1.7) ---
        import wave as _wave
        check("render: button enabled with shared session",
              "disabled" not in win.render_button.state())
        check("render: why sentence empty when enabled", win.render_why_var.get() == "")
        # keyboard operability (headless-verifiable parts only; the visible
        # focus ring itself is NOT inspected - withdrawn smoke, no visible
        # rendering claimed; a visible keyboard pass remains a human check)
        check("render: button takes keyboard focus (takefocus enabled)",
              str(win.render_button.cget("takefocus")) not in ("0", "false")
              and "TButton" in [str(b) for b in win.render_button.bindtags()])
        check("render: toolkit keyboard activation wired (space class binding)",
              bool(win.render_button.bind_class("TButton", "<space>")))
        # note: <Return> is not bound by the ttk default; space is the activation key
        rend_dest = tmp / "smoke-render.wav"
        orig_ask = filedialog.asksaveasfilename
        filedialog.asksaveasfilename = lambda **kw: str(rend_dest)
        try:
            win.render_button.invoke()
            root.update()
        finally:
            filedialog.asksaveasfilename = orig_ask
        check("render: activation opened the confirm panel",
              win.render_flow.pending_info() is not None)
        info_text = win.render_info_var.get()
        check("render: confirm shows session", "Session:" in info_text)
        check("render: confirm shows length", "Length:" in info_text)
        check("render: confirm shows sounding tracks",
              "Tracks that will sound" in info_text)
        check("render: confirm shows file to be written",
              str(rend_dest) in info_text)
        check("render: confirm shows trim", "Gain trim:" in info_text)
        check("render: nothing written before confirm", not rend_dest.exists())
        # double press while pending -> busy, no second render
        pend_before = dict(win.render_flow.pending_info())
        filedialog.asksaveasfilename = lambda **kw: str(tmp / "second.wav")
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        check("render: double press busy, no second render",
              win.render_flow.pending_info() == pend_before
              and not (tmp / "second.wav").exists()
              and "busy" in win.render_status_var.get().lower())
        # cancel writes nothing
        win._render_resolve("cancel")
        check("render: cancel writes nothing",
              not rend_dest.exists() and win.render_flow.pending_info() is None)
        # normal render via confirm (demo session, current draft)
        filedialog.asksaveasfilename = lambda **kw: str(rend_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve("confirm")
        pump_until_idle()
        root.update_idletasks()
        check("render: confirm renders the file", rend_dest.is_file())
        check("render: inprogress temp published away",
              not (tmp / "smoke-render.inprogress.wav").exists())
        check("render: status shows peak and no-listening note",
              "peak" in win.render_status_var.get().lower()
              and "nobody has listened" in win.render_status_var.get().lower())
        rend_sha = sha(rend_dest)
        # file already there -> refused, contents preserved
        filedialog.asksaveasfilename = lambda **kw: str(rend_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        check("render: existing file refused, contents preserved",
              rend_dest.is_file() and sha(rend_dest) == rend_sha
              and "already exists" in win.render_status_var.get().lower())
        # too loud -> plain words with measured peak + fitting trim; retry with trim
        loud = tmp / "loud-pkg"
        sc.sm.build_package([
            {"name": "tone", "src": str(pkg / "stems" / "tone.wav"),
             "gain_db": 24.0, "pan": 0.0, "mute": False, "solo": False, "start_frame": 0},
            {"name": "silence", "src": str(pkg / "stems" / "silence.wav"),
             "gain_db": 24.0, "pan": 0.0, "mute": False, "solo": False, "start_frame": 0},
        ], loud)
        r = coord.request_select(str(loud), from_pane="smoke")
        if r.get("status") == "prompt":
            coord.resolve_pending("discard")
        win.refresh()
        loud_dest = tmp / "loud-render.wav"
        filedialog.asksaveasfilename = lambda **kw: str(loud_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve("confirm")
        pump_until_idle()
        root.update_idletasks()
        check("render: too loud refused in plain words with measured peak",
              not loud_dest.exists()
              and "too loud" in win.render_status_var.get().lower()
              and "measured peak" in win.render_status_var.get())
        check("render: fitting trim suggested and retry offered",
              "would fit" in win.render_status_var.get()
              and win._render_retry_available)
        win.render_trim_entry.delete(0, "end")
        win.render_trim_entry.insert(0, "-24")
        win._render_retry()
        root.update_idletasks()
        check("render: retry shows confirm with the typed trim",
              win.render_flow.pending_info() is not None
              and "-24.0 dB" in win.render_info_var.get())
        win._render_resolve("confirm")
        pump_until_idle()
        root.update_idletasks()
        check("render: trimmed render succeeds", loud_dest.is_file()
              and "nobody has listened" in win.render_status_var.get().lower())
        if loud_dest.is_file():
            with _wave.open(str(loud_dest), "rb") as w:
                lframes = w.getnframes()
                lraw = w.readframes(lframes)
            lpeak = max(abs(int.from_bytes(lraw[i:i + 2], "little", signed=True))
                        for i in range(0, len(lraw), 2)) / 32768.0
            check("render: trimmed peak within full scale", lpeak <= 0.99997)
        win.render_trim_entry.delete(0, "end")
        # session changed on disk between choice and confirm
        loud_manifest = loud / "session-manifest.json"
        loud_bytes = loud_manifest.read_bytes()
        stable_dest = tmp / "stable-render.wav"
        filedialog.asksaveasfilename = lambda **kw: str(stable_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        check("render: pending before disk change",
              win.render_flow.pending_info() is not None)
        mdata = json.loads(loud_bytes.decode("utf-8"))
        mdata["tempo_bpm"] = 999.0
        loud_manifest.write_text(json.dumps(mdata, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8")
        win._render_resolve("confirm")
        pump_until_idle()
        root.update_idletasks()
        check("render: disk change between choice and confirm refused, no writes",
              not stable_dest.exists()
              and win.render_flow.pending_info() is None)
        loud_manifest.write_bytes(loud_bytes)
        r = coord.request_select(str(loud), from_pane="smoke")
        if r.get("status") == "prompt":
            coord.resolve_pending("discard")
        win.refresh()
        # window closed in the middle: busy close guard + inprogress temp name
        win._render_busy = True
        win._on_close()
        check("render: close during busy render refused with plain words",
              bool(root.winfo_exists())
              and "wait" in win.render_status_var.get().lower())
        win._render_busy = False
        crash_dest = tmp / "crash-render.wav"
        win.render_trim_entry.delete(0, "end")
        win.render_trim_entry.insert(0, "-24")
        win._render_begin(str(crash_dest))
        check("render: crash-sim render pending",
              win.render_flow.pending_info() is not None)
        res = win.render_flow.resolve_pending("confirm")
        crash_temp = tmp / "crash-render.inprogress.wav"
        check("render: no half-written final-looking WAV when window closes mid-render",
              res.get("ok") and not crash_dest.exists() and crash_temp.is_file())
        if crash_temp.is_file():
            os.rename(str(crash_temp), str(crash_dest))
            check("render: publish-by-rename after verify works", crash_dest.is_file())
        win._render_final = None
        win._render_temp = None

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
    coord = sc.SharedSessionCoordinator()
    SharedSessionWindow(root, coord)
    root.mainloop()
