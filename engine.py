# -*- coding: utf-8 -*-
"""
engine.py — موتور کامل بازی «امپراتوری سایه‌ها»
دیتابیس + قوانین بازی + تست داخلی.   اجرای تست‌ها:  python engine.py

بازی رقابتی و بازیکن‌محور است: حمله بین بازیکنان، جام‌ها، فصل هفتگی،
انتقام، جاسوسی، آرایش دفاعی مخفی و بازار آزاد. نبرد با ربات فقط یک
تمرین کوچک برای مبتدی‌هاست (PVE_DAILY_LIMIT = 0 آن را کاملاً غیرفعال می‌کند).
"""
import os
import random
import sqlite3
import tempfile
import threading
import time
import unittest
from collections import namedtuple
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

# ════════════════════════ تنظیمات تعادل بازی ════════════════════════
START = {"gold": 500, "diamonds": 10, "iron": 30, "wood": 30, "food": 60, "troops": 20}
START_TROPHIES = 1000
MAX_LEVEL = 100
MAX_BUILD = 10

ICON = {"gold": "🪙", "diamonds": "💎", "iron": "⛏️", "wood": "🪵", "food": "🌾"}
NAME_FA = {"gold": "طلا", "diamonds": "الماس", "iron": "آهن", "wood": "چوب", "food": "غذا"}
ITEMS = {"iron": ("آهن", 12), "wood": ("چوب", 10), "food": ("غذا", 8)}  # نام، قیمت مرجع

# ساختمان‌ها: نام، هزینه پایه (طلا، چوب، آهن)
BUILDINGS = {
    "farm": ("🌾 مزرعه", 60, 30, 10),
    "mine": ("⛏️ معدن", 60, 30, 5),
    "lumber": ("🪵 چوب‌بری", 60, 10, 20),
    "barracks": ("🏰 پادگان", 100, 40, 40),
    "wall": ("🧱 دیوار", 100, 60, 30),
}
PROD = {"farm": ("food", 20), "mine": ("iron", 8), "lumber": ("wood", 8)}  # در ساعت، به ازای هر سطح
BASE_GOLD_H, GOLD_PER_LEVEL = 30, 3      # مالیات: طلا در ساعت
STORAGE_HOURS = 8                        # انبار تولید
MIN_COLLECT_SECS = 600
TROOP_BASE_CAP, TROOP_CAP_PER_LVL = 50, 25
TRAIN_COST = {"gold": 10, "food": 2, "iron": 1}
WALL_BONUS = 0.04                        # دفاع به ازای هر سطح دیوار

# جنگ
TACTICS = {"assault": "⚔️ یورش", "flank": "🌀 دور زدن", "raid": "🏇 غارت سریع"}
STANCES = {"wall": "🧱 دیوار سپر", "counter": "🐎 ضدحمله", "ambush": "🌲 کمین"}
MATCHUP = {  # ضریب قدرت حمله‌کننده بر اساس (تاکتیک، آرایش مدافع)
    ("assault", "counter"): 1.25, ("assault", "wall"): 0.80,
    ("flank", "wall"): 1.25, ("flank", "ambush"): 0.80,
    ("raid", "ambush"): 1.25, ("raid", "counter"): 0.80,
}
MIN_ATTACK_TROOPS = 5
ENERGY_MAX, ENERGY_REGEN = 5, 1200       # ۵ حمله، هر ۲۰ دقیقه ۱ شارژ
ATTACK_COOLDOWN = 7200                   # حمله دوباره به یک نفر
NEWBIE_SHIELD = 12 * 3600
POST_RAID_SHIELD = 45 * 60
STANCE_COOLDOWN = 3600
INACTIVE_DAYS = 14
REVENGE_WINDOW = 24 * 3600
REVENGE_BONUS = 1.10
WEAK_RATIO = 0.30                        # حریف خیلی ضعیف: بدون جام و غنیمت نصف
SCOUT_COST, SCOUT_TTL = 40, 600
LOOT_RATE = {"gold": 0.30, "iron": 0.25, "wood": 0.25, "food": 0.25}
SEASON_MIN_ATTACKS = 5                  # برای جایزه فصل، حداقل حمله در هفته (ضد بازیکن منفعل)
CARRY = {"gold": 15, "iron": 5, "wood": 5, "food": 5}  # ظرفیت حمل هر سرباز

# بازار
MARKET_MIN_LEVEL, MARKET_MAX_LISTINGS = 3, 5
MARKET_TTL, MARKET_TAX = 72 * 3600, 0.05
PRICE_MIN_F, PRICE_MAX_F = 0.5, 4.0

# فروشگاه الماس: کلید → (ثانیه، قیمت الماس)
SHIELDS = {"8": (8 * 3600, 6), "24": (24 * 3600, 15)}
MAX_SHIELD = 48 * 3600
SEASON_REWARDS = [50, 30, 20, 10, 10, 10, 10, 10, 10, 10]

# تمرین مبتدی (تنها نبرد با ربات)
PVE_DAILY_LIMIT, PVE_MAX_LEVEL = 3, 5

# زمان: روز و فصل بر اساس وقت تهران (UTC+3:30)؛ هفته از شنبه شروع می‌شود
TZ_OFFSET = 12600
MAX_HITS_PER_TARGET_DAY = 3             # حداکثر حمله به یک نفر در ۲۴ ساعت (ضد فارم اکانت دوم)

# قبیله
CLAN_COST, CLAN_MIN_LEVEL, CLAN_MAX = 500, 3, 20
CLAN_SEASON_REWARDS = [15, 10, 5]       # الماس برای هر عضو ۳ قبیله برتر

# ماموریت‌های آموزشی (یک‌بار): کلید → (شرح، طلا، الماس)
QUESTS = {
    "collect": ("📦 اولین برداشت تولید را انجام بده", 100, 0),
    "upgrade": ("🏗 یک ساختمان را ارتقا بده", 100, 1),
    "train": ("🪖 سرباز آموزش بده", 100, 0),
    "stance": ("🛡 آرایش دفاعی را عوض کن", 80, 1),
    "scout": ("🔍 یک حریف را جاسوسی کن", 80, 0),
    "attack": ("⚔️ به یک بازیکن حمله کن", 150, 2),
    "daily": ("🎁 پاداش روزانه را بگیر", 100, 0),
}

Result = namedtuple("Result", "text notify")


def R(text, notify=None):
    return Result(text, notify or [])


class GameError(Exception):
    """خطای قابل نمایش به بازیکن."""


def fmt(n):
    return f"{int(n):,}"


def fmt_dur(sec):
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m = rem // 60
    if h and m:
        return f"{h} ساعت و {m} دقیقه"
    if h:
        return f"{h} ساعت"
    if m:
        return f"{m} دقیقه"
    return f"{sec} ثانیه"


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def upgrade_cost(key, next_level):
    _, g, w, i = BUILDINGS[key]
    f = next_level ** 1.7
    return int(g * f), int(w * f), int(i * f)


def troop_cap(p):
    return TROOP_BASE_CAP + TROOP_CAP_PER_LVL * p["barracks_lvl"]


def def_power(p):
    return p["troops"] * (1 + WALL_BONUS * p["wall_lvl"])


def protected(res, wall_lvl):
    """مقداری که از غارت امن است (گاوصندوق)."""
    return 100 + 100 * wall_lvl if res == "gold" else 40 + 30 * wall_lvl


