"""The agent: check -> find_cause -> suggest -> person_decides -> apply_fix -> check again.

The graph pauses at person_decides, and nothing in the invoice changes before the person replies.
It stops when the invoice passes, the person rejects, or one error is still there after 3 tries.
"""

from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .checker import MAX_TEXT, UnsupportedInvoice, bad_number_field, is_too_long, validate
from .fixes import Fix, apply_fix, plain, propose
from .rulebook import find_rule, load_reference
from .totals import TOTAL, wrong_total

GROUPED = ("0013", "0046", "0052", "0099")  # sale type, rate and unit: one answer can be right for many items
MAX_TRIES = 3  # for the same error, so an invoice with many different errors can still be fixed

Proposer = Callable[[dict, str, int | None], Fix | None]


class State(TypedDict, total=False):
    # Only plain values are kept here, because LangGraph saves the state at every step.
    invoice: dict
    response: dict | None  # the checker's last reply
    error: dict | None  # code, item, field of the error being fixed
    proposal: dict | None  # old, new, reason, by
    decision: dict | None
    history: list[dict]
    tries: dict[str, int]  # how many fixes were applied for each error
    status: str  # "running", "passed", "handed_over" or "unsupported"
    message: str


def build_graph(ai_propose: Proposer | None = None, checkpointer=None):
    """Build the agent. ai_propose works like fixes.propose, and is only called for the AI error codes."""

    def suggest(state: State) -> State:
        code, item = state["error"]["code"], state["error"]["item"]
        proposer = {"code": propose, "ai": ai_propose}.get(find_rule(code).fixer)
        fix = proposer(state["invoice"], code, item) if proposer else None
        if fix is None:
            return {"proposal": None}
        return {
            "proposal": {"old": fix.old, "new": fix.new, "reason": fix.reason, "by": fix.by},
            "error": state["error"] | {"field": fix.path[-1]},
        }

    graph = StateGraph(State)
    graph.add_node("check", check)
    graph.add_node("find_cause", find_cause)
    graph.add_node("suggest", suggest)
    graph.add_node("person_decides", person_decides)
    graph.add_node("apply_fix", apply_decision)
    graph.add_edge(START, "check")
    graph.add_conditional_edges("check", _if_running("find_cause"), ["find_cause", END])
    graph.add_conditional_edges("find_cause", _if_running("suggest"), ["suggest", END])
    graph.add_edge("suggest", "person_decides")
    graph.add_conditional_edges("person_decides", _if_running("apply_fix"), ["apply_fix", END])
    graph.add_edge("apply_fix", "check")
    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def question(result: dict) -> dict | None:
    """What the graph is asking the person now, or None when it has finished."""
    waiting = result.get("__interrupt__")
    return waiting[0].value if waiting else None


def _if_running(next_node: str):
    return lambda state: next_node if state["status"] == "running" else END


def check(state: State) -> State:
    base = {"history": state.get("history") or [], "tries": state.get("tries") or {}}
    try:
        response = validate(state["invoice"])
    except UnsupportedInvoice as error:
        return base | {"response": None, "status": "unsupported", "message": str(error)}
    passed = response["validationResponse"]["status"] == "Valid" and not wrong_total(state["invoice"], base["history"])
    return base | {
        "response": response,
        "status": "passed" if passed else "running",
        "message": "The invoice passes the simulated FBR check." if passed else "",
    }


def find_cause(state: State) -> State:
    body = state["response"]["validationResponse"]
    if body["invoiceStatuses"] is None:
        code, item = body["errorCode"], None
    else:
        bad = next((s for s in body["invoiceStatuses"] if s["errorCode"]), None)
        code, item = (bad["errorCode"], int(bad["itemSNo"])) if bad else (TOTAL, wrong_total(state["invoice"], state["history"]))

    rule = find_rule(code)
    if rule is None:  # FBR added or changed a code and our rule book is old, so nobody should guess
        return {"status": "handed_over", "message": f"Error {code} is not in the rule book, so a person must check it."}
    if state["tries"].get(_key(code, item), 0) >= MAX_TRIES:
        return {"status": "handed_over", "message": f"Error {code} is still there after {MAX_TRIES} tries."}

    field = rule.field
    if code == "0300":
        field = bad_number_field(state["invoice"]["items"][item - 1])
    elif code == "0052" and state["invoice"]["items"][item - 1]["hsCode"] not in list(load_reference()["products"]):  # a list, because an odd file can hold any value here
        field = "hsCode"  # the product code itself is unknown, so a new sale type cannot help
    return {"error": {"code": code, "item": item, "field": field}}


