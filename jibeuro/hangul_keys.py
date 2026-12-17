"""한글을 영문 자판 상태로 친 글자(두벌식)를 한글로 되돌립니다.

  fix("wlqrkffo")            → ("집갈래", True)
  fix("ansfodur 3qjscnfrn")  → ("문래역 3번출구", True)
  fix("taxi to DDP")         → ("taxi to DDP", False)

영문 글자 덩어리마다 한글로 바꿔 보고, 낱자(ㄱ·ㅏ)가 남지 않고 온전한 글자로만 떨어질 때만 바꿉니다.
실제 영어 낱말은 대부분 낱자가 남아 걸러지고, 우연히 글자가 되는 짧은 낱말(the, to, go …)은 목록으로 뺍니다.
"""
import re

_KEY = {
    "q": "ㅂ", "w": "ㅈ", "e": "ㄷ", "r": "ㄱ", "t": "ㅅ", "y": "ㅛ", "u": "ㅕ", "i": "ㅑ", "o": "ㅐ", "p": "ㅔ",
    "a": "ㅁ", "s": "ㄴ", "d": "ㅇ", "f": "ㄹ", "g": "ㅎ", "h": "ㅗ", "j": "ㅓ", "k": "ㅏ", "l": "ㅣ",
    "z": "ㅋ", "x": "ㅌ", "c": "ㅊ", "v": "ㅍ", "b": "ㅠ", "n": "ㅜ", "m": "ㅡ",
    "Q": "ㅃ", "W": "ㅉ", "E": "ㄸ", "R": "ㄲ", "T": "ㅆ", "O": "ㅒ", "P": "ㅖ",
}
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ",
         "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]
_VV = {("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ", ("ㅜ", "ㅓ"): "ㅝ", ("ㅜ", "ㅔ"): "ㅞ",
       ("ㅜ", "ㅣ"): "ㅟ", ("ㅡ", "ㅣ"): "ㅢ"}
_CC = {("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ", ("ㄹ", "ㄱ"): "ㄺ", ("ㄹ", "ㅁ"): "ㄻ",
       ("ㄹ", "ㅂ"): "ㄼ", ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ", ("ㄹ", "ㅍ"): "ㄿ", ("ㄹ", "ㅎ"): "ㅀ", ("ㅂ", "ㅅ"): "ㅄ"}
_CC_SPLIT = {v: k for k, v in _CC.items()}

# 한글 글자로 우연히 떨어지는 짧은 영어·약어 (바꾸지 않음)
_ENGLISH = {"the", "to", "go", "do", "so", "cu", "dj", "gs", "ex", "re", "tv", "pc", "vs", "ok", "no", "am", "pm",
            "at", "as", "seoul", "taxi", "bus", "home", "ddp", "apm"}

_SYL = re.compile(r"[가-힣]+")


def _syl(cho, jung, jong=""):
    return chr(0xAC00 + (_CHO.index(cho) * 21 + _JUNG.index(jung)) * 28 + _JONG.index(jong))


def compose(jamos) -> str:
    """낱자 줄을 글자로 묶습니다. 묶이지 않는 낱자는 그대로 남깁니다."""
    out, cho, jung, jong = [], "", "", ""

    def flush():
        nonlocal cho, jung, jong
        if cho and jung:
            out.append(_syl(cho, jung, jong))
        else:
            out.append(cho + jung + jong)
        cho = jung = jong = ""

    for j in jamos:
        vowel = j in _JUNG
        if vowel:
            if jong:   # 받침이 다음 글자의 첫소리로 넘어감
                keep, move = _CC_SPLIT.get(jong, ("", jong))
                jong = keep
                flush()
                cho, jung = move, j
            elif jung:
                if cho and (jung, j) in _VV:
                    jung = _VV[(jung, j)]
                else:
                    flush()
                    jung = j
            else:
                jung = j
        else:
            if cho and jung and not jong and j in _JONG:
                jong = j
            elif cho and jung and jong and (jong, j) in _CC:
                jong = _CC[(jong, j)]
            else:
                flush()
                cho = j
    flush()
    return "".join(out)


def convert(word: str) -> str:
    """영문 글자 덩어리 하나를 자판 위치대로 한글로."""
    return compose([_KEY.get(c) or _KEY.get(c.lower(), c) for c in word])


def fix(text: str):
    """(바꾼 글, 바꿨는지). 한글로 온전히 떨어지는 덩어리가 글의 영문 대부분일 때만 바꿉니다."""
    text = text or ""
    words = re.findall(r"[A-Za-z]+", text)
    if not words:
        return text, False
    done, letters, hit = {}, 0, 0
    for w in words:
        letters += len(w)
        if len(w) < 2 or w.lower() in _ENGLISH:
            continue
        k = convert(w)
        if _SYL.fullmatch(k):
            done[w] = k
            hit += len(w)
    if not done or hit * 10 < letters * 6 or sum(len(v) for v in done.values()) < 2:
        return text, False
    return re.sub(r"[A-Za-z]+", lambda m: done.get(m.group(0), m.group(0)), text), True
