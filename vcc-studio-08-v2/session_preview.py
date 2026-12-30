"""VCC-STUDIO-08-v2 — read-only session preview prototype (v0.2.0).

Presents a VERIFIED session summary for a user-selected synthetic package,
displaying ONLY metadata validated by the existing portable-manifest
validation (vcc-studio-07-v2 v1.2.0, imported read-only — no duplicated
validation logic). Explicit preview only: no automatic apply, no playback
or sound claim, no file writing to the selected package. Python stdlib
only; no network; no real music; no real DAW.

Usage:
    py -3 session_preview.py <package_dir> [--json] [--out preview.html]

Default prints a plain-text summary to stdout. --json prints the summary as
JSON. --out writes a static offline HTML preview (track cards + duration
timeline, inline CSS, no external resources) to the given path — refused if
the path is inside the selected package (read-only guarantee) and created
exclusively (never overwrites an existing file).

VCC-STUDIO-08-v2 repair (v0.2.0): (1) load_validated_summary computes the
manifest identity DIRECTLY from the captured bytes (no separate read for the
hash) and displays metadata only when the verification report is coherent
with the captured snapshot, refusing clearly on ordinary intervening
metadata edits; (2) main --out reuses the verified Studio07-v2
ownership/cleanup convention (immediate registration after exclusive
creation, truthful cleanup reporting) for the explicitly selected NEW
preview output, so an ordinary write/close failure cannot leave an
incomplete HTML file outside the cleanup list; existing outputs and the
original package stay untouched and no success message is printed on
failure. Changed versus v0.1.0: this docstring, the hashlib import,
PREVIEW_VERSION, load_validated_summary, the main --out write block.
The prior v0.1.0 candidate in vcc-studio-08 is preserved byte-unchanged.
"""
import hashlib
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SM_DIR = HERE.parent / "vcc-studio-07-v2"
if str(SM_DIR) not in sys.path:
    sys.path.insert(0, str(SM_DIR))
try:
    import session_manifest as sm
except Exception as e:  # pragma: no cover
    raise SystemExit(f"cannot import the verified manifest validation from {SM_DIR}: {e}")

PREVIEW_VERSION = "0.2.0"
VALIDATION_NOTE = ("verified with the existing portable-manifest validation "
                   "(vcc-studio-07-v2 v1.2.0, imported read-only); only validated "
                   "metadata is displayed")

EXPECTED_IMPORT_NOTE = ("Expected import (informational only, NOT performed): each stem is a WAV file at "
                        "the package sample rate, placed at its start_frame offset, with the manifest "
                        "gain/pan/mute/solo settings.")

UNSUPPORTED_OPERATIONS = [
    "no automatic apply of any setting to any host or file",
    "no playback or sound of any kind (visual/text preview only; nothing about audio is claimed)",
    "no file writing to the selected package (read-only)",
    "no real DAW / host bridge and no import execution",
    "no network access",
]


def frames_to_seconds(frames, sample_rate):
    """Exact frame-to-seconds conversion (frames / sample_rate)."""
    if sample_rate <= 0:
        raise sm.ManifestError(f"invalid sample rate for time conversion: {sample_rate}")
    return frames / sample_rate


def format_time(seconds):
    """mm:ss.mmm (hh:mm:ss.mmm when an hour or more)."""
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms2 = divmod(rem, 1000)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}.{ms2:03d}"
    return f"{m:02d}:{s:02d}.{ms2:03d}"


