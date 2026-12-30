"""Scénarios d'exploration pour l'agent"""
import random
from abc import ABC, abstractmethod
from typing import Optional

from ..models import Action, ActionResult, ActionType, PageState
from faker import Faker

fake = Faker(["fr_FR", "en_US"])


class ScenarioBase(ABC):
    """Base pour les scénarios"""

    @abstractmethod
    def should_run(self, state: PageState, history: list[ActionResult]) -> bool:
        """Détermine si ce scénario doit s'exécuter maintenant"""
        pass

    @abstractmethod
    def suggest_action(self, state: PageState, history: list[ActionResult]) -> Optional[Action]:
        """Suggère une action (ou None pour laisser l'agent IA décider)"""
        pass


class ExplorerScenario(ScenarioBase):
    """Exploration aléatoire : clic liens, navigation menus"""

    def should_run(self, state: PageState, history: list[ActionResult]) -> bool:
        return len(state.links) > 0 or len(state.buttons) > 0

    def suggest_action(self, state: PageState, history: list[ActionResult]) -> Optional[Action]:
        # Préférer les liens non visités récemment
        recent_urls = {h.new_state.url for h in history[-10:] if h.new_state}
        unvisited_links = [l for l in state.links if l['href'] not in recent_urls]

        if unvisited_links and random.random() < 0.7:
            link = random.choice(unvisited_links)
            return Action(
                type=ActionType.NAVIGATE,
                url=link['href'],
                reasoning=f"Exploration: nouveau lien '{link['text'][:50]}'",
                scenario="explorer",
            )

        # Sinon clic bouton aléatoire non-destructeur
        safe_buttons = [b for b in state.buttons if not self._is_destructive(b)]
        if safe_buttons and random.random() < 0.3:
            btn = random.choice(safe_buttons)
            return Action(
                type=ActionType.CLICK,
                selector=btn['selector'],
                reasoning=f"Exploration: bouton '{btn['text'][:50]}'",
                scenario="explorer",
            )

        return None

    def _is_destructive(self, button: dict) -> bool:
        text = button.get('text', '').lower()
        destructive = ['delete', 'supprimer', 'remove', 'destroy', 'logout', 'déconnexion',
                       'pay', 'payer', 'buy', 'acheter', 'confirm', 'confirmer']
        return any(d in text for d in destructive)


