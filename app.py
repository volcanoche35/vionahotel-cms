#!/usr/bin/env python3
"""
Vionahotel CMS — Flask + SQLite + bcrypt Admin Panel
Butik Otel Yönetim Sistemi — Narlıdere / İzmir
Multi-language: TR / EN / DE
"""
import json
import os
import secrets
import sqlite3
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlparse, urljoin

import bcrypt
from flask import (
    Flask, render_template, render_template_string, request, redirect, url_for,
    flash, session, g, send_from_directory, jsonify, abort, make_response
)
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

# ---------------------------------------------------------------------------
# App & Config
# ---------------------------------------------------------------------------
app = Flask(__name__)

# Traefik arkasında çalışıyor — X-Forwarded-Proto header'ına güven
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Güvenli secret key — production'da SECRET_KEY env zorunlu
_secret = os.environ.get("SECRET_KEY")
if not _secret:
    _secret = secrets.token_hex(64)
    print("WARNING: SECRET_KEY not set, using random key (sessions reset on restart)")
app.secret_key = _secret

# Session güvenlik ayarları
app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=3600,
    REMEMBER_COOKIE_SECURE=True,
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SAMESITE="Lax",
    REMEMBER_COOKIE_DURATION=timedelta(days=7),
)

# Brute-force tracking
login_attempts = defaultdict(list)
BRUTE_FORCE_MAX = 5       # 5 başarısız deneme
BRUTE_FORCE_WINDOW = 60   # 60 saniye içinde

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "instance", "onhas.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Supported languages
SUPPORTED_LANGS = ["tr", "en", "de"]
DEFAULT_LANG = "tr"

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    """Create tables and seed default data for Vionahotel."""
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    cur = db.cursor()

    # --- users table ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            username    TEXT UNIQUE NOT NULL,
            password    TEXT NOT NULL,
            created_at  TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # --- rooms table ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS rooms (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            name_tr         TEXT NOT NULL,
            name_en         TEXT NOT NULL,
            name_de         TEXT NOT NULL,
            category        TEXT NOT NULL DEFAULT 'SEA_VIEW',
            price           REAL NOT NULL DEFAULT 0,
            description_tr  TEXT DEFAULT '',
            description_en  TEXT DEFAULT '',
            description_de  TEXT DEFAULT '',
            image           TEXT DEFAULT '',
            gallery         TEXT DEFAULT '[]',
            amenities       TEXT DEFAULT '[]',
            capacity        INTEGER DEFAULT 2,
            size_m2         INTEGER DEFAULT 25,
            active          INTEGER DEFAULT 1,
            order_num       INTEGER DEFAULT 0
        )
    """)

    # --- bookings table ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id         INTEGER NOT NULL,
            check_in        TEXT NOT NULL,
            check_out       TEXT NOT NULL,
            customer_name   TEXT NOT NULL,
            email           TEXT DEFAULT '',
            phone           TEXT DEFAULT '',
            total_price     REAL DEFAULT 0,
            status          TEXT DEFAULT 'pending',
            notes           TEXT DEFAULT '',
            created_at      TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (room_id) REFERENCES rooms(id)
        )
    """)

    # --- contact_msgs table ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS contact_msgs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            email       TEXT DEFAULT '',
            subject     TEXT DEFAULT '',
            message     TEXT NOT NULL,
            read        INTEGER DEFAULT 0,
            created_at  TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # --- contents table (multi-language) ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS contents (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            key         TEXT UNIQUE NOT NULL,
            value_tr    TEXT DEFAULT '',
            value_en    TEXT DEFAULT '',
            value_de    TEXT DEFAULT '',
            updated_at  TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # --- settings table ---
    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            key         TEXT UNIQUE NOT NULL,
            value       TEXT DEFAULT '',
            updated_at  TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # --- seed admin user (şifre: Viona2024!) ---
    cur.execute("SELECT id FROM users WHERE username = ?", ("admin",))
    if not cur.fetchone():
        hashed = bcrypt.hashpw("Viona2024!".encode("utf-8"), bcrypt.gensalt())
        cur.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            ("admin", hashed.decode("utf-8")),
        )

    # --- seed contents (hero, about, contact multi-language) ---
    default_contents = [
        ("hero_tag",     "Narlıdere'de Lüksü Deneyimleyin", "Experience Luxury in Narlıdere", "Erleben Sie Luxus in Narlıdere"),
        ("hero_title",   "Sahil Sığınağınız Sizi Bekliyor", "Your Coastal Sanctuary Awaits", "Ihr Küstenrefugium Erwartet Sie"),
        ("hero_subtitle","Ege'nin incisi Narlıdere'de, denize sıfır konumda unutulmaz bir konaklama deneyimi.", "An unforgettable stay experience at a beachfront location in Narlıdere, the pearl of the Aegean.", "Ein unvergessliches Aufenthaltserlebnis in Strandnähe in Narlıdere, der Perle der Ägäis."),
        ("about_title",  "Sessiz Lüks, Ege Tarzı", "Quiet Luxury, Aegean Style", "Stiller Luxus, Ägäischer Stil"),
        ("about_text",   "Lobimizde Ege'nin ferahlığını hissedecek, deniz manzaralı odalarımızda huzuru bulacaksınız. Vionahotel, 20 özenle tasarlanmış odasıyla sizlere butik bir konaklama sunar.", "Feel the freshness of the Aegean in our lobby and find peace in our sea-view rooms. Vionahotel offers a boutique accommodation experience with 20 carefully designed rooms.", "Spüren Sie die Frische der Ägäis in unserer Lobby und finden Sie Ruhe in unseren Zimmern mit Meerblick. Vionahotel bietet mit 20 sorgfältig gestalteten Zimmern ein Boutique-Aufenthaltserlebnis."),
        ("about_philosophy","Lobimizde Ege'nin ferahlığını hissedecek, deniz manzaralı odalarımızda huzuru bulacaksınız.", "Feel the freshness of the Aegean in our lobby and find peace in our sea-view rooms.", "Spüren Sie die Frische der Ägäis in unserer Lobby und finden Sie Ruhe in unseren Zimmern mit Meerblick."),
        ("footer_text",  "© 2024 Vionahotel. Tüm hakları saklıdır.", "© 2024 Vionahotel. All rights reserved.", "© 2024 Vionahotel. Alle Rechte vorbehalten."),
    ]
    for key, tr, en, de in default_contents:
        cur.execute(
            "INSERT OR IGNORE INTO contents (key, value_tr, value_en, value_de) VALUES (?, ?, ?, ?)",
            (key, tr, en, de),
        )

    # --- seed settings ---
    default_settings = [
        ("site_title",        "Vionahotel — Narlıdere İzmir Butik Otel"),
        ("site_description",  "Narlıdere İzmir'de denize sıfır butik otel. 20 oda, deniz ve kara manzaralı seçenekler."),
        ("contact_phone",     "+90 532 361 26 60"),
        ("contact_email",     "info@vionahotel.com.tr"),
        ("contact_address",   "Mithatpaşa Cd. No: 120, Narlıdere / İzmir"),
        ("whatsapp_number",   "905323612660"),
        ("instagram_url",     "https://instagram.com/vionahotel"),
        ("facebook_url",      ""),
        ("twitter_url",       ""),
        ("maps_embed",        "https://www.google.com/maps/embed?pb=!1m18!1m12!1m3!1d3125.5!2d26.8!3d38.42!2m3!1f0!2f0!3f0!3m2!1i1024!2i768!4f13.1!3m3!1m2!1s0x0%3A0x0!2zMzjCsDI1JzEyLjAiTiAyNsKwNDgnMDAuMCJF!5e0!3m2!1str!2str!4v1"),
        ("checkin_time",      "14:00"),
        ("checkout_time",     "12:00"),
        ("currency",          "₺"),
        ("currency_code",     "TRY"),
    ]
    for key, value in default_settings:
        cur.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )

    # --- seed rooms (20 oda: 10 Deniz + 10 Kara Manzaralı) ---
    cur.execute("SELECT COUNT(*) as cnt FROM rooms")
    if cur.fetchone()["cnt"] == 0:
        sea_amenities = json.dumps(["sea_view", "led_tv", "minibar", "safe", "ac", "wifi", "room_service", "hair_dryer"])
        land_amenities = json.dumps(["led_tv", "minibar", "safe", "ac", "wifi", "room_service", "hair_dryer"])

        sea_desc_tr = "Ege Denizi'nin eşsiz manzarasına sahip, 25 m² genişliğinde konforlu odamız. King-size yatak, özel banyo ve modern olanaklarla donatılmıştır."
        sea_desc_en = "A comfortable 25 m² room with a unique view of the Aegean Sea. Equipped with a king-size bed, private bathroom, and modern amenities."
        sea_desc_de = "Ein komfortables 25 m² Zimmer mit einzigartigem Blick auf die Ägäis. Ausgestattet mit Kingsize-Bett, eigenem Bad und modernen Annehmlichkeiten."

        land_desc_tr = "Kara manzaralı, 25 m² genişliğinde konforlu odamız. King-size yatak, özel banyo ve modern olanaklarla donatılmıştır."
        land_desc_en = "A comfortable 25 m² room with land view. Equipped with a king-size bed, private bathroom, and modern amenities."
        land_desc_de = "Ein komfortables 25 m² Zimmer mit Landblick. Ausgestattet mit Kingsize-Bett, eigenem Bad und modernen Annehmlichkeiten."

        rooms_data = []
        # 10 Sea View rooms
        for i in range(1, 11):
            rooms_data.append((
                f"Standart Deniz Manzaralı Oda {i}",
                f"Standard Sea View Room {i}",
                f"Standard Zimmer mit Meerblick {i}",
                "SEA_VIEW", 350.0, sea_desc_tr, sea_desc_en, sea_desc_de,
                "", "[]", sea_amenities, 2, 25, 1, i
            ))
        # 10 Land View rooms
        for i in range(1, 11):
            rooms_data.append((
                f"Standart Kara Manzaralı Oda {i}",
                f"Standard Land View Room {i}",
                f"Standard Zimmer mit Landblick {i}",
                "LAND_VIEW", 280.0, land_desc_tr, land_desc_en, land_desc_de,
                "", "[]", land_amenities, 2, 25, 1, i + 10
            ))

        cur.executemany("""
            INSERT INTO rooms (name_tr, name_en, name_de, category, price,
                               description_tr, description_en, description_de,
                               image, gallery, amenities, capacity, size_m2, active, order_num)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rooms_data)

    db.commit()
    db.close()


# ---------------------------------------------------------------------------
# Flask-Login setup
# ---------------------------------------------------------------------------
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "admin_login"
login_manager.login_message = "Bu sayfaya erişmek için giriş yapmalısınız."
login_manager.login_message_category = "warning"


class User(UserMixin):
    def __init__(self, user_id, username):
        self.id = user_id
        self.username = username


@login_manager.user_loader
def load_user(user_id):
    db = get_db()
    row = db.execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()
    if row:
        return User(row["id"], row["username"])
    return None


# ---------------------------------------------------------------------------
# Multi-language utilities
# ---------------------------------------------------------------------------
def get_lang():
    """Read language from cookie, default 'tr'."""
    lang = request.cookies.get("lang", DEFAULT_LANG)
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG
    return lang


def get_content(key, default=""):
    """Get content by key in current language."""
    lang = get_lang()
    db = get_db()
    row = db.execute(
        "SELECT value_tr, value_en, value_de FROM contents WHERE key = ?", (key,)
    ).fetchone()
    if not row:
        return default
    col = f"value_{lang}"
    val = row[col] if col in row.keys() else row["value_tr"]
    return val if val else default


def get_setting(key, default=""):
    """Get a setting value by key."""
    db = get_db()
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def get_room_name(room_row, lang=None):
    """Return room name in given language."""
    if lang is None:
        lang = get_lang()
    col = f"name_{lang}"
    return room_row[col] if col in room_row.keys() else room_row["name_tr"]


def get_room_description(room_row, lang=None):
    """Return room description in given language."""
    if lang is None:
        lang = get_lang()
    col = f"description_{lang}"
    return room_row[col] if col in room_row.keys() else room_row["description_tr"]


# ---------------------------------------------------------------------------
# SiteNamespace — template'lerde {{ site.xxx }} erişimi
# ---------------------------------------------------------------------------
class SiteNamespace:
    """Multi-language aware site namespace for templates."""
    def __getattr__(self, name):
        return None


@app.context_processor
def inject_site():
    """Tüm template'lere 'site' değişkenini enjekte et (multi-language)."""
    try:
        db = get_db()
    except Exception:
        return {"site": SiteNamespace()}

    lang = get_lang()
    attrs = {}

    # Settings (language-independent)
    for row in db.execute("SELECT key, value FROM settings").fetchall():
        attrs[row["key"]] = row["value"]

    # Contents (language-specific)
    for row in db.execute("SELECT key, value_tr, value_en, value_de FROM contents").fetchall():
        col = f"value_{lang}"
        attrs[row["key"]] = row[col] if col in row.keys() else row["value_tr"]

    # ---- ALIAS MAP: template değişkenleri → DB anahtarları ----
    ALIASES = {
        "hotel_name": "site_title",
        "phone": "contact_phone",
        "email": "contact_email",
        "address": "contact_address",
        "whatsapp": "whatsapp_number",
        "instagram": "instagram_url",
        "facebook": "facebook_url",
        "twitter": "twitter_url",
        "tagline": "hero_tag",
        "philosophy_text": "about_philosophy",
        "philosophy_quote": "about_text",
        "philosophy_label": "about_title",
        "footer_about": "about_text",
        "og_title": "site_title",
        "meta_description": "site_description",
        "hero_title_2": "hero_title",
        "hero_subtitle_2": "hero_subtitle",
        "all_rooms_title": "hero_title",
        "all_rooms_desc": "hero_subtitle",
        "rooms_title": "hero_title",
        "rooms_label": "hero_tag",
    }

    for alias, source_key in ALIASES.items():
        if alias not in attrs:
            # Try settings first, then contents
            row = db.execute("SELECT value FROM settings WHERE key = ?", (source_key,)).fetchone()
            if row:
                attrs[alias] = row["value"]
            else:
                row = db.execute(
                    "SELECT value_tr, value_en, value_de FROM contents WHERE key = ?", (source_key,)
                ).fetchone()
                if row:
                    col = f"value_{lang}"
                    attrs[alias] = row[col] if col in row.keys() else row["value_tr"]

    class DynamicSite:
        def __getattr__(self_ignored, name):
            return attrs.get(name)

    return {"site": DynamicSite()}


# Also inject current language
@app.context_processor
def inject_lang():
    return {"current_lang": get_lang(), "supported_langs": SUPPORTED_LANGS}


# ---------------------------------------------------------------------------
# ADMIN PANEL HTML — inline templates (self-contained single-file CMS)
# ---------------------------------------------------------------------------

ADMIN_LAYOUT = """<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="robots" content="noindex, nofollow">
    <title>Vionahotel CMS — {{ title }}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css" rel="stylesheet">
    <style>
        :root { --sidebar-width: 250px; }
        body { background: #f8f9fa; font-family: 'Segoe UI', system-ui, sans-serif; }
        .sidebar {
            position: fixed; top: 0; left: 0; bottom: 0; width: var(--sidebar-width);
            background: linear-gradient(135deg, #1a3a4a 0%, #0d2137 100%);
            color: #fff; z-index: 1000; overflow-y: auto;
        }
        .sidebar .brand { padding: 1.5rem 1.25rem; border-bottom: 1px solid rgba(255,255,255,.1); }
        .sidebar .brand h4 { font-size: 1.1rem; margin: 0; letter-spacing: .5px; }
        .sidebar .brand small { opacity: .6; font-size: .75rem; }
        .sidebar .nav-link {
            color: rgba(255,255,255,.75); padding: .75rem 1.25rem;
            border-left: 3px solid transparent; transition: all .2s;
        }
        .sidebar .nav-link:hover, .sidebar .nav-link.active {
            color: #fff; background: rgba(255,255,255,.08);
            border-left-color: #4fc3f7;
        }
        .sidebar .nav-link i { margin-right: .5rem; width: 20px; text-align: center; }
        .main-content { margin-left: var(--sidebar-width); padding: 2rem; min-height: 100vh; }
        .card-stat { border: none; border-radius: 12px; box-shadow: 0 2px 12px rgba(0,0,0,.06); }
        .card-stat .icon-circle {
            width: 48px; height: 48px; border-radius: 12px; display: flex;
            align-items: center; justify-content: center; font-size: 1.4rem;
        }
        .flash-msg { animation: slideDown .3s ease; }
        @keyframes slideDown { from { transform: translateY(-20px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }
        .table > :not(caption) > * > * { padding: .75rem 1rem; vertical-align: middle; }
        .badge-status { font-size: .8rem; padding: .35em .65em; }
    </style>
</head>
<body>
    <nav class="sidebar">
        <div class="brand">
            <h4>🏨 Vionahotel CMS</h4>
            <small>Butik Otel Yönetim Paneli</small>
        </div>
        <div class="mt-3">
            <a href="/yonetim/panel" class="nav-link {{ 'active' if request.path == '/yonetim/panel' }}">
                <i class="bi bi-speedometer2"></i> Dashboard
            </a>
            <a href="/yonetim/panel/odalar" class="nav-link {{ 'active' if '/odalar' in request.path }}">
                <i class="bi bi-door-open"></i> Oda Yönetimi
            </a>
            <a href="/yonetim/panel/rezervasyonlar" class="nav-link {{ 'active' if '/rezervasyonlar' in request.path }}">
                <i class="bi bi-calendar-check"></i> Rezervasyonlar
            </a>
            <a href="/yonetim/panel/mesajlar" class="nav-link {{ 'active' if '/mesajlar' in request.path }}">
                <i class="bi bi-envelope"></i> Mesajlar
            </a>
            <a href="/yonetim/panel/icerik" class="nav-link {{ 'active' if '/icerik' in request.path }}">
                <i class="bi bi-pencil-square"></i> İçerik Yönetimi
            </a>
            <a href="/yonetim/panel/ayarlar" class="nav-link {{ 'active' if '/ayarlar' in request.path }}">
                <i class="bi bi-gear"></i> Ayarlar
            </a>
        </div>
        <div class="mt-auto p-3" style="position:absolute;bottom:0;width:100%;border-top:1px solid rgba(255,255,255,.1);">
            <small class="text-white-50">👤 {{ current_user.username }}</small>
            <a href="/yonetim/cikis" class="btn btn-sm btn-outline-light float-end">Çıkış</a>
        </div>
    </nav>
    <main class="main-content">
        {% with messages = get_flashed_messages(with_categories=true) %}
            {% if messages %}
                {% for category, message in messages %}
                    <div class="alert alert-{{ category }} alert-dismissible fade show flash-msg" role="alert">
                        {{ message }}
                        <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                    </div>
                {% endfor %}
            {% endif %}
        {% endwith %}
        {{ content | safe }}
    </main>
    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
    {{ scripts | safe }}
</body>
</html>"""


def render_admin(title, template_str, **kwargs):
    """Render admin page with layout wrapper."""
    content = render_template_string(template_str, **kwargs)
    scripts = kwargs.pop("_scripts", "")
    return render_template_string(ADMIN_LAYOUT, title=title, content=content, scripts=scripts)

# ---------------------------------------------------------------------------
# FRONTEND API ROUTES (public)
# ---------------------------------------------------------------------------

@app.route("/api/rooms", methods=["GET"])
def api_rooms():
    """Public API: list active rooms with multi-language support."""
    lang = request.args.get("lang", get_lang())
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG

    db = get_db()
    rows = db.execute(
        "SELECT * FROM rooms WHERE active = 1 ORDER BY order_num ASC"
    ).fetchall()

    rooms = []
    for r in rows:
        name_col = f"name_{lang}"
        desc_col = f"description_{lang}"
        rooms.append({
            "id": r["id"],
            "name": r[name_col] if name_col in r.keys() else r["name_tr"],
            "category": r["category"],
            "price": r["price"],
            "description": r[desc_col] if desc_col in r.keys() else r["description_tr"],
            "image": r["image"],
            "gallery": json.loads(r["gallery"]) if r["gallery"] else [],
            "amenities": json.loads(r["amenities"]) if r["amenities"] else [],
            "capacity": r["capacity"],
            "size_m2": r["size_m2"],
            "order_num": r["order_num"],
        })

    return jsonify({"success": True, "rooms": rooms, "lang": lang})


@app.route("/api/rooms/<int:room_id>", methods=["GET"])
def api_room_detail(room_id):
    """Public API: single room detail."""
    lang = request.args.get("lang", get_lang())
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG

    db = get_db()
    r = db.execute("SELECT * FROM rooms WHERE id = ? AND active = 1", (room_id,)).fetchone()
    if not r:
        return jsonify({"success": False, "message": "Room not found"}), 404

    name_col = f"name_{lang}"
    desc_col = f"description_{lang}"
    room = {
        "id": r["id"],
        "name": r[name_col] if name_col in r.keys() else r["name_tr"],
        "category": r["category"],
        "price": r["price"],
        "description": r[desc_col] if desc_col in r.keys() else r["description_tr"],
        "image": r["image"],
        "gallery": json.loads(r["gallery"]) if r["gallery"] else [],
        "amenities": json.loads(r["amenities"]) if r["amenities"] else [],
        "capacity": r["capacity"],
        "size_m2": r["size_m2"],
    }

    return jsonify({"success": True, "room": room, "lang": lang})


@app.route("/api/availability", methods=["GET"])
def api_availability():
    """Check room availability for a date range."""
    check_in = request.args.get("check_in", "")
    check_out = request.args.get("check_out", "")

    if not check_in or not check_out:
        return jsonify({"success": False, "message": "check_in and check_out required"}), 400

    db = get_db()

    # Find rooms that have a booking overlapping the requested dates
    overlapping = db.execute("""
        SELECT DISTINCT room_id FROM bookings
        WHERE status != 'cancelled'
          AND check_in < ? AND check_out > ?
    """, (check_out, check_in)).fetchall()

    booked_ids = {r["room_id"] for r in overlapping}

    # Get all active rooms and mark availability
    rooms = db.execute(
        "SELECT * FROM rooms WHERE active = 1 ORDER BY order_num ASC"
    ).fetchall()

    lang = request.args.get("lang", get_lang())
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG

    result = []
    for r in rooms:
        name_col = f"name_{lang}"
        result.append({
            "id": r["id"],
            "name": r[name_col] if name_col in r.keys() else r["name_tr"],
            "category": r["category"],
            "price": r["price"],
            "capacity": r["capacity"],
            "available": r["id"] not in booked_ids,
        })

    return jsonify({"success": True, "rooms": result, "check_in": check_in, "check_out": check_out})


@app.route("/api/contact", methods=["POST"])
def api_contact():
    """Public contact form endpoint — saves to contact_msgs table."""
    data = request.get_json(silent=True) or request.form

    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip()
    subject = (data.get("subject") or "").strip()
    message = (data.get("message") or "").strip()

    if not name or not message:
        return jsonify({"success": False, "message": "Ad ve mesaj zorunludur."}), 400

    db = get_db()
    db.execute(
        """INSERT INTO contact_msgs (name, email, subject, message, read, created_at)
           VALUES (?, ?, ?, ?, 0, datetime('now','localtime'))""",
        (name, email, subject, message),
    )
    db.commit()

    # Opsiyonel: e-posta bildirimi (gerçek SMTP olmadan pas geç, log'a yaz)
    print(f"[CONTACT] {name} <{email}> - {subject}: {message[:100]}...")

    return jsonify({"success": True, "message": "Mesajınız başarıyla iletildi. Teşekkür ederiz!"})


@app.route("/api/contents", methods=["GET"])
def api_contents():
    """Public API: get all multi-language contents."""
    lang = request.args.get("lang", get_lang())
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG

    db = get_db()
    rows = db.execute("SELECT key, value_tr, value_en, value_de FROM contents").fetchall()

    contents = {}
    for r in rows:
        col = f"value_{lang}"
        contents[r["key"]] = r[col] if col in r.keys() else r["value_tr"]

    settings_rows = db.execute("SELECT key, value FROM settings").fetchall()
    settings = {r["key"]: r["value"] for r in settings_rows}

    return jsonify({"success": True, "contents": contents, "settings": settings, "lang": lang})


@app.route("/api/booking", methods=["POST"])
def api_booking():
    """Public booking endpoint — creates a pending booking with conflict check."""
    data = request.get_json(silent=True) or request.form

    room_id = data.get("room_id")
    check_in = (data.get("check_in") or "").strip()
    check_out = (data.get("check_out") or "").strip()
    customer_name = (data.get("customer_name") or "").strip()
    email = (data.get("email") or "").strip()
    phone = (data.get("phone") or "").strip()
    notes = (data.get("notes") or "").strip()

    # Validation
    if not all([room_id, check_in, check_out, customer_name]):
        return jsonify({"success": False, "message": "Oda, tarih aralığı ve ad soyad zorunludur."}), 400

    db = get_db()

    # Check room exists
    room = db.execute("SELECT * FROM rooms WHERE id = ? AND active = 1", (room_id,)).fetchone()
    if not room:
        return jsonify({"success": False, "message": "Oda bulunamadı."}), 404

    # Conflict check: overlapping bookings (non-cancelled)
    conflict = db.execute("""
        SELECT id FROM bookings
        WHERE room_id = ? AND status != 'cancelled'
          AND check_in < ? AND check_out > ?
    """, (room_id, check_out, check_in)).fetchone()

    if conflict:
        return jsonify({"success": False, "message": "Bu tarih aralığında oda müsait değil."}), 409

    # Calculate nights and total price
    try:
        ci = datetime.strptime(check_in, "%Y-%m-%d")
        co = datetime.strptime(check_out, "%Y-%m-%d")
        nights = (co - ci).days
        if nights <= 0:
            return jsonify({"success": False, "message": "Geçersiz tarih aralığı."}), 400
    except ValueError:
        return jsonify({"success": False, "message": "Tarih formatı geçersiz (YYYY-AA-GG)."}), 400

    total_price = room["price"] * nights

    db.execute("""
        INSERT INTO bookings (room_id, check_in, check_out, customer_name, email, phone, total_price, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
    """, (room_id, check_in, check_out, customer_name, email, phone, total_price, notes))
    db.commit()

    booking_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]

    print(f"[BOOKING] #{booking_id} — {customer_name} — Room {room_id} — {check_in} to {check_out} — ₺{total_price}")

    return jsonify({
        "success": True,
        "message": "Rezervasyon talebiniz alındı. En kısa sürede onaylanacaktır.",
        "booking": {
            "id": booking_id,
            "room_id": room_id,
            "check_in": check_in,
            "check_out": check_out,
            "total_price": total_price,
            "status": "pending",
        }
    })


