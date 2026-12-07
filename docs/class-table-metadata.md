# ClassTable metadata: CSV-first contract

The authoritative metadata file is ClassesTree/data/ClassTable.csv (UTF-8 with BOM). Its fixed schema is ClassLabel,CT,Explanation,Notes. Rows are sorted deterministically by exact English ClassLabel, with required unique ClassLabel and nonempty CT; Explanation and Notes may be empty. The 1,994 historical entries are preserved under guarded migration equivalence; the active CSV contains **2,707 unique ClassLabels** after reviewing four duplicate AI additions on 2026-11-02. Of these, **713** records have AI新增 Notes still marked 待人工審核 (the original 19 dated proposals plus 694 earlier undated additions). Their presence is not proof of human approval or independently verified news evidence. Duplicate CT values are warnings rather than errors.

BertScript/ClassTable.py has been removed to avoid confusion with the authoritative CSV. All maintained callers now use the stdlib-only loader `BertScript.class_table_metadata.load_class_table()`, returning the same ClassLabel → {CT, Explanation, Notes} dictionary. Both direct-run scripts and package imports resolve the repository-owned `ClassesTree/data/ClassTable.csv` by using the loader's `__file__` to find the repository root, without machine-specific paths or cwd mutation. The CSV and `ClassesTree/data/TopicTree.csv` are colocated but have separate metadata and graph ownership. The historical misspelling Explaination is permitted only inside the one-time migration reader, not in active metadata or Dash UI.

External Python callers must migrate as follows:

```python
from BertScript.class_table_metadata import load_class_table
ClassTable = load_class_table()
```

The old `from ClassTable import ClassTable` and `from BertScript.ClassTable import ClassTable` interfaces no longer work. This remains an intentional Python import compatibility change. Moving the authoritative ClassTable CSV changes its filesystem path but **not its bytes**, schema, or TopicTree graph. External scripts using the former `BertScript/ClassTable.csv` file path must update it.

Notes（備註）可記錄類別來源、修訂理由及 AI 提議，與表示類別定義的 Explanation 分開，不應用 Notes 覆寫分類說明。建議 AI 自動生成紀錄格式：

    AI新增｜日期=2026-10-31｜來源=https://example.org/article｜理由=經多篇文本識別為現有類別缺口｜狀態=待人工審核
    AI補充｜日期=2026-10-31｜來源=https://example.org/article｜理由=補強現有類別的辨別條件｜狀態=待人工審核

- `AI新增` 指 AI **提議**新增類別，`AI補充` 指 AI **提議**補強既有欄位；只表示來源，不等於品質合格或已獲批准。人工可在 Notes 自由編寫備註。
- AI 應保留來源 URL/來源識別、日期、理由與 `待人工審核` 狀態；若無可靠證據不可杜撰來源。多次修訂請保留原紀錄或於 PR 留下變更歷程，不得直接覆寫人工作出的說明。
- 未來自動蒐集文本代理人應先產生 **候選 CSV 與 PR/diff**，確認類別去重、TopicTree 節點關係及人工審核後，才合併到正式 ClassTable；**Notes 文字不具備授權或自動核准功能**。避免尚未審核的類別直接進入分類資料集與視覺化。
- `BertScript.class_table_metadata.load_class_table()` 回傳的 dict-of-dicts 保留 `CT`、`Explanation`、`Notes` 鍵；CSV 讀寫、候選合併與 Unicode/逗號/換行必須保全備註內容。舊版三欄輸入須先轉成四欄再交給正式 validator。

Graph authority remains ClassesTree/data/TopicTree.csv, next to the new ClassTable CSV location. The historical prompt file TextClassificationDatasetOptimization/ChatGPT提問模板/2-1.TopicTree_old.csv is not the active graph authority and may differ from current TopicTree. TopicTree edges remain separate from metadata and both parent AND child endpoints form the node set, including non-hierarchical relations.

The October 2026 metadata alignment renames `Government Real Estate Policy` → `CN Government Real Estate Policy` (CT: 中國政府房地產政策) and `Real Estate Industry` → `CN Real Estate Industry` (CT: 中國房地產業). The full existing explanation of the industry label is preserved. Both CN-scoped names already appear in the active TopicTree; the two generic old keys are removed, not kept as duplicate aliases. Legacy migration verification includes these two explicit, guarded corrections, while strictly preserving every other label and metadata value.

## 2026-11-02 duplicate AI entries and safe append preflight

Four later AI rows duplicated existing ClassLabel IDs (`Autonomous Car Industry`,
`Navigational Warning-Fishing in Unauthorized Zone`, `Timestamp`,
`Hepatology`). The first-seen records and all other unique metadata values
remain authoritative; the four exact AI rows, old line numbers, original
Notes and retained values are preserved for review in
`ClassesTree/review/class-table-duplicate-ai-proposals-20261102.csv`.
**Hepatology's first-seen record itself has pending AI Notes**, and was
not assumed to be human-approved. Formal CSV was re-sorted to canonical
ClassLabel order. TopicTree relationships did not change.

