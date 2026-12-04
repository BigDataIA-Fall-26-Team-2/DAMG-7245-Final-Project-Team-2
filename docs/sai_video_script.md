# Sai Lokesh — two-minute video script

Target: approximately two minutes at a natural presentation pace. Rehearse once; clicks take time. Start signed in with `Analyst` / `analyst`.

## 0:00–0:15 — Dashboard

**Show:** Start already signed in. Keep the three trust rows visible.

> My part is the analyst application and deployment plan. This demo uses real saved notebook results. The dashboard shows three historical trust cases and separates reconciled metrics, held metrics, and a whole-month hold.

## 0:15–0:35 — Santander → View checks

**Show:** Show the 3.46% rate, then ending balance.

> For Santander, all six stored checks reconcile. The application shows a 3.46 percent delinquent balance rate because its three required inputs passed. This measures balances between 61 and 120 days late; it is not a prediction.

## 0:35–0:55 — Verification → CarMax

**Show:** Switch the selected case. Point to $16,705.21 and Withheld.

> For CarMax, the ending balance differs by sixteen thousand, seven hundred five dollars and twenty-one cents. The rate is withheld because it depends on that balance. The evidence panel links to the original SEC filings. A mismatch does not establish fraud.

## 0:55–1:10 — Verification → Ally; then Assistant

**Show:** Show the whole-month hold, then click Explain the status.

> Ally demonstrates a reporting-period mismatch, so its metrics are not evaluated. The assistant explains saved results through scripted responses. Live AI remains disabled while grounding safeguards are improved.

## 1:10–1:20 — Reviews

**Show:** Save a prepared short note; do not type a long paragraph.

> Analysts can record and export review notes. A note never overrides a held result. In this static demo, notes clear when the page reloads.

## 1:20–1:50 — This preparation page → AWS architecture

**Show:** Use the compact planned architecture diagram below.

> For the final application, we plan React and FastAPI in Docker on AWS EC2, with S3 storage and Athena queries. Docker Hub stores images, and GitHub Actions handles deployment. CloudWatch provides monitoring. Airflow is conditional on testing the actual DAG; a simpler scheduled runner is the fallback. This architecture is planned, not deployed by today’s demo.

## 1:50–2:00 — Architecture footer / budget note

**Show:** Point to Shared deployment and Planned labels.

> Our budget covers shared infrastructure and usage, not a charge per user. We will measure actual resource use and confirm model pricing before finalizing the AI allowance.

Do not describe the demo as deployed, the assistant as live, or notebook blockers as resolved. If running long, omit the sentence about Docker Hub/GitHub Actions rather than rushing the numerical example.
