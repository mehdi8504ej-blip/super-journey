# -*- coding: utf-8 -*-
"""
main.py — رابط تلگرام بازی «امپراتوری سایه‌ها» (aiogram 3)
اجرا:  python main.py
متغیرها: BOT_TOKEN ، ADMIN_IDS (اختیاری، با کاما) ، DATABASE_PATH (اختیاری)
"""
import asyncio
import contextlib
import logging
import os
import time

from dotenv import load_dotenv

load_dotenv()  # قبل از هر چیز؛ مقدارها هم داخل توابع خوانده می‌شوند، نه هنگام ایمپورت

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import (BotCommand, CallbackQuery, ErrorEvent, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

from engine import (BUILDINGS, CLAN_MAX, ITEMS, MAX_BUILD, SCOUT_COST, STANCES, TACTICS, Database, Game,
                    GameError, fmt, fmt_dur)

log = logging.getLogger("shadow_empire")

HELP = """📖 راهنمای فرمانده

هدف: بالاتر از همه در رتبه‌بندی بایست. حریف‌هایت بازیکن‌های واقعی‌اند.

🏰 اقتصاد: ساختمان‌ها خودکار تولید می‌کنند (تا ۸ ساعت انبار می‌شود)؛ «برداشت» را بزن و ارتقا بده.
🪖 سرباز آموزش بده؛ ظرفیت را پادگان تعیین می‌کند.
⚔️ حمله: از بین چند حریف یکی را انتخاب کن، اگر خواستی جاسوس بفرست، بعد تاکتیک بزن.
   • هر تاکتیک یک آرایش دفاعی را می‌برد (+۲۵٪) و از یکی می‌بازد (−۲۰٪):
     یورش ← ضدحمله | دور زدن ← دیوار سپر | غارت سریع ← کمین
   • آرایش دفاعی خودت مخفی است؛ حدس بزن حریف چه چیزی انتخاب می‌کند.
🏦 گاوصندوق: بخشی از منابع (با ارتقای دیوار بیشتر می‌شود) از غارت امن است.
⚡ هر حمله یک انرژی می‌خواهد (۵ انرژی، هر ۲۰ دقیقه ۱ شارژ).
🔰 بازیکن جدید ۱۲ ساعت سپر دارد (حمله‌کردن سپرت را می‌شکند). قربانی غارت ۴۵ دقیقه سپر می‌گیرد.
🔁 اگر بهت حمله شد ۲۴ ساعت فرصت انتقام (+۱۰٪ قدرت) داری.
🏆 جام: برنده‌ی حمله جام می‌گیرد؛ مدافع موفق کمتر می‌گیرد، پس فقط نشستن و دفاع کردن برنده‌ات نمی‌کند.
🏰 قبیله: تا ۲۰ نفر؛ هم‌قبیله‌ها به هم حمله نمی‌کنند و برای رتبه قبیله‌ها رقابت می‌کنند.
📅 فصل هر شنبه (۰۰:۰۰ تهران) تمام می‌شود: ۱۰ نفر برتر (با حداقل ۵ حمله در هفته) و ۳ قبیله برتر الماس می‌گیرند و جام‌ها نصف می‌شوند.
🏪 بازار از سطح ۳: /sell iron|wood|food تعداد قیمت — /buy شماره [تعداد] — /cancel شماره
🎁 هر روز پاداش بگیر (به وقت تهران)؛ روز هفتم الماس دارد.

دستورها: /start /attack /collect /build /train /stance /revenge /market /clan /rank /daily /shop /quests /log"""

WELCOME = ("🌑 به «امپراتوری سایه‌ها» خوش آمدی، فرمانده!\n"
           "تو ۱۲ ساعت سپر مبتدی داری؛ از آن برای ساختن قلمرو و ارتش استفاده کن.\n"
           "ماموریت‌های شروع (دکمه 📌) را انجام بده تا هم جایزه بگیری هم بازی را یاد بگیری. راهنما: /help\n\n")


# ───────────────────────────── ابزارها ─────────────────────────────
def to_int(s):
    try:
        v = int(s)
    except (TypeError, ValueError):
        return None
    return v if abs(v) < 10**9 else None


def need_int(s, usage):
    v = to_int(s)
    if v is None:
        raise ValueError(usage)
    return v


def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row]
                                                 for row in rows])