# ---------------------------------------------------------------------------
# PUBLIC PAGE ROUTES (uses Pixel's template files)
# ---------------------------------------------------------------------------

@app.route("/")
def public_index():
    """Ana sayfa — hero slider, oda kartları, felsefe, iletişim."""
    lang = get_lang()
    db = get_db()
    # Get active rooms for the cards (limit 3 for homepage)
    rooms = db.execute(
        "SELECT * FROM rooms WHERE active = 1 ORDER BY order_num ASC LIMIT 3"
    ).fetchall()
    rooms_data = []
    for r in rooms:
        rooms_data.append({
            "id": r["id"],
            "name": get_room_name(r, lang),
            "category": r["category"],
            "price": r["price"],
            "description": get_room_description(r, lang),
            "image": r["image"],
            "amenities": json.loads(r["amenities"]) if r["amenities"] else [],
            "capacity": r["capacity"],
            "size_m2": r["size_m2"],
        })
    return render_template("index.html", rooms=rooms_data)


@app.route("/odalar")
def public_rooms():
    """Tüm odalar sayfası."""
    lang = get_lang()
    db = get_db()
    rows = db.execute(
        "SELECT * FROM rooms WHERE active = 1 ORDER BY order_num ASC"
    ).fetchall()
    rooms_data = []
    for r in rows:
        rooms_data.append({
            "id": r["id"],
            "name": get_room_name(r, lang),
            "category": r["category"],
            "price": r["price"],
            "description": get_room_description(r, lang),
            "image": r["image"],
            "amenities": json.loads(r["amenities"]) if r["amenities"] else [],
            "capacity": r["capacity"],
            "size_m2": r["size_m2"],
        })
    return render_template("odalar.html", rooms=rooms_data)


