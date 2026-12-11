#!/bin/zsh
# Kariyer Kapısı zamanlanmış taramasını bu Mac'e kurar (launchd, kullanıcı oturumu).
# Kaldırmak için: scripts/mac/kur.sh --kaldir
set -euo pipefail
REPO="${0:A:h:h:h}"
HEDEF="$HOME/Library/LaunchAgents/com.furkan.ilan-takip.kk.plist"

if [[ "${1:-}" == "--kaldir" ]]; then
  launchctl bootout "gui/$(id -u)" "$HEDEF" 2>/dev/null || true
  rm -f "$HEDEF"
  echo "Kaldırıldı."
  exit 0
fi

mkdir -p "$REPO/logs" "$HOME/Library/LaunchAgents"
sed "s#__REPO__#$REPO#g" "$REPO/scripts/mac/com.furkan.ilan-takip.kk.plist" > "$HEDEF"
launchctl bootout "gui/$(id -u)" "$HEDEF" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$HEDEF"
echo "Kuruldu: her gün 08:30 ve 17:30. Günlük: $REPO/logs/kk.log"
echo "Hemen denemek için: launchctl kickstart gui/$(id -u)/com.furkan.ilan-takip.kk"
