"""Improve prompt: the user's words stay, assumptions are marked and never become facts."""

from __future__ import annotations

import pytest

from app.schemas.nlp import RequirementItem
from app.services.llm.base import LLMError, LLMResult
from app.services.nlp import prompt_improver
from app.services.nlp.autocomplete import derive_title
from app.services.nlp.prompt_improver import PromptDetail, PromptDraft, PromptQuestion, build_prompt
from app.services.nlp.provenance import (
    is_marked,
    open_questions,
    stated_text,
    without_open_questions,
)

VAGUE = "I want to open a coffee shop"
RESULT = LLMResult(text="{}", model="fake-model", tokens_in=50, tokens_out=50)


def draft() -> PromptDraft:
    return PromptDraft(
        details=[
            PromptDetail(area="problem", text="Open a coffee shop.", basis="stated"),
            PromptDetail(area="functional", text="Baristas take orders at the counter (assumption)"),
            PromptDetail(area="functional", text="baristas take orders at the counter."),
            # claimed as the user's words, but the user never said it
            PromptDetail(area="non_functional", text="Drinks are served within 5 minutes", basis="stated"),
            PromptDetail(area="problem", text="The coffee shop opens with 40 seats", basis="stated"),
        ],
        questions=[PromptQuestion(area="money", question="What is your opening budget?", why="It sets the size.")],
    )


def test_the_users_sentence_stays_and_assumptions_are_marked():
    out = build_prompt(VAGUE, draft())
    assert out.prompt.startswith(VAGUE + "\n\n")
    assert "- Open a coffee shop\n" in out.prompt
    assert out.prompt.count("Baristas take orders at the counter (assumption)") == 1
    # a claim the user's text does not carry, or a number they never wrote, is an assumption
    assert "Drinks are served within 5 minutes (assumption)" in out.prompt
    assert "opens with 40 seats (assumption)" in out.prompt
    areas = {a["key"]: a for a in out.areas}
    assert (areas["problem"]["stated"], areas["problem"]["assumed"]) == (1, 1)
    assert (areas["market"]["stated"], areas["market"]["assumed"]) == (0, 0)
    assert open_questions(out.prompt) == ["What is your opening budget?"]


def test_stated_text_keeps_only_what_the_user_said_or_confirmed():
    text = build_prompt(VAGUE, draft()).prompt
    assert stated_text(text) == f"{VAGUE}\n\nProblem and goal\n- Open a coffee shop"
    # the user removes a mark to confirm it, and answers a question
    confirmed = text.replace("within 5 minutes (assumption)", "within 5 minutes")
    assert "Drinks are served within 5 minutes" in stated_text(confirmed)
    # a rewrite to prose keeps the marks: only the marked sentence goes
    prose = "I sell coffee. We open at 7 (assumption). Students are the main guests."
    assert stated_text(prose) == "I sell coffee. Students are the main guests."


def test_text_without_marks_is_left_alone():
    text = "A tutoring app.\n\n- find tutors\n- book sessions"
    assert not is_marked(text)
    assert stated_text(text) == text


def test_text_after_the_open_questions_survives():
    # the clarify card appends the user's answers at the end of the idea
    text = f"{VAGUE}\n\nOpen questions\n- What is your budget?\n\nWhere will it launch first?\nLahore"
    assert without_open_questions(text) == f"{VAGUE}\n\nWhere will it launch first?\nLahore"
    assert "Lahore" in stated_text(text)


def test_improving_again_does_not_stack_sections_or_promote_assumptions():
    first = build_prompt(VAGUE, draft()).prompt
    again = build_prompt(first, PromptDraft(details=[
        PromptDetail(area="functional", text="Baristas take orders at the counter", basis="stated")])).prompt
    assert again == (f"{VAGUE}\n\nProblem and goal\n- Open a coffee shop\n\n"
                     "Functional requirements\n- Baristas take orders at the counter (assumption)")


def test_improving_again_keeps_the_lines_the_user_confirmed():
    confirmed = build_prompt(VAGUE, draft()).prompt.replace("within 5 minutes (assumption)", "within 5 minutes")
    again = build_prompt(confirmed, PromptDraft(details=[PromptDetail(area="users", text="Office workers")])).prompt
    assert "Non-functional requirements\n- Drinks are served within 5 minutes\n" in again + "\n"
    assert "Baristas take orders" not in again


def test_title_comes_from_the_idea_not_from_a_heading():
    assert derive_title(build_prompt("coffee shop", draft()).prompt) == "Coffee shop"


# ---------------------------------------------------------------- API


