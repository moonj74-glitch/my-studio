"""Synthetic impulses, private temporary folders, and headless UI handlers."""
import json
import re
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import mix_render as mr
import open_saved_plan
import session_coordinator as sc
import shared_session_ui as ui


def impulse(path, level=12000):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes(struct.pack("<4h", level, 0, 0, 0))
    return path


class StudioAttack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pkg = self.root / "session"
        self.out = self.root / "mix.wav"
        self.src = impulse(self.root / "input.wav")
        self.track = dict(name="lead", src=str(self.src), start_frame=2, pan=-1.0)
        mr.sm.build_package([self.track], self.pkg)
        self.coord = sc.SharedSessionCoordinator()
        self.assertEqual(self.coord.request_select(str(self.pkg))["status"], "selected")
        self.model = self.coord.mix_pane.model
        self.flow = mr.MixRenderFlow(self.coord)

    def render(self, trim=None):
        self.assertEqual(self.flow.request_render(self.out, trim)["status"], "confirm")
        return self.flow.resolve_pending("confirm")

    def test_cleanup_keeps_replacement_take(self):
        take = impulse(self.root / "new.wav", 9000)
        expected = take.read_bytes()
        write = mr.sm._exclusive_write

        def disk_error(path, data, created):
            write(path, data, created)
            if path == self.out:
                take.replace(path)  # a different file takes the name before cleanup
                raise OSError("late write error")

        with patch.object(mr.sm, "_exclusive_write", disk_error):
            self.assertFalse(self.render()["ok"])
        self.assertTrue(self.out.exists(), "cleanup deleted the replacement take")
        self.assertEqual(self.out.read_bytes(), expected)

    def test_plan_for_replaced_session(self):
        self.pkg.rename(self.root / "first")
        impulse(self.src, 8000)
        mr.sm.build_package([self.track], self.pkg)
        newer = mr.mp.MixPlanModel()
        self.assertTrue(newer.select_package(self.pkg)["ok"])
        self.assertTrue(newer.set_mute("lead", True)["ok"])
        plan = self.root / "second.json"
        self.assertTrue(newer.export_plan(plan)["ok"])
        result = open_saved_plan.OpenSavedPlanFlow(self.coord).request_open(plan)
        self.assertFalse(result["ok"], "second take's plan opened on first take's reviewed identity")

    def test_substituted_audio_at_decode(self):
        read = wave.open

        def swap(path, mode):
            if mode != "rb" or Path(path).name != "lead.wav":
                return read(path, mode)
            stem = Path(path)
            original = stem.read_bytes()
            impulse(stem, -12000)
            try:
                return read(path, mode)
            finally:
                with stem.open("r+b") as f:
                    f.write(original)

        with patch.object(wave, "open", swap):
            result = self.render()
        if result["ok"]:
            with wave.open(str(self.out), "rb") as w:
                w.setpos(2)
                self.assertGreater(struct.unpack("<hh", w.readframes(1))[0], 0)

    def test_unreviewed_start_frame(self):
        self.flow.request_render(self.out)
        snap = self.flow.capture_confirmed_snapshot()["snapshot"]
        manifest = self.pkg / mr.sm.MANIFEST_NAME
        read = Path.read_text

        original = manifest.read_bytes()
        draft = json.loads(original)
        draft["stems"][0]["start_frame"] = 0
        pending = True

        def transient_revision(path, *a, **kw):
            nonlocal pending
            if path != manifest or not pending:
                return read(path, *a, **kw)
            pending = False
            manifest.write_text(json.dumps(draft), encoding="utf-8")
            try:
                return read(path, *a, **kw)
            finally:
                manifest.write_bytes(original)

        with patch.object(Path, "read_text", transient_revision):
            result = self.flow.execute_captured_snapshot(snap)
        if result["ok"]:
            with wave.open(str(self.out), "rb") as w:
                self.assertEqual(w.readframes(2), bytes(8), "impulse landed two frames early")

    def test_truncated_mix(self):
        write = mr.sm._exclusive_write

        def short(path, data, created):
            write(path, data[:-4] if path == self.out else data, created)

        with patch.object(mr.sm, "_exclusive_write", short):
            self.assertFalse(self.render()["ok"], "one stereo frame missing despite a full header")

    def test_changed_worker_output(self):
        self.out = self.root / "mix.inprogress.wav"
        result = self.render()
        self.assertTrue(result["ok"])
        final = self.root / "mix.wav"
        window = Mock(coord=self.coord, _render_temp=self.out, _render_final=final)
        self.out.write_bytes(b"")  # after worker verification, before UI publication
        ui.SharedSessionWindow._render_finish(window, result)
        self.assertFalse(final.exists(), "empty replacement published as verified mix")

    def test_incomplete_take_verified(self):
        self.src.write_bytes(self.src.read_bytes()[:-2])
        with self.assertRaises(mr.sm.ManifestError):
            mr.sm.build_package([self.track], self.root / "short")

    def test_confirmation_changed_to_silence(self):
        self.assertEqual(self.flow.request_render(self.out)["status"], "confirm")
        window = Mock(coord=self.coord, render_flow=self.flow, _render_final=self.out)
        ui.SharedSessionWindow._render_show_confirm(window)
        self.assertIn("solo): lead", window.render_info_var.set.call_args.args[0])
        self.assertTrue(self.model.set_mute("lead", True)["ok"])
        result = self.flow.resolve_pending("confirm")
        self.assertFalse(result["ok"] and result["stems_mixed"] == 0)

    def test_rejected_gain_hidden(self):
        panel = self.coord.mix_pane
        gain, pan, mute, solo = [Mock() for _ in range(4)]
        for widget, value in zip((gain, pan, mute, solo), ("-6d", "0", False, False)):
            widget.get.return_value = value
        ui.mui.MixPlanPanel._apply_track(Mock(panel=panel), "lead", gain, pan, mute, solo)
        self.assertTrue(panel.input_error("lead") or panel.status()["ok"] is False, panel.status())

    def test_trim_advice_still_clips(self):
        self.assertTrue(self.model.set_gain("lead", 18)["ok"])
        result = self.render(-3)
        self.assertIn("would clip", result["error"])
        window = Mock(render_flow=self.flow)
        ui.SharedSessionWindow._render_finish(window, result)
        message = window.render_status_var.set.call_args.args[0]
        suggested = float(re.search(r"about ([\d.-]+) dB", message)[1])
        retry = self.render(suggested)
        self.assertTrue(retry["ok"], retry.get("error"))
