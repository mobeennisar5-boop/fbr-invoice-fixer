"""The screen: streamlit run app.py

All the work is done by the LangGraph flow in fbr_fixer/graph.py. This file only asks and shows.
Phases: start -> checking -> fix -> saving -> fix ... -> done or stopped.
"""

import json
import logging
import time
from functools import partial
from pathlib import Path

import streamlit as st
from langgraph.types import Command
from langsmith import tracing_context

from fbr_fixer import ai, screen
from fbr_fixer.ai import Visitor, ai_propose, choices_for
from fbr_fixer.checker import MAX_TEXT, match_allowed
from fbr_fixer.excel import ExcelProblem, read_excel, template, to_excel
from fbr_fixer.fixes import typed_value
from fbr_fixer.graph import build_graph, question
from fbr_fixer.notice import NOT_VERIFIED, fixed_name, to_json
from fbr_fixer.screen import Change
from fbr_fixer.totals import TOTAL

HERE = Path(__file__).parent
CONFIG = {"configurable": {"thread_id": "one-invoice"}}  # every visitor gets their own graph, so one name is enough
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXAMPLE, OWN, CODE = "Try an example", "Use my own file", "I have an error code"
ANOTHER = "Another value"
EXAMPLES = {  # name: (file, note, the mistakes to circle on the start screen)
    "Three mistakes": ("0005_date_province_and_unit", "Date, province and unit. Best one to start with.",
                       [(None, "invoiceDate"), (None, "buyerProvince"), (1, "uoM")]),
    "Empty province": ("0074_buyer_province_empty", "The AI works it out from the city.", [(None, "buyerProvince")]),
    "Laptops sold by KG": ("0099_kg_for_laptops", "The AI is not sure, so it asks you.", [(1, "uoM")]),
    "Tax on the wrong price": ("0102_tax_not_on_retail_price", "Fixed by plain arithmetic, without AI. The total too.", [(1, "salesTaxApplicable"), (1, "totalValues")]),
}
S = st.session_state


def main() -> None:
    st.set_page_config(page_title="FBR Invoice Fixer", page_icon=":material/receipt_long:", layout="wide")
    ai.load_keys(HERE / ".env")
    st.html(HERE / "style.css")
    for name, value in {"phase": "start", "step": 0, "example_name": next(iter(EXAMPLES)), "error": "", "open": False}.items():
        S.setdefault(name, value)
    if "visitor" not in S:
        S.visitor = Visitor(known_answers())

    st.html('<header class="bar"><b>FBR Invoice Fixer</b><span>Simulated FBR checker with fake invoices. '
            "Not connected to the real FBR.</span></header>")
    left, right = st.columns(2, gap="large")
    # The name changes at every step, so the slide-in animation plays again.
    with left, st.container(key=f"step_{'ab'[S.step % 2]}", gap="medium"):
        {"start": start_panel, "checking": start_panel, "fix": fix_panel, "saving": fix_panel,
         "done": done_panel, "stopped": stopped_panel}[S.phase]()
    with right:
        st.html(draw_sheet())
    with st.container(key="terms"), st.expander("Terms and privacy"):
        st.markdown(terms())
    if S.step:
        to_top()

    # The slow part comes last, so the person sees the "Checking" or "Approved" screen while it runs.
    if S.phase == "checking":
        run({"invoice": S.invoice}, new=True)
    elif S.phase == "saving":
        run(Command(resume=S.reply))


# ---- The flow

def run(send, new: bool = False) -> None:
    """Send the invoice or the person's reply to the graph, then show what it says."""
    began = time.monotonic()
    try:
        if new:
            S.ai_note = {}
            S.graph = build_graph(partial(ai_propose, report=partial(S.ai_note.__setitem__, "why"), visitor=S.visitor))
        S.ai_note.clear()
        S.result = invoke(send)
    except Exception:  # a strange uploaded file must not leave the visitor on a broken page
        logging.getLogger(__name__).exception("The flow failed")
        S.phase, S.error = "start", "Something went wrong with this invoice. Nothing was changed. Please try another one."
    else:
        S.phase = "fix" if question(S.result) else {"passed": "done"}.get(S.result["status"], "stopped")
        S.error = ""
    time.sleep(max(0.0, screen.PAUSE - (time.monotonic() - began)))
    S.step += 1
    S.open, S.pending = False, []
    st.rerun()


