Here’s the same Markdown file with **all `f1_` prefixes removed**. I also **kept Mermaid only for the DB/ER diagram** (section 2) and replaced the **query-flow Mermaid diagrams with ASCII**.

````markdown
# F1 Database — Compact Reference (Tables, Query Flows, Update Flows)

A compact reference of the F1 tables (meaning + fast queries + sample rows) plus diagrams for table dataflows, deep query flows (where each field comes from), and update flows (when a user submits a prediction and when a session finishes).

> Naming note: F1 tables do **not** use any prefix. The shared users table is `users`.

---

## 1) Tables presentation

### Index of F1 tables (bullet list)

- **seasons** — one row per season year  
- **weekends** — one row per GP weekend in a season (name + race date)  
- **sessions** — the sessions inside a weekend (qualifying / sprint / race or q1/q2/q3) with start time  
- **session_results** — official results for a session (position/points/status) + car number, linked to driver/team  
- **session_predictions** — one prediction per user per session, stored as JSON payload  
- **drivers** — driver roster *per season* (NOR 2024 ≠ NOR 2025)  
- **teams** — teams/constructors library  
- **users** — shared website users (players/admins/etc.)  
- **user_race_points** — points per user per weekend (used for charts/history)  
- **user_season_points** — total season points per user (fast leaderboard)

---

## Table: `seasons`

### What it represents
One row per F1 season (year).

### Columns (core)
- `id` (PK)
- `year` (UNIQUE)

### Fast queries
Get season id by year:
```sql
SELECT id FROM seasons WHERE year = 2026;
````

### Example rows (4–8)

| id | year |
| -: | ---: |
|  1 | 2024 |
|  2 | 2025 |
|  3 | 2026 |
|  4 | 2027 |

---

## Table: `weekends`

### What it represents

One row per GP weekend within a season. This is the “race weekend” anchor used by sessions and user weekend points.

### Columns (core)

* `id` (PK)
* `season_id` (FK → `seasons.id`)
* `name` (e.g., "Bahrain GP")
* `race_date` (DATE)

### Fast queries

Next upcoming weekend:

```sql
SELECT *
FROM weekends
WHERE race_date >= CURDATE()
ORDER BY race_date
LIMIT 1;
```

Season calendar:

```sql
SELECT id, name, race_date
FROM weekends
WHERE season_id = ?
ORDER BY race_date;
```

### Example rows (4–8)

|  id | season_id | name        | race_date  |
| --: | --------: | ----------- | ---------- |
| 101 |         3 | Bahrain GP  | 2026-03-08 |
| 107 |         3 | Monaco GP   | 2026-05-24 |
| 108 |         3 | Spanish GP  | 2026-05-31 |
| 109 |         3 | Canadian GP | 2026-06-07 |

---

## Table: `sessions`

### What it represents

Sessions within a GP weekend. Locking for predictions is driven by `starts_at` (application checks time vs this value).

### Columns (core)

* `id` (PK)
* `race_id` (FK → `weekends.id`)  ← weekend id
* `session_type` (STRING)
* `starts_at` (DATETIME)

### Fast queries

Sessions for a weekend:

```sql
SELECT id, session_type, starts_at
FROM sessions
WHERE race_id = ?
ORDER BY starts_at;
```

Find the qualifying session id for a weekend:

```sql
SELECT id
FROM sessions
WHERE race_id = ? AND session_type = 'qualifying'
LIMIT 1;
```

### Example rows (4–8)

|   id | race_id | session_type | starts_at           |
| ---: | ------: | ------------ | ------------------- |
| 5001 |     101 | qualifying   | 2026-03-07 15:00:00 |
| 5002 |     101 | race         | 2026-03-08 15:00:00 |
| 5101 |     107 | qualifying   | 2026-05-23 14:00:00 |
| 5102 |     107 | race         | 2026-05-24 13:00:00 |

---

## Table: `teams`

### What it represents

Teams/constructors library.

### Columns (core)

* `id` (PK)
* `name`
* `team_principal`

### Fast queries

List teams:

```sql
SELECT id, name, team_principal
FROM teams
ORDER BY name;
```

### Example rows (4–8)

| id | name            | team_principal |
| -: | --------------- | -------------- |
| 10 | Red Bull Racing | C. Horner      |
| 11 | Ferrari         | F. Vasseur     |
| 12 | McLaren         | A. Stella      |
| 13 | Mercedes        | T. Wolff       |

---

## Table: `drivers`

### What it represents

Driver roster **per season**. A driver is re-created each season (so you can keep season-specific metadata cleanly).

### Columns (core)

* `id` (PK)
* `code` (e.g., "NOR")
* `full_name`
* `season_id` (FK → `seasons.id`)
* `team_id` (FK → `teams.id`)

### Fast queries

Get all drivers for a season:

```sql
SELECT id, code, full_name, team_id
FROM drivers
WHERE season_id = ?
ORDER BY code;
```

### Example rows (4–8)

|   id | code | full_name       | season_id | team_id |
| ---: | ---- | --------------- | --------: | ------: |
| 1001 | VER  | Max Verstappen  |         3 |      10 |
| 1002 | LEC  | Charles Leclerc |         3 |      11 |
| 1003 | NOR  | Lando Norris    |         3 |      12 |
| 1004 | RUS  | George Russell  |         3 |      13 |

---

## Table: `users` (shared)

### What it represents

Shared site users (players/admins). This table is **not** prefixed.

### Columns (core)

* `id` (PK)
* `username`
* `timezone`

### Fast queries

Find user by username:

```sql
SELECT id, username, timezone
FROM users
WHERE username = ?;
```

### Example rows (4–8)

| id | username | timezone      |
| -: | -------- | ------------- |
| 21 | alice    | Europe/Vienna |
| 22 | bob      | Europe/Rome   |
| 23 | carlo    | Europe/Vienna |
| 24 | diana    | Europe/London |

---

## Table: `session_results`

### What it represents

The official classified results for a session.
Each row answers: **“In session X, car #N (driver/team) finished position P with points/status.”**

### Columns (core)

* `id` (PK)
* `session_id` (FK → `sessions.id`)
* `driver_id` (FK → `drivers.id`)
* `team_id` (FK → `teams.id`)
* `car_number` (INT)
* `position` (INT)
* `points` (INT)
* `status` (STRING, e.g. `classified`, `dnf`, `dns`, `dsq`)

### Fast queries

Results for a session (with driver + team info):

```sql
SELECT sr.position, sr.car_number, sr.points, sr.status,
       d.code, d.full_name,
       t.name AS team_name
