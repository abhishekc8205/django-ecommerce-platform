# Django E-Commerce Platform

A role-based buyer/seller e-commerce application built with **Django** and **Django REST Framework**. Buyers browse, review and order products; any user can become a seller and manage their own catalog. Checkout supports **Stripe** and **Cash on Delivery**, and stock is deducted inside a database transaction so a product cannot be oversold.

**Live demo:** https://django-ecommerce-platform-zwqf.onrender.com/

> Status: the core platform, PostgreSQL, Redis and Celery email tasks are implemented. Redis caching and CI/CD remain on the [Roadmap](#roadmap).

---

## Table of contents

- [Features](#features)
- [Tech stack](#tech-stack)
- [How the order flow works](#how-the-order-flow-works)
- [Project structure](#project-structure)
- [REST API](#rest-api)
- [Getting started](#getting-started)
- [Environment variables](#environment-variables)
- [Run with Docker](#run-with-docker)
- [Tests](#tests)
- [Roadmap](#roadmap)

---

## Features

**Accounts and roles**
- Register, log in and log out with a custom user model (unique email).
- Any buyer can switch to a seller account with `become-seller`.
- Role-based access control: sellers manage only their own products, and orders for their products appear on a seller sales page.

**Catalog**
- Categories and products with price, stock, description and a main image.
- Product variants (size, colour, SKU, stock, optional price override).
- Product image gallery with captions and ordering.
- Storefront search, category filter, price range filter, sorting and pagination.

**Cart and checkout**
- Add to cart, increase or decrease quantity, remove items (variant-aware).
- Checkout rejects orders that exceed available stock.
- Two payment methods: **Stripe Checkout** and **Cash on Delivery**.
- Unique 7-digit order IDs, order status tracking, and a buyer dashboard with order detail pages.

**Stock safety**
- Stock is deducted inside `transaction.atomic()` with row locking (`select_for_update`).
- A `stock_deducted` flag makes the deduction idempotent, so refreshing the payment status page cannot deduct stock twice.

**Reviews**
- One review per user per product, with a rating and comment.
- Reviews are marked as **verified purchase** when the user has ordered the product.

**REST API (DRF)**
- Product CRUD, read-only categories, JWT authentication, pagination, and nested endpoints for variants, images and reviews.

**Admin and tooling**
- Django admin for all models.
- Management command `refresh_catalog_images` to replace catalog images with product-specific photos.

---

## Tech stack

| Area | Technology |
|---|---|
| Language | Python 3.12 |
| Framework | Django 6.0, Django REST Framework 3.15 |
| Auth | Session login (web UI), JWT via `djangorestframework-simplejwt` (API) |
| Database | PostgreSQL 17 (via `psycopg` 3), run with Docker Compose |
| Background tasks | Celery 5 with Redis broker and result backend |
| Payments | Stripe Checkout, Cash on Delivery |
| Images | Pillow |
| Config | `python-dotenv` |
| Containers | Docker, Docker Compose |
| Hosting | Render |

---

## How the order flow works

1. Buyer adds products or variants to the cart.
2. `checkout/initiate/` validates stock, creates an `Order` with `OrderItem`s and a unique order ID.
3. The buyer chooses **Cash on Delivery** or **Stripe**.
4. On payment success (or COD confirmation) the order is marked paid or processing.
5. Stock is deducted once, inside a transaction, guarded by `stock_deducted`.
6. The buyer sees the order on the dashboard, and the seller sees it under **My sales**.
7. Once an order is marked paid, a post-commit Celery task sends its confirmation. Later order status changes queue separate notifications after commit.

---

## Project structure

```
.
├── accounts/             # Custom User model (is_seller), register/login/logout, become-seller
├── store/
│   ├── models.py         # Category, Product, ProductVariant, ProductImage, Cart, CartItem,
│   │                     # Order, OrderItem, Review
│   ├── permissions.py    # IsSeller, IsOwner
│   ├── serializers.py    # DRF serializers
│   ├── views/            # cart, orders, products (API), products_manage, reviews, index
│   ├── templates/        # Server-rendered pages
│   ├── management/       # refresh_catalog_images command
│   └── tests.py
├── project/              # Django settings and root URLs
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.template
└── manage.py
```

---

## REST API

Base paths are relative to the site root. Read endpoints are public; writes need a JWT and a seller account.

| Method | Endpoint | Description | Access |
|---|---|---|---|
| POST | `/api/token/` | Get access and refresh tokens | Public |
| POST | `/api/token/refresh/` | Refresh the access token | Public |
| GET | `/api/categories/` | List categories | Public |
| GET | `/api/categories/{id}/` | Category detail | Public |
| GET | `/api/products/` | List products (paginated, 12 per page) | Public |
| GET | `/api/products/{id}/` | Product detail | Public |
| POST | `/api/products/` | Create a product (owner is set automatically) | Seller |
| PUT/PATCH | `/api/products/{id}/` | Update your own product | Seller (owner) |
| DELETE | `/api/products/{id}/` | Delete your own product | Seller (owner) |
| GET | `/api/products/{id}/variants/` | Product variants | Public |
| GET | `/api/products/{id}/images/` | Product images | Public |
| GET | `/api/products/{id}/reviews/` | Product reviews | Public |

**Example**

```bash
# 1. get a token
curl -X POST http://127.0.0.1:8000/api/token/ \
  -H "Content-Type: application/json" \
  -d '{"username": "seller1", "password": "your-password"}'

# 2. call a protected endpoint
curl -X POST http://127.0.0.1:8000/api/products/ \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"title": "Notebook", "category": 1, "price": "199.00", "stock": 25}'
```

---

## Getting started

**Prerequisites:** Python 3.12+, Git and Docker Desktop (the database runs in a PostgreSQL container).

```bash
# 1. clone
git clone https://github.com/abhishekc8205/django-ecommerce-platform.git
cd django-ecommerce-platform

# 2. create and activate a virtual environment
python -m venv venv
venv\Scripts\activate            # Windows
# source venv/bin/activate       # macOS / Linux / WSL

# 3. install dependencies
pip install -r requirements.txt

# 4. configure environment variables
copy .env.template .env          # Windows
# cp .env.template .env          # macOS / Linux / WSL

# 5. start PostgreSQL and Redis (Docker Compose)
docker compose up -d --wait db redis

# 6. set up the database and an admin user
python manage.py migrate
python manage.py createsuperuser

# 7. run the server
python manage.py runserver
```

Open http://127.0.0.1:8000/.

In another Windows terminal, run the worker:

```powershell
celery -A project worker --loglevel=info --pool=solo
```

The `solo` pool avoids Celery's prefork/multiprocessing worker pool, which is not supported on Windows. Linux production workers use the default prefork pool:

```bash
celery -A project worker --loglevel=info
```

For real email delivery, set `EMAIL_BACKEND` to Django's SMTP backend and provide the SMTP host, port, TLS/SSL mode, username, password and sender in `.env`. The default console backend prints generated messages in the worker output.

**Windows shortcut:** `run_project.bat` starts PostgreSQL with Docker Compose, creates the virtual environment, installs packages, runs migrations and starts the server. It also creates a local demo admin account. That account is for local development only, so change its password or remove that line before deploying.

---

## Environment variables

Copy `.env.template` to `.env` and fill in your own values. Never commit `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | development-only key | Django secret key (use a long random value outside development) |
| `DB_NAME` | `ecommerce` | PostgreSQL database name |
| `DB_USER` | `ecommerce` | PostgreSQL user |
| `DB_PASSWORD` | `ecommerce` | PostgreSQL password (change it outside local development) |
| `DB_HOST` | `localhost` | Database host. Docker Compose sets it to `db` for the web container |
| `DB_PORT` | `5433` on the host (`5432` inside Compose) | PostgreSQL port |
| `STRIPE_PUBLISHABLE_KEY` | placeholder | Stripe publishable key (test mode is fine) |
| `STRIPE_SECRET_KEY` | placeholder | Stripe secret key |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Redis broker (database 0) |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/1` | Redis result backend (database 1) |
| `EMAIL_BACKEND` | Django console backend | Email backend; use Django SMTP backend for delivery |
| `EMAIL_HOST`, `EMAIL_PORT` | `localhost`, `25` | SMTP server address |
| `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | `False`, `False` | SMTP transport security |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | empty | SMTP credentials |
| `DEFAULT_FROM_EMAIL` | `webmaster@localhost` | Sender address |

Without Stripe keys, **Cash on Delivery** still works.

---

## Run with Docker

```bash
docker compose up --build
```

This starts four services:
- **db**: PostgreSQL 17 with a health check and the existing external `postgres_data` volume, preserving its records. It is published on host port 5433 to avoid colliding with a local PostgreSQL service on 5432.
- **redis**: Redis 7 with AOF persistence, a health check and a persistent `redis_data` volume. Its port is published on localhost for host-based development.
- **web**: Django waits for healthy PostgreSQL and Redis, applies migrations and serves at http://localhost:8000.
- **celery_worker**: Linux prefork Celery worker, started after PostgreSQL and Redis are healthy.

To stop everything, run `docker compose down`. Add `-v` to also delete the database volume.

For Windows local development with Django running on the host, start dependencies using `docker compose up -d --wait db redis`; verify Redis with `docker compose exec redis redis-cli ping`. Celery uses Redis DB 0 for queued messages and DB 1 for task results. The order model signals enqueue only actual payment and status transitions, using `transaction.on_commit()`; SMTP transient failures are retried up to five times with exponential backoff and logged by the worker.

---

## Tests

```bash
docker compose up -d --wait db redis
python manage.py test
```

Django creates a temporary test database in PostgreSQL. Current tests cover:
- Checkout rejects orders that exceed available stock.
- A paid order deducts stock exactly once and updates the order status.
- Confirmation mail is queued only after a paid transition commits; rolled-back commits do not queue it.
- Repeated status saves do not enqueue duplicate status notifications.
- Email tasks send messages and retry temporary SMTP failures.

---

## Roadmap

These items are in progress and are **not yet in the main branch**. They will be ticked off as they are merged.

- [ ] Redis caching for the product list, with invalidation when a product changes
- [ ] **GitHub Actions CI/CD** that runs the tests on every push and deploys to Render on merge to `main`
- [ ] **Stripe webhook** so payment is confirmed server-side even if the buyer closes the browser
- [ ] **gunicorn** instead of the development server in the container
- [ ] More tests: API permissions, seller-only rules and the full order flow

---

## Author

**Abhishek Chikhale**
GitHub: [@abhishekc8205](https://github.com/abhishekc8205) | LinkedIn: [abhishek-chikhale](https://www.linkedin.com/in/abhishek-chikhale-210831287/)
