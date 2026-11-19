# Step 14.6C offline readiness audit

Checked: 2026-11-19. Dataset/application HEAD: `8cbf94135099cf8c8e10115bc425068405936ffd`.

**Offline contract corrected; no paid pilot authorized.** No live authorization artifact was created. This document is evidence and a budget proposal, not approval.

## Result-contract diagnosis and correction

The default CLI dry-run is a planning summary, not an evaluation attempt. The previous audit incorrectly validated it against the frozen per-attempt run_result.schema.json, producing 35 missing-field errors and an additional-properties error. This did not establish a defect in actual attempt records. The missing piece was a dedicated validated planning contract.

Added dry_run_summary.schema.json version 1.0 and a local validation helper. The summary preserves the original metadata and adds explicit planning/not-executed markers and zero reservation/spend counters. It is validated before printing; it creates no ledger or result artifacts and cannot pass as a completed attempt. Actual attempt validation and the frozen schema remain unchanged. Five regressions cover the CLI contract, invalid execution claims, no external dispatch/reservation/storage side effects, cross-schema rejection, and failed/partial/zero-findings distinctions. Existing budget, crash-recovery and duplicate guards remain covered.

## Verification results

- Harness: 54 passed, zero skipped. All provider/GitHub transports and scanner jobs mocked.
- Backend: 217 passed, zero skipped. Real TCP blocked; dotenv disabled and credentials/database URL cleared in the child process.
- The previous four skips were real Semgrep integration tests: five-language positive/negative controls, literal-zero rules, incomplete-source coverage, and modern C# syntax coverage. All four now passed using embedded local synthetic source strings. They are not scans of the benchmark cases or remote repositories.
- Frontend: 69 passed, zero skipped; separate TypeScript check and production build passed using local Node.js 22.23.5.
- Offline dataset validator passed: 15 cases, 28 source snapshots, sealed hashes and JSON schemas. Its 21 fixture tests are recorded evidence, not a new execution of that fixture suite during this audit.
- Rules remain `capstone-static-v1`, Semgrep CE 1.185.0, SHA-256 `c97a95a960407fd00d5213222b86ccba448b8d3d8ea9efc6f980d71fb145b7d1`.
- Only evaluation files changed; staging area empty. Pattern checks found no credential concerns in changed files. Environment, backup, scanner environment, dependencies, builds and private run artifacts remain ignored. `backend/.env` is untracked and was not opened.
- Schema-validated default dry-run output contains only the expected planning metadata keys; no request bodies, source payloads, headers or credential fields. No live campaign directory exists. Mocked output-withholding tests pass; this cannot guarantee arbitrary future provider text is harmless.

## Frozen pilot identity

| Case | PR | Base SHA | Head SHA |
| --- | --- | --- | --- |
| PY-02 | 2 | 8cb6a3b175b3b5ab4dae0f7c60fe701f856eefba | db59d782318a1f720f09a279baf4c68e28c5022e |
| TS-03 | 4 | 1553b505a4d0aee3bc249dea92dfb36fae22c36e | 459223e497b8dda767acaa0d1d3067dcf85647a7 |

Both source/blob hashes, sealed provider payloads, full-source scanner inputs and frozen manifest identity passed local checks. Current GitHub revisions were not queried because this audit prohibits live GitHub retrieval; pre/post revision checks remain prerequisites for separately approved execution.

## Safety review

Durable case/analyzer reservations, atomic writes and fsync precede dispatch. A fixed campaign directory, lock and case/provider identity prevent replay through a new run ID. Reserved/uncertain jobs retain their monetary holds and block recovery retries. There is no automatic reset/resume command. Six provider transport dispatches maximum, zero SDK retries, no redirects/fallback/continuation, two static jobs/four head-baseline scanner invocations, four revision-only GitHub GETs, serial execution and cooldown are enforced. Tests cover duplicate reservations, crashes, uncertain dispatch, timeouts, budgets, output safety and single dispatch across all providers.

These are honest-operator local controls, not provider-side exactly-once billing or a hard financial cap. Deleted/restored ledgers, disk loss, an underestimated input bound or incorrect pricing attestations cannot be corrected by a post-response usage check. Operator authorization and model-access/billing attestations remain required. Never fabricate them.

