"""Synthetic immutable run-pin preview tests; no real stages or IO."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import unittest
from unittest.mock import patch

from scripts import bl002_run_pin_preview as run
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def freeze(p=None, **changes):
    t, c, vid = pair() if p is None else p
    args = dict(run_id="run-1", source_mode="LOCAL_ONLY", primary_tree=t,
                class_bytes=c, expected_pair_id=vid)
    args.update(changes)
    return run.freeze_run_preview(**args)


def stage(pin, name="DATASET", **changes):
    args = dict(stage=name, expected_run_id=pin.run_id, expected_pin_id=pin.pin_id)
    args.update(changes)
    return run.stage_inputs_preview(pin, **args)


class RunPinTests(unittest.TestCase):
    def test_same_pin_for_four_stages(self):
        pin = freeze()
        for name in run.STAGES:
            result = stage(pin, name)
            self.assertEqual(result["PinId"], pin.pin_id)
            self.assertIs(result["OrderedTrees"], pin.ordered_trees)
            self.assertIs(result["ClassBytes"], pin.class_bytes)
            self.assertFalse(result["RuntimeActivated"])
            self.assertFalse(result["StageConsumptionVerified"])

    def test_frozen_instance_and_independent_runs(self):
        old = freeze()
        new = freeze(pair(c=meta(("Child", "新", "", ""))), run_id="run-2")
        with self.assertRaises(FrozenInstanceError):
            old.run_id = "other"
        self.assertNotEqual(old.pin_id, new.pin_id)
        self.assertEqual(stage(old)["ClassBytes"], pair()[1])

    def test_order_of_supplementary_trees_is_bound(self):
        raw = b"opaque legacy tree"
        args = dict(supplemental_trees=(("ak4", raw, sha(raw)),))
        first = freeze(**args, tree_order=("primary", "ak4"))
        second = freeze(**args, tree_order=("ak4", "primary"))
        self.assertNotEqual(first.pin_id, second.pin_id)
        self.assertEqual(stage(second)["OrderedTrees"][0], ("ak4", raw))
        self.assertFalse(stage(second)["SupplementaryParserVerified"])

    def test_missing_duplicate_unknown_order_refused(self):
        raw = b"opaque"
        for order in (("primary",), ("primary", "primary"), ("primary", "missing")):
            with self.subTest(order=order), self.assertRaises(wire.SnapshotWireError):
                freeze(supplemental_trees=(("ak4", raw, sha(raw)),), tree_order=order)

    def test_bad_supplementary_identity_or_slot(self):
        raw = b"opaque"
        for slot, data, expected in (("ak4", raw, "0"*64),
                ("../x", raw, sha(raw)), ("primary", raw, sha(raw)),
                ("ak4", bytearray(raw), sha(raw))):
            with self.subTest(slot=slot), self.assertRaises(wire.SnapshotWireError):
                freeze(supplemental_trees=((slot, data, expected),), tree_order=("primary", slot))

    def test_changed_source_mode_or_run_changes_pin(self):
        pin = freeze()
        self.assertNotEqual(pin.pin_id, freeze(source_mode="CANDIDATE_PREVIEW").pin_id)
        self.assertNotEqual(pin.pin_id, freeze(run_id="run-2").pin_id)
        with self.assertRaises(wire.SnapshotWireError):
            freeze(source_mode="AUTO_FALLBACK")

    def test_explicit_label_binding(self):
        raw = b"Root\nChild\n"
        pin = freeze(label_bytes=raw, expected_label_sha256=sha(raw))
        self.assertIs(stage(pin)["LabelBytes"], raw)
        self.assertNotEqual(pin.pin_id, freeze().pin_id)
        for args in (dict(label_bytes=raw), dict(expected_label_sha256=sha(raw)),
                     dict(label_bytes=b"A\nA\n", expected_label_sha256=sha(b"A\nA\n"))):
            with self.subTest(args=args), self.assertRaises(wire.SnapshotWireError):
                freeze(**args)

    def test_stale_pin_run_or_unknown_stage_rejected(self):
        pin = freeze()
        for args in (dict(expected_pin_id="0"*64), dict(expected_run_id="other")):
            with self.assertRaises(wire.SnapshotWireError):
                stage(pin, **args)
        with self.assertRaises(wire.SnapshotWireError):
            stage(pin, "OTHER")

    def test_tampered_frozen_record_detected(self):
        pin = freeze()
        altered = replace(pin, class_bytes=b"changed")
        with self.assertRaises(wire.SnapshotWireError):
            stage(altered, expected_pin_id=pin.pin_id)

    def test_total_and_tree_budgets(self):
        with patch.object(run, "MAX_TOTAL_BYTES", 1):
            with self.assertRaises(wire.SnapshotWireError):
                freeze()
        with patch.object(run, "MAX_TREES", 1):
            with self.assertRaises(wire.SnapshotWireError):
                freeze(supplemental_trees=(("extra", b"x", sha(b"x")),),
                       tree_order=("primary", "extra"))

    def test_bad_primary_pin_rejected(self):
        with self.assertRaises(wire.SnapshotWireError):
            freeze(expected_pair_id="0"*64)


if __name__ == "__main__":
    unittest.main()
