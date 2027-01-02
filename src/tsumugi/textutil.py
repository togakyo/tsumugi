"""Small text helpers that work for Japanese and English without external libraries."""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import unicodedata
from difflib import get_close_matches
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


# Messages the client sends in the user's place: background task results, other agents, reminders, open files.
_MACHINE = re.compile(r"\s*<(task-notification|agent-message|system-reminder|ide_[a-z_]+)(?:\s[^>]*)?>"
                      r".*?(?:</\1>|…\[\+\d+ chars\]\Z)\s*", re.S)  # storage may have cut the closing tag


def typed_text(text: str) -> str:
    """What the person typed, without the client messages in front of it ('' when there is nothing else)."""
    text = text or ""
    while m := _MACHINE.match(text):
        text = text[m.end():]
    return text


_LEAD = re.compile(r"^\s*(?:(?:いや|いえ|違う|違います|ちがう|だから|そうじゃなくて|そうじゃなく|そうではなくて|そうではなく|そうじゃない)[、,。\s]+"
                   r"|(?:no|nope|wrong|actually|i said|as i said)\s*[,.:!]\s*)+", re.IGNORECASE)


def plain_rule(text: str) -> str:
    """A correction without the words that only answered the agent ("No, always use X" -> "Always use X")."""
    rest = _LEAD.sub("", text or "")
    if not DIRECTIVE.search(rest):
        return text  # the lead carried the meaning ("no console.log")
    return rest[:1].upper() + rest[1:] if rest != text and rest[:1].isascii() else rest


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?])|\n+|(?<=\.)\s+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def directive_sentences(text: str, max_len: int = 200) -> list[str]:
    return [s[:max_len] for s in sentences(text) if DIRECTIVE.search(s)]


# Words that carry no task of their own: approvals, "continue", and the routine steps an agent could take
# unasked. Prompts made only of these are often accepted AI suggestions or a tired user nudging the agent on.
_ACK = {
    "ok", "okay", "yes", "yep", "yeah", "go", "ahead", "continue", "proceed", "next", "lgtm", "good", "sounds",
    "looks", "great", "fine", "thanks", "thank", "approve", "approved", "same", "again",
    "了解", "オッケー", "続", "続行", "進", "次", "大丈夫", "問題", "承認", "方針", "提案", "提案内容", "内容", "順番",
    "そのまま", "引き続き", "再開", "同様", "同じ",
}
_VERIFY = {"test", "tests", "テスト", "build", "ビルド", "lint", "check", "確認", "動作確認", "verify", "検証"}
_VCS = {"commit", "push", "pr", "merge", "コミット", "プッシュ", "マージ"}
_FILLER = {"run", "実行", "結果", "results", "changes", "change", "create", "作", "request", "pull", "fix", "修正",
           "failing", "error", "errors", "エラー", "works", "everything", "全部", "全"}


_REFUSAL = re.compile(
    r"ない|ません|せず|せぬ|いいえ|やめ|だめ|ダメ|禁止|不要|中止|停止|違う|なくて|しなく"
    r"|\b(?:no|not|never|don['’]?t|stop|avoid|without)\b"
)
_SHORT_ACK = re.compile(r"(?:はい[、, ]*)?(?:お願いします|おねがいします|そのままで|よろしくお願いします)|はい|👍")


# keywords() cuts these into pieces that match nothing: 引き続き -> 引, 次進めて -> 次進
_GO_ON = re.compile(r"引き?続き|^次(?=進)")
# An approval may repeat what the agent proposed ("はい、READMEの更新に進めて"). It needs a word of approval and no question.
_APPROVAL = re.compile(r"進め|続け|はい|承認|よい|良い|いい|お願い|\b(?:ok|okay|yes|go ahead|proceed|continue|approved?|lgtm)\b")
_QUESTION = re.compile(r"[?？]|か[。.]?$|どう|なぜ|何|教えて")