def invoke(send) -> dict:
    """Run the graph. A visitor's invoice never goes to LangSmith, even when tracing is on for this computer."""
    with tracing_context(enabled=False):
        return S.graph.invoke(send, CONFIG)


def check() -> None:
    S.error, S.from_excel = "", False
    if S.source == OWN:
        name = Path(S.file.name)
        try:
            if name.suffix.lower() == ".xlsx":
                S.invoice, S.from_excel = read_excel(S.file.getvalue()), True
            else:
                S.invoice = json.loads(S.file.getvalue().decode("utf-8-sig"))
        except ExcelProblem as problem:
            S.error = str(problem)
            return
        except (ValueError, RecursionError):  # broken JSON, broken text, or lists inside lists without end
            S.error = "This file is not proper JSON. Please choose another file."
            return
        S.file_name = name.stem
    else:
        S.file_name = EXAMPLES[S.example_name][0]
        S.invoice = load_example(S.file_name)
    S.phase = "checking"


def approve(every: bool = False) -> None:
    ask = question(S.result)
    save({"action": "approve", "all": every}, ask, ask["new"], ask["by"])


def save_own_value(every: bool = False) -> None:
    """The person picked or typed a value. An answer outside the allowed list is refused here, before it is used."""
    ask = question(S.result)
    picked = S.get(f"pick_{S.step}")
    value = picked if picked and picked != ANOTHER else typed_value(ask["field"], S.get(f"typed_{S.step}") or "")
    choices = choices_for(ask, S.result["invoice"])
    if value == "":
        S.error = "Choose a value first." if choices and picked != ANOTHER else "Type a value first."
        return
    if choices:
        allowed = match_allowed(value, choices)
        if allowed is None:
            S.error = f"The checker does not accept “{screen.show(value)}” here."
            return
        value = allowed
    save({"action": "answer", "value": value, "all": every}, ask, value, "person")


def keep() -> None:
    """The person says that the total is right as it is."""
    ask = question(S.result)
    save({"action": "answer", "value": ask["old"], "all": False}, ask, ask["old"], "person")


def save(reply: dict, ask: dict, new, by: str) -> None:
    """Remember the decision and what it changes, so it can be shown while the graph works."""
    def old(item):
        return S.result["invoice"]["items"][item - 1].get(ask["field"]) if reply["all"] else ask["old"]

    items = ask["same"] if reply["all"] else [ask["item"]]
    S.pending = [Change(item, ask["field"], old(item), new, by) for item in items if old(item) != new]
    S.reply, S.phase, S.error = reply, "saving", ""


def reject() -> None:
    S.result = invoke(Command(resume={"action": "reject"}))
    S.phase, S.error = "stopped", ""
    S.step += 1


def again() -> None:
    S.phase = "checking"


def restart() -> None:
    S.phase, S.error = "start", ""
    S.step += 1


# ---- The left side