@app.route("/oda/<int:room_id>")
def public_room_detail(room_id):
    """Tek oda detay sayfası."""
    lang = get_lang()
    db = get_db()
    r = db.execute("SELECT * FROM rooms WHERE id = ? AND active = 1", (room_id,)).fetchone()
    if not r:
        abort(404)
    # Also get other rooms for the "other rooms" section
    others = db.execute(
        "SELECT * FROM rooms WHERE active = 1 AND id != ? ORDER BY order_num ASC LIMIT 3",
        (room_id,)
    ).fetchall()
    diger_odalar = []
    for o in others:
        diger_odalar.append({
            "id": o["id"],
            "name": get_room_name(o, lang),
            "category": o["category"],
            "price": o["price"],
            "image": o["image"],
        })
    return render_template("oda-detay.html", oda={
        "id": r["id"],
        "name": get_room_name(r, lang),
        "category": r["category"],
        "price": r["price"],
        "description": get_room_description(r, lang),
        "main_image": r["image"],
        "gallery": json.loads(r["gallery"]) if r["gallery"] else [],
        "amenities": json.loads(r["amenities"]) if r["amenities"] else [],
        "capacity": r["capacity"],
        "size": f"{r['size_m2']} m²",
        "slug": f"oda-{r['id']}",
    }, diger_odalar=diger_odalar)


