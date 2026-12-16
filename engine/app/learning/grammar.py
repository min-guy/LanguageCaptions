"""8F: grammar-pattern tracking.

A short list of common patterns per studied language, each found in a line by a regular expression over its
text. "Seen" counts the distinct subtitle lines (not machine translations) of your videos that use a pattern,
with a few examples to watch in context; you mark a pattern learning or known (stored in prefs). Cards show
the patterns of their sentence. The expressions are deliberately simple: a pattern can be missed or matched
loosely (e.g. Japanese から is both "because" and "from"), which the meanings say.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

STATUSES = ("new", "learning", "known")


@dataclass(frozen=True)
class Pattern:
    id: str
    name: str
    meaning: str
    rx: re.Pattern[str]


def _hangul_with_final(final: int) -> str:
    """All Hangul syllables ending in one final consonant (index into the 28 finals; 8 = ㄹ)."""
    return "".join(chr(0xAC00 + i * 28 + final) for i in range(399))


_L = _hangul_with_final(8)  # syllables ending in ㄹ (할, 갈, 먹을 …)
_B = _hangul_with_final(17)  # ending in ㅂ (습니까, 합니까: questions, not "because")


def _p(lang: str, key: str, name: str, meaning: str, rx: str, flags: int = 0) -> Pattern:
    return Pattern(f"{lang}.{key}", name, meaning, re.compile(rx, flags))


_I = re.IGNORECASE
PATTERNS: dict[str, list[Pattern]] = {
    "ko": [
        _p("ko", "want", "-고 싶다", "want to do", r"고\s?싶"),
        _p("ko", "can", "-(으)ㄹ 수 있다/없다", "can / cannot do", rf"[{_L}]\s?수\s?(?:있|없)"),
        _p("ko", "must", "-아/어야 하다/되다", "have to, must", r"[가-힣]야\s?(?:하|해|했|할|돼|되|됐|될)"),
        _p("ko", "progressive", "-고 있다", "is doing (in progress)", r"고\s?있"),
        _p("ko", "will", "-(으)ㄹ 거예요", "will, going to", rf"[{_L}]\s(?:거|것|겁)(?!\s?같)"),
        _p("ko", "promise", "-(으)ㄹ게요", "I'll (promise, offer)", rf"[{_L}]게요?(?=$|[.,?!…~])"),
        _p("ko", "seems", "-(으)ㄴ/는/ㄹ 것 같다", "seems, I think", r"(?:것|거)\s?같"),
        _p("ko", "because", "-(으)니까 / -기 때문에", "because, since", rf"(?<![{_B}])니까|니깐|기\s?때문"),
        _p("ko", "but", "-지만", "but, although", r"지만"),
        _p("ko", "nde", "-는데 / -(으)ㄴ데", "background or contrast (and, but, so)", r"[는은ㄴ]데|[가-힣]인데"),
        _p("ko", "if", "-(으)면", "if, when", r"[가-힣]면(?=$|[\s.,?!…])"),
        _p("ko", "dont", "-지 마(세요)", "don't do", r"지\s?(?:마|말)"),
        _p("ko", "for", "-아/어 주다", "do for someone (please do)", r"(?:[아어여와워해]|봐)\s?(?:줘|줄|주세요|주실|줬|드릴|드려|드리)"),
        _p("ko", "try", "-아/어 보다", "try doing", r"(?:[아어여와워해])\s?(?:봐|보|봤|볼)"),
        _p("ko", "past", "-았/었다", "past tense", r"[았었였했]"),
    ],
    "ja": [
        _p("ja", "tai", "〜たい", "want to do", r"たい|たく(?:ない|て)|たかった"),
        _p("ja", "teiru", "〜ている / 〜てる", "is doing, has done (state)", r"[てで](?:い[るまたてな]|る(?=$|[。、!?！？\s」…]|の|よ|ね|か|から|けど|んだ))"),
        _p("ja", "must", "〜なければならない / 〜なきゃ", "must, have to", r"なければ|なきゃ|なくちゃ|ないと(?:いけ|だめ|ダメ)"),
        _p("ja", "kudasai", "〜てください / 〜てくれ", "please do", r"[てで](?:くだ(?:さい|さる)|くれ)"),
        _p("ja", "kara", "〜から", "because (or: from)", r"から"),
        _p("ja", "kedo", "〜けど / 〜けれど", "but, although", r"けど|けれど"),
        _p("ja", "tara", "〜たら", "if, when (after)", r"[たっだ]ら(?![れ])"),
        _p("ja", "ba", "〜ば", "if (conditional)", r"[えけせてねへめれげべぺ]ば(?![か])"),
        _p("ja", "dekiru", "〜ことができる", "can do", r"ことが?(?:でき|出来)"),
        _p("ja", "sou", "〜そう", "looks like, I hear", r"そう(?:だ|です|な|に|じゃ)"),
        _p("ja", "nagara", "〜ながら", "while doing", r"ながら"),
        _p("ja", "shimau", "〜てしまう / 〜ちゃう", "end up doing, completely", r"[てで]しま[うっいわえ]|[ちじ]ゃ(?:う|った|って|いま)"),
        _p("ja", "noda", "〜んだ / 〜のです", "explaining (it's that…)", r"んだ|んです|のだ|のです"),
        _p("ja", "past", "〜た / 〜ました", "past tense", r"ました|[たっだ](?=$|[。、!?！？\s」…]|よ|ね|の|か|けど|から)"),
    ],
    "zh": [
        _p("zh", "le", "了", "completed action or change", r"了"),
        _p("zh", "guo", "过", "have done (experience)", r"(?<![不通路经經难難超])[过過](?![来去來])"),
        _p("zh", "zhengzai", "正在 / 在 + verb", "in the middle of doing", r"正在|在(?=[想做看说說吃干幹等找走])"),
        _p("zh", "ba", "把", "takes the object before the verb", r"把"),
        _p("zh", "bei", "被", "passive (by)", r"被"),
        _p("zh", "shide", "是…的", "stresses when / where / how", r"是[^，。？！]{1,8}的"),
        _p("zh", "hui", "会", "will, can (learned skill)", r"[会會]"),
        _p("zh", "yao", "要", "want, going to, must", r"要"),
        _p("zh", "yinwei", "因为…所以", "because … so", r"因[为為]|所以"),
        _p("zh", "suiran", "虽然…但是 / 可是", "although … but", r"[虽雖]然|但是|可是"),
        _p("zh", "yue", "越来越 / 越…越", "more and more", r"越[来來]越|越.{1,4}越"),
        _p("zh", "bi", "比", "comparison (than)", r"比"),
        _p("zh", "de", "得 (complement)", "how an action is done", r"得(?=[很太非好不真])"),
        _p("zh", "yijing", "已经", "already", r"已[经經]"),
        _p("zh", "bie", "别 / 不要", "don't", r"[别別]|不要"),
    ],
    "de": [
        _p("de", "perfekt", "Perfekt (haben/sein + Partizip)", "past (spoken)", r"\b(?i:habe|hab|hast|hat|haben|habt|bin|bist|ist|sind|seid)\b.*\bge[a-zäöüß]{2,}(?:t|en)\b"),
        _p("de", "passiv", "Passiv (werden + Partizip)", "passive", r"\b(?i:werde|wirst|wird|werden|werdet|wurde|wurden|worden)\b.*\bge[a-zäöüß]{2,}(?:t|en)\b"),
        _p("de", "futur", "Futur (werden + Infinitiv)", "will", r"\b(?:werde|wirst|wird|werden|werdet)\b(?:(?!\bge\w+(?:t|en)\b)[^.!?])*\b\w+en\b[.!?]*$", _I),
        _p("de", "modal", "Modalverben", "can / must / may / should / want", r"\b(?:kann|kannst|können|könnt|muss|musst|müssen|müsst|darf|darfst|dürfen|soll|sollst|sollen|will|willst|wollen|möchte|möchtest|möchten)\b", _I),
        _p("de", "konj2", "Konjunktiv II", "would, could (polite, unreal)", r"\b(?:würde|würdest|würden|würdet|hätte|hättest|hätten|wäre|wärst|wären|könnte|könntest|könnten|müsste|sollte|dürfte)\b", _I),
        _p("de", "weil", "weil + Verb am Ende", "because", r"\bweil\b", _I),
        _p("de", "dass", "dass", "that (clause)", r"\bdass\b", _I),
        _p("de", "wenn", "wenn", "if, when", r"\bwenn\b", _I),
        _p("de", "obwohl", "obwohl", "although", r"\bobwohl\b", _I),
        _p("de", "umzu", "um … zu", "in order to", r"\bum\b[^.!?]*\bzu\b", _I),
        _p("de", "relativ", "Relativsatz", "who / which (clause)", r",\s*(?:der|die|das|den|dem|deren|dessen|denen)\b[^,.!?]*\b(?:ist|sind|hat|haben|habe|war|waren|hatte|wird|werden|kann|will|muss|soll|gibt)\s*(?:$|[,.!?])", _I),
        _p("de", "praeteritum", "Präteritum (war, hatte …)", "past (written, common verbs)", r"\b(?:war|warst|waren|wart|hatte|hattest|hatten|ging|kam|sagte|wusste)\b", _I),
    ],
    "ru": [
        _p("ru", "nado", "надо / нужно", "need to, must", r"\b(?:надо|нужно|нужен|нужна|нужны)\b", _I),
        _p("ru", "dolzhen", "должен", "must, supposed to", r"\bдолж(?:ен|на|но|ны)\b", _I),
        _p("ru", "mozhno", "можно / нельзя", "may / must not", r"\b(?:можно|нельзя)\b", _I),
        _p("ru", "esli", "если", "if", r"\bесли\b", _I),
        _p("ru", "by", "бы (conditional)", "would", r"\bбы\b", _I),
        _p("ru", "chtoby", "чтобы", "in order to, so that", r"\bчтобы\b", _I),
        _p("ru", "potomu", "потому что / так как", "because", r"\bпотому что\b|\bтак как\b", _I),
        _p("ru", "kotory", "который", "who / which (clause)", r"\bкотор\w+", _I),
        _p("ru", "budu", "буду + infinitive", "will (future)", r"\b(?:буду|будешь|будет|будем|будете|будут)\b", _I),
        _p("ru", "sya", "-ся / -сь verbs", "reflexive or passive verbs", r"\w{2,}(?:ся|сь)\b", _I),
        _p("ru", "past", "past tense (-л, -ла, -ли)", "past", r"\b\w{2,}(?:л|ла|ло|ли)\b", _I),
    ],
    "vi": [
        _p("vi", "da", "đã", "past (already happened)", r"\bđã\b", _I),
        _p("vi", "dang", "đang", "in progress", r"\bđang\b", _I),
        _p("vi", "se", "sẽ", "will", r"\bsẽ\b", _I),
        _p("vi", "roi", "rồi", "already, then", r"\brồi\b", _I),
        _p("vi", "chua", "chưa", "not yet (… yet?)", r"\bchưa\b", _I),
        _p("vi", "duoc", "được", "can, get to, passive (good)", r"\bđược\b", _I),
        _p("vi", "bi", "bị", "passive (bad)", r"\bbị\b", _I),
        _p("vi", "neu", "nếu … thì", "if … then", r"\bnếu\b", _I),
        _p("vi", "vi", "vì … nên", "because … so", r"\b(?:vì|bởi vì|nên)\b", _I),
        _p("vi", "muon", "muốn", "want to", r"\bmuốn\b", _I),
        _p("vi", "phai", "phải", "must, have to", r"\bphải\b", _I),
        _p("vi", "cokhong", "có … không?", "yes/no question", r"\bcó\b.*\bkhông\s*\?", _I),
        _p("vi", "hay", "hãy / đừng", "do … / don't …", r"\b(?:hãy|đừng)\b", _I),
    ],
}


def patterns(lang: str) -> list[Pattern]:
    return PATTERNS.get(lang, [])


def find(lang: str | None, text: str) -> list[Pattern]:
    """The patterns a line uses."""
    t = text.replace("\n", " ").strip()
    return [p for p in PATTERNS.get(lang or "", []) if t and p.rx.search(t)]


def brief(p: Pattern) -> dict[str, str]:
    return {"id": p.id, "name": p.name, "meaning": p.meaning}


def status(engine: Any, pattern_id: str) -> str:
    return str(engine.prefs.get(f"grammar:{pattern_id}") or "new")


def set_status(engine: Any, pattern_id: str, value: str) -> None:
    if value == "new":
        engine.prefs.delete(f"grammar:{pattern_id}")
    else:
        engine.prefs.set(f"grammar:{pattern_id}", value)


def overview(engine: Any, lang: str, examples: int = 3) -> list[dict[str, Any]]:
    """Every pattern of `lang`: status, how many distinct lines of your videos use it (and in how many videos),
    and a few example lines to watch in context."""
    rows = engine.db.query(
        "SELECT l.text, l.start_ms, l.end_ms, t.media_id, m.title FROM subtitle_line l "
        "JOIN subtitle_track t ON t.id=l.track_id JOIN media m ON m.id=t.media_id "
        "WHERE t.lang=? AND t.kind != 'mt' ORDER BY m.added_at DESC, l.start_ms", (lang,))
    out = []
    pats = patterns(lang)
    seen: dict[str, set[str]] = {p.id: set() for p in pats}
    videos: dict[str, set[str]] = {p.id: set() for p in pats}
    ex: dict[str, list[dict[str, Any]]] = {p.id: [] for p in pats}
    for r in rows:
        text = " ".join(str(r["text"]).split())
        for p in find(lang, text):
            if text in seen[p.id]:
                continue
            seen[p.id].add(text)
            videos[p.id].add(r["media_id"])
            other_video = all(e["mediaId"] != r["media_id"] for e in ex[p.id])
            if len(ex[p.id]) < examples and (other_video or len(videos[p.id]) == 1):
                ex[p.id].append({"mediaId": r["media_id"], "title": r["title"] or r["media_id"], "startMs": r["start_ms"],
                                 "endMs": r["end_ms"], "text": text})
    for p in pats:
        out.append({**brief(p), "status": status(engine, p.id), "seen": len(seen[p.id]),
                    "videos": len(videos[p.id]), "examples": ex[p.id]})
    return out
