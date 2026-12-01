# Model pricing and developer allowances

Verified **2026-12-01 at 01:01 UTC** against the official direct API pricing pages.
`models.json` is the source of truth for the 25 exact, currently approved adapter
IDs (5 OpenAI, 11 Claude, 9 Gemini). Listing a price never enables a provider,
confirms account/model access, or makes a discovered model executable.

All amounts below are **USD per million tokens**, Standard, text-only, direct APIs.
No negotiated discounts, free tiers, credits, taxes, batch/Flex/Priority pricing,
regional premiums, tools, grounding, audio, images or cache-storage charges are
included in a generation estimate. Those modes are outside this application's
priced request envelope.

| Exact model IDs | Input | Output including reasoning/thinking | Cache read | Short / long cache write |
| --- | ---: | ---: | ---: | ---: |
| `gpt-6-luna` | 0.10 | 0.50 | 0.01 | 0.125 / 0.25 |
| `gpt-6.1-sol`, `gpt-6.2-sol` | 2 | 10 | 0.10 | 2.50 / 5 |
| `gpt-6.2-astra` | 8 | 40 | 0.40 | 10 / 20 |
| `gpt-5-mini` | 0.25 | 2 | 0.025 | no separate write charge |
| `claude-haiku-5-5`, prompt <=100,000 tokens | 0.10 | 0.50 | 0.01 | 0.125 / 0.20 |
| `claude-haiku-5-5`, prompt >100,000 tokens | 0.50 | 2.50 | 0.05 | 0.625 / 1 |
| `claude-sonnet-5` | 2 | 10 | 0.20 | 2.50 / 4 |
| `claude-opus-5`, `claude-opus-4-8`, `claude-opus-4-7`, `claude-opus-4-6`, `claude-opus-4-5`, `claude-opus-4-5-20251101` | 5 | 25 | 0.50 | 6.25 / 10 |
| `claude-sonnet-4-6` | 3 | 15 | 0.30 | 3.75 / 6 |
| `claude-haiku-4-5`, `claude-haiku-4-5-20251001` | 1 | 5 | 0.10 | 1.25 / 2 |
| `gemini-3.6-flash`, `gemini-3.8-flash` | 0.75 | 3.75 | 0.075 | not requested |
| `gemini-3.5-flash-lite` | 0.30 | 2.50 | 0.03 | not requested |
| `gemini-4-carbon`, `gemini-4-argon` (increased 2026-12-01) | 4 | 20 | 0.20 | implicit only |
| `gemini-4-neon` | 3 | 15 | 0.15 | implicit only |
| `gemini-4-hydrogen` | 1.50 | 7.50 | 0.075 | implicit only |
| `gemini-3.1-pro-preview`, prompt <=200,000 tokens | 2 | 12 | 0.20 | not requested |
| `gemini-3.1-pro-preview`, prompt >200,000 tokens | 4 | 18 | 0.40 | not requested |
| `gemini-3.1-flash-lite` (text) | 0.25 | 1.50 | 0.025 | not requested |

OpenAI short/long writes refer to 30-minute/12-hour cache retention. Claude writes
refer to 5-minute/1-hour retention. These are **replacement input rates**, not a
premium added on top of the ordinary input rate. Ordinary input + cache reads +
short writes + long writes must equal the normalized total input. Unsupported
cache-write partitions are rejected. GPT-5 mini uses ordinary input pricing for
initial input; its zero separate-write fields must not be used to price a write
partition for free.

Gemini 3.6/3.8 Flash announce input/output/read prices of 1.50/7.50/0.15 from
2027-01-01. Gemini explicit-cache storage rates are recorded separately where
applicable; this application does not create explicit caches and rejects cached
content references. Storage is not folded into token rates or assumed free for
other applications. For date-only price increases without an official cutover
timezone, reservations use the higher announced rates if the earliest possible
cutover (UTC+14) overlaps the catalog's validity. This is a conservative bound, not a claim
about the provider's timezone. The Carbon/Argon increase took effect on 2026-12-01 and is
now the base rate.

