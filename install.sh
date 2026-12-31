#!/bin/sh
# Installe agent-ennui (ou le met à jour). Relançable sans risque.
set -eu
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
    echo "→ Installation de uv (gère Python et les dépendances)"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$PATH"
    export PATH
fi

echo "→ Installation de agent-ennui"
uv tool install --quiet --force --reinstall .

if command -v google-chrome >/dev/null 2>&1; then
    echo "✓ Chrome trouvé, rien à télécharger"
else
    echo "→ Téléchargement de Chromium"
    "$(uv tool dir)/agent-ennui/bin/playwright" install chromium
fi

bin="$(uv tool dir --bin)"
"$bin/agent-ennui" --version

agent=""
for a in claude codex gemini; do
    if command -v "$a" >/dev/null 2>&1; then agent="$agent $a"; fi
done
if [ -n "$agent" ]; then
    echo "✓ Agents IA trouvés :$agent"
else
    echo "! Aucun agent IA trouvé (claude, codex ou gemini)"
fi

case ":$PATH:" in
    *":$bin:"*) ;;
    *) uv tool update-shell; echo "! Ouvre un nouveau terminal pour avoir la commande" ;;
esac
echo "✓ Prêt. Essaie : agent-ennui http://localhost:8000"
