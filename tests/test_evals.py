import json

import groq
import httpx
import pytest
from google.genai.errors import ClientError
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from langsmith.utils import tracing_is_enabled

from evals import run
from evals.build_cases import load_cases
from evals.run import Recorder, version_id
from evals.score import perfect_person, report, summary
from fbr_fixer import ai
from fbr_fixer.ai import Choice

CASES = {c["id"]: c for c in load_cases("dev") + load_cases("hidden")}


class Fake:
    """A model that follows a rule: a function from the question to an answer."""

    def __init__(self, rule):
        self.rule, self.calls = rule, 0

    def invoke(self, messages):
        self.calls += 1
        answer = self.rule(json.loads(messages[1][1]))
        if isinstance(answer, Exception):
            raise answer
        return answer


def always(value):
    return Fake(lambda _q: Choice(value=value, reason="Because."))


def steps(case_id, model=None):
    return perfect_person(CASES[case_id], [("Fake", model)] if model else [])


def test_right_wrong_and_silent_answers_are_told_apart():
    kotli = "buyer-province-empty-kotli"
    outcome = lambda case_id, model: steps(case_id, model)[0].outcome
    assert outcome(kotli, always("Azad Jammu and Kashmir")) == "right"
    assert outcome(kotli, always("Punjab")) == "wrong"
    assert outcome(kotli, always(None)) == "missed"
    assert outcome(kotli, always("Mars")) == "off list"
    assert outcome(kotli, Fake(lambda _: None)) == "unreadable"
    assert outcome("unit-kg-for-laptops", always(None)) == "silent"
    assert outcome("unit-kg-for-laptops", always("Numbers, pieces, units")) == "wrong"


def test_an_answer_outside_the_list_is_not_a_good_not_sure():
    assert steps("unit-kg-for-laptops", always("box"))[0].outcome == "off list"


def test_the_whole_invoice_is_worked_through():
    done = steps("reduced-rate-messy", always("KG"))
    assert [(s.code, s.by, s.outcome) for s in done] == [("0053", "code", "right"), ("0099", "ai", "right"), ("0091", "code", "right")]
    assert [s.asked_ai for s in done] == [False, True, False]


def test_without_ai_the_person_does_the_work():
    done = steps("reduced-rate-messy")
    assert [s.outcome for s in done] == ["right", "person", "right"]
    assert not any(s.asked_ai for s in done)


@pytest.mark.parametrize("case_id", CASES)
def test_every_case_can_be_worked_through(case_id):
    done = steps(case_id, always(None))
    assert [(s.code, s.item) for s in done] == [(e["code"], e["item"]) for e in CASES[case_id]["errors"]][:len(done)]
    assert len(done) == (1 if CASES[case_id]["needs_person"] else len(CASES[case_id]["errors"]))


def test_known_scores_on_a_tiny_set():
    good, bad = always("Azad Jammu and Kashmir"), always(None)
    runs = [steps("buyer-province-empty-kotli", good) + steps("unit-kg-for-laptops", bad) + steps("dashes-and-date"),
            steps("buyer-province-empty-kotli", bad) + steps("unit-kg-for-laptops", always("Numbers, pieces, units")) + steps("dashes-and-date")]
    s = summary(runs)
    assert (s["with_answer"], s["right_every_time"]) == (1, 0)
    assert (s["no_answer"], s["silent_every_time"]) == (1, 0)
    assert (s["answers"], s["right"], s["silent"], s["wrong"], s["missed"]) == (4, 1, 1, 1, 1)
    assert s["same_every_time"] == 0
    assert s["person_finds"] == [1, 2]
    assert [m["said"] for m in s["mistakes"]] == [None, "Numbers, pieces, units"]


def test_report_shows_counts_and_mistakes():
    text = report("hidden", {"Fake": summary([steps("buyer-province-empty-kotli", always("Punjab"))])}, 7, ["aaaa1111"], "2026-12-27", 1)
    assert "0 of 1" in text and "buyer-province-empty-kotli" in text and "Punjab" in text and "%" not in text
    assert "changed" not in text


def test_the_same_mistake_is_one_row():
    wrong = steps("buyer-province-empty-kotli", always("Punjab"))
    text = report("dev", {"Fake": summary([wrong, wrong])}, 7, ["aaaa1111"], "2026-12-27", 2)
    assert text.count("buyer-province-empty-kotli") == 1 and "| Punjab | 2 of 2 |" in text


