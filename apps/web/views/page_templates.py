"""The publisher’s native HTML layout, pages, and partials."""

from collections.abc import Iterator
from string.templatelib import Template
from urllib.parse import quote_plus

from spatial_ui.document import CSSValue, TrustedHTML


def layout(context, body, styles=()) -> Iterator[Template]:
    appearance = context['APPEARANCE']
    appearance_font = context['appearance_font']
    appearance_mode = context['appearance_mode']
    appearance_tokens = context['appearance_tokens']
    assets = context['assets']
    code_mode = context.get('code_mode')
    darkmode = context['darkmode']
    diagram_mode = context.get('diagram_mode')
    favicon_url = context.get('favicon_url')
    footer = context['FOOTER']
    highlight_code = context['highlight_code']
    merm_dark = context['merm_dark']
    merm_light = context['merm_light']
    page_title = context.get('page_title')
    root_path = context['root_path']
    title = context['TITLE']

    yield t"""<!DOCTYPE html>
<html lang="en" data-palette="{appearance['palette']}" data-theme="{('dark' if darkmode else 'light')}" data-mode="{appearance_mode}"
      data-font="{appearance_font}" data-heading-font="{appearance['heading_font']}" data-density="{appearance['density']}">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>"""
    if page_title and page_title != title:
        yield t"""{page_title} · """
    yield t"""{title}</title>
    """
    if favicon_url:
        yield t"""<link rel="icon" type="image/png" href="{favicon_url}">"""
    yield t"""
    <link href="{root_path}/static/css/site.css" rel="stylesheet">
    <link href="{root_path}/static/css/themes/{appearance['palette']}.css" rel="stylesheet">
    """
    yield from styles
    yield t"""
    <style>:root {{ {CSSValue(appearance_tokens)} }}</style>
    """
    if appearance['custom_css']:
        yield t"""<link href="{root_path}/static/custom/appearance.css" rel="stylesheet">"""
    yield t"""
    <script src="{root_path}/static/js/appearance.js"></script>
  </head>
  <body>
    <a class="skip-link" href="#main-content">Skip to content</a>
    """
    yield from navbar(context)
    yield t"""
    <script defer src="{root_path}/static/js/site-navigation.js"></script>
    <main id="main-content" class="shell page-content" tabindex="-1">
      """
    yield from body
    yield t"""
    </main>
    <footer class="site-footer">
      <div class="shell">{TrustedHTML(footer)}</div>
    </footer>
    """
    if diagram_mode:
        yield t"""
    <script defer src="{root_path}/static/js/diagram-loader.js"
            data-mermaid-src="{assets['mermaid-js']['url']}"
            data-mermaid-integrity="{assets['mermaid-js']['integrity']}"
            data-mermaid-theme="{(merm_dark if darkmode else merm_light)}"
            data-mermaid-light="{merm_light}" data-mermaid-dark="{merm_dark}"
            data-diagram-mode="{diagram_mode}"></script>
    """
    if code_mode:
        yield t"""
    <script defer src="{root_path}/static/js/code-tools.js"
            data-highlight="{('on' if highlight_code else 'off')}"
            data-highlight-src="{assets['highlight-js']['url']}"
            data-highlight-integrity="{assets['highlight-js']['integrity']}"
            data-highlight-style="{assets['highlight-css']['url']}"
            data-highlight-style-light="{assets['highlight-css-light']['url']}"
            data-highlight-style-dark="{assets['highlight-css-dark']['url']}"
            data-highlight-integrity-light="{assets['highlight-css-light']['integrity']}"
            data-highlight-integrity-dark="{assets['highlight-css-dark']['integrity']}"
            data-highlight-style-integrity="{assets['highlight-css']['integrity']}"></script>
    """
    yield t"""
  </body>
</html>"""


def option(value, label, *, selected):
    selected_attribute = t" selected" if selected else t""
    return t'<option value="{value}"{selected_attribute}>{label}</option>'


