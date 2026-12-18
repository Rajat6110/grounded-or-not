#!/usr/bin/env python3
"""
grounded.py - say which claims in an AI answer a reference document supports.

Deterministic, standard library only. The idea:

  1. Split the answer into claims (sentences, plus clauses joined by
     "; " / ", and " / ", but " / ", so ").
  2. For each claim, find the reference sentence (or pair of adjacent
     sentences) that shares the most content words with it.
  3. Judge the claim against that span with three checks:
       - coverage : share of the claim's content words found in the span
       - numbers  : every number in the claim must appear in the span
       - negation : claim and span must agree on not / no / never / non-
  4. Roll the per-claim verdicts up into one overall verdict.

Verdicts per claim:
  supported     coverage >= 0.8, numbers match, negation matches
  partial       coverage >= 0.5, numbers match, negation matches
  contradicted  coverage >= 0.5 but a number differs or the negation flips
  unsupported   anything else

Optional: pass "required facts" and the checker reports which ones the
answer covers, using the same matcher with the roles swapped.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

SUPPORTED = "supported"
PARTIAL = "partial"
UNSUPPORTED = "unsupported"
CONTRADICTED = "contradicted"

SUPPORT_THRESHOLD = 0.8     # claim words found in span, to call it supported
PARTIAL_THRESHOLD = 0.5     # below this the claim is unsupported
OFF_TOPIC_THRESHOLD = 0.25  # mean best coverage below this (and nothing supported) -> off topic

STOPWORDS = set(
    """
    a an the and or but if then so of to in on at by for with from into onto about as
    is are was were be been being am it its this that these those there here
    we our ours us you your yours they their them he she his her i me my
    do does did done have has had can could will would shall should may might must
    need needs needed also just only very really any all each every some more most
    other such same than too yes ok okay up out over once within when where which
    who whom what how why get gets got go goes going make makes made let lets please
    take takes took usually typically generally normally pm
    """.split()
)

NEGATIONS = {"not", "no", "never", "non", "none", "nor", "without"}

# "one" is left out on purpose: "the one you bought" is not the number 1.
NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90,
    "hundred": 100,
}

FILLER = re.compile(
    r"^(thanks|thank you|hope (this|that) helps|happy to help|let me know|feel free|"
    r"sorry|great question|i understand|no problem|hi|hello)\b",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- text


def _normalise(text: str) -> str:
    text = text.lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("cannot", "can not").replace("n't", " not")
    text = re.sub(r"'(ll|re|ve|d|m|s)\b", "", text)  # we'll -> we, it's -> it
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 1,000 -> 1000
    return text


def _stem(word: str) -> str:
    """A deliberately tiny stemmer: enough to match returned/returns/return."""
    for suffix in ("ations", "ation", "ments", "ment", "ables", "able",
                   "ing", "ied", "ies", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith("ss"):
                break
            word = word[: -len(suffix)] + ("y" if suffix in ("ied", "ies") else "")
            break
    if len(word) >= 4 and word.endswith("e"):
        word = word[:-1]
    return word


def _number(token: str) -> str:
    value = float(token)
    return str(int(value)) if value.is_integer() else str(value)


@dataclass
class Unit:
    """A piece of text reduced to what the checker compares."""
    text: str
    words: frozenset
    numbers: frozenset
    negated: bool
    units: tuple = ()  # (number, unit) pairs, e.g. ("30", "day"), for number contradictions


def analyse(text: str) -> Unit:
    tokens = re.findall(r"[a-z]+|\d+(?:\.\d+)?", _normalise(text))
    words, numbers, negations, units = set(), set(), 0, []
    for i, tok in enumerate(tokens):
        if tok[0].isdigit() or tok in NUMBER_WORDS:
            n = _number(tok) if tok[0].isdigit() else str(NUMBER_WORDS[tok])
            numbers.add(n)
            # The unit is the next real word: "30 days" -> day, "5 to 7 business days" -> busines
            unit = next((_stem(t) for t in tokens[i + 1:i + 4]
                         if t.isalpha() and t not in STOPWORDS and t not in NUMBER_WORDS), None)
            if unit:
                units.append((n, unit))
        elif tok in NEGATIONS:
            negations += 1
        elif tok not in STOPWORDS and len(tok) > 1:
            words.add(_stem(tok))
    return Unit(text.strip(), frozenset(words), frozenset(numbers), negations % 2 == 1,
                tuple(units))


def split_sentences(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).strip()  # bullets
        if not line:
            continue
        out.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line) if s.strip())
    return out


def split_claims(answer: str) -> list[str]:
    claims = []
    for sentence in split_sentences(answer):
        parts = re.split(r";\s+|,\s+(?:and|but|so)\s+", sentence)
        claims.extend(p.strip(" ,") for p in parts if p.strip(" ,"))
    return claims


def is_claim(text: str) -> bool:
    """Greetings, sign-offs and questions back to the customer are not claims."""
    if text.rstrip().endswith("?") or FILLER.match(text.strip()):
        return False
    unit = analyse(text)
    return bool(unit.words or unit.numbers)


# ----------------------------------------------------------------------- matching


def _coverage(claim: Unit, span: Unit) -> float:
    if not claim.words:
        return 1.0 if claim.numbers else 0.0
    return len(claim.words & span.words) / len(claim.words)


def _contribution(claim: Unit, half: Unit, other: Unit) -> int:
    """What one half of a merged span adds for this claim that the other half doesn't.
    A number counts double: it is usually the fact the merge is needed for."""
    words = (claim.words & half.words) - other.words
    numbers = (claim.numbers & half.numbers) - other.numbers
    return len(words) + 2 * len(numbers)


def _candidate_spans(claim: Unit, units: list[Unit]) -> list[Unit]:
    """Every sentence, plus adjacent pairs when the claim really draws on both.

    A claim like "unused items can be returned within 30 days" merges two policy
    sentences. Without the contribution rule, pairs let unrelated neighbours pool
    stray words ("open" from one, "item" from the next) into a false match.
    """
    spans = list(units)
    for a, b in zip(units, units[1:]):
        if _contribution(claim, a, b) >= 2 and _contribution(claim, b, a) >= 2:
            # Negation comes from the half that overlaps the claim most.
            lead = a if len(claim.words & a.words) >= len(claim.words & b.words) else b
            spans.append(Unit(f"{a.text} {b.text}", a.words | b.words,
                              a.numbers | b.numbers, lead.negated, a.units + b.units))
    return spans


def best_span(claim: Unit, units: list[Unit]) -> tuple[Unit | None, float]:
    best, best_key = None, None
    for span in _candidate_spans(claim, units):
        cov = _coverage(claim, span)
        num_hits = len(claim.numbers & span.numbers)
        # Prefer higher coverage, then matching numbers, then the shorter span.
        key = (round(cov, 6), num_hits, -len(span.words))
        if best_key is None or key > best_key:
            best, best_key = span, key
    return best, (_coverage(claim, best) if best else 0.0)


@dataclass
class ClaimResult:
    claim: str
    verdict: str
    coverage: float
    evidence: str | None
    reason: str


def judge(claim_text: str, units: list[Unit]) -> ClaimResult:
    claim = analyse(claim_text)
    span, cov = best_span(claim, units)
    evidence = span.text if span and cov > 0 else None

    def result(verdict: str, reason: str, source: str | None = None) -> ClaimResult:
        return ClaimResult(claim_text, verdict, round(cov, 2), source or evidence, reason)

    if span is None or cov == 0:
        return result(UNSUPPORTED, "nothing in the reference talks about this")

    if cov >= PARTIAL_THRESHOLD and claim.negated != span.negated:
        side = "denies" if claim.negated else "states"
        return result(CONTRADICTED, f"the answer {side} it, the reference says the opposite")

    missing_numbers = claim.numbers - span.numbers
    if missing_numbers and cov >= PARTIAL_THRESHOLD:
        # Does a related reference sentence give a different number for the same unit?
        # ("60 days" in the claim vs "30 days" one sentence over.)
        claim_units = {u for n, u in claim.units if n in missing_numbers}
        for other in units:
            if other is span or _coverage(claim, other) < PARTIAL_THRESHOLD:
                continue
            clash = sorted({n for n, u in other.units if u in claim_units} - claim.numbers)
            if clash:
                return result(CONTRADICTED, f"the answer says {', '.join(sorted(missing_numbers))}, "
                                            f"the reference says {', '.join(clash)}", other.text)
    if missing_numbers:
        if cov >= PARTIAL_THRESHOLD and span.numbers:
            return result(CONTRADICTED, f"the answer says {', '.join(sorted(missing_numbers))}, "
                                        f"the reference says {', '.join(sorted(span.numbers))}")
        return result(UNSUPPORTED, f"the reference never mentions {', '.join(sorted(missing_numbers))}")

    missing_words = sorted(claim.words - span.words)
    if cov >= SUPPORT_THRESHOLD:
        return result(SUPPORTED, "matches the reference")
    if cov >= PARTIAL_THRESHOLD:
        return result(PARTIAL, "the reference does not mention: " + ", ".join(missing_words))
    return result(UNSUPPORTED, "only a weak match; not in the reference: " + ", ".join(missing_words))


# ------------------------------------------------------------------------- checker


def overall_verdict(results: list[ClaimResult]) -> str:
    if not results:
        return "no_claims"
    verdicts = [r.verdict for r in results]
    if CONTRADICTED in verdicts:
        return "contradicted"
    if all(v == SUPPORTED for v in verdicts):
        return "supported"
    if all(v == UNSUPPORTED for v in verdicts):
        mean = sum(r.coverage for r in results) / len(results)
        return "off_topic" if mean < OFF_TOPIC_THRESHOLD else "unsupported"
    return "mixed"


def check_required(answer: str, required: list[str]) -> list[dict]:
    """Which required facts does the answer cover? Same matcher, roles swapped."""
    answer_units = [analyse(c) for c in split_claims(answer) if is_claim(c)]
    status = {SUPPORTED: "covered", PARTIAL: "partly covered",
              CONTRADICTED: "contradicted", UNSUPPORTED: "missing"}
    out = []
    for fact in required:
        r = judge(fact, answer_units)
        out.append({"fact": fact, "status": status[r.verdict], "evidence": r.evidence})
    return out


def check(reference: str, answer: str, required: list[str] | None = None) -> dict:
    units = [analyse(s) for s in split_sentences(reference)]
    claims, skipped = [], []
    for c in split_claims(answer):
        (claims if is_claim(c) else skipped).append(c)
    results = [judge(c, units) for c in claims]
    report = {
        "overall": overall_verdict(results),
        "claims": [asdict(r) for r in results],
        "skipped": skipped,
    }
    if required:
        report["required"] = check_required(answer, required)
    return report


def run_case(path: str | Path) -> dict:
    path = Path(path)
    case = json.loads(path.read_text(encoding="utf-8"))
    reference = (path.parent / case["reference_file"]).read_text(encoding="utf-8")
    return check(reference, case["answer"], case.get("required"))


# ----------------------------------------------------------------------------- CLI

LABEL = {SUPPORTED: "SUPPORTED", PARTIAL: "PARTIAL", UNSUPPORTED: "UNSUPPORTED",
         CONTRADICTED: "CONTRADICTED"}


def format_report(report: dict) -> str:
    lines = []
    for r in report["claims"]:
        lines.append(f"[{LABEL[r['verdict']]:<12}] {r['claim']}")
        lines.append(f"{'':15}why: {r['reason']} (coverage {r['coverage']:.0%})")
        if r["evidence"]:
            lines.append(f"{'':15}closest: \"{r['evidence']}\"")
    if report["skipped"]:
        lines.append("Not checked (not a claim): " + " | ".join(report["skipped"]))
    for req in report.get("required", []):
        lines.append(f"Required fact {req['status']:>14}: {req['fact']}")
    counts = {}
    for r in report["claims"]:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    summary = ", ".join(f"{n} {v}" for v, n in counts.items())
    lines.append(f"Overall: {report['overall']} ({summary or 'no claims'})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check which claims in an answer a reference supports.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--case", help="a case JSON file (see cases/)")
    src.add_argument("--reference", help="reference document (text file)")
    ans = p.add_mutually_exclusive_group()
    ans.add_argument("--answer", help="answer to check (text file)")
    ans.add_argument("--answer-text", help="answer to check, inline")
    p.add_argument("--require", action="append", default=[], metavar="FACT",
                   help="a fact the answer must contain (repeatable)")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = p.parse_args(argv)

    if args.case:
        report = run_case(args.case)
    else:
        if not (args.answer or args.answer_text):
            p.error("--reference needs --answer or --answer-text")
        reference = Path(args.reference).read_text(encoding="utf-8")
        answer = args.answer_text or Path(args.answer).read_text(encoding="utf-8")
        report = check(reference, answer, args.require)

    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
