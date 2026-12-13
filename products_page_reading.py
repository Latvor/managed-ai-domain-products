"""Read captured page markup into the elements, copy and names the Products smell gates judge.

The reader knows HTML, not any tenant: retired names, vocabulary and marks come from the tenant
context the gates are given (`products_tenant_context`). The reader is the standard library's
tolerant HTML tokenizer. It never fetches, runs scripts or starts a process, so the same captured
markup always gives the same reading and the same smells.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from html.parser import HTMLParser
from typing import NamedTuple, Self

VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
    "source", "track", "wbr",
})
SILENT = frozenset({"script", "style", "template", "noscript", "head"})
# Elements that continue a run of text; every other element starts and ends its own segment.
INLINE = frozenset({
    "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em", "i", "kbd", "mark", "q", "s",
    "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr",
})
CONTROL_ROLES = frozenset({"button", "switch", "radio", "tab", "checkbox", "menuitemradio", "option"})
NAME_ATTRIBUTES = ("aria-label", "placeholder", "title", "alt")
COPY_META = frozenset({"description", "og:title", "og:description", "og:site_name", "twitter:title"})


class Smell(NamedTuple):
    """One deterministic finding: a stable code, the route it was read on and what was seen."""

    code: str
    route: str
    detail: str


class Element:
    __slots__ = ("attrs", "children", "parent", "tag", "span")

    def __init__(self, tag: str, attrs: dict[str, str], parent: Self | None):
        self.tag = tag
        self.attrs = attrs
        self.children: list[Self | str] = []
        self.parent = parent
        self.span: tuple[int, int] | None = None

    @property
    def classes(self) -> frozenset[str]:
        return frozenset(self.attrs.get("class", "").split())

    @property
    def role(self) -> str:
        return self.attrs.get("role", "").strip().lower()


class _Reader(HTMLParser):
    def __init__(self, markup: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#document", {}, None)
        self.open = self.root
        self.markup = markup
        self.line_starts = [0, *(m.end() for m in re.finditer("\n", markup))]

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.line_starts[line - 1] + column

    def _element(self, tag: str, attrs: list[tuple[str, str | None]]) -> Element:
        element = Element(tag, {k.lower(): (v or "") for k, v in attrs}, self.open)
        start = self._offset()
        element.span = (start, start + len(self.get_starttag_text()))
        self.open.children.append(element)
        return element

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = self._element(tag, attrs)
        if tag not in VOID:
            self.open = element

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._element(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        node: Element | None = self.open
        while node is not None and node is not self.root and node.tag != tag:
            node = node.parent
        if node is not None and node is not self.root and node.parent is not None:
            end_start = self._offset()
            end = self.markup.index(">", end_start) + 1
            for closed in (self.open, *ancestors(self.open)):
                if closed.span is not None:
                    closed.span = (closed.span[0], end if closed is node else end_start)
                if closed is node:
                    break
            self.open = node.parent

    def handle_data(self, data: str) -> None:
        self.open.children.append(data)


def read_page(markup: str) -> Element:
    """Parse captured markup into a document element."""
    if not isinstance(markup, str):
        raise TypeError("page markup must be text")
    reader = _Reader(markup)
    reader.feed(markup)
    reader.close()
    return reader.root


def walk(node: Element) -> Iterator[Element]:
    """The node and every element under it, in document order."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(child for child in reversed(current.children) if isinstance(child, Element))


def ancestors(node: Element) -> Iterator[Element]:
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


def within(node: Element, container: Element) -> bool:
    return node is container or any(a is container for a in ancestors(node))


def with_class(node: Element, name: str) -> list[Element]:
    return [e for e in walk(node) if name in e.classes]


def drawn(node: Element) -> bool:
    """False for an element the browser does not draw: hidden, script-like or styled away."""
    style = re.sub(r"\s+", "", node.attrs.get("style", "").lower())
    return not (
        node.tag in SILENT or "hidden" in node.attrs
        or "display:none" in style or "visibility:hidden" in style
    )


