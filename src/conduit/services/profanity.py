"""Sabit küfür listesi ve kelime eşleştirmesi."""
import re
import unicodedata

# Küçük harfli ve NFC biçiminde yazılır.
WORDS = frozenset({
    "amk", "aq", "amına", "orospu", "piç", "siktir", "sikeyim", "yavşak", "göt", "pezevenk", "ibne",
    "fuck", "fucking", "motherfucker", "shit", "bitch", "asshole", "bastard", "cunt",
})
# Harf ve rakam olmayan karakterler (`_` dahil) kelimeleri ayırır.
SEPARATORS = re.compile(r"[\W_]+")
DOTTED_I = str.maketrans({"İ": "i", "I": "i"})


def contains_profanity(text: str) -> bool:
    """Metindeki bir kelimenin tamamı listede mi? Büyük/küçük harfe duyarsızdır; `İ` ve `I`, `i` sayılır."""
    # Önce NFC: ayrık yazılmış harf (ör. `c` + çengel) tek karakter olmazsa kelimeyi böler.
    normalized = unicodedata.normalize("NFC", text).translate(DOTTED_I).casefold()
    return not WORDS.isdisjoint(SEPARATORS.split(normalized))
