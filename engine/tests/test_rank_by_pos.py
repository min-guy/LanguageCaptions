from types import SimpleNamespace

from app.dictionary.resolve import coarse_pos, rank_by_pos


def e(pos: str, gloss: str) -> SimpleNamespace:
    return SimpleNamespace(pos=pos, senses=[SimpleNamespace(gloss=gloss)])


def test_used_part_of_speech_first_letters_last() -> None:
    ya = [e("character", "letter"), e("noun", "name of the letter"), e("pron", "I")]
    assert [x.senses[0].gloss for x in rank_by_pos(ya, "PRON")] == ["I", "name of the letter", "letter"]
    toi = [e("noun", "servant"), e("pron", "I/me"), e("verb", "to temper")]
    assert rank_by_pos(toi, "PRON")[0].senses[0].gloss == "I/me"
    # untagged: dictionary order, names last
    viet = [e("name", "a given name"), e("adj", "Vietnamese")]
    assert rank_by_pos(viet, "X")[0].senses[0].gloss == "Vietnamese"


def test_coarse_pos() -> None:
    assert coarse_pos("adverb taking the 'to' particle") == "ADV"
    assert coarse_pos("Godan verb with 'u' ending") == "VERB"
    assert coarse_pos("adjectival nouns or quasi-adjectives") == "ADJ"
    assert coarse_pos("AUX") == "VERB" and coarse_pos("propn") == "PROPN"
