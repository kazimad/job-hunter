# Job Hunter

Ищет remote Android-вакансии на **justjoin.it** и **nofluffjobs.com**, отсеивает неподходящие,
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
./jh tailor           # сделать CV для подходящих (до max_cv_per_run за раз)
./jh tailor --key justjoin:<slug>   # CV для одной вакансии
./jh run              # fetch + tailor + уведомление macOS (это запускает расписание)
./jh excel            # обновить Excel-таблицу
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
| `jobhunter/sources/justjoin.py` | `GET justjoin.it/api/candidate-api/offers?categories=mobile` + детали вакансии |
| `jobhunter/sources/nofluffjobs.py` | `POST nofluffjobs.com/api/search/posting` + `GET /api/posting/<id>` |
| `jobhunter/filters.py` | быстрый фильтр по листингу, затем полный — по описанию, режиму работы и языкам |
| `jobhunter/pipeline.py` | дедуп (та же компания+должность, мультигородские посты, кросспостинг), пропуск компаний, под которые CV уже есть в `~/Desktop/CV_created` |
| `jobhunter/tailor.py` | запускает `claude -p` со скиллом cv-creator в `data/runs/<job>/`, парсит `RESULT_JSON` |
| `jobhunter/review.py` | локальная веб-очередь одобрения |
| `data/jobs.sqlite` | все вакансии и их статусы (не коммитится) |

Статусы: `new → rejected | matched → cv_ready | cv_error | cv_skipped → applied | skipped`.

## Добавить сайт

Новый модуль в `jobhunter/sources/` с `list_jobs() -> List[Job]` и `fetch_details(job) -> Job`,
регистрация в `jobhunter/sources/__init__.py` и имя в `config.json → sources`.
