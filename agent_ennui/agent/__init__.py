"""Agents IA pour Agent qui s'ennuie"""
import asyncio
import shutil
from abc import ABC, abstractmethod
from typing import Optional

from ..models import Action, ActionResult, AgentConfig, AgentResponse, AgentType, PageState


class AgentBase(ABC):
    """Interface de base pour les agents décideurs"""

    def __init__(self, config: AgentConfig):
        self.config = config

    @abstractmethod
    async def decide_action(self, state: PageState, history: list[ActionResult], scenario: str) -> Action:
        """Décide la prochaine action basée sur l'état de la page"""
        pass

    def _check_cli_available(self) -> bool:
        return shutil.which(self.config.command) is not None


class ClaudeCodeAgent(AgentBase):
    """Agent via Claude Code CLI"""

    SYSTEM_PROMPT = """Tu es un agent de test qui explore une application web comme un utilisateur qui s'ennuie.
Tu reçois l'état de la page (éléments, formulaires, liens, boutons) et l'historique récent.
Tu dois choisir UNE action parmi: navigate, click, fill, select, hover, scroll, wait, refresh, go_back, go_forward.

RÈGLES:
1. Réponds UNIQUEMENT en JSON: {"action": "...", "selector": "...", "value": "...", "url": "...", "reasoning": "..."}
2. Sois créatif et imprévisible - teste les limites
3. Priorité: formulaires > liens > boutons > navigation
4. Évite les actions destructrices évidentes (logout, paiement, suppression en prod) sauf si scenario=chaos
5. Pour fill: utilise des données fuzzing (SQLi, XSS, overflow, faker) ou données valides selon le contexte"""

    async def decide_action(self, state: PageState, history: list[ActionResult], scenario: str) -> Action:
        if not self._check_cli_available():
            return Action(type="wait", value="1000", reasoning="Claude Code non disponible")

        # Construire le prompt
        prompt = self._build_prompt(state, history, scenario)

        try:
            cmd = [self.config.command] + self.config.args + [prompt]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**__import__("os").environ, **self.config.env},
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.config.timeout
            )

            if proc.returncode != 0:
                return Action(type="wait", value="1000", reasoning=f"Erreur agent: {stderr.decode()}")

            content = stdout.decode().strip()
            return self._parse_action(content, scenario)

        except Exception as e:
            return Action(type="wait", value="1000", reasoning=f"Exception: {e}")

    def _build_prompt(self, state: PageState, history: list[ActionResult], scenario: str) -> str:
        recent = history[-5:] if history else []

        return f"""{self.SYSTEM_PROMPT}

SCENARIO ACTUEL: {scenario}

ÉTAT PAGE:
- URL: {state.url}
- Titre: {state.title}
- Formulaires: {len(state.forms)}
- Liens: {len(state.links)}
- Boutons: {len(state.buttons)}

FORMULAIRES:
{self._format_forms(state.forms)}

LIENS (max 10):
{self._format_links(state.links[:10])}

BOUTONS (max 10):
{self._format_buttons(state.buttons[:10])}

HISTORIQUE RÉCENT (5 dernières actions):
{self._format_history(recent)}

Choisis UNE action JSON:"""

    def _format_forms(self, forms: list[dict]) -> str:
        if not forms:
            return "  (aucun)"
        lines = []
        for f in forms[:3]:
            fields = ", ".join([f"{fd['name'] or fd['selector']} ({fd['type']})" for fd in f['fields'][:5]])
            lines.append(f"  - {f['selector']}: [{fields}]")
        return "\n".join(lines)

    def _format_links(self, links: list[dict]) -> str:
        if not links:
            return "  (aucun)"
        return "\n".join([f"  - {l['selector']} -> {l['href']} ({l['text'][:50]})" for l in links])

    def _format_buttons(self, buttons: list[dict]) -> str:
        if not buttons:
            return "  (aucun)"
        return "\n".join([f"  - {b['selector']}: {b['text'][:50]} ({b['type']})" for b in buttons])

    def _format_history(self, history: list[ActionResult]) -> str:
        if not history:
            return "  (premier tour)"
        lines = []
        for h in history:
            status = "✅" if h.success else "❌"
            lines.append(f"  {status} {h.action.type.value} {h.action.selector or h.action.url or ''} - {h.action.reasoning[:60]}")
        return "\n".join(lines)

    def _parse_action(self, content: str, scenario: str) -> Action:
        import json
        import re

        # Extraire JSON
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            return Action(type="wait", value="1000", reasoning="Pas de JSON dans la réponse", scenario=scenario)

        try:
            data = json.loads(match.group(0))
            return Action(
                type=data.get("action", "wait"),
                selector=data.get("selector"),
                value=data.get("value"),
                url=data.get("url"),
                reasoning=data.get("reasoning", "Action choisie par l'agent"),
                scenario=scenario,
            )
        except json.JSONDecodeError:
            return Action(type="wait", value="1000", reasoning="JSON invalide", scenario=scenario)


