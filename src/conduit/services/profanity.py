"""Sabit küfür listesi ve kelime eşleştirmesi."""
import re
import unicodedata

from conduit.services.comment_text import visible_text

# Küçük harfli ve NFC biçiminde yazılır.
WORDS = frozenset({
    "amk", "aq", "amına", "orospu", "piç", "siktir", "sikeyim", "yavşak", "göt", "pezevenk", "ibne",
    "fuck", "fucking", "motherfucker", "shit", "bitch", "asshole", "bastard", "cunt",
})
# Harf ve rakam olmayan karakterler (`_` dahil) kelimeleri ayırır.
SEPARATORS = re.compile(r"[\W_]+")
DOTTED_I = str.maketrans({"İ": "i", "I": "i"})
MARKS = str.maketrans("", "", "*_")


def contains_profanity(text: str) -> bool:
    """Yazılan metinde ya da `*` ve `_` çıkarılmış okunan halinde listedeki bir kelime var mı?"""
    return _has_listed_word(text) or _has_listed_word(visible_text(text).translate(MARKS))


def _has_listed_word(text: str) -> bool:
    """Metindeki bir kelimenin tamamı listede mi? Büyük/küçük harfe duyarsızdır; `İ` ve `I`, `i` sayılır."""
    # Önce NFC: ayrık yazılmış harf (ör. `c` + çengel) tek karakter olmazsa kelimeyi böler.
    normalized = unicodedata.normalize("NFC", text).translate(DOTTED_I).casefold()
    return not WORDS.isdisjoint(SEPARATORS.split(normalized))