def start_panel() -> None:
    busy = S.phase == "checking"
    st.html(screen.headline("Fix a rejected tax invoice, one mistake at a time",
                            "See what is wrong, read the suggested fix, and decide. Nothing changes until you approve it.", big=True))
    with st.container(key="choose", gap="small"):
        st.html("<h2>How do you want to start?</h2>")
        source = st.radio("Where the invoice comes from", [EXAMPLE, OWN, CODE], key="source", horizontal=True,
                          label_visibility="collapsed", disabled=busy)
        if source == EXAMPLE:
            names = list(EXAMPLES)
            S.example_name = st.radio("Example", names, key="example", index=names.index(S.example_name),
                                      captions=[note for _, note, _ in EXAMPLES.values()],
                                      label_visibility="collapsed", disabled=busy)
            ready = True
        elif source == CODE:
            with st.container(key="code_box", border=True):
                st.selectbox("Error code from FBR’s reply", screen.code_choices(), index=None, key="code", accept_new_options=True,
                             placeholder="Choose or type your code, such as 0052")
                st.html('<p class="soft">You do not need to upload anything. No AI is used here, and nothing is saved.</p>')
            return
        else:
            with st.container(key="own", border=True):
                file = st.file_uploader("Our Excel template, or a JSON file in FBR’s format", type=["xlsx", "json"], key="file", disabled=busy)
                with st.container(key="samples", horizontal=True, gap="small"):
                    st.download_button("Excel template", template_file(), file_name="invoice_template.xlsx", mime=EXCEL, key="template",
                                       icon=":material/download:", on_click="ignore", disabled=busy)
                    st.download_button("Sample JSON", sample_file(), file_name="sample_invoice.json", mime="application/json", key="sample",
                                       icon=":material/download:", on_click="ignore", disabled=busy)
                st.html('<p class="soft">No file yet? The template has a correct invoice to type over. The sample has three mistakes to fix.</p>')
                goes_to = "Parts of it may go to an outside AI service, so " if ai.is_on() else ""
                fake = st.toggle(f"**This is a fake invoice.** {goes_to}I will not use a real one.",
                                 key="fake", disabled=busy)
            ready = bool(file and fake)
    if busy:
        st.button("Checking", key="checking", type="primary", icon="spinner", disabled=True)
    else:
        st.button("Check this invoice", key="check", type="primary", on_click=check, disabled=not ready)
        if not ready:
            st.html('<p class="soft">Choose a file and switch on “This is a fake invoice” to continue.</p>')
    show_error()


def fix_panel() -> None:
    ask, busy = question(S.result), S.phase == "saving"
    choices = choices_for(ask, S.result["invoice"])
    st.html(screen.headline(*screen.heading(ask)))
    last = S.result["history"][-1] if S.result["history"] else None
    if last and ask["code"] != TOTAL and last["by"] == "person" and (last["item"], last["field"]) == (ask["item"], ask["field"]):
        st.html(screen_note(f"“{screen.show(last['new'])}” was not accepted.", "Please look at it again."))

    if ask["same"]:
        st.html(f'<p class="same"><b>Items {screen.item_numbers(ask["same"])} have the same mistake.</b> You can fix them together.</p>')

    if ask["kind"] == "approve":
        st.html(screen.suggestion(ask, choices))
        approved = busy and S.reply["action"] == "approve"
        with st.container(key="buttons", horizontal=True, gap="small"):
            if approved:
                st.button("Approved", key="saved", icon=":material/check:", disabled=True)
            elif ask["same"]:
                st.button(f"Approve for all {len(ask['same'])} items", key="approve_all", type="primary", on_click=approve, args=(True,), disabled=busy)
                st.button(f"Only item {ask['item']}", key="approve", on_click=approve, disabled=busy)
            else:
                st.button("Approve this change", key="approve", type="primary", on_click=approve, disabled=busy)
            keep_button(ask, busy)
            if choices != [ask["new"]]:  # with one allowed value there is nothing else to use
                st.button("Use a different value", key="toggle", on_click=lambda: S.update(open=not S.open), disabled=busy,
                          icon=":material/keyboard_arrow_down:", icon_position="right")
        # Always on the page, so opening and closing can be smooth. style.css hides it until the marker says "open".
        st.html(f'<i class="{"is-open" if S.open else "is-shut"}"></i>')
        if choices != [ask["new"]]:
            with st.container(key="other", border=True):
                own_value(ask, choices, busy)
    elif ask["code"] == "0091":
        st.html(screen_note("The extra tax is a real amount.", "The app will not remove money that someone typed. "
                                                               "Please stop here and check with the seller."))
    else:
        st.html(screen_note("No suggestion this time.", screen.no_suggestion(ask, S.ai_note.get("why", "")) + " Please decide."))
        with st.container(key="answer", border=True):
            own_value(ask, choices, busy)
        keep_button(ask, busy)
    st.button("Reject and stop", key="reject", type="tertiary", on_click=reject, disabled=busy)
    st.html(screen.so_far(changes_now(), S.get("pending") or []) or "<span></span>")


