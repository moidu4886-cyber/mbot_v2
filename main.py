import asyncio
import os
from pyrogram import Client, filters, idle
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message
from pyrogram.errors import UserNotParticipant, FloodWait
from aiohttp import web

# --- CONFIG ---
API_ID    = int(os.environ.get("API_ID", "18063763"))
API_HASH  = os.environ.get("API_HASH", "f8bbe42c559b4c7dbddda61b7f0481bb")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_ID  = 7207674086

from database import users, files, plans

app = Client("bot", bot_token=BOT_TOKEN, api_id=API_ID, api_hash=API_HASH)

# In-memory state dicts
user_wait  = {}  # user_id -> plan_id  (waiting for unlock code)
edit_state = {}  # user_id -> state string (admin waiting for input)


# ─────────────────────────────────────────────────────────────
# WEB SERVER  (keeps bot alive on Koyeb / Railway)
# ─────────────────────────────────────────────────────────────
async def handle_web(request):
    return web.Response(text="Bot Status: Online")

async def web_server():
    server = web.Application()
    server.add_routes([web.get("/", handle_web)])
    runner = web.AppRunner(server)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8000).start()


# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────
async def is_subscribed(user_id: int) -> bool:
    if user_id == ADMIN_ID:
        return True
    settings = await plans.find_one({"plan_id": "settings"})
    channel  = settings.get("channel_id") if settings else None
    if not channel:
        return True
    try:
        member = await app.get_chat_member(channel, user_id)
        return member.status.name not in ("LEFT", "BANNED", "KICKED")
    except UserNotParticipant:
        return False
    except Exception:
        return True


def admin_panel_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚙️ Manage Plans",          callback_data="manage_plans")],
        [InlineKeyboardButton("📊 Stats & Contents",       callback_data="full_stats")],
        [InlineKeyboardButton("📢 Broadcast",              callback_data="broadcast_msg")],
        [InlineKeyboardButton("🛠 Settings (QR / Channel)", callback_data="bot_settings")],
    ])


# ─────────────────────────────────────────────────────────────
# 1. ADMIN COMMANDS  (locked to ADMIN_ID)
# ─────────────────────────────────────────────────────────────
@app.on_message(filters.command("admin") & filters.user(ADMIN_ID) & filters.private)
async def admin_panel(client, message: Message):
    await message.reply("👑 **Admin Control Panel**", reply_markup=admin_panel_markup())


@app.on_message(filters.command("init") & filters.user(ADMIN_ID) & filters.private)
async def init_db(client, message: Message):
    for i in range(1, 5):
        await plans.update_one(
            {"plan_id": i},
            {"$setOnInsert": {"plan_id": i, "text": f"Plan {i}", "price": "0", "codes": []}},
            upsert=True,
        )
    await plans.update_one(
        {"plan_id": "settings"},
        {"$setOnInsert": {"support_id": "@Admin", "channel_id": "", "qr_file_id": ""}},
        upsert=True,
    )
    await message.reply("✅ Database initialised successfully!")


@app.on_message(filters.command("index") & filters.user(ADMIN_ID) & filters.private)
async def index_file(client, message: Message):
    if not message.reply_to_message or len(message.command) < 2:
        return await message.reply("❗ Reply to a file and specify plan number:\n`/index 1`")
    try:
        pid = int(message.command[1])
        if pid not in range(1, 5):
            raise ValueError
    except ValueError:
        return await message.reply("❗ Plan number must be between 1 and 4.")
    await files.insert_one({
        "plan":       pid,
        "chat_id":    message.reply_to_message.chat.id,
        "message_id": message.reply_to_message.id,
    })
    await message.reply(f"✅ File saved to Plan {pid}.")


@app.on_message(filters.command("stats") & filters.user(ADMIN_ID) & filters.private)
async def stats_cmd(client, message: Message):
    total_u = await users.count_documents({})
    text = f"📊 **Bot Statistics**\n\n👥 Total Users: `{total_u}`\n\n**Content per Plan:**\n"
    for i in range(1, 5):
        count = await files.count_documents({"plan": i})
        text += f"▪️ Plan {i}: `{count}` items\n"
    await message.reply(text)


