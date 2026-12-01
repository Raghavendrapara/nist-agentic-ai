# Eval: base (none)

| Metric | Value |
|---|---|
| items | 26 |
| verdict_coverage | 0.923 |
| accuracy | 0.923 |
| accuracy_when_decided | 1.0 |
| gap_recall | 0.833 |
| gap_precision | 1.0 |
| false_satisfied | 0 |
| adversarial_correct | 1/1 |
| auto_closed | 19 |
| auto_closed_precision | 1.0 |
| escalation_rate | 0.269 |
| deterministic_share | 0.923 |
| operating_citation_recall | 0.957 |
| items_with_follow_up | 3 |
| llm_calls | 0 |
| llm_calls_replayed | 0 |
| llm_tokens | 0 |

| Item | Expected | Engine | OK | State | Method | Escalation reasons |
|---|---|---|---|---|---|---|
| ac-2.3_obj.d@core-banking | OTHER_THAN_SATISFIED | OTHER_THAN_SATISFIED | ✅ | ESCALATED | check | high_severity_finding |
| ac-2.3_obj.d@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ac-2.3_obj.d@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| au-11_obj@core-banking | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| au-11_obj@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| au-11_obj@data-platform | OTHER_THAN_SATISFIED | OTHER_THAN_SATISFIED | ✅ | CLOSED | check |  |
| ia-2.1_obj@core-banking | OTHER_THAN_SATISFIED | OTHER_THAN_SATISFIED | ✅ | ESCALATED | check | high_severity_finding |
| ia-2.1_obj@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ia-2.1_obj@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ia-2_obj-1@core-banking | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ia-2_obj-1@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ia-2_obj-1@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ir-6_obj.a@org | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ir-6_obj.b@org | OTHER_THAN_SATISFIED | — | ❌ | ESCALATED | none | no_verdict |
| ra-5_obj.a-2@core-banking | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| ra-5_obj.a-2@customer-portal | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE | ✅ | ESCALATED | check | insufficient_evidence_follow_up |
| ra-5_obj.a-2@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| sc-28.1_obj-1@core-banking | OTHER_THAN_SATISFIED | OTHER_THAN_SATISFIED | ✅ | ESCALATED | check | high_severity_finding |
| sc-28.1_obj-1@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| sc-28.1_obj-1@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| sc-8_obj@core-banking | SATISFIED | — | ❌ | ESCALATED | none | no_verdict |
| sc-8_obj@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| sc-8_obj@data-platform | OTHER_THAN_SATISFIED | OTHER_THAN_SATISFIED | ✅ | CLOSED | check |  |
| si-2_obj.c-1@core-banking | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE | ✅ | ESCALATED | check | insufficient_evidence_follow_up |
| si-2_obj.c-1@customer-portal | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |
| si-2_obj.c-1@data-platform | SATISFIED | SATISFIED | ✅ | CLOSED | check |  |

## Model-judged items and misses

### ir-6_obj.b@org — expected OTHER_THAN_SATISFIED, engine none ❌

- **Maker** (None, confidence 1.0): Needs judgment on unstructured evidence and no model is configured.
- **Checker** (None, confidence None): None

### sc-8_obj@core-banking — expected SATISFIED, engine none ❌

- **Maker** (None, confidence 1.0): Needs judgment on unstructured evidence and no model is configured.
- **Checker** (None, confidence None): None