HOME_ROW = [("🏠 منوی اصلی", "home")]


def main_menu():
    return kb([
        [("📦 برداشت تولید", "collect"), ("🏗 ساخت‌وساز", "build")],
        [("⚔️ حمله به بازیکنان", "atk"), ("🔁 انتقام", "rv")],
        [("🪖 آموزش سرباز", "train"), ("🛡 آرایش دفاعی", "stance")],
        [("🏰 قبیله", "cl"), ("🏪 بازار", "mk:all")],
        [("🏆 رتبه‌بندی", "rk"), ("📜 گزارش نبردها", "log")],
        [("🎁 پاداش روزانه", "dl"), ("💎 فروشگاه", "sh")],
        [("📌 ماموریت‌ها", "qs"), ("🎯 تمرین مبتدی", "pve")],
        [("🔄 بروزرسانی", "home"), ("📖 راهنما", "help")],
    ])


class Gate(BaseMiddleware):
    """فقط چت خصوصی؛ کاربر بن‌شده نادیده؛ محدودیت سرعت هر کاربر."""

    def __init__(self, game, interval=0.7):
        self.game, self.interval, self.last = game, interval, {}

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)
        msg = event if isinstance(event, Message) else getattr(event, "message", None)
        chat = getattr(msg, "chat", None)
        if chat is not None and chat.type != "private":
            if isinstance(event, Message) and (event.text or "").startswith("/"):
                with contextlib.suppress(Exception):
                    await event.answer("🎮 بازی فقط در چت خصوصی با ربات کار می‌کند.")
            return None
        if self.game.is_banned(user.id):
            if isinstance(event, CallbackQuery):
                with contextlib.suppress(Exception):
                    await event.answer("⛔ حساب شما مسدود است.", show_alert=True)
            return None
        now = time.monotonic()
        if now - self.last.get(user.id, 0) < self.interval:
            if isinstance(event, CallbackQuery):
                with contextlib.suppress(Exception):
                    await event.answer("⏳ کمی آرام‌تر!")
            return None
        self.last[user.id] = now
        if len(self.last) > 50000:
            self.last = {k: v for k, v in self.last.items() if now - v < 60}
        return await handler(event, data)


async def run_sync(fn, *args):
    return await asyncio.to_thread(fn, *args)  # دیتابیس همگام است؛ حلقه رویداد را بلاک نکند


async def safe_send(bot, uid, text, **kw):
    """ارسال پیام با رعایت محدودیت تلگرام (Retry-After) و بدون شکستن در برابر بلاک‌شدن."""
    for _ in range(3):
        try:
            await bot.send_message(uid, text, **kw)
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except (TelegramForbiddenError, TelegramBadRequest):
            return False
        except Exception as e:
            log.info("send to %s failed: %s", uid, e)
            return False
    return False