class CodexAgent(AgentBase):
    """Agent via Codex CLI"""

    async def decide_action(self, state: PageState, history: list[ActionResult], scenario: str) -> Action:
        # Similaire à ClaudeCodeAgent mais avec prompt adapté
        if not self._check_cli_available():
            return Action(type="wait", value="1000", reasoning="Codex non disponible")

        prompt = f"""Explore cette page web comme un utilisateur qui s'ennuie. Scénario: {scenario}
URL: {state.url}
Formulaires: {len(state.forms)}, Liens: {len(state.links)}, Boutons: {len(state.buttons)}
Réponds en JSON: {{"action": "click|fill|navigate|...", "selector": "...", "value": "...", "reasoning": "..."}}"""

        try:
            cmd = [self.config.command] + self.config.args + [prompt]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**__import__("os").environ, **self.config.env},
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.config.timeout
            )

            if proc.returncode != 0:
                return Action(type="wait", value="1000", reasoning=f"Erreur: {stderr.decode()}")

            import json, re
            match = re.search(r"\{.*\}", stdout.decode(), re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                return Action(
                    type=data.get("action", "wait"),
                    selector=data.get("selector"),
                    value=data.get("value"),
                    url=data.get("url"),
                    reasoning=data.get("reasoning", ""),
                    scenario=scenario,
                )
        except Exception as e:
            pass

        return Action(type="wait", value="1000", reasoning=f"Erreur: {e}", scenario=scenario)


class GeminiAgent(AgentBase):
    """Agent via Gemini CLI"""

    async def decide_action(self, state: PageState, history: list[ActionResult], scenario: str) -> Action:
        if not self._check_cli_available():
            return Action(type="wait", value="1000", reasoning="Gemini non disponible")

        prompt = f"""Tu testes une app web. Scénario: {scenario}. URL: {state.url}.
Formulaires: {len(state.forms)}, Liens: {len(state.links)}, Boutons: {len(state.buttons)}.
Choisis une action JSON: {{"action": "...", "selector": "...", "value": "...", "reasoning": "..."}}"""

        try:
            cmd = [self.config.command] + self.config.args + [prompt]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**__import__("os").environ, **self.config.env},
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.config.timeout
            )

            if proc.returncode != 0:
                return Action(type="wait", value="1000", reasoning=f"Erreur: {stderr.decode()}")

            import json, re
            match = re.search(r"\{.*\}", stdout.decode(), re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                return Action(
                    type=data.get("action", "wait"),
                    selector=data.get("selector"),
                    value=data.get("value"),
                    url=data.get("url"),
                    reasoning=data.get("reasoning", ""),
                    scenario=scenario,
                )
        except Exception as e:
            pass

        return Action(type="wait", value="1000", reasoning=f"Erreur: {e}", scenario=scenario)


class CustomAgent(AgentBase):
    """Agent personnalisé via CLI stdin/stdout"""

    async def decide_action(self, state: PageState, history: list[ActionResult], scenario: str) -> Action:
        if not self._check_cli_available():
            return Action(type="wait", value="1000", reasoning="Commande custom non trouvée")

        # Envoyer l'état via stdin
        import json
        input_data = json.dumps({
            "state": state.model_dump(mode="json"),
            "history": [h.action.model_dump(mode="json") for h in history[-5:]],
            "scenario": scenario,
        })

        try:
            cmd = [self.config.command] + self.config.args
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**__import__("os").environ, **self.config.env},
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=input_data.encode()), timeout=self.config.timeout
            )

            if proc.returncode != 0:
                return Action(type="wait", value="1000", reasoning=f"Erreur: {stderr.decode()}")

            data = json.loads(stdout.decode().strip())
            return Action(
                type=data.get("action", "wait"),
                selector=data.get("selector"),
                value=data.get("value"),
                url=data.get("url"),
                reasoning=data.get("reasoning", ""),
                scenario=scenario,
            )
        except Exception as e:
            return Action(type="wait", value="1000", reasoning=f"Erreur: {e}", scenario=scenario)


def create_agent(config: AgentConfig):
    """Factory pour créer l'agent"""
    agents = {
        AgentType.CLAUDE_CODE: ClaudeCodeAgent,
        AgentType.CODEX: CodexAgent,
        AgentType.GEMINI: GeminiAgent,
        AgentType.CUSTOM: CustomAgent,
    }
    agent_class = agents.get(config.type)
    if not agent_class:
        raise ValueError(f"Agent non supporté: {config.type}")
    return agent_class(config)


def get_default_agents():
    return {
        AgentType.CLAUDE_CODE: AgentConfig(
            type=AgentType.CLAUDE_CODE,
            command="claude",
            args=["-p"],
        ),
        AgentType.CODEX: AgentConfig(
            type=AgentType.CODEX,
            command="codex",
            args=["exec"],
        ),
        AgentType.GEMINI: AgentConfig(
            type=AgentType.GEMINI,
            command="gemini",
            args=["-p"],
        ),
    }