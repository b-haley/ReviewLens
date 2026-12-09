"""Self-contained HTML with the design of the ReviewLens statistics panel."""

from jinja2 import Environment

from reviewlens.reporting.display import (
    collection_status,
    content_method,
    content_metrics,
    group_details,
    group_metrics,
    model_name,
    overview,
    report_status,
)
from reviewlens.reporting.labels import theme_colors

_TEMPLATE = Environment(autoescape=True, trim_blocks=True, lstrip_blocks=True).from_string("""
<!doctype html>
<html lang="ru" data-theme="{{ theme }}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>ReviewLens — статистика отзывов</title>
<style>
:root, [data-theme="light"] { {{ light }} color-scheme: light; }
[data-theme="dark"] { {{ dark }} color-scheme: dark; }
@media (prefers-color-scheme: dark) {
  [data-theme="auto"] { {{ dark }} color-scheme: dark; }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 14px/1.5 "Segoe UI", system-ui, sans-serif; }
main { max-width: 1080px; margin: auto; padding: 28px clamp(14px, 4vw, 36px) 48px; }
h1,h2,h3,p { margin: 0; overflow-wrap: anywhere; }
h1 { font-size: 24px; }
h2 { font-size: 20px; }
h3 { font-size: 16px; }
header, article, article > section { margin-bottom: 20px; }
article { margin-top: 24px; }
section h3 { margin-bottom: 10px; }
a { color: var(--accent); }
p.note { color: var(--muted); font-size: 13px; margin-top: 5px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 238px), 1fr)); gap: 10px; }
.panel { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 13px 15px; }
.product { margin-bottom: 16px; }
.value { display: block; font-size: 23px; margin-top: 4px; font-variant-numeric: tabular-nums; }
.ring { float: right; width: 52px; height: 52px; border-radius: 50%; margin-left: 10px;
        background: radial-gradient(closest-side, var(--panel) 76%, transparent 78%), conic-gradient(var(--accent) calc(var(--share) * 1%), var(--bg) 0); }
progress { display: block; width: 100%; height: 9px; margin: 8px 0 2px; accent-color: var(--accent); }
details { margin-top: 10px; }
summary { cursor: pointer; font-weight: 600; }
details > .grid { margin-top: 8px; }
dl { display: grid; grid-template-columns: minmax(100px, max-content) 1fr; gap: 4px 14px; margin-bottom: 0; }
dd { margin: 0; overflow-wrap: anywhere; }
@media print {
  :root[data-theme] { {{ light }} color-scheme: light; }
  main { padding: 0; } .panel { break-inside: avoid; }
}
</style>
</head>
<body>
{% macro tile(m, ring=false) %}
  <div class="panel">
    {% if ring and m.value is not none %}<span class="ring" aria-hidden="true" style="--share:{{ m.value * 100 }}"></span>{% endif %}
    <strong>{{ m.title }}</strong>
    <span class="value">{{ m.display_value }}</span>
    {% if m.percent and m.value is not none and not ring %}
      <progress value="{{ m.value }}" max="1" aria-label="{{ m.title }}"></progress>
    {% endif %}
    {% if m.denominator %}<p class="note">{{ m.numerator }} из {{ m.denominator }}</p>{% endif %}
    {% if m.note %}<p class="note">{{ m.note }}</p>{% endif %}
  </div>
{% endmacro %}
{% macro metrics(items, ring=false) %}
  <div class="grid">
    {% for m in items if m.value is not none %}{{ tile(m, ring) }}{% endfor %}
  </div>
  {% set missing = items | selectattr("value", "none") | list %}
  {% if missing %}
  <details class="panel"><summary>Метрики без данных ({{ missing | length }})</summary>
    <div class="grid">{% for m in missing %}{{ tile(m) }}{% endfor %}</div>
  </details>
  {% endif %}
{% endmacro %}
<main>
  <header>
    <h1>ReviewLens — статистика отзывов</h1>
    <p class="note">{{ status }} · {{ notice }}</p>
    {% if warning %}<p class="note">{{ warning }}</p>{% endif %}
  </header>
  {% for card in cards %}
  <article>
    <div class="product panel">
      <h2>{{ card.title }}</h2>
      {% if card.url %}<p><a href="{{ card.url }}">Wildberries · {{ card.sku }}</a></p>{% endif %}
      {% if card.variant %}<p>Вариант: {{ card.variant }}</p>{% endif %}
      <p class="note">{{ card.collection }}</p>
    </div>
    <section>
      <h3>Основные показатели</h3>
      {{ metrics(card.overview[:2], true) }}
      <div style="height:10px"></div>{{ metrics(card.overview[2:]) }}
    </section>
    {% for group in card.groups %}
    <section>
      <h3>Модель: {{ group.name }}</h3>
      {{ metrics(group.metrics) }}
    </section>
    {% endfor %}
    <section>
      <h3>Содержание отзывов</h3>
      {% if card.content %}{{ metrics(card.content) }}{% endif %}
      <p class="note">Метод анализа: {{ card.method }}</p>
    </section>
  </article>
  {% else %}
  <p class="panel">Карточки не найдены.</p>
  {% endfor %}
  <section class="panel">
    <h3>Время работы задачи</h3>
    <dl>{% for label, value in elapsed %}<dt>{{ label }}</dt><dd>{{ value }}</dd>{% endfor %}</dl>
  </section>
</main>
</body>
</html>
""")


def _palette(dark: bool) -> str:
    keys = ("bg", "panel", "text", "muted", "border", "accent")
    return " ".join(f"--{key}: {value};" for key, value in zip(keys, theme_colors(dark), strict=True))


def _product(card):
    sku = card.get("product_sku")
    url = f"https://www.wildberries.ru/catalog/{sku}/detail.aspx" if type(sku) is int and sku > 0 else None
    content = card.get("content_metrics")
    return {
        "title": card["title"], "sku": sku, "url": url, "collection": collection_status(card), "variant": card.get("selected_variant"),
        "overview": overview(card), "content": list(content_metrics(content)), "method": content_method(content),
        "groups": [{"name": model_name(group), "metrics": [*group_details(group), *group_metrics(card, i, dashboard=True)]}
                   for i, group in enumerate(card["result"]["groups"])],
    }


def render_html(report, *, dark: bool | None = None) -> str:
    timing = report["timing"]
    elapsed = [
        (title, f"{timing[key]:.1f} с".replace(".", ",") if timing[key] is not None else "н/д")
        for key, title in (("elapsed_seconds", "Общее время"), ("collection_seconds", "Получение отзывов"),
                           ("analysis_seconds", "Анализ"))
    ]
    return _TEMPLATE.render(
        theme="auto" if dark is None else ("dark" if dark else "light"),
        light=_palette(False), dark=_palette(True), status=report_status(report),
        notice=report["notice"], warning=report["warning"],
        cards=[_product(card) for card in report["cards"]], elapsed=elapsed,
    )
