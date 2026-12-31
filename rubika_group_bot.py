# -*- coding: utf-8 -*-
"""ربات مدیریت گروه روبیکا v5 — رابط کاملاً شیشه‌ای (Bot API v3)
متغیرهای محیطی:
  RUBIKA_TOKEN      (لازم)   توکن ربات
  BUILDER_PASSWORD  (اختیاری) رمز فعال‌سازی پنل سازنده؛ یک‌بار در پیوی ربات فرستاده می‌شود
  BUILDER_IDS       (اختیاری) شناسه‌ی روبیکای سازنده‌ها، جداشده با کاما
  GITHUB_TOKEN      (اختیاری) ذخیره‌ی دائمی تنظیمات در گیست خصوصی
  DEBUG=1           چاپ آپدیت‌ها و رویدادها برای عیب‌یابی
نکته: API رسمی روبیکا مالک/مدیر گروه را به ربات نمی‌دهد؛ مالک‌ها را سازنده از پنل خودش تعیین می‌کند.
"""
import copy, hashlib, hmac, json, os, random, re, signal, threading, time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
import chat_data

TOKEN = os.getenv("RUBIKA_TOKEN", "").strip()
API = f"https://botapi.rubika.ir/v3/{TOKEN}/"
DB_FILE, GIST_FILE = "bot_data.json", "rubika_bot_data.json"
GH = os.getenv("GITHUB_TOKEN", "").strip()
DEBUG = os.getenv("DEBUG", "") == "1"
BUILDER_PASSWORD = os.getenv("BUILDER_PASSWORD", "")          # رمز فعال‌سازی سازنده (فقط در متغیر محیطی؛ هرگز در فایل/دیتابیس)
AI_API_URL = os.getenv("AI_API_URL", "")        # اختیاری: آدرس کامل chat/completions (سازگار با OpenAI)
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "default")
BUILDER_IDS = {x for x in os.getenv("BUILDER_IDS", "").replace(" ", "").split(",") if x}   # شناسه‌ی روبیکای سازنده‌ها (اختیاری)

LOCKS = {"link": "لینک", "mention": "آیدی", "forward": "فوروارد", "photo": "عکس",
         "video": "فیلم", "voice": "صدا", "gif": "گیف", "file": "فایل",
         "sticker": "استیکر", "location": "موقعیت", "contact": "مخاطب",
         "poll": "نظرسنجی", "english": "انگلیسی", "persian": "فارسی",
         "reply": "ریپلای", "phone": "شماره تلفن", "hashtag": "هشتگ",
         "edit": "ویرایش پیام", "all": "کل گروه"}
DEFAULT = {"name": "گروه", "active": True, "locks": [], "words": [], "replies": {}, "allow": [],
           "rules": "هنوز قانونی ثبت نشده است.", "max_warns": 3, "flood": 6,
           "max_len": 0, "dupe": 3, "night": {"on": False, "from": 0, "to": 6},
           "timers": [], "admins": [], "owner_ids": [], "vips": [], "muted": {}, "warns": {},
           "banned": [], "stats": {"messages": 0, "deleted": 0, "banned": 0},
           "off": [], "msgs": {}, "log": "", "force": [], "game": False, "pl": {}, "tod": {"truth": [], "dare": []}, "xp_on": True, "xp_cap": 200, "game_cap": 300, "game_mult": 100, "warn_days": 7, "punish": "ban", "slow": 0, "probation": 0, "smart": False, "welcome": "",
           "clean_cmds": False, "raid_n": 6, "lock_until": 0, "users": {}, "daily_on": False,
           "daily": {"d": "", "base": {"messages": 0, "deleted": 0, "banned": 0}}}
FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# ---------- ذخیره‌سازی (فایل + Gist اختیاری) ----------
_gist = {"id": None, "hash": "", "t": 0.0}

def _gh(method, path, **kw):
    try:
        return requests.request(method, "https://api.github.com" + path, timeout=20, **kw,
                                headers={"Authorization": "Bearer " + GH, "Accept": "application/vnd.github+json"})
    except requests.RequestException as e:
        print("خطای GitHub:", type(e).__name__)

def load():
    if GH:
        r = _gh("GET", "/gists?per_page=100")
        if r is None or not r.ok:   # با داده‌ی خالی شروع نکن، وگرنه اطلاعات قبلی بازنویسی می‌شود
            raise SystemExit(f"اتصال به GitHub ناموفق ({getattr(r, 'status_code', '-')}). توکن و دسترسی gist را بررسی کنید.")
        for g in r.json():
            if GIST_FILE in g.get("files", {}):
                _gist["id"] = g["id"]
                try:
                    f = _gh("GET", "/gists/" + g["id"]).json()["files"][GIST_FILE]
                    c = requests.get(f["raw_url"], timeout=20).text if f.get("truncated") else f["content"]
                    return json.loads(c)
                except (AttributeError, ValueError, KeyError, requests.RequestException):
                    raise SystemExit("خواندن داده از Gist ناموفق بود؛ برای حفظ اطلاعات، ربات اجرا نشد.")
    try:
        with open(DB_FILE, encoding="utf-8") as f: return json.load(f)
    except (FileNotFoundError, ValueError):
        return {"groups": {}, "offset": None}

db = load()
BOT_DEFAULT = {"off": [], "defaults": {}, "maint": False, "builders": {}, "errors": [], "audit": [], "pending": [], "msgs": {}, "timers": [],
               "default_access": "none", "default_grants": [], "pending_access": [],
               "prices": {"game": 50000, "ownmsgs": 20000, "force": 20000}, "orders": [], "order_seq": 0, "pay_info": "", "badwords": []}
db.setdefault("bot", {})
for _k, _v in BOT_DEFAULT.items(): db["bot"].setdefault(_k, copy.deepcopy(_v))
START_TS = time.time()

GRANTS = [("game", "🎮 بازی و امتیاز"), ("assistant", "🤖 دستیار گفت‌وگو"), ("replies", "💬 پاسخ خودکار"), ("force", "🔗 عضویت اجباری"),
          ("timers", "⏰ پیام زمان‌بندی"), ("report", "🚨 گزارش اعضا"), ("gban", "🌍 بن سراسری"), ("smart", "🧠 اسپم هوشمند"),
          ("ownmsgs", "✍️ پیام اخطار اختصاصی")]
GRANT_KEYS = tuple(k for k, _ in GRANTS if k != "game")   # فقط سازنده این‌ها را به گروه می‌دهد (بازی با g["game"] کنترل می‌شود)

def fon(g, key):
    """قابلیت فعال است؟ سازنده می‌تواند سراسری یا برای یک گروه غیرفعالش کند؛ قابلیت‌های «دسترسی» فقط با اجازه‌ی سازنده."""
    if key in db["bot"]["off"] or key in (g or {}).get("off", []): return False
    return not (g and key in GRANT_KEYS and key not in g.get("grants", []))

def is_builder(uid): return uid in BUILDER_IDS or uid in db["bot"]["builders"]

def err_log(kind_, msg):
    L = db["bot"]["errors"]
    L.append([int(time.time()), kind_, str(msg)[:120]])
    del L[:-40]

def audit(uid, text):
    L = db["bot"]["audit"]
    L.append([int(time.time()), uid[-6:], text[:100]])
    del L[:-60]
BOT_ID = ""
senders = defaultdict(lambda: deque(maxlen=500))
flood, last_text, kinds, states, roles, later = defaultdict(deque), {}, {}, {}, {}, []
last_sent, raid_ev = {}, defaultdict(deque)
join_cache, force_note, force_warn = {}, {}, {}
games, game_last, cmd_last, tod, gwait = {}, {}, {}, {}, {}
pwait, pw_fail = {}, {}
bot_msgs = defaultdict(lambda: deque(maxlen=200))   # شناسه‌ی پیام‌های خود ربات (برای ریپلای به دستیار)
snips = defaultdict(dict)   # آخرین پیام هر کاربر (فقط در حافظه، ۲۴ حرف) برای انتخاب کاربر در دکمه‌ها

def save(force=False):
    s = json.dumps(db, ensure_ascii=False)
    with open(DB_FILE + ".tmp", "w", encoding="utf-8") as f: f.write(s)
    os.replace(DB_FILE + ".tmp", DB_FILE)
    if not GH: return
    h = hashlib.md5(s.encode()).hexdigest()
    if h == _gist["hash"] or (not force and time.time() - _gist["t"] < 60): return
    _gist["t"] = time.time()
    body = {"files": {GIST_FILE: {"content": s}}}
    if _gist["id"]: r = _gh("PATCH", "/gists/" + _gist["id"], json=body)
    else:
        r = _gh("POST", "/gists", json={**body, "description": "Rubika group bot data", "public": False})
        if r is not None and r.ok: _gist["id"] = r.json()["id"]
    if r is not None and r.ok: _gist["hash"] = h
    elif r is not None: print("ذخیره در Gist ناموفق:", r.status_code)

# ---------- ارتباط با API ----------
def api(method, **data):
    api.err = ""
    try:
        r = requests.post(API + method, json=data, timeout=20).json()
    except (requests.RequestException, ValueError) as e:
        api.err = type(e).__name__
        print("خطای ارتباط:", method, api.err)
        return None
    if r.get("status") != "OK":
        api.err = str(r.get("status") or r.get("message") or r)[:80]
        if method not in ("getChatAdministrators", "getChatMember", "getChatMemberCount", "getChat", "pinChatMessage", "unpinChatMessage"):
            err_log("اتصال", f"{method}: {api.err}")
        if DEBUG: print("خطای API:", method, r)
        return None
    return r.get("data") or {}
api.err = ""

def ikb(rows):
    return {"rows": [{"buttons": [{"id": i, "type": "Simple", "button_text": t} for i, t in row]} for row in rows]}

def edit_msg(chat, mid, text=None, rows=None):
    """ویرایش متن و/یا دکمه‌های شیشه‌ای یک پیام (editMessageText / editMessageKeypad)."""
    ok = True
    if text is not None: ok = api("editMessageText", chat_id=chat, message_id=mid, text=text) is not None
    if rows is not None: ok = (api("editMessageKeypad", chat_id=chat, message_id=mid, inline_keypad=ikb(rows)) is not None) and ok
    return ok

def send(chat, text, reply=None, keypad=None, inline=None):
    data = {"chat_id": chat, "text": text}
    if reply: data["reply_to_message_id"] = reply
    if inline: data["inline_keypad"] = ikb(inline)
    if keypad:
        rows = [{"buttons": [{"id": i, "type": "Simple", "button_text": t} for i, t in row]} for row in keypad]
        data.update(chat_keypad_type="New", chat_keypad={"rows": rows, "resize_keyboard": True})
    r = api("sendMessage", **data)
    if r and r.get("message_id") and chat[:1] == "g": bot_msgs[chat].append(str(r["message_id"]))
    return r

def notice(chat, text, reply=None, secs=20, inline=None):
    """پیام موقت: بعد از چند ثانیه خودش حذف می‌شود تا گروه شلوغ نشود."""
    r = send(chat, text, reply=reply, inline=inline)
    if r and r.get("message_id"): later.append((time.time() + secs, chat, r["message_id"]))
    return r

def delete(chat, mid):
    return api("deleteMessage", chat_id=chat, message_id=mid) is not None

def group(chat):
    new = chat not in db["groups"]
    g = db["groups"].setdefault(chat, {})
    for k, v in DEFAULT.items(): g.setdefault(k, copy.deepcopy(v))
    if new:
        for k, v in db["bot"]["defaults"].items():
            if k in DEFAULT and type(v) is type(DEFAULT[k]): g[k] = copy.deepcopy(v)
    if "access" not in g: g["access"] = db["bot"]["default_access"] if new else "full"
    if "grants" not in g:
        dg = db["bot"]["default_grants"]
        g["grants"] = [k for k in dg if k != "game"] if new else list(GRANT_KEYS)
        if new: g["game"] = "game" in dg
    if g["name"] == "گروه": g["name"] = chat[-6:]
    return g

def kind(chat):
    if chat[:1] in ("b", "u"): return "pv"
    if chat[:1] == "g": return "group"
    if chat not in kinds:
        t = ((api("getChat", chat_id=chat) or {}).get("chat") or {}).get("chat_type", "")
        kinds[chat] = "group" if t == "Group" else "pv" if t in ("User", "Bot") else "other"
    return kinds[chat]

# ---------- تشخیص خودکار نقش‌ها: مالک / مدیر / عضو ----------
ROLE_WORDS = {"creator": "owner", "owner": "owner", "administrator": "admin", "admin": "admin", "member": "member"}
STATUS_KEYS = ("status", "role", "member_status", "chat_member_status", "member_type", "type")
UID = re.compile(r"u0[0-9A-Za-z]{20,}")

def find_status(o):
    if isinstance(o, dict):
        for k in STATUS_KEYS:
            v = ROLE_WORDS.get(str(o.get(k, "")).lower())
            if v: return v
        o = list(o.values())
    if isinstance(o, list):
        for x in o:
            r = find_status(x) if isinstance(x, (dict, list)) else None
            if r: return r

def parse_members(data):
    """از پاسخ getChatAdministrators (با هر ساختار محتمل) {آیدی: نقش} می‌سازد."""
    out = {}
    def ids_of(d):
        ids = [v for v in d.values() if isinstance(v, str) and UID.fullmatch(v)]
        for v in d.values():
            if isinstance(v, dict): ids += [x for x in v.values() if isinstance(x, str) and UID.fullmatch(x)]
        return ids
    def walk(o):
        if isinstance(o, list):
            for x in o: walk(x)
        elif isinstance(o, dict):
            ids = ids_of(o)
            if ids: out.setdefault(ids[0], find_status(o) or "admin")
            for v in o.values(): walk(v)
    walk(data)
    out.pop(BOT_ID, None)
    return out

def refresh(chat, force=False):
    R = roles.setdefault(chat, {"t": 0, "map": {}, "u": {}, "dead": 0})
    if force or time.time() - R["t"] > (300 if R["map"] else 600):
        R["t"] = time.time()
        d = api("getChatAdministrators", chat_id=chat)
        if d is not None:
            R["raw"] = json.dumps(d, ensure_ascii=False)[:300]
            m = parse_members(d)
            if m: R["map"] = m
    return R

def role(chat, uid):
    """owner | admin | member | unknown"""
    if is_builder(uid): return "owner"
    g = group(chat)
    if uid in g["owner_ids"]: return "owner"
    R = refresh(chat)
    if R["map"]: return R["map"].get(uid, "member")
    now = time.time()
    c = R["u"].get(uid)
    if c and now - c[1] < 300: return c[0]
    if now - R["dead"] < 600: return "unknown"
    d = api("getChatMember", chat_id=chat, user_id=uid)
    st = find_status(d) if d is not None else None
    if st:
        R["u"][uid] = (st, now)
        return st
    R["dead"] = now
    return "unknown"

def is_staff(chat, g, uid, r=None):
    return (r or role(chat, uid)) in ("owner", "admin") or uid in g["admins"]

def roles_report(chat):
    g, R = group(chat), refresh(chat, force=True)
    m = R["map"]
    own = {u for u, v in m.items() if v == "owner"} | set(g["owner_ids"])
    adm = {u for u, v in m.items() if v == "admin"} | set(g["admins"])
    mode = "خودکار از روبیکا ✅" if m else "دستی (روبیکا لیست مدیران را نداد)"
    return f"🔍 تشخیص نقش‌ها: {mode}\n👑 مالک: {len(own)}\n🛡 مدیر: {len(adm)}"

def probe(chat, uid):
    out = []
    for m, extra in (("getMe", {}), ("getChat", {"chat_id": chat}), ("getChatAdministrators", {"chat_id": chat}),
                     ("getChatMember", {"chat_id": chat, "user_id": uid}), ("getChatMemberCount", {"chat_id": chat})):
        r = api(m, **extra)
        out.append(("✅ " if r is not None else f"❌ ({api.err}) ") + m)
    R = refresh(chat, force=True)
    return ("🧪 نتیجه تست اتصال:\n" + "\n".join(out) + "\n\n" + roles_report(chat) +
            ("\n\nاگر ❌ دیدید، آن قابلیت در ربات شما فعال نیست و ربات روش جایگزین را به‌کار می‌گیرد." +
             (f"\nنمونه پاسخ مدیران:\n{R.get('raw','')}" if not R["map"] and R.get("raw") else "")))

# ---------- عملیات مدیریتی ----------
def log(g, text):
    if g.get("log") and fon(g, "logs"): send(g["log"], f"📝 [{g['name']}] {text}")

def ban(chat, g, user):
    if api("banChatMember", chat_id=chat, user_id=user) is None:
        return f"❌ بن انجام نشد ({api.err}). ربات باید ادمین با دسترسی مسدودسازی باشد."
    g["stats"]["banned"] += 1
    g["last_banned"] = user
    if user not in g["banned"]: g["banned"].append(user)
    log(g, f"⛔️ بن: {user[-8:]}")
    return "⛔️ کاربر بن شد."

def unban(chat, g, user):
    ok = api("unbanChatMember", chat_id=chat, user_id=user) is not None
    if ok and user in g["banned"]: g["banned"].remove(user)
    return "✅ رفع بن شد." if ok else f"❌ انجام نشد ({api.err})."

def punish(chat, g, user):
    if g["punish"] == "mute":
        g["muted"][user] = time.time() + 86400
        log(g, f"🔇 سکوت ۲۴ ساعته: {user[-8:]}")
        return T("p_mute", g, user=pname(g, user))
    r = ban(chat, g, user)
    return T("p_ban", g, user=pname(g, user)) if r.startswith("⛔️") else r

def nwarn(g, uid):
    v = g["warns"].get(uid, [])
    return v if isinstance(v, int) else len(v)

def warn(chat, g, user):
    if not fon(g, "warns"): return ""
    now, lst = time.time(), g["warns"].get(user, [])
    if isinstance(lst, int): lst = [now] * lst
    if g["warn_days"]: lst = [t for t in lst if now - t < g["warn_days"] * 86400]
    lst.append(now)
    if len(lst) >= g["max_warns"]:
        g["warns"].pop(user, None)
        return punish(chat, g, user)
    g["warns"][user] = lst
    return T("warn_n", g, count=len(lst), max=g["max_warns"])

def gban(target, mine):
    n = 0
    for c in mine:
        gg = group(c)
        if role(c, target) in ("owner", "admin") or target in gg["admins"]: continue
        if api("banChatMember", chat_id=c, user_id=target) is not None:
            n += 1
            gg["stats"]["banned"] += 1
            if target not in gg["banned"]: gg["banned"].append(target)
            log(gg, f"🌍 بن سراسری: {target[-8:]}")
    return f"🌍 بن در {n} از {len(mine)} گروه انجام شد."

SAFE = ("locks", "words", "allow", "max_warns", "flood", "max_len", "dupe", "night",
        "warn_days", "punish", "slow", "probation", "smart", "clean_cmds", "raid_n", "daily_on", "xp_on", "xp_cap", "game_cap", "game_mult")

def backup_text(g):
    return json.dumps({k: g[k] for k in SAFE}, ensure_ascii=False)

def restore(g, text):
    try: d = json.loads(text)
    except ValueError: return "فرمت متن پشتیبان نامعتبر است."
    if not isinstance(d, dict): return "فرمت متن پشتیبان نامعتبر است."
    n = 0
    for k in SAFE:
        if k in d and type(d[k]) is type(DEFAULT[k]):
            if k == "locks": g[k] = [x for x in d[k] if x in LOCKS]
            else: g[k] = d[k]
            n += 1
    return f"✅ {n} تنظیم بازیابی شد."

# ---------- پنل (پیوی ربات؛ فقط مالک/مدیر هر گروه) ----------
def my_groups(uid):
    return [c for c, g in list(db["groups"].items()) if is_staff(c, g, uid)]

def first_int(o):
    if isinstance(o, bool): return None
    if isinstance(o, int): return o
    for x in (o.values() if isinstance(o, dict) else o if isinstance(o, list) else []):
        r = first_int(x)
        if r is not None: return r

# ---------- عضویت اجباری ----------
GUID = r"[cg]0[0-9A-Za-z]{20,}"
YES = {"member", "administrator", "admin", "creator", "owner"}
LEFT = {"left", "kicked", "banned", "not_member", "notmember", "none", "removed"}

def member_state(d):
    """True=عضو | False=عضو نیست | None=نامشخص (API جواب نداد یا فرمت ناشناخته)"""
    def walk(o):
        if isinstance(o, dict):
            for k in STATUS_KEYS + ("is_member", "joined"):
                if k in o:
                    if isinstance(o[k], bool) and k in ("is_member", "joined"): return o[k]
                    w = str(o[k]).lower()
                    if w in YES: return True
                    if w in LEFT: return False
            o = list(o.values())
        if isinstance(o, list):
            for x in o:
                r = walk(x) if isinstance(x, (dict, list)) else None
                if r is not None: return r
    return None if d is None else walk(d)

def resolve_chat(link):
    name = re.sub(r"^(https?://)?(www\.)?rubika\.ir/", "", link).strip("/@ ").split("/")[0].split("?")[0]
    if not name or name in ("joing", "joinc", "joinp"): return None
    for cand in (name, "@" + name):
        d = api("getChat", chat_id=cand)
        m = re.findall(GUID, json.dumps(d)) if d else []
        if m: return m[0]

def chat_title(cid):
    d = api("getChat", chat_id=cid) or {}
    return (d.get("chat") or {}).get("title") or cid[-8:]

def candidates(chat):
    ids = [c for c in list(db.get("seen", {})) + list(db["groups"]) if c != chat]
    return [(c, chat_title(c)) for c in dict.fromkeys(ids)][:8]

def force_add(chat, g, uid, arg):
    parts = arg.split()
    link = next((p for p in parts if "rubika.ir" in p or p.startswith(("@", "http"))), "")
    cid = next((p for p in parts if re.fullmatch(GUID, p)), None) or (re.search(GUID, link) or [None])[0]
    if not link and not cid: return "لینک یا شناسه‌ی معتبر نفرستادید.", None
    if len(g["force"]) >= 3: return "حداکثر ۳ مقصد عضویت اجباری مجاز است.", None
    cid = cid or resolve_chat(link)
    if not cid:
        cands = candidates(chat)
        return ("❌ از روی این لینک شناسه‌ی چت را پیدا نکردم. ربات را در آن کانال/گروه عضو (ترجیحاً ادمین) کنید و یک پیام آنجا بفرستید؛ "
                "بعد دوباره «افزودن لینک» را بزنید و از فهرست انتخاب کنید." if not cands else
                "❌ از روی این لینک شناسه‌ی چت را پیدا نکردم. مقصد را از فهرست چت‌هایی که ربات در آن‌هاست انتخاب کنید."), cands
    return force_register(chat, g, uid, cid, link), None

def force_register(chat, g, uid, cid, link=""):
    if cid == chat: return "مقصد نمی‌تواند همین گروه باشد."
    if any(t["id"] == cid for t in g["force"]): return "این مقصد قبلاً ثبت شده است."
    if member_state(api("getChatMember", chat_id=cid, user_id=uid)) is None:
        return ("❌ نمی‌توانم عضویت را در این مقصد بررسی کنم (ربات باید در آن کانال/گروه عضو یا ادمین باشد و روبیکا باید این متد را بدهد). "
                "فعال نشد، چون بدون بررسی واقعی ممکن بود اعضا را بیجا محدود کنم.")
    g["force"].append({"id": cid, "link": link, "title": chat_title(cid)})
    return f"✅ عضویت اجباری فعال شد. اعضای عادی باید در «{g['force'][-1]['title']}» عضو باشند تا پیام بدهند."