Before copying new metadata rows into the official CSV:

```sh
python -m BertScript.class_table_metadata check-append --candidates new_ClassTable.csv --json
```

This read-only operation rejects every candidate whose literal `ClassLabel`
already exists, without touching either file; it does **not** approve new
translations, bypass `class_table_ai_proposals` source/approval preflight,
or perform an append. An existing label's CT change must use a separately
reviewed revision, not a second CSV row.

Validation (stdlib-only):

    python -m BertScript.class_table_metadata validate --strict-order --json

After editing metadata manually, run this read-only preflight before committing.
`--strict-order` rejects out-of-order ClassLabel rows without sorting or rewriting
any file; the existing default validation behavior is unchanged. Changes under
`ClassesTree/data/` or `ClassesTree/review/` also trigger full dependency-light CI.

By default duplicate CT, graph nodes missing metadata, and orphan metadata are warnings (no mass auto-fill). --strict-tree turns set differences into failures. Duplicate/blank ClassLabels, blank CT, malformed CSV, or round-trip failures are errors.

For ChatGPT-proposed new edges, supply ClassTable_新增條目.csv with the canonical metadata schema and run:

    python -m BertScript.class_table_metadata merge --base-tree original-TopicTree.csv --edges 新增邊.csv --candidates ClassTable_新增條目.csv --output review-ClassTable.csv

Candidate ClassLabels MUST equal (all parent/child nodes in 新增邊.csv) minus (original TopicTree parent/child nodes); collisions with existing ClassTable keys fail. The output is not the official ClassTable until reviewed and explicitly deployed.

Reproduce and verify the migration against Hosted GitHub's pre-refactor source:

    git show ec212fd17835dd939b010a680955f95f12593598:BertScript/ClassTable.py > legacy-ClassTable.py
    python -m BertScript.migrate_class_table --source legacy-ClassTable.py --verify ClassesTree/data/ClassTable.csv

The command above intentionally remains a **strict 1,994-row exact historical
comparison** and now fails on the expanded active metadata. For current CI,
explicitly permit only additional rows retaining pending AI provenance:

    python -m BertScript.migrate_class_table --source legacy-ClassTable.py --verify ClassesTree/data/ClassTable.csv --allow-pending-additions

This opt-in mode requires **all historical CT/Explanation values to
match**, with narrowly attested legacy-only corrections: five older reviewed
field splits in `CURATED_METADATA_OVERRIDES`; exact spellings
`Autonomous Car Industry,` → `Autonomous Car Industry`,
`Navigational Warning-Fishing In Unauthorized Zone` →
`Navigational Warning-Fishing in Unauthorized Zone`, and `TimeStamp` →
`Timestamp`; and the source-verified `Africa Debt` CT typo correction
`非洲債物` → `非洲債務`. Every correction checks its literal old value,
and unknown changes still fail. The older 694 AI additions preserve the
original undated, `TopicTree.csv`-attributed `AI新增｜…｜狀態=待人工審核`
Notes (including a bounded optional `提醒`); the previously documented 19
dated additions retain mandatory date/source/reason and optional `目標類別`.
These historical exemptions apply **only** to `--allow-pending-additions`
migration verification, not to newly generated candidates, whose separate
AI proposal gate still requires valid dates. Neither validation mode marks
an AI record approved or writes to the CSV; canonical sorting and unique IDs
remain strict.


Snapshot: 1,994 unique legacy labels, 434 nonempty legacy explanations, 3,128 TopicTree edges, and 2,670 graph nodes. Python's last-key-wins behavior preserves the effective historical definition of the duplicated SASF-Accessory-Glasses-Sunglasses label and duplicated Maritime Industry-Ports And Logistics explanation. Except for the explicitly documented label renames, all other unique keys and CT/Explanation text are preserved. The four confirmed copy/paste corruptions are corrected: Commerce's unrelated Nice attack explanation is transferred to 2016 Nice Truck Attack, that event's CT is fixed, and ASUS/Samsung CTs no longer say Apple. Other possible semantic issues are not rewritten.

BertScript/ClassTable - 複製.py remains a historical backup only; it is not an active loader or metadata authority. Legacy deployment snapshots remain isolated, not silently reworked. The active Dash table column now uses Explanation.

Tests:

    python -m unittest -v tests.test_class_table_metadata tests.test_class_table_csv_only

Hosted workflow checks migration equivalence, metadata, compile, and regression tests, not full ML/GPU integration.

## AI candidate provenance preflight (BL-002, read-only)

