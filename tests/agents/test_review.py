from coworker.agents import review_project


def test_review_agents_scan_project_architecture_and_import_anomalies(tmp_path):
    root = tmp_path / "project"
    (root / "pkg").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "node_modules" / "ignored").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "sample"\n', encoding="utf-8"
    )
    (root / "pkg" / "a.py").write_text(
        "from . import b\n# TODO: finish this module\n", encoding="utf-8"
    )
    (root / "pkg" / "b.py").write_text(
        "from . import a\nfrom . import missing\n", encoding="utf-8"
    )
    (root / "src" / "api.ts").write_text(
        "import { data } from './service';\napp.get('/health', handler);\n",
        encoding="utf-8",
    )
    (root / "src" / "service.ts").write_text(
        "import { api } from './api';\n", encoding="utf-8"
    )
    (root / "src" / "missing-import.ts").write_text(
        "import value from './not-present';\n", encoding="utf-8"
    )
    (root / "node_modules" / "ignored" / "library.js").write_text(
        "export const ignored = true;", encoding="utf-8"
    )

    report = review_project(root, "Sample")
    agents = {agent["id"]: agent for agent in report["agents"]}
    anomaly_titles = [
        finding["title"] for finding in agents["anomalies"]["findings"]
    ]

    assert report["projectName"] == "Sample"
    assert report["filesScanned"] == 6
    assert report["scope"].startswith("Read-only local scan")
    assert "local" in report["scope"]
    assert "sample" in agents["architect"]["summary"].casefold()
    assert "HTTP route" in [
        finding["title"] for finding in agents["architect"]["findings"]
    ]
    assert anomaly_titles.count("Circular module dependency") == 2
    assert anomaly_titles.count("Unresolved relative import") == 2
    assert any(
        finding["title"] == "Follow-up marker"
        for finding in agents["maintainability"]["findings"]
    )
