import asyncio

from coworker.mcp_server import Runtime, build_server
from coworker.storage.sqlite import Store


def _call(server, name, args=None):
    return asyncio.run(server.call_tool(name, args or {}))


def test_tools_registered_and_project_flow(tmp_path):
    store = Store(tmp_path / "app.db")
    server = build_server(Runtime(store=store, data_dir=tmp_path))
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"list_projects", "register_project", "send_message", "run_terminal_command", "put_settings"} <= names
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_text("hi")
    _call(server, "register_project", {"name": "p", "path": str(folder)})
    projects = store.list_projects()
    assert len(projects) == 1
    out = _call(server, "read_project_file", {"project_id": projects[0]["id"], "path": "a.txt"})
    assert "hi" in str(out)
