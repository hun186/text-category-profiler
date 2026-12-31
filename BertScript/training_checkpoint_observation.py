"""Conservative checkpoint observation around the existing Trainer call.

A newly observed checkpoint at the reported step is not proof Trainer
created it, nor a guarantee of actual optimizer exposure. Caller owns
exclusive workspace coordination; no model is loaded by this module.
"""
import os
from pathlib import Path
import re

from BertScript.prediction_model_identity import capture_model_manifest, validate_model_manifest

MAX_ENTRIES = 10_000
_CHECKPOINT = re.compile(r"checkpoint-[0-9]+")
_RETURN_STATES = {
    "BASELINE_UNAVAILABLE", "NO_REPORTED_STEP", "PREEXISTING_STEP",
    "NO_STEP_CHECKPOINT", "CAPTURE_FAILED", "OBSERVED_NEW_STEP_CHECKPOINT",
}


def _root_identity(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("local training output directory required")
    st = root.stat()
    return (root.resolve(strict=True), st.st_dev, st.st_ino)


def capture_checkpoint_baseline(directory):
    """Record existing checkpoint names, with bounded streaming enumeration."""
    root = Path(directory)
    try:
        identity = _root_identity(root)
        names = set()
        with os.scandir(root) as entries:
            for i, entry in enumerate(entries, 1):
                if i > MAX_ENTRIES:
                    raise ValueError("checkpoint baseline entry limit")
                if _CHECKPOINT.fullmatch(entry.name):
                    names.add(entry.name)
        if _root_identity(root) != identity:
            raise ValueError("training output directory changed")
        return identity, names
    except (OSError, ValueError, RuntimeError):
        return None


def _observation(status, manifest=None):
    return {"status": status, "model_manifest": manifest}


def observe_returned_checkpoint(directory, baseline, step, prepared):
    if baseline is None:
        return _observation("BASELINE_UNAVAILABLE")
    if type(step) is not int or step <= 0:
        return _observation("NO_REPORTED_STEP")
    root = Path(directory)
    name = "checkpoint-" + str(step)
    try:
        identity, names = baseline
        if _root_identity(root) != identity:
            return _observation("BASELINE_UNAVAILABLE")
        if name in names:
            return _observation("PREEXISTING_STEP")
        path = root / name
        if not os.path.lexists(path):
            return _observation("NO_STEP_CHECKPOINT")
        manifest = capture_model_manifest(
            path, model_type=prepared["model_type"],
            label_path=root / "TopicAnalysis_LabelList.txt")
        if (manifest["ordered_labels_sha256"] != prepared["ordered_labels_sha256"]
                or _root_identity(root) != identity):
            return _observation("CAPTURE_FAILED")
        return _observation("OBSERVED_NEW_STEP_CHECKPOINT", manifest)
    except Exception:
        # Evidence capture failure is not a training exception. Do not
        # persist filesystem paths or potentially sensitive exception text.
        return _observation("CAPTURE_FAILED")


def validate_checkpoint_observation(value, receipt):
    if not isinstance(value, dict) or set(value) != {"status", "model_manifest"}:
        raise ValueError("invalid checkpoint observation")
    status, manifest = value["status"], value["model_manifest"]
    if receipt["status"] != "TRAIN_CALL_RETURNED":
        if status != "NOT_ATTEMPTED" or manifest is not None:
            raise ValueError("nonreturned training has checkpoint observation")
        return
    if status not in _RETURN_STATES:
        raise ValueError("invalid returned checkpoint observation")
    if status != "OBSERVED_NEW_STEP_CHECKPOINT":
        if manifest is not None:
            raise ValueError("unavailable checkpoint carries manifest")
        return
    validate_model_manifest(manifest)
    step = receipt["reported_global_step"]
    if (type(step) is not int or step <= 0 or manifest["checkpoint"] != "checkpoint-" + str(step)
            or manifest["model_type"] != receipt["model_type"]
            or manifest["ordered_labels_sha256"] != receipt["ordered_labels_sha256"]):
        raise ValueError("checkpoint observation does not match training receipt")
