# Job Hunter

Ищет remote Android-вакансии на 8 досках, 3 карьерных сайтах и ~40 ATS-бордах компаний (список ниже), отсеивает неподходящие,
для каждой подходящей делает CV + cover letter скиллом **cv-creator** (через `claude -p`)
и складывает их в очередь на одобрение. Отклик отправляешь ты сам — система ничего не сабмитит.

```
Пн 14:00 (launchd) ─► fetch ─► фильтры ─► tailor (claude -p + cv-creator) ─► уведомление
                                                                         └► ./jh review ─► ты: открыть отклик / ✓ отправил / пропустить
```

## Папка на рабочем столе

```
~/Desktop/Job Hunter/
├── Job Hunter - Applications.xlsx   # трекер откликов
├── Причины отсеивания.txt           # причина → сколько раз сработала (обновляется после каждого поиска)
└── CVs/<Компания> - Android/        # CV + Cover Letter (.docx и .pdf) на каждую вакансию
```

В таблице лист «Отклики»: колонки A–M заполняет система (компания, должность, ссылки, папка CV, ATS %, статус,
дата отклика), **«Результат»** (выпадающий список) и **«Заметки»** (жёлтые) — твои, система их не трогает.
Лист «Статистика» считает отправленные, результаты и конверсию формулами.
Если таблица открыта в Excel, запись откладывается до следующего запуска (`./jh excel` — синхронизировать вручную).

## Уведомления

После каждого `run` / `fetch` / `tailor` приходит уведомление macOS с отчётом (сколько новых, сколько подошло,
для каких компаний сделаны CV, сколько ждут отклика). При сбое тоже приходит уведомление.

Тот же отчёт, подробнее (со ссылками на вакансии и ATS %), приходит в **Telegram** от твоего бота. Подключение (один раз):

1. В Telegram: @BotFather → `/newbot` → скопировать токен.
2. `./jh telegram` → вставить токен (ввод скрыт) → написать боту любое сообщение. Chat id определится сам.
3. `./jh test-notify` — проверить.

Ошибки тоже приходят в Telegram (и в macOS):
- в отчёте помечается «(с ошибками)»: какой сайт не ответил или вернул 0 вакансий (значит, сменился API), для каких вакансий не получилось сделать CV и почему;
- если команда упала целиком — отдельное сообщение ❌ с текстом ошибки;
- если не запустился даже Python (сломан `.venv` и т.п.) — `jh` сам шлёт алерт через системный Python, хвост ошибки в `data/logs/last_error.txt`.

Токен и chat id лежат в `data/telegram.json` (права 600, в git не попадает).

## Команды

```bash
./jh fetch            # спарсить сайты, отфильтровать новые вакансии
./jh tailor           # сделать CV для подходящих (до max_cv_per_run = 25 за раз)
./jh tailor --key justjoin:<slug>   # CV для одной вакансии
./jh run              # fetch + tailor + уведомление macOS (это запускает расписание)
./jh excel            # обновить Excel-таблицу
./jh reasons          # обновить «Причины отсеивания.txt»
./jh recheck          # заново применить фильтры к очереди после смены настроек
./jh review           # очередь одобрения в браузере: http://localhost:8765
./jh list rejected    # вакансии по статусу: matched | cv_ready | cv_error | applied | skipped | rejected
```

Расписание (каждый понедельник 14:00 по Варшаве):

```bash
scripts/install_schedule.sh              # установить
scripts/install_schedule.sh --uninstall  # удалить
```

## Как устроено

| Файл | Что делает |
|---|---|
| `config.json` | ключевые слова, исключения, seniority, remote-only, блок по языкам (PL C1+, DE), лимит CV за запуск |
| `jobhunter/sources/*.py` | по модулю на сайт, см. «Источники» |
| `jobhunter/filters.py` | быстрый фильтр по листингу, затем полный — по описанию, режиму работы и языкам |
| `jobhunter/pipeline.py` | дедуп (та же компания+должность, мультигородские посты, кросспостинг), пропуск компаний, под которые CV уже есть в `~/Desktop/CV_created` |
| `jobhunter/tailor.py` | запускает `claude -p` со скиллом cv-creator в `data/runs/<job>/`, парсит `RESULT_JSON` |
| `jobhunter/review.py` | локальная веб-очередь одобрения |
| `data/jobs.sqlite` | все вакансии и их статусы (не коммитится) |