FROM session_results sr
JOIN drivers d ON sr.driver_id = d.id
JOIN teams t ON sr.team_id = t.id
WHERE sr.session_id = ?
ORDER BY sr.position;
```

Driver performance within a season:

```sql
SELECT s.session_type, w.name AS weekend_name, w.race_date,
       sr.position, sr.points, sr.status, sr.car_number
FROM session_results sr
JOIN sessions s ON sr.session_id = s.id
JOIN weekends w ON s.race_id = w.id
WHERE sr.driver_id = ?
ORDER BY w.race_date, s.starts_at;
```

### Example rows (4–8)

|     id | session_id | driver_id | team_id | car_number | position | points | status     |
| -----: | ---------: | --------: | ------: | ---------: | -------: | -----: | ---------- |
| 300001 |       5001 |      1002 |      11 |         16 |        1 |      0 | classified |
| 300002 |       5001 |      1001 |      10 |          1 |        2 |      0 | classified |
| 300003 |       5002 |      1001 |      10 |          1 |        1 |     25 | classified |
| 300004 |       5002 |      1003 |      12 |          4 |        2 |     18 | classified |

---

## Table: `session_predictions`

### What it represents

One prediction per user per session. The prediction data is stored in `payload` (JSON string).

### Columns (core)

* `session_id` (PK, FK → `sessions.id`)
* `user_id` (PK, FK → `users.id`)
* `payload` (STRING; JSON)
* `created_at` (DATETIME)

### Payload examples

* Qualifying prediction (pole): `{"pole_car":16}`
* Race prediction (podium): `{"p1_car":1,"p2_car":4,"p3_car":16}`

### Fast queries

Get all predictions for a session:

```sql
SELECT user_id, payload, created_at
FROM session_predictions
WHERE session_id = ?
ORDER BY created_at;
```

Get one user’s predictions for a season (all sessions):

```sql
SELECT w.race_date, w.name AS weekend_name, s.session_type,
       sp.payload, sp.created_at
