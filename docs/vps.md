# Подготовка сервера

Обычная команда `docker compose up` использует только `compose.yaml`.
Второй файл подключается явно. Для проверки конфигурации без VPS и без
запуска контейнеров выполните из корня проекта в актуальном Docker Compose v2 или v5:

```bash
BARCAL_DOMAIN=barcal.example.org \
BARCAL_USER_AGENT="BarCal/0.4.0a4 (admin@example.org)" \
docker compose -f compose.yaml -f compose.vps.yaml config --quiet
```

## Когда появится VPS

1. Укажите в DNS домена адрес сервера. Если добавляете AAAA, убедитесь,
   что IPv6 работает. Разрешите входящие TCP-соединения на портах 80 и 443
   для Caddy. Порт 8000 остаётся внутри Docker.
2. Убедитесь, что подсеть `172.29.81.0/28` свободна. При конфликте поменяйте
   подсеть, адрес Caddy и `FORWARDED_ALLOW_IPS` вместе. Uvicorn доверяет
   заголовкам с IP клиента только от Caddy. От этого зависит ограничение
   попыток входа. Пример рассчитан на прямое подключение к Caddy без CDN.
3. В файле `.env` рядом с `compose.yaml` задайте свой домен без схемы и пути,
   контакт для Open Food Facts и часовой пояс. Примеры ниже нужно заменить.
   Значение `BARCAL_PUBLIC_URL` формируется из домена автоматически.

```dotenv
BARCAL_DOMAIN=barcal.example.org
BARCAL_USER_AGENT="BarCal/0.4.0a4 (admin@example.org)"
BARCAL_TIMEZONE=Europe/Berlin
```

4. Если переносите существующий дневник, сначала сделайте
   [резервную копию](../README.md#резервная-копия).
   На новом сервере пустой том создаст пустой дневник.
5. Перед запуском проверьте итоговый список портов. Только у Caddy должны быть
   опубликованные порты. Регистрация открыта всем посетителям. При обновлении
   используйте те же два файла и то же имя проекта Compose.

```bash
docker compose -f compose.yaml -f compose.vps.yaml config
docker compose -f compose.yaml -f compose.vps.yaml up --build -d --wait
docker compose -f compose.yaml -f compose.vps.yaml ps
```

6. Откройте сайт по HTTPS и проверьте `/api/server`. Должны появиться
   режим `configured` и адрес вашего сайта. Проверьте вход, сканирование,
   сохранение порции и повторный вход. Если сайт недоступен, проверьте
   DNS, порты и журнал Caddy.

```bash
docker compose -f compose.yaml -f compose.vps.yaml logs --tail 50 caddy
```

## Ограничения

- Один контейнер BarCal и один процесс Uvicorn обслуживают все аккаунты.
  Ограничение запросов к Open Food Facts хранится в памяти процесса
  и сбрасывается при перезапуске. Для нескольких процессов или приложений
  с общим IP понадобится общий счётчик.
- Caddy принимает до 16 МиБ на `/api/scan` и до 32 КиБ на остальных путях.
  Приложение обрабатывает один снимок за раз. На загрузку даётся 25 секунд.
- Внутренний запрос `/healthz` проверяет чтение таблиц SQLite. Он не проверяет
  свободное место, возможность записи или доступность Open Food Facts.
  При статусе `unhealthy` проверьте журналы и состояние тома.
- База хранится в `barcal-data`, сертификаты в `caddy-data`. Храните
  защищённые копии базы отдельно от сервера. Автоматического копирования нет.

## Документация

- [FastAPI за обратным прокси](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
- [Объединение файлов Compose и сброс портов](https://docs.docker.com/reference/compose-file/merge/)
- [Заголовки прокси Caddy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
- [Ограничение тела запроса](https://caddyserver.com/docs/caddyfile/directives/request_body)
- [Лимиты Open Food Facts](https://openfoodfacts.github.io/openfoodfacts-server/api/#rate-limits)
- [Резервное копирование SQLite](https://www.sqlite.org/backup.html)