@app.route("/felsefemiz")
def public_philosophy():
    """Felsefe / Hakkımızda sayfası."""
    return render_template("felsefemiz.html")


@app.route("/iletisim")
def public_contact():
    """İletişim sayfası."""
    return render_template("iletisim.html")


# ---------------------------------------------------------------------------
# ADMIN AUTH ROUTES
# ---------------------------------------------------------------------------

@app.route("/yonetim", methods=["GET", "POST"])
def admin_login():
    if current_user.is_authenticated:
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":
        ip = request.remote_addr

        # Brute-force kontrolü
        now = time.time()
        attempts = [t for t in login_attempts.get(ip, []) if now - t < BRUTE_FORCE_WINDOW]
        login_attempts[ip] = attempts
        if len(attempts) >= BRUTE_FORCE_MAX:
            flash("Çok fazla başarısız deneme. Lütfen 1 dakika sonra tekrar deneyin.", "danger")
            return render_template_string(LOGIN_TEMPLATE)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        db = get_db()
        row = db.execute(
            "SELECT id, username, password FROM users WHERE username = ?", (username,)
        ).fetchone()

        if row and bcrypt.checkpw(
            password.encode("utf-8"), row["password"].encode("utf-8")
        ):
            user = User(row["id"], row["username"])
            login_user(user, remember=bool(request.form.get("remember")))
            flash("Başarıyla giriş yaptınız.", "success")

            # Open redirect önlemi
            next_page = request.args.get("next")
            if next_page:
                ref_url = urlparse(request.host_url)
                test_url = urlparse(urljoin(request.host_url, next_page))
                if test_url.netloc != ref_url.netloc:
                    next_page = None

            return redirect(next_page or url_for("admin_dashboard"))
        else:
            login_attempts[ip].append(time.time())
            flash("Kullanıcı adı veya şifre hatalı.", "danger")

    return render_template_string(LOGIN_TEMPLATE)


