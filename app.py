import base64
import csv
import hashlib
import io
import json
import os
import re
import ssl
import time
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, Response, render_template, request, redirect, url_for, flash, jsonify, session, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from markupsafe import Markup, escape
from sqlalchemy import inspect, text
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash, check_password_hash
from firebase_sync import (
    FirebaseError,
    firebase_enabled,
    firebase_lookup_user,
    firebase_refresh_token,
    firebase_send_password_reset,
    firebase_send_verification,
    firebase_sign_in,
    firebase_sign_up,
    firestore_pull_snapshot,
    firestore_push_snapshot,
    load_dotenv,
)

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

IS_VERCEL = bool(os.environ.get('VERCEL') or os.environ.get('VERCEL_ENV'))
app = Flask(__name__, instance_path='/tmp') if IS_VERCEL else Flask(__name__)
if IS_VERCEL:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'faithtrack-dev-change-me')
default_sqlite = 'sqlite:////tmp/faithtrack.db' if IS_VERCEL else 'sqlite:///faithtrack.db'
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', default_sqlite).replace('postgres://','postgresql://',1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['TEMPLATES_AUTO_RELOAD'] = not IS_VERCEL
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 86400
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=30)
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_HTTPONLY'] = True
if IS_VERCEL:
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['REMEMBER_COOKIE_SECURE'] = True
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.session_protection = None

class User(UserMixin, db.Model):
    id=db.Column(db.Integer, primary_key=True); name=db.Column(db.String(100), nullable=False)
    email=db.Column(db.String(180), unique=True, nullable=False); password_hash=db.Column(db.String(255), nullable=False)
    demo=db.Column(db.Boolean, default=False)
    firebase_uid=db.Column(db.String(128))
    email_verified=db.Column(db.Boolean, nullable=False, default=False)
    records=db.relationship('Record', backref='owner', lazy=True, cascade='all, delete-orphan')
    targets=db.relationship('Target', backref='owner', lazy=True, cascade='all, delete-orphan')
    settings=db.relationship('UserSettings', backref='owner', uselist=False, cascade='all, delete-orphan')
    avatar=db.relationship('UserAvatar', backref='owner', uselist=False, cascade='all, delete-orphan')
    custom_kinds=db.relationship('CustomKind', backref='owner', lazy=True, cascade='all, delete-orphan')
    custom_currencies=db.relationship('CustomCurrency', backref='owner', lazy=True, cascade='all, delete-orphan')
    bible_books=db.relationship('BibleBookProgress', backref='owner', lazy=True, cascade='all, delete-orphan')
    def set_password(self,p): self.password_hash=generate_password_hash(p)
    def check_password(self,p): return check_password_hash(self.password_hash,p)

