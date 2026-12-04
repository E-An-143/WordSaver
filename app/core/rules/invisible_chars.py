import ftfy

# Keep ZWJ, ZWNJ, and bidi marks, which can carry linguistic or emoji meaning.
INVISIBLE = str.maketrans("", "", "\u200b\u00ad\ufeff\u2060")
WIDTH = str.maketrans({
    "\u00a0": " ",
    **{chr(ord(char) + 0xFEE0): char for char in
       "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
})


def fix_encoding(value: str) -> str:
    return ftfy.fix_encoding(value)


def remove_invisible(value: str) -> str:
    return value.translate(INVISIBLE)


def normalize_width(value: str) -> str:
    return value.translate(WIDTH)
