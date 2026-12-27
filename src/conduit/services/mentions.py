"""Yorum metnindeki `@<username>` etiketleri."""
import re
import unicodedata
from collections.abc import Iterator

from conduit.services.validation import MAX_LENGTHS

# Kesme işareti: düz (') ve tipografik (’). Türkçe ek bununla ayrılır.
APOSTROPHES = "'’"
_WORD = re.compile(r"\S+")
# Bir gruptaki aday adların hedeflenen sayısı; grup, son etiketin adayları kadar aşabilir.
BATCH_SIZE = 1_000
# Bir metinde işlenen aday ad sınırı: bellek ve sorgu sayısı metnin uzunluğuyla büyümez.
MAX_CANDIDATES = 10_000


def _name_ends(word: str) -> bytearray:
    """`ends[i]`: kullanıcı adı `word[:i]` ile bitebilir mi?

    Kelimenin sonunda bitebilir; ardından yalnızca noktalama ya da noktalama ve kesme işaretiyle başlayan bir ek
    geliyorsa da bitebilir. Sondan başa tek geçiştir: uzun kelimede süre karesel büyümez.
    """
    ends = bytearray(len(word) + 1)
    ends[-1] = True
    for index in range(len(word) - 1, -1, -1):
        char = word[index]
        ends[index] = char in APOSTROPHES or (unicodedata.category(char).startswith("P") and ends[index + 1])
    return ends


def _find_candidates(text: str) -> Iterator[list[str]]:
    """Metindeki sırayla, her etiket için olası kullanıcı adları; en uzunu başta.

    `@` metnin başında ya da harf ve rakam olmayan bir karakterden sonra gelmelidir. Kullanıcı adı sınırından
    uzun olan olasılıklar alınmaz. Adayları önceki bir etiketle aynı olan etiket atlanır.
    """
    seen: set[tuple[str, bytes]] = set()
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
            # Aday adları bu ikili belirler; tekrar eden etiket için ad dilimleri üretilmez.
            key = (word[start:longest], bytes(ends[start + 1 : longest + 1]))
            if key in seen:
                continue
            seen.add(key)
            names = [word[start:end] for end in range(longest, start, -1) if ends[end]]
            if names:
                yield names


def find_candidate_batches(text: str) -> Iterator[list[list[str]]]:
    """Etiketlerin olası adları, metindeki sırayla ve sınırlı boyutlu gruplar hâlinde.

    Bir etiketin adayları aynı gruptadır. `MAX_CANDIDATES` ada ulaşılınca metnin kalanı işlenmez.
    """
    batch: list[list[str]] = []
    size = total = 0
    for names in _find_candidates(text):
        batch.append(names)
        size += len(names)
        total += len(names)
        if total >= MAX_CANDIDATES:
            break
        if size >= BATCH_SIZE:
            yield batch
            batch, size = [], 0
    if batch:
        yield batch
