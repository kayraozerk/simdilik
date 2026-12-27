import ast
import io
import re
import tokenize
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .repository import MAX_SIZE, RECORD_DIR
from .settings import TYPES

PYTHON = {".py", ".pyi"}
JAVASCRIPT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
SUPPORTED = PYTHON | JAVASCRIPT | {".rs"}
MARKER = re.compile(r"\b(?:şimdilik|simdilik)\(([^()\r\n]*)\)\s*:")
PERMANENT = re.compile(r"\b(?:kalıcı|kalici):\s*", re.IGNORECASE)
PY_COMMENT = re.compile(
    r"#\s*(?:(?P<lint>(?:(?:ruff|flake8):\s*)?noqa\b"
    r"(?:[ \t]*:[ \t]*[A-Z]+\d+(?:[ \t]*,[ \t]*[A-Z]+\d+)*)?)"
    r"|(?P<tip>type:\s*ignore\b(?:\[[^\]]*\])?)"
    r"|(?P<guvenlik>nosec\b(?:[ \t]+B\d+(?:[ ,\t]+B\d+)*)?)"
    r"|(?P<kapsam>pragma:\s*no\s+cover\b))",
    re.IGNORECASE,
)
PY_DECORATOR = re.compile(
    r"pytest\.mark\.(?:skip|skipif|xfail)|unittest\.skip(?:If|Unless)?"
)
JS_RULE = r"[@\w][\w@/-]*"
JS_COMMENT = re.compile(
    rf"(?<!\w)(?:(?P<lint>eslint-disable(?:-next-line|-line)?\b"
    rf"(?:[ \t]+{JS_RULE}(?:[ \t]*,[ \t]*{JS_RULE})*)?)"
    r"|(?P<tip>@ts-(?:ignore|expect-error|nocheck)\b))"
)
JS_SKIP = re.compile(
    r"(?<![\w.])(?:(?:it|test|describe)\s*\.\s*(?:concurrent\s*\.\s*)?"
    r"skip(?:\s*\.\s*each)?|xit|xtest|xdescribe)\s*\("
)
RUST_ATTRIBUTE = re.compile(
    r"#!?\s*\[\s*(?:(?P<test>ignore\b)|(?P<lint>allow\s*\()|cfg_attr\s*\()"
)
RUST_ARGUMENT = re.compile(r"[(),]")
RUST_CONDITIONAL_IGNORE = re.compile(r"\s*ignore\s*(?=[=,)])")
RUST_CONDITIONAL_ALLOW = re.compile(r"\s*allow\s*\(")
JS_TOKEN = re.compile(r"""//|/\*|["'`/]""")
RUST_TOKEN = re.compile(r"""//|/\*|\b(?:r|br|cr)(?P<hashes>#{0,255})"|["']""")
RUST_BLOCK = re.compile(r"/\*|\*/")
RUST_STRING = re.compile(r'"(?:\\[\s\S]|[^"\\])*"')
RUST_CHAR = re.compile(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|[^\n])|[^'\\\n])'")
LINE_LITERAL = {
    quote: re.compile(rf"{quote}(?:\\[^\n]|[^{quote}\\\n])*(?:{quote}|\\?)")
    for quote in ("'", '"', "`")
}
JS_TEMPLATE = re.compile(r"`(?:\\[\s\S]|[^`\\])*`")
JS_REGEX = re.compile(r"/(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
JS_REGEX_CONTEXT = re.compile(
    r"(?:^|[=(:,;!?{\[&|+*%^~>-]|"
    r"\b(?:return|throw|case|yield|await|void|typeof|delete|in|of|else|do)\b|"
    r"\b(?:if|while|for|with)\s*\([^;\n]*\))\s*$",
    re.MULTILINE,
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    identifier: str


@dataclass(frozen=True)
class Suppression:
    path: str
    line: int
    text: str
    identifiers: tuple[str, ...]
    permanent: bool
    scope: tuple[str, ...]
    types: tuple[str, ...]
    display: str

    @property
    def unowned(self):
        return not self.identifiers and not self.permanent


@dataclass
class Span:
    end: int
    types: set[str] = field(default_factory=set)
    details: set[int] = field(default_factory=set)


def add_span(spans, start, end, types, details=(), *, separate=False):
    if types:
        span = spans.setdefault((start, separate), Span(start))
        span.end = max(span.end, end)
        span.types.update(types)
        span.details.update(details)


def comment_types(pattern, comment):
    return {match.lastgroup for match in pattern.finditer(comment)}


@dataclass
class SourceScan:
    markers: list[Finding]
    suppressions: list[Suppression]
    warning: str | None
    scopes: set[tuple[str, ...]] | None


def supported(path):
    return (
        not path.startswith(RECORD_DIR + "/")
        and PurePosixPath(path).suffix in SUPPORTED
    )


def dotted_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted_name(node.value)}.{node.attr}"
    return ""


def python_scan(data):
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    source = data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    lines = source.split("\n")
    tree = ast.parse(source)
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases.update(
                (name.asname or name.name, name.name)
                for name in node.names
                if name.name in {"pytest", "unittest"}
            )
        if (
            isinstance(node, ast.ImportFrom)
            and not node.level
            and node.module in {"pytest", "unittest"}
        ):
            aliases.update(
                (name.asname or name.name, f"{node.module}.{name.name}")
                for name in node.names
            )

    def resolved_name(expression):
        root, separator, rest = dotted_name(expression).partition(".")
        return aliases.get(root, root) + separator + rest

    def record_marks(node, expression):
        values = (
            expression.elts
            if isinstance(expression, (ast.List, ast.Tuple))
            else [expression]
        )
        matched = [
            value.lineno
            for value in values
            if PY_DECORATOR.fullmatch(
                resolved_name(value.func if isinstance(value, ast.Call) else value)
            )
        ]
        if matched:
            # An owner inside pytest.param covers only the parameter.
            separate = (
                isinstance(node, ast.Call)
                and resolved_name(node.func) == "pytest.param"
                and (node.lineno, False) in spans
                and any(
                    MARKER.search(comment) or has_permanent_reason(comment)
                    for line in range(node.lineno + 1, node.end_lineno + 1)
                    for _, _, comment in comments.get(line, ())
                )
            )
            add_span(
                spans,
                node.lineno,
                node.end_lineno,
                {"test"},
                matched,
                separate=separate,
            )
        return bool(matched)

    comments = defaultdict(list)
    spans = {}
    scopes = {}
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            line, column = token.start
            comments[line].append((column, token.end[1], token.string))
            add_span(spans, line, line, comment_types(PY_COMMENT, token.string))

    def visit(node, scope=()):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
            for number in range(node.lineno, node.end_lineno + 1):
                scopes[number] = scope
            for decorator in node.decorator_list:
                if record_marks(decorator, decorator):
                    scopes[decorator.lineno] = scope
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(target, ast.Name) and target.id == "pytestmark"
                for target in targets
            ):
                record_marks(node, node.value)
        if isinstance(node, ast.Call) and resolved_name(node.func) == "pytest.param":
            for keyword in node.keywords:
                if keyword.arg == "marks":
                    record_marks(node, keyword.value)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree)
    return lines, comments, spans, scopes


