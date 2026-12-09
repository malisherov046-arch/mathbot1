import asyncio, base64, json, logging, os, random
from io import BytesIO
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

logging.basicConfig(level=logging.INFO)
BASE = Path(__file__).parent
TOKEN = os.environ["BOT_TOKEN"]
AI_KEY = os.getenv("ANTHROPIC_API_KEY")
MODEL = os.getenv("AI_MODEL", "claude-sonnet-4-6")
MOCK_SIZE = int(os.getenv("MOCK_SIZE", "35"))
PAGE = 20

BOOKS = json.loads((BASE / "books.json").read_text(encoding="utf-8"))["books"]
BANK = json.loads((BASE / "mock_bank.json").read_text(encoding="utf-8"))

ai = None
if AI_KEY:
    from anthropic import AsyncAnthropic
    ai = AsyncAnthropic(api_key=AI_KEY)

SYSTEM = ("Sen matematika o'qituvchisan. O'zbek tilida, milliy sertifikat darajasida, "
          "masalani bosqichma-bosqich, oddiy tilda tushuntir. Formulani aytib, "
          "oxirida javobni yoz. Qisqa va aniq bo'l.")

dp = Dispatcher()
sessions: dict[int, dict] = {}  # user_id -> mock session


async def show(c: CallbackQuery, text: str, kb=None):
    try:
        await c.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        await c.message.answer(text, reply_markup=kb)


def find_image(bk, t, k):
    name = f"{bk['id']}_{t['id']}_{k}"
    for ext in ("jpg", "jpeg", "png"):
        for d in (BASE / "images", BASE):
            p = d / f"{name}.{ext}"
            if p.exists():
                return p
    return None


def main_menu():
    b = InlineKeyboardBuilder()
    for i, bk in enumerate(BOOKS):
        b.button(text=f"📘 {bk['title']}", callback_data=f"b:{i}")
    b.button(text="📝 Mock test", callback_data="mock")
    b.button(text="🤖 Misol yuborish (matn/rasm)", callback_data="ask")
    b.adjust(1)
    return b.as_markup()


async def ask_ai(prompt: str, image: bytes | None = None) -> str:
    if not ai:
        return "AI ulanmagan (ANTHROPIC_API_KEY yo'q)."
    content = []
    if image:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                        "data": base64.b64encode(image).decode()}})
    content.append({"type": "text", "text": prompt})
    r = await ai.messages.create(model=MODEL, max_tokens=1500, system=SYSTEM,
                                 messages=[{"role": "user", "content": content}])
    return "".join(x.text for x in r.content if x.type == "text")


@dp.message(CommandStart())
async def start(m: Message):
    await m.answer("Salom! Matematika tayyorgarlik botiga xush kelibsiz 👋\nBo'limni tanlang:", reply_markup=main_menu())


@dp.callback_query(F.data == "menu")
async def menu(c: CallbackQuery):
    await show(c, "Bo'limni tanlang:", reply_markup=main_menu())


@dp.callback_query(F.data.startswith("b:"))
async def book(c: CallbackQuery):
    bi = int(c.data.split(":")[1])
    b = InlineKeyboardBuilder()
    for ti, t in enumerate(BOOKS[bi]["topics"]):
        b.button(text=t["title"], callback_data=f"t:{bi}:{ti}:0")
    b.button(text="⬅️ Orqaga", callback_data="menu")
    b.adjust(1)
    await show(c, f"📘 {BOOKS[bi]['title']}\nMavzuni tanlang:", reply_markup=b.as_markup())


@dp.callback_query(F.data.startswith("t:"))
async def topic(c: CallbackQuery):
    _, bi, ti, pg = c.data.split(":")
    bi, ti, pg = int(bi), int(ti), int(pg)
    t = BOOKS[bi]["topics"][ti]
    n = t.get("count", 30)
    b = InlineKeyboardBuilder()
    for k in range(pg * PAGE + 1, min(n, (pg + 1) * PAGE) + 1):
        b.button(text=str(k), callback_data=f"p:{bi}:{ti}:{k}")
    b.adjust(5)
    nav = []
    if pg > 0:
        nav.append(Btn(text="◀️", callback_data=f"t:{bi}:{ti}:{pg-1}"))
    nav.append(Btn(text="⬅️ Orqaga", callback_data=f"b:{bi}"))
    if (pg + 1) * PAGE < n:
        nav.append(Btn(text="▶️", callback_data=f"t:{bi}:{ti}:{pg+1}"))
    b.row(*nav)
    await show(c, f"{t['title']}\nMisol raqamini tanlang:", reply_markup=b.as_markup())


def get_problem(bi, ti, k):
    return BOOKS[bi]["topics"][ti].get("problems", {}).get(str(k))


@dp.callback_query(F.data.startswith("p:"))
async def problem(c: CallbackQuery):
    _, bi, ti, k = c.data.split(":")
    bi, ti = int(bi), int(ti)
    bk, t = BOOKS[bi], BOOKS[bi]["topics"][ti]
    img = find_image(bk, t, k)
    if img:
        kb = Kb(inline_keyboard=[[Btn(text="✅ Ha, shu misol", callback_data=f"y:{bi}:{ti}:{k}"),
                                  Btn(text="❌ Yo'q", callback_data=f"t:{bi}:{ti}:0")]])
        await c.message.answer_photo(FSInputFile(img), caption=f"{bk['title']} — {t['title']}\n{k}-misol. Shu misolmi?",
                                     reply_markup=kb)
        return await c.answer()
    p = get_problem(bi, ti, k)
    text = f"{t['title']} — {k}-misol\n\n" + (p["q"] if p else
            "Bu misolning rasmi hali yuklanmagan. Misolni rasmga olib shu chatga yuboring, men yechib beraman.")
    kb = Kb(inline_keyboard=[
        [Btn(text="🤔 Tushunmadim", callback_data=f"y:{bi}:{ti}:{k}")],
        [Btn(text="⬅️ Orqaga", callback_data=f"t:{bi}:{ti}:0")]])
    await show(c, text, kb)


