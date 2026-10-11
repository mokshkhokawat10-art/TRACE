"""Phase 6: deterministic resolution of follow-up references and ambiguous names (spec section 12)."""

from __future__ import annotations

import pytest

from ai_support import AIEnv
from app.chat.history import Turn
from app.chat.resolution import ReferenceResolver, _names, choose, clarification_text
from chat_support import entity, state_with

AUTH = entity("AuthService.authenticate", node_id="symbol_" + "a" * 16, role="subject")
SERVICE = entity("AuthService", "class", node_id="symbol_" + "b" * 16, role="subject")
LOGIN = entity("handle_login", "function", "backend/api/routes.py", node_id="symbol_" + "c" * 16, group="callers")
CHECK = entity("AuthService.check", node_id="symbol_" + "d" * 16, group="callees")
CREATE = entity("create_app", "function", "backend/main.py", node_id="symbol_" + "e" * 16, role="subject")
CONNECT = entity("connect", "function", "backend/database.py", node_id="symbol_" + "f" * 16, role="subject")
DATABASE = entity("backend/database.py", "file", "backend/database.py", node_id="file_" + "1" * 16, group="dependencies")


@pytest.fixture(scope="module")
def resolver(ai_env: AIEnv) -> ReferenceResolver:
    return ReferenceResolver(ai_env.queries, ai_env.build.graph.repository_id)


def about(subject, *results, message_id: str = "msg_1") -> Turn:  # type: ignore[no-untyped-def]
    return Turn(message_id, subject, [subject, *results] if subject else list(results))


# -- pronouns ----------------------------------------------------------------------------------------


