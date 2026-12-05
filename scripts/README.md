# Maintenance scripts

These commands are manually invoked tools, separate from the production
`text_category_profiler` package and the classifier pipeline.

## Elasticsearch TXT ingestion (BL-001)

- Authoritative implementation: `scripts/ES_ingest_txt_to_es.py`.
- Legacy CLI path: `text_category_profiler/ES_ingest_txt_to_es.py` (delegates to the same implementation).
- Options `-i/--index`, `-d/--dir`, `--host`, `--batch`, `--lang`, `--user`,
  `--op` and `--dedup-by-content` retain their established defaults and meaning.
- Example read-only help: `python scripts/ES_ingest_txt_to_es.py --help`.
- **Do not run ingestion as a smoke test**: ordinary execution connects to
  Elasticsearch and can create an index or write/overwrite documents. Use an
  explicitly selected test cluster and reviewed inputs before invoking it.
- Importing the script or old wrapper does not import the Elasticsearch client,
  connect to a cluster, or enumerate the file tree; bulk insertion loads the
  optional Elasticsearch integration on demand.
- Dependency-light regression:
  `python -m unittest -v tests.test_es_ingest_script_boundary` (temporary files,
  faked Elasticsearch client, no actual service).
- Existing Python helper API is exposed by the old module through lazy delegation.
  Do not remove the wrapper until external import/CLI callers have been surveyed.

## BL-001 Stage-local writer compatibility check (private fixtures)

On Windows, from the repository root in the intended Python/Anaconda environment, run `run-bl001-stage-writer-check.bat` without arguments. Cross-platform equivalent: `python -m scripts.bl001_stage_writer_check`. The command verifies pandas and xlsxwriter can import, executes existing Stage-local TSV/XLSX/SQLite, configurable canonical TSV (with an isolated multicore stub), and canonical multi-sheet XLSX tests (sheet names, row heights, finite widths), **and requires a separate successful real TSV write** in a private tempfile. The additional real-output probe prevents a legacy failure-equivalence test from reporting a false compatibility pass; pandas 3.1.1 is included in the Hosted matrix for the Stage-local TSV quotechar=None follow-up. All I/O stays in private tempfiles/in-memory databases. It returns `STATUS=PASS_FOCUSED` (exit 0) only when all selected tests run without skip or failure; missing dependencies return `STATUS=BLOCKED_DEPENDENCY` (exit 2), and failed/empty/skipped tests return `STATUS=FAIL_FOCUSED` (exit 1). This is not a full Windows GUI, production WorkPool, concurrent DB or model acceptance. Do not use it to justify a production migration without the separate release gates in `.codex/workflows.md`.

## BL-001 stage-local SQLite schema audit (read-only)

For a **quiescent copy** of a DatasetConverter/BertScript stage SQLite database:

```bash
python scripts/bl001_stage_sqlite_audit.py --db "path/to/copied-stage.sqlite3"
```

Outputs one JSON report; exit 0 means `sampleSrc.text` exists and `text_Index` is exactly a plain, non-unique, full, ascending BINARY index of that real column. UNIQUE, partial, descending and NOCASE variants are rejected even if their index keys read `text`; exit 1 means a missing/unsafe/unreadable schema. The command only reads SQLite metadata, uses `mode=ro&immutable=1` plus `query_only`, and refuses symlinks, journal/WAL sidecars and nonexistent files. It does **not** read records, repair databases or run any classifier. Do not run against a live database: immutable does not reflect uncheckpointed writes and this is not a concurrency/integrity guarantee. Tests: `python -m unittest -v tests.test_bl001_stage_sqlite_audit`. See `docs/release-prep/bl001-stage-local-sql.md`.


## BL-002 synthetic smart-integration workbench demo

Use the intended Python environment with Dash installed. From the repository
root on Windows, run `run-bl002-review-demo.bat`; cross-platform:
`python -m scripts.bl002_review_demo_preview`. Open http://127.0.0.1:8065
manually in a browser, and press Ctrl+C in the terminal to stop. If the
port is occupied, stop the conflicting local service only if authorized;
the demo does not select a fallback address. No input paths are accepted.
It uses synthetic rows only, not TopicTree.csv, ClassTable.csv, a Collector
snapshot or a model. Review both Demo Added items, inspect candidate
preview, withdraw a decision, and reload to verify reset. Choosing the
tree addition while retaining the absent local metadata should show a
structural block. This local demo is not an authenticated service and
must not be repurposed to serve production data.

Browser CI installs Chromium with Playwright and explicitly enables
`BL002_BROWSER_ACCEPTANCE=1` for
`python -m unittest -v tests.test_bl002_review_demo_preview`.
On a local machine, install Dash and Playwright and run
`python -m playwright install chromium` before opt-in browser testing.
Ordinary dependency-light discovery does not start the browser or server.
The browser acceptance uses a separate ephemeral loopback port.

The workbench draft transfer controls download `bl002-review-draft.json` explicitly. Selecting that file after a refresh does not change decisions until the replace-import button is clicked. Import requires the same three pinned pairs and valid claims; an invalid import preserves the current draft and clears any candidate preview. Export before closing the page; no auto-save or server-side persistence is provided. The JSON is an unverified draft, not a signed approval, and candidate validation must be rerun after restore.

The synthetic demo now includes fixed synthetic model label lists and checkpoint mapping metadata. Retain both local decisions to preview matching metadata and four stage content receipts; take both external additions to see a valid candidate with missing model coverage and blocked run-plan preview. The displayed receipts do not indicate real stage execution. Model weights and supplementary parser semantics remain unverified. No model or taxonomy paths can be supplied to the demo launcher. The generic unserved workbench accepts optional immutable model metadata only through its trusted Python factory, never a browser upload.
