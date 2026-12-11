# server/ — робочий код Signature Gateway (VM zp-signature-gateway)

Ця папка — **єдине джерело коду** шлюзу підписів. Вона збігається з тим, що працює на сервері
(перевірено `deploy.sh --check` 2026-12-11).

| Папка | Куди встановлюється |
|---|---|
| `opt/zp-sendas/` | `/opt/zp-sendas/` — фільтр підписів працівників, маршрут Workspace, сповіщення про недоставку, синхронізація профілів, амбулаторії (clinic_gateway.py — один модуль для Lublin, Krynki та нових) |
| `opt/zp-signature-gateway/filter.py` | фільтр підписів клінік (працює у venv з aiosmtpd) |
| `opt/zp-daily-audit/` | щоденний аудит |
| `systemd/` | `/etc/systemd/system/` |
| `postfix/`, `dovecot/` | `/etc/postfix/`, `/etc/zp-sendas/dovecot.conf` |
| `tests/` | регресійні тести (без мережі, листи не надсилаються) |

**Секретів і даних тут немає і бути не повинно:** `*.json` (профілі, підписи, списки), `workspace-pilot-key`,
`submission-users`, облікові дані SES. Вони лишаються тільки на сервері.

## Як змінювати
1. Зміни робляться тут, у GitHub (коміт або pull request).
2. На сервері:
   ```
   git clone https://github.com/Zdrowa-Polska/zdrowa-polska-signatures.git /tmp/zp && cd /tmp/zp
   sudo server/deploy.sh --check   # що відрізняється
   sudo server/deploy.sh           # тести → резервна копія → встановлення → перезапуск → перевірка
   ```
   Якщо тести не проходять — нічого не встановлюється. Якщо після перезапуску сервіс не піднявся —
   скрипт сам повертає резервну копію (`/root/zp-deploy-backup-<час>`).
3. Ніколи не редагуйте файли на сервері напряму — наступний deploy їх перезапише.

## Тести
```
cd server/opt/zp-sendas && python3 -m unittest discover -s ../../tests -t ../../tests
```

## Історія
- 2026-12-11: підпис ставить тільки шлюз (Gmail-підписи порожні); прибирання підпису Gmail після цитати
  (`trailing_signature.py`); перехід зі `smtpd/asyncore` на `aiosmtpd` (`smtp_compat.py`) — готовність до Python 3.12+.

Стара папка `gateway/` (install.py для першого розгортання синхронізації профілів) лишається для історії;
актуальний код — тут.