def joined_all(chat, g, uid, fresh=False):
    """لیست مقصدهایی که کاربر عضوشان نیست. اگر API جواب ندهد آزاد می‌گذارد (fail-open) و به لاگ خبر می‌دهد."""
    now, missing = time.time(), []
    for t in g["force"]:
        key = (t["id"], uid)
        c = None if fresh else join_cache.get(key)
        if c and now - c[1] < (120 if c[0] else 20):
            ok = c[0]
        else:
            st = member_state(api("getChatMember", chat_id=t["id"], user_id=uid))
            if st is None:
                if now - force_warn.get((chat, t["id"]), 0) > 3600:
                    force_warn[(chat, t["id"])] = now
                    log(g, f"⚠️ بررسی عضویت در «{t['title']}» خطا داد؛ فعلاً بدون محدودیت.")
                continue
            ok = st
            join_cache[key] = (st, now)
        if not ok: missing.append(t)
    return missing

# ---------- سیستم بازی و امتیاز (فقط وقتی مالک «بازی روشن» کند) ----------
TITLES = [(1, "عضو تازه"), (3, "عضو فعال"), (6, "جنگجو"), (10, "افسانه"), (15, "قهرمان گروه")]
SHOP = {"تقویت": ("xpboost", "⚡ تقویت تجربه (دو برابر، ۶۰ دقیقه)", 150),
        "سپر": ("shield", "🛡 سپر اخطار (یک اخطار را خنثی می‌کند؛ حداکثر ۳)", 200),
        "بلیط": ("ticket", "🎟 بلیط چرخ شانس", 50),
        "ستاره": ("star", "⭐ نشان ستاره کنار نام (دائمی)", 800)}
ACH = {"lvl5": ("🌟 سطح ۵", lambda p, g, u: level(p["xp"]) >= 5),
       "lvl10": ("👑 سطح ۱۰", lambda p, g, u: level(p["xp"]) >= 10),
       "streak7": ("🔥 ۷ روز پیاپی جایزه", lambda p, g, u: p["streak"] >= 7),
       "rich": ("💰 ۱۰۰۰ سکه", lambda p, g, u: p["coins"] >= 1000),
       "win10": ("🏆 ۱۰ برد بازی", lambda p, g, u: p["wins"] >= 10),
       "shop": ("🛒 اولین خرید", lambda p, g, u: p["buys"] >= 1),
       "chat500": ("💬 ۵۰۰ پیام", lambda p, g, u: g["users"].get(u, 0) >= 500)}
REW = {"quiz": (40, 25), "word": (30, 20), "riddle": (40, 25), "math": (25, 15), "guess": (60, 30)}
DUR = {"quiz": 45, "word": 40, "riddle": 60, "math": 25, "guess": 180}
QUIZ = [("پایتخت ایران کدام شهر است؟", "تهران", ["اصفهان", "شیراز", "تبریز"]),
        ("بلندترین قله ایران کدام است؟", "دماوند", ["سبلان", "الوند", "زردکوه"]),
        ("بزرگ‌ترین سیاره منظومه شمسی؟", "مشتری", ["زحل", "زمین", "نپتون"]),
        ("حاصل ۷ × ۸ چند است؟", "56", ["54", "49", "64"]),
        ("سراینده شاهنامه کیست؟", "فردوسی", ["حافظ", "سعدی", "مولوی"]),
        ("آب در سطح دریا در چند درجه سانتی‌گراد می‌جوشد؟", "100", ["90", "80", "120"]),
        ("کوچک‌ترین عدد اول کدام است؟", "2", ["1", "3", "0"]),
        ("پایتخت ژاپن کجاست؟", "توکیو", ["کیوتو", "اوساکا", "سئول"]),
        ("بزرگ‌ترین اقیانوس جهان؟", "آرام", ["اطلس", "هند", "منجمد شمالی"]),
        ("به کدام سیاره «سیاره سرخ» می‌گویند؟", "مریخ", ["زهره", "عطارد", "اورانوس"]),
        ("حافظ اهل کدام شهر بود؟", "شیراز", ["اصفهان", "مشهد", "یزد"]),
        ("فرمول شیمیایی آب چیست؟", "H2O", ["CO2", "O2", "NaCl"]),
        ("نزدیک‌ترین ستاره به زمین؟", "خورشید", ["ماه", "شعرای یمانی", "ونوس"]),
        ("سریع‌ترین حیوان خشکی؟", "یوزپلنگ", ["شیر", "اسب", "گوزن"]),
        ("چند قاره در جهان وجود دارد؟", "7", ["5", "6", "8"]),
        ("اولین ماه سال شمسی کدام است؟", "فروردین", ["مهر", "دی", "اردیبهشت"]),
        ("نویسنده «بوف کور» کیست؟", "صادق هدایت", ["جلال آل‌احمد", "بزرگ علوی", "نیما یوشیج"]),
        ("بزرگ‌ترین حیوان کره زمین؟", "نهنگ آبی", ["فیل", "کوسه نهنگ", "زرافه"]),
        ("حرف‌های الفبای فارسی چندتاست؟", "32", ["28", "30", "34"]),
        ("یک دقیقه چند ثانیه است؟", "60", ["50", "100", "30"])]
WORDS = ["مدرسه", "کتابخانه", "آفتاب", "درخت", "دریا", "پرنده", "موبایل", "کامپیوتر", "شکلات", "ستاره", "دوچرخه", "گلدان", "ماهی", "پنجره"]
RIDDLES = [("هر چه بیشتر از آن برداری، بزرگ‌تر می‌شود. چیست؟", ["چاله"]),
           ("دندان دارد ولی گاز نمی‌گیرد. چیست؟", ["شانه"]),
           ("چشم دارد ولی نمی‌بیند. چیست؟", ["سوزن"]),
           ("همیشه جلوی توست ولی نمی‌توانی ببینی‌اش. چیست؟", ["آینده"]),
           ("دهان دارد ولی حرف نمی‌زند، همیشه می‌رود ولی جایی نمی‌رسد. چیست؟", ["رودخانه", "رود"]),
           ("هر چه بیشتر بشویی‌اش، خودش کثیف‌تر می‌شود. چیست؟", ["آب"])]
TRUTHS = ["آخرین باری که دروغ گفتی کی بود؟", "بزرگ‌ترین ترست چیست؟", "چه عادت عجیبی داری؟",
          "اگر یک روز نامرئی بودی چه می‌کردی؟", "بدترین هدیه‌ای که گرفتی چه بود؟", "از کدام غذا متنفری؟",
          "آخرین چیزی که جست‌وجو کردی چه بود؟", "چه چیزی بی‌اختیار تو را می‌خنداند؟"]
DARES = ["یک جمله با صدای بلند بخوان و ویس بفرست.", "نام سه نفر از اعضا را با یک ویژگی خوب بنویس.",
         "بدون حرف «ا» یک جمله بنویس.", "یک شعر یا ضرب‌المثل بنویس.",
         "یک خاطره‌ی خنده‌دار را در سه جمله بگو.", "یک ایموجی بفرست که حال الانت را نشان بدهد.",
         "یک عکس از چیزی که روی میزت است بفرست."]
WHEEL = [("coins", 20, 30), ("coins", 40, 25), ("coins", 80, 15), ("coins", 150, 5), ("xp", 40, 20), ("xp", 90, 5)]
def today(): return time.strftime("%Y-%m-%d", time.gmtime())
def level(xp): return int((xp / 50) ** 0.5) + 1
def title(lv): return [t for m, t in TITLES if lv >= m][-1]

def P(g, uid):
    p = g["pl"].setdefault(uid, {})
    for k, v in (("xp", 0), ("coins", 0), ("streak", 0), ("daily", 0), ("wins", 0), ("buys", 0), ("inv", {}), ("ach", []),
                 ("nick", ""), ("xd", ["", 0]), ("xt", 0), ("boost", 0), ("gd", ["", 0]), ("dm", ["", 0, False]), ("spin", "")):
        p.setdefault(k, copy.deepcopy(v))
    return p

def pname(g, uid):
    p = g["pl"].get(uid) or {}
    return (p.get("nick") or "کاربر " + uid[-5:]) + (" ⭐" if (p.get("inv") or {}).get("star") else "")

def consume(g, uid, code):
    p = g["pl"].get(uid)
    if p and p.get("inv", {}).get(code, 0) > 0:
        p["inv"][code] -= 1
        return True
    return False

def check_ach(chat, g, uid):
    p = P(g, uid)
    for k, (label, ok) in ACH.items():
        if k not in p["ach"] and ok(p, g, uid):
            p["ach"].append(k)
            p["coins"] += 50
            notice(chat, T("ach", g, user=pname(g, uid), label=label), secs=40)

def award(chat, g, uid, xp=0, coins=0, game=False):
    """تنها مسیر افزایش تجربه و سکه؛ سقف روزانه‌ی بازی و ضریب جایزه اینجا اعمال می‌شود."""
    p, now = P(g, uid), time.time()
    if game:
        xp, coins = int(xp * g["game_mult"] / 100), int(coins * g["game_mult"] / 100)
        d = p["gd"]
        if d[0] != today(): d[:] = [today(), 0]
        coins = max(0, min(coins, g["game_cap"] - d[1]))
        if not coins: return 0, 0
        d[1] += coins
    if xp and p["boost"] > now: xp *= 2
    before = level(p["xp"])
    p["xp"] += xp
    p["coins"] += coins
    if level(p["xp"]) > before:
        p["coins"] += 10 * level(p["xp"])
        notice(chat, T("levelup", g, user=pname(g, uid), level=level(p["xp"]), title=title(level(p["xp"])), coins=10 * level(p["xp"])), secs=45)
    check_ach(chat, g, uid)
    return xp, coins

def msg_xp(chat, g, uid, text):
    """تجربه پیام: حداقل ۴ کاراکتر، فاصله‌ی ۳۰ ثانیه، سقف روزانه؛ پیام تکراری/ممنوع/اسپم به اینجا نمی‌رسد."""
    if not (g["game"] and g["xp_on"] and fon(g, "game") and fon(g, "xp")) or len(text) < 4: return
    p, now = P(g, uid), time.time()
    if now - p["xt"] < 30: return
    p["xt"] = now
    dm = p["dm"]
    if dm[0] != today(): dm[:] = [today(), 0, False]
    dm[1] += 1
    d = p["xd"]
    if d[0] != today(): d[:] = [today(), 0]
    if d[1] >= g["xp_cap"]: return
    gain = min(random.randint(2, 5), g["xp_cap"] - d[1])
    d[1] += gain
    award(chat, g, uid, xp=gain)

def profile_text(g, uid):
    p = P(g, uid)
    lv = level(p["xp"])
    rank = 1 + sum(1 for q in g["pl"].values() if q.get("xp", 0) > p["xp"])
    ach = "، ".join(ACH[a][0] for a in p["ach"] if a in ACH) or "-"
    return (f"👤 {pname(g, uid)}{' ⚡' if p['boost'] > time.time() else ''}\n🏷 {title(lv)} | سطح {lv} | تجربه {p['xp']}/{50 * lv * lv}\n"
            f"💰 سکه: {p['coins']} | 🔥 پیاپی: {p['streak']} روز\n💬 پیام‌ها: {g['users'].get(uid, 0)} | 🏆 برد: {p['wins']}\n"
            f"📊 رتبه در گروه: #{rank}\n🎖 {ach}")

