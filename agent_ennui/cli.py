"""Point d'entrée CLI principal pour Agent qui s'ennuie"""
import asyncio
import signal
from pathlib import Path
from typing import Optional

import typer
import yaml
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from . import __version__
from .agent import AgentType, create_agent, get_default_agents
from .browser import BrowserDriver
from .browser.protection import host_of
from .models import ActionType, AppConfig, AgentConfig, BrowserConfig, ScenarioConfig, SessionConfig, SessionReport
from .reporter import CrashCollector, Reporter
from .scenarios import get_all_scenarios

app = typer.Typer(
    name="agent-ennui",
    help="🤖 Agent IA qui explore ton app web comme un utilisateur qui s'ennuie",
    add_completion=False,
    rich_markup_mode="rich",
)

console = Console()

# Gestion arrêt propre
_should_stop = False


def signal_handler(signum, frame):
    global _should_stop
    console.print("\n[yellow]⚠️ Arrêt demandé...[/]")
    _should_stop = True


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


def version_callback(value: bool):
    if value:
        console.print(f"agent-ennui v{__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", "-v", callback=version_callback, is_eager=True, help="Afficher la version"
    ),
):
    """🤖 Agent qui s'ennuie - Chaos monkey cognitif pour apps web"""
    pass


@app.command()
def run(
    url: str = typer.Argument(..., help="URL de l'application à tester"),
    agent: str = typer.Option(
        "claude-code",
        "--agent",
        "-a",
        help="Agent: claude-code, codex, gemini, custom",
        case_sensitive=False,
    ),
    agent_cmd: Optional[str] = typer.Option(None, "--agent-cmd", help="Commande custom"),
    agent_args: Optional[str] = typer.Option(None, "--agent-args", help="Args agent custom"),
    headless: bool = typer.Option(False, "--headless", help="Mode headless (CI)"),
    duration: int = typer.Option(10, "--duration", "-d", help="Durée en minutes"),
    max_actions: int = typer.Option(200, "--max-actions", help="Max actions total"),
    crash_dir: str = typer.Option("./crashes", "--crash-dir", help="Dossier crashes"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="Fichier config YAML"),
    list_agents: bool = typer.Option(False, "--list-agents", help="Lister agents dispo"),
):
    """Lance l'agent sur l'URL donnée"""
    if list_agents:
        _list_agents()
        raise typer.Exit()

    # Charger config
    if config_file:
        config = _load_config(config_file)
        config.url = url  # URL en argument prioritaire
    else:
        config = _build_config_from_args(
            url, agent, agent_cmd, agent_args, headless, duration, max_actions, crash_dir
        )

    if not config:
        raise typer.Exit(1)

    # Lancer la session
    asyncio.run(_run_session(config))


def _list_agents():
    console.print("\n[bold]Agents supportés:[/]\n")
    agents = get_default_agents()
    for atype, cfg in agents.items():
        available = "✅" if __import__("shutil").which(cfg.command) else "❌"
        console.print(f"  {available} [cyan]{atype.value}[/] -> {cfg.command} {' '.join(cfg.args)}")
    console.print("\n[dim]Utilisez --agent custom --agent-cmd 'cmd' pour un agent personnalisé[/]\n")


def _load_config(path: str) -> AppConfig:
    """Charge la config depuis YAML"""
    try:
        with open(path) as f:
            data = yaml.safe_load(f)
        return AppConfig(**data)
    except Exception as e:
        console.print(f"[red]❌ Erreur config: {e}[/]")
        raise typer.Exit(1)


def _build_config_from_args(
    url: str, agent_name: str, custom_cmd: Optional[str], custom_args: Optional[str],
    headless: bool, duration: int, max_actions: int, crash_dir: str
) -> Optional[AppConfig]:
    """Construit la config depuis les args CLI"""
    agents = get_default_agents()

    # Agent
    agent_config = None
    for atype, cfg in agents.items():
        if atype.value == agent_name.lower():
            agent_config = cfg
            break

    if not agent_config and (agent_name.lower() == "custom" or custom_cmd):
        if not custom_cmd:
            console.print("[red]❌ --agent-cmd requis pour agent custom[/]")
            return None
        parts = custom_cmd.split()
        args = parts[1:] if len(parts) > 1 else []
        if custom_args:
            args.extend(custom_args.split())
        agent_config = AgentConfig(
            type=AgentType.CUSTOM,
            command=parts[0],
            args=args,
        )

    if not agent_config:
        console.print(f"[red]❌ Agent inconnu: {agent_name}[/]")
        console.print("Disponibles: " + ", ".join(a.value for a in agents.keys()))
        return None

    # Scénarios par défaut
    scenarios = [
        ScenarioConfig(type="explorer", weight=0.4),
        ScenarioConfig(type="form_fuzzer", weight=0.3),
        ScenarioConfig(type="crud_tester", weight=0.2),
        ScenarioConfig(type="chaos", weight=0.1),
    ]

    return AppConfig(
        url=url,
        agent=agent_config,
        browser=BrowserConfig(headless=headless),
        session=SessionConfig(
            duration_minutes=duration,
            max_actions=max_actions,
            crash_dir=crash_dir,
        ),
        scenarios=scenarios,
    )


