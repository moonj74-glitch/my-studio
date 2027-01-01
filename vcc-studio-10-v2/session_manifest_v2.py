"""VCC-STUDIO-07-v2 — local-only portable studio session manifest + WAV-stem
handoff prototype (v1.2.0). Python stdlib only; no network, no installs.

VCC-STUDIO-07 repair (v1.1.0): restore_package now restores a coherent
snapshot of the exact initially validated manifest and content (see its
docstring); staged verification and the source re-check run inside the
exception handling. Only restore_package and this docstring changed
versus VCC-STUDIO-06 v1.0.0.

VCC-STUDIO-07-v2 repair (v1.2.0): _exclusive_write registers ownership in
`created` IMMEDIATELY after successful exclusive creation (open "xb"), so an
ordinary failure during the data write or close still leaves the partial
file inside the cleanup list; _cleanup_created/_cleanup_dirs return removal
failures instead of swallowing them, and the build/restore except blocks
report cleanup truthfully (CLEANUP INCOMPLETE means no verified result may
be claimed). Changed versus v1.1.0: _exclusive_write, _cleanup_created, new
helpers _cleanup_dirs/_cleanup_note, the two except blocks, and this
docstring. The prior v1.1.0 candidate in vcc-studio-07 is preserved
byte-unchanged.

Conventions reused (inspected first, per job):
- VCC-STUDIO-02-v2 mixer model: per-stem gain (dB) / pan (position) / mute
  settings with truthful statuses (solo added here as an explicit schema field).
- VCC-STUDIO-03-v2 MIDI handoff: ALL validation BEFORE any write; reserved
  output names disallowed case-insensitively (casefold, Windows alias safety);
  planned destinations verified DISTINCT (normcase); EXCLUSIVE creation
  ('xb'/'x') with a created-list so cleanup touches only files created by the
  current operation; roundtrip verify; truthful error messages.

Schema (explicit, versioned JSON, strict — unknown keys refused):
  format: "vcc-portable-session-manifest"
  version: 1 (any other version fails closed)
  sample_rate: int Hz (all stems must match)
  tempo_bpm: finite number > 0
  duration_frames: int >= 0 (max over stems of start_frame + frames)
  stems: [ { name, path (relative, canonical, no traversal/absolute),
             sha256, size_bytes, frames, start_frame,
             gain_db (-60..+24), pan (-1..1), mute (bool), solo (bool) } ]

Safety: no absolute or traversal paths; no duplicate normalized filenames
(normcase+casefold); no symlink or external path follow (islink reject +
realpath containment within the package root); no overwrite (explicit NEW
destinations, exclusive creation); original assets preserved; validate
manifest AND every file before any restore/reopen; wrong checksum / missing /
future version fail closed with useful messages; truthful status everywhere.
No real projects, accounts, cloud, or actual Ardour commands. Prototype only —
no real host or audio-quality acceptance.

CLI: py -3 session_manifest.py build|verify|restore ...   (exit 0 ok, 2 error)
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path

FORMAT = "vcc-portable-session-manifest"
VERSION = 1
MANIFEST_NAME = "session-manifest.json"
REPORT_NAME = "verification-report.json"
STEMS_DIRNAME = "stems"
RESERVED_NAMES = frozenset(n.casefold() for n in (MANIFEST_NAME, REPORT_NAME, "validation-report.json"))
MAX_STEMS = 64
GAIN_MIN_DB, GAIN_MAX_DB = -60.0, 24.0
PAN_MIN, PAN_MAX = -1.0, 1.0
MAX_SAMPLE_RATE = 384000

STEM_KEYS = frozenset(("name", "path", "sha256", "size_bytes", "frames",
                       "start_frame", "gain_db", "pan", "mute", "solo"))
TOP_KEYS = frozenset(("format", "version", "sample_rate", "tempo_bpm",
                      "duration_frames", "stems"))
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SAFE_NAME = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")


class ManifestError(Exception):
    """Fail-closed error with a useful message."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wav_info(path: Path) -> dict:
    """Minimal RIFF/WAVE parse: sample rate, channels, bits, frames."""
    try:
        buf = path.read_bytes()
    except OSError as e:
        raise ManifestError(f"unreadable WAV {path.name}: {e}")
    if len(buf) < 44 or buf[0:4] != b"RIFF" or buf[8:12] != b"WAVE":
        raise ManifestError(f"not a RIFF/WAVE file: {path}")
    pos, fmt, data_size = 12, None, None
    while pos + 8 <= len(buf):
        cid = buf[pos:pos + 4]
        size = int.from_bytes(buf[pos + 4:pos + 8], "little")
        body = pos + 8
        if body + size > len(buf) or (cid == b"fmt " and size < 16):
            raise ManifestError(f"truncated WAV chunk: {path}")
        if cid == b"fmt ":
            fmt = {
                "format_tag": int.from_bytes(buf[body:body + 2], "little"),
                "channels": int.from_bytes(buf[body + 2:body + 4], "little"),
                "sample_rate": int.from_bytes(buf[body + 4:body + 8], "little"),
                "bits_per_sample": int.from_bytes(buf[body + 14:body + 16], "little"),
            }
        elif cid == b"data":
            data_size = size
        pos = body + size + (size % 2)
    if fmt is None or data_size is None:
        raise ManifestError(f"missing fmt or data chunk: {path}")
    if fmt["channels"] < 1 or fmt["bits_per_sample"] % 8 != 0:
        raise ManifestError(f"unsupported WAV fmt in {path.name}: {fmt}")
    bytes_per_frame = fmt["channels"] * (fmt["bits_per_sample"] // 8)
    if not bytes_per_frame or data_size % bytes_per_frame:
        raise ManifestError(f"invalid or incomplete WAV frame: {path}")
    return {
        "format_tag": fmt["format_tag"], "channels": fmt["channels"],
        "sample_rate": fmt["sample_rate"], "bits_per_sample": fmt["bits_per_sample"],
        "frames": data_size // bytes_per_frame, "size_bytes": len(buf),
    }


def stem_filename(name: str) -> str:
    """Validate a stem name strictly (fail closed, no silent sanitizing) and
    derive its filename. Refuses path separators, dots, spaces, empty or
    dash-edged names; the filename is the lowercased name + .wav."""
    if not isinstance(name, str) or not name:
        raise ManifestError("stem name must be a non-empty string")
    if not SAFE_NAME.match(name):
        raise ManifestError(
            f"unsafe stem name {name!r}: must be alphanumeric with single dashes "
            "(no path separators, dots, spaces, or leading/trailing dashes)")
    filename = name.lower() + ".wav"
    if filename.casefold() in RESERVED_NAMES:
        raise ManifestError(f"reserved output name disallowed (case-insensitive): {filename!r}")
    return filename


def validate_relative_path(path) -> str:
    """Canonical relative POSIX path only: no absolute, no traversal, no
    backslashes, no '.'/'..' segments, no duplicate separators, not reserved."""
    if not isinstance(path, str) or not path:
        raise ManifestError("stem path must be a non-empty string")
    if "\\" in path:
        raise ManifestError(f"backslash in stem path disallowed: {path!r}")
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise ManifestError(f"absolute stem path disallowed: {path!r}")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ManifestError(f"traversal or non-canonical stem path disallowed: {path!r}")
    if path != "/".join(parts):
        raise ManifestError(f"non-canonical stem path: {path!r}")
    if parts[-1].casefold() in RESERVED_NAMES:
        raise ManifestError(f"reserved output name disallowed (case-insensitive): {path!r}")
    return path


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_finite_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_manifest(m) -> dict:
    """Strict schema validation. Raises ManifestError with a useful message."""
    if not isinstance(m, dict):
        raise ManifestError("manifest must be a JSON object")
    unknown = set(m) - TOP_KEYS
    if unknown:
        raise ManifestError(f"unknown manifest keys disallowed (explicit schema): {sorted(unknown)}")
    if m.get("format") != FORMAT:
        raise ManifestError(f"wrong format {m.get('format')!r}; expected {FORMAT!r}")
    version = m.get("version")
    if not _is_int(version) or version != VERSION:
        raise ManifestError(f"unsupported manifest version {version!r}; this prototype accepts version {VERSION} only — failing closed")
    sr = m.get("sample_rate")
    if not _is_int(sr) or not (0 < sr <= MAX_SAMPLE_RATE):
        raise ManifestError(f"invalid sample_rate {sr!r}")
    tempo = m.get("tempo_bpm")
    if not _is_finite_number(tempo) or tempo <= 0:
        raise ManifestError(f"invalid tempo_bpm {tempo!r}")
    dur = m.get("duration_frames")
    if not _is_int(dur) or dur < 0:
        raise ManifestError(f"invalid duration_frames {dur!r}")
    stems = m.get("stems")
    if not isinstance(stems, list) or not (1 <= len(stems) <= MAX_STEMS):
        raise ManifestError(f"stems must be a list of 1..{MAX_STEMS} entries")
    seen_paths = set()
    seen_names = set()
    for i, s in enumerate(stems):
        where = f"stems[{i}]"
        if not isinstance(s, dict):
            raise ManifestError(f"{where} must be an object")
        unknown = set(s) - STEM_KEYS
        if unknown:
            raise ManifestError(f"{where}: unknown keys disallowed (explicit schema): {sorted(unknown)}")
        missing = STEM_KEYS - set(s)
        if missing:
            raise ManifestError(f"{where}: missing keys: {sorted(missing)}")
        name = s["name"]
        if not isinstance(name, str) or not name:
            raise ManifestError(f"{where}: name must be a non-empty string")
        if name.casefold() in seen_names:
            raise ManifestError(f"{where}: duplicate stem name (case-insensitive): {name!r}")
        seen_names.add(name.casefold())
        path = validate_relative_path(s["path"])
        key = os.path.normcase(path).casefold()
        if key in seen_paths:
            raise ManifestError(f"{where}: duplicate normalized stem path (Windows alias safety): {path!r}")
        seen_paths.add(key)
        if not (isinstance(s["sha256"], str) and HEX64.match(s["sha256"])):
            raise ManifestError(f"{where}: sha256 must be 64 lowercase hex chars")
        if not _is_int(s["size_bytes"]) or s["size_bytes"] < 0:
            raise ManifestError(f"{where}: invalid size_bytes {s['size_bytes']!r}")
        if not _is_int(s["frames"]) or s["frames"] < 0:
            raise ManifestError(f"{where}: invalid frames {s['frames']!r}")
        if not _is_int(s["start_frame"]) or s["start_frame"] < 0:
            raise ManifestError(f"{where}: invalid start_frame {s['start_frame']!r}")
        if s["start_frame"] + s["frames"] > dur:
            raise ManifestError(f"{where}: start_frame + frames exceeds duration_frames")
        g = s["gain_db"]
        if not _is_finite_number(g) or not (GAIN_MIN_DB <= g <= GAIN_MAX_DB):
            raise ManifestError(f"{where}: gain_db {g!r} outside [{GAIN_MIN_DB}, {GAIN_MAX_DB}]")
        p = s["pan"]
        if not _is_finite_number(p) or not (PAN_MIN <= p <= PAN_MAX):
            raise ManifestError(f"{where}: pan {p!r} outside [{PAN_MIN}, {PAN_MAX}]")
        if not isinstance(s["mute"], bool) or not isinstance(s["solo"], bool):
            raise ManifestError(f"{where}: mute and solo must be booleans")
    return m


def _contained(root: Path, candidate: Path) -> bool:
    root_r = os.path.realpath(root)
    cand_r = os.path.realpath(candidate)
    return cand_r == root_r or cand_r.startswith(root_r + os.sep)


def verify_package(package_dir) -> dict:
    """Validate manifest AND every file before any restore/reopen.
    Fails closed with a combined useful message; never writes anything."""
    pkg = Path(package_dir)
    problems = []
    if not pkg.is_dir():
        raise ManifestError(f"package directory missing: {pkg}")
    manifest_path = pkg / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ManifestError(f"manifest missing: {manifest_path}")
    if os.path.islink(manifest_path):
        raise ManifestError(f"manifest must not be a symlink: {manifest_path}")
    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ManifestError(f"manifest unreadable/invalid JSON: {e}")
    try:
        validate_manifest(m)
    except ManifestError as e:
        raise ManifestError(f"manifest schema invalid: {e}")
    verified = []
    for s in m["stems"]:
        rel = s["path"]
        cand = pkg / rel
        if os.path.islink(cand):
            problems.append(f"stem {s['name']!r}: symlink disallowed (no symlink follow): {rel}")
            continue
        if not _contained(pkg, cand):
            problems.append(f"stem {s['name']!r}: path resolves outside the package root (external path follow disallowed): {rel}")
            continue
        if not cand.is_file():
            problems.append(f"stem {s['name']!r}: file missing: {rel}")
            continue
        try:
            info = wav_info(cand)
        except ManifestError as e:
            problems.append(f"stem {s['name']!r}: {e}")
            continue
        actual_hash = sha256_file(cand)
        if actual_hash != s["sha256"]:
            problems.append(f"stem {s['name']!r}: checksum mismatch for {rel} (expected {s['sha256'][:12]}…, actual {actual_hash[:12]}…)")
        if info["size_bytes"] != s["size_bytes"]:
            problems.append(f"stem {s['name']!r}: size mismatch for {rel} (expected {s['size_bytes']}, actual {info['size_bytes']})")
        if info["frames"] != s["frames"]:
            problems.append(f"stem {s['name']!r}: frame count mismatch for {rel} (expected {s['frames']}, actual {info['frames']})")
        if info["sample_rate"] != m["sample_rate"]:
            problems.append(f"stem {s['name']!r}: sample rate mismatch for {rel} (manifest {m['sample_rate']}, file {info['sample_rate']})")
        verified.append(s["name"])
    if problems:
        raise ManifestError("package verification FAILED (fail closed):\n  - " + "\n  - ".join(problems))
    return {"ok": True, "package": str(pkg), "format": m["format"], "version": m["version"],
            "sample_rate": m["sample_rate"], "tempo_bpm": m["tempo_bpm"],
            "duration_frames": m["duration_frames"], "stems_verified": len(verified),
            "stem_names": verified}


def _exclusive_write(path: Path, data: bytes, created: list):
    """Atomic no-overwrite creation with IMMEDIATE ownership registration
    (v1.2.0, VCC-STUDIO-07-v2 repair). open(path, "xb") refuses to open an
    existing file, so once it succeeds the new file was necessarily created
    by this call; it is registered in `created` immediately - before the data
    write - so a failure during the data write or close still leaves the
    partial file inside the cleanup list, and cleanup never touches
    pre-existing files (the 03-v2 convention is preserved by "xb" itself)."""
    f = open(path, "xb")
    with f:
        created.append((path, os.fstat(f.fileno()), hashlib.sha256(data).digest()))
        f.write(data)


def _cleanup_created(created: list):
    """Best-effort unlink of files this operation created; returns a list of
    (path, error) for anything that could NOT be removed so callers report
    truthfully (v1.2.0: failures are no longer silently swallowed)."""
    failures = []
    for entry in reversed(created):
        if isinstance(entry, Path):  # directories are handled separately
            continue
        p, identity, digest = entry
        try:
            if (not os.path.samestat(identity, p.lstat())
                    or hashlib.sha256(p.read_bytes()).digest() != digest):
                failures.append((str(p), "file replaced or incomplete; left in place"))
                continue
            p.unlink()
        except OSError as e:
            failures.append((str(p), str(e)))
    return failures


def _cleanup_dirs(created: list):
    """Best-effort rmdir of directories this operation created, deepest first;
    returns (path, error) failures (v1.2.0)."""
    failures = []
    for d in reversed([p for p in created if isinstance(p, Path)]):
        try:
            d.rmdir()
        except OSError as e:
            failures.append((str(d), str(e)))
    return failures


def _cleanup_note(failures) -> str:
    """Truthful cleanup summary for error messages (v1.2.0). An incomplete
    cleanup is reported explicitly and no verified result may be claimed."""
    if not failures:
        return "cleanup complete: only files created by this operation were removed"
    detail = "; ".join(f"{p} ({err})" for p, err in failures)
    return ("CLEANUP INCOMPLETE - could not remove: " + detail
            + "; no verified result may be claimed")


def build_package(stem_sources, package_dir, tempo_bpm=96.0, sample_rate=None) -> dict:
    """Build a NEW isolated package from synthetic stem sources.
    stem_sources: list of dicts {name, src, gain_db, pan, mute, solo, start_frame}.
    All validation BEFORE any write; explicit NEW destination (refuse existing);
    exclusive creation; cleanup of only own files on partial failure."""
    pkg = Path(package_dir)
    if pkg.exists():
        raise ManifestError(f"refusing to overwrite existing package destination: {pkg}")
    if not isinstance(stem_sources, list) or not (1 <= len(stem_sources) <= MAX_STEMS):
        raise ManifestError(f"stem_sources must be a list of 1..{MAX_STEMS} entries")
    if not _is_finite_number(tempo_bpm) or tempo_bpm <= 0:
        raise ManifestError(f"invalid tempo_bpm {tempo_bpm!r}")

    # --- all validation and info gathering BEFORE any write ---
    prepared = []
    seen_names, seen_files = set(), set()
    for i, src in enumerate(stem_sources):
        where = f"stem_sources[{i}]"
        if not isinstance(src, dict):
            raise ManifestError(f"{where} must be an object")
        name = src.get("name")
        filename = stem_filename(name)  # validates + reserved check
        if name.casefold() in seen_names:
            raise ManifestError(f"{where}: duplicate stem name (case-insensitive): {name!r}")
        seen_names.add(name.casefold())
        fkey = os.path.normcase(filename).casefold()
        if fkey in seen_files:
            raise ManifestError(f"{where}: duplicate normalized stem filename (Windows alias safety): {filename!r}")
        seen_files.add(fkey)
        src_path = Path(src.get("src", ""))
        if not src_path.is_file():
            raise ManifestError(f"{where}: source stem missing: {src_path}")
        if os.path.islink(src_path):
            raise ManifestError(f"{where}: source stem must not be a symlink: {src_path}")
        info = wav_info(src_path)
        gain = src.get("gain_db", 0.0)
        pan = src.get("pan", 0.0)
        mute = src.get("mute", False)
        solo = src.get("solo", False)
        start = src.get("start_frame", 0)
        if not _is_finite_number(gain) or not (GAIN_MIN_DB <= gain <= GAIN_MAX_DB):
            raise ManifestError(f"{where}: gain_db {gain!r} outside [{GAIN_MIN_DB}, {GAIN_MAX_DB}]")
        if not _is_finite_number(pan) or not (PAN_MIN <= pan <= PAN_MAX):
            raise ManifestError(f"{where}: pan {pan!r} outside [{PAN_MIN}, {PAN_MAX}]")
        if not isinstance(mute, bool) or not isinstance(solo, bool):
            raise ManifestError(f"{where}: mute and solo must be booleans")
        if not _is_int(start) or start < 0:
            raise ManifestError(f"{where}: invalid start_frame {start!r}")
        prepared.append({"name": name, "filename": filename, "src": src_path, "info": info,
                         "gain_db": gain, "pan": pan, "mute": mute, "solo": solo,
                         "start_frame": start})
    rates = {p["info"]["sample_rate"] for p in prepared}
    if len(rates) != 1:
        raise ManifestError(f"all stems must share one sample rate; got {sorted(rates)}")
    sr = rates.pop()
    if sample_rate is not None and sample_rate != sr:
        raise ManifestError(f"sample_rate {sample_rate} does not match stem sample rate {sr}")
    duration = max(p["start_frame"] + p["info"]["frames"] for p in prepared)

    stems = [{
        "name": p["name"],
        "path": f"{STEMS_DIRNAME}/{p['filename']}",
        "sha256": sha256_file(p["src"]),
        "size_bytes": p["info"]["size_bytes"],
        "frames": p["info"]["frames"],
        "start_frame": p["start_frame"],
        "gain_db": p["gain_db"], "pan": p["pan"],
        "mute": p["mute"], "solo": p["solo"],
    } for p in prepared]
    manifest = {"format": FORMAT, "version": VERSION, "sample_rate": sr,
                "tempo_bpm": tempo_bpm, "duration_frames": duration, "stems": stems}
    validate_manifest(manifest)  # self-check before any write
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"

    # --- writes: explicit NEW destination, exclusive creation only ---
    created = []
    try:
        pkg.mkdir(parents=True)
        created.append(pkg)
        stems_dir = pkg / STEMS_DIRNAME
        stems_dir.mkdir()
        created.append(stems_dir)
        for p, s in zip(prepared, stems):
            _exclusive_write(pkg / s["path"], p["src"].read_bytes(), created)
        _exclusive_write(pkg / MANIFEST_NAME, manifest_text.encode("utf-8"), created)
    except Exception as e:
        failures = _cleanup_created(created) + _cleanup_dirs(created)
        note = _cleanup_note(failures)
        if isinstance(e, ManifestError):
            raise ManifestError(f"{e} [{note}]")
        raise ManifestError(f"build failed: {e} [{note}]")

    report = verify_package(pkg)  # roundtrip verify immediately after build
    return {"ok": True, "status": "BUILT-AND-VERIFIED", "package": str(pkg),
            "manifest": manifest, "verify": report,
            "manifest_sha256": sha256_file(pkg / MANIFEST_NAME)}


def restore_package(package_dir, dest_dir, expected_manifest_sha256=None, *, ownership=None) -> dict:
    """Verify FIRST (fail closed), then restore a coherent SNAPSHOT of the exact
    initially validated manifest and content to an explicit NEW destination
    (v1.1.0, VCC-STUDIO-07 repair of the STUDIO-06 restore defects).

    VCC-STUDIO-10-v2 addition (narrow, backward-compatible): the optional
    expected_manifest_sha256 binds the restore to a user-reviewed manifest
    identity. When provided, the captured source manifest identity must equal
    it BEFORE any destination is created (refused otherwise); when None the
    behavior is identical to the original engine. The returned contract
    reports expected_manifest_sha256 and snapshot_matches_expected.

    The manifest bytes and every stem's bytes are captured ONCE after initial
    verification, and only those captured bytes are written, so the restore is
    a coherent snapshot of what was validated (no re-read during copy). The
    staged result is verified against that snapshot before success is reported.
    Originals are claimed unchanged only while source identity, content and
    metadata still agree with the snapshot at claim time. ANY failure -
    including staged-verification failure, which STUDIO-06 ran outside its
    exception handling - cleans up only files created by this attempt and
    raises a clear error, leaving no misleading successful result. Existing
    destinations are always refused and their contents preserved."""
    pkg = Path(package_dir)
    dest = Path(dest_dir)
    # T0: capture the manifest bytes that initial verification will validate.
    try:
        manifest_bytes = (pkg / MANIFEST_NAME).read_bytes()
    except OSError as e:
        raise ManifestError(f"cannot read source manifest: {e}")
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    # T1: initial verification of the source (fail closed before any write).
    pre = verify_package(pkg)
    # The manifest on disk must still be the exact bytes that were validated.
    if sha256_file(pkg / MANIFEST_NAME) != manifest_sha:
        raise ManifestError(
            "source manifest changed during initial verification; "
            "restore refused (fail closed)")
    # VCC-STUDIO-10-v2: optional reviewed-identity binding. When provided, the
    # captured source manifest identity must equal the user-reviewed identity
    # BEFORE any destination is created (no copy of new/unreviewed source under
    # an existing confirmation). None preserves the original behavior exactly.
    if expected_manifest_sha256 is not None and manifest_sha != expected_manifest_sha256:
        raise ManifestError(
            "source manifest does not match the reviewed identity "
            f"(expected {str(expected_manifest_sha256)[:12]}..., captured {manifest_sha[:12]}...); "
            "restore refused before any destination was created")
    try:
        m = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ManifestError(f"source manifest is not valid JSON: {e}")
    if dest.exists():
        raise ManifestError(f"refusing to overwrite existing restore destination: {dest}")
    # T2: capture every stem's bytes ONCE. Each must still match the hash that
    # initial verification validated, so the snapshot equals the validated content.
    stem_bytes = {}
    for s in m["stems"]:
        try:
            data = (pkg / s["path"]).read_bytes()
        except OSError as e:
            raise ManifestError(f"cannot read source stem {s['path']}: {e}")
        if hashlib.sha256(data).hexdigest() != s["sha256"]:
            raise ManifestError(
                f"source stem changed between verification and snapshot: {s['path']}; "
                "restore refused (fail closed)")
        stem_bytes[s["path"]] = data
    created = []
    try:
        dest.mkdir(parents=True)
        created.append(dest)
        (dest / STEMS_DIRNAME).mkdir()
        created.append(dest / STEMS_DIRNAME)
        # Write ONLY from the captured snapshot bytes (exclusive creation).
        for s in m["stems"]:
            _exclusive_write(dest / s["path"], stem_bytes[s["path"]], created)
        _exclusive_write(dest / MANIFEST_NAME, manifest_bytes, created)
        # Staged result verified against the SNAPSHOT before reporting success.
        post = verify_package(dest)
        if sha256_file(dest / MANIFEST_NAME) != manifest_sha:
            raise ManifestError("restored manifest differs from the validated snapshot")
        for s in m["stems"]:
            if sha256_file(dest / s["path"]) != s["sha256"]:
                raise ManifestError(
                    f"restored stem differs from the validated snapshot: {s['path']}")
        # Originals may be claimed unchanged only while source identity, content
        # and metadata still agree with the snapshot.
        if sha256_file(pkg / MANIFEST_NAME) != manifest_sha:
            raise ManifestError(
                "source manifest changed during restore; "
                "originals-unchanged claim refused")
        for s in m["stems"]:
            if sha256_file(pkg / s["path"]) != s["sha256"]:
                raise ManifestError(
                    f"source stem changed during restore: {s['path']}; "
                    "originals-unchanged claim refused")
        original_after = verify_package(pkg)
        if (sha256_file(pkg / MANIFEST_NAME) != manifest_sha
                or original_after["stems_verified"] != pre["stems_verified"]
                or original_after["tempo_bpm"] != pre["tempo_bpm"]
                or original_after["sample_rate"] != pre["sample_rate"]
                or original_after["duration_frames"] != pre["duration_frames"]
                or original_after["stem_names"] != pre["stem_names"]):
            raise ManifestError(
                "source identity/content/metadata no longer agree with the snapshot; "
                "originals-unchanged claim refused")
    except Exception as e:
        failures = _cleanup_created(created) + _cleanup_dirs(created)
        note = _cleanup_note(failures)
        if isinstance(e, ManifestError):
            raise ManifestError(f"{e} [{note}]")
        raise ManifestError(f"restore failed: {e} [{note}]")
    if ownership is not None:
        ownership.extend(created)
    return {"ok": True, "status": "RESTORED-AND-VERIFIED", "source_package": str(pkg),
            "destination": str(dest), "restored_verify": post,
            "snapshot_manifest_sha256": manifest_sha,
            "stems_restored": len(stem_bytes),
            "original_package_preserved": True,
            "expected_manifest_sha256": expected_manifest_sha256,
            "snapshot_matches_expected": (expected_manifest_sha256 is None
                                          or manifest_sha == expected_manifest_sha256)}

def main(argv) -> int:
    if len(argv) < 2:
        print("usage: py -3 session_manifest.py verify <package_dir> | restore <package_dir> <dest_dir>", file=sys.stderr)
        return 2
    cmd = argv[0]
    try:
        if cmd == "verify" and len(argv) == 2:
            print(json.dumps(verify_package(argv[1]), indent=2))
            return 0
        if cmd == "restore" and len(argv) == 3:
            print(json.dumps(restore_package(argv[1], argv[2]), indent=2))
            return 0
        print("usage: py -3 session_manifest.py verify <package_dir> | restore <package_dir> <dest_dir>", file=sys.stderr)
        return 2
    except ManifestError as e:
        print(json.dumps({"ok": False, "status": "REFUSED-FAIL-CLOSED", "error": str(e)}, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