def daily(chat, g, uid):
    p, now = P(g, uid), time.time()
    if now - p["daily"] < 20 * 3600:
        left = int((20 * 3600 - (now - p["daily"])) / 60)
        return T("daily_wait", g, hours=left // 60, minutes=left % 60)
    p["streak"] = p["streak"] + 1 if now - p["daily"] < 48 * 3600 else 1
    p["daily"] = now
    coins = 50 + min(p["streak"], 7) * 10
    award(chat, g, uid, xp=20, coins=coins)
    return T("daily_ok", g, coins=coins, streak=p["streak"])

def challenge(chat, g, uid):
    d = P(g, uid)["dm"]
    if d[0] != today(): d[:] = [today(), 0, False]
    if d[2]: return "✅ چالش امروز را قبلاً گرفته‌اید."
    if d[1] < 15: return f"🎯 چالش روزانه: ۱۵ پیام معنادار بفرستید. پیشرفت: {d[1]}/15"
    d[2] = True
    award(chat, g, uid, xp=40, coins=60)
    return "🎯 چالش کامل شد: +۶۰ سکه و +۴۰ تجربه"

def buy(chat, g, uid, key):
    it = SHOP.get(key.strip())
    if not it: return "کالا پیدا نشد. «فروشگاه» را ببینید."
    code, label, price = it
    p = P(g, uid)
    if code == "star" and p["inv"].get("star"): return "این نشان را قبلاً دارید."
    if code == "shield" and p["inv"].get("shield", 0) >= 3: return "حداکثر ۳ سپر می‌توانید داشته باشید."
    if p["coins"] < price: return f"سکه کافی نیست ({p['coins']}/{price})."
    p["coins"] -= price
    p["inv"][code] = p["inv"].get(code, 0) + 1
    p["buys"] += 1
    check_ach(chat, g, uid)
    return f"✅ خریدید: {label}"

def wheel(chat, g, uid, ticket_only=False):
    p = P(g, uid)
    if not ticket_only and p["spin"] != today():
        p["spin"], src = today(), "چرخش رایگان روزانه"
    elif consume(g, uid, "ticket"): src = "بلیط"
    else: return "🎡 چرخش رایگان امروز را زده‌اید و بلیط هم ندارید (فروشگاه ← بلیط)."
    kind, amt, _ = random.choices(WHEEL, weights=[w[2] for w in WHEEL])[0]
    award(chat, g, uid, xp=amt if kind == "xp" else 0, coins=amt if kind == "coins" else 0)
    return f"🎡 چرخ شانس ({src}): {amt} {'سکه' if kind == 'coins' else 'تجربه'}!"

def use_item(chat, g, uid, key):
    it = SHOP.get(key.strip())
    if not it: return "کالا پیدا نشد. «کیف» را ببینید."
    code, p = it[0], P(g, uid)
    if code == "ticket": return wheel(chat, g, uid, ticket_only=True)
    if code == "xpboost":
        if not consume(g, uid, "xpboost"): return "تقویت تجربه ندارید."
        now = time.time()
        p["boost"] = min(max(now, p["boost"]) + 3600, now + 3 * 3600)
        return "⚡ تقویت تجربه فعال شد (حداکثر ۳ ساعت انباشته می‌شود)."
    if code == "shield": return "سپر خودکار مصرف می‌شود: وقتی اخطار بگیرید یکی از آن‌ها خنثی‌اش می‌کند."
    return "این کالا دائمی است و نیازی به استفاده ندارد."

def board(g, kind, page):
    if kind == "msgs": items = list(g["users"].items())
    elif kind == "coins": items = [(u, p.get("coins", 0)) for u, p in g["pl"].items()]
    else: items = [(u, p.get("xp", 0)) for u, p in g["pl"].items()]
    items = sorted([x for x in items if x[1] > 0], key=lambda x: -x[1])
    page = max(1, page)
    chunk = items[(page - 1) * 10: page * 10]
    if not chunk: return "هنوز کسی در این جدول نیست."
    label = {"msgs": "پیام", "coins": "سکه", "xp": "تجربه"}[kind]
    return f"🏅 برترین‌ها ({label}) — صفحه {page}\n" + "\n".join(
        f"{i}) {pname(g, u)} — {v} {label}" + (f" (سطح {level(v)})" if kind == "xp" else "")
        for i, (u, v) in enumerate(chunk, (page - 1) * 10 + 1))

def start_game(chat, kind):
    now = time.time()
    s = games.get(chat)
    if s and s["until"] > now: return "یک بازی در جریان است؛ اول آن تمام شود."
    if now - game_last.get(chat, 0) < 30: return "کمی صبر کنید و بعد بازی جدید شروع کنید."
    if kind == "quiz":
        q, ans, wrong = random.choice(QUIZ)
        opts = wrong + [ans]
        random.shuffle(opts)
        s = {"type": "quiz", "answer": ans, "opts": opts, "show": ans}
        text = f"🧠 کوییز: {q}\n" + "\n".join(f"{i}) {o}" for i, o in enumerate(opts, 1)) + "\nیکی از دکمه‌ها را بزنید (هر نفر یک بار)."
    elif kind == "word":
        w = random.choice(WORDS)
        sc = w
        while sc == w:
            sc = "".join(random.sample(w, len(w)))
        s, text = {"type": "word", "answer": w, "show": w}, f"🔤 حدس کلمه: حروف به‌هم‌ریخته‌ی یک کلمه:\n{' '.join(sc)}"
    elif kind == "riddle":
        q, ans = random.choice(RIDDLES)
        s, text = {"type": "riddle", "answer": ans, "show": ans[0]}, f"🧩 معما: {q}"
    elif kind == "math":
        a, b, op = random.randint(11, 60), random.randint(2, 12), random.choice("+-×")
        val = a + b if op == "+" else a - b if op == "-" else a * b
        s, text = {"type": "math", "answer": str(val), "show": str(val)}, f"➗ سریع‌ترین جواب: {a} {op} {b} = ؟"
    else:
        s, text = {"type": "guess", "secret": random.randint(1, 100), "tries": {}}, "🔢 حدس عدد: عددی بین ۱ تا ۱۰۰ انتخاب کرده‌ام. هر نفر ۶ حدس دارد."
        s["show"] = str(s["secret"])
    s["until"] = now + DUR[s["type"]]
    games[chat], game_last[chat] = s, now
    rows = [[(f"g|a|{i}", f"{i}️⃣") for i in range(1, 5)]] if s["type"] == "quiz" else None
    s["tried"] = set()
    r = notice(chat, f"{text}\n⏱ {DUR[s['type']]} ثانیه | جایزه: {REW[s['type']][0]} سکه", secs=DUR[s["type"]] + 5, inline=rows)
    s["msg"] = str(r["message_id"]) if r and r.get("message_id") else None

def check_answer(s, text):
    t = norm(text.strip())
    k = s["type"]
    if k == "quiz":
        if t.isdecimal() and 1 <= int(t) <= 4: return s["opts"][int(t) - 1] == s["answer"]
        return t == norm(s["answer"])
    if k == "riddle": return t in [norm(a) for a in s["answer"]]
    return t == norm(s["answer"])

def win(chat, g, uid, s, mid=None):
    games.pop(chat, None)
    P(g, uid)["wins"] += 1
    xp, coins = award(chat, g, uid, xp=REW[s["type"]][1], coins=REW[s["type"]][0], game=True)
    check_ach(chat, g, uid)
    if s.get("msg"): edit_msg(chat, s["msg"], rows=[[("noop", "🏁 تمام شد")]])
    notice(chat, T("win", g, user=pname(g, uid), answer=s["show"],
                   reward=(f"+{coins} سکه | +{xp} تجربه" if coins else "(سقف جایزه‌ی روزانه‌ی بازی برای شما پر شده)")), reply=mid, secs=40)

def play(chat, g, uid, text, mid):
    s = games.get(chat)
    if not (g["game"] and s and text) or s["until"] <= time.time(): return
    if s["type"] == "guess":
        t = text.translate(FA).strip()
        if not t.isdecimal(): return
        n, c = int(t), s["tries"].get(uid, 0)
        if c >= 6: return
        s["tries"][uid] = c + 1
        if n != s["secret"]:
            return notice(chat, "⬆️ بالاتر" if n < s["secret"] else "⬇️ پایین‌تر", reply=mid, secs=6)
    elif s["type"] == "quiz" or not check_answer(s, text): return
    win(chat, g, uid, s, mid)

# ---------- جرعت حقیقت (سوال‌ها را مدیران گروه می‌نویسند) ----------

def dr_kind(t):
    t = norm(t)
    if "حقیقت" in t: return "truth"
    if any(w in t for w in ("جرعت", "جرأت", "جرات", "جرئت")): return "dare"

def last_msg(chat, uid):
    return next((m for m, s in reversed(senders[chat]) if s == uid), None)

def tod_roster(g, s):
    return "\n".join(f"{i}) {pname(g, u)}" for i, u in enumerate(s["players"], 1))

def bid(s, act, arg=""):
    return f"td|{s['sid']}|{act}" + (f"|{arg}" if arg else "")

def lobby_text(g, s):
    return (f"🎭 جرعت حقیقت ({'زنجیره‌ای' if s['mode'] == 'chain' else 'نوبتی'})\nسازنده: {pname(g, s['host'])}\n"
            f"بازیکنان ({len(s['players'])}/20):\n{tod_roster(g, s)}\n\n"
            "برای شرکت دکمه‌ی «من هستم» را بزنید (۶۰ ثانیه، حداقل ۲ نفر).")

def tod_show(chat, s, text, rows):
    """پیام فعلی بازی را ویرایش می‌کند؛ اگر ویرایش ممکن نبود (یا پیامی نبود) پیام جدید با دکمه می‌فرستد."""
    if s.get("msg") and edit_msg(chat, s["msg"], text, rows): return
    r = send(chat, text, inline=rows)
    s["msg"] = str(r["message_id"]) if r and r.get("message_id") else None

def tod_lock(chat, s, label):
    """دکمه‌های پیام فعلی را با یک دکمه‌ی قفل‌شده جایگزین می‌کند (کلیک روی آن نادیده گرفته می‌شود)."""
    if s.get("msg"): edit_msg(chat, s["msg"], rows=[[("noop", label)]])

def tod_start(chat, g, uid, chain=False):
    if chat in tod: return "یک بازی جرعت حقیقت در جریان است."
    now = time.time()
    s = tod[chat] = {"host": uid, "players": [uid], "state": "lobby", "cur": None, "i": -1, "last_target": None,
                     "mode": "chain" if chain else "round", "until": now + 60, "t": now, "turns": 0, "skips": 0,
                     "sid": "%04x" % random.randrange(65536), "msg": None, "target": None, "kind": None}
    r = send(chat, lobby_text(g, s), inline=[[(bid(s, "J"), "➕ من هستم")], [(bid(s, "S"), "▶️ شروع (سازنده یا مدیر)")]])
    s["msg"] = str(r["message_id"]) if r and r.get("message_id") else None

def tod_join(chat, g, uid):
    s = tod[chat]
    if uid in s["players"]: return "شما قبلاً عضو بازی هستید."
    if len(s["players"]) >= 20: return "ظرفیت بازی پر است (۲۰ نفر)."
    s["players"].append(uid)
    if s["state"] == "lobby" and s.get("msg"): edit_msg(chat, s["msg"], text=lobby_text(g, s))
    return f"✅ {pname(g, uid)} به‌عنوان بازیکن {len(s['players'])} اضافه شد."

def tod_begin(chat, g):
    s = tod[chat]
    if len(s["players"]) < 2: return notice(chat, "حداقل ۲ نفر لازم است.", secs=10)
    tod_lock(chat, s, "🎮 بازی شروع شد")
    notice(chat, "👥 بازیکنان:\n" + tod_roster(g, s), secs=120)
    tod_next(chat, g)

def tod_target_view(chat, g, s):
    btns = [(bid(s, "T", n), f"{n} {pname(g, u)[:9]}") for n, u in enumerate(s["players"], 1) if u != s["cur"]]
    tod_show(chat, s, f"🎯 نوبت بازیکن {s['i'] + 1} ({pname(g, s['cur'])})!\nاز چه کسی می‌پرسی؟ دکمه‌ی شماره‌ی بازیکن را بزن.\n"
             "— ۶۰ ثانیه",
             [btns[i:i + 3] for i in range(0, len(btns), 3)])

def tod_next(chat, g):
    s, now = tod[chat], time.time()
    if s["mode"] == "chain" and s["last_target"] in s["players"]: s["i"] = s["players"].index(s["last_target"])
    else: s["i"] = (s["i"] + 1) % len(s["players"])
    s.update(cur=s["players"][s["i"]], state="target", target=None, kind=None, until=now + 60, t=now, msg=None)
    tod_target_view(chat, g, s)

def tod_pick_target(chat, g, n):
    s, now = tod[chat], time.time()
    if not 1 <= n <= len(s["players"]) or s["players"][n - 1] == s["cur"]: return "شماره بازیکن نامعتبر است."
    s.update(target=n, state="kind", until=now + 60, t=now)
    tod_show(chat, s, f"بازیکن {s['i'] + 1} ({pname(g, s['cur'])}) از بازیکن {n} ({pname(g, s['players'][n - 1])}) می‌پرسد.\nحقیقت یا جرعت؟",
             [[(bid(s, "K", "truth"), "🫣 حقیقت"), (bid(s, "K", "dare"), "😈 جرعت")], [(bid(s, "R"), "↩️ انتخاب دوباره‌ی بازیکن")]])

def tod_pick_kind(chat, g, kind):
    s, now = tod[chat], time.time()
    s.update(kind=kind, state="question", until=now + 60, t=now)
    rows = ([[(bid(s, "Q"), "🎲 سوال آماده")]] if tod_bank(kind) else []) + [[(bid(s, "R"), "↩️ انتخاب دوباره‌ی بازیکن")]]
    tod_show(chat, s, f"{'🫣 حقیقت' if kind == 'truth' else '😈 جرعت'} — بازیکن {s['i'] + 1} از بازیکن {s['target']}\n"
             "سوال را در یک پیام بنویس (۳ تا ۲۰۰ حرف)" + (" یا دکمه‌ی سوال آماده را بزن." if tod_bank(kind) else "."), rows)

def tod_ask(chat, g, asker, n, kind, q, mid=None):
    """هدف، نوع و متن سوال را خود پرسنده تعیین می‌کند. خروجی: متن خطا یا None."""
    s, now = tod[chat], time.time()
    if not 1 <= n <= len(s["players"]): return "شماره بازیکن نامعتبر است. «بازیکنان» را ببینید."
    target = s["players"][n - 1]
    if target == asker: return "از خودتان نمی‌توانید سوال بپرسید."
    if not q:
        if not tod_bank(kind): return "متن سوال را بنویسید."
        q = random.choice(tod_bank(kind))
    elif not 3 <= len(q) <= 200: return "سوال باید بین ۳ تا ۲۰۰ حرف باشد."
    else:
        why = violation(g, {}, q, asker)
        if why:
            if mid: delete(chat, mid)
            return f"این سوال پذیرفته نشد ({why}). سوال دیگری بنویسید."
    s.update(state="asked", target=n, kind=kind, last_target=target, turns=s["turns"] + 1, skips=0, t=now, until=now + 600)
    tod_show(chat, s, f"{'🫣 حقیقت' if kind == 'truth' else '😈 جرعت'}\n"
             f"بازیکن {s['i'] + 1} ({pname(g, asker)}) از بازیکن {n} ({pname(g, target)}) می‌پرسد:\n«{q}»\n\n"
             f"بازیکن {n}، جواب بده! بعد از انجام، یکی از شما دو نفر دکمه‌ی «بعدی» را بزند.",
             [[(bid(s, "N"), "⏭ بعدی (فقط این دو نفر)"), (bid(s, "E"), "🏁 پایان (سازنده)")]])

def tod_advance(chat, g):
    """دکمه‌ی بعدیِ این دور قفل می‌شود و برای دو بازیکن دور بعد پیام تازه با دکمه‌های باز ساخته می‌شود."""
    tod_lock(chat, tod[chat], "🔒 بعدی — استفاده شد")
    tod_next(chat, g)

def tod_end(chat, g, why="پایان"):
    s = tod.pop(chat, None)
    if s:
        tod_lock(chat, s, "🏁 بازی تمام شد")
        notice(chat, f"🎭 بازی جرعت حقیقت تمام شد ({why}). تعداد سوال‌ها: {s['turns']} | بازیکنان: {len(s['players'])}", secs=40)

def tod_click(update):
    """کلیک روی دکمه‌های شیشه‌ای بازی؛ همه‌ی مجوزها سمت سرور بررسی می‌شود (دکمه‌ها برای همه دیده می‌شوند)."""
    im = update.get("inline_message") or {}
    chat, uid, mid = im.get("chat_id") or update.get("chat_id"), im.get("sender_id"), im.get("message_id")
    parts = ((im.get("aux_data") or {}).get("button_id") or "").split("|")
    if len(parts) < 3 or parts[0] != "td" or not chat or not uid: return
    s, g = tod.get(chat), db["groups"].get(chat)
    if not s or not g or not g["game"] or parts[1] != s["sid"]: return
    if mid is not None and str(mid) != str(s.get("msg")): return           # پیام قدیمی/قفل‌شده
    act, arg = parts[2], (parts[3] if len(parts) > 3 else "")
    staff = is_staff(chat, g, uid)
    if not staff and (g["muted"].get(uid, 0) > time.time() or (g["force"] and joined_all(chat, g, uid))): return
    err = None
    if act == "J" and s["state"] == "lobby":
        tod_join(chat, g, uid)
    elif act == "S" and s["state"] == "lobby" and (uid == s["host"] or staff):
        tod_begin(chat, g)
    elif act == "E" and (uid == s["host"] or staff):
        tod_end(chat, g)
    elif act == "N" and s["state"] == "asked" and uid in (s["cur"], s["players"][s["target"] - 1]):
        tod_advance(chat, g)
    elif uid == s["cur"] and act == "T" and s["state"] == "target" and arg.isdecimal():
        err = tod_pick_target(chat, g, int(arg))
    elif uid == s["cur"] and act == "K" and s["state"] == "kind" and arg in ("truth", "dare"):
        tod_pick_kind(chat, g, arg)
    elif uid == s["cur"] and act == "Q" and s["state"] == "question":
        err = tod_ask(chat, g, uid, s["target"], s["kind"], "")
    elif uid == s["cur"] and act == "R" and s["state"] in ("kind", "question"):
        s.update(state="target", target=None, kind=None, until=time.time() + 60)
        tod_target_view(chat, g, s)
    if err: notice(chat, err, secs=12)

def tod_tick(now):
    for chat, s in list(tod.items()):
        g = db["groups"].get(chat)
        if not g: tod.pop(chat, None)
        elif now - s["t"] > 900: tod_end(chat, g, "عدم فعالیت")
        elif s["state"] == "lobby" and s["until"] <= now:
            if len(s["players"]) >= 2: tod_begin(chat, g)
            else:
                tod_lock(chat, s, "❌ لغو شد")
                tod.pop(chat, None)
                notice(chat, "🎭 بازی لغو شد؛ حداقل ۲ نفر لازم بود.", secs=20)
        elif s["state"] in ("target", "kind", "question") and s["until"] <= now:
            s["skips"] += 1
            tod_lock(chat, s, "⌛️ نوبت رد شد")
            if s["skips"] >= 3: tod_end(chat, g, "بی‌پاسخی")
            else:
                notice(chat, f"⌛️ بازیکن {s['i'] + 1} سوالی نپرسید؛ نوبت بعدی.", secs=15)
                tod_next(chat, g)

# ---------- بررسی پیام‌های گروه ----------
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
PROB = {"link", "forward", "photo", "video", "voice", "gif", "file", "sticker", "contact", "location", "mention", "phone"}

def norm(s):
    """نرمال‌سازی فارسی: ی/ک عربی، کشیده، نیم‌فاصله، اعراب و ارقام."""
    s = s.translate(FA).replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    return re.sub("[\u200c\u200d\u200e\u200f\u0640\u064b-\u065f]", "", s).lower()

def violation(g, msg, text, uid):
    locks = set(g["locks"]) if fon(g, "locks") else set()
    if "all" in locks: return "گروه قفل است"
    t = norm(text)
    found = set()
    if re.search(r"(https?://|www\.|rubika\.ir|\b[\w-]+\.(ir|com|org|net|me|ly)\b)", t): found.add("link")
    if "link" in found and any(a in t for a in g["allow"]): found.discard("link")
    if re.search(r"@\w{3,}", t): found.add("mention")
    if re.search(r"[a-z]{3,}", t): found.add("english")
    if re.search(r"[\u0600-\u06FF]", t): found.add("persian")
    if re.search(r"(?<!\d)(\+?98|0)?9\d{9}(?!\d)", re.sub(r"[\s\-]", "", t)): found.add("phone")
    if "#" in t and re.search(r"#\w", t): found.add("hashtag")
    if msg.get("forwarded_from"): found.add("forward")
    if msg.get("reply_to_message_id"): found.add("reply")
    for field, key in (("sticker", "sticker"), ("location", "location"), ("contact_message", "contact"), ("poll", "poll")):
        if msg.get(field): found.add(key)
    if msg.get("file"):
        ext = (msg["file"].get("file_name") or "").lower().rsplit(".", 1)[-1]
        kinds_ = {"photo": "jpg jpeg png webp heic", "video": "mp4 mkv mov avi", "voice": "ogg mp3 m4a wav aac", "gif": "gif"}
        found.add(next((k for k, v in kinds_.items() if ext in v.split()), "file"))
    hit = found & (locks - {"all", "edit"})
    if hit: return "ارسال " + LOCKS[sorted(hit)[0]] + " ممنوع است"
    if g["probation"] and fon(g, "newbie") and g["users"].get(uid, 0) < g["probation"] and found & PROB:
        return f"کاربر جدید تا {g['probation']} پیام اجازه لینک و رسانه ندارد"
    compact = re.sub(r"[\s.\-_*•·]+", "", t)
    for w in (g["words"] if fon(g, "words") else []):
        w = norm(w)
        if w and (w in t or w in compact): return "کلمه ممنوع"
    if g["max_len"] and len(text) > g["max_len"]: return f"پیام بیش از {g['max_len']} کاراکتر است"
    if g["smart"] and fon(g, "smart"):
        if len(EMOJI.findall(text)) > 12: return "ایموجی بیش از حد"
        if re.search(r"(.)\1{9,}", text): return "کاراکتر تکراری بیش از حد"
        if text.count("\n") > 15: return "پیام بیش از حد چندخطی"
        letters = [c for c in text if c.isalpha()]
        if len(letters) >= 12 and sum(c.isupper() for c in letters) / len(letters) > .8: return "حروف بزرگ بیش از حد"

def night_now(g):
    n, h = g["night"], time.gmtime().tm_hour
    if not n["on"] or not fon(g, "night"): return False
    return (n["from"] <= h < n["to"]) if n["from"] < n["to"] else (h >= n["from"] or h < n["to"])

def raid(chat, g, uid):
    """اگر چند نفر در یک دقیقه خطا کنند، گروه خودکار ۱۰ دقیقه قفل می‌شود."""
    if not g["raid_n"] or not fon(g, "raid"): return
    q, now = raid_ev[chat], time.time()
    q.append((now, uid))
    while q and q[0][0] < now - 60: q.popleft()
    if len({u for _, u in q}) >= g["raid_n"] and g["lock_until"] <= now:
        g["lock_until"] = now + 600
        q.clear()
        notice(chat, T("raid", g, group=g["name"]), secs=60)
        log(g, "🚨 قفل خودکار ضد حمله (۱۰ دقیقه)")

def tick():
    now = time.time()
    for item in [x for x in later if x[0] <= now]:
        later.remove(item)
        delete(item[1], item[2])
    today = time.strftime("%Y-%m-%d", time.gmtime())
    tod_tick(now)
    for t in db["bot"]["timers"]:                       # پیام‌های زمان‌بندی: متن را سازنده می‌نویسد
        if now - t["last"] >= t["every"] * 60:
            t["last"] = now
            for c, gg in list(db["groups"].items()):
                if gg.get("active", True) and gg.get("access") == "full" and fon(gg, "timers"): send(c, t["text"])
    for chat, s in list(games.items()):
        if s["until"] <= now:
            games.pop(chat, None)
            if s.get("msg") and s["type"] == "quiz": edit_msg(chat, s["msg"], rows=[[("noop", "⌛️ تمام شد")]])
            notice(chat, T("timeup", db["groups"].get(chat), answer=s["show"]), secs=30)
    for chat, g in db["groups"].items():
        if len(g.get("pl", {})) > 3000: g["pl"] = dict(sorted(g["pl"].items(), key=lambda x: -x[1].get("xp", 0))[:2500])
        if not g.get("active", True): continue
        d = g.get("daily")
        if g.get("daily_on") and g.get("log") and d and d["d"] != today:
            if d["d"]:
                s, b = g["stats"], d["base"]
                log(g, f"📅 گزارش روزانه: پیام {s['messages'] - b['messages']} | حذف {s['deleted'] - b['deleted']} | بن {s['banned'] - b['banned']}")
            g["daily"] = {"d": today, "base": dict(g["stats"])}

# ---------- رابط شیشه‌ای: پنل مدیریت (پیوی ربات) ----------
PAGE = 6
MEDIA = ["photo", "video", "voice", "gif", "file", "sticker", "location", "contact", "poll"]
TEXTL = ["link", "phone", "mention", "hashtag", "forward", "reply", "english", "persian", "edit"]
NUM = {"flood": ("flood", 0, 30, 1, 5, "🌊 ضد اسپم: حداکثر پیام در ۱۰ ثانیه (۰ = خاموش)", "pr"),
       "dupe": ("dupe", 0, 10, 1, 1, "♻️ ضد تکرار: چند پیام تکراری مجاز است (۰ = خاموش)", "pr"),
       "slow": ("slow", 0, 600, 5, 30, "🐢 حالت آهسته: حداقل فاصله‌ی پیام‌ها به ثانیه (۰ = خاموش)", "pr"),
       "maxlen": ("max_len", 0, 4000, 50, 500, "📏 حداکثر طول پیام (۰ = خاموش)", "pr"),
       "raid": ("raid_n", 0, 50, 1, 5, "🛡 ضد حمله: چند نفر خطاکار در ۶۰ ثانیه گروه را قفل کند (۰ = خاموش)", "pr"),
       "prob": ("probation", 0, 50, 1, 5, "🆕 محدودیت تازه‌وارد: تا چند پیام اول لینک و رسانه ممنوع (۰ = خاموش)", "pr"),
       "mw": ("max_warns", 1, 20, 1, 5, "⚠️ سقف اخطار تا اجرای مجازات", "wr"),
       "wd": ("warn_days", 0, 365, 1, 7, "⏳ انقضای اخطار به روز (۰ = هرگز)", "wr"),
       "xpc": ("xp_cap", 10, 5000, 10, 100, "⭐ سقف تجربه روزانه از پیام‌ها", "rw"),
       "gcap": ("game_cap", 0, 5000, 50, 200, "💰 سقف جایزه‌ی روزانه‌ی بازی‌ها (سکه)", "rw"),
       "gmul": ("game_mult", 10, 500, 10, 50, "🎁 ضریب جایزه‌ی بازی‌ها (٪)", "rw")}
def grid(btns, per=3): return [btns[i:i + per] for i in range(0, len(btns), per)]
def short(s, n=10): return s if len(s) <= n else s[:n - 1] + "…"
def ox(v): return "✅" if v else "⬜️"
def BK(view, *a): return ("p|" + "|".join((view,) + a), "⬅️ بازگشت")

def recent_users(chat):
    return [u for u, _ in sorted(snips[chat].items(), key=lambda x: -x[1][2])]

def lock_btn(g, k, view): return (f"p|l|{k}|{view}", ("🔒 " if k in g["locks"] else "🔓 ") + LOCKS[k])

def V_lk(st, uid, gid, g):
    return "🔒 قفل‌ها\nدسته را انتخاب کنید:", [
        [("p|lkm", "📎 رسانه"), ("p|lkt", "🔤 متن و لینک"), lock_btn(g, "all", "lk")], [BK("gh")]]

def V_lkm(st, uid, gid, g): return "📎 قفل رسانه‌ها (🔒 = ممنوع)", grid([lock_btn(g, k, "lkm") for k in MEDIA]) + [[BK("lk")]]
def V_lkt(st, uid, gid, g): return "🔤 قفل متن و لینک (🔒 = ممنوع)", grid([lock_btn(g, k, "lkt") for k in TEXTL]) + [[BK("lk")]]

def V_pr(st, uid, gid, g):
    b = lambda key, lab: (f"p|n|{key}", f"{lab} {g[NUM[key][0]]}")
    return "🛡 محافظت و ضد اسپم\nروی هر مورد بزنید تا مقدارش را تغییر دهید.", [
        [b("flood", "🌊 اسپم"), b("dupe", "♻️ تکرار"), b("slow", "🐢 آهسته")],
        [b("maxlen", "📏 طول"), b("raid", "🛡 ضدحمله"), b("prob", "🆕 تازه‌وارد")],
        [("p|t|smart|pr", f"{ox(g['smart'])} هوشمند"), ("p|nt", f"🌙 شبانه {ox(g['night']['on'])}"), BK("gh")]]

def V_n(st, uid, gid, g, key):
    f, lo, hi, sm, bg, label, parent = NUM[key]
    steps = [-bg, -sm, sm, bg] if sm != bg else [-sm, sm]
    row = [(f"p|s|{key}|{x}", f"{x:+d}") for x in steps]
    return f"{label}\nمقدار فعلی: {g[f]}", [row, [(f"p|s|{key}|set", "⏹ خاموش" if lo == 0 else f"حداقل ({lo})"), BK(parent)]]

def V_nt(st, uid, gid, g):
    n = g["night"]
    return (f"🌙 قفل شبانه (ساعت سرور)\n{'فعال' if n['on'] else 'غیرفعال'} — از ساعت {n['from']} تا {n['to']}"), [
        [("p|t|night|nt", f"{ox(n['on'])} فعال")],
        [("p|na|from|-1", "از −۱"), ("p|na|from|1", "از +۱"), ("p|na|to|-1", "تا −۱"), ("p|na|to|1", "تا +۱")], [BK("pr")]]

def V_wr(st, uid, gid, g):
    return (f"⚠️ اخطار و مجازات\nسقف {g['max_warns']} | انقضا {g['warn_days']} روز | مجازات: {'بن' if g['punish'] == 'ban' else 'سکوت ۲۴ ساعته'}"), [
        [("p|n|mw", f"⚠️ سقف {g['max_warns']}"), ("p|n|wd", f"⏳ انقضا {g['warn_days']}"), ("p|a|pn|wr", "⚖️ " + ("بن" if g["punish"] == "ban" else "سکوت"))],
        [("p|a|cw|wr", "🧹 ریست اخطارها"), ("p|a|um|wr", "🔊 رفع سکوت‌ها"), BK("gh")]]

def V_tx(st, uid, gid, g):
    return "📝 فیلترها و پیام اخطار", [[("p|ls|words|0", "🚫 کلمات"), ("p|ls|allow|0", "✅ لینک مجاز"), ("p|mg|0", "✍️ پیام اخطار")], [BK("gh")]]

def V_ls(st, uid, gid, g, key, page="0"):
    items = lst_items(g, key)
    pages = max(1, -(-len(items) // PAGE))
    p = min(max(int(page), 0), pages - 1)
    chunk = items[p * PAGE:(p + 1) * PAGE]
    text = f"{LISTS[key]} ({len(items)})\n" + ("\n".join(f"{p * PAGE + i}) {short(x, 40)}" for i, x in enumerate(chunk, 1)) or "خالی است.")
    rows = grid([(f"p|d|{key}|{p * PAGE + i}", f"🗑 {p * PAGE + i + 1}") for i in range(len(chunk))])
    nav = ([(f"p|ls|{key}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"p|ls|{key}|{p + 1}", "▶️")] if p < pages - 1 else [])
    return text, rows + ([nav] if nav else []) + [[(f"p|ad|{key}", "➕ افزودن"), BK(LIST_PARENT[key])]]

def V_wl(st, uid, gid, g):
    return ("👋 خوشامد و قوانین (فقط‌خواندنی)\nمتن همه‌ی پیام‌های ربات را فقط سازنده می‌نویسد.\n\n"
            f"👋 خوشامد: {g['welcome'] or 'خاموش'}\n\n📜 قوانین:\n{g['rules']}"), [[BK("gh")]]

def V_fc(st, uid, gid, g):
    text = "🔗 عضویت اجباری\n" + ("\n".join(f"{i}) {t['title']} {t['link']}" for i, t in enumerate(g["force"], 1)) or "خاموش")
    rows = grid([(f"p|d|fc|{i}", f"🗑 {i + 1}") for i in range(len(g["force"]))])
    cands = st.get("fcands") or []
    if cands:
        text += "\n\nمقصد را از فهرست انتخاب کنید:\n" + "\n".join(f"{i}) {t}" for i, (_, t) in enumerate(cands, 1))
        rows += grid([(f"p|fp|{i}", f"✔️ {i + 1}") for i in range(len(cands))])
    return text, rows + [[("p|ad|force", "➕ افزودن لینک"), BK("gh")]]

def V_gm(st, uid, gid, g):
    return (f"🎮 بازی و امتیاز — بازی: {'روشن' if g['game'] else 'خاموش'}\nفعال‌سازی بازی فقط توسط سازنده‌ی ربات انجام می‌شود."), [
        [("p|t|xp_on|gm", f"{ox(g['xp_on'])} تجربه"), ("p|rw", "💰 پاداش‌ها"), ("p|rs", "♻️ ریست")], [BK("gh")]]

def V_rw(st, uid, gid, g):
    return "💰 پاداش‌ها", [[("p|n|xpc", f"⭐ تجربه {g['xp_cap']}"), ("p|n|gcap", f"💰 سقف {g['game_cap']}"), ("p|n|gmul", f"🎁 ضریب {g['game_mult']}٪")], [BK("gm")]]

def V_rs(st, uid, gid, g):
    return "⚠️ همه‌ی تجربه و سکه‌ی این گروه پاک می‌شود. مطمئنید؟ (فقط مالک)", [[("p|a|rsy", "✅ بله، ریست کن"), ("p|gm", "❌ انصراف")]]

def V_us(st, uid, gid, g, page="0"):
    rec = recent_users(gid)
    p = max(int(page), 0)
    chunk = rec[p * PAGE:(p + 1) * PAGE] or rec[:PAGE]
    st["ulist"] = chunk
    text = "👥 کاربران اخیر (برای مدیریت، شماره را بزنید)\n" + (
        "\n".join(f"{i}) {short(pname(g, u), 14)}: «{snips[gid][u][0]}»" for i, u in enumerate(chunk, 1)) or "هنوز پیامی ندیده‌ام.")
    rows = grid([(f"p|u|{i}", str(i + 1)) for i in range(len(chunk))])
    nav = ([(f"p|us|{p - 1}", "◀️")] if p > 0 else []) + ([(f"p|us|{p + 1}", "▶️")] if (p + 1) * PAGE < len(rec) else [])
    return text, rows + ([nav] if nav else []) + [[BK("gh")]]

def user_info(gid, g, t):
    r = {"owner": "مالک", "admin": "مدیر"}.get(role(gid, t), "عضو")
    return (f"ℹ️ {pname(g, t)}\nآیدی: …{t[-8:]} | نقش: {r}\nپیام‌ها: {g['users'].get(t, 0)} | اخطار: {nwarn(g, t)}\n"
            f"سکوت: {'بله' if g['muted'].get(t, 0) > time.time() else 'خیر'} | بن‌شده: {'بله' if t in g['banned'] else 'خیر'} | "
            f"ویژه: {'بله' if t in g['vips'] else 'خیر'}")

def V_u(st, uid, gid, g, i="0"):
    ul = st.get("ulist") or []
    if not (i.isdecimal() and int(i) < len(ul)): return V_us(st, uid, gid, g)
    t = st["ucur"] = ul[int(i)]
    return user_info(gid, g, t), [
        [("p|ua|warn", "⚠️ اخطار"), ("p|ua|mute", "🔇 سکوت"), ("p|ua|unmute", "🔊 رفع سکوت")],
        [("p|ua|ban", "⛔️ بن"), ("p|ua|unban", "✅ آنبن"), ("p|ua|purge", "🧹 حذف پیام‌ها")],
        [("p|ua|vip", "⭐ ویژه"), ("p|ua|adm", "🛡 مدیر"), ("p|ua|gban", "🌍 بن سراسری")],
        [("p|ua|gift", "🎁 ۱۰۰ سکه"), ("p|us|0", "⬅️ کاربران")]]

def V_bk(st, uid, gid, g):
    return "💾 پشتیبان‌گیری از تنظیمات این گروه", [[("p|a|bkx|bk", "📤 ارسال پشتیبان"), ("p|ad|restore", "📥 بازیابی"), BK("gh")]]

VIEWS = {"lk": V_lk, "lkm": V_lkm, "lkt": V_lkt, "pr": V_pr, "n": V_n, "nt": V_nt, "wr": V_wr,
         "tx": V_tx, "ls": V_ls, "wl": V_wl, "fc": V_fc, "gm": V_gm, "rw": V_rw, "rs": V_rs, "us": V_us,
         "u": V_u, "bk": V_bk}

def user_action(gid, g, actor, target, what, mine):
    now, ar, tr = time.time(), role(gid, actor), role(gid, target)
    if what in ("warn", "mute", "ban") and (tr == "owner" or ((tr == "admin" or target in g["admins"]) and ar != "owner")):
        return "این کاربر مدیر است."
    if what == "warn": return warn(gid, g, target)
    if what == "mute":
        g["muted"][target] = now + 3600
        log(g, f"🔇 سکوت ۱ ساعته: {target[-8:]}")
        return "🔇 یک ساعت سکوت شد."
    if what == "unmute":
        g["muted"].pop(target, None)
        return "🔊 سکوت برداشته شد."
    if what == "ban": return ban(gid, g, target)
    if what == "unban": return unban(gid, g, target)
    if what == "vip":
        g["vips"].remove(target) if target in g["vips"] else g["vips"].append(target)
        return "⭐ وضعیت ویژه تغییر کرد."
    if what in ("adm", "gban") and ar != "owner": return "فقط مالک گروه می‌تواند این کار را بکند."
    if what == "adm":
        g["admins"].remove(target) if target in g["admins"] else g["admins"].append(target)
        return "🛡 وضعیت مدیر دستی تغییر کرد."
    if what == "gban": return gban(target, mine)
    if what == "purge":
        n = 0
        for m, s in [x for x in senders[gid] if x[1] == target][-30:]:
            n += delete(gid, m)
            time.sleep(0.2)
        return f"🧹 {n} پیام پاک شد."
    if what == "gift":
        if not g["game"]: return "حالت بازی خاموش است."
        award(gid, g, target, coins=100)
        log(g, f"🎁 ۱۰۰ سکه از {actor[-8:]} به {target[-8:]}")
        return "🎁 ۱۰۰ سکه داده شد."
    return ""

# ---------- رابط شیشه‌ای: منوی گروه برای اعضا ----------
GAME_ROWS = [[("g|quiz", "🧠 کوییز"), ("g|word", "🔤 حدس کلمه"), ("g|riddle", "🧩 معما")],
             [("g|math", "➗ ریاضی"), ("g|guess", "🔢 حدس عدد"), ("h|td", "🎭 جرعت حقیقت")], [("h|tdc", "🔗 جرعت حقیقت زنجیره‌ای")]]
SHOP_CODE = {v[0]: k for k, v in SHOP.items()}

def hub_text(g):
    return T("hub", g, group=g["name"]) + ("" if g["game"] else "\n(بخش بازی فعلاً خاموش است؛ فقط سازنده‌ی ربات می‌تواند آن را فعال کند.)")

def post_hub(chat, g):
    r = send(chat, hub_text(g), inline=HUB_ROWS)
    if r and r.get("message_id"): g["hub"] = str(r["message_id"])

def gate(chat, g, uid):
    """دکمه‌ها برای همه دیده می‌شوند؛ مجوز (سکوت/عضویت اجباری) سمت سرور بررسی می‌شود."""
    if is_staff(chat, g, uid): return True
    if g["muted"].get(uid, 0) > time.time(): return False
    if g["force"]:
        missing = joined_all(chat, g, uid)
        if missing:
            notice(chat, T("force_need", g, user=pname(g, uid), list="\n".join(f"• {t['title']} {t['link']}" for t in missing)),
                   inline=[[("h|jn", "✅ عضو شدم")]], secs=25)
            return False
    return True

def typed(chat, g, uid, text, mid):
    """ورودی متنیِ ناگزیر (نه دستور): نام دلخواه و سوال جرعت حقیقت. True = پیام مصرف شد."""
    w = gwait.get((chat, uid))
    if w and w[1] > time.time():
        gwait.pop((chat, uid))
        bad = (not 2 <= len(text) <= 20 or has_bad(text) or re.search(r"[@#/\\]|http|www|\.(ir|com|org|net)", text, re.I)
               or any(norm(x) in norm(text) for x in g["words"] if x))
        if bad: notice(chat, "نام باید ۲ تا ۲۰ حرف باشد و لینک، آیدی یا کلمه‌ی ممنوع نداشته باشد.", reply=mid, secs=12)
        else:
            P(g, uid)["nick"] = text
            notice(chat, f"✅ نام شما: {text}", reply=mid, secs=12)
        return True
    s = tod.get(chat)
    if s and s["state"] == "question" and uid == s["cur"] and len(text) >= 3:
        err = tod_ask(chat, g, uid, s["target"], s["kind"], text, mid)
        if err: notice(chat, err, reply=mid, secs=15)
        return True
    return False

# ---------- پیام‌های ربات: همه را فقط «سازنده» می‌نویسد (مالک و مدیر نمی‌توانند ویرایش کنند) ----------
MSGS = [  # (کلید، عنوان در پنل سازنده، متن پیش‌فرض، متغیرهای مجاز)
    ("w_link", "⚠️ اخطار لینک", "🚫 {user}، ارسال لینک در این گروه مجاز نیست.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_phone", "⚠️ اخطار شماره تلفن", "🚫 {user}، ارسال شماره تلفن مجاز نیست.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_mention", "⚠️ اخطار آیدی/هشتگ", "🚫 {user}، ارسال آیدی یا هشتگ مجاز نیست.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_media", "⚠️ اخطار رسانه", "🚫 {user}، ارسال این نوع محتوا در گروه مجاز نیست.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_forward", "⚠️ اخطار فوروارد", "🚫 {user}، فوروارد پیام مجاز نیست.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_lang", "⚠️ اخطار زبان", "🚫 {user}، لطفاً از زبان مجاز گروه استفاده کنید.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_word", "⚠️ اخطار کلمه ممنوع", "🚫 {user}، پیام شما کلمه‌ی ممنوع داشت.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_spam", "⚠️ اخطار اسپم/تکرار", "🚫 {user}، لطفاً اسپم یا پیام تکراری نفرستید.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_len", "⚠️ اخطار طول پیام", "🚫 {user}، پیام شما بیش از حد طولانی است.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_newbie", "⚠️ اخطار تازه‌وارد", "🚫 {user}، کاربران جدید تا چند پیام اول اجازه‌ی ارسال لینک و رسانه ندارند.\n{warn}", "{user} {reason} {warn} {group}"),
    ("w_other", "⚠️ اخطار عمومی", "🚫 {user}، {reason}.\n{warn}", "{user} {reason} {warn} {group}"),
    ("warn_n", "شمارنده‌ی اخطار", "⚠️ اخطار {count} از {max}", "{count} {max}"),
    ("p_ban", "مجازات: بن", "⛔️ {user} به‌دلیل اخطارهای زیاد بن شد.", "{user}"),
    ("p_mute", "مجازات: سکوت", "🔇 {user} به‌دلیل اخطارهای زیاد ۲۴ ساعت سکوت شد.", "{user}"),
    ("shield", "سپر اخطار", "🛡 سپر {user} یک اخطار را خنثی کرد.", "{user}"),
    ("flood", "اسپم سریع", "🌊 {user}، به دلیل اسپم ۵ دقیقه سکوت شدید.", "{user}"),
    ("raid", "ضد حمله", "🚨 حمله شناسایی شد؛ گروه ۱۰ دقیقه قفل شد.", "{group}"),
    ("force_need", "عضویت اجباری: نیاز", "⛔️ {user}، برای ارسال پیام ابتدا عضو شوید و بعد «عضو شدم» را بزنید:\n{list}", "{user} {list}"),
    ("force_ok", "عضویت اجباری: تأیید", "✅ عضویت شما تأیید شد.", ""),
    ("force_no", "عضویت اجباری: هنوز نه", "❌ هنوز عضو نیستید:\n{list}", "{list}"),
    ("off", "قابلیت غیرفعال", "⛔️ این قابلیت برای این گروه فعال نیست؛ فقط سازنده‌ی ربات می‌تواند آن را فعال کند.", ""),
    ("game_off", "بازی خاموش", "🎮 بازی در این گروه خاموش است. مالک گروه می‌تواند از پنل روشنش کند.", ""),
    ("staff_only", "فقط مدیران", "⛔️ فقط مالک و مدیران گروه می‌توانند پنل مدیریت را باز کنند.", ""),
    ("hub", "متن منوی گروه", "🎮 منوی گروه «{group}»\nبرای هر کار، دکمه‌ی مربوط را بزنید.", "{group}"),
    ("report_ok", "گزارش ثبت شد", "✅ گزارش شما برای مدیران ارسال شد.", ""),
    ("report_off", "گزارش غیرفعال", "مدیران هنوز دریافت گزارش را فعال نکرده‌اند.", ""),
    ("win", "برنده‌ی بازی", "🏆 {user} برنده شد! پاسخ: {answer}\n{reward}", "{user} {answer} {reward}"),
    ("timeup", "پایان زمان بازی", "⌛️ وقت تمام شد! پاسخ: {answer}", "{answer}"),
    ("levelup", "ارتقای سطح", "🎉 {user} به سطح {level} رسید! ({title}) +{coins} سکه", "{user} {level} {title} {coins}"),
    ("ach", "دستاورد", "🎖 دستاورد جدید برای {user}: {label} (+۵۰ سکه)", "{user} {label}"),
    ("daily_ok", "جایزه‌ی روزانه", "🎁 جایزه‌ی روزانه: +{coins} سکه و +۲۰ تجربه | روز پیاپی: {streak}", "{coins} {streak}"),
    ("daily_wait", "جایزه‌ی روزانه: صبر", "⏳ جایزه‌ی امروز را گرفته‌اید. {hours} ساعت و {minutes} دقیقه‌ی دیگر.", "{hours} {minutes}"),
    ("assist_fb", "دستیار: پاسخ پیش‌فرض", "{user}، متوجه نشدم 😅 از دکمه‌ها کمک بگیر یا سوالت را ساده‌تر بپرس.", "{user} {name}"),
    ("start", "پیام شروع در پیوی", "سلام! 👋 من ربات مدیریت گروه هستم.\nمرا در گروه عضو و ادمین کنید، سپس هر پیامی اینجا بفرستید تا پنل باز شود.", ""),
    ("buy_ok", "خرید تأیید شد", "✅ قابلیت «{feature}» برای این گروه فعال شد.{extra}", "{feature} {extra}"),
    ("buy_no", "خرید رد شد", "❌ پرداخت قابلیت «{feature}» تأیید نشد؛ لطفاً با سازنده‌ی ربات در تماس باشید.", "{feature}"),
    ("pv_nogroup", "پیوی: بدون گروه", "شما مالک یا مدیر هیچ گروهی که ربات در آن است نیستید.\nبرای ثبت‌شدن به‌عنوان مالک، با سازنده‌ی ربات تماس بگیرید.", "")]
MSG_DEF = {k: d for k, _, d, _ in MSGS}

def fill(text, **v):
    """جایگزینی امن {متغیر}ها (بدون ارزیابی کد)؛ متغیر ناشناخته دست‌نخورده می‌ماند."""
    return re.sub(r"\{(\w+)\}", lambda m: str(v.get(m.group(1), m.group(0))), text)

def T(key, g=None, **v):
    """پیام ربات: سفارشی‌ی گروه (فقط سازنده) ← سفارشی‌ی سراسری (فقط سازنده) ← پیش‌فرض."""
    return fill(((g or {}).get("msgs") or {}).get(key) or db["bot"]["msgs"].get(key) or MSG_DEF[key], **v)

def warn_cat(reason):
    r = str(reason)
    if "کاربر جدید" in r: return "newbie"
    for cat, keys in (("spam", ("تکراری", "ایموجی", "چندخطی", "حروف بزرگ")), ("len", ("کاراکتر",)), ("word", ("کلمه ممنوع",)),
                      ("phone", ("شماره تلفن",)), ("link", ("لینک",)), ("mention", ("آیدی", "هشتگ")), ("forward", ("فوروارد",)),
                      ("lang", ("انگلیسی", "فارسی")), ("media", ("عکس", "فیلم", "صدا", "گیف", "فایل", "استیکر", "موقعیت", "مخاطب", "نظرسنجی"))):
        if any(k in r for k in keys): return cat
    return "other"

def tod_bank(kind):
    B = db["bot"]
    if "tod" not in B: B["tod"] = {"truth": list(TRUTHS), "dare": list(DARES)}
    return B["tod"][kind]

# ---------- پاسخ خودکار (کلیدواژه ← پاسخ؛ فقط سازنده می‌نویسد) ----------
AR_DEFAULT = [{"k": "ربات", "r": "بله {user}؟ من اینجام! 🤖 برای گفت‌وگو اسم «دستیار» را در پیام بنویس یا از دکمه‌های منوی گروه استفاده کن.", "m": "exact"}]
ar_last = {}

def autoreplies():
    B = db["bot"]
    if "autoreply" not in B: B["autoreply"] = copy.deepcopy(AR_DEFAULT)
    return B["autoreply"]

def autoreply(chat, g, uid, text, mid):
    if not text or not fon(g, "replies"): return False
    t = " " + re.sub(r"[^\w\s]", " ", norm(text)) + " "
    for a in autoreplies():
        k = norm(a["k"]).strip()
        if k and (t.strip() == k or (a.get("m") == "has" and f" {k} " in t)):
            if time.time() - ar_last.get((chat, k), 0) < 20: return True      # ضد اسپم
            ar_last[(chat, k)] = time.time()
            send(chat, fill(a["r"], user=pname(g, uid), group=g["name"]), reply=mid)
            return True
    return False

# ---------- دستیار (worker) گفت‌وگو و راهنمایی؛ گفت‌وگوها و شخصیت را سازنده می‌نویسد ----------
ASSIST_DEFAULT = {
    "name": "دستیار", "on": True,
    "persona": "تو «دستیار» یک گروه روبیکا هستی. مؤدب، صمیمی و کوتاه فارسی صحبت کن و اعضا را به استفاده از دکمه‌های منوی گروه (پروفایل، جایزه، بازی‌ها، قوانین، گزارش) راهنمایی کن.",
    "intents": [
        {"k": ["سلام", "درود", "وقت بخیر", "صبح بخیر", "شب بخیر"], "r": ["سلام {user}! 👋 من {name} هستم؛ هر سوالی درباره‌ی گروه یا بازی داشتی بپرس.", "درود {user}! 😊 چه کمکی از من برمیاد؟"]},
        {"k": ["حالت", "چطوری", "خوبی"], "r": ["من خوبم {user}، مرسی که پرسیدی! 🌟 تو چطوری؟", "عالیم! امیدوارم تو هم خوب باشی 😊"]},
        {"k": ["راهنما", "کمک", "چیکار", "چه کاری", "چطور", "چی کار"], "r": ["{user}، همه‌چیز با دکمه‌هاست! 👇 از «راهنما» شروع کن."], "btn": True},
        {"k": ["قوانین", "قانون", "مقررات"], "r": ["📜 قوانین گروه:\n{rules}"], "btn": True},
        {"k": ["بازی", "سرگرمی", "جایزه", "سکه", "امتیاز"], "r": ["{user}، بازی، جایزه‌ی روزانه و فروشگاه همه در «منوی گروه» است 🎮"], "btn": True},
        {"k": ["ممنون", "مرسی", "تشکر", "دمت گرم"], "r": ["خواهش می‌کنم {user}! 🌹", "قابلی نداشت 😊"]},
        {"k": ["جوک", "بخندون", "شوخی"], "r": ["یه نفر رفت پیش دکتر گفت: دکتر من فراموشکارم. دکتر گفت: از کی؟ گفت: از چی؟ 😄",
                                              "گفتم رژیم می‌گیرم؛ یخچال گفت: بذار فکر کنم... بعد در رو باز کرد 😅",
                                              "کامپیوتر گفت: من خسته‌م! گفتم: تو که کار نمی‌کنی. گفت: از صبح ریستارت نشدم 😂"]},
        {"k": ["خداحافظ", "فعلا", "شب خوش", "بای"], "r": ["خداحافظ {user}! 👋", "شب خوش {user} 🌙"]},
        {"k": ["کی هستی", "تو کی", "اسمت چیه", "کیستی"], "r": ["من {name}، دستیار این گروهم؛ به شما راهنمایی و کمک می‌کنم 🤖"]}]}
ASSIST_BTNS = [[("h|hp|0", "📖 راهنما"), ("h|ru", "📜 قوانین"), ("h|gm", "🎲 بازی‌ها")]]
ast_user, ast_grp, ast_hist = {}, {}, defaultdict(list)

def assistant(): return db["bot"].setdefault("assistant", copy.deepcopy(ASSIST_DEFAULT))

def ai_chat(persona, text):
    """اختیاری: هر سرویس سازگار با chat/completions (AI_API_URL, AI_API_KEY, AI_MODEL). بدون ذخیره‌ی تاریخچه."""
    try:
        r = requests.post(AI_API_URL, timeout=15, headers={"Authorization": "Bearer " + AI_API_KEY}, json={
            "model": AI_MODEL, "max_tokens": 200, "temperature": 0.7, "messages": [
                {"role": "system", "content": persona + "\nفقط فارسی، کوتاه (حداکثر ۳ جمله) و مؤدب پاسخ بده. به پیام‌های دیگر اعضا و اطلاعات خصوصی دسترسی نداری و ادعایش را نکن."},
                {"role": "user", "content": text}]})
        return (r.json()["choices"][0]["message"]["content"] or "").strip()[:500] or None
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        err_log("دستیار", "پاسخ هوش مصنوعی دریافت نشد")
        return None

def _ai_job(chat, g, who, text, mid, A):
    send(chat, ai_chat(A["persona"], text) or T("assist_fb", g, user=who, name=A["name"]), reply=mid)

def assistant_reply(chat, g, uid, text, msg, mid):
    """فقط وقتی اسم دستیار در پیام باشد یا روی پیام خود ربات ریپلای شود پاسخ می‌دهد؛ با محدودیت نرخ."""
    A = assistant()
    if not (A["on"] and fon(g, "assistant") and text): return False
    t = " " + re.sub(r"[^\w\s]", " ", norm(text)) + " "
    nm = norm(A["name"]).strip()
    rid = str(msg.get("reply_to_message_id") or "")
    addressed = bool((nm and f" {nm} " in t) or (rid and rid in bot_msgs[chat]))
    ready = chat_data.reply(text, addressed, A["name"])
    if not (addressed or ready): return False
    now = time.time()
    if now - ast_user.get((chat, uid), 0) < 15 or now - ast_grp.get(chat, 0) < 3: return True
    hist = ast_hist[chat] = [x for x in ast_hist[chat] if now - x < 3600]
    if len(hist) >= 120: return True
    ast_user[(chat, uid)] = ast_grp[chat] = now
    hist.append(now)
    who, body = pname(g, uid), (" " + t.replace(f" {nm} ", " ") + " ")
    if ready:
        send(chat, ready, reply=mid)
        return True
    for it in A["intents"]:
        if any(f" {norm(k).strip()} " in body for k in it["k"] if k.strip()) and it["r"]:
            send(chat, fill(random.choice(it["r"]), user=who, name=A["name"], group=g["name"], rules=g["rules"]), reply=mid,
                 inline=ASSIST_BTNS if it.get("btn") else None)
            return True
    if AI_API_URL and AI_API_KEY:
        threading.Thread(target=_ai_job, args=(chat, g, who, text[:300], mid, A), daemon=True).start()
        return True
    send(chat, T("assist_fb", g, user=who, name=A["name"]), reply=mid, inline=ASSIST_BTNS)
    return True

# ---------- فهرست‌های قابل ویرایش توسط مالک/مدیر (فقط فیلتر؛ هیچ پیامی از ربات نیست) ----------
LISTS = {"words": "🚫 کلمات ممنوع", "allow": "✅ لینک‌های مجاز"}
LIST_PARENT = {"words": "tx", "allow": "tx"}
PROMPTS = {"words": "کلمه‌ی ممنوع را بفرستید:", "allow": "دامنه‌ی مجاز را بفرستید (مثل rubika.ir):",
           "force": "لینک کانال یا گروه را بفرستید (اگر لینک تبدیل نشد، شناسه c0.../g0... را بعد از لینک بنویسید):",
           "restore": "متن پشتیبان را بچسبانید:"}

def lst_items(g, key): return list(g["words"] if key == "words" else g["allow"])

def lst_delete(g, key, i):
    L = g["words"] if key == "words" else g["allow"]
    if 0 <= i < len(L): L.pop(i)

def apply_wait(chat, uid, st, text):
    key, gid = st.pop("wait")
    g, t, flash = group(gid), text.strip(), "✅ انجام شد."
    back = ("ls", key, "0") if key in LIST_PARENT else {"force": ("fc",), "restore": ("bk",)}[key]
    if key in ("words", "allow"):
        v = t.lower() if key == "allow" else t
        if 1 <= len(v) <= 40 and v not in g[key]: g[key].append(v)
        else: flash = "نامعتبر یا تکراری است."
    elif key == "force": flash, st["fcands"] = force_add(gid, g, uid, t)
    elif key == "restore": flash = restore(g, t)
    st["msg"] = None                       # پنل تازه زیر آخرین پیام نمایش داده می‌شود
    show_view(chat, uid, st, *back, flash=flash)

HELP_MEMBER = {
    "0": ("📖 راهنمای اعضا\n\nدر این گروه همه‌چیز با دکمه انجام می‌شود؛ دستور تایپی لازم نیست.\n"
          "👤 پروفایل: سطح، تجربه، سکه، دستاوردها\n🎁 جایزه: جایزه‌ی روزانه (هرچه روز پیاپی‌تر، بیشتر)\n"
          "🎯 چالش: ۱۵ پیام معنادار در روز = جایزه\n🏅 جدول: برترین‌ها بر اساس تجربه، سکه و پیام\n"
          "🛒 فروشگاه: تقویت، سپر، بلیط و ستاره\n✏️ نام من: نام نمایشی دلخواه (یک پیام می‌نویسید)\n"
          "🤖 اسم دستیار را در پیامتان بنویسید یا روی پیام ربات ریپلای کنید تا با شما گفت‌وگو و راهنمایی کند.\n"
          "اگر منو را ندیدید، از مالک یا مدیر بخواهید از پنل دوباره ارسالش کنند. (بخش بازی فقط وقتی سازنده فعالش کرده باشد کار می‌کند.)"),
    "1": ("🎲 بازی‌ها\n\n🧠 کوییز: ۴ دکمه؛ هر نفر یک‌بار جواب می‌دهد (۴۵ ثانیه)\n🔤 حدس کلمه / 🧩 معما / ➗ ریاضی: جواب را تایپ کنید\n"
          "🔢 حدس عدد: عددی بین ۱ تا ۱۰۰؛ هر نفر ۶ حدس\n🎡 چرخ شانس: روزی یک‌بار رایگان، بعد با بلیط\n"
          "برنده‌ی هر بازی سکه و تجربه می‌گیرد؛ سقف جایزه‌ی روزانه وجود دارد.\n🛡 سپر اخطار را در فروشگاه بخرید؛ اولین اخطار شما را خنثی می‌کند."),
    "2": ("🎭 جرعت حقیقت\n\n۱) یک نفر «جرعت حقیقت» را از منوی بازی‌ها می‌زند.\n۲) بقیه دکمه‌ی «من هستم» را می‌زنند (۶۰ ثانیه، حداکثر ۲۰ نفر).\n"
          "۳) سازنده‌ی دور (یا مدیر) «شروع» را می‌زند؛ بازیکن‌ها شماره می‌گیرند.\n۴) نوبت از شماره ۱ شروع می‌شود؛ هر نفر در نوبتش از دکمه‌ها "
          "هدف را انتخاب می‌کند، حقیقت یا جرعت را می‌زند و سوال را تایپ می‌کند.\n۵) دکمه‌ی «بعدی» فقط برای همان دو نفر باز است و بعد از زدن قفل می‌شود."),
    "3": ("🚨 گزارش، قوانین و عضویت\n\n📜 قوانین: قوانین گروه را نشان می‌دهد.\n🚨 گزارش: کاربر خاطی را از فهرست انتخاب می‌کنید؛ گزارش و پیامش برای مدیران می‌رود.\n"
          "🔗 اگر عضویت اجباری فعال باشد، تا در کانال یا گروه تعیین‌شده عضو نشوید پیام‌هایتان حذف می‌شود؛ بعد از عضویت دکمه‌ی «عضو شدم» را بزنید.")}
HELP_ADMIN = {
    "0": ("📖 راهنمای مدیریت\n\nپنل فقط برای مالک و مدیران باز می‌شود: در پیوی ربات (هر پیامی بفرستید) یا در گروه با دکمه‌ی «🛡 مدیریت» منوی گروه.\n"
          "هر تغییر روی همان گروه اعمال می‌شود و گروه‌های دیگر را تغییر نمی‌دهد.\nمقدارهای عددی را با دکمه‌های − و + تنظیم کنید؛ کلمات و لینک‌ها را بعد از «افزودن» تایپ می‌کنید.\n"
          "متن اخطارها، خوشامد، قوانین و همه‌ی پیام‌های ربات را فقط سازنده‌ی ربات می‌نویسد؛ فعال‌سازی بازی و بعضی قابلیت‌ها هم فقط با سازنده است."),
    "1": ("🔒 قفل‌ها و محافظت\n\nقفل‌ها: رسانه (عکس، فیلم، صدا، گیف، فایل، استیکر، موقعیت، مخاطب، نظرسنجی) و متن (لینک، شماره تلفن، آیدی، هشتگ، فوروارد، ریپلای، انگلیسی، فارسی، ویرایش پیام).\n"
          "محافظت: ضد اسپم، ضد تکرار، حالت آهسته، حداکثر طول، ضد حمله، محدودیت تازه‌وارد، اسپم هوشمند و قفل شبانه.\n🚨 قفل اضطراری: ۱۰ دقیقه کل گروه قفل می‌شود."),
    "2": ("👥 کاربران و مجازات\n\nپنل ← کاربران: کاربران اخیر را با شماره انتخاب کنید؛ اقدام‌ها: اخطار، سکوت، رفع سکوت، بن، آنبن، حذف پیام‌ها، ویژه، مدیر، بن سراسری، هدیه‌ی سکه.\n"
          "اخطار ← سقف و انقضای اخطار و نوع مجازات (بن یا سکوت ۲۴ ساعته) را تعیین می‌کند. مدیران و مالک از مجازات معاف‌اند."),
    "3": ("📝 فیلترها، پیام اخطار و عضویت اجباری\n\nفیلترها: کلمات ممنوع و لینک‌های مجاز. ✍️ پیام اخطار: اگر خریده باشید متن اخطارها را خودتان می‌نویسید (بدون ناسزا، لینک و آیدی)؛ بقیه‌ی پیام‌ها و خوشامد و قوانین فقط‌خواندنی‌اند.\n"
          "عضویت اجباری (در صورت فعال‌بودن برای گروه): لینک کانال/گروه را بدهید؛ ربات فقط وقتی فعال می‌کند که بتواند عضویت را واقعاً بررسی کند."),
    "4": ("🎮 بازی، خرید و گزارش‌ها\n\n🛒 خرید قابلیت‌ها (فقط مالک): بازی، پیام اخطار اختصاصی و عضویت اجباری را می‌توانید بخرید؛ بعد از پرداخت کد پیگیری را بفرستید و سازنده تأیید می‌کند. قیمت‌ها در همان صفحه است. روشن‌کردن بازی فقط با سازنده‌ی ربات است. اگر روشن باشد: تجربه‌ی پیام‌ها، پاداش‌ها (سقف تجربه، سقف جایزه، ضریب) و ریست بازی (با تأیید مالک) در پنل است.\n"
          "آمار ← «گزارش به این چت»: گزارش‌های مدیریتی و گزارش اعضا به پیوی شما می‌آید. پشتیبان: تنظیمات گروه (فقط فیلترها و عددها) را به‌صورت متن بگیرید و بازیابی کنید.")}
HELP_BUILDER = {
    "0": ("👑 راهنمای سازنده\n\nورود: رمز فعال‌سازی (متغیر BUILDER_PASSWORD) را یک‌بار در پیوی ربات بفرستید، یا شناسه‌تان را در BUILDER_IDS بگذارید.\n"
          "سازنده در همه‌ی گروه‌ها مالک محسوب می‌شود. گروه‌های جدید تا تأیید «دسترسی کامل» توسط شما، پیام‌هایشان خوانده نمی‌شود."),
    "1": ("🏘 گروه‌ها، مالک و دسترسی‌ها\n\nروبیکا مالک گروه را به ربات نمی‌دهد؛ پس: گروه‌ها ← گروه ← 👑 مالک ← کاربر را از فهرست اخیر انتخاب کنید.\n"
          "🔓 دسترسی کامل: بدون آن ربات پیام‌های گروه را نمی‌خواند. 🎁 دسترسی‌ها: بازی، دستیار، پاسخ خودکار، عضویت اجباری، پیام زمان‌بندی، گزارش اعضا، بن سراسری و اسپم هوشمند را فقط شما به گروه می‌دهید.\n"
          "در هر گروه می‌توانید ربات را خاموش کنید، تنظیمات را به پیش‌فرض برگردانید، یا گروه را حذف کنید."),
    "2": ("🧩 قابلیت‌ها\n\nهر قابلیت را می‌توانید سراسری یا فقط برای یک گروه غیرفعال کنید. قابلیت غیرفعال برای مالک و مدیر هم کار نمی‌کند و پیام «غیرفعال» می‌دهد."),
    "3": ("📝 پیام‌ها، دستیار و ابزارها\n\n📝 پیام‌ها: متن همه‌ی اخطارها و پیام‌های ربات را شما می‌نویسید (سراسری یا برای یک گروه). متغیرها مثل {user} و {warn} در هر پیام نوشته شده است.\n"
          "🤖 دستیار: گفت‌وگوها، نام و شخصیت. 💬 پاسخ خودکار و ⏰ زمان‌بندی و 🎭 سوال‌های جرعت حقیقت هم فقط شماست.\n"
          "📢 اعلان همگانی، 🧱 پیش‌فرض‌ها (فقط گروه‌های جدید)، 📜 گزارش‌ها، 🔴 حالت تعمیر، 💾 ذخیره‌ی فوری.\n"
          "💳 فروش: قیمت بازی، پیام اخطار اختصاصی و عضویت اجباری، روش پرداخت و تأیید یا رد سفارش‌ها. 🚫 ناسزاها: کلمات ممنوع برای پیام‌های مالک‌ها و نام اعضا.")}

# ---------- ثبت قابلیت‌ها: سازنده می‌تواند هر کدام را سراسری یا برای یک گروه غیرفعال کند ----------
FEATS = [
    ("locks", "🔒 قفل‌ها", "m"), ("spam", "🌊 ضد اسپم و تکرار", "m"), ("slow", "🐢 حالت آهسته", "m"), ("smart", "🧠 اسپم هوشمند", "m"),
    ("raid", "🛡 ضد حمله", "m"), ("newbie", "🆕 محدودیت تازه‌وارد", "m"), ("night", "🌙 قفل شبانه", "m"), ("warns", "⚠️ اخطار و مجازات", "m"),
    ("words", "🚫 فیلتر کلمات", "m"), ("force", "🔗 عضویت اجباری", "m"), ("welcome", "👋 خوشامد", "m"), ("replies", "💬 پاسخ خودکار", "m"),
    ("timers", "⏰ پیام زمان‌بندی", "m"), ("report", "🚨 گزارش اعضا", "m"), ("logs", "📝 گزارش مدیریتی", "m"), ("usermgmt", "👥 مدیریت کاربران", "m"),
    ("gban", "🌍 بن سراسری", "m"), ("grouppanel", "🛡 پنل داخل گروه", "m"), ("assistant", "🤖 دستیار", "m"), ("hub", "📌 منوی گروه", "m"), ("rules", "📜 قوانین", "m"),
    ("game", "🎮 کل بازی", "g"), ("xp", "⭐ تجربه و سطح", "g"), ("daily", "🎁 جایزه روزانه", "g"), ("challenge", "🎯 چالش", "g"),
    ("profile", "👤 پروفایل", "g"), ("board", "🏅 جدول", "g"), ("shop", "🛒 فروشگاه", "g"), ("wheel", "🎡 چرخ شانس", "g"),
    ("quiz", "🧠 کوییز", "g"), ("word", "🔤 حدس کلمه", "g"), ("riddle", "🧩 معما", "g"), ("math", "➗ ریاضی", "g"),
    ("guess", "🔢 حدس عدد", "g"), ("tod", "🎭 جرعت حقیقت", "g"), ("ach", "🎖 دستاوردها", "g"), ("nick", "✏️ نام دلخواه", "g")]
FEAT_LABEL = {k: l for k, l, _ in FEATS}
CATS = {"m": "🛡 محافظت و مدیریت", "g": "🎮 بازی"}
ACT_FEAT = {"pf": "profile", "dl": "daily", "ch": "challenge", "tp": "board", "b": "board", "sh": "shop", "by": "shop", "iv": "shop", "us": "shop",
            "ac": "ach", "wh": "wheel", "nk": "nick", "td": "tod", "tdc": "tod", "ru": "rules", "rp": "report", "gm": "game"}
SEC_FEAT = {"lk": "locks", "lkm": "locks", "lkt": "locks", "wr": "warns", "wl": "welcome", "fc": "force", "gm": "game", "us": "usermgmt", "u": "usermgmt"}

# ---------- راهنماها ----------
def help_rows(prefix, labels, back):
    btns = [(f"{prefix}|{i}", l) for i, l in enumerate(labels)]
    return grid(btns) + ([[back]] if back else [])

# ---------- رابط شیشه‌ای: پنل مدیریت (پیوی ربات یا داخل گروه) ----------
def ui_show(chat, st, text, rows):
    """پیام پنل را ویرایش می‌کند (فقط بخش تغییرکرده)؛ اگر ممکن نبود پیام جدید می‌فرستد."""
    last = st.get("last") or (None, None)
    if st.get("msg"):
        ok = True
        if text != last[0]: ok = api("editMessageText", chat_id=chat, message_id=st["msg"], text=text) is not None
        if ok and rows != last[1]: ok = api("editMessageKeypad", chat_id=chat, message_id=st["msg"], inline_keypad=ikb(rows)) is not None
        if ok:
            st["last"] = (text, rows)
            return
    r = send(chat, text, inline=rows)
    st["msg"] = str(r["message_id"]) if r and r.get("message_id") else None
    st["last"] = (text, rows)
    if st.get("ingroup") and st["msg"]: later.append((time.time() + 600, chat, st["msg"]))

def V_home(st, uid, gid, g, page="0"):
    mine = st["mine"]
    p = min(max(int(page), 0), max(0, (len(mine) - 1) // 9))
    rows = grid([(f"p|g|{p * 9 + i}", "👥 " + short(db["groups"][c]["name"], 8)) for i, c in enumerate(mine[p * 9:p * 9 + 9])])
    nav = ([(f"p|home|{p - 1}", "◀️")] if p > 0 else []) + ([(f"p|home|{p + 1}", "▶️")] if (p + 1) * 9 < len(mine) else [])
    last = ("b|home", "👑 سازنده") if is_builder(uid) else ("p|hp|0", "📖 راهنما")
    return f"🛠 پنل مدیریت\nگروه را انتخاب کنید ({len(mine)} گروه):", rows + ([nav] if nav else []) + [[("p|home", "🔄 بروزرسانی"), last]]

def V_gh(st, uid, gid, g):
    em, ig = g["lock_until"] > time.time(), st.get("ingroup")
    r4 = [("p|a|hub", "📌 منوی گروه"), ("p|a|em", "🔓 رفع اضطراری" if em else "🚨 اضطراری")] + ([] if ig else [("p|bk", "💾 پشتیبان")])
    return (f"⚙️ «{g['name']}»\n🔒 قفل‌ها: {len(g['locks'])} | 🔗 عضویت اجباری: {len(g['force'])}\n"
            f"🎮 بازی: {'روشن' if g['game'] else 'خاموش'} | ربات: {'روشن' if g['active'] else 'خاموش'}"), [
        [("p|lk", "🔒 قفل‌ها"), ("p|pr", "🛡 محافظت"), ("p|wr", "⚠️ اخطار")],
        [("p|tx", "📝 متن‌ها"), ("p|wl", "👋 خوشامد"), ("p|fc", "🔗 عضویت")],
        [("p|gm", "🎮 بازی"), ("p|us|0", "👥 کاربران"), ("p|st", "📊 آمار")], r4, [("p|sp", "🛒 خرید قابلیت‌ها")],
        [("p|t|active", f"{ox(g['active'])} ربات"), ("p|hp|0", "📖 راهنما"), ("p|close", "❌ بستن") if ig else ("p|home", "⬅️ گروه‌ها")]]

def V_st(st, uid, gid, g):
    s, ig = g["stats"], st.get("ingroup")
    row1 = [("p|st", "🔄 بروزرسانی"), ("p|a|tst|st", "🧪 تست اتصال")] + ([] if ig else [("p|a|log|st", f"{ox(g['log'])} گزارش به این چت")])
    return (f"📊 آمار «{g['name']}»\nپیام‌ها: {s['messages']} | حذف‌شده: {s['deleted']} | بن: {s['banned']}\n"
            f"کاربران دیده‌شده: {len(g['users'])}\n{roles_report(gid)}"), [row1, [("p|t|daily_on|st", f"{ox(g['daily_on'])} گزارش روزانه"), BK("gh")]]

def V_hp(st, uid, gid, g, page="0"):
    page = page if page in HELP_ADMIN else "0"
    return HELP_ADMIN[page], help_rows("p|hp", ["کلیات", "قفل‌ها", "کاربران", "متن‌ها", "بازی"], BK("gh") if gid in db["groups"] else BK("home"))

VIEWS.update({"home": V_home, "gh": V_gh, "st": V_st, "hp": V_hp})

def show_view(chat, uid, st, name, *a, flash=""):
    gid = st.get("gid")
    if name not in ("home", "hp") and gid not in db["groups"]: name, a = "home", ()
    text, rows = VIEWS[name](st, uid, gid, db["groups"].get(gid), *a)
    ui_show(chat, st, (flash + "\n\n" if flash else "") + text, rows)

def panel_click(chat, uid, mid, parts):
    ing = kind(chat) == "group"
    key = f"{chat}#{mid}" if ing else chat
    st = states.get(key)
    if ing:
        g0 = db["groups"].get(chat)
        if not g0 or not is_staff(chat, g0, uid): return
        if not fon(g0, "grouppanel"): return notice(chat, T("off"), secs=10)
        if st is None: st = states[key] = {"gid": chat, "msg": str(mid), "ingroup": True}
        mine = st["mine"] = [chat]
    else:
        st = states.setdefault(chat, {}) if st is None else st
        if mid and str(mid) != str(st.get("msg")): st.update(msg=str(mid), last=None)
        mine = st["mine"] = my_groups(uid)
    act, a = (parts[0] if parts else "home"), parts[1:]
    if not mine: return pv(chat, uid, "", None)
    if act == "close":
        delete(chat, mid)
        states.pop(key, None)
        return
    if act == "home":
        st.pop("gid", None); st.pop("wait", None)
        return show_view(chat, uid, st, "home", *a)
    if act == "hp": return show_view(chat, uid, st, "hp", *a)
    if act == "g":
        i = int(a[0]) if a and a[0].isdecimal() else -1
        if not 0 <= i < len(mine): return show_view(chat, uid, st, "home")
        st["gid"] = mine[i]; st.pop("wait", None); st.pop("fcands", None)
        return show_view(chat, uid, st, "gh")
    gid = st.get("gid")
    if gid not in mine: return show_view(chat, uid, st, "home")
    g, flash = group(gid), ""
    feat = SEC_FEAT.get(act)
    if act in VIEWS and feat and not fon(g, feat): return show_view(chat, uid, st, "gh", flash=T("off"))
    if act == "cx":
        st.pop("wait", None)
        return show_view(chat, uid, st, *st.pop("back", ("gh",)))
    if act in VIEWS: return show_view(chat, uid, st, act, *a)
    if act == "l" and a and a[0] in LOCKS:
        if not fon(g, "locks"): return show_view(chat, uid, st, "gh", flash=T("off"))
        g["locks"] = list(set(g["locks"]) ^ {a[0]})
        return show_view(chat, uid, st, a[1])
    if act == "t" and a:
        f, back = a[0], (a[1] if len(a) > 1 else "gh")
        if f == "game": flash = "فعال‌سازی بازی فقط توسط سازنده‌ی ربات انجام می‌شود."
        elif f == "night": g["night"]["on"] = not g["night"]["on"]
        elif f in ("active", "smart", "daily_on", "xp_on"): g[f] = not g[f]
        return show_view(chat, uid, st, back, flash=flash)
    if act == "s" and len(a) == 2 and a[0] in NUM:
        f, lo, hi = NUM[a[0]][:3]
        g[f] = lo if a[1] == "set" else min(max(g[f] + int(a[1]), lo), hi)
        return show_view(chat, uid, st, "n", a[0])
    if act == "na" and len(a) == 2:
        g["night"][a[0]] = (g["night"][a[0]] + int(a[1])) % 24
        return show_view(chat, uid, st, "nt")
    if act == "a" and a:
        what, back = a[0], (a[1] if len(a) > 1 else "gh")
        if what == "pn": g["punish"] = "mute" if g["punish"] == "ban" else "ban"
        elif what == "cw": g["warns"].clear(); flash = "🧹 اخطارها ریست شد."
        elif what == "um": g["muted"].clear(); flash = "🔊 همه‌ی سکوت‌ها برداشته شد."
        elif what == "em":
            was = g["lock_until"] > time.time()
            g["lock_until"] = 0 if was else time.time() + 600
            flash = "🔓 قفل اضطراری برداشته شد." if was else "🚨 گروه ۱۰ دقیقه قفل شد."
        elif what == "bkx" and not ing: send(chat, backup_text(g)); flash = "💾 پشتیبان بالا ارسال شد."
        elif what == "log" and not ing: g["log"] = "" if g["log"] else chat
        elif what == "hub":
            if fon(g, "hub"): post_hub(gid, g); flash = "📌 منوی گروه در گروه ارسال شد."
            else: flash = T("off")
        elif what == "tst": send(chat, probe(gid, uid))
        elif what == "rsy":
            if role(gid, uid) != "owner": return show_view(chat, uid, st, "gm", flash="فقط مالک گروه می‌تواند ریست کند.")
            g["pl"].clear()
            return show_view(chat, uid, st, "gm", flash="♻️ اطلاعات بازی ریست شد.")
        return show_view(chat, uid, st, back, flash=flash)
    if act == "d" and len(a) == 2 and a[1].isdecimal():
        if a[0] == "fc":
            if int(a[1]) < len(g["force"]): g["force"].pop(int(a[1]))
            return show_view(chat, uid, st, "fc")
        lst_delete(g, a[0], int(a[1]))
        return show_view(chat, uid, st, "ls", a[0], str(int(a[1]) // PAGE))
    if act == "ad" and a and (a[0] in PROMPTS):
        if a[0] == "restore" and ing: return show_view(chat, uid, st, "gh", flash="بازیابی را از پنل پیوی ربات انجام دهید.")
        st["wait"] = (a[0], gid)
        st["back"] = ("ls", a[0], "0") if a[0] in LIST_PARENT else {"force": ("fc",), "restore": ("bk",)}[a[0]]
        if ing: pwait[(chat, uid)] = (key, time.time() + 180)
        return ui_show(chat, st, PROMPTS[a[0]] + ("\n(پیام بعدیِ خودتان در گروه به‌عنوان ورودی گرفته می‌شود.)" if ing else ""), [[("p|cx", "❌ انصراف")]])
    if act == "fp" and a and a[0].isdecimal():
        c = st.get("fcands") or []
        if int(a[0]) < len(c):
            flash = force_register(gid, g, uid, c[int(a[0])][0])
            st.pop("fcands", None)
        return show_view(chat, uid, st, "fc", flash=flash)
    if act == "ua" and a:
        t = st.get("ucur")
        if not fon(g, "usermgmt"): return show_view(chat, uid, st, "gh", flash=T("off"))
        if a[0] == "gban" and not fon(g, "gban"): flash = T("off")
        else: flash = user_action(gid, g, uid, t, a[0], mine) if t else ""
        ul = st.get("ulist") or []
        return show_view(chat, uid, st, "u", str(ul.index(t)) if t in ul else "0", flash=flash)
    if panel_extra(chat, uid, st, act, a, g, gid, ing, key): return
    show_view(chat, uid, st, "gh")

# ---------- منوی اعضا داخل گروه ----------
HUB_ROWS = [[("h|pf", "👤 پروفایل"), ("h|dl", "🎁 جایزه"), ("h|ch", "🎯 چالش")],
            [("h|tp", "🏅 جدول"), ("h|sh", "🛒 فروشگاه"), ("h|gm", "🎲 بازی‌ها")],
            [("h|ru", "📜 قوانین"), ("h|rp", "🚨 گزارش"), ("h|nk", "✏️ نام من")],
            [("h|hp|0", "📖 راهنما"), ("h|ad", "🛡 مدیریت")]]

def hub_click(chat, g, uid, act, arg):
    who = pname(g, uid)
    say = lambda t, rows=None, secs=45: notice(chat, f"{who}:\n{t}", inline=rows, secs=secs)
    if act == "jn":
        missing = joined_all(chat, g, uid, fresh=True)
        return say(T("force_ok", g) if not missing else T("force_no", g, list="\n".join(f"• {t['title']} {t['link']}" for t in missing)), secs=15)
    if act == "ad":
        if not is_staff(chat, g, uid): return say(T("staff_only", g), secs=10)
        if not fon(g, "grouppanel"): return say(T("off"), secs=10)
        st = {"gid": chat, "mine": [chat], "ingroup": True}
        text, rows = V_gh(st, uid, chat, g)
        r = send(chat, text, inline=rows)
        if r and r.get("message_id"):
            st.update(msg=str(r["message_id"]), last=(text, rows))
            states[f"{chat}#{r['message_id']}"] = st
            later.append((time.time() + 600, chat, str(r["message_id"])))
        return
    if act == "hp":
        pg = arg if arg in HELP_MEMBER else "0"
        return say(HELP_MEMBER[pg], help_rows("h|hp", ["کلیات", "بازی‌ها", "جرعت حقیقت", "گزارش و قوانین"], None), 90)
    f = ACT_FEAT.get(act)
    if f and not fon(g, f): return say(T("off"), secs=10)
    if act == "ru": return say(g["rules"], secs=60)
    if act == "rp":
        rec = [u for u in recent_users(chat) if u != uid and not is_staff(chat, g, u)][:6]
        if not rec: return say("کاربری برای گزارش پیدا نشد.", secs=10)
        text = "کدام کاربر را گزارش می‌کنید؟\n" + "\n".join(f"{i}) {short(pname(g, u), 14)}: «{snips[chat][u][0]}»" for i, u in enumerate(rec, 1))
        return say(text, grid([(f"h|rr|{u[-6:]}", str(i)) for i, u in enumerate(rec, 1)]), 45)
    if act == "rr":
        u = next((x for x in snips[chat] if x.endswith(arg)), None)
        if not u: return say("کاربر پیدا نشد.", secs=10)
        if not g["log"]: return say(T("report_off", g), secs=15)
        log(g, f"🚨 گزارش از {uid[-8:]} علیه {u[-8:]}: «{snips[chat][u][0]}»")
        api("forwardMessage", from_chat_id=chat, message_id=snips[chat][u][1], to_chat_id=g["log"])
        return say(T("report_ok", g), secs=15)
    if not g["game"] or not fon(g, "game"):
        return say(T("game_off", g), secs=15)
    if act == "pf": return say(profile_text(g, uid), [[("h|iv", "🎒 کیف"), ("h|ac", "🎖 دستاوردها"), ("h|wh", "🎡 چرخ")]], 60)
    if act == "dl": return say(daily(chat, g, uid))
    if act == "ch": return say(challenge(chat, g, uid))
    if act in ("tp", "b"):
        return say(board(g, arg if arg in ("xp", "coins", "msgs") else "xp", 1), [[("h|b|xp", "⭐ تجربه"), ("h|b|coins", "💰 سکه"), ("h|b|msgs", "💬 پیام")]], 60)
    if act == "sh":
        return say("🛒 فروشگاه:\n" + "\n".join(f"• {v[1]} — {v[2]} سکه" for v in SHOP.values()),
                   [[("h|by|xpboost", "⚡ تقویت"), ("h|by|shield", "🛡 سپر"), ("h|by|ticket", "🎟 بلیط")], [("h|by|star", "⭐ ستاره"), ("h|iv", "🎒 کیف")]], 60)
    if act == "by": return say(buy(chat, g, uid, SHOP_CODE.get(arg, "")))
    if act == "iv":
        p = P(g, uid)
        inv = "، ".join(f"{SHOP[k][1].split(' (')[0]} ×{p['inv'][c]}" for k, (c, _, _) in SHOP.items() if p["inv"].get(c))
        return say(f"💰 سکه: {p['coins']}\n🎒 کیف: {inv or 'خالی'}", [[("h|us|xpboost", "⚡ استفاده از تقویت"), ("h|us|ticket", "🎟 استفاده از بلیط")]], 45)
    if act == "us": return say(use_item(chat, g, uid, SHOP_CODE.get(arg, "")))
    if act == "ac":
        have = P(g, uid)["ach"]
        return say("🎖 دستاوردها:\n" + "\n".join(f"{'✅' if k in have else '⬜️'} {v[0]}" for k, v in ACH.items()), secs=60)
    if act == "wh": return say(wheel(chat, g, uid))
    if act == "gm": return say("🎲 بازی‌ها:", GAME_ROWS, 60)
    if act in ("td", "tdc"):
        err = tod_start(chat, g, uid, chain=(act == "tdc"))
        return say(err, secs=10) if err else None
    if act == "nk":
        gwait[(chat, uid)] = ("nick", time.time() + 60)
        return say("نام دلخواهتان را در یک پیام بنویسید (۶۰ ثانیه).", secs=65)

GAME_FEAT = {"quiz": "quiz", "word": "word", "riddle": "riddle", "math": "math", "guess": "guess"}

def game_click(chat, g, uid, act, arg):
    if not g["game"] or not fon(g, "game"): return
    who, now = pname(g, uid), time.time()
    if act in REW:
        if not fon(g, GAME_FEAT[act]): return notice(chat, T("off"), secs=8)
        err = start_game(chat, act)
        if err: notice(chat, err, secs=8)
    elif act == "a" and arg.isdecimal():
        s = games.get(chat)
        if not s or s["type"] != "quiz" or s["until"] <= now or uid in s["tried"] or not 1 <= int(arg) <= len(s["opts"]): return
        s["tried"].add(uid)
        if s["opts"][int(arg) - 1] == s["answer"]: win(chat, g, uid, s)
        else: notice(chat, f"❌ {who} اشتباه زد.", secs=5)

# ---------- پنل سازنده (پیوی؛ فقط سازنده) ----------
def notify_builders(text, rows=None):
    for u, pvc in list(db["bot"]["builders"].items()): send(pvc, text, inline=rows)

def builder_try(chat, uid, text, mid):
    """ورود سازنده با رمز فعال‌سازی (متغیر محیطی)؛ مقایسه‌ی امن، محدودیت تلاش، حذف پیام رمز."""
    now = time.time()
    tries = [t for t in pw_fail.get(uid, []) if now - t < 600]
    if len(tries) >= 5: return False
    if hmac.compare_digest(text.encode(), BUILDER_PASSWORD.encode()):
        db["bot"]["builders"][uid] = chat
        pw_fail.pop(uid, None)
        audit(uid, "ورود سازنده با رمز")
        if mid: delete(chat, mid)
        send(chat, "✅ شما به‌عنوان سازنده ثبت شدید. (پیام رمز حذف شد.)")
        return True
    pw_fail[uid] = tries + [now]
    return False

def bback(view="home", *a): return ("b|" + "|".join((view,) + a), "⬅️ بازگشت")

def _gid(st, i):
    all_ = st.get("gall") or sorted(db["groups"], key=lambda c: db["groups"][c]["name"])
    return all_[int(i)] if str(i).isdecimal() and int(i) < len(all_) else None

def BV_start(st, uid):
    return "👑 خوش آمدید سازنده.\nکدام پنل را باز کنم؟", [[("b|home", "👑 پنل سازنده"), ("p|home", "🛡 مدیریت گروه‌ها")]]

def BV_home(st, uid):
    B = db["bot"]
    return (f"👑 پنل سازنده\nگروه‌ها: {len(db['groups'])} | قابلیت‌های غیرفعال: {len(B['off'])} | حالت تعمیر: {'روشن' if B['maint'] else 'خاموش'}"), [
        [("b|hl", "📡 وضعیت"), ("b|gp|0", "🏘 گروه‌ها"), ("b|ft", "🧩 قابلیت‌ها")],
        [("b|ml|g|0", "📝 پیام‌ها"), ("b|ast", "🤖 دستیار"), ("b|bl|ar|0", "💬 پاسخ خودکار")],
        [("b|bc", "📢 اعلان همگانی"), ("b|bl|tm|0", "⏰ زمان‌بندی"), ("b|tdm", "🎭 جرعت حقیقت")],
        [("b|df", "🧱 پیش‌فرض‌ها"), ("b|lg|e|0", "📜 گزارش‌ها"), ("b|sv", "💾 ذخیره‌ی فوری")],
        [("b|mt", "🔴 تعمیر: روشن" if B["maint"] else "🟢 تعمیر: خاموش"), ("b|hp|0", "📖 راهنما"), ("p|home", "🛡 مدیریت گروه‌ها")],
        [("b|pay", "💳 فروش"), ("b|bl|bw|0", "🚫 ناسزاها")]]

def BV_hl(st, uid):
    gs, up = list(db["groups"].values()), int(time.time() - START_TS)
    return (f"📡 وضعیت ربات\nروشن‌بودن: {up // 3600} ساعت و {up % 3600 // 60} دقیقه\nگروه‌ها: {len(gs)} (فعال: {sum(1 for g in gs if g['active'])})\n"
            f"پیام‌ها: {sum(g['stats']['messages'] for g in gs)} | حذف‌شده: {sum(g['stats']['deleted'] for g in gs)} | بن: {sum(g['stats']['banned'] for g in gs)}\n"
            f"خطاهای ثبت‌شده: {len(db['bot']['errors'])}\nذخیره‌ی دائمی: {'گیست ✅' if GH else 'فقط فایل محلی (با ری‌استارت پاک می‌شود) ⚠️'}\n"
            f"سازنده‌ها: {len(db['bot']['builders'])}"), [[("b|hl", "🔄 بروزرسانی"), ("b|tst", "🧪 تست اتصال"), bback()]]

def BV_gp(st, uid, page="0"):
    allg = st["gall"] = sorted(db["groups"], key=lambda c: db["groups"][c]["name"])
    p = min(max(int(page), 0), max(0, (len(allg) - 1) // 9))
    ic = lambda gg: "🔒 " if gg["access"] != "full" else ("🟢 " if gg["active"] else "🔴 ")
    btns = [(f"b|g|{p * 9 + i}", ic(db["groups"][c]) + short(db["groups"][c]["name"], 8)) for i, c in enumerate(allg[p * 9:p * 9 + 9])]
    nav = ([(f"b|gp|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|gp|{p + 1}", "▶️")] if (p + 1) * 9 < len(allg) else [])
    return f"🏘 گروه‌ها ({len(allg)}) — 🟢 فعال، 🔴 خاموش، 🔒 بدون دسترسی کامل\nگروه را بزنید تا دسترسی‌هایش را (بازی و ...) تعیین کنید.", grid(btns) + ([nav] if nav else []) + [[bback()]]

def BV_g(st, uid, i):
    gid = _gid(st, i)
    if not gid: return BV_gp(st, uid)
    g = db["groups"][gid]
    full = g["access"] == "full"
    return (f"🏘 «{g['name']}» (…{gid[-6:]})\nدسترسی کامل: {'✅ دارد' if full else '🔒 ندارد (پیام‌ها خوانده نمی‌شود)'} | ربات: {'روشن' if g['active'] else 'خاموش'}\n"
            f"مالک ثبت‌شده: {len(g['owner_ids'])} | مدیر دستی: {len(g['admins'])} | بازی: {'روشن' if g['game'] else 'خاموش'} | دسترسی‌های داده‌شده: {len(g['grants']) + (1 if g['game'] else 0)} از {len(GRANTS)}\n"
            f"پیام‌ها: {g['stats']['messages']} | قابلیت‌های غیرفعال: {len(g['off'])}"), [
        [(f"b|gt|{i}", "🔴 خاموش‌کردن" if g["active"] else "🟢 روشن‌کردن"), (f"b|ac|{i}", "🔒 سلب دسترسی" if full else "🔓 دسترسی کامل"), (f"b|go|{i}", "👑 مالک")],
        [(f"b|gg|{i}", "🎁 دسترسی‌ها"), (f"b|gf|{i}|0", "🧩 قابلیت‌ها"), (f"b|ml|{i}|0", "📝 پیام‌ها")],
        [(f"b|gr|{i}", "📜 قوانین"), (f"b|gw|{i}", "👋 خوشامد"), (f"b|gm|{i}", "🛡 مدیریت")],
        [(f"b|gd|{i}", "♻️ پیش‌فرض"), (f"b|gx|{i}", "🗑 حذف"), bback("gp", str(int(i) // 9))]]

def BV_go(st, uid, i):
    gid = _gid(st, i)
    if not gid: return BV_gp(st, uid)
    g = db["groups"][gid]
    rec = st["olist"] = recent_users(gid)[:9]
    text = (f"👑 تعیین مالک «{g['name']}»\nمالک‌های ثبت‌شده: {', '.join('…' + u[-6:] for u in g['owner_ids']) or 'هیچ‌کس'}\n"
            "روبیکا مالک را به ربات نمی‌دهد؛ کاربر را از فهرست اخیر انتخاب کنید:\n" +
            ("\n".join(f"{n}) {short(pname(g, u), 14)}: «{snips[gid][u][0]}»" for n, u in enumerate(rec, 1)) or "هنوز پیامی ندیده‌ام."))
    return text, grid([(f"b|os|{i}|{n}", str(n + 1)) for n in range(len(rec))]) + [[(f"b|oc|{i}", "🧹 پاک‌کردن مالک‌ها"), bback("g", str(i))]]

def BV_ou(st, uid, i, n):
    gid, ol = _gid(st, i), st.get("olist") or []
    if not gid or not (n.isdecimal() and int(n) < len(ol)): return BV_gp(st, uid)
    g, u = db["groups"][gid], ol[int(n)]
    return (f"کاربر انتخاب‌شده: {pname(g, u)} (…{u[-6:]})\nپیام آخر: «{snips[gid][u][0]}»"), [
        [(f"b|oa|{i}|{n}|o", "👑 مالک شود"), (f"b|oa|{i}|{n}|m", "🛡 مدیر دستی شود"), bback("go", str(i))]]

def BV_gdc(st, uid, i): return "⚠️ تنظیمات این گروه به پیش‌فرض برمی‌گردد (آمار و بازیکنان حفظ می‌شوند). مطمئنید؟", [[(f"b|gdy|{i}", "✅ بله"), (f"b|g|{i}", "❌ انصراف")]]
def BV_gxc(st, uid, i): return "⚠️ همه‌ی اطلاعات این گروه از ربات حذف می‌شود. مطمئنید؟", [[(f"b|gxy|{i}", "✅ بله، حذف کن"), (f"b|g|{i}", "❌ انصراف")]]

def feat_btn(prefix, off, key, tail):
    return (f"{prefix}|{key}|{tail}", ("🚫 " if key in off else "✅ ") + short(FEAT_LABEL[key].split(" ", 1)[1], 12))

def BV_gf(st, uid, i, page="0"):
    gid = _gid(st, i)
    if not gid: return BV_gp(st, uid)
    g, p = db["groups"][gid], max(int(page), 0)
    chunk = FEATS[p * 9:p * 9 + 9]
    nav = ([(f"b|gf|{i}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|gf|{i}|{p + 1}", "▶️")] if (p + 1) * 9 < len(FEATS) else [])
    return (f"🧩 قابلیت‌های «{g['name']}» (✅ فعال، 🚫 غیرفعال برای این گروه)",
            grid([(f"b|gfx|{i}|{k}|{p}", ("🚫 " if k in g["off"] else "✅ ") + short(l.split(" ", 1)[1], 12)) for k, l, _ in chunk]) + ([nav] if nav else []) + [[bback("g", str(i))]])

def BV_ft(st, uid):
    return "🧩 قابلیت‌ها (سراسری)\nهر قابلیت را برای همه‌ی گروه‌ها روشن یا خاموش کنید:", [[("b|fl|m|0", CATS["m"]), ("b|fl|g|0", CATS["g"])], [bback()]]

def BV_fl(st, uid, cat, page="0"):
    items, p = [f for f in FEATS if f[2] == cat], max(int(page), 0)
    chunk, off = items[p * 9:p * 9 + 9], db["bot"]["off"]
    nav = ([(f"b|fl|{cat}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|fl|{cat}|{p + 1}", "▶️")] if (p + 1) * 9 < len(items) else [])
    return (f"{CATS[cat]} — صفحه {p + 1} (✅ فعال، 🚫 غیرفعال برای همه)",
            grid([(f"b|fx|{k}|{cat}|{p}", ("🚫 " if k in off else "✅ ") + short(l.split(" ", 1)[1], 12)) for k, l, _ in chunk]) + ([nav] if nav else []) + [[bback("ft")]])

def BV_bcp(st, uid):
    n = sum(1 for g in db["groups"].values() if g["active"])
    return f"📢 پیش‌نمایش اعلان:\n\n{st.get('bc_text', '')}\n\nبه {n} گروه فعال فرستاده شود؟", [[("b|bcs", "✅ ارسال"), ("b|home", "❌ لغو")]]

DEF_NUM = {"flood": "flood", "dupe": "dupe", "mw": "max_warns", "wd": "warn_days", "raid": "raid_n", "xpc": "xp_cap", "gcap": "game_cap", "gmul": "game_mult"}

def dval(field): return db["bot"]["defaults"].get(field, DEFAULT[field])

def BV_df(st, uid):
    lab = {"flood": "🌊 اسپم", "dupe": "♻️ تکرار", "mw": "⚠️ سقف اخطار", "wd": "⏳ انقضا", "raid": "🛡 ضدحمله", "xpc": "⭐ سقف تجربه", "gcap": "💰 سقف جایزه", "gmul": "🎁 ضریب"}
    return ("🧱 پیش‌فرض گروه‌های جدید\n(فقط روی گروه‌هایی که از این پس ثبت می‌شوند اعمال می‌شود؛ گروه‌های فعلی تغییر نمی‌کنند.)"), \
        grid([(f"b|dn|{k}", f"{lab[k]} {dval(f)}") for k, f in DEF_NUM.items()]) + [[("b|ad|dr", "✏️ قوانین پیش‌فرض"), ("b|ad|dw", "✏️ خوشامد پیش‌فرض"), ("b|dg", "🎁 دسترسی‌ها")], [bback()]]

def BV_dn(st, uid, key):
    f = DEF_NUM[key]
    lo, hi, sm, bg, label = NUM[key][1], NUM[key][2], NUM[key][3], NUM[key][4], NUM[key][5]
    steps = [-bg, -sm, sm, bg] if sm != bg else [-sm, sm]
    return f"{label}\nمقدار پیش‌فرض فعلی: {dval(f)}", [[(f"b|ds|{key}|{x}", f"{x:+d}") for x in steps], [bback("df")]]

def BV_lg(st, uid, kind_="e", page="0"):
    L = list(reversed(db["bot"]["errors" if kind_ == "e" else "audit"]))
    p = min(max(int(page), 0), max(0, (len(L) - 1) // 8))
    chunk = L[p * 8:p * 8 + 8]
    lines = [f"{time.strftime('%m/%d %H:%M', time.gmtime(x[0]))} | {x[1]} | {x[2]}" for x in chunk]
    nav = ([(f"b|lg|{kind_}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|lg|{kind_}|{p + 1}", "▶️")] if (p + 1) * 8 < len(L) else [])
    return (("🔴 خطاهای اخیر" if kind_ == "e" else "🕘 عملیات سازنده") + f" ({len(L)})\n" + ("\n".join(lines) or "خالی است.")), [
        [("b|lg|e|0", "🔴 خطاها"), ("b|lg|a|0", "🕘 عملیات"), (f"b|lgc|{kind_}", "🧹 پاک‌کردن")]] + ([nav] if nav else []) + [[bback()]]

def BV_hp(st, uid, page="0"):
    page = page if page in HELP_BUILDER else "0"
    return HELP_BUILDER[page], help_rows("b|hp", ["ورود", "گروه‌ها", "قابلیت‌ها", "ابزارها"], bback())

BVIEWS = {"start": BV_start, "home": BV_home, "hl": BV_hl, "gp": BV_gp, "g": BV_g, "go": BV_go, "ou": BV_ou, "gdc": BV_gdc, "gxc": BV_gxc,
          "gf": BV_gf, "ft": BV_ft, "fl": BV_fl, "bcp": BV_bcp, "df": BV_df, "dn": BV_dn, "lg": BV_lg, "hp": BV_hp}

def bshow(chat, uid, st, name, *a, flash=""):
    text, rows = BVIEWS[name](st, uid, *a)
    ui_show(chat, st, (flash + "\n\n" if flash else "") + text, rows)

def builder_click(chat, uid, mid, parts):
    if not is_builder(uid): return
    st = states.setdefault(chat, {})
    if mid and str(mid) != str(st.get("msg")): st.update(msg=str(mid), last=None)
    B, act, a = db["bot"], (parts[0] if parts else "home"), parts[1:]
    st.pop("wait", None); st.pop("bwait", None)
    # نام نماها با دستورها یکی است؛ بقیه عملیات‌اند
    nview = {"gdc": "gd", "gxc": "gx"}
    if act in ("gd", "gx"): return bshow(chat, uid, st, act + "c", *a)
    if act in BVIEWS: return bshow(chat, uid, st, act, *a)
    gid = _gid(st, a[0]) if a and act in ("gt", "go", "gm", "gdy", "gxy", "gfx", "os", "oa", "oc") else None
    g = db["groups"].get(gid) if gid else None
    if act == "gt" and g:
        g["active"] = not g["active"]; audit(uid, f"{'روشن' if g['active'] else 'خاموش'}‌کردن ربات در {g['name']}")
        return bshow(chat, uid, st, "g", a[0])
    if act == "gfx" and g and len(a) == 3 and a[1] in FEAT_LABEL:
        g["off"] = list(set(g["off"]) ^ {a[1]}); audit(uid, f"قابلیت {a[1]} در {g['name']}")
        return bshow(chat, uid, st, "gf", a[0], a[2])
    if act == "os" and g and len(a) == 2: return bshow(chat, uid, st, "ou", a[0], a[1])
    if act == "oa" and g and len(a) == 3:
        ol = st.get("olist") or []
        if a[1].isdecimal() and int(a[1]) < len(ol):
            u = ol[int(a[1])]
            if a[2] == "o": g["owner_ids"] = [u]
            elif u not in g["admins"]: g["admins"].append(u)
            audit(uid, f"{'مالک' if a[2] == 'o' else 'مدیر دستی'} {g['name']}: …{u[-6:]}")
            return bshow(chat, uid, st, "go", a[0], flash="✅ ثبت شد. اکنون در پیوی ربات برای آن کاربر پنل باز می‌شود.")
        return bshow(chat, uid, st, "go", a[0])
    if act == "oc" and g:
        g["owner_ids"] = []; audit(uid, f"پاک‌کردن مالک‌های {g['name']}")
        return bshow(chat, uid, st, "go", a[0], flash="🧹 پاک شد.")
    if act == "gm" and g:
        st["gid"] = gid; st["mine"] = my_groups(uid)
        return show_view(chat, uid, st, "gh")
    if act == "gdy" and g:
        for k in SAFE: g[k] = copy.deepcopy(DEFAULT[k])
        for k, v in B["defaults"].items():
            if k in DEFAULT and type(v) is type(DEFAULT[k]): g[k] = copy.deepcopy(v)
        audit(uid, f"بازگشت به پیش‌فرض {g['name']}")
        return bshow(chat, uid, st, "g", a[0], flash="♻️ تنظیمات به پیش‌فرض برگشت.")
    if act == "gxy" and g:
        audit(uid, f"حذف گروه {g['name']}"); db["groups"].pop(gid, None); st.pop("gall", None)
        return bshow(chat, uid, st, "gp", flash="🗑 حذف شد.")
    if act == "fx" and len(a) == 3 and a[0] in FEAT_LABEL:
        B["off"] = sorted(set(B["off"]) ^ {a[0]}); audit(uid, f"قابلیت سراسری {a[0]} → {'غیرفعال' if a[0] in B['off'] else 'فعال'}")
        return bshow(chat, uid, st, "fl", a[1], a[2])
    if act == "ds" and len(a) == 2 and a[0] in DEF_NUM:
        f = DEF_NUM[a[0]]
        B["defaults"][f] = min(max(dval(f) + int(a[1]), NUM[a[0]][1]), NUM[a[0]][2]); audit(uid, f"پیش‌فرض {f}")
        return bshow(chat, uid, st, "dn", a[0])
    if act == "bc":
        st["bwait"] = "bc"
        return ui_show(chat, st, "متن اعلان همگانی را بفرستید:", [[("b|home", "❌ انصراف")]])
    if act == "ad" and a and a[0] in ("dr", "dw"):
        st["bwait"] = a[0]
        return ui_show(chat, st, "متن را بفرستید:", [[("b|df", "❌ انصراف")]])
    if act == "bcs":
        n = 0
        for c, gg in list(db["groups"].items()):
            if gg["active"] and send(c, "📢 " + st.get("bc_text", "")) is not None: n += 1
            time.sleep(0.3)
        audit(uid, f"اعلان همگانی به {n} گروه")
        return bshow(chat, uid, st, "home", flash=f"✅ اعلان به {n} گروه ارسال شد.")
    if act == "mt":
        B["maint"] = not B["maint"]; audit(uid, f"حالت تعمیر {'روشن' if B['maint'] else 'خاموش'}")
        return bshow(chat, uid, st, "home", flash="🔴 حالت تعمیر روشن شد." if B["maint"] else "🟢 حالت تعمیر خاموش شد.")
    if act == "sv":
        save(True)
        return bshow(chat, uid, st, "home", flash="💾 ذخیره شد.")
    if act == "lgc" and a:
        B["errors" if a[0] == "e" else "audit"].clear()
        return bshow(chat, uid, st, "lg", a[0], "0", flash="🧹 پاک شد.")
    if act == "tst":
        me = api("getMe")
        send(chat, f"🧪 اتصال به روبیکا: {'✅' if me is not None else '❌ (' + api.err + ')'}\nذخیره‌ی دائمی: {'گیست' if GH else 'فقط فایل'}")
        return bshow(chat, uid, st, "hl")
    if act in ("ok", "no") and a and a[0].isdecimal() and int(a[0]) < len(B["pending"]):
        c, u = B["pending"].pop(int(a[0]))
        if act == "ok" and c in db["groups"]:
            db["groups"][c]["owner_ids"] = [u]; audit(uid, f"مالک از رویداد: {db['groups'][c]['name']} …{u[-6:]}")
            return bshow(chat, uid, st, "home", flash="✅ مالک ثبت شد.")
        return bshow(chat, uid, st, "home", flash="رد شد.")
    if builder_extra(chat, uid, st, act, a) or builder_extra2(chat, uid, st, act, a): return
    bshow(chat, uid, st, "home")

def on_event(update):
    """رویداد گروه (مثلاً افزوده‌شدن ربات): اگر کسی که ربات را اضافه کرده در پیام آمده بود، به سازنده برای تأیید پیشنهاد می‌شود."""
    t, chat = str(update.get("type") or ""), update.get("chat_id")
    if DEBUG: print("رویداد:", json.dumps(update, ensure_ascii=False)[:400])
    if not chat or not ("add" in t.lower() and "bot" in t.lower()) or kind(chat) != "group": return
    g = group(chat)
    cand = next((u for u in UID.findall(json.dumps(update)) if u != BOT_ID), None)
    if g["owner_ids"] or not cand or not db["bot"]["builders"]: return
    P_ = db["bot"]["pending"]
    P_.append([chat, cand]); del P_[:-20]
    notify_builders(f"🔔 ربات به گروه «{g['name']}» اضافه شد. اضافه‌کننده: …{cand[-6:]}\nبه‌عنوان مالک ثبت شود؟",
                    [[(f"b|ok|{len(P_) - 1}", "✅ بله"), (f"b|no|{len(P_) - 1}", "❌ خیر")]])

def pv(chat, uid, text, mid=None):
    st = states.setdefault(chat, {})
    if is_builder(uid) or uid in BUILDER_IDS: db["bot"]["builders"][uid] = chat
    if is_builder(uid) and st.get("bwait") and text: return apply_bwait(chat, uid, st, text)
    mine = st["mine"] = my_groups(uid)
    if st.get("wait") and text and st["wait"][1] in mine: return apply_wait(chat, uid, st, text)
    if BUILDER_PASSWORD and text and not is_builder(uid) and builder_try(chat, uid, text, mid): st["msg"] = None
    ready = chat_data.reply(text, True, assistant()["name"])   # گفت‌وگو در پیوی
    if ready and assistant()["on"]: return send(chat, ready, reply=mid)
    if is_builder(uid):
        st["msg"] = None
        return bshow(chat, uid, st, "start")
    if not mine:
        return send(chat, T("pv_nogroup"))
    st["msg"] = None
    show_view(chat, uid, st, "gh" if st.get("gid") in mine else "home")

def handle_inline(update):
    im = update.get("inline_message") or {}
    chat, uid, mid = im.get("chat_id") or update.get("chat_id"), im.get("sender_id"), im.get("message_id")
    bid_ = (im.get("aux_data") or {}).get("button_id") or ""
    if not (chat and uid and bid_) or bid_ == "noop": return
    parts = bid_.split("|")
    if db["bot"]["maint"] and not is_builder(uid): return
    if parts[0] == "td": return tod_click(update)
    k = kind(chat)
    if k == "pv":
        if parts[0] == "b": return builder_click(chat, uid, mid, parts[1:])
        return panel_click(chat, uid, mid, parts[1:]) if parts[0] == "p" else None
    g = db["groups"].get(chat)
    if k != "group" or not g or not g["active"] or g["access"] != "full": return
    if parts[0] == "p": return panel_click(chat, uid, mid, parts[1:])
    if parts[0] == "h" and len(parts) > 1 and parts[1] == "jn": return hub_click(chat, g, uid, "jn", "")
    if not gate(chat, g, uid): return
    if parts[0] == "h" and len(parts) > 1: hub_click(chat, g, uid, parts[1], parts[2] if len(parts) > 2 else "")
    elif parts[0] == "g" and len(parts) > 1: game_click(chat, g, uid, parts[1], parts[2] if len(parts) > 2 else "")

KNOWN_TYPES = {"NewMessage", "UpdatedMessage", "RemovedMessage", "StartedBot", "StoppedBot", "InlineMessage"}

def handle(update):
    if update.get("inline_message") or update.get("type") == "InlineMessage": return handle_inline(update)
    chat = update.get("chat_id")
    if update.get("type") == "StartedBot" and chat:
        return send(chat, T("start"))
    msg = update.get("new_message") or update.get("updated_message")
    if not msg and update.get("type") and update["type"] not in KNOWN_TYPES: return on_event(update)
    if not msg or not chat or msg.get("sender_type") == "Bot": return
    uid, mid = msg.get("sender_id"), msg.get("message_id")
    text = (msg.get("text") or "").strip()
    button = (msg.get("aux_data") or {}).get("button_id") or ""
    if button.split("|")[0] in ("td", "h", "g", "p", "b"):   # اگر کلیک دکمه به‌شکل پیام معمولی رسید
        return handle_inline({"inline_message": {"chat_id": chat, "sender_id": uid, "aux_data": {"button_id": button}}})
    if db["bot"]["maint"] and not is_builder(uid): return
    k = kind(chat)
    if k == "pv": return pv(chat, uid, text, mid)
    if k == "other":
        seen = db.setdefault("seen", {})
        seen[chat] = int(time.time())
        if len(seen) > 50: seen.pop(next(iter(seen)))
        return
    if k != "group": return
    fresh = chat not in db["groups"]
    g = group(chat)
    if g["access"] != "full":          # بدون «دسترسی کامل» (تأیید سازنده) ربات پیام‌های گروه را نمی‌خواند و ذخیره نمی‌کند
        if not g.get("warned_access"):
            g["warned_access"] = True
            request_access(chat, g)
        return
    if fresh and fon(g, "hub"): post_hub(chat, g)
    if not g["active"]: return
    is_new, now = "new_message" in update, time.time()
    if is_new:
        senders[chat].append((mid, uid))
        g["stats"]["messages"] += 1
        d = snips[chat]
        d[uid] = ((text[:24] or "(رسانه)"), mid, now)
        if len(d) > 300:
            for u, _ in sorted(d.items(), key=lambda x: x[1][2])[:50]: d.pop(u)
    r = role(chat, uid)
    if r == "unknown" and not g["owner_ids"] and not g["admins"]:
        if not g.get("warned"):
            g["warned"] = True
            notify_builders(f"⚠️ گروه «{g['name']}» ثبت شد ولی مالک آن ناشناخته است و تا مشخص‌شدن مالک، ربات در آن کاری نمی‌کند.\n"
                            "از پنل سازنده ← گروه‌ها ← این گروه ← 👑 مالک، مالک را تعیین کنید.", [[("b|gp|0", "🏘 گروه‌ها")]])
        return
    staff = is_staff(chat, g, uid, r)
    if g["force"] and fon(g, "force") and not staff and uid not in g["vips"]:
        missing = joined_all(chat, g, uid)
        if missing:
            g["stats"]["deleted"] += delete(chat, mid)
            if now - force_note.get((chat, uid), 0) > 60:
                force_note[(chat, uid)] = now
                notice(chat, T("force_need", g, user=pname(g, uid), list="\n".join(f"• {t['title']} {t['link']}" for t in missing)),
                       inline=[[("h|jn", "✅ عضو شدم")]], secs=30)
            return
    pw = pwait.get((chat, uid))
    if pw and is_new and text:
        pst = states.get(pw[0])
        pwait.pop((chat, uid), None)
        if staff and pst and pw[1] > now and pst.get("wait"): return apply_wait(chat, uid, pst, text)
    if is_new and text and typed(chat, g, uid, text, mid): return
    if staff or uid in g["vips"]:
        if is_new:
            g["users"][uid] = g["users"].get(uid, 0) + 1
            play(chat, g, uid, text, mid)
            msg_xp(chat, g, uid, text)
            if not assistant_reply(chat, g, uid, text, msg, mid): autoreply(chat, g, uid, text, mid)
        return
    if not is_new and "edit" in g["locks"] and fon(g, "locks"):
        g["stats"]["deleted"] += delete(chat, mid)
        return
    if g["muted"].get(uid, 0) > now or g["lock_until"] > now or night_now(g):
        g["stats"]["deleted"] += delete(chat, mid)
        return
    if g["slow"] and fon(g, "slow") and is_new and now - last_sent.get((chat, uid), 0) < g["slow"]:
        g["stats"]["deleted"] += delete(chat, mid)
        return
    reason = violation(g, msg, text, uid)
    if not reason and is_new and g["dupe"] and fon(g, "spam") and text:
        prev, n = last_text.get((chat, uid), ("", 0))
        n = n + 1 if prev == text else 1
        last_text[(chat, uid)] = (text, n)
        if n > g["dupe"]: reason = "پیام تکراری"
    if reason:
        g["stats"]["deleted"] += delete(chat, mid)
        log(g, f"🗑 حذف ({reason}) از {uid[-8:]}: {text[:60]}")
        raid(chat, g, uid)
        if "all" not in g["locks"]:
            who = pname(g, uid)
            shield = g["game"] and fon(g, "shop") and consume(g, uid, "shield")
            wt = T("shield", g, user=who) if shield else warn(chat, g, uid)
            notice(chat, T("w_" + warn_cat(reason), g, user=who, reason=reason, warn=wt, group=g["name"]))
        return
    q = flood[(chat, uid)]
    q.append(now)
    while q and q[0] < now - 10: q.popleft()
    if is_new and g["flood"] and fon(g, "spam") and len(q) > g["flood"]:
        q.clear()
        g["muted"][uid] = now + 300
        return notice(chat, T("flood", g, user=pname(g, uid)))
    if is_new:
        first = uid not in g["users"]
        g["users"][uid] = g["users"].get(uid, 0) + 1
        last_sent[(chat, uid)] = now
        play(chat, g, uid, text, mid)
        msg_xp(chat, g, uid, text)
        if len(g["users"]) > 6000: g["users"] = dict(sorted(g["users"].items(), key=lambda x: -x[1])[:4000])
        if first and g["welcome"] and fon(g, "welcome"): notice(chat, fill(g["welcome"], user=pname(g, uid), group=g["name"]), reply=mid, secs=60)
        if not assistant_reply(chat, g, uid, text, msg, mid): autoreply(chat, g, uid, text, mid)

# ---------- پنل سازنده: پیام‌ها، دستیار، پاسخ خودکار، زمان‌بندی، سوال‌های جرعت حقیقت، دسترسی گروه‌ها ----------
BL_TITLE = {"ar": "💬 پاسخ‌های خودکار", "tm": "⏰ پیام‌های زمان‌بندی (همه‌ی گروه‌های دارای دسترسی)", "tr": "🫣 حقیقت‌های آماده",
            "dr": "😈 جرعت‌های آماده", "ic": "💬 گفت‌وگوهای دستیار", "bw": "🚫 کلمات ناسزا (علاوه بر فهرست پیش‌فرض)"}
BL_PARENT = {"ar": "home", "tm": "home", "tr": "tdm", "dr": "tdm", "ic": "ast", "bw": "home"}
BL_PROMPT = {"ar": "این شکل بفرستید:\nکلید = پاسخ   (فقط وقتی پیام دقیقاً همین باشد)\nکلید ~ پاسخ   (اگر کلید داخل پیام باشد)\nمتغیرها: {user} {group}",
             "tm": "این شکل بفرستید (دقیقه = متن؛ برای همه‌ی گروه‌های دارای دسترسی):\n60 = قوانین را رعایت کنید",
             "tr": "متن حقیقت را بفرستید:", "dr": "متن جرعت را بفرستید:",
             "ic": "کلیدواژه‌ها را با کاما، بعد = ، بعد پاسخ‌ها را با | بنویسید:\nسلام، درود = سلام {user}! | درود {user} 👋\nمتغیرها: {user} {name} {group} {rules}",
             "bw": "کلمه‌ی ناسزا/ممنوعی را بفرستید که در پیام‌های اختصاصی مالک‌ها و نام اعضا مجاز نباشد:"}

def bl_items(key):
    B = db["bot"]
    if key == "ar": return [f"{a['k']} {'~' if a.get('m') == 'has' else '='} {a['r']}" for a in autoreplies()]
    if key == "tm": return [f"هر {t['every']} دقیقه: {t['text']}" for t in B["timers"]]
    if key in ("tr", "dr"): return list(tod_bank("truth" if key == "tr" else "dare"))
    if key == "bw": return list(B["badwords"])
    return [f"{'، '.join(it['k'])} ← {len(it['r'])} پاسخ" for it in assistant()["intents"]]

def bl_delete(key, i):
    L = {"ar": autoreplies, "tm": lambda: db["bot"]["timers"], "tr": lambda: tod_bank("truth"), "dr": lambda: tod_bank("dare"),
         "ic": lambda: assistant()["intents"], "bw": lambda: db["bot"]["badwords"]}[key]()
    if 0 <= i < len(L): L.pop(i)

def bl_add(key, t):
    B = db["bot"]
    if key == "ar":
        m = re.match(r"^(.{1,40}?)\s*([=~])\s*(.{1,300})$", t, re.S)
        if not m: return "فرمت نامعتبر (کلید = پاسخ)."
        if len(autoreplies()) >= 50: return "حداکثر ۵۰ پاسخ خودکار."
        autoreplies().append({"k": m[1].strip(), "r": m[3].strip(), "m": "has" if m[2] == "~" else "exact"})
        return "✅ ثبت شد."
    if key == "tm":
        k, sep, v = t.translate(FA).partition("=")
        if not (sep and k.strip().isdecimal() and int(k) >= 1 and v.strip()): return "فرمت نامعتبر (دقیقه = متن)."
        if len(B["timers"]) >= 10: return "حداکثر ۱۰ پیام زمان‌بندی."
        B["timers"].append({"every": int(k), "text": t.partition("=")[2].strip()[:500], "last": time.time()})
        return "✅ ثبت شد."
    if key in ("tr", "dr"):
        bank = tod_bank("truth" if key == "tr" else "dare")
        if not 3 <= len(t) <= 200: return "متن باید بین ۳ تا ۲۰۰ حرف باشد."
        if t in bank or len(bank) >= 200: return "تکراری است یا سقف ۲۰۰ تا پر شده."
        bank.append(t)
        return "✅ ثبت شد."
    if key == "bw":
        if not 2 <= len(t) <= 30 or t in B["badwords"] or len(B["badwords"]) >= 300: return "نامعتبر، تکراری یا سقف پر است."
        B["badwords"].append(t)
        return "✅ ثبت شد."
    k, sep, r = t.partition("=")
    kws = [x.strip() for x in re.split(r"[،,]", k) if x.strip()]
    reps = [x.strip() for x in r.split("|") if x.strip()]
    if not (sep and kws and reps): return "فرمت نامعتبر."
    if len(assistant()["intents"]) >= 40: return "حداکثر ۴۰ گفت‌وگو."
    assistant()["intents"].append({"k": kws[:10], "r": reps[:8]})
    return "✅ ثبت شد."

def _scope(st, scope):
    if scope == "g": return "سراسری", db["bot"]["msgs"]
    gid = _gid(st, scope)
    return (db["groups"][gid]["name"], db["groups"][gid]["msgs"]) if gid else (None, None)

def BV_ml(st, uid, scope="g", page="0"):
    name, store = _scope(st, scope)
    if store is None: return BV_gp(st, uid)
    p = max(int(page), 0)
    chunk = MSGS[p * 9:(p + 1) * 9]
    nav = ([(f"b|ml|{scope}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|ml|{scope}|{p + 1}", "▶️")] if (p + 1) * 9 < len(MSGS) else [])
    back = bback("home") if scope == "g" else bback("g", scope)
    return (f"📝 پیام‌های ربات — {name}\n(✏️ = متن سفارشی دارد)\nهمه‌ی پیام‌های ربات فقط توسط شما نوشته می‌شود؛ مالک و مدیر گروه نمی‌توانند تغییرشان دهند."), \
        grid([(f"b|mv|{scope}|{p * 9 + i}", ("✏️ " if k in store else "") + short(t, 12)) for i, (k, t, _, _) in enumerate(chunk)]) + ([nav] if nav else []) + [[back]]

def BV_mv(st, uid, scope="g", idx="0"):
    name, store = _scope(st, scope)
    if store is None or not (idx.isdecimal() and int(idx) < len(MSGS)): return BV_ml(st, uid, scope)
    k, title, default, vs = MSGS[int(idx)]
    cur = store.get(k) or (db["bot"]["msgs"].get(k) if scope != "g" else None) or default
    return (f"📝 {title} — {name}\n\nمتن فعلی:\n{cur}\n\nمتغیرهای مجاز: {vs or 'ندارد'}"), [
        [(f"b|me|{scope}|{idx}", "✏️ ویرایش"), (f"b|mr|{scope}|{idx}", "↩️ پیش‌فرض"), bback("ml", scope, str(int(idx) // 9))]]

def BV_ast(st, uid):
    A = assistant()
    return (f"🤖 دستیار «{A['name']}»\nوضعیت: {'روشن' if A['on'] else 'خاموش'} | گفت‌وگوها: {len(A['intents'])}\n"
            f"هوش مصنوعی: {'متصل' if AI_API_URL and AI_API_KEY else 'تنظیم نشده (فقط گفت‌وگوهای نوشته‌شده)'}\n"
            "دستیار فقط وقتی اسمش در پیام باشد یا روی پیام‌های خود ربات ریپلای شود جواب می‌دهد؛ این قابلیت باید برای گروه فعال شده باشد."), [
        [("b|ast_t", "🟢 روشن" if A["on"] else "🔴 خاموش"), ("b|an", "✏️ نام"), ("b|ap", "🧠 شخصیت")], [("b|bl|ic|0", "💬 گفت‌وگوها"), bback()]]

def BV_bl(st, uid, key="ar", page="0"):
    items = bl_items(key)
    pages = max(1, -(-len(items) // PAGE))
    p = min(max(int(page), 0), pages - 1)
    chunk = items[p * PAGE:(p + 1) * PAGE]
    nav = ([(f"b|bl|{key}|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|bl|{key}|{p + 1}", "▶️")] if p < pages - 1 else [])
    return (f"{BL_TITLE[key]} ({len(items)})\n" + ("\n".join(f"{p * PAGE + i}) {short(x, 40)}" for i, x in enumerate(chunk, 1)) or "خالی است.")), \
        grid([(f"b|bd|{key}|{p * PAGE + i}", f"🗑 {p * PAGE + i + 1}") for i in range(len(chunk))]) + ([nav] if nav else []) + [[(f"b|ba|{key}", "➕ افزودن"), bback(BL_PARENT[key])]]

def BV_tdm(st, uid):
    return (f"🎭 سوال‌های آماده‌ی جرعت حقیقت (سراسری)\nحقیقت: {len(tod_bank('truth'))} | جرعت: {len(tod_bank('dare'))}\n"
            "اگر پرسنده خودش سوال ننویسد، از این‌ها استفاده می‌شود."), [[("b|bl|tr|0", "🫣 حقیقت‌ها"), ("b|bl|dr|0", "😈 جرعت‌ها"), bback()]]

def BV_gg(st, uid, i):
    gid = _gid(st, i)
    if not gid: return BV_gp(st, uid)
    g = db["groups"][gid]
    return (f"🎁 دسترسی‌های «{g['name']}»\nهر مورد را فقط شما می‌توانید به گروه بدهید (✅ داده‌شده، ⬜️ نداده)."), \
        grid([(f"b|ggx|{i}|{k}", ("✅ " if (g["game"] if k == "game" else k in g["grants"]) else "⬜️ ") + short(l.split(" ", 1)[1], 12)) for k, l in GRANTS]) + [[bback("g", str(i))]]

def BV_dg(st, uid):
    B = db["bot"]
    return ("🎁 پیش‌فرض گروه‌های جدید\nدسترسی کامل: تا شما تأیید نکنید ربات پیام‌های گروه را نمی‌خواند.\nدسترسی‌های انتخاب‌شده به گروه‌های جدید داده می‌شود."), [
        [("b|da", "🔒 تأیید دستی دسترسی کامل" if B["default_access"] != "full" else "🔓 دسترسی کامل خودکار")]] + \
        grid([(f"b|dgx|{k}", ("✅ " if k in B["default_grants"] else "⬜️ ") + short(l.split(" ", 1)[1], 12)) for k, l in GRANTS]) + [[bback("df")]]

BVIEWS.update({"ml": BV_ml, "mv": BV_mv, "ast": BV_ast, "bl": BV_bl, "tdm": BV_tdm, "gg": BV_gg, "dg": BV_dg})

def request_access(chat, g):
    """گروه جدید بدون دسترسی کامل: ربات پیام‌ها را نمی‌خواند و از سازنده تأیید می‌خواهد."""
    P_ = db["bot"]["pending_access"]
    if chat not in P_: P_.append(chat)
    del P_[:-30]
    notify_builders(f"🆕 گروه «{g['name']}» (…{chat[-6:]}) ثبت شد، ولی تا تأیید شما ربات به پیام‌های آن دسترسی ندارد.\nدسترسی کامل را تأیید می‌کنید؟",
                    [[(f"b|aa|{chat[-8:]}", "✅ تأیید دسترسی کامل"), (f"b|ar|{chat[-8:]}", "❌ فعلاً نه")]])

def apply_bwait(chat, uid, st, text):
    w, B, t = st.pop("bwait"), db["bot"], text.strip()
    key = w if isinstance(w, str) else w[0]
    st["msg"] = None
    if key == "bc":
        st["bc_text"] = t[:1000]
        return bshow(chat, uid, st, "bcp")
    if key in ("dr", "dw"):
        B["defaults"]["rules" if key == "dr" else "welcome"] = t[:1000 if key == "dr" else 300]
        audit(uid, "متن پیش‌فرض")
        return bshow(chat, uid, st, "df", flash="✅ ذخیره شد.")
    if key == "msg":
        _, store = _scope(st, w[1])
        idx = [m[0] for m in MSGS].index(w[2])
        if store is not None and t:
            store[w[2]] = t[:600]
            audit(uid, f"پیام {w[2]} ({'سراسری' if w[1] == 'g' else 'گروه'})")
        return bshow(chat, uid, st, "mv", w[1], str(idx), flash="✅ ذخیره شد.")
    if key in ("gr", "gw"):
        g = db["groups"].get(w[1])
        if g:
            g["rules" if key == "gr" else "welcome"] = t[:1000 if key == "gr" else 300]
            audit(uid, f"{'قوانین' if key == 'gr' else 'خوشامد'} {g['name']}")
        i = (st.get("gall") or []).index(w[1]) if w[1] in (st.get("gall") or []) else 0
        return bshow(chat, uid, st, "g", str(i), flash="✅ ذخیره شد.")
    if key == "bl":
        return bshow(chat, uid, st, "bl", w[1], "0", flash=bl_add(w[1], t))
    if key == "price":
        n = t.translate(FA).replace(",", "").replace("٬", "")
        if n.isdecimal() and 0 <= int(n) <= 100_000_000:
            B["prices"][w[1]] = int(n)
            audit(uid, f"قیمت {w[1]}")
            return bshow(chat, uid, st, "pay", flash="✅ قیمت ذخیره شد.")
        return bshow(chat, uid, st, "pay", flash="❌ فقط عدد (تومان) بفرستید.")
    if key == "payinfo":
        B["pay_info"] = t[:500]
        audit(uid, "روش پرداخت")
        return bshow(chat, uid, st, "pay", flash="✅ ذخیره شد.")
    A = assistant()
    if key == "an" and t: A["name"] = t[:20]
    if key == "ap" and t: A["persona"] = t[:800]
    audit(uid, "تنظیم دستیار")
    bshow(chat, uid, st, "ast", flash="✅ ذخیره شد.")

def builder_extra(chat, uid, st, act, a):
    """عملیات پنل سازنده که نما نیستند. True = رسیدگی شد."""
    B = db["bot"]
    if act == "me" and len(a) == 2 and a[1].isdecimal() and int(a[1]) < len(MSGS):
        k, title, default, vs = MSGS[int(a[1])]
        st["bwait"] = ("msg", a[0], k)
        ui_show(chat, st, f"✏️ متن جدید «{title}» را بفرستید.\nمتغیرهای مجاز: {vs or 'ندارد'}\n\nپیش‌فرض:\n{default}", [[(f"b|mv|{a[0]}|{a[1]}", "❌ انصراف")]])
        return True
    if act == "mr" and len(a) == 2 and a[1].isdecimal() and int(a[1]) < len(MSGS):
        _, store = _scope(st, a[0])
        if store is not None: store.pop(MSGS[int(a[1])][0], None)
        audit(uid, f"بازگشت پیام {MSGS[int(a[1])][0]} به پیش‌فرض")
        bshow(chat, uid, st, "mv", a[0], a[1], flash="↩️ به پیش‌فرض برگشت.")
        return True
    if act == "ast_t":
        A = assistant(); A["on"] = not A["on"]; audit(uid, f"دستیار {'روشن' if A['on'] else 'خاموش'}")
        bshow(chat, uid, st, "ast")
        return True
    if act in ("an", "ap"):
        st["bwait"] = (act,)
        ui_show(chat, st, "نام جدید دستیار را بفرستید:" if act == "an" else "شخصیت/دستور رفتاری دستیار (برای هوش مصنوعی) را بفرستید:", [[("b|ast", "❌ انصراف")]])
        return True
    if act == "ba" and a and a[0] in BL_PROMPT:
        st["bwait"] = ("bl", a[0])
        ui_show(chat, st, BL_PROMPT[a[0]], [[(f"b|bl|{a[0]}|0", "❌ انصراف")]])
        return True
    if act == "bd" and len(a) == 2 and a[0] in BL_TITLE and a[1].isdecimal():
        bl_delete(a[0], int(a[1]))
        bshow(chat, uid, st, "bl", a[0], str(int(a[1]) // PAGE))
        return True
    if act in ("gr", "gw") and a:
        gid = _gid(st, a[0])
        if gid:
            st["bwait"] = (act, gid)
            ui_show(chat, st, "متن قوانین این گروه را بفرستید:" if act == "gr" else "متن خوشامد این گروه را بفرستید (برای اولین پیام هر عضو؛ {user} و {group} مجازند):", [[(f"b|g|{a[0]}", "❌ انصراف")]])
        return True
    gid = _gid(st, a[0]) if a and act in ("ac", "ggx") else None
    g = db["groups"].get(gid) if gid else None
    if act == "ac" and g:
        g["access"] = "none" if g["access"] == "full" else "full"
        if g["access"] == "full" and fon(g, "hub"): post_hub(gid, g)
        audit(uid, f"دسترسی کامل {g['name']}: {g['access']}")
        bshow(chat, uid, st, "g", a[0])
        return True
    if act == "ggx" and g and len(a) == 2 and a[1] in dict(GRANTS):
        if a[1] == "game": g["game"] = not g["game"]
        else: g["grants"] = sorted(set(g["grants"]) ^ {a[1]})
        audit(uid, f"دسترسی {a[1]} برای {g['name']}")
        bshow(chat, uid, st, "gg", a[0])
        return True
    if act == "dgx" and a and a[0] in dict(GRANTS):
        B["default_grants"] = sorted(set(B["default_grants"]) ^ {a[0]})
        bshow(chat, uid, st, "dg")
        return True
    if act == "da":
        B["default_access"] = "none" if B["default_access"] == "full" else "full"
        audit(uid, f"پیش‌فرض دسترسی گروه‌های جدید: {B['default_access']}")
        bshow(chat, uid, st, "dg")
        return True
    if act in ("aa", "ar") and a:
        c = next((x for x in db["groups"] if x.endswith(a[0])), None)
        if c and c in B["pending_access"]: B["pending_access"].remove(c)
        if act == "aa" and c:
            db["groups"][c]["access"] = "full"
            if fon(db["groups"][c], "hub"): post_hub(c, db["groups"][c])
            audit(uid, f"تأیید دسترسی کامل {db['groups'][c]['name']}")
        bshow(chat, uid, st, "home", flash="✅ دسترسی کامل تأیید شد." if act == "aa" and c else "رد شد.")
        return True
    return False

# ---------- فروش قابلیت‌ها (مالک پرداخت می‌کند ← سازنده تأیید می‌کند) و پیام اخطار اختصاصی ----------
PRODUCTS = [("game", "🎮 بازی و امتیاز"), ("ownmsgs", "✍️ پیام اخطار اختصاصی"), ("force", "🔗 عضویت اجباری")]
PRODUCT_NOTE = {"game": "با فعال‌شدن، همه‌ی اعضای گروه می‌توانند بازی کنند.",
                "ownmsgs": "مالک و مدیران متن اخطارها را خودشان می‌نویسند (بدون ناسزا، لینک و آیدی).",
                "force": "اعضا باید در کانال یا گروه تعیین‌شده‌ی شما عضو باشند."}
PD = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
WARN_MSGS = [(k, t) for k, t, _, _ in MSGS if k.startswith("w_")]      # فقط اخطارها را مالک (پس از خرید) می‌تواند بنویسد
WARN_KEYS = [k for k, _ in WARN_MSGS]
BAD_BASE = ["کیر", "کص", "کون", "کونی", "جنده", "جاکش", "کثافت", "حرامزاده", "حرومزاده", "گایید", "گاییدم", "گاییدن", "ننت", "مادرجنده",
            "مادرقحبه", "پدرسگ", "پدرسوخته", "عوضی", "بیشعور", "احمق", "خرفت", "لاشی", "گوه", "مرتیکه", "بیناموس", "کسخل", "دیوث", "قحبه", "فاحشه"]

def price_txt(n): return f"{n:,}".replace(",", "٬").translate(PD) + " تومان"
def price_of(key): return db["bot"]["prices"].get(key, 0)
def owned(g, key): return bool(g["game"]) if key == "game" else key in g["grants"]
def pending_order(gid, key): return next((o for o in db["bot"]["orders"] if o["gid"] == gid and o["key"] == key and o["st"] == "pending"), None)

def has_bad(text):
    """فیلتر ناسزا: توکن کامل (برای کلمه‌های کوتاه) + حالت پراکنده‌نویسی (برای کلمه‌های ≥۴ حرف). لیست سازنده هم اعمال می‌شود."""
    B = {norm(w) for w in BAD_BASE + db["bot"]["badwords"]}
    t = norm(text)
    if any(x in B for x in re.findall(r"\w+", t)): return True
    compact = re.sub(r"[\s.\-_*•·\u200c]+", "", t)
    return any(len(w) >= 4 and w in compact for w in B)

def clean_msg(text):
    """اعتبارسنجی پیامی که مالک می‌نویسد (پیام سازنده از این فیلتر معاف است)."""
    t = text.strip()
    if not 5 <= len(t) <= 300: return "متن باید بین ۵ تا ۳۰۰ حرف باشد."
    n = norm(t)
    if re.search(r"(https?://|www\.|@\w{3,}|\b[\w-]+\.(ir|com|org|net|me|ly)\b)", n) or re.search(r"(?<!\d)(\+?98|0)?9\d{9}(?!\d)", re.sub(r"[\s\-]", "", n)):
        return "لینک، آیدی و شماره تلفن در پیام مجاز نیست."
    if has_bad(t): return "این متن شامل کلمه‌ی ناسزا یا ممنوع است؛ لطفاً مؤدبانه بنویسید."
    return None

def refresh_hub(c, g):
    if not (g.get("hub") and edit_msg(c, g["hub"], hub_text(g))): post_hub(c, g)

def place_order(gid, g, uid, pkey, code):
    if pkey not in dict(PRODUCTS) or owned(g, pkey) or pending_order(gid, pkey): return "این سفارش قابل ثبت نیست."
    if role(gid, uid) != "owner": return "فقط مالک گروه می‌تواند خرید کند."
    code, B = code.strip()[:60], db["bot"]
    if len(code) < 3: return "کد پیگیری نامعتبر است؛ دوباره از «پرداخت کردم» شروع کنید."
    if sum(1 for o in B["orders"] if o["gid"] == gid and time.time() - o["ts"] < 86400) >= 5: return "سقف ثبت سفارش روزانه پر شده است."
    B["order_seq"] += 1
    oid = str(B["order_seq"])
    B["orders"].append({"id": oid, "gid": gid, "key": pkey, "uid": uid, "code": code, "ts": int(time.time()), "st": "pending"})
    del B["orders"][:-200]
    notify_builders(f"🧾 سفارش جدید #{oid}\nگروه: «{g['name']}»\nمحصول: {dict(PRODUCTS)[pkey]}\nمبلغ: {price_txt(price_of(pkey))}\nکد پیگیری: {code}",
                    [[(f"b|pa|{oid}", "✅ تأیید پرداخت"), (f"b|px|{oid}", "❌ رد")]])
    return f"✅ سفارش #{oid} ثبت شد؛ بعد از تأیید سازنده فعال می‌شود."

def apply_wait(chat, uid, st, text):
    key, gid = st.pop("wait")
    g, t, flash = group(gid), text.strip(), "✅ انجام شد."
    back = ("ls", key, "0") if key in LIST_PARENT else {"force": ("fc",), "restore": ("bk",), "receipt": ("sp",), "ownmsg": ("mg", "0")}[key]
    if key in ("words", "allow"):
        v = t.lower() if key == "allow" else t
        if 1 <= len(v) <= 40 and v not in g[key]: g[key].append(v)
        else: flash = "نامعتبر یا تکراری است."
    elif key == "force": flash, st["fcands"] = force_add(gid, g, uid, t)
    elif key == "restore": flash = restore(g, t)
    elif key == "receipt": flash = place_order(gid, g, uid, st.get("pkey"), t)
    elif key == "ownmsg":
        mk = st.get("mkey")
        err = clean_msg(t) if fon(g, "ownmsgs") and mk in WARN_KEYS else T("off")
        back = ("mm", str(WARN_KEYS.index(mk))) if mk in WARN_KEYS else ("mg", "0")
        if err: flash = "❌ " + err
        else: g["msgs"][mk] = t; flash = "✅ ذخیره شد."
    st["msg"] = None
    show_view(chat, uid, st, *back, flash=flash)

PROMPTS.update({"receipt": "کد پیگیری پرداخت (یا ۴ رقم آخر کارت پرداخت‌کننده) را بفرستید:",
                "ownmsg": "متن جدید اخطار را بفرستید (بدون ناسزا، لینک و آیدی؛ متغیرها: {user} {warn} {reason} {group})."})

def V_sp(st, uid, gid, g):
    lines = []
    for k, title in PRODUCTS:
        s_ = "✅ فعال" if owned(g, k) else ("⏳ در انتظار تأیید پرداخت" if pending_order(gid, k) else f"🛒 {price_txt(price_of(k))}")
        lines.append(f"{title} — {s_}\n   {PRODUCT_NOTE[k]}")
    return "🛒 خرید قابلیت‌ها\n\n" + "\n".join(lines) + "\n\nفقط مالک گروه می‌تواند خرید کند.", \
        grid([(f"p|sb|{k}", "🛒 " + t.split(" ", 1)[1]) for k, t in PRODUCTS if not owned(g, k)]) + [[BK("gh")]]

def V_sb(st, uid, gid, g, key="game"):
    if key not in dict(PRODUCTS): return V_sp(st, uid, gid, g)
    po = pending_order(gid, key)
    info = db["bot"]["pay_info"] or "روش پرداخت هنوز توسط سازنده تعیین نشده؛ با سازنده‌ی ربات تماس بگیرید."
    text = (f"{dict(PRODUCTS)[key]}\nقیمت: {price_txt(price_of(key))}\n{PRODUCT_NOTE[key]}\n\n💳 روش پرداخت:\n{info}\n\n"
            "۱) مبلغ را پرداخت کنید\n۲) «پرداخت کردم» را بزنید و کد پیگیری را بفرستید\n۳) سازنده تأیید می‌کند و قابلیت فوراً فعال می‌شود." +
            (f"\n\n⏳ سفارش #{po['id']} شما در انتظار تأیید است." if po else ""))
    return text, [[] if po else [(f"p|so|{key}", "✅ پرداخت کردم")], [BK("sp")]] if False else ([[BK("sp")]] if po else [[(f"p|so|{key}", "✅ پرداخت کردم"), BK("sp")]])

def V_mg(st, uid, gid, g, page="0"):
    if not fon(g, "ownmsgs"):
        return (f"✍️ پیام اخطار اختصاصی\nبا خرید این قابلیت ({price_txt(price_of('ownmsgs'))}) متن اخطارهای گروه را خودتان می‌نویسید "
                "(بدون ناسزا، لینک و آیدی؛ پیام‌های دیگر ربات همچنان با سازنده است)."), [[("p|sb|ownmsgs", "🛒 خرید"), BK("tx")]]
    p = min(max(int(page), 0), (len(WARN_MSGS) - 1) // 9)
    chunk = WARN_MSGS[p * 9:p * 9 + 9]
    nav = ([(f"p|mg|{p - 1}", "◀️")] if p > 0 else []) + ([(f"p|mg|{p + 1}", "▶️")] if (p + 1) * 9 < len(WARN_MSGS) else [])
    return "✍️ پیام‌های اخطار گروه (✏️ = متن اختصاصی دارد)", \
        grid([(f"p|mm|{p * 9 + i}", ("✏️ " if k in g["msgs"] else "") + short(t.split(" ", 1)[1], 12)) for i, (k, t) in enumerate(chunk)]) + ([nav] if nav else []) + [[BK("tx")]]

def V_mm(st, uid, gid, g, idx="0"):
    if not (idx.isdecimal() and int(idx) < len(WARN_MSGS)) or not fon(g, "ownmsgs"): return V_mg(st, uid, gid, g)
    k, title = WARN_MSGS[int(idx)]
    cur = g["msgs"].get(k) or db["bot"]["msgs"].get(k) or MSG_DEF[k]
    return f"{title}\n\nمتن فعلی:\n{cur}\n\nمتغیرهای مجاز: {{user}} {{warn}} {{reason}} {{group}}", [
        [(f"p|me|{idx}", "✏️ ویرایش"), (f"p|mx|{idx}", "↩️ پیش‌فرض"), BK("mg", str(int(idx) // 9))]]

VIEWS.update({"sp": V_sp, "sb": V_sb, "mg": V_mg, "mm": V_mm})

def panel_extra(chat, uid, st, act, a, g, gid, ing, key):
    """اقدام‌های پنل مالک مربوط به خرید و پیام اخطار؛ True = رسیدگی شد."""
    def ask(wait, prompt, back):
        st["wait"], st["back"] = wait, back
        if ing: pwait[(chat, uid)] = (key, time.time() + 180)
        ui_show(chat, st, prompt, [[("p|cx", "❌ انصراف")]])
    if act == "so" and a and a[0] in dict(PRODUCTS):
        if role(gid, uid) != "owner": show_view(chat, uid, st, "sp", flash="فقط مالک گروه می‌تواند خرید کند.")
        elif owned(g, a[0]) or pending_order(gid, a[0]): show_view(chat, uid, st, "sp")
        else:
            st["pkey"] = a[0]
            ask(("receipt", gid), PROMPTS["receipt"], ("sb", a[0]))
        return True
    if act == "me" and a and a[0].isdecimal() and int(a[0]) < len(WARN_MSGS):
        if not fon(g, "ownmsgs"): show_view(chat, uid, st, "mg")
        else:
            st["mkey"] = WARN_MSGS[int(a[0])][0]
            ask(("ownmsg", gid), PROMPTS["ownmsg"], ("mm", a[0]))
        return True
    if act == "mx" and a and a[0].isdecimal() and int(a[0]) < len(WARN_MSGS):
        if fon(g, "ownmsgs"): g["msgs"].pop(WARN_MSGS[int(a[0])][0], None)
        show_view(chat, uid, st, "mm", a[0], flash="↩️ به پیش‌فرض برگشت.")
        return True
    return False

# ---------- پنل سازنده: فروش و سفارش‌ها و ناسزاها ----------
def BV_pay(st, uid):
    B = db["bot"]
    return ("💳 فروش قابلیت‌ها\n" + "\n".join(f"{t}: {price_txt(price_of(k))}" for k, t in PRODUCTS) +
            f"\n\nروش پرداخت:\n{B['pay_info'] or 'تعیین نشده'}\nسفارش‌های در انتظار: {sum(1 for o in B['orders'] if o['st'] == 'pending')}"), [
        [(f"b|pp|{k}", "💰 " + t.split(" ", 1)[1]) for k, t in PRODUCTS], [("b|pi", "💳 روش پرداخت"), ("b|or|0", "📋 سفارش‌ها"), bback()]]

def BV_or(st, uid, page="0"):
    L = list(reversed(db["bot"]["orders"]))
    p = min(max(int(page), 0), max(0, (len(L) - 1) // 6))
    chunk, icon = L[p * 6:p * 6 + 6], {"pending": "⏳", "paid": "✅", "rejected": "❌"}
    gname = lambda o: db["groups"].get(o["gid"], {}).get("name", "—")
    nav = ([(f"b|or|{p - 1}", "◀️")] if p > 0 else []) + ([(f"b|or|{p + 1}", "▶️")] if (p + 1) * 6 < len(L) else [])
    return (f"📋 سفارش‌ها ({len(L)})\n" + ("\n".join(f"{icon[o['st']]} #{o['id']} «{gname(o)}» {dict(PRODUCTS)[o['key']].split(' ', 1)[1]} — {o['code']}" for o in chunk) or "سفارشی نیست.")), \
        grid([(f"b|ov|{o['id']}", f"🔎 #{o['id']}") for o in chunk if o["st"] == "pending"]) + ([nav] if nav else []) + [[bback("pay")]]

def BV_ov(st, uid, oid="0"):
    o = next((x for x in db["bot"]["orders"] if x["id"] == oid), None)
    if not o: return BV_or(st, uid)
    return (f"🧾 سفارش #{o['id']} — «{db['groups'].get(o['gid'], {}).get('name', '—')}»\nمحصول: {dict(PRODUCTS)[o['key']]}\nمبلغ: {price_txt(price_of(o['key']))}\n"
            f"کد پیگیری: {o['code']}\nوضعیت: {o['st']}"), [[(f"b|pa|{o['id']}", "✅ تأیید"), (f"b|px|{o['id']}", "❌ رد"), bback("or", "0")]] if o["st"] == "pending" else [[bback("or", "0")]]

BVIEWS.update({"pay": BV_pay, "or": BV_or, "ov": BV_ov})

def builder_extra2(chat, uid, st, act, a):
    B = db["bot"]
    if act == "pp" and a and a[0] in dict(PRODUCTS):
        st["bwait"] = ("price", a[0])
        ui_show(chat, st, f"قیمت جدید «{dict(PRODUCTS)[a[0]]}» را به تومان (فقط عدد) بفرستید.\nفعلی: {price_txt(price_of(a[0]))}", [[("b|pay", "❌ انصراف")]])
        return True
    if act == "pi":
        st["bwait"] = ("payinfo",)
        ui_show(chat, st, "روش پرداخت را بنویسید (مثلاً شماره کارت و نام صاحب کارت یا لینک درگاه). این متن به مالک‌ها نشان داده می‌شود:", [[("b|pay", "❌ انصراف")]])
        return True
    if act in ("pa", "px") and a:
        o = next((x for x in B["orders"] if x["id"] == a[0]), None)
        if not o or o["st"] != "pending":
            bshow(chat, uid, st, "or", "0", flash="این سفارش قبلاً بررسی شده یا وجود ندارد.")
            return True
        g, feat = db["groups"].get(o["gid"]), dict(PRODUCTS)[o["key"]].split(" ", 1)[1]
        if act == "pa" and g:
            o["st"] = "paid"
            extra = ""
            if o["key"] == "game":
                g["game"] = True
                extra = "\n🎮 همه‌ی اعضای گروه از «منوی گروه» می‌توانند بازی کنند."
            else:
                g["grants"] = sorted(set(g["grants"]) | {o["key"]})
            send(o["gid"], T("buy_ok", g, feature=feat, extra=extra))
            if o["key"] == "game": refresh_hub(o["gid"], g)
        else:
            o["st"] = "rejected"
            if g: send(o["gid"], T("buy_no", g, feature=feat))
        audit(uid, f"سفارش #{o['id']} {'تأیید' if o['st'] == 'paid' else 'رد'} شد")
        bshow(chat, uid, st, "or", "0", flash="✅ تأیید و فعال شد." if o["st"] == "paid" else "رد شد.")
        return True
    return False

# ---------- وب‌سرور کوچک برای Render (سرویس رایگان) ----------
LOCK = threading.RLock()
HOOK = "/inline/" + hashlib.sha256(("hook:" + TOKEN).encode()).hexdigest()[:32]   # مسیر مخفی تا کسی کلیک جعلی نفرستد

class Ping(BaseHTTPRequestHandler):
    timeout = 15
    def do_POST(self):
        if not self.path.startswith(HOOK):
            self.send_response(404); self.end_headers(); return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            up = json.loads(self.rfile.read(min(n, 100000)))
            self.send_response(200); self.end_headers(); self.wfile.write(b"OK")
            if DEBUG: print("کلیک:", json.dumps(up, ensure_ascii=False)[:400])
            with LOCK:
                handle(up.get("update") or up)
                save()
        except Exception as e:
            print("خطا در webhook:", repr(e))
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"OK")
    def do_HEAD(self):
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass

def keepalive(url):
    while True:
        time.sleep(600)
        try: requests.get(url, timeout=20)
        except requests.RequestException: pass

def serve():
    port = os.getenv("PORT")
    if not port: return
    threading.Thread(target=HTTPServer(("0.0.0.0", int(port)), Ping).serve_forever, daemon=True).start()
    if os.getenv("RENDER_EXTERNAL_URL"):
        threading.Thread(target=keepalive, args=(os.environ["RENDER_EXTERNAL_URL"],), daemon=True).start()

def main():
    global BOT_ID
    if not TOKEN: raise SystemExit("متغیر RUBIKA_TOKEN تنظیم نشده است.")
    serve()
    signal.signal(signal.SIGTERM, lambda *a: (save(True), os._exit(0)))
    me = api("getMe")
    if me is None: raise SystemExit(f"توکن یا اتصال را بررسی کنید ({api.err}).")
    BOT_ID = (me.get("bot") or {}).get("bot_id", "")
    fresh, started = not db.get("offset"), time.time()
    url = os.getenv("RENDER_EXTERNAL_URL")
    if url:
        ok = api("updateBotEndpoints", url=url.rstrip("/") + HOOK, type="ReceiveInlineMessage")
        print("ثبت webhook دکمه‌ها:", "موفق" if ok is not None else "ناموفق " + api.err)
    print("ربات روشن شد." + (" (ذخیره دائمی: Gist)" if GH else " (بدون GITHUB_TOKEN؛ تنظیمات با ری‌استارت پاک می‌شود)"))
    while True:
        params = {"limit": 100}
        if db.get("offset"): params["offset_id"] = db["offset"]
        data = api("getUpdates", **params)
        if data is None:
            time.sleep(5)
            continue
        with LOCK:
            for up in data.get("updates", []):
                msg = up.get("new_message") or up.get("updated_message") or {}
                try: sent = int(msg.get("time") or started)
                except ValueError: sent = int(started)
                if fresh and sent < started - 60: continue
                if DEBUG: print("آپدیت:", json.dumps(up, ensure_ascii=False)[:400])
                try: handle(up)
                except Exception as e:
                    print("خطا در پردازش:", repr(e))
                    err_log("خطا", repr(e))
            try: tick()
            except Exception as e: print("خطا در زمان‌بندی:", repr(e))
            db["offset"] = data.get("next_offset_id") or db.get("offset")
            save()
        time.sleep(1)

if __name__ == "__main__":
    main()