def navbar(context) -> Iterator[Template]:
    appearance = context['APPEARANCE']
    appearance_font = context['appearance_font']
    appearance_mode = context['appearance_mode']
    darkmode = context['darkmode']
    nav_brand = context['NAV_BRAND']
    nav_pages = context['NAV_PAGES']
    request = context['request']
    root_path = context['root_path']
    hidden_class = '' if appearance['button_labels'] else ' visually-hidden'

    yield t"""<header class="site-header">
  <nav class="shell site-nav" aria-label="Main navigation">
    <a class="site-brand" href="{root_path}/"><svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#book-open"></use></svg><span>{TrustedHTML(nav_brand)}</span></a>
    <form class="theme-form" action="{root_path}/theme" method="POST">
      <input type="hidden" name="return_to" value="{request.url.path}">
      <button type="submit" class="button button-secondary" name="darkmode" data-theme-toggle
              aria-label="{('Light theme' if darkmode else 'Dark theme')}" value="{('lightmode' if darkmode else 'darkmode')}">
        <svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#sun"></use></svg>
        <span data-theme-label class="control-label{hidden_class}">{('Light theme' if darkmode else 'Dark theme')}</span>
      </button>
    </form>
    <details class="site-menu">
    <summary class="button button-secondary nav-toggle" aria-controls="site-navigation" aria-label="Menu">
      <svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#menu"></use></svg><span class="control-label{hidden_class}">Menu</span>
    </summary>
    <div id="site-navigation" class="nav-panel">
      <ul class="nav-list">{TrustedHTML(nav_pages)}<li><a class="nav-link" href="{root_path}/n/search">Search</a></li><li><a class="nav-link" href="{root_path}/appearance">Appearance</a></li></ul>
      <details class="appearance-picker">
        <summary>Quick appearance</summary>
        <form action="{root_path}/appearance" method="POST" class="stack">
          <input type="hidden" name="return_to" value="{request.url.path}">
          <label>Mode<select name="mode">
            """
    for value in ['light', 'dark', 'system']:
        yield option(value, value.title(), selected=appearance_mode == value)
    yield t"""
          </select></label>
          <label>Font<select name="font">
            """
    for value in ['sans', 'serif', 'mono']:
        yield option(value, value.title(), selected=appearance_font == value)
    yield t"""
          </select></label>
          <button class="button" type="submit">Save appearance</button>
          <a href="{root_path}/appearance">Appearance preferences</a>
        </form>
      </details>
    </div>
    </details>
  </nav>
</header>"""


def index_entries(context) -> Iterator[Template]:
    notebook_index = context['notebook_index']
    root_path = context['root_path']

    yield t"""<nav aria-label="Directory breadcrumbs" class="breadcrumbs">
  <ol>
    """
    for position, crumb in enumerate(notebook_index['breadcrumbs'], 1):
        last = position == len(notebook_index['breadcrumbs'])
        yield t"""
    <li>"""
        if last:
            yield t"""<span aria-current="page">{crumb['label']}</span>"""
        else:
            yield t"""<a href="{crumb['url']}">{crumb['label']}</a>"""
        yield t"""</li>
    """
    yield t"""
  </ol>
</nav>
<p><a href="{root_path}/n/search">Search this notebook</a></p>
"""
    if notebook_index['items']:
        yield t"""
<ul class="notebook-list">
  """
        for item in notebook_index['items']:
            yield t"""
  <li><a href="{item['url']}">{item['title']}</a>"""
            if item['kind'] == 'directory':
                yield t""" <span class="text-muted">Directory</span>"""
            yield t"""</li>
  """
        yield t"""
</ul>
"""
    else:
        yield t"""
<p>No published entries in this directory.</p>
"""
    yield t"""
<nav aria-label="Index pages" class="reading-links">
  """
    if notebook_index['previous_url']:
        yield t"""<a href="{notebook_index['previous_url']}">Previous entries</a>"""
    if notebook_index['next_url']:
        yield t"""<a href="{notebook_index['next_url']}">Next entries</a>"""
    yield t"""
</nav>"""


def home(context) -> Iterator[Template]:
    root_path = context['root_path']
    title = context['TITLE']

    yield t"""
<section class="prose">
  <h1>{title}</h1>
  """
    yield from index_entries(context)
    yield t"""
  <p><a href="{root_path}/contact">Leave a message</a></p>
</section>
"""


def directory(context) -> Iterator[Template]:
    notebook_index = context['notebook_index']

    yield t"""
<section class="prose">
  <h1>{(notebook_index['directory'].rsplit('/', 1)[-1] if notebook_index['directory'] else 'Notebook')}</h1>
  """
    yield from index_entries(context)
    yield t"""
</section>
"""


