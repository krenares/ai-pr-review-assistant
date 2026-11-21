OFFLINE RESEARCH SCORING AND SANITIZED PILOT REPRODUCTION

score_pilot.py and validate_evidence.py are byte-identical copies of the private pilot scoring implementation. test_score_pilot.py preserves its 16 synthetic regressions. No private results, raw messages, approval files, credentials or execution ledgers are copied into this directory.

From the repository root, using existing environments:
  backend/.venv/bin/python -B -m unittest discover -s evaluation/scoring -p 'test_*.py'
  backend/.venv/bin/python -B evaluation/scoring/reproduce_pilot.py
  backend/.tools/semgrep/bin/python -B evaluation/verification/validate_dataset.py

Scoring/reproduction and their tests use Python's standard library only. A clean checkout may substitute an existing Python 3 interpreter for backend/.venv/bin/python; no credentials, private pilot artifacts or provider SDKs are needed. Dataset/schema validation separately needs the existing jsonschema environment shown above.

The last command uses Python/jsonschema only, not the scanner. Test setup creates evaluation/.runs/ with restrictive permissions if absent, then uses isolated disposable subdirectories under that Git-ignored scratch root. It does not modify existing pilot evidence. The clean-checkout regression copies only scoring files, sanitized reports, cases.json and the evaluation ignore file, starts with no .runs directory, runs all other 25 scoring tests plus the reproduction CLI, and verifies scratch cleanup. Tests create disposable files only under ignored evaluation/.runs/. No command here invokes analyzers, networks, databases, reservations or paid services. No dependencies are added.

reproduce_pilot.py recomputes the sanitized summary using minimal owner-approved scoring inputs and verifies stored metrics and scorer SHA-256. It does not authenticate provider execution or recreate raw findings without private evidence. The sanitized JSON includes only approved derived scoring outcomes, aggregates and limitations. Changing algorithm or input conventions requires an explicitly reviewed research version; the historical private scoring files remain unchanged.

Data contract for score(cases): case_id must be unique; expected_defect_ids are the frozen reference IDs; evaluable is true only for an approved complete/adequately covered result; findings have unique finding_id and finalized verdict TP/FP/DUPLICATE. TP matches explicit reference IDs; FP has an adjudicated unsupported_cluster_id; DUPLICATE points to a primary adjudicated finding. Do not let models automatically assign these fields. Missing result rows must be caught by exact_job_inventory before scoring; absence is not an empty clean case. Excluded runs are reported separately, not FN or TN. Unresolved new issues remain disputed pending review and must not be silently classified as FP or dropped.

Within a case/analyzer, unique matched reference defects count as TP; unmatched reference defects as FN; distinct unsupported clusters as FP, including unsupported claims in an otherwise correctly detected defective case. Duplicates do not multiply counts. Clean TN_case/FP_case use cases, not finding counts. A partial match in a multi-defect case can be TP_case while retaining missed defects as finding-level FN. Do not combine those units.

Precision and recall use explicit numerator/denominator. F1 is 2TP/(2TP+FP+FN). A zero denominator yields null and undefined_zero_denominator. Specificity and clean FPR use only evaluable clean cases. Severity/location/usefulness are separate from detection. All generated pilot quality scores reflect project-owner adjudication, not independent expert validation.

The promoted scorer deliberately preserves the pilot's semantics. A future generalized batch executor is NOT implemented here. New execution requires frozen batch inputs, reviewed durable cross-batch accounting and separate approval.