# ════════════════════════════ دیتابیس ════════════════════════════
SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
  user_id INTEGER PRIMARY KEY,
  username TEXT,
  name TEXT NOT NULL,
  level INTEGER NOT NULL DEFAULT 1,
  xp INTEGER NOT NULL DEFAULT 0,
  gold INTEGER NOT NULL DEFAULT 0 CHECK(gold >= 0),
  diamonds INTEGER NOT NULL DEFAULT 0 CHECK(diamonds >= 0),
  iron INTEGER NOT NULL DEFAULT 0 CHECK(iron >= 0),
  wood INTEGER NOT NULL DEFAULT 0 CHECK(wood >= 0),
  food INTEGER NOT NULL DEFAULT 0 CHECK(food >= 0),
  troops INTEGER NOT NULL DEFAULT 0 CHECK(troops >= 0),
  wins INTEGER NOT NULL DEFAULT 0,
  losses INTEGER NOT NULL DEFAULT 0,
  def_wins INTEGER NOT NULL DEFAULT 0,
  trophies INTEGER NOT NULL DEFAULT 1000,
  farm_lvl INTEGER NOT NULL DEFAULT 1,
  mine_lvl INTEGER NOT NULL DEFAULT 1,
  lumber_lvl INTEGER NOT NULL DEFAULT 1,
  barracks_lvl INTEGER NOT NULL DEFAULT 1,
  wall_lvl INTEGER NOT NULL DEFAULT 1,
  stance TEXT NOT NULL DEFAULT 'wall',
  stance_ts INTEGER NOT NULL DEFAULT 0,
  last_collect INTEGER NOT NULL DEFAULT 0,
  shield_until INTEGER NOT NULL DEFAULT 0,
  energy INTEGER NOT NULL DEFAULT 5,
  energy_ts INTEGER NOT NULL DEFAULT 0,
  last_active INTEGER NOT NULL DEFAULT 0,
  pve_day TEXT NOT NULL DEFAULT '',
  pve_count INTEGER NOT NULL DEFAULT 0,
  banned INTEGER NOT NULL DEFAULT 0,
  clan_id INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS attacks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attacker_id INTEGER NOT NULL,
  defender_id INTEGER NOT NULL,
  attacker_won INTEGER NOT NULL,
  loot_gold INTEGER NOT NULL DEFAULT 0,
  loot_iron INTEGER NOT NULL DEFAULT 0,
  loot_wood INTEGER NOT NULL DEFAULT 0,
  loot_food INTEGER NOT NULL DEFAULT 0,
  att_loss INTEGER NOT NULL DEFAULT 0,
  def_loss INTEGER NOT NULL DEFAULT 0,
  trophy_delta INTEGER NOT NULL DEFAULT 0,
  tactic TEXT, stance TEXT,
  revenge_used INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS scouts (
  attacker_id INTEGER NOT NULL, target_id INTEGER NOT NULL,
  stance TEXT NOT NULL, troops INTEGER NOT NULL, expires_at INTEGER NOT NULL,
  PRIMARY KEY (attacker_id, target_id)
);
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  seller_id INTEGER NOT NULL,
  item TEXT NOT NULL,
  quantity INTEGER NOT NULL CHECK(quantity >= 0),
  price_each INTEGER NOT NULL CHECK(price_each > 0),
  status TEXT NOT NULL DEFAULT 'active',
  expires_at INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS daily_claims (
  user_id INTEGER PRIMARY KEY,
  claimed_on TEXT NOT NULL,
  streak INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL, kind TEXT NOT NULL, currency TEXT NOT NULL,
  amount INTEGER NOT NULL, note TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  owner_id INTEGER NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS quests (
  user_id INTEGER NOT NULL, key TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);
"""
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_players_trophies ON players(trophies);
CREATE INDEX IF NOT EXISTS idx_attacks_def ON attacks(defender_id, created_at);
CREATE INDEX IF NOT EXISTS idx_attacks_att ON attacks(attacker_id, created_at);
CREATE INDEX IF NOT EXISTS idx_listings_active ON listings(status, item, price_each);
CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_players_clan ON players(clan_id);
"""
# ستون‌هایی که دیتابیس نسخه قدیمی (پروتوتایپ) ندارد
MIGRATE_COLUMNS = {
    "players": {
        "wins": "INTEGER NOT NULL DEFAULT 0", "losses": "INTEGER NOT NULL DEFAULT 0",
        "def_wins": "INTEGER NOT NULL DEFAULT 0",
        "trophies": "INTEGER NOT NULL DEFAULT 1000",
        "farm_lvl": "INTEGER NOT NULL DEFAULT 1", "mine_lvl": "INTEGER NOT NULL DEFAULT 1",
        "lumber_lvl": "INTEGER NOT NULL DEFAULT 1", "barracks_lvl": "INTEGER NOT NULL DEFAULT 1",
        "wall_lvl": "INTEGER NOT NULL DEFAULT 1",
        "stance": "TEXT NOT NULL DEFAULT 'wall'", "stance_ts": "INTEGER NOT NULL DEFAULT 0",
        "last_collect": "INTEGER NOT NULL DEFAULT 0", "shield_until": "INTEGER NOT NULL DEFAULT 0",
        "energy": "INTEGER NOT NULL DEFAULT 5", "energy_ts": "INTEGER NOT NULL DEFAULT 0",
        "last_active": "INTEGER NOT NULL DEFAULT 0",
        "pve_day": "TEXT NOT NULL DEFAULT ''", "pve_count": "INTEGER NOT NULL DEFAULT 0",
        "banned": "INTEGER NOT NULL DEFAULT 0", "clan_id": "INTEGER NOT NULL DEFAULT 0",
    },
    "listings": {"expires_at": "INTEGER NOT NULL DEFAULT 0"},
    "daily_claims": {"streak": "INTEGER NOT NULL DEFAULT 1"},
}


class Database:
    """هر فراخوانی اتصال جداگانه می‌گیرد و می‌بندد؛ نوشتن‌ها با BEGIN IMMEDIATE سریال می‌شوند."""

    def __init__(self, path="shadow_empire.db"):
        self.path = str(path)
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        con = self.connect()
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            for table, cols in MIGRATE_COLUMNS.items():
                have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
                for name, ddl in cols.items():
                    if name not in have:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            con.execute("UPDATE listings SET expires_at=? WHERE expires_at=0 AND status='active'",
                        (int(time.time()) + MARKET_TTL,))
            con.executescript(INDEXES)
        finally:
            con.close()

    def connect(self):
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA synchronous=NORMAL")
        return con

    @contextmanager
    def reader(self):
        con = self.connect()
        try:
            yield con
        finally:
            con.close()

    @contextmanager
    def transaction(self):
        con = self.connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
                con.execute("COMMIT")
            except BaseException:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            con.close()

    def one(self, sql, params=()):
        with self.reader() as con:
            return con.execute(sql, params).fetchone()

    def all(self, sql, params=()):
        with self.reader() as con:
            return con.execute(sql, params).fetchall()

    def backup(self):
        dst, tmp = self.path + ".bak", self.path + ".bak.tmp"
        src = self.connect()
        try:
            out = sqlite3.connect(tmp)
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            src.close()
        os.replace(tmp, dst)


# ════════════════════════════ منطق بازی ════════════════════════════
ACTIVE_LISTINGS_SQL = "SELECT COUNT(*) FROM listings WHERE status='active'"


class Game:
    def __init__(self, db, rng=None, clock=None):
        self.db = db
        self.rng = rng or random.Random()
        self.clock = clock or time.time
        self.banned = {r["user_id"] for r in db.all("SELECT user_id FROM players WHERE banned=1")}

    # ---------- ابزارهای داخلی ----------
    def now(self):
        return int(self.clock())

    def today(self):
        """تاریخ به وقت تهران (برای پاداش روزانه و سهمیه‌ها)."""
        return datetime.fromtimestamp(self.now() + TZ_OFFSET, timezone.utc).date()

    @staticmethod
    def _p(con, uid):
        r = con.execute("SELECT * FROM players WHERE user_id=?", (uid,)).fetchone()
        if not r:
            raise GameError("اول با دستور /start وارد بازی شو.")
        return r

    def _act(self, con, uid, now):
        p = self._p(con, uid)
        con.execute("UPDATE players SET last_active=? WHERE user_id=?", (now, uid))
        return p

    @staticmethod
    def _tx(con, uid, kind, cur, amount, note=""):
        if amount:
            con.execute("INSERT INTO transactions(user_id,kind,currency,amount,note) VALUES(?,?,?,?,?)",
                        (uid, kind, cur, int(amount), note))

    @staticmethod
    def xp_needed(level):
        return level * 100

    def add_xp(self, con, uid, amount):
        r = con.execute("SELECT level,xp FROM players WHERE user_id=?", (uid,)).fetchone()
        level, xp, note = r["level"], r["xp"] + amount, ""
        while level < MAX_LEVEL and xp >= self.xp_needed(level):
            xp -= self.xp_needed(level)
            level += 1
            g, d = 150, (2 if level % 5 == 0 else 0)
            con.execute("UPDATE players SET gold=gold+?, diamonds=diamonds+? WHERE user_id=?", (g, d, uid))
            self._tx(con, uid, "earn", "gold", g, f"پاداش سطح {level}")
            self._tx(con, uid, "earn", "diamonds", d, f"پاداش سطح {level}")
            note += f"\n🎉 ارتقا به سطح {level}! +{g} طلا" + (f" و +{d} الماس" if d else "")
        con.execute("UPDATE players SET xp=?, level=? WHERE user_id=?", (xp, level, uid))
        return note

    def _pending(self, p, now):
        secs = min(max(0, now - p["last_collect"]), STORAGE_HOURS * 3600)
        h = secs / 3600
        gains = {"gold": int((BASE_GOLD_H + GOLD_PER_LEVEL * p["level"]) * h)}
        for key, (res, rate) in PROD.items():
            gains[res] = int(rate * p[f"{key}_lvl"] * h)
        return gains, secs

    def _settle(self, con, p, now):
        gains, secs = self._pending(p, now)
        con.execute("UPDATE players SET gold=gold+?, food=food+?, iron=iron+?, wood=wood+?, last_collect=? "
                    "WHERE user_id=?", (gains["gold"], gains["food"], gains["iron"], gains["wood"], now, p["user_id"]))
        self._tx(con, p["user_id"], "earn", "gold", gains["gold"], "تولید")
        return gains, secs

    def _energy(self, p, now):
        e, ts = p["energy"], p["energy_ts"]
        if e >= ENERGY_MAX:
            return ENERGY_MAX, now
        gained = max(0, now - ts) // ENERGY_REGEN
        if gained:
            e = min(ENERGY_MAX, e + gained)
            ts = now if e >= ENERGY_MAX else ts + gained * ENERGY_REGEN
        return e, ts

    def _quest(self, con, uid, key):
        """ماموریت یک‌بارمصرف؛ اگر همین الان کامل شد متن پاداش را برمی‌گرداند."""
        if key not in QUESTS:
            return ""
        if con.execute("INSERT OR IGNORE INTO quests(user_id,key) VALUES(?,?)", (uid, key)).rowcount != 1:
            return ""
        label, g, d = QUESTS[key]
        con.execute("UPDATE players SET gold=gold+?, diamonds=diamonds+? WHERE user_id=?", (g, d, uid))
        self._tx(con, uid, "earn", "gold", g, f"ماموریت {key}")
        self._tx(con, uid, "earn", "diamonds", d, f"ماموریت {key}")
        return f"\n📌 ماموریت انجام شد: {label}\n   +{g}🪙" + (f" +{d}💎" if d else "")

    def quests_text(self, uid):
        done = {r["key"] for r in self.db.all("SELECT key FROM quests WHERE user_id=?", (uid,))}
        lines = ["📌 ماموریت‌های شروع (هرکدام یک‌بار جایزه دارد)\n"]
        for k, (label, g, d) in QUESTS.items():
            lines.append(f"{'✅' if k in done else '⬜'} {label} — {g}🪙" + (f" + {d}💎" if d else ""))
        return "\n".join(lines)

    def is_banned(self, uid):
        return uid in self.banned

    # ---------- ثبت‌نام و نمایش ----------
    def register(self, uid, name, username=None):
        now = self.now()
        name = " ".join((name or "").split())[:30] or "فرمانده"
        with self.db.transaction() as con:
            if con.execute("SELECT 1 FROM players WHERE user_id=?", (uid,)).fetchone():
                con.execute("UPDATE players SET name=?, username=?, last_active=? WHERE user_id=?",
                            (name, username, now, uid))
                return False
            con.execute(
                "INSERT INTO players(user_id,username,name,gold,diamonds,iron,wood,food,troops,trophies,"
                "last_collect,shield_until,energy,energy_ts,last_active) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, username, name, START["gold"], START["diamonds"], START["iron"], START["wood"],
                 START["food"], START["troops"], START_TROPHIES, now, now + NEWBIE_SHIELD, ENERGY_MAX, now, now))
            return True

    def player(self, uid):
        with self.db.reader() as con:
            return dict(self._p(con, uid))

    def profile_text(self, uid):
        now = self.now()
        with self.db.reader() as con:
            p = self._p(con, uid)
            rank = con.execute("SELECT COUNT(*)+1 FROM players WHERE trophies>?", (p["trophies"],)).fetchone()[0]
            clan = con.execute("SELECT name FROM clans WHERE id=?", (p["clan_id"],)).fetchone() if p["clan_id"] else None
            done = {r["key"] for r in con.execute("SELECT key FROM quests WHERE user_id=?", (uid,))}
        e, ts = self._energy(p, now)
        nxt = next(((l, g) for k, (l, g, _d) in QUESTS.items() if k not in done), None)
        quest = f"\n📌 ماموریت بعدی: {nxt[0]} (+{nxt[1]}🪙)" if nxt else ""
        clan_line = f"\n🏰 قبیله: {clan['name']}" if clan else ""
        gains, secs = self._pending(p, now)
        shield = f"{fmt_dur(p['shield_until'] - now)} مانده" if p["shield_until"] > now else "ندارد"
        energy = f"{e}/{ENERGY_MAX}" + (f" (شارژ بعدی: {fmt_dur(ENERGY_REGEN - (now - ts))})" if e < ENERGY_MAX else "")
        full = " ⚠️ انبار پر است!" if secs >= STORAGE_HOURS * 3600 else ""
        return (
            f"👑 {p['name']} — سطح {p['level']} ({p['xp']}/{self.xp_needed(p['level'])} XP)\n"
            f"🏆 جام: {fmt(p['trophies'])} | رتبه: #{fmt(rank)}\n"
            f"{ICON['gold']} {fmt(p['gold'])}   {ICON['diamonds']} {fmt(p['diamonds'])}\n"
            f"{ICON['food']} {fmt(p['food'])}   {ICON['iron']} {fmt(p['iron'])}   {ICON['wood']} {fmt(p['wood'])}\n"
            f"🪖 سرباز: {fmt(p['troops'])}/{fmt(troop_cap(p))}\n"
            f"🛡 آرایش دفاعی: {STANCES[p['stance']]}\n"
            f"⚡ انرژی حمله: {energy}\n"
            f"🔰 سپر: {shield}\n"
            f"📦 آماده برداشت: {fmt(gains['gold'])} طلا، {fmt(gains['food'])} غذا، "
            f"{fmt(gains['iron'])} آهن، {fmt(gains['wood'])} چوب{full}\n"
            f"⚔️ حمله: {p['wins']} برد / {p['losses']} باخت | دفاع موفق: {p['def_wins']}\n"
            f"🏦 گاوصندوق: {fmt(protected('gold', p['wall_lvl']))} طلا از غارت امن است"
            f"{clan_line}{quest}"
        )

    def buildings_text(self, uid):
        p = self.player(uid)
        lines = ["🏗 ساخت‌وساز (برداشت‌نشده‌ها هنگام ارتقا خودکار برداشت می‌شود)\n"]
        for key, (label, *_rest) in BUILDINGS.items():
            lvl = p[f"{key}_lvl"]
            if key in PROD:
                res, rate = PROD[key]
                eff = f"{rate * lvl} {NAME_FA[res]}/ساعت"
            elif key == "barracks":
                eff = f"ظرفیت {troop_cap(p)} سرباز"
            else:
                eff = f"+{int(WALL_BONUS * lvl * 100)}٪ دفاع، گاوصندوق {protected('gold', lvl)} طلا"
            if lvl >= MAX_BUILD:
                nxt = "حداکثر سطح"
            else:
                g, w, i = upgrade_cost(key, lvl + 1)
                nxt = f"ارتقا: {fmt(g)}🪙 {fmt(w)}🪵 {fmt(i)}⛏️"
            lines.append(f"{label} سطح {lvl} — {eff}\n   {nxt}")
        lines.append(f"\n💰 موجودی: {fmt(p['gold'])}🪙 {fmt(p['wood'])}🪵 {fmt(p['iron'])}⛏️")
        return "\n".join(lines)

    def train_text(self, uid):
        p = self.player(uid)
        return (f"🪖 آموزش سرباز\nهزینه هر سرباز: {TRAIN_COST['gold']}🪙 {TRAIN_COST['food']}🌾 {TRAIN_COST['iron']}⛏️\n"
                f"سرباز فعلی: {p['troops']}/{troop_cap(p)} (برای ظرفیت بیشتر پادگان را ارتقا بده)\n"
                f"موجودی: {fmt(p['gold'])}🪙 {fmt(p['food'])}🌾 {fmt(p['iron'])}⛏️")

    # ---------- اقتصاد ----------
    def collect(self, uid):
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            gains, secs = self._pending(p, now)
            if secs < MIN_COLLECT_SECS:
                raise GameError(f"تولید هنوز آماده نیست؛ {fmt_dur(MIN_COLLECT_SECS - secs)} دیگر صبر کن.")
            self._settle(con, p, now)
            note = self.add_xp(con, uid, 5) + self._quest(con, uid, "collect")
        full = "\n⚠️ انبار پر شده بود؛ تولید ساعت‌های اضافه از دست رفت. زودتر برداشت کن!" if secs >= STORAGE_HOURS * 3600 else ""
        return R(f"📦 برداشت شد: +{fmt(gains['gold'])}🪙 +{fmt(gains['food'])}🌾 "
                 f"+{fmt(gains['iron'])}⛏️ +{fmt(gains['wood'])}🪵{full}{note}")

    def upgrade(self, uid, key):
        if key not in BUILDINGS:
            raise GameError("ساختمان نامعتبر است.")
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            self._settle(con, p, now)  # تولید قبل از ارتقا با نرخ قدیم حساب شود
            p = self._p(con, uid)
            lvl = p[f"{key}_lvl"]
            if lvl >= MAX_BUILD:
                raise GameError("این ساختمان به حداکثر سطح رسیده است.")
            g, w, i = upgrade_cost(key, lvl + 1)
            if p["gold"] < g or p["wood"] < w or p["iron"] < i:
                raise GameError(f"منابع کافی نیست. نیاز: {fmt(g)}🪙 {fmt(w)}🪵 {fmt(i)}⛏️")
            con.execute(f"UPDATE players SET gold=gold-?, wood=wood-?, iron=iron-?, {key}_lvl={key}_lvl+1 "
                        "WHERE user_id=?", (g, w, i, uid))
            self._tx(con, uid, "spend", "gold", -g, f"ارتقای {key}")
            note = self.add_xp(con, uid, 15 + 5 * (lvl + 1)) + self._quest(con, uid, "upgrade")
        return R(f"✅ {BUILDINGS[key][0]} به سطح {lvl + 1} رسید.{note}")

    def train(self, uid, count):
        if count < 1 or count > 500:
            raise GameError("تعداد باید بین ۱ تا ۵۰۰ باشد.")
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["troops"] + count > troop_cap(p):
                raise GameError(f"ظرفیت پادگان {troop_cap(p)} است؛ فقط {max(0, troop_cap(p) - p['troops'])} سرباز دیگر جا داری.")
            g, f, i = (TRAIN_COST[k] * count for k in ("gold", "food", "iron"))
            if p["gold"] < g or p["food"] < f or p["iron"] < i:
                raise GameError(f"منابع کافی نیست. نیاز: {fmt(g)}🪙 {fmt(f)}🌾 {fmt(i)}⛏️")
            con.execute("UPDATE players SET gold=gold-?, food=food-?, iron=iron-?, troops=troops+? WHERE user_id=?",
                        (g, f, i, count, uid))
            self._tx(con, uid, "spend", "gold", -g, f"آموزش {count} سرباز")
            note = self.add_xp(con, uid, max(1, count // 2)) + self._quest(con, uid, "train")
        return R(f"🪖 {count} سرباز آموزش دیدی (−{fmt(g)}🪙 −{fmt(f)}🌾 −{fmt(i)}⛏️).{note}")

    def daily(self, uid):
        now, today = self.now(), self.today()
        with self.db.transaction() as con:
            self._act(con, uid, now)
            row = con.execute("SELECT * FROM daily_claims WHERE user_id=?", (uid,)).fetchone()
            if row and row["claimed_on"] == today.isoformat():
                raise GameError("پاداش امروز را گرفته‌ای؛ فردا (به وقت UTC) دوباره بیا.")
            streak = row["streak"] + 1 if row and row["claimed_on"] == (today - timedelta(days=1)).isoformat() else 1
            eff = (streak - 1) % 7 + 1
            gold, food, dia = 120 + 30 * eff, 20, (3 if eff == 7 else 0)
            con.execute("UPDATE players SET gold=gold+?, food=food+?, diamonds=diamonds+? WHERE user_id=?",
                        (gold, food, dia, uid))
            con.execute("INSERT INTO daily_claims(user_id,claimed_on,streak) VALUES(?,?,?) "
                        "ON CONFLICT(user_id) DO UPDATE SET claimed_on=excluded.claimed_on, streak=excluded.streak",
                        (uid, today.isoformat(), streak))
            self._tx(con, uid, "earn", "gold", gold, "پاداش روزانه")
            self._tx(con, uid, "earn", "diamonds", dia, "پاداش روزانه")
            quest = self._quest(con, uid, "daily")
        extra = f" +{dia}💎" if dia else ""
        return R(f"🎁 پاداش روز {eff} از ۷: +{gold}🪙 +{food}🌾{extra}\n🔥 رشته روزهای پیاپی: {streak}\n"
                 "(روز هفتم الماس می‌دهد؛ یک روز جا بیندازی رشته از اول شروع می‌شود)" + quest)

    def set_stance(self, uid, stance):
        if stance not in STANCES:
            raise GameError("آرایش نامعتبر است.")
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["stance"] == stance:
                raise GameError("این آرایش همین الان فعال است.")
            wait = STANCE_COOLDOWN - (now - p["stance_ts"])
            if wait > 0:
                raise GameError(f"تغییر آرایش هر ساعت یک‌بار ممکن است؛ {fmt_dur(wait)} دیگر.")
            con.execute("UPDATE players SET stance=?, stance_ts=? WHERE user_id=?", (stance, now, uid))
            quest = self._quest(con, uid, "stance")
        return R(f"🛡 آرایش دفاعی شد: {STANCES[stance]}\nدشمن آن را نمی‌بیند مگر جاسوس بفرستد." + quest)

    def stance_text(self, uid):
        p = self.player(uid)
        return ("🛡 آرایش دفاعی (مخفی)\n"
                f"آرایش فعلی: {STANCES[p['stance']]}\n\n"
                "مثلث نبرد — هر تاکتیک حمله یک آرایش را شکست می‌دهد (+۲۵٪) و از یکی شکست می‌خورد (−۲۰٪):\n"
                "⚔️ یورش ← قوی در برابر ضدحمله | ضعیف در برابر دیوار سپر\n"
                "🌀 دور زدن ← قوی در برابر دیوار سپر | ضعیف در برابر کمین\n"
                "🏇 غارت سریع ← قوی در برابر کمین | ضعیف در برابر ضدحمله\n\n"
                "آرایش را حدس بزن؛ تغییر آن هر ساعت یک‌بار ممکن است.")

    # ---------- نبرد بازیکن‌ها ----------
    def _check_attackable(self, con, a, d, now, revenge):
        if a["user_id"] == d["user_id"]:
            raise GameError("نمی‌توانی به خودت حمله کنی.")
        if d["banned"]:
            raise GameError("این بازیکن در دسترس نیست.")
        if a["clan_id"] and a["clan_id"] == d["clan_id"]:
            raise GameError("این بازیکن هم‌قبیله‌ی توست؛ به هم‌قبیله‌ای‌ها نمی‌شود حمله کرد.")
        if a["troops"] < MIN_ATTACK_TROOPS:
            raise GameError(f"برای حمله حداقل {MIN_ATTACK_TROOPS} سرباز لازم است.")
        e, ts = self._energy(a, now)
        if e <= 0:
            raise GameError(f"انرژی حمله تمام شده؛ {fmt_dur(ENERGY_REGEN - (now - ts))} تا شارژ بعدی.")
        if revenge:
            if not con.execute("SELECT 1 FROM attacks WHERE attacker_id=? AND defender_id=? AND created_at>? "
                               "AND revenge_used=0", (d["user_id"], a["user_id"], now - REVENGE_WINDOW)).fetchone():
                raise GameError("فرصت انتقام از این بازیکن تمام شده یا قبلاً انتقام گرفته‌ای.")
            return
        if d["shield_until"] > now:
            raise GameError("این بازیکن زیر سپر است.")
        if d["last_active"] < now - INACTIVE_DAYS * 86400:
            raise GameError("این بازیکن غیرفعال است.")
        if con.execute("SELECT 1 FROM attacks WHERE attacker_id=? AND defender_id=? AND created_at>?",
                       (a["user_id"], d["user_id"], now - ATTACK_COOLDOWN)).fetchone():
            raise GameError("به تازگی به این بازیکن حمله کرده‌ای؛ کمی بعد دوباره امتحان کن.")
        if con.execute("SELECT COUNT(*) FROM attacks WHERE attacker_id=? AND defender_id=? AND created_at>?",
                       (a["user_id"], d["user_id"], now - 86400)).fetchone()[0] >= MAX_HITS_PER_TARGET_DAY:
            raise GameError("سقف حمله روزانه به این بازیکن پر شده؛ فردا دوباره.")

    def _lootable(self, d, res):
        return max(0, d[res] - protected(res, d["wall_lvl"]))

    def find_targets(self, uid, limit=3):
        now = self.now()
        with self.db.reader() as con:
            me = self._p(con, uid)
            rows = con.execute(
                "SELECT * FROM players WHERE user_id!=? AND shield_until<=? AND last_active>=? AND banned=0 "
                "AND (?=0 OR clan_id!=?) "
                "AND user_id NOT IN (SELECT defender_id FROM attacks WHERE attacker_id=? AND created_at>?) "
                "ORDER BY ABS(trophies-?), user_id LIMIT 80",
                (uid, now, now - INACTIVE_DAYS * 86400, me["clan_id"], me["clan_id"], uid,
                 now - ATTACK_COOLDOWN, me["trophies"])).fetchall()
        mine = max(10.0, def_power(me))
        cands = [dict(r) for r in rows]
        band = [c for c in cands if 0.5 <= max(1.0, def_power(c)) / mine <= 2.0]
        pool = band + [c for c in cands if c not in band]
        pool = pool[:limit * 3]
        picks = self.rng.sample(pool, min(limit, len(pool))) if pool else []
        out = []
        for c in picks:
            pw = def_power(c)
            out.append({"id": c["user_id"], "name": c["name"], "level": c["level"], "trophies": c["trophies"],
                        "power_lo": int(pw * 0.8), "power_hi": int(pw * 1.2),
                        "loot_gold": int(min(self._lootable(c, "gold") * LOOT_RATE["gold"],
                                             me["troops"] * CARRY["gold"]))})
        return out

    def describe_target(self, uid, tid, revenge=False):
        now = self.now()
        with self.db.reader() as con:
            a = self._p(con, uid)
            d = con.execute("SELECT * FROM players WHERE user_id=?", (tid,)).fetchone()
            if not d:
                raise GameError("بازیکن پیدا نشد.")
            self._check_attackable(con, a, d, now, revenge)
            sc = con.execute("SELECT * FROM scouts WHERE attacker_id=? AND target_id=? AND expires_at>?",
                             (uid, tid, now)).fetchone()
        pw = def_power(d)
        return {"id": tid, "name": d["name"], "level": d["level"], "trophies": d["trophies"],
                "power_lo": int(pw * 0.8), "power_hi": int(pw * 1.2),
                "loot_gold": int(min(self._lootable(d, "gold") * LOOT_RATE["gold"], a["troops"] * CARRY["gold"])),
                "scout": dict(stance=sc["stance"], troops=sc["troops"], left=sc["expires_at"] - now) if sc else None,
                "my_troops": a["troops"], "gold": a["gold"]}

    def scout(self, uid, tid):
        now = self.now()
        with self.db.transaction() as con:
            a = self._act(con, uid, now)
            d = con.execute("SELECT * FROM players WHERE user_id=?", (tid,)).fetchone()
            if not d:
                raise GameError("بازیکن پیدا نشد.")
            self._check_attackable(con, a, d, now, False)
            if con.execute("SELECT 1 FROM scouts WHERE attacker_id=? AND target_id=? AND expires_at>?",
                           (uid, tid, now)).fetchone():
                raise GameError("این بازیکن را همین الان جاسوسی کرده‌ای.")
            if a["gold"] < SCOUT_COST:
                raise GameError(f"جاسوسی {SCOUT_COST} طلا هزینه دارد.")
            con.execute("UPDATE players SET gold=gold-? WHERE user_id=?", (SCOUT_COST, uid))
            self._tx(con, uid, "spend", "gold", -SCOUT_COST, "جاسوسی")
            con.execute("INSERT OR REPLACE INTO scouts(attacker_id,target_id,stance,troops,expires_at) VALUES(?,?,?,?,?)",
                        (uid, tid, d["stance"], d["troops"], now + SCOUT_TTL))
            quest = self._quest(con, uid, "scout")
        return R(f"🔍 گزارش جاسوس درباره {d['name']}:\n🛡 آرایش: {STANCES[d['stance']]}\n🪖 سرباز: {d['troops']}\n"
                 f"(تا {fmt_dur(SCOUT_TTL)} معتبر است)" + quest)

    def attack(self, uid, tid, tactic, revenge=False):
        if tactic not in TACTICS:
            raise GameError("تاکتیک نامعتبر است.")
        now = self.now()
        with self.db.transaction() as con:
            a = self._act(con, uid, now)
            d = con.execute("SELECT * FROM players WHERE user_id=?", (tid,)).fetchone()
            if not d:
                raise GameError("بازیکن پیدا نشد.")
            self._check_attackable(con, a, d, now, revenge)
            energy, ets = self._energy(a, now)

            sent = a["troops"]
            mult = MATCHUP.get((tactic, d["stance"]), 1.0)
            atk = sent * mult * (REVENGE_BONUS if revenge else 1.0) * self.rng.uniform(0.9, 1.1)
            dbase = def_power(d)
            dfn = dbase * self.rng.uniform(0.9, 1.1)
            won = atk > dfn
            ratio = atk / max(dfn, 1.0)
            weak = dbase < WEAK_RATIO * sent

            if won:
                att_loss = max(1, int(sent * (0.04 + 0.05 / ratio) + 0.5))
                def_loss = int(d["troops"] * min(0.25, 0.08 + 0.08 * ratio) + 0.5)
            else:
                att_loss = int(sent * min(0.25, 0.10 + 0.12 * (1 - ratio)) + 0.5)
                def_loss = int(d["troops"] * 0.03 + 0.5)
            att_loss, def_loss = min(att_loss, sent), min(def_loss, d["troops"])

            loot = {r: 0 for r in LOOT_RATE}
            if won:
                f = 0.5 if weak else 1.0
                for r, rate in LOOT_RATE.items():
                    loot[r] = int(min(self._lootable(d, r) * rate, sent * CARRY[r]) * f)

            expected = 1 / (1 + 10 ** ((d["trophies"] - a["trophies"]) / 400))
            if weak:
                delta = 0
            elif won:
                delta = clamp(int(24 * (1 - expected) + 0.5), 5, 40)
            else:
                delta = clamp(int(24 * expected + 0.5), 3, 30)
            sign = 1 if won else -1
            d_delta = -(max(1, delta // 2) if delta else 0) if won else delta // 3
            new_at = max(0, a["trophies"] + sign * delta)
            new_dt = max(0, d["trophies"] + d_delta)

            con.execute(
                "UPDATE players SET troops=troops-?, gold=gold+?, iron=iron+?, wood=wood+?, food=food+?, "
                "trophies=?, wins=wins+?, losses=losses+?, energy=?, energy_ts=?, shield_until=0 WHERE user_id=?",
                (att_loss, loot["gold"], loot["iron"], loot["wood"], loot["food"], new_at,
                 1 if won else 0, 0 if won else 1, energy - 1, ets, uid))
            shield = max(d["shield_until"], now + POST_RAID_SHIELD) if won else d["shield_until"]
            con.execute(
                "UPDATE players SET troops=troops-?, gold=gold-?, iron=iron-?, wood=wood-?, food=food-?, "
                "trophies=?, def_wins=def_wins+?, shield_until=? WHERE user_id=?",
                (def_loss, loot["gold"], loot["iron"], loot["wood"], loot["food"], new_dt,
                 0 if won else 1, shield, tid))
            self._tx(con, uid, "earn", "gold", loot["gold"], "غارت")
            self._tx(con, tid, "spend", "gold", -loot["gold"], "غارت‌شده")
            con.execute(
                "INSERT INTO attacks(attacker_id,defender_id,attacker_won,loot_gold,loot_iron,loot_wood,loot_food,"
                "att_loss,def_loss,trophy_delta,tactic,stance,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, tid, 1 if won else 0, loot["gold"], loot["iron"], loot["wood"], loot["food"],
                 att_loss, def_loss, delta, tactic, d["stance"], now))
            if revenge:
                con.execute("UPDATE attacks SET revenge_used=1 WHERE attacker_id=? AND defender_id=? AND revenge_used=0 "
                            "AND created_at>?", (tid, uid, now - REVENGE_WINDOW))
            con.execute("DELETE FROM scouts WHERE attacker_id=? AND target_id=?", (uid, tid))
            note = self.add_xp(con, uid, 40 if won else 15) + self._quest(con, uid, "attack")
            if not won:
                self.add_xp(con, tid, 10)

        hint = ("مزیت تاکتیکی داشتی ✨" if mult > 1 else "آرایش حریف تاکتیکت را خنثی کرد 😬" if mult < 1 else "تاکتیک خنثی بود")
        loot_txt = " ".join(f"+{fmt(v)}{ICON[r]}" for r, v in loot.items() if v) or "چیزی نصیبت نشد"
        weak_txt = "\n⚠️ حریف خیلی ضعیف بود: غنیمت نصف و بدون جام." if weak else ""
        rv_txt = " (انتقام ۱۰٪+)" if revenge else ""
        if won:
            head = f"🏆 پیروزی بر {d['name']}!{rv_txt}"
        else:
            head = f"💀 شکست از {d['name']}{rv_txt}"
        text = (f"{head}\n🎯 تاکتیک: {TACTICS[tactic]} | آرایش حریف: {STANCES[d['stance']]}\n{hint}\n"
                f"⚔️ قدرت تو ≈ {int(atk)} در برابر ≈ {int(dfn)}\n"
                f"🪖 تلفات تو: {att_loss} | تلفات حریف: {def_loss}\n"
                f"🏆 جام: {'+' if won else '−'}{delta}\n🎁 غنیمت: {loot_txt}{weak_txt}{note}")
        if won:
            dtxt = (f"🚨 {a['name']} به قلمرو تو حمله کرد و پیروز شد!\n🪖 تلفات تو: {def_loss}\n"
                    f"🎁 غارت‌شده: {loot_txt}\n🏆 جام: −{abs(d_delta)}\n🔰 سپر {fmt_dur(POST_RAID_SHIELD)}ه فعال شد.\n"
                    f"🔁 تا ۲۴ ساعت می‌توانی انتقام بگیری (+۱۰٪ قدرت).")
        else:
            dtxt = (f"🛡 دفاع موفق! {a['name']} به قلمرو تو حمله کرد و شکست خورد.\n"
                    f"🪖 تلفات تو: {def_loss} | 🏆 جام: +{d_delta}\n🔁 می‌توانی انتقام بگیری.")
        return R(text, [(tid, dtxt)])

    def revenge_list(self, uid):
        now = self.now()
        rows = self.db.all(
            "SELECT a.attacker_id AS id, p.name AS name, a.attacker_won AS won, a.loot_gold AS loot, a.created_at AS ts "
            "FROM attacks a JOIN players p ON p.user_id=a.attacker_id "
            "WHERE a.id IN (SELECT MAX(id) FROM attacks WHERE defender_id=? AND revenge_used=0 AND created_at>? "
            "GROUP BY attacker_id) ORDER BY a.id DESC LIMIT 6", (uid, now - REVENGE_WINDOW))
        return [dict(r, ago=now - r["ts"]) for r in rows]

    def attack_log(self, uid, limit=8):
        now = self.now()
        rows = self.db.all(
            "SELECT a.*, pa.name AS an, pd.name AS dn FROM attacks a "
            "JOIN players pa ON pa.user_id=a.attacker_id JOIN players pd ON pd.user_id=a.defender_id "
            "WHERE a.attacker_id=? OR a.defender_id=? ORDER BY a.id DESC LIMIT ?", (uid, uid, limit))
        if not rows:
            return "📜 هنوز نبردی ثبت نشده."
        lines = ["📜 آخرین نبردها\n"]
        for r in rows:
            ago = fmt_dur(now - r["created_at"])
            if r["attacker_id"] == uid:
                lines.append(f"{'🏆' if r['attacker_won'] else '💀'} حمله به {r['dn']} — "
                             f"{'+' if r['attacker_won'] else '−'}{r['trophy_delta']}🏆 ({ago} پیش)")
            else:
                dd = (max(1, r["trophy_delta"] // 2) if r["trophy_delta"] else 0) if r["attacker_won"] else r["trophy_delta"] // 3
                lines.append(f"{'🚨' if r['attacker_won'] else '🛡'} {r['an']} به تو حمله کرد — "
                             f"{'−' if r['attacker_won'] else '+'}{dd}🏆، غارت {fmt(r['loot_gold'])}🪙 ({ago} پیش)")
        return "\n".join(lines)

    def pve(self, uid):
        """تنها نبرد با ربات: تمرین کوچک و محدود برای مبتدی‌ها."""
        if PVE_DAILY_LIMIT <= 0:
            raise GameError("نبرد تمرینی غیرفعال است؛ با بازیکنان واقعی بجنگ!")
        now, today = self.now(), self.today().isoformat()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["level"] > PVE_MAX_LEVEL:
                raise GameError(f"تمرین فقط تا سطح {PVE_MAX_LEVEL} است؛ وقتش رسیده با بازیکنان واقعی بجنگی.")
            used = p["pve_count"] if p["pve_day"] == today else 0
            if used >= PVE_DAILY_LIMIT:
                raise GameError("سهمیه تمرین امروز تمام شد.")
            if p["troops"] < MIN_ATTACK_TROOPS:
                raise GameError(f"حداقل {MIN_ATTACK_TROOPS} سرباز لازم است.")
            own = p["troops"] * self.rng.uniform(0.9, 1.1)
            foe = (10 + 6 * p["level"]) * self.rng.uniform(0.9, 1.1)
            won = own > foe
            loss = max(1, int(p["troops"] * (0.05 if won else 0.15)))
            gold = 60 + 10 * p["level"] if won else 15
            con.execute("UPDATE players SET troops=troops-?, gold=gold+?, pve_day=?, pve_count=? WHERE user_id=?",
                        (loss, gold, today, used + 1, uid))
            self._tx(con, uid, "earn", "gold", gold, "تمرین")
            note = self.add_xp(con, uid, 25 if won else 10)
        return R(f"🎯 تمرین ({used + 1}/{PVE_DAILY_LIMIT}): {'پیروز شدی' if won else 'شکست خوردی'}!\n"
                 f"🪖 تلفات: {loss} | +{gold}🪙{note}")

    # ---------- بازار ----------
    def create_listing(self, uid, item, qty, price):
        if item not in ITEMS:
            raise GameError("کالا نامعتبر است: iron / wood / food")
        if qty < 1 or qty > 100000:
            raise GameError("تعداد نامعتبر است.")
        base = ITEMS[item][1]
        lo, hi = max(1, int(base * PRICE_MIN_F)), int(base * PRICE_MAX_F)
        if not lo <= price <= hi:
            raise GameError(f"قیمت هر واحد {ITEMS[item][0]} باید بین {lo} تا {hi} طلا باشد.")
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["level"] < MARKET_MIN_LEVEL:
                raise GameError(f"بازار از سطح {MARKET_MIN_LEVEL} باز می‌شود.")
            if con.execute("SELECT COUNT(*) FROM listings WHERE seller_id=? AND status='active'",
                           (uid,)).fetchone()[0] >= MARKET_MAX_LISTINGS:
                raise GameError(f"حداکثر {MARKET_MAX_LISTINGS} آگهی فعال می‌توانی داشته باشی.")
            if p[item] < qty:
                raise GameError(f"{ITEMS[item][0]} کافی نداری.")
            con.execute(f"UPDATE players SET {item}={item}-? WHERE user_id=?", (qty, uid))
            lid = con.execute("INSERT INTO listings(seller_id,item,quantity,price_each,expires_at) VALUES(?,?,?,?,?)",
                              (uid, item, qty, price, now + MARKET_TTL)).lastrowid
        return R(f"🏷 آگهی #{lid} ثبت شد: {qty} {ITEMS[item][0]} با قیمت {price}🪙 (اعتبار {fmt_dur(MARKET_TTL)}).")

    def cancel_listing(self, uid, lid):
        now = self.now()
        with self.db.transaction() as con:
            self._act(con, uid, now)
            l = con.execute("SELECT * FROM listings WHERE id=? AND seller_id=? AND status='active'",
                            (lid, uid)).fetchone()
            if not l:
                raise GameError("آگهی فعالی با این شماره از تو پیدا نشد.")
            con.execute(f"UPDATE players SET {l['item']}={l['item']}+? WHERE user_id=?", (l["quantity"], uid))
            con.execute("UPDATE listings SET status='cancelled' WHERE id=?", (lid,))
        return R(f"❌ آگهی #{lid} لغو شد و {l['quantity']} {ITEMS[l['item']][0]} برگشت.")

    def buy_listing(self, uid, lid, qty=None):
        now = self.now()
        with self.db.transaction() as con:
            b = self._act(con, uid, now)
            if b["level"] < MARKET_MIN_LEVEL:
                raise GameError(f"بازار از سطح {MARKET_MIN_LEVEL} باز می‌شود.")
            l = con.execute("SELECT * FROM listings WHERE id=? AND status='active'", (lid,)).fetchone()
            if not l or l["expires_at"] <= now:
                raise GameError("این آگهی دیگر فعال نیست.")
            if l["seller_id"] == uid:
                raise GameError("آگهی خودت را نمی‌توانی بخری (برای لغو: /cancel).")
            qty = l["quantity"] if qty is None else qty
            if qty < 1 or qty > l["quantity"]:
                raise GameError(f"تعداد باید بین ۱ تا {l['quantity']} باشد.")
            item = l["item"]
            total = qty * l["price_each"]
            tax = max(1, int(total * MARKET_TAX))
            if b["gold"] < total + tax:
                raise GameError(f"طلا کافی نیست؛ نیاز: {fmt(total)} + مالیات {fmt(tax)}.")
            con.execute(f"UPDATE players SET gold=gold-?, {item}={item}+? WHERE user_id=?", (total + tax, qty, uid))
            con.execute("UPDATE players SET gold=gold+? WHERE user_id=?", (total, l["seller_id"]))
            left = l["quantity"] - qty
            con.execute("UPDATE listings SET quantity=?, status=? WHERE id=?", (left, "active" if left else "sold", lid))
            self._tx(con, uid, "spend", "gold", -(total + tax), f"خرید #{lid}")
            self._tx(con, l["seller_id"], "earn", "gold", total, f"فروش #{lid}")
        name = ITEMS[item][0]
        return R(f"🛒 {qty} {name} خریدی: −{fmt(total)}🪙 (مالیات {fmt(tax)}🪙 شامل است).",
                 [(l["seller_id"], f"💰 {qty} {name} از آگهی #{lid}‌ات فروش رفت: +{fmt(total)}🪙")])

    def market(self, item=None):
        now = self.now()
        q = ("SELECT l.*, p.name AS seller FROM listings l JOIN players p ON p.user_id=l.seller_id "
             "WHERE l.status='active' AND l.expires_at>?")
        args = [now]
        if item in ITEMS:
            q += " AND l.item=?"
            args.append(item)
        rows = [dict(r) for r in self.db.all(q + " ORDER BY l.price_each ASC, l.id ASC LIMIT 8", args)]
        head = "🏪 بازار آزاد (ارزان‌ترین‌ها اول) — مالیات خرید ۵٪\n"
        if not rows:
            return head + "\nآگهی‌ای نیست. با /sell آهن|چوب|غذا تعداد قیمت اولین نفر باش!", rows
        lines = [f"#{r['id']} {ITEMS[r['item']][0]} × {r['quantity']} — {r['price_each']}🪙 هر واحد (فروشنده: {r['seller']})"
                 for r in rows]
        return head + "\n" + "\n".join(lines) + "\n\nخرید بخشی: /buy شماره تعداد", rows

    def my_listings(self, uid):
        rows = [dict(r) for r in self.db.all(
            "SELECT * FROM listings WHERE seller_id=? AND status='active' ORDER BY id", (uid,))]
        if not rows:
            return "📋 آگهی فعالی نداری.", rows
        now = self.now()
        lines = [f"#{r['id']} {ITEMS[r['item']][0]} × {r['quantity']} — {r['price_each']}🪙 "
                 f"({fmt_dur(r['expires_at'] - now)} مانده)" for r in rows]
        return "📋 آگهی‌های من\n\n" + "\n".join(lines), rows

    def expire_listings(self):
        now, out = self.now(), []
        with self.db.transaction() as con:
            for l in con.execute("SELECT * FROM listings WHERE status='active' AND expires_at>0 AND expires_at<=?",
                                 (now,)).fetchall():
                item = l["item"]
                if item not in ITEMS:
                    continue
                con.execute(f"UPDATE players SET {item}={item}+? WHERE user_id=?", (l["quantity"], l["seller_id"]))
                con.execute("UPDATE listings SET status='expired' WHERE id=?", (l["id"],))
                out.append((l["seller_id"], f"⌛ آگهی #{l['id']} منقضی شد؛ {l['quantity']} {ITEMS[item][0]} به انبارت برگشت."))
        return out

    # ---------- قبیله ----------
    def create_clan(self, uid, name):
        name = " ".join((name or "").split())
        if not 3 <= len(name) <= 20:
            raise GameError("نام قبیله باید ۳ تا ۲۰ حرف باشد.")
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["level"] < CLAN_MIN_LEVEL:
                raise GameError(f"ساخت قبیله از سطح {CLAN_MIN_LEVEL} ممکن است.")
            if p["clan_id"]:
                raise GameError("اول از قبیله فعلی‌ات خارج شو (/clan leave).")
            if p["gold"] < CLAN_COST:
                raise GameError(f"ساخت قبیله {CLAN_COST} طلا هزینه دارد.")
            if con.execute("SELECT 1 FROM clans WHERE LOWER(name)=LOWER(?)", (name,)).fetchone():
                raise GameError("این نام قبلاً گرفته شده است.")
            cid = con.execute("INSERT INTO clans(name,owner_id) VALUES(?,?)", (name, uid)).lastrowid
            con.execute("UPDATE players SET gold=gold-?, clan_id=? WHERE user_id=?", (CLAN_COST, cid, uid))
            self._tx(con, uid, "spend", "gold", -CLAN_COST, "ساخت قبیله")
        return R(f"🏰 قبیله «{name}» ساخته شد (شماره {cid}). دوستانت با /clan join {cid} عضو می‌شوند.")

    def join_clan(self, uid, cid):
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["clan_id"]:
                raise GameError("اول از قبیله فعلی‌ات خارج شو (/clan leave).")
            c = con.execute("SELECT * FROM clans WHERE id=?", (cid,)).fetchone()
            if not c:
                raise GameError("قبیله‌ای با این شماره نیست.")
            if con.execute("SELECT COUNT(*) FROM players WHERE clan_id=?", (cid,)).fetchone()[0] >= CLAN_MAX:
                raise GameError("ظرفیت این قبیله پر است.")
            con.execute("UPDATE players SET clan_id=? WHERE user_id=?", (cid, uid))
        return R(f"✅ به قبیله «{c['name']}» پیوستی. دیگر نمی‌توانی به هم‌قبیله‌ای‌هایت حمله کنی و با هم در رتبه‌بندی قبیله‌ها رقابت می‌کنید.",
                 [(c["owner_id"], f"👋 {p['name']} به قبیله «{c['name']}» پیوست.")])

    def leave_clan(self, uid):
        now, notify = self.now(), []
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            cid = p["clan_id"]
            if not cid:
                raise GameError("عضو قبیله‌ای نیستی.")
            c = con.execute("SELECT * FROM clans WHERE id=?", (cid,)).fetchone()
            con.execute("UPDATE players SET clan_id=0 WHERE user_id=?", (uid,))
            if c and c["owner_id"] == uid:
                heir = con.execute("SELECT user_id FROM players WHERE clan_id=? ORDER BY trophies DESC, user_id LIMIT 1",
                                   (cid,)).fetchone()
                if heir:
                    con.execute("UPDATE clans SET owner_id=? WHERE id=?", (heir["user_id"], cid))
                    notify.append((heir["user_id"], f"👑 رهبر قبیله «{c['name']}» رفت و تو رهبر جدید شدی."))
                else:
                    con.execute("DELETE FROM clans WHERE id=?", (cid,))
        return R("🚪 از قبیله خارج شدی.", notify)

    def clan_top(self, limit=10):
        rows = self.db.all(
            "SELECT c.id AS id, c.name AS name, COUNT(p.user_id) AS n, COALESCE(SUM(p.trophies),0) AS t "
            "FROM clans c JOIN players p ON p.clan_id=c.id GROUP BY c.id ORDER BY t DESC, c.id LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def clan_text(self, uid):
        p = self.player(uid)
        top = self.clan_top()
        board = "\n".join(f"{i + 1}. {c['name']} (#{c['id']}) — {fmt(c['t'])}🏆 | {c['n']}/{CLAN_MAX} عضو"
                           for i, c in enumerate(top)) or "هنوز قبیله‌ای نیست؛ اولین نفر باش!"
        rewards = "، ".join(f"{x}💎" for x in CLAN_SEASON_REWARDS)
        if not p["clan_id"]:
            return (f"🏰 قبیله‌ها\nساخت: /clan create نام ({CLAN_COST}🪙، سطح {CLAN_MIN_LEVEL}+)\n"
                    f"عضویت: /clan join شماره | خروج: /clan leave\n"
                    f"جایزه آخر فصل برای اعضای ۳ قبیله برتر: {rewards} الماس برای هر نفر\n\n🏆 برترین قبیله‌ها\n{board}"), top
        with self.db.reader() as con:
            c = con.execute("SELECT * FROM clans WHERE id=?", (p["clan_id"],)).fetchone()
            mem = con.execute("SELECT user_id,name,trophies FROM players WHERE clan_id=? ORDER BY trophies DESC",
                              (p["clan_id"],)).fetchall()
        lines = [f"{'👑' if m['user_id'] == c['owner_id'] else '•'} {m['name']} — {fmt(m['trophies'])}🏆" for m in mem]
        total = sum(m["trophies"] for m in mem)
        return (f"🏰 قبیله «{c['name']}» (#{c['id']})\nمجموع جام: {fmt(total)}🏆 | {len(mem)}/{CLAN_MAX} عضو\n"
                f"جایزه فصل ۳ قبیله برتر: {rewards} الماس برای هر عضو\n\n" + "\n".join(lines)
                + f"\n\n🏆 برترین قبیله‌ها\n{board}"), []

    # ---------- رتبه‌بندی و فصل ----------
    def season_id(self):
        # شنبه + ۲ روز = دوشنبه؛ پس هفته ایرانی با تقویم ISO هم‌تراز می‌شود
        y, w, _ = (self.today() + timedelta(days=2)).isocalendar()
        return f"{y}-W{w:02d}"

    def season_left(self):
        d = datetime.fromtimestamp(self.now() + TZ_OFFSET, timezone.utc)
        days = (5 - d.weekday()) % 7 or 7  # تا شنبه بعد
        nxt = (d + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        return int((nxt - d).total_seconds())

    def leaderboard(self, uid):
        top = self.db.all("SELECT user_id,name,trophies,level FROM players "
                          "ORDER BY trophies DESC, level DESC, user_id LIMIT 10")
        me = self.player(uid)
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"🏆 رتبه‌بندی فصل (پایان فصل: {fmt_dur(self.season_left())} دیگر)\n"
                 f"جایزه ۱۰ نفر برتر: " + "، ".join(f"{x}💎" for x in SEASON_REWARDS[:3]) + f" و ... (حداقل {SEASON_MIN_ATTACKS} حمله در هفته لازم است)\n"]
        for i, r in enumerate(top):
            mark = " ← تو" if r["user_id"] == uid else ""
            lines.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {r['name']} — {fmt(r['trophies'])}🏆 (سطح {r['level']}){mark}")
        if all(r["user_id"] != uid for r in top):
            rank = self.db.one("SELECT COUNT(*)+1 FROM players WHERE trophies>?", (me["trophies"],))[0]
            lines.append(f"\nرتبه تو: #{fmt(rank)} با {fmt(me['trophies'])}🏆")
        return "\n".join(lines)

    def season_rollover(self):
        sid, out = self.season_id(), []
        with self.db.transaction() as con:
            row = con.execute("SELECT value FROM meta WHERE key='season'").fetchone()
            if row is None:
                con.execute("INSERT INTO meta(key,value) VALUES('season',?)", (sid,))
                return out
            if row["value"] == sid:
                return out
            cand = con.execute(
                "SELECT p.user_id AS user_id, p.name AS name, p.trophies AS trophies FROM players p "
                "WHERE p.banned=0 AND p.trophies>? AND (SELECT COUNT(*) FROM attacks a WHERE a.attacker_id=p.user_id "
                "AND a.created_at>?) >= ? ORDER BY p.trophies DESC, p.level DESC, p.user_id LIMIT 10",
                (START_TROPHIES, self.now() - 7 * 86400, SEASON_MIN_ATTACKS)).fetchall()
            for i, r in enumerate(cand):
                reward = SEASON_REWARDS[i]
                con.execute("UPDATE players SET diamonds=diamonds+? WHERE user_id=?", (reward, r["user_id"]))
                self._tx(con, r["user_id"], "earn", "diamonds", reward, f"جایزه فصل رتبه {i + 1}")
                out.append((r["user_id"], f"🏆 فصل تمام شد! رتبه {i + 1} شدی و {reward}💎 گرفتی."))
            clans = con.execute(
                "SELECT c.id AS id, c.name AS name FROM clans c JOIN players p ON p.clan_id=c.id "
                "GROUP BY c.id ORDER BY SUM(p.trophies) DESC, c.id LIMIT 3").fetchall()
            for i, c in enumerate(clans):
                for m in con.execute("SELECT user_id FROM players WHERE clan_id=?", (c["id"],)).fetchall():
                    con.execute("UPDATE players SET diamonds=diamonds+? WHERE user_id=?",
                                (CLAN_SEASON_REWARDS[i], m["user_id"]))
                    self._tx(con, m["user_id"], "earn", "diamonds", CLAN_SEASON_REWARDS[i], f"جایزه فصل قبیله {i + 1}")
                    out.append((m["user_id"], f"🏰 قبیله «{c['name']}» رتبه {i + 1} فصل شد! +{CLAN_SEASON_REWARDS[i]}💎"))
            con.execute("UPDATE players SET trophies = ? + CAST((trophies - ?) / 2 AS INTEGER)",
                        (START_TROPHIES, START_TROPHIES))
            con.execute("UPDATE meta SET value=? WHERE key='season'", (sid,))
        return out

    # ---------- فروشگاه ----------
    def shop_text(self, uid):
        p = self.player(uid)
        return (f"💎 فروشگاه — الماس تو: {p['diamonds']}\n\n"
                f"🔰 سپر ۸ ساعته: {SHIELDS['8'][1]}💎\n🔰 سپر ۲۴ ساعته: {SHIELDS['24'][1]}💎\n\n"
                "الماس از پاداش روز هفتم، ارتقای هر ۵ سطح و جایزه فصل به دست می‌آید.\n"
                "سپر تا وقتی خودت حمله نکنی حفظ می‌شود (حمله‌کردن سپرت را می‌شکند).")

    def buy_shield(self, uid, key):
        if key not in SHIELDS:
            raise GameError("گزینه نامعتبر است.")
        secs, price = SHIELDS[key]
        now = self.now()
        with self.db.transaction() as con:
            p = self._act(con, uid, now)
            if p["diamonds"] < price:
                raise GameError("الماس کافی نداری.")
            cur = max(now, p["shield_until"])
            if cur + secs - now > MAX_SHIELD:
                raise GameError("مجموع سپر نمی‌تواند از ۴۸ ساعت بیشتر شود.")
            con.execute("UPDATE players SET diamonds=diamonds-?, shield_until=? WHERE user_id=?",
                        (price, cur + secs, uid))
            self._tx(con, uid, "spend", "diamonds", -price, f"سپر {key} ساعته")
        return R(f"🔰 سپر فعال شد: {fmt_dur(cur + secs - now)} مانده.")

    # ---------- مدیریت ----------
    def admin_give(self, admin_id, target, cur, amount):
        if cur not in ICON:
            raise GameError("ارز نامعتبر: gold diamonds iron wood food")
        if amount == 0 or abs(amount) > 10**9:
            raise GameError("مقدار نامعتبر است.")
        with self.db.transaction() as con:
            t = self._p(con, target)
            if t[cur] + amount < 0:
                raise GameError("موجودی بازیکن منفی می‌شود.")
            con.execute(f"UPDATE players SET {cur}={cur}+? WHERE user_id=?", (amount, target))
            self._tx(con, target, "admin", cur, amount, f"توسط ادمین {admin_id}")
        return R(f"✅ {amount:+,} {NAME_FA[cur]} برای {t['name']} ثبت شد.",
                 [(target, f"🎁 ادمین {amount:+,} {NAME_FA[cur]} به حساب تو اضافه کرد.")] if amount > 0 else [])

    def set_ban(self, admin_id, target, flag):
        with self.db.transaction() as con:
            t = self._p(con, target)
            con.execute("UPDATE players SET banned=? WHERE user_id=?", (1 if flag else 0, target))
            self._tx(con, target, "admin", "ban", 1 if flag else 0, f"توسط ادمین {admin_id}")
        (self.banned.add if flag else self.banned.discard)(target)
        return R(f"{'🚫 بن شد' if flag else '✅ آزاد شد'}: {t['name']} ({target})")

    def user_info(self, target):
        p = self.player(target)
        return (f"👤 {p['name']} (@{p['username'] or '-'}) id={target}\nسطح {p['level']} | جام {p['trophies']} | "
                f"🪙{fmt(p['gold'])} 💎{p['diamonds']} | سرباز {p['troops']}\nحمله {p['wins']}/{p['losses']} | "
                f"قبیله {p['clan_id'] or '-'} | بن: {'بله' if p['banned'] else 'خیر'}")

    def user_ids(self, days=30):
        return [r["user_id"] for r in self.db.all(
            "SELECT user_id FROM players WHERE banned=0 AND last_active>?", (self.now() - days * 86400,))]

    def stats(self):
        now = self.now()

        def q(sql, args=()):
            return self.db.one(sql, args)[0]

        return (f"📊 بازیکنان: {q('SELECT COUNT(*) FROM players')} | فعال ۲۴ساعت: "
                f"{q('SELECT COUNT(*) FROM players WHERE last_active>?', (now - 86400,))}\n"
                f"⚔️ حمله ۲۴ساعت: {q('SELECT COUNT(*) FROM attacks WHERE created_at>?', (now - 86400,))}\n"
                f"🪙 مجموع طلا: {fmt(q('SELECT COALESCE(SUM(gold),0) FROM players'))}\n"
                f"🏪 آگهی فعال: {q(ACTIVE_LISTINGS_SQL)}")

    def cleanup(self):
        now = self.now()
        with self.db.transaction() as con:
            con.execute("DELETE FROM scouts WHERE expires_at<?", (now,))
            con.execute("DELETE FROM attacks WHERE created_at<?", (now - 30 * 86400,))
            con.execute("DELETE FROM transactions WHERE created_at < datetime('now','-60 days')")


# ════════════════════════════ تست‌های داخلی ════════════════════════════
class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class _FixedRng(random.Random):
    def uniform(self, a, b):
        return (a + b) / 2

    def randint(self, a, b):
        return a

    def sample(self, pop, k):
        return list(pop)[:k]


BASE_T = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp()


class EngineTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self._dir.name, "t.db"))
        self.clock = _Clock(BASE_T)
        self.g = Game(self.db, rng=_FixedRng(), clock=self.clock)
        for i in (1, 2):
            self.g.register(i, f"P{i}")

    def tearDown(self):
        self._dir.cleanup()

    def set(self, uid, **cols):
        with self.db.transaction() as con:
            con.execute(f"UPDATE players SET {', '.join(k + '=?' for k in cols)} WHERE user_id=?",
                        (*cols.values(), uid))

    def raid_ready(self):
        self.clock.advance(13 * 3600)
        self.set(1, troops=60)
        self.set(2, troops=20, gold=2000)

    def test_register_and_profile(self):
        self.assertFalse(self.g.register(1, "X"))
        self.assertIn("X", self.g.profile_text(1))
        with self.assertRaises(GameError):
            self.g.profile_text(999)

    def test_daily_streak(self):
        self.g.daily(1)
        with self.assertRaises(GameError):
            self.g.daily(1)
        self.clock.advance(86400)
        self.assertIn("2", self.g.daily(1).text)
        self.clock.advance(3 * 86400)
        self.assertEqual(self.db.one("SELECT streak FROM daily_claims WHERE user_id=1")[0], 2)
        self.g.daily(1)
        self.assertEqual(self.db.one("SELECT streak FROM daily_claims WHERE user_id=1")[0], 1)

    def test_collect_and_cap(self):
        with self.assertRaises(GameError):
            self.g.collect(1)
        self.clock.advance(2 * 3600)
        before = self.g.player(1)
        self.g.collect(1)
        after = self.g.player(1)
        self.assertEqual(after["food"] - before["food"], 40)
        self.clock.advance(30 * 3600)
        self.g.collect(1)
        self.assertEqual(self.g.player(1)["food"] - after["food"], 20 * STORAGE_HOURS)

    def test_upgrade_and_train(self):
        self.set(1, gold=5000, wood=500, iron=500, food=500)
        self.g.upgrade(1, "barracks")
        self.assertEqual(self.g.player(1)["barracks_lvl"], 2)
        with self.assertRaises(GameError):
            self.g.train(1, 500)           # بیش از ظرفیت
        self.g.train(1, 30)
        self.assertEqual(self.g.player(1)["troops"], 50)
        self.set(1, gold=0)
        with self.assertRaises(GameError):
            self.g.upgrade(1, "wall")

    def test_attack_win_loot_and_shield(self):
        self.raid_ready()
        b1, b2 = self.g.player(1), self.g.player(2)
        r = self.g.attack(1, 2, "flank")
        a1, a2 = self.g.player(1), self.g.player(2)
        self.assertIn("پیروزی", r.text)
        self.assertEqual(a1["gold"] - b1["gold"], 540 + QUESTS["attack"][1])  # غنیمت + ماموریت
        self.assertEqual(b2["gold"] - a2["gold"], 540)
        self.assertEqual(a1["trophies"], 1012)
        self.assertEqual(a2["trophies"], 994)
        self.assertEqual(a1["energy"], ENERGY_MAX - 1)
        self.assertEqual(r.notify[0][0], 2)
        with self.assertRaises(GameError):
            self.g.attack(1, 2, "flank")   # حریف زیر سپر است

    def test_cooldown_and_energy(self):
        self.raid_ready()
        self.g.attack(1, 2, "flank")
        self.set(2, shield_until=0)
        with self.assertRaises(GameError):
            self.g.attack(1, 2, "flank")   # کولداون
        self.set(1, energy=0, energy_ts=self.clock.t)
        self.clock.advance(ATTACK_COOLDOWN + 1)
        self.set(2, shield_until=0, troops=40)
        self.set(1, energy=0, energy_ts=self.clock.t)
        with self.assertRaises(GameError):
            self.g.attack(1, 2, "flank")   # بدون انرژی
        self.clock.advance(ENERGY_REGEN)
        self.g.attack(1, 2, "flank")

    def test_matchup_changes_outcome(self):
        self.raid_ready()
        self.set(1, troops=20)
        self.set(2, troops=20, stance="wall")
        self.assertIn("شکست", self.g.attack(1, 2, "assault").text)  # یورش در برابر دیوار ضعیف است

    def test_revenge_once(self):
        self.raid_ready()
        self.g.attack(1, 2, "flank")
        self.g.attack(2, 1, "assault", revenge=True)
        with self.assertRaises(GameError):
            self.g.attack(2, 1, "assault", revenge=True)

    def test_weak_target_no_trophies(self):
        self.clock.advance(13 * 3600)
        self.set(1, troops=100)
        self.set(2, troops=5, gold=2000)
        self.g.attack(1, 2, "flank")
        self.assertEqual(self.g.player(1)["trophies"], START_TROPHIES)

    def test_targets_and_scout(self):
        self.clock.advance(13 * 3600)
        self.assertEqual([t["id"] for t in self.g.find_targets(1)], [2])
        self.assertIn("آرایش", self.g.scout(1, 2).text)
        with self.assertRaises(GameError):
            self.g.scout(1, 2)
        self.assertEqual(self.g.describe_target(1, 2)["scout"]["troops"], 20)

    def test_market(self):
        for i in (1, 2):
            self.set(i, level=3, gold=1000)
        with self.assertRaises(GameError):
            self.g.create_listing(1, "iron", 5, 1)      # قیمت خارج از بازه
        with self.assertRaises(GameError):
            self.g.create_listing(1, "iron", 5, 500)
        self.set(1, iron=100)
        self.g.create_listing(1, "iron", 10, 12)
        s_before = self.g.player(1)["gold"]
        self.g.buy_listing(2, 1, 4)
        self.assertEqual(self.g.player(1)["gold"] - s_before, 48)
        self.assertEqual(self.g.player(2)["gold"], 1000 - 48 - 2)
        self.assertEqual(self.db.one("SELECT quantity FROM listings WHERE id=1")[0], 6)
        iron = self.g.player(1)["iron"]
        self.g.cancel_listing(1, 1)
        self.assertEqual(self.g.player(1)["iron"], iron + 6)
        for _ in range(MARKET_MAX_LISTINGS):
            self.g.create_listing(1, "iron", 1, 12)
        with self.assertRaises(GameError):
            self.g.create_listing(1, "iron", 1, 12)

    def test_listing_expiry(self):
        self.set(1, level=3, iron=50)
        self.g.create_listing(1, "iron", 10, 12)
        self.clock.advance(MARKET_TTL + 1)
        out = self.g.expire_listings()
        self.assertEqual(len(out), 1)
        self.assertEqual(self.g.player(1)["iron"], 50)

    def test_concurrent_buy_only_one_succeeds(self):
        self.set(1, level=3, iron=100)
        self.g.create_listing(1, "iron", 10, 10)
        for i in range(3, 9):
            self.g.register(i, f"P{i}")
            self.set(i, level=3, gold=1000)
        results = []

        def buy(uid):
            try:
                self.g.buy_listing(uid, 1)
                results.append("ok")
            except GameError:
                results.append("fail")

        threads = [threading.Thread(target=buy, args=(i,)) for i in range(3, 9)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1)

    def test_pve_limit(self):
        for _ in range(PVE_DAILY_LIMIT):
            self.g.pve(1)
        with self.assertRaises(GameError):
            self.g.pve(1)
        self.clock.advance(86400)
        self.g.pve(1)

    def test_shield_shop_and_season(self):
        self.g.buy_shield(1, "8")
        self.set(1, diamonds=100)
        self.g.buy_shield(1, "24")
        with self.assertRaises(GameError):
            self.g.buy_shield(1, "24")      # بیش از ۴۸ ساعت
        self.set(2, trophies=1400)
        self.db_meta("2000-W01")
        self.assertEqual(self.g.season_rollover(), [])      # بدون حمله ، جایزه‌ای نیست
        self.db_meta("2000-W01")
        with self.db.transaction() as con:
            for _ in range(SEASON_MIN_ATTACKS):
                con.execute("INSERT INTO attacks(attacker_id,defender_id,attacker_won,created_at) VALUES(2,1,1,?)",
                            (self.clock.t,))
        notes = self.g.season_rollover()
        self.assertEqual(notes[0][0], 2)
        self.assertEqual(self.g.player(2)["diamonds"], START["diamonds"] + SEASON_REWARDS[0])
        self.assertEqual(self.g.player(2)["trophies"], 1100)   # ۱۴۰۰ → دوبار نصف‌شدن (هر دو rollover)
        self.assertIn("P2", self.g.leaderboard(1))

    def db_meta(self, value):
        with self.db.transaction() as con:
            con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('season',?)", (value,))

    def test_admin_and_stats(self):
        self.g.admin_give(99, 1, "gold", 100)
        with self.assertRaises(GameError):
            self.g.admin_give(99, 1, "gold", -10**8)
        self.assertIn("بازیکنان", self.g.stats())

    def test_backup_and_cleanup(self):
        self.db.backup()
        self.assertTrue(os.path.exists(self.db.path + ".bak"))
        self.g.cleanup()

    def test_daily_uses_tehran_midnight(self):
        self.clock.t = datetime(2026, 12, 1, 20, 20, tzinfo=timezone.utc).timestamp()  # ۲۳:۵۰ تهران
        self.g.daily(1)
        with self.assertRaises(GameError):
            self.g.daily(1)
        self.clock.advance(20 * 60)                                                     # ۰۰:۱۰ تهران، روز بعد
        self.assertIn("2", self.g.daily(1).text)

    def test_quests_reward_once(self):
        self.clock.advance(2 * 3600)
        g0 = self.g.player(1)["gold"]
        r = self.g.collect(1)
        self.assertIn("ماموریت", r.text)
        self.clock.advance(2 * 3600)
        self.assertNotIn("ماموریت", self.g.collect(1).text)
        self.assertGreater(self.g.player(1)["gold"], g0 + QUESTS["collect"][1])
        self.assertIn("ماموریت بعدی", self.g.profile_text(1))
        self.assertIn("✅", self.g.quests_text(1))

    def test_per_target_daily_cap(self):
        self.raid_ready()
        for _ in range(MAX_HITS_PER_TARGET_DAY):
            self.g.attack(1, 2, "flank")
            self.set(2, shield_until=0)
            self.clock.advance(ATTACK_COOLDOWN + 1)
            self.set(1, energy=ENERGY_MAX, energy_ts=self.clock.t)
        self.set(1, last_active=self.clock.t)
        with self.assertRaises(GameError) as cm:
            self.g.attack(1, 2, "flank")
        self.assertIn("سقف", str(cm.exception))

    def test_ban(self):
        self.clock.advance(13 * 3600)
        self.g.set_ban(99, 2, True)
        self.assertTrue(self.g.is_banned(2))
        self.assertEqual(self.g.find_targets(1), [])
        with self.assertRaises(GameError):
            self.g.attack(1, 2, "flank")
        self.g.set_ban(99, 2, False)
        self.assertFalse(self.g.is_banned(2))
        self.assertEqual(len(self.g.find_targets(1)), 1)

    def test_clans(self):
        for i in (1, 2):
            self.set(i, level=3, gold=1000)
        with self.assertRaises(GameError):
            self.g.create_clan(1, "ab")
        self.g.create_clan(1, "Shadows")
        with self.assertRaises(GameError):
            self.g.create_clan(2, "shadows")                 # نام تکراری
        self.g.join_clan(2, 1)
        with self.assertRaises(GameError):
            self.g.join_clan(2, 1)
        self.clock.advance(13 * 3600)
        self.set(1, troops=60)
        self.assertEqual(self.g.find_targets(1), [])         # هم‌قبیله هدف نیست
        with self.assertRaises(GameError):
            self.g.attack(1, 2, "flank")
        self.assertIn("Shadows", self.g.clan_text(1)[0])
        self.assertEqual(self.g.clan_top()[0]["n"], 2)
        self.g.leave_clan(1)                                  # رهبر می‌رود، جانشین انتخاب می‌شود
        self.assertEqual(self.db.one("SELECT owner_id FROM clans WHERE id=1")[0], 2)
        self.g.leave_clan(2)
        self.assertIsNone(self.db.one("SELECT id FROM clans WHERE id=1"))

    def test_clan_season_rewards(self):
        for i in (1, 2):
            self.set(i, level=3, gold=1000)
        self.g.create_clan(1, "Shadows")
        self.g.join_clan(2, 1)
        self.set(1, trophies=1300)
        self.db_meta("2000-W01")
        before = self.g.player(2)["diamonds"]
        self.g.season_rollover()
        self.assertGreaterEqual(self.g.player(2)["diamonds"], before + CLAN_SEASON_REWARDS[0])

    def test_old_database_migrates(self):
        path = os.path.join(self._dir.name, "old.db")
        con = sqlite3.connect(path)
        con.executescript("CREATE TABLE players(user_id INTEGER PRIMARY KEY, username TEXT, name TEXT NOT NULL,"
                          "level INTEGER NOT NULL DEFAULT 1, xp INTEGER NOT NULL DEFAULT 0, gold INTEGER NOT NULL DEFAULT 0,"
                          "diamonds INTEGER NOT NULL DEFAULT 0, iron INTEGER NOT NULL DEFAULT 0, wood INTEGER NOT NULL DEFAULT 0,"
                          "food INTEGER NOT NULL DEFAULT 0, troops INTEGER NOT NULL DEFAULT 0);"
                          "INSERT INTO players(user_id,name,gold,troops) VALUES(7,'Old',300,15);"
                          "CREATE TABLE daily_claims(user_id INTEGER PRIMARY KEY, claimed_on TEXT NOT NULL);"
                          "INSERT INTO daily_claims VALUES(7,'2026-11-30');"
                          "CREATE TABLE listings(id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER, item TEXT,"
                          "quantity INTEGER, price_each INTEGER, status TEXT DEFAULT 'active', created_at TEXT);")
        con.close()
        g = Game(Database(path), clock=self.clock)
        self.assertEqual(g.player(7)["troops"], 15)
        self.assertEqual(g.player(7)["farm_lvl"], 1)
        self.assertIn("Old", g.profile_text(7))
        self.assertIn("🎁", g.daily(7).text)             # daily_claims قدیمی هم کار می‌کند


if __name__ == "__main__":
    unittest.main(verbosity=2)