def test_report_tells_when_the_prompt_was_changed_after_the_hidden_set():
    text = report("hidden", {"Fake": summary([steps("unit-kg-for-laptops", always(None))])}, 7, ["aaaa1111", "bbbb2222"], "2026-12-27", 1)
    assert "changed" in text and "2 versions" in text


# ---- Asking and saving

MESSAGES = [("system", "s"), ("human", '{"facts": {}}')]


def recorder(model, saved=None):
    return Recorder("Fake", model, {} if saved is None else saved, save=lambda: None, pause=0)


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """No test really waits. The seconds are written down here."""
    seconds = []
    monkeypatch.setattr(run.time, "sleep", seconds.append)
    return seconds


def test_a_saved_answer_is_not_asked_again():
    saved, model = {}, always("x")
    first = recorder(model, saved)
    assert first.invoke(MESSAGES) == recorder(model, saved).invoke(MESSAGES) == Choice(value="x", reason="Because.")
    assert model.calls == 1


def test_each_run_and_each_prompt_is_asked_again():
    model = always("x")
    r = recorder(model)
    r.invoke(MESSAGES)
    r.run = 2
    r.invoke(MESSAGES)
    r.invoke([("system", "new prompt"), MESSAGES[1]])
    assert model.calls == 3


def test_a_new_model_is_asked_again_even_with_the_same_prompt(monkeypatch):
    saved, model = {}, always("x")
    r = recorder(model, saved)
    r.name = "Groq"
    r.invoke(MESSAGES)
    before = version_id()
    monkeypatch.setattr(ai, "GROQ_MODEL", "some/other-model")
    r.invoke(MESSAGES)
    assert model.calls == 2 and version_id() != before


def test_a_busy_model_is_asked_again_after_a_wait(waits):
    answers = iter([TimeoutError(), Choice(value="x", reason="r")])
    r = recorder(Fake(lambda _q: next(answers)))
    assert r.invoke(MESSAGES).value == "x" and r.stopped == ""
    assert max(waits) >= 20


def test_a_model_that_stays_down_stops_the_run_and_is_not_scored():
    saved = {}
    r = recorder(Fake(lambda _q: TimeoutError()), saved)
    with pytest.raises(RuntimeError):
        r.invoke(MESSAGES)
    assert "TimeoutError" in r.stopped and saved == {}
    calls = r.model.calls
    with pytest.raises(RuntimeError):  # and it is not asked, or waited for, again
        r.invoke(MESSAGES)
    assert r.model.calls == calls


def groq_error(kind, status, message):
    reply = httpx.Response(status, request=httpx.Request("POST", "https://example.test"))
    return getattr(groq, kind)(message, response=reply, body=None)


def gemini_error(status, message):
    """Gemini's library hides the number inside the cause."""
    error = ChatGoogleGenerativeAIError(message)
    error.__cause__ = ClientError(status, {"error": {"message": message}})
    return error


@pytest.mark.parametrize("error, problem", [
    (groq_error("RateLimitError", 429, "slow down"), "busy"),
    (groq_error("AuthenticationError", 401, "no"), "key"),
    (groq_error("BadRequestError", 400, "json_validate_failed"), "unreadable"),
    (groq_error("NotFoundError", 404, "no such model"), "refused"),
    (gemini_error(429, "RESOURCE_EXHAUSTED"), "busy"),
    (gemini_error(400, "API key not valid. Please pass a valid API key."), "key"),
    (gemini_error(404, "no such model"), "refused"),
    (ConnectionError(), "busy"),
    (ValueError("bad json"), "unreadable"),
])
def test_real_errors_are_understood(error, problem):
    assert run._problem(error) == problem


def test_a_wrong_key_stops_at_once(waits):
    model = Fake(lambda _q: gemini_error(400, "API key not valid."))
    r = recorder(model)
    with pytest.raises(RuntimeError):
        r.invoke(MESSAGES)
    assert model.calls == 1 and "key" in r.stopped and waits == [0]


def test_an_unreadable_answer_is_saved_as_unreadable():
    saved = {}
    r = recorder(Fake(lambda _q: ValueError("bad json")), saved)
    assert r.invoke(MESSAGES) is None and len(saved) == 1
    assert recorder(None, saved).invoke(MESSAGES) is None


# ---- The command

