"""Wrapper Playwright pour navigateur visible (CDP)"""
import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Optional

from playwright.async_api import Browser, BrowserContext, Page, async_playwright
from rich.console import Console

console = Console()

from ..models import Action, ActionResult, BrowserConfig, ElementInfo, PageState
from .protection import GUARD_SCRIPT, host_of, parse_rules


class BrowserDriver:
    """Gère le navigateur Playwright avec support visible/headless"""

    def __init__(self, config: BrowserConfig, ignore_selectors: list[str], allowed_hosts: list[str]):
        self.config = config
        self._rules = parse_rules(ignore_selectors)
        self._allowed_hosts = {host.lower() for host in allowed_hosts}
        self._last_url: Optional[str] = None
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._crash_dir: Optional[Path] = None

    async def start(self, crash_dir: Path):
        """Lance le navigateur"""
        self._crash_dir = crash_dir
        self.playwright = await async_playwright().start()

        # Arguments pour Chrome visible
        args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            "--no-sandbox",
        ]

        if not self.config.headless:
            # Mode visible - ouvrir une vraie fenêtre Chrome
            args.extend([
                "--start-maximized",
                "--disable-infobars",
            ])

        # Chrome du système s'il existe, sinon le Chromium de Playwright
        self.browser = await self.playwright.chromium.launch(
            channel="chrome" if shutil.which("google-chrome") else None,
            headless=self.config.headless,
            args=args,
            slow_mo=self.config.slow_mo,
        )

        # Contexte avec viewport
        viewport = None if not self.config.headless else {
            "width": self.config.viewport_width,
            "height": self.config.viewport_height,
        }

        self.context = await self.browser.new_context(
            viewport=viewport,
            user_agent=self.config.user_agent,
            record_video_dir=self.config.video_dir if self.config.record_video else None,
            ignore_https_errors=True,  # Ignorer erreurs SSL
        )

        # Activer CDP pour inspection si visible
        if not self.config.headless:
            # Exposer la page pour CDP
            pass

        await self.context.route("**/*", self._block_foreign_navigation)

        self.page = await self.context.new_page()
        await self._install_guard()

        # Injecter des helpers pour détection erreurs
        await self._inject_error_detectors()

        console.print(f"[green]🌐 Navigateur lancé ({'visible' if not self.config.headless else 'headless'})[/]")

    async def _install_guard(self):
        """Vérifie les sélecteurs à ignorer puis les protège dans chaque page"""
        for rule in self._rules:
            try:
                await self.page.evaluate("css => document.querySelector(css)", rule["css"])
            except Exception as e:
                raise ValueError(f"ignore_selectors invalide : {rule['source']}") from e
        await self.context.add_init_script(GUARD_SCRIPT.replace("__RULES__", json.dumps(self._rules)))

    def is_allowed(self, url: str) -> bool:
        """L'URL appartient-elle à l'application testée ?"""
        return host_of(url) in self._allowed_hosts

    async def _block_foreign_navigation(self, route):
        """Empêche une page de partir vers un autre site"""
        request = route.request
        if request.is_navigation_request() and not request.frame.parent_frame and not self.is_allowed(request.url):
            await route.abort("aborted")
        else:
            await route.continue_()

    async def _refusal(self, action: Action) -> Optional[str]:
        """Raison de refuser l'action, ou None si elle est permise"""
        if action.type.value == "navigate":
            if not self.is_allowed(action.url or ""):
                return f"hors du site testé : {action.url}"
            rule = await self.page.evaluate("url => window.__agent_ennui_ignored_url(url)", action.url)
        elif action.selector:
            target = self.page.locator(action.selector).first
            rule = await target.evaluate("el => window.__agent_ennui_ignored(el)", timeout=5000)
        else:
            return None
        return f"protégé par ignore_selectors : {rule}" if rule else None

    async def _inject_error_detectors(self):
        """Injecte des listeners pour capturer erreurs JS, réseau, console"""
        await self.page.add_init_script("""
            window.__agent_ennui_errors = [];
            window.__agent_ennui_network_errors = [];

            // Erreurs JavaScript
            window.addEventListener('error', (e) => {
                window.__agent_ennui_errors.push({
                    type: 'javascript_error',
                    message: e.message,
                    filename: e.filename,
                    lineno: e.lineno,
                    colno: e.colno,
                    stack: e.error?.stack,
                    timestamp: Date.now()
                });
            });

            // Promesses rejetées
            window.addEventListener('unhandledrejection', (e) => {
                window.__agent_ennui_errors.push({
                    type: 'unhandled_rejection',
                    message: e.reason?.message || String(e.reason),
                    stack: e.reason?.stack,
                    timestamp: Date.now()
                });
            });

            // Erreurs réseau
            const originalFetch = window.fetch;
            window.fetch = async (...args) => {
                try {
                    const response = await originalFetch(...args);
                    if (response.status >= 500) {
                        window.__agent_ennui_network_errors.push({
                            type: 'error_500',
                            url: args[0],
                            status: response.status,
                            timestamp: Date.now()
                        });
                    }
                    return response;
                } catch (err) {
                    window.__agent_ennui_network_errors.push({
                        type: 'network_error',
                        url: args[0],
                        message: err.message,
                        timestamp: Date.now()
                    });
                    throw err;
                }
            };
        """)

    async def navigate(self, url: str, wait_until: str = "networkidle") -> PageState:
        """Navigate vers une URL et retourne l'état de la page"""
        if not self.page:
            raise RuntimeError("Navigateur non démarré")

        await self.page.goto(url, wait_until=wait_until, timeout=30000)
        if not self.is_allowed(self.page.url):
            raise RuntimeError(
                f"{url} redirige vers {host_of(self.page.url)}. "
                "Si ce site fait partie de l'application, ajoute-le à session.allowed_hosts."
            )
        self._last_url = self.page.url
        return await self.get_page_state()

    async def get_page_state(self, screenshot: bool = False) -> PageState:
        """Capture l'état complet de la page courante"""
        if not self.page:
            raise RuntimeError("Navigateur non démarré")

        # Récupérer erreurs JS injectées
        js_errors = await self.page.evaluate("window.__agent_ennui_errors || []")
        network_errors = await self.page.evaluate("window.__agent_ennui_network_errors || []")

        # Vider les buffers
        await self.page.evaluate("window.__agent_ennui_errors = []")
        await self.page.evaluate("window.__agent_ennui_network_errors = []")

        # Extraire éléments interactifs
        elements = await self._extract_elements()
        forms = await self._extract_forms()
        links = [link for link in await self._extract_links() if self.is_allowed(link["href"])]
        buttons = await self._extract_buttons()

        screenshot_path = None
        if screenshot and self._crash_dir:
            screenshot_path = str(self._crash_dir / f"state_{int(asyncio.get_event_loop().time()*1000)}.png")
            await self.page.screenshot(path=screenshot_path, full_page=True)

        return PageState(
            url=self.page.url,
            title=await self.page.title(),
            elements=elements,
            forms=forms,
            links=links,
            buttons=buttons,
            screenshot_path=screenshot_path,
        )

    async def _extract_elements(self) -> list[ElementInfo]:
        """Extrait tous les éléments interactifs"""
        return await self.page.evaluate("""
            () => {
                const elements = [];
                const selectors = 'a, button, input, select, textarea, [role="button"], [onclick], [href]';
                document.querySelectorAll(selectors).forEach(el => {
                    if (window.__agent_ennui_ignored(el)) return;
                    const rect = el.getBoundingClientRect();
                    if (rect.width > 0 && rect.height > 0) {
                        elements.push({
                            selector: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className ? '.' + el.className.split(' ').join('.') : ''),
                            tag: el.tagName.toLowerCase(),
                            type: el.type || null,
                            name: el.name || null,
                            placeholder: el.placeholder || null,
                            text: el.innerText?.trim().substring(0, 100) || null,
                            is_visible: el.offsetParent !== null,
                            is_enabled: !el.disabled,
                            bbox: {x: rect.x, y: rect.y, width: rect.width, height: rect.height}
                        });
                    }
                });
                return elements;
            }
        """)

    async def _extract_forms(self) -> list[dict]:
        """Extrait tous les formulaires avec leurs champs"""
        return await self.page.evaluate("""
            () => {
                const forms = [];
                document.querySelectorAll('form').forEach(form => {
                    if (window.__agent_ennui_ignored(form)) return;
                    const fields = [];
                    form.querySelectorAll('input, select, textarea').forEach(field => {
                        fields.push({
                            selector: field.tagName.toLowerCase() + (field.id ? '#' + field.id : '') + (field.name ? '[name="' + field.name + '"]' : ''),
                            tag: field.tagName.toLowerCase(),
                            type: field.type || 'text',
                            name: field.name || null,
                            placeholder: field.placeholder || null,
                            required: field.required,
                            value: field.value
                        });
                    });
                    if (fields.length > 0) {
                        forms.push({
                            selector: 'form' + (form.id ? '#' + form.id : ''),
                            action: form.action || window.location.href,
                            method: form.method || 'GET',
                            fields
                        });
                    }
                });
                return forms;
            }
        """)

    async def _extract_links(self) -> list[dict]:
        """Extrait tous les liens"""
        return await self.page.evaluate("""
            () => {
                const links = [];
                document.querySelectorAll('a[href]').forEach(a => {
                    if (window.__agent_ennui_ignored(a)) return;
                    const href = a.href;
                    // Ignorer ancres, javascript:, mailto:, tel:
                    if (!href.startsWith('#') && !href.startsWith('javascript:') && !href.startsWith('mailto:') && !href.startsWith('tel:')) {
                        links.push({
                            selector: 'a' + (a.id ? '#' + a.id : ''),
                            href: href,
                            text: a.innerText?.trim().substring(0, 100) || '',
                            external: new URL(href).origin !== window.location.origin
                        });
                    }
                });
                return links;
            }
        """)

    async def _extract_buttons(self) -> list[dict]:
        """Extrait tous les boutons"""
        return await self.page.evaluate("""
            () => {
                const buttons = [];
                document.querySelectorAll('button, input[type="submit"], input[type="button"], [role="button"]').forEach(btn => {
                    if (window.__agent_ennui_ignored(btn)) return;
                    buttons.push({
                        selector: btn.tagName.toLowerCase() + (btn.id ? '#' + btn.id : '') + (btn.className ? '.' + btn.className.split(' ').join('.') : ''),
                        text: btn.innerText?.trim() || btn.value || '',
                        type: btn.type || 'button',
                        form: btn.form ? (btn.form.id ? '#' + btn.form.id : 'form') : null
                    });
                });
                return buttons;
            }
        """)

    async def execute_action(self, action: Action, screenshot: bool = False) -> ActionResult:
        """Exécute une action et retourne le résultat"""
        if not self.page:
            raise RuntimeError("Navigateur non démarré")

        start = asyncio.get_event_loop().time()
        screenshot_path = None

        try:
            refusal = await self._refusal(action)
            if refusal:
                return ActionResult(action=action, success=False, error=f"Refusé, {refusal}", duration_ms=0)

            if action.type.value == "navigate":
                await self.page.goto(action.url, wait_until="networkidle", timeout=30000)

            elif action.type.value == "click":
                await self.page.click(action.selector, timeout=5000)

            elif action.type.value == "fill":
                await self.page.fill(action.selector, action.value or "", timeout=5000)

            elif action.type.value == "select":
                await self.page.select_option(action.selector, action.value or "", timeout=5000)

            elif action.type.value == "hover":
                await self.page.hover(action.selector, timeout=5000)

            elif action.type.value == "scroll":
                await self.page.evaluate("window.scrollBy(0, 500)")

            elif action.type.value == "wait":
                await self.page.wait_for_timeout(int(action.value or "1000"))

            elif action.type.value == "refresh":
                await self.page.reload(wait_until="networkidle")

            elif action.type.value == "go_back":
                await self.page.go_back(wait_until="networkidle")

            elif action.type.value == "go_forward":
                await self.page.go_forward(wait_until="networkidle")

            else:
                raise ValueError(f"Action inconnue: {action.type}")

            # Attendre un peu pour que la page se stabilise
            await self.page.wait_for_load_state("networkidle", timeout=10000)

            # Une redirection du serveur peut quand même sortir du site
            if not self.is_allowed(self.page.url):
                foreign = self.page.url
                await self.page.goto(self._last_url, wait_until="networkidle", timeout=30000)
                raise RuntimeError(f"Sortie du site annulée : {foreign}")
            self._last_url = self.page.url

            duration = int((asyncio.get_event_loop().time() - start) * 1000)
            new_state = await self.get_page_state(screenshot=screenshot)
            screenshot_path = new_state.screenshot_path

            return ActionResult(
                action=action,
                success=True,
                new_state=new_state,
                screenshot_path=screenshot_path,
                duration_ms=duration,
            )

        except Exception as e:
            duration = int((asyncio.get_event_loop().time() - start) * 1000)
            # Capture d'écran sur erreur
            if self._crash_dir:
                screenshot_path = str(self._crash_dir / f"error_{int(asyncio.get_event_loop().time()*1000)}.png")
                try:
                    await self.page.screenshot(path=screenshot_path, full_page=True)
                except:
                    screenshot_path = None

            return ActionResult(
                action=action,
                success=False,
                error=str(e),
                screenshot_path=screenshot_path,
                duration_ms=duration,
            )

    async def check_for_crashes(self, action: Action) -> list:
        """Vérifie s'il y a eu des crashes (erreurs 500, exceptions JS, etc.)"""
        if not self.page:
            return []

        crashes = []

        # Erreurs JS capturées
        js_errors = await self.page.evaluate("window.__agent_ennui_errors || []")
        for err in js_errors:
            crashes.append({
                "type": err.get("type", "javascript_error"),
                "message": err.get("message", "Unknown JS error"),
                "stack_trace": err.get("stack"),
            })

        # Erreurs réseau
        network_errors = await self.page.evaluate("window.__agent_ennui_network_errors || []")
        for err in network_errors:
            crashes.append({
                "type": err.get("type", "network_error"),
                "message": f"Network error: {err.get('status') or err.get('message')}",
                "url": err.get("url"),
            })

        # Vérifier erreur 500 visible dans la page (Laravel, Symfony, etc.)
        page_content = await self.page.content()
        if any(pattern in page_content for pattern in [
            "500 Server Error", "500 Internal Server Error",
            "Whoops! There was an error", "Exception:", "Fatal error:",
            "Call to a member function", "Trying to get property",
            "Undefined variable", "Undefined array key"
        ]):
            crashes.append({
                "type": "error_500",
                "message": "Erreur serveur détectée dans le contenu de la page",
                "url": self.page.url,
            })

        # Vérifier messages de validation
        validation_selectors = [
            ".invalid-feedback", ".error-message", ".alert-danger",
            "[aria-invalid='true']", ".form-control.is-invalid",
            ".validation-error", ".field-error"
        ]
        for sel in validation_selectors:
            count = await self.page.locator(sel).count()
            if count > 0:
                text = await self.page.locator(sel).first.inner_text()
                crashes.append({
                    "type": "validation",
                    "message": f"Erreur de validation: {text[:200]}",
                    "url": self.page.url,
                })
                break

        return crashes

    async def close(self):
        """Ferme le navigateur"""
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        console.print("[dim]🌐 Navigateur fermé[/]")