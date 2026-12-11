"""Small text helpers that work for Japanese and English without external libraries."""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import unicodedata
from typing import Any, Iterable, Sequence

_TOKEN = re.compile(r"[a-z0-9_.+#/-]+|[぀-ヿ㐀-鿿豈-﫿ｦ-ﾟ]+")

# Directive / correction vocabulary (JA + EN). Matching sentences become candidate rules.
DIRECTIVE = re.compile(
    r"(必ず|絶対|禁止|しないで|しないこと|使わないで|使用しないで|ではなく|じゃなくて|じゃなく|でなく|の代わりに|代わりに"
    r"|やめて|ダメ|だめ|違う|ちがう|そうじゃな|勝手に|余計な|戻して|元に戻|守って|って言った"
    r"|\balways\b|\bnever\b|\bdon'?t\b|\bdo not\b|\binstead\b|\bmust\b|\bshould ?n[o']t\b|\bavoid\b|\bstop\b|\bprefer\b)",
    re.IGNORECASE,
)
STEP_MARKERS = re.compile(r"(手順|まず|次に|最後に|ステップ|\bsteps?\b|\bthen\b|^\s*\d+[.)]\s)", re.IGNORECASE | re.MULTILINE)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"\s+", " ", text).strip()


def shingles(text: str) -> set[str]:
    out: set[str] = set()
    for match in _TOKEN.finditer(norm(text)):
        token = match.group(0)
        if token.isascii():
            if len(token) > 1:
                out.add("w:" + token)
        elif len(token) == 1:
            out.add("c:" + token)
        else:
            out.update("c:" + token[i:i + 2] for i in range(len(token) - 1))
    return out


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


_STOP_JA = re.compile(r"(使|言|必|今後|毎回|ちゃんと|全部|全て|必要|感じ|部分|場合|下さい|お願い|して|ください)")
_ASCII_STOP = {
    "the", "a", "an", "to", "of", "in", "and", "or", "is", "it", "this", "that", "for", "on", "with", "be",
    "as", "please", "use", "using", "dont", "do", "not", "never", "always", "instead", "must", "should",
    "make", "sure", "can", "you", "we", "i", "my", "our", "your", "me",
}
_KEYWORD = re.compile(r"[a-z0-9_.+#-]{2,}|[゠-ヿ]{2,}|[㐀-鿿豈-﫿]+")


def keywords(text: str) -> set[str]:
    """Content words: identifiers, katakana words and kanji runs (directive vocabulary removed)."""
    t = DIRECTIVE.sub(" ", norm(text))
    t = _STOP_JA.sub(" ", t)
    out: set[str] = set()
    for match in _KEYWORD.finditer(t):
        word = match.group(0).strip(".-")
        if word and word not in _ASCII_STOP:
            out.add(word)
    return out


def keyword_sim(a: set[str], b: set[str], mode: str = "jaccard") -> float:
    if not a or not b:
        return 0.0
    inter = a & b
    if not any(len(w) >= 2 for w in inter):
        return 0.0
    jac = len(inter) / len(a | b)
    if mode == "overlap":
        return max(jac, 0.85 * len(inter) / min(len(a), len(b)))
    return jac


def cluster_keywords(sets: Sequence[set[str]], threshold: float, mode: str = "jaccard") -> list[list[int]]:
    clusters: list[list[int]] = []
    reps: list[set[str]] = []
    for idx, kw in enumerate(sets):
        if not kw:
            continue
        best, best_sim = -1, 0.0
        for cidx, rep in enumerate(reps):
            sim = keyword_sim(kw, rep, mode)
            if sim > best_sim:
                best, best_sim = cidx, sim
        if best >= 0 and best_sim >= threshold:
            clusters[best].append(idx)
        else:
            clusters.append([idx])
            reps.append(set(kw))
    return clusters


def containment(a: set[str], b: set[str]) -> float:
    """How much of ``a`` is contained in ``b``."""
    if not a:
        return 0.0
    return len(a & b) / len(a)