def contact(context) -> Iterator[Template]:
    form_error = context.get('form_error')
    form_sent = context.get('form_sent')
    root_path = context['root_path']
    described_by = t' aria-describedby="form-error"' if form_error else t''

    yield t"""
<h1>Contact</h1>
"""
    if form_sent:
        yield t"""<p class="notice" role="status">Your message was saved locally.</p>"""
    if form_error:
        yield t"""<p class="notice notice-error" id="form-error" role="alert">{form_error}</p>"""
    yield t"""
<form class="stack contact-form" action="{root_path}/forms/contact" method="POST">
  <div class="field">
    <label for="email_address">Email address</label>
    <input type="email" id="email_address" name="email_address" autocomplete="email" maxlength="254" required{described_by}>
  </div>
  <div class="field">
    <label for="email_message">Message</label>
    <textarea id="email_message" name="email_message" maxlength="5000" rows="6" required{described_by}></textarea>
  </div>
  <button type="submit" class="button">Save message</button>
</form>
"""


def search(context) -> Iterator[Template]:
    next_url = context['next_url']
    previous_url = context['previous_url']
    query = context['query']
    report = context['report']
    root_path = context['root_path']
    search_field = context['search_field']
    tags = context['tags']

    yield t"""
<section class="prose stack">
  <h1>Search the notebook</h1>
  <form class="stack" method="get" action="{root_path}/n/search" role="search">
    <div class="field">
      <label for="query">Search text</label>
      <input id="query" type="search" name="q" value="{query}" maxlength="512" required>
    </div>
    <div class="field">
      <label for="search-field">Search in</label>
      <select id="search-field" name="field">
        """
    for (value, label) in [('any', 'Title, content and tags'), ('title', 'Titles'), ('content', 'Content'), ('tag', 'Tags')]:
        yield option(value, label, selected=search_field == value)
    yield t"""
      </select>
    </div>
    <div class="field">
      <label for="tag-filter">Require tag (optional)</label>
      <input id="tag-filter" name="tag" value="{(tags[0] if tags else '')}" maxlength="65">
    </div>
    """
    for tag in tags[1:]:
        yield t"""<input type="hidden" name="tag" value="{tag}">"""
    yield t"""
    <button class="button" type="submit">Search</button>
  </form>
  """
    if report is not None:
        yield t"""
  <p role="status">{report['total']} matching {('page' if report['total'] == 1 else 'pages')}.</p>
  <ol class="stack" start="{report['offset'] + 1}">
    """
        for hit in report['hits']:
            yield t"""
    <li>
      <h2><a href="{root_path}{hit['route']}">{hit['title']}</a></h2>
      <p>{hit['excerpt']}</p>
      """
            if hit['tags']:
                yield t"""<p class="text-muted">"""
                for tag in hit['tags']:
                    yield t"""#{tag} """
                yield t"""</p>"""
            yield t"""
    </li>
    """
        yield t"""
  </ol>
  <nav aria-label="Search results pages">
    """
        if previous_url:
            yield t"""<a href="{previous_url}" rel="prev">Previous results</a>"""
        if next_url:
            yield t"""<a href="{next_url}" rel="next">Next results</a>"""
        yield t"""
  </nav>
  """
    else:
        yield t"""
  <p>Search titles, content or tags in currently published pages. Search text is literal.</p>
  """
    yield t"""
</section>
"""


