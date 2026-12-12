from dictpipe.parsers import _kaikki_reading


def test_ru_stress_and_vi_han_viet() -> None:
    assert _kaikki_reading("ru", {"word": "кошка", "forms": [{"form": "kóška", "tags": ["romanization"]},
                                                           {"form": "ко́шка", "tags": ["canonical"]}]}) == "ко́шка"
    assert _kaikki_reading("vi", {"word": "y", "etymology_text": "Sino-Vietnamese word from 醫."}) == "醫"
    assert _kaikki_reading("vi", {"word": "học sinh", "forms": [{"form": "學生"}]}) == "學生"
    assert _kaikki_reading("vi", {"word": "nhà", "forms": []}) is None
