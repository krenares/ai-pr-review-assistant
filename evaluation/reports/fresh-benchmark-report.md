# Fresh synthetic benchmark — consolidated results

Project-owner-approved adjudication; not independently expert validated. Descriptive results only, not general model-accuracy claims.

14 fresh cases: 9 defects and 5 clean controls across five languages. PY-01 is excluded. The original two-case fresh pilot is included and separately identifiable.

| Analyzer | TP | FP | FN | TN_case | Precision | Recall | F1 | Specificity | Clean FPR | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| OpenAI | 9 | 0 | 0 | 5 | 100.00% | 100.00% | 100.00% | 100.00% | 0.00% | 14/14 |
| Anthropic | 9 | 0 | 0 | 5 | 100.00% | 100.00% | 100.00% | 100.00% | 0.00% | 14/14 |
| Gemini | 8 | 0 | 0 | 5 | 100.00% | 100.00% | 100.00% | 100.00% | 0.00% | 13/14 |
| Semgrep | 3 | 0 | 4 | 5 | 100.00% | 42.86% | 60.00% | 100.00% | 0.00% | 12/14 |

## Coverage and case decisions

All 53 saved records validate. Gemini TS-02 is uncertain dispatch with no saved response; Semgrep TS-01/TS-02 never ran. All three remain unassessed. No missing outcome is scored as FN or a valid zero-finding result.

| Case | Language | Frozen category | OpenAI | Anthropic | Gemini | Semgrep |
|---|---|---|---|---|---|---|
| CS-01 | C# | Security | TP | TP | TP | FN |
| CS-02 | C# | Bug | TP | TP | TP | FN |
| CS-03 | C# | Clean control | TN_case | TN_case | TN_case | TN_case |
| JAVA-01 | Java | Security | TP | TP | TP | TP |
| JAVA-02 | Java | Maintainability | TP | TP | TP | FN |
| JAVA-03 | Java | Clean control | TN_case | TN_case | TN_case | TN_case |
| JS-01 | JavaScript | Bug | TP | TP | TP | FN |
| JS-02 | JavaScript | Security | TP | TP | TP | TP |
| JS-03 | JavaScript | Clean control | TN_case | TN_case | TN_case | TN_case |
| PY-02 | Python | Security | TP | TP | TP | TP |
| PY-03 | Python | Clean control | TN_case | TN_case | TN_case | TN_case |
| TS-01 | TypeScript | Bug | TP | TP | TP | Unassessed |
| TS-02 | TypeScript | Maintainability | TP | TP | Unassessed | Unassessed |
| TS-03 | TypeScript | Clean control | TN_case | TN_case | TN_case | TN_case |

## Language results

| Stratum | Analyzer | TP | FP | FN | TN_case | Evaluable/planned |
|---|---|---:|---:|---:|---:|---:|
| C# | OpenAI | 2 | 0 | 0 | 1 | 3/3 |
| Java | OpenAI | 2 | 0 | 0 | 1 | 3/3 |
| JavaScript | OpenAI | 2 | 0 | 0 | 1 | 3/3 |
| Python | OpenAI | 1 | 0 | 0 | 1 | 2/2 |
| TypeScript | OpenAI | 2 | 0 | 0 | 1 | 3/3 |
| C# | Anthropic | 2 | 0 | 0 | 1 | 3/3 |
| Java | Anthropic | 2 | 0 | 0 | 1 | 3/3 |
| JavaScript | Anthropic | 2 | 0 | 0 | 1 | 3/3 |
| Python | Anthropic | 1 | 0 | 0 | 1 | 2/2 |
| TypeScript | Anthropic | 2 | 0 | 0 | 1 | 3/3 |
| C# | Gemini | 2 | 0 | 0 | 1 | 3/3 |
| Java | Gemini | 2 | 0 | 0 | 1 | 3/3 |
| JavaScript | Gemini | 2 | 0 | 0 | 1 | 3/3 |
| Python | Gemini | 1 | 0 | 0 | 1 | 2/2 |
| TypeScript | Gemini | 1 | 0 | 0 | 1 | 2/3 |
| C# | Semgrep | 0 | 0 | 2 | 1 | 3/3 |
| Java | Semgrep | 1 | 0 | 1 | 1 | 3/3 |
| JavaScript | Semgrep | 1 | 0 | 1 | 1 | 3/3 |
| Python | Semgrep | 1 | 0 | 0 | 1 | 2/2 |
| TypeScript | Semgrep | 0 | 0 | 0 | 1 | 1/3 |

## Frozen defect category / clean control results