async def _run_session(config: AppConfig):
    """Exécute la session complète"""
    global _should_stop
    _should_stop = False

    console.print(Panel(
        Text.assemble(
            ("🤖 Agent qui s'ennuie\n", "bold magenta"),
            (f"URL: {config.url}\n", "cyan"),
            (f"Agent: {config.agent.type.value}\n", "cyan"),
            (f"Durée: {config.session.duration_minutes}min\n", "cyan"),
            (f"Mode: {'headless' if config.browser.headless else 'visible'}", "cyan"),
        ),
        title="[bold]SESSION DÉMARRÉE[/]",
        border_style="magenta",
    ))

    # Initialisation
    crash_dir = Path(config.session.crash_dir)
    crash_dir.mkdir(parents=True, exist_ok=True)

    report = SessionReport(start_time=__import__("datetime").datetime.now(), config=config)
    crash_collector = CrashCollector(crash_dir)
    scenarios = get_all_scenarios()

    # Filtrer scénarios activés
    active_scenarios = []
    for sc in config.scenarios:
        if sc.type in scenarios:
            active_scenarios.append((scenarios[sc.type], sc.weight))

    if not active_scenarios:
        console.print("[red]❌ Aucun scénario valide[/]")
        return

    # Créer agent
    agent = create_agent(config.agent)

    # Navigateur
    browser = BrowserDriver(
        config.browser,
        ignore_selectors=config.session.ignore_selectors,
        allowed_hosts=[host_of(config.url) or "", *config.session.allowed_hosts],
    )

    try:
        await browser.start(crash_dir)

        # Navigation initiale
        console.print(f"[cyan]🌐 Navigation vers {config.url}...[/]")
        state = await browser.navigate(config.url)
        report.pages_visited.add(state.url)

        # Boucle principale
        start_time = asyncio.get_event_loop().time()
        max_duration = config.session.duration_minutes * 60
        action_count = 0

        # Live display pour stats en temps réel
        stats_table = _create_stats_table(report, action_count, 0)

        with Live(stats_table, refresh_per_second=2, console=console) as live:
            while not _should_stop:
                # Vérifier timeout
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed > max_duration:
                    console.print("[yellow]⏱️ Durée maximale atteinte[/]")
                    break

                if action_count >= config.session.max_actions:
                    console.print("[yellow]🔢 Max actions atteint[/]")
                    break

                # Choisir scénario selon poids
                scenario_obj, _ = _weighted_choice(active_scenarios)

                # Demander action au scénario ou à l'agent
                suggested = scenario_obj.suggest_action(state, [])

                if suggested:
                    action = suggested
                else:
                    # Demander à l'agent IA
                    action = await agent.decide_action(state, [], scenario_obj.__class__.__name__.lower())

                # Exécuter action
                result = await browser.execute_action(action, screenshot=True)

                # Mettre à jour rapport
                action_count += 1
                report.total_actions += 1
                if result.success:
                    report.successful_actions += 1
                else:
                    report.failed_actions += 1

                # Tracker pages et sélecteurs
                if result.new_state:
                    report.pages_visited.add(result.new_state.url)
                    state = result.new_state
                if action.selector:
                    report.unique_selectors_tested.add(action.selector)

                # Vérifier crashes
                crashes = await browser.check_for_crashes(action)
                if crashes:
                    crash_collector.process_crashes(crashes, result, report)

                # Mettre à jour affichage live
                stats_table = _create_stats_table(report, action_count, elapsed)
                live.update(stats_table)

                # Pause courte entre actions
                await asyncio.sleep(0.5)

    except Exception as e:
        console.print(f"[red]❌ Erreur session: {e}[/]")
        import traceback
        console.print(traceback.format_exc())
    finally:
        await browser.close()
        report.finalize()

        # Rapport final
        reporter = Reporter(report)
        reporter.print_summary()

        # Sauvegardes
        reporter.save_json(crash_dir / "report.json")
        reporter.save_markdown(crash_dir / "report.md")

        console.print(f"\n[green]✅ Session terminée - Rapports dans {crash_dir}/[/]")


def _weighted_choice(choices):
    """Choix pondéré"""
    import random
    total = sum(w for _, w in choices)
    r = random.uniform(0, total)
    upto = 0
    for choice, weight in choices:
        upto += weight
        if upto >= r:
            return choice, weight
    return choices[-1]


def _create_stats_table(report: SessionReport, action_count: int, elapsed: float):
    """Crée le tableau de stats live"""
    table = Table(box=None, show_header=False, padding=(0, 1))
    table.add_column("Métrique", style="cyan")
    table.add_column("Valeur", style="white")

    table.add_row("⏱️ Temps", f"{elapsed:.0f}s / {report.config.session.duration_minutes * 60}s")
    table.add_row("🔢 Actions", f"{action_count} / {report.config.session.max_actions}")
    table.add_row("✅ Succès", str(report.successful_actions))
    table.add_row("❌ Échecs", str(report.failed_actions))
    table.add_row("💥 Crashes", str(len(report.crashes)))
    table.add_row("📄 Pages", str(len(report.pages_visited)))

    return Panel(table, title="[bold]STATS EN DIRECT[/]", border_style="magenta")


def entree():
    """Point d'entrée : la sous-commande `run` est facultative"""
    import sys

    args = sys.argv[1:]
    if not args:
        args = ["--help"]
        sys.argv.append("--help")
    if not args or args[0] not in ("run", "--version", "-v"):
        sys.argv.insert(1, "run")
    app()


if __name__ == "__main__":
    entree()