def test_it_is_the_last_subject(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What calls it?", state_with(about(AUTH)))
    assert result.question == "What calls `backend/services/auth.py::AuthService.authenticate`?"
    assert [(ref.phrase, ref.method, ref.from_message_id) for ref in result.references] == [("it", "subject", "msg_1")]
    assert result.referred is not None and result.referred.node_id == AUTH.node_id and result.clarification is None


def test_its_is_possessive(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("Show its callers.", state_with(about(AUTH)))
    assert result.question == "Show `backend/services/auth.py::AuthService.authenticate`'s callers."


@pytest.mark.parametrize("question", ["What calls this?", "Would anything break if I changed that?"])
def test_bare_this_and_that(resolver: ReferenceResolver, question: str) -> None:
    result = resolver.resolve(question, state_with(about(AUTH)))
    assert "`backend/services/auth.py::AuthService.authenticate`" in result.question


def test_relative_that_is_not_a_reference(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("Which functions that call it are tested?", state_with(about(AUTH)))
    assert [ref.phrase for ref in result.references] == ["it"]
    assert result.question.startswith("Which functions that call `")


def test_subject_carries_over_answers_without_one(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What does it inherit?", state_with(about(SERVICE), Turn("msg_2", None, [])))
    assert result.references[0].entities[0].name == "AuthService" and result.references[0].from_message_id == "msg_1"


def test_nothing_to_refer_to_is_asked_back(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What calls it?", state_with())
    assert result.clarification is not None and result.clarification.reason == "unresolved_reference"
    assert result.clarification.candidates == [] and result.pending is None
    assert "nothing earlier in this conversation" in clarification_text(result.clarification)


def test_both_ends_of_a_path_are_ambiguous(resolver: ReferenceResolver) -> None:
    path_turn = Turn("msg_2", None, [CREATE, CONNECT], ambiguous_subjects=[CREATE, CONNECT])
    state = state_with(about(AUTH), path_turn)
    result = resolver.resolve("What would be affected if I changed it?", state)
    assert result.clarification is not None and result.clarification.reason == "ambiguous_reference"
    assert [c.name for c in result.clarification.candidates] == ["create_app", "connect", "AuthService.authenticate"]
    assert result.pending is not None
    state.pending = result.pending
    chosen = resolver.resolve("2", state)
    assert chosen.clarification is None
    assert chosen.question == "What would be affected if I changed `backend/database.py::connect`?"
    assert chosen.references[0].method == "clarification" and chosen.referred.name == "connect"


def test_explicit_names_and_code_are_not_references(resolver: ReferenceResolver) -> None:
    state = state_with(about(AUTH))
    for question in ("Show the callers of connect", "What calls the function create_app?", "Is `it` a keyword?",
                     'What does "this" mean in JavaScript?'):
        assert resolver.resolve(question, state).references == [], question


# -- typed references --------------------------------------------------------------------------------


def test_this_function_and_that_class(resolver: ReferenceResolver) -> None:
    state = state_with(about(SERVICE, message_id="msg_1"), about(AUTH, LOGIN, message_id="msg_2"))
    function = resolver.resolve("What calls this function?", state)
    assert function.references[0].entities[0].name == "AuthService.authenticate"
    klass = resolver.resolve("What does that class inherit?", state)
    assert klass.references[0].entities[0].name == "AuthService" and klass.references[0].from_message_id == "msg_1"


def test_the_previous_function_skips_the_latest_answer(resolver: ReferenceResolver) -> None:
    state = state_with(about(CREATE, message_id="msg_1"), about(AUTH, message_id="msg_2"))
    result = resolver.resolve("What calls the previous function?", state)
    assert result.references[0].entities[0].name == "create_app"


def test_two_functions_of_one_answer_are_ambiguous(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What calls this function?", state_with(about(SERVICE, LOGIN, CHECK)))
    assert result.clarification is not None and result.clarification.reason == "ambiguous_reference"
    assert {c.name for c in result.clarification.candidates} == {"handle_login", "AuthService.check"}


def test_that_route_prefers_route_files(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What does that route call?", state_with(about(SERVICE, LOGIN, CHECK)))
    assert result.references[0].entities[0].name == "handle_login"


def test_the_above_dependency(resolver: ReferenceResolver) -> None:
    single = resolver.resolve("What imports the above dependency?", state_with(about(AUTH, DATABASE)))
    assert single.question == "What imports `backend/database.py`?"
    second = entity("backend/models.py", "file", "backend/models.py", node_id="file_" + "2" * 16, group="dependencies")
    ambiguous = resolver.resolve("What imports the above dependency?", state_with(about(AUTH, DATABASE, second)))
    assert ambiguous.clarification is not None and len(ambiguous.clarification.candidates) == 2


def test_this_file_is_the_subjects_file(resolver: ReferenceResolver, ai_env: AIEnv) -> None:
    auth = next(node for node in ai_env.build.graph.nodes() if node.qualified_name == "AuthService.authenticate")
    subject = entity("AuthService.authenticate", node_id=auth.id, role="subject")
    result = resolver.resolve("What does this file import?", state_with(about(subject)))
    reference = result.references[0]
    assert reference.method == "file_of_subject" and result.question == "What does `backend/services/auth.py` import?"
    file_node = ai_env.build.graph.node(reference.entities[0].node_id)
    assert file_node is not None and file_node.qualified_name == "backend/services/auth.py"


# -- groups ------------------------------------------------------------------------------------------


def test_those_callers_come_from_the_answer_that_found_them(resolver: ReferenceResolver) -> None:
    other = entity("query_user", "function", "backend/database.py", node_id="symbol_" + "9" * 16, group="callees")
    state = state_with(about(AUTH, LOGIN, message_id="msg_1"), about(AUTH, other, message_id="msg_2"))
    result = resolver.resolve("Which of those callers depend on the database?", state)
    assert result.question == "Which of `backend/api/routes.py::handle_login` depend on the database?"
    assert result.references[0].method == "group" and result.references[0].from_message_id == "msg_1"


@pytest.mark.parametrize("question", ["Which of them are tested?", "Are those reachable from main?",
                                      "Which of the results live in services?"])
def test_bare_plurals_are_the_latest_results(resolver: ReferenceResolver, question: str) -> None:
    result = resolver.resolve(question, state_with(about(AUTH, LOGIN, CHECK)))
    names = [e.name for e in result.references[0].entities]
    assert names == ["handle_login", "AuthService.check"]
    assert "`backend/api/routes.py::handle_login` and `backend/services/auth.py::AuthService.check`" in result.question


def test_plural_with_nothing_found_is_asked_back(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("Which of those callers are async?", state_with(about(AUTH)))
    assert result.clarification is not None and result.clarification.reason == "unresolved_reference"


# -- ambiguous names (Phase 4 target resolution) ---------------------------------------------------


def test_ambiguous_name_in_a_relationship_question(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What calls save?", state_with())
    assert result.clarification is not None and result.clarification.reason == "ambiguous_name"
    assert [(c.number, c.name, c.file_path) for c in result.clarification.candidates] == [
        (1, "User.save", "backend/models.py"), (2, "SuperAdmin.save", "backend/models.py")]
    text = clarification_text(result.clarification)
    assert text.startswith("There are multiple possible targets for `save`. Which one do you mean?")
    assert "backend/models.py:2" in text and "backend/models.py:11" in text


@pytest.mark.parametrize(("reply", "expected"), [
    ("1", "User.save"), ("#2", "SuperAdmin.save"), ("the second one", "SuperAdmin.save"), ("last", "SuperAdmin.save"),
    ("SuperAdmin.save", "SuperAdmin.save"), ("the User one", "User.save"), ("5", None),
    ("the one in backend/models.py", None), ("What calls connect?", None),
])
def test_choosing_a_candidate(resolver: ReferenceResolver, reply: str, expected: str | None) -> None:
    pending = resolver.resolve("What calls save?", state_with()).pending
    assert pending is not None
    chosen = choose(reply, pending)
    assert (chosen.name if chosen else None) == expected


def test_a_choice_rewrites_the_pending_question(resolver: ReferenceResolver) -> None:
    state = state_with()
    state.pending = resolver.resolve("What calls save?", state).pending
    result = resolver.resolve("SuperAdmin.save", state)
    assert result.question == "What calls `backend/models.py::SuperAdmin.save`?" and result.clarification is None


def test_a_chosen_target_is_checked_as_one_name() -> None:
    """After a choice the question names `path::Name`; its first path segment (here `app`, both a directory and a
    variable in a real repository) must not be asked about again."""
    assert _names("What calls `app/graph/builder.py::GraphBuilder.build`?") == ["app/graph/builder.py::GraphBuilder.build"]
    assert _names("What uses config.settings now") == ["config.settings"]
    assert _names("What calls foo.") == ["foo"]


def test_ambiguous_file_names(resolver: ReferenceResolver) -> None:
    result = resolver.resolve("What depends on helpers?", state_with())
    assert result.clarification is not None
    assert {c.name for c in result.clarification.candidates} == {"backend/helpers.py", "frontend/src/helpers.js"}


@pytest.mark.parametrize("question", ["Where is save defined?", "What calls query_user?", "What calls `User.save`?",
                                      "Explain the save methods"])
def test_no_clarification_when_not_needed(resolver: ReferenceResolver, question: str) -> None:
    assert resolver.resolve(question, state_with()).clarification is None