def c_regions(source, javascript):
    """Find comments and literals without treating either as code."""
    tokens = JS_TOKEN if javascript else RUST_TOKEN
    position = 0
    before_block = None
    while token := tokens.search(source, position):
        start = token.start()
        end = token.end()
        kind = token[0]
        context_end = start
        if before_block is not None and not source[position:start].strip():
            context_end = before_block
        before_block = context_end if kind == "/*" else None
        is_comment = kind in {"//", "/*"}
        if is_comment:
            if kind == "//":
                closing = source.find("\n", end)
                end = closing if closing != -1 else len(source)
            elif javascript:
                closing = source.find("*/", end)
                end = closing + 2 if closing != -1 else len(source)
            else:
                depth = 1
                for delimiter in RUST_BLOCK.finditer(source, end):
                    depth += 1 if delimiter[0] == "/*" else -1
                    if depth == 0:
                        end = delimiter.end()
                        break
                else:
                    end = len(source)
        elif not javascript and token["hashes"] is not None:
            delimiter = '"' + token["hashes"]
            closing = source.find(delimiter, end)
            if closing != -1:
                end = closing + len(delimiter)
            else:
                newline = source.find("\n", end)
                end = newline if newline != -1 else len(source)
        elif not javascript and kind == "'":
            char = RUST_CHAR.match(source, start)
            if char is None:
                position = end
                continue
            end = char.end()
        elif kind == "/":
            line_start = source.rfind("\n", 0, start) + 1
            regex = None
            if context_end <= line_start or JS_REGEX_CONTEXT.search(
                source, max(line_start, context_end - 300), context_end
            ):
                regex = JS_REGEX.match(source, start)
            if regex is None:
                position = end
                continue
            end = regex.end()
        else:
            literal = None
            if kind == "`":
                literal = JS_TEMPLATE.match(source, start)
            elif not javascript:
                literal = RUST_STRING.match(source, start)
            end = (literal or LINE_LITERAL[kind].match(source, start)).end()
        yield start, end, is_comment
        position = end


