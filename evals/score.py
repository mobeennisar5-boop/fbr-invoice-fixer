"""Works through the test invoices with a perfect person, and counts how good the suggestions were.

The perfect person approves a suggestion only when it is right, types the known answer otherwise,
and stops when nobody can know the answer from the invoice. So every score is about the suggestions.
"""

from dataclasses import dataclass
from typing import Any

from langgraph.types import Command

from fbr_fixer.ai import ai_propose
from fbr_fixer.graph import build_graph, question

SILENT = {"not sure": None, "off list": "off list", "down": "unreadable"}


@dataclass(frozen=True)
class Step:
    """One error, and what was suggested for it."""

    case: str
    code: str
    item: int | None
    answer: Any  # the right answer, or None when there is no sure answer
    suggested: Any
    by: str | None  # "code", "ai", or None when there was no suggestion
    asked_ai: bool
    # right, wrong, missed (not sure, but there was an answer), silent (not sure, and that is right),
    # off list, unreadable, or person (nobody was asked, so the person finds it)
    outcome: str


def perfect_person(case: dict, models: list, config: dict | None = None) -> list[Step]:
    """Run the real graph on one test invoice. models is the list for ai_propose; empty means no AI."""
    why: list[str] = []
    graph = build_graph(lambda invoice, code, item: ai_propose(invoice, code, item, models, why.append))
    config = {"run_name": case["id"], **(config or {}), "configurable": {"thread_id": case["id"]}}
    result = graph.invoke({"invoice": case["invoice"]}, config)
    steps = []
    while ask := question(result):
        answer = _known_answer(case, ask)
        suggested, by = (ask["new"], ask["by"]) if ask["kind"] == "approve" else (None, None)
        silent = why.pop() if why else None
        asked_ai = by == "ai" or silent in SILENT
        steps.append(Step(case["id"], ask["code"], ask["item"], answer, suggested, by, asked_ai, _outcome(answer, suggested, by, silent)))
        if answer is None:
            break
        reply = {"action": "approve"} if by and suggested == answer else {"action": "answer", "value": answer}
        result = graph.invoke(Command(resume=reply), config)
    return steps


def _known_answer(case: dict, ask: dict) -> Any:
    if case["needs_person"]:
        return None
    right = case["expected_invoice"]
    return (right if ask["item"] is None else right["items"][ask["item"] - 1])[ask["field"]]


def _outcome(answer: Any, suggested: Any, by: str | None, silent: str | None) -> str:
    if by:
        return "right" if answer is not None and suggested == answer else "wrong"
    if silent not in SILENT:
        return "person"
    return SILENT[silent] or ("silent" if answer is None else "missed")


def summary(runs: list[list[Step]]) -> dict:
    """Count over all runs. Each run is the steps of the whole set, so the same question comes back in every run."""
    questions: dict[tuple, list[Step]] = {}
    for run in runs:
        for step in run:
            if step.asked_ai:
                questions.setdefault((step.case, step.code, step.item), []).append(step)
    groups = list(questions.values())
    with_answer = [g for g in groups if g[0].answer is not None]
    no_answer = [g for g in groups if g[0].answer is None]
    every = [s for g in groups for s in g]
    count = {name: sum(s.outcome == name for s in every) for name in ("right", "silent", "wrong", "missed", "off list", "unreadable")}
    return {
        "with_answer": len(with_answer), "right_every_time": sum(all(s.outcome == "right" for s in g) for g in with_answer),
        "no_answer": len(no_answer), "silent_every_time": sum(all(s.outcome == "silent" for s in g) for g in no_answer),
        "answers": len(every), **count,
        "same_every_time": sum(len({(s.outcome, s.suggested) for s in g}) == 1 for g in groups),
        "person_finds": [sum(s.outcome != "right" for s in run) for run in runs],
        "errors": len(runs[0]),
        "mistakes": [{"case": s.case, "code": s.code, "right": s.answer, "said": s.suggested, "outcome": s.outcome, "run": number}
                     for number, run in enumerate(runs, start=1) for s in run if s.asked_ai and s.outcome not in ("right", "silent")],
    }


def report(set_name: str, scores: dict[str, dict], code_alone: int, prompts: list[str], day: str, repeats: int, models: dict[str, str] | None = None) -> str:
    """The results as a page. Counts, not percentages, because the set is small."""
    names = list(scores)
    title = "Hidden test" if set_name == "hidden" else "Practice test"
    times = "once" if repeats == 1 else f"{repeats} times"
    rows = [
        ("Questions with one right answer: right every time", lambda s: f"{s['right_every_time']} of {s['with_answer']}"),
        ("Questions without a sure answer: said \"not sure\" every time", lambda s: f"{s['silent_every_time']} of {s['no_answer']}"),
        ("Wrong suggestions, in all answers (target 0)", lambda s: f"{s['wrong']} of {s['answers']}"),
        ("Said \"not sure\" when there was an answer", lambda s: f"{s['missed']} of {s['answers']}"),
        ("Answers outside the list, thrown away by the app", lambda s: f"{s['off list']} of {s['answers']}"),
        ("Answers that could not be read", lambda s: f"{s['unreadable']} of {s['answers']}"),
        ("Questions with the same answer every time", lambda s: f"{s['same_every_time']} of {s['with_answer'] + s['no_answer']}"),
    ]
    out = [f"# {title}", "", f"Run on {day}. Every question was asked {times}. All invoices are fake, and the FBR checker is simulated.", "",
           *([", ".join(f"{name} is {model}" for name, model in models.items()) + ".", ""] if models else []),
           "| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    out += [f"| {label} | " + " | ".join(show(scores[n]) for n in names) + " |" for label, show in rows]
    out += ["", "How many errors the person has to solve without a right suggestion:", "",
            "| Normal code alone | " + " | ".join(f"Code and {n}" for n in names) + " |", "|---|" + "---|" * len(names),
            f"| {code_alone} of {scores[names[0]]['errors']} | " + " | ".join(_range(scores[n]["person_finds"]) + f" of {scores[n]['errors']}" for n in names) + " |"]
    mistakes: dict[tuple, int] = {}  # the same mistake in every run is one row
    for n in names:
        for m in scores[n]["mistakes"]:
            row = (n, m["case"], m["right"] or "not sure", m["said"] or m["outcome"].replace("missed", "not sure"))
            mistakes[row] = mistakes.get(row, 0) + 1
    out += ["", "## Mistakes", ""]
    if mistakes:
        out += ["| Model | Invoice | Right answer | What it said | How often |", "|---|---|---|---|---|"]
        out += [f"| {' | '.join(row)} | {count} of {repeats} |" for row, count in mistakes.items()]
    else:
        out += ["None."]
    if set_name == "hidden":
        out += ["", "## How honest is this test?", "",
                "- It is small, so one mistake changes a lot. Read it as a check, not as proof.",
                "- The same helper wrote the prompt and the invoices, so real invoices can be harder."]
        if len(prompts) > 1:
            out += [f"- The prompt or a model was changed after this set was used. It has now been run with {len(prompts)} versions, so it is less hidden than before."]
    return "\n".join(out) + "\n"


def _range(counts: list[int]) -> str:
    low, high = min(counts), max(counts)
    return str(low) if low == high else f"{low} to {high}"
