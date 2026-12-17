#!/bin/zsh
# Kariyer Kapısı taramasını Mac'te çalıştırır ve yeni ham ilanları GitHub'a yükler.
# Kariyer Kapısı API'si yurt dışı IP'lere (GitHub Actions) kapalı olduğu için bu iş Mac'te yapılır.
# launchd tarafından günde iki kez çağrılır (bkz. com.furkan.ilan-takip.kk.plist).
set -euo pipefail

REPO="${0:A:h:h:h}"
cd "$REPO"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

echo "=== $(date '+%Y-%m-%d %H:%M:%S') Kariyer Kapısı taraması ==="

# Yalnız data/raw/kariyer_kapisi'ye yazıyoruz; başka yerel değişiklik varsa dokunma
if [[ -n "$(git status --porcelain -- data/raw/kariyer_kapisi)" ]]; then
  echo "data/raw/kariyer_kapisi içinde commit edilmemiş değişiklik var, önce onlar yükleniyor."
fi

# Mac uykudan yeni uyandıysa ağ birkaç saniye/dakika gecikebilir: 5 dakikaya kadar bekle
for deneme in {1..10}; do
  git pull --rebase --autostash -q origin main && break
  if (( deneme == 10 )); then echo "Ağ gelmedi, bu tur atlandı."; exit 1; fi
  echo "Ağ bekleniyor ($deneme/10)..."; sleep 30
done

.venv/bin/python -m scripts.scrapers.kariyer_kapisi

if [[ -z "$(git status --porcelain -- data/raw/kariyer_kapisi)" ]]; then
  echo "Yeni ilgili ilan yok."
  exit 0
fi

yeni=$(git status --porcelain --untracked-files=all -- data/raw/kariyer_kapisi | wc -l | tr -d ' ')
git add data/raw/kariyer_kapisi
git commit -q -m "chore: Kariyer Kapısı'ndan $yeni yeni ham ilan [$(date '+%Y-%m-%d %H:%M')]"
git push -q origin main
echo "$yeni ham ilan yüklendi."
