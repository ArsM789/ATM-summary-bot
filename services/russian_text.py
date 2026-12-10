"""Локальная морфологическая нормализация русских слов.

Используется как вспомогательный слой для понимания словоформ, а не как
самостоятельный классификатор намерений.
"""
from __future__ import annotations

from functools import lru_cache

try:
    import pymorphy3
except ImportError:  # graceful fallback for environments before dependency install
    pymorphy3 = None


@lru_cache(maxsize=1)
def _analyzer():
    if pymorphy3 is None:
        return None
    return pymorphy3.MorphAnalyzer()


def lemmatize_words(text: str) -> str:
    """Возвращает последовательность нормальных форм, сохраняя знаки препинания."""
    analyzer = _analyzer()
    if analyzer is None:
        return text
    import re

    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        parsed = analyzer.parse(word)
        return parsed[0].normal_form if parsed else word

    return re.sub(r"[^\\W\\d_]+", replace, text.casefold(), flags=re.UNICODE)
