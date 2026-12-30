"""Read a saved local mix plan into a new draft for an explicitly selected session.

This isolated prototype works with the verified Studio v1.2 model. It never
writes the selected package or saved plan, follows no path from the plan,
and returns a new model only after the entire plan has been validated.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
BASELINE = Path(__file__).resolve().parent  # bundle root in THIS bundle: mix_plan.py and demo/ live here (only this discovery line changed vs GPT source)
sys.path.insert(0, str(BASELINE))
import mix_plan as mp


class PlanImportError(ValueError):
    """A plan cannot be reopened against the selected current session."""


def _require(condition, message):
    if not condition:
        raise PlanImportError(message)


def _read_plan(path):
    try:
        with Path(path).open("r", encoding="utf-8-sig") as stream:
            return json.load(stream, parse_constant=_reject_nonfinite)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise PlanImportError(f"Unable to read the saved mix plan: {error}") from error


def _reject_nonfinite(value):
    raise PlanImportError(f"Invalid non-finite value in saved mix plan: {value}")


def _match_values(found, expected, message):
    _require(isinstance(found, dict) and set(found) == set(expected), message)
    for field, value in expected.items():
        actual = found[field]
        if isinstance(value, bool):
            _require(isinstance(actual, bool) and actual == value, message)
        else:
            _require(
                not isinstance(actual, bool) and isinstance(actual, (int, float))
                and actual == value,
                message,
            )


def load_mix_plan(package_dir, plan_path):
    """Return a freshly validated, editable MixPlanModel.

    package_dir is chosen explicitly by the caller. The recorded source path
    is informational: a valid copied or relocated package is accepted by its
    exact manifest identity. Invalid plans cannot alter an existing draft.
    """
    plan = _read_plan(plan_path)
    _require(isinstance(plan, dict), "Saved mix plan must be a JSON object.")
    _require(
        plan.get("format") == mp.PLAN_FORMAT
        and type(plan.get("version")) is int
        and plan["version"] == mp.PLAN_VERSION,
        "Unsupported mix plan format or version.",
    )

    model = mp.MixPlanModel()
    selected = model.select_package(package_dir)
    if not selected.get("ok"):
        raise PlanImportError(f"Selected session cannot be verified: {selected.get('error')}")
    summary = model.summary()
    identity = summary["manifest_sha256"]
    _require(plan.get("reviewed_manifest_sha256") == identity,
             "Saved mix plan belongs to a different session revision.")
    export_check = plan.get("export_revalidation")
    _require(
        isinstance(export_check, dict)
        and export_check.get("manifest_sha256") == identity
        and export_check.get("matches_reviewed") is True,
        "Saved mix plan has inconsistent source verification metadata.",
    )
    tracks = plan.get("tracks")
    verified_stems = summary["stems"]
    _require(isinstance(tracks, list) and len(tracks) == len(verified_stems),
             "Saved mix plan must contain exactly one entry for every verified track.")

    seen = set()
    setters = {
        "gain_db": model.set_gain,
        "pan": model.set_pan,
        "mute": model.set_mute,
        "solo": model.set_solo,
    }
    for track in tracks:
        _require(isinstance(track, dict), "Invalid track in saved mix plan.")
        row = track.get("row")
        _require(type(row) is int and 0 <= row < len(verified_stems),
                 "Saved mix plan has an invalid track row.")
        _require(row not in seen, "Saved mix plan repeats a track row.")
        seen.add(row)
        stem = verified_stems[row]
        label = stem["name"]
        _require(
            track.get("name") == label
            and track.get("path") == stem["path"]
            and type(track.get("start_frame")) is int
            and track["start_frame"] == stem["start_frame"]
            and type(track.get("frames")) is int
            and track["frames"] == stem["frames"]
            and track.get("asset_sha256") == stem["sha256"],
            f"Saved track identity does not match the selected session: {label}.",
        )
        original = model.original_values(label)
        _match_values(track.get("original"), original,
                      f"Saved original settings differ from the session: {label}.")
        draft = track.get("draft")
        _require(isinstance(draft, dict) and set(draft) == set(setters),
                 f"Incomplete or unknown draft settings: {label}.")
        for field, setter in setters.items():
            result = setter(label, draft[field])
            if not result.get("ok"):
                raise PlanImportError(f"Invalid {field} for {label}: {result.get('error')}")
        changed = model.draft_values(label) != original
        _require(track.get("changed") is changed,
                 f"Saved changed flag is inconsistent for {label}.")
    _require(plan.get("unsaved_editable_draft") is model.is_dirty(),
             "Saved draft status is inconsistent.")

    try:
        fresh = mp.sp.load_validated_summary(package_dir)
    except (mp.sm.ManifestError, OSError) as error:
        raise PlanImportError(f"Selected session changed or became unavailable: {error}") from error
    _require(fresh["manifest_sha256"] == identity,
             "Selected session changed while opening the saved mix plan.")
    return model


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Reopen an existing Studio mix plan.")
    parser.add_argument("package", help="Explicitly selected portable session folder")
    parser.add_argument("plan", help="Existing mix-plan JSON file")
    args = parser.parse_args(argv)
    try:
        model = load_mix_plan(args.package, args.plan)
    except PlanImportError as error:
        print(f"Mix plan refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "reopened verified metadata draft",
        "source_manifest_sha256": model.summary()["manifest_sha256"],
        "dirty": model.is_dirty(),
        "tracks": model.draft_rows(),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

