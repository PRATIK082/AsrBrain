# Evaluation report — phase1-retrieval-all

- generated: `2026-12-08T23:21:45`
- mode: `retrieval` · split: `all` · n = 355
- llm: `none (retrieval only)`
- golden set sha256: `8307bb9452f579e27ad44ff4406a772232ef6342f8a6896a28248b4ba2731edb`

> **Split drift detected**

> - golden set changed since the split was frozen (1fb28fc265ef -> 8307bb9452f5); re-freeze deliberately with src.evaluation.splits

## Headline

| Metric | Value | n | 95% CI |
|---|---|---|---|
| context_recall | 0.1312 | 355 | [0.1011, 0.1613] |
| context_precision | 0.0213 | 355 | [0.0163, 0.0263] |
| requirement_recall | 0.9737 | 152 | [0.9482, 0.9992] |
| hit_rate | 0.2829 | 258 | [0.2315, 0.3408] |

| Operational | Value |
|---|---|
| latency p50 | 0.059 s |
| latency p95 | 0.075 s |
| abstention rate | None |
| hallucinated identifiers (total) | 0 |
| mean hallucinated-id rate | None |

## Per category

| Category | n | context_recall | citation_precision | faithfulness | abstention_acc | failures |
|---|---|---|---|---|---|---|
| adversarial | 10 | 0.0 | None | None | None | — |
| api_lookup | 30 | 0.3667 | None | None | None | gold_evidence_not_retrieved=19 |
| code_explanation | 11 | 0.0 | None | None | None | — |
| configuration | 27 | 0.2963 | None | None | None | gold_evidence_not_retrieved=18 |
| definition | 22 | 0.1364 | None | None | None | gold_evidence_not_retrieved=19 |
| diagram_lookup | 16 | 0.3229 | None | None | None | gold_evidence_not_retrieved=6, no_evidence_retrieved=1 |
| impact_analysis | 8 | 0.0 | None | None | None | — |
| multi_hop | 96 | 0.0573 | None | None | None | gold_evidence_not_retrieved=86 |
| release_comparison | 10 | 0.0 | None | None | None | — |
| requirement_lookup | 40 | 0.3104 | None | None | None | gold_evidence_not_retrieved=12 |
| runtime_behaviour | 16 | 0.0 | None | None | None | gold_evidence_not_retrieved=16 |
| table_lookup | 11 | 0.1364 | None | None | None | gold_evidence_not_retrieved=8 |
| test_analysis | 8 | 0.0 | None | None | None | — |
| traceability | 8 | 0.0 | None | None | None | — |
| unanswerable | 42 | 0.0 | None | None | None | — |

## 20 worst failures

| query_id | category | failure | ctx_recall | faith | halluc | latency | question |
|---|---|---|---|---|---|---|---|
| q-G-0722 | diagram_lookup | no_evidence_retrieved | 0.0 | None | None | 0.021s | What does Figure 4.2 'Tag Layout' on page 31 of pdf\AUTOSAR_FO_PRS_SOM |
| q-A-0054 | api_lookup | gold_evidence_not_retrieved | 0.0 | None | None | 0.097s | Describe the element ECUC_PduR_00292 as the specification defines it. |
| q-M-1069 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.078s | In section 'Transporting large SOME/IP messages of UDP (SOME/IP-TP)' o |
| q-M-1062 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.077s | In section 'Specification of SOME/IP Protocol' of pdf\AUTOSAR_FO_PRS_S |
| q-M-1143 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.077s | In section 'ConsumedServiceInstance' of pdf\uploads\AUTOSAR_TPS_System |
| q-D-0099 | definition | gold_evidence_not_retrieved | 0.0 | None | None | 0.074s | What is specified under 'Partial Networking and managed Ethernet switc |
| q-M-1138 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.074s | In section 'ref Reference to the CommunicationController in the System |
| q-A-0047 | api_lookup | gold_evidence_not_retrieved | 0.0 | None | None | 0.073s | What is the role of ECUC_EthIf_00015 in the architecture? |
| q-M-1120 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.073s | In section 'SW Component to ECU Mapping' of pdf\uploads\AUTOSAR_TPS_Sy |
| q-M-1134 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.073s | In section 'Service control due to availability of related service ins |
| q-M-1126 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.072s | In section 'Naming Issues' of pdf\uploads\AUTOSAR_TPS_SystemTemplate.p |
| q-M-1131 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.072s | In section 'Managed Channels' of pdf\uploads\AUTOSAR_TPS_SystemTemplat |
| q-C-0071 | configuration | gold_evidence_not_retrieved | 0.0 | None | None | 0.07s | Which configuration parameter is named CanIfDispatchCfg, and what does |
| q-M-1119 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.07s | In section 'Data Id high nibble offset' of pdf\uploads\AUTOSAR_TPS_Sys |
| q-M-1125 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.07s | In section 'T T - U - - - T' of pdf\uploads\AUTOSAR_TPS_SystemTemplate |
| q-R-0010 | requirement_lookup | gold_evidence_not_retrieved | 0.0 | None | None | 0.07s | State the requirement RS_SYST_ and the condition it places on the impl |
| q-A-0061 | api_lookup | gold_evidence_not_retrieved | 0.0 | None | None | 0.069s | Describe the element ANDARD_CAN as the specification defines it. |
| q-A-0063 | api_lookup | gold_evidence_not_retrieved | 0.0 | None | None | 0.069s | Which interface or element is named COMM_UserHandleT, and what does it |
| q-M-1129 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.069s | In section 'Naming Issues' of pdf\uploads\AUTOSAR_TPS_SystemTemplate.p |
| q-M-1144 | multi_hop | gold_evidence_not_retrieved | 0.0 | None | None | 0.069s | In section 'Security' of pdf\uploads\AUTOSAR_TPS_SystemTemplate.pdf, w |

## Metric methods

- **faithfulness** — proxy: claim-level support via identifier containment + lexical overlap; no entailment model is used in Phase 1
- **answer_relevance** — proxy: content-word overlap between question and answer
- **answer_correctness** — ROUGE-1 F1 against the verbatim gold answer span
- **citation_precision** — proxy: a citation supports a claim when the claim's identifiers appear verbatim in the cited chunk, else when the chunk contains the claim's distinctive content words
- **abstention_accuracy** — exact: correct iff answerable->answered and unanswerable->abstained
- **hallucinated_id_rate** — exact: identifiers in the answer that appear in no retrieved chunk
- **cost_usd** — estimate: characters/4 tokens x configured price; local Ollama is free

## Accuracy targets

| Target | Required | Measured | Status |
|---|---|---|---|
| citation precision | 0.98 | None | not measured |
| faithfulness | 0.97 | None | not measured |
| answer correctness | 0.95 | None | not measured |
| abstention accuracy | 0.95 | None | not measured |
| hallucinated id rate (max) | 0.005 | None | not measured |
| latency p95 (s, max) | 8.0 | 0.075 | MET |

---

*Generated by `src.evaluation.runner`. Every number states the n behind it; proxy metrics are named in the methods section above.*