# A message made only of these phrases approves or nudges, however they are combined ("じゃあ、そうしよう", "sure, go for it").
_GO_JA = (
    r"はい|うん|ええ|おけ|オッケー|オーケー|了解(?:です|しました)?|承知(?:です|しました)?|同意(?:します|です)?|賛成(?:です)?|どうぞ"
    r"|(?:よろしく)?(?:お願い?|おねがい)(?:いたし|致し|し|でき)?(?:ます|たいです)?|よろしく|頼(?:む|みます)|任せ(?:る|ます)"
    r"|(?:続|つづ)き(?:を|から)?|(?:進|すす)め|(?:続|つづ)け"
    r"|(?:そう|それ|これ)?(?:やって|して|(?:進|すす)めて|(?:続|つづ)けて|(?:進|すす)んで)(?:ください|下さい|ほしい|欲しい|いい|良い|よい)?"
    r"|(?:そう|それで|(?:進|すす)め|(?:続|つづ)け)(?:しよう|しましょう?|ましょう?|よう)"
    r"|(?:とても|めっちゃ|すごく)?(?:いい|良い|良さそう|よさそう|大丈夫|最高|完璧|素晴らしい)(?:です|と思います)?[ねよ]*")
_LINK_JA = r"じゃあ?|では|それでは|それなら|ぜひ|是非|このまま|そのまま|これで|それで|[でのを]|この|その|次(?:に|へ)?|です[ねよ]*"
_GO_EN = (
    r"yes|yeah|yea|yep|yup|ya|sure(?: thing)?|ok|okay|k|alright|all right|absolutely|definitely|of course|(?:i )?agreed?|approved?|lgtm"
    r"|great|good|cool|nice|perfect|awesome|excellent|fine|(?:sounds|looks|all) good|that works|works for me|thanks|thank you"
    r"|go|go ahead|go on|go for it|let'?s go|keep going|carry on|move on|continue|proceed|resume|next|(?:let'?s )?do (?:it|that|this|so)|make it so")
_LINK_EN = r"please|pls|just|then|now|so|and|with (?:it|that|this)"
_ALL_JA, _SOME_JA = re.compile(f"(?:{_GO_JA}|{_LINK_JA})+"), re.compile(_GO_JA)
_ALL_EN, _SOME_EN = (re.compile(f"(?:(?:{words})(?: |$))+") for words in (f"{_GO_EN}|{_LINK_EN}", _GO_EN))
# Asks for it, not about it ("続けてもらえますか？", "can you continue?").
_POLITE = re.compile(r"(?:(?<=でき)|(?:くれ|もらえ|いただけ))ますか[?]*$|^(?:can|could|will|would) you\b")
_PAUSES = re.compile(r"[、。，．,.!！~〜…ー\s-]+")
_ASKS_HOW = re.compile(r"どう(?!ぞ)|どこ|どれ|なぜ|何|いつ(?!も)|っけ|教えて|^(?:(?:ok|and|so|but)[, ]+)*(?:how|what|why|which|where|when|who)\b")
# The agent offers to do one thing. With a choice in it, naming one side is a decision, not an approval.
_OFFER = re.compile(r"(?:し|り|き|ち|い|め|べ|け|せ|て|れ)(?:ますか|ましょうか|ょうか)|\b(?:want me to|shall i|should i|would you like me to|happy to|ready to)\b")
_CHOICE = re.compile(r"\bor\b|それとも|どちら|どっち|どの|どれ|\bwhich\b")
_ORDERS = re.compile(r"(?:て|てください|て下さい|てほしい|お願いします|しよう|しましょう)$")


