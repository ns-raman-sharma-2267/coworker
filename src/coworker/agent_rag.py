"""Chunked retrieval over the agent library.

Data structures:
  * Section tree  - markdown headings form a tree; each chunk keeps its breadcrumb
                    ("Role > Hand-offs") so a retrieved snippet is self-explanatory.
  * Inverted index + heap - dependency-free keyword ranking, used when the vector
                    model is unavailable (offline first run, tests).
  * Chroma collection - vector search, scoped by owner so an agent only retrieves
                    from its own body and the skills it includes.
"""

import heapq
import json
import logging
import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import indexer

logger = logging.getLogger(__name__)

COLLECTION = "agent_library"
SMALL_PROMPT = 9_000     # at or below this, send the whole prompt
CORE_CHARS = 2_400       # always-included persona core
CHUNK_CHARS = 1_400
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_TOKEN = re.compile(r"[a-z0-9_]{3,}")
_lock = threading.Lock()


# --------------------------------------------------------------------------- tree
@dataclass
class Section:
    title: str
    level: int
    lines: list = field(default_factory=list)
    children: list = field(default_factory=list)

    @property
    def text(self):
        return "\n".join(self.lines).strip()


def parse_sections(body):
    """Build the heading tree. Headings inside code fences are ordinary text."""
    root = Section("", 0)
    stack = [root]
    in_fence = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if not match:
            stack[-1].lines.append(line)
            continue
        node = Section(match.group(2), len(match.group(1)))
        while stack[-1].level >= node.level:
            stack.pop()
        stack[-1].children.append(node)
        stack.append(node)
    return root


def _split(text, limit):
    parts, buffer = [], ""
    for paragraph in re.split(r"\n\s*\n", text):
        if buffer and len(buffer) + len(paragraph) + 2 > limit:
            parts.append(buffer)
            buffer = ""
        buffer = f"{buffer}\n\n{paragraph}" if buffer else paragraph
        while len(buffer) > limit * 1.5:           # one giant paragraph / table
            parts.append(buffer[:limit])
            buffer = buffer[limit:]
    if buffer.strip():
        parts.append(buffer)
    return parts


def chunk_tree(root, limit=CHUNK_CHARS):
    """Depth-first walk -> [{'path': 'A > B', 'text': ...}] in document order."""
    chunks = []

    def walk(node, trail):
        trail = [*trail, node.title] if node.title else trail
        text = node.text
        if text:
            crumb = " > ".join(trail)
            for part in _split(text, limit):
                chunks.append({"path": crumb, "text": f"[{crumb}]\n{part}" if crumb else part})
        for child in node.children:
            walk(child, trail)

    walk(root, [])
    return chunks


def _blocks(node):
    """Depth-first (heading + own text) blocks of a section subtree."""
    if node.title:
        block = (f"{'#' * node.level} {node.title}\n" + node.text).strip()
        if node.text or not node.children:
            yield block
    elif node.text:
        yield node.text
    for child in node.children:
        yield from _blocks(child)


def core_prompt(raw, limit=CORE_CHARS):
    """Always-on persona core: leading blocks in document order, cut at a block boundary."""
    pieces, used = [], 0
    for block in _blocks(parse_sections(raw)):
        if pieces and used + len(block) > limit:
            break
        pieces.append(block[:limit])
        used += len(block)
    return "\n\n".join(pieces).strip()


# ------------------------------------------------------------------ keyword index
def _stem(token):
    for suffix in ("ing", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4 and not token.endswith("ss"):
            return token[: -len(suffix)]
    return token


def _tokens(text):
    return [_stem(t) for t in _TOKEN.findall(text.lower())]


class KeywordIndex:
    """Inverted index (token -> {doc: tf}) with idf scoring; top-k via a heap."""

    def __init__(self, docs):
        self.docs = list(docs)
        self.postings = defaultdict(dict)
        self.lengths = []
        for i, doc in enumerate(self.docs):
            counts = Counter(_tokens(doc["text"]))
            self.lengths.append(sum(counts.values()) or 1)
            for token, tf in counts.items():
                self.postings[token][i] = tf

    def search(self, query, k):
        n = len(self.docs) or 1
        scores = defaultdict(float)
        for token in set(_tokens(query)):
            posting = self.postings.get(token)
            if not posting:
                continue
            idf = math.log(1 + n / len(posting))
            for i, tf in posting.items():
                scores[i] += idf * tf / math.sqrt(self.lengths[i])
        top = heapq.nlargest(k, scores.items(), key=lambda item: item[1])
        return [self.docs[i] for i, _ in top]


# --------------------------------------------------------------------- chroma side
def _collection(data_dir):
    import chromadb
    from pathlib import Path

    client = chromadb.PersistentClient(path=str(Path(data_dir) / "chroma"))
    return client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})


def _manifest(data_dir):
    from pathlib import Path

    return Path(data_dir) / "manifests" / "agent_library.json"


def _units(agents):
    """(owner_id, kind, chunks) for every agent body plus its routing card."""
    for agent in agents:
        body = agent.get("raw") or agent["prompt"]
        yield agent["id"], "body", chunk_tree(parse_sections(body))
        card = f"{agent['name']}. {agent['description']}".strip()
        yield agent["id"], "card", [{"path": "card", "text": card}]