def c_regions_by_line(source, javascript):
    offsets = [0, *(match.end() for match in re.finditer("\n", source))]
    regions = defaultdict(list)
    for start, end, is_comment in c_regions(source, javascript):
        first = bisect_right(offsets, start)
        column = start - offsets[first - 1]
        for number, part in enumerate(source[start:end].split("\n"), first):
            if part:
                regions[number].append((column, column + len(part), part, is_comment))
            column = 0
    return regions


def without_regions(line, regions):
    chunks = []
    position = 0
    for region in regions:
        start, end = region[:2]
        chunks.append(line[position:start])
        position = end
    chunks.append(line[position:])
    return " ".join(chunks)


def rust_types(code):
    types = set()
    for attribute in RUST_ATTRIBUTE.finditer(code):
        if attribute.lastgroup:
            types.add(attribute.lastgroup)
            continue
        # The first argument is the condition. Only direct attributes after it
        # can suppress anything, even when the condition contains nested calls.
        depth = 0
        for token in RUST_ARGUMENT.finditer(code, attribute.end()):
            if token[0] == "(":
                depth += 1
            elif token[0] == ")":
                if depth == 0:
                    break
                depth -= 1
            elif token[0] == "," and depth == 0:
                if RUST_CONDITIONAL_IGNORE.match(code, token.end()):
                    types.add("test")
                elif RUST_CONDITIONAL_ALLOW.match(code, token.end()):
                    types.add("lint")
    return types


def line_scan(source, suffix):
    lines = source.split("\n")
    comments = {}
    spans = {}
    javascript = suffix in JAVASCRIPT
    regions = c_regions_by_line(source, javascript) if suffix not in PYTHON else {}
    for number, line in enumerate(lines, 1):
        if suffix in PYTHON:
            code, sign, comment = line.partition("#")
            if sign:
                comments[number] = [(len(code), len(line), sign + comment)]
            types = comment_types(PY_COMMENT, sign + comment)
            if code.lstrip().startswith("@") and PY_DECORATOR.match(code.lstrip()[1:]):
                types.add("test")
            add_span(spans, number, number, types)
            continue
        line_regions = regions.get(number, ())
        parts = [
            (start, end, text) for start, end, text, comment in line_regions if comment
        ]
        if parts:
            comments[number] = parts
        code = without_regions(line, line_regions)
        if javascript:
            types = set().union(
                *(comment_types(JS_COMMENT, text) for _, _, text in parts)
            )
            if JS_SKIP.search(code):
                types.add("test")
        else:
            types = rust_types(code)
        add_span(spans, number, number, types)
    return lines, comments, spans, {}


