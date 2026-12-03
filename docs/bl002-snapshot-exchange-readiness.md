# BL-002 / ATEI-004 snapshot exchange readiness checkpoint

2026-12-04. Read-only source and Hosted evidence inspection. This is not
implementation or production authorization.

## Verified producer milestone

Auto-Collector PR [#30](https://github.com/hun186/text-category-profiler-auto-collector/pull/30)
merged at `bb82f210643a6c027a4afad86d76625aa6028881`; reviewed HEAD
`716409f37d55bb9e9ce18946b6b524bc0655bfb4`.
[Ubuntu and Windows jobs](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47160857068)
succeeded and [formal Code Review](https://github.com/hun186/text-category-profiler-auto-collector/pull/30#issuecomment-7386067850)
completed with zero findings. The latest inspected Collector main is
`1598b09ca59dfbf023c8d1c11e3e7302c46a8d3f` (#31 merged,
multi-task same-base read-only preview). Collector status explicitly
retains human acceptance gates for real historical ZIP replay, Windows
GUI, production apply and cross-repository consumer coordination.

## Observed wire format (v1)

Pinned source: Collector main above, under
`TextClassificationDatasetOptimization/taxonomy_review/`:
`paired_snapshot_exchange.py`, `paired_version_store.py`,
`paired_transaction_journal.py`, `paired_delta_plan.py`.

- Exactly three files: 2-1.TopicTree_old.csv, 2-2.ClassTable_old.csv,
  snapshot-manifest.json. Producer verifier requires plain single-link
  files, expected file set, bounded reads and repeat reads.
- Manifest envelope SnapshotId and Snapshot. Snapshot contains
  SchemaVersion=1, Kind=ATEI_IMMUTABLE_PAIRED_SNAPSHOT, Source,
  BaselineDirectory, Generation, CommittedStateId, BackupOwnerMarkerId,
  BackupPath, VersionId, Files, FrozenPerRun=true, Approved=false.
- SnapshotId = SHA-256 of canonical Snapshot JSON (ASCII, sorted keys,
  compact separators, no NaN). Envelope uses same canonical encoding.
  VersionId = SHA-256 of ASCII "ATEI_PAIR_BACKUP_V1" + newline +
  exact tree SHA-256 + newline + exact class SHA-256. Role order matters.
  Files contains exact role filenames, Sha256 and Bytes.
- Manifest <= 16,384 bytes; each CSV <= 16,000,000 bytes and <= 100,000
  rows; strict UTF-8-sig CSV parsing with exact headers. Tree header:
  #母類別,子類別,日期,關係,備註. Class header:
  ClassLabel,CT,Explanation,Notes.
- COMMITTED_JOURNAL_PAIR requires a committed generation, state/owner
  IDs and absolute backup provenance. UNINITIALIZED_COMPATIBILITY_FALLBACK
  is explicitly opt-in at producer, with null generation/state/owner/backup;
  never treat it as a committed generation or last-good consumer fallback.
- BaselineDirectory/BackupPath are provenance strings (POSIX or Windows
  absolute), never consumer file locations. Hashes/checksums establish
  internal consistency, not authenticity, approval, freshness or lineage.
  The snapshot does not carry a common-base ID, signature, or parent chain.

## Main schema check

Main pinned at `c44fbe545e0f9938c68c4c1fe5b77cacda973ffb`:
ClassesTree/data/TopicTree.csv header matches producer tree header;
ClassesTree/data/ClassTable.csv header matches producer class header.
Git blob identities differ from the Collector prompt pair at the pinned
Collector SHA (these are Git blob IDs, not snapshot SHA-256 or VersionId):

| Role | Main | Collector prompt baseline |
| --- | --- | --- |
| TopicTree | e49bfacbbd2053d05cd6084dd88f0554778b4555 | cc06ad8bfa8e078bf7c68e693a58968e42c2434e |
| ClassTable | 0ad0180db95b3ecfabc47aa1a6347f860f80feed | 717bd265b352031781a06c9cc974efb0b3ff25b0 |

Matching headers do not establish row equivalence or a known common base.
Producer pair verification checks structural CSV and internal consistency,
not main runtime compatibility or graph/metadata alignment. ATEI-006
same-base preview is not a reconciliation of these two divergent baselines.

## Proposed consumer stages; not implemented

1. Confirm cross-repo coordination and synthetic-only consumer scope.
   Independently verify fixture snapshots against v1, including trusted
   expected SnapshotId/VersionId (operator-controlled channel), strict
   committed-source policy, bounds, canonical envelope, exact hashes,
   role order, mid-read change and extra/unsafe entries. No imports from
   Collector at runtime. No production data writes.
2. Establish known common-base identity and compare both local/external
   paired deltas; without it report differences only. Block new conflicts,
   case ambiguity, lost metadata and cycles; preserve historical anomalies
   as diagnostics, not silently repaired data.
3. Explicit opt-in per-run effective taxonomy snapshot only after
   acceptance. Local Only defaults, explicit existing inputs, TopicTree_AK4,
   class mapping and model/runtime contracts remain unchanged. Verify
   training/inference/GUI consume one pinned effective pair; no mixed
   generation, external mutation or implicit local CSV writeback.
4. Strict fail-closed for missing/corrupt/uncommitted external data;
   optional last-good fallback separately configured with warning and
   pinned identity, never silently conflated with producer uninitialized
   compatibility fallback. Synthetic regressions and dual-OS acceptance
   precede any real historical replay or formal runtime activation.

No change to taxonomy, application code, security policy, or legacy
entrypoints. Retirement remains a separate explicitly approved task.
