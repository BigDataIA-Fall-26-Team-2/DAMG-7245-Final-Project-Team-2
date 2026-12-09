# AI ground rules for Read the Loans

These rules apply to any AI tool used on this project.

1. Follow the course policy and the scope approved by the team. The person using AI owns the final work, checks the result, and can explain the decisions in their own words.
2. Check the current Git branch and diff before editing. Preserve teammates’ work. Draft README sections locally and commit or push only changes the team has approved for publication.
3. Verify claims against primary sources, repository files or reproducible tests. For financial figures, record the trust, reporting period, measure, calculation and filing reference. Label assumptions, estimates and unverified results.
4. Keep credentials, private data and sensitive prompts out of AI requests and repository logs. Record a short task summary instead of copying full conversations.
5. Review and test AI-assisted code before sharing it. Keep the app’s generated SQL within approved read-only views and configured limits. A human reviewer approves memo claims.
6. Log material AI assistance in your personal file under [ai-logs](ai-logs/README.md). Record what you verified and mark unavailable token counts or costs as unknown.

## Planning and implementation

7. Before editing, scrutinize every proposed change for necessity, correctness, scope, compatibility, and impact on existing behavior. Explain the implementation and validation plan; update it when findings change the approach. Resolve unclear requirements before making dependent changes.
8. Follow the established file and module structure. Keep responsibilities clear, place files in the appropriate directories, and avoid unrelated restructuring. Reuse existing helpers where appropriate; do not introduce redundant functions, duplicate logic, unused code, or unnecessary abstractions. Apply the same discipline to database schemas: add a field only when a current requirement, query, relationship, integrity constraint, or audit need justifies it. Avoid speculative, unused, or duplicate fields and stored derived values unless a documented performance or historical-snapshot requirement warrants them. Review schema changes for migration impact and compatibility.
9. Keep `feature/proposal` frozen. Perform ongoing development on the appropriate active branch; do not modify or bypass the proposal freeze.

## Mandatory testing and reporting

10. Validation is mandatory for every change. Select checks according to the actual risk and behavior changed. For code, run relevant existing tests and add meaningful coverage for new behavior, regressions, and failure cases. For documentation or configuration, run appropriate content, consistency, syntax, or configuration checks; explain when application tests are not applicable.
11. Plan testing alongside implementation. Use the existing test suite and conventions where available. Add a test file or suite when durable regression coverage requires it; do not create redundant test files or tests that merely repeat implementation details. Build custom testing logic when standard tests cannot adequately verify the behavior, and document its purpose, inputs, and expected results. Keep reusable checks in the appropriate test location and disposable checks out of the repository. Keep CI minimal and incremental: reuse the same local validation commands, add checks only for an established need, avoid duplicate jobs, and run expensive or external-service checks only when relevant. Explain the purpose, trigger, and expected cost of each proposed CI addition.
12. Before finalizing, report every test and validation check performed, the command or method used, and its result (passed, failed, or blocked). Identify checks not run and why, unresolved failures, and coverage limitations. Never claim an unrun test passed. Fix failures caused by the changes and rerun affected checks; disclose unrelated failures. Do not describe work as fully validated when required checks remain blocked.

## Mandatory review before committing

13. After implementation and testing, perform a thorough code review of the complete proposed diff before every commit. Review correctness, edge cases, error handling, security, data integrity, compatibility, file organization, redundant functions, test quality, and scope. For non-code changes, review accuracy, consistency, and instruction clarity. Check for secrets, generated artifacts, and unintended changes. Self-review is mandatory and does not replace any required human review.
14. Resolve review findings before committing. If fixes change the diff, rerun affected validation and review the final diff again. Report review findings, resolutions, remaining risks, and whether the review found no issues. Commit or push only within the user's authorized scope and the team's publication rules.
15. Suggest further improvements when useful, with their rationale and priority. Keep optional or unrelated improvements separate from the requested work rather than silently expanding scope.

## Project tracking and ownership

16. Before starting work, search existing repository issues and the [Final_Project_Team2 tracker](https://github.com/orgs/BigDataIA-Fall-26-Team-2/projects/5) for a matching task. Reuse the appropriate issue rather than creating duplicates. If the work is not tracked, create a repository issue, add it to the project, and assign it to the teammate doing the work. When acting for the current user, verify their GitHub identity and self-assign to that account; do not assume a previous user's identity or reassign another teammate's issue.
17. Give each issue a clear description of the problem, scope, intended outcome, and acceptance criteria. For work already performed, record what changed, why, validation results, relevant commits or PRs, and remaining work. Keep the tracker status accurate: work awaiting teammate review belongs in Code Review, not Done. Link the issue from the PR and record blockers if tracker access or assignment is unavailable; never claim an issue was created or updated without verification.
