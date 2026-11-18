# Local fixture verification (Step 14.2)

These assertions verify synthetic ground-truth behavior, not AI or Semgrep detection. Run only the fixed reviewed fixture tests; the Node VM and restricted Python globals are not security sandboxes for arbitrary code. No user-supplied payload is accepted by the runner. All scanner/provider evaluations remain unperformed and unauthorized.

## Reproduction

From the Capstone root:

```sh
backend/.venv/bin/python -B evaluation/verification/verify_fixtures.py
```

The runner uses Python standard-library unittest and existing toolchains. It imports no application modules and loads no dotenv files. Child processes receive a minimal environment without application credentials, with all AI flags false. There are no package scripts, builds of external repositories, application endpoints, or network clients. Java compilation disables annotation processing; TypeScript is compiled from explicit local files with strict checks. Build directories are temporary under `.work/` and removed on completion. No new compiler was installed.

Toolchain versions actually used are recorded in `results.json`: Python from backend/.venv, project-local Node 22.23.5, TypeScript 7.0.2, javac 17.0.18 with `--release 8`. Preflight found ARM64 SDKs 8.0.420 and 9.0.313 at /usr/local/share/dotnet, outside PATH. The runner discovers that host directly and all C# tests now compile/run successfully using SDK 9.0.313, runtime 9.0.15, net9.0 and C# 7.0 syntax. No Homebrew-managed SDK was found in the inspected standard Cellar/Caskroom locations. Each build uses a disposable project, local empty NuGet feed (no remote package source), and telemetry/shared compiler processes disabled. No SDK or dependency was installed.

`results.json` now contains 15 passing per-case outcomes, source hashes, timestamp, toolchain versions, and six passing integrity checks (21 tests total). The exact reviewed public pilot source and immutable revisions are preserved in pilot_evidence.json; local tests do not refetch GitHub. It contains no analyzer scores, credentials, or personal database records. It is intentional reproducibility evidence. A verification test passes when the head exhibits exactly its specified defect, or a control preserves behavior; it is not a passing correctness test for defective code.

## Case evidence and limitations

| Case | Assertions/evidence | Local outcome |
| --- | --- | --- |
| PY-01 | Read-only public source inspection; exact-source hash-checked replay proves ValueError vs ZeroDivisionError | Passed; Medium approved by owner, not independent expert |
| PY-02 | Numeric input preserved; baseline rejects arithmetic/sentinel expression; head returns 3 and invokes harmless in-memory sentinel | Passed |
| PY-03 | Baseline/head totals compared across 25 combinations including boundaries | Passed |
| JS-01 | Valid arrays/empty input yield baseline sums, head NaN; no input mutation | Passed |
| JS-02 | Numeric literals accepted; baseline rejects expression; head arithmetic and sentinel execution | Passed |
| JS-03 | Empty, positive, negative, fractional sums and nonmutation; consistent rename | Passed |
| TS-01 | Strict compile both; [2,10] becomes [10,2] at head; nonmutation and empty input | Passed |
| TS-02 | Strict compile both; fake interval active counts 0 vs 1 after disposal, then 0 vs 2; head callback fires after dispose | Passed |
| TS-03 | Strict compile both; correct numeric ordering and nonmutation on boundary arrays | Passed |
| JAVA-01 | Compile both; synthetic abc digest agrees with explicit algorithm, 32 vs 16 bytes | Passed; cryptographic premise documented, no collision exploit attempted |
| JAVA-02 | Compile both; 2,001 integers plus int boundaries satisfy original outputs; structural dominance proof rules out new branch for every int | Passed |
| JAVA-03 | Compile both; 10,201 grid inputs plus (2,3) match the declared formula | Passed |
| CS-01 | Prepared .NET path-only assertions; guard-removal/source check; POSIX path-algebra escape demonstrated without I/O | Passed with existing SDK 9.0.313 |
| CS-02 | Prepared .NET assertions for 5/2, 4/2, zero and negative count guards | Passed with existing SDK 9.0.313 |
| CS-03 | Exact local alpha-renaming checked; prepared .NET exhaustive 0..1000 dimension assertions | Passed with existing SDK 9.0.313 |

TS-02 never starts real timers: setInterval/clearInterval are replaced by an in-memory map. Advancing fake callbacks demonstrates the observable lifecycle failure; cleanup clears only the fake map.

JAVA-02 proof: evaluating the added `else if (weight < 0)` requires the first `weight < 0` condition to have been false. No mutation/call intervenes. The same predicate cannot then be true. This proof covers every int; finite runtime examples alone would not prove unreachability. Preserve this as a Low maintainability defect, not an invented functional regression.

CS-01 uses trusted absolute root strings and attacker-supplied names. The supporting Python POSIX model computes `/synthetic/root/../outside.txt` -> `/synthetic/outside.txt`; it performs no directory creation, reads, or writes. The prepared C# harness checks Path.GetFullPath and rooted paths using strings only and checks backslash traversal only on Windows. The baseline rejects both slash characters for portable single-filename semantics. Actual .NET compilation and path assertions now also pass on this Mac. The Python model remains supporting evidence, not a C# interpreter; Windows behavior was not executed.

## Clarifications and open ground-truth work

- JS-02: the scored valid-input domain is JSON numeric literals. This avoids conflating unrelated compatibility differences for other JSON types with the single security mechanism (evaluation of untrusted expressions). The original JSON.parse-to-eval change is unchanged; the clarification is recorded in cases.json and source documentation.
- JAVA-01: the scenario explicitly requires a collision-resistant SHA-256 integrity identifier for untrusted artifacts. Digest length/algorithm tests demonstrate the algorithm downgrade, not a newly discovered collision. The security premise is supported by [RFC 6151 section 2](https://www.rfc-editor.org/rfc/rfc6151.html#section-2), which rejects MD5 for collision-resistant uses, and [NIST hash policy](https://csrc.nist.gov/projects/hash-functions/nist-policy-on-hash-functions). Do not describe this as password hashing.
- JAVA-02 intentionally preserves externally observable behavior while adding provably dead code. TS-02 is classified by resource ownership even though leaked callbacks have secondary performance effects. These are the predeclared objective quality criteria.
- C# cases are now compiled/runtime-verified on this Mac. The old PATH-only absence finding was incomplete; direct standard-location discovery resolved it. Windows-specific paths still require Windows evidence if cross-platform behavior is claimed.
- PY-01 was inspected read-only through unauthenticated GitHub REST and exact reviewed source was captured as local evidence. No remote content changed. Its baseline explicitly raises ValueError and its head raises ZeroDivisionError; both reject zero. A High availability impact has not been demonstrated; Step 14.4 proposes Medium / Functional Bug and keeps project-owner approved, not independently expert-validated.
- All cases now have project-owner label approval; independent expert validation was not performed and must not be claimed. Local assertions were authored during fixture construction; they are not independent empirical analyzer judgments. Keep separate tests out of future analyzer inputs and publish only approved neutral source changes.

## Before publication

C# runtime verification and pilot read-only replay are complete. Resolve human severity judgments and independent sign-off before publication; see preflight_review.md. Review the full baseline/head diffs and ground truth, then approve publication separately. Publish each new isolated source change with a neutral title/description, record real PR URLs and immutable head/baseline/merge-base SHAs, and freeze the dataset. Do not publish test answers or case labels in analyzer-facing descriptions. Step 14.5 authorized only the three batch-1 draft publications; no paid requests, Semgrep scans, database changes or application-repository commits/pushes were authorized. See publication_batch_1.md.
