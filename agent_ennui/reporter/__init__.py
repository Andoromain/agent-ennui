"""Rapport et collecte de crashes"""
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.box import ROUNDED

from ..models import CrashInfo, SessionReport, ActionResult

console = Console()


class CrashCollector:
    """Collecte et déduplique les crashes"""

    def __init__(self, crash_dir: Path):
        self.crash_dir = crash_dir
        self.crash_dir.mkdir(parents=True, exist_ok=True)
        self.seen_crashes: set[str] = set()

    def process_crashes(self, crashes: list[dict], action: ActionResult, report: SessionReport):
        """Traite les crashes détectés et les ajoute au rapport"""
        for crash_data in crashes:
            crash = self._create_crash(crash_data, action)
            if crash:
                # Déduplication simple
                key = f"{crash.type}:{crash.url}:{crash.message[:100]}"
                if key not in self.seen_crashes:
                    self.seen_crashes.add(key)
                    report.add_crash(crash)
                    self._save_crash_artifact(crash, action)

    def _create_crash(self, data: dict, action: ActionResult) -> Optional[CrashInfo]:
        """Crée un CrashInfo depuis les données brutes"""
        try:
            return CrashInfo(
                type=data.get("type", "error_500"),
                url=data.get("url", action.new_state.url if action.new_state else "unknown"),
                message=data.get("message", "Unknown crash"),
                stack_trace=data.get("stack_trace"),
                screenshot_path=action.screenshot_path,
                action_that_caused=action.action,
            )
        except Exception:
            return None

    def _save_crash_artifact(self, crash: CrashInfo, action: ActionResult):
        """Sauvegarde les artefacts du crash"""
        timestamp = crash.timestamp.strftime("%Y%m%d_%H%M%S")
        base = self.crash_dir / f"crash_{timestamp}_{crash.type}"

        # Métadonnées JSON
        meta = {
            "timestamp": crash.timestamp.isoformat(),
            "type": crash.type,
            "url": crash.url,
            "message": crash.message,
            "stack_trace": crash.stack_trace,
            "action": action.action.model_dump() if action.action else None,
            "screenshot": crash.screenshot_path,
        }
        (base.with_suffix(".json")).write_text(json.dumps(meta, indent=2, ensure_ascii=False))

        # Si on a un stack trace, le sauver séparément
        if crash.stack_trace:
            (base.with_suffix(".stack")).write_text(crash.stack_trace)


