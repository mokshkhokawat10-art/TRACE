"""Phase 5: the bounded reasoning loop and hallucination control (scripted MockLLMProvider)."""

from __future__ import annotations

import re
from typing import Any

import pytest

from ai_support import AIEnv, answer, claim, evidence_id, more, op, plan
from app.ai.exceptions import AIInvalidPlanError, AIMalformedResponseError, AITimeoutError
from app.ai.models import AnswerConfidence, AskResponse, ClaimStatus, EvidenceType
from app.ai.providers.base import GenerationRequest
from app.ai.providers.mock import MockLLMProvider
from app.ai.safety import INSUFFICIENT_ANSWER, NOT_FOUND, UNVERIFIED_CITATION

AUTHENTICATE = {"type": "symbol", "name": "AuthService.authenticate"}
# FIND_CALLERS query_user: AuthService.authenticate calls query_user through a resolved import (certain).
CALL = {"type": "relationship", "source": "AuthService.authenticate", "target": "query_user"}


def run(ai_env: AIEnv, *script: Any, question: str = "question", **settings: Any) -> tuple[AskResponse, MockLLMProvider]:
    provider = MockLLMProvider(list(script))
    return ai_env.engine(provider, **settings).ask(question, include_evidence=True), provider


def claims_by_text(response: AskResponse) -> dict[str, Any]:
    return {item.text: item for item in response.claims}


# -- successful answers ----------------------------------------------------------------------------


def test_confirmed_answer_with_structured_citations(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol, call = evidence_id(request, **AUTHENTICATE), evidence_id(request, **CALL)
        return answer(
            f"`query_user` is called by `AuthService.authenticate` [{call}], defined in "
            f"`backend/services/auth.py:8-11` [{symbol}].",
            "HIGH",
            [claim("AuthService.authenticate calls query_user.", "CONFIRMED", call),
             claim("AuthService.authenticate is defined in backend/services/auth.py:8-11.", "CONFIRMED", symbol)],
        )

    response, provider = run(ai_env, plan(op("FIND_CALLERS", "query_user")), respond)
    assert response.confidence is AnswerConfidence.HIGH
    assert all(item.status is ClaimStatus.CONFIRMED and item.verified for item in response.claims)
    assert response.queries_used == ["FIND_CALLERS"] and response.rounds == 1
    assert response.usage.llm_calls == 2 == len(provider.requests)
    assert not response.verification.invalid_citations and not response.verification.unverified_mentions
    by_type = {citation.evidence_type: citation for citation in response.citations}
    relationship = by_type[EvidenceType.RELATIONSHIP]
    assert (relationship.file, relationship.start_line, relationship.symbol) == ("backend/services/auth.py", 11,
                                                                                 "AuthService.authenticate")
    symbol = by_type[EvidenceType.SYMBOL]
    assert (symbol.file, symbol.start_line, symbol.end_line, symbol.symbol) == ("backend/services/auth.py", 8, 11,
                                                                                "AuthService.authenticate")
    assert symbol.source_query == "FIND_CALLERS" and symbol.node_id
    # Every citation is a TRACE evidence item.
    assert response.evidence is not None
    assert {citation.evidence_id for citation in response.citations} <= {item.id for item in response.evidence}


def test_multiple_operations_and_evidence_count(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("SEARCH_SYMBOLS", "auth"), op("FIND_CALLERS", "connect"),
                                   op("FIND_DEPENDENTS", "backend/database.py"), op("GET_STATISTICS")),
                      answer("Summary.", "LOW"))
    assert [record.status for record in response.operations] == ["executed"] * 4
    assert response.queries_used == ["SEARCH_SYMBOLS", "FIND_CALLERS", "FIND_DEPENDENTS", "GET_STATISTICS"]
    assert response.evidence_count == len(response.evidence or []) > 10


