"""The page is served, and serving it did not shadow the API.

Mounting static files at `/` would make every route declared after the mount unreachable -
a one-character difference that would take `/health` and `/chat` down while the page
itself kept working. These tests are cheap insurance against exactly that.
"""

from fastapi.testclient import TestClient

from carbon_r import main

client = TestClient(main.app)


def test_the_page_is_served_at_the_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Carbon R</title>" in response.text


def test_the_page_assets_are_served():
    for path, content_type in (
        ("/static/app.css", "text/css"),
        ("/static/app.js", "javascript"),
        ("/static/render.js", "javascript"),
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert content_type in response.headers["content-type"], path


def test_mounting_the_page_did_not_shadow_the_api():
    assert client.get("/health").status_code == 200
    assert client.post("/chat", json={}).status_code == 422  # validated, not 404


def test_the_page_renders_figures_rather_than_parsing_the_reply():
    """A guard on the rule, not on the markup.

    The UI must take its numbers from the structured `figures` field. If someone ever
    reaches for `reply` to find a number, this is the test that should start looking wrong.
    """
    renderer = client.get("/static/render.js").text
    assert "final.figures" in renderer
    assert "figure.kg_co2e" in renderer
    # No regex hunting for digits in the model's prose, and no float round-trip.
    for script in (renderer, client.get("/static/app.js").text):
        assert "reply.match" not in script
        assert "parseFloat" not in script
        assert "Number(" not in script


def test_the_page_shows_every_part_of_a_citation():
    """Factor, unit, publisher, both years, source, page, jurisdiction, verification, caveats."""
    renderer = client.get("/static/render.js").text
    for field in (
        "f.factor",
        "f.unit",
        "f.publisher",
        "f.year_used",
        "f.year_requested",
        "f.source_document",
        "f.source_page",
        "f.jurisdiction",
        "f.verified",
        "f.substitution_note",
        "f.source_url",
        "required_disclosures",
    ):
        assert field in renderer, field


def test_the_audit_line_states_what_the_audit_found():
    """The old page printed the pass sentence even under a failed audit."""
    renderer = client.get("/static/render.js").text
    assert "Figure audit passed" in renderer
    assert "Figure audit failed" in renderer


def test_the_page_and_its_assets_are_always_revalidated():
    # No build step means no hashed filenames: without no-cache an edit can stay invisible.
    for path in ("/", "/app", "/static/app.css", "/static/landing.js"):
        assert client.get(path).headers["cache-control"] == "no-cache", path


def test_a_question_does_not_need_a_document():
    """The composer is always there; attaching a document is optional.

    The page used to hide the question until a file was uploaded, though /chat has always
    answered without one (methodology questions need none).
    """
    page = client.get("/app").text
    assert 'id="question"' in page
    assert 'id="attach"' in page
    assert "hidden" not in page.split('id="composer"')[1].split(">")[0]


def test_a_failed_audit_stays_visible_when_folded_away():
    """The audit findings sit in a closed activity panel; their count must not.

    Folding the red notices into the panel is a layout choice. Hiding that the audit failed
    would not be: the closed summary carries the number of flags.
    """
    renderer = client.get("/static/render.js").text
    script = client.get("/static/app.js").text
    assert "unverified_figures" in renderer
    assert "unverified_quotes" in renderer
    assert "audit flag" in script
    assert "activity-flags" in script


def test_a_flagged_reply_is_shown_with_its_warning_above_it():
    """Follow-up 1 (Part B 2b): the warning is not only a count in a closed panel."""
    renderer = client.get("/static/render.js").text
    answer = renderer.split("export function renderAnswer")[1].split("export function")[0]
    assert "final.warnings" in answer
    assert answer.index("final.warnings") < answer.index("class: 'reply'")
    assert "unsupported_hand_verification" in renderer and "no_results_unstated" in renderer


def test_the_no_figure_note_shows_only_where_a_figure_was_expected():
    renderer = client.get("/static/render.js").text
    activity = renderer.split("export function renderActivity")[1].split("export function")[0]
    note = activity.index("No figure was calculated")
    condition = activity.rindex("if (", 0, note)
    assert "final.figure_expected" in activity[condition:note]


# The same two cases, run: the page's own renderActivity in Node with a minimal DOM, so the
# condition is exercised and not only read. Skipped where Node is not installed.
_DOM_SHIM = """
class Node { constructor(tag) { this.tag = tag; this.children = []; this.textContent = ''; }
  append(c) { this.children.push(c); } setAttribute() {} set className(v) {} }
globalThis.document = { createElement: (t) => new Node(t),
  createTextNode: (t) => Object.assign(new Node('#text'), { textContent: t }) };
const text = (n) => (n.textContent || '') + n.children.map(text).join('');
const { renderActivity } = await import(process.argv[1]);
const final = JSON.parse(process.argv[2]);
console.log(JSON.stringify(renderActivity(final).nodes.map(text)));
"""


def _activity_text(final: dict) -> str:
    import json
    import shutil
    import subprocess

    import pytest

    from carbon_r.config import PROJECT_ROOT

    node = shutil.which("node")
    if node is None:
        pytest.skip("needs node")
    script = PROJECT_ROOT / "src" / "carbon_r" / "static" / "render.js"
    result = subprocess.run(
        [node, "--input-type=module", "-e", _DOM_SHIM, "--", script.as_uri(), json.dumps(final)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return " ".join(json.loads(result.stdout.splitlines()[-1]))


_PLAIN = {"figures": [], "stopped_reason": "completed", "tool_calls": [],
          "unverified_figures": [], "unverified_quotes": []}  # fmt: skip


def test_a_plain_question_shows_no_no_figure_note():
    assert "No figure was calculated" not in _activity_text(_PLAIN | {"figure_expected": False})


def test_a_question_that_expected_a_figure_shows_the_note():
    assert "No figure was calculated" in _activity_text(_PLAIN | {"figure_expected": True})


# --- one statement of each thing per turn ---------------------------------------------------

_ANSWER_SHIM = _DOM_SHIM.replace("{ renderActivity }", "{ renderAnswer }").replace(
    "renderActivity(final).nodes.map(text)", "renderAnswer(final).map(text)"
)

SENTENCE = "These figures are estimates and are not assured."
TAX = "Direct (Scope 1) emissions of 2.524 tCO2e are below the threshold."
REPORT = {
    "company_name": "Example Cafe Pte Ltd",
    "period_start": "2025-01-01",
    "period_end": "2025-01-31",
    "total_kg_co2e": "5654.289",
    "total_tonnes_co2e": "5.654289",
    "kg_co2e_by_scope": {"1": "2523.915", "2": "3130.374"},
    "line_count": 3,
    "tax_note": TAX,
    "saved": True,
    "report_id": 1,
    "required_disclosures": [SENTENCE],
    "pdf_url": "/report/sess_x.pdf",
}
ANSWERS = {
    "answers": [
        {"question_id": "scope1", "question": "Scope 1?", "status": "answered",
         "answer": "2,523.915 kg CO2e (2.524 t); 2 lines.", "report_lines": [2, 3],
         "peer_examples": []},
        {"question_id": "carbon_tax", "question": "Carbon tax?", "status": "answered",
         "answer": TAX, "report_lines": [2], "peer_examples": []},
        {"question_id": "target", "question": "Target?", "status": "needs_input",
         "answer": "Your company's decision.", "report_lines": [], "peer_examples": []},
    ],
    "needs_input": ["target"],
    "required_disclosures": [SENTENCE],
}  # fmt: skip
FIGURE = {
    "kg_co2e": "5654.289", "tonnes_co2e": "5.654289", "derivation": "d", "lines": [],
    "scopes": [1, 2], "methods": [], "gas_bases": [], "kg_co2e_by_scope": {},
    "document_ids": ["doc_1"], "required_disclosures": [SENTENCE],
}  # fmt: skip


def _answer_text(final: dict) -> str:
    import json
    import shutil
    import subprocess

    import pytest

    from carbon_r.config import PROJECT_ROOT

    node = shutil.which("node")
    if node is None:
        pytest.skip("needs node")
    script = PROJECT_ROOT / "src" / "carbon_r" / "static" / "render.js"
    result = subprocess.run(
        [node, "--input-type=module", "-e", _ANSWER_SHIM, "--", script.as_uri(), json.dumps(final)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return " | ".join(json.loads(result.stdout.splitlines()[-1]))


_TURN = {"figures": [], "stopped_reason": "completed", "tool_calls": [], "reply": "",
         "unverified_figures": [], "unverified_quotes": [], "warnings": []}  # fmt: skip


def test_a_report_with_answers_says_the_disclosures_and_the_tax_note_once():
    text = _answer_text(_TURN | {"report": REPORT, "questionnaire": ANSWERS})
    assert text.count(SENTENCE) == 1  # not once in the report and again under the answers
    assert text.count(TAX) == 1  # the questionnaire answers it; the report block does not
    assert "Yours to fill in: Reduction target" in text


def test_a_report_alone_shows_its_tax_note_and_disclosures():
    text = _answer_text(_TURN | {"report": REPORT})
    assert text.count(SENTENCE) == 1 and text.count(TAX) == 1
    assert "5,654.289 kg CO2e in total" in text and "2025-01-01 to 2025-01-31" in text


def test_a_report_built_from_the_figure_above_does_not_repeat_its_total():
    text = _answer_text(_TURN | {"figures": [FIGURE], "report": REPORT, "questionnaire": ANSWERS})
    assert text.count(SENTENCE) == 1  # the figure's; neither later block adds it
    assert text.count("5,654.289") == 1  # the figure's headline, not the report's again
    assert "Built from the figure above: 3 line(s)" in text


def test_a_disclosure_only_the_report_has_is_still_shown_once():
    """A report pools several calculations, so it can carry a sentence the one figure above
    does not. Hiding the whole list because a figure was shown would lose it."""
    extra = "Another calculation in this report used a non-Singapore factor."
    report = REPORT | {"required_disclosures": [SENTENCE, extra]}
    text = _answer_text(_TURN | {"figures": [FIGURE], "report": report})
    assert text.count(SENTENCE) == 1 and text.count(extra) == 1


def test_two_figures_with_the_same_caveat_say_it_once():
    text = _answer_text(_TURN | {"figures": [FIGURE, FIGURE | {"kg_co2e": "1.0"}]})
    assert text.count(SENTENCE) == 1


def test_the_models_prose_is_folded_away_when_the_page_already_shows_the_record():
    reply = "Calculated 5,654.289 kg CO2e. " + SENTENCE
    folded = _answer_text(_TURN | {"figures": [FIGURE], "reply": reply})
    assert "The agent's written reply" in folded  # kept, but behind a fold


def test_a_reply_that_asks_the_user_something_stays_open():
    reply = "Which period should the report cover?"
    text = _answer_text(_TURN | {"figures": [FIGURE], "report": REPORT, "reply": reply})
    assert "The agent's written reply" not in text and reply in text


def test_a_warned_reply_stays_open():
    final = _TURN | {"figures": [FIGURE], "reply": "Total 9 kg.", "warnings": ["unverified 9"]}
    assert "The agent's written reply" not in _answer_text(final)


def test_a_plain_answer_with_no_figures_is_shown_as_written():
    text = _answer_text(_TURN | {"reply": "Scope 2 is purchased electricity."})
    assert "Scope 2 is purchased electricity." in text
    assert "The agent's written reply" not in text