def cluster(texts: Sequence[str], threshold: float) -> list[list[int]]:
    """Greedy single-pass clustering on shingle Jaccard similarity."""
    sigs = [shingles(t) for t in texts]
    clusters: list[list[int]] = []
    reps: list[set[str]] = []
    for idx, sig in enumerate(sigs):
        if not sig:
            continue
        best, best_sim = -1, 0.0
        for cidx, rep in enumerate(reps):
            sim = jaccard(sig, rep)
            if sim > best_sim:
                best, best_sim = cidx, sim
        if best >= 0 and best_sim >= threshold:
            clusters[best].append(idx)
        else:
            clusters.append([idx])
            reps.append(sig)
    return clusters


def medoid(texts: Sequence[str], members: Iterable[int]) -> int:
    members = list(members)
    if len(members) <= 2:
        return min(members, key=lambda i: len(texts[i]))
    sigs = {i: shingles(texts[i]) for i in members}
    return max(members, key=lambda i: sum(jaccard(sigs[i], sigs[j]) for j in members if j != i))


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?])|\n+|(?<=\.)\s+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def directive_sentences(text: str, max_len: int = 200) -> list[str]:
    return [s[:max_len] for s in sentences(text) if DIRECTIVE.search(s)]


def short(text: str, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def stable_id(*parts: Any, prefix: str = "", length: int = 8) -> str:
    digest = hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:length]
    return f"{prefix}{digest}"


def slugify(text: str, fallback: str) -> str:
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text or "").lower())
    slug = "-".join(words)[:48].strip("-")
    return slug if len(slug) >= 3 else fallback


def json_load_maybe(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def command_from_tool_input(tool_input: str) -> str:
    data = json_load_maybe(tool_input)
    if isinstance(data, dict):
        for key in ("command", "cmd", "commandLine", "script", "input", "args"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
                return " ".join(value)
        return ""
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, list) and data and all(isinstance(v, str) for v in data):
        return " ".join(data)
    return (tool_input or "").strip() if tool_input and not tool_input.lstrip().startswith(("{", "[")) else ""


def paths_from_tool_input(tool_input: str) -> list[str]:
    data = json_load_maybe(tool_input)
    found: list[str] = []
    if isinstance(data, dict):
        for key in ("path", "filePath", "file_path", "filename", "target_file", "file", "files", "paths", "filePaths"):
            value = data.get(key)
            if isinstance(value, str):
                found.append(value)
            elif isinstance(value, list):
                found.extend(v for v in value if isinstance(v, str))
                found.extend(v.get("path") for v in value if isinstance(v, dict) and isinstance(v.get("path"), str))
    return [f for f in found if f and len(f) < 400]


def shell_head(command: str, n: int = 2) -> str:
    command = (command or "").strip().split("\n", 1)[0]
    command = re.split(r"\s*(?:&&|\|\||;|\|)\s*", command, maxsplit=1)[0]
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    tokens = [t for t in tokens if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t)]
    if tokens and tokens[0] in ("sudo", "time", "env", "nice"):
        tokens = tokens[1:]
    if not tokens:
        return ""
    tokens[0] = tokens[0].rsplit("/", 1)[-1]
    head = [tokens[0]]
    for tok in tokens[1:n]:
        if tok.startswith("-") and len(head) >= 2:
            break
        head.append(tok)
    return " ".join(head)


def error_signature(text: str, limit: int = 90) -> str:
    text = norm(text)
    text = re.sub(r"(?:/[\w.@+-]+)+", "<path>", text)
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "<s>", text)
    text = re.sub(r"\d+", "#", text)
    return text[:limit]


def glob_for(path: str) -> str:
    path = path.strip().lstrip("./")
    if "/" not in path:
        ext = path.rsplit(".", 1)[-1] if "." in path else ""
        return f"**/*.{ext}" if ext else "**"
    directory, name = path.rsplit("/", 1)
    top = directory.split("/", 1)[0]
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    return f"{top}/**/*.{ext}" if ext else f"{top}/**"
