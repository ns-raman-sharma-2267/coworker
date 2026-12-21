from fastapi.testclient import TestClient

from coworker import agents
from coworker.api.app import create_app
from coworker.cli import CLIError
from coworker.storage.sqlite import Store


def test_registry_and_current_chat_context_include_only_app_registered_metadata(tmp_path):
    folder = tmp_path / "approved-folder"
    folder.mkdir()
    captured = {}

    def answerer(question, *, project_id, project_context, data_dir, conversation_history):
        captured.update(
            project_id=project_id,
            project_context=project_context,
            conversation_history=conversation_history,
        )
        return {"answer": "Grounded response.", "sources": []}

    app = create_app(
        store=Store(tmp_path / "app-data"),
        data_dir=tmp_path / "app-data",
        answerer=answerer,
    )
    client = TestClient(app)
    assert client.get("/api/projects").json() == {"projects": []}

    registered = client.post(
        "/api/projects", json={"name": "Approved", "path": str(folder)}
    )
    assert registered.status_code == 201
    project = registered.json()["project"]
    assert project["path"] == str(folder.resolve())
    assert project["indexStatus"] == "needs_indexing"
    assert len(client.get("/api/projects").json()["projects"]) == 1

    chat_response = client.post(
        f"/api/projects/{project['id']}/chats", json={"title": "Notes"}
    )
    assert chat_response.status_code == 201
    chat = chat_response.json()["chat"]
    response = client.post(
        f"/api/projects/{project['id']}/chats/{chat['id']}/messages",
        json={"content": "What is available?"},
    )

    assert response.status_code == 201
    assert captured["project_id"] == project["id"]
    assert captured["project_context"] == {
        "id": project["id"],
        "name": "Approved",
        "registeredPath": str(folder.resolve()),
        "indexStatus": "needs_indexing",
    }
    assert captured["conversation_history"] == []
    assert response.json()["projectContext"] == captured["project_context"]
    assert response.json()["message"]["sources"] == []


def test_send_message_includes_answer_sources_in_message_contract(tmp_path):
    folder = tmp_path / "source-project"
    folder.mkdir()
    source = {"path": str(folder / "README.md"), "citation": 1}
    client = TestClient(
        create_app(
            store=Store(tmp_path / "app-data"),
            answerer=lambda *args, **kwargs: {
                "answer": "A sourced answer [1].",
                "sources": [source],
            },
        )
    )
    project = client.post(
        "/api/projects", json={"name": "Source project", "path": str(folder)}
    ).json()["project"]
    chat = client.post(
        f"/api/projects/{project['id']}/chats", json={}
    ).json()["chat"]

    response = client.post(
        f"/api/projects/{project['id']}/chats/{chat['id']}/messages",
        json={"content": "Question"},
    )

    assert response.status_code == 201
    assert response.json()["message"]["sources"] == [source]
    assert response.json()["sources"] == [source]
    assert client.get(
        f"/api/projects/{project['id']}/chats/{chat['id']}/messages"
    ).json()["messages"][0]["content"] == "Question"
    assert client.get(f"/api/projects/{project['id']}/chats").json()["chats"][0]["title"] == "Question"


def test_followup_receives_only_prior_messages_from_same_chat(tmp_path):
    folder = tmp_path / "followups"
    folder.mkdir()
    received_history = []

    def answerer(question, *, conversation_history, **kwargs):
        received_history.append(conversation_history)
        return {"answer": f"Reply to: {question}", "sources": []}

    client = TestClient(
        create_app(store=Store(tmp_path / "app-data"), answerer=answerer)
    )
    project = client.post(
        "/api/projects", json={"name": "Followups", "path": str(folder)}
    ).json()["project"]
    chat = client.post(
        f"/api/projects/{project['id']}/chats", json={}
    ).json()["chat"]
    messages_url = f"/api/projects/{project['id']}/chats/{chat['id']}/messages"

    assert client.post(messages_url, json={"content": "Explain the entry point"}).status_code == 201
    assert client.post(messages_url, json={"content": "Can you show an example?"}).status_code == 201

    assert received_history[0] == []
    assert [message["role"] for message in received_history[1]] == ["user", "assistant"]
    assert received_history[1][0]["content"] == "Explain the entry point"
    assert received_history[1][1]["content"] == "Reply to: Explain the entry point"


def test_chat_is_conversational_and_can_review_unindexed_projects(tmp_path, monkeypatch):
    folder = tmp_path / "not-yet-indexed"
    folder.mkdir()
    from coworker import ask

    monkeypatch.setattr(
        ask,
        "ask_ai",
        lambda *args, **kwargs: (
            "The registered project contains no readable files to summarize yet."
        ),
    )
    client = TestClient(create_app(store=Store(tmp_path / "app-data")))
    project = client.post(
        "/api/projects", json={"name": "New project", "path": str(folder)}
    ).json()["project"]
    chat = client.post(
        f"/api/projects/{project['id']}/chats", json={}
    ).json()["chat"]
    messages_url = f"/api/projects/{project['id']}/chats/{chat['id']}/messages"

    greeting = client.post(messages_url, json={"content": "Hello"})
    not_ready = client.post(messages_url, json={"content": "Summarize this project"})

    assert greeting.status_code == 201
    assert "Hi!" in greeting.json()["answer"]
    assert not_ready.status_code == 201
    assert "no readable files" in not_ready.json()["answer"]