class Reporter:
    """Génère les rapports finaux"""

    def __init__(self, report: SessionReport):
        self.report = report

    def print_summary(self):
        """Affiche le résumé dans le terminal"""
        console.print()
        console.print(Panel(
            Text("🤖 AGENT QUI S'ENNUIE - RAPPORT FINAL", justify="center", style="bold"),
            box=ROUNDED,
            border_style="bright_magenta",
        ))

        # Infos session
        info_table = Table(box=ROUNDED, show_header=False, border_style="dim")
        info_table.add_column("Clé", style="cyan")
        info_table.add_column("Valeur", style="white")
        info_table.add_row("URL de base", self.report.config.url)
        info_table.add_row("Agent", f"{self.report.config.agent.type.value} ({self.report.config.agent.command})")
        info_table.add_row("Durée", f"{self.report.duration_seconds:.0f}s ({self.report.duration_seconds/60:.1f}min)")
        info_table.add_row("Actions totales", str(self.report.total_actions))
        info_table.add_row("Réussies", f"[green]{self.report.successful_actions}[/]")
        info_table.add_row("Échouées", f"[red]{self.report.failed_actions}[/]")
        info_table.add_row("Pages visitées", str(len(self.report.pages_visited)))
        console.print(info_table)
        console.print()

        # Tableau crashes
        if self.report.crashes:
            crash_table = Table(title="💥 CRASHES DÉTECTÉS", box=ROUNDED, border_style="red")
            crash_table.add_column("Type", style="bold red")
            crash_table.add_column("Nb", justify="right", style="yellow")
            crash_table.add_column("Exemples", style="dim")

            # Grouper par type
            by_type = {}
            for c in self.report.crashes:
                by_type.setdefault(c.type, []).append(c)

            for ctype, crashes in by_type.items():
                examples = "; ".join([c.message[:60] for c in crashes[:3]])
                if len(crashes) > 3:
                    examples += f" ... (+{len(crashes)-3} autres)"
                crash_table.add_row(ctype, str(len(crashes)), examples)

            console.print(crash_table)
            console.print()

            # Détail par crash
            for i, crash in enumerate(self.report.crashes, 1):
                self._print_crash_detail(i, crash)
        else:
            console.print("[green]✅ Aucun crash détecté ![/]")
            console.print()

        # Fichiers générés
        if self.report.config.session.crash_dir:
            crash_dir = Path(self.report.config.session.crash_dir)
            if crash_dir.exists():
                files = list(crash_dir.glob("*"))
                console.print(f"[dim]📁 Artefacts sauvegardés dans: {crash_dir} ({len(files)} fichiers)[/]")

    def _print_crash_detail(self, index: int, crash: CrashInfo):
        """Affiche le détail d'un crash"""
        severity_colors = {
            "low": "blue",
            "medium": "yellow",
            "high": "orange3",
            "critical": "red",
        }
        color = severity_colors.get(crash.severity, "white")

        panel = Panel(
            Text.assemble(
                ("URL: ", "cyan"), (crash.url, "white"), "\n",
                ("Message: ", "cyan"), (crash.message, "white"), "\n",
                ("Action: ", "cyan"), (f"{crash.action_that_caused.type.value} {crash.action_that_caused.selector or crash.action_that_caused.url or ''}", "white"), "\n",
                ("Screenshot: ", "cyan"), (crash.screenshot_path or "aucun", "dim"),
            ),
            title=f"[bold {color}]Crash #{index} - {crash.type.upper()} [{crash.severity.upper()}][/]",
            border_style=color,
            box=ROUNDED,
        )
        console.print(panel)

    def save_json(self, path: Path):
        """Sauvegarde le rapport complet en JSON"""
        data = self.report.model_dump()
        # Convertir sets en listes
        data["pages_visited"] = list(self.report.pages_visited)
        data["unique_selectors_tested"] = list(self.report.unique_selectors_tested)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        console.print(f"[green]📄 Rapport JSON: {path}[/]")

    def save_markdown(self, path: Path):
        """Sauvegarde le rapport en Markdown"""
        lines = [
            "# 🤖 Agent qui s'ennuie - Rapport",
            "",
            f"**URL:** {self.report.config.url}",
            f"**Agent:** {self.report.config.agent.type.value}",
            f"**Durée:** {self.report.duration_seconds:.0f}s",
            f"**Actions:** {self.report.total_actions} ({self.report.successful_actions} ✅ / {self.report.failed_actions} ❌)",
            f"**Pages visitées:** {len(self.report.pages_visited)}",
            "",
            "## 💥 Crashes détectés",
            "",
        ]

        if self.report.crashes:
            lines.append("| Type | Sévérité | URL | Message |")
            lines.append("|------|----------|-----|---------|")
            for c in self.report.crashes:
                lines.append(f"| {c.type} | {c.severity} | {c.url} | {c.message[:100]} |")
        else:
            lines.append("*Aucun crash détecté*")

        lines.extend([
            "",
            "## 📊 Statistiques",
            "",
            f"- Erreurs 500: {self.report.errors_500}",
            f"- Exceptions: {self.report.exceptions}",
            f"- Validations: {self.report.validations}",
            f"- Erreurs JS: {self.report.javascript_errors}",
            "",
            "---",
            "*Généré par Agent qui s'ennuie*",
        ])

        path.write_text("\n".join(lines), encoding="utf-8")
        console.print(f"[green]📄 Rapport Markdown: {path}[/]")