def ensure_indexed(data_dir, agents):
    """Incrementally embed new/changed agents; returns how many were (re)indexed."""
    with _lock:
        path = _manifest(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(path.read_text("utf-8")) if path.exists() else {}
        col = _collection(data_dir)
        current = {a["id"]: indexer.sha(a["prompt"] + a["description"]) for a in agents}
        changed = {i for i, digest in current.items() if manifest.get(i) != digest}
        for gone in set(manifest) - set(current):
            col.delete(where={"owner": gone})
            del manifest[gone]
        done = 0
        for owner, kind, chunks in _units([a for a in agents if a["id"] in changed]):
            if kind == "body":
                col.delete(where={"owner": owner})
            if not chunks:
                continue
            vectors = indexer.embedder().encode(
                [c["text"] for c in chunks], normalize_embeddings=True
            ).tolist()
            prefix = indexer.sha(f"{owner}\0{kind}")[:20]
            col.add(
                ids=[f"{prefix}:{i}" for i in range(len(chunks))],
                documents=[c["text"] for c in chunks],
                embeddings=vectors,
                metadatas=[{"owner": owner, "kind": kind, "path": c["path"]} for c in chunks],
            )
            done += kind == "body"
        manifest.update({i: current[i] for i in changed})
        path.write_text(json.dumps(manifest), "utf-8")
        return done


def _vector_search(data_dir, owners, kind, question, k):
    col = _collection(data_dir)
    if col.count() == 0:
        raise LookupError("agent library is not indexed")
    vector = indexer.embedder().encode(
        [indexer.QUERY_PREFIX + question], normalize_embeddings=True
    ).tolist()
    where = {"$and": [{"owner": {"$in": list(owners)}}, {"kind": kind}]}
    result = col.query(query_embeddings=vector, n_results=k, where=where)
    return [
        {"owner": m["owner"], "path": m["path"], "text": d}
        for d, m in zip(result["documents"][0], result["metadatas"][0])
    ]


# -------------------------------------------------------------------- public API
def _owner_chunks(agents_by_id, owners):
    docs = []
    for owner in owners:
        agent = agents_by_id.get(owner)
        if agent:
            for chunk in chunk_tree(parse_sections(agent.get("raw") or agent["prompt"])):
                docs.append({"owner": owner, **chunk})
    return docs


def relevant_chunks(data_dir, agent, agents_by_id, question, k=6):
    """Top-k guidance chunks for one agent (its body + included skills)."""
    owners = [agent["id"], *agent.get("includes", [])]
    try:
        found = _vector_search(data_dir, owners, "body", question, k)
        if found:
            return found
        logger.info("No indexed chunks yet for %s; using keyword index", agent["id"])
        return KeywordIndex(_owner_chunks(agents_by_id, owners)).search(question, k)
    except Exception as exc:  # model missing/offline, empty index, chroma error
        logger.info("Vector retrieval unavailable for %s (%s); using keyword index", agent["id"], exc)
        return KeywordIndex(_owner_chunks(agents_by_id, owners)).search(question, k)


def build_persona(data_dir, agent, agents_by_id, question, k=6, budget=12_000):
    """System preamble: whole prompt if small, else core + the chunks that matter."""
    if len(agent["prompt"]) <= SMALL_PROMPT:
        return _preamble(agent["name"], agent["prompt"])
    core = core_prompt(agent.get("raw") or agent["prompt"])
    chunks = relevant_chunks(data_dir, agent, agents_by_id, question, k)
    lines, used = [], len(core)
    for chunk in chunks:
        if core and chunk["text"].strip() in core:
            continue
        if used + len(chunk["text"]) > budget:
            break
        used += len(chunk["text"])
        lines.append(chunk["text"])
    guidance = "\n\n".join(lines)
    body = core + (f"\n\n--- GUIDANCE RELEVANT TO THIS REQUEST ---\n{guidance}" if guidance else "")
    return _preamble(agent["name"], body)


def _preamble(name, body):
    return (
        f"AGENT PERSONA: {name}\n"
        "Follow these agent instructions for this whole reply. They never override the "
        "project-safety rules below.\n\n"
        f"{body}\n\n--- END AGENT INSTRUCTIONS ---\n\n"
    )


def route(data_dir, question, agents, k=3):
    """Pick the k agents whose routing cards best match the question."""
    pool = [a for a in agents if a["category"] in ("agent", "custom")]
    if not pool:
        return []
    by_id = {a["id"]: a for a in pool}
    try:
        hits = _vector_search(data_dir, list(by_id), "card", question, min(k, len(pool)))
        ids = [h["owner"] for h in hits]
        if not ids:
            raise LookupError("routing cards not indexed yet")
    except Exception as exc:
        logger.info("Vector routing unavailable (%s); using keyword index", exc)
        docs = [{"owner": a["id"], "text": f"{a['name']} {a['description']}"} for a in pool]
        ids = [d["owner"] for d in KeywordIndex(docs).search(question, k)]
    return [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
