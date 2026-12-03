from dataclasses import dataclass
from io import StringIO
import tokenize
from .template import template_ranges
import ast


@dataclass(frozen=True, slots=True)
class CodeToken:
    value: str
    start_line: int
    end_line: int


IGNORED_TOKENS = frozenset({
    tokenize.ENCODING,
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENDMARKER,
})


class InvalidCodeError(ValueError):
    pass


def validate_code(code: str) -> None:
    try:
        ast.parse(code)
    except SyntaxError as exc:
        raise InvalidCodeError(
            f"Неккоректный код: {exc.msg}"
        )from exc


def tokenize_code(code: str) -> tuple[CodeToken, ...]:
    tokens: list[CodeToken] = []
    reader = StringIO(code).readline
    for token in tokenize.generate_tokens(reader):
        if token.type in IGNORED_TOKENS:
            continue

        tokens.append(
            CodeToken(
                value=token.string,
                start_line=token.start[0],
                end_line=token.end[0],
            )
        )
    return tuple(tokens)


def token_ngrams(
        tokens: tuple[CodeToken, ...],
        n: int = 3,
) -> frozenset[tuple[str, ...]]:
    if n <= 0:
        raise ValueError("Размер n-граммы должен быть более или равен 0")
    values = tuple(token.value for token in tokens)
    return frozenset(
        values[i:i + n]
        for i in range(len(values)-n + 1)
    )


def exclude_template_tokens(
        tokens: tuple[CodeToken, ...],
        ranges: tuple[tuple[int, int], ...],
) -> tuple[CodeToken, ...]:
    return tuple(
        token for token in tokens
        if not any(
            token.start_line <= end
            and token.end_line >= start
            for start, end in ranges
        )
    )


def extract_features(
        code: str,
        template: str = "",
) -> frozenset[tuple[str, ...]]:
    return frozenset(
        extract_feature_ranges(code, template)
    )


def extract_feature_ranges(
        code: str,
        template: str = "",
) -> dict[tuple[str, ...], tuple[tuple[int, int], ...]]:
    validate_code(code)
    try:
        tokens = tokenize_code(code)
    except (tokenize.TokenError, SyntaxError) as exc:
        raise InvalidCodeError(
            f"Ошибка токенезации: {exc}"
        ) from exc
    ranges = template_ranges(code, template)
    tokens = exclude_template_tokens(tokens, ranges)
    result: dict[
        tuple[str, ...],
        list[tuple[int, int]],
    ] = {}
    for i in range(len(tokens) - 2):
        window = tokens[i:i + 3]
        gram = tuple(token.value for token in window)
        line_range = (
            window[0].start_line,
            window[-1].end_line,
        )
        result.setdefault(gram, []).append(line_range)

    return {
        gram: tuple(locations)
        for gram, locations in result.items()
    }
