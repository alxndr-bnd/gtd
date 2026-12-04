"""GTD for free — веб-UI + Telegram-бот (захват задач и напоминания)."""
import asyncio
import gzip
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import re
import secrets
import smtplib
import sys
import time
from email.message import EmailMessage
from contextlib import asynccontextmanager
from datetime import date, datetime, time as dtime, timedelta
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

import pages

log = logging.getLogger("gtd")
# Одноразовые токены и nonce в адресе (/auth?t=…) — в журнал запросов uvicorn только без значений (SERBITO-360, GTD-10)
SECRET_PARAMS_RE = re.compile(r"([?&](?:t|nonce|token|code|credential)=)[^&#\s\"']+")


class ScrubQuery(logging.Filter):
    """Фильтр журнала запросов: значения секретных параметров URL → [Filtered]. Строка uvicorn.access —
    '%s - "%s %s HTTP/%s" %d', путь с query string — среди args."""
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(SECRET_PARAMS_RE.sub(r"\1[Filtered]", a) if isinstance(a, str) else a
                                for a in record.args)
        elif isinstance(record.msg, str):
            record.msg = SECRET_PARAMS_RE.sub(r"\1[Filtered]", record.msg)
        return True


# Cloud Logging понимает JSON-строку в stdout: severity — уровень записи, message — текст (SERBITO-336).
# Без этого всё, что пишет приложение, приходит без уровня, и ни фильтр по ошибкам, ни алерт не работают
SEVERITY = {"DEBUG": "DEBUG", "INFO": "INFO", "WARNING": "WARNING", "ERROR": "ERROR", "CRITICAL": "CRITICAL"}


class CloudJson(logging.Formatter):
    def format(self, record):
        msg = record.getMessage()
        if record.exc_info:  # трейсбек — в том же message: так ошибку подхватывает Error Reporting
            msg += "\n" + self.formatException(record.exc_info)
        return json.dumps({"severity": SEVERITY.get(record.levelname, "DEFAULT"), "message": msg,
                           "logger": record.name}, ensure_ascii=False)


def setup_logging() -> bool:
    """JSON с severity в stdout — в Cloud Run (K_SERVICE задаёт сама платформа) или при LOG_FORMAT=json;
    локально — обычные читаемые строки. uvicorn настраивает свои логгеры до импорта приложения — перенастраиваем
    и их, чтобы журнал запросов и ошибки сервера тоже шли с уровнем. Возвращает, включён ли JSON."""
    json_logs = os.getenv("LOG_FORMAT", "json" if os.getenv("K_SERVICE") else "text") == "json"
    if json_logs:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(CloudJson())
        logging.getLogger().handlers[:] = [h]
        logging.getLogger().setLevel(logging.INFO)
        for name in ("uvicorn", "uvicorn.access"):
            lg = logging.getLogger(name)
            lg.handlers[:], lg.propagate = [h], False
    else:
        logging.basicConfig(level=logging.INFO)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, ScrubQuery) for f in access.filters):
        access.addFilter(ScrubQuery())
    # httpx на INFO пишет полный URL каждого запроса, а в URL Telegram API зашит токен бота — в логи он не должен попадать
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return json_logs


setup_logging()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BASE_URL = os.getenv("BASE_URL", "https://gtd.serbito.rs").rstrip("/")
TZ = ZoneInfo(os.getenv("TZ", "Europe/Belgrade"))
# DEV=1 — вход без пароля (/dev-login) и коды входа в логе. На публичном инстансе это вход в чужой аккаунт, поэтому
# при https-адресе или в Cloud Run он не включается, даже если переменную передали (SERBITO-360, GTD-12)
DEV = os.getenv("DEV", "") == "1" and not BASE_URL.startswith("https://") and not os.getenv("K_SERVICE")
if os.getenv("DEV", "") == "1" and not DEV:
    log.warning("DEV=1 игнорируется: инстанс публичный (https BASE_URL или Cloud Run)")
# Кто видит «Статистику» — id аккаунтов, а не почты: конфиг лежит в публичном репозитории
ADMIN_USER_IDS = {int(x) for x in os.getenv("ADMIN_USER_IDS", "").split(",") if x.strip()}
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
# Название Google-документа по ссылке в задаче (gtd #85): Google Picker со scope drive.file. Ключ API (браузерный,
# ограничен рефереррами) и номер проекта Google Cloud; нет одного из них — чип ссылки без кнопки «Показать название»
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GOOGLE_APP_ID = os.getenv("GOOGLE_APP_ID", "")
# Почта — через Brevo SMTP relay, тот же аккаунт, что у serbito
SMTP_HOST = os.getenv("SMTP_HOST", "smtp-relay.brevo.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_FROM = os.getenv("EMAIL_FROM", '"Serbito GTD" <info@serbito.rs>')
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
# Google Analytics 4: поток данных для gtd.serbito.rs. Пусто — GA не подключается
GA_ID = os.getenv("GA_MEASUREMENT_ID", "")
GA_HOST = "gtd.serbito.rs"
# Будильник напоминаний: Cloud Scheduler раз в 10 минут шлёт POST /tasks/reminders (cron_authorized).
# SERBITO-363: доказательство — OIDC ID-токен Google от сервис-аккаунта scheduler-invoker в Authorization: Bearer,
# aud — один из адресов сервиса. Старый общий секрет в X-Cron-Secret работает, пока джоба не переключена;
# SCHEDULER_STATIC_TOKEN_ENABLED=0 закрывает этот путь
CRON_SECRET = os.getenv("CRON_SECRET", "")
CRON_SECRET_ENABLED = os.getenv("SCHEDULER_STATIC_TOKEN_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
CRON_OIDC_EMAIL = os.getenv("SCHEDULER_OIDC_EMAIL", "scheduler-invoker@serbito.iam.gserviceaccount.com").strip()
CRON_OIDC_AUDIENCES = {a.strip().rstrip("/") for a in os.getenv(
    "SCHEDULER_OIDC_AUDIENCES",
    "https://gtd.serbito.rs,https://gtd-aay5lcpxha-ew.a.run.app,https://gtd-488744139718.europe-west1.run.app",
).split(",") if a.strip()}
# Прод (https): Telegram сам шлёт апдейты вебхуком — инстанс спит, пока никто не пишет.
# Локально (http): long polling, чтобы бот работал без публичного адреса.
WEBHOOK = BASE_URL.startswith("https://")


def init_sentry() -> bool:
    """Ошибки — в Sentry (проект gtd). Только если задан DSN: локально и в тестах молчит.
    log.exception из фоновых циклов бота и напоминаний тоже уходит туда (logging-интеграция)."""
    if not SENTRY_DSN:
        return False
    sentry_sdk.init(dsn=SENTRY_DSN, release=os.getenv("SENTRY_RELEASE") or None,
                    environment="production" if os.getenv("K_SERVICE") else "development",
                    traces_sample_rate=0.1,
                    # sentry-sdk 3: что собирать, задаёт data_collection (send_default_pii и include_local_variables
                    # убраны). По умолчанию SDK берёт пользователя, cookie, заголовки, query и тела — здесь всё это
                    # выключено или сужено. Данные пользователей в Sentry не уходят: ни локальные переменные кадров
                    # (там бывают названия задач), ни тела запросов; токен бота вычищается из всего, что осталось
                    data_collection=SENTRY_DATA_COLLECTION, max_request_body_size="never",
                    # Как в 2.x: log.exception и log.error — события Sentry; Sentry Logs (новое в 3.x, по умолчанию
                    # с INFO) не шлём — в логах бывают тексты задач
                    integrations=[LoggingIntegration(level=None, event_level=logging.ERROR)],
                    before_send=sentry_scrub, before_send_span=sentry_scrub_span,
                    before_breadcrumb=lambda crumb, hint: None if crumb.get("category") in ("httpx", "httplib") else sentry_scrub(crumb, hint))
    return True


BOT_TOKEN_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]{20,}")
# Значения параметров в URL: в них одноразовые токены входа (/auth?t=…), nonce и т.п. (SERBITO-346, GTD-2)
QUERY_RE = re.compile(r"([?&][^=&#\s\"'?]+=)[^&#\s\"']+")
# Какие заголовки запроса можно отдавать в Sentry. Остальные — нет: cookie с сессией, секрет вебхука Telegram
# (X-Telegram-Bot-Api-Secret-Token), секрет крона (X-Cron-Secret), адреса клиента (XFF, CF-Connecting-IP)
SENTRY_HEADERS = {"host", "user-agent", "accept", "accept-language", "content-type", "content-length",
                  "origin", "referer"}
FILTERED = "[Filtered]"
SENTRY_DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "allowlist", "terms": sorted(SENTRY_HEADERS)}},
    "http_bodies": [],
    "url_query_params": {"mode": "allowlist", "terms": []},  # имена параметров остаются, значения — [Filtered]
    "stack_frame_variables": False,
    "database_query_data": False,
}


def sentry_scrub(event, hint=None):
    """Чистит событие, транзакцию или breadcrumb перед отправкой в Sentry: токен бота → «bot<redacted>»,
    значения параметров URL и сами секреты вебхука и крона → [Filtered] во всех строках; у запроса — только
    безопасные заголовки, без cookie и query string."""
    known = [x for x in (CRON_SECRET, TOKEN and webhook_secret()) if x]

    def clean(v):
        if isinstance(v, str):
            v = QUERY_RE.sub(lambda m: m.group(1) + FILTERED, BOT_TOKEN_RE.sub("bot<redacted>", v))
            for x in known:
                v = v.replace(x, FILTERED)
            return v
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        return v
    event = clean(event)
    req = event.get("request") if isinstance(event, dict) else None
    if isinstance(req, dict):
        for k in ("cookies", "env", "data"):
            req.pop(k, None)
        if req.get("query_string"):
            req["query_string"] = _filter_query(req["query_string"])
        if isinstance(req.get("headers"), dict):
            req["headers"] = {k: v for k, v in req["headers"].items() if k.lower() in SENTRY_HEADERS}
    return event


def _filter_query(qs):
    return "&".join(p.split("=", 1)[0] + "=" + FILTERED for p in qs.split("&") if p) if isinstance(qs, str) else FILTERED


def sentry_scrub_span(span, hint=None):
    """sentry-sdk 3 шлёт трейсы спанами, а не транзакциями: та же чистка для имени и атрибутов спана, а значения
    query (url.query, http.query) — в [Filtered]. Спан SDK отбросить не даёт, только изменить."""
    span = sentry_scrub(span, hint)
    attrs = span.get("attributes")
    if isinstance(attrs, dict):
        span["attributes"] = {k: _filter_query(v) if k.lower().endswith("query") and v else v for k, v in attrs.items()}
    return span


init_sentry()
DATABASE_URL = os.getenv("DATABASE_URL", "")
COOKIE_SECURE = BASE_URL.startswith("https")

STATUSES = ("inbox", "next", "waiting", "someday", "reference", "done", "trash")
DONE_MODES = ("hide", "list", "section")  # как проект показывает выполненные задачи (SERBITO-327)

# ───────────────────────── DB ─────────────────────────
if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL не задан. Локально: своя база, postgresql://localhost/gtd "
        "(cp .env.example .env; uvicorn … --env-file .env). Docker Compose задаёт его сам; "
        "прод — docs/deploy-gcp.md"
    )

# prepare_threshold=None: без серверных prepared statements. С ними миграция схемы под работающим
# сервером (новая колонка в items → другой набор у select i.*) роняет запросы «cached plan must not
# change result type» (Sentry GTD-1, деплой добавляет колонки, пока старая ревизия ещё обслуживает)
# check: перед выдачей пул проверяет соединение и заменяет мёртвое. Cloud SQL (через сокет /cloudsql) закрывает
# простаивающие соединения, а пул отдавал такое запросу — 500 у Cloud Scheduler на /tasks/reminders (Sentry GTD-3).
# max_idle/max_lifetime: простоявшие 5 минут и прожившие 30 пул закрывает сам, не дожидаясь обрыва снаружи.
# На Cloud Run CPU выдаётся только на время запроса, и фоновые задачи пула между запросами стоят: старое
# соединение всё равно может оказаться мёртвым — его ловит check.
# _check_pooled (SERBITO-561): одно мёртвое соединение обычно значит, что мертвы все (рестарт Cloud SQL, сбой сети).
# Пул проверяет выданные по одному и между проверками ждёт 1, 2, 4, 8 с — с пятью мёртвыми запрос ждал ~15 с.
# Поэтому на первом мёртвом проверяем сразу весь пул (pool.check): мёртвые уходят, пул открывает новые,
# запрос получает новое соединение без пауз.
# connect_timeout: новое соединение не висит дольше 5 с, если сервер не отвечает
def _check_pooled(conn):
    try:
        ConnectionPool.check_connection(conn)
    except Exception:
        _pool.check()
        raise


_pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5,
                       kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 5},
                       check=_check_pooled, max_idle=300, max_lifetime=1800, open=True)

# Схема и миграции: идемпотентны, выполняются при каждом старте
SCHEMA = """
create table if not exists users(
  id bigserial primary key, tg_id bigint unique, name text, created bigint);
create table if not exists sessions(
  token text primary key, user_id bigint, created bigint);
create table if not exists login_tokens(
  token text primary key, user_id bigint, expires bigint);
create table if not exists projects(
  id bigserial primary key, user_id bigint, title text, status text default 'active', created bigint);
create table if not exists items(
  id bigserial primary key, user_id bigint, title text, notes text default '',
  status text default 'inbox', project_id bigint, context text,
  remind_at bigint, reminded integer default 0, source text default 'web',
  created bigint, completed_at bigint);
create index if not exists items_user_status on items(user_id, status);
alter table users add column if not exists email text;
alter table users add column if not exists google_sub text;
create unique index if not exists users_email on users(email);
create unique index if not exists users_google_sub on users(google_sub);
create table if not exists email_codes(
  email text primary key, code_hash text, expires bigint, attempts integer default 0, sent bigint);
create table if not exists tg_logins(
  nonce text primary key, link_user_id bigint, user_id bigint, status text default 'pending', expires bigint);
alter table tg_logins add column if not exists merge text;
create table if not exists merge_offers(
  token text primary key, keep_uid bigint, drop_uid bigint, field text, value text, expires bigint);
create table if not exists tg_email_links(
  tg_id bigint primary key, email text, expires bigint);
-- Свой номер задачи у каждого пользователя (#1, #2…) из счётчика users.item_seq: номера не
-- переиспользуются, поэтому ссылка /i/N никогда не откроет другую задачу. Бэкфилл — один раз.
alter table items add column if not exists num bigint;
alter table users add column if not exists item_seq bigint not null default 0;
update items i set num = x.n from (
  select id, coalesce((select max(num) from items m where m.user_id = t.user_id), 0)
             + row_number() over (partition by user_id order by id) n
  from items t where num is null) x
where i.id = x.id;
update users u set item_seq = coalesce((select max(num) from items i where i.user_id = u.id), 0)
where item_seq < coalesce((select max(num) from items i where i.user_id = u.id), 0);
create unique index if not exists items_user_num on items(user_id, num);
-- Настройки пользователя: сколько секунд живёт «Отменить» после действия с задачей
alter table users add column if not exists undo_seconds integer not null default 30;
-- Чек-лист первого запуска на сайте больше не показывать: закрыл крестиком или выполнил все пункты
alter table users add column if not exists checklist_hidden boolean not null default false;
-- Разовая подсказка «задачи можно переставлять» (SERBITO-390): закрыл или переставил задачу — больше не показываем,
-- ни в этом браузере, ни на других устройствах
alter table users add column if not exists dnd_tip_seen boolean not null default false;
-- Аналитика использования: только факт активности (кто/день/канал/сколько действий) — без содержимого
create table if not exists activity(
  user_id bigint not null, day date not null, channel text not null, actions integer not null default 0,
  primary key (user_id, day, channel));
-- Язык интерфейса (SERBITO-259): null — авто (сайт — по браузеру, бот — по Telegram), иначе 'ru' или 'en'
alter table users add column if not exists lang text;
-- language_code из последнего апдейта Telegram: на нём «авто»-пользователю приходят напоминания (в них апдейта нет)
alter table users add column if not exists tg_lang text;
-- Выполненные задачи в проекте (SERBITO-327): hide — скрыть, list — в общем списке, section — отдельным блоком.
-- Существующие проекты получают list — так они выглядели до этого; новые по умолчанию скрывают выполненные
alter table projects add column if not exists done_mode text not null default 'list';
alter table projects alter column done_mode set default 'hide';
-- Ручной порядок (SERBITO-328): position — место задачи в её списке (status), ppos — в её проекте; меньше — выше.
-- Дробные числа с зазором 1024: перестановка меняет одну строку (середина между соседями). Бэкфилл сохраняет
-- прежний порядок — по времени создания, старые сверху; новые задачи дальше встают в конец (max + 1024)
alter table items add column if not exists position double precision;
alter table items add column if not exists ppos double precision;
update items i set position = x.p from (
  select id, coalesce((select max(position) from items m where m.user_id = t.user_id), 0)
             + 1024 * row_number() over (partition by user_id order by created, id) p
  from items t where position is null) x
where i.id = x.id;
update items i set ppos = x.p from (
  select id, coalesce((select max(ppos) from items m where m.user_id = t.user_id), 0)
             + 1024 * row_number() over (partition by user_id order by created, id) p
  from items t where ppos is null) x
where i.id = x.id;
create index if not exists items_user_status_pos on items(user_id, status, position);
-- Ручной порядок проектов (SERBITO-391): position, как у задач, — дробное с зазором 1024, меньше — выше.
-- Бэкфилл сохраняет прежний порядок — по алфавиту; новые проекты встают в конец (max + 1024)
alter table projects add column if not exists position double precision;
update projects p set position = x.p from (
  select id, coalesce((select max(position) from projects m where m.user_id = t.user_id), 0)
             + 1024 * row_number() over (partition by user_id order by title, id) p
  from projects t where position is null) x
where p.id = x.id;
-- Лимиты входа по коду (SERBITO-346): n событий (писем, неверных кодов, проверок) по ключу за окно с момента
-- since. В базе, а не в памяти инстанса: общие для всех инстансов Cloud Run и переживают перезапуск
create table if not exists auth_limits(key text primary key, n integer not null, since bigint not null);
-- Сессии (SERBITO-360, GTD-5): в базе только sha256 от cookie — утёкший дамп не даёт войти; seen — последняя
-- активность, сессия живёт SESSION_TTL с неё (скользящий срок). Старая таблица sessions хранила сами токены:
-- переносим их хешами и очищаем её. Саму таблицу не удаляем, пока ревизия до 0.20 может ещё работать при
-- выкатке; то, что она успеет записать, переедет при следующем старте
create table if not exists user_sessions(
  token_hash text primary key, user_id bigint not null, created bigint not null, seen bigint not null);
create index if not exists user_sessions_user on user_sessions(user_id);
with moved as (delete from sessions returning token, user_id, created)
insert into user_sessions(token_hash, user_id, created, seen)
  select encode(sha256(convert_to(token, 'UTF8')), 'hex'), user_id, coalesce(created, 0),
         extract(epoch from now())::bigint from moved where user_id is not null
on conflict do nothing;
-- Вход через бота по ссылке (GTD-3): число для сверки, откуда запрос (IP, браузер — показываем в Telegram)
-- и хеш cookie браузера, начавшего вход: забрать сессию может только он. Строка живёт 10 минут
alter table tg_logins add column if not exists code integer;
alter table tg_logins add column if not exists ip text;
alter table tg_logins add column if not exists ua text;
alter table tg_logins add column if not exists browser text;
-- Личные API-токены для MCP (SERBITO-375): в базе только sha256, сам токен показываем один раз при создании.
-- last_used — когда им последний раз пользовались (видно в «Аккаунте»); отзыв — удаление строки
create table if not exists api_tokens(
  id bigserial primary key, user_id bigint not null, token_hash text not null unique, name text not null,
  created bigint not null, last_used bigint);
create index if not exists api_tokens_user on api_tokens(user_id);
-- Несколько контекстов у задачи (SERBITO-423): массив contexts вместо одной колонки context. Старый контекст
-- переезжает списком из одного и стирается — повторный старт не вернёт снятый. Колонку context не удаляем, пока
-- при выкатке может работать прежняя ревизия: что она запишет, переедет при следующем старте
alter table items add column if not exists contexts text[] not null default '{}';
update items set contexts = array[context], context = null where context is not null;
-- Архив проектов (SERBITO-602): projects.status — active или archived; archive_mode — как убрали: all (открытые
-- задачи ушли в архив вместе с проектом) или project (задачи остались в работе без проекта). Задача в архиве —
-- status archived, а список, из которого она ушла, — в archived_from: туда она вернётся при восстановлении.
-- Прежняя кнопка «Завершить» ставила проекту status done и задачи не трогала — это архив в режиме project.
-- Прежняя ревизия при выкатке может ещё поставить done — переедет при следующем старте
alter table projects add column if not exists archived_at bigint;
alter table projects add column if not exists archive_mode text;
alter table items add column if not exists archived_from text;
update projects set status='archived', archive_mode='project', archived_at=coalesce(archived_at, created)
where status='done';
-- Разбор Inbox по шагам (SERBITO-603): один заход в режим — строка, items — сколько задач разобрано за него.
-- Только счётчик, без задач и их текста — для статистики, как activity
create table if not exists process_runs(
  id bigserial primary key, user_id bigint not null, channel text not null, started bigint not null,
  items integer not null default 0);
create index if not exists process_runs_started on process_runs(started);
-- Недавние проекты и контексты (SERBITO-647): что пользователь открывал, на сервере — общее для всех устройств.
-- kind — project (key — id проекта) или context (key — имя без «@»); seen — когда открыл, мс, у одного
-- пользователя растёт строго. Хранится RECENT_KEEP последних, в боковом меню — RECENT_SHOW живых из них
create table if not exists user_recent(
  user_id bigint not null, kind text not null, key text not null, seen bigint not null,
  primary key (user_id, kind, key));
create index if not exists user_recent_seen on user_recent(user_id, seen desc);
"""

with _pool.connection() as _c:
    _c.execute(SCHEMA)


def run(sql, args=()):
    """Выполняет запрос. Для insert ... returning id возвращает id, иначе None."""
    with _pool.connection() as conn:
        cur = conn.execute(sql, args)
        if cur.description:
            r = cur.fetchone()
            return next(iter(r.values())) if r else None
        return None


def rows(sql, args=()):
    with _pool.connection() as conn:
        return conn.execute(sql, args).fetchall()


