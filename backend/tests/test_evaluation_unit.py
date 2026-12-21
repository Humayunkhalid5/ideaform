"""Phase 3 logic that needs no database: schemas, evidence rules, agent calls, comparison."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import httpx

from app.models.evaluation import DIMENSIONS, Evaluation, EvaluationDimension
from app.models.project import ProjectRequirement, ProjectVersion
from app.schemas.evaluation import Claim, DimensionResult, Improvement, Risk, normalise_ids
from app.services.evaluation import evaluator
from app.services.evaluation.agent import evidence_label, verify_website
from app.services.evaluation.compare import compare, diff_lists, text_diff
from app.services.evaluation.evidence import (
    build_queries,
    format_block,
    number_passages,
    validate_dimension,
)
from app.services.knowledge.retrieval import Passage
from app.services.llm.groq import _fit_to_tpm, _retry_after
from tests.evaluation_fakes import SCORES, FakeEvalProvider


def _passage(n: int, source: uuid.UUID | None = None, content: str | None = None) -> Passage:
    return Passage(
        chunk_id=uuid.uuid4(), source_id=source or uuid.uuid4(), kb="A",
        content=content or f"Passage {n} about affordable tutors for students.",
        title=f"Source {n}", url=f"https://site{n}.example/page", publisher=None,
        source_type="web", published_at=None, retrieved_at=datetime.now(timezone.utc),
        licence_note=None, restricted=False, chunk_index=0,
    )


def _evidence(n_sources: int = 4):
    shared = _passage(0)
    results = {d: [shared] + [_passage(i) for i in range(1, n_sources)] for d in DIMENSIONS}
    results["risks"] = [_passage(9)]
    return number_passages(results)


# ------------------------------------------------------------------ schemas


def test_schema_normalises_model_drift():
    dim = DimensionResult.model_validate({
        "dimension": "Market Opportunity", "score": "6.5", "confidence": "Moderate",
        "explanation": "x", "evidence_ids": "E1, [e3]", "assumptions": "only one",
    })
    assert dim.dimension == "market_opportunity"
    assert dim.score == 65 and dim.confidence == "medium"
    assert dim.evidence_ids == ["E1", "E3"] and dim.assumptions == ["only one"]
    assert normalise_ids([2, "[E2]", "E10"]) == ["E2", "E10"]
    assert Risk.model_validate({"title": "t", "dimension": "nonsense"}).dimension is None
    assert Improvement.model_validate({"title": "t", "dimension_affected": "business"}).dimension_affected == "business_model"
    assert Claim.model_validate({"text": "a", "label": "Verified fact"}).label == "verified_fact"


def test_queries_cover_every_dimension_and_risks():
    queries = build_queries("Tutor finder", {"problem": "Tutors are costly", "key_features": ["search"]}, "idea")
    assert set(queries) == set(DIMENSIONS) | {"risks"}
    assert queries["technical_feasibility"][1][0] == "B"  # technical evidence first


# ------------------------------------------------------------------ evidence


def test_passages_numbered_once_and_grouped():
    evidence = _evidence()
    ids = [i.id for i in evidence.items]
    assert ids == [f"E{n}" for n in range(1, len(ids) + 1)]
    assert len(ids) == len({i.chunk_id for i in evidence.items})  # shared passage numbered once
    assert all("E1" in evidence.groups[d] for d in DIMENSIONS)
    block = format_block(evidence.items[:1])
    assert block.startswith("[E1] (") and ": Source 0" in block
    assert "no evidence retrieved" in format_block([])


def test_validation_removes_unknown_ids_and_relabels_unsupported_facts():
    evidence = _evidence()
    dim = DimensionResult(
        dimension="competition", score=40, confidence="high",
        explanation="Crowded market [E1] and [E99].",
        evidence_ids=["E2", "E42"],
        claims=[
            Claim(text="Rivals charge $20/hour", label="verified_fact", evidence_ids=["E1"]),
            Claim(text="The market grows 40% a year", label="verified_fact", evidence_ids=["E88"]),
            Claim(text="Niche down", label="ai_suggestion"),
        ],
    )
    notes = validate_dimension(dim, evidence)
    assert "[E99]" not in dim.explanation and "[E1]" in dim.explanation
    assert dim.evidence_ids == ["E2", "E1"]
    assert [c.label for c in dim.claims] == ["verified_fact", "assumption", "ai_suggestion"]
    assert "The market grows 40% a year" in dim.assumptions
    assert dim.confidence == "medium"  # 2 sources cited < 3
    assert any("E42" in n and "E88" in n and "E99" in n for n in notes)
    assert any("relabelled" in n for n in notes)


def test_no_evidence_forces_low_confidence():
    evidence = _evidence()
    dim = DimensionResult(dimension="market_opportunity", score=80, confidence="high", explanation="Big.")
    validate_dimension(dim, evidence)
    assert dim.confidence == "low"


def test_three_independent_sources_keep_high_confidence():
    evidence = _evidence()
    dim = DimensionResult(dimension="market_opportunity", score=80, confidence="high",
                          explanation="Big [E1][E2][E3].")
    validate_dimension(dim, evidence)
    assert dim.confidence == "high" and dim.evidence_ids == ["E1", "E2", "E3"]


def test_evidence_link_label_uses_strongest_claim():
    dim = DimensionResult(dimension="competition", score=40, explanation="x", evidence_ids=["E1", "E2", "E3"],
                          claims=[Claim(text="a", label="ai_suggestion", evidence_ids=["E2"]),
                                  Claim(text="b", label="verified_fact", evidence_ids=["E1"])])
    assert evidence_label(dim, "E1") == "verified_fact"
    assert evidence_label(dim, "E2") == "ai_suggestion"
    assert evidence_label(dim, "E3") == "verified_fact"  # cited by the explanation itself


def test_competitor_website_kept_only_when_in_evidence():
    from app.schemas.evaluation import CompetitorItem

    evidence = number_passages({"competition": [_passage(1, content="TutorHub (tutorhub.example) charges $20.")]})
    assert verify_website(CompetitorItem(name="TutorHub", website="tutorhub.example", evidence_ids=["E1"]), evidence)
    assert verify_website(CompetitorItem(name="X", website="made-up.example", evidence_ids=["E1"]), evidence) is None


# ------------------------------------------------------------------ agent calls


def test_evaluate_runs_all_calls_and_repairs_missing_dimension():
    provider = FakeEvalProvider(skip_first="competition")
    draft = evaluator.evaluate(provider, title="Tutor finder", structured={"problem": "p"},
                               idea_text="An app for tutors", evidence=_evidence())
    assert [d.dimension for d in draft.dimensions] == list(DIMENSIONS)
    assert provider.calls.count("DimensionBatch") == 3  # 2 batches + 1 follow-up
    assert {"CritiqueResult", "CompetitorList", "BusinessModelResult"} <= set(provider.calls)
    # unknown dimension on an improvement is pointed at the weakest dimension
    assert draft.critique.improvements[1].dimension_affected == "competition"
    assert draft.usage.calls == len(provider.calls)


def test_fallback_reason_states_direction_and_size():
    dim = DimensionResult(dimension="business_model", score=62, confidence="medium",
                          explanation="Commission revenue is now defined. More text.")
    reason = evaluator.fallback_change_reason({"score": 50, "confidence": "low"}, dim)
    assert "rose by 12 points" in reason and "Commission revenue is now defined" in reason
    assert "low to medium" in reason


# ------------------------------------------------------------------ comparison


def _eval_rows(scores: dict, risks: list[str], baseline: Evaluation | None = None, reason=None):
    e = Evaluation(id=uuid.uuid4(), version_id=uuid.uuid4(),
                   overall_score=round(sum(scores.values()) / 6),
                   risks=[{"title": r} for r in risks],
                   baseline_evaluation_id=baseline.id if baseline else None)
    for d, s in scores.items():
        e.dimensions.append(EvaluationDimension(dimension=d, score=s, confidence="medium",
                                                explanation=f"{d} explanation.", change_reason=reason))
    return e


def test_compare_reports_deltas_with_reasons_and_diffs():
    v1 = ProjectVersion(version_no=1, idea_text="An app for tutors. Students book sessions.")
    v2 = ProjectVersion(version_no=2, idea_text="An app for tutors. Tutors pay a commission.",
                        change_summary="Added commission")
    e1 = _eval_rows(SCORES, ["Low willingness to pay", "Tutor supply"])
    later = {**SCORES, "business_model": SCORES["business_model"] + 12}
    e2 = _eval_rows(later, ["Tutor supply", "Payment disputes"], baseline=e1, reason="Revenue model added.")
    reqs1 = [ProjectRequirement(description="Students can book a session")]
    reqs2 = [ProjectRequirement(description="Students can book a session"),
             ProjectRequirement(description="Tutors are charged a commission")]

    result = compare(e1, e2, v1, v2, reqs1, reqs2)
    row = next(r for r in result["dimensions"] if r["dimension"] == "business_model")
    assert row["delta"] == 12 and row["reason"] == "Revenue model added."
    assert all(r["reason"] for r in result["dimensions"])
    assert result["risks_added"] == ["Payment disputes"]
    assert result["risks_removed"] == ["Low willingness to pay"]
    assert result["requirements_added"] == ["Tutors are charged a commission"]
    assert "Biggest gain: Business model (+12)" in result["summary"]
    ops = [p["op"] for p in result["idea_diff"]]
    assert ops == ["equal", "removed", "added"]


def test_compare_unlinked_evaluations_still_state_a_reason():
    v1, v2 = ProjectVersion(version_no=1, idea_text="a"), ProjectVersion(version_no=3, idea_text="b")
    e1, e2 = _eval_rows(SCORES, []), _eval_rows({**SCORES, "competition": 30}, [])
    row = next(r for r in compare(e1, e2, v1, v2, [], [])["dimensions"] if r["dimension"] == "competition")
    assert row["delta"] == -15 and "fell by 15 points" in row["reason"]


def test_list_and_text_diff_helpers():
    added, removed = diff_lists(["Payment risk for students"], ["Payment risk for the students", "New risk"])
    assert added == ["New risk"] and removed == []
    from app.services.evaluation.compare import _same_risk

    assert _same_risk(
        "Strong competition from existing platforms: Tutoring apps exist",
        "Strong competition from established tutoring platforms: Chegg and others",
    )
    assert not _same_risk("Payment processing challenges: x", "Tutor supply shortage: y")
    assert text_diff("Same. Old.", "Same. New.") == [
        {"op": "equal", "text": "Same."}, {"op": "removed", "text": "Old."}, {"op": "added", "text": "New."}
    ]


# ------------------------------------------------------------------ provider


def test_retry_after_parsing():
    def resp(headers):
        return httpx.Response(429, headers=headers)

    assert _retry_after(resp({"retry-after": "7"})) == 7.0
    assert abs(_retry_after(resp({"x-ratelimit-reset-tokens": "1m2.5s"})) - 62.5) < 1e-6
    assert abs(_retry_after(resp({"x-ratelimit-reset-tokens": "697ms"})) - 0.697) < 1e-6
    assert _retry_after(resp({"retry-after": "9999"})) == 65.0
    assert _retry_after(resp({})) is None


def _tpm_413(requested: int, limit: int = 8000):
    import httpx

    body = {"error": {"message": f"Request too large ... tokens per minute (TPM): Limit {limit}, "
                                 f"Requested {requested}, please reduce your message size"}}
    return httpx.Response(413, json=body)


def test_413_over_the_tpm_cap_asks_for_fewer_output_tokens():
    # prompt + 4000 max_tokens = 8264 requested: drop 264 plus a margin
    assert _fit_to_tpm(_tpm_413(8264), {"max_tokens": 4000}) == 4000 - 264 - 150
    # the prompt alone fills the window: nothing useful is left, so the error stands
    assert _fit_to_tpm(_tpm_413(11000), {"max_tokens": 4000}) is None
    import httpx

    assert _fit_to_tpm(httpx.Response(413, text="payload too large"), {"max_tokens": 4000}) is None


def test_groq_retries_a_413_with_a_smaller_completion(monkeypatch):
    import httpx

    from app.config import get_settings
    from app.services.llm.base import ChatMessage
    from app.services.llm.groq import GroqProvider

    sent: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content)
        sent.append(payload["max_tokens"])
        if len(sent) == 1:
            return _tpm_413(8264)
        return httpx.Response(200, json={
            "model": "m", "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    provider = GroqProvider(get_settings())
    provider._api_key = "test-key"
    result = provider.complete([ChatMessage.user("hi")], max_tokens=4000)
    assert result.text == "{}" and sent == [4000, 4000 - 264 - 150]


def _tpd_429():
    import httpx

    return httpx.Response(429, json={"error": {"message": "Rate limit reached for model `openai/gpt-oss-120b` "
                                                          "on tokens per day (TPD): Limit 200000, Used 199000"}})


def _ok():
    import httpx

    return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


def _groq_with(monkeypatch, responses):
    import json

    import httpx

    from app.config import get_settings
    from app.services.llm.groq import GroqProvider

    sent = []

    def handler(request):
        sent.append(json.loads(request.content)["model"])
        return responses(len(sent), sent[-1])

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    p = GroqProvider(get_settings())
    p._api_key = "k"
    return p, sent


def test_daily_cap_on_the_strong_model_falls_back_to_the_fast_model(monkeypatch):
    from app.services.llm.base import ChatMessage, LLMTier

    p, sent = _groq_with(monkeypatch, lambda n, model: _tpd_429() if model == p_strong else _ok())
    p_strong = p.strong_model
    result = p.complete([ChatMessage.user("hi")], tier=LLMTier.STRONG)
    assert sent == [p.strong_model, p.fast_model] and result.text == "{}"


def test_daily_cap_everywhere_fails_fast_without_minute_long_retries(monkeypatch):
    import time

    import pytest

    from app.services.llm.base import ChatMessage, LLMError, LLMTier

    p, sent = _groq_with(monkeypatch, lambda n, model: _tpd_429())
    started = time.monotonic()
    with pytest.raises(LLMError, match="daily token limit"):
        p.complete([ChatMessage.user("hi")], tier=LLMTier.STRONG)
    assert len(sent) == 2 and time.monotonic() - started < 5
def test_kb_a_passages_are_interleaved_near_the_top():
    from types import SimpleNamespace

    from app.services.evaluation.evidence import interleave

    general = [SimpleNamespace(chunk_id=i) for i in ("c1", "c2", "c3")]
    business = [SimpleNamespace(chunk_id=i) for i in ("a1", "c2")]
    assert [p.chunk_id for p in interleave(general, business)] == ["c1", "a1", "c2", "c3"]


def test_groq_retries_when_json_mode_output_did_not_parse(monkeypatch):
    import httpx

    from app.services.llm.base import ChatMessage

    bad = httpx.Response(400, json={"error": {"message": "Failed to generate JSON. Please adjust your prompt.",
                                              "code": "json_validate_failed"}})
    p, sent = _groq_with(monkeypatch, lambda n, model: bad if n == 1 else _ok())
    assert p.complete([ChatMessage.user("hi")], json_mode=True).text == "{}" and len(sent) == 2


def test_a_daily_cap_on_one_key_moves_to_the_next_key(monkeypatch):
    import httpx

    from app.config import get_settings
    from app.services.llm import groq
    from app.services.llm.base import ChatMessage, LLMTier

    monkeypatch.setattr(groq, "_BLOCKED_UNTIL", {})
    used: list[str] = []

    def handler(request):
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        return _tpd_429() if key == "key-one" else _ok()

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    p = groq.GroqProvider(get_settings())
    p._keys, p._api_key = ["key-one", "key-two"], "key-one"
    monkeypatch.setattr(groq, "_ROTATION", [-1])  # the first call starts at key-one
    assert p.complete([ChatMessage.user("hi")], tier=LLMTier.STRONG).text == "{}"
    assert used == ["key-one", "key-two"]
    # key-one stays blocked for that model: the next call goes straight to key-two
    used.clear()
    p.complete([ChatMessage.user("hi")], tier=LLMTier.STRONG)
    assert used == ["key-two"]


def _rotating_groq(monkeypatch, handler):
    import httpx

    from app.config import get_settings
    from app.services.llm import groq

    monkeypatch.setattr(groq, "_BLOCKED_UNTIL", {})
    monkeypatch.setattr(groq, "_ROTATION", [-1])  # the first call starts at the first key
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    p = groq.GroqProvider(get_settings())
    p._keys, p._api_key = ["fake-key-a", "fake-key-b"], "fake-key-a"
    return p


def test_a_rejected_key_moves_to_the_standby_key(monkeypatch):
    import httpx

    from app.services.llm.base import ChatMessage

    used: list[str] = []

    def handler(request):
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        if key == "fake-key-a":
            return httpx.Response(401, json={"error": {"message": "Invalid API Key", "code": "invalid_api_key"}})
        return _ok()

    p = _rotating_groq(monkeypatch, handler)
    assert p.complete([ChatMessage.user("hi")]).text == "{}"
    assert used == ["fake-key-a", "fake-key-b"]
    # the rejected key is set aside for every model, so the fast tier skips it too
    used.clear()
    from app.services.llm.base import LLMTier

    p.complete([ChatMessage.user("hi")], tier=LLMTier.FAST)
    assert used == ["fake-key-b"]


def test_every_key_rejected_fails_without_leaking_keys(monkeypatch):
    import httpx
    import pytest

    from app.services.llm.base import ChatMessage, LLMError

    p = _rotating_groq(monkeypatch, lambda request: httpx.Response(403, json={"error": {"message": "Forbidden"}}))
    with pytest.raises(LLMError) as err:
        p.complete([ChatMessage.user("hi")])
    assert "fake-key" not in str(err.value) and "every configured API key" in str(err.value)
    with pytest.raises(LLMError):  # later calls fail at once, without another request
        p.complete([ChatMessage.user("hi")])


def test_a_per_minute_limit_uses_the_standby_key_without_waiting(monkeypatch):
    import httpx

    from app.services.llm.base import ChatMessage

    used: list[str] = []

    def handler(request):
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        if key == "fake-key-a":
            return httpx.Response(429, headers={"retry-after": "30"},
                                  json={"error": {"message": "Rate limit reached: tokens per minute (TPM)"}})
        return _ok()

    p = _rotating_groq(monkeypatch, handler)
    assert p.complete([ChatMessage.user("hi")]).text == "{}"
    assert used == ["fake-key-a", "fake-key-b"]