**Ownership update (2026-12-03):** New AI candidate and evidence review work belongs in [Auto-Collector](https://github.com/hun186/text-category-profiler-auto-collector). From its `TextClassificationDatasetOptimization` directory, use `python -m taxonomy_review.class_table_ai_proposals --candidates PATH --json`. The migrated CLI defaults to the Collector's prompt baseline pair (`2-2.ClassTable_old.csv` and `2-1.TopicTree_old.csv` when graph edges are supplied), not this repository's active taxonomy. Explicitly select the intended base and paired graph when comparing a different snapshot. The examples below describe the retained legacy main-repository CLI, not the default route for new AI work. It remains available for existing callers/tests; no automatic cross-repository synchronization, removal, or taxonomy approval is implied. Main `BertScript.class_table_metadata` and its local validation/migration commands remain supported.

A dataset-collection agent should write a separate **candidate-only** CSV with the
same four columns, never update `ClassesTree/data/ClassTable.csv` directly. A
candidate's Notes must use one of these exact prefixes:

```text
AI新增｜日期=2026-10-31｜來源=可追溯新聞來源或文件識別｜理由=現有分類範圍不足｜狀態=待人工審核
AI補充｜日期=2026-10-31｜來源=可追溯新聞來源或文件識別｜理由=補強原有說明｜狀態=待人工審核
```

To validate candidate metadata **without writing anything**:

```bash
python -m BertScript.class_table_ai_proposals --candidates ClassTable_候選.csv --json
python -m unittest -v tests.test_class_table_ai_proposals
```

The check verifies Notes field order and nonblank source/reason, canonical ISO
date, pending-review status, and correct use of AI新增 (new ClassLabel) versus
AI補充 (existing ClassLabel with unchanged human CT). A changed Explanation
in an AI補充 candidate is **only a suggestion**: this tool does not merge or
overwrite that content. A value like `狀態=已核准` is rejected because a
candidate file cannot grant its own approval. Each candidate must have valid
ClassTable CSV schema; duplicate labels are rejected by the existing loader.

**Limits:** A nonblank source is not proof that the source is genuine or
relevant. This stage does not fetch articles, de-duplicate documents,
validate proposed TopicTree edges, verify semantic correctness, or approve
any changes. Those checks and a human review remain mandatory before
any separate, explicitly authorized merge process. Passing preflight is
never an Auto-Merge authorization for AI-generated taxonomy/data changes.


### Optional TopicTree proposed-node alignment (read-only)

For candidate graph expansions, pair an original TopicTree snapshot with a
separate CSV of proposed graph edges:

```bash
python -m BertScript.class_table_ai_proposals --candidates ClassTable_候選.csv --base-tree ClassesTree/data/TopicTree.csv --edges TopicTree_新增邊.csv --json
```

Both `--base-tree` and `--edges` are required together. The set of
parent/child endpoints newly introduced by proposed edges, relative to the
original TopicTree, must be exactly the AI新增 candidate ClassLabels.
Unmatched new nodes or candidates missing proposed edges are rejected.
Existing graph nodes may serve as attachment points. Omit both options
for metadata-only candidate checks that do not propose new graph nodes.

Preflight additionally rejects self-edges, exact duplicate `(parent, child, relation)`
triples (whether repeated within the proposal or already present in the original
TopicTree), and **new directed cycles involving a proposed literal `contains`**
relationship. The same endpoints with a different relation are not considered
an exact duplicate. Existing graph anomalies are not reclassified by this
candidate-only check, and non-`contains` relations are not presumed to be a
hierarchy. A successful report includes `ProposedEdgesStructurallyChecked`.

Passing this **does not approve** edge direction, taxonomy meaning, source
claims, relationships of other types, or any change to official CSV data.
The report explicitly retains `GraphRelationshipsApproved: false`.


### Optional local article integrity and deduplication (read-only)

For offline dataset-collection proposals, an agent may supply a separate JSON
manifest and local TXT article snapshots. This is **optional** and does not
change the existing provenance-only invocation. Example `evidence.json` next to
`articles/a.txt`:

```json
{
  "schema_version": 1,
  "articles": [
    {
      "source": "https://example.org/news/1",
      "file": "articles/a.txt",
      "sha256": "<64 lowercase SHA-256 hex characters for the exact UTF-8 TXT bytes>"
    }
  ]
}
```

```bash
python -m BertScript.class_table_ai_proposals --candidates ClassTable_候選.csv --evidence-manifest evidence.json --json
```

`source` is an exact string identifier: it must match the `來源` value in
candidate Notes. The tool reads files **only inside** the manifest folder
(including symlink destinations), verifies SHA-256 against actual bytes, rejects
empty/oversized (greater than 10 MB) files, duplicate source identifiers,
identical source content under different identifiers, missing candidate source
links and malformed manifests. Maximum 1,000 manifest articles. It performs no
network requests and never modifies the input articles, candidate CSV or
authoritative taxonomy. An unused evidence article is counted but not treated
as proof of relevance.

This checks local bytes and exact identifiers, **not** whether a URL exists,
whether its claimed news origin is genuine, whether the text supports the
proposed category, near-duplicate/paraphrased content, or whether a human has
approved it. The JSON response explicitly keeps `Approved: false`,
`SourceAuthenticityVerified: false` and
`EvidenceSemanticRelevanceVerified: false`. Do not use this gate to
merge AI proposals into ClassTable/TopicTree automatically.
