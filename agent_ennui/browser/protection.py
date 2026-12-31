"""Garde-fous : éléments à ne jamais toucher et sites à ne jamais visiter"""
import re
from typing import Optional
from urllib.parse import urlsplit

_CONTAINS = re.compile(r"""^(?P<base>[^:].*?):contains\((?P<q>['"])(?P<text>.+)(?P=q)\)$""")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def parse_rules(selectors: list[str]) -> list[dict]:
    """Traduit les sélecteurs, avec `balise:contains('texte')` en plus du CSS standard"""
    rules = []
    for selector in selectors:
        match = _CONTAINS.match(selector.strip())
        if match:
            rules.append({"css": match["base"], "text": match["text"].lower(), "source": selector})
        else:
            rules.append({"css": selector.strip(), "text": None, "source": selector})
    return rules


def host_of(url: str) -> Optional[str]:
    """Hôte (et port s'il n'est pas standard) d'une URL http(s), sinon None"""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    if port in (None, _DEFAULT_PORTS[parts.scheme]):
        return parts.hostname
    return f"{parts.hostname}:{port}"


# Installé dans chaque page avant ses propres scripts.
GUARD_SCRIPT = """
(() => {
    const rules = __RULES__;
    const textOf = el => [el.textContent, el.value, el.getAttribute('aria-label'), el.title]
        .filter(v => typeof v === 'string').join(' ').toLowerCase();
    const ignored = el => {
        for (let node = el; node instanceof Element; node = node.parentElement) {
            for (const rule of rules) {
                if (node.matches(rule.css) && (rule.text === null || textOf(node).includes(rule.text))) {
                    return rule.source;
                }
            }
        }
        return null;
    };
    const ignoredUrl = url => {
        const probe = document.createElement('a');
        probe.setAttribute('href', url);
        const links = [...document.querySelectorAll('a[href]')].filter(a => a.href === probe.href);
        for (const link of [probe, ...links]) {
            const rule = ignored(link);
            if (rule) return rule;
        }
        return null;
    };
    Object.defineProperty(window, '__agent_ennui_ignored', {value: ignored});
    Object.defineProperty(window, '__agent_ennui_ignored_url', {value: ignoredUrl});
    for (const type of ['pointerdown', 'mousedown', 'click', 'submit']) {
        window.addEventListener(type, event => {
            const target = event.composedPath()[0];
            if (ignored(target) || (event.submitter && ignored(event.submitter))) {
                event.preventDefault();
                event.stopImmediatePropagation();
            }
        }, true);
    }
})();
"""