# ─────────────────────────────────────────────────────────────
# 2. USER /start  (with Force Subscribe check)
# ─────────────────────────────────────────────────────────────
@app.on_message(filters.command("start") & filters.private)
async def start(client, message: Message):
    user_id = message.from_user.id
    await users.update_one({"user_id": user_id}, {"$set": {"active": True}}, upsert=True)

    if not await is_subscribed(user_id):
        settings = await plans.find_one({"plan_id": "settings"})
        channel  = (settings or {}).get("channel_id", "")
        channel_link = f"https://t.me/{channel.lstrip('@')}" if channel else "https://t.me"
        btn = [
            [InlineKeyboardButton("📢 Join Channel",              url=channel_link)],
            [InlineKeyboardButton("🔄 I've Joined — Check Again", callback_data="back_home")],
        ]
        return await message.reply(
            "⚠️ Please join our channel first to use this bot!",
            reply_markup=InlineKeyboardMarkup(btn),
        )
    # send sticker first    
    await message.reply_sticker("AAMCAgADGQEAAUhCIWnwR7T1lF26EurQXbzq9byMgkPnAAIQOwACBe5ZSktdKTAP-MLhAQAHbQADOwQ")
    await message.reply(
        f"""👋 Welcome {message.from_user.mention}!\n✨ This is an Adults Only Video Bot.
🎬 Premium contents & exclusive access  
👉 Click Watch Now to view available plans
━━━━━━━━━━━━━━
⚠️ Disclaimer  
🔞 ഈ ബോട്ട് 18 വയസിന് മുകളിലുള്ളവർക്ക് മാത്രം  
🚫 Under 18 – Do not use
━━━━━━━━━━━━━━
Choose an option below:""",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🎬 Open Videos", callback_data="watch")],
            [InlineKeyboardButton("🆘 Support",   callback_data="support_info")],
        ]),
    )