def row(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


_seen_today: set = set()


def track(uid, channel: str, n: int = 1):
    """Аналитика: пользователь uid был активен сегодня в канале web/telegram (+n действий).
    Пишем только факт и счётчик — ни названий задач, ни текста, ни IP. n=0 — просто заходил;
    такие отметки дедуплицируются в памяти, чтобы не писать в базу на каждый запрос."""
    if not uid:
        return
    day = datetime.now(TZ).date()
    if n == 0:
        if (uid, day, channel) in _seen_today:
            return
        _seen_today.add((uid, day, channel))
    run("insert into activity(user_id,day,channel,actions) values(%s,%s,%s,%s) on conflict(user_id,day,channel) "
        "do update set actions = activity.actions + excluded.actions", (uid, day, channel, n))


# ───────────────────────── Язык ─────────────────────────
# Правило выбора языка — pages.lang_of / pages.pick_lang (одно на сайт, бот, письма, 404 и манифест)
LANGS, RU_LANGS = pages.LANGS, pages.RU_LANGS


def known_lang(lang) -> str:
    """Язык из запроса — только как своя константа из LANGS, иначе "" (SERBITO-628): строку из адреса в HTML не
    несём даже после проверки."""
    return next((lg for lg in LANGS if lg == lang), "")


def req_lang(request: Request, uid: int | None = None) -> str:
    """Язык ответа сервера: явная настройка пользователя > Accept-Language (SPA шлёт в нём выбранный язык)."""
    uid = uid or session_user(request)
    u = row("select lang from users where id=%s", (uid,)) if uid else None
    return (u and u["lang"]) or pages.pick_lang(request.headers.get("accept-language"))


def bot_lang(u, code=None) -> str:
    """Язык бота: явная настройка > language_code этого апдейта > последний известный из Telegram > русский."""
    if u and u.get("lang"):
        return u["lang"]
    return pages.lang_of(code or (u or {}).get("tg_lang"))


# Тексты бота, писем и ошибок API, которые видит пользователь. Ключи в обоих языках одинаковые (тест)
TEXTS = {
    "ru": {
        "help": "Просто пришли мысль — она попадёт в Inbox.\n\n"
                "Умный захват:\n"
                "• «Позвонить в банк завтра в 10:00» → напоминание\n"
                "• «через 2 часа проверить деплой»\n"
                "• «в пятницу отчёт #Клиент_X @работа» → сразу в Next, проект и контекст\n"
                "• «оплатить счёт @телефон @комп» → два контекста: задача видна в обоих\n\n"
                "/inbox — что в Inbox\n/next — что в Next\n/done 12 — закрыть задачу №12\n"
                "/login — ссылка для входа в веб-интерфейс\n"
                "/email you@example.com — привязать почту: входить на сайте по коду или через Google\n"
                "/about — что такое GTD",
        "ready": "Бот Serbito GTD готов.\n\n",
        "start": "Пришли любую мысль — она попадёт в Inbox, а разберёшь потом.\n\n"
                 "• «позвонить маме завтра в 10:00» → напомню\n"
                 "• «отчёт #Работа @комп» → сразу в проект и контекст\n\n"
                 "Все команды — /help",
        "about": "GTD (Getting Things Done) — метод Дэвида Аллена из его книги «Getting Things Done» "
                 "(по-русски — «Как привести дела в порядок»). Голова — для идей, а не для хранения: всё, что требует "
                 "внимания, сразу записываешь в Inbox, а потом решаешь, что это и какой следующий конкретный шаг. "
                 "Шаги ложатся в списки — Next, Waiting, Projects, Someday, — и раз в неделю ты их пересматриваешь, "
                 "так что ничего не теряется.\n\nПодробнее: {url}/about",
        "first_task": "Готово! Можно добавить срок — «завтра в 10:00», — а разобрать всё удобнее на сайте: {url}",
        "btn_email": "📧 Добавить email", "btn_about": "ℹ️ Как это работает", "btn_site": "🌐 Открыть сайт",
        "btn_done": "✅ Готово", "btn_snooze": "💤 +1ч", "btn_next": "⏭ Next",
        "btn_confirm": "✅ Подтвердить", "btn_merge": "🔗 Объединить", "btn_nomerge": "Не сейчас",
        "text_only": "Пока понимаю только текст.",
        "empty": "Пусто 🎉",
        "done_usage": "Использование: /done 12",
        "done_ok": "✅ Готово: {ref} {title}",
        "not_found_task": "Не нашёл такую задачу",
        "login_link": "Вход (10 минут, одноразовая):\n{url}",
        "cb_done": "✅ Готово", "cb_snooze": "💤 Напомню через час", "cb_next": "⏭ В Next", "cb_missing": "Не найдено",
        "archive_offer": "В проекте #{p} больше нет задач. Убрать его в архив?",
        "btn_archive": "🗄 В архив", "btn_archive_no": "Не сейчас",
        "archive_ok": "🗄 Проект #{p} в архиве. Вернуть его можно на сайте: Projects → Архив",
        "archive_later": "Хорошо, проект #{p} остаётся в Projects",
        "tg_link_stale": "Ссылка устарела — нажми кнопку на сайте ещё раз",
        "tg_confirm_link": "привязать этот Telegram к аккаунту Serbito GTD {who}",
        "tg_confirm_login": "войти в Serbito GTD в браузере",
        "tg_confirm": "Подтвердить: {what}?\n\nЗапрос из браузера: {device}, IP {ip}.{merge}\n\nНажми число, которое "
                      "показано на сайте. Если ты сам сейчас не нажимал кнопку на сайте — ничего не нажимай: "
                      "это чужая попытка войти в твой аккаунт.",
        "tg_merge_warn": "\n\nУ этого Telegram уже есть свой аккаунт с задачами ({items}). После подтверждения сайт "
                         "предложит объединить аккаунты — тот, кто в этом браузере, увидит твои задачи.",
        "tg_wrong_code": "Число не совпало — вход отменён. Нажми кнопку на сайте ещё раз",
        "device_unknown": "неизвестный браузер",
        "tg_linked": "✅ Telegram привязан — вернись в браузер",
        "tg_link_merge": "У этого Telegram уже есть свой аккаунт с задачами — подтверди объединение в браузере",
        "tg_login_ok": "✅ Вход подтверждён — вернись в браузер",
        "email_now": "Сейчас привязана {email} — пришли другой адрес, чтобы сменить.\n\n",
        "email_ask": "Пришли адрес почты — вышлю на него код. С этой почтой можно будет входить на сайте "
                     "по коду или через Google.",
        "email_sent": "Код отправлен на {email}. Пришли его сюда — 6 цифр.",
        "email_linked": "✅ Почта {email} привязана. На сайте можно входить по коду на неё или через Google "
                        "с этим адресом: {url}",
        "merge_no": "Ок, не объединяю. Передумаешь — снова /email",
        "merge_ok": "✅ Аккаунты объединены",
        "merge_stale_bot": "Предложение устарело — начни заново с /email",
        "merge_offer": "{what} уже у другого аккаунта: задач — {items}, проектов — {projects}. Объединить его "
                       "с этим? Всё окажется в одном аккаунте, и войти можно будет любым способом.",
        "what_email_addr": "Почта {email}", "what_email": "Эта почта", "what_google": "Этот Google-аккаунт",
        "what_tg": "Этот Telegram",
        # Ошибки API и входа
        "bad_email": "Неверный адрес почты",
        "email_off": "Вход по почте не настроен",
        "code_cooldown": "Код уже отправлен — новый можно запросить через минуту",
        "too_many": "Слишком много запросов — попробуй через 10 минут",
        "smtp_fail": "Не удалось отправить письмо — попробуй позже",
        "code_expired": "Код устарел — запроси новый",
        "code_wrong": "Неверный код",
        "too_many_day": "Слишком много писем с кодом за сутки — попробуй завтра или войди другим способом",
        "code_locked": "Слишком много неверных кодов — вход по коду на этот адрес закрыт на сутки. "
                       "Войди другим способом или попробуй завтра",
        "email_busy": "Вход по почте сейчас недоступен — войди другим способом или попробуй позже",
        "merge_missing": "Аккаунт для объединения не найден",
        "merge_stale": "Предложение устарело — привяжи способ входа ещё раз",
        "google_off": "Вход через Google не настроен",
        "google_fail": "Google не подтвердил вход — попробуй ещё раз",
        "tg_off": "Telegram-бот выключен",
        "tg_widget_fail": "Telegram не подтвердил вход — попробуй ещё раз",
        "tg_widget_stale": "Вход через Telegram устарел — нажми кнопку ещё раз",
        "project_empty": "Название не может быть пустым",
        "project_exists": "Проект «{title}» уже есть",
        "task_missing": "Задача не найдена",
        "token_name": "Дай токену название — например, «Claude на ноутбуке»",
        "tokens_max": "Токенов уже {n} — отзови ненужный, чтобы создать новый",
        # Письмо с кодом
        "mail_subject": "Код входа в Serbito GTD: {code}",
        "mail_body": "Код входа в Serbito GTD: {code}\n\nДействует 10 минут. Если ты не входил — просто проигнорируй письмо.",
    },
    "en": {
        "help": "Just send me a thought — it lands in your Inbox.\n\n"
                "Smart capture:\n"
                "• “Call the bank tomorrow at 10am” → a reminder\n"
                "• “in 2 hours check the deploy”\n"
                "• “report on friday #Client_X @work” → straight to Next, with a project and a context\n"
                "• “pay the bill @phone @computer” → two contexts: the task shows under both\n\n"
                "/inbox — what's in your Inbox\n/next — next actions\n/done 12 — complete task #12\n"
                "/login — a sign-in link for the website\n"
                "/email you@example.com — link an email to sign in on the site with a code or Google\n"
                "/about — what GTD is",
        "ready": "The Serbito GTD bot is ready.\n\n",
        "start": "Send me any thought — it lands in your Inbox, and you sort it out later.\n\n"
                 "• “call mom tomorrow at 10:00” → I'll remind you\n"
                 "• “report #Work @computer” → straight into a project and a context\n\n"
                 "All commands — /help",
        "about": "GTD (Getting Things Done) is David Allen's method from his book “Getting Things Done”. "
                 "Your head is for having ideas, not holding them: capture everything that needs attention into "
                 "the Inbox right away, then decide what it is and what the next concrete step is. "
                 "Steps go into lists — Next, Waiting, projects, Someday — and once a week you review them, "
                 "so nothing slips through.\n\nMore: {url}/en/about",
        "first_task": "Got it! You can add a time — “tomorrow at 10:00” — and sorting everything out is easier "
                      "on the website: {url}/en/",
        "btn_email": "📧 Add email", "btn_about": "ℹ️ How it works", "btn_site": "🌐 Open the website",
        "btn_done": "✅ Done", "btn_snooze": "💤 +1h", "btn_next": "⏭ Next",
        "btn_confirm": "✅ Confirm", "btn_merge": "🔗 Merge", "btn_nomerge": "Not now",
        "text_only": "I only understand text for now.",
        "empty": "Empty 🎉",
        "done_usage": "Usage: /done 12",
        "done_ok": "✅ Done: {ref} {title}",
        "not_found_task": "Couldn't find that task",
        "login_link": "Sign-in link (one-time, valid for 10 minutes):\n{url}",
        "cb_done": "✅ Done", "cb_snooze": "💤 I'll remind you in an hour", "cb_next": "⏭ Moved to Next",
        "cb_missing": "Not found",
        "archive_offer": "Project #{p} has no tasks left. Archive it?",
        "btn_archive": "🗄 Archive", "btn_archive_no": "Not now",
        "archive_ok": "🗄 Project #{p} is archived. To restore it, open Projects → Archive on the website",
        "archive_later": "OK, project #{p} stays in Projects",
        "tg_link_stale": "This link has expired — press the button on the website again",
        "tg_confirm_link": "link this Telegram to the Serbito GTD account {who}",
        "tg_confirm_login": "sign in to Serbito GTD in your browser",
        "tg_confirm": "Confirm: {what}?\n\nRequested from: {device}, IP {ip}.{merge}\n\nTap the number shown on the "
                      "website. If you didn't just press the button on the website yourself, don't tap anything: "
                      "someone else is trying to get into your account.",
        "tg_merge_warn": "\n\nThis Telegram already has its own account with tasks ({items}). After you confirm, the "
                         "website will offer to merge the accounts — whoever uses that browser will see your tasks.",
        "tg_wrong_code": "The number didn't match — sign-in cancelled. Press the button on the website again",
        "device_unknown": "unknown browser",
        "tg_linked": "✅ Telegram linked — go back to your browser",
        "tg_link_merge": "This Telegram already has its own account with tasks — confirm the merge in your browser",
        "tg_login_ok": "✅ Sign-in confirmed — go back to your browser",
        "email_now": "{email} is linked now — send another address to change it.\n\n",
        "email_ask": "Send me your email address and I'll email you a code. With this email you can sign in on "
                     "the website with a code or with Google.",
        "email_sent": "Code sent to {email}. Send it here — 6 digits.",
        "email_linked": "✅ {email} is linked. On the website you can sign in with a code sent to it or with Google "
                        "using this address: {url}/en/",
        "merge_no": "OK, not merging. Changed your mind? Send /email again",
        "merge_ok": "✅ Accounts merged",
        "merge_stale_bot": "This offer has expired — start again with /email",
        "merge_offer": "{what} already belongs to another account (tasks: {items}, projects: {projects}). Merge it "
                       "with this one? Everything ends up in one account, and any sign-in method will open it.",
        "what_email_addr": "The email {email}", "what_email": "This email", "what_google": "This Google account",
        "what_tg": "This Telegram",
        "bad_email": "Invalid email address",
        "email_off": "Email sign-in isn't set up",
        "code_cooldown": "A code has already been sent — you can request a new one in a minute",
        "too_many": "Too many requests — try again in 10 minutes",
        "smtp_fail": "Couldn't send the email — try again later",
        "code_expired": "The code has expired — request a new one",
        "code_wrong": "Wrong code",
        "too_many_day": "Too many sign-in codes requested today — try again tomorrow or sign in another way",
        "code_locked": "Too many wrong codes — signing in with a code to this address is locked for 24 hours. "
                       "Sign in another way or try again tomorrow",
        "email_busy": "Email sign-in is temporarily unavailable — sign in another way or try again later",
        "merge_missing": "The account to merge wasn't found",
        "merge_stale": "This offer has expired — link the sign-in method again",
        "google_off": "Google sign-in isn't set up",
        "google_fail": "Google didn't confirm the sign-in — try again",
        "tg_off": "The Telegram bot is off",
        "tg_widget_fail": "Telegram didn't confirm the sign-in — try again",
        "tg_widget_stale": "The Telegram sign-in has expired — press the button again",
        "project_empty": "The name can't be empty",
        "project_exists": "Project “{title}” already exists",
        "task_missing": "Task not found",
        "token_name": "Give the token a name — for example, “Claude on my laptop”",
        "tokens_max": "You already have {n} tokens — revoke one you don't use to create a new one",
        "mail_subject": "Your Serbito GTD sign-in code: {code}",
        "mail_body": "Your Serbito GTD sign-in code: {code}\n\nIt's valid for 10 minutes. If you didn't try to sign in, "
                     "just ignore this email.",
    },
}


def tr(lang: str, key: str, **kw) -> str:
    return TEXTS[lang if lang in TEXTS else "ru"][key].format(**kw)


# ───────────────────────── Парсинг захвата ─────────────────────────
WEEKDAYS = {"понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3, "пятниц": 4,
            "суббот": 5, "воскресень": 6, "monday": 0, "tuesday": 1, "wednesday": 2,
            "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
# «next monday», «this friday» — тот же ближайший день недели, что и «on monday»
WD_RE = (r"(?:\b(?:в|во|на|on)\s+)?(?:\b(?:next|this)\s+)?\b(понедельник|вторник|сред[ауы]|четверг|пятниц[ауы]|"
         r"суббот[ауы]|воскресенье|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b")
MONTHS_EN = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MON_RE = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
ON = r"(?:\bon\s+)?"  # «pay rent on 24 oct», «on 2026-10-24»: предлог уходит вместе с датой
# Месяц словом по-русски и по-сербски (латиница и кириллица), после числа: «22 октября», «15 окт.», «22. oktobra»,
# «3 mart 2027». Группа i — месяц i (SERBITO-582)
MON_LOCAL = ("янв(?:ар[ья])?|јан(?:уара?)?|januara?",
             "фев(?:р(?:ал[ья])?)?|феб(?:руара?)?|februara?",
             "мар(?:та?)?|marta?",
             "апр(?:ел[ья]|ила?)?|aprila?",
             "ма[йя]|маја?|maja?",
             "июн[ья]?|јуна?|juna?",
             "июл[ья]?|јула?|jula?",
             "авг(?:уста?)?|avg(?:usta?)?",
             "сен(?:т(?:ябр[ья])?)?|сеп(?:т(?:емба?ра?)?)?|sep(?:t(?:emba?ra?)?)?",
             "окт(?:ябр[ья]|оба?ра?)?|okt(?:oba?ra?)?",
             "ноя(?:б(?:р[ья])?)?|нов(?:емба?ра?)?|nov(?:emba?ra?)?",
             "дек(?:абр[ья])?|дец(?:емба?ра?)?|dec(?:emba?ra?)?")
DAY_MON_LOCAL = (r"\b(\d{1,2})\.?\s+(?:" + "|".join(f"({m})" for m in MON_LOCAL)
                 + r")\.?(?!\w)(?:,?\s+(\d{4})\b(?:\s*г\.|\s+года\b)?)?")
# Срок, через который напомнить: «через 2 часа», «in 3 days»
DUR_UNITS = (r"(мин\w*|min\w*|час\w*|ч|сат\w*|sat\w*|hour\w*|hr\w*|h|дн\w*|день|дан\w*|day\w*|dan\w*|"
             r"недел\w*|недељ\w*|week\w*|nedel\w*)")
# Срок перед датой: «за 2 дня до 15 октября», «2 days before oct 15», «2 dana pre 15. oktobra» — раньше даты
BEFORE_RE = r"(?:\bза\s+)?\b(\d+)\s*" + DUR_UNITS + r"\s+(до|before|pre|пре)\s+$"


def _duration(n: int, unit: str) -> timedelta:
    u = unit.lower()
    if u.startswith(("мин", "min")):
        return timedelta(minutes=n)
    if u.startswith(("ч", "h", "сат", "sat")):
        return timedelta(hours=n)
    if u.startswith(("д", "d")):
        return timedelta(days=n)
    return timedelta(weeks=n)


# Путь или ссылка — слово с «/» или «\» («~/handoff/2026-10-14/a.md», «https://x.com/2026/10/14/post»,
# «C:\logs\2026-10-14»). Даты и время внутри них — часть имени, не срок (SERBITO-620)
# Диапазон времени через «/» («10:00/11:00») — не путь: срок по первому времени, как до v0.58.0 (SERBITO-621)
PATH_TOKEN = re.compile(r"(?<!\S)(?!\d{1,2}:\d{2}/\d{1,2}:\d{2}(?![^\s,.;:!?)]))(?=[^\s/\\]*[/\\])\S+")
# Диапазон времени: «10:00-11:00», «10:00 – 11:00», «10:00/11:00». Срок — по началу; диапазон остаётся в тексте,
# чтобы не потерять время конца (SERBITO-621)
TIME_RANGE = r"(?:\b(?:в|с|at|from|u|у|od)\s+)?\b(\d{1,2}):(\d{2})\s*[-–—/]\s*\d{1,2}:\d{2}\b"
# Перед датой с двузначным годом — номер версии: «версия 1.10.26», «ver 12.10.26» — не дата (SERBITO-621)
VERSION_BEFORE = re.compile(r"\b(?:v|ver|version|верси[яиюей]|вер)\.?\s*$", re.I)
# Дата не продолжает другое слово: «v1.24.10», «build-2026-10-14», «id:2026-10-14», «2026-10-14-1» — не даты
NOT_GLUED_L = r"(?<![\w.\-:])"
NOT_GLUED_R = r"(?![.\-:]\d)"
_MASK = "\ue000"  # символ частной области: не буква, не цифра — ни одно правило разбора его не задевает


def parse_when(text: str, now: datetime):
    """parse_when с путями и ссылками: они на время разбора заменены метками и возвращаются в текст как были."""
    tokens: list[str] = []

    def mask(m):
        if len(tokens) >= 0x17FF:  # метки кончились (область U+E100…U+F8FF) — дальше слово как есть
            return m.group(0)
        tokens.append(m.group(0))
        return _MASK + chr(0xE100 + len(tokens) - 1) + _MASK

    rest, ts = _parse_when(PATH_TOKEN.sub(mask, text), now)
    for i, t in enumerate(tokens):
        rest = rest.replace(_MASK + chr(0xE100 + i) + _MASK, t)
    return rest, ts


def _parse_when(text: str, now: datetime):
    """Возвращает (очищенный_текст, epoch|None). Понимает рус/англ: «через 2 часа» / «in 2 hours»,
    «завтра в 10:00» / «tomorrow 10am», «в пятницу» / «on friday», «next monday», «24.10 12:00» / «24 oct 12:00»,
    «22 октября 10:00» / «22. oktobra u 10:00», «2026-10-24», «в 15:30» / «at 3pm», «day after tomorrow»,
    «за 2 дня до 15 октября» / «2 days before oct 15».

    Явная дата (ISO, «24.10», день и месяц словом) важнее срока «через N …» / «in N …»: срок тогда остаётся
    в тексте (SERBITO-582). Без явной даты срок, как и раньше, важнее «завтра» и дня недели.

    Дата через точку — всегда с месяцем из двух цифр. С двузначным днём («24.10», «01.09») или годом
    («5.10.2026») — всегда дата. С однозначным днём («1.10») — только если рядом признак даты: начало
    текста («1.02 оплата»), предлог перед ней («к», «до», «на», «в», «с», «по», «by», «on», «until»,
    «till») или время сразу после («1.10 12:00», «1.10 в 12:00»). Иначе это число: «версия 1.05»,
    «курс 1.10» напоминаний не ставят.

    Год из двух цифр — 20yy: «24.10.26» — 24 октября 2026, токен уходит из текста целиком. Однозначный день
    с таким годом — по тому же правилу признака, что и без года; после «v», «ver», «version», «версия» это номер
    версии, не дата (SERBITO-621). Диапазон времени «10:00-11:00» / «10:00/11:00» — срок по началу,
    диапазон остаётся в тексте."""
    m = re.search(r"\b(?:через|in)\s+(\d+)\s*" + DUR_UNITS + r"\b", text, re.I)
    if m:
        rest, ts, calendar = _parse_at(text, now)
        if calendar:
            return rest, ts
        text = text[: m.start()] + " " + text[m.end():]
        return _clean(text), int((now + _duration(int(m.group(1)), m.group(2))).timestamp())
    return _parse_at(text, now)[:2]


DATE_MARKERS = {"к", "до", "на", "в", "с", "по", "by", "on", "until", "till"}


def _date_marker_before(prefix: str) -> bool:
    """Перед датой признак: начало текста или предлог и пробел («до 1.10»). Без регулярного выражения: «.*…\\s+»
    на каждом кандидате даты — полиномиальный ReDoS (CodeQL py/polynomial-redos)."""
    s = prefix.rstrip()
    if not s:
        return True
    if s == prefix:
        return False  # дата приклеена к слову без пробела
    i = len(s)
    while i and (s[i - 1].isalnum() or s[i - 1] == "_"):
        i -= 1
    return s[i:].lower() in DATE_MARKERS


def _parse_at(text: str, now: datetime):
    """parse_when без срока «через N …»: (очищенный_текст, epoch|None, есть ли явная дата)."""
    found = False

    def cut(m):
        nonlocal text, found
        text = text[: m.start()] + " " + text[m.end():]
        found = True

    before = None  # срок «за 2 дня до …» перед явной датой: напомнить раньше на него

    def cut_date(m):
        nonlocal text, before
        b = re.search(BEFORE_RE, text[: m.start()], re.I)
        cut(m)
        if b and (b.group(3).lower() != "до" or b.group(0).lower().startswith("за")):
            before = _duration(int(b.group(1)), b.group(2))
            cut(b)  # b стоит раньше m: его позиции после cut(m) те же

    hm = tm = None
    # 12-часовое время: «10am», «at 3 pm», «9:30pm»; 12am — полночь, 12pm — полдень
    m = re.search(r"(?:\bat\s+)?\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b\.?", text, re.I)
    if m and 1 <= int(m.group(1)) <= 12 and int(m.group(2) or 0) < 60:
        hm, tm = (int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)), m
    span = False  # диапазон «10:00-11:00»: срок по началу, сам диапазон остаётся в тексте
    m = None if hm else re.search(TIME_RANGE, text, re.I)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        hm, tm, span = (int(m.group(1)), int(m.group(2))), m, True
    m = None if hm else re.search(r"(?:\b(?:в|at|к|u|у)\s+)?\b(\d{1,2}):(\d{2})\b", text, re.I)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        hm, tm = (int(m.group(1)), int(m.group(2))), m
    timed_dm = None  # позиция «1.10» прямо перед временем: текст до вырезанного времени не сдвигается
    if tm:
        p = re.search(r"\b\d\.\d{2}(?:\.\d{2})?\s+$", text[: tm.start()])
        timed_dm = p and p.start()
        if not span:
            cut(tm)

    base, explicit_dm = None, False
    m = re.search(ON + NOT_GLUED_L + r"\b(\d{4})-(\d{2})-(\d{2})\b" + NOT_GLUED_R, text)
    if m:
        try:
            base = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            cut_date(m)
        except ValueError:
            pass
    if base is None:
        # Месяц — две цифры, однозначный день — только с признаком даты (правило — в docstring)
        m = next((m for m in re.finditer(NOT_GLUED_L + r"\b(\d{1,2})\.(\d{2})(?:\.(\d{4}|\d{2}))?\b" + NOT_GLUED_R,
                                         text)
                  if not (m.group(3) and len(m.group(3)) == 2 and VERSION_BEFORE.search(text[: m.start()]))
                  and (len(m.group(1)) == 2 or (m.group(3) and len(m.group(3)) == 4) or m.start() == timed_dm
                       or _date_marker_before(text[: m.start()]))),
                 None)
        if m:
            try:
                y = (2000 + int(m.group(3)) if len(m.group(3)) == 2 else int(m.group(3))) if m.group(3) else now.year
                base = date(y, int(m.group(2)), int(m.group(1)))
                explicit_dm = not m.group(3)
                cut_date(m)
            except ValueError:
                pass
    if base is None:
        # Английский месяц словом: «24 oct», «24th of October», «oct 24», «October 24, 2027»
        m = (re.search(ON + r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + MON_RE + r"(?:,?\s+(\d{4}))?(?!\w)", text, re.I)
             or re.search(ON + r"\b" + MON_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4})\b)?", text, re.I))
        if m:
            g = m.groups()
            day, mon = (g[0], g[1]) if g[0].isdigit() else (g[1], g[0])
            try:
                base = date(int(g[2]) if g[2] else now.year, MONTHS_EN.index(mon[:3].lower()) + 1, int(day))
                explicit_dm = not g[2]
                cut_date(m)
            except ValueError:
                pass
    if base is None:
        # Русский и сербский месяц словом: «22 октября», «15 окт.», «22. oktobra», «3 марта 2027 г.»
        m = re.search(DAY_MON_LOCAL, text, re.I)
        if m:
            g = m.groups()
            try:
                base = date(int(g[-1]) if g[-1] else now.year,
                            next(i for i, v in enumerate(g[1:-1], 1) if v), int(g[0]))
                explicit_dm = not g[-1]
                cut_date(m)
            except ValueError:
                pass
    calendar = base is not None
    if base is None:
        m = re.search(r"\b(послезавтра|завтра|сегодня|today|day after tomorrow|tomorrow)\b", text, re.I)
        if m:
            k = m.group(1).lower()
            off = 2 if k in ("послезавтра", "day after tomorrow") else 1 if k in ("завтра", "tomorrow") else 0
            base = now.date() + timedelta(days=off)
            cut(m)
    if base is None:
        m = re.search(WD_RE, text, re.I)
        if m:
            w = m.group(1).lower()
            wd = next(v for k, v in WEEKDAYS.items() if w.startswith(k))
            base = now.date() + timedelta(days=(wd - now.weekday() - 1) % 7 + 1)
            cut(m)

    if base is None and hm:
        base = now.date()
        if datetime.combine(base, dtime(*hm), TZ) <= now:
            base += timedelta(days=1)
    if base is None:
        return _clean(text), None, False
    dt = datetime.combine(base, dtime(*(hm or (9, 0))), TZ)
    if explicit_dm and dt < now:
        dt = dt.replace(year=dt.year + 1)
    if before:
        dt -= before
    return _clean(text), int(dt.timestamp()), calendar


