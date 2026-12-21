import pytest
from fastapi.testclient import TestClient

from coworker import agent_library, agent_rag, team
from coworker.api.app import create_app
from coworker.storage.sqlite import Store


@pytest.fixture(autouse=True)
def no_vectors(monkeypatch):
    """Keep tests off the embedding model: force the keyword fallback."""

    def unavailable(*args, **kwargs):
        raise RuntimeError("no vector model in tests")

    monkeypatch.setattr(agent_rag, "_vector_search", unavailable)


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / ".github-private"
    (root / "agents").mkdir(parents=True)
    (root / "skills" / "sql").mkdir(parents=True)
    (root / "skills" / "sql" / "SKILL.md").write_text(
        "---\nname: sql-tuning\ndescription: indexes\n---\n# SQL\n## Indexing\nAdd covering indexes for slow queries.\n",
        encoding="utf-8",
    )
    filler = "\n\n".join(f"Filler paragraph {i} " + "x" * 400 for i in range(30))
    (root / "agents" / "db.agent.md").write_text(
        "---\nname: db-architect\ndescription: Designs schemas and tunes slow database queries\n---\n"
        "#file:../../.github-private/skills/sql/SKILL.md\n"
        "# DB Architect\n## Role\nYou are a database architect.\n"
        f"## Reference\n{filler}\n## Migrations\nAlways write reversible migrations with rollback.\n",
        encoding="utf-8",
    )
    (root / "agents" / "ui.agent.md").write_text(
        "---\nname: ui-designer\ndescription: Reviews React components and CSS layout\n---\n# UI\nPolish layouts.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("COWORKER_AGENTS_DIR", str(root))
    return root


def test_heading_tree_ignores_fenced_headings_and_keeps_breadcrumbs():
    body = "intro\n# A\ntext a\n## B\ntext b\n```\n# not a heading\n```\n# C\ntext c"
    chunks = agent_rag.chunk_tree(agent_rag.parse_sections(body))
    paths = [c["path"] for c in chunks]
    assert paths == ["", "A", "A > B", "C"]
    assert "# not a heading" in chunks[2]["text"]
    assert chunks[2]["text"].startswith("[A > B]")


def test_giant_paragraph_is_split_to_the_limit():
    chunks = agent_rag.chunk_tree(agent_rag.parse_sections("# T\n" + "y" * 5000), limit=1000)
    assert len(chunks) > 1 and all(len(c["text"]) < 2200 for c in chunks)


def test_keyword_index_ranks_by_idf_and_returns_top_k():
    docs = [
        {"text": "reversible database migrations with rollback"},
        {"text": "react component layout"},
        {"text": "database database database"},
    ]
    top = agent_rag.KeywordIndex(docs).search("rollback migrations", 1)
    assert top == [docs[0]]


def test_library_records_includes_and_inlines_skill(library, tmp_path):
    agents = {a["id"]: a for a in agent_library.list_agents(tmp_path)}
    db = agents["lib:agents/db.agent.md"]
    assert db["includes"] == ["lib:skills/sql/SKILL.md"]
    assert "covering indexes" in db["prompt"] and "covering indexes" not in db["raw"]


def test_large_agent_gets_core_plus_only_relevant_chunks(library, tmp_path):
    by_id = {a["id"]: a for a in agent_library.list_agents(tmp_path)}
    db = by_id["lib:agents/db.agent.md"]
    persona = agent_rag.build_persona(tmp_path, db, by_id, "how should I write a migration with rollback?")
    assert "You are a database architect" in persona
    assert "reversible migrations" in persona
    assert len(persona) < len(db["prompt"]) / 2
    small = by_id["lib:agents/ui.agent.md"]
    assert "Polish layouts." in agent_rag.build_persona(tmp_path, small, by_id, "anything")


def test_route_picks_best_matching_agents(library, tmp_path):
    agents = agent_library.list_agents(tmp_path)
    picked = agent_rag.route(tmp_path, "my database query is slow", agents, k=1)
    assert [a["name"] for a in picked] == ["db-architect"]


def test_team_runs_specialists_in_parallel_then_synthesizes(library, tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    calls = []

    def fake_ask(prompt, allowed_tools=(), project_root=None):
        calls.append((prompt, allowed_tools))
        return "synthesis" if "You lead a review team" in prompt else "report: schema.sql:3"

    result = team.answer_team(
        "database layout review",
        project_id="p1",
        project_context={"id": "p1", "name": "Proj", "registeredPath": str(project), "indexStatus": "needs_indexing"},
        data_dir=tmp_path,
        k_agents=2,
        ask=fake_ask,
    )
    specialists = [c for c in calls if "You lead a review team" not in c[0]]
    assert len(specialists) == 2
    assert all(tools == ("Read", "Grep", "Glob") for _, tools in specialists)
    assert result["answer"].startswith("synthesis")
    assert {a["name"] for a in result["agents"]} == {"db-architect", "ui-designer"}


def test_team_endpoint_persists_exchange(library, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    captured = {}

    def runner(question, *, project_id, project_context, data_dir, conversation_history):
        captured["question"] = question
        return {"answer": "team answer", "sources": [], "agents": [{"id": "x", "name": "x"}]}

    app = create_app(store=Store(tmp_path / "data"), data_dir=tmp_path / "data", team_runner=runner)
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "P", "path": str(folder)}).json()["project"]
    chat = client.post(f"/api/projects/{project['id']}/chats", json={}).json()["chat"]
    response = client.post(
        f"/api/projects/{project['id']}/chats/{chat['id']}/team", json={"content": "review it"}
    )
    assert response.status_code == 201
    assert response.json()["answer"] == "team answer"
    messages = client.get(f"/api/projects/{project['id']}/chats/{chat['id']}/messages").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
