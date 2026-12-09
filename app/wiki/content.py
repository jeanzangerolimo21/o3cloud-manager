import html
from html.parser import HTMLParser


_ALLOWED_TAGS = {
    "p", "br", "h2", "h3", "h4", "ul", "ol", "li", "strong", "b", "em", "i",
    "blockquote", "pre", "code", "a", "table", "thead", "tbody", "tr", "th", "td", "img", "hr",
}
_VOID_TAGS = {"br", "hr", "img"}
_DROP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "svg", "math", "template"}


class _SafeHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.drop_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _DROP_CONTENT_TAGS:
            self.drop_depth += 1
            return
        if self.drop_depth or tag not in _ALLOWED_TAGS:
            return
        safe_attrs = []
        attributes = dict(attrs)
        if tag == "a":
            href = _safe_url(attributes.get("href"), image=False)
            if href:
                safe_attrs.extend([("href", href), ("rel", "nofollow noopener noreferrer")])
                if attributes.get("title"):
                    safe_attrs.append(("title", attributes["title"][:240]))
        elif tag == "img":
            src = _safe_url(attributes.get("src"), image=True)
            if not src:
                return
            safe_attrs.append(("src", src))
            safe_attrs.append(("alt", (attributes.get("alt") or "")[:240]))
        elif tag in ("td", "th"):
            for name in ("colspan", "rowspan"):
                value = attributes.get(name, "")
                if value.isdigit() and 1 <= int(value) <= 20:
                    safe_attrs.append((name, value))
        attrs_html = "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in safe_attrs)
        self.parts.append(f"<{tag}{attrs_html}>")
        if tag not in _VOID_TAGS:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _DROP_CONTENT_TAGS:
            self.drop_depth = max(0, self.drop_depth - 1)
            return
        if self.drop_depth or tag not in self.stack:
            return
        while self.stack:
            current = self.stack.pop()
            self.parts.append(f"</{current}>")
            if current == tag:
                break

    def handle_data(self, data):
        if not self.drop_depth:
            self.parts.append(html.escape(data))

    def handle_entityref(self, name):
        if not self.drop_depth:
            self.parts.append(f"&amp;{html.escape(name)};")

    def finish(self):
        self.close()
        while self.stack:
            self.parts.append(f"</{self.stack.pop()}>")
        return "".join(self.parts)


def _safe_url(value, image=False):
    value = (value or "").strip()
    if not value or "\\" in value or value.startswith("//"):
        return None
    lowered = value.lower()
    if lowered.startswith(("https://", "http://", "mailto:")):
        # Imagens externas revelariam o IP do leitor e poderiam carregar pixels
        # de rastreamento; imagens devem vir do armazenamento privado da Wiki.
        return None if image else value[:1000]
    if value.startswith("/") and not value.startswith("/\\"):
        if image and not value.startswith("/wiki/anexos/"):
            return None
        return value[:1000]
    return None


def sanitizar_html(value):
    parser = _SafeHtml()
    parser.feed(value or "")
    return parser.finish()


def extrair_texto(html_value):
    parser = _TextOnly()
    parser.feed(html_value or "")
    return " ".join(" ".join(parser.parts).split())


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)