def test_chats_cannot_be_read_through_another_project_route(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    client = TestClient(
        create_app(
            store=Store(tmp_path / "app-data"),
            answerer=lambda *args, **kwargs: {"answer": "ok", "sources": []},
        )
    )
    ids = []
    for path in (first, second):
        ids.append(
            client.post(
                "/api/projects", json={"name": path.name, "path": str(path)}
            ).json()["project"]["id"]
        )
    chat = client.post(
        f"/api/projects/{ids[0]}/chats", json={"title": "Private to first"}
    ).json()["chat"]

    response = client.get(
        f"/api/projects/{ids[1]}/chats/{chat['id']}/messages"
    )
    assert response.status_code == 404


def test_project_agent_review_only_scans_the_registered_project(tmp_path, monkeypatch):
    folder = tmp_path / "registered"
    folder.mkdir()
    client = TestClient(create_app(store=Store(tmp_path / "app-data")))
    project = client.post(
        "/api/projects", json={"name": "Registered", "path": str(folder)}
    ).json()["project"]
    calls = []

    def review(path, name):
        calls.append((path, name))
        return {
            "projectName": name,
            "scope": "Read-only local scan.",
            "filesScanned": 2,
            "fileTypes": {".ts": 2},
            "scanWarnings": [],
            "agents": [],
            "agentReviews": [
                {"id": "architect", "name": "Architecture Agent", "content": "Reviewed."}
            ],
        }

    monkeypatch.setattr(agents, "review_project_with_agents", review)

    response = client.post(f"/api/projects/{project['id']}/agents/review")

    assert response.status_code == 200
    assert response.json()["report"]["filesScanned"] == 2
    assert response.json()["report"]["agentReviews"][0]["content"] == "Reviewed."
    assert calls == [(str(folder.resolve()), "Registered")]


def test_project_agents_reject_unregistered_projects(tmp_path):
    client = TestClient(create_app(store=Store(tmp_path / "app-data")))

    response = client.post("/api/projects/not-registered/agents/review")

    assert response.status_code == 404


def test_cli_failures_are_reported_without_claiming_the_cli_is_missing(tmp_path):
    folder = tmp_path / "cli-error"
    folder.mkdir()

    def answerer(*args, **kwargs):
        raise CLIError("Claude CLI failed; Copilot CLI is not authenticated.")

    client = TestClient(
        create_app(store=Store(tmp_path / "app-data"), answerer=answerer)
    )
    project = client.post(
        "/api/projects", json={"name": "CLI error", "path": str(folder)}
    ).json()["project"]
    chat = client.post(
        f"/api/projects/{project['id']}/chats", json={}
    ).json()["chat"]

    response = client.post(
        f"/api/projects/{project['id']}/chats/{chat['id']}/messages",
        json={"content": "Question"},
    )

    assert response.status_code == 503
    assert response.json()["error"]["message"] == (
        "Claude CLI failed; Copilot CLI is not authenticated."
    )


def test_unregistered_or_nonfolder_paths_cannot_be_added(tmp_path):
    client = TestClient(
        create_app(
            store=Store(tmp_path / "app-data"),
            answerer=lambda *args, **kwargs: {"answer": "ok", "sources": []},
        )
    )

    response = client.post(
        "/api/projects", json={"name": "Missing", "path": str(tmp_path / "missing")}
    )
    assert response.status_code == 400
    assert client.get("/api/projects").json() == {"projects": []}


def test_index_job_updates_only_the_registered_project_state(tmp_path):
    folder = tmp_path / "chosen"
    folder.mkdir()
    calls = []

    class Indexer:
        def index_project(self, root, project_id, *, data_dir):
            calls.append((root, project_id, data_dir))
            return {"indexed": 2, "skipped": 1, "removed": 0}

    app = create_app(
        store=Store(tmp_path / "app-data"),
        data_dir=tmp_path / "app-data",
        indexer_module=Indexer(),
        answerer=lambda *args, **kwargs: {"answer": "ok", "sources": []},
    )
    client = TestClient(app)
    project = client.post(
        "/api/projects", json={"name": "Chosen", "path": str(folder)}
    ).json()["project"]

    started = client.post(f"/api/projects/{project['id']}/index")
    assert started.status_code == 202
    assert started.json()["status"] == "indexing"
    status = client.get(f"/api/projects/{project['id']}/index-status").json()
    progress = status.pop("progress")
    assert status == {
        "status": "indexed",
        "indexed": 2,
        "skipped": 1,
        "removed": 0,
        "error": None,
    }
    assert progress["done"] == progress["total"] == 3
    assert calls == [(str(folder.resolve()), project["id"], app.state.data_dir)]
