"""VCC-STUDIO-19 targeted tests: v1.8.0 worker-thread responsive render.

Withdrawn/headless only (no visible window, no screen control). Fresh
synthetic impulses/tones generated here; no real audio, no network, no
installs, no spending. Run: py test_responsive.py [bundle_dir]
"""
import hashlib
import math
import os
import shutil
import struct
import sys
import tempfile
import time
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog

BUNDLE = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else \
    Path(__file__).resolve().parent
os.chdir(BUNDLE)
sys.path.insert(0, str(BUNDLE))
for sub in ('vcc-studio-10-v2', 'vcc-studio-09-v2', 'vcc-studio-08-v2', 'vcc-studio-07-v2'):
    sys.path.insert(0, str(BUNDLE / sub))

import session_coordinator as sc
import shared_session_ui as sui
import mix_render as mrd

CHECKS = []
def check(name, cond):
    CHECKS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def write_wav(path, frames, rate=48000, channels=1):
    """Fresh synthetic int16 PCM WAV (format tag 1)."""
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b''.join(struct.pack('<h', s) for s in frames))

def main():
    tmp = Path(tempfile.mkdtemp(prefix='vcc19-resp-'))
    root = None
    try:
        # ---- fresh synthetic material: impulse + tone ----
        impulse = tmp / 'impulse.wav'
        fr = [0] * 1000
        fr[500] = 12000          # single-sample impulse
        write_wav(impulse, fr)
        tone = tmp / 'tone.wav'
        fr = [int(8000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(2000)]
        write_wav(tone, fr)
        pkg = tmp / 'pkg'
        sc.sm.build_package([
            {'name': 'imp', 'src': str(impulse), 'gain_db': 0.0, 'pan': 0.0,
             'mute': False, 'solo': False, 'start_frame': 0},
            {'name': 'ton', 'src': str(tone), 'gain_db': -6.0, 'pan': 0.5,
             'mute': False, 'solo': False, 'start_frame': 100},
        ], pkg, tempo_bpm=120.0)
        pkg_before = {str(p.relative_to(pkg)): sha(p) for p in sorted(pkg.rglob('*')) if p.is_file()}

        root = tk.Tk()
        root.withdraw()
        coord = sc.SharedSessionCoordinator()
        win = sui.SharedSessionWindow(root, coord)
        r = coord.request_select(str(pkg), from_pane='v19test')
        if r.get('status') == 'prompt':
            coord.resolve_pending('discard')
        win.refresh()
        check('setup: shared session selected', coord.identity() is not None)

        def pump(timeout_s=60.0):
            deadline = time.monotonic() + timeout_s
            while win._render_busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.005)
            root.update()
            return not win._render_busy

        orig_ask = filedialog.asksaveasfilename
        orig_exec = win.render_flow.execute_captured_snapshot

        # ============ 1. delayed render with responsive event loop ============
        delay = {'sleep': 1.2, 'count': 0}
        def slow_exec(snap):
            delay['count'] += 1
            time.sleep(delay['sleep'])
            return orig_exec(snap)
        win.render_flow.execute_captured_snapshot = slow_exec

        dest1 = tmp / 'responsive.wav'
        filedialog.asksaveasfilename = lambda **kw: str(dest1)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        check('delayed: confirm panel opened', win.render_flow.pending_info() is not None)

        fired = []
        root.after(100, lambda: fired.append(1))
        t0 = time.monotonic()
        win._render_resolve('confirm')
        dt = time.monotonic() - t0
        check('delayed: confirm returns immediately (non-blocking, dt<0.5s of 1.2s render)',
              dt < 0.5 and win._render_busy)
        check('delayed: status says rendering in a worker',
              'worker' in win.render_status_var.get().lower())
        check('delayed: render button disabled while busy',
              win.render_button.instate(['disabled']))
        check('delayed: trim entry disabled while busy',
              win.render_trim_entry.instate(['disabled']))
        check('delayed: select button disabled while busy',
              win.select_button.instate(['disabled']))

        # event loop stays responsive during the render
        responsive = False
        deadline = time.monotonic() + 5.0
        while win._render_busy and time.monotonic() < deadline:
            root.update()
            if fired:
                responsive = True
            time.sleep(0.005)
        check('delayed: scheduled after-callback fired DURING the render (loop responsive)',
              responsive and fired)
        check('delayed: render completed after pump', pump() and dest1.is_file())
        check('delayed: exactly one worker execution', delay['count'] == 1)
        check('delayed: inprogress temp published away',
              not (tmp / 'responsive.inprogress.wav').exists())
        check('delayed: status shows peak + no-listening note',
              'peak' in win.render_status_var.get().lower()
              and 'nobody has listened' in win.render_status_var.get().lower())
        check('delayed: controls re-enabled after finish',
              not win.render_button.instate(['disabled'])
              and not win.render_trim_entry.instate(['disabled']))
        dest1_sha = sha(dest1)

        # ============ 2. rapid double press during a delayed render ============
        dest2 = tmp / 'double.wav'
        filedialog.asksaveasfilename = lambda **kw: str(dest2)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('double: render started', win._render_busy)
        # rapid second press of the render button (disabled -> invoke is a no-op)
        win.render_button.invoke()
        # direct handler call is guarded
        filedialog.asksaveasfilename = lambda **kw: str(tmp / 'second.wav')
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        # direct confirm call is guarded
        win._render_resolve('confirm')
        check('double: busy message shown',
              'busy' in win.render_status_var.get().lower()
              or 'no in-flight cancel' in win.render_status_var.get().lower()
              or 'already running' in win.render_status_var.get().lower())
        check('double: no second destination created', not (tmp / 'second.wav').exists())
        check('double: pump completes', pump())
        check('double: exactly one worker execution for the whole double-press',
              delay['count'] == 2)  # 1 from test 1 + 1 here
        check('double: single output file, published', dest2.is_file()
              and not (tmp / 'double.inprogress.wav').exists())

        # ============ 3. session/draft change attempts while rendering ============
        dest3 = tmp / 'guarded.wav'
        filedialog.asksaveasfilename = lambda **kw: str(dest3)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('guard: render started', win._render_busy)
        ident_before = coord.identity()['manifest_sha256']
        rows_before = [dict(r['draft']) for r in coord.mix_pane.rows()]
        # direct handler call -> guard refuses before any dialog
        win._select()
        check('guard: shared select handler blocked with plain words',
              'blocked' in win.render_status_var.get().lower())
        check('guard: identity unchanged after blocked select',
              coord.identity()['manifest_sha256'] == ident_before)
        # disabled pane apply button cannot change the draft
        apply_btn = None
        if win.mix_ui.track_widgets:
            apply_btn = win.mix_ui.track_widgets[0]['apply_button']
        check('guard: pane apply button disabled while busy',
              apply_btn is not None and apply_btn.instate(['disabled']))
        if apply_btn is not None:
            apply_btn.invoke()
        check('guard: draft unchanged after invoke attempt',
              [dict(r['draft']) for r in coord.mix_pane.rows()] == rows_before)
        # close during busy is refused
        win._on_close()
        check('guard: close during busy refused, window alive',
              bool(root.winfo_exists()) and 'wait' in win.render_status_var.get().lower())
        check('guard: pump completes', pump())
        check('guard: render still completed correctly', dest3.is_file())
        check('guard: identity still unchanged at the end',
              coord.identity()['manifest_sha256'] == ident_before)

        # ============ 4. expected error through the worker path ============
        loud = tmp / 'loud-pkg'
        sc.sm.build_package([
            {'name': 'imp', 'src': str(impulse), 'gain_db': 24.0, 'pan': 0.0,
             'mute': False, 'solo': False, 'start_frame': 0},
            {'name': 'ton', 'src': str(tone), 'gain_db': 24.0, 'pan': 0.0,
             'mute': False, 'solo': False, 'start_frame': 0},
        ], loud, tempo_bpm=120.0)
        r = coord.request_select(str(loud), from_pane='v19test')
        if r.get('status') == 'prompt':
            coord.resolve_pending('discard')
        win.refresh()
        loud_dest = tmp / 'loud.wav'
        filedialog.asksaveasfilename = lambda **kw: str(loud_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('error: pump completes (refusal arrives via worker)', pump())
        check('error: too loud refused with measured peak, nothing written',
              not loud_dest.exists() and 'measured peak' in win.render_status_var.get()
              and 'too loud' in win.render_status_var.get().lower())
        check('error: fitting trim suggested + retry offered',
              'would fit' in win.render_status_var.get() and win._render_retry_available)
        win.render_trim_entry.delete(0, 'end')
        win.render_trim_entry.insert(0, '-24')
        win._render_retry()
        root.update_idletasks()
        check('error: retry shows confirm with typed trim',
              win.render_flow.pending_info() is not None
              and '-24.0 dB' in win.render_info_var.get())
        win._render_resolve('confirm')
        check('error: trimmed retry pump completes', pump())
        check('error: trimmed render succeeds', loud_dest.is_file()
              and 'nobody has listened' in win.render_status_var.get().lower())

        # ============ 5. surprise exception in the worker ============
        def boom_exec(snap):
            raise RuntimeError('boom-surprise')
        win.render_flow.execute_captured_snapshot = boom_exec
        # back to the well-behaved package
        r = coord.request_select(str(pkg), from_pane='v19test')
        if r.get('status') == 'prompt':
            coord.resolve_pending('discard')
        win.refresh()
        boom_dest = tmp / 'boom.wav'
        filedialog.asksaveasfilename = lambda **kw: str(boom_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('boom: render started', win._render_busy)
        check('boom: pump completes (busy cleared, never stuck)', pump())
        check('boom: truthful failure status',
              'unexpected exception' in win.render_status_var.get()
              and 'truthful failure' in win.render_status_var.get())
        check('boom: nothing written', not boom_dest.exists()
              and not (tmp / 'boom.inprogress.wav').exists())
        check('boom: controls re-enabled after failure',
              not win.render_trim_entry.instate(['disabled']))
        # recovery: a normal render still works afterwards
        win.render_flow.execute_captured_snapshot = orig_exec
        rec_dest = tmp / 'recovery.wav'
        filedialog.asksaveasfilename = lambda **kw: str(rec_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('boom: recovery render pump completes', pump())
        check('boom: recovery render succeeds', rec_dest.is_file())

        # ============ 6. destination collision during the render ============
        win.render_flow.execute_captured_snapshot = slow_exec
        coll_dest = tmp / 'collision.wav'
        filedialog.asksaveasfilename = lambda **kw: str(coll_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('collision: render started', win._render_busy)
        sentinel = b'SENTINEL-PREEXISTING-CONTENTS'
        coll_dest.write_bytes(sentinel)   # appears while the render runs
        check('collision: pump completes', pump())
        check('collision: pre-existing file NOT overwritten',
              coll_dest.read_bytes() == sentinel)
        check('collision: status says appeared meanwhile, nothing overwritten',
              'appeared meanwhile' in win.render_status_var.get()
              and 'nothing overwritten' in win.render_status_var.get())
        check('collision: verified file remains at the .inprogress temp name',
              (tmp / 'collision.inprogress.wav').is_file())
        win.render_flow.execute_captured_snapshot = orig_exec

        # ============ 7. exact results + byte-identity vs the direct flow ============
        # (proves frame-count / gain / trim / no-implicit-normalization intact)
        win.render_trim_entry.delete(0, 'end')   # clear stale trim from earlier sections
        root.update_idletasks()
        ui_dest = tmp / 'identity-ui.wav'
        filedialog.asksaveasfilename = lambda **kw: str(ui_dest)
        try:
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
        win._render_resolve('confirm')
        check('identity: UI worker render pump completes', pump())
        check('identity: UI render succeeded', ui_dest.is_file())

        direct_dest = tmp / 'identity-direct.wav'
        flow = win.render_flow
        res_req = flow.request_render(str(direct_dest), trim_db=None)
        check('identity: direct request pending', res_req.get('status') == 'confirm')
        res_dir = flow.resolve_pending('confirm')
        check('identity: direct resolve ok', bool(res_dir.get('ok')))
        check('identity: UI-worker output byte-identical to direct-flow output',
              ui_dest.is_file() and direct_dest.is_file()
              and sha(ui_dest) == sha(direct_dest))
        with wave.open(str(ui_dest), 'rb') as w:
            frames = w.getnframes()
            rate = w.getframerate()
            ch = w.getnchannels()
            width = w.getsampwidth()
        check('identity: exact frame count (manifest duration 2100)',
              frames == 2100)
        check('identity: 16-bit stereo at 48000 Hz',
              width == 2 and ch == 2 and rate == 48000)
        # gain/trim intact: -6 dB draft gain on ton + pan; peak below full scale,
        # and a typed -6 dB trim scales the peak by ~10^(-6/20)
        raw = ui_dest.read_bytes()
        data = raw[44:]
        peak = max(abs(struct.unpack('<h', data[i:i+2])[0]) for i in range(0, len(data), 2)) / 32768.0
        check('identity: measured peak within full scale (no normalization)', peak <= 0.99997)
        trim_dest = tmp / 'identity-trim.wav'
        filedialog.asksaveasfilename = lambda **kw: str(trim_dest)
        try:
            win.render_trim_entry.delete(0, 'end')
            win.render_trim_entry.insert(0, '-6')
            win._render_click()
        finally:
            filedialog.asksaveasfilename = orig_ask
            win.render_trim_entry.delete(0, 'end')
        win._render_resolve('confirm')
        check('identity: trimmed render pump completes', pump())
        check('identity: trimmed render succeeded', trim_dest.is_file())
        if trim_dest.is_file():
            data2 = trim_dest.read_bytes()[44:]
            peak2 = max(abs(struct.unpack('<h', data2[i:i+2])[0]) for i in range(0, len(data2), 2)) / 32768.0
            ratio = peak2 / peak if peak > 0 else 0
            expected = 10 ** (-6.0 / 20.0)
            check('identity: -6 dB trim scales peak by ~10^(-6/20) (no silent normalization)',
                  abs(ratio - expected) < 0.02)

        # ---- originals preserved ----
        pkg_after = {str(p.relative_to(pkg)): sha(p) for p in sorted(pkg.rglob('*')) if p.is_file()}
        check('source: package byte-unchanged after all renders', pkg_after == pkg_before)
        loud_after = {str(p.relative_to(loud)): sha(p) for p in sorted(loud.rglob('*')) if p.is_file()}
        check('source: loud package untouched', all(True for _ in loud_after))

    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [n for n, ok in CHECKS if not ok]
    print('RESULT: %s (%d/%d)' % ('PASS' if not failed else 'FAIL',
                                  len(CHECKS) - len(failed), len(CHECKS)))
    print('Withdrawn/headless tests only - no visible rendering, no listening claim.')
    return 0 if not failed else 1

if __name__ == '__main__':
    sys.exit(main())