LOGIN_TEMPLATE = """<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="robots" content="noindex, nofollow">
    <title>Vionahotel CMS — Giriş</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body { background: linear-gradient(135deg, #1a3a4a 0%, #0d2137 100%); min-height: 100vh; display: flex; align-items: center; justify-content: center; }
        .login-card { background: #fff; border-radius: 16px; padding: 2.5rem; width: 100%; max-width: 420px; box-shadow: 0 20px 60px rgba(0,0,0,.3); }
        .login-card h3 { color: #1a3a4a; font-weight: 700; }
        .login-card .form-control { border-radius: 10px; padding: .7rem 1rem; }
        .login-card .btn-primary { border-radius: 10px; padding: .7rem; font-weight: 600; background: #1a3a4a; border: none; }
        .login-card .btn-primary:hover { background: #0d2137; }
    </style>
</head>
<body>
    <div class="login-card">
        <div class="text-center mb-4">
            <h3>🏨 Vionahotel CMS</h3>
            <p class="text-muted">Yönetici Girişi</p>
        </div>
        {% with messages = get_flashed_messages(with_categories=true) %}
            {% if messages %}
                {% for category, message in messages %}
                    <div class="alert alert-{{ category }}">{{ message }}</div>
                {% endfor %}
            {% endif %}
        {% endwith %}
        <form method="POST">
            <div class="mb-3">
                <label class="form-label">Kullanıcı Adı</label>
                <input type="text" name="username" class="form-control" required autofocus>
            </div>
            <div class="mb-3">
                <label class="form-label">Şifre</label>
                <input type="password" name="password" class="form-control" required>
            </div>
            <div class="mb-3 form-check">
                <input type="checkbox" name="remember" class="form-check-input" id="remember">
                <label class="form-check-label" for="remember">Beni Hatırla</label>
            </div>
            <button type="submit" class="btn btn-primary w-100">Giriş Yap</button>
        </form>
    </div>
</body>
</html>"""


@app.route("/yonetim/cikis")
@login_required
def admin_logout():
    logout_user()
    flash("Çıkış yaptınız.", "info")
    return redirect(url_for("admin_login"))


# ---------------------------------------------------------------------------
# ADMIN DASHBOARD
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel")
@login_required
def admin_dashboard():
    db = get_db()
    room_count = db.execute("SELECT COUNT(*) as cnt FROM rooms").fetchone()["cnt"]
    active_rooms = db.execute("SELECT COUNT(*) as cnt FROM rooms WHERE active = 1").fetchone()["cnt"]
    booking_count = db.execute("SELECT COUNT(*) as cnt FROM bookings").fetchone()["cnt"]
    pending_bookings = db.execute("SELECT COUNT(*) as cnt FROM bookings WHERE status = 'pending'").fetchone()["cnt"]
    confirmed_bookings = db.execute("SELECT COUNT(*) as cnt FROM bookings WHERE status = 'confirmed'").fetchone()["cnt"]
    unread_msgs = db.execute("SELECT COUNT(*) as cnt FROM contact_msgs WHERE read = 0").fetchone()["cnt"]
    content_count = db.execute("SELECT COUNT(*) as cnt FROM contents").fetchone()["cnt"]

    # Recent bookings
    recent_bookings = db.execute("""
        SELECT b.*, r.name_tr as room_name
        FROM bookings b LEFT JOIN rooms r ON b.room_id = r.id
        ORDER BY b.created_at DESC LIMIT 5
    """).fetchall()

    return render_admin("Dashboard", """
<h2 class="mb-4">📊 Dashboard</h2>
<div class="row g-3 mb-4">
    <div class="col-md-3">
        <div class="card card-stat p-3">
            <div class="d-flex justify-content-between align-items-center">
                <div><small class="text-muted">Toplam Oda</small><h3 class="mb-0">{{ room_count }}</h3></div>
                <div class="icon-circle bg-primary bg-opacity-10 text-primary"><i class="bi bi-door-open"></i></div>
            </div>
            <small class="text-success">{{ active_rooms }} aktif</small>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card card-stat p-3">
            <div class="d-flex justify-content-between align-items-center">
                <div><small class="text-muted">Rezervasyon</small><h3 class="mb-0">{{ booking_count }}</h3></div>
                <div class="icon-circle bg-warning bg-opacity-10 text-warning"><i class="bi bi-calendar-check"></i></div>
            </div>
            <small>{{ pending_bookings }} bekleyen, {{ confirmed_bookings }} onaylı</small>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card card-stat p-3">
            <div class="d-flex justify-content-between align-items-center">
                <div><small class="text-muted">Okunmamış Mesaj</small><h3 class="mb-0">{{ unread_msgs }}</h3></div>
                <div class="icon-circle bg-danger bg-opacity-10 text-danger"><i class="bi bi-envelope"></i></div>
            </div>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card card-stat p-3">
            <div class="d-flex justify-content-between align-items-center">
                <div><small class="text-muted">İçerik</small><h3 class="mb-0">{{ content_count }}</h3></div>
                <div class="icon-circle bg-success bg-opacity-10 text-success"><i class="bi bi-pencil-square"></i></div>
            </div>
        </div>
    </div>
</div>
<div class="card">
    <div class="card-header"><strong>Son Rezervasyonlar</strong></div>
    <div class="card-body p-0">
        <table class="table table-hover mb-0">
            <thead class="table-light"><tr>
                <th>#</th><th>Müşteri</th><th>Oda</th><th>Giriş</th><th>Çıkış</th><th>Tutar</th><th>Durum</th>
            </tr></thead>
            <tbody>
                {% for b in recent_bookings %}
                <tr>
                    <td>{{ b.id }}</td>
                    <td>{{ b.customer_name }}</td>
                    <td>{{ b.room_name or '#' ~ b.room_id }}</td>
                    <td>{{ b.check_in }}</td>
                    <td>{{ b.check_out }}</td>
                    <td>₺{{ "%.2f"|format(b.total_price) }}</td>
                    <td><span class="badge badge-status {% if b.status == 'confirmed' %}bg-success{% elif b.status == 'cancelled' %}bg-danger{% else %}bg-warning{% endif %}">{{ b.status }}</span></td>
                </tr>
                {% else %}
                <tr><td colspan="7" class="text-center text-muted py-3">Henüz rezervasyon yok.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>
""", room_count=room_count, active_rooms=active_rooms, booking_count=booking_count,
     pending_bookings=pending_bookings, confirmed_bookings=confirmed_bookings,
     unread_msgs=unread_msgs, content_count=content_count, recent_bookings=recent_bookings)