def _collapse(parts: Iterable[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def text_of(
    node: Element, *, drawn_only: bool = True, skip: Sequence[Element] = (), muted: Sequence[Element] = (),
) -> str:
    """Whitespace-collapsed text under the node; hidden subtrees and `skip` subtrees left out.

    A `muted` element keeps its element children but contributes none of its own text.
    """
    parts: list[str] = []
    skipped, quieted = frozenset(skip), frozenset(muted)  # Elements hash by identity.
    stack: list[Element | str] = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            parts.append(item)
        elif item not in skipped and (not drawn_only or drawn(item)):
            quiet = item in quieted
            stack.extend(c for c in reversed(item.children) if not (quiet and isinstance(c, str)))
    return _collapse(parts)


def visible_elements(node: Element, skip: Sequence[Element] = ()) -> Iterator[Element]:
    """Elements a reader can see: every ancestor up to the node is drawn and none is skipped."""
    skipped = frozenset(skip)
    stack = [node]
    while stack:
        current = stack.pop()
        if current in skipped or (current is not node and not drawn(current)):
            continue
        yield current
        stack.extend(c for c in reversed(current.children) if isinstance(c, Element))


def _inline_label(node: Element) -> str | None:
    """The words an image stands for inside a run of text, or None for an element that is not one."""
    if node.tag == "img":
        return node.attrs.get("alt", "")
    if node.role == "img":
        return node.attrs.get("aria-label", "")
    return None


def segments_of(node: Element, skip: Sequence[Element] = (), *, muted: Sequence[Element] = ()) -> list[str]:
    """Drawn text in reading order, one segment per run that no block or control boundary breaks.

    An image or `role="img"` element contributes its label inside the run, so a lockup such as
    a product name and "by" followed by a labelled maker mark reads as one phrase.
    """
    segments: list[str] = []
    run: list[str] = []
    skipped, quieted = frozenset(skip), frozenset(muted)  # Elements hash by identity.

    def close() -> None:
        text = _collapse(run)
        run.clear()
        if text:
            segments.append(text)

    def visit(item: Element | str) -> None:
        if isinstance(item, str):
            run.append(item)
            return
        if item in skipped or not drawn(item):
            return
        label = _inline_label(item)
        if label is not None:
            run.append(label)
            return
        block = item.tag not in INLINE
        if block:
            close()
        quiet = item in quieted
        for child in item.children:
            if not (quiet and isinstance(child, str)):
                visit(child)
        if block:
            close()

    visit(node)
    close()
    return segments


def copy_of(node: Element, skip: Sequence[Element] = ()) -> str:
    """Everything a reader sees or hears, one segment per line: drawn text, accessible names,
    the title and copy meta tags. Phrases never match across lines."""
    names = [
        element.attrs[attr]
        for element in visible_elements(node, skip)
        for attr in NAME_ATTRIBUTES if attr in element.attrs
    ]
    head = [text_of(e) for e in walk(node) if e.tag == "title"]
    meta = [
        e.attrs.get("content", "") for e in walk(node) if e.tag == "meta"
        and (e.attrs.get("name") or e.attrs.get("property", "")).lower() in COPY_META
    ]
    lines = [*segments_of(node, skip), *names, *head, *meta]
    return "\n".join(line for line in (_collapse([t]) for t in lines) if line)


def is_control(node: Element) -> bool:
    """An element a reader can operate with a pointer or keyboard."""
    if node.attrs.get("aria-disabled") == "true" or "disabled" in node.attrs:
        return False
    if node.tag in {"button", "select", "textarea", "summary"} or node.role in CONTROL_ROLES:
        return True
    if node.tag == "input":
        return node.attrs.get("type", "text").lower() != "hidden"
    return node.tag == "a" and "href" in node.attrs


def accessible_name(node: Element, document: Element) -> str:
    """The name assistive technology reads for a control, following the usual precedence."""
    labelled = node.attrs.get("aria-labelledby", "").split()
    if labelled:
        by_id: dict[str, Element] = {}
        for e in walk(document):  # The first element with an ID wins, as in the DOM.
            if "id" in e.attrs:
                by_id.setdefault(e.attrs["id"], e)
        return _collapse(text_of(by_id[i], drawn_only=False) for i in labelled if i in by_id)
    if node.attrs.get("aria-label", "").strip():
        return _collapse([node.attrs["aria-label"]])
    own = node.attrs.get("id")
    labels = [
        text_of(e) for e in walk(document)
        if e.tag == "label" and own and e.attrs.get("for") == own
    ]
    wrapping = [text_of(a) for a in ancestors(node) if a.tag == "label"][:1]
    text = text_of(node) if node.tag not in {"input", "textarea", "select"} else ""
    return _collapse([*labels, *wrapping, text]) or _collapse(
        [node.attrs.get(a, "") for a in ("value", "title", "placeholder")]
    )


def phrase_pattern(words: Sequence[str]) -> re.Pattern[str]:
    """Whole words on one line, as `\\b` reads them (so `per-x` contains `x`), except that a word
    inside a path or file name (`store/x.py`) does not count."""
    body = r"[^\S\n]+".join(map(re.escape, words))
    return re.compile(r"(?<![\w/.])" + body + r"(?!\w|[./]\w)", re.IGNORECASE)


def phrase_hits(text: str, phrases: Iterable[Sequence[str]]) -> list[str]:
    """Each phrase the text contains, in list order, once."""
    hits: list[str] = []
    for words in phrases:
        phrase = " ".join(words)
        if phrase not in hits and phrase_pattern(words).search(text):
            hits.append(phrase)
    return hits


def phrase_count(text: str, words: Sequence[str]) -> int:
    return len(phrase_pattern(words).findall(text))


def ordered(smells: Iterable[Smell]) -> tuple[Smell, ...]:
    """Deduplicated smells in a stable order, so equal inputs give equal results."""
    return tuple(sorted(set(smells)))
