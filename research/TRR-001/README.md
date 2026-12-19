# TRR-001 — Research record, v1.3

**James Chen — Independent Researcher**

Explainable Document Recommendation through Hierarchical Taxonomy Graphs and Segment-Level Text Composition Analysis

融合階層式類別圖譜與文本組成分析之可解釋文件推薦方法

Version DOI: https://doi.org/10.5281/zenodo.24911283. Concept DOI (all versions): https://doi.org/10.5281/zenodo.24911282. Record: https://zenodo.org/records/24911283.

Publication evidence (2026-12-07): author-provided Zenodo page screenshot shows Published December 7, 2026, Version 1.3, Report, Open, matching title and both DOIs. Direct external retrieval remains unavailable; deposited bytes and license are not shown. The creator display reads `James, Chen (Researcher)`; confirm the family/given-name fields and affiliation against the intended author name James Chen (given James, family Chen, Independent Researcher). Do not infer verification of those fields or change the report citation from display order alone. Not peer reviewed.

## Research scope

TCP integrates segment-level classification, multi-parent hierarchical taxonomy graphs, graph-derived information utility scores, document composition analysis, and task-oriented explainable recommendation. The report includes a real green-energy subgraph, diagrams and proposed controlled experiments.

## Evidence distinctions

- Historical structural audit of the two raw taxonomy CSVs: 2,799 nodes, 3,270 unique directed edges, 443 multi-parent nodes, 3 roots, 1,667 leaves, maximum path length 19 edges; all nodes visited in topological sorting. This counts case-sensitive trimmed raw labels, not necessarily model output labels.
- Audit inputs: [TopicTree.csv](https://github.com/hun186/text-category-profiler/blob/6dcc411e670c01b3d0386d58dde9272c54e0e1f4/ClassesTree/data/TopicTree.csv) (blob SHA e49bfacbbd2053d05cd6084dd88f0554778b4555) and [TopicTree_AK4.csv](https://github.com/hun186/text-category-profiler/blob/6dcc411e670c01b3d0386d58dde9272c54e0e1f4/ClassesTree/data/TopicTree_AK4.csv) (blob SHA d452f9f6153d3a0a53dca38b07a9bc0e05a9609b). Both blob SHAs were rechecked at repository commit `6dcc411e670c01b3d0386d58dde9272c54e0e1f4`; this pins the structural audit inputs, not the historical training data or a fully reproduced experiment.
- Developer-reported historical observations: more than four million 256-token segments; approximately 92–97% classification accuracy in most historical settings; approximately 50–80% new-class accuracy for selected fine-grained labels with 50–200 high-quality training segments when class boundaries and semantic interference are controlled. Original metric definitions, test records, class distribution and independence are not yet verified. These numbers are not asserted as Macro-F1 or independently reproduced results.
- Future experiments: document-grouped evaluation, class-wise Precision/Recall/F1, Macro/Micro/weighted F1, recommendation baselines and ablations, and controlled data-quality/sample-count comparisons.

## Intended deposit files

- TCP_Technical_Research_Report_001_v1.3_EN.pdf
- TCP_Technical_Research_Report_001_v1.3_ZH.pdf

Retrieve from the DOI landing page when external access is available. The [integrity record](file-integrity.md) distinguishes two local artifact variants pending verification of the actual deposited files. Report version 1.3 is not a software release number.