@dp.callback_query(F.data.regexp(r"^[yh]:"))
async def explain(c: CallbackQuery):
    _, bi, ti, k = c.data.split(":")
    bi, ti = int(bi), int(ti)
    bk, t = BOOKS[bi], BOOKS[bi]["topics"][ti]
    await c.answer()
    vids = t.get("videos", {})
    link = vids.get(k) or vids.get("default")
    if link:
        await c.message.answer(f"🎬 Video dars ({t['title']}, {k}-misol):\n{link}")
    img = find_image(bk, t, k)
    p = get_problem(bi, ti, k)
    if ai and (img or p):
        await c.message.answer("Tushuntirilyapti... ⏳")
        prompt = f"Kitob: {bk['title']}. Mavzu: {t['title']}. {k}-misol."
        if p:
            prompt += f"\nMisol: {p['q']}"
        prompt += "\nShu misolni bosqichma-bosqich tushuntir."
        await c.message.answer(await ask_ai(prompt, img.read_bytes() if img else None))
    elif not link:
        await c.message.answer("Hozircha video ham, AI ham ulanmagan. Keyinroq qo'shiladi.")


@dp.callback_query(F.data == "ask")
async def ask(c: CallbackQuery):
    await c.message.answer("Misolni matn yoki rasm ko'rinishida yuboring 📷")
    await c.answer()


# ---------- MOCK TEST ----------
async def build_mock() -> list[dict]:
    qs = random.sample(BANK, min(MOCK_SIZE, len(BANK)))
    need = MOCK_SIZE - len(qs)
    if need > 0 and ai:
        try:
            raw = await ask_ai(
                f"Milliy sertifikat matematika uslubida {need} ta ORIGINAL test savoli tuz (algebra, geometriya, "
                "mantiq aralash). FAQAT JSON qaytar: [{\"q\":..., \"options\":[4 ta], \"answer\":to'g'ri indeks 0-3}]")
            raw = raw.strip().removeprefix("```json").removesuffix("```").strip()
            qs += json.loads(raw)
        except Exception:
            logging.exception("AI mock generation failed")
    random.shuffle(qs)
    return qs


async def send_q(m: Message, uid: int):
    s = sessions[uid]
    i = s["i"]
    q = s["qs"][i]
    b = InlineKeyboardBuilder()
    for j, o in enumerate(q["options"]):
        b.button(text=f"{'ABCD'[j]}) {o}", callback_data=f"a:{j}")
    b.adjust(1)
    await m.answer(f"Savol {i+1}/{len(s['qs'])}\n\n{q['q']}", reply_markup=b.as_markup())


@dp.callback_query(F.data == "mock")
async def mock(c: CallbackQuery):
    await c.answer("Yangi mock tuzilyapti...")
    qs = await build_mock()
    sessions[c.from_user.id] = {"qs": qs, "i": 0, "score": 0}
    await send_q(c.message, c.from_user.id)


@dp.callback_query(F.data.startswith("a:"))
async def answer(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    if not s:
        return await c.answer("Test tugagan. Yangisini boshlang.")
    j = int(c.data.split(":")[1])
    q = s["qs"][s["i"]]
    ok = j == q["answer"]
    s["score"] += ok
    mark = "✅ To'g'ri" if ok else f"❌ Noto'g'ri. To'g'ri javob: {'ABCD'[q['answer']]}) {q['options'][q['answer']]}"
    await show(c, f"{c.message.text}\n\n{mark}")
    s["i"] += 1
    if s["i"] >= len(s["qs"]):
        await c.message.answer(f"🏁 Natija: {s['score']}/{len(s['qs'])}",
                               reply_markup=Kb(inline_keyboard=[[Btn(text="🔁 Yangi mock", callback_data="mock")],
                                                                [Btn(text="🏠 Menyu", callback_data="menu")]]))
        sessions.pop(c.from_user.id, None)
    else:
        await send_q(c.message, c.from_user.id)
    await c.answer()


# ---------- Erkin savol: matn / rasm ----------
@dp.message(F.photo)
async def photo(m: Message, bot: Bot):
    buf = BytesIO()
    await bot.download(m.photo[-1], destination=buf)
    await m.answer("Yechilyapti... ⏳")
    await m.answer(await ask_ai(m.caption or "Rasmdagi misolni tushuntir.", buf.getvalue()))


@dp.message(F.text & ~F.text.startswith("/"))
async def text(m: Message):
    await m.answer("Yechilyapti... ⏳")
    await m.answer(await ask_ai(m.text))


async def health(request):
    from aiohttp import web
    return web.Response(text="ok")


async def main():
    bot = Bot(TOKEN)
    base_url = os.getenv("RENDER_EXTERNAL_URL")  # Render web service buni o'zi beradi
    if not base_url:
        # Kompyuterda sinash: polling
        await dp.start_polling(bot)
        return
    # Render (bepul Web Service): webhook + /health
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
    path = "/webhook"
    await bot.set_webhook(base_url + path, drop_pending_updates=True)
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path=path)
    setup_application(app, dp, bot=bot)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000"))).start()
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