def _only_go(normalized: str) -> bool:
    request = _POLITE.sub("ます" if "できますか" in normalized else "", normalized)
    words = _PAUSES.sub(" ", request.rstrip("?") if request != normalized else request).strip()
    if words.isascii() and get_close_matches(words, ("continue", "proceed"), 1, 0.85):  # mistyped
        return True
    japanese, english = re.sub(r"[ -~]+", "", words), " ".join(re.findall(r"[!-~]+", words))
    return (bool(words) and (not japanese or bool(_ALL_JA.fullmatch(japanese))) and (not english or bool(_ALL_EN.fullmatch(english)))
            and bool(_SOME_JA.search(japanese) or _SOME_EN.search(english)))


def _accepts_offer(words: set[str], normalized: str, before: str) -> bool:
    """Gives back the verb of the one thing the agent just offered ("修正しますか？" -> "修正してください")."""
    offers = [o for o in sentences(norm(before)[-400:])[-3:] if _OFFER.search(o)]
    if not words or not offers or _CHOICE.search(offers[-1]) or _QUESTION.search(normalized):
        return False
    return (normalized.isascii() or bool(_ORDERS.search(normalized.rstrip("。.! ")))) and all(w in offers[-1] for w in words)


def _restates(words: set[str], normalized: str, before: str) -> bool:
    """Every remaining word was already in the agent's last message, so the prompt adds no task of its own."""
    said = norm(before)
    return bool(said and _APPROVAL.search(normalized) and not _QUESTION.search(normalized) and all(w in said for w in words))


def followup_kind(text: str, before: str = "") -> str:
    """'' for a prompt with a task of its own. Otherwise vcs, verify or continue for a prompt that only
    commits or pushes, only asks to test or build, or only approves or nudges the agent on.

    ``before`` is the agent's message the prompt answers. Without it only the prompt's own words count."""
    text = (text or "").strip()
    if not text or text.startswith("/") or len(text) > 80:
        return ""
    # keywords() deliberately removes directives, including "do not" and "しないで".
    normalized = norm(text)
    if _REFUSAL.search(normalized):
        return ""
    if _only_go(normalized.replace("’", "'")):
        return "continue"
    words = keywords(_GO_ON.sub(lambda m: "次 " if m[0] == "次" else "続行 ", normalized))
    if not words:
        return "continue" if _SHORT_ACK.fullmatch(normalized.rstrip("。.!")) else ""
    if _ASKS_HOW.search(normalized):
        return ""
    own = words - _ACK - _VERIFY - _VCS - _FILLER
    if not words & _VCS and (own or not words & _VERIFY) and _accepts_offer(words - _ACK, normalized, before):
        return "continue"
    if own and not _restates(own, normalized, before):
        return ""
    if words & _VCS:
        return "vcs"
    if own:
        return "continue"
    if words & _VERIFY:
        return "verify"
    return "continue" if words & _ACK and ("?" not in normalized or _POLITE.search(normalized)) else ""


def is_vague_request(text: str) -> bool:
    """A short request naming at most one thing ("check the progress"): nothing to write a procedure from."""
    return len(text.strip()) <= 40 and len(keywords(text) - _ACK - _VERIFY - _VCS - _FILLER) <= 1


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


# Steps that only set up the real command: "cd <project> &&", "date;", "pwd;", "set -e;"
# NAME=value, where the value may hold quotes or $(…) with spaces: LOG=out-$(date +%H%M).log
_ASSIGN = r"""[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|\$\([^()]*\)|`[^`]*`|[^\s;&|])*"""
_LEADING_ASSIGN = re.compile(r"^\s*(?:" + _ASSIGN + r"\s+)+")
# Steps that only set up the real command: "cd <project> &&", "date +%T;", "pwd;", "set -e;", "LOG=… &&"
_LEADING_SETUP = re.compile(r"""^\s*(?:cd\s+(?:"[^"]*"|'[^']*'|[^\s;&|]+)|date(?:\s+[^\s;&|]+)*|mkdir\s+-p(?:\s+[^\s;&|]+)+|pwd|true|sleep\s+[\d.]+[smh]?|done|fi|set\s+-[A-Za-z]+(?:[ \t]+pipefail)?|"""
                            r"(?:export\s+)?(?:" + _ASSIGN + r"\s*)+)[ \t]*(?:&&|;|\n)\s*")
