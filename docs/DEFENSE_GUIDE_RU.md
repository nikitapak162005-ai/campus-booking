# Конспект к защите (для себя)

Защита идёт на английском, поэтому готовые ответы ниже даны на английском. Пояснения — на русском.
Прочитай этот файл целиком минимум два раза и обязательно пройди «Порядок изучения кода»:
на защите спрашивают «почему», и ответ «так сгенерировал ИИ» не засчитают.

---

## 1. Проект за две минуты

**Что делает:** студенты бронируют аудитории университета. Главная гарантия: одну аудиторию нельзя
забронировать дважды на пересекающееся время, даже если 30 человек жмут «Забронировать» одновременно.

**Из чего состоит** (`docker-compose.yml`):

```
клиент -> nginx :8080 -> api-1 ┐
                     -> api-2  ├-> PostgreSQL (вся правда хранится здесь)
                     -> api-3 ┘-> Redis (только кэш)
migrate - одноразовый контейнер: создаёт таблицы (Alembic) и заливает демо-данные
```

* **nginx** раздаёт запросы трём копиям API по кругу (round robin). Если одна копия упала,
  запросы идут в две другие.
* **api-1/2/3** — одинаковые копии FastAPI-приложения. Они stateless: ничего не хранят у себя,
  поэтому любой запрос может обработать любая копия.
* **PostgreSQL** — единственный источник правды. Там же блокировки и ограничения, которые не дают
  забронировать дважды.
* **Redis** — кэш списка аудиторий (на 30 секунд) и счётчик неудачных входов. Если Redis упадёт,
  всё продолжит работать, только чуть медленнее.

**Две главные защиты от двойного бронирования:**
1. **Блокировка строк** (`SELECT ... FOR NO KEY UPDATE`): второй запрос на ту же аудиторию ждёт,
   пока первый закончит, а потом видит, что слот занят, и получает `409`.
2. **Ограничение в самой БД** (`EXCLUDE USING gist`): даже если в коде будет ошибка, PostgreSQL
   не даст сохранить две пересекающиеся активные брони одной аудитории.

**Идемпотентность:** у каждого `POST /bookings` есть заголовок `Idempotency-Key`. Если клиент
не дождался ответа (таймаут) и отправил запрос ещё раз с тем же ключом, он получит **ту же** бронь,
а не вторую.

---

## 2. Порядок изучения кода (около 2 часов)

| # | Файл | Что понять |
|---|---|---|
| 1 | `docker-compose.yml` | какие контейнеры есть, порядок запуска (`depends_on` + `condition`), health checks, volume `pgdata` |
| 2 | `nginx/nginx.conf` | `upstream` из трёх серверов, `zone` (общий round robin для всех worker-процессов), `resolve`, `proxy_next_upstream` |
| 3 | `migrations/versions/0001_initial.py` | 8 таблиц, внешние ключи, CHECK, **EXCLUDE**, индексы |
| 4 | `app/models.py` | те же таблицы как Python-классы |
| 5 | `app/rules.py` | правила брони простыми функциями: часы 08–22, максимум 3 часа, шаг 15 минут, отмена за 1 час |
| 6 | `app/idempotency.py` | `run_once`: сначала вставить ключ, потом выполнить работу, всё в одной транзакции |
| 7 | `app/services/bookings.py` | `create`: блокировки (студент, потом аудитория), лимит 3 брони, проверка пересечения |
| 8 | `app/routers/bookings.py` | как HTTP-запрос доходит до сервиса через `run_once` |
| 9 | `app/security.py` | bcrypt, JWT, `get_current_user`, `require_admin` (RBAC) |
| 10 | `app/services/rooms.py`, `app/cache.py` | cache-aside: сначала Redis, если пусто, то БД и сохранить в Redis; сброс кэша при изменениях |
| 11 | `app/main.py` | обработчики ошибок: `DomainError` → JSON, `OperationalError` → 503, health checks |
| 12 | `tests/integration/test_concurrency_and_faults.py` | как доказываем, что гонок нет |
| 13 | `scripts/chaos.py` | эксперименты с отказами |

Попробуй сам: открой http://localhost:8080/docs, нажми **Authorize**, войди под студентом и
забронируй аудиторию. Потом повтори запрос с тем же `Idempotency-Key` и с новым ключом.

---

## 3. Демо на защите (10 минут)

Подготовка до защиты: `git clone <repo>` в **новую** папку (бриф требует запуск из чистого клона).