## Accounting and enforcement

The application verifies an exact price before GitHub fetching, then rechecks
freshness and the same catalog hash immediately before provider dispatch. A
price edit between preflight, reservation and dispatch stops the attempt. Developers additionally reserve
under the existing per-user database row lock; permissions, UTC monthly counts,
spend holds and token limits are rechecked atomically. Unknown models, stale or
malformed metadata, unsupported scopes and insufficient allowances fail closed.
Administrators retain their quota exemption but cannot bypass the pricing gate,
global provider flags, model validation, request limits or transport envelope.

`hold = ceil_8dp((input_bound * max(input, read, short_write, long_write)
                  + combined_output_cap * output_rate) / 1,000,000)`

The input bound remains twice serialized UTF-8 prompt/schema bytes plus 4,096;
output remains capped by the smaller user/server limit (at most 4,000). Pricing
selects the applicable **whole-prompt** tier; cache tokens count toward thresholds.
Prices are limited to <=250,000 input tokens; Opus/Haiku 4.5 are capped at 200,000.
This avoids assuming unsupported context capacity or OpenAI long-context prices.
The transport pins OpenAI `service_tier=default` and Claude
`service_tier=standard_only`; Gemini uses standard generateContent. It rejects
unexpected returned models/tiers, inconsistent billing counters, tools, explicit
cache references and repeated dispatch. Only the two documented Claude 4.5
alias-to-dated-snapshot mappings are additionally accepted. An unfamiliar Gemini
version suffix is not automatically trusted as an alias.

New reservations pin the exact price document hash, date, model and rates in the
existing `pricing_json` column. There are no migrations or historical backfills.
New completed reservations record `estimate_usd` in `usage_json`, labeled
`usage_based_upper_bound`. The shared review schema deliberately remains unchanged:

- OpenAI input already includes cached tokens; output includes reasoning.
- Claude normalizes ordinary + cache-write + cache-read into one input total.
- Gemini prompt already includes cached input; output sums response + thinking.

The normalized application response does **not** preserve these cache partitions.
Consequently runtime estimates use the maximum applicable input rate, without
inventing discounts, and never add thinking again. `Price.itemized()` provides
provider-correct calculations only when explicit trustworthy partitions are
available; runtime does not fabricate them. Raw provider usage is checked before
SDK normalization (including cache partition consistency) but is not stored or
logged. Historical review usage and benchmark accounting are unchanged.

Reservations remain permanently consumed after failures, cancellation, partial
responses, timeouts or crashes; no refund or automatic replay is added. Valid
Partial findings can complete accounting if their usage is valid and the review
was persisted. Missing/inconsistent usage leaves the hold uncertain and prevents
review persistence. A persistence error also retains the hold. An accounting
failure after review persistence must be investigated without rerunning generation.
The held amount is not reduced to the usage estimate. Pricing changes do not
reinterpret prior reservations; legacy accounting snapshots are not silently
upgraded. Estimates and token bounds are **not guaranteed provider invoice caps**.
Provider overhead, account-specific contracts and billing reconciliation still
require operator review.

## Reservation preview before AI analysis

`POST /api/reviews/estimate` (same `ai` permission as analysis) returns an advisory,
read-only preview. It runs the permission checks first, fetches the PR, and computes
the input bound with the same `reservation_input()` function the atomic reservation
uses. It takes no row lock and writes no reservation, audit event or refund. The
response states the maximum hold (not a final charge), the input bound, the output cap,
planned files and explicit blocking reasons (`provider_disabled`, `credential_missing`,
`permission_denied`, `input_limit`, `output_limit`, `review_limit`, `spend_limit`,
`model_input_limit`). It expires after 60 seconds or at price expiry, whichever is first.