# ─────────────────────────────────────────────────────────────
# 3. CALLBACK HANDLER
# ─────────────────────────────────────────────────────────────
@app.on_callback_query()
async def cb_handler(client, query):
    data    = query.data
    user_id = query.from_user.id

    # ── Admin-only callbacks ──────────────────────────────────
    if user_id == ADMIN_ID:

        if data == "manage_plans":
            btns = [[InlineKeyboardButton(f"📁 Plan {i}", callback_data=f"setup_p_{i}")] for i in range(1, 5)]
            btns.append([InlineKeyboardButton("🔙 Back", callback_data="admin_back")])
            return await query.message.edit_text(
                "Select a plan to manage:",
                reply_markup=InlineKeyboardMarkup(btns),
            )

        if data == "full_stats":
            total_u = await users.count_documents({})
            text = f"📊 **Bot Statistics**\n\n👥 Total Users: `{total_u}`\n\n**Content per Plan:**\n"
            for i in range(1, 5):
                count = await files.count_documents({"plan": i})
                text += f"▪️ Plan {i}: `{count}` items\n"
            return await query.message.edit_text(
                text,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_back")]]),
            )

        if data.startswith("setup_p_"):
            pid           = int(data.split("_")[2])
            p             = await plans.find_one({"plan_id": pid})
            cnt           = await files.count_documents({"plan": pid})
            codes_preview = ", ".join(p.get("codes", [])[:5]) or "None"
            text = (
                f"⚙️ **Plan {pid}**\n\n"
                f"📄 Items: `{cnt}`\n"
                f"💰 Price: ₹`{p['price']}`\n"
                f"📝 Description: {p['text']}\n"
                f"🔑 Codes: {codes_preview}"
            )
            btns = [
                [
                    InlineKeyboardButton("✏️ Edit Text",       callback_data=f"edit_txt_{pid}"),
                    InlineKeyboardButton("💰 Edit Price",      callback_data=f"edit_prc_{pid}"),
                ],
                [
                    InlineKeyboardButton("➕ Add Code",        callback_data=f"add_cd_{pid}"),
                    InlineKeyboardButton("🗑 Clear All Codes", callback_data=f"clr_cd_{pid}"),
                ],
                [InlineKeyboardButton("🔙 Back", callback_data="manage_plans")],
            ]
            return await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(btns))

        if data == "bot_settings":
            btns = [
                [
                    InlineKeyboardButton("📸 Update QR Code", callback_data="set_qr"),
                    InlineKeyboardButton("📢 Set Channel",    callback_data="set_ch"),
                ],
                [InlineKeyboardButton("🔙 Back", callback_data="admin_back")],
            ]
            return await query.message.edit_text("🛠 **Bot Settings:**", reply_markup=InlineKeyboardMarkup(btns))

        if data == "broadcast_msg":
            edit_state[user_id] = "broadcast"
            await query.answer()
            return await query.message.reply(
                "📢 Send the message (text or photo) to broadcast to all users:"
            )

        if data == "set_qr":
            edit_state[user_id] = "set_qr"
            await query.answer()
            return await query.message.reply("📸 Send the new QR Code image:")

        if data == "set_ch":
            edit_state[user_id] = "set_ch"
            await query.answer()
            return await query.message.reply("📢 Send the channel username (e.g. @mychannel):")

        if data.startswith("edit_txt_"):
            pid = int(data.split("_")[2])
            edit_state[user_id] = f"edit_txt_{pid}"
            await query.answer()
            return await query.message.reply(f"✏️ Send the new description for Plan {pid}:")

        if data.startswith("edit_prc_"):
            pid = int(data.split("_")[2])
            edit_state[user_id] = f"edit_prc_{pid}"
            await query.answer()
            return await query.message.reply(f"💰 Send the new price for Plan {pid}:")

        if data.startswith("add_cd_"):
            pid = int(data.split("_")[2])
            edit_state[user_id] = f"add_cd_{pid}"
            await query.answer()
            return await query.message.reply(f"🔑 Send the new unlock code for Plan {pid}:")

        if data.startswith("clr_cd_"):
            pid = int(data.split("_")[2])
            await plans.update_one({"plan_id": pid}, {"$set": {"codes": []}})
            await query.answer("✅ All codes cleared!", show_alert=True)
            query.data = f"setup_p_{pid}"
            return await cb_handler(client, query)

        if data == "admin_back":
            return await query.message.edit_text(
                "👑 **Admin Control Panel**",
                reply_markup=admin_panel_markup(),
            )

    # ── User-facing callbacks (all users) ─────────────────────

    if data == "back_home":
        if not await is_subscribed(user_id):
            return await query.answer("❗ You haven't joined the channel yet!", show_alert=True)
               # send sticker first    
        await query.message.reply_sticker("AAMCAgADGQEAAUhCJGnwR9rqegn1qMSfO2LjP-2qgY8ZAAKsOAACnAxYSvwuTu5pEUT-AQAHbQADOwQ")
        return await query.message.edit_text(
            f"""👋 Welcome {message.from_user.mention}!\n✨ This is an Adults Only Video Bot.
🎬 Premium contents & exclusive access  
👉 Click Watch Now to view available plans
━━━━━━━━━━━━━━
⚠️ Disclaimer  
🔞 ഈ ബോട്ട് 18 വയസിന് മുകളിലുള്ളവർക്ക് മാത്രം  
🚫 Under 18 – Do not use
━━━━━━━━━━━━━━
Choose an option below:""",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🎬 Open Videos", callback_data="watch")],
                [InlineKeyboardButton("🆘 Support",   callback_data="support_info")],
            ]),
        )

    if data == "support_info":
                await query.answer()
                await query.message.reply(
                    "🆘 Need help? Contact our admin:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("👤 Contact Admin", url="https://t.me/boss_0963")],
                        [InlineKeyboardButton("🔙 Back", callback_data="back_home")],
                    ])
                )
    if data == "watch":
        if not await is_subscribed(user_id):
            return await query.answer("❗ Please join our channel first!", show_alert=True)
        btns = [
    [InlineKeyboardButton("🥈 Basic Plan",    callback_data="u_plan_1")],
    [InlineKeyboardButton("🥇 Standard Plan", callback_data="u_plan_2")],
    [InlineKeyboardButton("💎 Premium Plan",  callback_data="u_plan_3")],
    [InlineKeyboardButton("👑 VIP Plan",      callback_data="u_plan_4")],
]
        btns.append([InlineKeyboardButton("🔙 Back", callback_data="back_home")])
        return await query.message.edit_text(
            "📋 Select your plan:",
            reply_markup=InlineKeyboardMarkup(btns),
        )

    if data.startswith("u_plan_"):
        pid = int(data.split("_")[2])
        p   = await plans.find_one({"plan_id": pid})
        text = f"📋 **{p['text']}**\n\n💰 Price: ₹{p['price']}"
        btns = [
            [
                InlineKeyboardButton("💳 Pay Now", callback_data=f"u_pay_{pid}"),
                InlineKeyboardButton("🔓 Unlock",  callback_data=f"u_unl_{pid}"),
            ],
            [InlineKeyboardButton("🔙 Back", callback_data="watch")],
        ]
        return await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(btns))

    if data.startswith("u_pay_"):
        pid = int(data.split("_")[2])
        p   = await plans.find_one({"plan_id": pid})
        s   = await plans.find_one({"plan_id": "settings"})
        if s and s.get("qr_file_id"):
            await query.message.reply_photo(
                s["qr_file_id"],
                caption=(
                    f"💳 **Payment for Plan {pid}**\n\n"
                    f"Amount: ₹{p['price']}\n\n"
                    f"Scan the QR code and complete the payment.\n"
                    f"Then press 🔓 Unlock and enter your code."
                ),
            )
        else:
            await query.answer("❗ QR Code not configured by Admin yet.", show_alert=True)
        return

    if data.startswith("u_unl_"):
        pid = int(data.split("_")[2])
        user_wait[user_id] = pid
        await query.answer()
        return await query.message.reply("🔑 Please send your unlock code:")

    await query.answer()


