# BL-002: historical shared pair evidence (read-only, 2026-12-04)

## Scope

GitHub path history and exact blob reads from the two pinned Main tips:
- Main: `7db8a414dacbad5083d18a02dce1c242d3319742` (PR #397 merged).
- Collector: `ebfece930e1c38c4be9b85819dbdd41a69212474`.
- Main paths: ClassesTree/data/TopicTree.csv and ClassTable.csv.
- Collector paths: TextClassificationDatasetOptimization/ChatGPT提問模板/
  2-1.TopicTree_old.csv and 2-2.ClassTable_old.csv.

The latest matched pair among the inspected recent history is a strong
**shared-content comparison-base candidate**, not proof of the cross-repo
copy event or an approved integration base. No writes to taxonomy, real
snapshot publication, formal consumer acceptance or runtime activation.

## Historical matches

| Main commit | Collector commit | Pair identity |
| --- | --- | --- |
| 0f1e7c1c1993ba76062a893062da75c72df43eeb (Nov 13) | 6036aa436c09676961c4429a6c7921b6d3df1b23 (Nov 13) | both blobs equal |
| 1e0c148deaed99e4bfbd894f8d105f065fcf2b7a (Nov 25) | 65ee5daad03fb342dd0b80955d38f06b1255172b (Nov 21) | both blobs equal |
| a5e9c70466ec0dfea15fc37245490d7c70231e81 (Nov 26 06:31:10 UTC) | 877637d7880947c16d74a0327e0399182c37d091 (Nov 26 06:31:21 UTC) | both blobs equal |

Nov 12 comparison matched tree only, not metadata; do not mix independently
matched files. For Nov 26, compare-commits reported both Main tips ahead,
behind=0, merge base equal to their respective matching commits (26 and
39 commits ahead). Main's subsequent ClassTable sorting commit
076e376c5092d23b7a911c4b291ca0ec0b24cd60 changed only the metadata blob.
Collector's four later pair-changing commits (Nov 27, 29 twice, 30) have
different paired identities. This is a bounded inspection of these path
histories, not exhaustive rename/branch or external editor history.

## Exact bytes and identity

Five unique blobs retrieved read-only. Re-encoded UTF-8 bytes, independently
recomputed Git blob SHA-1 over "blob <byte length>\0" plus bytes, matched
each expected Git blob ID. SHA-1 and SHA-256 implementation checked against
standard "abc" vectors before hashing. This independent connector-side
diagnostic is not an execution of the repository Python preview engine.

| Role | Git blob | SHA-256 | Bytes | Data rows |
| --- | --- | --- | ---: | ---: |
| Base/local tree | e49bfacbbd2053d05cd6084dd88f0554778b4555 | a7daa258a6b0e839540749c2f09687e3183806cbfb5620a39603338fad6152fc | 246076 | 3283 |
| Base metadata | d2a99a48f7089c250791ce33bfe22f4e6075787d | 107cd487f3ff702688cd54939168258861f675b367acd9270db44e7dd0cab81f | 335516 | 2812 |
| Local metadata | 0ad0180db95b3ecfabc47aa1a6347f860f80feed | 376a5266ecacdcb676ce859ea4257e68122e43b94256d390d36b8dc2175da5cc | 335516 | 2812 |
| External tree | cc06ad8bfa8e078bf7c68e693a58968e42c2434e | 37f470e9e82a039a5243d7d8c29d60fba42803c124abd7223c19d9ccd8e74617 | 287531 | 3413 |
| External metadata | 717bd265b352031781a06c9cc974efb0b3ff25b0 | 73e2b606412d769515bf84be738d7d630d1fb8d5a601af09abfc4fdaccd0b6ec | 378568 | 2929 |

Computed ATEI v1 content PairVersion IDs (role-ordered SHA-256 formula;
not committed SnapshotId or publication receipts):
- Base: 974e22da414a09c167d843da5d757f848c0676f263041685dd1a7eabb3378c55
- Local: 3efed2a2f0a393501360a5ccd3da61d0274f656fcd23f9a9897ed7116ac98475
- External: ddc86f6461c01c597dc174e523a4514ee937dd5b59c51bfacd9903e61e335db4

## Actual read-only differences

Independent CSV parsing of the pinned bytes verified exact headers, uniform
row widths, no NUL fields, no duplicate exact ClassLabels. No raw metadata
or taxonomy labels are copied into this report. Counts compare multisets
and exact ClassLabel identity, not approved operations.

| Metric vs base | Local | External |
| --- | ---: | ---: |
| Tree base-only row occurrences | 0 | 40 |
| Tree current-only row occurrences | 0 | 170 |
| Tree base-only endpoint groups | 0 | 29 |
| Tree current-only endpoint groups | 0 | 170 |
| Shared endpoint groups with changed row multiset | 0 | 10 |
| Metadata base-only labels | 0 | 12 |
| Metadata current-only labels | 0 | 129 |
| Shared metadata labels changed | 0 | 2 |
| Changed CT / Explanation / Notes | 0 / 0 / 0 | 2 / 1 / 0 |

Main metadata row order is different but sorted row multiset and all
metadata values are equal. Of 12 missing external labels, 4 have a
lowercase-equivalent newly present label. This is a rename hint, not
authorization or semantic equivalence.

| Structural diagnostic | Base / Local | External |
| --- | ---: | ---: |
| Graph nodes | 2800 | 2921 |
| Graph nodes without metadata | 9 | 8 |
| Metadata outside graph | 21 | 16 |
| Lowercase collision groups | 3 | 0 |
| Hierarchy cycle-or-blocked residual nodes | 0 | 0 |
| Exact duplicate tree rows | 5 | 0 |

Lowercase uses JavaScript toLowerCase, not Python Unicode casefold; counts
are independent diagnostics, not proof of complete graph/metadata validity
or live runtime acceptance. Blank or contains relations count as hierarchy.

## Next decision boundary

- The Nov 26 exact paired ancestor snapshots provide evidence to propose
  the base content ID above for explicit reconciliation. Still confirm the
  intended base, exchange authorization and trustworthy real snapshot
  delivery. Do not treat a self-asserted checksum or matching Git content
  as approval, signature, or verified producer transaction.
- Report the 12 missing metadata labels, changed rows and removed endpoint
  groups as review items; do not silently union or delete. Historical
  duplicate/case/gap diagnostics must be preserved for comparison.
- PR #394 content verifier and #396 two-way / #397 three-way pure diagnostic
  modules merged. #397 reviewed HEAD 5415b4a, 22/22 workflows, 23/23 checks,
  20/20 tests on each OS (run 47261454578), formal clean. #396 post-merge
  22/22 passed. #397 post-merge pending at this checkpoint.
- #395 directory acquisition remains HOLD: formal security review state
  null after requests, and latest Main diverged. Refresh candidate against
  current Main, verify new CI/code/security evidence before merge. No
  alternate review authority or production integration authorization.
