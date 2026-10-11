"""Phase 6: a repository analyzed again during a conversation (spec section 27: stale evidence)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from ai_support import AI_REPO, make_env
from app.chat.models import MessageKind
from chat_support import Chat, heuristic, make_manager
from conftest import write_tree

AUTH = "backend/services/auth.py"


@pytest.fixture
def fresh(tmp_path: Path) -> Callable[[], tuple[Chat, object, Path]]:
    """A chat on its own copy of the repository, which a test may change and analyze again."""
    def make() -> tuple[Chat, object, Path]:
        env = make_env(write_tree(tmp_path / "repo", AI_REPO))
        return Chat(make_manager(env, heuristic()), env), env, env.root
    return make


def test_same_analysis_no_notice(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, _, _ = fresh()
    first = chat.say("Where is AuthService.authenticate defined?")
    second = chat.say("What calls it?")
    assert first.analysis_id == second.analysis_id is not None
    assert not any("analyzed again" in note for note in second.limitations)


def test_reanalysis_is_detected_and_reported(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    first = chat.say("Where is AuthService.authenticate defined?")
    env.graphs.build(str(root))  # analyzed again: nothing changed, but it is a new analysis
    reply = chat.say("What calls it?")
    assert reply.analysis_id != first.analysis_id
    notice = next(note for note in reply.limitations if "analyzed again" in note)
    assert f"analysis {first.analysis_id} -> {reply.analysis_id}" in notice and "0 moved, 0 no longer exist" in notice
    assert reply.interpreted_question == f"What calls `{AUTH}::AuthService.authenticate`?"
    conversation = chat.manager.get(chat.id)
    answers = [m for m in conversation.messages if m.kind is MessageKind.ANSWER]
    assert [m.analysis_id for m in answers] == [first.analysis_id, reply.analysis_id]  # never rewritten
    assert conversation.metadata.analysis_id == reply.analysis_id


def test_moved_entities_get_their_new_location(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    first = chat.say("Where is AuthService.authenticate defined?")
    old = first.referenced_entities[0]
    path = root / AUTH
    path.write_text("# a\n# b\n# c\n" + path.read_text(encoding="utf-8"), encoding="utf-8", newline="")
    env.graphs.build(str(root))
    reply = chat.say("What calls it?")
    subject = reply.referenced_entities[0]
    assert subject.node_id == old.node_id and subject.start_line == old.start_line + 3
    notice = next(note for note in reply.limitations if "analyzed again" in note)
    assert int(re.search(r"(\d+) moved", notice).group(1)) >= 1
    cited = [c for c in reply.citations if c.node_id == subject.node_id and c.evidence_type.value == "symbol"]
    assert cited and all(c.start_line == subject.start_line for c in cited)  # citations use the new analysis


def test_removed_entities_are_not_reused(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    chat.say("Where is authenticate_user_backup defined?")
    path = root / AUTH
    text = path.read_text(encoding="utf-8").replace("def authenticate_user_backup(name):\n    return name\n", "")
    path.write_text(text, encoding="utf-8", newline="")
    env.graphs.build(str(root))
    reply = chat.say("What calls it?")
    assert reply.kind is MessageKind.CLARIFICATION and reply.clarification.reason == "unresolved_reference"
    assert any("no longer exist" in note and "1 no longer exist" in note for note in reply.limitations)


def test_earlier_answers_are_marked_in_the_model_context(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    provider = chat.manager._ai.provider()
    chat.say("Where is AuthService.authenticate defined?")
    env.graphs.build(str(root))
    chat.say("What calls it?")
    last = provider.requests[-1].messages[0].content
    assert "TRACE (answer, confidence HIGH, from an earlier analysis):" in last


def test_a_pending_clarification_with_changed_candidates_is_dropped(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    assert chat.say("What calls save?").kind is MessageKind.CLARIFICATION
    models = root / "backend/models.py"
    models.write_text(models.read_text(encoding="utf-8").replace("    def save(self):\n        return False\n", "    pass\n"),
                      encoding="utf-8", newline="")
    env.graphs.build(str(root))
    reply = chat.say("2")  # SuperAdmin.save no longer exists: "2" is not a valid choice any more
    assert reply.resolved_references == [] and reply.interpreted_question is None
    assert not chat.manager.get(chat.id).metadata.pending_clarification


def test_candidates_without_an_end_line_do_not_count_as_moved(fresh) -> None:  # type: ignore[no-untyped-def]
    chat, env, root = fresh()
    assert chat.say("What calls save?").kind is MessageKind.CLARIFICATION  # candidates come without end lines
    env.graphs.build(str(root))  # nothing changed
    reply = chat.say("2")
    assert any("0 moved, 0 no longer exist" in note for note in reply.limitations)
    assert reply.interpreted_question == "What calls `backend/models.py::SuperAdmin.save`?"