# ───────────────────────────── ساخت ربات ─────────────────────────────
def build_dispatcher(bot, game, admin_ids):
    dp = Dispatcher()
    dp.message.outer_middleware(Gate(game))
    dp.callback_query.outer_middleware(Gate(game))
    bg_tasks = set()
    alert = {"last": 0.0}

    async def notify(uid, text):
        await safe_send(bot, uid, text)

    async def send(event, text, markup):
        if isinstance(event, CallbackQuery):
            msg = event.message
            if isinstance(msg, Message):
                try:
                    await msg.edit_text(text, reply_markup=markup)
                    return
                except TelegramBadRequest as e:
                    if "not modified" in str(e):
                        return
                await msg.answer(text, reply_markup=markup)
            else:
                await bot.send_message(event.from_user.id, text, reply_markup=markup)
        else:
            await event.answer(text, reply_markup=markup)

    async def handle(event, producer, *args):
        user = event.from_user
        if user is None:
            return
        is_cb = isinstance(event, CallbackQuery)
        try:
            out = await producer(user.id, *args)
        except GameError as e:
            if is_cb:
                with contextlib.suppress(Exception):
                    await event.answer(str(e), show_alert=True)
            else:
                await event.answer(f"⚠️ {e}")
            return
        text, markup = out[0], out[1]
        await send(event, text, markup)
        if is_cb:
            with contextlib.suppress(Exception):
                await event.answer()
        for uid, note in (out[2] if len(out) > 2 else []):
            await notify(uid, note)

    def admin_only(uid):
        if uid not in admin_ids:
            raise GameError("⛔ فقط ادمین.")

    # ───── صفحه‌ها: هر کدام (متن، کیبورد[، اعلان‌ها]) برمی‌گرداند ─────
    async def p_home(uid):
        return await run_sync(game.profile_text, uid), main_menu()

    async def p_start(uid, name, username):
        created = await run_sync(game.register, uid, name, username)
        text = await run_sync(game.profile_text, uid)
        return (WELCOME if created else "") + text, main_menu()

    async def p_help(uid):
        return HELP, kb([HOME_ROW])

    async def p_quests(uid):
        return await run_sync(game.quests_text, uid), kb([HOME_ROW])

    async def p_collect(uid):
        r = await run_sync(game.collect, uid)
        return r.text, kb([[("🏗 ساخت‌وساز", "build")], HOME_ROW])

    async def p_build(uid, note=""):
        text = await run_sync(game.buildings_text, uid)
        p = await run_sync(game.player, uid)
        rows, row = [], []
        for key, (label, *_x) in BUILDINGS.items():
            lvl = p[f"{key}_lvl"]
            row.append((f"⬆️ {label} ({lvl}→{lvl + 1})" if lvl < MAX_BUILD else f"{label} ✔️ حداکثر", f"up:{key}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append(HOME_ROW)
        return (note + "\n\n" if note else "") + text, kb(rows)

    async def p_upgrade(uid, key):
        r = await run_sync(game.upgrade, uid, key)
        return await p_build(uid, r.text)

    async def p_train_menu(uid, note=""):
        text = await run_sync(game.train_text, uid)
        return (note + "\n\n" if note else "") + text, kb([
            [("🪖 ۵", "tr:5"), ("🪖 ۱۰", "tr:10"), ("🪖 ۲۵", "tr:25"), ("🪖 ۵۰", "tr:50")], HOME_ROW])

    async def p_train(uid, n):
        r = await run_sync(game.train, uid, n)
        return await p_train_menu(uid, r.text)

    async def p_stance_menu(uid, note=""):
        text = await run_sync(game.stance_text, uid)
        return (note + "\n\n" if note else "") + text, kb(
            [[(label, f"st:{k}")] for k, label in STANCES.items()] + [HOME_ROW])

    async def p_stance(uid, key):
        r = await run_sync(game.set_stance, uid, key)
        return await p_stance_menu(uid, r.text)

    async def p_attack_list(uid):
        targets = await run_sync(game.find_targets, uid)
        me = await run_sync(game.player, uid)
        head = (f"⚔️ حریف‌های هم‌رده — ارتش تو: {me['troops']} سرباز (حداقل ۵ برای حمله)\n"
                "(قدرت‌ها تقریبی‌اند؛ برای اطلاعات دقیق جاسوس بفرست. به حریف قوی‌تر حمله نکن!)\n")
        if not targets:
            return head + "\nفعلاً حریف مناسبی پیدا نشد (همه سپر دارند یا تازه به آن‌ها حمله کرده‌ای). کمی بعد دوباره بیا.", kb(
                [[("🔄 جستجوی دوباره", "atk")], HOME_ROW])
        lines, rows = [], []
        for t in targets:
            lines.append(f"🎯 {t['name']} — سطح {t['level']} | {fmt(t['trophies'])}🏆 | قدرت ≈ {t['power_lo']}–{t['power_hi']} | "
                         f"غنیمت تا {fmt(t['loot_gold'])}🪙")
            rows.append([(f"🎯 {t['name']}", f"tg:{t['id']}:n")])
        rows.append([("🔄 حریف‌های دیگر", "atk")])
        rows.append(HOME_ROW)
        return head + "\n" + "\n".join(lines), kb(rows)

    async def p_target(uid, tid, flag, note=""):
        rv = flag == "r"
        t = await run_sync(game.describe_target, uid, tid, rv)
        sc = t["scout"]
        info = (f"🛡 آرایش حریف: {STANCES[sc['stance']]}\n🪖 سرباز حریف: {sc['troops']} (جاسوسی؛ {fmt_dur(sc['left'])} معتبر)"
                if sc else "🛡 آرایش حریف: ؟ (جاسوس بفرست)")
        text = (f"{note}{'🔁 انتقام از' if rv else '🎯'} {t['name']} — سطح {t['level']} | {fmt(t['trophies'])}🏆\n"
                f"⚔️ قدرت دفاعی ≈ {t['power_lo']}–{t['power_hi']} | سرباز تو: {t['my_troops']}\n"
                f"🎁 غنیمت احتمالی: تا {fmt(t['loot_gold'])}🪙\n{info}\n\nتاکتیکت را انتخاب کن:")
        rows = [[(label, f"go:{tid}:{k}:{flag}")] for k, label in TACTICS.items()]
        if not sc:
            rows.append([(f"🔍 جاسوسی ({SCOUT_COST}🪙)", f"sc:{tid}:{flag}")])
        rows.append([("⬅️ حریف‌ها", "rv" if rv else "atk")])
        return text, kb(rows)

    async def p_scout(uid, tid, flag):
        r = await run_sync(game.scout, uid, tid)
        return await p_target(uid, tid, flag, note=r.text + "\n\n")

    async def p_go(uid, tid, tactic, flag):
        r = await run_sync(game.attack, uid, tid, tactic, flag == "r")
        return r.text, kb([[("⚔️ حمله بعدی", "atk"), ("🔁 انتقام", "rv")], HOME_ROW]), r.notify

    async def p_revenge(uid):
        rows_db = await run_sync(game.revenge_list, uid)
        if not rows_db:
            return "🔁 کسی در ۲۴ ساعت گذشته بهت حمله نکرده (یا قبلاً انتقام گرفته‌ای).", kb([HOME_ROW])
        lines = [f"{'🚨' if r['won'] else '🛡'} {r['name']} — {fmt_dur(r['ago'])} پیش"
                 f"{' | غارت ' + fmt(r['loot']) + '🪙' if r['won'] and r['loot'] else ''}" for r in rows_db]
        rows = [[(f"🔁 انتقام از {r['name']}", f"tg:{r['id']}:r")] for r in rows_db]
        return "🔁 فرصت‌های انتقام (+۱۰٪ قدرت، بدون سپر و کولداون)\n\n" + "\n".join(lines), kb(rows + [HOME_ROW])

    async def p_market(uid, item="all"):
        text, rows_db = await run_sync(game.market, None if item == "all" else item)
        rows = [[(f"🛒 #{r['id']} {ITEMS[r['item']][0]}×{r['quantity']} — خرید همه", f"by:{r['id']}")]
                for r in rows_db[:6]]
        rows.append([("همه", "mk:all")] + [(ITEMS[k][0], f"mk:{k}") for k in ITEMS])
        rows.append([("📋 آگهی‌های من", "my")])
        rows.append(HOME_ROW)
        return text, kb(rows)

    async def p_buy(uid, lid, qty=None):
        r = await run_sync(game.buy_listing, uid, lid, qty)
        return r.text, kb([[("🏪 بازار", "mk:all")], HOME_ROW]), r.notify

    async def p_my(uid, note=""):
        text, rows_db = await run_sync(game.my_listings, uid)
        rows = [[(f"❌ لغو #{r['id']}", f"cn:{r['id']}")] for r in rows_db]
        return (note + "\n\n" if note else "") + text, kb(rows + [[("🏪 بازار", "mk:all")], HOME_ROW])

    async def p_cancel(uid, lid):
        r = await run_sync(game.cancel_listing, uid, lid)
        return await p_my(uid, r.text)

    async def p_sell(uid, item, qty, price):
        r = await run_sync(game.create_listing, uid, item, qty, price)
        return r.text, kb([[("📋 آگهی‌های من", "my")], HOME_ROW])

    async def p_clan(uid, note="", notes=None):
        text, top = await run_sync(game.clan_text, uid)
        me = await run_sync(game.player, uid)
        rows = [[("🚪 ترک قبیله", "cx")]] if me["clan_id"] else [
            [(f"➕ پیوستن: {c['name']} ({c['n']}/{CLAN_MAX})", f"cj:{c['id']}")] for c in top[:3] if c["n"] < CLAN_MAX]
        return (note + "\n\n" if note else "") + text, kb(rows + [HOME_ROW]), notes or []

    async def p_clan_join(uid, cid):
        r = await run_sync(game.join_clan, uid, cid)
        return await p_clan(uid, r.text, r.notify)

    async def p_clan_leave(uid):
        r = await run_sync(game.leave_clan, uid)
        return await p_clan(uid, r.text, r.notify)

    async def p_clan_cmd(uid, action, arg):
        if action == "create":
            r = await run_sync(game.create_clan, uid, arg)
            return await p_clan(uid, r.text, r.notify)
        if action == "join":
            return await p_clan_join(uid, arg)
        if action == "leave":
            return await p_clan_leave(uid)
        return await p_clan(uid)

    async def p_daily(uid):
        r = await run_sync(game.daily, uid)
        return r.text, kb([HOME_ROW])

    async def p_rank(uid):
        return await run_sync(game.leaderboard, uid), kb([[("🏰 رتبه قبیله‌ها", "cl")], HOME_ROW])

    async def p_shop(uid):
        text = await run_sync(game.shop_text, uid)
        return text, kb([[("🔰 سپر ۸ ساعته", "bs:8"), ("🔰 سپر ۲۴ ساعته", "bs:24")], HOME_ROW])

    async def p_shield(uid, key):
        r = await run_sync(game.buy_shield, uid, key)
        return r.text, kb([[("💎 فروشگاه", "sh")], HOME_ROW])

    async def p_log(uid):
        return await run_sync(game.attack_log, uid), kb([HOME_ROW])

    async def p_pve(uid):
        r = await run_sync(game.pve, uid)
        return r.text, kb([[("🎯 دوباره", "pve")], HOME_ROW])

    # ───── ادمین ─────
    async def p_give(uid, target, cur, amount):
        admin_only(uid)
        r = await run_sync(game.admin_give, uid, target, cur, amount)
        return r.text, kb([HOME_ROW]), r.notify

    async def p_stats(uid):
        admin_only(uid)
        return await run_sync(game.stats), kb([HOME_ROW])

    async def p_ban(uid, target, flag):
        admin_only(uid)
        r = await run_sync(game.set_ban, uid, target, flag)
        return r.text, kb([HOME_ROW])

    async def p_user(uid, target):
        admin_only(uid)
        return await run_sync(game.user_info, target), kb([HOME_ROW])

    # ───── دستورها ─────
    def command(name, producer, parse=None):
        @dp.message(Command(name))
        async def _h(message: Message):
            args = (message.text or "").split()[1:]
            try:
                params = parse(args) if parse else ()
            except ValueError as e:
                await message.answer(str(e))
                return
            await handle(message, producer, *params)

    def parse_train(a):
        return (need_int(a[0], "مثال: /train 10") if a else 10,)

    def parse_sell(a):
        usage = "مثال: /sell iron 20 12  (کالا: iron / wood / food، تعداد، قیمت هر واحد)"
        if len(a) != 3:
            raise ValueError(usage)
        return a[0].lower(), need_int(a[1], usage), need_int(a[2], usage)

    def parse_buy(a):
        usage = "مثال: /buy 12  یا  /buy 12 5"
        if not a:
            raise ValueError(usage)
        return need_int(a[0], usage), (need_int(a[1], usage) if len(a) > 1 else None)

    def parse_cancel(a):
        if not a:
            raise ValueError("مثال: /cancel 12")
        return (need_int(a[0], "مثال: /cancel 12"),)

    def parse_clan(a):
        usage = "مثال: /clan  |  /clan create نام  |  /clan join 3  |  /clan leave"
        if not a:
            return "view", None
        act = a[0].lower()
        if act == "create" and len(a) > 1:
            return "create", " ".join(a[1:])
        if act == "join" and len(a) > 1:
            return "join", need_int(a[1], usage)
        if act == "leave":
            return "leave", None
        raise ValueError(usage)

    def parse_give(a):
        usage = "مثال: /give 123456 gold 500"
        if len(a) != 3:
            raise ValueError(usage)
        return need_int(a[0], usage), a[1].lower(), need_int(a[2], usage)

    def parse_target(flag):
        def _p(a):
            usage = "مثال: /ban 123456" if flag is not None else "مثال: /user 123456"
            if not a:
                raise ValueError(usage)
            return (need_int(a[0], usage),) + ((flag,) if flag is not None else ())
        return _p

    @dp.message(Command("start"))
    async def on_start(message: Message):
        u = message.from_user
        if u is None:
            return
        await handle(message, p_start, u.full_name, u.username)

    @dp.message(Command("broadcast"))
    async def on_broadcast(message: Message):
        u = message.from_user
        if u is None or u.id not in admin_ids:
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("مثال: /broadcast متن پیام")
            return
        ids = await run_sync(game.user_ids)
        await message.answer(f"📣 ارسال برای {len(ids)} بازیکن شروع شد.")

        async def job():
            ok = 0
            for i in ids:
                ok += await safe_send(bot, i, parts[1])
                await asyncio.sleep(0.05)  # زیر سقف ۳۰ پیام در ثانیه
            await safe_send(bot, u.id, f"📣 ارسال تمام شد: {ok}/{len(ids)}")

        t = asyncio.create_task(job())
        bg_tasks.add(t)
        t.add_done_callback(bg_tasks.discard)

    command("help", p_help)
    command("profile", p_home)
    command("menu", p_home)
    command("quests", p_quests)
    command("collect", p_collect)
    command("build", p_build)
    command("train", p_train, parse_train)
    command("stance", p_stance_menu)
    command("attack", p_attack_list)
    command("revenge", p_revenge)
    command("market", p_market)
    command("sell", p_sell, parse_sell)
    command("buy", p_buy, parse_buy)
    command("cancel", p_cancel, parse_cancel)
    command("clan", p_clan_cmd, parse_clan)
    command("rank", p_rank)
    command("daily", p_daily)
    command("shop", p_shop)
    command("log", p_log)
    command("pve", p_pve)
    command("stats", p_stats)
    command("give", p_give, parse_give)
    command("ban", p_ban, parse_target(True))
    command("unban", p_ban, parse_target(False))
    command("user", p_user, parse_target(None))

    # ───── دکمه‌ها ─────
    @dp.callback_query()
    async def on_callback(call: CallbackQuery):
        parts = (call.data or "").split(":")
        c = parts[0]

        def arg(i, d=None):
            return parts[i] if len(parts) > i else d

        def num(i):
            return need_int(arg(i), "bad")

        routes = {
            "home": p_home, "help": p_help, "collect": p_collect, "build": p_build, "train": p_train_menu,
            "stance": p_stance_menu, "atk": p_attack_list, "rv": p_revenge, "my": p_my, "dl": p_daily,
            "rk": p_rank, "sh": p_shop, "log": p_log, "pve": p_pve, "qs": p_quests, "cl": p_clan,
            "cx": p_clan_leave,
        }
        try:
            if c in routes:
                await handle(call, routes[c])
            elif c == "up" and arg(1) in BUILDINGS:
                await handle(call, p_upgrade, arg(1))
            elif c == "tr":
                await handle(call, p_train, num(1))
            elif c == "st" and arg(1) in STANCES:
                await handle(call, p_stance, arg(1))
            elif c == "tg":
                await handle(call, p_target, num(1), arg(2, "n"))
            elif c == "sc":
                await handle(call, p_scout, num(1), arg(2, "n"))
            elif c == "go" and arg(2) in TACTICS:
                await handle(call, p_go, num(1), arg(2), arg(3, "n"))
            elif c == "mk":
                await handle(call, p_market, arg(1, "all"))
            elif c == "by":
                await handle(call, p_buy, num(1))
            elif c == "cn":
                await handle(call, p_cancel, num(1))
            elif c == "cj":
                await handle(call, p_clan_join, num(1))
            elif c == "bs":
                await handle(call, p_shield, arg(1))
            else:
                with contextlib.suppress(Exception):
                    await call.answer()
        except ValueError:
            with contextlib.suppress(Exception):
                await call.answer()

    @dp.errors()
    async def on_error(event: ErrorEvent):
        log.exception("Unhandled error: %s", event.exception)
        with contextlib.suppress(Exception):
            upd = event.update
            if upd.callback_query:
                await upd.callback_query.answer("⚠️ خطای موقتی؛ دوباره امتحان کن.", show_alert=True)
            elif upd.message:
                await upd.message.answer("⚠️ خطای موقتی؛ دوباره امتحان کن.")
        # هشدار به ادمین‌ها (حداکثر هر ۱۰ دقیقه یک‌بار)
        if admin_ids and time.time() - alert["last"] > 600:
            alert["last"] = time.time()
            for a in admin_ids:
                await safe_send(bot, a, f"🚨 خطای ربات: {type(event.exception).__name__}: {str(event.exception)[:200]}")
        return True

    return dp


async def housekeeping(bot, game, admin_ids):
    """انقضای آگهی‌ها، پایان فصل، پاک‌سازی، پشتیبان‌گیری و ارسال پشتیبان روزانه برای ادمین."""
    last_local, last_remote = 0.0, 0.0
    while True:
        try:
            notes = await run_sync(game.expire_listings)
            notes += await run_sync(game.season_rollover)
            for uid, text in notes:
                await safe_send(bot, uid, text)
                await asyncio.sleep(0.05)
            await run_sync(game.cleanup)
            if time.time() - last_local > 6 * 3600:
                await run_sync(game.db.backup)
                last_local = time.time()
            if admin_ids and time.time() - last_remote > 24 * 3600 and os.path.exists(game.db.path + ".bak"):
                path = game.db.path + ".bak"
                size = os.path.getsize(path)
                for a in admin_ids:
                    if size < 45 * 1024 * 1024:
                        with contextlib.suppress(Exception):
                            await bot.send_document(a, FSInputFile(path, filename="shadow_empire_backup.db"),
                                                    caption="💾 پشتیبان روزانه دیتابیس")
                    else:
                        await safe_send(bot, a, f"⚠️ دیتابیس {size // 1024 // 1024}MB است و برای ارسال تلگرامی بزرگ؛ "
                                                "پشتیبان را از دیسک سرور بردار.")
                last_remote = time.time()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("housekeeping failed")
        await asyncio.sleep(600)


def load_config():
    token = os.getenv("BOT_TOKEN", "").strip()
    admins = set()
    for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(","):
        if x.lstrip("-").isdigit():
            admins.add(int(x))
    return token, admins, os.getenv("DATABASE_PATH", "shadow_empire.db")


async def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    token, admins, db_path = load_config()
    if not token:
        raise SystemExit("BOT_TOKEN تنظیم نشده است.")
    game = Game(Database(db_path))
    bot = Bot(token)
    dp = build_dispatcher(bot, game, admins)
    await bot.set_my_commands([
        BotCommand(command="start", description="شروع / منوی اصلی"),
        BotCommand(command="attack", description="حمله به بازیکنان"),
        BotCommand(command="collect", description="برداشت تولید"),
        BotCommand(command="build", description="ساخت‌وساز"),
        BotCommand(command="train", description="آموزش سرباز"),
        BotCommand(command="stance", description="آرایش دفاعی"),
        BotCommand(command="revenge", description="انتقام"),
        BotCommand(command="clan", description="قبیله"),
        BotCommand(command="market", description="بازار"),
        BotCommand(command="rank", description="رتبه‌بندی"),
        BotCommand(command="daily", description="پاداش روزانه"),
        BotCommand(command="quests", description="ماموریت‌های شروع"),
        BotCommand(command="help", description="راهنما"),
    ])
    task = asyncio.create_task(housekeeping(bot, game, admins))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=True)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(run())