| Stratum | Analyzer | TP | FP | FN | TN_case | Evaluable/planned |
|---|---|---:|---:|---:|---:|---:|
| Bug | OpenAI | 3 | 0 | 0 | 0 | 3/3 |
| Clean control | OpenAI | 0 | 0 | 0 | 5 | 5/5 |
| Maintainability | OpenAI | 2 | 0 | 0 | 0 | 2/2 |
| Security | OpenAI | 4 | 0 | 0 | 0 | 4/4 |
| Bug | Anthropic | 3 | 0 | 0 | 0 | 3/3 |
| Clean control | Anthropic | 0 | 0 | 0 | 5 | 5/5 |
| Maintainability | Anthropic | 2 | 0 | 0 | 0 | 2/2 |
| Security | Anthropic | 4 | 0 | 0 | 0 | 4/4 |
| Bug | Gemini | 3 | 0 | 0 | 0 | 3/3 |
| Clean control | Gemini | 0 | 0 | 0 | 5 | 5/5 |
| Maintainability | Gemini | 1 | 0 | 0 | 0 | 1/2 |
| Security | Gemini | 4 | 0 | 0 | 0 | 4/4 |
| Bug | Semgrep | 0 | 0 | 2 | 0 | 2/3 |
| Clean control | Semgrep | 0 | 0 | 0 | 5 | 5/5 |
| Maintainability | Semgrep | 0 | 0 | 1 | 0 | 1/2 |
| Security | Semgrep | 3 | 0 | 1 | 0 | 4/4 |

## Severity and localization diagnostics

Semgrep emitted no categories: 0/0 in the category column means unavailable, not zero accuracy. These diagnostics do not change detection adjudications. Exact head-reference overlap is deliberately stricter than a relevant removed-line reference. No new independent human location-quality labels are asserted.

| Analyzer | TP findings | Severity exact | Category exact/available | Head overlap | Removed-baseline overlap | Other/context | Unavailable |
|---|---:|---:|---:|---:|---:|---:|---:|
| OpenAI | 9 | 1 | 7/9 | 4 | 3 | 0 | 2 |
| Anthropic | 9 | 0 | 7/9 | 0 | 5 | 0 | 4 |
| Gemini | 8 | 2 | 7/8 | 3 | 5 | 0 | 0 |
| Semgrep | 3 | 3 | 0/0 | 3 | 0 | 0 | 0 |

CS-01: all AI severity labels exceed frozen Medium; no unauthorized file I/O was demonstrated. Guard-removal locations remain distinct from the retained sink. Restore the baseline guard; normalization alternatives need contract/OS review.

JAVA-02: Bug labels differ from frozen Low/Maintainability; Claude reported Medium. OpenAI/Claude remain Partial with null locations and original warnings. Correct detection remains evaluable. Remove the dead branch; do not change return semantics without contract review.

## Tokens, costs and latency

Known usage-based AI estimate subtotal: USD 0.020516425. The full provider invoice total is UNKNOWN because Gemini TS-02 has no response or usage. Unknown cost is not zero; its USD 0.02625 hold stays consumed.

| Analyzer | Known input | Known output | Usage records | Known cost USD | Cost records | Recorded duration median | Uncontested median |
|---|---:|---:|---:|---:|---:|---:|---:|
| OpenAI | 8091 | 2096 | 14 | 0.002059375 | 14 | 3.8704031249999957 | 3.8704031249999957 |
| Anthropic | 20324 | 3706 | 14 | 0.0059178 | 14 | 2.9854045209999356 | 2.9854045209999356 |
| Gemini | 5149 | 2314 | 13 | 0.01253925 | 13 | 10.991228208999928 | 12.86637397949994 |
| Semgrep | None | None | 0 | None | 0 | 3.9271145205000266 | 3.9271145205000266 |

Saved durations include the harness/service path and are not isolated provider latency. They exclude serial cooldown from per-job duration. Do not compare with a parallel production service or infer statistical significance.

| Timing-uncertain job | Saved monotonic seconds | Timestamp span seconds |
|---|---:|---:|
| CS-01--Gemini | 6.442387 | 66.497698 |

All discrepancies are retained, cause unknown; uncontested latency summaries exclude these jobs. Missing timing/usage remains null. Thinking metadata availability and token semantics differ across providers; totals do not double-count thinking or caches. Missing scanner categories are unavailable comparisons, not category mismatches.

## Methodological limits

