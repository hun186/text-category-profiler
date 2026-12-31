"""Fingerprint known local inference files, without importing ML libraries.

Pre/post observations do not prove actual worker-loaded bytes or authenticate
the source. Scope is known files of unsharded local checkpoints.
"""
import hashlib
import json
from pathlib import Path
import re

from BertScript.evaluation_snapshot import (
    MAX_LABEL_BYTES, MODEL_TYPES, _read_labels, _digest_json, _hash,
)

WEIGHTS = {"model.safetensors", "pytorch_model.bin"}
TOKENIZER_DATA = {"tokenizer.json", "vocab.txt", "vocab.json", "merges.txt",
                  "sentencepiece.bpe.model", "spiece.model", "tokenizer.model",
                  "vocab.model", "sentencepiece.model"}
TOKENIZER_FILES = TOKENIZER_DATA | {"tokenizer_config.json", "special_tokens_map.json",
                                    "added_tokens.json", "chat_template.jinja"}
FILES = WEIGHTS | TOKENIZER_FILES | {"config.json"}
_SCOPE = "KNOWN_LOCAL_UNSHARDED_FILES_PRE_POST"
MAX_CONFIG_BYTES = 8 * 1024 * 1024


def _state(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular local model file required")
    st = path.stat()
    if st.st_size <= 0:
        raise ValueError("empty local model file")
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _fingerprint(path, *, read_limit=None):
    before = _state(path)
    if read_limit is not None and before[2] > read_limit:
        raise ValueError("model metadata exceeds byte limit")
    digest = hashlib.sha256()
    data = bytearray() if read_limit is not None else None
    count = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            count += len(chunk)
            if data is not None:
                if count > read_limit:
                    raise ValueError("model metadata exceeds byte limit")
                data.extend(chunk)
            digest.update(chunk)
    if _state(path) != before or count != before[2]:
        raise ValueError("model file changed during capture")
    return {"name": path.name, "size": count, "sha256": digest.hexdigest()}, data


def validate_model_manifest(value):
    fields = {"scope", "model_type", "checkpoint", "files", "label_list_bytes_sha256",
              "ordered_labels_sha256", "manifest_sha256"}
    if not isinstance(value, dict) or set(value) != fields or value["scope"] != _SCOPE:
        raise ValueError("invalid model manifest")
    if value["model_type"] not in MODEL_TYPES:
        raise ValueError("invalid declared model type")
    if not isinstance(value["checkpoint"], str) or not re.fullmatch(r"checkpoint-[0-9]+", value["checkpoint"]):
        raise ValueError("invalid checkpoint name")
    records = value["files"]
    if not isinstance(records, list) or not 1 <= len(records) <= len(FILES):
        raise ValueError("invalid model file manifest")
    names = []
    for record in records:
        if (not isinstance(record, dict) or set(record) != {"name", "size", "sha256"}
                or not isinstance(record["name"], str) or record["name"] not in FILES
                or type(record["size"]) is not int or record["size"] <= 0):
            raise ValueError("invalid model file record")
        _hash(record["sha256"], "model file digest")
        names.append(record["name"])
    if (names != sorted(set(names)) or not (set(names) & WEIGHTS)
            or not (set(names) & TOKENIZER_DATA) or "config.json" not in names):
        raise ValueError("incomplete or unordered model file manifest")
    for key in ("label_list_bytes_sha256", "ordered_labels_sha256", "manifest_sha256"):
        _hash(value[key], key)
    if value["manifest_sha256"] != _digest_json({k: v for k, v in value.items() if k != "manifest_sha256"}):
        raise ValueError("model manifest digest mismatch")
    return value


def capture_model_manifest(checkpoint, *, model_type, label_path):
    """Observe known checkpoint files and validate config/LabelList order.

    Both supported weight filenames are recorded if present; actual loader
    selection is not asserted. Sharded checkpoints are unsupported. Other
    files, dependency versions and runtime tokenization are not bound.
    """
    root = Path(checkpoint)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("local checkpoint directory required")

    def inventory():
        names = {p.name for p in root.iterdir()}
        if names & {"model.safetensors.index.json", "pytorch_model.bin.index.json"}:
            raise ValueError("sharded checkpoint unsupported for capture")
        return sorted(names & FILES)

    names = inventory()
    records, config = [], None
    for name in names:
        record, data = _fingerprint(root / name, read_limit=MAX_CONFIG_BYTES if name == "config.json" else None)
        records.append(record)
        if name == "config.json":
            config = json.loads(data)
    label_record, raw = _fingerprint(Path(label_path), read_limit=MAX_LABEL_BYTES)
    labels = _read_labels(bytes(raw))
    if not isinstance(config, dict) or config.get("id2label") != {str(i): label for i, label in enumerate(labels)}:
        raise ValueError("checkpoint config and LabelList order mismatch")
    if inventory() != names:
        raise ValueError("checkpoint file inventory changed")
    result = {"scope": _SCOPE, "model_type": model_type, "checkpoint": root.name,
              "files": records, "label_list_bytes_sha256": label_record["sha256"],
              "ordered_labels_sha256": _digest_json(labels)}
    result["manifest_sha256"] = _digest_json(result)
    return validate_model_manifest(result)
