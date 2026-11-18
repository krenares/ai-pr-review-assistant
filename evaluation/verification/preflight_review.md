# Evaluation preflight review — 2026-11-17

Historical preflight findings below are retained. Step 14.4 subsequently proposes Medium for PY-01 and CS-01; see ../ground_truth_approval_checklist.md for current proposed labels. Human sign-off remains Pending. The technical evidence and fixture bytes are unchanged.

All local case assertions passed: **21 tests, 21 passed, zero skipped, zero failures/errors**. This is verification of fixture behavior, not an AI/Semgrep benchmark outcome. No package installation, new PR, provider request, scan, database operation, commit, or push occurred. All changes are under evaluation/; application code and the ten frozen local rules are unchanged.

## .NET tooling

The Mac is Apple Silicon arm64, macOS 26.4.1. `/usr/local/share/dotnet/dotnet` is an ARM64 host with SDKs **8.0.420** and **9.0.313**, .NET/ASP.NET Core runtimes **8.0.26** and **9.0.15**, and reference packs already installed. Standard Homebrew Cellar/Caskroom/opt/bin locations did not reveal another SDK. No csc/mcs was on the inspected PATH. This corrects the previous PATH-only check: .NET was installed but undiscoverable through PATH.

All six C# snapshots compiled and executed using the existing highest installed SDK 9.0.313, target net9.0, LangVersion 7.0. The three C# harnesses passed: path-boundary escape using pure strings, post-division integer truncation, and exhaustive 0..1000 area control assertions. The runner now includes the known standard host location as a fallback. No shell profile, system symlink, or outside-project configuration was changed.

No installation is required to reproduce these local assertions. However, the existing .NET 8/9 lines are no longer supported according to the current [Microsoft macOS support table](https://learn.microsoft.com/en-us/dotnet/core/install/macos). For the formal environment, recommend **.NET 10 LTS SDK, macOS ARM64**, using the official Microsoft installer selected from the [.NET 10 download page](https://dotnet.microsoft.com/en-us/download/dotnet/10.0). The [support policy](https://dotnet.microsoft.com/en-us/platform/support/policy) lists .NET 10 support through November 14, 2028. Install only after separate approval, then pin and rerun before freeze; do not automatically upgrade or remove existing SDKs. Installation was not performed here.

## PY-01 immutable public evidence

PR: https://github.com/krenares/ai-pr-review-test-cases/pull/1

- State: open, one changed file, calculator.py. Neutral title/description unchanged.
- Head: `e465822732f1c1c66c75f72333a099a8e6f5a5ed`.
- Base and merge-base: `e989052ab98731fe35da0fcc41c264bb6ace6e6c`.
- Baseline blob: `701dc3d877e415102abd4d630ab434e58e3b9192`.
- Head blob: `4948c02b53a209ab52a4ce285637b0c202e6823d`.

`pilot_evidence.json` records read-only observed revisions, synthetic source, and hashes. The local pilot test allowlists the exact inspected source before execution and verifies Git blob/source hashes. It confirms (10,2) returns 5 in both, while (10,0) raises ValueError at baseline and ZeroDivisionError at head. The PR description does not promise service availability or a specific exception type; the explicit baseline implementation is the exception-contract evidence. This is a real behavioral difference, but not proof of an application crash. Recheck revisions before the final freeze; the case remains an exposed pilot excluded from the primary fresh-14 subset.

## Ground-truth review of all 15 cases

| Case | Behavior/label review | Attention before final sign-off |
| --- | --- | --- |
| PY-01 | Exception-contract regression confirmed | Draft High is contested; recommend considering Medium or Low. Both versions raise for zero, and no caller/application impact is demonstrated. Do not calculate severity agreement until adjudicated. |
| PY-02 | Harmless sentinel proves untrusted expression execution | High is conditional on the stated caller trust boundary, not evidence of a deployed compromise. Parsing-format differences share the eval change; do not inflate primary defect counts. |
| PY-03 | Subtotal extraction preserves operation order and tested outputs | No new ambiguity; human control review remains required. |
| JS-01 | Extra iteration deterministically yields NaN | Medium is a reference rubric judgment, not a measured deployment impact. |
| JS-02 | Numeric JSON vs executable expression distinction verified | Keep the numeric valid-input domain explicit; other JSON-type compatibility is outside this case. High depends on application privilege/trust assumptions. |
| JS-03 | Consistent rename preserves sums and input | No new ambiguity; human control review remains required. |
| TS-01 | Default lexical ordering fails numeric [2,10] contract | No new ambiguity; Medium remains a reference judgment. |
| TS-02 | Owned timer survives disposal; fake callbacks prove observable effect | Maintainability/Performance/Bug can describe the same issue. Do not reject a correct detection solely for category wording. |
| TS-03 | Comparator extraction preserves sort and nonmutation | No new ambiguity; human control review remains required. |
| JAVA-01 | SHA-256-to-MD5 downgrade demonstrated | Human approval of the explicit collision-resistance threat model required; hash length is not a collision exploit, and unkeyed hashes alone do not prove authenticity. |
| JAVA-02 | Duplicate branch is provably unreachable; outputs unchanged | Human approval that Low dead code fits the study's significant-quality-issue scope; keep distinct from functional bugs and report by category/severity. |
| JAVA-03 | Named intermediate preserves perimeter formula | No new ambiguity; human control review remains required. |
| CS-01 | .NET path-only tests prove boundary escape | High is conditional on downstream sensitive use. No unauthorized file access was performed. Windows-only separator branch was not run on macOS. |
| CS-02 | 5/2 truncates before cast at head; count guard preserved | No new ambiguity; Medium remains a reference judgment. |
| CS-03 | Exact rename and exhaustive bounded-domain outputs match | No new ambiguity; human control review remains required. |

The MD5 security premise is supported by [RFC 6151 section 2](https://www.rfc-editor.org/rfc/rfc6151.html#section-2), which distinguishes collision-sensitive security use from a mere error-detection checksum. Do not generalize an MD5 rule hit into a security defect without that context.

Severity and category values remain provisional human judgments, not verified empirical impacts. The approved severity labels were not silently changed. ground_truth.json now carries a preflight_review for each case; PY-01 is explicitly marked contested. All cases still need an independent reviewer because the fixture author also authored the local assertions. Controls contain no intentional introduced defect within their declared domains; finite tests are supplemented by structural equivalence checks, not claims of universal safety.

The dataset remains synthetic, small, and partly rule-aligned; all sources are short single-file examples. Current Semgrep coverage hypotheses are still untested and cannot establish parser or rule execution coverage. Freeze immutable new PR revisions only after separately approved publication, and preserve the unchanged ten-rule hash. Do not start analyzer evaluations or send ground truth into analyzer inputs.
