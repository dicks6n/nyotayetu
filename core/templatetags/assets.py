"""{% asset 'css/main.css' %} — a static URL with ?v=<file mtime>, so browsers fetch new CSS/JS after every change."""
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def asset(path):
    url = static(path)
    found = finders.find(path)
    if not found:
        from django.conf import settings
        candidate = os.path.join(settings.STATIC_ROOT, path)
        found = candidate if os.path.exists(candidate) else None
    if found:
        url += f"?v={int(os.path.getmtime(found))}"
    return url