class FormFuzzerScenario(ScenarioBase):
    """Fuzzing de formulaires : données valides, invalides, malveillantes"""

    FUZZ_PAYLOADS = {
        "sql_injection": [
            "' OR '1'='1", "'; DROP TABLE users; --", "1' UNION SELECT * FROM passwords --",
            "admin'--", "' OR 1=1#", "'; INSERT INTO users VALUES ('hack','pass'); --",
        ],
        "xss": [
            "<script>alert('XSS')</script>", "<img src=x onerror=alert(1)>",
            "javascript:alert(1)", "<svg onload=alert(1)>", "'\"><script>alert(1)</script>",
        ],
        "overflow": [
            "A" * 10000, "A" * 100000, "💣" * 1000, "测试" * 5000,
        ],
        "format_bypass": [
            "not-an-email", "999999999999999999999999999", "-1", "0", "null", "undefined",
            "true", "false", "{}", "[]", "../etc/passwd", "C:\\Windows\\System32",
        ],
        "edge_cases": [
            "", " ", "\n", "\t", "0", "-0", "0.0", "NaN", "Infinity", "-Infinity",
        ],
    }

    VALID_GENERATORS = {
        "email": lambda: fake.email(),
        "password": lambda: fake.password(length=12),
        "text": lambda: fake.word(),
        "name": lambda: fake.name(),
        "address": lambda: fake.address(),
        "phone": lambda: fake.phone_number(),
        "number": lambda: str(fake.random_int(-1000, 10000)),
        "date": lambda: fake.date_this_decade().isoformat(),
        "url": lambda: fake.url(),
        "textarea": lambda: fake.paragraph(),
        "select": lambda: fake.random_element(elements=("option1", "option2", "option3")),
    }

    def should_run(self, state: PageState, history: list[ActionResult]) -> bool:
        return len(state.forms) > 0

    def suggest_action(self, state: PageState, history: list[ActionResult]) -> Optional[Action]:
        if not state.forms:
            return None

        form = random.choice(state.forms)
        if not form['fields']:
            return None

        # Choisir stratégie: 50% valide, 30% fuzz, 20% edge cases
        r = random.random()
        if r < 0.5:
            strategy = "valid"
        elif r < 0.8:
            strategy = "fuzz"
        else:
            strategy = "edge"

        field = random.choice(form['fields'])
        value = self._generate_value(field, strategy)

        return Action(
            type=ActionType.FILL,
            selector=field['selector'],
            value=value,
            reasoning=f"Form fuzzer ({strategy}): champ '{field['name'] or field['selector']}' = '{str(value)[:50]}'",
            scenario="form_fuzzer",
        )

    def _generate_value(self, field: dict, strategy: str) -> str:
        ftype = field.get('type', 'text').lower()
        fname = (field.get('name') or '').lower()

        if strategy == "valid":
            # Générateur selon type
            for key, gen in self.VALID_GENERATORS.items():
                if key in ftype or key in fname:
                    return gen()
            return fake.word()

        elif strategy == "fuzz":
            # Choisir catégorie de fuzz selon type
            if ftype in ('email', 'text', 'search', 'url') or 'email' in fname:
                return random.choice(self.FUZZ_PAYLOADS["sql_injection"] + self.FUZZ_PAYLOADS["xss"])
            elif ftype in ('number', 'tel') or any(k in fname for k in ['id', 'count', 'amount', 'price', 'age']):
                return random.choice(self.FUZZ_PAYLOADS["overflow"] + self.FUZZ_PAYLOADS["format_bypass"])
            else:
                all_fuzz = []
                for v in self.FUZZ_PAYLOADS.values():
                    all_fuzz.extend(v)
                return random.choice(all_fuzz)

        else:  # edge cases
            return random.choice(self.FUZZ_PAYLOADS["edge_cases"])


class CrudTesterScenario(ScenarioBase):
    """Test CRUD complet sur les entités détectées"""

    def __init__(self):
        self.created_entities = []  # [(url, selector, data)]

    def should_run(self, state: PageState, history: list[ActionResult]) -> bool:
        # Chercher des patterns CRUD: tableaux avec actions, liens "créer", "éditer", "voir"
        has_create = any('creat' in l['text'].lower() or 'new' in l['text'].lower() or 'add' in l['text'].lower() or 'ajout' in l['text'].lower() for l in state.links + state.buttons)
        has_table = any('table' in b.get('selector', '') or 'row' in b.get('selector', '') for b in state.buttons)
        return has_create or has_table or len(self.created_entities) > 0

    def suggest_action(self, state: PageState, history: list[ActionResult]) -> Optional[Action]:
        # Si on a créé des entités, tester read/update/delete
        if self.created_entities and random.random() < 0.4:
            entity = random.choice(self.created_entities)
            action_type = random.choice([ActionType.NAVIGATE, ActionType.CLICK])
            if action_type == ActionType.NAVIGATE:
                return Action(type=ActionType.NAVIGATE, url=entity[0], reasoning=f"CRUD: Read entité créée", scenario="crud_tester")
            else:
                return Action(type=ActionType.CLICK, selector=entity[1], reasoning=f"CRUD: Action sur entité", scenario="crud_tester")

        # Chercher lien "créer"
        create_links = [l for l in state.links if any(k in l['text'].lower() for k in ['creat', 'new', 'add', 'ajout'])]
        create_buttons = [b for b in state.buttons if any(k in b['text'].lower() for k in ['creat', 'new', 'add', 'ajout'])]

        if create_links and random.random() < 0.6:
            link = random.choice(create_links)
            return Action(type=ActionType.NAVIGATE, url=link['href'], reasoning=f"CRUD: Créer nouvelle entité", scenario="crud_tester")

        if create_buttons and random.random() < 0.4:
            btn = random.choice(create_buttons)
            return Action(type=ActionType.CLICK, selector=btn['selector'], reasoning=f"CRUD: Ouvrir formulaire création", scenario="crud_tester")

        # Chercher liens "éditer", "voir", "détail" sur entités existantes
        entity_links = [l for l in state.links if any(k in l['text'].lower() for k in ['edit', 'édit', 'view', 'voir', 'detail', 'détail', 'show'])]
        if entity_links:
            link = random.choice(entity_links)
            return Action(type=ActionType.NAVIGATE, url=link['href'], reasoning=f"CRUD: Éditer/Voir entité", scenario="crud_tester")

        return None

    def register_created(self, url: str, selector: str, data: dict):
        self.created_entities.append((url, selector, data))
        if len(self.created_entities) > 20:
            self.created_entities.pop(0)