The New Review page requires a current, non-blocked preview for the exact PR, provider and
model before **Analyze** is enabled. Any change of PR, provider, model or allowance
invalidates it. An expired preview shows a warning and disables analysis even if the expiry
timer has not yet fired (for example, after a sleeping browser tab). A second click while
an analysis is in flight is ignored, and the allowance refreshes after every attempt. The
server re-checks everything at reservation time; the preview never grants dispatch.

## Choosing a developer input-token limit

The reservation bound is `2 × UTF-8 bytes(PR payload + instructions + JSON schema) + 4096`.
The fixed part (instructions, schema and margin) is **9,092 tokens**, so any cap below that
blocks every review regardless of PR size. A 5,000-token cap therefore always reports
`input_limit`. Measured bounds for ASCII diffs with the current code:

| Scope | Bound |
| --- | ---: |
| 1 file, 500 diff characters | 10,350 |
| 1 file, 2,000 diff characters | 13,400 |
| Claude/Gemini default maximum (2 files, 5,000 characters) | ~19,500 |
| OpenAI default maximum (10 files, 30,000 characters) | ~71,100 |

**Recommended developer cap: 25,000.** It covers the full Claude/Gemini default scope and
OpenAI diffs up to about 7,000 characters; larger OpenAI PRs are refused before any request
with a clear `input_limit` message. With a 1,500-token output cap it reserves at most
**$0.007** per `gpt-6-luna` review and **$0.14** per `gpt-6.2-sol` review, so five reviews fit
a $1.00 monthly budget on either model (40,000 would not for `gpt-6.2-sol`). Non-ASCII or
heavily escaped diffs produce larger bounds. To review larger OpenAI PRs, raise the cap
together with the budget, or lower `OPENAI_MAX_DIFF_CHARACTERS`. Changing a live policy is an
administrator decision; this documentation does not change any stored quota.

## Sources and maintenance

Official sources checked on the date above:

- [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)
- [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)
- [OpenAI Responses service tier](https://developers.openai.com/api/reference/resources/responses/methods/create)
- [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [Claude prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [Claude service tiers](https://platform.claude.com/docs/en/api/service-tiers)
- [Gemini Developer API pricing](https://aistudio.google.com/docs/pricing)
- [Gemini caching](https://aistudio.google.com/docs/caching)

The catalog expires at **2026-12-03 05:59 UTC** (2026-12-02 11:59 PM CST). Validity may not
exceed 24 hours, with one temporary, owner-approved exception for the December 2, 2026 capstone
presentation: a catalog that expires no later than `PRESENTATION_EXPIRY` (2026-12-03 05:59 UTC)
may be valid for up to 56 hours. The exception cannot outlive that instant, so afterwards the
24-hour limit applies to every catalog again. It changes no price, check or reservation.
An operator must review official pricing and billing semantics, update exact
entries and truthful timezone-aware verification/expiry timestamps, and run:

```sh
PYTHONPATH=backend backend/.venv/bin/python -B -m review_pricing
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend:backend/tests:. backend/.venv/bin/python -B -m unittest backend.tests.test_review_pricing backend.tests.test_quotas
```

Do not bump verification timestamps without rechecking sources. No background
pricing fetches, generation tests or provider discovery occur in these commands.
`DEVELOPER_REVIEW_PRICING_JSON`, when nonempty, must contain a complete version-2
catalog document with the same structure as `models.json`; malformed/legacy values
block execution instead of falling back. Keep credentials out of this setting.
Tests use explicit synthetic clocks so a clean checkout remains testable after
production metadata expires. Authenticated `GET /api/pricing?provider=openai`
(or `claude`, `gemini`) exposes sanitized price metadata with `Cache-Control:
no-store`; it performs no provider calls and does not attest generation access.

No developer allowances are assigned and no provider flag is enabled by this
feature. Existing approval and configuration procedures still govern activation.
