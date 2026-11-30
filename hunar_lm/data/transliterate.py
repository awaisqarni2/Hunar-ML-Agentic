"""Deterministic Urdu-script to Roman Urdu helper.

This is not a learned model. It uses a team lexicon first, then a
small letter map. It is only for corpus augmentation and every
converted file still needs native-speaker review.
"""

LETTER_MAP = {
    "ا": "a", "آ": "aa", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t",
    "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d",
    "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh",
    "س": "s", "ش": "sh", "ص": "s", "ض": "z", "ط": "t", "ظ": "z",
    "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "گ": "g",
    "ل": "l", "م": "m", "ن": "n", "ں": "n", "و": "o", "ہ": "h",
    "ھ": "h", "ے": "e", "ی": "i", "ئ": "i", "ؤ": "o", "ء": "",
}

DEFAULT_LEXICON = {
    "اردو": "urdu", "پاکستان": "pakistan", "تعلیم": "taleem",
    "طالب": "talib", "علم": "ilm", "کتاب": "kitab", "وقت": "waqt",
}


def transliterate_urdu(text, lexicon=None):
    """Convert Urdu script to Roman Urdu with lexicon-first rules."""
    words = str(text or "").split()
    lexicon = {**DEFAULT_LEXICON, **(lexicon or {})}
    out = []
    for word in words:
        clean = word.strip("۔،؟!؛:")
        if clean in lexicon:
            out.append(lexicon[clean])
        else:
            out.append("".join(LETTER_MAP.get(ch, ch) for ch in clean))
    return " ".join(out)