@pytest.fixture
def command(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    monkeypatch.setattr(run, "PAUSES", {})
    monkeypatch.setattr(run, "load_dotenv", lambda *_: None)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    def start(model, *args):
        monkeypatch.setattr(ai, "get_models", lambda: [("Fake", model)] if model else [])
        return run.main(list(args))
    return start


def careful(question):
    """Answers a few easy ones and is not sure about the rest."""
    typed, allowed = str(question["facts"]["typed value"]), question["allowed answers"]
    return Choice(value={"KPK": "Khyber Pakhtunkhwa", "Kilogram": "KG"}.get(typed) if len(allowed) > 0 else None, reason="r")


def test_no_key_gives_one_clear_line(command, capsys):
    assert command(None, "dev") == 2
    assert ".env" in capsys.readouterr().out


def test_hidden_set_needs_the_practice_set_first(command, capsys):
    model = Fake(careful)
    assert command(model, "hidden") == 2 and model.calls == 0
    assert "evals.run dev" in capsys.readouterr().out


def test_practice_then_hidden(command, tmp_path, capsys):
    model = Fake(careful)
    assert command(model, "dev", "--repeats", "2") == 0
    assert model.calls == 22  # 11 questions, 2 times
    assert command(model, "hidden", "--repeats", "2") == 0
    assert model.calls == 22 + 28
    data = json.loads((tmp_path / "dev.json").read_text(encoding="utf-8"))
    assert data["prompts"] == [version_id()] and data["finished"] == version_id()
    assert data["scores"]["Fake"]["silent_every_time"] == 4 and data["scores"]["Fake"]["right_every_time"] == 2
    assert "2 of 7" in (tmp_path / "dev.md").read_text(encoding="utf-8")
    command(model, "dev", "--repeats", "2")
    assert model.calls == 50  # everything was saved


def test_stopped_run_continues_where_it_was(command, tmp_path, capsys):
    left = [5]

    def tired(question):
        left[0] -= 1
        return careful(question) if left[0] >= 0 else TimeoutError()

    assert command(Fake(tired), "dev", "--repeats", "1") == 1
    assert "same command" in capsys.readouterr().out and not (tmp_path / "dev.md").exists()
    model = Fake(careful)
    assert command(model, "dev", "--repeats", "1") == 0 and model.calls == 6


def test_changed_prompt_after_the_hidden_set_is_written_down(command, tmp_path, monkeypatch):
    command(Fake(careful), "dev", "--repeats", "1")
    command(Fake(careful), "hidden", "--repeats", "1")
    monkeypatch.setattr(ai, "INSTRUCTIONS", "Something new.")
    assert command(Fake(careful), "hidden", "--repeats", "1") == 2  # practice first, with the new prompt
    command(Fake(careful), "dev", "--repeats", "1")
    command(Fake(careful), "hidden", "--repeats", "1")
    assert "2 versions" in (tmp_path / "hidden.md").read_text(encoding="utf-8")


def test_langsmith_problem_does_not_lose_the_results(command, tmp_path, monkeypatch, capsys):
    def broken(*_args):
        raise ConnectionError

    monkeypatch.setattr(run, "send_to_langsmith", broken)
    monkeypatch.setattr(run, "tracing", lambda _on: run.tracing_context(enabled=False))
    monkeypatch.setenv("LANGSMITH_API_KEY", "fake")
    assert command(Fake(careful), "dev", "--repeats", "1") == 0
    assert (tmp_path / "dev.md").exists() and "LangSmith" in capsys.readouterr().out


def test_langsmith_gets_one_question_for_each_invoice():
    """send_to_langsmith finds an answer by invoice and run, so an invoice may ask the AI only one question."""
    for case_id in CASES:
        assert sum(s.asked_ai for s in steps(case_id, always(None))) <= 1


def test_langsmith_scores():
    inputs = {"allowed answers": ["KG", "Liter"]}
    assert run.correct({"value": None}, {"answer": None}) and not run.correct({"value": "KG"}, {"answer": None})
    assert run.wrong_suggestion(inputs, {"value": "KG"}, {"answer": "Liter"})
    assert not run.wrong_suggestion(inputs, {"value": None}, {"answer": "Liter"})
    assert not run.wrong_suggestion(inputs, {"value": "box"}, {"answer": "Liter"})  # the app throws it away


# ---- Privacy

def test_command_line_never_traces_an_invoice(tmp_path, monkeypatch, invoice):
    from fbr_fixer.__main__ import main

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    traced = []

    class Model:
        def invoke(self, _messages):
            traced.append(tracing_is_enabled())
            return Choice(value="Sindh", reason="r")

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Model())])
    monkeypatch.setattr("builtins.input", lambda _="": "a")
    path = tmp_path / "i.json"
    path.write_text(json.dumps(invoice | {"sellerProvince": "Karachi"}), encoding="utf-8")
    assert main([str(path), "--fix"]) == 0 and traced == [False]