# Loops and conditions: what counts is the first command of the body
_COMPOUND = re.compile(r"^\s*(?:(?:for|while|until|select)\b.*?(?:;|\n)\s*do|if\b.*?(?:;|\n)\s*then)\s+(.*)$", re.S)
# Commands that only wrap the real one
_WRAPPERS = ("sudo", "time", "env", "nice", "nohup", "timeout", "caffeinate")
_REDIRECT = re.compile(r"^\d*(?:>>?|<|>&|&>)")
# Options before the subcommand that say how to run, not what: (options taking a value, flags)
_GLOBAL_OPTIONS = {
    "git": ({"-C", "-c", "--git-dir", "--work-tree"}, {"--no-pager", "-P", "--bare"}),
    "make": ({"-C", "-f", "-j", "-l", "--directory", "--file"},
             {"-s", "--silent", "--quiet", "-k", "-B", "-n", "-w", "--no-print-directory"}),
}
_PYTHON = re.compile(r"python[\d.]*")
_INLINE_SCRIPT = re.compile(r"^(?:python[\d.]*|node|bash|sh|zsh|ruby|perl)\s+(?:-|-c|-e)$")


def _skip_global_options(tokens: list[str]) -> list[str]:
    name = tokens[0]
    if name in _GLOBAL_OPTIONS:
        with_value, flags = _GLOBAL_OPTIONS[name]
    elif _PYTHON.fullmatch(name):
        with_value, flags = {"-W", "-X"}, None  # any other flag except -, -c and -m
    else:
        return tokens
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in with_value:
            i += 2
        elif any(tok.startswith(v) and not v.startswith("--") for v in with_value):
            i += 1  # value attached: -j8, -C/path
        elif (tok in flags) if flags is not None else (tok.startswith("-") and tok not in ("-", "-c", "-m")):
            i += 1
        elif flags is None and tok == "-m" and i + 1 < len(tokens):
            return [name, f"-m {tokens[i + 1]}", *tokens[i + 2:]]  # the module is what runs
        else:
            break
    return [name] + tokens[i:]


_VERIFY_TARGET = re.compile(r"(?:^|[-_.])(?:checks?|tests?|lint|verify)(?:$|[-_.])", re.I)
_PYTHON_TEST = re.compile(r"(?:-m (?:unittest|pytest)|(?:\S*/)?(?:test_[\w.-]*|[\w.-]*_test)\.py)")
_MAKE_DRY_RUN = re.compile(r"--(?:just-print|dry-run|recon|question)|-[a-zA-Z]*[nq][a-zA-Z]*")


def _dry_run(tokens: list[str]) -> bool:
    return bool(tokens and tokens[0] == "make" and any(_MAKE_DRY_RUN.fullmatch(t) for t in tokens[1:]))


def is_make_preview(command: str) -> bool:
    return _dry_run(_shell_tokens(command))


def is_verification(command: str, patterns: list[str]) -> bool:
    """A build or test: a configured pattern, a make target named like check/test/lint/verify,
    or Python running a test module or file (python -m unittest, python tests/test_x.py)."""
    tokens = _shell_tokens(command)
    if not tokens or _dry_run(tokens):
        return False
    tokens = _skip_global_options(tokens)
    if tokens[:2] == ["uv", "run"]:
        tokens = tokens[2:]
        if not tokens or _dry_run(tokens):
            return False
        tokens = _skip_global_options(tokens)
    if tokens[0] == "make" and any(_VERIFY_TARGET.search(t) for t in tokens[1:] if not t.startswith("-")):
        return True
    if _PYTHON.fullmatch(tokens[0]) and len(tokens) > 1 and _PYTHON_TEST.fullmatch(tokens[1]):
        return True
    # Match the program and subcommand, not an argument such as echo "make test".
    invocation = norm(" ".join(tokens))
    return any(invocation == p or invocation.startswith(p + " ") for p in patterns if p)


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_BLOCK = re.compile(r"(?:(?:if|then|else|elif|while|until|do)\s+|!\s+|[{(]\s*)+")
_CONDITIONAL = re.compile(r"(?:if|elif|else|while|until|for|case)\b")


