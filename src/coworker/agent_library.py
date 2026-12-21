"""Agent library: every .md under the shared `.github-private` folder becomes a
selectable system prompt, plus user-created agents stored in the app data dir."""

import logging
import os
import re
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

LIBRARY_DIRNAME = ".github-private"
MAX_PROMPT_CHARS = 60_000
_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_INCLUDE = re.compile(r"^#file:(\S+)\s*$", re.MULTILINE)
_SKIP_DIRS = {".git", "node_modules"}


def library_root():
    """COWORKER_AGENTS_DIR, else a `.github-private` folder next to the repo."""
    env = os.environ.get("COWORKER_AGENTS_DIR")
    if env:
        path = Path(env).expanduser()
        return path if path.is_dir() else None
    for parent in Path(__file__).resolve().parents:
        candidate = parent / LIBRARY_DIRNAME
        if candidate.is_dir():
            return candidate
    return None


def _split(text):
    match = _FRONTMATTER.match(text)
    if not match:
        return {}, text
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    return (meta if isinstance(meta, dict) else {}), text[match.end():]


def _inline_includes(body, root):
    """Replace `#file:../.github-private/x.md` lines with the file, if it exists."""

    def replace(match):
        target = match.group(1).replace("\\", "/")
        _, _, tail = target.partition(f"{LIBRARY_DIRNAME}/")
        path = (root / tail).resolve() if tail else None
        if path and root.resolve() in path.parents and path.is_file():
            _, included = _split(path.read_text(encoding="utf-8", errors="ignore"))
            return f"\n--- {path.name} ---\n{included.strip()}\n"
        return ""

    return _INCLUDE.sub(replace, body)


def _include_ids(body, root):
    """Library ids of the files a body pulls in with `#file:` lines."""
    ids = []
    for match in _INCLUDE.finditer(body):
        _, _, tail = match.group(1).replace("\\", "/").partition(f"{LIBRARY_DIRNAME}/")
        path = (root / tail).resolve() if tail else None
        if path and root.resolve() in path.parents and path.is_file():
            ids.append(f"lib:{path.relative_to(root.resolve()).as_posix()}")
    return ids


def _category(relative):
    first = relative.parts[0]
    if first == "agents":
        return "agent"
    if first == "skills":
        return "skill"
    if first == "prompts":
        return "prompt"
    return "doc"


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:80] or "agent"


def _entry(agent_id, name, description, category, source, body, includes=(), raw=None):
    return {
        "raw": (raw if raw is not None else body).strip(),
        "includes": list(includes),
        "id": agent_id,
        "name": name,
        "description": " ".join(str(description or "").split()),
        "category": category,
        "source": source,
        "prompt": body.strip()[:MAX_PROMPT_CHARS],
    }


def _library_agents(root):
    found = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        if _SKIP_DIRS & set(relative.parts):
            continue
        try:
            meta, body = _split(path.read_text(encoding="utf-8", errors="ignore"))
        except OSError as exc:
            logger.warning("Skipping unreadable agent file %s: %s", path, exc)
            continue
        if not body.strip():
            continue
        is_skill = path.name == "SKILL.md"
        stem = relative.parent.name if is_skill else path.name.removesuffix(".agent.md").removesuffix(".prompt.md").removesuffix(".md")
        name = str(meta.get("name") or stem)
        found.append(
            _entry(
                f"lib:{relative.as_posix()}",
                name,
                meta.get("description"),
                _category(relative),
                "library",
                _inline_includes(body, root),
                includes=_include_ids(body, root),
                raw=_INCLUDE.sub("", body),
            )
        )
    return found


def _custom_dir(data_dir):
    return Path(data_dir) / "agents"


def _custom_agents(data_dir):
    folder = _custom_dir(data_dir)
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.md")):
        meta, body = _split(path.read_text(encoding="utf-8", errors="ignore"))
        found.append(
            _entry(f"custom:{path.stem}", str(meta.get("name") or path.stem),
                   meta.get("description"), "custom", "custom", body)
        )
    return found


def list_agents(data_dir):
    root = library_root()
    return [*_custom_agents(data_dir), *(_library_agents(root) if root else [])]


def get_agent(data_dir, agent_id):
    return next((a for a in list_agents(data_dir) if a["id"] == agent_id), None)


def create_agent(data_dir, name, description, prompt):
    folder = _custom_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    slug = _slug(name)
    path = folder / f"{slug}.md"
    if path.exists():
        raise FileExistsError(f"An agent named '{name}' already exists.")
    header = yaml.safe_dump(
        {"name": name, "description": description or ""}, allow_unicode=True
    )
    path.write_text(f"---\n{header}---\n{prompt.strip()}\n", encoding="utf-8")
    return get_agent(data_dir, f"custom:{slug}")


def delete_agent(data_dir, agent_id):
    if not agent_id.startswith("custom:"):
        raise PermissionError("Only custom agents can be deleted.")
    path = _custom_dir(data_dir) / f"{_slug(agent_id.removeprefix('custom:'))}.md"
    if not path.is_file():
        return False
    path.unlink()
    return True


def public(agent):
    """Agent without its prompt body, for list responses."""
    return {k: v for k, v in agent.items() if k not in ("prompt", "includes", "raw")}
