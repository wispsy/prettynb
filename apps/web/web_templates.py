"""Spatial UI document templates over native HTML responses."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from string.templatelib import Template

from expose_api import HTMLResponse
from spatial_ui.document import render_document

from .views import page_templates


@dataclass(frozen=True, slots=True)
class PageTemplate:
    name: str
    content: Callable[[dict], Iterator[Template]]
    styles: Callable[[dict], Iterator[Template]] | None = None

    def render(self, context):
        styles = self.styles(context) if self.styles is not None else ()
        return render_document(*page_templates.layout(context, self.content(context), styles))


PAGES = {
    page.name: page for page in (
        PageTemplate("home/appearance.html", page_templates.appearance, page_templates.appearance_styles),
        PageTemplate("home/contact.html", page_templates.contact),
        PageTemplate("home/home.html", page_templates.home),
        PageTemplate("home/notebook.html", page_templates.directory),
        PageTemplate("home/search.html", page_templates.search),
        PageTemplate("shared/404.html", page_templates.missing),
        PageTemplate("shared/published.html", page_templates.published),
    )
}


class RenderedTemplate(HTMLResponse):
    def __init__(self, template, context, *, status):
        self.template, self.context = template, context
        super().__init__(template.render(context), status=status)

    async def __call__(self, scope, receive, send):
        if 'http.response.debug' in scope.get('extensions', {}):
            await send({'type': 'http.response.debug', 'info': {'template': self.template, 'context': self.context}})
        await super().__call__(scope, receive, send)


class Templates:
    def TemplateResponse(self, request, name, context, *, status=200):
        return RenderedTemplate(PAGES[name], {**context, 'request': request}, status=status)
