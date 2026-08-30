# EventHub — Event Ticketing API

A Django REST Framework backend for a simplified event ticketing platform. Users can browse events, reserve seats, and cancel reservations, with seat-availability logic built to survive two people trying to book the last seat at the same time.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Requirements Covered](#2-requirements-covered)
3. [Tools & Tech Stack](#3-tools--tech-stack)
4. [Project Description & Structure](#4-project-description--structure)
5. [Concepts Used](#5-concepts-used)
6. [Architecture Diagram](#6-architecture-diagram)
7. [Setup Instructions](#7-setup-instructions)
8. [API Endpoints](#8-api-endpoints)
9. [Evidence](#9-evidence)
10. [Design Decisions](#10-design-decisions)
11. [Testing Checklist](#11-testing-checklist)

---

## 1. Overview

EventHub is a small but complete ticketing API. It has two core resources:

- **Events** — things you can buy tickets to (a conference, a concert, a workshop, etc.)
- **Reservations** — a booking of N seats against one event, made by an attendee

The interesting engineering problem the brief calls out is **concurrency**: if two people both try to book the last seat of a sold-out-soon event at the same instant, the system must not let both succeed and push `available_seats` negative. This project solves that with a **row-level database lock** (`select_for_update()` inside `transaction.atomic()`), rather than leaving it as a "future topic" — see [Design Decisions](#10-design-decisions).

Beyond the base brief, this build adds a handful of small, realistic extras (event categories/pricing, a stats endpoint, an "upcoming events" shortcut, cascading event cancellation, etc.) so the API behaves a bit more like a real product and gives you more to click through and test in Postman.

---

## 2. Requirements Covered

Everything specified in the original brief:

- [x] `Event` model — title, venue, date, total_seats, available_seats, status, created_at
- [x] `Reservation` model — event (FK), attendee_name, attendee_email, seats_reserved, status, created_at
- [x] `EventSerializer` with computed `reservations_count` and `available_seats <= total_seats` validation
- [x] `ReservationSerializer` with seat-count / event-status / availability validation, deducting seats inside `create()`
- [x] `EventViewSet` (ModelViewSet) with `status` and `venue` query-param filtering via `get_queryset()`
- [x] `ReservationViewSet` (ModelViewSet) with `event_id` filtering and a custom `/cancel/` action
- [x] `DefaultRouter` registration for both viewsets
- [x] `RequestLoggingMiddleware` logging method, path, status code, and duration for every request
- [x] Migrations committed under `events/migrations/`
- [x] Full project structure matching the brief (`eventhub/`, `events/`, etc.)

Plus everything in the [Design Decisions](#10-design-decisions) and extra-endpoints sections below, which go past the minimum ask.

---

## 3. Tools & Tech Stack

| Tool | Purpose |
|---|---|
| **Python 3.10+** | Language |
| **Django 4.2** | Web framework, ORM, admin panel |
| **Django REST Framework (DRF)** | Serializers, ViewSets, routers |
| **SQLite** | Default database (file-based, zero setup) |
| **Postman** | Manual API testing / screenshots for submission |
| **Django Admin** | Quick visual check of DB state without writing SQL |
| **Python `logging` module** | Powers the custom request-logging middleware |

---

## 4. Project Description & Structure

```
eventhub/
├── manage.py
├── requirements.txt
├── db.sqlite3                  # created after you run migrate
├── README.md
├── screenshots/                # Postman evidence referenced in §9
├── postman/
│   ├── EventHub.postman_collection.json     # import this — every endpoint, ready to fire
│   └── EventHub.postman_environment.json    # base_url + sample IDs as variables
├── eventhub/                   # project-level config
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
└── events/                     # the one app that holds all the logic
    ├── models.py                # Event, Reservation
    ├── serializers.py           # EventSerializer, EventDetailSerializer, ReservationSerializer
    ├── views.py                 # EventViewSet, ReservationViewSet (+ custom @action endpoints)
    ├── urls.py                  # DefaultRouter registration
    ├── middleware.py            # RequestLoggingMiddleware
    ├── admin.py                 # Django admin registration
    ├── tests.py                 # a few sanity-check tests for the booking flow
    ├── management/commands/
    │   └── seed_data.py         # `python manage.py seed_data` — loads 5 sample events
    └── migrations/
        └── 0001_initial.py
```

**Why one app (`events`) instead of two (`events` + `reservations`)?** Both models are small, tightly coupled (a Reservation can't exist without an Event), and the brief itself groups them under a single `events/` app in the required project structure — splitting them would add import overhead for no real benefit at this scale.

---

## 5. Concepts Used

- **Django ORM** — model definitions, `ForeignKey` with `related_name='reservations'`, `PositiveIntegerField`, `select_for_update()` row locking, `aggregate()`/`Sum()` for stats
- **DRF Serializers** — `ModelSerializer`, field-level (`validate_<field>`) and object-level (`validate`) validation, `SerializerMethodField`, serializer inheritance (`EventDetailSerializer(EventSerializer)`), overriding `create()`/`update()`
- **DRF ViewSets & Routers** — `ModelViewSet`, `get_queryset()` overriding for query-param filtering, `@action` decorator for custom detail/list routes, overriding `destroy()` to block an HTTP verb
- **Django Middleware** — the classic `__init__(get_response)` / `__call__(request)` pattern
- **Database transactions & concurrency control** — `transaction.atomic()` + `select_for_update()` to prevent double-booking race conditions
- **Django Admin** — model registration with `list_display`, `list_filter`, `search_fields`
- **Django Management Commands** — a custom `seed_data` command for repeatable test data
- **Django Logging framework** — wiring a named logger (`events`) to a console handler

---

## 6. Architecture Diagram

```mermaid
flowchart TD
    Client["Postman / Client App"] -->|HTTP request| MW[RequestLoggingMiddleware]
    MW --> Router["DRF DefaultRouter\n/api/events/, /api/reservations/"]
    Router --> EV[EventViewSet]
    Router --> RV[ReservationViewSet]

    EV -->|validate + shape data| ES[EventSerializer / EventDetailSerializer]
    RV -->|validate + shape data| RS[ReservationSerializer]

    ES --> ORM[(Django ORM)]
    RS --> ORM

    ORM --> DB[(SQLite: db.sqlite3)]

    RS -. "select_for_update() inside\ntransaction.atomic()" .-> DB

    MW -->|logs method, path,\nstatus, duration| Console[["Terminal / Console Logs"]]

    subgraph Models
        EventModel["Event\n(title, venue, date, seats, status...)"]
        ReservationModel["Reservation\n(event FK, attendee, seats, status)"]
        EventModel -- "1 : many" --> ReservationModel
    end

    ORM --- Models
```

**Request flow, in words:** every request first passes through `RequestLoggingMiddleware` (timing starts) → DRF's router matches the URL to a ViewSet action → the ViewSet calls the relevant serializer to validate input and talk to the ORM → the ORM reads/writes SQLite (locking the `Event` row when a reservation is created, updated, or cancelled) → the response bubbles back up through the middleware, which logs `METHOD path - status - duration` before returning it to the client.

---

## 7. Setup Procedure followed

```bash
# 1. Get the code and enter the folder
cd eventhub

# 2. (Recommended) create and activate a virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Apply migrations (creates db.sqlite3 with the Event and Reservation tables)
python manage.py migrate

# 5. (Optional but recommended) create an admin login so you can browse data at /admin/
python manage.py createsuperuser

# 6. (Optional) load 5 ready-made sample events so you're not typing JSON from scratch
python manage.py seed_data

# 7. Run the server
python manage.py runserver
```

The API is now live at `http://127.0.0.1:8000/api/` and the admin panel at `http://127.0.0.1:8000/admin/`. Watch the terminal — every request you make will print a log line from `RequestLoggingMiddleware`, e.g.:

```
INFO 2026-08-22 10:04:12,001 middleware POST /api/reservations/ - 201 - 0.03s
```

---

## 8. API Endpoints

### Event Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/events/` | List all events |
| POST | `/api/events/` | Create an event |
| GET | `/api/events/{id}/` | Get a single event (nested reservations included) |
| PUT | `/api/events/{id}/` | Full update of an event |
| PATCH | `/api/events/{id}/` | Partial update of an event |
| DELETE | `/api/events/{id}/` | Delete an event |
| GET | `/api/events/?status=upcoming` | Filter by status |
| GET | `/api/events/?venue=mumbai` | Filter by venue (case-insensitive, partial match) |
| GET | `/api/events/?category=concert` | **[Custom]** Filter by category |
| GET | `/api/events/upcoming/` | **[Custom]** Only upcoming events, date ≥ today |
| GET | `/api/events/stats/` | **[Custom]** Platform-wide summary numbers |
| GET | `/api/events/{id}/availability/` | **[Custom]** Quick seat-availability check for one event |
| GET | `/api/events/{id}/reservations/` | **[Custom]** All reservations tied to one event |
| POST | `/api/events/{id}/cancel_event/` | **[Custom]** Cancel the event and auto-cancel its reservations |

### Reservation Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/reservations/` | List all reservations |
| POST | `/api/reservations/` | Create a reservation (seats deducted from event) |
| GET | `/api/reservations/{id}/` | Get a single reservation |
| PATCH | `/api/reservations/{id}/` | **[Custom]** Change seat count / attendee details on an existing reservation |
| POST | `/api/reservations/{id}/cancel/` | Cancel a reservation (seats restored to event) |
| DELETE | `/api/reservations/{id}/` | **[Custom]** Blocked — returns `405`; use `/cancel/` instead (see Design Decisions) |
| GET | `/api/reservations/?event_id={id}` | Filter by event |
| GET | `/api/reservations/?status=confirmed` | **[Custom]** Filter by reservation status |
| GET | `/api/reservations/?email=priya@example.com` | **[Custom]** Filter by attendee email (partial match) |

---

## 9. Evidence

### Create Event
Event created successfully.

![Create event success](screenshots/01-create-event-success.png)

### List Events
All events returned.

![List all events](screenshots/02-list-events.png)

### Filter Events — Status
Only upcoming events shown.

![Filter events by status](screenshots/03-filter-events-by-status.png)

### Filter Events — Venue
Matched by partial venue name.

![Filter events by venue](screenshots/04-filter-events-by-venue.png)

### Create Reservation *(required)*
Seats booked, event linked correctly.

![Successful reservation](screenshots/05-create-reservation-success.png)
![Reservation request body](screenshots/05b-create-reservation-request-body.png)

### Get Single Event
Seat count reduced after booking.

![Event seats deducted](screenshots/06-event-seats-deducted.png)

### Overbooking Attempt *(required)*
Rejected — not enough seats left.

![Overbooking failure](screenshots/07-overbooking-failure-400.png)

### Reserve on Cancelled Event
Blocked — event no longer bookable.

![Reserve on cancelled event](screenshots/08-reserve-on-cancelled-event-400.png)

### Invalid Seat Count
Rejected — zero seats requested.

![Invalid seat count](screenshots/09-invalid-seat-count-400.png)

### Cancel Reservation *(required)*
Reservation marked cancelled successfully.

![Cancel reservation success](screenshots/10-cancel-reservation-success.png)

### Cancel Already-Cancelled Reservation
Rejected — duplicate cancellation blocked.

![Double cancel blocked](screenshots/11-double-cancel-blocked-400.png)

### Delete Reservation
Blocked — deletion not permitted.

![Delete reservation blocked](screenshots/12-delete-reservation-blocked-405.png)

### Update Reservation Seats
Seat count changed via PATCH.

![Patch reservation seats](screenshots/13-patch-reservation-seats.png)
![Get single reservation confirming the patch](screenshots/13b-get-single-reservation.png)

### Get Single Event — Nested Reservations
Attendee list included in response.

![Event detail with nested reservations](screenshots/14-event-detail-nested-reservations.png)

### Upcoming Events
Future events only, sorted by date.

![Upcoming events](screenshots/15-upcoming-events-custom.png)

### Cancel Entire Event
Event and its reservations both cancelled.

![Cancel event cascades](screenshots/16-cancel-event-cascades-custom.png)

### Middleware Request Logs
Every request logged with status and duration.

![Middleware terminal logs](screenshots/17-middleware-terminal-logs.png)

---

## 10. Design Decisions

**1. Row-level locking instead of the brief's "future topic" note.**
The brief's sample `ReservationSerializer.create()` reads `event.available_seats`, subtracts, and saves — with a comment admitting this can race under concurrent requests. This build closes that gap now: `create()` and `update()` wrap the seat check-and-deduct in `transaction.atomic()` and fetch the event with `Event.objects.select_for_update()`. That locks the event's database row for the duration of the transaction, so if two requests hit "the last seat" at the same moment, the second one waits for the first to finish and then correctly sees `available_seats = 0` and fails validation — instead of both succeeding and pushing the seat count negative.

**2. Reservations are cancelled, never hard-deleted.**
`DELETE /api/reservations/{id}/` is overridden to return `405 Method Not Allowed`. Letting a client permanently delete a reservation row would erase booking history and, worse, could leave `available_seats` out of sync if someone deleted a confirmed reservation without restoring its seats. `POST /cancel/` is the one sanctioned way to reverse a booking, and it always keeps the seat count and the audit trail consistent.

**3. A separate, richer serializer for single-event retrieval.**
`EventDetailSerializer` (used only on `GET /api/events/{id}/`) nests the event's confirmed reservations directly in the response. List views stay light (`EventSerializer`), but a client viewing one event's page gets everything it needs — attendee list included — in a single round trip instead of a second call to `/api/reservations/?event_id=`.

**4. Small product-shaped additions (category, price, notes, updated_at).**
These aren't in the original brief but cost nothing structurally and make the API feel like an actual ticketing product rather than a bare CRUD exercise — they also give the `status`/`venue` filters a natural sibling (`category`) to demonstrate the filtering pattern applies broadly, not just to the two required fields.

