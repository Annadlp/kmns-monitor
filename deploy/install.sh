#!/usr/bin/env bash
# Установка KMNS-Monitor v2 на Ubuntu 22.04/24.04. Запуск от root из папки репозитория:
#   bash deploy/install.sh
# Повторный запуск безопасен: обновляет код и зависимости, секреты не трогает.
set -euo pipefail

APP=/opt/kmns-monitor
ENV=/etc/kmns-monitor.env
SRC="$(cd "$(dirname "$0")/.." && pwd)"

[ "$(id -u)" = 0 ] || { echo "Запусти от root"; exit 1; }

echo "== Пакеты"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip git sqlite3 unattended-upgrades ufw >/dev/null

echo "== Пользователь kmns"
id kmns >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin kmns

echo "== Код в $APP"
mkdir -p "$APP/data"
if [ "$SRC" != "$APP" ]; then
  rsync -a --delete --exclude data --exclude .venv --exclude .git "$SRC/" "$APP/" 2>/dev/null || {
    apt-get install -y -qq rsync >/dev/null; rsync -a --delete --exclude data --exclude .venv --exclude .git "$SRC/" "$APP/"; }
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
chown -R kmns:kmns "$APP"

echo "== Настройки ($ENV)"
if [ ! -f "$ENV" ]; then
  read -rsp "Токен бота (от @BotFather, ввод не отображается): " TOKEN; echo
  read -rp  "ID канала для уведомлений (например @kmns_monitor или -100...): " CHAT
  read -rp  "Твой личный Telegram ID (для команд и обзоров): " ADMIN
  read -rp  "Telegram-канал RAIPON без @ (Enter, если пока неизвестен): " RTG
  umask 077
  cat > "$ENV" <<EOF
KMNS_BOT_TOKEN=$TOKEN
KMNS_CHAT_ID=$CHAT
KMNS_ADMIN_ID=$ADMIN
KMNS_RAIPON_TG=$RTG
KMNS_DATA_DIR=$APP/data
KMNS_TZ=Asia/Yerevan
KMNS_INTERVAL_MIN=120
# 1 = есть российский выход (WireGuard), включает карточки sozd.duma.gov.ru
KMNS_RU_DIRECT=0
EOF
  chmod 600 "$ENV"
else
  echo "   уже есть, не меняю (редактировать: nano $ENV)"
fi

echo "== systemd"
install -m 644 "$APP/deploy/kmns-monitor.service" /etc/systemd/system/kmns-monitor.service
systemctl daemon-reload
systemctl enable kmns-monitor >/dev/null

echo "== Команда kmns"
cat > /usr/local/bin/kmns <<'EOF2'
#!/usr/bin/env bash
# kmns selftest | once | digest week --print | raipon | watch 557966-8
set -a; . /etc/kmns-monitor.env; set +a
cd /opt/kmns-monitor && exec runuser -u kmns -- env KMNS_BOT_TOKEN="$KMNS_BOT_TOKEN" KMNS_CHAT_ID="$KMNS_CHAT_ID" \
  KMNS_ADMIN_ID="$KMNS_ADMIN_ID" KMNS_RAIPON_TG="$KMNS_RAIPON_TG" KMNS_DATA_DIR="$KMNS_DATA_DIR" KMNS_TZ="$KMNS_TZ" \
  KMNS_RU_DIRECT="$KMNS_RU_DIRECT" .venv/bin/python -m kmns2 "$@"
EOF2
chmod 755 /usr/local/bin/kmns

echo "== Защита сервера"
ufw allow OpenSSH >/dev/null
ufw --force enable >/dev/null
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true

echo
echo "Готово. Дальше:"
echo "  1) проверка источников:  kmns selftest"
echo "  2) запуск:               systemctl start kmns-monitor"
echo "  3) журнал:               journalctl -u kmns-monitor -f"
