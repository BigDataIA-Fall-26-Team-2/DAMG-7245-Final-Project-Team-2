# Sai Lokesh — proposal walkthrough and remaining tasks

The detailed [Codelab contribution](sai_codelab.md) is ready for Shravya to assemble. Its budget section flags the provider/model pricing confirmation needed before combined totals are approved.

## Ready for team review

Open `mockup/proposal-demo.html` in a browser. It is a self-contained offline page built from the saved notebook export; GitHub's file view will show its source rather than run it. Download/open locally for recording. Regenerate with:

```sh
python scripts/build_proposal_demo.py
```

The earlier `mockup/read-the-loans.html` remains a synthetic design concept. The real-output preview is a static proposal artifact; the final React/FastAPI application is still planned.

Sign in with `Analyst` / `analyst`. Use Dashboard → View checks to enter a case, or select Verification, Assistant and Reviews in the sidebar. This is a static demo login, not secure authentication. Restart the localhost launcher after updates.

## Suggested two-minute video/Codelab segment

1. **Purpose (20 seconds):** An analyst compares loan-level totals with the lender's report before using a metric. Our application makes the stored check, reason and source filing visible together.
2. **Santander (25 seconds):** Select Santander. Six checks reconcile in the saved run. The 61–120 day delinquent balance rate uses three reconciled inputs. This is a historical snapshot, not a live investment recommendation.
3. **CarMax (25 seconds):** Select CarMax. Ending balance, beginning balance and charge-offs are held. Inspect ending balance: the difference is $16,705.21. The rate is withheld because ending balance is required. A mismatch does not establish fraud.
4. **Ally (15 seconds):** Select Ally. A reporting-period mismatch holds the whole case; six metric checks were not evaluated.
5. **Assistant/review (20 seconds):** Show the scripted explanation and a session note. Live AI is disabled pending grounding and limit tests. Notes never change validation and need export before reload.
6. **Architecture and budget (15 seconds):** Point to README §10 and `docs/deployment_decision.md`. The course plan is one shared AWS deployment, Docker Hub, bounded batch work and limited AI usage. The documented 14-day AWS-only estimates are $20.28 for option A and $51.54 for conditional Airflow option B. Confirm the actual AI model/rates before adding its allowance; these are usage assumptions, not per-user subscriptions or guaranteed bills. Airflow selection awaits the DAG review and capacity tests.

## Remaining proposal tasks, in order

1. Team reviews the real-output preview and limitations; Guna confirms its saved case interpretations. Review findings are in `docs/notebook_review_2026_12_04.md`.
2. Send this segment to Shravya for the Codelab and record your segment. Shravya owns assembly; no assembled video is claimed here.
3. Confirm the architecture choice and cost assumptions with the team. Do not present optional Airflow or enterprise services as deployed.
4. Add the actual Codelab and video links to README once available. Verify grader access and video duration ≤10 minutes.
5. Complete the submission audit and submit the repository URL before December 4, 4 p.m. ET (target 3 p.m.).

## Final-project ownership remains separate

Sai owns React/FastAPI integration, AWS provisioning/access, Docker and Docker Hub, GitHub Actions, deployment/rollback, monitoring, cost evidence and teardown. Guna owns the complete notebook and pipeline code. Dhruvi owns validation/analytics rules. Shravya owns agent/retrieval and Codelab assembly. DVC, extra scale and continuity extensions remain conditional; the working core comes first.