| Мин | Что делаешь | Что говоришь |
|---|---|---|
| 0–1 | `docker compose up -d --build`, затем `docker compose ps` | "The whole stack starts with one command: Postgres and Redis first, then migrations, then three API replicas, then nginx." |
| 1–2 | Слайды 1–3: проблема, требования, HLD | |
| 2–3 | Слайды 4–5: ERD и LLD | "Eight tables in 3NF. The EXCLUDE constraint makes double booking impossible at the database level." |
| 3–6 | Swagger `localhost:8080/docs`: логин студентом → поиск аудиторий (второй раз `X-Cache: HIT`) → бронь → тот же запрос с тем же ключом (`Idempotent-Replayed: true`) → новый ключ (`409 slot_taken`) → вход админом → `/admin/stats` | "Same key, same booking. New key, the slot is taken." |
| 6–8 | `python scripts/chaos.py` (около минуты) | "Now I kill one replica during 30 bookings, stop Redis and stop Postgres - everything passes." |
| 8–9 | `docker compose run --rm tests` (около 25 секунд) | "82 tests, 97 % coverage, including concurrency tests." |
| 9–10 | Слайды 6–9: concurrency, CAP, тесты, бенчмарк | |

Если что-то не запустилось, покажи `docs/results/` (там реальные отчёты), но живой запуск важнее
(бриф, PI 2.3).

---

## 4. Понятия простыми словами

* **Idempotency (идемпотентность)** — повтор одного и того же запроса даёт тот же результат, а не
  новый эффект. У нас: ключ + хэш тела сохраняются в `idempotency_keys` вместе с ответом.
* **Row lock (блокировка строки)** — «я работаю с этой строкой, остальные подождите». `FOR NO KEY UPDATE`
  блокирует строку от таких же блокировок, но разрешает вставлять записи, которые на неё ссылаются.
* **Deadlock (взаимная блокировка)** — A ждёт B, а B ждёт A. PostgreSQL замечает это и убивает одну
  транзакцию. Мы избегаем этого фиксированным порядком блокировок (сначала студент, потом аудитория).
* **EXCLUDE constraint** — как UNIQUE, только «нельзя двух строк, у которых room_id равен **и**
  интервалы времени пересекаются». Нужно расширение `btree_gist`.
* **3NF** — каждый факт хранится в одном месте. Название аудитории хранится в `rooms`, а не в каждой
  брони; оборудование — в отдельной таблице со связью многие-ко-многим.
* **CAP** — при разрыве сети приходится выбирать: согласованность (C) или доступность (A).
  **PACELC** добавляет: даже без разрыва (Else) выбираешь между задержкой (L) и согласованностью (C).
  **Мы — PC/EC для броней:** без БД бронь не принимаем (503), в норме платим задержкой за блокировки.
  Список аудиторий читаем из кэша (EL): он может быть устаревшим до 30 секунд, и это не страшно.
* **Load balancing / round robin** — nginx отдаёт запросы по очереди: 1, 2, 3, 1, 2, 3, …
* **Health check** — команда, по которой Docker понимает, что контейнер жив и готов.
* **Cache-aside** — сначала смотрим в кэш; если там пусто, читаем из БД и кладём в кэш.

---

## 5. Вопросы комиссии из брифа: готовые ответы

**Q: Where does your system sit in the CAP / PACELC spectrum, and what happens if latency spikes or a replica restarts?**
> For bookings we are CP and, in PACELC terms, PC/EC. PostgreSQL is the single source of truth; if the API
> cannot reach it, it returns 503 and accepts nothing - a double booking is worse than a minute of
> unavailability. In normal operation we pay latency for consistency: bookings of one room are
> serialised by a row lock. The room catalogue is cached in Redis for 30 seconds, so those reads are EL.
> If latency spikes, the connect timeout (3 s) and statement timeout (5 s) turn it into a 503 instead of a hang.
> If an API replica restarts, nginx sends traffic to the other two; a POST that was in flight gets a 502,
> and the client retries with the same Idempotency-Key, so nothing is lost or duplicated - our chaos test
> killed api-2 during 30 bookings and all 30 existed exactly once.

**Q: Two concurrent requests hit your critical endpoint at the same moment. What happens?**
> Both open a transaction. Each first inserts its idempotency key, then locks the student row and then the
> room row with SELECT ... FOR NO KEY UPDATE. The first one gets the room lock; the second waits on it.
> The first checks that the slot is free, inserts the booking and commits. The second then continues,
> sees the new booking in its overlap check and returns 409 slot_taken. Even if the code missed it, the
> EXCLUDE constraint would reject the insert. We tested this: 20 threads, then 30 HTTP clients through three
> replicas - exactly one booking every time.

**Q: And when a client retries a timed-out request?**
> The retry carries the same Idempotency-Key. If the first attempt committed, the key row with the saved
> response exists, so we return it with Idempotent-Replayed: true and create nothing. If the first attempt
> is still running, the retry blocks on the unique index (user_id, key) until it finishes and then returns
> the same result. If the first attempt failed, its key row was rolled back, so the retry runs normally.
> The same key with a different body returns 422.

**Q: Why did you normalise and index these tables? How do migrations run on startup?**
> The schema is in 3NF: bookings reference rooms by id, rooms reference buildings, and equipment is a
> many-to-many table instead of a text list, so every fact is stored once. Indexes follow the real queries:
> (room_id, starts_at) for the schedule and the overlap check, (user_id, starts_at) for "my bookings" and the
> three-booking limit, plus the GiST index of the EXCLUDE constraint. Migrations: the migrate service runs
> alembic upgrade head and then an idempotent seed; the API containers depend on it with
> condition: service_completed_successfully, so they never start against an old schema.

