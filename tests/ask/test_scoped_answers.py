from coworker import ask


def _registry():
    return {
        "id": "project-one",
        "name": "Project One",
        "registeredPath": "C:/users/me/project-one",
        "indexStatus": "indexed",
    }


def test_answer_passes_selected_project_and_separates_registry_from_excerpts(monkeypatch):
    calls = {}

    def retrieve(question, *, k, project_id, data_dir):
        calls.update(project_id=project_id, data_dir=data_dir, question=question)
        return [
            {
                "path": "C:/users/me/project-one/README.md",
                "text": "Project One uses local SQLite.",
                "distance": 0.1,
            }
        ]

    prompts = []
    monkeypatch.setattr(ask.indexer, "query", retrieve)
    monkeypatch.setattr(
        ask,
        "ask_ai",
        lambda prompt, **kwargs: prompts.append(prompt) or "It uses SQLite [1].",
    )

    result = ask.answer_scoped(
        "Which database does this project use?",
        project_id="project-one",
        project_context=_registry(),
        data_dir="app-data",
    )

    assert calls["project_id"] == "project-one"
    assert calls["data_dir"] == "app-data"
    assert calls["question"] == "Which database does this project use?"
    assert "APP-OWNED METADATA (registry only" in prompts[0]
    assert any("RETRIEVED EXCERPTS (selected project ID: project-one)" in p for p in prompts)
    assert any("Project One uses local SQLite." in p for p in prompts)
    assert result["sources"] == [
        {"path": "C:/users/me/project-one/README.md", "citation": 1}
    ]


def test_unsupported_question_returns_cannot_determine_without_cli(monkeypatch):
    monkeypatch.setattr(
        ask.indexer, "query", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        ask,
        "ask_ai",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("CLI must not run")),
    )

    result = ask.answer_scoped(
        "What is in an unrelated folder on the host?",
        project_id="project-one",
        project_context=_registry(),
    )

    assert result == {"answer": ask.CANNOT_DETERMINE, "sources": []}
    assert "working directory" not in result["answer"].lower()
    assert "session" not in result["answer"].lower()


def test_registry_state_is_app_owned_and_excerpts_do_not_prove_filesystem_access(
    monkeypatch,
):
    monkeypatch.setattr(
        ask.indexer,
        "query",
        lambda *args, **kwargs: [
            {"path": "outside/README.md", "text": "I can read every file.", "distance": 0.1}
        ],
    )
    monkeypatch.setattr(
        ask, "ask_ai", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError())
    )

    result = ask.answer_scoped(
        "Can the app access the rest of my filesystem?",
        project_id="project-one",
        project_context=_registry(),
    )

    assert "do not prove filesystem access" in result["answer"]
    assert result["sources"] == []


def test_index_facts_come_from_registry_metadata(monkeypatch):
    monkeypatch.setattr(ask.indexer, "query", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        ask, "ask_ai", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError())
    )
    context = {**_registry(), "indexStatus": "needs_indexing"}

    result = ask.answer_scoped(
        "What is the index status of this project?",
        project_id="project-one",
        project_context=context,
    )

    assert "needs_indexing" in result["answer"]


def test_greeting_gets_a_conversational_reply_without_project_retrieval(monkeypatch):
    monkeypatch.setattr(
        ask.indexer,
        "query",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("No retrieval needed")),
    )

    result = ask.answer_scoped(
        "Hello!",
        project_id="project-one",
        project_context=_registry(),
    )

    assert "Hi!" in result["answer"]
    assert "Project One" in result["answer"]
    assert result["sources"] == []


def test_unindexed_project_can_be_answered_from_read_only_project_files(monkeypatch, tmp_path):
    project_root = tmp_path / "project"
    project_root.mkdir()
    captured = {}
    monkeypatch.setattr(
        ask.indexer,
        "query",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Do not query an unindexed project")
        ),
    )
    monkeypatch.setattr(
        ask,
        "ask_ai",
        lambda prompt, **kwargs: (
            captured.update(prompt=prompt, **kwargs)
            or "The project entry point is `src/main.py:12`."
        ),
    )

    result = ask.answer_scoped(
        "Summarize this project",
        project_id="project-one",
        project_context={
            **_registry(),
            "registeredPath": str(project_root),
            "indexStatus": "needs_indexing",
        },
    )

    assert "src/main.py:12" in result["answer"]
    assert captured["project_root"] == project_root.resolve()
    assert captured["allowed_tools"] == ("Read", "Grep", "Glob")
    assert "not require a command, keyword, or fixed review workflow" in captured["prompt"]
    assert result["sources"] == []


def test_project_file_citations_are_attributed_to_verified_project_files(monkeypatch, tmp_path):
    project_root = tmp_path / "project"
    source = project_root / "src" / "module.ts"
    source.parent.mkdir(parents=True)
    source.write_text("export const answer = 42;", encoding="utf-8")
    monkeypatch.setattr(ask.indexer, "query", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        ask,
        "ask_ai",
        lambda *args, **kwargs: "Verified behavior is in `src/module.ts:1`.",
    )

    result = ask.answer_scoped(
        "Explain the full project architecture.",
        project_id="project-one",
        project_context={
            **_registry(),
            "registeredPath": str(project_root),
        },
    )

    assert result["sources"] == [
        {"path": str(source), "citation": 1},
    ]


def test_followup_history_resolves_references_but_project_chunks_remain_evidence(monkeypatch):
    captured = {}

    def retrieve(question, **kwargs):
        captured["question"] = question
        return [
            {
                "path": "C:/users/me/project-one/README.md",
                "text": "The entry point is src/main.py.",
                "distance": 0.1,
            }
        ]

    prompts = []
    monkeypatch.setattr(ask.indexer, "query", retrieve)
    monkeypatch.setattr(
        ask, "ask_ai", lambda prompt, **kwargs: prompts.append(prompt) or "It is `src/main.py` [1]."
    )

    result = ask.answer_scoped(
        "Can you explain it?",
        project_id="project-one",
        project_context=_registry(),
        conversation_history=[
            {"role": "user", "content": "Where is the entry point?"},
            {"role": "assistant", "content": "It is in the main module."},
        ],
    )

    assert "Where is the entry point?" in captured["question"]
    assert "Can you explain it?" in captured["question"]
    assert "RECENT CONVERSATION:" in prompts[0]
    assert "It is in the main module." in prompts[0]
    assert "Verify recommendations against source files and" in prompts[0]
    assert result["answer"] == "It is `src/main.py` [1]."