def shell_steps(command: str) -> list[tuple[str, str]]:
    """The simple commands of a shell line, each with the operator after it (&&, ||, ;, |, & or '').
    Quotes, $(…), comments and here-document bodies are not split. Approximate, never executed."""
    text = command or ""
    steps: list[tuple[str, str]] = []
    start = i = depth = 0
    quote = ""
    bodies: list[str] = []

    def add(end: int, op: str) -> None:
        if step := text[start:end].strip():
            steps.append((step, op))

    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote != "'":
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"`":
            quote = c
        elif text.startswith("$(", i):
            depth += 1
            i += 1
        elif depth:
            depth += (c == "(") - (c == ")")
        elif text.startswith("<<", i) and not text.startswith("<<<", i) and (m := _HEREDOC.match(text, i)):
            bodies.append(m[2])
            i = m.end()
            continue
        elif c == "#" and (i == 0 or text[i - 1].isspace()):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            text = text[:i] + text[end:]
            continue
        elif c in "&|;\n":
            if c == "&" and (text[i - 1:i] in ("<", ">") or text[i + 1:i + 2] == ">"):
                i += 1  # 2>&1, &>file
                continue
            op = text[i:i + 2] if text[i:i + 2] in ("&&", "||") else ";" if c == "\n" else c
            add(i, op)
            i += len(op)
            if c == "\n":
                for word in bodies:
                    m = re.compile(r"^\s*" + word + r"\s*$", re.M).search(text, i)
                    i = m.end() if m else len(text)
                bodies = []
            start = i
            continue
        i += 1
    add(len(text), "")
    return steps


def find_check(command: str, ok: bool, patterns: list[str], background: bool = False) -> tuple[str, str, str] | None:
    """The last build or test in a command: (step, outcome, folder of a preceding cd).

    The recorded result belongs to the whole line. "make test; echo done" succeeds whatever the tests did, so
    its outcome is unknown. None when there is no check, or when it may never have started."""
    steps = shell_steps(command)
    folder, found, conditional, strict = "", None, False, False
    for n, (step, _) in enumerate(steps):
        conditional = conditional or bool(_CONDITIONAL.match(step))
        body = _BLOCK.sub("", step, count=1) if _BLOCK.match(step) else step
        strict = strict or bool(re.match(r"set\s+-[a-z]*e", body))
        if m := re.match(r"cd\s+(\"[^\"]*\"|'[^']*'|\S+)$", body):
            folder = m[1].strip("'\"")
        elif is_verification(body, patterns):
            found = (n, body, folder, conditional, strict)
    if not found:
        return None
    n, body, folder, conditional, strict = found
    before = steps[n - 1][1] if n else ""
    after = [op for _, op in steps[n:-1]] + ([steps[-1][1]] if steps[-1][1] == "&" else [])
    sure = all(op in ("&&", "|") or (strict and op == ";") for op in after)
    if ok:
        certain = sure and not background and not conditional and before != "||"
        return body, "passed" if certain else "unknown", folder
    first = all(_LEADING_SETUP.fullmatch(step + ";") for step, _ in steps[:n])
    if not first and before != ";":
        return None
    return body, "failed" if sure and not conditional else "unknown", folder


def is_inline_script(command: str) -> bool:
    """A script passed on the command line or stdin (python - <<EOF, bash -c …): different every time."""
    return bool(_INLINE_SCRIPT.match(shell_head(command, 2)))