# ---------------------------------------------------------------------------
# ADMIN ROOMS CRUD
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/odalar", methods=["GET", "POST"])
@login_required
def admin_rooms():
    db = get_db()
    form_data = {}

    if request.method == "POST":
        action = request.form.get("action", "")

        if action == "add":
            name_tr = request.form.get("name_tr", "").strip()
            name_en = request.form.get("name_en", name_tr).strip()
            name_de = request.form.get("name_de", name_tr).strip()
            category = request.form.get("category", "SEA_VIEW")
            price = float(request.form.get("price", "0"))
            description_tr = request.form.get("description_tr", "")
            description_en = request.form.get("description_en", description_tr)
            description_de = request.form.get("description_de", description_tr)
            image = request.form.get("image", "").strip()
            gallery = request.form.get("gallery", "[]").strip()
            amenities = request.form.get("amenities", "[]").strip()
            capacity = int(request.form.get("capacity", "2"))
            size_m2 = int(request.form.get("size_m2", "25"))
            order_num = int(request.form.get("order_num", "0"))

            if name_tr:
                db.execute("""
                    INSERT INTO rooms (name_tr, name_en, name_de, category, price,
                        description_tr, description_en, description_de,
                        image, gallery, amenities, capacity, size_m2, active, order_num)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """, (name_tr, name_en, name_de, category, price,
                      description_tr, description_en, description_de,
                      image, gallery, amenities, capacity, size_m2, order_num))
                db.commit()
                flash("Oda başarıyla eklendi.", "success")
            else:
                flash("Oda adı (TR) zorunludur.", "danger")
                form_data = dict(request.form)
            return redirect(url_for("admin_rooms"))

        elif action == "edit":
            room_id = int(request.form.get("id", "0"))
            if room_id:
                name_tr = request.form.get("name_tr", "").strip()
                name_en = request.form.get("name_en", name_tr).strip()
                name_de = request.form.get("name_de", name_tr).strip()
                price = float(request.form.get("price", "0"))
                active = 1 if request.form.get("active") else 0

                db.execute("""
                    UPDATE rooms SET name_tr=?, name_en=?, name_de=?, category=?,
                        price=?, description_tr=?, description_en=?, description_de=?,
                        image=?, gallery=?, amenities=?, capacity=?, size_m2=?,
                        active=?, order_num=?
                    WHERE id=?
                """, (
                    name_tr, name_en, name_de, request.form.get("category", "SEA_VIEW"),
                    price,
                    request.form.get("description_tr", ""),
                    request.form.get("description_en", ""),
                    request.form.get("description_de", ""),
                    request.form.get("image", "").strip(),
                    request.form.get("gallery", "[]").strip(),
                    request.form.get("amenities", "[]").strip(),
                    int(request.form.get("capacity", "2")),
                    int(request.form.get("size_m2", "25")),
                    active,
                    int(request.form.get("order_num", "0")),
                    room_id,
                ))
                db.commit()
                flash("Oda güncellendi.", "success")
            return redirect(url_for("admin_rooms"))

        elif action == "delete":
            room_id = int(request.form.get("id", "0"))
            if room_id:
                # Check if room has bookings
                has_bookings = db.execute(
                    "SELECT COUNT(*) as cnt FROM bookings WHERE room_id = ?", (room_id,)
                ).fetchone()["cnt"]
                if has_bookings:
                    flash("Bu odaya ait rezervasyonlar var, silinemez. Önce pasif yapın.", "danger")
                else:
                    db.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
                    db.commit()
                    flash("Oda silindi.", "info")
            return redirect(url_for("admin_rooms"))

    rooms = db.execute("SELECT * FROM rooms ORDER BY order_num ASC").fetchall()
    rooms = [dict(r) for r in rooms]  # Convert Row to dict for tojson filter

    return render_admin("Oda Yönetimi", """

<h2 class="mb-3">🚪 Oda Yönetimi</h2>
<button class="btn btn-primary mb-3" data-bs-toggle="modal" data-bs-target="#roomModal" onclick="clearForm()">
    <i class="bi bi-plus-lg"></i> Yeni Oda
</button>

<div class="card">
    <div class="card-body p-0">
        <table class="table table-hover mb-0">
            <thead class="table-light"><tr>
                <th>#</th><th>Oda Adı (TR)</th><th>Kategori</th><th>Fiyat</th><th>Kapasite</th><th>m²</th><th>Aktif</th><th></th>
            </tr></thead>
            <tbody>
                {% for r in rooms %}
                <tr>
                    <td>{{ r.order_num }}</td>
                    <td>{{ r.name_tr }}</td>
                    <td><span class="badge badge-status {{ 'bg-info' if r.category == 'SEA_VIEW' else 'bg-secondary' }}">{{ r.category }}</span></td>
                    <td>₺{{ "%.0f"|format(r.price) }}</td>
                    <td>{{ r.capacity }} kişi</td>
                    <td>{{ r.size_m2 }} m²</td>
                    <td>{% if r.active %}✅{% else %}❌{% endif %}</td>
                    <td>
                        <button class="btn btn-sm btn-outline-secondary" onclick="editRoom({{ r | tojson }})">✏️</button>
                        <form method="POST" style="display:inline" onsubmit="return confirm('Bu odayı silmek istediğinize emin misiniz?')">
                            <input type="hidden" name="action" value="delete">
                            <input type="hidden" name="id" value="{{ r.id }}">
                            <button class="btn btn-sm btn-outline-danger">🗑</button>
                        </form>
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<!-- Room Add/Edit Modal -->
<div class="modal fade" id="roomModal" tabindex="-1">
    <div class="modal-dialog modal-lg"><div class="modal-content">
        <form method="POST" id="roomForm">
            <input type="hidden" name="action" id="roomAction" value="add">
            <input type="hidden" name="id" id="roomId" value="">
            <div class="modal-header">
                <h5 class="modal-title" id="roomModalTitle">Yeni Oda</h5>
                <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
            </div>
            <div class="modal-body">
                <div class="row g-3">
                    <div class="col-md-6"><label class="form-label">Oda Adı (TR)*</label><input type="text" name="name_tr" id="rNameTr" class="form-control" required></div>
                    <div class="col-md-6"><label class="form-label">Oda Adı (EN)</label><input type="text" name="name_en" id="rNameEn" class="form-control"></div>
                    <div class="col-md-6"><label class="form-label">Oda Adı (DE)</label><input type="text" name="name_de" id="rNameDe" class="form-control"></div>
                    <div class="col-md-3"><label class="form-label">Kategori</label><select name="category" id="rCategory" class="form-select"><option value="SEA_VIEW">Deniz Manzaralı</option><option value="LAND_VIEW">Kara Manzaralı</option></select></div>
                    <div class="col-md-3"><label class="form-label">Fiyat (₺)</label><input type="number" name="price" id="rPrice" class="form-control" step="0.01" required></div>
                    <div class="col-md-3"><label class="form-label">Kapasite</label><input type="number" name="capacity" id="rCapacity" class="form-control" value="2"></div>
                    <div class="col-md-3"><label class="form-label">Büyüklük (m²)</label><input type="number" name="size_m2" id="rSize" class="form-control" value="25"></div>
                    <div class="col-md-3"><label class="form-label">Sıra No</label><input type="number" name="order_num" id="rOrder" class="form-control" value="0"></div>
                    <div class="col-12"><label class="form-label">Açıklama (TR)</label><textarea name="description_tr" id="rDescTr" class="form-control" rows="2"></textarea></div>
                    <div class="col-12"><label class="form-label">Açıklama (EN)</label><textarea name="description_en" id="rDescEn" class="form-control" rows="2"></textarea></div>
                    <div class="col-12"><label class="form-label">Açıklama (DE)</label><textarea name="description_de" id="rDescDe" class="form-control" rows="2"></textarea></div>
                    <div class="col-md-6"><label class="form-label">Görsel URL</label><input type="text" name="image" id="rImage" class="form-control"></div>
                    <div class="col-md-6"><label class="form-label">Galeri (JSON)</label><input type="text" name="gallery" id="rGallery" class="form-control" value="[]"></div>
                    <div class="col-12"><label class="form-label">Olanaklar (JSON)</label><input type="text" name="amenities" id="rAmenities" class="form-control" value="[]"></div>
                    <div class="col-12"><div class="form-check"><input type="checkbox" name="active" id="rActive" class="form-check-input" checked><label class="form-check-label" for="rActive">Aktif</label></div></div>
                </div>
            </div>
            <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">İptal</button>
                <button type="submit" class="btn btn-primary">Kaydet</button>
            </div>
        </form>
    </div></div>
</div>

""", _scripts=r"""{script}""", rooms=rooms)


