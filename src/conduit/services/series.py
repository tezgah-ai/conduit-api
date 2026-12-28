"""Seri adlarının karşılaştırılması."""


def series_key(name: str) -> str:
    """Aynı seriyi gösteren adlarda aynı olan anahtar: harf farkı ve `İ`, `I`, `ı`, `i` ayrımı yoktur."""
    # `casefold` `İ`yi iki karaktere çevirir, `ı`yı değiştirmez; üç harf de önceden `i` yapılır.
    return name.replace("İ", "i").replace("I", "i").replace("ı", "i").casefold()