class ChaosScenario(ScenarioBase):
    """Actions destructrices/chaotiques : double-clic, refresh brutal, suppression"""

    CHAOS_ACTIONS = [
        ("double_click", "Double-clic rapide sur un bouton"),
        ("rapid_refresh", "Refresh brutal pendant chargement"),
        ("back_forward_spam", "Aller/retour rapide dans l'historique"),
        ("form_spam", "Soumission multiple formulaire"),
        ("delete_click", "Clic sur 'Supprimer' sans lire"),
        ("logout_click", "Déconnexion brutale"),
        ("resize_window", "Redimensionnement extrême"),
        ("console_error", "Provoquer erreur JS volontaire"),
    ]

    def should_run(self, state: PageState, history: list[ActionResult]) -> bool:
        return len(state.buttons) > 0 or len(state.links) > 0

    def suggest_action(self, state: PageState, history: list[ActionResult]) -> Optional[Action]:
        action_name, desc = random.choice(self.CHAOS_ACTIONS)

        if action_name == "double_click" and state.buttons:
            btn = random.choice(state.buttons)
            return Action(type=ActionType.CLICK, selector=btn['selector'], reasoning=f"CHAOS: {desc}", scenario="chaos")

        elif action_name == "rapid_refresh":
            return Action(type=ActionType.REFRESH, reasoning="CHAOS: Refresh brutal", scenario="chaos")

        elif action_name == "back_forward_spam":
            return Action(type=random.choice([ActionType.GO_BACK, ActionType.GO_FORWARD]), reasoning="CHAOS: Navigation historique rapide", scenario="chaos")

        elif action_name == "form_spam" and state.forms:
            form = random.choice(state.forms)
            if form['fields']:
                field = random.choice(form['fields'])
                return Action(type=ActionType.FILL, selector=field['selector'], value="spam", reasoning="CHAOS: Spam formulaire", scenario="chaos")

        elif action_name == "delete_click":
            delete_btns = [b for b in state.buttons if any(k in b['text'].lower() for k in ['delete', 'supprimer', 'remove', 'trash', 'poubelle'])]
            if delete_btns:
                btn = random.choice(delete_btns)
                return Action(type=ActionType.CLICK, selector=btn['selector'], reasoning="CHAOS: Clic suppression sans confirmation", scenario="chaos")

        elif action_name == "logout_click":
            logout_links = [l for l in state.links if any(k in l['text'].lower() for k in ['logout', 'déconnexion', 'sign out'])]
            logout_btns = [b for b in state.buttons if any(k in b['text'].lower() for k in ['logout', 'déconnexion', 'sign out'])]
            target = random.choice(logout_links + logout_btns) if (logout_links or logout_btns) else None
            if target:
                if 'href' in target:
                    return Action(type=ActionType.NAVIGATE, url=target['href'], reasoning="CHAOS: Déconnexion", scenario="chaos")
                else:
                    return Action(type=ActionType.CLICK, selector=target['selector'], reasoning="CHAOS: Déconnexion", scenario="chaos")

        elif action_name == "resize_window":
            return Action(type=ActionType.WAIT, value="100", reasoning="CHAOS: Resize fenêtre (via JS)", scenario="chaos")

        return None


def get_all_scenarios():
    return {
        "explorer": ExplorerScenario(),
        "form_fuzzer": FormFuzzerScenario(),
        "crud_tester": CrudTesterScenario(),
        "chaos": ChaosScenario(),
    }