# ---------------------------------------------------------------------------
# ADMIN BOOKINGS
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/rezervasyonlar", methods=["GET", "POST"])
@login_required
def admin_bookings():
    db = get_db()

    if request.method == "POST":
        action = request.form.get("action", "")
        booking_id = int(request.form.get("id", "0"))

        if action == "status" and booking_id:
            new_status = request.form.get("status", "pending")
            db.execute("UPDATE bookings SET status = ? WHERE id = ?", (new_status, booking_id))
            db.commit()
            flash(f"Rezervasyon durumu '{new_status}' olarak güncellendi.", "success")
            return redirect(url_for("admin_bookings"))

        elif action == "delete" and booking_id:
            db.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
            db.commit()
            flash("Rezervasyon silindi.", "info")
            return redirect(url_for("admin_bookings"))

    # Filter by status
    status_filter = request.args.get("status", "all")
    if status_filter and status_filter != "all":
        bookings = db.execute("""
            SELECT b.*, r.name_tr as room_name
            FROM bookings b LEFT JOIN rooms r ON b.room_id = r.id
            WHERE b.status = ?
            ORDER BY b.created_at DESC
        """, (status_filter,)).fetchall()
    else:
        bookings = db.execute("""
            SELECT b.*, r.name_tr as room_name
            FROM bookings b LEFT JOIN rooms r ON b.room_id = r.id
            ORDER BY b.created_at DESC
        """).fetchall()

    status_counts = {
        "all": db.execute("SELECT COUNT(*) as cnt FROM bookings").fetchone()["cnt"],
        "pending": db.execute("SELECT COUNT(*) as cnt FROM bookings WHERE status='pending'").fetchone()["cnt"],
        "confirmed": db.execute("SELECT COUNT(*) as cnt FROM bookings WHERE status='confirmed'").fetchone()["cnt"],
        "cancelled": db.execute("SELECT COUNT(*) as cnt FROM bookings WHERE status='cancelled'").fetchone()["cnt"],
    }

    return render_admin("Rezervasyonlar", """

<h2 class="mb-3">📅 Rezervasyonlar</h2>
<div class="mb-3">
    <a href="?status=all" class="btn btn-sm {{ 'btn-primary' if status_filter == 'all' or not status_filter else 'btn-outline-primary' }}">Tümü ({{ status_counts.all }})</a>
    <a href="?status=pending" class="btn btn-sm {{ 'btn-warning' if status_filter == 'pending' else 'btn-outline-warning' }}">Bekleyen ({{ status_counts.pending }})</a>
    <a href="?status=confirmed" class="btn btn-sm {{ 'btn-success' if status_filter == 'confirmed' else 'btn-outline-success' }}">Onaylı ({{ status_counts.confirmed }})</a>
    <a href="?status=cancelled" class="btn btn-sm {{ 'btn-danger' if status_filter == 'cancelled' else 'btn-outline-danger' }}">İptal ({{ status_counts.cancelled }})</a>
</div>
<div class="card">
    <div class="card-body p-0">
        <table class="table table-hover mb-0">
            <thead class="table-light"><tr>
                <th>#</th><th>Müşteri</th><th>İletişim</th><th>Oda</th><th>Giriş</th><th>Çıkış</th><th>Tutar</th><th>Durum</th><th>İşlem</th>
            </tr></thead>
            <tbody>
                {% for b in bookings %}
                <tr>
                    <td>{{ b.id }}</td>
                    <td><strong>{{ b.customer_name }}</strong></td>
                    <td><small>{{ b.email }}<br>{{ b.phone }}</small></td>
                    <td>{{ b.room_name or 'Oda #' ~ b.room_id }}</td>
                    <td>{{ b.check_in }}</td>
                    <td>{{ b.check_out }}</td>
                    <td>₺{{ "%.0f"|format(b.total_price) }}</td>
                    <td>
                        <span class="badge badge-status {{ 'bg-success' if b.status == 'confirmed' else 'bg-danger' if b.status == 'cancelled' else 'bg-warning text-dark' }}">
                            {{ b.status }}
                        </span>
                    </td>
                    <td>
                        <div class="btn-group btn-group-sm">
                            {% if b.status == 'pending' %}
                            <form method="POST" style="display:inline">
                                <input type="hidden" name="action" value="status">
                                <input type="hidden" name="id" value="{{ b.id }}">
                                <input type="hidden" name="status" value="confirmed">
                                <button class="btn btn-success" title="Onayla">✅</button>
                            </form>
                            {% endif %}
                            {% if b.status != 'cancelled' %}
                            <form method="POST" style="display:inline">
                                <input type="hidden" name="action" value="status">
                                <input type="hidden" name="id" value="{{ b.id }}">
                                <input type="hidden" name="status" value="cancelled">
                                <button class="btn btn-warning" title="İptal">❌</button>
                            </form>
                            {% endif %}
                            {% if b.status == 'cancelled' %}
                            <form method="POST" style="display:inline" onsubmit="return confirm('Rezervasyonu silmek istediğinize emin misiniz?')">
                                <input type="hidden" name="action" value="delete">
                                <input type="hidden" name="id" value="{{ b.id }}">
                                <button class="btn btn-danger" title="Sil">🗑</button>
                            </form>
                            {% endif %}
                        </div>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="9" class="text-center text-muted py-4">Henüz rezervasyon bulunmuyor.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>
""", bookings=bookings, status_filter=status_filter or "all", status_counts=status_counts)


# ---------------------------------------------------------------------------
# ADMIN MESSAGES
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/mesajlar", methods=["GET", "POST"])
@login_required
def admin_messages():
    db = get_db()

    if request.method == "POST":
        action = request.form.get("action", "")
        msg_id = int(request.form.get("id", "0"))

        if action == "read" and msg_id:
            db.execute("UPDATE contact_msgs SET read = 1 WHERE id = ?", (msg_id,))
            db.commit()
        elif action == "unread" and msg_id:
            db.execute("UPDATE contact_msgs SET read = 0 WHERE id = ?", (msg_id,))
            db.commit()
        elif action == "delete" and msg_id:
            db.execute("DELETE FROM contact_msgs WHERE id = ?", (msg_id,))
            db.commit()
            flash("Mesaj silindi.", "info")
        return redirect(url_for("admin_messages"))

    messages = db.execute(
        "SELECT * FROM contact_msgs ORDER BY created_at DESC"
    ).fetchall()

    return render_admin("Mesajlar", """

<h2 class="mb-3">📬 İletişim Mesajları</h2>
<div class="card">
    <div class="card-body p-0">
        <table class="table table-hover mb-0">
            <thead class="table-light"><tr>
                <th>#</th><th>Ad</th><th>E-posta</th><th>Konu</th><th>Mesaj</th><th>Tarih</th><th>Durum</th><th></th>
            </tr></thead>
            <tbody>
                {% for m in messages %}
                <tr class="{{ 'table-warning' if not m.read }}">
                    <td>{{ m.id }}</td>
                    <td><strong>{{ m.name }}</strong></td>
                    <td>{{ m.email }}</td>
                    <td>{{ m.subject }}</td>
                    <td><small>{{ m.message[:100] }}{% if m.message|length > 100 %}...{% endif %}</small></td>
                    <td><small>{{ m.created_at }}</small></td>
                    <td>{{ '✅' if m.read else '🆕' }}</td>
                    <td>
                        <div class="btn-group btn-group-sm">
                            <form method="POST" style="display:inline">
                                <input type="hidden" name="action" value="{{ 'unread' if m.read else 'read' }}">
                                <input type="hidden" name="id" value="{{ m.id }}">
                                <button class="btn btn-sm {{ 'btn-outline-warning' if m.read else 'btn-outline-success' }}" title="{{ 'Okunmadı' if m.read else 'Okundu' }}">{{ '📩' if m.read else '📖' }}</button>
                            </form>
                            <button class="btn btn-sm btn-outline-info" data-bs-toggle="modal" data-bs-target="#msgModal{{ m.id }}">👁</button>
                            <form method="POST" style="display:inline" onsubmit="return confirm('Silinsin mi?')">
                                <input type="hidden" name="action" value="delete">
                                <input type="hidden" name="id" value="{{ m.id }}">
                                <button class="btn btn-sm btn-outline-danger">🗑</button>
                            </form>
                        </div>
                        <!-- Message detail modal -->
                        <div class="modal fade" id="msgModal{{ m.id }}" tabindex="-1">
                            <div class="modal-dialog"><div class="modal-content">
                                <div class="modal-header">
                                    <h5 class="modal-title">{{ m.subject or 'Mesaj' }}</h5>
                                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                                </div>
                                <div class="modal-body">
                                    <p><strong>Gönderen:</strong> {{ m.name }} &lt;{{ m.email }}&gt;</p>
                                    <p><strong>Tarih:</strong> {{ m.created_at }}</p>
                                    <hr>
                                    <p>{{ m.message }}</p>
                                </div>
                            </div></div>
                        </div>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="8" class="text-center text-muted py-4">Henüz mesaj yok.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>
""", messages=messages)


