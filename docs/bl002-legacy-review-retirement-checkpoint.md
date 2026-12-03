# BL-002 legacy review retirement checkpoint

## Verified static evidence (2026-12-04)

Repository: hun186/text-category-profiler. Audited main commit:
`8e94b522affe35b97982a2c1e5d8cedc4d7d3ef8` (#389).
[Hosted main run](https://github.com/hun186/text-category-profiler/actions/runs/47144702213)
and [JSON ZIP artifact](https://github.com/hun186/text-category-profiler/actions/runs/47144702213/artifacts/15746265164).
The downloaded ZIP SHA-256 matched the job log:
`9d19ccd53b9658b974470344f90806f114c5ab0ceb7faa9616df1e642945188c`.
Five auditor tests passed. All report fields except commit SHA match the
earlier PR test-merge artifact. Selected/scanned 678/678, 3646 excluded,
0 errors, 138 candidate records in 37 paths. Candidates overlap by kind:
14 imports, 28 strings, 62 text, 34 unresolved loaders.
No runtime import or real model/WorkPool/production taxonomy acceptance is
implied. This is a historical fixed-commit checkpoint, not a live guarantee.

## Review of all 34 computed-loader candidates

25 test/experiment candidates in 17 test files, inspected at the exact
audited commit (line numbers below refer to that commit). Each expression
or bounded call path points to the indicated non-AI target.

| Test file (under tests/) | Lines | Statically inspected target |
| --- | --- | --- |
| test_component_generator_path_contract.py | 64 | ComponentGenerator.py via TARGET |
| test_corpus_metadata_manager_path_contract.py | 83 | DatasetConverter.CorpusMetadataManager via MODULE_NAME |
| test_db_utils_manual_es_template_import.py | 75 | text_category_profiler.integrations.es_job_template via CANONICAL |
| test_dijkstra_vendor_boundary.py | 51 | fixed legacy/vendor Dijkstra paths |
| test_edited_zipfile_vendor_boundary.py | 63 | fixed legacy/vendor ZIP paths |
| test_es_ingest_script_boundary.py | 28 | fixed script/legacy ES ingest paths |
| test_es_secret_config.py | 5205 | _load_password helper; its two callsites at 20670/20678 iterate CONFIGS (ArtCluESJobTemplate.py, ESDataConfigFile.py) |
| test_jaal_viewer_path_contract.py | 65, 151 | fixed jaalViewer module and script |
| test_label_utils.py | 23 | ClassesTree/Label_utils.py |
| test_pipeline_configuration.py | 210 | TCF_Params/TCFParameters.py |
| test_process_runner.py | 75 | TCFMain.py |
| test_rand_experiment_boundary.py | 29 | fixed RAND experiment/legacy paths |
| test_sms_merger_path_contract.py | 52 | DatasetConverter.SMS.SMSMerger |
| test_tcf_cli_contract.py | 45 | pipeline/TCF_utils.py |
| test_tcf_main_characterization.py | 112, 236, 259, 275, 283, 332 | TCFMain.py |
| test_tcf_workpool_characterization.py | 66 | TCF_Params/TCFParameters.py |
| test_timestamp_experiment_boundary.py | 28, 38, 55 | fixed timestamp experiment/legacy paths |

Seven application/operator candidates point to fixed non-AI targets:
ArtCluESJobTemplate.py:11, ES_ingest_txt_to_es.py:28, Edited_zipfile.py:35,
Timestamp generator.py:15, dijkstra_algorithm_master/dijkstra_algorithm.py:30,
tulip_utils/Graph_Builder.py:39, utilities_RAND.py:12 (all under
text_category_profiler/). The maintenance candidate
scripts/bl001_stage_writer_check.py:67 iterates pandas and xlsxwriter.
The remaining application candidate
text_category_profiler/core/optional_config.py:16 accepts a module name
from its caller and remains unresolved by this bounded audit.

Result: 33/34 computed-loader candidates have non-AI target expressions
or bounded test call paths; one generic loader is unresolved. This is
not proof of runtime resolution or absence of other dynamic aliases,
untracked/generated code, external scripts or manual callers.

## Retirement decision boundary (proposal only)

- Candidates only: the five AI-specific review modules under BertScript
  (article_ollama_review, article_relevance_review, article_semantic_review,
  article_text_review, class_table_ai_proposals). All 14 static import
  candidates in the audited report originate in these retained modules or
  their tests. The only application text hit is a migration comment.
- Retain the main-owned class_table_metadata provider and its tests,
  migration, validation, Stage 4 and SMS callers. Do not delete local
  taxonomy data or modify the active runtime paths.
- Existing ClassTable workflow compiles and tests the legacy proposal
  module. Separate its AI-only checks from main metadata checks before
  any authorized removal; do not reduce main metadata/compile coverage.
  The audit workflow and documentation intentionally refer to the
  retained targets. Legacy commands remain available; new AI work is
  routed to the Collector as documented in #390.
- Before any source deletion, obtain explicit retirement authorization
  for exact scope, operator/external caller acceptance, destination
  compatibility including intended baseline selection, and independent
  CI/review at the candidate HEAD. No hidden replacement with an
  external runtime import or implicit cross-repo writeback.
- ATEI-004 remains separately gated: upstream Collector #26, #27 and
  #28 were confirmed merged (main b273d2ddd8533a4bc20c32d3d74c8310b8f8862d).
  Its status still requires human acceptance before production apply;
  a stable version-exchange/publication contract has not been verified.
  No integration or retirement authorization follows from that status.

No source, test, CI, taxonomy, security policy or framework changes in
this checkpoint. Do not treat a no-match static report as approval.
