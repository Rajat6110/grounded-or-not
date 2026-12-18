<div align="center">

# Grounded or not

**Check whether an AI answer is actually backed by its source document — claim by claim.**

[![Live demo](https://img.shields.io/badge/live%20demo-grounded--or--not--ztq7.onrender.com-1c2b3a?style=for-the-badge&logo=render&logoColor=white)](https://grounded-or-not-ztq7.onrender.com)

![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&logoColor=white)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-1e6b47)
![No API calls](https://img.shields.io/badge/API%20calls-none-1e6b47)
![Tests: 21 passing](https://img.shields.io/badge/tests-21%20passing-1e6b47)

<a href="https://grounded-or-not-ztq7.onrender.com"><img src="docs/screenshot.png" alt="Grounded or not: an AI answer with each claim highlighted by verdict, and the reference sentence it contradicts highlighted in the source document" width="860"></a>

</div>

---

Give it a reference document and an AI answer. It splits the answer into claims and tells you, for each one, whether the document **supports**, **partly supports**, **doesn't mention** or **contradicts** it — and shows the exact sentence it checked against.

No model, no API key, no network: just word overlap, numbers and negation, so every verdict comes with a reason you can read and argue with.

| | Verdict | Example from `cases/` |
|---|---|---|
| 🟩 | **Supported** | "Items can be returned within 30 days of delivery." |
| 🟨 | **Partial** | most of the claim's words are in the reference, some aren't |
| ⬜ | **Unsupported** | "…you'll also get a 10% discount code" — the policy never mentions 10 |
| 🟥 | **Contradicted** | "You have 60 days to return an item." — the policy says 30 |

## Contents

- [Try it](#try-it)
- [Run it locally](#run-it-locally)
- [How it works](#how-it-works)
- [The cases](#the-cases)
- [How I checked it](#how-i-checked-it)
- [Where it gets it wrong](#where-it-gets-it-wrong)
- [One thing I'd change](#one-thing-id-change)
- [Project layout](#project-layout)
- [Deploying](#deploying)

## Try it

**[grounded-or-not-ztq7.onrender.com](https://grounded-or-not-ztq7.onrender.com)**

Pick one of the five example questions, or paste your own document and answer. Click any highlighted claim to see the reference sentence it was judged against.

> The demo runs on Render's free plan, so the first visit after a quiet spell can take up to a minute while the server wakes up.

## Run it locally

Python 3.8+ and the standard library — nothing to install.

```bash
git clone https://github.com/Rajat6110/grounded-or-not.git
cd grounded-or-not
```

**Web app**

```bash
python3 app.py            # then open http://localhost:8000
```

**Command line**

```bash
python3 -m unittest -v                                  # the tests (one command)
python3 grounded.py --case cases/03_mixed.json          # one example case
python3 grounded.py --reference cases/refund_policy.txt \
    --answer-text "Gift cards can be refunded within 14 days."
python3 grounded.py --reference policy.txt --answer answer.txt \
    --require "Items can be returned within 30 days" --json
```

Example output (`cases/03_mixed.json`):

```
[SUPPORTED   ] You can return items within 30 days of delivery for a full refund.
               why: matches the reference (coverage 100%)
               closest: "Items can be returned within 30 days of delivery for a full refund."
[SUPPORTED   ] To start, sign in and open the Orders page
               ...
[UNSUPPORTED ] you'll also get a 10% discount code for your next order.
               why: the reference never mentions 10 (coverage 25%)
Required fact        covered: Items can be returned within 30 days of delivery
Required fact        missing: Returned items must be unused and in their original packaging
Overall: mixed (2 supported, 1 unsupported)
```

**HTTP API**

The web app exposes the checker as JSON:

```bash
curl -s https://grounded-or-not-ztq7.onrender.com/api/check \
  -H 'Content-Type: application/json' \
  -d '{"reference": "Gift cards are non-refundable.",
       "answer": "Gift cards can be refunded.",
       "required": []}'
```

| Route | What it does |
|---|---|
| `GET /` | the web page |
| `POST /api/check` | `{reference, answer, required?}` → `{overall, claims[], skipped[], required[], reference_sentences[]}` |
| `GET /api/cases` | the example cases in `cases/` |
| `GET /healthz` | `ok` |

## How it works

1. **Split the answer into claims.** Sentences, plus clauses joined by `;`, `, and`, `, but` and `, so`, so that "returns take 30 days, and shipping is free" gets two verdicts. Greetings, sign-offs and questions back to the customer are skipped and listed as "not checked".
2. **Reduce text to what matters.** Lower-case, drop stopwords, apply a tiny stemmer (returned/returns → return), and pull out three things separately: content words, numbers (including "five", with the word that follows as the unit, like `30 day`), and negation (not / no / never / non-).
3. **Find the closest evidence.** For each claim, pick the reference sentence that covers the largest share of its content words. Adjacent sentence pairs are also tried, but only when the claim really draws on both. Without that rule, unrelated neighbours pooled stray words into false matches (see the regression test).
4. **Judge the claim against that evidence.**

| Verdict | Rule |
|---|---|
| `contradicted` | at least 50% of words match, but the negation flips, or a number differs from what a related sentence says for the same unit (60 days vs 30 days) |
| `supported` | at least 80% of words match, every number matches, negation agrees |
| `partial` | 50–80% of words match, nothing contradicts; the reason lists the words the reference doesn't back |
| `unsupported` | anything else, including any number the reference never mentions |

5. **Roll up.** `supported` if every claim is supported. `contradicted` if any claim is. `off_topic` if nothing matches and the average match is under 25%. `unsupported` if nothing is supported. `mixed` otherwise.
6. **Required facts (stretch).** `--require` / `"required"` in a case runs the same matcher in the other direction: is each required fact supported by the answer? The answer for "how do I return a jacket" in case 03 is accurate, but it leaves out that items must be unused. A per-claim check can't catch that kind of gap; this check does.

## The cases

All five use the same made-up policy, `cases/refund_policy.txt`. Each case file holds the verdicts I expected, and the tests check against them.

| Case | What it tests | Expected |
|---|---|---|
| `01_supported` | every claim is in the policy, reworded a little; "Hope that helps!" is skipped | supported |
| `02_unsupported` | on topic but invented (store credit in 24 hours, opened items with a receipt) | unsupported |
| `03_mixed` | the in-between case: two true claims, one invented discount, one required fact missing | mixed |
| `04_contradicted` *(stretch)* | gift cards refundable (policy: non-refundable); 60 days (policy: 30) | contradicted |
| `05_off_topic` *(stretch)* | store hours and parking for a refund question | off_topic |

## How I checked it

- I wrote each case's expected verdicts by reading the policy myself, then ran the checker against them. Whenever the two disagreed, I worked out whether the checker or my expectation was wrong.
- That turned up two real bugs, which are now fixed and have tests: (1) sentence pairs borrowing "open" from one sentence and "item" from the next, which gave an invented claim a partial match; (2) "60 days" in a claim that spans two sentences was only called unsupported, because the "30 days" sat in the neighbouring sentence. Numbers are now compared by unit across related sentences.
- `TestRules` has one small test per rule, so a failure points at the rule that broke.

## Where it gets it wrong

These are in `TestKnownLimits` as `expectedFailure` tests, so they stay visible. If one gets fixed, unittest reports an "unexpected success".

- **Who does what.** "We'll pay for the return shipping" is marked **supported**: the policy says the *customer* pays, but every content word matches. Word overlap can't see roles. This is the most dangerous miss, because it's a confident wrong answer.
- **Paraphrase.** "Send things back within a month and get your money back" is true, but it shares no words with the policy, so it's called unsupported, even off topic.
- **Negation is too blunt.** "You can't return items after 30 days" says the same thing as the policy, yet it's flagged **contradicted** because "not" appears on one side only.
- **Dropped conditions pass.** "Items can be returned for a full refund" is called supported even though it leaves out "within 30 days". The required-facts check catches this only if someone lists the fact.
- **The thresholds (0.8 / 0.5 / 0.25) are tuned on one small policy.** Short claims move a lot with one word. Filler verbs like "take" had to be added to the stopwords before "Refunds take 5 to 7 business days" counted as supported.

## One thing I'd change

I'd replace the word-overlap verdict with a small local natural-language-inference (NLI) model, for example a DeBERTa NLI cross-encoder. Word overlap would still pick the top few candidate sentences, the model would label each claim as entailed, contradicted or neutral, and the deterministic number check would stay as a guard (NLI models are known to be weak on numbers). That directly targets the "who does what", paraphrase and negation failures above, still needs no paid API, and the existing cases and known-failure tests become the evaluation set for the switch.

## Project layout

```
grounded.py          the checker: claim splitting, matching, verdicts, CLI
app.py               web server and JSON API (standard library http.server)
web/index.html       the page: one file, no build step
cases/               five example cases and the refund policy they share
tests/               checker tests, known-limit tests, web app tests
render.yaml          Render blueprint
```

## Deploying

The repo includes a [`render.yaml`](render.yaml) blueprint, so it deploys to [Render](https://render.com) as-is:

1. In the Render dashboard choose **New → Blueprint** and pick this repository.
2. Render runs the test suite as the build step (a failing test blocks the deploy), then starts `python3 app.py` on the port it provides.

Any host that can run `python3 app.py` with a `PORT` environment variable works the same way.