# ---------------------------------------------------------------------------
# ADMIN CONTENTS
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/icerik", methods=["GET", "POST"])
@login_required
def admin_contents():
    db = get_db()

    if request.method == "POST":
        for key in request.form:
            if key.startswith("content_tr_"):
                content_key = key.replace("content_tr_", "")
                value_tr = request.form.get(f"content_tr_{content_key}", "")
                value_en = request.form.get(f"content_en_{content_key}", "")
                value_de = request.form.get(f"content_de_{content_key}", "")
                db.execute(
                    """UPDATE contents SET value_tr=?, value_en=?, value_de=?, updated_at=datetime('now','localtime')
                       WHERE key=?""",
                    (value_tr, value_en, value_de, content_key),
                )
        db.commit()
        flash("İçerikler başarıyla güncellendi.", "success")
        return redirect(url_for("admin_contents"))

    contents = db.execute("SELECT * FROM contents ORDER BY key ASC").fetchall()

    return render_admin("İçerik Yönetimi", """

<h2 class="mb-3">✏️ İçerik Yönetimi</h2>
<p class="text-muted">Site metinlerini üç dilde (TR, EN, DE) düzenleyin. <code>{{ site.anahtar }}</code> ile template'lerde kullanılır.</p>
<form method="POST">
    <div class="row">
        {% for c in contents %}
        <div class="col-12 mb-4">
            <div class="card">
                <div class="card-header"><code>{{ c.key }}</code></div>
                <div class="card-body">
                    <div class="row g-3">
                        <div class="col-md-4">
                            <label class="form-label"><strong>🇹🇷 Türkçe</strong></label>
                            <textarea name="content_tr_{{ c.key }}" class="form-control" rows="2">{{ c.value_tr }}</textarea>
                        </div>
                        <div class="col-md-4">
                            <label class="form-label"><strong>🇬🇧 English</strong></label>
                            <textarea name="content_en_{{ c.key }}" class="form-control" rows="2">{{ c.value_en }}</textarea>
                        </div>
                        <div class="col-md-4">
                            <label class="form-label"><strong>🇩🇪 Deutsch</strong></label>
                            <textarea name="content_de_{{ c.key }}" class="form-control" rows="2">{{ c.value_de }}</textarea>
                        </div>
                    </div>
                </div>
            </div>
        </div>
        {% endfor %}
    </div>
    <button type="submit" class="btn btn-primary btn-lg"><i class="bi bi-check-lg"></i> Tüm İçerikleri Kaydet</button>
</form>
""", contents=contents)


# ---------------------------------------------------------------------------
# ADMIN SETTINGS & PASSWORD
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/ayarlar", methods=["GET", "POST"])
@login_required
def admin_settings():
    db = get_db()

    if request.method == "POST":
        action = request.form.get("action", "settings")

        if action == "settings":
            for key in request.form:
                if key.startswith("setting_"):
                    setting_key = key.replace("setting_", "")
                    value = request.form.get(key, "")
                    db.execute(
                        """INSERT INTO settings (key, value, updated_at)
                           VALUES (?, ?, datetime('now','localtime'))
                           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')""",
                        (setting_key, value),
                    )
            db.commit()
            flash("Ayarlar güncellendi.", "success")

        elif action == "password":
            new_password = request.form.get("new_password", "").strip()
            new_password_confirm = request.form.get("new_password_confirm", "").strip()

            if not new_password:
                flash("Yeni şifre boş olamaz.", "danger")
            elif new_password != new_password_confirm:
                flash("Şifreler eşleşmiyor.", "danger")
            elif len(new_password) < 6:
                flash("Şifre en az 6 karakter olmalıdır.", "danger")
            else:
                hashed = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt())
                db.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (hashed.decode("utf-8"), current_user.id),
                )
                db.commit()
                flash("Şifre başarıyla güncellendi.", "success")

        return redirect(url_for("admin_settings"))

    settings = db.execute("SELECT * FROM settings ORDER BY key ASC").fetchall()

    return render_admin("Ayarlar", """

<h2 class="mb-3">⚙️ Site Ayarları</h2>
<div class="row">
    <div class="col-md-8">
        <div class="card mb-4">
            <div class="card-header"><strong>Genel Ayarlar</strong></div>
            <div class="card-body">
                <form method="POST">
                    <input type="hidden" name="action" value="settings">
                    {% for s in settings %}
                    <div class="mb-3">
                        <label class="form-label"><code>{{ s.key }}</code></label>
                        <input type="text" name="setting_{{ s.key }}" value="{{ s.value }}" class="form-control">
                        {% if s.key == 'contact_address' or s.key == 'site_description' %}
                        <small class="text-muted">Mevcut: {{ s.value[:80] }}</small>
                        {% endif %}
                    </div>
                    {% endfor %}
                    <button type="submit" class="btn btn-primary">Ayarları Kaydet</button>
                </form>
            </div>
        </div>
    </div>
    <div class="col-md-4">
        <div class="card mb-4">
            <div class="card-header"><strong>🔒 Şifre Değiştir</strong></div>
            <div class="card-body">
                <form method="POST">
                    <input type="hidden" name="action" value="password">
                    <div class="mb-3">
                        <label class="form-label">Yeni Şifre</label>
                        <input type="password" name="new_password" class="form-control" minlength="6" required>
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Yeni Şifre (Tekrar)</label>
                        <input type="password" name="new_password_confirm" class="form-control" minlength="6" required>
                    </div>
                    <button type="submit" class="btn btn-warning w-100">Şifreyi Güncelle</button>
                </form>
            </div>
        </div>
        <div class="card">
            <div class="card-header"><strong>📤 Dosya Yükleme</strong></div>
            <div class="card-body">
                <form id="uploadForm" enctype="multipart/form-data">
                    <div class="mb-3">
                        <input type="file" name="file" class="form-control" accept=".png,.jpg,.jpeg,.webp">
                    </div>
                    <button type="submit" class="btn btn-outline-primary w-100">Yükle</button>
                </form>
                <div id="uploadResult" class="mt-2"></div>
            </div>
        </div>
    </div>
</div>

""", _scripts=r"""{script}""", settings=settings)


# ---------------------------------------------------------------------------
# ADMIN FILE UPLOAD
# ---------------------------------------------------------------------------

@app.route("/yonetim/panel/upload", methods=["POST"])
@login_required
def admin_upload():
    if "file" not in request.files:
        return jsonify({"success": False, "message": "Dosya seçilmedi."}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"success": False, "message": "Dosya seçilmedi."}), 400

    if file and allowed_file(file.filename):
        ext = file.filename.rsplit(".", 1)[1].lower()
        unique_name = f"{uuid.uuid4().hex}.{ext}"
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
        file.save(filepath)
        file_url = url_for("static", filename=f"uploads/{unique_name}")
        return jsonify({"success": True, "url": file_url, "filename": unique_name})

    return jsonify({"success": False, "message": "Geçersiz dosya türü. İzin verilen: png, jpg, webp."}), 400


# ---------------------------------------------------------------------------
# LANGUAGE SWITCHER
# ---------------------------------------------------------------------------

@app.route("/lang/<lang>")
def set_lang(lang):
    """Set language cookie and redirect back."""
    if lang not in SUPPORTED_LANGS:
        lang = DEFAULT_LANG

    # Redirect to referrer or home
    next_page = request.args.get("next") or request.referrer or "/"
    # Prevent open redirect
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, next_page))
    if test_url.netloc != ref_url.netloc:
        next_page = "/"

    resp = make_response(redirect(next_page))
    resp.set_cookie("lang", lang, max_age=365 * 24 * 3600, httponly=True, samesite="Lax")
    return resp


# Static files helper
@app.route("/static/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


# ---------------------------------------------------------------------------
# Utility: allowed file check
# ---------------------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ---------------------------------------------------------------------------
# Security Headers
# ---------------------------------------------------------------------------
@app.after_request
def add_security_headers(response):
    """Her response'a güvenlik başlıkları ekle."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    # Admin panel: allow unsafe-inline for inline styles/scripts in admin HTML
    if request.path.startswith("/yonetim"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data: https:; "
            "font-src 'self' https://cdn.jsdelivr.net; "
            "frame-src 'self' https://www.google.com https://maps.google.com; "
            "connect-src 'self' https://cdn.jsdelivr.net"
        )
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    else:
        # Public API/endpoints: stricter CSP (no unsafe-inline for scripts)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data: https:; "
            "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; "
            "frame-src 'self' https://www.google.com https://maps.google.com; "
            "connect-src 'self' https://cdn.jsdelivr.net"
        )

    return response


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode, host="0.0.0.0", port=5000)
else:
    # Initialize DB on import (for gunicorn/wsgi)
    with app.app_context():
        init_db()