Статусы: `new → rejected | matched → cv_ready | cv_error | cv_skipped → applied | skipped`.

## Источники

| Сайт | Как получаем данные |
|---|---|
| justjoin.it | JSON API сайта, категория mobile |
| nofluffjobs.com | JSON API поиска (Android, mobile, remote) |
| solid.jobs | JSON API Angular-приложения (все IT-вакансии одним ответом) |
| bulldogjob.pl | `__NEXT_DATA__` страниц списка + JSON-LD вакансии |
| djinni.co | HTML-список (Android, full remote) + JSON-LD вакансии; отклик требует аккаунт djinni |
| remoteok.com | публичный JSON API (теги android, kotlin, mobile) |
| remotive.com | публичный JSON API (поиск android, kotlin, mobile developer) |
| weworkremotely.com | RSS программистских категорий (мобильной категории у них больше нет) |
| **GlobalLogic** | серверная страница поиска (android, kotlin), формат работы из тегов карточки |
| **Intellias** | WordPress REST API `career.intellias.com/wp-json/wp/v2/vacancy` |
| **DataArt** | API сайта `websitesapi.dataart.com` (все вакансии), remote — по тегам `Remote.<страна>` |

**pracuj.pl и theprotocol.it не подключены**: оба закрыты Cloudflare-проверкой на ботов, а обходить защиту
проект не будет. То же с **SoftServe** (защита Imperva/Incapsula).
GlobalLogic периодически отвечает защитой Imperva — тогда в отчёте будет ошибка, обходить её проект не будет.

Для международных досок есть фильтр по локации кандидата (`location_ok_any` в `config.json`):
вакансии «USA only», «LATAM» и т.п. отсеиваются, «Worldwide / Europe / EMEA / Poland» проходят.

## Стоп-лист компаний

`avoid_companies` в `config.json` — временно избегаемые компании (сейчас EPAM, TripAdvisor, TheFork).
Их вакансии отсеиваются, CV не делается. Совпадение по началу названия целыми словами:
«EPAM» ловит «EPAM Systems», но не «Epamedia». Убрал компанию из списка → `./jh recheck` не вернёт старые,
но новые вакансии снова будут проходить.

## Компании (config.json → `companies`)

Карьерные борды компаний через публичные API их ATS (`jobhunter/sources/ats.py`):
Ashby, Greenhouse, Lever (+EU), Recruitee, SmartRecruiters, Workable, Traffit, Personio, Workday,
Oracle HCM (Ciklum) и собственный API EPAM.

- **Аутсорс:** EPAM, Ciklum, Endava, N-iX, Exadel, Netguru, Capco, Scalo, Integral Solutions, ITEO, ITCraft, The Codest.

Добавить компанию — одна строка, например `{"name": "Acme", "ats": "greenhouse", "slug": "acme"}`.
Чтобы не завалить очередь одной компанией, от каждой берётся не больше `max_per_company` (2) вакансий.

## Фильтр по ставке

`desired_rate`: желаемая ставка из config.json. Зарплата каждой вакансии переводится в PLN/h B2B-эквивалент:

- период: день ÷ 8 ч, месяц ÷ 168 ч, год ÷ 2016 ч;
- валюта: курс НБП (api.nbp.pl), кэш на сутки в `data/rates.json`;
- UoP/brutto → B2B × 1.25 (на B2B сам платишь ZUS и налоги, нет оплачиваемого отпуска).

Вакансия проходит, если верх её вилки ≥ желаемой ставки минус допуск `tolerance_pct` (5%).
Явно ошибочный период (например «90–120 PLN/month») исправляется на часовой. Без указанной зарплаты — проходит (часто платят больше).
Ставка видна в очереди и в Excel («≈ 150–180 PLN/h B2B»). После смены настроек: `./jh recheck`.

## Добавить сайт

Новый модуль в `jobhunter/sources/` с `list_jobs() -> List[Job]` и `fetch_details(job) -> Job`,
регистрация в `jobhunter/sources/__init__.py` и имя в `config.json → sources`.