def keep_button(ask: dict, busy: bool) -> None:
    if ask["code"] == TOTAL:
        st.button(f"Keep {screen.show(ask['old'])}", key="keep", on_click=keep, disabled=busy)


def own_value(ask: dict, choices: list[str], busy: bool) -> None:
    """Let the person pick from the allowed list, or type a value when there is no list."""
    label = screen.LABELS[ask["field"]]
    picked = ANOTHER
    if len(choices) > 3:
        picked = st.selectbox(label, choices, index=None, key=f"pick_{S.step}", placeholder="Choose from the list", disabled=busy)
    elif choices:
        with st.container(key="picks"):
            picked = st.radio(label, [*choices, ANOTHER], index=None, key=f"pick_{S.step}", disabled=busy, width="stretch")
    if picked == ANOTHER:
        st.text_input("Type the value" if choices else label, key=f"typed_{S.step}", max_chars=MAX_TEXT, disabled=busy)
    if ask["field"] == "uoM":
        stays = "Every quantity stays as it is" if ask["same"] else f"The quantity stays {screen.escape(screen.show(quantity(ask)))}"
        st.html(f'<p class="soft">{stays}. If the new unit means something else, '
                "stop here and check with the seller.</p>")
    show_error()
    wait = busy or (picked is None and len(choices) <= 3)
    if busy and S.reply["action"] == "answer":
        st.button("Saved", key="saved", icon=":material/check:", disabled=True)
    elif ask["same"]:
        with st.container(key="save_buttons", horizontal=True, gap="small"):
            st.button(f"Use this for all {len(ask['same'])} items", key="save_all", type="primary", on_click=save_own_value, args=(True,), disabled=wait)
            st.button(f"Only item {ask['item']}", key="save", on_click=save_own_value, disabled=wait)
    else:
        st.button("Use this value", key="save", type="primary", on_click=save_own_value, disabled=wait)


def done_panel() -> None:
    changes = changes_now()
    if not changes:
        st.html(screen.headline("This invoice already passes the practice check", "Nothing was changed." if S.result["history"] else "There was nothing to fix."))
        st.html(screen_note(NOT_VERIFIED, "This is only a practice check."))
        kept_totals()
        st.button("Check another invoice", key="restart", type="primary", on_click=restart)
        return
    decided = "the change" if len(changes) == 1 else f"all {len(changes)} changes"
    st.html(screen.headline("This invoice now passes the practice check", f"You decided {decided}. Your original file is not changed."))
    st.html(screen_note(NOT_VERIFIED, "Do not send this file to the real FBR."))
    kept_totals()
    with st.container(key="buttons", horizontal=True, gap="small"):
        if S.from_excel:
            st.download_button("Download fixed Excel", to_excel(S.result["invoice"], changes), file_name=f"{fixed_name(S.file_name)}.xlsx",
                               mime=EXCEL, key="download_excel", type="primary", on_click="ignore")
        st.download_button("Download as JSON" if S.from_excel else "Download fixed invoice", to_json(S.result["invoice"]),
                           file_name=f"{fixed_name(S.file_name)}.json", mime="application/json", key="download", type="secondary" if S.from_excel else "primary", on_click="ignore")
        st.button("Check another invoice", key="restart", on_click=restart)
    st.html(screen.changes_table(changes))


def kept_totals() -> None:
    kept = [h["item"] for h in S.result["history"] if h["code"] == TOTAL and h["new"] == h["old"]]
    if kept:
        st.html(f'<p class="soft">You kept a total that is not the sales value plus the taxes: item {screen.item_numbers(kept)}.</p>')


