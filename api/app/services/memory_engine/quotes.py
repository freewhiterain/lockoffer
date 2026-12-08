import re
from difflib import SequenceMatcher

_QUOTE_PUNCTUATION_RE = re.compile(r"[\s，。！？、；：“”‘’\"'.,!?;:\-()（）]+")


def normalize_quote(text: str) -> str:
    return _QUOTE_PUNCTUATION_RE.sub("", text).lower()


def verify_quote(quote: str, source_text: str, min_ratio: float = 0.85) -> bool:
    if not quote or len(quote.strip()) < 4:
        return False
    normalized_quote = normalize_quote(quote)
    normalized_source = normalize_quote(source_text)
    if not normalized_quote or not normalized_source:
        return False
    if normalized_quote in normalized_source:
        return True
    window_length = len(normalized_quote)
    if window_length > len(normalized_source):
        return False
    step = max(1, window_length // 4)
    best_ratio = max(
        SequenceMatcher(
            None,
            normalized_quote,
            normalized_source[start : start + window_length],
        ).ratio()
        for start in range(0, len(normalized_source) - window_length + 1, step)
    )
    return best_ratio >= min_ratio