Global defaults and safe templates remain false for OpenAI, Anthropic and Gemini. Audit/test child processes explicitly disabled all providers. No live process was enabled, restarted or sent an analysis request; existing server-process flags were not independently introspected and no dotenv contents were accessed.

## Models, SDKs and compatibility

Exact frozen harness model identifiers: `gpt-6-luna`, `claude-haiku-5-5`, `gemini-3.6-flash`. Installed SDKs: openai 3.50.0, anthropic 2.8.0, google-genai 3.3.0; HTTP transport httpx2 2.16.0. These are not claims about secret dotenv overrides or account access.

[OpenAI model reference](https://developers.openai.com/api/docs/models/gpt-6-luna) documents Responses and structured outputs. [OpenAI reasoning](https://developers.openai.com/api/docs/guides/reasoning) bills reasoning as output and includes it within max_output_tokens. Existing LOW effort and 3,000 generation-token cap remain unchanged.

[Claude structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) documents Messages parse/output_config.format. [Claude thinking](https://platform.claude.com/docs/en/build-with-claude/thinking) accepts disabled thinking for Haiku 5.5 at high effort or below, rejects it at xhigh/max, and bills thinking as output within max_tokens. Existing disabled thinking with default medium effort is compatible; no tools or effort override are sent.

[Gemini model reference](https://aistudio.google.com/docs/models/gemini-3.6-flash) documents structured outputs and thinking. [Gemini thinking](https://aistudio.google.com/docs/thinking) supports LOW for this model; minimal is near-off, not a guarantee of zero thinking. Retain LOW and the 3,000 combined generation-token cap. Local SDK serialization/mocked tests pass; account permissions, returned identifiers and credits were not checked through any provider endpoint.

## Pricing checked 2026-11-19

USD per million tokens, standard text, excluding tools, taxes and unrelated hosting. No free-tier, batch or cache-hit savings assumed.

| Requested model | Ordinary input | Output including billable reasoning | Conservative input hold rate |
| --- | ---: | ---: | ---: |
| gpt-6-luna | $0.10 | $0.50 | $0.125 |
| claude-haiku-5-5 | $0.10 | $0.50 | $0.20 |
| gemini-3.6-flash | $0.75 | $3.75 | $0.75 |

[OpenAI prices](https://developers.openai.com/api/docs/models/gpt-6-luna): cached input $0.01; cache write $0.125, used as the conservative input rate.

[Anthropic prices](https://platform.claude.com/docs/en/models/haiku-5-5/overview): rates above apply to prompts up to 100,000 tokens; 5-minute/1-hour cache writes $0.125/$0.20 and cache reads $0.01. Prompts above 100,000 have higher tiers and are outside the proposed 20,000 bound. Use the 1-hour write rate conservatively even though this harness does not request caching.

[Google prices](https://aistudio.google.com/docs/pricing#gemini-3.6-flash): output explicitly includes thinking. Rates above expire December 31, 2026; January 1, 2027 input/output become $1.50/$7.50. Cache input $0.075 and storage $0.50 per million token-hours through December 31 are not used. No grounding or other paid tools are configured.

## Proposed ceiling and prerequisites

Recommend a **$1 total ceiling**, subject to separate explicit approval and refreshed pricing within 24 hours. Assuming a conservative 20,000 billed input tokens and 3,000 combined output tokens per request, two requests/provider reserve OpenAI $0.008, Anthropic $0.011 and Gemini $0.0525: **$0.0715 total**. Formula: two times (20,000 times input rate plus 3,000 times output rate) / 1,000,000. This is a conditional reservation estimate, not a provider invoice or guarantee; confirm the input bound, billing tiers and account settings before approving it.

A future full pilot permits six paid requests, two static-analysis jobs (four revision scans), and four read-only revision checks, never retries. After offline verification and the separately authorized harness commit, refresh pricing, confirm model/returned-ID allowlists and secure credential delivery, and obtain separate bounded pilot approval. No pilot execution, database operation, benchmark scan, paid request or GitHub retrieval occurred. Commit/push verification is reported separately after the offline checks; it does not authorize execution.