def has_permanent_reason(comment):
    for label in PERMANENT.finditer(comment):
        reason = comment[label.end() :]
        reason = PY_COMMENT.sub("", reason)
        reason = JS_COMMENT.sub("", reason)
        if reason.strip(" \t\r#/*:;,-"):
            return True
    return False


def suppression_text(line, parts, suffix):
    for start, end, comment in reversed(parts):
        annotations = [
            match
            for pattern in (MARKER, PERMANENT)
            if (match := pattern.search(comment))
        ]
        annotation = min(annotations, key=lambda match: match.start(), default=None)
        if annotation is None:
            continue
        prefix = comment[: annotation.start()].rstrip(" \t#/*")
        if suffix in JAVASCRIPT and JS_COMMENT.search(prefix):
            prefix = re.sub(r"[ \t]+--$", "", prefix)
        directive = (
            PY_COMMENT
            if suffix in PYTHON
            else JS_COMMENT
            if suffix in JAVASCRIPT
            else None
        )
        tail = directive.search(comment, annotation.end()) if directive else None
        if tail:
            separator = "" if suffix in PYTHON else comment[:2]
            prefix += " " + separator + comment[tail.start() :]
        if prefix.strip() and comment.endswith("*/") and not prefix.endswith("*/"):
            prefix += " */"
        line = line[:start] + prefix + line[end:]
    return re.sub(r"\s+", " ", line.strip())


def scan(path, data):
    if data is None or len(data) > MAX_SIZE or b"\0" in data:
        return SourceScan([], [], None, {()})
    suffix = PurePosixPath(path).suffix
    warning = None
    named_scopes = {()}
    if suffix in PYTHON:
        try:
            lines, comments, spans, scopes = python_scan(data)
            named_scopes.update(scopes.values())
        except (
            SyntaxError,
            UnicodeError,
            tokenize.TokenError,
            LookupError,
            RecursionError,
        ):
            named_scopes = None
            warning = f"{path}:1  Python çözümlenemedi, satır taraması kullanıldı."
            lines, comments, spans, scopes = line_scan(
                data.decode("utf-8", errors="replace"), suffix
            )
    else:
        try:
            source = data.decode("utf-8-sig")
        except UnicodeError:
            warning = f"{path}:1  UTF-8 çözümlenemedi, satır taramasında geçersiz baytlar değiştirildi."
            source = data.decode("utf-8-sig", errors="replace")
        lines, comments, spans, scopes = line_scan(source, suffix)

    markers = {
        number: tuple(
            match.group(1)
            for _, _, comment in parts
            for match in MARKER.finditer(comment)
        )
        for number, parts in comments.items()
    }
    findings = [
        Finding(path, number, identifier)
        for number, identifiers in markers.items()
        for identifier in identifiers
    ]
    suppressions = []
    for (number, _), span in sorted(spans.items()):
        covered = list(range(number, span.end + 1))
        previous = comments.get(number - 1, ())
        if previous and not without_regions(lines[number - 2], previous).strip():
            covered.insert(0, number - 1)
        identifiers = tuple(
            identifier for line in covered for identifier in markers.get(line, ())
        )
        permanent = any(
            has_permanent_reason(comment)
            for line in covered
            for _, _, comment in comments.get(line, ())
        )
        text = suppression_text(lines[number - 1], comments.get(number, ()), suffix)
        display = " … ".join(
            [
                text,
                *(
                    suppression_text(lines[line - 1], comments.get(line, ()), suffix)
                    for line in sorted(span.details - {number})
                ),
            ]
        )
        suppressions.append(
            Suppression(
                path,
                number,
                text,
                identifiers,
                permanent,
                scopes.get(number, ()),
                tuple(kind for kind in TYPES if kind in span.types),
                display,
            )
        )
    return SourceScan(findings, suppressions, warning, named_scopes)