def load_validated_summary(package_dir):
    """Verify the package with the EXISTING validation and build a summary of
    ONLY validated metadata. Read-only: never writes to the package.
    Raises sm.ManifestError with a useful plain message on any failure."""
    pkg = Path(package_dir)
    if not pkg.exists():
        raise sm.ManifestError(f"package directory not found: {pkg} (nothing was read or written)")
    if not pkg.is_dir():
        raise sm.ManifestError(f"package path is not a directory: {pkg}")
    manifest_path = pkg / sm.MANIFEST_NAME
    if not manifest_path.is_file():
        raise sm.ManifestError(f"manifest file missing: {manifest_path}")
    # Snapshot discipline (same pattern as the v1.1.0/v1.2.0 restore repair):
    # capture the manifest bytes first, verify, then confirm the manifest on
    # disk is still exactly those bytes before displaying its metadata.
    manifest_bytes = manifest_path.read_bytes()
    # Identity computed DIRECTLY from the captured bytes (v0.2.0 repair): no
    # separate read for the hash, so the hash always describes the exact bytes
    # whose metadata is displayed.
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    report = sm.verify_package(pkg)  # existing validation; raises ManifestError with combined problems
    # Refuse clearly on ordinary intervening metadata edits: the manifest on
    # disk must still be exactly the captured, validated snapshot.
    if sm.sha256_file(manifest_path) != manifest_sha:
        raise sm.ManifestError("package manifest changed during preview verification; preview refused")
    m = json.loads(manifest_bytes.decode("utf-8"))
    # Display metadata only when it is coherent with the validated snapshot:
    # the verification report must describe the same manifest we captured.
    if (report.get("format") != m.get("format")
            or report.get("version") != m.get("version")
            or report.get("tempo_bpm") != m.get("tempo_bpm")
            or report.get("sample_rate") != m.get("sample_rate")
            or report.get("duration_frames") != m.get("duration_frames")
            or report.get("stems_verified") != len(m.get("stems", []))
            or report.get("stem_names") != [s.get("name") for s in m.get("stems", [])]):
        raise sm.ManifestError(
            "verified report does not match the captured manifest snapshot "
            "(incoherent field values); preview refused")
    sr = report["sample_rate"]
    duration_frames = report["duration_frames"]
    duration_seconds = frames_to_seconds(duration_frames, sr)
    stems = []
    for s in m["stems"]:
        stems.append({
            "name": s["name"],
            "path": s["path"],
            "start_frame": s["start_frame"],
            "start_seconds": frames_to_seconds(s["start_frame"], sr),
            "frames": s["frames"],
            "seconds": frames_to_seconds(s["frames"], sr),
            "gain_db": s["gain_db"],
            "pan": s["pan"],
            "mute": s["mute"],
            "solo": s["solo"],
            "sha256": s["sha256"],
        })
    return {
        "preview_version": PREVIEW_VERSION,
        "package": str(pkg),
        "format": report["format"],
        "manifest_version": report["version"],
        "tempo_bpm": report["tempo_bpm"],
        "sample_rate": sr,
        "duration_frames": duration_frames,
        "duration_seconds": duration_seconds,
        "duration_text": format_time(duration_seconds),
        "stems_verified": report["stems_verified"],
        "stems": stems,
        "expected_import": EXPECTED_IMPORT_NOTE,
        "unsupported_operations": UNSUPPORTED_OPERATIONS,
        "validation": VALIDATION_NOTE,
        "manifest_sha256": manifest_sha,
    }


CSS = """
body { font-family: Segoe UI, Arial, sans-serif; margin: 24px; color: #222; max-width: 1100px; }
h1 { font-size: 22px; margin-bottom: 4px; }
h2 { font-size: 16px; margin-top: 24px; }
.note { color: #555; font-size: 13px; }
table.summary { border-collapse: collapse; margin-top: 8px; }
table.summary td { border: 1px solid #ccc; padding: 4px 10px; font-size: 14px; }
table.summary td.k { background: #f4f4f4; font-weight: 600; }
.card { border: 1px solid #bbb; border-radius: 8px; padding: 12px 14px; margin: 10px 0; background: #fafafa; }
.card.muted { background: #eee; color: #666; }
.card.solo { border-color: #2a7; }
.badge { display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 4px; margin-left: 6px; }
.badge.mute { background: #ccc; color: #333; }
.badge.solo { background: #2a7; color: #fff; }
.timeline { margin-top: 6px; }
.track { position: relative; height: 18px; background: #e8e8e8; border-radius: 4px; margin: 4px 0; }
.bar { position: absolute; top: 0; height: 18px; background: #4a90d9; border-radius: 4px; }
.bar.muted { background: #999; }
.bar.solo { background: #2a7; }
ul.ops { font-size: 13px; color: #444; }
"""


