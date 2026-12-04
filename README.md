# Knowledge Graph Framework for Cross-Domain Consistency Checking in Construction Projects

**Reproducibility materials for the manuscript:** *A Knowledge Graph Framework for Consistency Checking across Cost, Scheduling, and Resource Domains in Construction Projects with LLM-Supported Semantic Linking* (submitted to the Journal of Information Technology in Construction, ITcon).


## Overview

This repository documents a resource-centric knowledge graph (KG) framework integrating construction scheduling, cost estimation, geometry, and resource information. It provides the datasets, Python implementation, archived experimental outputs, and expert reference alignment used to investigate semi-automatic task–cost item linking and subsequent cross-domain analysis.

The workflow retrieves structured RDF descriptions using SPARQL, generates sentence embeddings, evaluates candidate pairs using cosine similarity, and submits eligible pairs to a locally executed LLM. Positive decisions are represented as `cr:TaskToCostItemAssignment` instances. These are candidate assignments, not definitive expert-approved cost allocations. Combined with manually established task–geometry assignments, they support the retrieval of geometry–cost candidates. Illustrative quantity and resource analyses are documented separately.

The underlying ontology network is available at [CPM Ontology Network](https://cpm-ont-network.github.io/), including the Cost Item (CI), Construction Resource (CR), and Construction Terminology (CTERM) ontologies. The case study also uses IFC/ifcOWL and the Digital Twin Construction (DTC) ontology. The supplied `MLO.ttl` describes linking metadata.

## Case study and datasets

The case study concerns the structural works of an office building in Milan, Italy. The scheduling and cost descriptions are in Italian. The archived linking evaluation comprises 37 schedule tasks and 11 eligible cost items, corresponding to 407 task–cost item pairs. The building geometry is represented in RDF.

| File | Content |
| --- | --- |
| `data/rdf/building.ttl` | IFC-derived building RDF graph |
| `data/rdf/cost_items.ttl` | Cost item and component descriptions, including 11 explicitly typed cost items |
| `data/rdf/Scheduling_05.ttl` | Schedule including resource assignments; task identifiers match the archived experiment |
| `data/rdf/Scheduling_05_NoResources.ttl` | Alternative schedule without explicit resource assignments; separate task identifiers |
| `assignments/task_geometry_assignments.ttl` | 322 manually established task–geometry assignments, involving 33 distinct task identifiers |
| `examples/casestudy.ttl` | Illustrative RDF graph with explicit task, cost, geometry and resource assignments, including eight cost–geometry assignments |
| `code/data_in/Total_Work_Items_Description.jsonl` | 166-record contextual retrieval corpus supplied with the Python scripts |
| `code/data_in/Specific_Work_Items_Description.jsonl` | 16-record specific work-item dataset |
| `data/corpus_snapshot_178/Total_Work_Items_Description.jsonl` | 178-record corpus supplied in the separate dataset archive |
| `data/corpus_snapshot_178/Specific_Work_Items_Description.jsonl` | 11-record specific work-item dataset from the separate archive |

**Dataset scope and provenance:** the cost dataset contains 11 explicitly typed cost items, while the separate illustrative case-study graph contains four additional cost-item instances. Do not mix the illustrative graph with the linking input without checking identifiers and selection criteria. The archived scripts select tasks without outgoing `dtc:hasSubprocess` statements and cost items without incoming `ci:hasPart` statements. The supplied resource-assigned schedule yields 40 tasks under the explicit leaf-task filter; three lack the label/parent-label information required by the text extraction query. The 37 tasks in the recorded CSVs form the evaluated set. The cost filter selects items that are not parts of another item; it is not a general leaf-cost-item filter.

Two different corpus snapshots were supplied. The scripts resolve `data_in/Total_Work_Items_Description.jsonl` relative to the script directory; the packaged default contains 166 records. The 178-record snapshot is preserved separately. The exact corpus snapshot and record ordering used for each historical run must be confirmed before claiming full reproduction of the retrieved record indices. `Total_Work_Items_Description_clean.jsonl` is byte-identical to the 166-record total corpus.

## Experimental configurations

| Setting | Original configuration | Alternative Italian configuration |
| --- | --- | --- |
| Embedding model | `all-MiniLM-L6-v2` | `nickprock/sentence-bert-base-italian-xxl-uncased` |
| LLM | `qwen3-coder` | `VitoF/llama-3.1-8b-italian` |
| Prompt language | English | Italian |
| Cosine similarity threshold | 0.10 (strictly greater than) | 0.10 (strictly greater than) |
| Retrieved corpus records (top-k) | 3 | 3 |
| LLM deployment | Local, via Ollama | Local, via Ollama |
| Evaluated task–cost pairs | 407 | 407 |

The archived scripts contain the complete prompts and configuration constants. The English experiment also includes an archived note with an earlier prompt formulation; its relationship to the exact historical invocation must be confirmed. Both supplied implementations retrieve contextual corpus passages but **do not insert those passages into the LLM messages**. Consequently, the reported results do not establish an accuracy benefit from RAG-conditioned generation. The alternative experiment changes both models and the prompt language; it is an exploratory configuration comparison, not a controlled ablation of embedding language or LLM choice.

The original parser uses the first response line and retains only exact `DECISION: YES` decisions. The heuristic score is `0.7 × cosine similarity + 0.3 × binary LLM score`. For accepted links this reduces to `0.7 × cosine similarity + 0.3`, preserving the cosine-similarity ranking (apart from rounding). It is not a calibrated probability of correctness.

## Recorded results and expert reference

| Metric | Original | Alternative Italian |
| --- | ---: | ---: |
| Evaluated pairs | 407 | 407 |
| Accepted links | 57 | 55 |
| Explicit NO decisions | 350 | 304 |
| Unrecognized decision outputs | 0 | 48 |
| Tasks with at least one accepted link | 28/37 | 25/37 |
| Precision | 81.1% | 45.3% |
| Recall | 70.5% | 39.3% |
| F1-score | 75.4% | 42.1% |
| Mean average precision (per-task embedding ranking) | 54.3% | 60.9% |
| Recall@3 (per-task mean) | 45.9% | 63.5% |
| Recall@5 (per-task mean) | 48.6% | 78.8% |

The same expert reference alignment is used for both configurations: 61 VALID, 336 INVALID, and 10 UNCERTAIN pairs. Binary metrics exclude the 10 UNCERTAIN pairs and treat unrecognized outputs as no generated link, not as explicit LLM rejections. The recorded Italian run contains 48 unrecognized outputs; the consolidated dataset also includes a retrospective recovery of decisions. Retrieval metrics are calculated from the recorded cosine scores, independently of LLM decisions, after excluding UNCERTAIN pairs. The alternative embedding model improves several ranking metrics, while its complete configuration achieves lower final linking performance in this case study.

Each experiment directory contains:

- `all_task_cost_candidates.csv`: all evaluated pairs, source descriptions, cosine similarity, parsed LLM decision, heuristic score, explanation excerpt, and retrieval indices;
- `best_task_cost_matches.csv`: highest-ranked LLM-accepted candidate for each covered task;
- `generated_assignments_time_cost.ttl`: all LLM-accepted task–cost links, serialized as RDF/Turtle.

CSV files use semicolon delimiters and UTF-8 encoding. The field `status=validated` in the historical outputs means LLM-accepted, not expert-validated. The `evidence_id` field records retrieved corpus indices, not evidence supplied to the LLM. Explanations in the CSV are truncated to 500 characters by the scripts; complete raw LLM outputs are not included in the supplied materials.

The expert workbook preserves the independent assessment labels. The consolidated CSV aligns the two runs with the same reference using task and cost-item URIs.


## Limitations and release information

The experiment evaluates a small structural case study and a single expert reference alignment. Positive LLM decisions require project-specific verification; ranking scores do not establish correctness. The comparison is not a complete benchmark or ablation study. The scripts preserve the supplied historical logic, including the first-line parser, and do not claim deterministic replay of model responses.

Before the public release, provide exact historical environment and model identifiers, confirm the corpus version, add the final resource-analysis SPARQL queries and a tested import manifest, and obtain approval for redistribution of all case-study and price-list data. Retain the original RDF identifiers where possible; review project/container URIs, identifiers and workbook content for confidentiality before uploading. If anonymization is required, apply a consistent mapping across RDF, CSV and reference files and rerun the validation checks.

## Citation and licensing

Please cite the associated ITcon manuscript when using these materials. Add the published bibliographic reference, DOI and a `CITATION.cff` file once the publication metadata are confirmed. The ontology network has its own licensing and attribution terms; these must be preserved. Confirm separate terms for the software, project data, price-list extracts, expert annotations, and any third-party resources before assigning repository licenses. No blanket license is asserted in this draft.
