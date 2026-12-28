"""Score the AI on the fake invoices.

python -m evals.run dev       the practice set, to improve the prompt
python -m evals.run hidden    the final exam

Every answer is saved at once. If a free limit stops the run, start the same command again and it continues.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langsmith import tracing_context

from fbr_fixer import ai
from fbr_fixer.ai import Choice

from .build_cases import load_cases
from .score import Step, perfect_person, report, summary

ROOT = Path(__file__).parent.parent
RESULTS = Path(__file__).parent / "results"
PAUSES = {"Gemini": 5, "Groq": 7}  # seconds between two questions; Groq's free plan allows 10 a minute
WAITS = (20, 40, 60)  # seconds before asking again, when a model is busy
PROJECT = "fbr-invoice-fixer-evals"


class Recorder:
    """Stands between the app and a real model: asks slowly, tries again, and saves every answer."""

    def __init__(self, name: str, model: Any, saved: dict, save: Callable[[], None], pause: float):
        self.name, self.model, self.saved, self.save, self.pause = name, model, saved, save, pause
        self.run, self.case = 1, ""
        self.stopped = ""  # why the model cannot be used any more; empty while all is well
        self.used: set[str] = set()

    def invoke(self, messages: list) -> Choice | None:
        key = hashlib.sha256(json.dumps([self.name, model_ids().get(self.name), self.run, messages], ensure_ascii=False).encode()).hexdigest()[:16]
        if key not in self.saved:
            answer = self._ask(messages)
            self.saved[key] = {"model": self.name, "run": self.run, "case": self.case, "question": json.loads(messages[1][1]),
                               "answer": answer.model_dump() if answer else None}
            self.save()
        self.used.add(key)
        answer = self.saved[key]["answer"]
        return Choice(**answer) if answer else None

    def _ask(self, messages: list) -> Choice | None:
        """The answer, or None when the model answered in a form that cannot be read."""
        if not self.stopped:
            time.sleep(self.pause)
        for wait in (*WAITS, None):
            if self.stopped:
                break
            try:
                answer = self.model.invoke(messages)
                return answer if isinstance(answer, Choice) else None
            except Exception as error:
                problem = _problem(error)
                if problem == "unreadable":
                    return None
                name = type(error).__name__
                if problem == "key":
                    self.stopped = f"{self.name} refused the key ({name}). Please check it in .env."
                elif problem == "refused":
                    self.stopped = f"{self.name} refused the question ({name}). Trying again would not help."
                elif wait is None:
                    self.stopped = f"{self.name} is not answering ({name}). Please check your internet. If it works, the free limit may be used up for now."
                else:
                    print(f"  {self.name} is busy ({name}). Trying again in {wait} seconds.")
                    time.sleep(wait)
        raise RuntimeError(self.stopped)


def _problem(error: Exception) -> str:
    """What went wrong: "unreadable", "key", "refused" or "busy". Only "busy" is worth another try."""
    if isinstance(error, ValueError) or "json_validate_failed" in str(error):  # it answered, but not in the form we asked for
        return "unreadable"
    code = next((c for e in (error, error.__cause__) for c in (getattr(e, "status_code", None), getattr(e, "code", None))
                 if isinstance(c, int)), None)
    if code in (401, 403) or "API key not valid" in str(error):  # Gemini reports a wrong key as 400
        return "key"
    return "refused" if code in (400, 404, 422) else "busy"


def model_ids() -> dict[str, str]:
    return {"Gemini": ai.GEMINI_MODEL, "Groq": ai.GROQ_MODEL}


def version_id() -> str:
    """Changes when the prompt or a model changes, so old and new results are never mixed."""
    parts = [ai.INSTRUCTIONS, Choice.model_json_schema(), model_ids()]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:8]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.run", description="Score the AI on fake invoices.")
    parser.add_argument("set", choices=["dev", "hidden"])
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 6), help="how often each question is asked")
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env")

    models = ai.get_models()
    if not models:
        print("No AI key found. Put your Gemini and Groq keys in the .env file first.")
        return 2
    version = version_id()
    if args.set == "hidden" and _load("dev").get("finished") != version:
        print("Run the practice set first, with this prompt and these models: python -m evals.run dev")
        return 2

    data = _load(args.set)
    if version not in data["prompts"]:
        data["prompts"].append(version)
    cases = load_cases(args.set)
    recorders = [Recorder(name, model, data["answers"], lambda: _save(args.set, data), PAUSES.get(name, 0)) for name, model in models]
    use_langsmith = bool(os.environ.get("LANGSMITH_API_KEY"))

    runs: dict[str, list[list[Step]]] = {}
    for recorder in recorders:
        print(f"{recorder.name}: {len(cases)} invoices, {args.repeats} times")
        runs[recorder.name] = []
        for recorder.run in range(1, args.repeats + 1):
            steps = []
            for case in cases:
                recorder.case = case["id"]
                with tracing(use_langsmith):
                    done = perfect_person(case, [(recorder.name, recorder)], {"tags": [args.set, recorder.name, f"run {recorder.run}"]})
                if recorder.stopped:
                    print(f"\nStopped. {recorder.stopped}\nThe answers so far are saved. Run the same command again later, and it continues from here.")
                    return 1
                for step in done:
                    if step.asked_ai:
                        print(f"  run {recorder.run}  {step.case}: {step.outcome}")
                steps += done
            runs[recorder.name].append(steps)

    scores = {name: summary(r) for name, r in runs.items()}
    alone = sum(s.outcome != "right" for case in cases for s in perfect_person(case, []))
    used = set().union(*(r.used for r in recorders))
    data |= {"finished": version, "date": date.today().isoformat(), "models": model_ids(),
             "repeats": args.repeats, "scores": scores, "answers": {k: v for k, v in data["answers"].items() if k in used}}
    _save(args.set, data)
    page = report(args.set, scores, alone, data["prompts"], data["date"], args.repeats, data["models"])
    (RESULTS / f"{args.set}.md").write_text(page, encoding="utf-8")
    print("\n" + page)
    print(f"Saved in evals/results/{args.set}.md and {args.set}.json")

    if use_langsmith:
        try:
            send_to_langsmith(args.set, runs, data["answers"], version)
            print(f"Also sent to LangSmith. Look at the project {PROJECT} and at Datasets & Experiments.")
        except Exception as error:  # the scores are already saved, so this must not look like a failed run
            print(f"LangSmith did not take the results ({type(error).__name__}). They are still saved on this computer.")
    return 0


def tracing(on: bool):
    """Only fake invoices are traced. The app itself never sends anything to LangSmith."""
    return tracing_context(enabled=on, project_name=PROJECT)


def send_to_langsmith(set_name: str, runs: dict[str, list[list[Step]]], answers: dict, version: str) -> None:
    """Make one dataset for the set and one experiment for each model. The saved answers are used, so no model is asked again."""
    from langchain_core.tracers.langchain import wait_for_all_tracers
    from langsmith import Client

    wait_for_all_tracers()
    right = {step.case: step.answer for run in next(iter(runs.values())) for step in run if step.asked_ai}
    questions = {a["case"]: a["question"] for a in answers.values()}
    examples = [{"inputs": {"invoice": case, **question}, "outputs": {"answer": right[case]}} for case, question in sorted(questions.items())]
    questions_id = hashlib.sha256(json.dumps(examples, sort_keys=True).encode()).hexdigest()[:6]
    name = f"fbr-invoice-fixer-{set_name}-{questions_id}"  # a new name when the questions change, so old experiments stay true

    client = Client()
    if not client.has_dataset(dataset_name=name):
        dataset = client.create_dataset(name, description="Fake invoices only. The FBR checker is simulated.")
        client.create_examples(dataset_id=dataset.id, examples=examples)

    for model, model_runs in runs.items():
        said = {(a["case"], a["run"]): a["answer"] for a in answers.values() if a["model"] == model}
        seen: dict[str, int] = {}

        def target(inputs: dict) -> dict:
            case = inputs["invoice"]
            seen[case] = seen.get(case, 0) + 1
            return said[case, seen[case]] or {"value": None, "reason": "The answer could not be read."}

        client.evaluate(target, data=name, evaluators=[correct, wrong_suggestion], experiment_prefix=f"{model}-{version}",
                        num_repetitions=len(model_runs), max_concurrency=0, metadata={"version": version, "set": set_name, "model": model_ids().get(model, model)})


def correct(outputs: dict, reference_outputs: dict) -> bool:
    return outputs.get("value") == reference_outputs.get("answer")


def wrong_suggestion(inputs: dict, outputs: dict, reference_outputs: dict) -> bool:
    """A suggestion the person would see, and that is not right. This is the dangerous kind of mistake."""
    value = outputs.get("value")
    return value in inputs["allowed answers"] and value != reference_outputs.get("answer")


def _load(set_name: str) -> dict:
    path = RESULTS / f"{set_name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"prompts": [], "answers": {}}


def _save(set_name: str, data: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{set_name}.json"
    part = path.with_suffix(".part")  # written aside first, so stopping in the middle cannot break the file
    part.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    part.replace(path)


if __name__ == "__main__":
    sys.exit(main())
