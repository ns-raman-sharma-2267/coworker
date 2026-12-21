import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path

from .config import CFG, DATA_DIR, PROJECTS_ROOT

logger = logging.getLogger(__name__)

CHUNK, OVERLAP = 1800, 200
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
MANIFEST = DATA_DIR / "manifest.json"
_model = None
_model_lock = threading.Lock()


def embedder():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                logger.info("Loading embedding model %s; first run may download it", EMBED_MODEL)
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(EMBED_MODEL)
                logger.info("Embedding model ready")
    return _model


def collection(data_dir=None):
    import chromadb

    root = Path(data_dir) if data_dir else DATA_DIR
    root.mkdir(parents=True, exist_ok=True)
    logger.info("Opening vector database at %s", root / "chroma")
    client = chromadb.PersistentClient(path=str(root / "chroma"))
    return client.get_or_create_collection(
        "projects", metadata={"hnsw:space": "cosine"}
    )


def iter_files(root):
    include = set(CFG["index"]["include_ext"])
    exclude_dirs = set(CFG["index"]["exclude_dirs"])
    exclude_files = set(CFG["index"]["exclude_files"])
    directories = 0
    for dirpath, dirnames, filenames in os.walk(root):
        directories += 1
        if directories == 1 or directories % 100 == 0:
            logger.info("Scanned %d directories; currently in %s", directories, dirpath)
        dirnames[:] = [name for name in dirnames if name not in exclude_dirs]
        for name in filenames:
            path = Path(dirpath) / name
            if name in exclude_files or path.suffix.lower() not in include:
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                logger.warning("Skipping file that disappeared during scan: %s", path)
                continue
            if size <= CFG["index"]["max_file_kb"] * 1024:
                yield path


def chunk_text(text, size=CHUNK, overlap=OVERLAP):
    chunks, buffer = [], ""
    for line in text.splitlines(keepends=True):
        if buffer and len(buffer) + len(line) > size:
            chunks.append(buffer)
            buffer = buffer[-overlap:]
        buffer += line
    if buffer.strip():
        chunks.append(buffer)
    return chunks


def sha(value):
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()


def project_of(path):
    try:
        return path.relative_to(PROJECTS_ROOT).parts[0]
    except (ValueError, IndexError):
        return "_root"


def _delete_file_chunks(col, project_id, path):
    col.delete(where={"$and": [{"project_id": project_id}, {"path": path}]})


CHECKPOINT_FILES = 10
CHECKPOINT_SECONDS = 15.0


def _write_manifest(path, manifest):
    """Atomic write so a crash mid-checkpoint can never leave a torn manifest."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest), encoding="utf-8")
    os.replace(tmp, path)


def index_project(root, project_id, data_dir=None, progress=None):
    """Incrementally index one registered root under its immutable app project ID.

    Resumable: the manifest is checkpointed every few files, so an interrupted run
    skips everything already embedded the next time. `progress(done, total, current,
    stats)` is called as files complete.
    """
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Registered project path is not a directory.")
    if not project_id:
        raise ValueError("A registered project ID is required.")

    base = Path(data_dir) if data_dir else DATA_DIR
    manifest_path = base / "manifests" / f"{sha(project_id)}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {}
    )
    col = collection(base)
    seen = set()
    stats = {"indexed": 0, "skipped": 0, "removed": 0}
    files = list(iter_files(root))
    total = len(files)
    last_checkpoint = time.monotonic()
    since_checkpoint = 0
    if progress:
        progress(0, total, None, stats)

    for position, path in enumerate(files, start=1):
        key = str(path.resolve())
        seen.add(key)
        text = path.read_text(encoding="utf-8", errors="ignore")
        digest = sha(text)
        if manifest.get(key) == digest:
            stats["skipped"] += 1
            if progress:
                progress(position, total, key, stats)
            continue

        _delete_file_chunks(col, project_id, key)
        chunks = chunk_text(text)
        if chunks:
            vectors = embedder().encode(chunks, normalize_embeddings=True).tolist()
            prefix = sha(f"{project_id}\0{key}")[:24]
            col.add(
                ids=[f"{prefix}:{i}" for i in range(len(chunks))],
                documents=chunks,
                embeddings=vectors,
                metadatas=[
                    {"path": key, "project_id": project_id} for _ in chunks
                ],
            )
        manifest[key] = digest
        stats["indexed"] += 1
        since_checkpoint += 1
        if since_checkpoint >= CHECKPOINT_FILES or time.monotonic() - last_checkpoint >= CHECKPOINT_SECONDS:
            _write_manifest(manifest_path, manifest)
            since_checkpoint, last_checkpoint = 0, time.monotonic()
        if progress:
            progress(position, total, key, stats)

    for key in set(manifest) - seen:
        _delete_file_chunks(col, project_id, key)
        del manifest[key]
        stats["removed"] += 1

    _write_manifest(manifest_path, manifest)
    logger.info("Project %s indexing complete: %s", project_id, stats)
    return stats


def index_all():
    """Retain the original development index command for the configured projects root."""
    logger.info("Starting legacy index under %s", PROJECTS_ROOT)
    col = collection()
    manifest = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.exists() else {}
    seen, stats = set(), {"indexed": 0, "skipped": 0, "removed": 0}
    for path in iter_files(PROJECTS_ROOT):
        key = str(path)
        seen.add(key)
        text = path.read_text(encoding="utf-8", errors="ignore")
        digest = sha(text)
        if manifest.get(key) == digest:
            stats["skipped"] += 1
            continue
        col.delete(where={"path": key})
        chunks = chunk_text(text)
        if chunks:
            vectors = embedder().encode(chunks, normalize_embeddings=True).tolist()
            legacy_project_id = project_of(path)
            prefix = sha(key)[:24]
            col.add(
                ids=[f"{prefix}:{i}" for i in range(len(chunks))],
                documents=chunks,
                embeddings=vectors,
                metadatas=[
                    {
                        "path": key,
                        "project": legacy_project_id,
                        "project_id": legacy_project_id,
                    }
                    for _ in chunks
                ],
            )
        manifest[key] = digest
        stats["indexed"] += 1
    for key in set(manifest) - seen:
        col.delete(where={"path": key})
        del manifest[key]
        stats["removed"] += 1
    MANIFEST.write_text(json.dumps(manifest), encoding="utf-8")
    logger.info("Legacy indexing complete: %s", stats)
    return stats


def query(question, k=5, project=None, *, project_id=None, data_dir=None):
    """Retrieve within an explicit app project ID; `project` remains for CLI compatibility."""
    selected_id = project_id if project_id is not None else project
    if not selected_id:
        raise ValueError("Project-scoped retrieval requires an explicit project ID.")
    col = collection(data_dir)
    if col.count() == 0:
        return []
    vector = embedder().encode(
        [QUERY_PREFIX + question], normalize_embeddings=True
    ).tolist()
    result = col.query(
        query_embeddings=vector,
        n_results=min(k, col.count()),
        where={"project_id": selected_id},
    )
    return [
        {"path": metadata["path"], "text": document, "distance": distance}
        for document, metadata, distance in zip(
            result["documents"][0],
            result["metadatas"][0],
            result["distances"][0],
        )
    ]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(index_all())
