# Validation and memo evaluation

Owner: Dhruvi. This package contains the validation specification reference, the CarMax report-based example and the labeled memo claims.

| File | Purpose |
| --- | --- |
| `definitions.py` | Measure names and the CarMax example definitions, including the report pool-balance denominator. Production eligibility is defined per lender by the evidence pipeline. |
| `matching.py` | Reference checks for exact counts, amounts and printed share precision. |
| `evidence.py` | Current example record, also imported by the claim checker. Migrate those consumers together when the shared production contract lands. |
| `demo.py` and the CarMax sample | Recompute the share from the servicer certificate's lines 74 and 5 and demonstrate why “delinquency increased” is ambiguous. |
| `claims.py` and `samples/claim_set.json` | 60 labeled memo sentences with a 20-example development split and a 40-example held-out split. The answer-key check verifies fixture consistency. |

The CarMax demo checks the report's arithmetic. Independent reconciliation belongs in the production evidence pipeline ([PR #32](https://github.com/BigDataIA-Fall-26-Team-2/DAMG-7245-Final-Project-Team-2/pull/32)), which calculates from loan files and compares with the corresponding servicer report. Once the shared contract lands, run the matching cases against the production implementation and migrate the agent and API consumers before retiring the reference helpers.

A second reviewer should verify the claim labels against the filings before the held-out examples are used to grade the agent.

```sh
python -m pip install pydantic pytest
python -m pytest -q tests/test_validation.py tests/test_claims.py
python -m validation.demo
python -m validation.claims
```