def published(context) -> Iterator[Template]:
    navigation = context.get('navigation')
    page_content = context['page_content']
    root_path = context['root_path']

    if navigation:
        yield t"""
<nav aria-label="Note breadcrumbs" class="breadcrumbs">
  <ol>
    """
        for crumb in navigation['breadcrumbs']:
            yield t"""<li><a href="{crumb['url']}">{crumb['label']}</a></li>"""
        yield t"""
    <li><span aria-current="page">{navigation['current']['title']}</span></li>
  </ol>
</nav>
<nav aria-label="Notebook navigation" class="reading-links">
  <a class="button button-secondary" href="{navigation['index_url']}" data-notebook-back data-root-path="{root_path}">Back</a>
  <a href="{navigation['index_url']}">Directory index</a>
  <a href="{root_path}/n/search">Search</a>
</nav>
"""
        if navigation['outline']:
            yield t"""
<details class="reading-panel" open>
  <summary>On this page</summary>
  <ol class="heading-outline">
    """
            for heading in navigation['outline']:
                yield t"""
    <li class="heading-level-{heading['level']}">"""
                if heading['url']:
                    yield t"""<a href="{heading['url']}">{heading['title']}</a>"""
                else:
                    yield t"""<span>{heading['title']}</span>"""
                yield t"""</li>
    """
            yield t"""
  </ol>
</details>
"""
    yield t"""
<article class="prose" data-publication>{TrustedHTML(page_content)}</article>
"""
    if navigation:
        yield t"""
<nav aria-label="Reading order" class="reading-links">
  """
        if navigation['previous']:
            yield t"""<a rel="prev" href="{navigation['previous']['url']}">Previous: {navigation['previous']['title']}</a>"""
        if navigation['next']:
            yield t"""<a rel="next" href="{navigation['next']['url']}">Next: {navigation['next']['title']}</a>"""
        yield t"""
</nav>
"""
        if navigation['backlinks']:
            yield t"""
<section class="reading-panel" aria-label="Linked from">
  <h2>Linked from</h2>
  <ul>"""
            for note in navigation['backlinks']:
                yield t"""<li><a href="{note['url']}">{note['title']}</a></li>"""
            yield t"""</ul>
</section>
"""
        if navigation['related']:
            yield t"""
<details class="reading-panel">
  <summary>Related notes</summary>
  <ul>
    """
            for note in navigation['related']:
                yield t"""
    <li><a href="{note['url']}">{note['title']}</a>
      <span class="text-muted">"""
                if note['linked_from']:
                    yield t"""Linked here"""
                if note['links_to']:
                    if note['linked_from']:
                        yield t"""; """
                    yield t"""links to this page"""
                if note['shared_tags']:
                    if note['linked_from'] or note['links_to']:
                        yield t"""; """
                    shared_tags = ', '.join(f'#{tag}' for tag in note['shared_tags'])
                    yield t"""shared tags: {shared_tags}"""
                yield t"""</span>
    </li>
    """
            yield t"""
  </ul>
</details>
"""
        yield t"""
<script defer src="{root_path}/static/js/notebook-navigation.js"></script>
"""


def missing(context) -> Iterator[Template]:
    unavailable_content = context['unavailable_content']

    yield t"""

<h1>Page doesn't exist</h1>
<p>This page could not be found (404).</p>
<p>Search for <b>{unavailable_content}</b> externally?</p>

<p><a href="https://duckduckgo.com/?q={quote_plus(unavailable_content)}"> Duck Duck Go </a></p>
<p><a href="https://en.wikipedia.org/wiki/Special:Search?search={quote_plus(unavailable_content)}"> Wikipedia </a></p>
<p><a href="https://en.wiktionary.org/wiki/Special:Search?search={quote_plus(unavailable_content)}">Wikitionary</a></p>


"""


def appearance_styles(context) -> Iterator[Template]:
    appearance = context['APPEARANCE']
    root_path = context['root_path']
    theme_families = context['theme_families']

    for family in theme_families:
        if not (family != appearance['palette']):
            continue
        yield t"""
    <link href="{root_path}/static/css/themes/{family}.css" rel="stylesheet">
  """
    yield t"""
  <link href="{root_path}/static/css/appearance-preferences.css" rel="stylesheet">
"""