**Q: Explain your docker-compose dependencies, health checks, networking and volumes.**
> Postgres and Redis have health checks (pg_isready, redis-cli ping). migrate starts when Postgres is healthy
> and must exit with 0. The three API replicas start after migrate and expose /health/live, which Docker
> checks every 10 seconds. nginx starts only when all three are healthy. Everything is on one private
> network; only nginx publishes port 8080. Postgres data lives in the named volume pgdata; Redis has no
> persistence because it is only a cache.

**Q: How do your integration tests isolate database state? What bottlenecks did the benchmarks show?**
> Tests run against a separate database, booking_test, which is dropped and rebuilt from the Alembic
> migrations at the start of every run; before each test all tables are truncated and re-seeded, and the
> Redis test database is flushed. Benchmarks: the first run showed only 1.13x from three replicas because the
> load generator - one Python process - was the bottleneck; the APIs were at 16-38 % CPU. With six client
> processes we measured 452 vs 198 requests per second (2.28x) and p95 340 ms. Now each API process is CPU-bound
> at about 100-130 % and Postgres is at 64 %, so the next limit is the database.

---

## 6. Каверзные вопросы

**Q: Why READ COMMITTED and not SERIALIZABLE?**
> SERIALIZABLE would also prevent the race, but conflicting transactions are aborted and the application must
> retry them. Explicit row locks under READ COMMITTED make the second request wait instead of fail, which is
> simpler and predictable, and the EXCLUDE constraint is the safety net.

**Q: Why FOR NO KEY UPDATE and not FOR UPDATE?**
> With FOR UPDATE our concurrency test deadlocked: inserting the idempotency key takes a FOR KEY SHARE lock on
> the user row through the foreign key, and FOR UPDATE conflicts with FOR KEY SHARE. Two requests of the same
> student each held KEY SHARE and waited for each other's UPDATE lock. FOR NO KEY UPDATE does not conflict with
> foreign-key locks but still serialises bookings.

**Q: Isn't nginx / PostgreSQL a single point of failure?**
> Yes, both are. In production nginx would run as two instances with a floating IP or behind a cloud load
> balancer, and PostgreSQL would get a synchronous standby with automatic failover (for example Patroni) -
> that keeps us CP. For this project I focused on the API tier and proved its fault tolerance.

**Q: Why is Redis not the source of truth for availability?**
> A cache can be stale; availability must be exact, so it is always read from Postgres. Redis only holds the
> room catalogue, which changes rarely, and admin changes invalidate it immediately.

**Q: Why does cancel not need an Idempotency-Key?**
> Cancel is idempotent by its nature: the booking ends in CANCELLED; a second cancel returns the same booking
> unchanged. Create is not naturally idempotent - each call would make a new row - so it needs a key.

**Q: Why UUIDs for users and bookings?**
> They can be generated by any replica without coordination and they do not reveal how many bookings exist.
> Rooms and buildings use small integers because they are reference data created by admins.

**Q: How is RBAC done? Can a student make themselves admin?**
> The role is stored in the users table and put into the JWT. Admin endpoints depend on require_admin, which
> returns 403 for students. Registration always creates a student, and unknown fields like "role" are
> rejected with 422.

**Q: How would you scale to 10x users?**
> More API replicas (they are stateless) - the benchmark shows near-linear gains while the API is CPU-bound.
> Then Postgres: connection pooling (PgBouncer), read replicas for schedules and searches, and longer caching
> of the catalogue. Writes stay on one primary, which is fine: ~1 800 bookings per day is a tiny write load.

**Q: What did AI do and what did you do?** (отвечай честно, как написано в `docs/AI_USE.md`;
слова «re-ran» говори, только если правда сам всё перезапустил по чек-листу ниже)
> I used Claude Code to generate the code, tests and documentation. I chose the topic and scope, re-ran the
> stack, the tests and the experiments myself, and studied each module so I can explain it.

---

## 7. Чек-лист перед защитой

- [ ] Создать **публичный** репозиторий на GitHub и запушить проект (см. README).
- [ ] Вписать ссылку на репозиторий на слайд 1 (`slides/slides.html`, затем `python scripts/build_slides.py`).
- [ ] Честно дописать свою часть в `docs/AI_USE.md` (пункт TODO).
- [ ] Спросить у **преподавателя** (не у одногруппника), можно ли защищаться одному и как тогда
      оцениваются PI 5.1/5.2 (коммиты команды и ревью PR).
- [ ] Сделать `git clone` в новую папку и проверить `docker compose up -d --build`, затем `docker compose run --rm tests`.
- [ ] Самому прогнать `python scripts/chaos.py` и `python scripts/loadtest.py`.
- [ ] Отрепетировать демо по таблице из раздела 3 с таймером (10 минут).
- [ ] Загрузить `slides/slides.pdf` до защиты.