def person_decides(state: State) -> State:
    error, proposal = state["error"], state["proposal"]
    rule = find_rule(error["code"])
    ask = error | {"kind": "approve" if proposal else "answer", "message": rule.message, "meaning": rule.meaning}
    ask |= proposal or {"old": _current(state["invoice"], error)}
    ask["same"] = _same_mistake(state)

    reply = interrupt(ask)
    while problem := _problem(reply, ask):
        reply = interrupt(ask | {"problem": problem})

    if reply["action"] == "reject":
        record = error | {"old": ask["old"], "new": None, "by": "person", "reason": "", "decision": "reject"}
        return {
            "history": state["history"] + [record],
            "status": "handed_over",
            "message": "The fix was rejected, so a person takes over.",
        }
    items = ask["same"] if reply.get("all") else [error["item"]]
    if reply["action"] == "approve":
        return {"decision": proposal | {"decision": "approve", "items": items}}
    typed = {"old": ask["old"], "new": reply["value"], "reason": "Typed by a person.", "by": "person"}
    return {"decision": typed | {"decision": "answer", "items": items}}


def apply_decision(state: State) -> State:
    decision = dict(state["decision"])
    invoice, history, tries = state["invoice"], list(state["history"]), dict(state["tries"])
    for item in decision.pop("items"):
        error = state["error"] | {"item": item}
        path = (error["field"],) if item is None else ("items", item - 1, error["field"])
        old = decision["old"] if item == state["error"]["item"] else _current(invoice, error)
        invoice = apply_fix(invoice, Fix(path, old, decision["new"], decision["reason"], decision["by"]))
        history.append(error | decision | {"old": old})
        key = _key(error["code"], item)
        tries[key] = tries.get(key, 0) + 1
    return {
        "invoice": invoice,
        "history": history,
        "tries": tries,
        "error": None,
        "proposal": None,
        "decision": None,
    }


def _key(code: str, item: int | None) -> str:
    return f"{code}:{item or 'invoice'}"


def _same_mistake(state: State) -> list[int]:
    """Numbers of all items that one answer can fix, or an empty list when it is only this item."""
    error, items = state["error"], state["invoice"].get("items")
    if error["code"] not in GROUPED or error["field"] == "hsCode":
        return []

    def alike(item: dict) -> list[str]:
        return [plain(item.get(field)) for field in ("hsCode", "uoM", "saleType", "rate")]

    this = alike(items[error["item"] - 1])
    statuses = state["response"]["validationResponse"]["invoiceStatuses"]
    same = [number for number, (item, status) in enumerate(zip(items, statuses), start=1)
            if status["errorCode"] == error["code"] and alike(item) == this]
    return same if len(same) > 1 else []


def _current(invoice: dict, error: dict) -> Any:
    holder = invoice if error["item"] is None else invoice["items"][error["item"] - 1]
    return holder.get(error["field"])


def _problem(reply: Any, ask: dict) -> str | None:
    """Why the person's reply cannot be used, or None when it is clear."""
    action, suggested = reply.get("action") if isinstance(reply, dict) else None, ask["kind"] == "approve"
    if action in ("approve", "answer") and reply.get("all") and not ask["same"]:
        return "No other item has the same mistake."
    if action == "reject" or (action == "approve" and suggested):
        return None
    if action == "approve":
        return "There is no suggestion to approve. Please type the correct value or reject."
    if action == "answer":
        value = reply.get("value")
        if value is None or (isinstance(value, str) and not value.strip()):
            return "Please type a value."
        return f"Please type at most {MAX_TEXT} characters." if is_too_long(value) else None
    return "Please approve, reject or type a value."