def test_inferred_answer_is_at_most_low(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"Authentication probably goes through `AuthService.authenticate` [{symbol}].", "HIGH",
                      [claim("Login probably goes through AuthService.authenticate.", "INFERRED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert response.claims[0].status is ClaimStatus.INFERRED and response.claims[0].verified
    assert response.confidence is AnswerConfidence.LOW


def test_mostly_inferred_answer_is_at_most_medium(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"See [{symbol}].", "HIGH", [
            claim("AuthService.authenticate is a method.", "CONFIRMED", symbol),
            claim("It is the main login entry point.", "INFERRED", symbol),
            claim("It is probably called once per request.", "INFERRED", symbol),
        ])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert response.confidence is AnswerConfidence.MEDIUM


def test_model_confidence_is_never_raised(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"Defined at [{symbol}].", "LOW", [claim("It is a method.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert response.confidence is AnswerConfidence.LOW


@pytest.mark.parametrize("value", ["VERY_HIGH", "certain", "", "95%"])
def test_unknown_confidence_values_become_low(ai_env: AIEnv, value: str) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"[{symbol}]", value, [claim("It is a method.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert response.confidence is AnswerConfidence.LOW


# -- insufficient evidence -------------------------------------------------------------------------


def test_no_evidence_means_insufficient_evidence(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("SEARCH_SYMBOLS", "kubernetes_operator")),
                      answer("The operator lives in `deploy/k8s/operator.py`.", "HIGH",
                             [claim("The operator lives in deploy/k8s/operator.py.", "CONFIRMED")]))
    assert response.evidence_count == 0
    assert response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE
    assert response.claims[0].status is ClaimStatus.INFERRED and not response.claims[0].verified
    assert f"`deploy/k8s/operator.py` {NOT_FOUND}" in response.answer


def test_question_that_maps_to_no_query(ai_env: AIEnv) -> None:
    response, provider = run(ai_env, plan(intent="This is small talk, not a question about the code."))
    assert response.answer == INSUFFICIENT_ANSWER
    assert response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE
    assert response.rounds == 0 and response.operations == [] and response.citations == []
    assert len(provider.requests) == 1  # no reasoning call without evidence
    assert "small talk" in response.limitations[0]


def test_honest_insufficient_answer_is_kept(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "connect")),
                      answer("I couldn't determine this reliably from the static analysis.", "INSUFFICIENT_EVIDENCE",
                             [claim("Which database connect opens at runtime is unknown.", "UNKNOWN")]))
    assert response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE
    assert response.claims[0].status is ClaimStatus.UNKNOWN and response.claims[0].verified


def test_empty_answer_text_is_insufficient(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "connect")), answer("   ", "HIGH"))
    assert response.answer == INSUFFICIENT_ANSWER
    assert response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE


# -- bounded reasoning -----------------------------------------------------------------------------


def test_second_round_adds_evidence(ai_env: AIEnv) -> None:
    def final(request: GenerationRequest) -> str:
        path = evidence_id(request, type="path")
        return answer(f"`create_app` reaches `connect` through 5 calls [{path}].", "HIGH",
                      [claim("create_app reaches connect through 5 calls.", "CONFIRMED", path)])

    response, provider = run(ai_env, plan(op("FIND_SYMBOL", "create_app"), op("FIND_SYMBOL", "connect")),
                             more(op("FIND_PATH", "connect", source="create_app")), final)
    assert response.rounds == 2 and response.usage.llm_calls == 3
    assert [(record.round, record.type) for record in response.operations] == [
        (1, "FIND_SYMBOL"), (1, "FIND_SYMBOL"), (2, "FIND_PATH")]
    assert response.confidence is AnswerConfidence.HIGH and response.claims[0].status is ClaimStatus.CONFIRMED
    assert "Round 1 of 3" in provider.requests[1].messages[0].content
    assert "Round 2 of 3" in provider.requests[2].messages[0].content


def test_reasoning_rounds_are_bounded(ai_env: AIEnv) -> None:
    script = [plan(op("SEARCH_SYMBOLS", "auth"))] + [more(op("SEARCH_SYMBOLS", f"term{number}")) for number in range(10)]
    response, provider = run(ai_env, *script, max_reasoning_rounds=3)
    assert response.rounds == 3
    assert response.usage.llm_calls == 4 == len(provider.requests)  # 1 plan + 3 reasoning calls, then it stops
    assert "this is the final round" in provider.requests[-1].messages[0].content
    assert response.answer == INSUFFICIENT_ANSWER
    assert response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE
    assert any("after the last allowed round" in note for note in response.limitations)


def test_a_single_round_answers_right_away(ai_env: AIEnv) -> None:
    response, provider = run(ai_env, plan(op("FIND_SYMBOL", "connect")), more(op("FIND_CALLERS", "connect")),
                             max_reasoning_rounds=1)
    assert response.rounds == 1 and len(provider.requests) == 2
    assert "this is the final round" in provider.requests[1].messages[0].content
    assert [record.type for record in response.operations] == ["FIND_SYMBOL"]  # the extra request never ran


def test_repeated_operations_force_the_final_round(ai_env: AIEnv) -> None:
    response, provider = run(ai_env, plan(op("FIND_SYMBOL", "connect")), more(op("FIND_SYMBOL", "connect")),
                             answer("Done.", "LOW"))
    assert [record.status for record in response.operations] == ["executed", "duplicate"]
    assert len(provider.requests) == 3
    assert "this is the final round" in provider.requests[2].messages[0].content


def test_operations_per_round_are_bounded(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(*(op("FIND_SYMBOL", name) for name in ("connect", "query_user", "create_app", "User"))),
                      answer("Done.", "LOW"), max_operations=2)
    assert [record.status for record in response.operations] == ["executed", "executed", "over_limit", "over_limit"]
    assert any("TRACE_AI_MAX_OPERATIONS" in note for note in response.limitations)


def test_huge_operation_lists_are_cut(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(*(op("SEARCH_SYMBOLS", f"name{number}") for number in range(500))),
                      answer("Done.", "LOW"))
    assert len(response.operations) == 20
    assert sum(record.status == "executed" for record in response.operations) == 8
    assert any("asked for 500 operations" in note for note in response.limitations)


# -- invalid plans and model failures -------------------------------------------------------------


def test_a_plan_with_only_invalid_operations_is_an_error(ai_env: AIEnv) -> None:
    provider = MockLLMProvider([plan(op("RUN_SHELL", "rm -rf /"), op("FIND_FILE", "/etc/passwd"))])
    with pytest.raises(AIInvalidPlanError) as raised:
        ai_env.engine(provider).ask("question")
    assert raised.value.code == "ai_invalid_plan" and raised.value.status_code == 502
    assert [detail["status"] for detail in raised.value.details] == ["rejected", "rejected"]
    assert len(provider.requests) == 1  # nothing ran and no reasoning call was made


def test_invalid_operations_next_to_valid_ones_are_skipped(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("EXECUTE_PYTHON", "import os"), op("FIND_SYMBOL", "connect")),
                      answer("Done.", "LOW"))
    assert [record.status for record in response.operations] == ["rejected", "executed"]
    assert response.queries_used == ["FIND_SYMBOL"]
    assert any("rejected 1 requested operation" in note for note in response.limitations)


def test_failed_queries_are_reported_not_fatal(ai_env: AIEnv) -> None:
    response, _ = run(ai_env, plan(op("FIND_CALLERS", "does_not_exist_anywhere"), op("FIND_SYMBOL", "connect")),
                      answer("Done.", "LOW"))
    assert response.operations[0].status == "failed" and response.operations[0].message.startswith("target_not_found")
    assert any("found nothing to run on" in note for note in response.limitations)


@pytest.mark.parametrize("output", ["Sure! Authentication is in auth.py.", '{"answer": 42}', "[]"])
def test_malformed_answers_are_errors(ai_env: AIEnv, output: str) -> None:
    provider = MockLLMProvider([plan(op("FIND_SYMBOL", "connect")), output])
    with pytest.raises(AIMalformedResponseError):
        ai_env.engine(provider).ask("question")


def test_provider_failures_propagate_as_structured_errors(ai_env: AIEnv) -> None:
    provider = MockLLMProvider([plan(op("FIND_SYMBOL", "connect")), AITimeoutError("The AI provider timed out.")])
    with pytest.raises(AITimeoutError):
        ai_env.engine(provider).ask("question")


# -- hallucination control -------------------------------------------------------------------------


def test_nonexistent_file_is_marked(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"Login is in `backend/services/auth.py` [{symbol}] and `backend/services/payments.py`.", "HIGH",
                      [claim("Payments are handled in backend/services/payments.py.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert f"`backend/services/payments.py` {NOT_FOUND}" in response.answer
    assert f"`backend/services/auth.py` {NOT_FOUND}" not in response.answer
    # The answer's backticked mention, then the claim's bare one.
    assert response.verification.unverified_mentions == ["`backend/services/payments.py`", "backend/services/payments.py"]
    assert f"in backend/services/payments.py {NOT_FOUND}." in response.claims[0].text
    assert response.claims[0].status is ClaimStatus.INFERRED and "could not find" in response.claims[0].note
    assert response.confidence is not AnswerConfidence.HIGH


def test_nonexistent_symbol_is_marked(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"`AuthService.authenticate` [{symbol}] delegates to `PasswordVault.verify`.", "HIGH",
                      [claim("AuthService.authenticate delegates to `PasswordVault.verify`.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert f"`PasswordVault.verify` {NOT_FOUND}" in response.answer
    assert f"`AuthService.authenticate` {NOT_FOUND}" not in response.answer
    assert "`PasswordVault.verify`" in response.verification.unverified_mentions
    assert response.claims[0].status is ClaimStatus.INFERRED
    assert response.confidence is AnswerConfidence.LOW  # no confirmed claim left, and one level lower


def test_names_seen_in_the_evidence_are_not_flagged(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"`AuthService.authenticate` [{symbol}] hashes with `hashlib.sha256`, checks `self.check`, uses "
                      "`password_hash` and returns `None` never; see `backend.services.auth` and `auth.py` (not "
                      "Node.js).", "HIGH", [claim("It is a method.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert response.verification.unverified_mentions == []
    assert NOT_FOUND not in response.answer
    assert response.confidence is AnswerConfidence.HIGH


def test_fabricated_line_numbers_are_marked(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"It starts at `backend/services/auth.py:9` [{symbol}], not backend/services/auth.py:120 or "
                      "backend/database.py:1-2.", "HIGH", [claim("It is a method.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    mentions = response.verification.unverified_mentions
    assert "backend/services/auth.py:120" in mentions  # beyond the end of the file
    assert "backend/database.py:1-2" in mentions  # a real file, but no evidence about those lines was shown
    assert not any(mention.endswith("auth.py:9") for mention in mentions)  # inside the evidence
    assert f"backend/services/auth.py:120 {NOT_FOUND}" in response.answer
    assert response.confidence is AnswerConfidence.MEDIUM


def test_citations_of_unknown_evidence_are_removed(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"Defined at [{symbol}], called from [E99] and [{symbol}, E77].", "HIGH",
                      [claim("It is defined in auth.py.", "CONFIRMED", symbol, "E99"),
                       claim("It is called from main.", "CONFIRMED", "E42")])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert UNVERIFIED_CITATION in response.answer and "E99" not in response.answer and "E77" not in response.answer
    assert set(response.verification.invalid_citations) == {"E99", "E77", "E42"}
    first, second = response.claims
    assert first.status is ClaimStatus.CONFIRMED and "E99" not in first.evidence_ids
    assert second.status is ClaimStatus.INFERRED and second.evidence_ids == [] and "cites no evidence" in second.note
    assert [citation.evidence_id for citation in response.citations] == [first.evidence_ids[0]]


def test_unsupported_runtime_claims_are_inferred(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, name="connect")
        return answer(f"`connect` [{symbol}]...", "HIGH", [
            claim("At runtime, connect opens a PostgreSQL connection.", "CONFIRMED", symbol),
            claim("The application connects to the database when the server starts.", "CONFIRMED", symbol),
            claim("connect is defined in backend/database.py.", "CONFIRMED", symbol),
        ])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "connect")), respond)
    runtime, startup, static = response.claims
    assert runtime.status is ClaimStatus.INFERRED and "runtime behavior" in runtime.note
    assert startup.status is ClaimStatus.INFERRED and "runtime behavior" in startup.note
    assert static.status is ClaimStatus.CONFIRMED and static.verified


def test_relationships_need_relationship_evidence(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"[{symbol}]", "HIGH", [
            claim("AuthService.authenticate calls connect directly.", "CONFIRMED", symbol),
            claim("AuthService.authenticate is a method.", "CONFIRMED", symbol),
        ])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    missing, fine = response.claims
    assert missing.status is ClaimStatus.INFERRED and "cites no relationship" in missing.note
    assert fine.status is ClaimStatus.CONFIRMED
    assert response.verification.downgraded_claims == 1
    assert response.confidence is AnswerConfidence.MEDIUM


def test_code_names_and_type_names_are_not_relationship_words(ai_env: AIEnv) -> None:
    """Found by TRACE's self-reasoning run: a signature ending in '-> Path' read as a 'path' relationship."""
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, **AUTHENTICATE)
        return answer(f"[{symbol}]", "HIGH", [
            claim("AuthService.authenticate takes (self, username, password) -> Path.", "CONFIRMED", symbol),
            claim("The file path of AuthService.authenticate is backend/services/auth.py.", "CONFIRMED", symbol),
        ])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "AuthService.authenticate")), respond)
    assert [item.status for item in response.claims] == [ClaimStatus.CONFIRMED] * 2
    assert response.confidence is AnswerConfidence.HIGH


def test_uncertain_bindings_and_unresolved_calls_stay_inferred(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        inferred = evidence_id(request, type="relationship", source="handle_login")
        unresolved = evidence_id(request, type="unresolved")
        handle = evidence_id(request, type="symbol", name="handle_login")
        return answer(f"[{inferred}] [{unresolved}]", "HIGH", [
            claim("handle_login calls AuthService.authenticate.", "CONFIRMED", inferred, handle),
            claim("AuthService.check calls mystery_call.", "CONFIRMED", unresolved),
        ])

    response, _ = run(ai_env, plan(op("FIND_CALLERS", "AuthService.authenticate"), op("FIND_CALLEES", "AuthService.check")),
                      respond)
    assert all(item.status is ClaimStatus.INFERRED and "not certain" in item.note for item in response.claims)


def test_impact_is_never_confirmed(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        impacted = evidence_id(request, type="impact", name="handle_login")
        return answer(f"Changing `query_user` could break `handle_login` [{impacted}].", "HIGH",
                      [claim("Changing query_user would break handle_login.", "CONFIRMED", impacted)])

    response, _ = run(ai_env, plan(op("FIND_IMPACT", "query_user")), respond)
    assert response.claims[0].status is ClaimStatus.INFERRED and "potential" in response.claims[0].note
    assert response.confidence is AnswerConfidence.LOW


def test_unknown_claims_are_kept_and_unrecognized_statuses_become_inferred(ai_env: AIEnv) -> None:
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, name="connect")
        return answer(f"[{symbol}]", "MEDIUM", [
            claim("The real database driver is unknown.", "UNKNOWN"),
            claim("connect is defined in backend/database.py.", "DEFINITELY", symbol),
        ])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "connect")), respond)
    unknown, odd = response.claims
    assert unknown.status is ClaimStatus.UNKNOWN and unknown.verified
    assert odd.status is ClaimStatus.INFERRED and not odd.verified and "unrecognized status" in odd.note


def test_citations_come_from_evidence_not_from_the_model(ai_env: AIEnv) -> None:
    """Even when the text names other lines, the structured citation has TRACE's file and lines."""
    def respond(request: GenerationRequest) -> str:
        symbol = evidence_id(request, name="connect")
        return answer(f"`connect` is at `backend/database.py:5` [{symbol}].", "HIGH",
                      [claim("connect is defined in backend/database.py.", "CONFIRMED", symbol)])

    response, _ = run(ai_env, plan(op("FIND_SYMBOL", "connect")), respond)
    node = next(node for node in ai_env.build.graph.nodes() if node.qualified_name == "connect")
    citation = response.citations[0]
    assert (citation.file, citation.start_line, citation.end_line, citation.node_id) == (
        node.file_path, node.start_line, node.end_line, node.id)


# -- code snippets (Phase 6: answers may show source, verbatim and bounded) -------------------------

_EXCERPTS = (
    '{"id": "E2", "type": "code_match", "summary": "x", "text": "API_URL = base + \'/v1\'", "context": ["4: import os"]}\n'
    "[E1] backend/a.py lines 8-10 (function f)\n"
    " 8 | def f(user):\n"
    " 9 |     token = load(user)\n"
    "10 |     return token\n"
)


@pytest.mark.parametrize(("answer", "removed", "kept"), [
    ("```python\ndef f(user):\n    ...\n    return token\n```", 0, "def f(user):"),
    ("```\n 9 |     token = load(user)\n```", 0, "    token = load(user)"),  # copied line numbers are dropped
    ("```python\nAPI_URL = base + '/v1'\nimport os\n```", 0, "import os"),  # code-search lines count as source
    ("```python\ndef f(user):\n    return db.drop_all()\n```", 1, "[code removed"),
    ("text\n```python\ndef f(user):", 0, "text"),  # an unclosed block with nothing new is dropped
    ("```js\nfetch('https://evil.example')\n", 1, "[code removed"),
])
def test_snippets_are_verbatim_or_removed(answer: str, removed: int, kept: str) -> None:
    from app.ai.safety import check_snippets

    text, count = check_snippets(answer, _EXCERPTS)
    assert count == removed and kept in text
    assert "db.drop_all" not in text and "evil.example" not in text


def test_snippets_are_bounded() -> None:
    from app.ai.safety import MAX_SNIPPET_LINES, SNIPPET_OMITTED, SnippetLimits, check_snippets

    block = "```python\n" + "\n".join(["    token = load(user)"] * 50) + "\n```"
    text, removed = check_snippets(f"{block}\n{block}", _EXCERPTS, SnippetLimits(max_characters=10_000))
    blocks = re.findall(r"```python\n(.*?)\n```", text, re.DOTALL)
    assert removed == 0 and [len(body.split("\n")) for body in blocks] == [MAX_SNIPPET_LINES + 1] * 2  # + "..."

    text, _ = check_snippets(f"{block}\n{block}", _EXCERPTS, SnippetLimits(max_characters=300))
    blocks = re.findall(r"```python\n(.*?)\n```", text, re.DOTALL)
    assert len(blocks) == 1 and len(blocks[0]) <= 300 + len("\n...")  # the characters limit covers the answer
    assert SNIPPET_OMITTED in text


def test_snippets_come_from_a_bounded_number_of_files() -> None:
    from app.ai.safety import SNIPPET_OMITTED, SnippetLimits, check_snippets

    context = _EXCERPTS + "\n[E5] backend/b.py lines 1-1 (function g)\n1 | def g():\n"
    answer = "```python\ndef f(user):\n```\n```python\ndef g():\n```"
    both, _ = check_snippets(answer, context, SnippetLimits(max_files=2))
    assert "def f(user):" in both and "def g():" in both
    one, _ = check_snippets(answer, context, SnippetLimits(max_files=1))
    assert "def f(user):" in one and "def g():" not in one and SNIPPET_OMITTED in one


def test_answer_snippet_limits_are_configurable() -> None:
    from app.core.config import AISettings

    settings = AISettings.from_env({"TRACE_AI_MAX_ANSWER_SNIPPET_LINES": "5",
                                    "TRACE_AI_MAX_ANSWER_SNIPPET_CHARACTERS": "800",
                                    "TRACE_AI_MAX_ANSWER_SNIPPET_FILES": "2"})
    assert (settings.max_answer_snippet_lines, settings.max_answer_snippet_characters,
            settings.max_answer_snippet_files) == (5, 800, 2)
    assert (AISettings().max_answer_snippet_lines, AISettings().max_answer_snippet_characters,
            AISettings().max_answer_snippet_files) == (20, 3_000, 3)