def _clean(t: str) -> str:
    t = re.sub(r"^\s*(напомни(?:ть)?(?:\s+мне)?|remind(?:\s+me)?(?:\s+to)?)\b[\s,:-]*(?:про|о|об|что|to)?\s+",
               "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ,.-—")


CONTEXTS_MAX = 20  # контекстов у одной задачи — больше не сохраняем
CTX_TOKEN = re.compile(r"(?<!\S)@([\w-]+)")
MD_LINK = re.compile(r"\[[^\]\n]+\]\(https?://[^\s)]+\)")  # [название](url) в заголовке (gtd #85)


def norm_contexts(value) -> list[str]:
    """Контексты задачи (SERBITO-423) из строки («@дом @телефон», «дом, телефон») или списка строк: без «@»,
    в нижнем регистре, без повторов, в порядке ввода. Слово — как @токен при захвате: буквы, цифры, «_» и «-».
    Не строка и не список строк — ValueError."""
    if value is None:
        return []
    parts = [value] if isinstance(value, str) else value if isinstance(value, list) else None
    if parts is None or not all(isinstance(p, str) for p in parts):
        raise ValueError("contexts")
    out: list[str] = []
    for p in parts:
        for c in re.findall(r"[\w-]+", p.lower()):
            if c[:50] not in out:
                out.append(c[:50])
    return out[:CONTEXTS_MAX]


def split_old_contexts() -> None:
    """Контексты из нескольких слов (SERBITO-647): до SERBITO-423 PATCH хранил контекст строкой как есть («at home»),
    и старт перенёс её в contexts целиком. Страница /c/<имя> такой не откроет — делим, как norm_contexts. На старте;
    кандидатов отбирает база, пишем только изменённые — повторный старт ничего не трогает."""
    for r in rows("select id, contexts from items where exists (select 1 from unnest(contexts) c "
                  "where c ~ '[^[:alnum:]_-]' or c <> lower(c) or length(c) > 50)"):
        cs = norm_contexts(r["contexts"])
        if cs != r["contexts"]:
            run("update items set contexts=%s where id=%s", (cs, r["id"]))


split_old_contexts()


def parse_task(uid: int, raw: str) -> dict:
    """Разбор строки задачи: текст [@контекст…] [#проект] [когда] -> {title, contexts, project_id, remind_at}.
    Один разбор на поле захвата (capture) и заголовок в карточке (PATCH /api/items, SERBITO-298).
    Все @контексты — список (SERBITO-423); их нет — None, как и у остальных полей без токена.
    #Проект_Имя — проект пользователя по названию (без учёта регистра, «_» — пробел), нет — создаётся.
    Токены вырезаются из заголовка; остались одни токены — заголовок остаётся как был введён.
    [название](url) — ссылка, а не токены: «#Q4» или «завтра» в названии документа не разбираем (gtd #85).
    Голые ссылки на публичные Google-документы получают название (name_links)."""
    links: list[str] = []

    def hide(m):
        links.append(m.group())
        return f"\x00{len(links) - 1}\x00"
    text = MD_LINK.sub(hide, raw.strip())
    ctxs = norm_contexts(CTX_TOKEN.findall(text)) or None
    text = CTX_TOKEN.sub("", text)
    proj_id = None
    m = re.search(r"(?<!\S)#([\w-]+)", text)
    if m:
        proj_id = project_by_title(uid, m.group(1).replace("_", " "))
        text = text[: m.start()] + text[m.end():]
    title, remind = parse_when(text, datetime.now(TZ))
    title = re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], title) if title else raw.strip()
    return {"title": name_links(title), "contexts": ctxs, "project_id": proj_id, "remind_at": remind}


# Позиция «в конец» (SERBITO-328): ниже самой нижней задачи списка (status) или проекта — как было до ручного
# порядка, когда списки шли по времени создания. Параметры: user_id, значение
END_POS = "(select coalesce(max(position), 0) + 1024 from items where user_id=%s and status=%s)"
END_PPOS = "(select coalesce(max(ppos), 0) + 1024 from items where user_id=%s and project_id=%s)"
END_PROJ = "(select coalesce(max(position), 0) + 1024 from projects where user_id=%s)"  # SERBITO-391


def capture(uid: int, raw: str, source: str = "web", project_id: int | None = None) -> dict:
    """Умный захват: текст [@контекст…] [#проект] [когда] -> задача. project_id — проект страницы, на которой
    записали (SERBITO-354); #проект в самом тексте важнее."""
    track(uid, source if source in ("telegram", "mcp") else "web")
    p = parse_task(uid, raw)
    title, ctxs, proj_id, remind = p["title"], p["contexts"] or [], p["project_id"] or project_id, p["remind_at"]
    status = "next" if (ctxs or proj_id) else "inbox"
    iid = run(
        # Номер — из счётчика пользователя, атомарно в одной команде (изменяющий подзапрос — только в WITH)
        # Новая задача — в конец своего списка и своего проекта
        "with seq as (update users set item_seq=item_seq+1 where id=%s returning item_seq) "
        "insert into items(user_id,num,title,status,project_id,contexts,remind_at,source,created,position,ppos) "
        f"select %s, seq.item_seq, %s,%s,%s,%s::text[],%s,%s,%s,{END_POS},{END_PPOS} from seq returning id",
        (uid, uid, title, status, proj_id, ctxs, remind, source, int(time.time()), uid, status, uid, proj_id),
    )
    return item_get(uid, iid)


def project_by_title(uid: int, title: str) -> int:
    # Регистр сравниваем в Python: lower() в Postgres для кириллицы зависит от локали базы
    key = title.casefold()
    for r in rows("select id, title, status from projects where user_id=%s", (uid,)):
        if r["title"].casefold() == key:
            # Проект из архива назвали явно (#Проект в тексте, MCP move_task) — к нему вернулись: восстанавливаем
            # (SERBITO-602). Иначе задача ушла бы в невидимый проект, а второго проекта с тем же именем не бывает
            if r["status"] == "archived":
                project_restore(uid, r["id"])
            return r["id"]
    # Новый проект — в конец списка проектов (SERBITO-391)
    return run(f"insert into projects(user_id,title,created,position) values(%s,%s,%s,{END_PROJ}) returning id",
               (uid, title, int(time.time()), uid))


# Проект — только свой: user_id в join, чтобы чужой project_id не раскрыл чужое название
ITEM_SQL = ("select i.*, p.title as project from items i "
            "left join projects p on p.id=i.project_id and p.user_id=i.user_id ")


def item_get(uid, iid):
    return row(ITEM_SQL + "where i.user_id=%s and i.id=%s", (uid, iid))


def item_by_num(uid, num):
    """По номеру, который видит пользователь (#N в боте и в ссылке /i/N)."""
    return row(ITEM_SQL + "where i.user_id=%s and i.num=%s", (uid, num))


def fmt_ts(ts, lang="ru"):
    """«25.09 14:00» / «25 Sep 14:00» — месяц словом, чтобы не путать день и месяц; strftime("%b") зависит от локали."""
    d = datetime.fromtimestamp(ts, TZ)
    if lang == "en":
        return f"{d.day} {MONTHS_EN[d.month - 1].title()} {d:%H:%M}"
    return d.strftime("%d.%m %H:%M")


def describe(it, lang="ru") -> str:
    bits = []
    if it.get("remind_at"):
        bits.append("⏰ " + fmt_ts(it["remind_at"], lang))
    if it.get("contexts"):
        bits.append(" ".join("@" + c for c in it["contexts"]))
    if it.get("project"):
        bits.append("#" + it["project"])
    return "  ".join(bits)


# ───────────────────────── Telegram ─────────────────────────
_client: httpx.AsyncClient | None = None
BOT_USERNAME = ""


async def tg(method, **params):
    try:
        r = await _client.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=params, timeout=65)
        data = r.json()
        if not data.get("ok"):
            log.warning("tg %s: %s", method, data)
        return data.get("result")
    except Exception as e:  # noqa: BLE001
        # Текст ошибок httpx содержит URL запроса, а в нём токен — в логи только без него
        log.warning("tg %s failed: %s", method, BOT_TOKEN_RE.sub("bot<redacted>", str(e)))
        return None


def tg_user(tg_id: int, name: str, code=None):
    """Пользователь по Telegram (новый — создаём). code — language_code апдейта: запоминаем для напоминаний."""
    u = row("select * from users where tg_id=%s", (tg_id,))
    if not u:
        uid = run("insert into users(tg_id,name,created) values(%s,%s,%s) returning id", (tg_id, name, int(time.time())))
        u = row("select * from users where id=%s", (uid,))
    if code and u["tg_lang"] != code:
        run("update users set tg_lang=%s where id=%s", (code, u["id"]))
        u["tg_lang"] = code
    return u


def tg_known(frm: dict):
    """Уже известный боту пользователь (без создания) и язык ответа ему."""
    u = row("select * from users where tg_id=%s", (frm.get("id"),))
    return u, bot_lang(u, frm.get("language_code"))


# ── Профиль бота (SERBITO-257, 259): описание до Start, короткое (профиль, репосты) и меню команд.
# Язык текста → (описание ≤512, короткое ≤120). Telegram показывает вариант по language_code клиента, а ""
# — всем прочим; поэтому "" — английский, а языки, которым по правилу pages.lang_of положен русский, — явно
BOT_PROFILE = {
    "ru": ("Serbito GTD — бот для задач и списка дел (todo). Пиши мысль обычным сообщением — она попадёт в Inbox. "
           "Бот понимает сроки и напоминает: «позвонить маме завтра в 10:00». #Проект и @контекст — сразу в Next, "
           "контекстов может быть несколько. Команды: /inbox, /next, /done 12. По методу GTD (Getting Things Done) "
           "Дэвида Аллена. Один аккаунт с сайтом gtd.serbito.rs. Бесплатно.",
           "Serbito GTD: задачи и список дел (todo) в Telegram — Inbox, напоминания, проекты. Сайт: gtd.serbito.rs"),
    "en": ("Serbito GTD bot for tasks and your to-do list. Send a thought as a plain message, and it lands in your Inbox. "
           "The bot understands dates and sends reminders: “call mom tomorrow at 10am”. Add #Project and @context to "
           "go straight to Next; a task can have several contexts. Commands: /inbox, /next, /done 12. Built on David "
           "Allen's GTD (Getting Things Done) method. One account with the website gtd.serbito.rs. Free.",
           "Serbito GTD: tasks and to-do list in Telegram — Inbox, reminders, projects. Website: gtd.serbito.rs"),
}
# Имя бота с поисковыми словами (SERBITO-422, 447) — по language_code, а не по языку текста, как профиль выше:
# глобальный поиск Telegram видит только имя по умолчанию (""), и по решению владельца (2026-10-14) оно русское.
# Английское — только клиентам с language_code "en"; ru/uk/be/sr — русское, как и их описание
BOT_NAME_RU, BOT_NAME_EN = "Serbito GTD — задачи, список дел", "Serbito GTD — Tasks & Todo"
BOT_NAMES = {"": BOT_NAME_RU, "en": BOT_NAME_EN, **dict.fromkeys(pages.RU_LANGS, BOT_NAME_RU)}
BOT_COMMANDS = {
    "ru": [{"command": "inbox", "description": "Что в Inbox"}, {"command": "next", "description": "Что в Next"},
           {"command": "done", "description": "Закрыть задачу: /done 12"},
           {"command": "login", "description": "Ссылка для входа в веб"},
           {"command": "email", "description": "Привязать почту"},
           {"command": "about", "description": "Что такое GTD"},
           {"command": "help", "description": "Помощь"}],
    "en": [{"command": "inbox", "description": "Inbox"}, {"command": "next", "description": "Next actions"},
           {"command": "done", "description": "Complete a task: /done 12"},
           {"command": "login", "description": "Sign-in link for the website"},
           {"command": "email", "description": "Link an email"},
           {"command": "about", "description": "What GTD is"},
           {"command": "help", "description": "Help"}],
}
PROFILE_CODES = ("", *RU_LANGS)  # language_code профиля в Telegram; язык текста для каждого — profile_lang


def profile_lang(code: str) -> str:
    return pages.lang_of(code) if code else "en"


# Кнопки постоянной клавиатуры прежних версий (были только русские): нажатие — не задача
BTN_START, BTN_EMAIL = "🚀 Начать", "📧 Добавить email"
NO_PREVIEW = {"link_preview_options": {"is_disabled": True}}


def kb_start(lang="ru"):
    """Кнопки — под приветствием (inline), а не постоянной клавиатурой: поле ввода остаётся свободным.
    «Открыть сайт» — только с https: ссылку на http://localhost Telegram отвергнет вместе с сообщением."""
    kb = [[{"text": tr(lang, "btn_about"), "callback_data": "about"},
           {"text": tr(lang, "btn_email"), "callback_data": "addemail"}]]
    if BASE_URL.startswith("https://"):
        kb.append([{"text": tr(lang, "btn_site"), "url": BASE_URL + ("/en/" if lang == "en" else "")}])
    return {"inline_keyboard": kb}
# Постоянную клавиатуру прежних версий Telegram убирает только ответом с remove_keyboard
KB_REMOVE = {"remove_keyboard": True}


def webhook_secret() -> str:
    """Секрет заголовка X-Telegram-Bot-Api-Secret-Token — выводим из токена, отдельный не нужен."""
    return hashlib.sha256(f"gtd-webhook:{TOKEN}".encode()).hexdigest()