def appearance(context) -> Iterator[Template]:
    appearance = context['APPEARANCE']
    appearance_font = context['appearance_font']
    appearance_tokens = context['appearance_tokens']
    preference_saved = context.get('preference_saved')
    preference_theme = context['preference_theme']
    root_path = context['root_path']
    theme_families = context['theme_families']

    yield t"""
<section class="appearance-page" aria-labelledby="appearance-title">
  <h1 id="appearance-title">Appearance preferences</h1>
  """
    if preference_saved:
        yield t"""<p class="notice" role="status">Appearance saved.</p>"""
    yield t"""
  <div class="theme-families" aria-label="Example theme families">
    """
    for (family, description) in [('paper', 'A warm reading surface'), ('midnight', 'Blue-tinted dark mode'), ('forest', 'Soft botanical colors'), ('dark', 'Neutral charcoal')]:
        yield t"""
      <article class="theme-example" data-preview-palette="{family}" data-preview-mode="{theme_families[family]}">
        <h2 class="theme-example-heading"><span class="theme-example-symbol"><svg class="appearance-icon" aria-hidden="true"><use href="{root_path}/static/icons/appearance.svg#{({'paper': 'book-open', 'midnight': 'moon', 'forest': 'leaf', 'dark': 'contrast'}[family])}"></use></svg></span>{family.title()}</h2>
        <div class="theme-example-notebook"><strong>Notebook</strong><span>{description}</span></div>
      </article>
    """
    yield t"""
  </div>
  <form action="{root_path}/appearance" method="POST" class="appearance-workspace" data-appearance-form>
    <h2 class="preferences-title">Appearance preferences</h2>
    <input type="hidden" name="return_to" value="{root_path}/appearance?saved=1">
    <div class="appearance-controls">
      <label class="field" for="preference-theme">Theme
        <select id="preference-theme" name="theme">
          """
    for family in theme_families:
        yield option(family, family.title(), selected=preference_theme == family)
    yield t"""
        </select>
      </label>
      <label class="field" for="preference-font">Font family
        <select id="preference-font" name="font">
          """
    for (value, label) in [('serif', 'Serif'), ('sans', 'Sans-serif'), ('mono', 'Monospace')]:
        yield option(value, label, selected=appearance_font == value)
    yield t"""
        </select>
      </label>
      <label class="field" for="preference-density">Content density
        <select id="preference-density" name="density">
          """
    for value in ['comfortable', 'compact']:
        yield option(value, value.title(), selected=appearance['density'] == value)
    yield t"""
        </select>
      </label>
      <div class="field accent-field">
        <span id="accent-label">Accent color</span>
        <div class="accent-swatches" role="group" aria-labelledby="accent-label">
          """
    for (label, color) in [('Green', '#8ab894'), ('Blue', '#8cb7e2'), ('Lavender', '#b59be4'), ('Sand', '#dba871')]:
        yield t"""
          <button type="button" class="accent-swatch" style="--swatch-color:{CSSValue(color)}" data-accent-swatch="{color}" aria-label="{label} accent" aria-pressed="false" hidden></button>
          """
    yield t"""
        </div>
        <details class="custom-accent">
          <summary>Custom color</summary>
          <label for="preference-accent">Choose a color</label>
          <input id="preference-accent" type="color" name="accent" value="{appearance['accent'] or '#8ab894'}" data-default-accent="{('false' if appearance['accent'] else 'true')}">
        </details>
        <button type="button" class="theme-accent-reset" data-accent-reset hidden>Use theme color</button>
        <input type="hidden" name="accent" value="default" data-accent-default disabled>
      </div>
      <div class="radius-field">
        <label for="preference-radius">Corner radius: <output for="preference-radius" data-radius-output>{appearance['radius']}</output>px</label>
        <input id="preference-radius" name="radius" type="range" min="0" max="20" step="2" value="{appearance['radius']}" list="radius-stops">
        <datalist id="radius-stops">"""
    for value in range(0, 21, 2):
        yield t"""<option value="{value}"></option>"""
    yield t"""</datalist>
      </div>
    </div>
    <article class="appearance-preview" aria-label="Notebook appearance preview" data-appearance-preview
             data-preview-palette="{preference_theme}" data-preview-mode="{theme_families[preference_theme]}"
             data-font="{appearance_font}" data-density="{appearance['density']}" style="{CSSValue(appearance_tokens)}">
      <header class="preview-header"><span class="preview-brand"><svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#book-open"></use></svg> Pretty Notebook</span><span class="preview-menu"><svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#menu"></use></svg></span></header>
      <div class="preview-note">
        <p class="preview-eyebrow">MY NOTEBOOK / WRITING</p>
        <h2 data-preview-title>A quiet little notebook</h2>
        <p data-preview-body>Every good idea begins somewhere. A place to collect thoughts, stories, and discoveries.</p>
        <div class="preview-actions">
          <button type="button" class="button" data-preview-new hidden>New note</button>
          <button type="button" class="button button-secondary" data-preview-edit hidden>Edit notebook</button>
        </div>
      </div>
    </article>
    <div class="configuration-actions">
      <button type="submit" class="button">Save appearance</button>
      <button type="button" class="button button-secondary" data-copy-appearance hidden><svg class="appearance-icon" aria-hidden="true" focusable="false"><use href="{root_path}/static/icons/appearance.svg#copy"></use></svg> Copy configuration</button>
    </div>
    <p role="status" aria-live="polite" data-appearance-status></p>
    <label class="field" data-configuration-fallback hidden>Configuration
      <textarea rows="9" readonly data-configuration-text aria-label="Appearance configuration"></textarea>
    </label>
    <p class="appearance-help">Preview independent appearance settings, then save to use them throughout this site. New note and Edit notebook change only the sample.</p>
    <noscript><p class="notice">Save appearance to apply your choices. Live preview and copying require JavaScript; Custom color remains available.</p></noscript>
  </form>
</section>
<script defer src="{root_path}/static/js/appearance-preferences.js"></script>
"""