def without_setup(command: str) -> str:
    """Drop leading steps such as "cd <project> &&", so a shortened command still shows what ran."""
    command = (command or "").strip()
    while (m := _LEADING_SETUP.match(command)) and command[m.end():].strip():
        command = command[m.end():]
    return command


def _shell_tokens(command: str, keep_assignments: bool = False) -> list[str]:
    """The words of the command that does the work: without leading setup steps (cd …, date,
    mkdir -p, set -e), wrappers (timeout 60, nohup), redirections and what follows a pipe or
    &&. NAME=value words are dropped unless ``keep_assignments`` (they may change the operation)."""
    command = (command or "").strip()
    # An agent started in a parent folder prefixes most commands with "cd <project> &&"
    while True:
        command = without_setup(command)
        if m := _COMPOUND.match(command):
            command = m.group(1)
        else:
            break
    command = command.split("\n", 1)[0]
    command = re.split(r"\s*(?:&&|\|\||;|\|)\s*", command, maxsplit=1)[0]
    if not keep_assignments:
        command = _LEADING_ASSIGN.sub("", command)  # FOO=$(a b) cmd: the value may hold spaces
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if not keep_assignments:
        tokens = [t for t in tokens if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t)]
    kept: list[str] = []
    skip = False
    for tok in tokens:  # redirections (2>&1, >/dev/null, > out.txt) say where output goes, not what runs
        if skip:
            skip = False
        elif _REDIRECT.match(tok):
            skip = tok in (">", ">>", "<", "2>", "&>", "1>")
        else:
            kept.append(tok)
    tokens = kept
    while tokens and tokens[0].rsplit("/", 1)[-1] in _WRAPPERS:
        name = tokens.pop(0).rsplit("/", 1)[-1]
        if name == "timeout":  # timeout [-k 5] [-s KILL] 60 cmd
            while tokens and tokens[0].startswith("-"):
                if tokens.pop(0) in ("-k", "-s", "--kill-after", "--signal") and tokens:
                    tokens.pop(0)
            if tokens:
                tokens.pop(0)
        elif name == "caffeinate":  # caffeinate -is [-t 60] cmd
            while tokens and tokens[0].startswith("-"):
                if tokens.pop(0) in ("-t", "-w") and tokens:
                    tokens.pop(0)
        elif name == "nice" and tokens[:1] == ["-n"]:
            del tokens[:2]
    if not tokens or tokens in (["done"], ["fi"]):  # a loop that only waited
        return []
    tokens[0] = tokens[0].rsplit("/", 1)[-1]
    return tokens


def shell_head(command: str, n: int = 2) -> str:
    tokens = _shell_tokens(command)
    if not tokens:
        return ""
    tokens = _skip_global_options(tokens)
    head = [tokens[0]]
    for tok in tokens[1:n]:
        if tok.startswith("-") and len(head) >= 2:
            break
        head.append(tok)
    return " ".join(head)


def command_example(command: str) -> str:
    """Only reuse a short command when the grouping label preserves the whole operation."""
    tokens = _shell_tokens(command)
    if not tokens or _dry_run(tokens):
        return ""
    # Never expand a proposal to include free-form arguments, values or shell syntax. Steps around
    # the command (cd … &&, | grep …, 2>&1, timeout 60) are not part of it; NAME=value words are.
    words = _shell_tokens(command, keep_assignments=True)
    if not words or not all(re.fullmatch(r"[A-Za-z0-9_./+-]{1,64}", w) for w in words):
        return ""
    if words[0] == "make":
        words = [w for w in words if w not in {"-s", "--silent", "--quiet"}]
    if words[:2] == ["cmake", "--build"] and re.fullmatch(r"-j\d+", words[-1]):
        words.pop()
    example = shell_head(command, 3)
    if example.split() != words or words[0] in {"sed", "gsed"}:
        return ""
    if words[:2] == ["uv", "run"] and (len(words) < 3 or words[2].startswith("-") or _PYTHON.fullmatch(words[2])):
        return ""
    return example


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
