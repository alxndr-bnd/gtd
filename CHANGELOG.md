# Changelog

What changed in Serbito GTD for its users, version by version, newest first. The same list, in Russian or English,
is on the site: [gtd.serbito.rs/en/changes](https://gtd.serbito.rs/en/changes).

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions are the release tags
`vX.Y.Z`. Every entry has an English line and its Russian translation right under it, because the site
shows the page in both languages. `changelog.py` parses this file for the site and the release script, and
`tests/test_changelog.py` rejects anything else:

- `## [Unreleased]` stays on top; write new entries there. The release script turns it into
  `## [X.Y.Z] - YYYY-MM-DD` (see "Releasing" in the README) and refuses to release without entries.
- Sections: `### Added`, `### Changed`, `### Fixed`, `### Security`.
- An entry is one line `- English text`, followed by one line `  - RU: Русский текст`.
- Write for users: what they can now do or what got fixed, 1–5 short lines per release, no internal jargon.

## [Unreleased]

## [0.79.0] - 2026-12-29

### Added
- "Other projects" at the bottom of the page has a new link: Serbito Booking, online booking for small businesses.
  - RU: В «Других проектах» внизу страницы новая ссылка: Serbito Booking — онлайн-запись клиентов для малого бизнеса.

## [0.78.0] - 2026-12-28

### Added
- "Other projects" at the bottom of the page has a new link: Autoelektričar, car diagnostics and an auto electrician in Novi Sad.
  - RU: В «Других проектах» внизу страницы новая ссылка: Autoelektričar — диагностика машин и автоэлектрик в Нови-Саде.

## [0.77.0] - 2026-12-24

### Security
- Security update: newer versions of the libraries that handle form uploads and live connections. They close known security issues. Nothing changes for you.
  - RU: Обновление безопасности: новые версии библиотек, которые обрабатывают отправку форм и живые соединения. Это закрывает известные уязвимости. Для вас ничего не меняется.

## [0.76.0] - 2026-12-22

### Security
- Security update: a newer version of the web framework behind the service. It closes known security issues. Nothing changes for you.
  - RU: Обновление безопасности: новая версия веб-фреймворка, на котором работает сервис. Это закрывает известные уязвимости. Для вас ничего не меняется.

## [0.75.0] - 2026-12-10

### Security
- Behind-the-scenes: the image cleanup job now refuses to send its access token anywhere but Google's own services. Nothing changes for you.
  - RU: Внутреннее: задача очистки образов теперь отправляет свой токен доступа только в сервисы Google. Для вас ничего не меняется.

## [0.74.0] - 2026-12-06

### Security
- Security updates: newer versions of the HTTP and certificate libraries and a fresh Python base image. Nothing changes for you.
  - RU: Обновления безопасности: новые версии библиотек HTTP и сертификатов и свежий базовый образ Python. Для вас ничего не меняется.

## [0.73.0] - 2026-12-06

### Changed
- Behind-the-scenes: we moved error reporting to a new version of its library and kept your data out of the reports. Nothing changes for you.
  - RU: Внутреннее: мы перевели отчёты об ошибках на новую версию библиотеки и по-прежнему не передаём в них ваши данные. Для вас ничего не меняется.

## [0.72.0] - 2026-12-04

### Security
- We updated a component the service relies on. It closes known security issues. Nothing changes for you.
  - RU: Мы обновили компонент, на котором работает сервис. Это закрывает известные уязвимости. Для вас ничего не меняется.

## [0.71.0] - 2026-12-03

### Security
- We updated components the service relies on. It closes known security issues. Nothing changes for you.
  - RU: Мы обновили компоненты, на которых работает сервис. Это закрывает известные уязвимости. Для вас ничего не меняется.

## [0.70.0] - 2026-10-24

### Changed
- Behind-the-scenes: browser extensions that load Google Fonts on visitors' pages no longer send error reports to us. Nothing changes for you.
  - RU: Внутреннее: расширения браузера, которые подгружают шрифты Google на страницы посетителей, больше не присылают нам отчёты об ошибках. Для вас ничего не меняется.

## [0.69.0] - 2026-10-23

### Added

- Right-click a project (or long-press it on a phone) to move it to the top or the bottom of the list, rename, archive or delete it.
  - RU: Правый клик по проекту (на телефоне — удержание) — наверх или в конец списка, переименовать, в архив, удалить.

## [0.68.0] - 2026-10-23

### Added

- A link to a Google Doc, Sheet or Slides in a task shows as a short chip with the document type, and links open in a new tab.
  - RU: Ссылка на Google Документ, Таблицу или Презентацию в задаче показывается коротким чипом с типом документа, а ссылки открываются в новой вкладке.
- A Google document link pasted into the capture field shows as a chip, and a public document gets its name right away.
  - RU: Ссылка на Google-документ, вставленная в поле захвата, показывается чипом, а публичный документ сразу получает название.
- "Connect" on the chip asks Google for access to this one document and puts its name into the task.
  - RU: «Подключить» на чипе запрашивает у Google доступ к этому документу и подставляет его название в задачу.

## [0.67.0] - 2026-10-22

### Security

- A tracing library is updated to a version without a known security issue. Nothing changes for you.
  - RU: Библиотека трассировки обновлена до версии без известной уязвимости. Для вас ничего не меняется.

## [0.66.0] - 2026-10-22

### Changed

- A Telegram reminder now arrives up to 10 minutes after the time you set.
  - RU: Напоминание в Telegram теперь приходит в течение 10 минут после заданного времени.

## [0.65.0] - 2026-10-21

### Added

- New Contexts section: open a context to see all its open tasks, grouped by Next, Waiting, Calendar and Someday. Click @context on any task to open it.
  - RU: Новый раздел «Контексты»: откройте контекст и увидите все его открытые задачи по группам Next, Waiting, Календарь и Someday. Нажмите @контекст на любой задаче, чтобы открыть его.
- The menu shows Recent: your last 5 projects and contexts, one click away on every device.
  - RU: В меню появились «Недавние»: последние 5 проектов и контекстов в один клик, на всех устройствах.

## [0.64.0] - 2026-10-21

### Security

- We updated the Google sign-in library to its latest version with security fixes. Nothing changes for you.
  - RU: Мы обновили библиотеку входа через Google до последней версии с исправлениями безопасности. Для вас ничего не меняется.

## [0.63.0] - 2026-10-21

### Security

- We updated the list of trusted security certificates. It no longer trusts certificates that were compromised. Nothing changes for you.
  - RU: Мы обновили список доверенных сертификатов безопасности. Он больше не доверяет скомпрометированным сертификатам. Для вас ничего не меняется.

## [0.62.0] - 2026-10-18

### Security

- The server runs on a fresh Python base image and an updated Google sign-in library with the latest security fixes.
  - RU: Сервер работает на свежем базовом образе Python и обновлённой библиотеке входа через Google с последними исправлениями безопасности.

## [0.61.0] - 2026-10-17

### Security

- Security reports from browser extensions and bots no longer reach error tracking, so real problems stay visible.
  - RU: Отчёты безопасности от расширений браузера и ботов больше не попадают в трекер ошибок — настоящие проблемы видны сразу.

## [0.60.0] - 2026-10-14

### Security

- Sign-in pages, screenshots and e-mail checks are hardened against crafted input.
  - RU: Страницы входа, скриншоты и проверка e-mail защищены от специально подобранного ввода.

## [0.59.0] - 2026-10-14

### Fixed

- A date with a two-digit year, like 24.10.26, sets the reminder again. The whole date is removed from the task title. A time range like 10:00-11:00 or 10:00/11:00 sets the reminder at the start time.
  - RU: Дата с годом из двух цифр, например 24.10.26, снова ставит напоминание и целиком уходит из названия задачи. Диапазон времени, например 10:00-11:00 или 10:00/11:00, ставит напоминание на время начала.

## [0.58.0] - 2026-10-14

### Fixed

- A date inside a link or a file path no longer becomes the reminder. The date you write in the text sets the reminder, and the link stays in the task as you typed it.
  - RU: Дата внутри ссылки или пути к файлу больше не становится напоминанием. Напоминание ставит дата, которую вы написали в тексте, а ссылка остаётся в задаче как есть.

## [0.57.0] - 2026-10-14

### Changed

- The Telegram bot now has the name Serbito GTD too: "Serbito GTD — Tasks & Todo" in English, and the same name with Russian words in other languages.
  - RU: У бота в Telegram теперь тоже имя Serbito GTD: «Serbito GTD — задачи, список дел» по-русски и на других языках, «Serbito GTD — Tasks & Todo» по-английски.

## [0.56.0] - 2026-10-13

### Changed

- The app now has a full name: Serbito GTD. You find it by this name in search, on the home screen icon and in emails. The address gtd.serbito.rs and the bot @gtdsrbot stay the same.
  - RU: У приложения теперь полное имя — Serbito GTD. По нему его находят в поиске, оно стоит под иконкой на экране и в письмах. Адрес gtd.serbito.rs и бот @gtdsrbot не меняются.

## [0.55.0] - 2026-10-12

### Changed

- The site opens faster: Google Analytics now loads after the page is ready.
  - RU: Сайт открывается быстрее: Google Analytics теперь грузится после того, как страница готова.

## [0.54.0] - 2026-10-12

### Changed

- The English guides link to each other where it helps: from the bot guide and "How GTD works" to the Todoist comparison, and from the Todoist comparison to the weekly review checklist. New pages also reach Bing and Yandex sooner.
  - RU: Английские страницы-справки ссылаются друг на друга там, где это помогает: из справки о боте и «Как работает GTD» — на сравнение с Todoist, из сравнения с Todoist — на чек-лист еженедельного обзора. Новые страницы быстрее попадают в Bing и Яндекс.

## [0.53.0] - 2026-10-12

### Fixed

- On phones the Telegram sign-in button is fully visible above the cookie banner again.
  - RU: На телефоне кнопка входа через Telegram снова видна целиком над баннером cookie.

## [0.52.0] - 2026-10-12

### Added

- The home page, "How GTD works" and the footer of every page link to GTD reviews on AlternativeTo, next to the open source code on GitHub.
  - RU: Главная, «Как работает GTD» и подвал каждой страницы ведут на отзывы о GTD на AlternativeTo, рядом с открытым кодом на GitHub.

## [0.51.0] - 2026-10-12

### Added

- Right-click a task to open its menu: move it to the top or bottom of the list, add it to a project or remove it, and add, change or remove its date. On a phone, hold the task and release it. On a keyboard, press Shift+F10 or the Menu key.
  - RU: Правый клик по задаче открывает её меню: наверх или в конец списка, добавить в проект или убрать из него, поставить, изменить или убрать дату. На телефоне — удержать задачу и отпустить. С клавиатуры — Shift+F10 или клавиша Menu.

## [0.50.0] - 2026-10-12

### Added

- Process your Inbox step by step: the app shows one task at a time and asks the GTD questions in order — is it actionable, does it take under 2 minutes, is it yours, is it more than one step, does it have a date. Each answer sends the task to the right list. A new project asks for its first next action. Desktop has keyboard shortcuts.
  - RU: Inbox можно разобрать по шагам: приложение показывает задачи по одной и задаёт вопросы GTD по порядку — нужно ли действие, займёт ли меньше 2 минут, делать ли тебе, больше ли одного шага, есть ли дата. Каждый ответ отправляет задачу в нужный список. Новый проект сразу просит первое следующее действие. На компьютере работают клавиши.
- The "How GTD works" page shows the processing questions as a short diagram. AI assistants get a `process_inbox` prompt with the same order.
  - RU: На странице «Как работает GTD» — короткая схема этих вопросов. AI-ассистенты получили подсказку `process_inbox` с тем же порядком.

## [0.49.0] - 2026-10-11

### Added

- Archive a finished project. Choose to archive its open tasks with it or to keep them active without a project. The archive is under Projects, and "Restore" brings a project back with its tasks.
  - RU: Законченный проект можно убрать в архив: вместе с открытыми задачами или только сам проект, а задачи останутся в работе. Архив — в Projects, «Вернуть» возвращает проект вместе с его задачами.
- When you complete the last task of a project, the app and the bot ask if you want to archive it. Weekly Review lists projects with no tasks.
  - RU: Когда закрыта последняя задача проекта, приложение и бот спрашивают, убрать ли его в архив. Weekly Review показывает проекты без задач.
- AI assistants can archive and restore projects too.
  - RU: AI-ассистенты тоже могут убирать проекты в архив и возвращать их.

## [0.48.0] - 2026-10-11

### Fixed

- A reminder now gets the date you wrote, such as "22 October 10:00", even when the text also has a period like "for 2 weeks" or "in 3 days". "2 days before 15 October" sets the reminder 2 days before that date.
  - RU: Напоминание теперь ставится на дату из текста, например «22 октября 10:00», даже если в тексте есть срок вроде «за 2 недели» или «через 3 дня». «За 2 дня до 15 октября» ставит напоминание за 2 дня до этой даты.

## [0.47.0] - 2026-10-10

### Changed

- The footer now says what Javi does: Viber and SMS delivery updates for shops in Serbia.
  - RU: Подвал теперь объясняет, что делает Javi: Viber и SMS о доставке для магазинов в Сербии.

## [0.46.0] - 2026-10-09

### Fixed
- An empty Inbox: the "Inbox is empty" message now has space above it, under the quick-capture field.
  - RU: Пустой Inbox: у сообщения «Inbox пуст» появился отступ от поля быстрой записи.

## [0.45.0] - 2026-10-09

### Changed

- On the Inbox page, your unsorted tasks now have their own heading, like "Due soon" and "Next", with more space under the quick-capture field.
  - RU: На странице Inbox у неразобранных задач теперь свой заголовок, как у «Скоро срок» и Next, и больше места под полем быстрой записи.

## [0.44.0] - 2026-10-08

### Changed

- The "What's new" page now shows the last 10 versions; older ones open with one click.
  - RU: Страница «Что нового» теперь показывает последние 10 версий; более ранние открываются одним нажатием.

## [0.43.0] - 2026-10-08

### Fixed

- After a database restart or a network failure, GTD now answers at once, not after about 15 seconds.
  - RU: После перезапуска базы или сбоя сети GTD теперь отвечает сразу, а не примерно через 15 секунд.
- After you move a task, the list no longer jumps back to the old order for a moment.
  - RU: После перестановки задачи список больше не возвращается на миг к старому порядку.

## [0.42.0] - 2026-10-06

### Fixed

- On a phone, the Telegram sign-in button on the home page is again on the first screen, above the cookie banner.
  - RU: На телефоне кнопка входа через Telegram на главной снова видна на первом экране, над баннером cookie.

## [0.41.0] - 2026-10-05

### Added

- The home page now shows what GTD looks like (three app screenshots), how it differs from Todoist, TickTick and Things, who should not switch, common questions, self-hosting and MCP, and who makes GTD.
  - RU: На главной теперь видно, как выглядит GTD (три скриншота), чем он отличается от Todoist, TickTick и Things, кому не стоит переходить, ответы на частые вопросы, свой сервер и MCP и кто делает GTD.
- New pages: an open-source Todoist alternative (/en/todoist-alternative-open-source) with an honest comparison, free GTD apps (/en/free-gtd-apps) and a GTD guide for beginners in Russian.
  - RU: Новые страницы: альтернатива Todoist (/alternativa-todoist) с честным сравнением, «GTD для начинающих» (/gtd-dlya-nachinayushih) и обзор бесплатных GTD-приложений на английском.

### Changed

- "How it works" now answers questions first: what GTD is, the five steps, quick capture, the bot, hotkeys, open source and the phone, with an "Updated" date.
  - RU: Страница «Как это работает» теперь сразу отвечает на вопросы: что такое GTD, пять шагов, быстрый захват, бот, горячие клавиши, открытый код и телефон — с датой «Обновлено».

## [0.40.0] - 2026-10-05

### Added

- A new page about the Telegram bot (/en/bot): how to start in 3 steps, how to write dates, #Project and @context, reminder buttons, commands, linking the bot to your account and connecting Claude.
  - RU: Новая страница о Telegram-боте (/bot): как начать за 3 шага, как писать сроки, #Проект и @контекст, кнопки напоминаний, команды, привязка бота к аккаунту и подключение Claude.
- A new weekly review page (/en/weekly-review): the same six steps as in the app, a 30-minute example and a plain-text checklist you can copy.
  - RU: Новая страница о еженедельном обзоре (/weekly-review): те же шесть шагов, что в приложении, пример на 30 минут и чек-лист простым текстом, который можно скопировать.

## [0.39.0] - 2026-10-05

### Changed

- On phones the cookie notice takes one line of text and a row of buttons, so it no longer hides the sign-in block.
  - RU: На телефоне уведомление о cookie занимает одну строку текста и ряд кнопок и больше не закрывает блок входа.
- Links on the public pages are easier to tap on a phone, and small grey text is bigger and darker.
  - RU: Ссылки на страницах сайта проще нажать на телефоне, а мелкий серый текст стал крупнее и темнее.
- The "What's new" page now starts with a short note: what it lists and how often new versions come out.
  - RU: Страница «Что нового» теперь начинается с короткого пояснения: что в ней и как часто выходят новые версии.

## [0.38.0] - 2026-10-05

### Changed

- The home page opens faster, especially on phones: the app code now downloads once and the browser keeps it.
  - RU: Главная открывается быстрее, особенно на телефоне: код приложения теперь скачивается один раз и остаётся в браузере.

## [0.37.0] - 2026-10-05

### Changed

- Search engines now get clearer data about the site: who makes it, where each page sits, and when a page last changed.
  - RU: Поисковики теперь получают более точные данные о сайте: кто его делает, где находится каждая страница и когда она менялась.

## [0.36.0] - 2026-10-05

### Fixed

- Links without the last slash, such as gtd.serbito.rs/en, now open the page in one step over a secure connection.
  - RU: Ссылки без последнего слэша, например gtd.serbito.rs/en, теперь открываются за один шаг и по защищённому соединению.

## [0.35.0] - 2026-10-05

### Changed

- Telegram search now finds the bot by Russian words too, such as "tasks" and "to-do list" in Russian.
  - RU: Бота теперь находит и поиск Telegram по русским словам: «задачи», «список дел».

## [0.34.0] - 2026-10-05

### Security
- Requests to the direct Cloud Run address now go to gtd.serbito.rs, so the site's edge protection always applies.
  - RU: Запросы на прямой адрес Cloud Run теперь уходят на gtd.serbito.rs, поэтому защита сайта на входе работает всегда.

## [0.33.0] - 2026-10-04

### Added
- A task can have several contexts: "pay the bill @phone @computer" shows the task under both in Next. In the task card, add and remove contexts as chips.
  - RU: У задачи может быть несколько контекстов: «оплатить счёт @телефон @комп» — задача видна в Next под обоими. В карточке задачи контексты добавляются и убираются чипами.
- The sign-in block names the Telegram bot @gtdsrbot with a link and one line on what it does.
  - RU: В блоке входа виден Telegram-бот @gtdsrbot: ссылка и строка о том, что он умеет.

### Changed
- The Telegram bot is easier to find in Telegram search: its name and description now contain the words "GTD", "tasks" and "todo" (and their Russian forms).
  - RU: Telegram-бота проще найти в поиске Telegram: в его имени и описании теперь есть слова «GTD», «задачи», «todo» и «tasks».

## [0.32.0] - 2026-10-04

### Security
- Signing in with the Telegram button on the website no longer depends on code that strict browser security settings block.
  - RU: Вход кнопкой Telegram на сайте больше не зависит от кода, который блокируют строгие настройки безопасности браузера.

## [0.31.0] - 2026-10-03

### Added
- Connect ChatGPT, Cursor, VS Code and other AI assistants to GTD with sign-in, no token. The consent screen shows where access goes.
  - RU: ChatGPT, Cursor, VS Code и другие AI-ассистенты подключаются к GTD через вход, без токена. Экран согласия показывает, куда уходит доступ.

## [0.30.0] - 2026-10-03

### Fixed
- Version 0.29.0 did not start on the server. This version ships all of its changes: the Claude connector, project reorder, the reorder hint and the green macOS icon.
  - RU: Версия 0.29.0 не запустилась на сервере. Эта версия выпускает все её изменения: коннектор для Claude, порядок проектов, подсказку про перестановку и зелёную иконку на macOS.

## [0.29.0] - 2026-10-03

### Added
- Reorder projects by drag & drop, with Alt+↑↓, or by the ⠿ handle on a phone. The project picker uses the same order.
  - RU: Проекты можно переставлять: перетащите мышью, пальцем за ⠿ или Alt+↑↓. В выборе проекта тот же порядок.
- Connect Claude as a custom connector: on claude.ai, Claude Desktop or the phone, add the gtd URL, sign in and press Allow. No token is needed. "Account" lists connected apps, and Disconnect cuts access at once.
  - RU: Claude подключается как свой коннектор: на claude.ai, в Claude Desktop или на телефоне добавьте адрес gtd, войдите и нажмите «Разрешить». Токен не нужен. В «Аккаунте» виден список подключённых приложений, «Отключить» сразу закрывает доступ.
- New AI assistant tools: edit a task (title, notes, due date, who it waits for) and a Weekly Review summary.
  - RU: Новые инструменты для AI-ассистентов: правка задачи (название, заметки, срок, кого ждём) и сводка для Weekly Review.

### Changed
- It is now easy to see that tasks can be reordered: the ⠿ handle shows on hover, and a one-time hint explains drag and Alt+↑↓.
  - RU: Теперь видно, что задачи можно переставлять: при наведении появляется ⠿, а разовая подсказка объясняет перетаскивание и Alt+↑↓.

### Fixed
- The installed app icon on macOS is green again instead of black.
  - RU: Иконка установленного приложения на macOS снова зелёная, а не чёрная.

### Security
- Every deploy now checks that the site sends its security headers. If one is missing, the deploy stops.
  - RU: Каждый деплой теперь проверяет, что сайт отдаёт заголовки безопасности. Если какого-то нет, деплой останавливается.

## [0.28.0] - 2026-10-03

### Added
- Connect Claude and other AI assistants over MCP: create a personal token under "Account", then capture, list, complete and move tasks from the assistant.
  - RU: Подключение Claude и других AI-ассистентов по MCP: создайте личный токен в «Аккаунте» и записывайте, смотрите, закрывайте и переносите задачи прямо из ассистента.

### Security
- MCP tokens are stored only as hashes, show when they were last used, and can be revoked at once.
  - RU: MCP-токены хранятся только в виде хеша, показывают, когда ими пользовались, и отзываются сразу.

## [0.27.0] - 2026-10-03

### Security
- A safety check when you link a sign-in method to your account now always runs.
  - RU: Проверка безопасности при привязке способа входа к аккаунту теперь работает всегда.

## [0.26.0] - 2026-10-02

### Added
- Inbox tasks have a "→ Project" button: pick a project or create a new one right there. The task dialog's project list also has "+ New project".
  - RU: У задач в Inbox есть кнопка «→ Project»: выберите проект или сразу создайте новый. В списке проектов в карточке задачи тоже есть «+ Новый проект».
- A project page has its own "Add a task" field: what you type there goes straight into that project. Elsewhere, a message tells you where a new task went, with Undo.
  - RU: На странице проекта есть своё поле «Добавить задачу»: всё, что вы там пишете, попадает сразу в этот проект. В других разделах сообщение показывает, куда ушла новая задача, и её можно отменить.
- After you move a task from the Inbox to Next, the message offers your usual @contexts: one tap adds one, so the Next filter works.
  - RU: Когда вы переносите задачу из Inbox в Next, сообщение предлагает ваши обычные @контексты: одно нажатие — и контекст добавлен, фильтр в Next работает.
- The "First steps" checklist links to the Telegram bot.
  - RU: В чек-листе «Первые шаги» есть ссылка на Telegram-бота.

### Changed
- The Back button and the phone's back gesture now move between sections, projects and an open task instead of leaving the app. Each section has its own address, so a reload keeps you where you were.
  - RU: Кнопка «Назад» и жест «назад» на телефоне теперь переходят между разделами, проектами и открытой задачей, а не уводят из приложения. У каждого раздела свой адрес, и после перезагрузки вы остаётесь там же.
- The Projects screen has a single labelled "New project" field. Pressing Create with an empty name tells you what's missing, and a new project is confirmed with a message.
  - RU: На экране проектов осталось одно подписанное поле «Новый проект». «Создать» без названия подсказывает, чего не хватает, а созданный проект подтверждается сообщением.
- In Russian, the GTD list names (Inbox, Next, Waiting, Projects, Someday, Reference, Weekly Review) are now used the same way everywhere — in the app, on the site and in the bot — with the text around them in Russian.
  - RU: В русской версии названия списков GTD (Inbox, Next, Waiting, Projects, Someday, Reference, Weekly Review) теперь везде одинаковые — в приложении, на сайте и в боте, а текст вокруг них по-русски.
- On a touch screen, tasks have a ⠿ handle: drag it to reorder right away, without holding. A one-time tip explains how to reorder.
  - RU: На сенсорном экране у задач есть ручка ⠿: потяните за неё, чтобы сразу переставить задачу, без удержания. Разовая подсказка объясняет, как переставлять.
- On a wide screen, the capture button now says "Add" next to its icon.
  - RU: На широком экране у кнопки добавления рядом со значком есть подпись «Добавить».

### Fixed
- On a phone, the checkbox and the task number are easier to tap: each now has a finger-sized area.
  - RU: На телефоне галочку и номер задачи легче нажать: у каждого теперь зона под палец.
- After the "First steps" card goes away, the Inbox no longer leaves an empty gap above the capture field.
  - RU: Когда карточка «Первые шаги» исчезает, над полем ввода в Inbox больше не остаётся пустого места.
- The sign-in buttons are the same width and say the same thing ("Sign in with…"), and the Telegram button no longer looks disabled.
  - RU: Кнопки входа одной ширины и начинаются одинаково («Войти…»), а кнопка Telegram больше не выглядит выключенной.
- A /ru/ address now opens the Russian site instead of a "Page not found" error, and a wrong address always shows a proper "Page not found" page.
  - RU: Адрес /ru/ теперь открывает русский сайт, а не ошибку «Страница не найдена», а неверный адрес всегда показывает нормальную страницу «Страница не найдена».

## [0.25.0] - 2026-10-02

### Fixed
- The home and info pages no longer scroll down a little each time you switch back to the browser while the cookie banner is open.
  - RU: Главная и информационные страницы больше не прокручиваются немного вниз каждый раз, когда вы возвращаетесь в браузер при открытом баннере cookie.

## [0.24.0] - 2026-10-01

### Changed
- The home page loads faster: the Google and Telegram sign-in buttons now load only once the sign-in box is on screen.
  - RU: Главная страница грузится быстрее: кнопки входа через Google и Telegram загружаются, только когда блок входа появился на экране.
- In the cookie banner, Accept and Decline now look the same and are the same size, so declining is as easy as accepting.
  - RU: В баннере cookie кнопки «Принять» и «Отклонить» теперь одинаковые на вид и по размеру — отказаться так же просто, как согласиться.

### Fixed
- The home page fits a narrow screen or 400% zoom without scrolling sideways, and every public page marks its main content and headings properly for screen readers.
  - RU: Главная страница помещается на узком экране и при увеличении 400 % без прокрутки вбок, а у всех публичных страниц основное содержимое и заголовки правильно размечены для экранных чтецов.
- "Sign out" in the account menu now works with the Space key as well as Enter.
  - RU: «Выйти» в меню аккаунта теперь срабатывает и от пробела, а не только от Enter.

## [0.23.0] - 2026-10-01

### Security
- The server now runs with the latest OpenSSL security fixes.
  - RU: Сервер работает с последними исправлениями безопасности OpenSSL.

## [0.22.0] - 2026-10-01

### Fixed
- Reminders keep arriving on time after a brief database hiccup, instead of being delayed until the next attempt.
  - RU: Напоминания приходят вовремя и после короткого сбоя связи с базой, а не откладываются до следующей попытки.

## [0.21.0] - 2026-09-30

### Changed
- Pages open faster: the site now sends them compressed. Grey hint text is a little darker and easier to read.
  - RU: Страницы открываются быстрее — сайт теперь отдаёт их сжатыми. Серый текст подсказок стал чуть темнее и читается легче.

### Fixed
- The app menu works from the keyboard: Tab reaches every section, and on a phone the open menu keeps focus inside and returns it to the menu button when it closes.
  - RU: Меню приложения работает с клавиатуры: Tab доходит до каждого раздела, а на телефоне открытое меню держит фокус внутри и возвращает его на кнопку меню, когда закрывается.
- The task card works with screen readers: every field has a label, the "done" checkbox is named after its task, and closing the card brings you back to the task you opened.
  - RU: Карточка задачи работает с экранным чтецом: у каждого поля есть подпись, галочка «выполнено» называется по своей задаче, а после закрытия карточки ты снова на той задаче, которую открыл.
- The sign-in page no longer jumps when the sign-in buttons appear.
  - RU: Страница входа больше не прыгает, когда появляются кнопки входа.
- The cookie banner no longer hides the button or link you reach with Tab.
  - RU: Баннер cookie больше не закрывает кнопку или ссылку, на которую переходишь по Tab.

## [0.20.0] - 2026-09-29

### Security
- Signing in with the Telegram bot now asks you to tap the number shown on the website, and the bot shows which browser and IP address asked — someone else's link can't get into your account with one tap.
  - RU: Вход через Telegram-бота теперь просит нажать число, показанное на сайте, а бот показывает, из какого браузера и с какого IP пришёл запрос, — чужая ссылка не откроет твой аккаунт одним нажатием.
- A sign-in link from /login in the bot opens a page that shows whose account it is, and signs you in only when you press the button.
  - RU: Ссылка входа из /login в боте открывает страницу, где видно, чей это аккаунт, и входит только по кнопке.
- Sessions end after 90 days without visits, and "Sign out on all devices" in Account signs you out everywhere at once. Signing out also erases unsaved drafts in this browser.
  - RU: Сессия заканчивается через 90 дней без заходов, а «Выйти на всех устройствах» в «Аккаунте» выходит отовсюду сразу. При выходе стираются и несохранённые черновики в этом браузере.
- The bot no longer answers in group chats, so sign-in links and tasks never show up there.
  - RU: Бот больше не отвечает в групповых чатах — ссылки входа и задачи туда не попадают.
- Stronger protection against requests from other websites and against a flood of sign-in emails; security headers on every page.
  - RU: Защита от запросов с чужих сайтов и от потока писем с кодом входа стала строже; на всех страницах — заголовки безопасности.

## [0.19.0] - 2026-09-28

### Security
- Sign-in codes sent by email are better protected against guessing: after too many wrong codes, signing in with a code to that address is paused for 24 hours, and the number of code emails per day is limited.
  - RU: Коды входа из письма надёжнее защищены от подбора: после слишком многих неверных кодов вход по коду на этот адрес закрывается на сутки, а число писем с кодом в день ограничено.
- Error reports no longer include sign-in links, cookies or service secrets.
  - RU: В отчёты об ошибках больше не попадают ссылки для входа, cookie и служебные секреты.

## [0.18.0] - 2026-09-28

### Added
- The Inbox now shows what to do next: tasks that are overdue or due in the next 3 days, then your Next actions. Overdue dates are marked in red.
  - RU: Во «Входящих» теперь видно, что делать дальше: просроченные задачи и задачи со сроком в ближайшие 3 дня, а за ними — Next. Просроченные даты выделены красным.
- Choose how a project shows completed tasks: hide them, keep them in the list, or show them in a separate collapsible section.
  - RU: В проекте можно выбрать, как показывать выполненные задачи: скрыть, оставить в списке или вынести в отдельный сворачиваемый блок.
- Reorder tasks by drag and drop in Inbox, Next, Waiting, Someday and projects — with the mouse, by holding a task on a phone, or with Alt+↑/↓.
  - RU: Задачи можно переставлять перетаскиванием во «Входящих», Next, Waiting, Someday и в проектах — мышью, долгим нажатием на телефоне или Alt+↑/↓.

## [0.17.0] - 2026-09-28

### Added
- A "What's new" page with the history of changes; the current version is shown at the bottom of every page and in the app menu.
  - RU: Страница «Что нового» с историей изменений; текущая версия — внизу каждой страницы и в меню приложения.

## [0.16.0] - 2026-09-27

### Fixed
- Link previews and uptime monitors that check the site with a HEAD request no longer get an error.
  - RU: Превью ссылок и мониторинги доступности, которые проверяют сайт HEAD-запросом, больше не получают ошибку.

## [0.15.0] - 2026-09-27

### Added
- A cookie banner: accept or decline Google Analytics cookies, and change your mind any time via "Cookie settings".
  - RU: Баннер cookie: cookie Google Analytics можно принять или отклонить, а передумать — в «Настройках cookie».

## [0.14.0] - 2026-09-27

### Added
- The title in a task card understands #project, @context and dates, with the same suggestions as the capture field.
  - RU: Название в карточке задачи понимает #проект, @контекст и даты — с теми же подсказками, что и поле захвата.

### Changed
- Click anywhere on a task to open it.
  - RU: Задача открывается кликом в любом месте карточки.

## [0.13.0] - 2026-09-26

### Added
- Sign in with Telegram in one click on a computer, or link Telegram in Account; on phones the bot link works as before.
  - RU: Вход через Telegram в один клик на компьютере, привязка Telegram в «Аккаунте»; на телефоне — как раньше, через бота.

## [0.12.0] - 2026-09-26

### Added
- A privacy policy: what we store, what analytics receive and how to delete your account.
  - RU: Политика конфиденциальности: что мы храним, что получает аналитика и как удалить аккаунт.
- GTD is open source (MIT): the site links to the code on GitHub and to a guide for running your own copy.
  - RU: GTD — открытый код (MIT): на сайте есть ссылки на код на GitHub и инструкция, как поднять свою копию.

## [0.11.0] - 2026-09-26

### Added
- The browser tab shows the current section and the number of tasks in the Inbox, never task text.
  - RU: Во вкладке браузера — раздел и число задач во Входящих, но никогда не текст задач.

### Fixed
- An expired sign-in link from the bot opens a page that explains what to do next.
  - RU: Устаревшая ссылка входа из бота открывает страницу, где объяснено, что делать дальше.
- Old buttons in the bot always respond instead of spinning.
  - RU: Старые кнопки в боте всегда отвечают, а не крутятся бесконечно.
- Numbers like "version 1.05" are no longer taken for a date, and a capitalized time like "At 18:30" is understood.
  - RU: Числа вроде «версия 1.05» больше не принимаются за дату, а «В 10:00» с большой буквы понимается как время.

## [0.10.0] - 2026-09-26

### Added
- GTD in English: the site, the Telegram bot and sign-in emails. The language is picked automatically and can be changed in Account.
  - RU: GTD на английском: сайт, Telegram-бот и письма для входа. Язык выбирается сам, сменить его можно в «Аккаунте».
- Capture understands English dates and times: "tomorrow at 10am", "next monday", "in 2 hours".
  - RU: Захват понимает даты и время по-английски: «tomorrow at 10am», «next monday», «in 2 hours».

### Fixed
- Empty lists (Next, Waiting, Someday, Reference, Calendar) failed to open.
  - RU: Пустые списки (Next, Waiting, Someday, Reference, Календарь) не открывались.

## [0.9.0] - 2026-09-26

### Added
- Install GTD on your phone's home screen like an app.
  - RU: GTD можно поставить на экран телефона как приложение.
- A clear "Page not found" page instead of a bare error.
  - RU: Понятная страница «Страница не найдена» вместо голой ошибки.

## [0.8.0] - 2026-09-26

### Changed
- New logo and app icons; the site now uses the logo's teal colour.
  - RU: Новый логотип и иконки; сайт теперь в бирюзовом цвете логотипа.

## [0.7.0] - 2026-09-26

### Added
- A home page for visitors and a "How it works" page about the GTD method, in Russian and English.
  - RU: Главная страница для гостей и страница «Как это работает» о методе GTD — на русском и английском.
- A getting-started checklist, and hints with examples in empty lists.
  - RU: Чек-лист первых шагов и подсказки с примерами в пустых списках.
- The bot explains how to start (/start, /about) and gives a tip after your first task.
  - RU: Бот объясняет, как начать (/start, /about), и подсказывает после первой задачи.
- Hotkeys C and N jump to the capture field.
  - RU: Горячие клавиши C и N — сразу к полю захвата.

### Security
- Fixed a flaw that could reveal the name of another user's project.
  - RU: Закрыта уязвимость, через которую можно было увидеть название чужого проекта.

## [0.6.0] - 2026-09-26

### Added
- Every task has its own number (#1, #2…) and a link that opens it.
  - RU: У каждой задачи свой номер (#1, #2…) и ссылка, которая её открывает.
- On phones: a slide-out menu, bigger buttons and an Undo toast (5, 10 or 30 seconds, set in Account).
  - RU: На телефоне — выезжающее меню, крупные кнопки и «Отменить» (5, 10 или 30 секунд, настраивается в «Аккаунте»).
- Unsaved text in the capture field survives a page reload; the lists can be navigated with the keyboard.
  - RU: Недописанный текст в поле захвата не пропадает при перезагрузке; по спискам можно ходить с клавиатуры.

### Fixed
- Actions no longer fail for a moment right after an update.
  - RU: Действия больше не сбоят на короткое время сразу после обновления.

### Security
- Error reports no longer contain request contents or personal data.
  - RU: Отчёты об ошибках больше не содержат содержимого запросов и личных данных.

## [0.5.0] - 2026-09-25

### Changed
- The capture field sits in the middle of the Inbox and keeps focus after adding, so you can capture several tasks in a row.
  - RU: Поле захвата — в центре Inbox и остаётся в фокусе после добавления: можно записать несколько задач подряд.
- The GTD logo in the top left opens the Inbox.
  - RU: Логотип GTD слева вверху открывает Входящие.

## [0.4.0] - 2026-09-25

### Added
- Rename projects.
  - RU: Проекты можно переименовывать.
- Delete a project together with its tasks, or keep the tasks without a project.
  - RU: Проект можно удалить вместе с задачами или оставить задачи без проекта.

## [0.3.0] - 2026-09-25

### Added
- Bot buttons to get started and to add an email.
  - RU: Кнопки бота «Начать» и «Добавить email».

### Changed
- Reminders are checked every minute and never arrive twice.
  - RU: Напоминания проверяются каждую минуту и никогда не приходят дважды.

## [0.2.0] - 2026-09-25

### Added
- Link an email to your account right from the bot with /email.
  - RU: Почту можно привязать к аккаунту прямо из бота командой /email.
- Linking a sign-in method that already has its own tasks offers to merge the two accounts.
  - RU: Если у привязываемого способа входа уже есть свои задачи, GTD предложит объединить аккаунты.
- The capture field suggests your existing @contexts and #projects.
  - RU: Поле захвата подсказывает уже существующие @контексты и #проекты.

### Fixed
- Projects with Cyrillic names are always found; "version 1.2" in a task is no longer read as 1 February.
  - RU: Проекты с русскими названиями находятся всегда; «версия 1.2» в задаче больше не считается 1 февраля.

## [0.1.0] - 2026-09-25

### Added
- Capture tasks on the site or by messaging the Telegram bot, then sort them into Next, Waiting, Someday, Reference and projects, with reminders and a weekly review.
  - RU: Записывай задачи на сайте или сообщением Telegram-боту, потом разбирай по Next, Waiting, Someday, Reference и проектам — с напоминаниями и еженедельным обзором.
- Sign in with Google, a one-time email code or Telegram; methods with the same email share one account.
  - RU: Вход через Google, одноразовый код на почту или Telegram; способы входа с одной почтой — один аккаунт.

[Unreleased]: https://github.com/alxndr-bnd/gtd/compare/v0.79.0...HEAD
[0.79.0]: https://github.com/alxndr-bnd/gtd/compare/v0.78.0...v0.79.0
[0.78.0]: https://github.com/alxndr-bnd/gtd/compare/v0.77.0...v0.78.0
[0.77.0]: https://github.com/alxndr-bnd/gtd/compare/v0.76.0...v0.77.0
[0.76.0]: https://github.com/alxndr-bnd/gtd/compare/v0.75.0...v0.76.0
[0.75.0]: https://github.com/alxndr-bnd/gtd/compare/v0.74.0...v0.75.0
[0.74.0]: https://github.com/alxndr-bnd/gtd/compare/v0.73.0...v0.74.0
[0.73.0]: https://github.com/alxndr-bnd/gtd/compare/v0.72.0...v0.73.0
[0.72.0]: https://github.com/alxndr-bnd/gtd/compare/v0.71.0...v0.72.0
[0.71.0]: https://github.com/alxndr-bnd/gtd/compare/v0.70.0...v0.71.0
[0.70.0]: https://github.com/alxndr-bnd/gtd/compare/v0.69.0...v0.70.0
[0.69.0]: https://github.com/alxndr-bnd/gtd/compare/v0.68.0...v0.69.0
[0.68.0]: https://github.com/alxndr-bnd/gtd/compare/v0.67.0...v0.68.0
[0.67.0]: https://github.com/alxndr-bnd/gtd/compare/v0.66.0...v0.67.0
[0.66.0]: https://github.com/alxndr-bnd/gtd/compare/v0.65.0...v0.66.0
[0.65.0]: https://github.com/alxndr-bnd/gtd/compare/v0.64.0...v0.65.0
[0.64.0]: https://github.com/alxndr-bnd/gtd/compare/v0.63.0...v0.64.0
[0.63.0]: https://github.com/alxndr-bnd/gtd/compare/v0.62.0...v0.63.0
[0.62.0]: https://github.com/alxndr-bnd/gtd/compare/v0.61.0...v0.62.0
[0.61.0]: https://github.com/alxndr-bnd/gtd/compare/v0.60.0...v0.61.0
[0.60.0]: https://github.com/alxndr-bnd/gtd/compare/v0.59.0...v0.60.0
[0.59.0]: https://github.com/alxndr-bnd/gtd/compare/v0.58.0...v0.59.0
[0.58.0]: https://github.com/alxndr-bnd/gtd/compare/v0.57.0...v0.58.0
[0.57.0]: https://github.com/alxndr-bnd/gtd/compare/v0.56.0...v0.57.0
[0.56.0]: https://github.com/alxndr-bnd/gtd/compare/v0.55.0...v0.56.0
[0.55.0]: https://github.com/alxndr-bnd/gtd/compare/v0.54.0...v0.55.0
[0.54.0]: https://github.com/alxndr-bnd/gtd/compare/v0.53.0...v0.54.0
[0.53.0]: https://github.com/alxndr-bnd/gtd/compare/v0.52.0...v0.53.0
[0.52.0]: https://github.com/alxndr-bnd/gtd/compare/v0.51.0...v0.52.0
[0.51.0]: https://github.com/alxndr-bnd/gtd/compare/v0.50.0...v0.51.0
[0.50.0]: https://github.com/alxndr-bnd/gtd/compare/v0.49.0...v0.50.0
[0.49.0]: https://github.com/alxndr-bnd/gtd/compare/v0.48.0...v0.49.0
[0.48.0]: https://github.com/alxndr-bnd/gtd/compare/v0.47.0...v0.48.0
[0.47.0]: https://github.com/alxndr-bnd/gtd/compare/v0.46.0...v0.47.0
[0.46.0]: https://github.com/alxndr-bnd/gtd/compare/v0.45.0...v0.46.0
[0.45.0]: https://github.com/alxndr-bnd/gtd/compare/v0.44.0...v0.45.0
[0.44.0]: https://github.com/alxndr-bnd/gtd/compare/v0.43.0...v0.44.0
[0.43.0]: https://github.com/alxndr-bnd/gtd/compare/v0.42.0...v0.43.0
[0.42.0]: https://github.com/alxndr-bnd/gtd/compare/v0.41.0...v0.42.0
[0.41.0]: https://github.com/alxndr-bnd/gtd/compare/v0.40.0...v0.41.0
[0.40.0]: https://github.com/alxndr-bnd/gtd/compare/v0.39.0...v0.40.0
[0.39.0]: https://github.com/alxndr-bnd/gtd/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/alxndr-bnd/gtd/compare/v0.37.0...v0.38.0
[0.37.0]: https://github.com/alxndr-bnd/gtd/compare/v0.36.0...v0.37.0
[0.36.0]: https://github.com/alxndr-bnd/gtd/compare/v0.35.0...v0.36.0
[0.35.0]: https://github.com/alxndr-bnd/gtd/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/alxndr-bnd/gtd/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/alxndr-bnd/gtd/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/alxndr-bnd/gtd/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/alxndr-bnd/gtd/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/alxndr-bnd/gtd/compare/v0.29.0...v0.30.0
[0.29.0]: https://github.com/alxndr-bnd/gtd/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/alxndr-bnd/gtd/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/alxndr-bnd/gtd/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/alxndr-bnd/gtd/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/alxndr-bnd/gtd/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/alxndr-bnd/gtd/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/alxndr-bnd/gtd/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/alxndr-bnd/gtd/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/alxndr-bnd/gtd/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/alxndr-bnd/gtd/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/alxndr-bnd/gtd/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/alxndr-bnd/gtd/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/alxndr-bnd/gtd/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/alxndr-bnd/gtd/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/alxndr-bnd/gtd/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/alxndr-bnd/gtd/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/alxndr-bnd/gtd/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/alxndr-bnd/gtd/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/alxndr-bnd/gtd/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/alxndr-bnd/gtd/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/alxndr-bnd/gtd/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/alxndr-bnd/gtd/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/alxndr-bnd/gtd/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/alxndr-bnd/gtd/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/alxndr-bnd/gtd/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/alxndr-bnd/gtd/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/alxndr-bnd/gtd/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/alxndr-bnd/gtd/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/alxndr-bnd/gtd/releases/tag/v0.1.0
