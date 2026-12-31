# Agent qui s'ennuie 🤖

Un agent IA qui explore n'importe quelle application web comme un utilisateur qui s'ennuie : il clique partout, remplit des formulaires, teste les limites, et rapporte les crashes.

## Concept

> "Un agent qui navigue au hasard, remplit des formulaires avec des données absurdes, clique sur 'Supprimer' sans lire, et découvre les bugs que tes tests unitaires ratent."

Contrairement aux tests automatisés classiques, cet agent :
- **Pense** via un LLM (Claude Code, Codex, Gemini, etc.)
- **Voit** le navigateur en direct (Chrome visible via CDP)
- **Improvise** des scénarios inattendus
- **Rapporte** avec captures d'écran et logs

> ⚠️ Cet outil envoie des données invalides et clique sur des boutons de suppression. Utilise-le seulement sur une application qui t'appartient ou que tu as le droit de tester, avec une base de test. Le contenu des pages (titres, liens, boutons, champs) est envoyé à l'agent IA choisi.

## Installation

```bash
git clone https://github.com/Andoromain/agent-ennui.git
./agent-ennui/install.sh
```

Le script installe `uv` s'il manque, puis la commande `agent-ennui`. Il utilise ton Chrome s'il est là, sinon il télécharge Chromium.

Mettre à jour : `git pull` puis `./install.sh`. Désinstaller : `uv tool uninstall agent-ennui`.

## Utilisation

```bash
# Lance l'agent sur ton application locale (Chrome visible)
agent-ennui http://monapp.test

# Avec un agent spécifique
agent-ennui http://localhost:8000 --agent codex

# Mode headless (CI/CD)
agent-ennui https://staging.monapp.com --headless --duration 5

# Configuration complète
agent-ennui http://monapp.test --config config.yaml
```

## Exemple de session

```
┌─────────────────────────────────────────────────────────────────┐
│                    🤖 AGENT QUI S'ENNUIE                        │
├─────────────────────────────────────────────────────────────────┤
│  URL: http://monapp.test                                        │
│  Agent: Claude Code (visible-browser)                           │
│  Durée: 10 min                                                  │
├─────────────────────────────────────────────────────────────────┤
│  [00:12] 🌐 Navigation: /login                                  │
│  [00:15] 📝 Formulaire détecté: email, password                │
│  [00:16] 🤔 Agent décide: "Testons une injection SQL..."        │
│  [00:18] ⌨️  Remplissage: email="' OR 1=1--", password="x"     │
│  [00:19] 🖱️  Clic: Connexion                                    │
│  [00:20] ⚠️  ERREUR 500 détectée! Capture: crash_001.png       │
│  [00:22] 🔄 Recharge page, nouvelle action...                   │
│  [00:35] 📋 Formulaire "Créer facture" - remplit avec faker    │
│  [00:40] ✅ Succès - facture créée (montant: -999999€)         │
│  [01:02] 🗑️  Clic "Supprimer" sans confirmation                │
│  [01:03] ⚠️  EXCEPTION: "Trying to get property..."            │
│  [01:04] 📸 Capture: crash_002.png                              │
├─────────────────────────────────────────────────────────────────┤
│  RAPPORT FINAL                                                  │
│  ┌──────────────┬──────┬────────────────────────────────────┐  │
│  │ Type         │ Nb   │ Détail                             │  │
│  ├──────────────┼──────┼────────────────────────────────────┤  │
│  │ Erreurs 500  │ 3    │ /login, /factures/12, /api/users  │  │
│  │ Exceptions   │ 2    │ Property access, Null reference    │  │
│  │ Validations  │ 5    │ Champs requis, formats invalides   │  │
│  │ Succès       │ 47   │ Actions normales                   │  │
│  └──────────────┴──────┴────────────────────────────────────┘  │
│  Captures: ./crashes/ (8 fichiers)                             │
└─────────────────────────────────────────────────────────────────┘
```

## Architecture

```
agent-ennui/
├── agent_ennui/
│   ├── __init__.py
│   ├── cli.py              # Point d'entrée Typer
│   ├── browser/
│   │   ├── __init__.py
│   │   ├── driver.py       # Wrapper Playwright + CDP visible
│   │   ├── observer.py     # Détection formulaires, liens, boutons
│   │   └── actions.py      # Clic, remplissage, navigation
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── base.py         # Interface AgentBase
│   │   ├── claude_code.py  # Via CLI claude -p
│   │   ├── codex.py        # Via CLI codex exec
│   │   ├── gemini.py       # Via CLI gemini -p
│   │   └── custom.py       # CLI personnalisé
│   ├── scenarios/
│   │   ├── __init__.py
│   │   ├── explorer.py     # Exploration aléatoire
│   │   ├── form_fuzzer.py  # Fuzzing formulaires
│   │   ├── crud_tester.py  # Test CRUD complet
│   │   └── chaos.py        # Actions destructrices
│   ├── reporter/
│   │   ├── __init__.py
│   │   ├── crash_collector.py
│   │   ├── screenshot.py
│   │   └── report.py       # Génération rapport final
│   └── models.py
├── tests/
├── config.example.yaml
├── pyproject.toml
└── README.md
```

## Configuration (config.yaml)

Copie `config.example.yaml` vers `config.yaml` et adapte-le. L'URL donnée dans la commande est prioritaire.

## Garde-fous

- **Boutons et liens protégés** (`session.ignore_selectors`) : par défaut, déconnexion, « Payer » et « Supprimer tout ». Ta propre liste remplace celle par défaut. Syntaxe : du CSS, ou `balise:contains('texte')`.
- **Un seul site** : l'agent reste sur l'hôte de l'URL testée. Pour en autoriser d'autres : `session.allowed_hosts`. Si le serveur redirige ailleurs, la page est chargée une fois, puis l'agent revient en arrière.

Ces garde-fous ne couvrent pas tout : un bouton « Supprimer » simple reste cliquable, c'est le but de l'outil.

## Scénarios intégrés

| Scénario | Description | Poids défaut |
|----------|-------------|--------------|
| `explorer` | Navigation aléatoire, clic liens, menus | 40% |
| `form_fuzzer` | Remplissage formulaires avec fuzzing (SQLi, XSS, overflow, faker) | 30% |
| `crud_tester` | Créer/Lire/Modifier/Supprimer entités détectées | 20% |
| `chaos` | Clic destructeur, double-soumission, refresh brutal | 10% |

## Agents supportés

Identique à Miroir de Code : Claude Code, Codex, Gemini, Custom.

## Prérequis

- Au moins un agent CLI installé (Claude Code recommandé)

## Développement

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

## Licence

MIT