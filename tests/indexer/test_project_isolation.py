from coworker import indexer


class FakeEmbeddings:
    def encode(self, texts, **kwargs):
        return FakeVectors([[float(len(texts))] for _ in texts])


class FakeVectors(list):
    def tolist(self):
        return list(self)


class FakeCollection:
    def __init__(self):
        self.rows = {}
        self.last_where = None

    def count(self):
        return len(self.rows)

    def delete(self, *, where):
        if "$and" in where:
            filters = where["$and"]
        else:
            filters = [where]
        self.rows = {
            key: row
            for key, row in self.rows.items()
            if not all(row["metadata"].get(k) == v for item in filters for k, v in item.items())
        }

    def add(self, *, ids, documents, embeddings, metadatas):
        for key, document, metadata in zip(ids, documents, metadatas):
            self.rows[key] = {"document": document, "metadata": metadata}

    def query(self, *, query_embeddings, n_results, where):
        self.last_where = where
        matching = [
            row for row in self.rows.values()
            if all(row["metadata"].get(k) == v for k, v in where.items())
        ][:n_results]
        return {
            "documents": [[row["document"] for row in matching]],
            "metadatas": [[row["metadata"] for row in matching]],
            "distances": [[0.1 for _ in matching]],
        }


def test_same_named_files_are_stored_and_retrieved_by_registered_project_id(
    tmp_path, monkeypatch
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "README.md").write_text("Alpha project content.", encoding="utf-8")
    (second / "README.md").write_text("Bravo project content.", encoding="utf-8")

    collection = FakeCollection()
    monkeypatch.setattr(indexer, "collection", lambda data_dir=None: collection)
    monkeypatch.setattr(indexer, "embedder", lambda: FakeEmbeddings())

    indexer.index_project(first, "registered-alpha", data_dir=tmp_path / "app-data")
    indexer.index_project(second, "registered-bravo", data_dir=tmp_path / "app-data")

    alpha = indexer.query(
        "project content", project_id="registered-alpha", data_dir=tmp_path / "app-data"
    )
    bravo = indexer.query(
        "project content", project_id="registered-bravo", data_dir=tmp_path / "app-data"
    )

    assert len(alpha) == len(bravo) == 1
    assert alpha[0]["text"] == "Alpha project content."
    assert bravo[0]["text"] == "Bravo project content."
    assert alpha[0]["path"].endswith("README.md")
    assert bravo[0]["path"].endswith("README.md")
    assert collection.last_where == {"project_id": "registered-bravo"}
