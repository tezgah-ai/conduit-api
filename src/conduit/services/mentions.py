"""Yorum metnindeki `@<username>` etiketleri."""
import re
import unicodedata

from conduit.services.validation import MAX_LENGTHS

# Kesme işareti: düz (') ve tipografik (’). Türkçe ek bununla ayrılır.
APOSTROPHES = "'’"
_WORD = re.compile(r"\S+")


def _name_ends(word: str) -> list[bool]:
    """`ends[i]`: kullanıcı adı `word[:i]` ile bitebilir mi?

    Kelimenin sonunda bitebilir; ardından yalnızca noktalama ya da noktalama ve kesme işaretiyle başlayan bir ek
    geliyorsa da bitebilir. Sondan başa tek geçiştir: uzun kelimede süre karesel büyümez.
    """
    ends = [False] * len(word) + [True]
    for index in range(len(word) - 1, -1, -1):
        char = word[index]
        ends[index] = char in APOSTROPHES or (unicodedata.category(char).startswith("P") and ends[index + 1])
    return ends


def find_candidates(text: str) -> list[list[str]]:
    """Metindeki sırayla, her etiket için olası kullanıcı adları; en uzunu başta.

    `@` metnin başında ya da harf ve rakam olmayan bir karakterden sonra gelmelidir. Kullanıcı adı sınırından
    uzun olan olasılıklar alınmaz.
    """
    found: list[list[str]] = []
    for match in _WORD.finditer(text):
        word = match.group()
        if "@" not in word:
            continue
        ends = _name_ends(word)
        for index, char in enumerate(word):
            if char != "@" or (index > 0 and word[index - 1].isalnum()):
                continue
            start = index + 1
            longest = min(len(word), start + MAX_LENGTHS["username"])
            names = [word[start:end] for end in range(longest, start, -1) if ends[end]]
            if names:
                found.append(names)
    return found
