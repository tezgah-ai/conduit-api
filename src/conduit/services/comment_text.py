"""Yorum metninin ekranda okunan hali."""
from markdown_it import MarkdownIt

# Web'deki yorum gösterimiyle aynı satır içi kurallar: link, emphasis ve ters eğik çizgi kaçışı. `zero` preset'inde
# html, resim, entity, autolink, code ve blok yazımları kapalıdır.
_PARSER = MarkdownIt("zero").enable(["newline", "escape", "emphasis", "link"])
# Güvensiz adresli linkte de yalnızca link metni okunur. Adres hiçbir yere yazılmaz.
_PARSER.validateLink = lambda url: True


def visible_text(text: str) -> str:
    """Biçim işaretleri ve link adresleri çıkarılmış metin; satır sonları `\\n` olarak kalır."""
    return "".join(
        "\n" if token.type in ("softbreak", "hardbreak") else token.content
        for token in _PARSER.parseInline(text)[0].children
    )