# Ответы бота с кликабельным «#N» — ссылкой на задачу на сайте (открывается после входа)
HTML_MSG = {"parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}


def item_url(num: int) -> str:
    return f"{BASE_URL}/i/{num}"


def item_ref(it: dict) -> str:
    return f'<a href="{item_url(it["num"])}">#{it["num"]}</a>'


def kb_item(iid, lang="ru"):
    return {"inline_keyboard": [[
        {"text": tr(lang, "btn_done"), "callback_data": f"done:{iid}"},
        {"text": tr(lang, "btn_snooze"), "callback_data": f"snz:{iid}"},
        {"text": tr(lang, "btn_next"), "callback_data": f"next:{iid}"},
    ]]}


def tg_login_get(nonce):
    return row("select * from tg_logins where nonce=%s and expires>%s and status='pending'",
               (nonce, int(time.time())))


def mask_email(email: str) -> str:
    """a***@example.com: в сообщении бота видно, чей это аккаунт, но не весь адрес."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def account_label(uid) -> str:
    """Как назвать аккаунт в подтверждениях: почта (скрытая) или имя."""
    u = row("select email, name from users where id=%s", (uid,)) if uid else None
    if not u:
        return ""
    return mask_email(u["email"]) if u["email"] else (u["name"] or "")


def code_choices(code: int) -> list:
    """Кнопки сверки: верное число и два случайных других, вперемешку."""
    got = {code}
    while len(got) < 3:
        got.add(10 + secrets.randbelow(90))
    out = list(got)
    secrets.SystemRandom().shuffle(out)
    return out


async def tg_login_prompt(chat, frm, nonce, lang):
    """/start <nonce> — пришли с кнопки «Войти через Telegram» на сайте. Одного нажатия мало (SERBITO-360, GTD-3):
    сайт показал число, здесь из трёх кнопок верна одна, — чужую ссылку вслепую не подтвердить. В тексте — откуда
    запрос (браузер и IP) и к какому аккаунту привязка, а если у этого Telegram свои задачи — что их увидят."""
    r = tg_login_get(nonce)
    if not r or r["code"] is None:  # строки до сверки числом (выкатка) — просто «устарела»
        await tg("sendMessage", chat_id=chat, text=tr(lang, "tg_link_stale") + ".")
        return
    merge = ""
    if r["link_user_id"]:
        what = tr(lang, "tg_confirm_link", who=account_label(r["link_user_id"]))
        mine = row("select id from users where tg_id=%s", (frm["id"],))
        if mine and mine["id"] != r["link_user_id"] and has_data(mine["id"]):
            merge = tr(lang, "tg_merge_warn", items=account_stats(mine["id"])["items"])
    else:
        what = tr(lang, "tg_confirm_login")
    text = tr(lang, "tg_confirm", what=what, device=r["ua"] or tr(lang, "device_unknown"), ip=r["ip"] or "?",
              merge=merge)
    await tg("sendMessage", chat_id=chat, text=text, reply_markup={"inline_keyboard": [[
        {"text": str(n), "callback_data": f"tgok:{nonce}:{n}"} for n in code_choices(r["code"])]]})


async def tg_login_confirm(cb, data):
    """Нажата кнопка с числом. Попытка одна: не то число — ссылка сгорает (иначе перебор трёх кнопок).
    Строку «забираем» атомарно (pending → busy), так что два нажатия не подтвердят вход дважды."""
    frm, msg = cb["from"], cb.get("message", {})
    _, lang = tg_known(frm)
    nonce, _, picked = data.partition(":")
    r = row("update tg_logins set status='busy' where nonce=%s and expires>%s and status='pending' and code is not null "
            "returning *", (nonce, int(time.time())))
    if not r:
        note = tr(lang, "tg_link_stale")
    elif picked != str(r["code"]):
        run("update tg_logins set status='denied' where nonce=%s", (nonce,))
        note = tr(lang, "tg_wrong_code")
    elif r["link_user_id"]:
        # Привязка по ссылке — без молчаливого объединения: иначе пустой аккаунт того, кто прислал ссылку, вместе
        # с его сессиями переехал бы в аккаунт жертвы. Объединение — только явно, предложением в браузере
        res = link_identity(r["link_user_id"], "tg_id", frm["id"], auto_merge=False)
        run("update tg_logins set status=%s, user_id=%s, merge=%s where nonce=%s",
            ("ok" if res["ok"] else "merge", r["link_user_id"], res.get("merge"), nonce))
        note = tr(lang, "tg_linked" if res["ok"] else "tg_link_merge")
    else:
        u = tg_user(frm["id"], frm.get("first_name", ""), frm.get("language_code"))
        run("update tg_logins set status='ok', user_id=%s where nonce=%s", (u["id"], nonce))
        note = tr(lang, "tg_login_ok")
    await tg("answerCallbackQuery", callback_query_id=cb["id"], text=note)
    if msg:
        await tg("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"], text=note)


async def tg_email_ask(chat, u, lang, reply_markup=None):
    """Кнопка «Добавить email» или /email без адреса: ждём адрес следующим сообщением."""
    run("insert into tg_email_links(tg_id,email,expires) values(%s,null,%s) on conflict(tg_id) do update "
        "set email=null, expires=excluded.expires", (u["tg_id"], int(time.time()) + 600))
    now = tr(lang, "email_now", email=u["email"]) if u.get("email") else ""
    await tg("sendMessage", chat_id=chat, text=now + tr(lang, "email_ask"), reply_markup=reply_markup)


async def tg_email_start(chat, u, email, lang):
    """/email адрес — шлём код на почту; пришедшие потом 6 цифр сверяем в tg_email_verify."""
    if not email:
        await tg_email_ask(chat, u, lang)
        return
    try:
        send_code(email, f"tg:{u['tg_id']}", lang)
    except AuthError as e:
        await tg("sendMessage", chat_id=chat, text=e.text(lang))
        return
    run("insert into tg_email_links(tg_id,email,expires) values(%s,%s,%s) on conflict(tg_id) do update "
        "set email=excluded.email, expires=excluded.expires", (u["tg_id"], email, int(time.time()) + 600))
    await tg("sendMessage", chat_id=chat, text=tr(lang, "email_sent", email=email))


async def tg_email_verify(chat, u, email, code, lang):
    try:
        check_code(email, code, f"tg:{u['tg_id']}")
    except AuthError as e:
        await tg("sendMessage", chat_id=chat, text=e.text(lang))
        return
    run("delete from tg_email_links where tg_id=%s", (u["tg_id"],))
    res = link_identity(u["id"], "email", email)
    if res["ok"]:
        await tg("sendMessage", chat_id=chat, text=tr(lang, "email_linked", email=email, url=BASE_URL))
        return
    await tg("sendMessage", chat_id=chat, text=merge_text(res, tr(lang, "what_email_addr", email=email), lang),
             reply_markup={"inline_keyboard": [[
                 {"text": tr(lang, "btn_merge"), "callback_data": f"merge:{res['merge']}"},
                 {"text": tr(lang, "btn_nomerge"), "callback_data": f"nomerge:{res['merge']}"}]]})


async def tg_merge_answer(cb, token, accept):
    u, lang = tg_known(cb["from"])
    if not accept:
        run("delete from merge_offers where token=%s and keep_uid=%s", (token, u["id"] if u else None))
        note = tr(lang, "merge_no")
    elif u and merge_apply(token, u["id"]):
        note = tr(lang, "merge_ok")
    else:
        note = tr(lang, "merge_stale_bot")
    await tg("answerCallbackQuery", callback_query_id=cb["id"], text=note)
    msg = cb.get("message", {})
    if msg:
        await tg("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"], text=note)


def login_url(uid: int, lang: str) -> str:
    """Одноразовая ссылка входа из бота; английскому пользователю — сразу в английское приложение."""
    tok = secrets.token_urlsafe(24)
    run("insert into login_tokens(token,user_id,expires) values(%s,%s,%s)", (tok, uid, int(time.time()) + 600))
    return f"{BASE_URL}/auth?t={tok}" + ("&lang=en" if lang == "en" else "")


async def handle_message(msg):
    chat = msg["chat"]["id"]
    frm = msg.get("from", {})
    if not frm.get("id"):  # посты каналов, анонимные админы групп: не от человека — аккаунт не заводим
        return
    # Бот работает только в личке (SERBITO-360, GTD-8): в группе ссылка входа из /login, задачи и коды видны всем
    if msg["chat"].get("type") != "private":
        return
    text = (msg.get("text") or msg.get("caption") or "").strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    if cmd == "/start" and arg.strip():
        await tg_login_prompt(chat, frm, arg.strip(), tg_known(frm)[1])
        return
    u = tg_user(frm.get("id"), frm.get("first_name", ""), frm.get("language_code"))
    lang = bot_lang(u)
    if text.startswith("/"):
        track(u["id"], "telegram")
    if not text:
        await tg("sendMessage", chat_id=chat, text=tr(lang, "text_only"))
        return
    pending = row("select email from tg_email_links where tg_id=%s and expires>%s", (u["tg_id"], int(time.time())))
    if pending and pending["email"] is None and not text.startswith("/") and text not in (BTN_START, BTN_EMAIL):
        if EMAIL_RE.match(text.lower()):  # ждали адрес после «Добавить email»
            await tg_email_start(chat, u, text.lower(), lang)
            return
        run("delete from tg_email_links where tg_id=%s", (u["tg_id"],))  # передумал — это обычная задача
    if pending and pending["email"] and re.fullmatch(r"\d{6}", text):  # код из письма, только если ждём его
        await tg_email_verify(chat, u, pending["email"], text, lang)
        return
    if text == BTN_EMAIL:  # нажали кнопку старой постоянной клавиатуры — отвечаем и убираем её
        await tg_email_ask(chat, u, lang, KB_REMOVE)
    elif text == BTN_START:
        await tg("sendMessage", chat_id=chat, text=tr(lang, "ready") + tr(lang, "help"), reply_markup=KB_REMOVE)
    elif cmd == "/start":
        await tg("sendMessage", chat_id=chat, text=tr(lang, "start"), reply_markup=kb_start(lang))
    elif cmd == "/help":
        await tg("sendMessage", chat_id=chat, text=tr(lang, "ready") + tr(lang, "help"), reply_markup=kb_start(lang))
    elif cmd == "/about":
        await tg("sendMessage", chat_id=chat, text=tr(lang, "about", url=BASE_URL), **NO_PREVIEW)
    elif cmd == "/login":
        await tg("sendMessage", chat_id=chat, text=tr(lang, "login_link", url=login_url(u["id"], lang)))
    elif cmd == "/email":
        await tg_email_start(chat, u, arg.strip().lower(), lang)
    elif cmd in ("/inbox", "/next"):
        st = cmd[1:]
        its = rows(ITEM_SQL + "where i.user_id=%s and i.status=%s order by i.position nulls last, i.id limit 20",
                   (u["id"], st))
        body = "\n".join(f"{item_ref(i)} {html.escape(i['title'])} {html.escape(describe(i, lang))}".strip()
                         for i in its) or tr(lang, "empty")
        await tg("sendMessage", chat_id=chat, text=f"{st.upper()}:\n{body}", **HTML_MSG)
    elif cmd == "/done":
        try:
            iid = int(arg.strip().lstrip("#"))
        except ValueError:
            await tg("sendMessage", chat_id=chat, text=tr(lang, "done_usage"))
            return
        it = mark_done(u["id"], num=iid)
        if it:
            await tg("sendMessage", chat_id=chat, text=tr(lang, "done_ok", ref=item_ref(it), title=html.escape(it["title"])),
                     **HTML_MSG)
            await tg_archive_offer(chat, u["id"], it, lang)
        else:
            await tg("sendMessage", chat_id=chat, text=tr(lang, "not_found_task"))
    elif text.startswith("/"):
        await tg("sendMessage", chat_id=chat, text=tr(lang, "help"))
    else:
        # В потоке: захват может спросить у Google название документа по ссылке (до 2 с) — не держим цикл событий
        it = await asyncio.to_thread(capture, u["id"], text, "telegram")
        where = "Next" if it["status"] == "next" else "Inbox"
        await tg("sendMessage", chat_id=chat,
                 text=f"✓ {where} {item_ref(it)}: {html.escape(it['title'])}\n{html.escape(describe(it, lang))}".strip(),
                 reply_markup=kb_item(it["id"], lang), **HTML_MSG)
        # Подсказка — один раз на аккаунт: только к самой первой его задаче. Номер 1 выдаёт счётчик
        # users.item_seq, который не убывает (и при объединении аккаунтов тоже), — поэтому повтора не будет,
        # а у кого задачи уже были (с сайта или раньше в боте), подсказки нет
        if it["num"] == 1:
            await tg("sendMessage", chat_id=chat, text=tr(lang, "first_task", url=BASE_URL), **NO_PREVIEW)


async def tg_archive_offer(chat, uid: int, it: dict, lang: str):
    """Закрыли последнюю задачу проекта — спросить, убрать ли его в архив (SERBITO-602). Молча не убираем."""
    offer = it["status"] not in ("done", "trash") and archive_offer(uid, it["project_id"])
    if offer:
        await tg("sendMessage", chat_id=chat, text=tr(lang, "archive_offer", p=offer["title"]), reply_markup={
            "inline_keyboard": [[{"text": tr(lang, "btn_archive"), "callback_data": f"arch:{offer['id']}"},
                                 {"text": tr(lang, "btn_archive_no"), "callback_data": f"noarch:{offer['id']}"}]]})


async def tg_archive_answer(cb, sid: str, yes: bool):
    """Кнопки под вопросом об архиве. Проект — только свой и ещё не в архиве; иначе «Не найдено»."""
    u, lang = tg_known(cb["from"])
    p = u and sid.isdigit() and row("select id, title from projects where id=%s and user_id=%s and status='active'",
                                    (int(sid), u["id"]))
    if not p:
        await tg("answerCallbackQuery", callback_query_id=cb["id"], text=tr(lang, "cb_missing"))
        return
    track(u["id"], "telegram")
    if yes:
        project_archive(u["id"], p["id"], "all")
    note = tr(lang, "archive_ok" if yes else "archive_later", p=p["title"])
    await tg("answerCallbackQuery", callback_query_id=cb["id"])
    msg = cb.get("message") or {}
    if msg:
        await tg("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"], text=note)


def mark_done(uid, iid=None, num=None):
    """Закрывает задачу по id (кнопки) или по номеру (/done N); возвращает её или None."""
    it = item_get(uid, iid) if iid is not None else item_by_num(uid, num)
    if not it:
        return None
    run("update items set status='done', completed_at=%s where id=%s", (int(time.time()), it["id"]))
    return it


CB_ITEM_ACTS = ("done", "snz", "next")  # кнопки под задачей: «act:<id задачи>»


async def handle_callback(cb):
    """Кнопки бота. На любое нажатие отвечаем answerCallbackQuery — иначе у пользователя крутится часики;
    кнопки прежних версий и испорченные данные — просто «Не найдено», без исключения."""
    act, _, sid = (cb.get("data") or "").partition(":")
    if (cb.get("message") or {}).get("chat", {}).get("type", "private") != "private":  # кнопки в группах — мимо
        await tg("answerCallbackQuery", callback_query_id=cb["id"])
        return
    if act == "tgok":
        await tg_login_confirm(cb, sid)
        return
    if act in ("merge", "nomerge"):
        await tg_merge_answer(cb, sid, act == "merge")
        return
    if act in ("arch", "noarch"):
        await tg_archive_answer(cb, sid, act == "arch")
        return
    frm = cb["from"]
    if act in ("about", "help", "addemail"):  # кнопки под приветствием («help» — у приветствий прежних версий)
        chat = (cb.get("message") or {}).get("chat", {}).get("id", frm["id"])
        _, lang = tg_known(frm)
        await tg("answerCallbackQuery", callback_query_id=cb["id"])
        if act == "about":
            await tg("sendMessage", chat_id=chat, text=tr(lang, "about", url=BASE_URL), **NO_PREVIEW)
        elif act == "help":
            await tg("sendMessage", chat_id=chat, text=tr(lang, "help"))
        else:
            await tg_email_ask(chat, tg_user(frm["id"], frm.get("first_name", ""), frm.get("language_code")), lang)
        return
    u, lang = tg_known(frm)
    it = u and act in CB_ITEM_ACTS and sid.isdigit() and item_get(u["id"], int(sid))
    if not it:
        await tg("answerCallbackQuery", callback_query_id=cb["id"], text=tr(lang, "cb_missing"))
        return
    track(u["id"], "telegram")
    iid = it["id"]
    msg = cb.get("message", {})
    offer = False
    if act == "done":
        mark_done(u["id"], iid)
        note = tr(lang, "cb_done")
        offer = True
    elif act == "snz":
        run("update items set remind_at=%s, reminded=0 where id=%s", (int(time.time()) + 3600, iid))
        note = tr(lang, "cb_snooze")
    elif act == "next":
        run(f"update items set status='next', position={END_POS} where id=%s and status<>'next'", (u["id"], "next", iid))
        note = tr(lang, "cb_next")
    await tg("answerCallbackQuery", callback_query_id=cb["id"], text=note)
    if msg:
        await tg("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"],
                 text=f"{note}: {it['title']}")
    if offer:
        await tg_archive_offer((msg.get("chat") or {}).get("id", frm["id"]), u["id"], it, lang)


async def dispatch(up: dict):
    try:
        if "message" in up:
            await handle_message(up["message"])
        elif "callback_query" in up:
            await handle_callback(up["callback_query"])
    except Exception:  # noqa: BLE001
        log.exception("update failed")


async def bot_setup():
    """На старте: имя бота, профиль (описания и меню команд) и (в проде) вебхук. Идемпотентно — на каждом
    холодном старте; шаги независимы и идут параллельно, ошибка любого только пишется в лог — старт не падает."""
    steps = [bot_username()]
    if WEBHOOK:  # локальный сервер ходит в того же бота: неопубликованные тексты не должны попасть в прод
        steps += [bot_profile(), tg("setWebhook", url=f"{BASE_URL}/tg/webhook", secret_token=webhook_secret(),
                                    allowed_updates=["message", "callback_query"])]
    for r in await asyncio.gather(*steps, return_exceptions=True):
        if isinstance(r, BaseException):  # только тип: в тексте ошибки httpx бывает URL с токеном
            log.warning("bot setup step failed: %s", type(r).__name__)


async def bot_username():
    global BOT_USERNAME
    me = await tg("getMe")
    BOT_USERNAME = me.get("username", "") if isinstance(me, dict) else ""


def _field(r, key):
    return r.get(key) if isinstance(r, dict) else None


async def bot_profile():
    """Имя, описание до Start, короткое описание и меню команд живут в коде, а не руками в @BotFather.
    Холодных стартов много (Cloud Run спит без трафика), поэтому сначала читаем текущее — параллельно,
    по каждому language_code из PROFILE_CODES, — и ставим только то, что разошлось. Не прочиталось (None) —
    просто ставим: вызовы идемпотентны."""
    codes, n, names = PROFILE_CODES, len(PROFILE_CODES), list(BOT_NAMES)
    cur = await asyncio.gather(*(tg(m, language_code=c) for m in ("getMyCommands", "getMyDescription",
                                                                   "getMyShortDescription") for c in codes),
                               *(tg("getMyName", language_code=c) for c in names))
    sets = []
    for i, code in enumerate(codes):
        lang = profile_lang(code)
        (desc, short), cmds = BOT_PROFILE[lang], BOT_COMMANDS[lang]
        if cur[i] != cmds:
            sets.append(tg("setMyCommands", commands=cmds, language_code=code))
        if _field(cur[n + i], "description") != desc:
            sets.append(tg("setMyDescription", description=desc, language_code=code))
        if _field(cur[2 * n + i], "short_description") != short:
            sets.append(tg("setMyShortDescription", short_description=short, language_code=code))
    # setMyName Telegram ограничивает строже прочих (429 с retry_after): tg() пишет отказ в лог и не падает,
    # а несовпавшее имя поставит следующий холодный старт — ставим только разошедшиеся
    for i, code in enumerate(names):
        if _field(cur[3 * n + i], "name") != BOT_NAMES[code]:
            sets.append(tg("setMyName", name=BOT_NAMES[code], language_code=code))
    await asyncio.gather(*sets)


async def poll_loop():
    """Только локально. Если у бота уже вебхук прода — не трогаем его, иначе увели бы апдейты."""
    info = await tg("getWebhookInfo")
    if (info or {}).get("url"):
        log.warning("у бота настроен вебхук %s — локальный polling не запускаю", info["url"])
        return
    offset = 0
    while True:
        ups = await tg("getUpdates", offset=offset, timeout=30, allowed_updates=["message", "callback_query"])
        if ups is None:
            await asyncio.sleep(5)
            continue
        for up in ups:
            offset = up["update_id"] + 1
            await dispatch(up)


async def send_due_reminders():
    due = rows("select i.*, u.tg_id, u.lang, u.tg_lang from items i join users u on u.id=i.user_id "
               "where i.remind_at is not null and i.reminded=0 and i.remind_at<=%s "
               "and i.status not in ('done','trash','archived')", (int(time.time()),))
    sent = 0
    for it in due:
        # Атомарно «забираем» напоминание: два параллельных запуска не пришлют его дважды
        if run("update items set reminded=1 where id=%s and reminded=0 returning id", (it["id"],)) is None:
            continue
        if TOKEN and it["tg_id"]:
            await tg("sendMessage", chat_id=it["tg_id"], text=f"⏰ {item_ref(it)} {html.escape(it['title'])}",
                     reply_markup=kb_item(it["id"], bot_lang(it)), **HTML_MSG)
            sent += 1
    return sent


async def reminder_loop():
    while True:
        await asyncio.sleep(15)
        try:
            await send_due_reminders()
        except Exception:  # noqa: BLE001
            log.exception("reminder loop")


@asynccontextmanager
async def lifespan(app):
    global _client
    _client = httpx.AsyncClient()
    tasks = []
    if TOKEN:
        try:
            await asyncio.wait_for(bot_setup(), 15)
        except TimeoutError:
            log.warning("Telegram не ответил на старте — бот поднимется со следующим холодным стартом")
        if not WEBHOOK:
            tasks.append(asyncio.create_task(poll_loop()))
    else:
        log.warning("TELEGRAM_BOT_TOKEN не задан — бот выключен")
    if not WEBHOOK:  # в проде напоминания будит Cloud Scheduler через /tasks/reminders
        tasks.append(asyncio.create_task(reminder_loop()))
    yield
    for t in tasks:
        t.cancel()
    await _client.aclose()
    _pool.close()


# ───────────────────────── Web / API ─────────────────────────
# /docs, /redoc и /openapi.json — только локально (SERBITO-360, GTD-9): публичной карте API на проде незачем быть
app = FastAPI(lifespan=lifespan, **({} if DEV else {"docs_url": None, "redoc_url": None, "openapi_url": None}))

# ── Сжатие ответов (SERBITO-349). Cloud Run отдаёт ответы как есть, а index.html с инлайн-SPA — ~111 КБ на каждое
# открытие. Сжимаем gzip только текст (HTML, JSON, JS, CSS, XML, SVG) от GZIP_MIN байт; уже сжатое (PNG, ответ
# с Content-Encoding), частичное (206) и потоковое (тело несколькими кусками — FileResponse, StreamingResponse)
# идёт как есть. Starlette GZipMiddleware не подошёл: он сжимает и потоковые ответы.
# Слой — самый внутренний (добавлен первым): HEAD, который HeadAsGet превращает в GET, получает те же
# Content-Encoding и Content-Length, что и GET.
GZIP_MIN = 1024
GZIP_TYPES = ("text/", "application/json", "application/javascript", "application/manifest+json",
              "application/xml", "image/svg+xml")


def accepts_gzip(value: str) -> bool:
    """Accept-Encoding разрешает gzip: «gzip» (или, если его нет, «*») и не с q=0."""
    ok = {}
    for part in value.split(","):
        name, _, params = part.partition(";")
        q = params.replace(" ", "").lower()
        try:
            ok[name.strip().lower()] = not (q.startswith("q=") and float(q[2:]) == 0)
        except ValueError:
            ok[name.strip().lower()] = False
    return ok.get("gzip", ok.get("*", False))


class Gzip:
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.asgi(scope, receive, send)
        gz = accepts_gzip(Headers(scope=scope).get("accept-encoding", ""))
        held = None  # http.response.start ждёт первого куска тела: только по нему ясно, сжимать ли

        async def send_z(msg):
            nonlocal held
            if msg["type"] == "http.response.start":
                held = msg
                return
            if held is None:
                return await send(msg)
            start, held = held, None
            body, h = msg.get("body", b""), MutableHeaders(raw=list(start.get("headers", [])))
            if (msg["type"] == "http.response.body" and not msg.get("more_body") and len(body) >= GZIP_MIN
                    and start["status"] not in (204, 206, 304) and "content-encoding" not in h
                    and h.get("content-type", "").lower().startswith(GZIP_TYPES)):
                h.add_vary_header("Accept-Encoding")  # кэши не отдадут сжатое тому, кто его не просил
                if gz:
                    body = gzip.compress(body, compresslevel=6, mtime=0)
                    h["content-encoding"], h["content-length"] = "gzip", str(len(body))
                    msg = {**msg, "body": body}
                start = {**start, "headers": h.raw}
            await send(start)
            await send(msg)

        await self.asgi(scope, receive, send_z)


app.add_middleware(Gzip)


# Редирект на слэш (/en → /en/, /about/ → /about) — постоянный (SERBITO-448). Starlette отвечает на него 307
# («временно»), и поисковик держит в индексе оба адреса. Здесь 307 этого редиректа становится 308: тоже без смены
# метода, но «навсегда». Только GET (и HEAD — HeadAsGet снаружи уже сделал его GET) и не /api/: постоянный
# редирект браузер запоминает, а адреса API и запросы с телом пусть остаются как были. Узнаём редирект по адресу:
# Location — тот же путь с другим слэшем в конце; остальные 307 (их в приложении нет) не трогаем
class PermanentSlashRedirect:
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] != "GET" or (path + "/").startswith("/api/"):
            return await self.asgi(scope, receive, send)
        other = path.rstrip("/") if path.endswith("/") else path + "/"

        async def send_308(msg):
            if msg["type"] == "http.response.start" and msg["status"] == 307:
                if urlsplit(MutableHeaders(raw=list(msg.get("headers", []))).get("location", "")).path == other:
                    msg = {**msg, "status": 308}
            await send(msg)

        await self.asgi(scope, receive, send_308)


app.add_middleware(PermanentSlashRedirect)

# HEAD отвечаем как GET, только без тела. Мониторинги аптайма и превью ссылок (Slack и др.) сперва шлют HEAD,
# а FastAPI сам его не добавляет — без этого на HEAD / был 405 и сайт считался лежащим.
# API и ссылки входа — только GET: HEAD от бота-превью не должен сжечь одноразовый токен /auth.
NO_HEAD = {"/auth", "/dev-login"}


class HeadAsGet:
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "HEAD" or scope["path"].startswith("/api/") or scope["path"] in NO_HEAD:
            return await self.asgi(scope, receive, send)

        async def headers_only(msg):
            # Статус и заголовки (в т.ч. Content-Length) — как у GET; тело выбрасываем, закрывая ответ пустым куском
            if msg["type"] == "http.response.body":
                if msg.get("more_body"):
                    return
                msg = {"type": "http.response.body", "body": b""}
            await send(msg)

        # Копия scope, а не правка: сервер (uvicorn) по своему scope знает, что запрос HEAD, и тела не ждёт
        await self.asgi(dict(scope, method="GET"), receive, headers_only)


app.add_middleware(HeadAsGet)

# ── Обход Cloudflare через *.run.app (SERBITO-430, как serbito SERBITO-348 PLT-4). Cloud Run отвечает и на своём
# адресе gtd-….run.app, а запрос туда минует WAF, правила Cloudflare и Bot Fight Mode перед gtd.serbito.rs.
# На run.app-хосте открыт только хост тега candidate---…run.app: деплой прогревает по нему новую ревизию,
# проверяет главную и заголовки безопасности, потом снимает тег. Остальное: GET/HEAD — 301 на тот же путь
# на домене из BASE_URL, другие методы — 403. Машинным адресам run.app не нужен: Cloud Scheduler (gtd-reminders),
# вебхук Telegram, MCP и OAuth ходят на BASE_URL. Если BASE_URL сам на run.app (self-host без домена), защита
# выключена — иначе редирект вёл бы сам на себя. Слой — внутри Guard: 301 и 403 тоже получают заголовки.
RUN_APP_SUFFIX = ".run.app"
CANDIDATE_TAG_PREFIX = "candidate---"


def host_name(value: str) -> str:
    """Имя хоста из заголовка Host: нижний регистр, без порта и точки в конце."""
    host = value.strip().lower()
    if host.startswith("["):  # IPv6-адрес — не имя run.app
        return host
    return host.split(":", 1)[0].rstrip(".")


def run_app_host(host: str) -> bool:
    return host.endswith(RUN_APP_SUFFIX)


RUN_APP_GUARD = not run_app_host(host_name(urlsplit(BASE_URL).netloc))
RUN_APP_TARGET = "{0.scheme}://{0.netloc}".format(urlsplit(BASE_URL))


class RunAppGuard:
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not RUN_APP_GUARD:
            return await self.asgi(scope, receive, send)
        host = host_name(Headers(scope=scope).get("host", ""))
        if not run_app_host(host) or host.startswith(CANDIDATE_TAG_PREFIX):
            return await self.asgi(scope, receive, send)
        if scope["method"] in ("GET", "HEAD"):
            target = RUN_APP_TARGET + (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
            if scope.get("query_string"):
                target += "?" + scope["query_string"].decode("latin-1")
            return await Response(status_code=301, headers={"location": target})(scope, receive, send)
        return await PlainTextResponse(f"Use {RUN_APP_TARGET}", 403)(scope, receive, send)


app.add_middleware(RunAppGuard)


# Схема запроса — со слов прокси (SERBITO-440). TLS снимают Cloudflare и Google Front End, к контейнеру приходит
# http, и Starlette строил абсолютный URL редиректа на слэш со схемой http: /en → 307 http://…/en/ → 301 https.
# uvicorn --proxy-headers не подходит: вместе со схемой он переписывает адрес клиента из X-Forwarded-For, а
# client_ip() опирается на адрес соединения (модель доверия ниже). Здесь меняется только схема и только для
# соединения от прокси — та же проверка from_proxy, что в client_ip. Значение берём у ближнего прокси (справа)
class ForwardedProto:
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and scope.get("client"):
            proto = Headers(scope=scope).get("x-forwarded-proto", "").split(",")[-1].strip().lower()
            if proto in ("http", "https") and from_proxy(scope["client"][0]):
                scheme = proto if scope["type"] == "http" else {"http": "ws", "https": "wss"}[proto]
                scope = dict(scope, scheme=scheme)
        return await self.asgi(scope, receive, send)


app.add_middleware(ForwardedProto)

# ── Защита запросов и заголовки ответов (SERBITO-360)
# GTD-6: запрос, меняющий данные, принимаем только со своей страницы. SameSite=Lax не спасает от соседних
# поддоменов *.serbito.rs — для браузера это тот же «сайт», и cookie уходит. Поэтому: Sec-Fetch-Site (современные
# браузеры) — только same-origin; Origin, если есть, — ровно наш хост. Без обоих заголовков — не браузер (curl,
# тесты): CSRF — атака через браузер жертвы, их пропускаем. Тело /api — только JSON: форма с чужого сайта может
# прислать text/plain, а fetch с application/json на чужой origin браузер без CORS не отправит
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
BASE_ORIGIN = "{0.scheme}://{0.netloc}".format(urlsplit(BASE_URL))


def cross_site(headers: dict) -> bool:
    site = headers.get("sec-fetch-site")
    if site and site not in ("same-origin", "none"):
        return True
    origin = headers.get("origin")
    if origin is None:
        return False
    # Свой — это хост запроса или BASE_URL: reverse proxy у self-host может подменять Host на внутренний адрес
    u = urlsplit(origin)
    return u.scheme not in ("http", "https") or (u.netloc != headers.get("host", "") and origin != BASE_ORIGIN)


def json_body_ok(headers: dict) -> bool:
    has_body = headers.get("content-length", "0") not in ("", "0") or "transfer-encoding" in headers
    return not has_body or headers.get("content-type", "").split(";")[0].strip().lower() == "application/json"


def sentry_csp_uri() -> str:
    """Отчёты CSP — в тот же проект Sentry (security endpoint из DSN); без DSN — только в консоль браузера."""
    u = urlsplit(SENTRY_DSN)
    if not (u.username and u.hostname and u.path.strip("/")):
        return ""
    return f"{u.scheme}://{u.hostname}/api/{u.path.strip('/')}/security/?sentry_key={u.username}"


# GTD-9. CSP пока только report-only: SPA и страницы живут на inline-скриптах, стилях и обработчиках, внешние —
# Google Sign-In, виджет Telegram, GA и Cloudflare. Нарушения видны в консоли и в Sentry, не ломая сайт; когда
# отчёты затихнут — перевести в Content-Security-Policy. frame-ancestors (нас нельзя встроить во фрейм) — сразу.
# Перевод — одна строка: CSP_ENFORCE = True (SERBITO-548, не раньше 2026-10-26). Смоук проверяет боевой режим
# заранее: GTD_CSP_ENFORCE_IN_TESTS=1 pytest tests/test_browser_smoke.py
CSP_ENFORCE = False
CSP = "; ".join([
    "default-src 'self'",
    # apis.google.com — Google Picker (название документа по ссылке, gtd #85)
    "script-src 'self' 'unsafe-inline' https://accounts.google.com https://apis.google.com https://telegram.org "
    "https://www.googletagmanager.com https://static.cloudflareinsights.com",
    "style-src 'self' 'unsafe-inline' https://accounts.google.com",
    "img-src 'self' data: https:",
    # www.google.com — GA4 шлёт туда часть пингов /g/collect (Sentry GTD-6, Firefox Mobile, 2026-10-12)
    "connect-src 'self' https://accounts.google.com https://*.google-analytics.com https://*.analytics.google.com "
    "https://*.googletagmanager.com https://www.google.com https://cloudflareinsights.com",
    "frame-src https://accounts.google.com https://oauth.telegram.org https://docs.google.com",
    "font-src 'self' data:",
    "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'",
    # Отчёты идут к нам, а не прямо в Sentry: /csp-report отсеивает шум и пересылает остальное (GTD-2)
    *(["report-uri /csp-report"] if sentry_csp_uri() else []),
])

# Шум CSP (Sentry GTD-2): наш код не вызывает eval, new Function и setTimeout со строкой, поэтому eval в отчёте —
# это расширение, бот или инструмент автоматизации (70 отчётов, в основном Chrome 118 с ротацией IP по странам).
# Его отбрасываем, не добавляя 'unsafe-eval'. Так же — отчёты из расширений браузера и от ботов по User-Agent
CSP_NOISE_URIS = {"eval", "wasm-eval"}
CSP_NOISE_SCHEMES = ("chrome-extension:", "moz-extension:", "safari-extension:", "safari-web-extension:",
                     "ms-browser-extension:")
CSP_NOISE_UA = re.compile(r"HeadlessChrome|bot\b|crawler|spider|Lighthouse", re.I)
# Шрифты с Google Fonts не грузит ни одна страница gtd: их ставит расширение или виджет
# (Sentry GTD-7, 30 отчётов, 4 пользователя, 2026-10-23). Отбрасываем хост, а не весь CSP.
CSP_NOISE_FONT_HOSTS = ("fonts.gstatic.com", "fonts.googleapis.com")
CSP_REPORT_MAX = 16 * 1024


def csp_noise(report: dict, ua: str) -> bool:
    """True — отчёт CSP не про наш код: eval, расширение браузера или бот."""
    blocked = str(report.get("blocked-uri") or "")
    source = str(report.get("source-file") or "")
    font = str(report.get("effective-directive") or "") == "font-src"
    host = urlsplit(blocked).hostname if "://" in blocked else blocked.split("/", 1)[0].lower()
    return (blocked in CSP_NOISE_URIS or blocked.startswith(CSP_NOISE_SCHEMES)
            or source.startswith(CSP_NOISE_SCHEMES) or bool(CSP_NOISE_UA.search(ua))
            or (font and host in CSP_NOISE_FONT_HOSTS))


def csp_headers(enforce: bool) -> list[tuple[bytes, bytes]]:
    """Боевая CSP — один заголовок (frame-ancestors уже в ней). Report-only не умеет frame-ancestors, поэтому
    запрет фрейма идёт отдельной боевой CSP рядом с ней."""
    if enforce:
        return [(b"content-security-policy", CSP.encode())]
    return [(b"content-security-policy", b"frame-ancestors 'none'"),
            (b"content-security-policy-report-only", CSP.encode())]


SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"x-frame-options", b"DENY"),
    *csp_headers(CSP_ENFORCE),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    # HSTS — только с https: по http браузер его всё равно игнорирует
    *([(b"strict-transport-security", b"max-age=31536000; includeSubDomains")] if COOKIE_SECURE else []),
]


class Guard:
    """Чистый ASGI-слой снаружи приложения: отбивает чужие запросы (GTD-6), добавляет заголовки безопасности
    каждому ответу (GTD-9) и продлевает cookie сессии, если session_user сдвинул её срок (GTD-5)."""
    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.asgi(scope, receive, send)
        state = scope.setdefault("state", {})  # тот же dict, что request.state в обработчике

        async def send_h(msg):
            if msg["type"] == "http.response.start":
                hs = list(msg.get("headers", []))
                have = {k.lower() for k, _ in hs}
                hs += [(k, v) for k, v in SECURITY_HEADERS if k not in have]
                sid = state.get("sid_refresh")
                # Ответ сам ставит или стирает sid (вход, выход) — его cookie главнее продления
                if sid and not any(k.lower() == b"set-cookie" and v.startswith(b"sid=") for k, v in hs):
                    hs.append((b"set-cookie", sid_cookie(sid).encode("latin-1")))
                msg = {**msg, "headers": hs}
            await send(msg)

        path = scope["path"]
        if scope["method"] in UNSAFE and (path.startswith("/api/") or path == "/auth"):
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            if cross_site(headers):
                return await JSONResponse({"detail": "cross-site request"}, 403)(scope, receive, send_h)
            if path.startswith("/api/") and not json_body_ok(headers):
                return await JSONResponse({"detail": "application/json required"}, 415)(scope, receive, send_h)
        await self.asgi(scope, receive, send_h)


app.add_middleware(Guard)

# ── Сессии (GTD-5): в cookie — случайный токен, в базе — его sha256. Срок скользящий: SESSION_TTL с последней
# активности; отметку seen и cookie обновляем не чаще раза в сутки, чтобы не писать в базу на каждый запрос
SESSION_TTL = 90 * 86400
SESSION_TOUCH = 86400


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def sid_cookie(tok: str) -> str:
    """Заголовок Set-Cookie для сессии — тот же, что ставит set_session."""
    r = Response()
    r.set_cookie("sid", tok, max_age=SESSION_TTL, httponly=True, samesite="lax", secure=COOKIE_SECURE)
    return r.headers["set-cookie"]


def session_user(request: Request) -> int | None:
    sid = request.cookies.get("sid")
    if not sid:
        return None
    now, h = int(time.time()), token_hash(sid)
    r = row("select user_id, seen from user_sessions where token_hash=%s and seen>%s", (h, now - SESSION_TTL))
    if not r:
        return None
    if r["seen"] < now - SESSION_TOUCH:
        run("update user_sessions set seen=%s where token_hash=%s", (now, h))
        request.state.sid_refresh = sid
    return r["user_id"]


def current_user(request: Request) -> int:
    uid = session_user(request)
    if not uid:
        raise HTTPException(401, "auth required")
    track(uid, "web", 0)
    return uid


def set_session(resp, uid: int):
    tok, now = secrets.token_urlsafe(32), int(time.time())
    run("delete from user_sessions where seen<%s", (now - SESSION_TTL,))
    run("insert into user_sessions(token_hash,user_id,created,seen) values(%s,%s,%s,%s)", (token_hash(tok), uid, now, now))
    resp.headers.append("set-cookie", sid_cookie(tok))
    return resp


def clear_session(resp):
    resp.delete_cookie("sid", httponly=True, samesite="lax", secure=COOKIE_SECURE)
    return resp


def start_session(uid: int) -> RedirectResponse:
    return set_session(RedirectResponse("/", status_code=303), uid)


# ───────────────────────── Аккаунты ─────────────────────────
# Один аккаунт = одна строка users; способы входа — её колонки tg_id / email / google_sub.
# Google и код на почту с одинаковым адресом попадают в один аккаунт; Telegram привязывается из «Аккаунта».
IDENTITIES = ("tg_id", "email", "google_sub")
# Части домена — без точек, точка только между ними (SERBITO-628): у прежнего [^@\s]+\.[^@\s]+ точку можно было
# отнести к любой из частей, и длинная строка из «!.» (текст из бота — до 4096 знаков) разбиралась квадратично
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")
# Лимиты входа по коду (SERBITO-346). Код — 6 цифр, 10⁶ вариантов: без общего бюджета на адрес его можно
# подобрать, перезапрашивая код и угадывая снова. «Отправитель» — IP на сайте или Telegram-аккаунт в боте
DAY = 86400
CODE_TRIES = 5                  # неверных попыток на один код — потом он сгорает
EMAIL_FAILS = 20                # неверных кодов на адрес за сутки (переживает перезапрос кода) — потом блокировка
EMAIL_SENDS = 10                # писем с кодом на один адрес за сутки — от засыпания ящика письмами
SENDER_SENDS = ((5, 600), (30, DAY))  # писем с кодом от одного отправителя: за 10 минут и за сутки
SENDER_GUESSES = (30, 600)      # проверок кода от одного отправителя за 10 минут (по всем адресам)
# Общий потолок писем в сутки (SERBITO-360, GTD-4): аккаунт Brevo общий с serbito, и его дневная квота (300 на
# бесплатном плане) — одна на двоих. Лимиты на адрес и на отправителя не спасают от рассылки со многих IP на
# многие адреса; потолок оставляет serbito запас, а на 80 % и при упоре пишет ошибку — она уходит алертом в Sentry
EMAIL_DAILY_CAP = int(os.getenv("EMAIL_DAILY_CAP", "200"))


def limit_hit(key: str, window: int) -> int:
    """Атомарно засчитывает событие по ключу и возвращает, сколько их с начала окна (вместе с этим).
    Окно фиксированное: начинается с первого события и через window секунд обнуляется. Один upsert —
    параллельные запросы не проскочат мимо счётчика (строка блокируется на время обновления)."""
    now = int(time.time())
    return run("insert into auth_limits(key,n,since) values(%s,1,%s) on conflict(key) do update set "
               "n = case when auth_limits.since > %s then auth_limits.n + 1 else 1 end, "
               "since = case when auth_limits.since > %s then auth_limits.since else excluded.since end "
               "returning n", (key, now, now - window, now - window))


def limit_count(key: str, window: int) -> int:
    r = row("select n from auth_limits where key=%s and since>%s", (key, int(time.time()) - window))
    return r["n"] if r else 0


# Откуда пришёл запрос (SERBITO-346). Модель доверия:
# - Каждый прокси ДОПИСЫВАЕТ в конец X-Forwarded-For адрес, от которого получил запрос; всё левее пишет сам
#   клиент и может подделать. Поэтому клиент — самый правый адрес после того, как справа пропущены наши
#   собственные прокси. Левый край заголовка не читаем никогда.
# - Прод — Cloud Run с domain mapping: Google Front End дописывает реальный адрес клиента, а к контейнеру
#   подключается с link-local 169.254.x.x. За внешним балансировщиком Google добавил бы справа ещё и свой
#   адрес («клиент, балансировщик»): прокси GFE (35.191.0.0/16, 130.211.0.0/22) и link-local пропускаем, адрес
#   правила балансировщика (или своего reverse proxy с публичным IP) задаётся в TRUSTED_PROXIES.
# - Заголовок читаем, только если само соединение пришло от прокси: loopback, частная или link-local сеть,
#   TRUSTED_PROXIES. uvicorn, открытый наружу без прокси, берёт адрес соединения — XFF клиента игнорируется.
# - Cloudflare: gtd.serbito.rs за его прокси (SERBITO-428), адрес клиента — в CF-Connecting-IP. Верим ему, только
#   если найденный адрес клиента — из сетей Cloudflare, т.е. запрос действительно пришёл через его прокси; иначе
#   заголовок подделывается так же, как XFF. Прямой путь мимо Cloudflare (run.app) закрывает RunAppGuard. Список сетей — https://www.cloudflare.com/ips/
def _nets(cidrs) -> tuple:
    return tuple(ipaddress.ip_network(c.strip(), strict=False) for c in cidrs if c.strip())


TRUSTED_PROXIES = _nets(os.getenv("TRUSTED_PROXIES", "").split(","))
GOOGLE_PROXIES = _nets(["35.191.0.0/16", "130.211.0.0/22"])
CLOUDFLARE = _nets([
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32"])


def _ip(s: str):
    try:
        return ipaddress.ip_address(s.strip())
    except ValueError:
        return None


def _within(ip, nets) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def from_proxy(peer: str) -> bool:
    """Соединение пришло от нашего прокси: loopback, частная или link-local сеть, TRUSTED_PROXIES."""
    ip = _ip(peer)
    return bool(ip) and (ip.is_private or ip.is_loopback or ip.is_link_local or _within(ip, TRUSTED_PROXIES))


def client_ip(request: Request) -> str:
    """Адрес клиента для лимитов — по модели доверия выше."""
    peer = request.client.host if request.client else ""
    if not from_proxy(peer):
        return peer
    ip = _ip(peer)
    for hop in reversed(",".join(request.headers.getlist("x-forwarded-for")).split(",")):
        a = _ip(hop)
        if a is None:
            break
        ip = a
        if not (a.is_loopback or a.is_link_local or _within(a, GOOGLE_PROXIES + TRUSTED_PROXIES)):
            break
    if _within(ip, CLOUDFLARE):
        ip = _ip(request.headers.get("cf-connecting-ip", "")) or ip
    return str(ip)


def ip_key(ip: str) -> str:
    """Ключ лимита по IP. IPv6 — целиком /64: столько адресов у абонента обычно есть, по одному — не лимит."""
    a = _ip(ip)
    return str(ipaddress.ip_network(f"{a}/64", strict=False)) if a and a.version == 6 else ip


class AuthError(Exception):
    """Ошибка входа/привязки: текст — ключ TEXTS, язык выбирает тот, кто показывает (сайт или бот)."""
    def __init__(self, status: int, key: str):
        super().__init__(key)
        self.status, self.key = status, key

    def text(self, lang: str) -> str:
        return tr(lang, self.key)


def has_data(uid: int) -> bool:
    return row("select exists(select 1 from items where user_id=%s) "
               "or exists(select 1 from projects where user_id=%s) b", (uid, uid))["b"]


def attach(uid: int, field: str, value) -> int | None:
    """Привязывает способ входа к аккаунту uid. Если он уже у другого аккаунта: пустой (без задач
    и проектов) — забираем, опустевший без способов входа удаляем; с данными — ничего не меняем
    и возвращаем его id, чтобы вызывающий предложил объединить аккаунты."""
    # field попадает в SQL как имя колонки, поэтому только из белого списка. Не assert:
    # под python -O он исчезает (SERBITO-385).
    if field not in IDENTITIES:
        raise ValueError(f"not a sign-in field: {field!r}")
    other = row(f"select * from users where {field}=%s", (value,))
    if other and other["id"] != uid:
        if has_data(other["id"]):
            return other["id"]
        run(f"update users set {field}=null where id=%s", (other["id"],))
        if not any(other[f] for f in IDENTITIES if f != field):
            run("delete from user_sessions where user_id=%s", (other["id"],))
            run("delete from login_tokens where user_id=%s", (other["id"],))
            run("delete from api_tokens where user_id=%s", (other["id"],))
            run("delete from oauth_grants where user_id=%s", (other["id"],))  # токены OAuth — каскадом
            run("delete from oauth_codes where user_id=%s", (other["id"],))
            run("delete from user_recent where user_id=%s", (other["id"],))  # SERBITO-647
            run("delete from users where id=%s", (other["id"],))
    run(f"update users set {field}=%s where id=%s", (value, uid))
    return None


def merge_accounts(keep: int, drop: int):
    """Всё из drop переезжает в keep, drop удаляется — одной транзакцией. Одноимённые проекты
    склеиваются; сессии, API-токены и подключения OAuth drop продолжают работать уже в keep; способы входа,
    которых у keep нет, он получает от drop."""
    with _pool.connection() as c, c.transaction():
        k = c.execute("select * from users where id=%s for update", (keep,)).fetchone()
        d = c.execute("select * from users where id=%s for update", (drop,)).fetchone()
        if not k or not d or keep == drop:
            raise AuthError(400, "merge_missing")
        mine = {p["title"].casefold(): p["id"]
                for p in c.execute("select id, title from projects where user_id=%s", (keep,)).fetchall()}
        glued = {}  # id проекта drop -> одноимённый проект keep: недавние drop ведут уже на него (SERBITO-647)
        for p in c.execute("select id, title from projects where user_id=%s order by position nulls last, id",
                           (drop,)).fetchall():
            same = mine.get(p["title"].casefold())
            if same:
                glued[str(p["id"])] = str(same)
                c.execute("update items set project_id=%s where project_id=%s", (same, p["id"]))
                c.execute("delete from projects where id=%s", (p["id"],))
            else:  # в конец списка keep, в своём порядке (SERBITO-391)
                c.execute(f"update projects set user_id=%s, position={END_PROJ} where id=%s", (keep, keep, p["id"]))
        # Задачи drop получают следующие номера keep — иначе #N двух аккаунтов столкнулись бы.
        # Сперва уводим в минус: уникальность (user_id, num) проверяется построчно, прямо в процессе
        c.execute("update items set num = -num where user_id=%s", (drop,))
        c.execute("update items i set num = k.item_seq + x.rn from users k, (select id, row_number() over "
                  "(order by id) rn from items where user_id=%s) x where k.id=%s and i.id=x.id",
                  (drop, keep))
        c.execute("update users set item_seq = item_seq + (select count(*) from items where user_id=%s) "
                  "where id=%s", (drop, keep))
        for table in ("items", "user_sessions", "login_tokens", "api_tokens", "oauth_grants", "oauth_codes"):
            c.execute(f"update {table} set user_id=%s where user_id=%s", (keep, drop))
        c.execute("update tg_logins set link_user_id=%s where link_user_id=%s", (keep, drop))
        # Недавние (SERBITO-647): общий список, каждый раз — по последнему открытию, и снова RECENT_KEEP свежих
        for r in c.execute("delete from user_recent where user_id=%s returning kind, key, seen", (drop,)).fetchall():
            key = glued.get(r["key"], r["key"]) if r["kind"] == "project" else r["key"]
            c.execute("insert into user_recent(user_id, kind, key, seen) values(%s,%s,%s,%s) on conflict "
                      "(user_id, kind, key) do update set seen=greatest(user_recent.seen, excluded.seen)",
                      (keep, r["kind"], key, r["seen"]))
        c.execute(RECENT_TRIM, (keep, keep, RECENT_KEEP))
        if d["dnd_tip_seen"]:  # подсказку о перестановке уже закрыли в одном из аккаунтов (SERBITO-390)
            c.execute("update users set dnd_tip_seen=true where id=%s", (keep,))
        moved = {f: d[f] for f in IDENTITIES if d[f] and not k[f]}
        # Язык: свой выбор keep важнее; язык Telegram — вместе с Telegram
        moved.update({f: d[f] for f in ("lang", "tg_lang") if d[f] and not k[f] and (f == "lang" or "tg_id" in moved)})
        c.execute("delete from merge_offers where keep_uid=%s or drop_uid=%s", (drop, drop))
        c.execute("delete from users where id=%s", (drop,))  # освобождает уникальные tg_id/email/google_sub
        for f, v in moved.items():
            c.execute(f"update users set {f}=%s where id=%s", (v, keep))
    log.info("merged account %s into %s", drop, keep)


def account_stats(uid: int) -> dict:
    return row("select (select count(*) from items where user_id=%s and status<>'trash') items, "
               "(select count(*) from projects where user_id=%s and status='active') projects", (uid, uid))


def link_identity(uid: int, field: str, value, auto_merge: bool = True) -> dict:
    """Привязать способ входа к uid. {"ok": True} — готово; иначе — предложение объединить аккаунты.
    Если свой аккаунт ещё пустой и ничего не теряется, просто переезжаем в тот, где уже есть данные —
    кроме auto_merge=False (привязка по ссылке в бота, где подтверждает не тот, кто в браузере)."""
    other = attach(uid, field, value)
    if other is None:
        return {"ok": True}
    me_, them = row("select * from users where id=%s", (uid,)), row("select * from users where id=%s", (other,))
    if auto_merge and not has_data(uid) and not any(me_[f] and them[f] for f in IDENTITIES):
        merge_accounts(other, uid)
        return {"ok": True}
    tok = secrets.token_urlsafe(16)
    now = int(time.time())
    run("delete from merge_offers where expires<%s", (now,))
    run("insert into merge_offers(token,keep_uid,drop_uid,field,value,expires) values(%s,%s,%s,%s,%s,%s)",
        (tok, uid, other, field, str(value), now + 600))
    return {"ok": False, "merge": tok, **account_stats(other)}


def merge_apply(token: str, keep_uid: int) -> bool:
    """Подтверждение объединения. Подтверждает только тот, кто его начал (keep)."""
    o = row("select * from merge_offers where token=%s and expires>%s", (token, int(time.time())))
    if not o or o["keep_uid"] != keep_uid:
        return False
    run("delete from merge_offers where token=%s", (token,))
    merge_accounts(o["keep_uid"], o["drop_uid"])
    value = int(o["value"]) if o["field"] == "tg_id" else o["value"]
    run(f"update users set {o['field']}=%s where id=%s", (value, o["keep_uid"]))  # тот способ, ради которого всё
    return True


def merge_text(offer: dict, what: str, lang: str) -> str:
    return tr(lang, "merge_offer", what=what, items=offer["items"], projects=offer["projects"])


def email_user(email: str) -> int:
    u = row("select id from users where email=%s", (email,))
    if u:
        return u["id"]
    return run("insert into users(email,name,created) values(%s,%s,%s) returning id",
               (email, email.split("@")[0], int(time.time())))


def google_user(sub: str, email: str, name: str) -> int:
    u = row("select id from users where google_sub=%s", (sub,)) or row("select id from users where email=%s", (email,))
    if u:
        run("update users set google_sub=%s where id=%s", (sub, u["id"]))
        return u["id"]
    return run("insert into users(google_sub,email,name,created) values(%s,%s,%s,%s) returning id",
               (sub, email, name or email.split("@")[0], int(time.time())))


def google_verify(credential: str) -> dict | None:
    """Проверка ID-токена Sign in with Google: подпись и срок проверяет tokeninfo, остальное — мы."""
    try:
        r = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential}, timeout=10)
    except httpx.HTTPError as e:
        log.warning("google tokeninfo failed: %s", e)
        return None
    d = r.json() if r.status_code == 200 else {}
    if (d.get("aud") != GOOGLE_CLIENT_ID or d.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or str(d.get("email_verified")).lower() != "true" or not d.get("email")):
        return None
    return d


def code_hash(email: str, code: str) -> str:
    return hashlib.sha256(f"{email}:{code}".encode()).hexdigest()


def send_email(to: str, subject: str, body: str):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = EMAIL_FROM, to, subject
    m.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASSWORD)
        s.send_message(m)


def send_code(email: str, rate_key: str, lang: str = "ru"):
    """Одноразовый код на почту (письмо — на языке lang). Кулдаун минута на адрес; лимиты писем на адрес
    и на отправителя rate_key («ip:…» или «tg:…») — см. SENDER_SENDS, EMAIL_SENDS."""
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise AuthError(400, "bad_email")
    if not (SMTP_PASSWORD or DEV):
        raise AuthError(400, "email_off")
    now = int(time.time())
    if limit_count("fail:" + email, DAY) >= EMAIL_FAILS:
        raise AuthError(429, "code_locked")  # новый код всё равно не примем — и письмо не шлём
    prev = row("select sent from email_codes where email=%s", (email,))
    if prev and prev["sent"] > now - 60:
        raise AuthError(429, "code_cooldown")
    for (limit, window), key in zip(SENDER_SENDS, ("send:", "send-day:")):
        if limit_hit(key + rate_key, window) > limit:
            raise AuthError(429, "too_many" if window < DAY else "too_many_day")
    if limit_hit("mail-day:" + email, DAY) > EMAIL_SENDS:
        raise AuthError(429, "too_many_day")
    sent = limit_hit("mail-all", DAY)
    if sent > EMAIL_DAILY_CAP:
        if sent == EMAIL_DAILY_CAP + 1:  # алерт один раз за окно, а не на каждую попытку
            log.error("email: достигнут суточный потолок писем (%s), вход по почте закрыт до конца окна", EMAIL_DAILY_CAP)
        raise AuthError(503, "email_busy")
    if sent == EMAIL_DAILY_CAP * 8 // 10:
        log.error("email: отправлено %s писем за сутки — 80%% потолка %s", sent, EMAIL_DAILY_CAP)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    run("delete from email_codes where expires<%s", (now,))
    run("delete from auth_limits where since<%s", (now - DAY,))
    # Новый код — новые CODE_TRIES попыток; суточный бюджет адреса (fail:…) при этом не обнуляется
    run("insert into email_codes(email,code_hash,expires,attempts,sent) values(%s,%s,%s,0,%s) "
        "on conflict(email) do update set code_hash=excluded.code_hash, expires=excluded.expires, "
        "attempts=0, sent=excluded.sent", (email, code_hash(email, code), now + 600, now))
    if not SMTP_PASSWORD:
        log.warning("DEV: код входа для %s — %s", email, code)
        return
    try:
        send_email(email, tr(lang, "mail_subject", code=code), tr(lang, "mail_body", code=code))
    except (smtplib.SMTPException, OSError) as e:
        # Без адреса и текста ошибки: SMTPRecipientsRefused и ответы сервера содержат адрес получателя (GTD-10)
        log.warning("smtp failed: %s %s", type(e).__name__, getattr(e, "smtp_code", ""))
        run("delete from email_codes where email=%s", (email,))
        raise AuthError(502, "smtp_fail")


def check_code(email: str, code: str, rate_key: str):
    """Сверяет код. Каждый шаг — атомарный запрос, так что параллельные догадки не обходят лимиты:
    не больше CODE_TRIES попыток на код, EMAIL_FAILS неверных на адрес за сутки (потом вход по коду на адрес
    закрыт), SENDER_GUESSES проверок от отправителя. Верный код одноразовый."""
    now = int(time.time())
    limit, window = SENDER_GUESSES
    if limit_hit("guess:" + rate_key, window) > limit:
        raise AuthError(429, "too_many")
    # Попытка засчитывается до сравнения и только если она ещё есть: update … where attempts<N returning
    r = row("update email_codes set attempts=attempts+1 where email=%s and expires>%s and attempts<%s "
            "returning code_hash", (email, now, CODE_TRIES))
    if not r:
        raise AuthError(429, "code_locked") if limit_count("fail:" + email, DAY) >= EMAIL_FAILS \
            else AuthError(400, "code_expired")
    # Бюджет адреса тоже резервируем до сравнения: сравнений не больше EMAIL_FAILS, сколько бы их ни шло разом
    fails = limit_hit("fail:" + email, DAY)
    if fails > EMAIL_FAILS:
        run("delete from email_codes where email=%s", (email,))
        raise AuthError(429, "code_locked")
    if not hmac.compare_digest(r["code_hash"], code_hash(email, code)):
        if fails >= EMAIL_FAILS:
            run("delete from email_codes where email=%s", (email,))
            raise AuthError(429, "code_locked")
        raise AuthError(400, "code_wrong")
    run("update auth_limits set n=n-1 where key=%s and n>0", ("fail:" + email,))  # верный код — не неудача
    # Удаляем именно этот код: из двух одновременных верных попыток войдёт одна
    if not run("delete from email_codes where email=%s and code_hash=%s returning 1", (email, r["code_hash"])):
        raise AuthError(400, "code_expired")


def link_response(res: dict, what: str, lang: str):
    """what — ключ TEXTS: какой способ входа уже у другого аккаунта."""
    if res["ok"]:
        return {"ok": True}
    return JSONResponse({**res, "detail": merge_text(res, tr(lang, what), lang)}, status_code=409)


def auth_fail(e: AuthError, request: Request):
    return HTTPException(e.status, e.text(req_lang(request)))


@app.post("/api/auth/google")
def auth_google(body: dict, request: Request):
    if not GOOGLE_CLIENT_ID:
        raise auth_fail(AuthError(400, "google_off"), request)
    d = google_verify(body.get("credential") or "")
    if not d:
        raise auth_fail(AuthError(400, "google_fail"), request)
    email = d["email"].lower()
    uid = session_user(request) if body.get("link") else None
    if uid:
        res = link_identity(uid, "google_sub", d["sub"])
        if res["ok"]:
            uid = session_user(request)  # после переезда сессия уже в другом аккаунте
            if not row("select email from users where id=%s", (uid,))["email"]:
                attach(uid, "email", email)
        return link_response(res, "what_google", req_lang(request))
    return set_session(JSONResponse({"ok": True}), google_user(d["sub"], email, d.get("name", "")))


@app.post("/api/auth/email/start")
def auth_email_start(body: dict, request: Request):
    try:
        send_code((body.get("email") or "").strip().lower(), "ip:" + ip_key(client_ip(request)), req_lang(request))
    except AuthError as e:
        raise auth_fail(e, request)
    return {"ok": True}


@app.post("/api/auth/email/verify")
def auth_email_verify(body: dict, request: Request):
    email = (body.get("email") or "").strip().lower()
    try:
        check_code(email, (body.get("code") or "").strip(), "ip:" + ip_key(client_ip(request)))
    except AuthError as e:
        raise auth_fail(e, request)
    uid = session_user(request) if body.get("link") else None
    if uid:
        return link_response(link_identity(uid, "email", email), "what_email", req_lang(request))
    return set_session(JSONResponse({"ok": True}), email_user(email))


@app.post("/api/auth/merge")
def auth_merge(body: dict, request: Request, uid: int = Depends(current_user)):
    try:
        ok = merge_apply(body.get("token") or "", uid)
    except AuthError as e:
        raise auth_fail(e, request)
    if not ok:
        raise auth_fail(AuthError(400, "merge_stale"), request)
    return {"ok": True}


# Вход через бота по ссылке (GTD-3). Браузер, начавший вход, получает cookie tgl (в базе — её хеш): забрать
# сессию опросом может только он, даже если nonce из ссылки попал к кому-то ещё
TG_COOKIE = "tgl"
TG_BROWSER_RE = re.compile(r"[A-Za-z0-9_-]{22}")  # secrets.token_urlsafe(16)
TG_STARTS = (20, 600)  # начатых входов через бота от одного IP за 10 минут


def device_label(ua: str) -> str:
    """«Chrome, macOS» из User-Agent — для текста подтверждения в боте. Сам User-Agent не храним."""
    ua = ua or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("YaBrowser", "Yandex Browser"),
                                             ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("CriOS", "Chrome"),
                                             ("Safari/", "Safari")) if key in ua), "")
    system = next((name for key, name in (("iPhone", "iOS"), ("iPad", "iPadOS"), ("Android", "Android"),
                                            ("Windows", "Windows"), ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"),
                                            ("Linux", "Linux")) if key in ua), "")
    return ", ".join(x for x in (browser, system) if x)


@app.post("/api/auth/tg/start")
def auth_tg_start(body: dict, request: Request):
    if not (TOKEN and BOT_USERNAME):
        raise auth_fail(AuthError(400, "tg_off"), request)
    ip = client_ip(request)
    limit, window = TG_STARTS
    if limit_hit("tg-start:" + ip_key(ip), window) > limit:
        raise auth_fail(AuthError(429, "too_many"), request)
    nonce, code = secrets.token_urlsafe(16), 10 + secrets.randbelow(90)
    now = int(time.time())
    run("delete from tg_logins where expires<%s", (now,))
    link_uid = session_user(request) if body.get("link") else None
    # Свою прежнюю cookie браузер получает обратно, только если она того же вида, что выдаём мы (SERBITO-628):
    # чужое значение в Set-Cookie не повторяем — выдаём новое
    browser = request.cookies.get(TG_COOKIE, "")
    browser = browser if TG_BROWSER_RE.fullmatch(browser) else secrets.token_urlsafe(16)
    run("insert into tg_logins(nonce,link_user_id,expires,code,ip,ua,browser) values(%s,%s,%s,%s,%s,%s,%s)",
        (nonce, link_uid, now + 600, code, ip, device_label(request.headers.get("user-agent", "")), token_hash(browser)))
    resp = JSONResponse({"nonce": nonce, "code": code, "url": f"https://t.me/{BOT_USERNAME}?start={nonce}"})
    resp.set_cookie(TG_COOKIE, browser, max_age=600, path="/api/auth/tg", httponly=True, samesite="strict",
                    secure=COOKIE_SECURE)
    return resp


# ── Telegram Login Widget (SERBITO-292): вход в один клик на сайте. Данные приходят от браузера, поэтому верим
# им только после проверки подписи: https://core.telegram.org/widgets/login#checking-authorization
# Подпись виджета старше 10 минут не принимаем, и каждую — только раз (GTD-11): перехваченный payload не повторить
TG_WIDGET_MAX_AGE = 10 * 60
TG_WIDGET_SKEW = 5 * 60  # часы Telegram могут чуть убегать вперёд наших


def tg_widget_verify(data) -> dict:
    """Проверяет payload виджета: data-check-string — отсортированные строки key=value без hash, подпись —
    HMAC-SHA256 с ключом SHA256(токена бота). Возвращает {"id", "first_name"}; иначе AuthError."""
    if not TOKEN or not isinstance(data, dict):
        raise AuthError(400, "tg_widget_fail")
    got = data.get("hash")
    fields = {k: v for k, v in data.items() if k != "hash"}
    # Виджет присылает строки и числа; прочее (null, списки, bool) в его ответе не бывает
    if not isinstance(got, str) or not got or any(
            isinstance(v, bool) or not isinstance(v, (str, int)) for v in fields.values()):
        raise AuthError(400, "tg_widget_fail")
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    want = hmac.new(hashlib.sha256(TOKEN.encode()).digest(), check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want.encode(), got.encode()):
        raise AuthError(400, "tg_widget_fail")
    try:
        tg_id, auth_date = int(fields["id"]), int(fields["auth_date"])
    except (KeyError, ValueError):
        raise AuthError(400, "tg_widget_fail")
    now = time.time()
    if not now - TG_WIDGET_MAX_AGE <= auth_date <= now + TG_WIDGET_SKEW:
        raise AuthError(400, "tg_widget_stale")
    # Одноразовость: подпись уже видели в пределах срока её жизни — это повтор
    if limit_hit("tg-widget:" + got, TG_WIDGET_MAX_AGE + TG_WIDGET_SKEW) > 1:
        raise AuthError(400, "tg_widget_stale")
    return {"id": tg_id, "first_name": str(fields.get("first_name", ""))}


@app.post("/api/auth/tg/widget")
def auth_tg_widget(body: dict, request: Request):
    """Вход или привязка через виджет — те же пути, что у подтверждения в боте (tg_login_confirm)."""
    if not TOKEN:
        raise auth_fail(AuthError(400, "tg_off"), request)
    try:
        d = tg_widget_verify(body.get("auth"))
    except AuthError as e:
        raise auth_fail(e, request)
    uid = session_user(request) if body.get("link") else None
    if uid:
        return link_response(link_identity(uid, "tg_id", d["id"]), "what_tg", req_lang(request))
    return set_session(JSONResponse({"ok": True}), tg_user(d["id"], d["first_name"])["id"])


@app.post("/api/auth/tg/poll")
def auth_tg_poll(body: dict, request: Request):
    """Опрос страницы, ждущей подтверждения в боте. nonce — в теле, а не в адресе: не оседает в журналах запросов.
    Чужой браузер (нет cookie tgl, с которой начинали) видит «устарело», как и несуществующий nonce."""
    nonce, browser = str(body.get("nonce") or ""), request.cookies.get(TG_COOKIE, "")
    r = row("select * from tg_logins where nonce=%s", (nonce,))
    if not r or r["expires"] < time.time() or not browser or not hmac.compare_digest(r["browser"] or "", token_hash(browser)):
        return {"status": "expired"}
    if r["status"] in ("pending", "busy"):
        return {"status": "pending"}
    run("delete from tg_logins where nonce=%s", (nonce,))
    if r["status"] == "denied":
        return {"status": "denied"}
    if r["status"] == "merge":
        o = row("select drop_uid from merge_offers where token=%s", (r["merge"],))
        if not o:
            return {"status": "expired"}
        stats = account_stats(o["drop_uid"])
        lang = req_lang(request)
        return {"status": "merge", "merge": r["merge"], **stats, "detail": merge_text(stats, tr(lang, "what_tg"), lang)}
    if r["status"] != "ok" or r["link_user_id"]:
        return {"status": r["status"]}
    return set_session(JSONResponse({"status": "ok"}), r["user_id"])


UNDO_CHOICES = (5, 10, 30)


@app.get("/api/me")
def me(uid: int = Depends(current_user)):
    u = row("select name, email, tg_id, google_sub, undo_seconds, lang, dnd_tip_seen from users where id=%s", (uid,))
    n = row("select count(*) n from user_sessions where user_id=%s and seen>%s", (uid, int(time.time()) - SESSION_TTL))["n"]
    return {"name": u["name"], "email": u["email"], "tg": bool(u["tg_id"]), "google": bool(u["google_sub"]),
            "undo_seconds": u["undo_seconds"], "lang": u["lang"], "admin": uid in ADMIN_USER_IDS, "sessions": n,
            "dnd_tip_seen": u["dnd_tip_seen"]}


@app.get("/api/admin/stats")
def admin_stats(uid: int = Depends(current_user)):
    """Сколько людей пользуется GTD. Только агрегаты: ни названий задач, ни почт, ни имён, ни id.
    Не владельцу — 404, будто эндпоинта нет."""
    if uid not in ADMIN_USER_IDS:
        raise HTTPException(404)
    today = datetime.now(TZ).date()

    def one(sql, *a):
        return row(sql, a)["n"]

    def active(days):
        return one("select count(distinct user_id) n from activity where day > %s", today - timedelta(days=days))

    def since(days):
        return int((datetime.now(TZ) - timedelta(days=days)).timestamp())

    daily = {r["day"]: r for r in rows(
        "select day, count(distinct user_id) users, sum(actions) actions from activity where day > %s group by day",
        (today - timedelta(days=30),))}
    return {
        "users": {"total": one("select count(*) n from users"),
                  "new_7d": one("select count(*) n from users where created >= %s", since(7)),
                  "new_30d": one("select count(*) n from users where created >= %s", since(30)),
                  "with_email": one("select count(*) n from users where email is not null"),
                  "with_google": one("select count(*) n from users where google_sub is not null"),
                  "with_telegram": one("select count(*) n from users where tg_id is not null and tg_id <> 0")},
        "active": {"day": active(1), "week": active(7), "month": active(30),
                   "web_30d": one("select count(distinct user_id) n from activity where day > %s and channel='web'",
                                  today - timedelta(days=30)),
                   "telegram_30d": one("select count(distinct user_id) n from activity where day > %s "
                                       "and channel='telegram'", today - timedelta(days=30))},
        # MCP (SERBITO-465): гипотеза плана OAuth (docs/plans/2026-10-03-mcp-oauth.md) — большинство приходит
        # через claude.ai (OAuth), а не Claude Code (личный токен). Опровергнута, если подключений OAuth меньше токенов
        "mcp": {"users_7d": one("select count(distinct user_id) n from activity where day > %s and channel='mcp'",
                                today - timedelta(days=7)),
                "oauth_connections": one("select count(*) n from oauth_grants"),
                "api_tokens": one("select count(*) n from api_tokens")},
        # Разбор Inbox по шагам (SERBITO-603): сколько заходов за 30 дней и сколько задач в них разобрано
        "process": row("select count(*) runs, coalesce(sum(items), 0) items from process_runs where started >= %s",
                       (since(30),)),
        "tasks": {"total": one("select count(*) n from items"),
                  "created_7d": one("select count(*) n from items where created >= %s", since(7)),
                  "created_30d": one("select count(*) n from items where created >= %s", since(30))},
        "daily": [{"day": str(d), "users": daily[d]["users"] if d in daily else 0,
                   "actions": int(daily[d]["actions"]) if d in daily else 0}
                  for d in (today - timedelta(days=i) for i in range(29, -1, -1))],
    }


@app.patch("/api/me")
def patch_me(body: dict, uid: int = Depends(current_user)):
    """Настройки пользователя: время на «Отменить» — 5, 10 или 30 секунд; скрыть чек-лист первого запуска;
    подсказка о перестановке задач показана (SERBITO-390); язык интерфейса — ru, en или null (авто: сайт — по
    браузеру, бот — по Telegram)."""
    if "undo_seconds" in body:
        if body["undo_seconds"] not in UNDO_CHOICES:
            raise HTTPException(400, "undo_seconds: 5, 10 или 30")
        run("update users set undo_seconds=%s where id=%s", (body["undo_seconds"], uid))
    if "checklist_hidden" in body:
        if not isinstance(body["checklist_hidden"], bool):
            raise HTTPException(400, "checklist_hidden: true или false")
        run("update users set checklist_hidden=%s where id=%s", (body["checklist_hidden"], uid))
    if "dnd_tip_seen" in body:
        if not isinstance(body["dnd_tip_seen"], bool):
            raise HTTPException(400, "dnd_tip_seen: true или false")
        run("update users set dnd_tip_seen=%s where id=%s", (body["dnd_tip_seen"], uid))
    if "lang" in body:
        if body["lang"] is not None and body["lang"] not in LANGS:
            raise HTTPException(400, "lang: ru, en или null")
        run("update users set lang=%s where id=%s", (body["lang"], uid))
    return me(uid)


# Страницы входа по ссылке: не кешировать, адрес с токеном не отдавать в Referer
AUTH_HEADERS = {"X-Robots-Tag": "noindex", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def auth_stale_page(request: Request, lang: str) -> HTMLResponse:
    """Ссылку открывают в браузере из Telegram — страница с выходом, а не сырой JSON."""
    page = pages.auth_stale(known_lang(lang) or req_lang(request), BOT_USERNAME)
    return HTMLResponse(page, status_code=400, headers=AUTH_HEADERS)


@app.get("/auth")
def auth(t: str, request: Request, lang: str = ""):
    """Ссылка входа из /login в боте. Сама ссылка не входит (SERBITO-360, GTD-7): иначе чужую ссылку можно
    подсунуть, и человек незаметно окажется в аккаунте злоумышленника и будет записывать задачи ему. Страница
    показывает, в чей аккаунт вход, и входит только по кнопке (POST). Заодно превью ссылок и префетч не сжигают
    одноразовый токен."""
    r = row("select user_id, token from login_tokens where token=%s and expires>%s", (t, int(time.time())))
    if not r:
        return auth_stale_page(request, lang)
    cur = session_user(request)
    link_lang = known_lang(lang)
    page_lang = link_lang or req_lang(request, r["user_id"])
    # В форму — токен из базы, а не строка из адреса (SERBITO-628): они равны, но в HTML идёт только своё
    return HTMLResponse(pages.auth_confirm(page_lang, account_label(r["user_id"]), r["token"], link_lang,
                                           account_label(cur) if cur and cur != r["user_id"] else ""),
                        headers=AUTH_HEADERS)


@app.post("/auth")
async def auth_confirm(request: Request):
    """Кнопка «Войти» со страницы /auth: форма со своей страницы (чужой Origin отбивает Guard)."""
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    t, lang = form.get("t", [""])[0], form.get("lang", [""])[0]
    uid = run("delete from login_tokens where token=%s and expires>%s returning user_id", (t, int(time.time())))
    if not uid:
        return auth_stale_page(request, lang)
    chosen = row("select lang from users where id=%s", (uid,))["lang"] or lang
    return set_session(RedirectResponse("/en/" if chosen == "en" else "/", status_code=303), uid)


@app.get("/dev-login")
def dev_login():
    if not DEV:
        raise HTTPException(404)
    u = row("select id from users limit 1")
    uid = u["id"] if u else run("insert into users(tg_id,name,created) values(0,'dev',%s) returning id", (int(time.time()),))
    return start_session(uid)


@app.get("/api/config")
def config(request: Request):
    # user — чтобы фронт сразу знал, показывать ли вход, без заведомого 401 на /api/counts;
    # lang — язык браузера по его Accept-Language (SPA шлёт этот запрос без своего заголовка): «Авто» на сайте
    return {"bot": BOT_USERNAME if TOKEN else "", "dev": DEV, "google": GOOGLE_CLIENT_ID,
            "picker": {"key": GOOGLE_API_KEY, "app": GOOGLE_APP_ID}
            if GOOGLE_CLIENT_ID and GOOGLE_API_KEY and GOOGLE_APP_ID else None,
            "email": bool(SMTP_PASSWORD or DEV), "user": bool(session_user(request)),
            "lang": pages.pick_lang(request.headers.get("accept-language")),
            "version": pages.VERSION_LABEL}  # работающая версия — в меню рядом с «Что нового» (SERBITO-329)


@app.post("/tg/webhook")
async def tg_webhook(request: Request):
    """Апдейты от Telegram. Проверяем секретный заголовок, который задали в setWebhook."""
    got = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not TOKEN or not hmac.compare_digest(got, webhook_secret()):
        raise HTTPException(403)
    await dispatch(await request.json())
    return {"ok": True}


class CachedCerts:
    """Транспорт google-auth для verify_oauth2_token: публичные ключи Google живут в памяти час, а не качаются
    на каждый вызов будильника. Google публикует новый ключ задолго до того, как начнёт им подписывать."""
    TTL = 3600

    def __init__(self, inner=None):
        self.inner, self.cache = inner, {}

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kw):
        if self.inner is None:  # requests и google-auth грузим при первом вызове: холодный старт не платит
            import google.auth.transport.requests
            self.inner = google.auth.transport.requests.Request()
        if method != "GET" or body is not None:
            return self.inner(url, method=method, body=body, headers=headers, timeout=timeout, **kw)
        hit = self.cache.get(url)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        r = self.inner(url, method=method, headers=headers, timeout=timeout or 10, **kw)
        if r.status == 200:
            self.cache[url] = (time.monotonic() + self.TTL, r)
        return r


CRON_CERTS = CachedCerts()


def cron_oidc_error(token: str) -> str | None:
    """None — ID-токен выписан Google нашему scheduler-invoker для этого сервиса; иначе причина отказа."""
    if not CRON_OIDC_EMAIL or not CRON_OIDC_AUDIENCES:
        return "OIDC not configured"
    if token.count(".") != 2:
        return "not a JWT"
    if token.endswith(".SIGNATURE_REMOVED_BY_GOOGLE"):  # Cloud Run сам проверил и срезал подпись — нам не проверить
        return "signature removed by Cloud Run"
    import google.auth.exceptions
    from google.oauth2 import id_token
    try:  # подпись, срок и издателя проверяет google-auth, остальное — мы
        claims = id_token.verify_oauth2_token(token, CRON_CERTS, audience=None, clock_skew_in_seconds=10)
    except (ValueError, google.auth.exceptions.GoogleAuthError) as e:
        return f"invalid ID token ({type(e).__name__})"
    if str(claims.get("aud") or "").rstrip("/") not in CRON_OIDC_AUDIENCES:
        return "wrong audience"
    if claims.get("email") != CRON_OIDC_EMAIL or claims.get("email_verified") is not True:
        return "wrong service account"
    return None


async def cron_authorized(request: Request) -> bool:
    """Будильник пришёл от нашего Cloud Scheduler: OIDC ID-токен или (пока не выключен) старый секрет."""
    got = request.headers.get("x-cron-secret", "")
    if got and CRON_SECRET_ENABLED and CRON_SECRET and hmac.compare_digest(got, CRON_SECRET):
        return True
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return False
    # Ключи Google качаются раз в час, но синхронно — не держим event loop
    reason = await asyncio.to_thread(cron_oidc_error, token.strip())
    if reason:
        log.warning("cron call rejected: %s", reason)
    return reason is None


@app.post("/csp-report", include_in_schema=False)
async def csp_report(request: Request):
    """Отчёт CSP от браузера: шум отбрасываем, остальное — в Sentry (GTD-2). IP посетителя не пересылаем.
    Всегда 204: браузеру ответ не нужен, а боту незачем знать, что отсеялось."""
    target = sentry_csp_uri()
    if not target or int(request.headers.get("content-length") or 0) > CSP_REPORT_MAX:
        return Response(status_code=204)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > CSP_REPORT_MAX:
            return Response(status_code=204)
    try:
        report = json.loads(body).get("csp-report")
    except (ValueError, AttributeError):
        return Response(status_code=204)
    ua = request.headers.get("user-agent", "")
    if not isinstance(report, dict) or csp_noise(report, ua):
        return Response(status_code=204)
    try:
        await _client.post(target, content=body, timeout=5,
                           headers={"content-type": "application/csp-report", "user-agent": ua})
    except httpx.HTTPError as e:
        log.warning("csp report forward failed: %s", type(e).__name__)
    return Response(status_code=204)


@app.post("/tasks/reminders")
async def cron_reminders(request: Request):
    """Будильник от Cloud Scheduler (раз в 10 минут): рассылает наступившие напоминания."""
    if not await cron_authorized(request):
        raise HTTPException(403)
    return {"sent": await send_due_reminders()}


STARTED = str(time.time())


@app.get("/api/dev/version")
def dev_version():
    """Только локально (DEV): версия кода для live reload. Меняется, когда сервер перезапустился
    после правки .py (--reload) или поменялся файл в static/ — страница сама обновится."""
    if not DEV:
        raise HTTPException(404)
    static = os.path.join(os.path.dirname(__file__), "static")
    newest = max(os.path.getmtime(os.path.join(static, f)) for f in os.listdir(static))
    return {"v": f"{STARTED}:{newest}"}


@app.get("/api/contexts")
def list_contexts(uid: int = Depends(current_user)):
    """Контексты пользователя для подсказок @ — самые частые первыми. Задача с несколькими контекстами
    считается в каждом из них (SERBITO-423)."""
    return [r["c"] for r in rows(
        "select c, count(*) n from items i, unnest(i.contexts) c where i.user_id=%s "
        "and i.status not in ('trash','archived') group by c order by n desc, c", (uid,))]


# Открытые задачи контекста (SERBITO-647): страница /c/<имя> и счётчики в разделе «Контексты». Справка (reference) —
# не задача, выполненные, корзина и архив — не открытые
CTX_OPEN = ("inbox", "next", "waiting", "someday")


def context_counts(uid: int) -> dict[str, int]:
    """Сколько открытых задач в каждом контексте; контекста без открытых задач в ответе нет."""
    return {r["c"]: r["n"] for r in rows(
        "select c, count(*) n from items i, unnest(i.contexts) c where i.user_id=%s and i.status = any(%s) "
        "group by c", (uid, list(CTX_OPEN)))}


def one_context(value) -> str:
    """Имя одного контекста из адреса или тела запроса: «@Дом» -> «дом». Пусто, несколько слов — 400."""
    try:
        cs = norm_contexts(value) if isinstance(value, str) else None
    except ValueError:
        cs = None
    if not cs or len(cs) != 1:
        raise HTTPException(400, "bad context")
    return cs[0]


@app.get("/api/contexts/open")
def list_open_contexts(uid: int = Depends(current_user)):
    """Раздел «Контексты» (SERBITO-647): [{name, open}] — где больше открытых задач, выше, при равенстве — по имени.
    Порядок имён — в Python: сравнение строк в Postgres зависит от локали базы."""
    return [{"name": c, "open": n} for c, n in sorted(context_counts(uid).items(), key=lambda x: (-x[1], x[0]))]


# ── Недавние (SERBITO-647): последние открытые страницы проектов и контекстов, в боковом меню. Пишет фронт при
# каждом открытии такой страницы; повтор поднимает наверх. Мёртвые (проект в архиве, у контекста нет открытых задач)
# хранятся, но не показываются: проект вернули из архива — он снова в списке. Удалили проект — строку удаляет
# delete_project
RECENT_KEEP = 10  # строк на пользователя
RECENT_SHOW = 5   # ссылок в меню
RECENT_KINDS = ("project", "context")
RECENT_TRIM = ("delete from user_recent where user_id=%s and (kind, key) not in (select kind, key from user_recent "
               "where user_id=%s order by seen desc, kind, key limit %s)")


def recent_list(uid: int) -> list[dict]:
    """До RECENT_SHOW живых недавних, свежие первыми: {kind: project, id, title} или {kind: context, name, open}."""
    rs = rows("select r.kind, r.key, p.id, p.title from user_recent r left join projects p on r.kind='project' "
              "and p.id::text=r.key and p.user_id=r.user_id and p.status='active' where r.user_id=%s "
              "order by r.seen desc, r.kind, r.key", (uid,))
    ctx = context_counts(uid) if any(r["kind"] == "context" for r in rs) else {}
    out = []
    for r in rs:
        if r["kind"] == "project" and r["id"]:
            out.append({"kind": "project", "id": r["id"], "title": r["title"]})
        elif r["kind"] == "context" and ctx.get(r["key"]):
            out.append({"kind": "context", "name": r["key"], "open": ctx[r["key"]]})
    return out[:RECENT_SHOW]


@app.get("/api/recent")
def get_recent(uid: int = Depends(current_user)):
    return recent_list(uid)


@app.post("/api/recent")
def add_recent(body: dict, uid: int = Depends(current_user)):
    """Открыли страницу: {kind: project, id} или {kind: context, name}. Чужой или несуществующий проект — 404.
    Ответ — обновлённый список, как GET."""
    kind = body.get("kind")
    if kind not in RECENT_KINDS:
        raise HTTPException(400, "kind: project или context")
    if kind == "project":
        pid = body.get("id")
        if type(pid) is not int:
            raise HTTPException(400, "id")
        key = str(project_get(uid, pid)["id"])
    else:
        key = one_context(body.get("name"))
    # seen — время в мс, но не меньше прошлого +1: два открытия в одну миллисекунду не встанут вровень
    with _pool.connection() as c, c.transaction():
        c.execute("insert into user_recent(user_id, kind, key, seen) select %s, %s, %s, greatest(%s, "
                  "coalesce(max(seen), 0) + 1) from user_recent where user_id=%s on conflict (user_id, kind, key) "
                  "do update set seen=excluded.seen", (uid, kind, key, int(time.time() * 1000), uid))
        c.execute(RECENT_TRIM, (uid, uid, RECENT_KEEP))
    return recent_list(uid)


@app.post("/api/logout")
def logout(request: Request):
    """Выход: сессия удаляется из базы, cookie — из браузера."""
    run("delete from user_sessions where token_hash=%s", (token_hash(request.cookies.get("sid", "")),))
    return clear_session(JSONResponse({"ok": True}))


@app.post("/api/logout/all")
def logout_all(uid: int = Depends(current_user)):
    """«Выйти на всех устройствах» в «Аккаунте» (GTD-5): все сессии аккаунта, включая эту."""
    run("delete from user_sessions where user_id=%s", (uid,))
    return clear_session(JSONResponse({"ok": True}))


# ── Личные API-токены (SERBITO-375): доступ AI-ассистентов к задачам по MCP (/mcp, mcp_server.py). Токен —
# случайная строка с префиксом gtd_; в базе только sha256, как у сессий, а сам токен показываем один раз. Создать,
# посмотреть и отозвать токены можно только из сессии на сайте: сам токен ими не управляет
API_TOKEN_PREFIX = "gtd_"
API_TOKENS_MAX = 20      # токенов на аккаунт
API_TOKEN_NAME_MAX = 60
API_TOKEN_TOUCH = 60     # отметку last_used пишем не чаще раза в минуту, а не на каждый запрос


def new_api_token() -> str:
    return API_TOKEN_PREFIX + secrets.token_urlsafe(32)


def api_token_user(raw: str) -> dict | None:
    """Чей это Bearer-токен: {id, user_id} или None. Заодно сдвигает отметку last_used."""
    if not raw.startswith(API_TOKEN_PREFIX):
        return None
    r = row("select id, user_id, last_used from api_tokens where token_hash=%s", (token_hash(raw),))
    if not r:
        return None
    now = int(time.time())
    if (r["last_used"] or 0) < now - API_TOKEN_TOUCH:
        run("update api_tokens set last_used=%s where id=%s", (now, r["id"]))
    return {"id": r["id"], "user_id": r["user_id"]}


@app.get("/api/tokens")
def list_tokens(uid: int = Depends(current_user)):
    """Токены аккаунта для «Аккаунта»: название и даты, без самих токенов — их в базе и нет."""
    return rows("select id, name, created, last_used from api_tokens where user_id=%s order by id", (uid,))


@app.post("/api/tokens")
def create_token(body: dict, request: Request, uid: int = Depends(current_user)):
    """Новый токен. Сам токен — только в этом ответе: в базу идёт его sha256."""
    name = body.get("name")
    name = name.strip()[:API_TOKEN_NAME_MAX] if isinstance(name, str) else ""
    if not name:
        raise HTTPException(400, tr(req_lang(request, uid), "token_name"))
    if row("select count(*) n from api_tokens where user_id=%s", (uid,))["n"] >= API_TOKENS_MAX:
        raise HTTPException(400, tr(req_lang(request, uid), "tokens_max", n=API_TOKENS_MAX))
    tok, now = new_api_token(), int(time.time())
    tid = run("insert into api_tokens(user_id,token_hash,name,created) values(%s,%s,%s,%s) returning id",
              (uid, token_hash(tok), name, now))
    log.info("api token %s created for user %s", tid, uid)
    return JSONResponse({"id": tid, "name": name, "created": now, "last_used": None, "token": tok},
                        headers={"Cache-Control": "no-store"})


@app.delete("/api/tokens/{tid}")
def revoke_token(tid: int, uid: int = Depends(current_user)):
    """Отзыв: строка удаляется, и следующий запрос с этим токеном получает 401."""
    if not run("delete from api_tokens where id=%s and user_id=%s returning id", (tid, uid)):
        raise HTTPException(404)
    log.info("api token %s revoked by user %s", tid, uid)
    return {"ok": True}


@app.get("/api/counts")
def counts(uid: int = Depends(current_user)):
    c = {r["status"]: r["n"] for r in rows(
        "select status, count(*) n from items where user_id=%s group by status", (uid,))}
    checklist = onboarding(uid, c)
    c["scheduled"] = row("select count(*) n from items where user_id=%s and remind_at is not null "
                         "and status not in ('done','trash','archived')", (uid,))["n"]
    c["projects"] = row("select count(*) n from projects where user_id=%s and status='active'", (uid,))["n"]
    c["archived_projects"] = row("select count(*) n from projects where user_id=%s and status='archived'", (uid,))["n"]
    c["contexts"] = len(context_counts(uid))  # контекстов с открытыми задачами — счётчик раздела (SERBITO-647)
    c["onboarding"] = checklist
    return c


def onboarding(uid: int, by_status: dict) -> dict:
    """Чек-лист первого запуска (SERBITO-258): пункты отмечаются сами по данным.
    capture — записано ≥3 задач за всё время (счётчик item_seq: удаление галочку не снимает);
    process — хотя бы одна задача не во Входящих (любой другой список, Готово и корзина тоже);
    telegram — к аккаунту привязан Telegram. hidden — карточку больше не показывать: закрыл
    крестиком или выполнил всё; запоминаем навсегда, чтобы она не вернулась, если пункт «откатится»."""
    u = row("select item_seq, tg_id, checklist_hidden from users where id=%s", (uid,))
    steps = {"capture": u["item_seq"] >= 3, "process": any(n for s, n in by_status.items() if s != "inbox"),
             "telegram": bool(u["tg_id"])}
    if all(steps.values()) and not u["checklist_hidden"]:
        run("update users set checklist_hidden=true where id=%s", (uid,))
    return {**steps, "hidden": u["checklist_hidden"] or all(steps.values())}


DUE_DAYS = 3  # «Скоро срок» на экране Inbox (SERBITO-326): сегодня и ещё три дня вперёд


def due_cutoff(now: datetime | None = None) -> int:
    """Граница «Скоро срок»: полночь в часовом поясе приложения (TZ) после третьего дня от сегодняшнего.
    Сегодня понедельник — попадает всё до конца четверга; просроченное — всегда."""
    day = (now or datetime.now(TZ)).astimezone(TZ).date() + timedelta(days=DUE_DAYS + 1)
    return int(datetime.combine(day, dtime(0), TZ).timestamp())


@app.get("/api/items")
def list_items(status: str = "inbox", project_id: int | None = None, done: bool = False, context: str | None = None,
               uid: int = Depends(current_user)):
    where, args = "i.user_id=%s", [uid]
    if context is not None:  # задачи одного контекста (SERBITO-647), «@Дом» и «дом» — одно и то же
        where += " and %s = any(i.contexts)"
        args.append(one_context(context))
    if status == "scheduled":
        where += " and i.remind_at is not null and i.status not in ('done','trash','archived')"
        order = "i.remind_at"
    elif status == "due":
        # remind_at — срок задачи. Сначала просроченные (самые давние выше), потом ближайшие
        where += " and i.remind_at is not null and i.remind_at < %s and i.status not in ('done','trash','archived')"
        args.append(due_cutoff())
        order = "i.remind_at, i.id"
    else:
        order = "i.completed_at desc" if status == "done" else "i.position nulls last, i.id"
        if status != "all":
            where += " and i.status=%s"
            args.append(status)
    if project_id:
        where += " and i.project_id=%s"
        args.append(project_id)
        if status == "all":  # экран проекта: без корзины; выполненные — только если он их показывает (done=1)
            where += " and i.status not in ('trash','done')" if not done else " and i.status<>'trash'"
            order = "i.ppos nulls last, i.id"  # свой порядок у проекта
    elif context is not None and status == "all":
        # Страница контекста: открытые задачи (CTX_OPEN) в порядке их списков, выполненные — если просят (done=1),
        # в конце, свежие первыми: лимит отрезает самые старые
        where += " and i.status = any(%s)"
        args.append([*CTX_OPEN, "done"] if done else list(CTX_OPEN))
        order = "i.status='done', i.completed_at desc nulls first, i.position nulls last, i.id"
    return rows(f"{ITEM_SQL} where {where} order by {order} limit 500", args)


@app.post("/api/capture")
def api_capture(body: dict, uid: int = Depends(current_user)):
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "empty")
    pid = body.get("project_id")  # записали на странице проекта — задача в нём (SERBITO-354)
    if pid is not None:
        if type(pid) is not int:
            raise HTTPException(400, "project_id")
        project_get(uid, pid)  # только свой: чужой — 404
    return capture(uid, text, "web", pid)


@app.patch("/api/items/{iid}")
def patch_item(iid: int, body: dict, uid: int = Depends(current_user)):
    return item_patch(uid, iid, body)


def item_patch(uid: int, iid: int, body: dict, channel: str = "web") -> dict:
    """Правка задачи: поля из body (title, notes, status, project_id, contexts, remind_at). Одна для карточки на
    сайте и для MCP (SERBITO-375). contexts — список или строка «@a @b», заменяет все контексты задачи; прежнее
    поле context (одна строка, "" или null — снять) тоже принимается (SERBITO-423). Чужая или несуществующая
    задача — 404."""
    cur = item_get(uid, iid)
    if not cur:
        raise HTTPException(404)
    track(uid, channel)
    if "context" in body and "contexts" not in body:
        body = {**body, "contexts": body["context"]}
    # Заголовок из карточки разбираем как строку захвата (SERBITO-298): #проект, @контекст и дата из
    # заголовка перекрывают значения полей, без токена — остаётся выбранное в полях. Только если заголовок
    # изменился: иначе повторное сохранение вернуло бы, например, снятое вручную напоминание («завтра»).
    title = body.get("title")
    if isinstance(title, str) and title.strip() and title.strip() != cur["title"]:
        p = parse_task(uid, title)
        body = {**body, **{k: v for k, v in p.items() if v is not None}}
    sets, args = [], []
    for k in ("title", "notes", "status", "project_id", "contexts", "remind_at"):
        if k not in body:
            continue
        v = body[k]
        if k == "status" and v == cur["status"] == "archived":
            continue  # карточку задачи из архива сохранили как есть: список у неё прежний
        if k == "status":
            if v not in STATUSES:
                raise HTTPException(400, "bad status")
            sets.append("completed_at=%s")
            args.append(int(time.time()) if v == "done" else None)
        if k == "remind_at":
            sets.append("reminded=0")
        if k == "contexts":
            try:
                v = norm_contexts(v)
            except ValueError:
                raise HTTPException(400, "bad contexts") from None
        if k == "project_id" and v and not row("select 1 from projects where id=%s and user_id=%s", (v, uid)):
            raise HTTPException(404, "project not found")
        # Перенос в другой список или проект — в конец его (SERBITO-328)
        if k == "status" and v != cur["status"]:
            sets.append(f"position={END_POS}")
            args += [uid, v]
        if k == "project_id" and v and v != cur["project_id"]:
            sets.append(f"ppos={END_PPOS}")
            args += [uid, v]
        sets.append(f"{k}=%s::text[]" if k == "contexts" else f"{k}=%s")
        args.append(v or None if k in ("project_id", "remind_at") else v)
    if sets:
        run(f"update items set {', '.join(sets)} where id=%s and user_id=%s", (*args, iid, uid))
    it = item_get(uid, iid)
    # Последняя задача проекта ушла в Готово или корзину — предложить убрать проект в архив (SERBITO-602)
    if body.get("status") in ("done", "trash") and cur["status"] not in ("done", "trash"):
        offer = archive_offer(uid, cur["project_id"])
        if offer:
            it["archive_offer"] = offer
    return it


# Ссылка на Google-документ в заголовке (gtd #85): голый URL — не внутри [название](url). Хвост ссылки — до пробела
GOOGLE_DOC_URL = re.compile(r"https://(?:docs|drive)\.google\.com/\S+")
BARE_GOOGLE_URL = re.compile(r"(?<!\S)https://(?:docs|drive)\.google\.com/\S+")  # после пробела: не из [..](url)
LINK_NAME_MAX = 200
OG_TITLE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.I)
DOC_TITLE_TTL, DOC_TITLE_MAX_BYTES, DOC_TITLES_PER_TASK = 3600, 512 * 1024, 3
_doc_titles: dict[str, tuple[float, str | None]] = {}  # url -> (когда спросили, название или None)


def clean_link_name(name: str) -> str:
    """[ ] ломают разметку ссылки, переводы строк — заголовок."""
    return " ".join(name.replace("[", "(").replace("]", ")").split())[:LINK_NAME_MAX]


def fetch_doc_title(url: str) -> str | None:
    """Название публичного Google-документа — из og:title его страницы, без входа. Приватный отвечает 401 или
    уводит на вход (accounts.google.com) — тогда None, и чип предложит «Подключить». Защита от SSRF: только
    https://docs|drive.google.com, без перенаправлений, 2 с и не больше 512 КБ. Ответ помним час: один и тот же
    URL спрашивают и при вставке в поле, и при сохранении."""
    if not GOOGLE_DOC_URL.fullmatch(url):
        return None
    hit = _doc_titles.get(url)
    if hit and time.time() - hit[0] < DOC_TITLE_TTL:
        return hit[1]
    name = None
    try:
        with httpx.stream("GET", url, timeout=2, follow_redirects=False,
                          headers={"User-Agent": "Mozilla/5.0 (compatible; SerbitoGTD)"}) as r:
            if r.status_code == 200:
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > DOC_TITLE_MAX_BYTES or OG_TITLE.search(body.decode("utf-8", "ignore")):
                        break
                m = OG_TITLE.search(body.decode("utf-8", "ignore"))
                name = clean_link_name(html.unescape(m.group(1))) if m else None
    except httpx.HTTPError as e:
        log.info("doc title %s: %s", url[:80], e)
        return None  # сбой сети не запоминаем: в следующий раз спросим снова
    if len(_doc_titles) > 1000:
        _doc_titles.clear()
    _doc_titles[url] = (time.time(), name or None)
    return name or None


def name_links(title: str) -> str:
    """Голые ссылки на публичные Google-документы в заголовке -> [название](url), не больше трёх на задачу.
    Точка в конце фразы — не часть ссылки."""
    seen = 0

    def named(m):
        nonlocal seen
        seen += 1
        url = m.group().rstrip(".,;:!?)")
        name = fetch_doc_title(url) if seen <= DOC_TITLES_PER_TASK and ")" not in url else None
        return f"[{name}]({url}){m.group()[len(url):]}" if name else m.group()
    return BARE_GOOGLE_URL.sub(named, title)


@app.post("/api/link-title")
def link_title(body: dict, uid: int = Depends(current_user)):
    """Название публичного Google-документа для поля ввода: браузер подставляет его сразу при вставке ссылки.
    URL — в теле, а не в адресе запроса: он не попадёт в логи. Приватный документ — name: null."""
    url = body.get("url")
    if not isinstance(url, str) or not GOOGLE_DOC_URL.fullmatch(url):
        raise HTTPException(400, "bad link")
    return {"name": fetch_doc_title(url)}


@app.post("/api/items/{iid}/link-name")
def link_name(iid: int, body: dict, uid: int = Depends(current_user)):
    """Подписать ссылку на Google-документ в заголовке его названием: url → [название](url). Название приходит из
    Google Picker в браузере. Заголовок не разбираем как строку захвата (parse_task): «#2026» или «завтра»
    в названии документа не должны стать проектом или напоминанием. Ссылки нет среди голых — 404."""
    cur = item_get(uid, iid)
    if not cur:
        raise HTTPException(404)
    url, name = body.get("url"), body.get("name")
    if not isinstance(url, str) or not GOOGLE_DOC_URL.fullmatch(url) or not isinstance(name, str):
        raise HTTPException(400, "bad link")
    name = clean_link_name(name)
    if not name or ")" in url:
        raise HTTPException(400, "bad link")
    bare = re.compile(r"(?<!\]\()" + re.escape(url) + r"(?!\S)")
    title, n = bare.subn(lambda _: f"[{name}]({url})", cur["title"], count=1)
    if not n:
        raise HTTPException(404, "link not found")
    track(uid, "web")
    run("update items set title=%s where id=%s and user_id=%s", (title, iid, uid))
    return item_get(uid, iid)


MOVE_SCOPES = {"list": ("position", "status"), "project": ("ppos", "project_id")}


def _between(prev, nxt, col):
    """Позиция между соседями: середина; у края — на 1024 дальше. None — места нет (зазор исчерпан,
    позиции совпали или соседи не по порядку): список надо перенумеровать."""
    a, b = prev and prev[col], nxt and nxt[col]
    if (prev and a is None) or (nxt and b is None):
        return None
    if prev and nxt:
        m = (a + b) / 2
        return m if a < m < b else None
    return b - 1024 if nxt else a + 1024


@app.post("/api/items/{iid}/move")
def move_item(iid: int, body: dict, uid: int = Depends(current_user)):
    """Ручной порядок (SERBITO-328): задачу поставили между prev (над ней) и next (под ней) — соседями на экране,
    в списке (scope=list) или в проекте (scope=project). Обычно меняется одна строка — позиция задачи.
    to=top|bottom (меню задачи, SERBITO-604) — в самый верх или низ всего списка или проекта, без соседей: экран
    может показывать не весь список (фильтр @контекста, «Скоро срок» на экране Inbox)."""
    scope, to = body.get("scope", "list"), body.get("to")
    if scope not in MOVE_SCOPES:
        raise HTTPException(400, "bad scope")
    if to is not None and (to not in ("top", "bottom") or body.get("prev") is not None or body.get("next") is not None):
        raise HTTPException(400, "bad to")
    col, key = MOVE_SCOPES[scope]
    it = item_get(uid, iid)
    if not it:
        raise HTTPException(404)
    if it[key] is None:
        raise HTTPException(400, "no project")
    if to:
        top = to == "top"
        edge = row(f"select {'min' if top else 'max'}({col}) v from items where user_id=%s and {key}=%s and id<>%s",
                   (uid, it[key], iid))["v"]
        if edge is None or (it[col] is not None and (it[col] < edge if top else it[col] > edge)):
            return it  # одна в списке или уже на краю
        track(uid, "web")
        run(f"update items set {col}=%s where id=%s and user_id=%s", (edge - 1024 if top else edge + 1024, iid, uid))
        return item_get(uid, iid)

    def neighbours():
        got = {}
        for side in ("prev", "next"):
            v = body.get(side)
            if v is None:
                continue
            if not isinstance(v, int) or v == iid:
                raise HTTPException(400, "bad " + side)
            n = item_get(uid, v)  # чужая задача не найдётся
            if not n:
                raise HTTPException(404)
            if n[key] != it[key]:
                raise HTTPException(400, "not in the same " + scope)
            got[side] = n
        return got.get("prev"), got.get("next")

    prev, nxt = neighbours()
    if not prev and not nxt:
        return it
    pos = _between(prev, nxt, col)
    if pos is None:  # редко: перенумеровать список с зазорами в текущем порядке и попробовать ещё раз
        run(f"update items i set {col} = x.rn * 1024 from (select id, row_number() over "
            f"(order by {col} nulls last, id) rn from items where user_id=%s and {key}=%s) x "
            "where i.id = x.id", (uid, it[key]))
        prev, nxt = neighbours()
        pos = _between(prev, nxt, col)
        if pos is None:  # соседи не по порядку — экран устарел
            raise HTTPException(409, "stale order")
    track(uid, "web")
    run(f"update items set {col}=%s where id=%s and user_id=%s", (pos, iid, uid))
    return item_get(uid, iid)


@app.delete("/api/items/{iid}")
def delete_item(iid: int, uid: int = Depends(current_user)):
    track(uid, "web")
    gone = row("delete from items where id=%s and user_id=%s returning project_id, status", (iid, uid))
    offer = gone and gone["status"] not in ("done", "trash") and archive_offer(uid, gone["project_id"])
    return {"ok": True, **({"archive_offer": offer} if offer else {})}


@app.get("/api/projects")
def list_projects(uid: int = Depends(current_user)):
    return rows(
        "select p.*, "
        "(select count(*) from items i where i.project_id=p.id and i.status in ('inbox','next','waiting')) open_count, "
        "(select count(*) from items i where i.project_id=p.id and i.status='next') next_count, "
        f"(select count(*) from items i where i.project_id=p.id and i.status not in {CLOSED}) active_count, "
        "(select count(*) from items i where i.project_id=p.id) total_count "
        "from projects p where p.user_id=%s and p.status='active' order by p.position nulls last, p.id", (uid,))


@app.post("/api/projects/{pid}/move")
def move_project(pid: int, body: dict, uid: int = Depends(current_user)):
    """Ручной порядок проектов (SERBITO-391): проект поставили между prev (над ним) и next (под ним) — соседями в
    списке проектов. Как у задач (move_item): обычно меняется одна строка."""
    p = project_get(uid, pid)  # чужой — 404

    def neighbours():
        got = {}
        for side in ("prev", "next"):
            v = body.get(side)
            if v is None:
                continue
            if not isinstance(v, int) or isinstance(v, bool) or v == pid:
                raise HTTPException(400, "bad " + side)
            got[side] = project_get(uid, v)
        return got.get("prev"), got.get("next")

    prev, nxt = neighbours()
    if not prev and not nxt:
        return p
    pos = _between(prev, nxt, "position")
    if pos is None:  # зазор исчерпан — перенумеровать в текущем порядке и попробовать ещё раз
        run("update projects p set position = x.rn * 1024 from (select id, row_number() over "
            "(order by position nulls last, id) rn from projects where user_id=%s) x where p.id = x.id", (uid,))
        prev, nxt = neighbours()
        pos = _between(prev, nxt, "position")
        if pos is None:
            raise HTTPException(409, "stale order")
    track(uid, "web")
    run("update projects set position=%s where id=%s and user_id=%s", (pos, pid, uid))
    return project_get(uid, pid)


@app.post("/api/projects")
def create_project(body: dict, uid: int = Depends(current_user)):
    title = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "empty")
    return {"id": project_by_title(uid, title)}


def project_get(uid: int, pid: int) -> dict:
    p = row("select * from projects where id=%s and user_id=%s", (pid, uid))
    if not p:
        raise HTTPException(404)
    return p


@app.patch("/api/projects/{pid}")
def patch_project(pid: int, body: dict, request: Request, uid: int = Depends(current_user)):
    project_get(uid, pid)
    if "title" in body:
        title = (body.get("title") or "").strip()
        if not title:
            raise HTTPException(400, tr(req_lang(request, uid), "project_empty"))
        if any(r["id"] != pid and r["title"].casefold() == title.casefold()
               for r in rows("select id, title from projects where user_id=%s", (uid,))):
            raise HTTPException(409, tr(req_lang(request, uid), "project_exists", title=title))
        run("update projects set title=%s where id=%s and user_id=%s", (title, pid, uid))
    if "done_mode" in body:
        if body["done_mode"] not in DONE_MODES:
            raise HTTPException(400, "bad done_mode")
        run("update projects set done_mode=%s where id=%s and user_id=%s", (body["done_mode"], pid, uid))
    if "status" in body:  # прежний способ: done — «Завершить» до архива (SERBITO-602), задачи остаются как есть
        if body["status"] not in ("active", "done", "archived"):
            raise HTTPException(400, "bad status")
        if body["status"] == "active":
            project_restore(uid, pid)
        else:
            project_archive(uid, pid, "project", unlink=False)
    return project_get(uid, pid)


# ── Архив проектов (SERBITO-602). Проект в архиве не виден в Projects, в выборе проекта и в счётчиках, но хранит
# историю: выполненные задачи остаются в нём. Два режима: all — открытые задачи уходят в архив вместе с проектом
# (status archived, прежний список — в archived_from) и пропадают из Next, Inbox и напоминаний; project — открытые
# задачи остаются в своих списках, только без проекта. Восстановление возвращает проект и задачи, ушедшие с ним;
# их прошедшие напоминания снимаются (иначе после восстановления пришла бы пачка старых), будущие снова работают
CLOSED = "('done','trash','archived')"  # задача не в работе
ARCHIVE_MODES = ("all", "project")


def archive_offer(uid: int, pid: int | None) -> dict | None:
    """Проект, в котором не осталось задач в работе, — {id, title} для вопроса «Убрать в архив?»; иначе None."""
    if not pid:
        return None
    p = row("select id, title from projects where id=%s and user_id=%s and status='active'", (pid, uid))
    if not p or row(f"select 1 from items where user_id=%s and project_id=%s and status not in {CLOSED} limit 1",
                    (uid, pid)):
        return None
    return {"id": p["id"], "title": p["title"]}


def project_archive(uid: int, pid: int, mode: str, unlink: bool = True) -> list[int]:
    """Убирает проект в архив; возвращает id задач, которых это коснулось (для «Отменить» на сайте).
    unlink=False — прежний PATCH status=done: задачи не трогаем."""
    with _pool.connection() as c, c.transaction():
        if mode == "all":
            ids = c.execute("update items set archived_from=status, status='archived' where user_id=%s and "
                            f"project_id=%s and status not in {CLOSED} returning id", (uid, pid)).fetchall()
        elif unlink:
            ids = c.execute(f"update items set project_id=null where user_id=%s and project_id=%s and status not in "
                            f"{CLOSED} returning id", (uid, pid)).fetchall()
        else:
            ids = []
        c.execute("update projects set status='archived', archive_mode=%s, archived_at=%s where id=%s and user_id=%s",
                  (mode, int(time.time()), pid, uid))
    return sorted(r["id"] for r in ids)


def project_restore(uid: int, pid: int) -> dict:
    """Возвращает проект из архива и его задачи — каждую в конец её прежнего списка. Прошедшие напоминания
    снимаются, будущие остаются. {restored: сколько задач вернулось, dropped_reminders: сколько напоминаний снято}."""
    now = int(time.time())
    with _pool.connection() as c, c.transaction():
        dropped = c.execute("update items set remind_at=null, reminded=0 where user_id=%s and project_id=%s "
                            "and status='archived' and remind_at < %s", (uid, pid, now)).rowcount
        restored = c.execute(
            "update items i set status=x.st, archived_from=null, position=x.base + 1024 * x.rn from ("
            "  select id, st, row_number() over (partition by st order by position nulls last, id) rn,"
            "    (select coalesce(max(position), 0) from items m where m.user_id=%s and m.status=st) base"
            "  from (select id, position, coalesce(archived_from, 'next') st from items"
            "        where user_id=%s and project_id=%s and status='archived') t) x "
            "where i.id=x.id", (uid, uid, pid)).rowcount
        c.execute("update projects set status='active', archive_mode=null, archived_at=null where id=%s and user_id=%s",
                  (pid, uid))
    return {"restored": restored, "dropped_reminders": dropped}


@app.post("/api/projects/{pid}/archive")
def archive_project(pid: int, body: dict, uid: int = Depends(current_user)):
    """mode=all — с открытыми задачами, mode=project — только проект, задачи остаются в работе без него."""
    mode = body.get("mode", "all")
    if mode not in ARCHIVE_MODES:
        raise HTTPException(400, "bad mode")
    if project_get(uid, pid)["status"] == "archived":
        raise HTTPException(409, "already archived")
    track(uid, "web")
    ids = project_archive(uid, pid, mode)
    return {"ok": True, "mode": mode, "items": ids}


@app.post("/api/projects/{pid}/restore")
def restore_project(pid: int, uid: int = Depends(current_user)):
    if project_get(uid, pid)["status"] != "archived":
        raise HTTPException(409, "not archived")
    track(uid, "web")
    return {"ok": True, **project_restore(uid, pid)}


@app.get("/api/archive")
def list_archive(uid: int = Depends(current_user)):
    """Экран «Архив»: проекты в архиве, свежие сверху, и их задачи (кроме корзины)."""
    ps = rows("select * from projects where user_id=%s and status='archived' order by archived_at desc nulls last, id",
              (uid,))
    its = rows(ITEM_SQL + "where i.user_id=%s and i.project_id = any(%s) and i.status<>'trash' "
               "order by i.ppos nulls last, i.id", (uid, [p["id"] for p in ps])) if ps else []
    for p in ps:
        p["items"] = [i for i in its if i["project_id"] == p["id"]]
    return ps


@app.delete("/api/projects/{pid}")
def delete_project(pid: int, items: str = "keep", uid: int = Depends(current_user)):
    """items=keep — задачи остаются, просто без проекта; items=delete — удаляются вместе с проектом."""
    if items not in ("keep", "delete"):
        raise HTTPException(400, "items: keep или delete")
    project_get(uid, pid)
    with _pool.connection() as c, c.transaction():
        if items == "delete":
            n = c.execute("delete from items where project_id=%s and user_id=%s", (pid, uid)).rowcount
        else:
            n = c.execute("update items set project_id=null where project_id=%s and user_id=%s", (pid, uid)).rowcount
        c.execute("delete from projects where id=%s and user_id=%s", (pid, uid))
        c.execute("delete from user_recent where user_id=%s and kind='project' and key=%s", (uid, str(pid)))
    return {"ok": True, "items": items, "affected": n}


# ───────────────────────── Разбор Inbox по шагам (SERBITO-603) ─────────────────────────
# Вопросы GTD по порядку: нужно ли действие → меньше 2 минут → я ли делаю → больше одного шага → есть ли дата.
# Ответ — одно решение (action), и задача уходит из Inbox туда, где ей место. Одна функция для сайта и MCP.
# Таймера «2 минуты» нет: только «Сделано сейчас» с подсказкой. Новый проект — только с первым следующим действием
PROCESS_ACTIONS = ("trash", "someday", "reference", "done", "waiting", "project", "dated", "next")
# «Кого ждём» — первая строка заметок (MCP update_task, SERBITO-375): отдельного поля у задачи нет, а заметки видны
# и в приложении, и в боте. Метка — на языке аккаунта; заменяем и снимаем строку с любой из двух
WAITING_MARK = {"ru": "Ждём: ", "en": "Waiting for: "}
WAITING_RE = re.compile(r"^(?:Ждём|Waiting for): .*(?:\n|$)")


def waiting_notes(uid: int, notes: str, who: str) -> str:
    """Заметки с новой строкой «Ждём: …» (who пустой — без неё)."""
    rest = WAITING_RE.sub("", notes or "", count=1)
    if not who:
        return rest
    lang = (row("select lang from users where id=%s", (uid,)) or {}).get("lang") \
        or ("ru" if re.search("[а-яё]", who, re.I) else "en")
    return WAITING_MARK[lang] + who + ("\n" + rest if rest else "")


def _text(body: dict, key: str, limit: int = 500) -> str:
    v = body.get(key)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise HTTPException(400, key)
    return " ".join(v.split())[:limit]


def _ts(body: dict, key: str) -> int | None:
    v = body.get(key)
    if v is None:
        return None
    if type(v) is not int or v <= 0:
        raise HTTPException(400, key)
    return v


def process_item(uid: int, iid: int, body: dict, channel: str = "web") -> dict:
    """Решение по задаче из Inbox. action: trash, someday, reference — не действие; done — сделано сейчас (меньше
    2 минут); waiting — делает другой (who обязательно, follow_up — дата напоминания); project — больше одного
    шага: project_id (только активный) или project (название, новый создаётся), next_action обязательно — им
    становится сама задача; dated — дата (remind_at) и в Next; next — в Next. contexts — для next, dated, project.
    run — номер захода (process_runs): нет или чужой — заводим новый. Задача не в Inbox — 409."""
    cur = item_get(uid, iid)
    if not cur:
        raise HTTPException(404)
    if cur["status"] != "inbox":
        raise HTTPException(409, "not in inbox")
    action = body.get("action")
    if action not in PROCESS_ACTIONS:
        raise HTTPException(400, "bad action")
    if action in ("trash", "someday", "reference", "done"):
        patch = {"status": action}
    elif action == "waiting":
        who = _text(body, "who", 200)
        if not who:
            raise HTTPException(400, "who")
        patch = {"status": "waiting", "notes": waiting_notes(uid, cur["notes"], who)}
        if (follow := _ts(body, "follow_up")) is not None:
            patch["remind_at"] = follow
    elif action == "project":
        nxt, name, pid = _text(body, "next_action"), _text(body, "project", 200), body.get("project_id")
        if not nxt:
            raise HTTPException(400, "next_action")
        if pid is not None:
            if type(pid) is not int:
                raise HTTPException(400, "project_id")
            if not row("select 1 from projects where id=%s and user_id=%s and status='active'", (pid, uid)):
                raise HTTPException(404, "project not found")
        elif name:
            pid = project_by_title(uid, name)
        else:
            raise HTTPException(400, "project")
        patch = {"status": "next", "project_id": pid, "title": nxt}
        # Задача становится следующим действием. Её прежний текст не теряем: если это не название проекта —
        # первой строкой заметок
        ptitle = row("select title from projects where id=%s", (pid,))["title"]
        if nxt != cur["title"] and cur["title"].casefold() != ptitle.casefold():
            patch["notes"] = cur["title"] + ("\n" + cur["notes"] if cur["notes"] else "")
    elif action == "dated":
        when = _ts(body, "remind_at")
        if not when:
            raise HTTPException(400, "remind_at")
        patch = {"status": "next", "remind_at": when}
    else:
        patch = {"status": "next"}
    if action in ("next", "dated", "project") and "contexts" in body:
        patch["contexts"] = body["contexts"]
    it = item_patch(uid, iid, patch, channel)
    rid = body.get("run")
    if not (type(rid) is int and run("update process_runs set items=items+1 where id=%s and user_id=%s returning id",
                                     (rid, uid))):
        rid = run("insert into process_runs(user_id, channel, started, items) values(%s,%s,%s,1) returning id",
                  (uid, channel, int(time.time())))
    it["run"] = rid
    return it


@app.post("/api/items/{iid}/process")
def process_inbox_item(iid: int, body: dict, uid: int = Depends(current_user)):
    return process_item(uid, iid, body)


@app.get("/api/items/n/{num}")
def get_item_by_num(num: int, request: Request, uid: int = Depends(current_user)):
    it = item_by_num(uid, num)  # номера у каждого свои: чужую задачу по ссылке не открыть
    if not it:
        raise HTTPException(404, tr(req_lang(request, uid), "task_missing"))
    return it


# dataLayer, gtag() и consent default (Consent Mode v2) объявляет pages.CONSENT_HEAD — он всегда стоит перед этим тегом.
# Страницы шлёт фронт сам (gaPage): только раздел вида /inbox и заголовок «GTD — раздел». Ни названий задач, ни их
# номеров из /i/N, ни user_id — поэтому свой page_view выключен. cookie_domain 'none' — _ga только на gtd.serbito.rs,
# не общий .serbito.rs с соседними продуктами (SERBITO-319).
# gtag.js (~160 КБ) — не на критическом пути (SERBITO-548, вариант C): грузим после load, в простое браузера, но не
# позже 3 с (без requestIdleCallback — сразу после load). До загрузки вызовы gtag() копятся в dataLayer, gtag.js
# разберёт их по порядку: consent default/update и page_view не теряются. Цена — визиты короче 1–2 с без пинга.
# Комментарии — здесь, не в теге: тег уходит в каждую страницу
GA_SNIPPET = """<script>
gtag("js", new Date());
gtag("config", "{id}", {{ send_page_view: false, cookie_domain: "none" }});
addEventListener("load", () => (window.requestIdleCallback || setTimeout)(() => {{
  const s = document.createElement("script");
  s.async = true; s.src = "https://www.googletagmanager.com/gtag/js?id={id}"; document.head.append(s);
}}, {{ timeout: 3000 }}));
</script>"""


STATIC = os.path.join(os.path.dirname(__file__), "static")


def ga_snippet(request: Request) -> str:
    """GA не задан (self-hosted копия) — ни GA, ни баннера согласия. Задан — согласие на cookie (SERBITO-319)
    на любом хосте, чтобы баннер был виден и локально, а за ним тег GA — только на боевом домене.
    Порядок важен: consent default раньше gtag('config')."""
    if not GA_ID:
        return ""
    return pages.CONSENT_HEAD + (GA_SNIPPET.format(id=GA_ID) if request.url.hostname == GA_HOST else "")


def signin_methods() -> list[str]:
    """Способы входа, которые покажет лендинг, — те же условия, что /api/config отдаёт SPA."""
    on = {"google": GOOGLE_CLIENT_ID, "email": SMTP_PASSWORD or DEV, "bot": BOT_USERNAME if TOKEN else ""}
    return [m for m in ("google", "email", "bot") if on[m]]  # порядок — как в loginScreen (index.html)


# SPA — внешним файлом (SERBITO-444). В static/index.html словарь #i18n и код приложения лежат прямо в странице
# (так их правят и проверяют тесты), но отдавать их в каждом HTML — ~120 КБ из 160 на лендинге, который гость
# видит раньше, чем входит. Сервер вырезает оба блока в /app.<хеш>.js (defer, кэш навсегда: новый код — новый
# хеш) и ставит на их место ссылку. Порядок не меняется: defer выполняется после разбора страницы, как раньше
# скрипт в конце <body>. CSS остаётся в странице — он нужен первой отрисовке. Пересборка — по mtime файла
I18N_BLOCK = '<script type="application/json" id="i18n">'
_shell: dict = {}


def spa_shell() -> tuple[str, str, str]:
    """(страница без словаря и кода, бандл, хеш) — из static/index.html, заново при его изменении."""
    path = os.path.join(STATIC, "index.html")
    mtime = os.stat(path).st_mtime_ns
    if _shell.get("mtime") != mtime:
        with open(path, encoding="utf-8") as f:
            page = f.read()
        # Словарь, сразу за ним — код до последнего </script> перед </body>. Начало кода ищем после словаря,
        # а не «последний <script>»: строка «<script>» встречается и в комментариях кода
        i18n_start = page.index(I18N_BLOCK)
        i18n_end = page.index("</script>", i18n_start)
        js_start = page.index("<script>\n", i18n_end)
        js_end = page.rindex("</script>", 0, page.rindex("</body>"))
        if page[i18n_end + len("</script>"):js_start].strip() or js_end < js_start:
            raise RuntimeError("static/index.html: ожидаю словарь #i18n и сразу за ним — код приложения до </body>")
        i18n = page[i18n_start + len(I18N_BLOCK):i18n_end].strip()
        bundle = f"window.GTD_I18N = {i18n};\n" + page[js_start + len("<script>\n"):js_end]
        digest = hashlib.sha256(bundle.encode()).hexdigest()[:12]
        # Комментарий к словарю над ним уходит вместе со словарём (SERBITO-611): гостю он не нужен, а это
        # ~200 байт кириллицы на лимите лендинга в 45 КБ
        head = page[:i18n_start]
        if head.rstrip().endswith("-->"):
            head = head[:head.rindex("<!--")]
        page = (head + f'<script defer src="/app.{digest}.js"></script>\n'
                + page[i18n_end + len("</script>"):js_start].lstrip("\n") + page[js_end + len("</script>"):].lstrip("\n"))
        _shell.update(mtime=mtime, page=page, bundle=bundle, digest=digest)
    return _shell["page"], _shell["bundle"], _shell["digest"]


@app.get("/app.{digest}.js", include_in_schema=False)
def spa_bundle(digest: str):
    # Чужой хеш — страница прошлой ревизии во время выкладки: отдаём текущий код (рабочая страница лучше 404),
    # но без кэша, чтобы под старым адресом не застрял новый код
    _, bundle, current = spa_shell()
    cache = "public, max-age=31536000, immutable" if digest == current else "no-store"
    return Response(bundle, media_type="text/javascript; charset=utf-8", headers={"Cache-Control": cache})


def app_page(request: Request, lang: str = "ru", landing: bool = False) -> HTMLResponse:
    """Страница приложения. GA-сниппет — статично в HTML (чтобы Google видел тег), только на боевом домене.
    landing — гостю вместо пустого экрана входа: SEO-теги и текст лендинга прямо в HTML (pages.py)."""
    page = spa_shell()[0].replace("<!--GA-->", ga_snippet(request)).replace("<!--ICONS-->", pages.ICONS)
    page = page.replace('<html lang="ru">', f'<html lang="{lang}">')  # SPA потом поставит язык интерфейса
    if landing:
        page = (page.replace("<title>Serbito GTD</title>", pages.head(BASE_URL, lang, "home"))
                .replace("<!--LANDING-->", pages.landing(lang, consent=bool(GA_ID), signin=signin_methods(), dev=DEV)))
    return HTMLResponse(page)


@app.get("/")
def index(request: Request):
    # Вошёл — сразу приложение, как раньше; гость и поисковик видят лендинг
    return app_page(request, landing=not session_user(request))


@app.get("/en/")
def index_en(request: Request):
    return app_page(request, "en", landing=not session_user(request))


@app.get("/about")
def about_page(request: Request):
    return HTMLResponse(pages.about(BASE_URL, "ru", ga_snippet(request)))


@app.get("/en/about")
def about_page_en(request: Request):
    return HTMLResponse(pages.about(BASE_URL, "en", ga_snippet(request)))


@app.get("/privacy")
def privacy_page(request: Request):
    return HTMLResponse(pages.privacy(BASE_URL, "ru", ga_snippet(request)))


@app.get("/en/privacy")
def privacy_page_en(request: Request):
    return HTMLResponse(pages.privacy(BASE_URL, "en", ga_snippet(request)))


@app.get("/changes")
def changes_ru(request: Request):
    return HTMLResponse(pages.changes(BASE_URL, "ru", ga_snippet(request)))


@app.get("/en/changes")
def changes_en(request: Request):
    return HTMLResponse(pages.changes(BASE_URL, "en", ga_snippet(request)))


@app.get("/bot")
@app.get("/en/bot")
def bot_page(request: Request):
    """Страница Telegram-бота (SERBITO-441): время в примерах — по TZ сервиса, как в parse_when."""
    lang = "en" if request.url.path.startswith("/en/") else "ru"
    return HTMLResponse(pages.bot(BASE_URL, lang, ga_snippet(request), TZ.key))


@app.get("/weekly-review")
@app.get("/en/weekly-review")
def weekly_review_page(request: Request):
    """Чек-лист Weekly Review (SERBITO-446); сам обзор — раздел /review приложения."""
    lang = "en" if request.url.path.startswith("/en/") else "ru"
    return HTMLResponse(pages.weekly(BASE_URL, lang, ga_snippet(request)))


@app.get("/alternativa-todoist")
@app.get("/en/todoist-alternative-open-source")
def todoist_alternative_page(request: Request):
    """Сравнение с Todoist (SERBITO-470): RU и EN."""
    lang = "en" if request.url.path.startswith("/en/") else "ru"
    return HTMLResponse(pages.alt(BASE_URL, lang, ga_snippet(request)))


@app.get("/en/free-gtd-apps")
def free_gtd_apps_page(request: Request):
    """Бесплатные GTD-приложения (SERBITO-470) — только английский."""
    return HTMLResponse(pages.freeapps(BASE_URL, ga_snippet(request)))


@app.get("/gtd-dlya-nachinayushih")
def gtd_beginners_page(request: Request):
    """GTD для начинающих (SERBITO-470) — только русский."""
    return HTMLResponse(pages.beginners(BASE_URL, ga_snippet(request)))


SHOT_PATHS = {n: os.path.join(STATIC, "shots", n) for n in pages.SHOT_FILES}


@app.get("/shots/{name}", include_in_schema=False)
def screenshot(name: str):
    """Скриншоты приложения для лендинга (SERBITO-442, scripts/screenshots.py). Только файлы из списка pages."""
    path = SHOT_PATHS.get(name)  # путь — из своего списка, имя из адреса в него не попадает (SERBITO-628)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=604800"})


@app.get("/robots.txt")
def robots_txt():
    return PlainTextResponse(pages.robots(BASE_URL))


@app.get("/llms.txt")
def llms_txt():
    return PlainTextResponse(pages.llms(BASE_URL))


@app.get("/sitemap.xml")
def sitemap_xml():
    return Response(pages.sitemap(BASE_URL), media_type="application/xml")


# Файлы из static/ по корневым адресам: превью ссылок и иконки (браузеры и Google ищут их в корне).
# Генерируются scripts/og_image.py и scripts/icons.py
ROOT_FILES = {
    "og.png": "image/png", "og-en.png": "image/png",  # превью ссылки 1200×630, русская и английская
    "favicon.ico": "image/x-icon", "favicon.svg": "image/svg+xml", "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png", "icon-512.png": "image/png",
    "icon-maskable-192.png": "image/png", "icon-maskable-512.png": "image/png",
}
# Ключ IndexNow (SERBITO-558): Bing и Yandex проверяют, что адреса из пинга scripts/indexnow.py присылает владелец
# сайта. Ключ публичный по замыслу IndexNow; файл — static/<ключ>.txt
INDEXNOW_KEY = "186b4ba6d6b9fd1c7838cd9e8705c841"
ROOT_FILES[f"{INDEXNOW_KEY}.txt"] = "text/plain; charset=utf-8"


def root_file(request: Request):
    name = request.url.path.lstrip("/")
    return FileResponse(os.path.join(STATIC, name), media_type=ROOT_FILES[name],
                        headers={"Cache-Control": "public, max-age=86400"})


for _name in ROOT_FILES:
    app.add_api_route("/" + _name, root_file, methods=["GET"], include_in_schema=False)


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest(request: Request):
    """Манифест для «добавить на экран»: один файл на сайт, описание — на языке браузера (ru по умолчанию)."""
    return JSONResponse(pages.manifest(pages.pick_lang(request.headers.get("accept-language"))),
                        media_type="application/manifest+json",
                        headers={"Vary": "Accept-Language", "Cache-Control": "public, max-age=86400"})


@app.get("/ru", include_in_schema=False)
@app.get("/ru/{rest:path}", include_in_schema=False)
def ru_prefix(request: Request, rest: str = ""):
    """Русский — на /, английский — на /en/ (SERBITO-354, G10). Угаданный /ru/… ведёт на ту же страницу без
    префикса, а не в 404. Ведущие / и \\ срезаны: //host и /\\host браузер понял бы как чужой сайт."""
    to = "/" + rest.lstrip("/\\")
    if request.url.query:
        to += "?" + request.url.query
    return RedirectResponse(to, status_code=308)


def wants_json(request: Request) -> bool:
    """Клиент просит JSON, а не страницу: в Accept есть application/json и нет text/html."""
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


@app.exception_handler(StarletteHTTPException)
async def not_found_page(request: Request, exc: StarletteHTTPException):
    """404 — страница с логотипом и ссылками вместо сырого JSON: браузеру, curl, превью ссылок (SERBITO-354, G10).
    /api/* и клиенты, которые просят JSON, получают JSON, как раньше; остальные ошибки — тоже."""
    path = request.url.path
    if exc.status_code != 404 or (path + "/").startswith("/api/") or wants_json(request):
        return await http_exception_handler(request, exc)
    en = path == "/en" or path.startswith("/en/")
    lang = "en" if en else pages.pick_lang(request.headers.get("accept-language"))
    return HTMLResponse(pages.not_found(lang), status_code=404, headers={"X-Robots-Tag": "noindex"})


@app.get("/i/{num:int}")  # не число (/i/abc) — маршрут не совпадёт, и браузер получит страницу 404, а не 422
def item_page(num: int, request: Request):
    """Ссылка на задачу: та же страница, фронт откроет карточку после входа. Данные — только через API.
    Страница личная и без входа пустая — поисковикам не индексировать."""
    r = app_page(request)
    r.headers["X-Robots-Tag"] = "noindex"
    return r


# Адреса разделов и проектов (SERBITO-354): переход в приложении — запись в истории браузера, и Back (кнопка,
# жест на телефоне) возвращает в прошлый раздел, а не уводит с сайта. Сервер отдаёт на них то же приложение, что
# на /i/N: раздел выбирает фронт по адресу. Inbox — это / (и /en/). Список — тот же, что ROUTE_VIEWS в index.html
APP_VIEWS = ("next", "waiting", "scheduled", "projects", "contexts", "archive", "someday", "reference", "done",
             "review", "account", "stats", "process")


def section_page(request: Request):
    r = app_page(request, "en" if request.url.path.startswith("/en/") else "ru")
    r.headers["X-Robots-Tag"] = "noindex"
    return r


def context_page(name: str, request: Request):
    """Страница контекста /c/<имя> (SERBITO-647): имя в адресе — как @токен, в любом регистре; не имя — 404."""
    try:
        one_context(name)
    except HTTPException:
        raise HTTPException(404) from None
    return section_page(request)


for _prefix in ("", "/en"):
    for _view in APP_VIEWS:
        app.add_api_route(f"{_prefix}/{_view}", section_page, methods=["GET"], include_in_schema=False)
    app.add_api_route(_prefix + "/p/{pid:int}", section_page, methods=["GET"], include_in_schema=False)
    app.add_api_route(_prefix + "/c/{name}", context_page, methods=["GET"], include_in_schema=False)


# ── MCP для AI-ассистентов (SERBITO-375): /mcp с Bearer-токеном, OAuth 2.1 для коннекторов (oauth.py). Модули берут
# отсюда базу, вход, захват и правку задач, поэтому импортируются последними, когда всё выше уже определено
import mcp_server  # noqa: E402
import oauth  # noqa: E402

app.router.add_route("/mcp", mcp_server.endpoint, include_in_schema=False)
app.include_router(oauth.router)