@pytest.fixture
def fake_draft(monkeypatch):
    seen: list[str] = []

    def generate(_provider, messages, schema, **_kwargs):
        assert schema is PromptDraft
        seen.extend(m.content for m in messages)
        return draft(), RESULT

    monkeypatch.setattr(prompt_improver, "get_llm", lambda: None)
    monkeypatch.setattr(prompt_improver, "generate_json", generate)
    return seen


def test_improve_prompt_endpoint(client, auth, fake_draft):
    r = client.post("/projects/improve-prompt", headers=auth, json={
        "idea_text": VAGUE, "expertise": "non_technical", "location": "Lahore, Pakistan"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["prompt"].startswith(VAGUE)
    assert len(body["areas"]) == 11
    assert body["questions"][0]["area_label"] == "Pricing and costs"
    assert any("Lahore, Pakistan" in m for m in fake_draft)
    assert any("not technical" in m for m in fake_draft)
    assert client.get("/projects", headers=auth).json() == []  # nothing is stored


@pytest.mark.parametrize(("category", "has_place"), [("business", True), ("technology", True), ("software", False)])
def test_the_place_an_idea_needs_is_part_of_the_prompt_except_for_software(category, has_place, client, auth, monkeypatch):
    seen: list[str] = []

    def generate(_provider, messages, _schema, **_kwargs):
        seen.append(messages[0].content)
        return PromptDraft(details=[
            PromptDetail(area="problem", text="Teach special children"),
            PromptDetail(area="place", text="Rents a whole building; no incubator is needed")]), RESULT

    monkeypatch.setattr(prompt_improver, "get_llm", lambda: None)
    monkeypatch.setattr(prompt_improver, "generate_json", generate)
    body = client.post("/projects/improve-prompt", headers=auth, json={
        "idea_text": "I want to create a school", "category": category}).json()
    assert ("Place it needs\n- Rents a whole building; no incubator is needed (assumption)" in body["prompt"]) is has_place
    assert ("place" in {a["key"] for a in body["areas"]}) is has_place
    assert ("whether an incubator or\n  coworking space helps it" in seen[0]) is has_place and "{place}" not in seen[0]


def test_improve_prompt_needs_sign_in_and_text(client, auth):
    assert client.post("/projects/improve-prompt", json={"idea_text": VAGUE}).status_code == 401
    assert client.post("/projects/improve-prompt", json={"idea_text": "   "}, headers=auth).status_code == 422


def test_model_failure_is_a_clear_503(client, auth, monkeypatch):
    def fail(*_args, **_kwargs):
        raise LLMError("groq says no: secret detail")

    monkeypatch.setattr(prompt_improver, "improve_prompt", fail)
    r = client.post("/projects/improve-prompt", json={"idea_text": VAGUE}, headers=auth)
    assert r.status_code == 503
    assert "Your text is unchanged" in r.json()["detail"] and "secret" not in r.json()["detail"]


# ---------------------------------------------------------------- through the pipeline


def test_technical_project_does_not_present_assumptions_as_extracted(client, auth, fake_llm):
    fake_llm.requirements = [
        RequirementItem(req_type="functional", description="Open a coffee shop", priority="must"),
        RequirementItem(req_type="non_functional", description="Drinks are served within 5 minutes", priority="must"),
    ]
    project = client.post("/projects", headers=auth, json={
        "title": "Coffee shop", "idea_text": build_prompt(VAGUE, draft()).prompt}).json()
    assert client.post(f"/projects/{project['id']}/understand", headers=auth).status_code == 202
    rows = {r["description"]: r for r in client.get(f"/projects/{project['id']}", headers=auth).json()["requirements"]}
    assert rows["Open a coffee shop"]["source"] == "extracted"
    assert rows["Open a coffee shop"]["priority"] == "must"
    assumed = rows["Drinks are served within 5 minutes"]
    assert (assumed["source"], assumed["priority"]) == ("ai_suggestion", "should")


def test_non_technical_project_keeps_the_words_apart_from_the_assumptions(client, auth, fake_llm):
    project = client.post("/projects", headers=auth, json={
        "expertise": "non_technical", "idea_text": build_prompt(VAGUE, draft()).prompt}).json()
    assert project["title"] == VAGUE
    assert client.post(f"/projects/{project['id']}/understand", headers=auth).status_code == 202
    detail = client.get(f"/projects/{project['id']}", headers=auth).json()
    words = detail["version"]["structured_idea"]["user_text"]
    assert words.startswith(VAGUE) and "assumption" not in words and "5 minutes" not in words
    assert detail["title"] == "Campus Tutor Match"  # still renamed by IdeaForm
    # the assumptions reach the specification writer as the working spec, not as the user's words
    spec = fake_llm.autocomplete_context[0]["current_spec"]
    assert "Drinks are served within 5 minutes (assumption)" in spec and "opening budget" not in spec