# ─────────────────────────────────────────────────────────────
# 4. TEXT & PHOTO HANDLER
# ─────────────────────────────────────────────────────────────
@app.on_message(
    filters.private
    & ~filters.command(["start", "admin", "init", "index", "stats"])
)
async def handle_all(client, message: Message):
    user_id = message.from_user.id

    # ── Admin input handler ───────────────────────────────────
    if user_id == ADMIN_ID and user_id in edit_state:
        state = edit_state.pop(user_id)

        if state == "set_qr":
            if message.photo:
                await plans.update_one(
                    {"plan_id": "settings"},
                    {"$set": {"qr_file_id": message.photo.file_id}},
                    upsert=True,
                )
                return await message.reply("✅ QR Code updated!")
            return await message.reply("❗ Please send a photo for the QR Code.")

        if state == "set_ch":
            await plans.update_one(
                {"plan_id": "settings"},
                {"$set": {"channel_id": message.text.strip()}},
                upsert=True,
            )
            return await message.reply("✅ Channel ID updated!")

        if state.startswith("edit_txt_"):
            pid = int(state.split("_")[2])
            await plans.update_one({"plan_id": pid}, {"$set": {"text": message.text}})
            return await message.reply(f"✅ Plan {pid} description updated!")

        if state.startswith("edit_prc_"):
            pid = int(state.split("_")[2])
            await plans.update_one({"plan_id": pid}, {"$set": {"price": message.text.strip()}})
            return await message.reply(f"✅ Plan {pid} price updated!")

        if state.startswith("add_cd_"):
            pid  = int(state.split("_")[2])
            code = message.text.strip().upper()
            existing = await plans.find_one({"plan_id": pid, "codes": code})
            if existing:
                return await message.reply(f"⚠️ Code `{code}` already exists in Plan {pid}.")
            await plans.update_one({"plan_id": pid}, {"$push": {"codes": code}})
            return await message.reply(f"✅ Code `{code}` added to Plan {pid}.")

        if state == "broadcast":
            total   = await users.count_documents({})
            success = 0
            fail    = 0
            async for user in users.find({}):
                try:
                    uid = user["user_id"]
                    if message.photo:
                        await client.send_photo(
                            uid, message.photo.file_id, caption=message.caption or ""
                        )
                    elif message.text:
                        await client.send_message(uid, message.text)
                    success += 1
                    await asyncio.sleep(0.05)
                except FloodWait as fw:
                    await asyncio.sleep(fw.value)
                except Exception:
                    fail += 1
            return await message.reply(
                f"📢 **Broadcast Complete**\n\n"
                f"✅ Sent:   `{success}`\n"
                f"❌ Failed: `{fail}`\n"
                f"👥 Total:  `{total}`"
            )

        return  # consumed admin state — do not fall through

    # ── User unlock code handler ──────────────────────────────
    if user_id in user_wait and message.text:
        pid  = user_wait[user_id]
        code = message.text.strip().upper()
        plan = await plans.find_one({"plan_id": pid, "codes": code})
        if plan:
            del user_wait[user_id]
            await message.reply("✅ Code accepted! Sending your files now…")
            count = 0
            async for f in files.find({"plan": pid}):
                try:
                    await client.copy_message(user_id, f["chat_id"], f["message_id"])
                    count += 1
                    await asyncio.sleep(0.1)
                except FloodWait as fw:
                    await asyncio.sleep(fw.value)
                    await client.copy_message(user_id, f["chat_id"], f["message_id"])
                    count += 1
                except Exception:
                    pass
            await message.reply(f"✅ Done! {count} file(s) sent.")
        else:
            await message.reply("❌ Invalid code. Please check and try again.")


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
async def main():
    await web_server()
    await app.start()
    print("🚀 Bot is live!")
    await idle()
    await app.stop()


if __name__ == "__main__":
    asyncio.get_event_loop().run_until_complete(main())
