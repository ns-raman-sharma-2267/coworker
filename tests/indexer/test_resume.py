import pytest

from coworker import indexer, indexing
from coworker.locks import FileLock
from coworker.storage.sqlite import Store


class Vectors(list):
    def tolist(self):
        return list(self)


class Embedder:
    def __init__(self, fail_after=None):
        self.calls, self.fail_after = 0, fail_after

    def encode(self, texts, **kwargs):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise RuntimeError("simulated crash")
        return Vectors([[1.0] for _ in texts])


class Collection:
    def __init__(self):
        self.rows = {}

    def delete(self, *, where):
        filters = where.get("$and", [where])
        self.rows = {
            k: r for k, r in self.rows.items()
            if not all(r["metadata"].get(a) == b for f in filters for a, b in f.items())
        }

    def add(self, *, ids, documents, embeddings, metadatas):
        for key, doc, meta in zip(ids, documents, metadatas):
            self.rows[key] = {"document": doc, "metadata": meta}


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "proj"
    folder.mkdir()
    for i in range(25):
        (folder / f"f{i:02}.md").write_text(f"file number {i}\n", encoding="utf-8")
    collection = Collection()
    monkeypatch.setattr(indexer, "collection", lambda data_dir=None: collection)
    return folder, collection, tmp_path / "data"


def test_interrupted_run_resumes_from_checkpoint_without_duplicates(project, monkeypatch):
    folder, collection, data = project
    crashing = Embedder(fail_after=12)
    monkeypatch.setattr(indexer, "embedder", lambda: crashing)
    with pytest.raises(RuntimeError):
        indexer.index_project(folder, "p1", data_dir=data)

    monkeypatch.setattr(indexer, "embedder", lambda: Embedder())
    stats = indexer.index_project(folder, "p1", data_dir=data)

    assert stats["skipped"] == 10          # the checkpoint written after file 10 was honoured
    assert stats["indexed"] == 15          # files 11-25, including the two redone after the crash
    assert len(collection.rows) == 25      # redone files replaced their chunks, nothing duplicated


def test_progress_reports_every_file_and_ends_at_total(project, monkeypatch):
    folder, _, data = project
    monkeypatch.setattr(indexer, "embedder", lambda: Embedder())
    seen = []
    indexer.index_project(folder, "p1", data_dir=data, progress=lambda d, t, c, s: seen.append((d, t)))
    assert seen[0] == (0, 25) and seen[-1] == (25, 25)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)


def test_stale_indexing_becomes_interrupted_then_resumes(project, monkeypatch):
    folder, collection, data = project
    monkeypatch.setattr(indexer, "embedder", lambda: Embedder())
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    assert store.try_start_indexing("p1")                      # simulate a run that then got killed

    reopened = Store(data)                                     # app restart
    row = reopened.get_project("p1")
    assert row["indexStatus"] == "interrupted" and "resume" in row["indexError"]

    assert indexing.resume_interrupted(reopened, indexer, data) == ["p1"]
    done = reopened.get_project("p1")
    assert done["indexStatus"] == "indexed"
    assert done["progress"]["done"] == done["progress"]["total"] == 25


def test_restart_leaves_a_run_owned_by_another_live_process_alone(project):
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")
    with FileLock(data / "locks" / "index-p1.lock") as lock:   # e.g. the background service
        assert lock.acquire()
        assert Store(data).get_project("p1")["indexStatus"] == "indexing"


def test_run_index_records_progress_and_survives_legacy_indexers(project):
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")

    class Legacy:  # signature has no `progress` kwarg, like older injected indexers
        @staticmethod
        def index_project(root, project_id, *, data_dir):
            return {"indexed": 3, "skipped": 1, "removed": 0}

    indexing.run_index(store, Legacy, data, "p1")
    assert store.get_project("p1")["indexStatus"] == "indexed"


def test_run_index_never_leaves_project_stuck_when_the_job_cannot_start(project, monkeypatch):
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")

    def broken_lock(self):
        raise PermissionError("cannot open lock file")

    monkeypatch.setattr(FileLock, "acquire", broken_lock)
    indexing.run_index(store, indexer, data, "p1")
    row = store.get_project("p1")
    assert row["indexStatus"] == "failed" and row["indexError"]


def test_reconcile_fails_a_claimed_job_nobody_is_running(project):
    from datetime import UTC, datetime, timedelta
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")
    assert indexing.reconcile_stuck(store, data) == []                        # fresh claim: give it time to start
    later = datetime.now(UTC) + timedelta(seconds=indexing.START_GRACE_SECONDS + 5)
    assert indexing.reconcile_stuck(store, data, now=later) == ["p1"]
    row = store.get_project("p1")
    assert row["indexStatus"] == "failed" and "Retry" in row["indexError"]


def test_reconcile_fails_a_hung_job_but_not_a_busy_one(project):
    from datetime import UTC, datetime, timedelta
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")
    with FileLock(data / "locks" / "index-p1.lock") as lock:
        assert lock.acquire()
        soon = datetime.now(UTC) + timedelta(seconds=indexing.START_GRACE_SECONDS + 5)
        assert indexing.reconcile_stuck(store, data, now=soon) == []          # lock held, recent: still working
        hung = datetime.now(UTC) + timedelta(seconds=indexing.STALL_SECONDS + 5)
        assert indexing.reconcile_stuck(store, data, now=hung) == ["p1"]
    assert "stalled" in store.get_project("p1")["indexError"]


def test_failed_index_reports_the_actual_error(project, monkeypatch):
    folder, _, data = project
    store = Store(data)
    store.add_project("p1", "proj", str(folder))
    store.try_start_indexing("p1")

    class Broken:
        @staticmethod
        def index_project(root, project_id, *, data_dir, progress=None):
            raise RuntimeError("embedding model not found")

    indexing.run_index(store, Broken, data, "p1")
    row = store.get_project("p1")
    assert row["indexStatus"] == "failed" and "embedding model not found" in row["indexError"]
