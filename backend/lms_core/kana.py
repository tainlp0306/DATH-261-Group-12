"""Gojuon charts the teacher picks from. Writing practice does not accept typed characters."""

HIRAGANA = (
    'あいうえお'
    'かきくけこ'
    'さしすせそ'
    'たちつてと'
    'なにぬねの'
    'はひふへほ'
    'まみむめも'
    'やゆよ'
    'らりるれろ'
    'わをん'
)

KATAKANA = (
    'アイウエオ'
    'カキクケコ'
    'サシスセソ'
    'タチツテト'
    'ナニヌネノ'
    'ハヒフヘホ'
    'マミムメモ'
    'ヤユヨ'
    'ラリルレロ'
    'ワヲン'
)

SCRIPTS = {
    'hiragana': HIRAGANA,
    'katakana': KATAKANA,
}

ALLOWED_CHARACTERS = frozenset(HIRAGANA + KATAKANA)
