"""JavaScript identifier rules."""


def is_js_identifier(value: str) -> bool:
    """Whether a name is a JavaScript identifier, apart from reserved words."""

    # Python and JavaScript build names from the same Unicode classes. Only
    # JavaScript also accepts a dollar sign.
    return value.replace("$", "_").isidentifier()