def stopped_panel() -> None:
    result = S.result
    if result["status"] == "unsupported":
        st.html(screen.headline("The practice checker cannot check this invoice", result["message"]))
        st.button("Choose another invoice", key="restart", type="primary", on_click=restart)
        return
    rejected = bool(result["history"]) and result["history"][-1]["decision"] == "reject"
    why = "you stopped before the last question" if rejected and result["history"][-1]["code"] == TOTAL else "the invoice still has a mistake"
    st.html(screen.headline("You stopped before the end" if rejected else "A person needs to check this invoice",
                            ("" if rejected else result["message"] + " ")
                            + f"No file was saved, because {why}. Your original file is not changed."))
    with st.container(key="buttons", horizontal=True, gap="small"):
        st.button("Start this invoice again", key="again", type="primary", on_click=again)
        st.button("Choose another invoice", key="restart", on_click=restart)
    st.html(screen.changes_table(changes_now()) or "<span></span>")


# ---- The right side

def draw_sheet() -> str:
    phase = S.phase
    if phase in ("start", "checking"):
        if S.source == CODE:
            return screen.code_help(S.code) if S.get("code") else screen.empty_sheet("Choose your code, and the way to fix it will show here.")
        if S.source == OWN:
            return screen.empty_sheet("Your invoice will show here after the check.", checking=phase == "checking")
        file, _, mistakes = EXAMPLES[S.example_name]
        foot = "Checking the invoice." if phase == "checking" else "Red circles show what is wrong. You fix them one by one."
        return screen.sheet(load_example(file), wrong=mistakes, foot=foot, checking=phase == "checking")
    result = S.result
    if result["status"] == "unsupported":
        return screen.empty_sheet(result["message"])
    if phase == "done":
        return screen.sheet(result["invoice"], changes=changes_now(), stamp=True,
                            foot="Blue shows what you changed." if changes_now() else "Nothing had to change.")
    error = result.get("error")
    ask = question(result) if phase == "fix" else None
    same = ask["same"] if ask else []  # the person sees every item that one answer would change
    wrong = [(item, error["field"]) for item in same or [error["item"]]] if error and phase != "saving" else []
    foot = "The red circle is the mistake that is still there." if phase == "stopped" else \
        f"The red circles are the same mistake in {len(same)} items. Blue is already fixed." if same else \
        "The red circle is the mistake you are fixing now. Blue is already fixed."
    return screen.sheet(result["invoice"], wrong=wrong, changes=changes_now(), active=True, fresh=S.get("pending") or [], foot=foot)


def changes_now() -> list[Change]:
    """The fixes so far. A field with a question open is not fixed yet. A fix that is being saved is already shown."""
    error = S.result.get("error") if S.phase in ("fix", "saving", "stopped") else None
    asked = (error["item"], error["field"]) if error else None
    changes = [c for c in screen.changes_from(S.result["history"]) if c.place != asked]
    return changes + S.pending if S.phase == "saving" else changes


# ---- Small helpers

@st.cache_resource
def known_answers() -> dict:
    """AI answers for all visitors, so the same question is not asked twice. Empty again after a restart."""
    return {}


@st.cache_data
def terms() -> str:
    return (HERE / "TERMS.md").read_text(encoding="utf-8")


@st.cache_data
def template_file() -> bytes:
    return template()


@st.cache_data
def sample_file() -> bytes:
    return (HERE / "examples" / "0005_date_province_and_unit.json").read_bytes()


@st.cache_data
def load_example(name: str) -> dict:
    return json.loads((HERE / "examples" / f"{name}.json").read_text(encoding="utf-8"))


def quantity(ask: dict):
    return S.result["invoice"]["items"][ask["item"] - 1].get("quantity")


def screen_note(strong: str, text: str) -> str:
    return f'<div class="note"><b>{screen.escape(strong)}</b> {screen.escape(text)}</div>'


def show_error() -> None:
    if S.error:
        st.html(f'<p class="problem" role="alert">{screen.escape(S.error)}</p>')


def to_top() -> None:
    """After a new step, bring the top of the page back into view. It matters most on a phone."""
    st.html(f"<script>/* {S.step} */ document.querySelector('[data-testid=\"stMain\"]')?.scrollTo({{top: 0, behavior: 'smooth'}})</script>",
            unsafe_allow_javascript=True)


main()
