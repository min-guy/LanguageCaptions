"""Revised Romanization of Korean (2000) with the pronunciation rules RR transcribes.

Handles liaison, neutralization of final consonants, aspiration (ㄱ+ㅎ -> k), nasalization,
liquid assimilation (신라 -> silla) and palatalization (같이 -> gachi). As in the official RR,
tensification (경음화) is *not* transcribed. Rules apply inside one whitespace-free run of
Hangul; text between runs is passed through unchanged.
"""

from __future__ import annotations

_ONSET = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k",
          "t", "p", "h"]
_VOWEL = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u",
          "wo", "we", "wi", "yu", "eu", "ui", "i"]
# jamo indices (as in the Unicode Hangul syllable formula)
_G, _GG, _N, _D, _DD, _R, _M, _B, _BB, _S, _SS, _NG, _J, _JJ, _CH, _K, _T, _P, _H = range(19)
# final (jongseong) indices 0..27; 0 means none
(_F_NONE, _F_G, _F_GG, _F_GS, _F_N, _F_NJ, _F_NH, _F_D, _F_L, _F_LG, _F_LM, _F_LB, _F_LS, _F_LT,
 _F_LP, _F_LH, _F_M, _F_B, _F_BS, _F_S, _F_SS, _F_NG, _F_J, _F_CH, _F_K, _F_T, _F_P, _F_H) = range(
    28
)

# final -> (kept final, consonant moved to the next syllable's empty onset)
_FINAL_SPLIT: dict[int, tuple[int, int | None]] = {
    _F_GS: (_F_G, _S), _F_NJ: (_F_N, _J), _F_NH: (_F_N, None), _F_LG: (_F_L, _G),
    _F_LM: (_F_L, _M), _F_LB: (_F_L, _B), _F_LS: (_F_L, _S), _F_LT: (_F_L, _T),
    _F_LP: (_F_L, _P), _F_LH: (_F_L, None), _F_BS: (_F_B, _S),
}
# final as a single consonant moving to an empty onset
_FINAL_TO_ONSET = {
    _F_G: _G, _F_GG: _GG, _F_N: _N, _F_D: _D, _F_L: _R, _F_M: _M, _F_B: _B, _F_S: _S,
    _F_SS: _SS, _F_J: _J, _F_CH: _CH, _F_K: _K, _F_T: _T, _F_P: _P,
}
# neutralized representative before a consonant / at the end
_NEUTRAL = {
    _F_G: _F_G, _F_GG: _F_G, _F_GS: _F_G, _F_K: _F_G, _F_LG: _F_G,
    _F_N: _F_N, _F_NJ: _F_N, _F_NH: _F_N,
    _F_D: _F_D, _F_S: _F_D, _F_SS: _F_D, _F_J: _F_D, _F_CH: _F_D, _F_T: _F_D, _F_H: _F_D,
    _F_L: _F_L, _F_LS: _F_L, _F_LT: _F_L, _F_LH: _F_L, _F_LB: _F_L,
    _F_M: _F_M, _F_LM: _F_M,
    _F_B: _F_B, _F_P: _F_B, _F_BS: _F_B, _F_LP: _F_B,
    _F_NG: _F_NG,
}
_FINAL_ROM = {_F_G: "k", _F_N: "n", _F_D: "t", _F_L: "l", _F_M: "m", _F_B: "p", _F_NG: "ng"}
_ASPIRATE = {_F_G: _K, _F_D: _T, _F_B: _P, _F_J: _CH}
_ASPIRATE_NEXT = {_G: _K, _D: _T, _J: _CH, _S: _SS}


def _is_syllable(c: str) -> bool:
    return "가" <= c <= "힣"


def _romanize_run(run: str) -> str:
    syl: list[list[int]] = []  # [onset, vowel, final]
    for c in run:
        i = ord(c) - 0xAC00
        syl.append([i // 588, (i % 588) // 28, i % 28])

    for k in range(len(syl) - 1):
        cur, nxt = syl[k], syl[k + 1]
        f = cur[2]
        if f == _F_NONE:
            continue
        if nxt[0] == _NG:  # liaison onto an empty onset
            if f == _F_NG:
                continue
            if f == _F_H:
                cur[2] = _F_NONE
                continue
            if f in _FINAL_SPLIT:
                keep, moved = _FINAL_SPLIT[f]
                cur[2] = keep
                if moved is not None:
                    nxt[0] = moved
                continue
            onset = _FINAL_TO_ONSET[f]
            cur[2] = _F_NONE
            if nxt[1] == 20 and nxt[0] == _NG:  # palatalization before suffix 이
                onset = {_D: _J, _T: _CH}.get(onset, onset)
            nxt[0] = onset
            continue
        # aspiration
        if nxt[0] == _H:
            rep = _NEUTRAL.get(f)
            if f in (_F_NJ, _F_LH, _F_NH):
                rep = _NEUTRAL[f]
            if f == _F_H:
                rep = None
            if f in (_F_G, _F_D, _F_B, _F_J, _F_GS, _F_LG, _F_BS, _F_LP):
                base = {_F_GS: _F_G, _F_LG: _F_G, _F_BS: _F_B, _F_LP: _F_B}.get(f, f)
                cur[2] = {_F_LG: _F_L, _F_LP: _F_L}.get(f, _F_NONE)
                nxt[0] = _ASPIRATE[base]
                continue
            if f in (_F_S, _F_CH, _F_T):
                cur[2] = _F_NONE
                nxt[0] = _T
                continue
            if rep is None:  # ㅎ + ㅎ
                cur[2] = _F_NONE
                continue
        if f in (_F_H, _F_NH, _F_LH) and nxt[0] in _ASPIRATE_NEXT:
            nxt[0] = _ASPIRATE_NEXT[nxt[0]]
            cur[2] = {_F_NH: _F_N, _F_LH: _F_L}.get(f, _F_NONE)
            continue
        # neutralize, then assimilate
        rep = _NEUTRAL.get(f)
        if rep is None:
            continue
        cur[2] = rep
        n0 = nxt[0]
        if rep in (_F_G, _F_D, _F_B) and n0 in (_N, _M):
            cur[2] = {_F_G: _F_NG, _F_D: _F_N, _F_B: _F_M}[rep]
        elif rep in (_F_G, _F_D, _F_B) and n0 == _R:
            cur[2] = {_F_G: _F_NG, _F_D: _F_N, _F_B: _F_M}[rep]
            nxt[0] = _N
        elif rep in (_F_M, _F_NG) and n0 == _R:
            nxt[0] = _N
        elif rep == _F_N and n0 == _R:
            cur[2] = _F_L
            nxt[0] = _R
        elif rep == _F_L and n0 == _N:
            nxt[0] = _R

    out: list[str] = []
    prev_final = _F_NONE
    for o, v, f in syl:
        on = _ONSET[o]
        if o == _R and prev_final == _F_L:
            on = "l"
        out.append(on + _VOWEL[v])
        if f != _F_NONE:
            f = _NEUTRAL.get(f, f)
            out.append(_FINAL_ROM[f])
        prev_final = f
    return "".join(out)


def romanize(text: str) -> str:
    """Revised Romanization of `text`; non-Hangul characters pass through unchanged."""
    out: list[str] = []
    run: list[str] = []
    for c in text:
        if _is_syllable(c):
            run.append(c)
            continue
        if run:
            out.append(_romanize_run("".join(run)))
            run = []
        out.append(c)
    if run:
        out.append(_romanize_run("".join(run)))
    return "".join(out)
