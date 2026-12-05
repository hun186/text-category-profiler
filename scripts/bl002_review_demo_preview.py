"""Explicit synthetic-only workbench demo; never accepts real taxonomy paths.

The demo is for local usability acceptance, not production hosting.
Only a fixed loopback address is used; the host is not authenticated.
"""
import argparse
import csv
import io
import json

from scripts import bl002_review_workbench_preview as workbench
from scripts import bl002_snapshot_wire_preview as wire

DEMO_HOST = "127.0.0.1"
DEMO_PORT = 8065


def _encode(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _pair(tree_rows, class_rows):
    tree = _encode(wire.TREE_HEADERS, tree_rows)
    metadata = _encode(wire.CLASS_HEADERS, class_rows)
    pin = wire.digest(("ATEI_PAIR_BACKUP_V1\n" + wire.digest(tree)
                       + "\n" + wire.digest(metadata)).encode("ascii"))
    return tree, metadata, pin


def demo_inputs():
    """Create independent immutable synthetic inputs with no file reads."""
    base_tree = [("Demo Root", "Demo Child", "", "contains", "")]
    base_meta = [("Demo Root", "示範根類別", "", ""),
                 ("Demo Child", "示範子類別", "", "")]
    base = _pair(base_tree, base_meta)
    external = _pair(base_tree + [
        ("Demo Child", "Demo Added", "", "contains", "示範新增關係")],
        base_meta + [("Demo Added", "示範新增類別", "示範說明", "")])
    args = {}
    for role, pair in (("base", base), ("local", base), ("external", external)):
        args[role + "_tree"], args[role + "_class"], args["expected_" + role + "_id"] = pair
    return args


def demo_model_preview():
    """Synthetic old model metadata: no output index for Demo Added."""
    names = ("Demo Root", "Demo Child")
    labels = ("\n".join(names) + "\n").encode("utf-8")
    config = json.dumps({"id2label": {str(i): name for i, name in enumerate(names)},
                         "label2id": {name: i for i, name in enumerate(names)}}).encode("utf-8")
    return {"model_type": "PytorchMMBERT", "model_labels": labels,
            "expected_model_label_sha256": wire.digest(labels),
            "dataset_labels": labels, "expected_dataset_label_sha256": wire.digest(labels),
            "checkpoint_config": config, "expected_config_sha256": wire.digest(config),
            "run_id": "demo-review-preview", "supplemental_trees": (),
            "tree_order": ("primary",)}


def create_demo_app():
    from dash import html
    app = workbench.create_workbench_app(model_preview=demo_model_preview(), **demo_inputs())
    app.layout.children.insert(0, html.P(
        "模擬資料專用：不讀取正式分類表、不寫回、不啟用模型。",
        id="bl002-demo-notice", style={"fontWeight": "bold"}))
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description="Synthetic-only local review demo")
    parser.parse_args(argv)
    app = create_demo_app()
    print(f"Synthetic-only workbench: http://{DEMO_HOST}:{DEMO_PORT}")
    print("Press Ctrl+C to stop; no production taxonomy is read or modified.")
    app.run(host=DEMO_HOST, port=DEMO_PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