FROM session_predictions sp
JOIN sessions s ON sp.session_id = s.id
JOIN weekends w ON s.race_id = w.id
WHERE sp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date, s.starts_at;
```

### Example rows (4–8)

| session_id | user_id | payload                             | created_at          |
| ---------: | ------: | ----------------------------------- | ------------------- |
|       5001 |      21 | {"pole_car":16}                     | 2026-03-06 18:10:00 |
|       5002 |      21 | {"p1_car":1,"p2_car":4,"p3_car":16} | 2026-03-07 12:05:00 |
|       5101 |      22 | {"pole_car":1}                      | 2026-05-22 21:00:00 |
|       5102 |      22 | {"p1_car":1,"p2_car":16,"p3_car":4} | 2026-05-23 11:00:00 |

---

## Table: `user_race_points`

### What it represents

Points earned by each user for a specific weekend (race weekend). Used for charts and per-weekend history.

### Columns (core)

* `race_id` (PK, FK → `weekends.id`)
* `user_id` (PK, FK → `users.id`)
* `points` (INT)
* `computed_at` (DATETIME)

### Fast queries

User season progression (ordered by weekend date):

```sql
SELECT w.race_date, w.name AS weekend_name, urp.points
FROM user_race_points urp
JOIN weekends w ON urp.race_id = w.id
WHERE urp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date;
```

Leaderboard snapshot for a weekend:

```sql
SELECT user_id, points
FROM user_race_points
WHERE race_id = ?
ORDER BY points DESC;
```

### Example rows (4–8)

| race_id | user_id | points | computed_at         |
| ------: | ------: | -----: | ------------------- |
|     101 |      21 |     12 | 2026-03-08 18:00:00 |
|     101 |      22 |      8 | 2026-03-08 18:00:00 |
|     107 |      21 |      6 | 2026-05-24 18:00:00 |
|     107 |      22 |     10 | 2026-05-24 18:00:00 |

---

## Table: `user_season_points`

### What it represents

Total season points per user. This is the fast leaderboard source.

### Columns (core)

* `season_id` (PK, FK → `seasons.id`)
* `user_id` (PK, FK → `users.id`)
* `points` (INT)
* `computed_at` (DATETIME)

### Fast queries

Current season leaderboard:

```sql
SELECT user_id, points
FROM user_season_points
WHERE season_id = ?
ORDER BY points DESC
LIMIT 50;
```

### Example rows (4–8)

| season_id | user_id | points | computed_at         |
| --------: | ------: | -----: | ------------------- |
|         3 |      21 |     18 | 2026-05-24 20:00:00 |
|         3 |      22 |     18 | 2026-05-24 20:00:00 |
|         3 |      23 |     14 | 2026-05-24 20:00:00 |
|         3 |      24 |      9 | 2026-05-24 20:00:00 |

---

## 2) Dataflow of the tables (entity relationships)

```mermaid
erDiagram
  seasons ||--o{ weekends : "1 season -> many weekends"
  weekends ||--o{ sessions : "1 weekend -> many sessions"
  sessions ||--o{ session_results : "1 session -> many results"
  sessions ||--o{ session_predictions : "1 session -> many user predictions"

  seasons ||--o{ drivers : "1 season -> many drivers"
  teams ||--o{ drivers : "1 team -> many drivers"

  drivers ||--o{ session_results : "1 driver -> many session results"
  teams ||--o{ session_results : "1 team -> many session results"

  users ||--o{ session_predictions : "1 user -> many session predictions"
  users ||--o{ user_race_points : "1 user -> many weekend points"
  users ||--o{ user_season_points : "1 user -> many season totals"

  weekends ||--o{ user_race_points : "1 weekend -> many user points"
  seasons ||--o{ user_season_points : "1 season -> many user totals"
```

---

## 3) Dataflow of “deep” queries (where fields come from)

### Query Flow A — “User season progression chart”

What you want: “weekend date vs points” for one user in one season.

```sql
SELECT w.race_date, urp.points
FROM user_race_points urp
JOIN weekends w ON urp.race_id = w.id
WHERE urp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date;
```

ASCII flow:

```
user_race_points (user_id, race_id, points)
  | JOIN urp.race_id = w.id
  v
weekends (id, season_id, race_date)
```

### Query Flow B — “Current GP overview”

```sql
SELECT id, season_id, name, race_date
FROM weekends
WHERE race_date >= CURDATE()
ORDER BY race_date
LIMIT 1;
```

```sql
SELECT id, session_type, starts_at
FROM sessions
WHERE race_id = ?
ORDER BY starts_at;
```

ASCII flow:

```
CURDATE()
  |
  v
weekends (next by race_date)
  |
  | w.id -> sessions.race_id
  v
sessions (ordered by starts_at)
```

### Query Flow C — “Session results page (with driver + team)”

```sql
SELECT sr.position, sr.car_number, sr.points, sr.status,
       d.code, d.full_name,
       t.name AS team_name
FROM session_results sr
JOIN drivers d ON sr.driver_id = d.id
JOIN teams t ON sr.team_id = t.id
WHERE sr.session_id = ?
ORDER BY sr.position;
```

ASCII flow:

```
session_results (session_id, driver_id, team_id, car_number, position, points, status)
   | JOIN driver_id = drivers.id
   | JOIN team_id   = teams.id
   v
drivers (id, code, full_name)     +     teams (id, name)
```

### Query Flow D — “My predictions for a season”

```sql
SELECT w.race_date, w.name AS weekend_name, s.session_type,
       sp.payload, sp.created_at
FROM session_predictions sp
JOIN sessions s ON sp.session_id = s.id
JOIN weekends w ON s.race_id = w.id
WHERE sp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date, s.starts_at;
```

ASCII flow:

```
session_predictions (session_id, user_id, payload)
  | JOIN session_id = sessions.id
  v
sessions (id, race_id, session_type, starts_at)
  | JOIN race_id = weekends.id
  v
weekends (id, season_id, race_date, name)
```

---

## 4) Update flow: when a user submits/edits a prediction

**Lock rule (default):**

* Prediction closes when the session starts → `NOW() < sessions.starts_at`

**Monaco exception (app rule):**

* Race podium predictions close at qualifying start (Monaco weekend).
* Implementation idea: if weekend name is "Monaco GP" and session_type is "race", use qualifying `starts_at` as lock.

Read session info:

```sql
SELECT s.id, s.session_type, s.starts_at, s.race_id
FROM sessions s
WHERE s.id = ?;
```

Read weekend name:

```sql
SELECT w.name
FROM weekends w
WHERE w.id = ?;
```

(Only for Monaco race) read qualifying starts_at:

```sql
SELECT starts_at
FROM sessions
WHERE race_id = ? AND session_type = 'qualifying'
LIMIT 1;
```

Upsert prediction:

```sql
INSERT INTO session_predictions (session_id, user_id, payload, created_at)
VALUES (?, ?, ?, NOW())
ON DUPLICATE KEY UPDATE
  payload = VALUES(payload),
  created_at = NOW();
```

---

## 5) Update flow: when a session finishes (results ingest + scoring)

### 5A) Session finished → ingest results

Write ~20–22 rows into `session_results` for that session (one row per car/driver/team).

### 5B) Weekend “official” → compute game points + update points tables

Identify relevant sessions:

```sql
SELECT id, session_type
FROM sessions
WHERE race_id = ? AND session_type IN ('qualifying','race');
```

Load official outcomes (example: race podium by car_number):

```sql
SELECT car_number, position
FROM session_results
WHERE session_id = ?
  AND position IN (1,2,3)
ORDER BY position;
```

Load user predictions for a session:

```sql
SELECT user_id, payload
FROM session_predictions
WHERE session_id = ?;
```

Upsert weekend points:

```sql
INSERT INTO user_race_points (race_id, user_id, points, computed_at)
VALUES (?, ?, ?, NOW())
ON DUPLICATE KEY UPDATE
  points = VALUES(points),
  computed_at = NOW();
```

Upsert season totals:

```sql
INSERT INTO user_season_points (season_id, user_id, points, computed_at)
VALUES (?, ?, ?, NOW())
ON DUPLICATE KEY UPDATE
  points = VALUES(points),
  computed_at = NOW();
```

---

## 6) Main queries (copy/paste)

### Main Query 1 — Current leaderboard

```sql
SELECT user_id, points
FROM user_season_points
WHERE season_id = ?
ORDER BY points DESC
LIMIT 50;
```

### Main Query 2 — User season chart

```sql
SELECT w.race_date, w.name AS weekend_name, urp.points
FROM user_race_points urp
JOIN weekends w ON urp.race_id = w.id
WHERE urp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date;
```

### Main Query 3 — Current/next weekend overview

```sql
SELECT id, season_id, name, race_date
FROM weekends
WHERE race_date >= CURDATE()
ORDER BY race_date
LIMIT 1;
```

### Main Query 4 — Results page for a session (with driver + team)

```sql
SELECT sr.position, sr.car_number, sr.points, sr.status,
       d.code, d.full_name,
       t.name AS team_name
FROM session_results sr
JOIN drivers d ON sr.driver_id = d.id
JOIN teams t ON sr.team_id = t.id
WHERE sr.session_id = ?
ORDER BY sr.position;
```

### Main Query 5 — My predictions for a season

```sql
SELECT w.race_date, w.name AS weekend_name, s.session_type,
       sp.payload, sp.created_at
FROM session_predictions sp
JOIN sessions s ON sp.session_id = s.id
JOIN weekends w ON s.race_id = w.id
WHERE sp.user_id = ? AND w.season_id = ?
ORDER BY w.race_date, s.starts_at;
```