class UserAvatar(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    mime_type = db.Column(db.String(40), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

MAX_AVATAR_BYTES = 2 * 1024 * 1024

def detect_image_mime(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return None

DEFAULT_VERSE_TEXT = 'Put yourselves to the test and judge yourselves, to find out whether you are living in faith.'
DEFAULT_VERSE_REF = '2 CORINTHIANS 13:5 · GNT'
CURRENCIES = [
    ('R', 'South African Rand (R)', 0.055, 'ZAR'),
    ('$', 'US Dollar ($)', 1.0, 'USD'),
    ('€', 'Euro (€)', 1.08, 'EUR'),
    ('£', 'British Pound (£)', 1.27, 'GBP'),
    ('₦', 'Nigerian Naira (₦)', 0.00065, 'NGN'),
    ('KSh', 'Kenyan Shilling (KSh)', 0.0077, 'KES'),
    ('GH₵', 'Ghanaian Cedi (GH₵)', 0.065, 'GHS'),
]
LIVE_RATES_URL = 'https://open.er-api.com/v6/latest/USD'
LIVE_RATES_TTL = 6 * 3600
LIVE_RATES_RETRY_BACKOFF = 300
_LIVE_RATES_CACHE = {'rates': {}, 'fetched_at': 0.0, 'failed_at': 0.0}

def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        if os.path.exists('/etc/ssl/cert.pem'):
            return ssl.create_default_context(cafile='/etc/ssl/cert.pem')
        return ssl.create_default_context()

def get_live_usd_rates():
    now = time.time()
    if _LIVE_RATES_CACHE['rates'] and (now - _LIVE_RATES_CACHE['fetched_at']) < LIVE_RATES_TTL:
        return _LIVE_RATES_CACHE['rates']
    if _LIVE_RATES_CACHE['failed_at'] and (now - _LIVE_RATES_CACHE['failed_at']) < LIVE_RATES_RETRY_BACKOFF:
        return _LIVE_RATES_CACHE['rates']
    try:
        req = urllib.request.Request(LIVE_RATES_URL, headers={'User-Agent': 'FaithTrack/1.0'})
        with urllib.request.urlopen(req, timeout=1.2, context=_ssl_context()) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
        rates = payload.get('rates')
        if isinstance(rates, dict) and rates.get('USD'):
            _LIVE_RATES_CACHE['rates'] = rates
            _LIVE_RATES_CACHE['fetched_at'] = now
            _LIVE_RATES_CACHE['failed_at'] = 0.0
            return rates
    except Exception:
        _LIVE_RATES_CACHE['failed_at'] = now
    return _LIVE_RATES_CACHE['rates']
ACCENT_COLORS = [
    ('violet', 'Violet', '#8063a8'),
    ('blue', 'Ocean Blue', '#2563eb'),
    ('sage', 'Sage Green', '#3f7d58'),
    ('amber', 'Warm Amber', '#b4690e'),
    ('rose', 'Rose', '#b84a62'),
]
DATE_FORMATS = [
    ('dmy', '14 Dec 2026'),
    ('iso', '2026-12-14'),
    ('mdy', '12/14/2026'),
]
BIBLE_TRANSLATIONS = ['GNT', 'KJV', 'NIV', 'ESV', 'NKJV', 'NLT', 'AMP']
DAILY_VERSES = [
    ('Examine yourselves, whether ye be in the faith; prove your own selves.', '2 CORINTHIANS 13:5'),
    ('Thy word is a lamp unto my feet, and a light unto my path.', 'PSALM 119:105'),
    ('Pray without ceasing. In every thing give thanks.', '1 THESSALONIANS 5:17–18'),
    ('Seek ye first the kingdom of God, and his righteousness.', 'MATTHEW 6:33'),
    ('Be still, and know that I am God.', 'PSALM 46:10'),
    ('Trust in the LORD with all thine heart; and lean not unto thine own understanding.', 'PROVERBS 3:5'),
    ('I can do all things through Christ which strengtheneth me.', 'PHILIPPIANS 4:13'),
    ('The LORD is my shepherd; I shall not want.', 'PSALM 23:1'),
    ('Draw nigh to God, and he will draw nigh to you.', 'JAMES 4:8'),
    ('Let us not be weary in well doing: for in due season we shall reap, if we faint not.', 'GALATIANS 6:9'),
    ('Honour the LORD with thy substance, and with the firstfruits of all thine increase.', 'PROVERBS 3:9'),
    ('Study to shew thyself approved unto God, a workman that needeth not to be ashamed.', '2 TIMOTHY 2:15'),
    ('They that wait upon the LORD shall renew their strength.', 'ISAIAH 40:31'),
    ('Create in me a clean heart, O God; and renew a right spirit within me.', 'PSALM 51:10'),
    ('The LORD is my light and my salvation; whom shall I fear?', 'PSALM 27:1'),
    ('For we walk by faith, not by sight.', '2 CORINTHIANS 5:7'),
    ('Delight thyself also in the LORD; and he shall give thee the desires of thine heart.', 'PSALM 37:4'),
    ('Cast thy burden upon the LORD, and he shall sustain thee.', 'PSALM 55:22'),
    ('Commit thy works unto the LORD, and thy thoughts shall be established.', 'PROVERBS 16:3'),
    ('Be strong and of a good courage; be not afraid, neither be thou dismayed.', 'JOSHUA 1:9'),
    ('And we know that all things work together for good to them that love God.', 'ROMANS 8:28'),
    ('The joy of the LORD is your strength.', 'NEHEMIAH 8:10'),
    ('Watch and pray, that ye enter not into temptation.', 'MATTHEW 26:41'),
    ('For God hath not given us the spirit of fear; but of power, and of love, and of a sound mind.', '2 TIMOTHY 1:7'),
    ('Thou wilt keep him in perfect peace, whose mind is stayed on thee.', 'ISAIAH 26:3'),
    ('Wait on the LORD: be of good courage, and he shall strengthen thine heart.', 'PSALM 27:14'),
    ('I will bless the LORD at all times: his praise shall continually be in my mouth.', 'PSALM 34:1'),
    ('Thy word have I hid in mine heart, that I might not sin against thee.', 'PSALM 119:11'),
    ('The name of the LORD is a strong tower: the righteous runneth into it, and is safe.', 'PROVERBS 18:10'),
    ('If any of you lack wisdom, let him ask of God, that giveth to all men liberally.', 'JAMES 1:5'),
    ('Grace be unto you, and peace, from God our Father, and from the Lord Jesus Christ.', 'PHILIPPIANS 1:2'),
    ('The LORD is nigh unto all them that call upon him, to all that call upon him in truth.', 'PSALM 145:18'),
    ('In all thy ways acknowledge him, and he shall direct thy paths.', 'PROVERBS 3:6'),
    ('My grace is sufficient for thee: for my strength is made perfect in weakness.', '2 CORINTHIANS 12:9'),
    ('Casting all your care upon him; for he careth for you.', '1 PETER 5:7'),
    ('Fear thou not; for I am with thee: be not dismayed; for I am thy God.', 'ISAIAH 41:10'),
    ('Let your light so shine before men, that they may see your good works.', 'MATTHEW 5:16'),
    ('The effectual fervent prayer of a righteous man availeth much.', 'JAMES 5:16'),
    ('And whatsoever ye do, do it heartily, as to the Lord, and not unto men.', 'COLOSSIANS 3:23'),
    ('Let the word of Christ dwell in you richly in all wisdom.', 'COLOSSIANS 3:16'),
    ('For where two or three are gathered together in my name, there am I in the midst of them.', 'MATTHEW 18:20'),
    ('But my God shall supply all your need according to his riches in glory by Christ Jesus.', 'PHILIPPIANS 4:19'),
    ('Blessed are the pure in heart: for they shall see God.', 'MATTHEW 5:8'),
    ('Give, and it shall be given unto you; good measure, pressed down, and shaken together.', 'LUKE 6:38'),
    ('The LORD bless thee, and keep thee: the LORD make his face shine upon thee.', 'NUMBERS 6:24–25'),
    ('Keep thy heart with all diligence; for out of it are the issues of life.', 'PROVERBS 4:23'),
    ('This is the day which the LORD hath made; we will rejoice and be glad in it.', 'PSALM 118:24'),
    ('O taste and see that the LORD is good: blessed is the man that trusteth in him.', 'PSALM 34:8'),
    ('He healeth the broken in heart, and bindeth up their wounds.', 'PSALM 147:3'),
    ('Come unto me, all ye that labour and are heavy laden, and I will give you rest.', 'MATTHEW 11:28'),
    ('I am the vine, ye are the branches: He that abideth in me bringeth forth much fruit.', 'JOHN 15:5'),
    ('Greater is he that is in you, than he that is in the world.', '1 JOHN 4:4'),
    ('Ask, and it shall be given you; seek, and ye shall find; knock, and it shall be opened.', 'MATTHEW 7:7'),
    ('The LORD is merciful and gracious, slow to anger, and plenteous in mercy.', 'PSALM 103:8'),
    ('Walk in the Spirit, and ye shall not fulfil the lust of the flesh.', 'GALATIANS 5:16'),
    ('Be ye doers of the word, and not hearers only, deceiving your own selves.', 'JAMES 1:22'),
    ('And the peace of God, which passeth all understanding, shall keep your hearts and minds.', 'PHILIPPIANS 4:7'),
    ('God is our refuge and strength, a very present help in trouble.', 'PSALM 46:1'),
    ('The steps of a good man are ordered by the LORD: and he delighteth in his way.', 'PSALM 37:23'),
    ('Rejoice in the Lord alway: and again I say, Rejoice.', 'PHILIPPIANS 4:4'),
    ('Faith cometh by hearing, and hearing by the word of God.', 'ROMANS 10:17'),
    ('If God be for us, who can be against us?', 'ROMANS 8:31'),
    ('A merry heart doeth good like a medicine.', 'PROVERBS 17:22'),
    ('Call unto me, and I will answer thee, and shew thee great and mighty things.', 'JEREMIAH 33:3'),
    ('The LORD shall fight for you, and ye shall hold your peace.', 'EXODUS 14:14'),
    ('He hath shewed thee, O man, what is good; to do justly, and to love mercy, and to walk humbly.', 'MICAH 6:8'),
    ('For I know the thoughts that I think toward you, saith the LORD, thoughts of peace.', 'JEREMIAH 29:11'),
    ('Let us therefore come boldly unto the throne of grace, that we may obtain mercy.', 'HEBREWS 4:16'),
    ('Now faith is the substance of things hoped for, the evidence of things not seen.', 'HEBREWS 11:1'),
    ('Wherefore seeing we also are compassed about with so great a cloud of witnesses, let us run with patience.', 'HEBREWS 12:1'),
    ('Looking unto Jesus the author and finisher of our faith.', 'HEBREWS 12:2'),
    ('For the word of God is quick, and powerful, and sharper than any twoedged sword.', 'HEBREWS 4:12'),
    ('Every good gift and every perfect gift is from above, and cometh down from the Father of lights.', 'JAMES 1:17'),
    ('Humble yourselves in the sight of the Lord, and he shall lift you up.', 'JAMES 4:10'),
    ('Above all things have fervent charity among yourselves: for charity shall cover the multitude of sins.', '1 PETER 4:8'),
    ('We love him, because he first loved us.', '1 JOHN 4:19'),
    ('I have no greater joy than to hear that my children walk in truth.', '3 JOHN 1:4'),
    ('Be thou faithful unto death, and I will give thee a crown of life.', 'REVELATION 2:10'),
    ('The LORD is my rock, and my fortress, and my deliverer; my God, my strength.', 'PSALM 18:2'),
    ('Teach me thy way, O LORD; I will walk in thy truth: unite my heart to fear thy name.', 'PSALM 86:11'),
    ('So teach us to number our days, that we may apply our hearts unto wisdom.', 'PSALM 90:12'),
    ('Enter into his gates with thanksgiving, and into his courts with praise.', 'PSALM 100:4'),
    ('Blessed is the man that feareth the LORD, that delighteth greatly in his commandments.', 'PSALM 112:1'),
    ('Search me, O God, and know my heart: try me, and know my thoughts.', 'PSALM 139:23'),
    ('Iron sharpeneth iron; so a man sharpeneth the countenance of his friend.', 'PROVERBS 27:17'),
    ('Where there is no vision, the people perish: but he that keepeth the law, happy is he.', 'PROVERBS 29:18'),
    ('Wait on the LORD, and keep his way, and he shall exalt thee.', 'PSALM 37:34'),
    ('For with God nothing shall be impossible.', 'LUKE 1:37'),
    ('Peace I leave with you, my peace I give unto you: let not your heart be troubled.', 'JOHN 14:27'),
    ('Go ye therefore, and teach all nations, baptizing them in the name of the Father, Son, and Holy Ghost.', 'MATTHEW 28:19'),
    ('Be strong in the Lord, and in the power of his might.', 'EPHESIANS 6:10'),
    ('For by grace are ye saved through faith; and that not of yourselves: it is the gift of God.', 'EPHESIANS 2:8'),
    ('Let us consider one another to provoke unto love and to good works.', 'HEBREWS 10:24'),
    ('The LORD shall preserve thy going out and thy coming in from this time forth, and even for evermore.', 'PSALM 121:8'),
    ('The grace of our Lord Jesus Christ be with you all. Amen.', 'REVELATION 22:21'),
]

class UserSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    currency = db.Column(db.String(10), nullable=False, default='R')
    default_period = db.Column(db.String(10), nullable=False, default='month')
    show_verse = db.Column(db.Boolean, nullable=False, default=True)
    verse_text = db.Column(db.String(300), nullable=False, default=DEFAULT_VERSE_TEXT)
    verse_ref = db.Column(db.String(100), nullable=False, default=DEFAULT_VERSE_REF)
    record_sort = db.Column(db.String(10), nullable=False, default='asc')
    date_format = db.Column(db.String(10), nullable=False, default='dmy')
    accent_color = db.Column(db.String(20), nullable=False, default='violet')
    notes_font_size = db.Column(db.String(10), nullable=False, default='normal')
    privacy_mode = db.Column(db.Boolean, nullable=False, default=False)
    auto_copy_targets = db.Column(db.Boolean, nullable=False, default=False)
    verse_mode = db.Column(db.String(10), nullable=False, default='daily')
    bible_translation = db.Column(db.String(20), nullable=False, default='KJV')
    fasting_unit = db.Column(db.String(10), nullable=False, default='hours')
    fasting_day_hours = db.Column(db.Float, nullable=False, default=24.0)

class CustomKind(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    name = db.Column(db.String(60), nullable=False)

class CustomCurrency(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    code = db.Column(db.String(10), nullable=False)
    label = db.Column(db.String(60), nullable=False)
    usd_rate = db.Column(db.Float, nullable=False)

def ensure_schema():
    db.create_all()
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if 'user' in tables:
        existing_u = {c['name'] for c in inspector.get_columns('user')}
        with db.engine.begin() as conn:
            if 'firebase_uid' not in existing_u:
                conn.execute(text('ALTER TABLE user ADD COLUMN firebase_uid VARCHAR(128)'))
            if 'email_verified' not in existing_u:
                conn.execute(text('ALTER TABLE user ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT 0'))
    if 'record' in tables:
        existing_r = {c['name'] for c in inspector.get_columns('record')}
        with db.engine.begin() as conn:
            if 'sync_id' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN sync_id VARCHAR(36)'))
            if 'learnings' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN learnings TEXT'))
            if 'implemented' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN implemented BOOLEAN NOT NULL DEFAULT 0'))
            if 'implemented_at' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN implemented_at DATE'))
            if 'status' not in existing_r:
                conn.execute(text("ALTER TABLE record ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT ''"))
            if 'status_date' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN status_date DATE'))
            if 'total_chapters' not in existing_r:
                conn.execute(text('ALTER TABLE record ADD COLUMN total_chapters INTEGER'))
        missing = Record.query.filter((Record.sync_id == None) | (Record.sync_id == '')).all()
        if missing:
            for r in missing:
                r.sync_id = uuid.uuid4().hex
            db.session.commit()
    if 'user_settings' in tables:
        existing = {c['name'] for c in inspector.get_columns('user_settings')}
        additions = [
            ('record_sort', "VARCHAR(10) NOT NULL DEFAULT 'asc'"),
            ('date_format', "VARCHAR(10) NOT NULL DEFAULT 'dmy'"),
            ('accent_color', "VARCHAR(20) NOT NULL DEFAULT 'violet'"),
            ('notes_font_size', "VARCHAR(10) NOT NULL DEFAULT 'normal'"),
            ('privacy_mode', 'BOOLEAN NOT NULL DEFAULT 0'),
            ('auto_copy_targets', 'BOOLEAN NOT NULL DEFAULT 0'),
            ('verse_mode', "VARCHAR(10) NOT NULL DEFAULT 'custom'"),
            ('bible_translation', "VARCHAR(20) NOT NULL DEFAULT 'KJV'"),
            ('fasting_unit', "VARCHAR(10) NOT NULL DEFAULT 'hours'"),
            ('fasting_day_hours', 'FLOAT NOT NULL DEFAULT 24.0'),
        ]
        with db.engine.begin() as conn:
            for col_name, col_def in additions:
                if col_name not in existing:
                    conn.execute(text(f'ALTER TABLE user_settings ADD COLUMN {col_name} {col_def}'))

def get_user_settings(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    s = UserSettings.query.filter_by(user_id=user.id).first()
    if not s:
        s = UserSettings(user_id=user.id)
        db.session.add(s)
        db.session.commit()
    return s

def all_currencies_for(user):
    live = get_live_usd_rates()
    items = []
    for code, lbl, fallback_rate, iso in CURRENCIES:
        per_usd = live.get(iso)
        if per_usd and per_usd > 0:
            rate = 1.0 / float(per_usd)
            is_live = True
        else:
            rate = fallback_rate
            is_live = False
        items.append({'code': code, 'label': lbl, 'usd_rate': rate, 'is_live': is_live, 'custom_id': None})
    if user and getattr(user, 'is_authenticated', False):
        customs = CustomCurrency.query.filter_by(user_id=user.id).order_by(CustomCurrency.id.asc()).all()
        for cc in customs:
            iso = cc.code.strip().upper()
            per_usd = live.get(iso)
            if per_usd and per_usd > 0:
                rate = 1.0 / float(per_usd)
                is_live = True
            else:
                rate = cc.usd_rate
                is_live = False
            items.append({'code': cc.code, 'label': f'{cc.label} ({cc.code})', 'usd_rate': rate, 'is_live': is_live, 'custom_id': cc.id})
    return items

def usd_rate_for(user, currency_code):
    for item in all_currencies_for(user):
        if item['code'] == currency_code:
            return item['usd_rate']
    return 1.0

def kinds_for(user, category):
    base = list(KINDS.get(category, []))
    if user and getattr(user, 'is_authenticated', False):
        extras = (CustomKind.query.filter_by(user_id=user.id, category=category)
                  .order_by(CustomKind.id.asc()).all())
        for ck in extras:
            if ck.name not in base:
                base.append(ck.name)
    return base

def format_date_value(d, fmt='dmy'):
    if not d:
        return ''
    if fmt == 'iso':
        return d.strftime('%Y-%m-%d')
    if fmt == 'mdy':
        return d.strftime('%m/%d/%Y')
    return d.strftime('%d %b %Y')

def active_verse_for(s):
    default_texts = {
        DEFAULT_VERSE_TEXT,
        'Examine yourselves, whether ye be in the faith; prove your own selves.',
        '',
    }
    use_daily = (not s) or (s.verse_mode == 'daily') or ((s.verse_text or '').strip() in default_texts)
    if use_daily:
        v_text, v_ref = DAILY_VERSES[date.today().toordinal() % len(DAILY_VERSES)]
        return v_text, f'{v_ref} · KJV'
    translation = (s.bible_translation or 'KJV').strip()
    ref = (s.verse_ref or DEFAULT_VERSE_REF).strip()
    if '·' not in ref and translation:
        ref = f'{ref} · {translation}'
    return s.verse_text or DEFAULT_VERSE_TEXT, ref

@app.template_filter('fmt_date')
def fmt_date_filter(d):
    s = get_user_settings(current_user)
    return format_date_value(d, s.date_format if s else 'dmy')

@app.template_filter('cat_label')
def cat_label_filter(c):
    if c == 'Verses':
        return 'Memorised verses'
    if c == 'Trips':
        return 'Trips & travels'
    return c

@app.template_filter('highlight_verse')
def highlight_verse_filter(value):
    safe = str(escape(value or ''))
    highlighted = re.sub(
        r'(judge yoursel(?:f|ves))',
        r'<strong class="verse-emphasis">\1</strong>',
        safe,
        flags=re.IGNORECASE,
    )
    return Markup(highlighted)

@app.context_processor
def inject_user_settings():
    avatar_url = None
    s = get_user_settings(current_user)
    topbar_targets = {'total': 0, 'met': 0}
    pending_actions_count = 0
    quick_add_kinds = {}
    if current_user and getattr(current_user, 'is_authenticated', False):
        av = UserAvatar.query.filter_by(user_id=current_user.id).first()
        if av:
            ver = int(av.updated_at.timestamp()) if av.updated_at else 1
            avatar_url = url_for('user_avatar', uid=current_user.id, v=ver)
        today = date.today()
        cur_targets = Target.query.filter_by(
            user_id=current_user.id, month=today.month, year=today.year
        ).all()
        if cur_targets:
            cur_actual = totals(records_for('month', year=today.year, month=today.month))
            met = sum(1 for t in cur_targets if t.value and cur_actual.get(t.category, 0) >= t.value)
            topbar_targets = {'total': len(cur_targets), 'met': met}
        pending_actions_count = (
            Record.query.filter(
                Record.user_id == current_user.id,
                Record.learnings != None,
                Record.learnings != '',
                Record.implemented == False,
            ).count()
        )
        quick_add_kinds = {c: kinds_for(current_user, c) for c in CATEGORIES}
    v_text, v_ref = active_verse_for(s)
    return {
        'user_settings': s,
        'user_avatar_url': avatar_url,
        'active_verse_text': v_text,
        'active_verse_ref': v_ref,
        'current_year': date.today().year,
        'firebase_is_enabled': firebase_enabled(),
        'last_synced_at': session.get('last_synced_at'),
        'all_categories': CATEGORIES,
        'topbar_targets': topbar_targets,
        'pending_actions_count': pending_actions_count,
        'quick_add_kinds': quick_add_kinds,
    }

_FB_TOKEN_CACHE = {}

def _store_fb_tokens(auth_res, email=None, name=None):
    uid = auth_res.get('uid') or session.get('fb_uid') or ''
    if uid:
        session['fb_uid'] = uid
        if auth_res.get('id_token'):
            _FB_TOKEN_CACHE[uid] = (auth_res['id_token'], auth_res.get('expires_at', time.time() + 3000))
    if auth_res.get('refresh_token'):
        session['fb_refresh_token'] = auth_res['refresh_token']
    if email:
        session['fb_email'] = email.lower()
        session['auth_email'] = email.lower()
    if name:
        session['fb_name'] = name
        session['auth_name'] = name

def _get_valid_fb_token():
    uid = session.get('fb_uid') or ''
    cached = _FB_TOKEN_CACHE.get(uid)
    if cached and time.time() < cached[1]:
        return cached[0]
    refresh_token = session.get('fb_refresh_token')
    if refresh_token:
        try:
            refreshed = firebase_refresh_token(refresh_token)
            _store_fb_tokens(refreshed)
            return refreshed.get('id_token')
        except FirebaseError:
            return None
    return None

def build_user_snapshot(user):
    s = get_user_settings(user)
    records = (Record.query.filter_by(user_id=user.id)
               .order_by(Record.date.asc(), Record.id.asc()).all())
    targets_rows = (Target.query.filter_by(user_id=user.id)
                    .order_by(Target.year.asc(), Target.month.asc()).all())
    kinds_rows = CustomKind.query.filter_by(user_id=user.id).order_by(CustomKind.id.asc()).all()
    curr_rows = CustomCurrency.query.filter_by(user_id=user.id).order_by(CustomCurrency.id.asc()).all()
    bible_rows = BibleBookProgress.query.filter_by(user_id=user.id).order_by(BibleBookProgress.id.asc()).all()
    av = UserAvatar.query.filter_by(user_id=user.id).first()
    avatar_payload = None
    if av and av.data and len(av.data) <= 350_000:
        avatar_payload = {
            'mime_type': av.mime_type,
            'data_b64': base64.b64encode(av.data).decode('ascii'),
        }
    return {
        'updated_at': datetime.utcnow().isoformat() + 'Z',
        'avatar': avatar_payload,
        'settings': {
            'currency': s.currency,
            'default_period': s.default_period,
            'show_verse': s.show_verse,
            'verse_text': s.verse_text,
            'verse_ref': s.verse_ref,
            'record_sort': s.record_sort,
            'date_format': s.date_format,
            'accent_color': s.accent_color,
            'notes_font_size': s.notes_font_size,
            'privacy_mode': s.privacy_mode,
            'auto_copy_targets': s.auto_copy_targets,
            'verse_mode': s.verse_mode,
            'bible_translation': 'KJV',
            'fasting_unit': s.fasting_unit,
            'fasting_day_hours': s.fasting_day_hours,
        } if s else {},
        'custom_kinds': [{'category': ck.category, 'name': ck.name} for ck in kinds_rows],
        'custom_currencies': [{'code': cc.code, 'label': cc.label, 'usd_rate': cc.usd_rate} for cc in curr_rows],
        'records': [
            {
                'sync_id': r.sync_id or uuid.uuid4().hex,
                'date': r.date.isoformat(), 'category': r.category, 'kind': r.kind,
                'title': r.title or '', 'person': r.person or '', 'author': r.author or '',
                'building': r.building or '', 'description': r.description or '',
                'notes': r.notes or '', 'learnings': r.learnings or '',
                'implemented': bool(r.implemented),
                'implemented_at': r.implemented_at.isoformat() if r.implemented_at else None,
                'status': r.status or '',
                'status_date': r.status_date.isoformat() if r.status_date else None,
                'total_chapters': r.total_chapters,
                'amount': r.amount, 'hours': r.hours, 'chapters': r.chapters,
            }
            for r in records
        ],
        'bible_books': [
            {'book_name': b.book_name, 'completed_at': b.completed_at.isoformat() if b.completed_at else None}
            for b in bible_rows
        ],
        'targets': [
            {'year': t.year, 'month': t.month, 'category': t.category, 'metric': t.metric, 'value': t.value}
            for t in targets_rows
        ],
    }

def apply_user_snapshot(user, snapshot):
    if not isinstance(snapshot, dict):
        return False
    s_data = snapshot.get('settings')
    if isinstance(s_data, dict):
        s = get_user_settings(user)
        for key in ('currency', 'default_period', 'show_verse', 'verse_text', 'verse_ref',
                    'record_sort', 'date_format', 'accent_color', 'notes_font_size',
                    'privacy_mode', 'auto_copy_targets', 'verse_mode', 'fasting_unit', 'fasting_day_hours'):
            if key in s_data and s_data[key] is not None:
                setattr(s, key, s_data[key])
        s.bible_translation = 'KJV'

    if isinstance(snapshot.get('custom_kinds'), list):
        CustomKind.query.filter_by(user_id=user.id).delete()
        for ck in snapshot['custom_kinds']:
            if isinstance(ck, dict) and ck.get('category') in CATEGORIES and ck.get('name'):
                db.session.add(CustomKind(user_id=user.id, category=ck['category'], name=str(ck['name'])[:60]))

    if isinstance(snapshot.get('custom_currencies'), list):
        CustomCurrency.query.filter_by(user_id=user.id).delete()
        for cc in snapshot['custom_currencies']:
            if isinstance(cc, dict) and cc.get('code') and cc.get('label') and cc.get('usd_rate'):
                db.session.add(CustomCurrency(user_id=user.id, code=str(cc['code'])[:10], label=str(cc['label'])[:60], usd_rate=float(cc['usd_rate'])))

    if isinstance(snapshot.get('records'), list):
        Record.query.filter_by(user_id=user.id).delete()
        for item in snapshot['records']:
            if not isinstance(item, dict) or item.get('category') not in CATEGORIES:
                continue
            try:
                rec_date = date.fromisoformat(str(item.get('date', ''))[:10])
            except ValueError:
                continue
            impl_at = None
            if item.get('implemented_at'):
                try:
                    impl_at = date.fromisoformat(str(item['implemented_at'])[:10])
                except ValueError:
                    impl_at = None
            stat_dt = None
            if item.get('status_date'):
                try:
                    stat_dt = date.fromisoformat(str(item['status_date'])[:10])
                except ValueError:
                    stat_dt = None
            db.session.add(Record(
                user_id=user.id, sync_id=str(item.get('sync_id') or _deterministic_sync_id(item))[:36],
                category=item['category'], kind=str(item.get('kind') or item['category'])[:60],
                date=rec_date, title=str(item.get('title') or '')[:180], person=str(item.get('person') or '')[:180],
                author='KJV' if item['category'] == 'Verses' else str(item.get('author') or '')[:180],
                building=str(item.get('building') or '')[:120], description=str(item.get('description') or ''),
                notes=str(item.get('notes') or ''), learnings=str(item.get('learnings') or ''),
                implemented=bool(item.get('implemented')), implemented_at=impl_at,
                status=str(item.get('status') or '')[:20], status_date=stat_dt,
                total_chapters=int(item['total_chapters']) if item.get('total_chapters') not in (None, '') else None,
                amount=float(item['amount']) if item.get('amount') not in (None, '') else None,
                hours=float(item['hours']) if item.get('hours') not in (None, '') else None,
                chapters=int(item['chapters']) if item.get('chapters') not in (None, '') else None,
            ))

    if isinstance(snapshot.get('bible_books'), list):
        BibleBookProgress.query.filter_by(user_id=user.id).delete()
        valid_books = set(BIBLE_BOOKS_OT + BIBLE_BOOKS_NT)
        seen_books = set()
        for item in snapshot['bible_books']:
            bname = item.get('book_name') if isinstance(item, dict) else (item if isinstance(item, str) else None)
            if not bname or bname not in valid_books or bname in seen_books:
                continue
            seen_books.add(bname)
            comp_at = None
            if isinstance(item, dict) and item.get('completed_at'):
                try:
                    comp_at = date.fromisoformat(str(item['completed_at'])[:10])
                except ValueError:
                    comp_at = None
            db.session.add(BibleBookProgress(user_id=user.id, book_name=bname, completed_at=comp_at or date.today()))

    if isinstance(snapshot.get('targets'), list):
        Target.query.filter_by(user_id=user.id).delete()
        for item in snapshot['targets']:
            if not isinstance(item, dict) or item.get('category') not in CATEGORIES:
                continue
            try:
                db.session.add(Target(
                    user_id=user.id, category=item['category'], metric=str(item.get('metric') or METRICS[item['category']][0])[:30],
                    value=float(item['value']), month=int(item['month']), year=int(item['year']),
                ))
            except (KeyError, TypeError, ValueError):
                continue

    if 'avatar' in snapshot:
        av_data = snapshot.get('avatar')
        existing_av = UserAvatar.query.filter_by(user_id=user.id).first()
        if isinstance(av_data, dict) and av_data.get('data_b64') and av_data.get('mime_type'):
            try:
                raw_bytes = base64.b64decode(av_data['data_b64'])
                mime = detect_image_mime(raw_bytes) or av_data['mime_type']
                if existing_av:
                    existing_av.mime_type = mime
                    existing_av.data = raw_bytes
                    existing_av.updated_at = datetime.utcnow()
                else:
                    db.session.add(UserAvatar(user_id=user.id, mime_type=mime, data=raw_bytes, updated_at=datetime.utcnow()))
            except Exception:
                pass
        elif av_data is None and existing_av:
            db.session.delete(existing_av)

    db.session.commit()
    return True

def _deterministic_sync_id(item):
    raw = '|'.join([
        str(item.get('category') or ''),
        str(item.get('kind') or ''),
        str(item.get('date') or '')[:10],
        str(item.get('title') or ''),
        str(item.get('person') or ''),
        str(item.get('description') or ''),
        str(item.get('amount') if item.get('amount') is not None else ''),
        str(item.get('hours') if item.get('hours') is not None else ''),
        str(item.get('chapters') if item.get('chapters') is not None else ''),
    ])
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:32]

_LOCAL_CLOUD_REV = {}
_LOCAL_PULL_AT = {}

def sync_push(user):
    if not firebase_enabled() or not user or not getattr(user, 'firebase_uid', None) or getattr(user, 'demo', False):
        return False
    id_token = _get_valid_fb_token()
    if not id_token:
        return False
    try:
        snap = build_user_snapshot(user)
        firestore_push_snapshot(user.firebase_uid, id_token, snap)
        rev = snap.get('updated_at', '')
        _LOCAL_CLOUD_REV[user.firebase_uid] = rev
        _LOCAL_PULL_AT[user.firebase_uid] = time.time()
        session['cloud_rev'] = rev
        session['last_synced_at'] = datetime.utcnow().strftime('%H:%M UTC')
        return True
    except FirebaseError:
        return False

def sync_pull(user):
    if not firebase_enabled() or not user or not getattr(user, 'firebase_uid', None) or getattr(user, 'demo', False):
        return False
    id_token = _get_valid_fb_token()
    if not id_token:
        return False
    try:
        snap = firestore_pull_snapshot(user.firebase_uid, id_token)
        if snap:
            apply_user_snapshot(user, snap)
            rev = snap.get('updated_at', '')
            _LOCAL_CLOUD_REV[user.firebase_uid] = rev
            _LOCAL_PULL_AT[user.firebase_uid] = time.time()
            session['cloud_rev'] = rev
            session['last_synced_at'] = datetime.utcnow().strftime('%H:%M UTC')
            return True
        return False
    except FirebaseError:
        return False

@app.before_request
def ensure_fresh_cloud_state():
    if not IS_VERCEL or not firebase_enabled():
        return
    if request.endpoint in ('static', 'pwa_manifest', 'pwa_service_worker', 'user_avatar'):
        return
    if not current_user or not getattr(current_user, 'is_authenticated', False):
        return
    fb_uid = getattr(current_user, 'firebase_uid', None)
    if not fb_uid or getattr(current_user, 'demo', False):
        return
    sess_rev = session.get('cloud_rev')
    local_rev = _LOCAL_CLOUD_REV.get(fb_uid)
    stale_age = (time.time() - _LOCAL_PULL_AT.get(fb_uid, 0)) > 300
    if (sess_rev and sess_rev != local_rev) or (not local_rev and not sess_rev) or stale_age:
        sync_pull(current_user)

class Record(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False)
    sync_id=db.Column(db.String(36), default=lambda: uuid.uuid4().hex)
    category=db.Column(db.String(30),nullable=False); kind=db.Column(db.String(60),nullable=False)
    title=db.Column(db.String(180)); person=db.Column(db.String(180)); author=db.Column(db.String(180))
    description=db.Column(db.Text); notes=db.Column(db.Text); learnings=db.Column(db.Text)
    implemented=db.Column(db.Boolean, nullable=False, default=False); implemented_at=db.Column(db.Date)
    status=db.Column(db.String(20), nullable=False, default=''); status_date=db.Column(db.Date)
    total_chapters=db.Column(db.Integer)
    amount=db.Column(db.Float); hours=db.Column(db.Float); chapters=db.Column(db.Integer)
    building=db.Column(db.String(120)); date=db.Column(db.Date,nullable=False,default=date.today)
    created_at=db.Column(db.DateTime,default=datetime.utcnow)

class Target(db.Model):
    id=db.Column(db.Integer,primary_key=True); user_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False)
    category=db.Column(db.String(30),nullable=False); metric=db.Column(db.String(30),nullable=False)
    value=db.Column(db.Float,nullable=False); month=db.Column(db.Integer,nullable=False); year=db.Column(db.Integer,nullable=False)

class BibleBookProgress(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    book_name = db.Column(db.String(40), nullable=False)
    completed_at = db.Column(db.Date, default=date.today)

BIBLE_BOOKS_OT = [
    'Genesis','Exodus','Leviticus','Numbers','Deuteronomy','Joshua','Judges','Ruth',
    '1 Samuel','2 Samuel','1 Kings','2 Kings','1 Chronicles','2 Chronicles','Ezra','Nehemiah','Esther',
    'Job','Psalms','Proverbs','Ecclesiastes','Song of Solomon',
    'Isaiah','Jeremiah','Lamentations','Ezekiel','Daniel',
    'Hosea','Joel','Amos','Obadiah','Jonah','Micah','Nahum','Habakkuk','Zephaniah','Haggai','Zechariah','Malachi',
]
BIBLE_BOOKS_NT = [
    'Matthew','Mark','Luke','John','Acts','Romans','1 Corinthians','2 Corinthians',
    'Galatians','Ephesians','Philippians','Colossians','1 Thessalonians','2 Thessalonians',
    '1 Timothy','2 Timothy','Titus','Philemon','Hebrews','James','1 Peter','2 Peter',
    '1 John','2 John','3 John','Jude','Revelation',
]

@login_manager.user_loader
def load_user(uid):
    auth_email = session.get('auth_email') or session.get('fb_email')
    u = db.session.get(User, int(uid))
    if u and (not auth_email or u.email == auth_email):
        return u
    # Serverless cold-start / container-switch recovery: rehydrate user from signed session
    if auth_email:
        u = User.query.filter_by(email=auth_email).first()
        if not u:
            u = User(
                name=session.get('auth_name') or session.get('fb_name') or auth_email.split('@')[0].title(),
                email=auth_email,
                firebase_uid=session.get('fb_uid'),
                email_verified=bool(session.get('fb_uid')),
            )
            u.set_password(os.urandom(16).hex())
            db.session.add(u)
            db.session.commit()
        if u.firebase_uid and firebase_enabled():
            sync_pull(u)
        session['_user_id'] = str(u.id)
        return u
    return u

CATEGORIES=['Finance','Prayer','Fasting','Bible','Verses','Ministry','Messages','Books','Gratitude','Trips']
KINDS={'Finance':['Tithes','Offerings','Bussing','Honour'],'Prayer':['Prayer session'],'Fasting':['Full fast','Water fast','Daniel fast','Partial fast'],'Bible':['Bible reading'],'Verses':['Memorised','Reviewing','Meditating'],'Ministry':['Leader','Soul won','Fellowship'],'Messages':['Message listened'],'Books':['Book reading'],'Gratitude':['Answered prayer','Daily gratitude','Testimony','Blessing'],'Trips':['Mission trip','Conference','Camp / retreat','Church visit','Personal travel']}
METRICS={'Finance':('amount','R'),'Prayer':('hours','hours'),'Fasting':('hours','hours'),'Bible':('chapters','chapters'),'Verses':('count','verses'),'Ministry':('count','entries'),'Messages':('count','messages'),'Books':('count','books'),'Gratitude':('count','entries'),'Trips':('count','trips')}
SECTION_VERSES = {
    'Finance': (
        'Upon the first day of the week let every one of you lay by him in store, as God hath prospered him, that there be no gatherings when I come.',
        'lay by him in store, as God hath prospered him',
        '1 CORINTHIANS 16:2 · KJV',
    ),
    'Prayer': (
        'Be careful for nothing; but in every thing by prayer and supplication with thanksgiving let your requests be made known unto God.',
        'by prayer and supplication with thanksgiving',
        'PHILIPPIANS 4:6 · KJV',
    ),
    'Fasting': (
        'Moreover when ye fast, be not, as the hypocrites, of a sad countenance… But thou, when thou fastest, anoint thine head, and wash thy face; that thou appear not unto men to fast, but unto thy Father which is in secret.',
        'when thou fastest, anoint thine head, and wash thy face',
        'MATTHEW 6:16–18 · KJV',
    ),
    'Bible': (
        'Sanctify them through thy truth: thy word is truth.',
        'thy word is truth',
        'JOHN 17:17 · KJV',
    ),
    'Verses': (
        'This book of the law shall not depart out of thy mouth; but thou shalt meditate therein day and night, that thou mayest observe to do according to all that is written therein: for then thou shalt make thy way prosperous, and then thou shalt have good success.',
        'meditate therein day and night',
        'JOSHUA 1:8 · KJV',
    ),
    'Ministry': (
        'And I thank Christ Jesus our Lord, who hath enabled me, for that he counted me faithful, putting me into the ministry;',
        'counted me faithful, putting me into the ministry',
        '1 TIMOTHY 1:12 · KJV',
    ),
    'Messages': (
        'And the things that thou hast heard of me among many witnesses, the same commit thou to faithful men, who shall be able to teach others also.',
        'commit thou to faithful men, who shall be able to teach others also',
        '2 TIMOTHY 2:2 · KJV',
    ),
    'Books': (
        'The cloke that I left at Troas with Carpus, when thou comest, bring with thee, and the books, but especially the parchments.',
        'and the books, but especially the parchments',
        '2 TIMOTHY 4:13 · KJV',
    ),
    'Gratitude': (
        'In every thing give thanks: for this is the will of God in Christ Jesus concerning you.',
        'In every thing give thanks',
        '1 THESSALONIANS 5:18 · KJV',
    ),
    'Trips': (
        'The LORD shall preserve thy going out and thy coming in from this time forth, and even for evermore.',
        'preserve thy going out and thy coming in',
        'PSALM 121:8 · KJV',
    ),
}

def render_section_verse(category):
    entry = SECTION_VERSES.get(category)
    if not entry:
        return None
    full_text, key_phrase, ref = entry
    safe_full = str(escape(full_text))
    safe_key = str(escape(key_phrase))
    marked = safe_full.replace(safe_key, f'<mark class="theme-highlight">{safe_key}</mark>', 1)
    return {'html': Markup(marked), 'ref': ref}

def records_for(period='month',year=None,month=None):
    q=Record.query.filter_by(user_id=current_user.id)
    y=year or date.today().year
    q=q.filter(db.extract('year',Record.date)==y)
    if period=='month': q=q.filter(db.extract('month',Record.date)==(month or date.today().month))
    return q.all()

def totals(rows):
    out={}
    for c in CATEGORIES:
        rs=[r for r in rows if r.category==c]
        if c=='Finance': v=sum(r.amount or 0 for r in rs)
        elif c in ('Prayer','Fasting'): v=sum(r.hours or 0 for r in rs)
        elif c=='Bible': v=sum(r.chapters or 0 for r in rs)
        else: v=len(rs)
        out[c]=v
    return out

def compute_streak(user_id, category=None, min_per_day=1):
    q = Record.query.with_entities(Record.date).filter_by(user_id=user_id)
    if category:
        q = q.filter(Record.category == category)
    counts = {}
    for (d,) in q.all():
        counts[d] = counts.get(d, 0) + 1
    qualified = {d for d, c in counts.items() if c >= min_per_day}
    if not qualified:
        return 0
    today = date.today()
    cur = today if today in qualified else (today - timedelta(days=1))
    if cur not in qualified:
        return 0
    streak = 0
    while cur in qualified:
        streak += 1
        cur -= timedelta(days=1)
    return streak

def build_target_progress(targets_rows, actual_map):
    items = []
    by_cat = {}
    for t in targets_rows:
        done = actual_map.get(t.category, 0)
        pct = min(100, int(round((done / t.value) * 100))) if t.value else 0
        raw_pct = int(round((done / t.value) * 100)) if t.value else 0
        rem = max(0, t.value - done) if t.value else 0
        canonical_metric = METRICS.get(t.category, (t.metric, ''))[0]
        entry = {
            'id': t.id,
            'category': t.category,
            'metric': canonical_metric,
            'value': t.value,
            'done': done,
            'pct': pct,
            'raw_pct': raw_pct,
            'remaining': rem,
            'met': bool(t.value and done >= t.value),
        }
        items.append(entry)
        by_cat[t.category] = entry
    return items, by_cat

def sync_yearly_target_from_monthly(user_id, category, year):
    """Roll up all monthly targets (month 1..12) for (category, year) into the yearly target (month=0)."""
    monthly_rows = Target.query.filter(
        Target.user_id == user_id,
        Target.category == category,
        Target.year == year,
        Target.month > 0,
    ).all()
    yearly_rows = Target.query.filter_by(
        user_id=user_id, category=category, year=year, month=0
    ).order_by(Target.id.asc()).all()
    canonical_metric = METRICS.get(category, ('count', ''))[0]

    if monthly_rows:
        total_val = round(sum(float(m.value or 0) for m in monthly_rows), 2)
        if yearly_rows:
            yt = yearly_rows[0]
            yt.value = total_val
            yt.metric = canonical_metric
            for dup in yearly_rows[1:]:
                db.session.delete(dup)
        else:
            db.session.add(Target(
                user_id=user_id, category=category, metric=canonical_metric,
                value=total_val, month=0, year=year,
            ))
        return total_val
    return None

def sync_all_yearly_targets_for_year(user_id, year):
    """Ensure any category with monthly targets in `year` has a matching yearly target if none exists yet."""
    monthly_cats = {
        c for (c,) in db.session.query(Target.category).filter(
            Target.user_id == user_id, Target.year == year, Target.month > 0
        ).distinct().all()
    }
    existing_yearly_cats = {
        c for (c,) in db.session.query(Target.category).filter(
            Target.user_id == user_id, Target.year == year, Target.month == 0
        ).distinct().all()
    }
    changed = False
    for cat in monthly_cats - existing_yearly_cats:
        if sync_yearly_target_from_monthly(user_id, cat, year) is not None:
            changed = True
    if changed:
        db.session.commit()

def compute_target_history(user_id, ref_year, ref_month, months_back=6):
    all_targets = Target.query.filter(Target.user_id == user_id, Target.month > 0).all()
    if not all_targets:
        return {'history': [], 'overall_streak': 0, 'category_streaks': {}}
    by_ym = {}
    for t in all_targets:
        by_ym.setdefault((t.year, t.month), []).append(t)

    # Pre-fetch records for all years referenced in targets (plus ref_year)
    years_needed = {t.year for t in all_targets} | {ref_year}
    all_recs = Record.query.filter(
        Record.user_id == user_id,
        db.extract('year', Record.date).in_(years_needed),
    ).all()
    recs_by_ym = {}
    for r in all_recs:
        recs_by_ym.setdefault((r.date.year, r.date.month), []).append(r)

    def month_eval(y, m):
        ts = by_ym.get((y, m), [])
        if not ts:
            return 0, 0, set()
        act = totals(recs_by_ym.get((y, m), []))
        met_cats = {t.category for t in ts if t.value and act.get(t.category, 0) >= t.value}
        return len(ts), len(met_cats), met_cats

    def prev_ym(y, m):
        return (y - 1, 12) if m == 1 else (y, m - 1)

    # Recent history (up to months_back months ending at ref_year/ref_month)
    history = []
    cy, cm = ref_year, ref_month
    for _ in range(months_back):
        tot_t, met_t, _ = month_eval(cy, cm)
        history.append({
            'year': cy,
            'month': cm,
            'label': date(cy, cm, 1).strftime('%b %Y'),
            'total': tot_t,
            'met': met_t,
            'pct': int(round((met_t / tot_t) * 100)) if tot_t else 0,
        })
        cy, cm = prev_ym(cy, cm)

    # Overall streak: consecutive months (from current or previous month) with >=1 target met
    overall_streak = 0
    cy, cm = ref_year, ref_month
    tot0, met0, _ = month_eval(cy, cm)
    if met0 == 0:
        cy, cm = prev_ym(cy, cm)
    for _ in range(24):
        tot_m, met_m, _ = month_eval(cy, cm)
        if tot_m > 0 and met_m > 0:
            overall_streak += 1
            cy, cm = prev_ym(cy, cm)
        else:
            break

    # Per-category consecutive months hitting target
    cat_streaks = {}
    for c in CATEGORIES:
        s_count = 0
        cy, cm = ref_year, ref_month
        _, _, met_set = month_eval(cy, cm)
        if c not in met_set:
            cy, cm = prev_ym(cy, cm)
        for _ in range(24):
            _, _, met_set = month_eval(cy, cm)
            if c in met_set:
                s_count += 1
                cy, cm = prev_ym(cy, cm)
            else:
                break
        if s_count > 0:
            cat_streaks[c] = s_count

    return {
        'history': history,
        'overall_streak': overall_streak,
        'category_streaks': cat_streaks,
    }

@app.route('/')
@login_required
def home():
    s = get_user_settings(current_user)
    default_period = s.default_period if s and s.default_period in ('month', 'year') else 'month'
    period=request.args.get('period', default_period); year=int(request.args.get('year',date.today().year)); month=int(request.args.get('month',date.today().month))
    rows=records_for(period,year,month)
    t = totals(rows)
    month_totals = t if period == 'month' else totals(records_for('month', year, month))
    year_totals = t if period == 'year' else totals(records_for('year', year))
    sync_all_yearly_targets_for_year(current_user.id, year)
    ts_month_rows = (Target.query.filter_by(user_id=current_user.id, month=month, year=year)
                     .order_by(Target.category.asc()).all())
    ts_year_rows = (Target.query.filter_by(user_id=current_user.id, month=0, year=year)
                    .order_by(Target.category.asc()).all())
    month_targets, month_targets_by_cat = build_target_progress(ts_month_rows, month_totals)
    year_targets, year_targets_by_cat = build_target_progress(ts_year_rows, year_totals)
    active_targets = year_targets if period == 'year' else month_targets
    targets_by_cat = year_targets_by_cat if period == 'year' else month_targets_by_cat
    finance_usd = t['Finance'] * usd_rate_for(current_user, s.currency if s else 'R')
    today_verses_count = Record.query.filter_by(user_id=current_user.id, category='Verses', date=date.today()).count()
    streaks = {
        'overall': compute_streak(current_user.id),
        'prayer': compute_streak(current_user.id, 'Prayer'),
        'bible': compute_streak(current_user.id, 'Bible'),
        'verses': compute_streak(current_user.id, 'Verses', min_per_day=2),
    }
    just_logged_in = bool(session.pop('show_login_intro', False))
    month_name = date(year, month, 1).strftime('%B')
    return render_template('home.html',totals=t,finance_usd=finance_usd,today_verses_count=today_verses_count,streaks=streaks,just_logged_in=just_logged_in,period=period,year=year,month=month,month_name=month_name,categories=CATEGORIES,month_targets=month_targets,year_targets=year_targets,active_targets=active_targets,targets_by_cat=targets_by_cat)

@app.route('/login',methods=['GET','POST'])
def login():
    email = ''
    if request.method=='POST':
        email = request.form.get('email','').strip()
        password = request.form.get('password','')
        email_lower = email.lower()
        local_user = User.query.filter_by(email=email_lower).first()

        # Keep demo user working locally even when Firebase is enabled
        if local_user and local_user.demo:
            if local_user.check_password(password):
                session.permanent = True
                session['auth_email'] = local_user.email
                session['auth_name'] = local_user.name
                login_user(local_user, remember=True)
                session['show_login_intro'] = True
                return redirect(url_for('home'))
            flash('Email or password is incorrect.','error')
            return render_template('auth.html',mode='login',email=email)

        if firebase_enabled():
            try:
                fb = firebase_sign_in(email_lower, password)
            except FirebaseError as exc:
                flash(exc.message, 'error')
                return render_template('auth.html', mode='login', email=email)

            u = local_user
            if not u:
                u = User(
                    name=fb.get('display_name') or email_lower.split('@')[0].title(),
                    email=email_lower,
                    firebase_uid=fb['uid'],
                    email_verified=fb['email_verified'],
                )
                u.set_password(password)
                db.session.add(u)
            else:
                u.firebase_uid = fb['uid']
                u.email_verified = fb['email_verified']
                u.set_password(password)
            db.session.commit()

            _store_fb_tokens(fb, email=u.email, name=u.name)
            if not fb['email_verified']:
                session['pending_verify_uid'] = u.id
                session['pending_verify_email'] = u.email
                flash('Please verify your email address before signing in.', 'error')
                return redirect(url_for('verify_email'))

            session.permanent = True
            login_user(u, remember=True)
            session['show_login_intro'] = True
            if not sync_pull(u):
                sync_push(u)
            return redirect(url_for('home'))

        if local_user and local_user.check_password(password):
            session.permanent = True
            session['auth_email'] = local_user.email
            session['auth_name'] = local_user.name
            login_user(local_user, remember=True)
            session['show_login_intro'] = True
            return redirect(url_for('home'))
        flash('Email or password is incorrect.','error')
    return render_template('auth.html',mode='login',email=email)

@app.route('/register',methods=['GET','POST'])
def register():
    name = ''
    email = ''
    if request.method=='POST':
        name = request.form.get('name','').strip()
        email = request.form.get('email','').strip()
        password = request.form.get('password','')
        email_lower = email.lower()

        if firebase_enabled():
            try:
                fb = firebase_sign_up(email_lower, password, display_name=name)
            except FirebaseError as exc:
                flash(exc.message, 'error')
                return render_template('auth.html', mode='register', name=name, email=email)

            u = User.query.filter_by(email=email_lower).first()
            if not u:
                u = User(name=name or email_lower.split('@')[0], email=email_lower, firebase_uid=fb['uid'], email_verified=False)
                u.set_password(password)
                db.session.add(u)
            else:
                u.name = name or u.name
                u.firebase_uid = fb['uid']
                u.email_verified = False
                u.set_password(password)
            db.session.commit()
            _store_fb_tokens(fb, email=u.email, name=u.name)
            session['pending_verify_uid'] = u.id
            session['pending_verify_email'] = u.email
            flash('Account created! We sent a verification link to your email address.', 'success')
            return redirect(url_for('verify_email'))

        if User.query.filter_by(email=email_lower).first(): flash('That email is already registered.','error')
        else:
            u=User(name=name,email=email_lower); u.set_password(password); db.session.add(u); db.session.commit(); session.permanent = True; session['auth_email'] = u.email; session['auth_name'] = u.name; login_user(u, remember=True); session['show_login_intro'] = True; return redirect(url_for('home'))
    return render_template('auth.html',mode='register',name=name,email=email)

@app.route('/verify-email', methods=['GET', 'POST'])
def verify_email():
    pending_uid = session.get('pending_verify_uid')
    pending_email = session.get('pending_verify_email', '')
    if not firebase_enabled() or not pending_uid:
        return redirect(url_for('login'))

    if request.method == 'POST':
        action = request.form.get('action', 'check')
        id_token = _get_valid_fb_token()
        if not id_token:
            flash('Your session expired. Please sign in again.', 'error')
            return redirect(url_for('login'))
        try:
            if action == 'resend':
                firebase_send_verification(id_token)
                flash('Verification email resent! Please check your inbox and spam folder.', 'success')
            else:
                info = firebase_lookup_user(id_token)
                if info.get('emailVerified'):
                    u = db.session.get(User, pending_uid)
                    if u:
                        u.email_verified = True
                        db.session.commit()
                        session.pop('pending_verify_uid', None)
                        session.pop('pending_verify_email', None)
                        session.permanent = True
                        login_user(u, remember=True)
                        session['show_login_intro'] = True
                        if not sync_pull(u):
                            sync_push(u)
                        flash('Email verified! Welcome to FaithTrack.', 'success')
                        return redirect(url_for('home'))
                flash('Your email is not verified yet. Please click the link in your inbox, then try again.', 'error')
        except FirebaseError as exc:
            flash(exc.message, 'error')
    return render_template('verify_email.html', email=pending_email)

@app.route('/manifest.json')
def pwa_manifest():
    return send_from_directory(app.static_folder, 'manifest.json', mimetype='application/manifest+json')

@app.route('/sw.js')
def pwa_service_worker():
    resp = send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    email = ''
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        if not email:
            flash('Please enter your email address.', 'error')
        elif not firebase_enabled():
            flash('Password reset emails require Firebase to be configured in .env.', 'error')
        else:
            try:
                firebase_send_password_reset(email.lower())
                flash('If this email is registered in Firebase, a reset link from noreply@faithtrack-35c2c.firebaseapp.com has been sent. Please check your Spam/Junk folder too.', 'success')
                return redirect(url_for('login'))
            except FirebaseError as exc:
                flash(exc.message, 'error')
    return render_template('forgot_password.html', email=email)

@app.route('/settings/sync-now', methods=['POST'])
@login_required
def sync_now():
    if not firebase_enabled():
        flash('Firebase sync is not configured yet. Add FIREBASE_API_KEY and FIREBASE_PROJECT_ID to .env.', 'error')
        return redirect(url_for('settings', tab='data'))
    if current_user.demo or not current_user.firebase_uid:
        flash('Sign in with a Firebase account to sync across devices.', 'error')
        return redirect(url_for('settings', tab='data'))
    if sync_push(current_user):
        flash('Synced your journal to Firebase Cloud Firestore.', 'success')
    else:
        flash('Could not sync right now. Please check your connection or sign in again.', 'error')
    return redirect(url_for('settings', tab='data'))

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        return update_profile_settings()
    return redirect(url_for('settings', tab='profile'))

@app.route('/avatar/<int:uid>')
@login_required
def user_avatar(uid):
    if uid != current_user.id:
        return Response(status=403)
    av = UserAvatar.query.filter_by(user_id=uid).first_or_404()
    return Response(av.data, mimetype=av.mime_type, headers={'Cache-Control': 'private, max-age=86400'})

@app.route('/settings/avatar', methods=['POST'])
@login_required
def update_avatar():
    if request.form.get('action') == 'remove':
        av = UserAvatar.query.filter_by(user_id=current_user.id).first()
        if av:
            db.session.delete(av)
            db.session.commit()
            sync_push(current_user)
            flash('Profile picture removed. Using your initial instead.', 'success')
        return redirect(url_for('settings', tab='profile'))

    file = request.files.get('avatar')
    if not file or not file.filename:
        flash('Please choose an image file to upload.', 'error')
        return redirect(url_for('settings', tab='profile'))

    raw = file.read(MAX_AVATAR_BYTES + 1)
    if len(raw) > MAX_AVATAR_BYTES:
        flash('Image is too large. Please choose an image under 2 MB.', 'error')
        return redirect(url_for('settings', tab='profile'))

    mime = detect_image_mime(raw)
    if not mime:
        flash('Please upload a valid PNG, JPG, GIF, or WebP image.', 'error')
        return redirect(url_for('settings', tab='profile'))

    av = UserAvatar.query.filter_by(user_id=current_user.id).first()
    if av:
        av.mime_type = mime
        av.data = raw
        av.updated_at = datetime.utcnow()
    else:
        db.session.add(UserAvatar(user_id=current_user.id, mime_type=mime, data=raw, updated_at=datetime.utcnow()))
    db.session.commit()
    sync_push(current_user)
    flash('Your profile picture has been updated.', 'success')
    return redirect(url_for('settings', tab='profile'))

@app.route('/settings')
@login_required
def settings():
    tab = request.args.get('tab', 'profile')
    if tab not in ('profile', 'appearance', 'preferences', 'data'):
        tab = 'profile'
    record_count = Record.query.filter_by(user_id=current_user.id).count()
    target_count = Target.query.filter_by(user_id=current_user.id).count()
    custom_kinds = (CustomKind.query.filter_by(user_id=current_user.id)
                    .order_by(CustomKind.category.asc(), CustomKind.id.asc()).all())
    custom_currencies = (CustomCurrency.query.filter_by(user_id=current_user.id)
                         .order_by(CustomCurrency.id.asc()).all())
    years_rows = (db.session.query(db.extract('year', Record.date))
                  .filter(Record.user_id == current_user.id).distinct().all())
    record_years = sorted({int(y[0]) for y in years_rows if y[0]}, reverse=True)
    return render_template(
        'settings.html',
        active_tab=tab,
        currencies=all_currencies_for(current_user),
        custom_currencies=custom_currencies,
        custom_kinds=custom_kinds,
        categories=CATEGORIES,
        accent_colors=ACCENT_COLORS,
        date_formats=DATE_FORMATS,
        bible_translations=BIBLE_TRANSLATIONS,
        record_years=record_years,
        default_verse_text=DEFAULT_VERSE_TEXT,
        default_verse_ref=DEFAULT_VERSE_REF,
        record_count=record_count,
        target_count=target_count,
    )

@app.route('/settings/profile', methods=['POST'])
@login_required
def update_profile_settings():
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').lower().strip()
    if not name or not email:
        flash('Name and email address are required.', 'error')
    elif User.query.filter(User.email == email, User.id != current_user.id).first():
        flash('That email address is already being used by another account.', 'error')
    else:
        current_user.name = name
        current_user.email = email
        new_password = request.form.get('new_password', '')
        if new_password:
            current_password = request.form.get('current_password', '')
            if not current_user.check_password(current_password):
                db.session.rollback()
                flash('Your current password is incorrect. Profile changes were not saved.', 'error')
                return redirect(url_for('settings', tab='profile'))
            if len(new_password) < 8:
                db.session.rollback()
                flash('Your new password must contain at least 8 characters.', 'error')
                return redirect(url_for('settings', tab='profile'))
            current_user.set_password(new_password)
        db.session.commit()
        flash('Your profile has been updated.', 'success')
    return redirect(url_for('settings', tab='profile'))

@app.route('/settings/appearance', methods=['POST'])
@login_required
def update_appearance():
    s = get_user_settings(current_user)
    valid_accents = {code for code, _, _ in ACCENT_COLORS}
    accent = request.form.get('accent_color', 'violet').strip()
    notes_size = request.form.get('notes_font_size', 'normal').strip()
    privacy_mode = request.form.get('privacy_mode') == 'on'

    s.accent_color = accent if accent in valid_accents else 'violet'
    s.notes_font_size = notes_size if notes_size in ('compact', 'normal', 'large') else 'normal'
    s.privacy_mode = privacy_mode
    db.session.commit()
    sync_push(current_user)
    flash('Display & reading settings saved.', 'success')
    return redirect(url_for('settings', tab='appearance'))

@app.route('/settings/preferences', methods=['POST'])
@login_required
def update_preferences():
    s = get_user_settings(current_user)
    valid_currencies = {item['code'] for item in all_currencies_for(current_user)}
    valid_date_formats = {code for code, _ in DATE_FORMATS}
    currency = request.form.get('currency', 'R').strip()
    default_period = request.form.get('default_period', 'month').strip()
    record_sort = request.form.get('record_sort', 'asc').strip()
    date_format = request.form.get('date_format', 'dmy').strip()
    auto_copy_targets = request.form.get('auto_copy_targets') == 'on'
    show_verse = request.form.get('show_verse') == 'on'
    verse_mode = request.form.get('verse_mode', 'custom').strip()
    bible_translation = request.form.get('bible_translation', 'KJV').strip()
    verse_text = request.form.get('verse_text', '').strip() or DEFAULT_VERSE_TEXT
    verse_ref = request.form.get('verse_ref', '').strip() or DEFAULT_VERSE_REF
    fasting_unit = request.form.get('fasting_unit', 'hours').strip()
    try:
        fasting_day_hours = float(request.form.get('fasting_day_hours', '24'))
    except ValueError:
        fasting_day_hours = 24.0

    s.currency = currency if currency in valid_currencies else 'R'
    s.default_period = default_period if default_period in ('month', 'year') else 'month'
    s.record_sort = record_sort if record_sort in ('asc', 'desc') else 'asc'
    s.date_format = date_format if date_format in valid_date_formats else 'dmy'
    s.auto_copy_targets = auto_copy_targets
    s.show_verse = show_verse
    s.verse_mode = verse_mode if verse_mode in ('custom', 'daily') else 'custom'
    s.bible_translation = 'KJV'
    s.verse_text = verse_text[:300]
    s.verse_ref = verse_ref[:100]
    s.fasting_unit = fasting_unit if fasting_unit in ('hours', 'days') else 'hours'
    s.fasting_day_hours = fasting_day_hours if fasting_day_hours in (12.0, 16.0, 24.0) else 24.0
    db.session.commit()
    sync_push(current_user)
    flash('Your journal preferences have been saved.', 'success')
    return redirect(url_for('settings', tab='preferences'))

@app.route('/settings/fasting-unit', methods=['POST'])
@login_required
def toggle_fasting_unit():
    s = get_user_settings(current_user)
    unit = request.form.get('fasting_unit', 'hours').strip()
    s.fasting_unit = unit if unit in ('hours', 'days') else 'hours'
    db.session.commit()
    sync_push(current_user)
    period = request.form.get('period') if request.form.get('period') in ('month', 'year') else 'month'
    year = request.form.get('year', date.today().year)
    month = request.form.get('month', date.today().month)
    return redirect(url_for('section', category='Fasting', period=period, year=year, month=month))

@app.route('/settings/custom-kind', methods=['POST'])
@login_required
def manage_custom_kind():
    action = request.form.get('action', 'add')
    if action == 'delete':
        kid = request.form.get('kind_id', type=int)
        ck = CustomKind.query.filter_by(id=kid, user_id=current_user.id).first()
        if ck:
            db.session.delete(ck)
            db.session.commit()
            flash('Custom entry type removed.', 'success')
        return redirect(url_for('settings', tab='preferences'))

    category = request.form.get('category', '').strip()
    name = request.form.get('name', '').strip()[:60]
    if category not in CATEGORIES or not name:
        flash('Please choose a category and enter a type name.', 'error')
    elif name in kinds_for(current_user, category):
        flash('That entry type already exists in this category.', 'error')
    else:
        db.session.add(CustomKind(user_id=current_user.id, category=category, name=name))
        db.session.commit()
        flash(f'Added "{name}" to {category}.', 'success')
    return redirect(url_for('settings', tab='preferences'))

@app.route('/settings/custom-currency', methods=['POST'])
@login_required
def manage_custom_currency():
    action = request.form.get('action', 'add')
    if action == 'delete':
        cid = request.form.get('currency_id', type=int)
        cc = CustomCurrency.query.filter_by(id=cid, user_id=current_user.id).first()
        if cc:
            s = get_user_settings(current_user)
            if s and s.currency == cc.code:
                s.currency = 'R'
            db.session.delete(cc)
            db.session.commit()
            flash('Custom currency removed.', 'success')
        return redirect(url_for('settings', tab='preferences'))

    code = request.form.get('code', '').strip()[:10]
    label = request.form.get('label', '').strip()[:60]
    try:
        usd_rate = float(request.form.get('usd_rate', ''))
    except ValueError:
        usd_rate = 0.0

    existing_codes = {item['code'] for item in all_currencies_for(current_user)}
    if not code or not label or usd_rate <= 0:
        flash('Please provide a currency symbol/code, name, and a positive USD exchange rate.', 'error')
    elif code in existing_codes:
        flash('That currency symbol/code is already available.', 'error')
    else:
        db.session.add(CustomCurrency(user_id=current_user.id, code=code, label=label, usd_rate=usd_rate))
        db.session.commit()
        flash(f'Added currency {label} ({code}).', 'success')
    return redirect(url_for('settings', tab='preferences'))

@app.route('/settings/reset-records', methods=['POST'])
@login_required
def reset_records():
    password = request.form.get('confirm_password', '')
    if not current_user.check_password(password):
        flash('Incorrect password. No records were deleted.', 'error')
        return redirect(url_for('settings', tab='data'))

    category = request.form.get('category', 'all').strip()
    year_raw = request.form.get('year', 'all').strip()
    q = Record.query.filter_by(user_id=current_user.id)
    if category != 'all':
        if category not in CATEGORIES:
            flash('Invalid category selected.', 'error')
            return redirect(url_for('settings', tab='data'))
        q = q.filter(Record.category == category)
    if year_raw != 'all':
        try:
            yr = int(year_raw)
        except ValueError:
            flash('Invalid year selected.', 'error')
            return redirect(url_for('settings', tab='data'))
        q = q.filter(db.extract('year', Record.date) == yr)

    count = q.delete(synchronize_session=False)
    db.session.commit()
    sync_push(current_user)
    flash(f'Removed {count} record{"" if count == 1 else "s"}.', 'success')
    return redirect(url_for('settings', tab='data'))

@app.route('/settings/import', methods=['POST'])
@login_required
def import_data():
    file = request.files.get('backup_file')
    if not file or not file.filename:
        flash('Please choose a JSON backup file to import.', 'error')
        return redirect(url_for('settings', tab='data'))
    raw = file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        flash('Backup file is too large (maximum 5 MB).', 'error')
        return redirect(url_for('settings', tab='data'))
    try:
        payload = json.loads(raw.decode('utf-8'))
    except Exception:
        flash('Invalid JSON file. Please upload a valid FaithTrack JSON export.', 'error')
        return redirect(url_for('settings', tab='data'))
    if not isinstance(payload, dict):
        flash('Invalid backup format.', 'error')
        return redirect(url_for('settings', tab='data'))

    existing_records = {
        (r.category, r.kind, r.date, r.title or '', r.person or '', r.description or '', r.amount, r.hours, r.chapters)
        for r in Record.query.filter_by(user_id=current_user.id).all()
    }
    imported_records = 0
    for item in payload.get('records', []):
        if not isinstance(item, dict):
            continue
        cat = item.get('category')
        if cat not in CATEGORIES:
            continue
        try:
            rec_date = date.fromisoformat(str(item.get('date', ''))[:10])
        except ValueError:
            continue
        kind = str(item.get('kind') or (KINDS[cat][0] if KINDS.get(cat) else cat))[:60]
        title = str(item.get('title') or '').strip()[:180]
        person = str(item.get('person') or '').strip()[:180]
        author = 'KJV' if cat == 'Verses' else str(item.get('author') or '').strip()[:180]
        building = str(item.get('building') or '').strip()[:120]
        description = str(item.get('description') or '').strip()
        notes = str(item.get('notes') or '').strip()
        learnings = str(item.get('learnings') or '').strip()
        implemented = bool(item.get('implemented'))
        status = str(item.get('status') or '').strip()[:20]
        total_chapters = int(item['total_chapters']) if item.get('total_chapters') not in (None, '') else None
        amount = float(item['amount']) if item.get('amount') not in (None, '') else None
        hours = float(item['hours']) if item.get('hours') not in (None, '') else None
        chapters = int(item['chapters']) if item.get('chapters') not in (None, '') else None
        sig = (cat, kind, rec_date, title, person, description, amount, hours, chapters)
        if sig in existing_records:
            continue
        existing_records.add(sig)
        db.session.add(Record(
            user_id=current_user.id, category=cat, kind=kind, date=rec_date,
            title=title, person=person, author=author, building=building,
            description=description, notes=notes, learnings=learnings,
            implemented=implemented, status=status, total_chapters=total_chapters,
            amount=amount, hours=hours, chapters=chapters,
        ))
        imported_records += 1

    imported_targets = 0
    for item in payload.get('targets', []):
        if not isinstance(item, dict):
            continue
        cat = item.get('category')
        if cat not in CATEGORIES:
            continue
        try:
            yr = int(item['year'])
            mo = int(item['month'])
            val = float(item['value'])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= mo <= 12 and 2000 <= yr <= date.today().year + 10 and val > 0):
            continue
        metric = str(item.get('metric') or METRICS[cat][0])[:30]
        existing_t = Target.query.filter_by(user_id=current_user.id, category=cat, month=mo, year=yr).first()
        if existing_t:
            existing_t.metric = metric
            existing_t.value = val
        else:
            db.session.add(Target(user_id=current_user.id, category=cat, metric=metric, value=val, month=mo, year=yr))
            imported_targets += 1

    imported_books = 0
    if isinstance(payload.get('bible_books'), list):
        valid_books = set(BIBLE_BOOKS_OT + BIBLE_BOOKS_NT)
        existing_books = {b.book_name for b in BibleBookProgress.query.filter_by(user_id=current_user.id).all()}
        for item in payload['bible_books']:
            bname = item.get('book_name') if isinstance(item, dict) else (item if isinstance(item, str) else None)
            if not bname or bname not in valid_books or bname in existing_books:
                continue
            comp_at = date.today()
            if isinstance(item, dict) and item.get('completed_at'):
                try:
                    comp_at = date.fromisoformat(str(item['completed_at'])[:10])
                except ValueError:
                    comp_at = date.today()
            existing_books.add(bname)
            db.session.add(BibleBookProgress(user_id=current_user.id, book_name=bname, completed_at=comp_at))
            imported_books += 1

    db.session.commit()
    sync_push(current_user)
    books_note = f' and {imported_books} Bible book{"" if imported_books == 1 else "s"}' if imported_books else ''
    flash(
        f'Imported {imported_records} new record{"" if imported_records == 1 else "s"}, '
        f'{imported_targets} new target{"" if imported_targets == 1 else "s"}{books_note}.',
        'success',
    )
    return redirect(url_for('settings', tab='data'))

@app.route('/settings/export')
@login_required
def export_data():
    fmt = request.args.get('format', 'csv').lower()
    s = get_user_settings(current_user)
    desc = s and s.record_sort == 'desc'
    order_clause = (Record.date.desc(), Record.id.desc()) if desc else (Record.date.asc(), Record.id.asc())
    records = (Record.query.filter_by(user_id=current_user.id)
               .order_by(*order_clause).all())
    targets_rows = (Target.query.filter_by(user_id=current_user.id)
                    .order_by(Target.year.desc(), Target.month.desc()).all())
    bible_rows = BibleBookProgress.query.filter_by(user_id=current_user.id).order_by(BibleBookProgress.id.asc()).all()
    stamp = date.today().isoformat()

    if fmt == 'json':
        payload = {
            'exported_at': datetime.utcnow().isoformat() + 'Z',
            'account': {'name': current_user.name, 'email': current_user.email},
            'records': [
                {
                    'date': r.date.isoformat(),
                    'category': r.category,
                    'kind': r.kind,
                    'title': r.title,
                    'person': r.person,
                    'author': r.author,
                    'building': r.building,
                    'description': r.description,
                    'notes': r.notes,
                    'learnings': r.learnings,
                    'implemented': bool(r.implemented),
                    'status': r.status or '',
                    'total_chapters': r.total_chapters,
                    'amount': r.amount,
                    'hours': r.hours,
                    'chapters': r.chapters,
                }
                for r in records
            ],
            'targets': [
                {
                    'year': t.year,
                    'month': t.month,
                    'category': t.category,
                    'metric': t.metric,
                    'value': t.value,
                }
                for t in targets_rows
            ],
            'bible_books': [
                {
                    'book_name': b.book_name,
                    'completed_at': b.completed_at.isoformat() if b.completed_at else None,
                }
                for b in bible_rows
            ],
        }
        return Response(
            json.dumps(payload, indent=2),
            mimetype='application/json',
            headers={'Content-Disposition': f'attachment; filename=faithtrack-export-{stamp}.json'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['Date', 'Category', 'Type', 'Title', 'Person', 'Author', 'Building', 'Description', 'Notes', 'Things Learned / To Implement', 'Amount', 'Hours', 'Chapters'])
    for r in records:
        writer.writerow([
            r.date.isoformat(), r.category, r.kind, r.title or '', r.person or '',
            r.author or '', r.building or '', r.description or '', r.notes or '',
            r.learnings or '',
            r.amount if r.amount is not None else '',
            r.hours if r.hours is not None else '',
            r.chapters if r.chapters is not None else '',
        ])
    return Response(
        buf.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=faithtrack-records-{stamp}.csv'},
    )

@app.route('/settings/delete-account', methods=['POST'])
@login_required
def delete_account():
    if current_user.demo:
        flash('The shared demo account cannot be deleted.', 'error')
        return redirect(url_for('settings', tab='data'))
    password = request.form.get('confirm_password', '')
    if not current_user.check_password(password):
        flash('Incorrect password. Your account was not deleted.', 'error')
        return redirect(url_for('settings', tab='data'))
    user = db.session.get(User, current_user.id)
    logout_user()
    if user:
        db.session.delete(user)
        db.session.commit()
    flash('Your account and all saved records have been deleted.', 'success')
    return redirect(url_for('login'))

@app.route('/logout')
@login_required
def logout():
    for k in ('fb_id_token', 'fb_refresh_token', 'fb_expires_at', 'fb_uid', 'fb_email', 'fb_name', 'auth_email', 'auth_name', 'cloud_rev', 'last_synced_at', 'pending_verify_uid', 'pending_verify_email'):
        session.pop(k, None)
    logout_user()
    return redirect(url_for('login'))

@app.route('/<category>')
@login_required
def section(category):
    if category not in CATEGORIES: return redirect(url_for('home'))
    today = date.today()
    s = get_user_settings(current_user)
    default_period = s.default_period if s and s.default_period in ('month', 'year') else 'month'
    period = request.args.get('period', default_period)
    if period not in ('month', 'year'):
        period = default_period
    try:
        year = int(request.args.get('year', today.year))
    except ValueError:
        year = today.year
    try:
        month = int(request.args.get('month', today.month))
    except ValueError:
        month = today.month
    month = min(12, max(1, month))
    year = min(today.year + 5, max(2000, year))
    rows = records_for(period, year, month)
    rows = [r for r in rows if r.category == category]
    reverse_sort = bool(s and s.record_sort == 'desc')
    usd_rate = usd_rate_for(current_user, s.currency if s else 'R') if category == 'Finance' else 1.0
    finance_total = sum(r.amount or 0 for r in rows) if category == 'Finance' else 0.0
    fasting_total_hours = sum(r.hours or 0 for r in rows) if category == 'Fasting' else 0.0
    today_verses_count = (
        Record.query.filter_by(user_id=current_user.id, category='Verses', date=today).count()
        if category == 'Verses' else 0
    )
    category_streak = compute_streak(current_user.id, category, min_per_day=2 if category == 'Verses' else 1)
    verse_deck = []
    if category == 'Verses':
        all_v = (Record.query.filter_by(user_id=current_user.id, category='Verses')
                 .order_by(Record.date.desc(), Record.id.desc()).all())
        verse_deck = [
            {
                'reference': v.title or v.kind,
                'translation': v.author or 'KJV',
                'text': v.notes or '',
                'date': format_date_value(v.date, s.date_format if s else 'dmy'),
                'kind': v.kind,
            }
            for v in all_v if (v.notes or '').strip()
        ]
    month_cat_rows = rows if period == 'month' else [r for r in records_for('month', year, month) if r.category == category]
    year_cat_rows = rows if period == 'year' else [r for r in records_for('year', year) if r.category == category]
    month_cat_totals = totals(month_cat_rows)
    year_cat_totals = totals(year_cat_rows)
    sec_month_row = Target.query.filter_by(user_id=current_user.id, category=category, month=month, year=year).first()
    sec_year_row = Target.query.filter_by(user_id=current_user.id, category=category, month=0, year=year).first()
    section_month_target = build_target_progress([sec_month_row], month_cat_totals)[1].get(category) if sec_month_row else None
    section_year_target = build_target_progress([sec_year_row], year_cat_totals)[1].get(category) if sec_year_row else None
    section_target = section_year_target if period == 'year' else section_month_target
    completed_bible_books = set()
    if category == 'Bible':
        completed_bible_books = {
            b.book_name for b in BibleBookProgress.query.filter_by(user_id=current_user.id).all()
        }
    return render_template(
        'section.html',
        category=category,
        rows=sorted(rows, key=lambda r: (r.date, r.id), reverse=reverse_sort),
        kinds=kinds_for(current_user, category),
        period=period,
        year=year,
        month=month,
        today=today,
        usd_rate=usd_rate,
        finance_total=finance_total,
        finance_total_usd=finance_total * usd_rate,
        fasting_total_hours=fasting_total_hours,
        today_verses_count=today_verses_count,
        daily_verse_goal=2,
        category_streak=category_streak,
        verse_deck=verse_deck,
        section_verse=render_section_verse(category),
        section_target=section_target,
        section_month_target=section_month_target,
        section_year_target=section_year_target,
        bible_books_ot=BIBLE_BOOKS_OT,
        bible_books_nt=BIBLE_BOOKS_NT,
        completed_bible_books=completed_bible_books,
    )

@app.route('/add/<category>',methods=['POST'])
@login_required
def add(category):
    if category not in CATEGORIES: return redirect(url_for('home'))
    f=request.form
    rec_status = f.get('status', '').strip()[:20]
    rec_status_date = date.today() if rec_status in ('answered', 'finished') else None
    r=Record(user_id=current_user.id,category=category,kind=f.get('kind','') or (KINDS[category][0] if KINDS.get(category) else category),title=f.get('title','').strip(),person=f.get('person','').strip(),author=f.get('author','').strip(),description=f.get('description','').strip(),notes=f.get('notes','').strip(),learnings=f.get('learnings','').strip(),status=rec_status,status_date=rec_status_date,building=f.get('building','').strip(),date=date.fromisoformat(f.get('date') or date.today().isoformat()))
    if category == 'Verses':
        r.author = 'KJV'
    if category == 'Fasting':
        raw_dur = f.get('duration')
        unit = f.get('unit', 'hours')
        if raw_dur:
            val = float(raw_dur)
            s = get_user_settings(current_user)
            day_hrs = (s.fasting_day_hours if s and s.fasting_day_hours else 24.0)
            r.hours = val * day_hrs if unit == 'days' else val
    else:
        for field in ('amount','hours','chapters','total_chapters'):
            raw=f.get(field)
            if raw: setattr(r,field,float(raw) if field not in ('chapters','total_chapters') else int(raw))
    db.session.add(r); db.session.commit(); sync_push(current_user); flash('Record saved.','success')
    return_to = (f.get('return_to') or '').strip()
    if return_to.startswith('/') and not return_to.startswith('//'):
        return redirect(return_to)
    period = f.get('period') if f.get('period') in ('month', 'year') else 'month'
    return redirect(url_for('section',category=category,period=period,year=r.date.year,month=r.date.month))

@app.route('/edit/<int:rid>', methods=['POST'])
@login_required
def edit_record(rid):
    f = request.form
    sid = (f.get('sync_id') or '').strip()
    r = Record.query.filter_by(sync_id=sid, user_id=current_user.id).first() if sid else None
    if not r:
        r = Record.query.filter_by(id=rid, user_id=current_user.id).first_or_404()
    if not r.sync_id:
        r.sync_id = uuid.uuid4().hex
    r.kind = f.get('kind', r.kind).strip()[:60] or r.kind
    if f.get('date'):
        try:
            r.date = date.fromisoformat(f.get('date'))
        except ValueError:
            pass
    for attr in ('title', 'person', 'author', 'description', 'notes', 'learnings', 'building'):
        if attr in f:
            setattr(r, attr, f.get(attr, '').strip())
    if 'status' in f:
        new_status = f.get('status', '').strip()[:20]
        if new_status != (r.status or ''):
            r.status = new_status
            r.status_date = date.today() if new_status in ('answered', 'finished') else None
    if r.category == 'Verses':
        r.author = 'KJV'
    if r.category == 'Fasting':
        raw_dur = f.get('duration')
        unit = f.get('unit', 'hours')
        if raw_dur:
            val = float(raw_dur)
            s = get_user_settings(current_user)
            day_hrs = (s.fasting_day_hours if s and s.fasting_day_hours else 24.0)
            r.hours = val * day_hrs if unit == 'days' else val
    else:
        for field in ('amount', 'hours', 'chapters', 'total_chapters'):
            if field in f:
                raw = f.get(field, '').strip()
                if raw:
                    setattr(r, field, float(raw) if field not in ('chapters', 'total_chapters') else int(raw))
                else:
                    setattr(r, field, None)
    db.session.commit()
    sync_push(current_user)
    flash('Record updated.', 'success')
    period = f.get('period') if f.get('period') in ('month', 'year') else 'month'
    return redirect(url_for('section', category=r.category, period=period, year=r.date.year, month=r.date.month))

@app.route('/delete/<int:rid>',methods=['POST'])
@login_required
def delete(rid):
    sid = (request.form.get('sync_id') or '').strip()
    r = Record.query.filter_by(sync_id=sid, user_id=current_user.id).first() if sid else None
    if not r:
        r = Record.query.filter_by(id=rid, user_id=current_user.id).first_or_404()
    c=r.category; rec_year=r.date.year; rec_month=r.date.month; db.session.delete(r); db.session.commit(); sync_push(current_user)
    period = request.form.get('period') if request.form.get('period') in ('month', 'year') else 'month'
    year = request.form.get('year', rec_year)
    month = request.form.get('month', rec_month)
    return redirect(url_for('section',category=c,period=period,year=year,month=month))

@app.route('/targets', methods=['GET', 'POST'])
@login_required
def targets():
    today = date.today()
    if request.method == 'POST':
        action = request.form.get('action', 'save')
        scope = request.form.get('scope', 'month')
        if scope not in ('month', 'year'):
            scope = 'month'
        month = int(request.form.get('month', today.month))
        year = int(request.form.get('year', today.year))
        target_month = 0 if scope == 'year' else min(12, max(1, month))

        if action == 'delete':
            tid = request.form.get('target_id', type=int)
            t_row = Target.query.filter_by(id=tid, user_id=current_user.id).first()
            if t_row:
                del_cat = t_row.category
                del_yr = t_row.year
                was_monthly = t_row.month > 0
                db.session.delete(t_row)
                db.session.flush()
                if was_monthly:
                    sync_yearly_target_from_monthly(current_user.id, del_cat, del_yr)
                db.session.commit()
                sync_push(current_user)
                flash('Yearly target removed.' if scope == 'year' else 'Monthly target removed and yearly target updated.', 'success')
            return redirect(url_for('targets', scope=scope, month=month, year=year))

        category = request.form['category']
        metric = METRICS.get(category, (request.form.get('metric', 'count'), ''))[0]
        value = float(request.form['value'])

        # One target per category per month/year (month=0 for yearly targets).
        matches = (Target.query.filter_by(user_id=current_user.id,
                    category=category, month=target_month, year=year)
                    .order_by(Target.id.asc()).all())
        if matches:
            target = matches[0]
            target.metric = metric
            target.value = value
            for duplicate in matches[1:]:
                db.session.delete(duplicate)
        else:
            db.session.add(Target(user_id=current_user.id, category=category,
                                  metric=metric, value=value, month=target_month, year=year))
        db.session.flush()
        rolled_up = None
        if scope == 'month':
            rolled_up = sync_yearly_target_from_monthly(current_user.id, category, year)
        db.session.commit()
        sync_push(current_user)
        if scope == 'year':
            flash('Yearly target saved.', 'success')
        elif rolled_up is not None:
            flash(f'Monthly target saved — {year} yearly target updated to {rolled_up:g}.', 'success')
        else:
            flash('Monthly target saved.', 'success')
        return redirect(url_for('targets', scope=scope, month=month, year=year))

    scope = request.args.get('scope', 'month')
    if scope not in ('month', 'year'):
        scope = 'month'
    month = int(request.args.get('month', today.month))
    year = int(request.args.get('year', today.year))
    month = min(12, max(1, month))
    year = min(today.year + 5, max(2000, year))
    selected_category = request.args.get('category', '').strip()
    if selected_category not in CATEGORIES:
        selected_category = CATEGORIES[0]

    sync_all_yearly_targets_for_year(current_user.id, year)
    monthly_ts = (Target.query.filter_by(user_id=current_user.id, month=month, year=year)
                  .order_by(Target.category.asc()).all())
    yearly_ts = (Target.query.filter_by(user_id=current_user.id, month=0, year=year)
                 .order_by(Target.category.asc()).all())

    s = get_user_settings(current_user)
    if scope == 'month' and not monthly_ts and s and s.auto_copy_targets:
        prior = (Target.query.filter(
                    Target.user_id == current_user.id,
                    Target.month > 0,
                    db.or_(Target.year < year, db.and_(Target.year == year, Target.month < month))
                 )
                 .order_by(Target.year.desc(), Target.month.desc()).first())
        if prior:
            prior_rows = (Target.query.filter_by(
                            user_id=current_user.id, year=prior.year, month=prior.month)
                          .order_by(Target.category.asc()).all())
            for pt in prior_rows:
                db.session.add(Target(
                    user_id=current_user.id, category=pt.category, metric=METRICS.get(pt.category, (pt.metric, ''))[0],
                    value=pt.value, month=month, year=year
                ))
            db.session.flush()
            for pt in prior_rows:
                sync_yearly_target_from_monthly(current_user.id, pt.category, year)
            db.session.commit()
            monthly_ts = (Target.query.filter_by(user_id=current_user.id, month=month, year=year)
                          .order_by(Target.category.asc()).all())
            yearly_ts = (Target.query.filter_by(user_id=current_user.id, month=0, year=year)
                         .order_by(Target.category.asc()).all())
            prior_label = date(prior.year, prior.month, 1).strftime('%B %Y')
            flash(f'Auto-copied monthly targets from {prior_label} and updated {year} yearly targets.', 'success')

    ts = yearly_ts if scope == 'year' else monthly_ts
    actual = totals(records_for('year' if scope == 'year' else 'month', year=year, month=month))
    target_history = compute_target_history(current_user.id, year, month)
    return render_template('targets.html', targets=ts, actual=actual,
                           categories=CATEGORIES, today=today,
                           scope=scope,
                           monthly_count=len(monthly_ts),
                           yearly_count=len(yearly_ts),
                           selected_month=month, selected_year=year,
                           selected_category=selected_category,
                           target_history=target_history)

@app.route('/verses/memorise-daily', methods=['POST'])
@login_required
def memorise_daily_verse():
    s = get_user_settings(current_user)
    v_text, v_ref = active_verse_for(s)
    clean_ref = v_ref.split('·')[0].strip().title() if '·' in v_ref else v_ref.strip()
    today = date.today()
    existing = Record.query.filter_by(
        user_id=current_user.id, category='Verses', title=clean_ref, date=today
    ).first()
    if existing:
        flash(f'"{clean_ref}" is already in your memorised verses for today.', 'success')
    else:
        db.session.add(Record(
            user_id=current_user.id,
            category='Verses',
            kind='Memorised',
            title=clean_ref[:180],
            author='KJV',
            notes=v_text,
            date=today,
        ))
        db.session.commit()
        sync_push(current_user)
        flash(f'Saved "{clean_ref}" to your Memorised verses!', 'success')
    return redirect(url_for('home'))

@app.route('/record/<int:rid>/toggle-implemented', methods=['POST'])
@login_required
def toggle_implemented(rid):
    r = Record.query.filter_by(id=rid, user_id=current_user.id).first_or_404()
    r.implemented = not bool(r.implemented)
    r.implemented_at = date.today() if r.implemented else None
    db.session.commit()
    sync_push(current_user)
    if request.headers.get('X-Requested-With') == 'fetch' or request.is_json:
        return jsonify({'ok': True, 'implemented': r.implemented})
    flash('Marked as implemented!' if r.implemented else 'Moved back to in progress.', 'success')
    nxt = (request.form.get('return_to') or '').strip()
    if nxt.startswith('/') and not nxt.startswith('//'):
        return redirect(nxt)
    return redirect(url_for('section', category=r.category, period='month', year=r.date.year, month=r.date.month))

@app.route('/record/<int:rid>/status', methods=['POST'])
@login_required
def update_record_status(rid):
    r = Record.query.filter_by(id=rid, user_id=current_user.id).first_or_404()
    new_status = (request.form.get('status') or '').strip()[:20]
    r.status = new_status
    r.status_date = date.today() if new_status in ('answered', 'finished') else None
    if request.form.get('log_gratitude') == '1' and r.category == 'Prayer' and new_status == 'answered':
        g_title = (r.description or r.title or 'Answered prayer')[:180]
        g_notes = r.notes or f'Answered prayer originally logged on {r.date.isoformat()}.'
        db.session.add(Record(
            user_id=current_user.id,
            category='Gratitude',
            kind='Answered prayer',
            date=date.today(),
            title=g_title,
            notes=g_notes,
        ))
        flash('Prayer marked as answered and logged to Gratitude!', 'success')
    else:
        flash('Status updated.', 'success')
    db.session.commit()
    sync_push(current_user)
    nxt = (request.form.get('return_to') or '').strip()
    if nxt.startswith('/') and not nxt.startswith('//'):
        return redirect(nxt)
    return redirect(url_for('section', category=r.category, period='month', year=r.date.year, month=r.date.month))

@app.route('/bible/toggle-book', methods=['POST'])
@login_required
def toggle_bible_book():
    payload = request.get_json(silent=True) or request.form
    book = (payload.get('book') or '').strip()
    valid_books = set(BIBLE_BOOKS_OT + BIBLE_BOOKS_NT)
    if book not in valid_books:
        return jsonify({'ok': False, 'error': 'Invalid book name'}), 400
    existing = BibleBookProgress.query.filter_by(user_id=current_user.id, book_name=book).first()
    if existing:
        db.session.delete(existing)
        completed = False
    else:
        db.session.add(BibleBookProgress(user_id=current_user.id, book_name=book, completed_at=date.today()))
        completed = True
    db.session.commit()
    sync_push(current_user)
    done_set = {b.book_name for b in BibleBookProgress.query.filter_by(user_id=current_user.id).all()}
    return jsonify({
        'ok': True,
        'book': book,
        'completed': completed,
        'total_completed': len(done_set),
        'ot_completed': sum(1 for b in BIBLE_BOOKS_OT if b in done_set),
        'nt_completed': sum(1 for b in BIBLE_BOOKS_NT if b in done_set),
    })

@app.route('/actions')
@login_required
def actions():
    status_filter = request.args.get('status', 'pending')
    if status_filter not in ('pending', 'implemented', 'all'):
        status_filter = 'pending'
    cat_filter = request.args.get('category', '').strip()
    q = Record.query.filter(
        Record.user_id == current_user.id,
        Record.learnings != None,
        Record.learnings != '',
    )
    all_with_learnings = q.order_by(Record.date.desc(), Record.id.desc()).all()
    pending_count = sum(1 for r in all_with_learnings if not r.implemented)
    done_count = sum(1 for r in all_with_learnings if r.implemented)
    filtered = all_with_learnings
    if status_filter == 'pending':
        filtered = [r for r in filtered if not r.implemented]
    elif status_filter == 'implemented':
        filtered = [r for r in filtered if r.implemented]
    if cat_filter in CATEGORIES:
        filtered = [r for r in filtered if r.category == cat_filter]
    return render_template(
        'actions.html',
        items=filtered,
        status_filter=status_filter,
        cat_filter=cat_filter,
        pending_count=pending_count,
        done_count=done_count,
        total_count=len(all_with_learnings),
        categories=['Trips', 'Messages', 'Books'],
    )

@app.route('/search')
@login_required
def global_search():
    query = (request.args.get('q') or '').strip()
    cat = (request.args.get('category') or '').strip()
    results = []
    if query or (cat in CATEGORIES):
        q = Record.query.filter_by(user_id=current_user.id)
        if cat in CATEGORIES:
            q = q.filter(Record.category == cat)
        rows = q.order_by(Record.date.desc(), Record.id.desc()).all()
        if query:
            ql = query.lower()
            results = [
                r for r in rows
                if ql in ' '.join([
                    r.title or '', r.person or '', r.author or '', r.building or '',
                    r.description or '', r.notes or '', r.learnings or '', r.kind or '',
                    r.category or '',
                ]).lower()
            ]
        else:
            results = rows[:60]
    return render_template('search.html', query=query, selected_category=cat, results=results, categories=CATEGORIES)

@app.route('/review')
@login_required
def review():
    today = date.today()
    period = request.args.get('period', 'month')
    if period not in ('month', 'year'):
        period = 'month'
    try:
        year = int(request.args.get('year', today.year))
    except ValueError:
        year = today.year
    try:
        month = int(request.args.get('month', today.month))
    except ValueError:
        month = today.month
    month = min(12, max(1, month))
    year = min(today.year + 5, max(2000, year))

    rows = records_for(period, year, month)
    t = totals(rows)
    s = get_user_settings(current_user)
    finance_usd = t['Finance'] * usd_rate_for(current_user, s.currency if s else 'R')
    answered_prayers = [r for r in rows if r.category == 'Prayer' and r.status == 'answered']
    finished_books = [r for r in rows if r.category == 'Books' and r.status == 'finished']
    trips_rows = [r for r in rows if r.category == 'Trips']
    learnings_rows = [r for r in rows if (r.learnings or '').strip()]
    implemented_count = sum(1 for r in learnings_rows if r.implemented)
    bible_books_done = BibleBookProgress.query.filter_by(user_id=current_user.id).count()

    if period == 'month':
        ts_rows = Target.query.filter_by(user_id=current_user.id, month=month, year=year).order_by(Target.category.asc()).all()
        target_items, _ = build_target_progress(ts_rows, t)
        targets_met = sum(1 for x in target_items if x['met'])
        targets_total = len(target_items)
    else:
        yr_ts = Target.query.filter_by(user_id=current_user.id, month=0, year=year).order_by(Target.category.asc()).all()
        target_items, _ = build_target_progress(yr_ts, t)
        targets_met = sum(1 for x in target_items if x['met'])
        targets_total = len(target_items)
        if not target_items:
            for m in range(1, 13):
                m_ts = Target.query.filter_by(user_id=current_user.id, month=m, year=year).all()
                if m_ts:
                    m_act = totals([r for r in rows if r.date.month == m])
                    m_items, _ = build_target_progress(m_ts, m_act)
                    targets_total += len(m_items)
                    targets_met += sum(1 for x in m_items if x['met'])

    target_history = compute_target_history(current_user.id, year, month)
    streaks = {
        'overall': compute_streak(current_user.id),
        'prayer': compute_streak(current_user.id, 'Prayer'),
        'bible': compute_streak(current_user.id, 'Bible'),
        'verses': compute_streak(current_user.id, 'Verses', min_per_day=2),
    }
    period_label = f"{date(year, month, 1).strftime('%B')} {year}" if period == 'month' else str(year)
    return render_template(
        'review.html',
        period=period,
        year=year,
        month=month,
        today=today,
        period_label=period_label,
        total_records=len(rows),
        totals=t,
        finance_usd=finance_usd,
        answered_prayers=answered_prayers,
        finished_books=finished_books,
        trips_rows=trips_rows,
        learnings_rows=learnings_rows,
        implemented_count=implemented_count,
        bible_books_done=bible_books_done,
        target_items=target_items,
        targets_met=targets_met,
        targets_total=targets_total,
        target_history=target_history,
        streaks=streaks,
    )

@app.route('/insights')
@login_required
def insights():
    year=int(request.args.get('year',date.today().year)); rows=records_for('year',year); monthly=[]
    for m in range(1,13):
        rs=[r for r in rows if r.date.month==m]; monthly.append({'month':date(year,m,1).strftime('%b'),'totals':totals(rs)})
    return render_template('insights.html',monthly=monthly,year=year,categories=CATEGORIES)

@app.route('/averages')
@login_required
def averages():
    year=int(request.args.get('year',date.today().year)); rows=records_for('year',year); t=totals(rows)
    s = get_user_settings(current_user)
    finance_avg_usd = (t['Finance'] / 12.0) * usd_rate_for(current_user, s.currency if s else 'R')
    return render_template('averages.html',totals=t,year=year,finance_avg_usd=finance_avg_usd)

@app.route('/api/summary')
@login_required
def api_summary():
    return jsonify(totals(records_for(request.args.get('period','month'))))

@app.cli.command('init-db')
def init_db():
    ensure_schema(); print('Database tables created.')

def seed_demo():
    ensure_schema(); u=User.query.filter_by(email='demo@faithtrack.app').first()
    if u: return
    u=User(name='Demo User',email='demo@faithtrack.app',demo=True); u.set_password('FaithTrack2026!'); db.session.add(u); db.session.flush()
    samples=[
      ('Finance','Tithes',date(2026,12,2),{'amount':350}),('Finance','Offerings',date(2026,12,7),{'amount':120}),('Finance','Bussing',date(2026,12,9),{'amount':80}),('Finance','Honour',date(2026,12,11),{'amount':250,'person':'Pastor Daniel'}),
      ('Prayer','Prayer session',date(2026,12,1),{'hours':1.5,'description':'Quiet time'}),('Prayer','Prayer session',date(2026,12,4),{'hours':2,'description':'Church prayers'}),('Prayer','Prayer session',date(2026,12,10),{'hours':1,'description':'Personal prayer'}),
      ('Bible','Bible reading',date(2026,12,1),{'chapters':4,'description':'John 1–4'}),('Bible','Bible reading',date(2026,12,5),{'chapters':3,'description':'John 5–7'}),('Bible','Bible reading',date(2026,12,12),{'chapters':5,'description':'Romans 1–5'}),
      ('Ministry','Leader',date(2026,12,1),{'person':'Thabo Mokoena','building':'Sturrock Park'}),('Ministry','Leader',date(2026,12,1),{'person':'Lerato Ndlovu','building':'Jubilee Hall'}),('Ministry','Soul won',date(2026,12,6),{'person':'Kabelo'}),('Ministry','Soul won',date(2026,12,8),{'person':'Amogelang'}),('Ministry','Fellowship',date(2026,12,9),{'title':'Newtown Home Cell'}),
      ('Messages','Message listened',date(2026,12,3),{'title':'The Power of Prayer','author':'Pastor Chris','notes':'Prayer is fellowship with God.'}),('Messages','Message listened',date(2026,12,8),{'title':'Walking in the Spirit','author':'Pastor Daniel','notes':'Be led by the Word.'}),
      ('Books','Book reading',date(2026,12,2),{'title':'The Power of a Praying Life','author':'Paul Miller','chapters':3,'notes':'Chapter 1–3'}),('Books','Book reading',date(2026,12,11),{'title':'Knowing God','author':'J. I. Packer','chapters':2,'notes':'Chapters 1–2'})]
    for c,k,d,kw in samples: db.session.add(Record(user_id=u.id,category=c,kind=k,date=d,**kw))
    for c,m,v in [('Finance','amount',1500),('Prayer','hours',30),('Bible','chapters',60),('Ministry','count',5),('Messages','count',12),('Books','count',4)]: db.session.add(Target(user_id=u.id,category=c,metric=m,value=v,month=12,year=2026))
    db.session.commit()

with app.app_context(): seed_demo()

if __name__=='__main__': app.run(host='0.0.0.0',port=int(os.environ.get('PORT',5001)),debug=False,use_reloader=True)
