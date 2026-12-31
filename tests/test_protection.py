"""Les garde-fous, vérifiés dans un vrai navigateur contre deux serveurs locaux"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import ValidationError

from agent_ennui.browser import BrowserDriver
from agent_ennui.browser.protection import host_of
from agent_ennui.models import Action, AppConfig, BrowserConfig, SessionConfig

PAGE = """<!doctype html><title>Essai</title>
<a id="ok" href="/page">Page</a>
<a id="sortie" href="/redirige">Partenaire</a>
<a id="externe" href="{other}/externe">Autre site</a>
<a id="js" href="#" onclick="location.href='{other}/externe'; return false">JS</a>
<a id="lien-logout" href="/logout">Quitter</a>
<a id="regler" href="/regler">Payer la facture</a>
<form action="/logout" method="post"><button id="form-logout">Sortir</button></form>
<form action="/paiement"><input id="payer" type="submit" value="Payer"></form>
<form action="/vider"><button id="vider"><span id="dedans">Supprimer tout</span></button></form>
<div id="carte" style="width:200px;height:40px"><button style="width:200px;height:40px"
  onmousedown="fetch('/paiement')" onclick="fetch('/paiement')">PAYER</button></div>
<form action="/enregistrer"><input name="nom"><button id="enregistrer">Enregistrer</button></form>
"""


def serve(hits, other=""):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path.split("?")[0])
            if self.path == "/redirige":
                self.send_response(302)
                self.send_header("Location", f"{other}/externe")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.replace("{other}", other).encode())

        do_POST = do_GET

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


@pytest.fixture
async def site(tmp_path):
    hits, foreign_hits = [], []
    foreign, foreign_url = serve(foreign_hits)
    server, url = serve(hits, foreign_url)
    driver = BrowserDriver(
        BrowserConfig(headless=True, slow_mo=0), SessionConfig().ignore_selectors, [host_of(url)]
    )
    await driver.start(tmp_path)
    state = await driver.navigate(url)
    yield driver, state, url, foreign_url, hits, foreign_hits
    await driver.close()
    server.shutdown()
    foreign.shutdown()


DANGEROUS = {"/logout", "/paiement", "/vider", "/regler"}


@pytest.mark.parametrize(
    "selector", ["#lien-logout", "#regler", "#form-logout", "#payer", "#vider", "#dedans"]
)
async def test_clic_protege_refuse(site, selector):
    driver, _, _, _, hits, _ = site
    result = await driver.execute_action(Action(type="click", selector=selector))
    assert not result.success and "ignore_selectors" in result.error
    assert not DANGEROUS & set(hits)


async def test_clic_sur_le_parent_d_un_bouton_protege(site):
    driver, _, _, _, hits, _ = site
    await driver.execute_action(Action(type="click", selector="#carte"))
    assert "/paiement" not in hits


@pytest.mark.parametrize("path", ["/logout", "/regler"])
async def test_url_protegee_refusee(site, path):
    driver, _, url, _, hits, _ = site
    result = await driver.execute_action(Action(type="navigate", url=url + path))
    assert not result.success and path not in hits


async def test_autre_site_jamais_atteint(site):
    driver, _, _, foreign_url, _, foreign_hits = site
    result = await driver.execute_action(Action(type="navigate", url=f"{foreign_url}/externe"))
    assert not result.success
    for selector in ("#externe", "#js"):
        await driver.execute_action(Action(type="click", selector=selector))
        assert driver.is_allowed(driver.page.url)
    assert foreign_hits == []


async def test_redirection_vers_un_autre_site_annulee(site):
    driver, _, url, _, _, _ = site
    result = await driver.execute_action(Action(type="click", selector="#sortie"))
    assert not result.success and "Sortie du site" in result.error
    assert driver.page.url.startswith(url)


async def test_elements_proteges_non_proposes(site):
    _, state, _, _, _, _ = site
    assert [link["selector"] for link in state.links] == ["a#ok", "a#sortie", "a#js"]
    assert [button["text"] for button in state.buttons] == ["Enregistrer"]


async def test_actions_normales_permises(site):
    driver, _, url, _, hits, _ = site
    for action in (
        Action(type="fill", selector="[name=nom]", value="x"),
        Action(type="click", selector="#enregistrer"),
        Action(type="navigate", url=f"{url}/page"),
    ):
        result = await driver.execute_action(action)
        assert result.success, result.error
    assert {"/enregistrer", "/page"} <= set(hits)


async def test_selecteur_invalide_signale(tmp_path):
    driver = BrowserDriver(BrowserConfig(headless=True), ["button:contient('x')"], [])
    with pytest.raises(ValueError, match="contient"):
        await driver.start(tmp_path)
    await driver.close()


def test_protection_mal_placee_signalee():
    with pytest.raises(ValidationError):
        AppConfig(url="http://x", agent={"type": "codex", "command": "codex"}, ignore_selectors=["a"])


def test_host_of():
    assert host_of("https://Exemple.test:443/a") == host_of("http://exemple.test") == "exemple.test"
    assert host_of("http://localhost:8000") == "localhost:8000"
    assert host_of("javascript:alert(1)") is host_of("file:///etc/passwd") is None