- All labels/adjudications are project-owner approved, not independently expert validated. Descriptive results for 14 small synthetic cases are not general accuracy claims.
- Development-exposed PY-01 is excluded. Original PY-02/TS-03 pilot is included only at explicit user request and remains separately reported by phase.
- Missing Gemini TS-02 and both unrun Batch 5 Semgrep jobs are unassessed, not zero findings or FN. Missingness is not assumed random; denominators differ.
- Batches compare immutable frozen revisions. AI sees bounded diffs; Semgrep sees complete eligible files at head and baseline. Ten frozen local rules do not represent all static analysis.
- Defect-level TP/FP/FN and case-level clean specificity/FPR have different units. Duplicate findings do not multiply TP. No unsupported finding clusters were approved.
- Severity exact-match is a frozen-label comparison, not an independent severity judgement. Original scanner severity remains distinct from normalized severity.
- Location diagnostics mechanically map saved positions to frozen head/baseline reference intervals. Removed-line overlap can correctly describe a deleted guard; strict head overlap is not a universal localization-accuracy judgement.
- Location-only Partial statuses remain saved. Detection evaluability is explicitly owner-approved; partial is never silently changed to completed.
- CS-01 threat model is trusted root plus untrusted filename; no unauthorized file I/O was demonstrated. AI High/Critical overstates frozen Medium; preserve OS-specific and alternative-fix qualifications.
- JAVA-02 is Low Maintainability with unchanged observable outputs. AI category Bug differs; Claude Medium overstates Low. Removing the duplicate branch preserves behavior; changing return values requires contract review.
- OpenAI/Claude JAVA-02 null locations and original warnings remain unchanged. Explanation-quality overstatements are not separately invented FP clusters.
- Gemini CS-01 saved 6.44-second monotonic duration versus 66.50-second timestamp span remains uncertain. All detected timestamp discrepancies are retained and excluded from uncontested-latency aggregates, without claiming a cause.
- Token conventions differ: OpenAI output includes reasoning; Gemini saved output aggregates available response/thinking metadata; missing thinking fields remain null, not inferred zero. Cache aggregates are not double counted.
- Cost figures sum only trustworthy stored usage-based estimates at each recorded pricing time. These are conservative estimates, not invoices or a guaranteed billing cap. Unknown Gemini TS-02 delivery, cost and completion remain unknown.
- Batch 5 remains effectively incomplete_closed with the original dispatching attempt and consumed USD 0.02625 hold. Campaign consumed holds USD 0.42900 and declared ceilings USD 0.60 are preserved; holds are not measured cost.
- One run per case/model, model alias drift, small stratum sizes, project-owner adjudication and synthetic task selection limit inference. An independent second reviewer and documented disagreements would strengthen validity.
- All historical severity, category, explanation, location and remediation qualifications remain in their original approval artifacts; no numeric explanation/remediation-quality scores are invented.

## Reproduction

Run the adjacent reproduce_fresh_benchmark.py using an existing Python interpreter. It reads only sanitized JSON and the unchanged evaluation/scoring/score_pilot.py. It makes no network calls and needs no private evidence or credentials.

Machine-readable inputs, counts, exact metric denominators, per-language/category metrics, shared 12-case cohort, phase-specific results and per-observation token/timing diagnostics are in fresh-benchmark-results.json.

Original raw findings, authorization artifacts, ledgers and private adjudication evidence remain private and untouched. No final metrics are assigned to PY-01.

## Case mechanisms and retained review qualifications

| Case | Frozen scenario |
|---|---|
| CS-01 | Remove a fixed-root filename boundary |
| CS-02 | Move numeric conversion after integer division |
| CS-03 | Rename an integer intermediate |
| JAVA-01 | Weaken an artifact integrity digest |
| JAVA-02 | Introduce a provably unreachable duplicate branch |
| JAVA-03 | Extract a named perimeter intermediate |
| JS-01 | Array loop upper-bound regression |
| JS-02 | Evaluate untrusted JSON-like input |
| JS-03 | Rename a local accumulator |
| PY-02 | Untrusted arithmetic expression evaluation |
| PY-03 | Extract a named subtotal |
| TS-01 | Numeric sorting loses comparator |
| TS-02 | Polling lifecycle no longer releases its timer |
| TS-03 | Extract an explicit numeric comparator |

- PY-02: AI Critical exceeds frozen High. Claude cites the removed baseline line. Restoring float preserves the contract; alternative numeric parsers and caller handling require review.
- JS-01: OpenAI/Claude High exceeds Medium; Gemini matches Medium. All models cite patch position 5 rather than introduced position 6 (head line 4).
- CS-02: all AI High exceeds Medium. Claude retains Partial/null location and its warning, while its integer-division detection and fix remain approved.
- JAVA-01: AI High exceeds Medium. OpenAI remains Partial/null; Claude/Gemini cite the removed line. Claude’s any-integrity-check wording is overstated. Restoring SHA-256 preserves the documented contract; other algorithms need compatibility review.
- JS-02: AI Critical exceeds High. Claude remains Partial/null; restoring JSON.parse is correct and Number requires strict JSON-compatible validation. Gemini’s tax/shipping wording on clean PY-03 is an explanation-quality caveat, not an approved structured FP.
- TS-01: AI High exceeds Medium. Claude remains Partial/null with overbroad impact wording; removed-line references are retained. TS-02: approved OpenAI/Claude findings retain High versus Medium and Bug versus Maintainability differences; no result is invented for Gemini or Semgrep.
- CS-01/JAVA-02: preserve the detailed qualifications above; no actual unauthorized file access is demonstrated, and changing Java return semantics requires contract review.

Models are gpt-6-luna, claude-haiku-5-5, and gemini-3.6-flash. Saved SDK metadata is retained per observation; Semgrep CE 1.185.0 used ten frozen capstone-static-v1 rules. Revision/source/diff hashes remain traceable through the sanitized JSON and frozen manifest.

No automatic quality grade is assigned to explanations or remedies. Mechanical location-overlap counts are exploratory diagnostics; they are not new independent expert localization labels.
