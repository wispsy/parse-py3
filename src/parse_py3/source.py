"""Native Python source analysis and its coordinate contract."""

from __future__ import annotations

import ast
import io
import re
import token
import tokenize
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, order=True)
class Position:
    line: int
    byte_column: int
    byte_offset: int


@dataclass(frozen=True)
class Span:
    start: Position
    end: Position


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    span: Span


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    span: Span


@dataclass(frozen=True)
class Alias:
    name: str
    asname: str | None


@dataclass(frozen=True)
class ImportSite:
    kind: Literal["import", "from"]
    module: str | None
    level: int
    names: tuple[Alias, ...]
    span: Span


@dataclass(frozen=True)
class ParseResult:
    filename: str
    source: str
    tree: ast.Module | None
    tokens: tuple[Token, ...] = ()
    imports: tuple[ImportSite, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


class _Coordinates:
    def __init__(self, source: str):
        self.source = source.encode("utf-8")
        self.lines = re.split(r"(?<=\n)|(?<=\r)(?!\n)", source)
        self.offsets = [0]
        for line in self.lines:
            self.offsets.append(self.offsets[-1] + len(line.encode("utf-8")))

    def position(
        self, line: int, column: int, *, byte_column: bool = False
    ) -> Position:
        line = max(1, line)
        column = max(0, column)
        if line > len(self.lines):
            return Position(line, 0, len(self.source))
        if not byte_column:
            column = len(self.lines[line - 1][:column].encode("utf-8"))
        column = min(column, self.offsets[line] - self.offsets[line - 1])
        return Position(line, column, self.offsets[line - 1] + column)

    def span(self, start, end, *, byte_column=False) -> Span:
        beginning = self.position(*start, byte_column=byte_column)
        ending = self.position(*end, byte_column=byte_column)
        return Span(beginning, max(beginning, ending))

    def token(self, item: tokenize.TokenInfo) -> Token:
        span = self.span(item.start, item.end)
        text = self.source[span.start.byte_offset : span.end.byte_offset].decode(
            "utf-8"
        )
        return Token(token.tok_name[item.type], text, span)


def _import_sites(
    tree: ast.Module, coordinates: _Coordinates
) -> tuple[ImportSite, ...]:
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        span = coordinates.span(
            (node.lineno, node.col_offset),
            (node.end_lineno or node.lineno, node.end_col_offset or node.col_offset),
            byte_column=True,
        )
        aliases = tuple(Alias(alias.name, alias.asname) for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            sites.append(ImportSite("from", node.module, node.level, aliases, span))
        else:
            sites.append(ImportSite("import", None, 0, aliases, span))
    return tuple(sorted(sites, key=lambda site: site.span.start))


def absolute_module(site: ImportSite, *, package: str) -> str | None:
    """Resolve a from-import name using an explicit containing package."""
    if site.kind == "import":
        raise ValueError("Plain imports have one absolute name per alias")
    if not site.level:
        return site.module
    return resolve_name("." * site.level + (site.module or ""), package)


def parse(
    source: str | bytes,
    *,
    filename: str = "<source>",
    feature_version: int | None = None,
    check_compile: bool = False,
) -> ParseResult:
    """Parse source and report diagnostics with half-open UTF-8 spans."""
    if isinstance(source, bytes):
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
            source = source.decode(encoding)
        except (SyntaxError, UnicodeError, LookupError) as error:
            beginning = Position(1, 0, 0)
            diagnostic = Diagnostic("PY002", str(error), Span(beginning, beginning))
            return ParseResult(filename, "", None, diagnostics=(diagnostic,))
    coordinates = _Coordinates(source)
    try:
        tree = ast.parse(source, filename=filename, feature_version=feature_version)
        if check_compile:
            compile(tree, filename, "exec", dont_inherit=True)
    except SyntaxError as error:
        line = error.lineno or 1
        offset = error.offset or 1
        span = coordinates.span(
            (line, offset - 1),
            (error.end_lineno or line, (error.end_offset or offset) - 1),
        )
        return ParseResult(
            filename, source, None, diagnostics=(Diagnostic("PY001", error.msg, span),)
        )
    tokens = tuple(
        coordinates.token(item)
        for item in tokenize.generate_tokens(io.StringIO(source, newline="").readline)
    )
    return ParseResult(filename, source, tree, tokens, _import_sites(tree, coordinates))


def parse_file(
    path: str | Path,
    *,
    feature_version: int | None = None,
    check_compile: bool = False,
) -> ParseResult:
    """Read Python source using its encoding declaration or UTF-8 default."""
    source = Path(path)
    return parse(
        source.read_bytes(),
        filename=str(source),
        feature_version=feature_version,
        check_compile=check_compile,
    )