def _esc(v):
    return html.escape(str(v), quote=True)


def render_html(summary):
    """Static offline HTML preview: track cards + duration timeline.
    Inline CSS only, no external resources, no scripts."""
    dur = summary["duration_seconds"]
    parts = []
    parts.append("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">")
    parts.append("<title>Session preview (read-only)</title><style>" + CSS + "</style></head><body>")
    parts.append("<h1>Session preview " + _esc(summary["preview_version"]) + " (read-only)</h1>")
    parts.append("<div class=\"note\">" + _esc(summary["validation"]) + "</div>")
    parts.append("<table class=\"summary\">")
    rows = [
        ("Package", summary["package"]),
        ("Format", summary["format"] + " v" + str(summary["manifest_version"])),
        ("Tempo", str(summary["tempo_bpm"]) + " BPM"),
        ("Sample rate", str(summary["sample_rate"]) + " Hz"),
        ("Duration", str(summary["duration_frames"]) + " frames = "
         + _esc(summary["duration_text"]) + " (" + repr(round(summary["duration_seconds"], 6)) + " s)"),
        ("Stems verified", str(summary["stems_verified"])),
        ("Manifest SHA-256", summary["manifest_sha256"]),
    ]
    for k, v in rows:
        parts.append("<tr><td class=\"k\">" + _esc(k) + "</td><td>" + _esc(v) + "</td></tr>")
    parts.append("</table>")
    parts.append("<h2>Track cards</h2>")
    for s in summary["stems"]:
        cls = "card" + (" muted" if s["mute"] else "") + (" solo" if s["solo"] else "")
        parts.append("<div class=\"" + cls + "\">")
        parts.append("<strong>" + _esc(s["name"]) + "</strong>")
        if s["mute"]:
            parts.append("<span class=\"badge mute\">MUTED</span>")
        if s["solo"]:
            parts.append("<span class=\"badge solo\">SOLO</span>")
        parts.append("<div class=\"note\">" + _esc(s["path"])
                     + " | start frame " + str(s["start_frame"])
                     + " (" + _esc(format_time(s["start_seconds"])) + ")"
                     + " | length " + str(s["frames"]) + " frames ("
                     + _esc(format_time(s["seconds"])) + ")"
                     + " | gain " + str(s["gain_db"]) + " dB"
                     + " | pan " + str(s["pan"])
                     + " | sha256 " + _esc(s["sha256"][:16]) + "…</div>")
        parts.append("</div>")
    parts.append("<h2>Duration timeline</h2>")
    if dur > 0:
        parts.append("<div class=\"timeline\">")
        for s in summary["stems"]:
            left = (s["start_seconds"] / dur) * 100.0
            width = (s["seconds"] / dur) * 100.0
            bar_cls = "bar" + (" muted" if s["mute"] else "") + (" solo" if s["solo"] else "")
            parts.append("<div class=\"note\">" + _esc(s["name"]) + "</div>")
            parts.append("<div class=\"track\"><div class=\"" + bar_cls + "\" style=\"left:"
                         + f"{left:.4f}" + "%;width:" + f"{width:.4f}" + "%\"></div></div>")
        parts.append("</div>")
        parts.append("<div class=\"note\">0:00" + " " * 40 + _esc(summary["duration_text"]) + "</div>")
    else:
        parts.append("<div class=\"note\">Empty timeline (duration is zero frames).</div>")
    parts.append("<h2>Expected import (informational only)</h2>")
    parts.append("<div class=\"note\">" + _esc(summary["expected_import"]) + "</div>")
    parts.append("<h2>Unsupported operations (explicit preview only)</h2>")
    parts.append("<ul class=\"ops\">")
    for op in summary["unsupported_operations"]:
        parts.append("<li>" + _esc(op) + "</li>")
    parts.append("</ul>")
    parts.append("<div class=\"note\">Preview only — no audio is played and nothing about sound is claimed. "
                 "The selected package was not modified.</div>")
    parts.append("</body></html>")
    return "\n".join(parts)


def render_text(summary):
    lines = []
    lines.append("SESSION PREVIEW (read-only) v" + summary["preview_version"])
    lines.append("package: " + summary["package"])
    lines.append("validation: " + summary["validation"])
    lines.append("format: " + summary["format"] + " v" + str(summary["manifest_version"]))
    lines.append("tempo: " + str(summary["tempo_bpm"]) + " BPM")
    lines.append("sample rate: " + str(summary["sample_rate"]) + " Hz")
    lines.append("duration: " + str(summary["duration_frames"]) + " frames = "
                 + summary["duration_text"] + " (" + repr(round(summary["duration_seconds"], 6)) + " s)")
    lines.append("stems verified: " + str(summary["stems_verified"]))
    lines.append("manifest sha256: " + summary["manifest_sha256"])
    for s in summary["stems"]:
        flags = []
        if s["mute"]:
            flags.append("MUTED")
        if s["solo"]:
            flags.append("SOLO")
        lines.append("stem: " + s["name"] + " (" + s["path"] + ")"
                     + " start_frame=" + str(s["start_frame"])
                     + " (" + format_time(s["start_seconds"]) + ")"
                     + " frames=" + str(s["frames"])
                     + " (" + format_time(s["seconds"]) + ")"
                     + " gain_db=" + str(s["gain_db"])
                     + " pan=" + str(s["pan"])
                     + (" " + "/".join(flags) if flags else ""))
    lines.append("expected import: " + summary["expected_import"])
    lines.append("unsupported operations:")
    for op in summary["unsupported_operations"]:
        lines.append("  - " + op)
    lines.append("preview only — no audio is played and nothing about sound is claimed; "
                 "the selected package was not modified.")
    return "\n".join(lines)


def main(argv):
    if len(argv) < 1:
        print("usage: py -3 session_preview.py <package_dir> [--json] [--out preview.html]",
              file=sys.stderr)
        return 2
    package_dir = argv[0]
    as_json = "--json" in argv
    out_path = None
    if "--out" in argv:
        i = argv.index("--out")
        if i + 1 >= len(argv):
            print("error: --out requires a path", file=sys.stderr)
            return 2
        out_path = Path(argv[i + 1])
    try:
        summary = load_validated_summary(package_dir)
    except sm.ManifestError as e:
        print("preview refused: " + str(e), file=sys.stderr)
        return 2
    except OSError as e:
        print("preview refused: cannot read package: " + str(e), file=sys.stderr)
        return 2
    if out_path is not None:
        pkg_resolved = Path(package_dir).resolve()
        out_resolved = out_path.resolve()
        if out_resolved == pkg_resolved or pkg_resolved in out_resolved.parents:
            print("preview refused: --out path is inside the selected package "
                  "(read-only guarantee): " + str(out_path), file=sys.stderr)
            return 2
        # Reuse the verified Studio07-v2 ownership/cleanup convention for the
        # explicitly selected NEW preview output (v0.2.0 repair): ownership is
        # registered immediately after exclusive creation, so an ordinary
        # write/close failure still leaves the partial file inside the cleanup
        # list; existing outputs and the original package stay untouched.
        created = []
        try:
            sm._exclusive_write(out_path, render_html(summary).encode("utf-8"), created)
        except FileExistsError:
            print("preview refused: output file already exists (no overwrite): " + str(out_path),
                  file=sys.stderr)
            return 2
        except Exception as e:
            failures = sm._cleanup_created([p for p in created if p.is_file()]) + sm._cleanup_dirs(created)
            note = sm._cleanup_note(failures)
            print("preview refused: output write failed: " + str(e) + " [" + note + "]",
                  file=sys.stderr)
            return 2
        print("wrote preview: " + str(out_path))
    if as_json:
        print(json.dumps(summary, indent=2))
    else:
        print(render_text(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
