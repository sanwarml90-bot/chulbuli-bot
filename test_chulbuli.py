"""Chulbuli test suite — pure functions + simulated handler end-to-end tests.
Run: ../venv/bin/python /tmp/test_chulbuli.py
No network, no real Telegram calls. Token never used here.
"""
import asyncio
import contextlib
from datetime import datetime, timezone
from types import SimpleNamespace
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.expanduser("~/workspace/bot-copy-3in1/chulbuli-bot"))
os.chdir(os.path.expanduser("~/workspace/bot-copy-3in1/chulbuli-bot"))

from pyrogram.errors import BotMethodInvalid, ButtonTypeInvalid, FloodWait

import bot as B

# v2.6.66: music source chain hits JioSaavn/Archive HTTP APIs — stub them
# out suite-wide (no network in tests); chain tests override temporarily.
B._music_http_json = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests"))

# v2.6.82: broadcast PeerIdInvalid par Bot API fallback karta hai — tests
# me network nahi, isliye default stub "chat not found" deta hai (purane
# fail counts waise hi rehte hain); naye tests ise override karte hain.
async def _bc_fallback_stub(chat_id, text, kind="text", file_id=None):
    return "fail", "not_found"
_orig_bc_fallback = B._bc_botapi_fallback
B._bc_botapi_fallback = _bc_fallback_stub

# ---- v2.6.19 dispatch map: Pyrogram registers handlers on the client's
# event loop (Dispatcher.add_handler schedules a task), so flush that loop
# once at import time, then read the REAL command -> handler mapping.
# This is the pre-deploy proof that /atag, /utag, /playlist... actually
# reach their handlers (the /playlist bug was a routing bug, invisible to
# tests that call handlers directly).
B.app.loop.run_until_complete(asyncio.sleep(0.05))
DISPATCH_MAP: dict = {}
HANDLER_GROUPS: dict = {}
for _grp2619, _handlers2619 in B.app.dispatcher.groups.items():
    for _h2619 in _handlers2619:
        HANDLER_GROUPS.setdefault(_grp2619, []).append(getattr(_h2619.callback, "__name__", "?"))
        _cmds2619 = getattr(_h2619.filters, "commands", None)
        if _cmds2619:
            for _c2619 in _cmds2619:
                DISPATCH_MAP[_c2619] = getattr(_h2619.callback, "__name__", "?")

# The real client's dispatcher, kept for FakeApp: _collect_bot_commands
# (v2.6.43) reads app.dispatcher.groups, and in tests B.app is FakeApp.
_REAL_DISPATCHER = B.app.dispatcher

PASS = []
FAIL = []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra and not cond else ""))


# ---------- pure functions ----------
check("wg fear", B.score_word_guess("fire", "fear") == ["green", "blue", "white", "blue"],
      str(B.score_word_guess("fire", "fear")))
check("wg dup letters", B.score_word_guess("ball", "lala") == ["blue", "green", "green", "white"],
      str(B.score_word_guess("ball", "lala")))
check("wg all green", B.score_word_guess("fire", "fire") == ["green"] * 4)
check("wg all white", B.score_word_guess("fire", "junk") == ["white"] * 4)
board = B.word_guess_board("fire", "fear", 1)
check("wg board", "🟩 🟦 ⬜ 🟦" in board and "F E A R" in board and "round 1/20" in board, board)
check("rps rock>scissors", B.rps_winner("rock", "scissors") == 1)
check("rps paper>rock", B.rps_winner("paper", "rock") == 1)
check("rps draw", B.rps_winner("rock", "rock") == 0)
check("rps lose", B.rps_winner("rock", "paper") == 2)
for _ in range(20):
    q, a = B.math_question("easy")
    assert eval(q.replace("×", "*").replace(" = ?", "")) == a, q
check("math 20 ok", True)
grid, placed = B.place_grid_words(["ship", "candy", "fire"])
check("grid 8x8", len(grid) == 8 and all(len(r) == 8 for r in grid))
check("grid placed>=2", len(placed) >= 2, str(list(placed)))
u = {"coins": 5000}
check("amount num", B.parse_amount("100", u) == 100)
check("amount all", B.parse_amount("all", u) == 5000)
check("amount half", B.parse_amount("half", u) == 2500)
check("amount k", B.parse_amount("2k", u) == 2000)
check("amount bad", B.parse_amount("abc", u) is None)
check("level", B.level_for(0) == 1 and B.level_for(100) == 2 and B.level_for(400) == 3)
check("wg wordlist", len(B.WORD_GUESS_WORDS) == 210 and "fire" in B.WORD_GUESS_WORDS
      and all(len(w) == 4 for w in B.WORD_GUESS_WORDS))


# ---------- Phase 2 pure-function checks ----------
check("uno deck 108", len(B.uno_new_deck()) == 108)
check("uno can play color", B.uno_can_play(("r", "5"), ("g", "5"), "g"))
check("uno can play value", B.uno_can_play(("r", "5"), ("g", "9"), "g") is False)
check("uno can play same value", B.uno_can_play(("r", "5"), ("g", "5"), "b"))
check("uno wild", B.uno_can_play(("W", "W"), ("g", "5"), "g"))
check("uno parse r5", B.uno_parse_card("r5") == (("r", "5"), None))
check("uno parse skip", B.uno_parse_card("g skip") == (("g", "S"), None))
check("uno parse wild", B.uno_parse_card("wild red") == (("W", "W"), "r"))
check("uno parse +4", B.uno_parse_card("+4 blue") == (("W", "+4"), "b"))
check("uno parse bad", B.uno_parse_card("xyz") == (None, None))
check("elo update", B.elo_update(1200, 1200) == (1216, 1184))
check("elo update upset", B.elo_update(1000, 1400)[0] > 1016)
check("mines mult 0", B.mines_mult(0) == 1.0)
check("mines mult 10", B.mines_mult(10) == 6.0)
check("crash point range", all(1.0 <= B.crash_point() <= 5.0 for _ in range(50)))
check("roulette color 0", B.roulette_color(0) == "green")
check("roulette color 1", B.roulette_color(1) == "red")
check("roulette color 2", B.roulette_color(2) == "black")
check("roulette color 36", B.roulette_color(36) == "red")
check("hack score partial", B.hack_score("1234", "1243") == (2, 2))
check("hack score exact", B.hack_score("1234", "1234") == (4, 0))
check("hack score none", B.hack_score("1234", "5678") == (0, 0))
check("xoxo win row", B.xoxo_winner(["X", "X", "X", "", "", "", "", "", ""]) == "X")
check("xoxo win col", B.xoxo_winner(["O", "", "", "O", "", "", "O", "", ""]) == "O")
check("xoxo draw", B.xoxo_winner(["X", "O", "X", "X", "O", "O", "O", "X", "X"]) == "draw")
check("xoxo none", B.xoxo_winner(["X", "", "", "", "", "", "", "", ""]) is None)
_bboard = B.bingo_board()
check("bingo board 25", len(_bboard) == 25 and _bboard[12] == 0 and len(set(x for x in _bboard if x)) == 24)
check("bingo lines 1", B.bingo_lines([1, 2, 3, 4, 5] + list(range(6, 26)), {1, 2, 3, 4, 5}) == 1)
check("bingo lines 0", B.bingo_lines([1, 2, 3, 4, 5] + list(range(6, 26)), {1, 2}) == 0)
check("jumble scramble", (lambda w: (lambda s: s != w and sorted(s) == sorted(w))(B.jumble_scramble(w)))("banana"))
check("charades normalize", B.charades_normalize("3 Idiots!") == "3 idiots")
check("bluff deck 52", len(B.bluff_deck()) == 52 and len(set(B.bluff_deck())) == 52)
check("bluff rank", B.bluff_rank_of("10S") == "10" and B.bluff_rank_of("AH") == "A")
check("subway obstacle", B.subway_obstacle()[1] in ("jump", "slide", "dodge"))
check("mafia roles 5", sorted(B.mafia_assign_roles([1, 2, 3, 4, 5]).values()) == ["detective", "doctor", "mafia", "townie", "townie"])
check("mafia roles 8", sorted(B.mafia_assign_roles([1, 2, 3, 4, 5, 6, 7, 8]).values()).count("mafia") == 2)
check("ai models list", len(B.AI_MODELS) >= 1 and B.AI_MODELS[0].endswith(":free"))
_b = B._chess.Board()
_b.push_uci("f2f3"); _b.push_uci("e7e5"); _b.push_uci("g2g4"); _b.push_uci("d8h4")
check("chess fools mate", B._chess is not None and _b.is_checkmate())


# ---------- fake Telegram objects ----------
class FakeUser:
    def __init__(self, uid, name="Tester", username=None):
        self.id = uid
        self.first_name = name
        self.username = username
        self.is_bot = False


class FakeChat:
    def __init__(self, cid, ctype, title="Test Group"):
        self.id = cid
        self.type = ctype
        self.title = title


class FakeDialog:
    """Minimal dialog for the peer-cache walk (only .chat.id is read)."""
    def __init__(self, chat_id):
        self.chat = FakeChat(chat_id, "supergroup")


class FakeMessage:
    _id = 1000
    outbox = []  # (chat_id, text) of everything the bot "sent"
    outbox_full = []  # (chat_id, text, kwargs) — same sends, with reply_markup etc.
    edits = []  # (chat_id, text, kwargs) of every edit_text call

    def __init__(self, text, uid=111, name="Tester", chat_id=-100123, ctype="group",
                 reply_to=None, username=None):
        FakeMessage._id += 1
        self.id = FakeMessage._id
        self.text = text
        self.from_user = FakeUser(uid, name, username)
        from pyrogram.enums import ChatType
        self.chat = FakeChat(chat_id, ChatType.GROUP if ctype == "group" else ChatType.PRIVATE,
                             "Test Group" if ctype == "group" else "")
        self.reply_to_message = reply_to
        self.entities = None
        self.date = datetime.now(timezone.utc)
        parts = text.split()
        # Real Pyrogram strips the @BotUsername suffix from the COMMAND
        # word only ("/start@MyBot" -> "start"); args keep their "@"
        # ("/secretmsg @ravi hi" -> ["secretmsg", "@ravi", "hi"]). The old
        # fake split EVERY part on "@", so "@ravi" became "" (v2.6.14).
        self.command = ([parts[0].lstrip("/").split("@")[0]] + parts[1:]) \
            if parts and parts[0].startswith("/") else []

    async def reply_text(self, text, **kwargs):
        if B._markup_has_web_app(kwargs.get("reply_markup")):
            # Mirror the real server (v2.4.1): Pyrogram MTProto rejects a
            # web_app button with 400 BUTTON_TYPE_INVALID (live v2.4.0 logs).
            # The bot must route such markups via the Bot API instead.
            raise ButtonTypeInvalid("The type of one of the buttons you provided is invalid")
        FakeMessage.outbox.append((self.chat.id, text))
        FakeMessage.outbox_full.append((self.chat.id, text, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        m.text = text
        m.from_user = FakeUser(999, "Chulbuli")
        m.from_user.is_bot = True
        m.chat = self.chat
        m.reply_to_message = None
        m.entities = None
        m.command = []
        return m

    async def edit_text(self, text, **kwargs):
        if B._markup_has_web_app(kwargs.get("reply_markup")):
            # Mirror the real server (v2.4.1): web_app buttons are rejected
            # over MTProto — edits carrying one must go via the Bot API.
            raise ButtonTypeInvalid("The type of one of the buttons you provided is invalid")
        FakeMessage.edits.append((self.chat.id, text, kwargs))
        self.text = text
        return self

    async def delete(self):
        return True


class FakeCallbackQuery:
    """Stand-in for a Pyrogram CallbackQuery (menu / join buttons)."""

    def __init__(self, data, uid=111, name="Tester", message=None):
        self.data = data
        self.from_user = FakeUser(uid, name)
        self.message = message
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


class FakeChatMember:
    def __init__(self, user, status="administrator", privileges=None):
        self.user = user
        self.status = status
        self.privileges = privileges


class FakeApp:
    """Stand-in for the module-global Pyrogram client (DM sends in games)."""
    calls = []
    dispatcher = _REAL_DISPATCHER  # v2.6.43: menu collection reads app.dispatcher.groups
    bot_commands = None  # v2.6.43: last set_bot_commands payload
    send_message_fail_ids = set()  # v2.6.40: ids whose DM must fail (never started bot)
    chat_username_by_id = {}  # v2.6.40: chat_id -> public username (groups list)
    download_path = None  # v2.6.40: path FakeApp.download_media returns (/import)
    invite_fail_ids = set()  # v2.6.40: ids where invite export must fail (private)
    me = FakeUser(8405203833, "Chulbuli")
    # The bot's own admin rights in the test group (real ChatPrivileges object,
    # like get_chat_member returns for an admin). Tests may narrow it.
    bot_privileges = B.ChatPrivileges(
        can_manage_chat=True, can_delete_messages=True, can_manage_video_chats=True,
        can_restrict_members=True, can_promote_members=True, can_change_info=True,
        can_post_messages=True, can_edit_messages=True, can_invite_users=True,
        can_pin_messages=True)

    async def get_me(self):
        return FakeApp.me

    users_by_name = {}

    async def get_users(self, user_ids):
        if isinstance(user_ids, str):
            u = FakeApp.users_by_name.get(user_ids.lstrip("@"))
            if u is None:
                raise ValueError("user not found")
            return u
        return FakeUser(int(user_ids), "User")

    async def send_message(self, chat_id, text, **kwargs):
        if B._markup_has_web_app(kwargs.get("reply_markup")):
            # Mirror the real server (v2.4.1): web_app buttons are rejected
            # over MTProto — sends carrying one must go via the Bot API.
            raise ButtonTypeInvalid("The type of one of the buttons you provided is invalid")
        if chat_id in FakeApp.send_message_fail_ids:
            # v2.6.40: this user never started the bot — DM fails silently.
            raise B.PeerIdInvalid("user never started the bot")
        FakeMessage.outbox.append((chat_id, text))
        FakeMessage.outbox_full.append((chat_id, text, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        m.text = text
        return m

    voice_fail_ids = set()  # v2.6.52: ids where send_voice must raise

    async def send_voice(self, chat_id, voice, **kwargs):
        if chat_id in FakeApp.voice_fail_ids:
            raise RuntimeError("voice send failed (test)")
        FakeApp.calls.append(("send_voice", chat_id, voice, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        return m

    async def send_audio(self, chat_id, audio, **kwargs):
        FakeApp.calls.append(("send_audio", chat_id, audio, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        return m

    async def set_bot_commands(self, commands):
        # v2.6.43: "/" menu registration (records the BotCommand list).
        FakeApp.bot_commands = list(commands)

    async def send_document(self, chat_id, document, **kwargs):
        # v2.6.39: /export backup delivery (records the path sent).
        FakeApp.calls.append(("send_document", chat_id, document, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        return m

    async def send_photo(self, chat_id, photo, **kwargs):
        # v2.6.39: photo broadcast (records file_id + caption).
        FakeApp.calls.append(("send_photo", chat_id, photo, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        return m

    async def send_video(self, chat_id, video, **kwargs):
        # v2.6.39: video broadcast (records file_id + caption).
        FakeApp.calls.append(("send_video", chat_id, video, kwargs))
        m = FakeMessage.__new__(FakeMessage)
        FakeMessage._id += 1
        m.id = FakeMessage._id
        return m

    async def download_media(self, message, **kwargs):
        # v2.6.40: /import reads the replied backup file from this path.
        return FakeApp.download_path

    async def send_chat_action(self, chat_id, action):
        FakeApp.calls.append(("chat_action", chat_id, str(action)))
        return True

    async def send_reaction(self, chat_id, message_id, emoji=""):
        FakeApp.calls.append(("reaction", chat_id, message_id, emoji))
        return True

    async def edit_message_text(self, chat_id, message_id, text, **kwargs):
        if B._markup_has_web_app(kwargs.get("reply_markup")):
            # Mirror the real server (v2.4.1): web_app buttons are rejected
            # over MTProto — edits carrying one must go via the Bot API.
            raise ButtonTypeInvalid("The type of one of the buttons you provided is invalid")
        FakeMessage.edits.append((chat_id, text, kwargs))
        return None

    # Tests set this to a list of FakeChatMember to control who is in the
    # group (default: the 2 admins below). Mirrors real Pyrogram 2.0.106
    # get_chunk STRICTLY: filter MUST be a ChatMembersFilter enum — a plain
    # string crashes on `.value` (the live /atag + /staff + /report bug,
    # v2.6.19). The old permissive fake hid that completely.
    members_override = None

    async def get_chat_members(self, chat_id, filter=None):
        if isinstance(filter, str):
            raise AttributeError("'str' object has no attribute 'value'")
        members = list(FakeApp.members_override) if FakeApp.members_override is not None else [
            FakeChatMember(FakeUser(7966027018, "Sanji"), "owner"),
            FakeChatMember(FakeUser(222, "Admin2"), "administrator"),
        ]
        if filter is not None and filter == B.ChatMembersFilter.ADMINISTRATORS:
            members = [m for m in members if m.status in ("administrator", "owner")]
        for m in members:
            yield m

    # v2.6.46: per-chat get_chat_member overrides (groups list + cleanup
    # probe). member_fail: chat_id -> exception to raise; member_status:
    # chat_id -> status string ("left"/"member"/...). Empty = default admin.
    member_fail = {}
    member_status = {}
    member_privileges = {}  # v2.6.50: chat_id -> ChatPrivileges override
    member_status_by_user = {}  # v2.6.96: user_id -> status string override

    async def get_chat_member(self, chat_id, user_id):
        if chat_id in FakeApp.member_fail:
            raise FakeApp.member_fail[chat_id]
        status = FakeApp.member_status_by_user.get(
            user_id, FakeApp.member_status.get(chat_id, "administrator"))
        return FakeChatMember(
            FakeUser(user_id, "Tester"), status,
            privileges=FakeApp.member_privileges.get(
                chat_id, FakeApp.bot_privileges))

    async def promote_chat_member(self, chat_id, user_id, privileges=None, **kwargs):
        # Mirror real Pyrogram 2.0.106: only a ChatPrivileges object is accepted.
        # The old bot code passed boolean kwargs and raised TypeError on every
        # call — the permissive fake hid that, so the fake must be strict now.
        if kwargs:
            raise TypeError(f"promote_chat_member() got unexpected keyword arguments {sorted(kwargs)}")
        FakeApp.calls.append(("promote", chat_id, user_id, privileges))
        return True

    async def set_administrator_title(self, chat_id, user_id, title):
        FakeApp.calls.append(("title", chat_id, user_id, title))
        return True

    async def restrict_chat_member(self, chat_id, user_id, permissions=None, **kwargs):
        FakeApp.calls.append(("restrict", chat_id, user_id))
        FakeApp.last_restrict_kwargs = dict(kwargs)
        return True

    async def ban_chat_member(self, chat_id, user_id, **kwargs):
        FakeApp.calls.append(("ban", chat_id, user_id))
        FakeApp.last_ban_kwargs = dict(kwargs)
        return True

    async def set_chat_permissions(self, chat_id, permissions=None, **kwargs):
        FakeApp.calls.append(("set_permissions", chat_id, permissions))
        return True

    async def set_slow_mode(self, chat_id, seconds, **kwargs):
        FakeApp.calls.append(("slowmode", chat_id, seconds))
        return True

    member_count = 42

    async def get_chat_members_count(self, chat_id):
        return FakeApp.member_count

    async def unban_chat_member(self, chat_id, user_id, **kwargs):
        FakeApp.calls.append(("unban", chat_id, user_id))
        return True

    async def pin_chat_message(self, chat_id, message_id, **kwargs):
        FakeApp.calls.append(("pin", chat_id, message_id))
        return True

    async def unpin_chat_message(self, chat_id, **kwargs):
        FakeApp.calls.append(("unpin", chat_id))
        return True

    async def delete_messages(self, chat_id, message_ids, **kwargs):
        FakeApp.calls.append(("delete_messages", chat_id, list(message_ids)))
        return True

    leave_fail = {}  # v2.6.50: chat_id -> exception leave_chat must raise
    left_chats = []  # v2.6.50: chat ids the bot successfully left

    async def leave_chat(self, chat_id, delete=False):
        if chat_id in FakeApp.leave_fail:
            raise FakeApp.leave_fail[chat_id]
        FakeApp.left_chats.append(chat_id)
        FakeApp.calls.append(("leave_chat", chat_id))
        return True

    async def export_chat_invite_link(self, chat_id):
        if chat_id in FakeApp.invite_fail_ids:
            # v2.6.40: bot is not admin here — no invite link (private).
            raise B.ChatAdminRequired("no invite right")
        return "https://t.me/+fakeinvite"

    get_chat_calls = []
    get_chat_fail = {}  # chat_id -> exception instance to raise
    invoke_calls = []
    dialogs_called = False

    async def invoke(self, query, *args, **kwargs):
        FakeApp.invoke_calls.append(query)
        return None

    async def get_chat(self, chat_id):
        FakeApp.get_chat_calls.append(chat_id)
        if chat_id in FakeApp.get_chat_fail:
            raise FakeApp.get_chat_fail[chat_id]

        class _C:
            username = FakeApp.chat_username_by_id.get(chat_id)
            invite_link = None
        return _C()

    # Dialogs the bot is in (incl. moonlight's large-id supergroup, whose
    # numeric channel id exceeds 2**31-1 — the "Peer id invalid" case).
    # NOTE: only the ASSISTANT (a user client) may walk these — the real
    # Telegram API rejects messages.GetDialogs for BOTS with 400
    # BOT_METHOD_INVALID, so the bot peer-cache path must never call it.
    dialogs = [-1003866876068, -100502, 111]

    async def get_dialogs(self, limit=0):
        # Mirror real Telegram: bots CANNOT call messages.GetDialogs.
        # If the bot population ever calls this, the test fails loudly.
        FakeApp.dialogs_called = True
        raise BotMethodInvalid("The method can't be used by bots")


class DummyClient:
    pass


async def main():
    client = DummyClient()
    B.app = FakeApp()  # DM sends (UNO hands, mafia roles, ...) go to the outbox
    # v2.4.1 — fake for the Bot API helper (B._botapi_call_sync). Tests patch
    # B._botapi_call_sync with _fake_botapi_ok/_fake_botapi_fail and restore
    # the original afterwards; _botapi_calls records (method, params).
    _botapi_calls = []
    _orig_botapi = B._botapi_call_sync

    def _fake_botapi_ok(method, params):
        _botapi_calls.append((method, params))
        return {"ok": True, "result": {"message_id": 4242,
                                        "chat": {"id": params.get("chat_id")},
                                        "text": params.get("text", "")}}

    def _fake_botapi_fail(method, params):
        _botapi_calls.append((method, params))
        raise RuntimeError("Bot API down (test)")
    # Hermetic run: fresh data, and keep saves out of the repo's data.json
    B.DATA = B._blank_data()
    B.DATA["toggles"]["voice_reply"] = False  # v2.6.52 hermetic (see voice tests)
    B.DATA_FILE = "/tmp/test_chulbuli_data.json"
    if os.path.exists(B.DATA_FILE):
        os.remove(B.DATA_FILE)
    FakeMessage.outbox.clear()

    # /start in DM
    m = FakeMessage("/start", uid=111, chat_id=111, ctype="private")
    await B.cmd_start_help(client, m)
    check("/start replies", any("Chulbuli" in t for _, t in FakeMessage.outbox))

    # /bal — new user starts with 1000 coins
    FakeMessage.outbox.clear()
    m = FakeMessage("/bal", uid=111, chat_id=111, ctype="private")
    await B.cmd_bal(client, m)
    check("/bal 1000", any("$1,000" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox[-1][1] if FakeMessage.outbox else ""))

    # /daily — first claim +1400, second claim cooldown
    FakeMessage.outbox.clear()
    m = FakeMessage("/daily", uid=111, chat_id=111, ctype="private")
    await B.cmd_daily(client, m)
    check("/daily +1400", any("1,400" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_daily(client, m)
    check("/daily cooldown", any("baad aana" in t for _, t in FakeMessage.outbox))

    # /deposit + /withdraw
    FakeMessage.outbox.clear()
    await B.cmd_deposit(client, FakeMessage("/deposit 500", uid=111, chat_id=111, ctype="private"))
    check("/deposit", any("500" in t and "Bank" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_withdraw(client, FakeMessage("/withdraw 200", uid=111, chat_id=111, ctype="private"))
    check("/withdraw", any("200" in t for _, t in FakeMessage.outbox))

    # /give via reply
    FakeMessage.outbox.clear()
    target_msg = FakeMessage("hello", uid=222, name="Friend", chat_id=-100123)
    give = FakeMessage("/give 100", uid=111, chat_id=-100123, reply_to=target_msg)
    await B.cmd_give(client, give)
    check("/give", any("100" in t for _, t in FakeMessage.outbox))
    check("/give balances", B.DATA["users"]["111"]["coins"] == 1000 + 1400 - 500 + 200 - 100
          and B.DATA["users"]["222"]["coins"] == 1000 + 100,
          f"111={B.DATA['users']['111']['coins']} 222={B.DATA['users']['222']['coins']}")

    # /owner command is GONE (v2.5.7, Sanji's order) — no handler at all,
    # and no mention in help. The Owner Panel opens only from the 👑
    # button in the main menu now. Typing /owner does nothing.
    check("/owner handler gone", not hasattr(B, "cmd_owner"))
    check("/owner not in help", "/owner" not in B.HELP_TEXT
          and "/panel" not in B.HELP_TEXT)
    _bot_src_early = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    check("/owner command not registered",
          'filters.command(["owner"])' not in _bot_src_early
          and 'filters.command(["owner", "panel"])' not in _bot_src_early)

    # Word Guess end-to-end in group
    FakeMessage.outbox.clear()
    start = FakeMessage("/wordguess", uid=111, chat_id=-100123)
    await B.cmd_wordguess(client, start)
    check("/wordguess starts", any("WORD GUESS" in t for _, t in FakeMessage.outbox))
    state = B.game_state(-100123)
    check("wg state secret 4-letter", state and len(state["secret"]) == 4)
    board_id = state["board_msg_id"]
    # wrong guess (reply to board)
    board_msg = FakeMessage("board", uid=999, chat_id=-100123)
    board_msg.id = board_id
    board_msg.from_user.is_bot = True
    FakeMessage.outbox.clear()
    wrong = "zzzz" if state["secret"] != "zzzz" else "qqqq"
    guess = FakeMessage(wrong, uid=111, chat_id=-100123, reply_to=board_msg)
    consumed = await B.handle_wordguess_reply(guess)
    check("wg wrong guess consumed", consumed)
    check("wg new board message (spam ok)", any("round 1/20" in t for _, t in FakeMessage.outbox),
          str([t[:60] for _, t in FakeMessage.outbox]))
    # correct guess (reply to the NEW board message)
    state = B.game_state(-100123)
    board_msg2 = FakeMessage("board2", uid=999, chat_id=-100123)
    board_msg2.id = state["board_msg_id"]
    board_msg2.from_user.is_bot = True
    before = B.DATA["users"]["111"]["coins"]
    FakeMessage.outbox.clear()
    guess2 = FakeMessage(state["secret"], uid=111, chat_id=-100123, reply_to=board_msg2)
    consumed = await B.handle_wordguess_reply(guess2)
    check("wg win consumed", consumed)
    check("wg win +500", B.DATA["users"]["111"]["coins"] == before + 500,
          f"before={before} after={B.DATA['users']['111']['coins']}")
    check("wg win message", any("guess kar liya" in t for _, t in FakeMessage.outbox))
    check("wg round cleared", B.game_state(-100123) is None)

    # ---- v2.6.17: WordSeek-style direct typing — no reply needed (Sanji:
    # "user just types the guess directly in the group").
    FakeMessage.outbox.clear()
    await B.cmd_wordguess(client, FakeMessage("/wordguess", uid=111, chat_id=-100217))
    check("v2617 direct start", any("WORD GUESS" in t for _, t in FakeMessage.outbox))
    check("v2617 direct hint", any("reply ki zarurat nahi" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    state = B.game_state(-100217)
    check("v2617 direct state", state and len(state["secret"]) == 4)
    # direct wrong guess (NO reply) is consumed + posts a new board
    FakeMessage.outbox.clear()
    wrong = "zzzz" if state["secret"] != "zzzz" else "qqqq"
    consumed = await B.handle_wordguess_reply(FakeMessage(wrong, uid=111, chat_id=-100217))
    check("v2617 direct wrong consumed", consumed)
    check("v2617 direct new board", any("round 1/20" in t for _, t in FakeMessage.outbox),
          str([t[:60] for _, t in FakeMessage.outbox]))
    # normal chat is NOT eaten: longer / shorter messages pass through
    check("v2617 long msg not consumed",
          await B.handle_wordguess_reply(FakeMessage("hello everyone", uid=111, chat_id=-100217)) is False)
    check("v2617 short msg not consumed",
          await B.handle_wordguess_reply(FakeMessage("ok", uid=111, chat_id=-100217)) is False)
    check("v2617 round still alive", B.game_state(-100217) is not None)
    # direct correct guess wins +500, round cleared
    state = B.game_state(-100217)
    before = B.DATA["users"]["111"]["coins"]
    FakeMessage.outbox.clear()
    consumed = await B.handle_wordguess_reply(FakeMessage(state["secret"], uid=111, chat_id=-100217))
    check("v2617 direct win consumed", consumed)
    check("v2617 direct win +500", B.DATA["users"]["111"]["coins"] == before + 500,
          f"before={before} after={B.DATA['users']['111']['coins']}")
    check("v2617 direct win message", any("guess kar liya" in t for _, t in FakeMessage.outbox))
    check("v2617 direct round cleared", B.game_state(-100217) is None)

    # /rob via reply (force success path by seeding random? just check it replies sanely)
    FakeMessage.outbox.clear()
    victim_msg = FakeMessage("hi", uid=222, name="Friend", chat_id=-100123)
    await B.cmd_rob(client, FakeMessage("/rob", uid=111, chat_id=-100123, reply_to=victim_msg))
    check("/rob replies", len(FakeMessage.outbox) == 1)

    # /protect + /shield
    FakeMessage.outbox.clear()
    await B.cmd_protect(client, FakeMessage("/protect", uid=111, chat_id=111, ctype="private"))
    check("/protect", any("Shield lag gaya" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_shield(client, FakeMessage("/shield", uid=111, chat_id=111, ctype="private"))
    check("/shield on", any("Shield ON" in t for _, t in FakeMessage.outbox))

    # chat persona in group (mentions chulbuli)
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli kaisi ho?", uid=111, chat_id=-100123))
    check("chat persona", any(c == -100123 for c, _ in FakeMessage.outbox))

    # banned user ignored
    B.DATA["banned_users"].append(999)
    FakeMessage.outbox.clear()
    await B.cmd_bal(client, FakeMessage("/bal", uid=999, chat_id=111, ctype="private"))
    check("banned ignored", len(FakeMessage.outbox) == 0)
    B.DATA["banned_users"].remove(999)

    # ================= Phase 2 simulated end-to-end tests =================
    _orig_sleep = asyncio.sleep

    async def _fast_sleep(d):
        return None

    # /start + /help list every Phase 2 game as live
    _games = ("/uno", "/chess", "/mines", "/tap", "/crash", "/jumble", "/charades",
              "/bingo", "/xoxo", "/mafia", "/hack", "/bomb", "/roulette", "/bluff",
              "/subway", "/scribble")
    check("/start lists phase2", all(x in B.START_TEXT for x in _games))
    check("/help lists phase2", all(x in B.HELP_TEXT for x in _games))
    check("/help no coming soon", "phase 2 me aa rahe hain" not in B.HELP_TEXT)
    FakeMessage.outbox.clear()
    await B.cmd_start_help(client, FakeMessage("/help", uid=111, chat_id=111, ctype="private"))
    check("/help handler", any("/uno" in t and "/mafia" in t for _, t in FakeMessage.outbox))

    # ---- UNO: lobby -> join -> forcestart -> play -> draw -> pass -> win ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_uno(client, FakeMessage("/uno", uid=111, name="Uno1", chat_id=-100201))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=222, name="Uno2", chat_id=-100201))
    FakeMessage.outbox.clear()
    await B.cmd_forcestart(client, FakeMessage("/forcestart", uid=111, name="Uno1", chat_id=-100201))
    st = B.game_state(-100201)
    check("uno started", st is not None and st.get("started") and len(st["hands"][111]) == 7 and len(st["hands"][222]) == 7)
    playable = next((c for c in st["hands"][111] if B.uno_can_play(c, st["top"], st["color"])), None)
    if playable is None:
        # unlucky random deal: force a playable card into the hand so the test is deterministic
        st["hands"][111][0] = (st["color"], "5")
        playable = st["hands"][111][0]
    check("uno playable exists", playable is not None)
    if playable[0] == "W":
        _arg = "wild red" if playable[1] == "W" else "+4 red"
    else:
        _arg = f"{playable[0]}{playable[1]}"
    FakeMessage.outbox.clear()
    await B.cmd_uno_play(client, FakeMessage(f"/play {_arg}", uid=111, name="Uno1", chat_id=-100201))
    check("uno play reduces hand", len(st["hands"][111]) == 6)
    _cur = st["players"][st["turn"] % len(st["players"])]
    _hand_before = len(st["hands"][_cur])
    await B.cmd_uno_draw(client, FakeMessage("/draw", uid=_cur, name="UnoX", chat_id=-100201))
    check("uno draw", len(st["hands"][_cur]) == _hand_before + 1 and st.get("drew"))
    await B.cmd_pass(client, FakeMessage("/pass", uid=_cur, name="UnoX", chat_id=-100201))
    check("uno pass clears drew", st.get("drew") is False)
    # win path: one playable card left
    st["hands"][111] = [("r", "3")]
    st["top"] = ("r", "7"); st["color"] = "r"; st["turn"] = 0; st["discard"] = []
    _before = B.get_user(111)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_uno_play(client, FakeMessage("/play r3", uid=111, name="Uno1", chat_id=-100201))
    check("uno win", B.game_state(-100201) is None and any("UNO jeet liya" in t for _, t in FakeMessage.outbox))
    check("uno win coins", B.get_user(111)["coins"] == _before + 5000)

    # ---- Chess: fool's mate, illegal move, elo (v2.5.0 match store) ----
    B._botapi_call_sync = _fake_botapi_ok  # _chess_announce_move sends Mini App buttons via Bot API
    await B.cmd_chess(client, FakeMessage("/chess", uid=111, name="Chess1", chat_id=-100202))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=222, name="Chess2", chat_id=-100202))
    _cm = B._chess_matches_in_chat(-100202)
    check("chess started", len(_cm) == 1 and _cm[0].get("started") and _cm[0]["players"] == [111, 222])
    await B.cmd_chess_move(client, FakeMessage("/move f2f3", uid=111, name="Chess1", chat_id=-100202))
    await B.cmd_chess_move(client, FakeMessage("/move e7e5", uid=222, name="Chess2", chat_id=-100202))
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e2e5", uid=111, name="Chess1", chat_id=-100202))
    check("chess illegal", any("legal nahi" in t for _, t in FakeMessage.outbox))
    await B.cmd_chess_move(client, FakeMessage("/move g2g4", uid=111, name="Chess1", chat_id=-100202))
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move d8h4", uid=222, name="Chess2", chat_id=-100202))
    check("chess checkmate", not B._chess_matches_in_chat(-100202) and any("CHECKMATE" in t for _, t in FakeMessage.outbox))
    check("chess elo changed", B.get_user(222)["elo"] > 1200 and B.get_user(111)["elo"] < 1200)
    FakeMessage.outbox.clear()
    await B.cmd_elo(client, FakeMessage("/elo", uid=111, name="Chess1", chat_id=111, ctype="private"))
    check("/elo", any("Elo" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_chesstop(client, FakeMessage("/chesstop", uid=111, name="Chess1", chat_id=111, ctype="private"))
    check("/chesstop", any("Chess" in t for _, t in FakeMessage.outbox))
    B._botapi_call_sync = _orig_botapi

    # ---- Mines: safe pick + cashout, and boom ----
    B.get_user(111)["coins"] = 5000
    await B.cmd_mines(client, FakeMessage("/mines 100", uid=111, name="Miner", chat_id=-100203))
    st = B.game_state(-100203)
    check("mines lobby", st is not None and st["kind"] == "mines" and len(st["mines"]) == 3)
    _safe = next(i for i in range(25) if i not in st["mines"])
    _before = B.get_user(111)["coins"]
    await B.cmd_mines_pick(client, FakeMessage(f"/pick {_safe // 5 + 1} {_safe % 5 + 1}", uid=111, name="Miner", chat_id=-100203))
    check("mines safe pick", _safe in B.game_state(-100203)["revealed"])
    FakeMessage.outbox.clear()
    await B.cmd_cashout(client, FakeMessage("/cashout", uid=111, name="Miner", chat_id=-100203))
    check("mines cashout", B.game_state(-100203) is None and B.get_user(111)["coins"] == _before + 123 and any("Cashout" in t for _, t in FakeMessage.outbox))
    B.get_user(111)["coins"] = 5000
    await B.cmd_mines(client, FakeMessage("/mines 100", uid=111, name="Miner", chat_id=-100204))
    st = B.game_state(-100204)
    _mine = next(iter(st["mines"]))
    FakeMessage.outbox.clear()
    await B.cmd_mines_pick(client, FakeMessage(f"/pick {_mine // 5 + 1} {_mine % 5 + 1}", uid=111, name="Miner", chat_id=-100204))
    check("mines boom", B.game_state(-100204) is None and any("BOOM" in t for _, t in FakeMessage.outbox))

    # ---- Tap: lobby + race end (sleep injected to feed taps) ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_tap(client, FakeMessage("/tap 100", uid=111, name="Tap1", chat_id=-100205))
    await B.cmd_join_generic(client, FakeMessage("/jointap", uid=222, name="Tap2", chat_id=-100205))
    st = B.game_state(-100205)
    check("tap lobby", st is not None and st["players"] == [111, 222])
    _post_bet = B.get_user(111)["coins"]
    FakeMessage.outbox.clear()

    async def _inject_taps(d):
        s = B.game_state(-100205)
        if s is not None and s.get("started"):
            s["taps"] = {"111": 5, "222": 3}

    asyncio.sleep = _inject_taps
    try:
        await B._tap_start(-100205)
    finally:
        asyncio.sleep = _orig_sleep
    check("tap winner", B.game_state(-100205) is None and any("jeet gaya" in t for _, t in FakeMessage.outbox)
          and B.get_user(111)["coins"] == _post_bet + 200)

    # ---- Crash: lobby + crash end (fast sleep), and cashout unit test ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_crash(client, FakeMessage("/crash 100", uid=111, name="Crash1", chat_id=-100206))
    await B.cmd_join_generic(client, FakeMessage("/joincrash", uid=222, name="Crash2", chat_id=-100206))
    st = B.game_state(-100206)
    check("crash lobby", st is not None and len(st["players"]) == 2)
    FakeMessage.outbox.clear()
    asyncio.sleep = _fast_sleep
    try:
        await B._crash_start(-100206)
    finally:
        asyncio.sleep = _orig_sleep
    check("crash ends", B.game_state(-100206) is None and any("CRASH" in t for _, t in FakeMessage.outbox))
    B.get_user(111)["coins"] = 5000
    await B.cmd_crash(client, FakeMessage("/crash 100", uid=111, name="Crash1", chat_id=-100216))
    st = B.game_state(-100216)
    st["started"] = True; st["mult"] = 2.5; st["players"] = [111]
    FakeMessage.outbox.clear()
    await B.cmd_cashout(client, FakeMessage("/cashout", uid=111, name="Crash1", chat_id=-100216))
    check("crash cashout", B.get_user(111)["coins"] == 4900 + 250 and any("cashout" in t for _, t in FakeMessage.outbox))

    # ---- Jumble + Charades: wrong guess ignored, right guess wins ----
    await B.cmd_jumble(client, FakeMessage("/jumble", uid=111, name="Jum", chat_id=-100217))
    st = B.game_state(-100217)
    check("jumble start", st is not None and "word" in st and st.get("started"))
    check("jumble wrong ignored", await B.handle_jumble_guess(FakeMessage("zzzqqq", uid=222, name="G2", chat_id=-100217)) is False)
    _before = B.get_user(222)["coins"]
    check("jumble win", await B.handle_jumble_guess(FakeMessage(st["word"], uid=222, name="G2", chat_id=-100217)) is True
          and B.game_state(-100217) is None and B.get_user(222)["coins"] == _before + 300)
    await B.cmd_charades(client, FakeMessage("/charades", uid=111, name="Cha", chat_id=-100218))
    st = B.game_state(-100218)
    check("charades start", st is not None and "answer" in st and st.get("started"))
    check("charades wrong ignored", await B.handle_charades_guess(FakeMessage("zzzqqq", uid=222, name="G2", chat_id=-100218)) is False)
    check("charades win", await B.handle_charades_guess(FakeMessage(st["answer"], uid=222, name="G2", chat_id=-100218)) is True
          and B.game_state(-100218) is None)

    # ---- Bingo: lobby + full draw loop (fast sleep) ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_bingo(client, FakeMessage("/bingo 100", uid=111, name="Bingo1", chat_id=-100207))
    await B.cmd_join_generic(client, FakeMessage("/joinbingo", uid=222, name="Bingo2", chat_id=-100207))
    st = B.game_state(-100207)
    check("bingo lobby", st is not None and st["players"] == [111, 222])
    FakeMessage.outbox.clear()
    asyncio.sleep = _fast_sleep
    try:
        await B._bingo_start(-100207)
    finally:
        asyncio.sleep = _orig_sleep
    check("bingo ends", B.game_state(-100207) is None and any("BINGO" in t for _, t in FakeMessage.outbox))

    # ---- Xoxo: wrong turn, occupied cell, full win line ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_xoxo(client, FakeMessage("/xoxo 100", uid=111, name="X1", chat_id=-100208))
    await B.cmd_join_generic(client, FakeMessage("/joinxoxo", uid=222, name="X2", chat_id=-100208))
    st = B.game_state(-100208)
    check("xoxo start", st is not None and st.get("started") and st["board"] == [""] * 9)
    FakeMessage.outbox.clear()
    await B.cmd_xoxo_place(client, FakeMessage("/place 5", uid=222, name="X2", chat_id=-100208))
    check("xoxo wrong turn", any("baari nahi" in t for _, t in FakeMessage.outbox))
    await B.cmd_xoxo_place(client, FakeMessage("/place 1", uid=111, name="X1", chat_id=-100208))
    FakeMessage.outbox.clear()
    await B.cmd_xoxo_place(client, FakeMessage("/place 1", uid=222, name="X2", chat_id=-100208))
    check("xoxo occupied", any("bhari hai" in t for _, t in FakeMessage.outbox))
    await B.cmd_xoxo_place(client, FakeMessage("/place 5", uid=222, name="X2", chat_id=-100208))
    await B.cmd_xoxo_place(client, FakeMessage("/place 2", uid=111, name="X1", chat_id=-100208))
    await B.cmd_xoxo_place(client, FakeMessage("/place 6", uid=222, name="X2", chat_id=-100208))
    FakeMessage.outbox.clear()
    await B.cmd_xoxo_place(client, FakeMessage("/place 3", uid=111, name="X1", chat_id=-100208))
    check("xoxo win", B.game_state(-100208) is None and any("jeet gaya" in t for _, t in FakeMessage.outbox))

    # ---- Mafia: lobby -> roles -> night kill -> day vote -> town wins ----
    await B.cmd_mafia(client, FakeMessage("/mafia", uid=111, name="Asha", chat_id=-100209))
    for _uid, _name in [(222, "Bina"), (333, "Chetan"), (444, "Deepak"), (555, "Esha")]:
        await B.cmd_join_generic(client, FakeMessage("/join", uid=_uid, name=_name, chat_id=-100209))
    FakeMessage.outbox.clear()
    await B.cmd_forcestart(client, FakeMessage("/forcestart", uid=111, name="Asha", chat_id=-100209))
    mst = B.MAFIA.get(-100209)
    check("mafia started", mst is not None and mst.get("started") and len(mst["players"]) == 5)
    _roles = list(mst["roles"].values())
    check("mafia roles dealt", _roles.count("mafia") == 1 and _roles.count("detective") == 1 and _roles.count("doctor") == 1)
    _mafia_uid = next(u for u, r in mst["roles"].items() if r == "mafia")
    _doctor_uid = next(u for u, r in mst["roles"].items() if r == "doctor")
    _det_uid = next(u for u, r in mst["roles"].items() if r == "detective")
    _townies = [u for u, r in mst["roles"].items() if r == "townie"]
    _target_uid = _townies[0]
    _target_name = mst["names"][str(_target_uid)]
    FakeMessage.outbox.clear()
    await B.cmd_mafiakill(client, FakeMessage(f"/mafiakill {_target_name}", uid=_mafia_uid, name=mst["names"][str(_mafia_uid)], chat_id=_mafia_uid, ctype="private"))
    check("mafia kill set", mst["night"].get("kill") == _target_uid)
    _other_townie = _townies[1]
    await B.cmd_mafia_save(client, FakeMessage(f"/save {mst['names'][str(_other_townie)]}", uid=_doctor_uid, name=mst["names"][str(_doctor_uid)], chat_id=_doctor_uid, ctype="private"))
    check("mafia save set", mst["night"].get("save") == _other_townie)
    FakeMessage.outbox.clear()
    await B.cmd_mafia_check(client, FakeMessage(f"/check {mst['names'][str(_mafia_uid)]}", uid=_det_uid, name=mst["names"][str(_det_uid)], chat_id=_det_uid, ctype="private"))
    check("mafia check reply", any("MAFIA" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B._mafia_resolve_night(-100209)
    check("mafia night kill", _target_uid not in mst["alive"] and mst["phase"] == "day")
    _mafia_name = mst["names"][str(_mafia_uid)]
    for _u in list(mst["alive"]):
        if _u != _mafia_uid:
            await B.cmd_mafia_vote(client, FakeMessage(f"/vote {_mafia_name}", uid=_u, name=mst["names"][str(_u)], chat_id=-100209))
    asyncio.sleep = _fast_sleep
    try:
        await B._mafia_day_timer(-100209, 1)
    finally:
        asyncio.sleep = _orig_sleep
    check("mafia town wins", -100209 not in B.MAFIA and any("TOWN JEET" in t for _, t in FakeMessage.outbox))

    # ---- Hack: wrong guess, then the real code ----
    B.get_user(111)["coins"] = 5000
    await B.cmd_hack(client, FakeMessage("/hack 100", uid=111, name="Hacker", chat_id=-100210))
    st = B.game_state(-100210)
    check("hack start", st is not None and len(st["code"]) == 4)
    FakeMessage.outbox.clear()
    await B.cmd_hackguess(client, FakeMessage("/hackguess 0000", uid=111, name="Hacker", chat_id=-100210))
    check("hack wrong guess", any("sahi jagah" in t for _, t in FakeMessage.outbox))
    _before = B.get_user(111)["coins"]
    await B.cmd_hackguess(client, FakeMessage(f"/hackguess {st['code']}", uid=111, name="Hacker", chat_id=-100210))
    check("hack win", B.game_state(-100210) is None and B.get_user(111)["coins"] == _before + 100)

    # ---- Bomb: lobby -> pass -> fuse explodes ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_bomb(client, FakeMessage("/bomb", uid=111, name="Bomber1", chat_id=-100211))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=222, name="Bomber2", chat_id=-100211))
    await B.cmd_forcestart(client, FakeMessage("/forcestart", uid=111, name="Bomber1", chat_id=-100211))
    st = B.game_state(-100211)
    check("bomb start", st is not None and st.get("started") and st.get("holder") in (111, 222))
    _holder = st["holder"]
    _other = 222 if _holder == 111 else 111
    _other_msg = FakeMessage("hi", uid=_other, name="Bomber2" if _other == 222 else "Bomber1", chat_id=-100211)
    FakeMessage.outbox.clear()
    await B.cmd_pass(client, FakeMessage("/pass", uid=_holder, name="Bomber1" if _holder == 111 else "Bomber2", chat_id=-100211, reply_to=_other_msg))
    check("bomb pass", B.game_state(-100211)["holder"] == _other)
    _gid = st.get("gid")
    await B._bomb_fuse(-100211, _gid, 0)
    check("bomb explodes", B.game_state(-100211) is None and any("BOOM" in t for _, t in FakeMessage.outbox))

    # ---- Roulette: reply + coins move by exactly the bet ----
    B.get_user(111)["coins"] = 5000
    _before = B.get_user(111)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_roulette(client, FakeMessage("/roulette 100 red", uid=111, name="Rou", chat_id=111, ctype="private"))
    check("roulette replies", any("Roulette" in t for _, t in FakeMessage.outbox))
    check("roulette coins", B.get_user(111)["coins"] in (_before - 100, _before + 100))

    # ---- Bluff: claim -> call -> win path ----
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_bluff(client, FakeMessage("/bluff 100", uid=111, name="Bluff1", chat_id=-100212))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=222, name="Bluff2", chat_id=-100212))
    await B.cmd_forcestart(client, FakeMessage("/forcestart", uid=111, name="Bluff1", chat_id=-100212))
    st = B.game_state(-100212)
    check("bluff start", st is not None and st.get("started") and len(st["hands"][111]) == 26)
    FakeMessage.outbox.clear()
    await B.cmd_bluff_claim(client, FakeMessage("/claim A 2", uid=111, name="Bluff1", chat_id=-100212))
    check("bluff claim", len(st["hands"][111]) == 24 and len(st["pile"]) == 2)
    FakeMessage.outbox.clear()
    await B.cmd_bluff_call(client, FakeMessage("/call", uid=222, name="Bluff2", chat_id=-100212))
    check("bluff call resolves", len(st["pile"]) == 0 and any("SACH" in t or "BLUFF PAKDA" in t for _, t in FakeMessage.outbox))
    st["hands"][111] = ["AH"]
    st["turn"] = 0
    st["last_claim"] = None
    st["pile"] = []
    FakeMessage.outbox.clear()
    await B.cmd_bluff_claim(client, FakeMessage("/claim A 1", uid=111, name="Bluff1", chat_id=-100212))
    check("bluff win", B.game_state(-100212) is None and any("Bluff jeet gaya" in t for _, t in FakeMessage.outbox))

    # ---- Subway: right move scores, wrong move ends the run ----
    B.get_user(111)["coins"] = 5000
    await B.cmd_subway(client, FakeMessage("/subway", uid=111, name="Sub", chat_id=-100213))
    st = B.game_state(-100213)
    check("subway start", st is not None and st.get("kind") == "subway")
    st["action"] = "jump"
    FakeMessage.outbox.clear()
    await B.cmd_subway_action(client, FakeMessage("/jump", uid=111, name="Sub", chat_id=-100213))
    check("subway correct", B.game_state(-100213)["score"] == 1)
    st = B.game_state(-100213)
    st["action"] = "slide"
    st["answered"] = False
    FakeMessage.outbox.clear()
    await B.cmd_subway_action(client, FakeMessage("/jump", uid=111, name="Sub", chat_id=-100213))
    check("subway wrong ends", B.game_state(-100213) is None and any("SUBWAY KHATAM" in t for _, t in FakeMessage.outbox))

    # ---- Scribble: guess the word, guesser +200, drawer +100 ----
    await B.cmd_scribble(client, FakeMessage("/scribble", uid=111, name="Scrib1", chat_id=-100214))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=222, name="Scrib2", chat_id=-100214))
    await B.cmd_forcestart(client, FakeMessage("/forcestart", uid=111, name="Scrib1", chat_id=-100214))
    st = B.game_state(-100214)
    check("scribble start", st is not None and st.get("started") and st.get("round_started") and st.get("word"))
    _bg = B.get_user(222)["coins"]
    _bd = B.get_user(111)["coins"]
    check("scribble guess", await B.handle_scribble_guess(FakeMessage(st["word"], uid=222, name="Scrib2", chat_id=-100214)) is True
          and B.get_user(222)["coins"] == _bg + 200 and B.get_user(111)["coins"] == _bd + 100)

    # ---- /end clears an active game, does nothing with no game ----
    await B.cmd_wordguess(client, FakeMessage("/wordguess", uid=111, name="End1", chat_id=-100215))
    check("end setup", B.game_state(-100215) is not None)
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=111, name="End1", chat_id=-100215))
    check("/end clears", B.game_state(-100215) is None and any("Game khatam" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=111, name="End1", chat_id=-100215))
    check("/end no game", any("koi game chal nahi raha" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))

    # ---- AI chat: no key -> None, fallback rule-based; toggle off -> None;
    #      mocked API success; first model fails -> second model answers ----
    os.environ.pop("OPENROUTER_API_KEY", None)
    check("ai no key", await B.ai_chat_reply("hello ji", "Tester") is None)
    _rb = await B.chat_reply_ai("hello ji")
    check("ai fallback rule-based", isinstance(_rb, str) and len(_rb) > 0)

    class _FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self._payload).encode()

    _real_urlopen = urllib.request.urlopen
    B.DATA["toggles"]["ai"] = False
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-dummytestkey"
    check("ai toggle off", await B.ai_chat_reply("hello ji", "Tester") is None)
    B.DATA["toggles"]["ai"] = True

    def _fake_urlopen_ok(req, timeout=20):
        return _FakeResp({"choices": [{"message": {"content": "arey hello ji, kaise ho? 😄"}}]})

    urllib.request.urlopen = _fake_urlopen_ok
    try:
        _got = await B.ai_chat_reply("hi chulbuli", "Tester")
    finally:
        urllib.request.urlopen = _real_urlopen
    check("ai mocked success", _got == "arey hello ji kaise ho? 😄", str(_got))

    def _fake_urlopen_fail_first(req, timeout=20):
        # fail the FIRST model in the chain (whatever it currently is),
        # the second one must answer
        if B.AI_MODELS[0].encode() in (req.data or b""):
            raise urllib.error.URLError("boom")
        return _FakeResp({"choices": [{"message": {"content": "fallback reply"}}]})

    urllib.request.urlopen = _fake_urlopen_fail_first
    try:
        _got2 = await B.ai_chat_reply("hi", "Tester")
    finally:
        urllib.request.urlopen = _real_urlopen
        os.environ.pop("OPENROUTER_API_KEY", None)
    check("ai fallback model", _got2 == "fallback reply", str(_got2))

    # ---- safe_reply logs failures instead of swallowing them ----
    class _BadMsg(FakeMessage):
        async def reply_text(self, text, **kwargs):
            raise RuntimeError("boom")

    _buf = io.StringIO()
    with contextlib.redirect_stdout(_buf):
        _res = await B.safe_reply(_BadMsg("hi", uid=111, chat_id=111, ctype="private"), "hello")
    check("safe_reply logs", _res is None and "safe_reply failed" in _buf.getvalue(), _buf.getvalue())

    # ================= v2.1.0: no user-visible "AI", real-girl prompt ============
    import re as _re
    _ai_word = _re.compile(r"\bAI\b", _re.IGNORECASE)
    _visible = [B.START_TEXT, B.HELP_TEXT, B.MENU_GAMES_TEXT, B.MENU_ECONOMY_TEXT,
                B.MENU_WORDGUESS_TEXT, B.MENU_ROMANCE_TEXT,
                B.balance_text(B.get_user(111), 111, "Tester"), B.toprich_text()]
    # NOTE (v2.5.6): the OWNER panel is deliberately NOT in _visible — it is
    # an admin surface only Sanji sees, and it must say "AI Model" plainly
    # so he can pick the model. The no-AI rule is about what Chulbuli says
    # to regular users as a "real girl", not about the owner's controls.
    for _lst in (B.CHAT_GREET, B.CHAT_HOW, B.CHAT_DEFAULT, B.CHAT_LOVE, B.CHAT_ANGRY, B.CHAT_REAL):
        _visible += list(_lst)
    for _i in range(30):
        _visible.append(B.chat_reply_text("hello ji", "Tester"))
        _visible.append(B.chat_reply_text("kaise ho", "Tester"))
        _visible.append(B.chat_reply_text("tum AI ho?", "Tester"))
        _visible.append(B.chat_reply_text("are you a bot?", "Tester"))
    # v2.6.54: CHAT_REAL ki sarcasm lines ("itni cute AI dekhi hai kabhi?")
    # jaan-boojh kar AI shabd use karti hain — real ladki tease aise hi
    # karti hai. Baaki har user-visible line me AI shabd ab bhi banned hai.
    _visible_no_sarcasm = [s for s in _visible if s not in B.CHAT_REAL]
    check("no AI word user-visible",
          not any(_ai_word.search(s) for s in _visible_no_sarcasm),
          str([s for s in _visible_no_sarcasm if _ai_word.search(s)][:2]))
    check("no artificial/openrouter user-visible",
          not any(w in s.lower() for s in _visible for w in ("artificial", "openrouter")), "")
    check("no robot emoji user-visible", not any("🤖" in s for s in _visible), "")
    check("owner panel says Baatein", "💬 Baatein:" in B.owner_panel_text()
          and "🤖 AI Model:" in B.owner_panel_text(), B.owner_panel_text())
    check("ai system never-ai rule", "NOT an AI/bot/program" in B.AI_SYSTEM and "admission NEVER" in B.AI_SYSTEM
          and "unless asked" not in B.AI_SYSTEM, "")
    check("ai system memory instruction", "yaad rakho" in B.AI_SYSTEM, "")
    check("ai system deflects identity", "You are Chulbuli" in B.AI_SYSTEM, "")
    check("rule-based deflects identity",
          B.chat_reply_text("tum AI ho?", "Tester") in B.CHAT_REAL
          and B.chat_reply_text("are you a bot?", "Tester") in B.CHAT_REAL, "")

    # ================= v2.1.0: strong memory ================================
    _mem_uid = 777001
    B.DATA["memory"].pop(str(_mem_uid), None)
    B.extract_facts(_mem_uid, "mera naam Arjun hai")
    check("memory name", B.memory_name(_mem_uid) == "Arjun", B.memory_name(_mem_uid))
    B.extract_facts(_mem_uid, "mujhe cricket pasand hai")
    B.extract_facts(_mem_uid, "main Delhi se hun")
    _facts = B.memory_facts(_mem_uid)
    check("memory facts", "cricket pasand hai" in _facts and "Delhi se hai" in _facts, str(_facts))
    B.extract_facts(_mem_uid, "mujhe cricket pasand hai")  # duplicate
    check("memory dedupe", B.memory_facts(_mem_uid).count("cricket pasand hai") == 1)
    B.extract_facts(_mem_uid, "mujhe cricket pasand nahi")  # opinion change replaces
    check("memory opinion replace", "cricket pasand nahi" in B.memory_facts(_mem_uid)
          and "cricket pasand hai" not in B.memory_facts(_mem_uid), str(B.memory_facts(_mem_uid)))
    B.extract_facts(_mem_uid, "yaad rakhna main doctor hun")
    check("memory explicit remember", any("doctor" in f for f in B.memory_facts(_mem_uid)),
          str(B.memory_facts(_mem_uid)))
    check("memory no false name", B.memory_name(_mem_uid) == "Arjun", B.memory_name(_mem_uid))
    # /yaad shows name + facts
    FakeMessage.outbox.clear()
    await B.cmd_yaad(client, FakeMessage("/yaad", uid=_mem_uid, name="Arjun", chat_id=_mem_uid, ctype="private"))
    check("yaad shows memory", any("Arjun" in t and "cricket pasand nahi" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox[-1:]))
    # history caps at 200 turns / 100 exchanges (v2.6.65: zyada memory)
    B.DATA["history"].pop(str(-100777), None)
    for _i in range(105):
        B.record_exchange(-100777, _mem_uid, "Arjun", f"msg {_i}", f"reply {_i}")
    check("history caps 200", len(B.DATA["history"][str(-100777)]) == 200,
          str(len(B.DATA["history"][str(-100777)])))
    # AI payload carries facts + recent history
    _captured = {}
    _real_post = B._ai_post

    def _capture_post(provider, model, messages):
        _captured["messages"] = messages
        return "haan Arjun, yaad hai mujhe 😄"

    B._ai_post = _capture_post
    B.DATA["toggles"]["ai"] = True
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    try:
        _r = await B.ai_chat_reply("aur batao", "Arjun", chat_id=-100777, user_id=_mem_uid)
    finally:
        B._ai_post = _real_post
        os.environ.pop("OPENROUTER_API_KEY", None)
    _sys = _captured["messages"][0]["content"]
    check("ai payload has facts", "cricket pasand nahi" in _sys and "Naam: Arjun" in _sys, _sys[:300])
    _mid = _captured["messages"][1:-1]
    check("ai payload has history", len(_mid) == 24
          and all(m["role"] in ("user", "assistant") for m in _mid), str(len(_mid)))
    check("ai payload smart ctx first", _captured["messages"][0]["content"].startswith("SMART CONTEXT"),
          _captured["messages"][0]["content"][:80])
    check("ai payload current msg", _captured["messages"][-1]["content"] == "aur batao",
          _captured["messages"][-1]["content"])
    check("ai payload reply", _r == "haan Arjun yaad hai mujhe 😄", str(_r))
    # ---- v2.6.1: 429 cooldown — a rate-limited model is skipped, so group
    # replies stop waiting on dead models one by one (Sanji: "group me
    # reply bahut time bad de rahi hai") ----
    # (a) _ai_post records a 429 in _AI_LAST_429 (real fn, stubbed urlopen).
    import urllib.request as _urlreq
    import urllib.error as _urlerr
    _real_urlopen = _urlreq.urlopen
    def _raise_429(req, timeout=None):
        raise _urlerr.HTTPError(req.full_url if hasattr(req, "full_url") else str(req),
                                429, "Too Many Requests", None, None)
    _urlreq.urlopen = _raise_429
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    try:
        _r429 = B._ai_post("openrouter", "google/gemma-4-31b-it:free", [{"role": "user", "content": "hi"}])
    finally:
        _urlreq.urlopen = _real_urlopen
        os.environ.pop("OPENROUTER_API_KEY", None)
    check("ai 429 recorded", _r429 is None
          and "google/gemma-4-31b-it:free" in B._AI_LAST_429)
    # (b) ai_chat_reply skips the cooled-down model, tries the next one.
    _tried = []
    def _record_post(provider, model, messages):
        _tried.append(model)
        return "haan, bolo 🙂"
    B._ai_post = _record_post
    B.DATA["toggles"]["ai"] = True
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    try:
        _r2 = await B.ai_chat_reply("aur batao", "Arjun", chat_id=-100777, user_id=_mem_uid)
    finally:
        B._ai_post = _real_post
        os.environ.pop("OPENROUTER_API_KEY", None)
    check("ai skips cooled model", "google/gemma-4-31b-it:free" not in _tried
          and len(_tried) >= 1, str(_tried))
    check("ai cooldown reply ok", _r2 == "haan bolo 🙂", str(_r2))
    B._AI_LAST_429.clear()
    # (c) per-call timeout is 8 s now (was 15 s) — slow models fail fast.
    _bot_src_261 = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    check("ai post timeout 8s gemini 5s", "else 8" in _bot_src_261
          and 'provider == "gemini"' in _bot_src_261
          and "timeout=15" not in _bot_src_261)
    # ---- Name call (Baka/Mimi style): bare "chulbuli" gets a short greeting, NO AI call ----
    check("name call plain", B.is_name_call("chulbuli"))
    check("name call caps", B.is_name_call("Chulbuli"))
    check("name call hi", B.is_name_call("hii chulbuli"))
    check("name call hlo", B.is_name_call("chulbuli hlo"))
    check("name call emoji", B.is_name_call("chulbuli 💕"))
    check("name call oye", B.is_name_call("oye chulbuli"))
    check("not name call question", not B.is_name_call("chulbuli kaise ho?"))
    check("not name call joke", not B.is_name_call("chulbuli joke sunao"))
    check("not name call doing", not B.is_name_call("chulbuli tum kya kar rahi ho"))
    check("not name call no name", not B.is_name_call("hello"))
    check("not name call sentence", not B.is_name_call("mujhe chulbuli pasand hai"))
    _nc_calls = []
    _real_post2 = B._ai_post

    def _record_post(provider, model, messages):
        _nc_calls.append(model)
        return "YEH AI KA LAMBA JAWAB HAI"

    B._ai_post = _record_post
    B.DATA["toggles"]["ai"] = True
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    B.DATA["history"].pop(str(889001), None)
    B.DATA["memory"].pop(str(889001), None)
    try:
        _greet_r = await B.chat_reply_ai("chulbuli", "Tester", chat_id=889001, user_id=889001)
        _q_calls_before = len(_nc_calls)
        _q_r = await B.chat_reply_ai("chulbuli, tumhe cricket pasand hai?", "Tester", chat_id=889001, user_id=889001)
    finally:
        B._ai_post = _real_post2
        os.environ.pop("OPENROUTER_API_KEY", None)
    check("name call no AI call", _q_calls_before == 0, str(_nc_calls))
    check("name call short greeting", _greet_r in B.CHAT_GREET or _greet_r.startswith("hiee Tester") or "Tester" in _greet_r, str(_greet_r))
    check("name call recorded", len(B.DATA["history"].get(str(889001), [])) >= 2)
    check("real question calls AI", len(_nc_calls) == 1 and _q_r == "YEH AI KA LAMBA JAWAB HAI", str(_q_r))
    # name call uses the remembered name
    B.DATA["memory"].pop(str(889002), None)
    B.DATA["history"].pop(str(889002), None)
    B.extract_facts(889002, "mera naam Arjun hai")
    _greet_named = await B.chat_reply_ai("chulbuli", "", chat_id=889002, user_id=889002)
    check("name call remembered name", "Arjun" in _greet_named, str(_greet_named))
    # ---- Daizy style: lowercase, short one-liners, sweet ----
    _all_chat = B.CHAT_GREET + B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_LOVE + B.CHAT_ANGRY
    check("daizy all lowercase", all(not s or not s[0].isalpha() or s[0].islower() for s in _all_chat),
          str([s for s in _all_chat if s and s[0].isalpha() and not s[0].islower()]))
    check("daizy all short", all(len(s) <= 60 for s in _all_chat),
          str([s for s in _all_chat if len(s) > 60]))
    check("daizy system lowercase", "lowercase" in B.AI_SYSTEM.lower(), "")
    check("daizy system daizy", "sweet desi girl" in B.AI_SYSTEM, "")
    check("daizy system one line", "EK line" in B.AI_SYSTEM, "")
    _g = B._greet("")
    check("daizy greet lowercase", _g.startswith(("hiee", "hlooo", "haan")), _g)
    check("daizy start lowercase", B.START_TEXT.startswith("hiee"), B.START_TEXT[:20])
    check("daizy no AI in chat lists", not any("AI" in s for s in _all_chat), "")
    # chat_reply_ai records the exchange + greets by remembered name (no key -> fallback)
    B.DATA["history"].pop(str(888001), None)
    B.DATA["memory"].pop(str(888001), None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    await B.chat_reply_ai("mera naam Simran hai", "Simran", chat_id=888001, user_id=888001)
    check("chat records name", B.memory_name(888001) == "Simran", B.memory_name(888001))
    _r2 = await B.chat_reply_ai("hii", "Simran", chat_id=888001, user_id=888001)
    check("chat greeting uses name", "Simran" in _r2, _r2)
    check("chat history recorded", len(B.DATA["history"][str(888001)]) == 4,
          str(len(B.DATA["history"][str(888001)])))
    # /bhool clears facts but keeps coins
    _coins_before = B.get_user(_mem_uid)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_bhool(client, FakeMessage("/bhool", uid=_mem_uid, name="Arjun", chat_id=_mem_uid, ctype="private"))
    check("bhool clears facts", B.memory_facts(_mem_uid) == [] and B.memory_name(_mem_uid) == "")
    check("bhool keeps coins", B.get_user(_mem_uid)["coins"] == _coins_before)
    FakeMessage.outbox.clear()
    await B.cmd_yaad(client, FakeMessage("/yaad", uid=_mem_uid, name="Arjun", chat_id=_mem_uid, ctype="private"))
    check("yaad empty after bhool", any("kuch khaas yaad nahi" in t for _, t in FakeMessage.outbox))

    # ================= v2.1.0: inline buttons ===============================
    def _cbs_of(markup):
        return [b.callback_data for row in (markup.inline_keyboard if markup else []) for b in row]

    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear(); FakeMessage.edits.clear()
    await B.cmd_start_help(client, FakeMessage("/start", uid=111, name="Tester", chat_id=111, ctype="private"))
    _kb = FakeMessage.outbox_full[-1][2].get("reply_markup")
    check("start has menu keyboard", _kb is not None, "")
    check("start menu buttons", "menu:games" in _cbs_of(_kb) and "menu:balance" in _cbs_of(_kb)
          and "menu:help" in _cbs_of(_kb) and "menu:wordguess" in _cbs_of(_kb), str(_cbs_of(_kb)))
    _cb_msg = FakeMessage(B.START_TEXT.format(name="Tester"), uid=999, name="Chulbuli", chat_id=111, ctype="private")
    FakeMessage.edits.clear()
    await B.menu_callbacks(client, FakeCallbackQuery("menu:games", uid=111, name="Tester", message=_cb_msg))
    check("menu games shows games", any("/uno" in t and "/mafia" in t for _, t, _ in FakeMessage.edits),
          str([t[:60] for _, t, _ in FakeMessage.edits]))
    check("menu games back button", "menu:home" in _cbs_of(FakeMessage.edits[-1][2].get("reply_markup")))
    FakeMessage.edits.clear(); FakeMessage.outbox.clear()
    await B.menu_callbacks(client, FakeCallbackQuery("menu:balance", uid=111, name="Tester", message=_cb_msg))
    await B.cmd_bal(client, FakeMessage("/bal", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("menu balance same as bal", FakeMessage.edits[-1][1] == FakeMessage.outbox[-1][1],
          f"{FakeMessage.edits[-1][1][:60]!r} vs {FakeMessage.outbox[-1][1][:60]!r}")
    check("menu balance back button", "menu:home" in _cbs_of(FakeMessage.edits[-1][2].get("reply_markup")))
    FakeMessage.edits.clear(); FakeMessage.outbox.clear()
    await B.menu_callbacks(client, FakeCallbackQuery("menu:top", uid=111, name="Tester", message=_cb_msg))
    await B.cmd_toprich(client, FakeMessage("/toprich", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("menu top same as toprich", FakeMessage.edits[-1][1] == FakeMessage.outbox[-1][1])
    FakeMessage.edits.clear()
    await B.menu_callbacks(client, FakeCallbackQuery("menu:help", uid=111, name="Tester", message=_cb_msg))
    check("menu help shows help", any("Economy" in t for _, t, _ in FakeMessage.edits))
    # UNO lobby has a Join button; button join works and keeps the button
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear(); FakeMessage.edits.clear()
    B.get_user(111)["coins"] = 5000
    B.get_user(222)["coins"] = 5000
    await B.cmd_uno(client, FakeMessage("/uno", uid=111, name="Uno1", chat_id=-100201))
    _lobby_kb = FakeMessage.outbox_full[-1][2].get("reply_markup")
    check("uno lobby has join button", _lobby_kb is not None and "join:game" in _cbs_of(_lobby_kb),
          str(_cbs_of(_lobby_kb)))
    _lobby_msg = FakeMessage(FakeMessage.outbox[-1][1], uid=999, name="Chulbuli", chat_id=-100201)
    _jq = FakeCallbackQuery("join:game", uid=222, name="Uno2", message=_lobby_msg)
    await B.join_callbacks(client, _jq)
    check("button join adds player", 222 in B.game_state(-100201)["players"])
    check("button join keeps button", any("join:game" in _cbs_of(kw.get("reply_markup"))
                                          for _, _, kw in FakeMessage.edits), str(FakeMessage.edits))
    check("button join lists players", any("Players:" in t and "Uno2" in t for _, t, _ in FakeMessage.edits),
          str([t for _, t, _ in FakeMessage.edits]))
    check("button join answered", any(a[0] and "Join ho gaya" in a[0] for a in _jq.answers), str(_jq.answers))
    # /join command still works (same logic)
    FakeMessage.outbox.clear()
    _jr = await B.do_join(-100201, 333, "Uno3")
    check("do_join returns text", isinstance(_jr, str) and "join ho gaya" in _jr, str(_jr))
    check("do_join adds player", 333 in B.game_state(-100201)["players"])
    await B.cmd_end_game(client, FakeMessage("/end", uid=111, name="Uno1", chat_id=-100201))

    # ================= v2.2.0: AI model order + memory, music, gap features ====
    # ---- AI: chat model first, code model last; persona + memory ----
    # v2.3.2: old llama/qwen/gemma-3 models 404'd on live logs (2026-11-12) —
    # the list is now drawn only from the live OpenRouter free list.
    # v2.5.6: tiny models first was the bug — a 1.7B model "succeeds" with
    # nonsense. Big chat models first now (gemma-4-31b), tiny ones last.
    check("ai first is chat model", B.AI_MODELS[0] == "google/gemma-4-31b-it:free",
          str(B.AI_MODELS))
    check("ai no dead models", not any(m in B.AI_MODELS for m in (
        "meta-llama/llama-3.1-8b-instruct:free",
        "qwen/qwen-2.5-7b-instruct:free",
        "google/gemma-3-4b-it:free",
        "apodex/apodex-1.1-mini:free",  # v2.6.2: 404 ×5 in live logs 21:38–21:45 IST
        "liquid/lfm-2.5-2.6b:free",  # v2.6.2: 404 ×5, same window
        "baidu/ernie-5.5-flash-preview:free", "particle-ai/particle-1:free",
        "recursive/flint-v1.0:free", "dots-studio/dots-3-note-preview:free",
        "cohere/north-mini-code:free")), str(B.AI_MODELS))  # v2.6.47: 404 on Dec 11 live list
    # Live OpenRouter free list re-fetched 2026-12-11 (11 models; the
    # 2026-11-13 list is stale — ernie-5.5-flash, particle-1, dots-3-note,
    # north-mini-code and flint-v1.0 are gone and 404; flint-v1.1 is the
    # live successor).
    _live_free = {
        "google/gemma-4-26b-a4b-it:free", "google/gemma-4-31b-it:free",
        "liquid/lfm-3-1.7b:free", "meta/muse-ember-1.1:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-super-vl:free", "openrouter/free",
        "recursive/flint-v1.1:free", "scaledown/toolcall:free",
        "z-ai/glm-5.3:free",
        "~recursive/flint-latest:free",
    }
    check("ai models from live free list", all(m in _live_free for m in B.AI_MODELS),
          str(B.AI_MODELS))
    # v2.6.99: flint/nemotron/lfm empty, muse-ember 404 — chain se bahar
    check("ai dead empty models removed v2699", not any(m in B.AI_MODELS for m in (
        "meta/muse-ember-1.1:free", "recursive/flint-v1.1:free",
        "liquid/lfm-3-1.7b:free", "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-super-vl:free")), str(B.AI_MODELS))
    check("ai no 404 models dec11", not any(m in B.AI_MODELS for m in (
        "baidu/ernie-5.5-flash-preview:free", "particle-ai/particle-1:free",
        "recursive/flint-v1.0:free", "dots-studio/dots-3-note-preview:free",
        "cohere/north-mini-code:free")), str(B.AI_MODELS))
    check("ai openrouter fallback last", B.AI_MODELS[-1] == "openrouter/free",
          str(B.AI_MODELS))
    check("ai all models free", all(m.endswith(":free") or m == "openrouter/free"
                                     for m in B.AI_MODELS))
    # fallback chain intact: with no key, ai_chat_reply returns None (the
    # rule-based persona answers instead — never silence, never an error)
    _saved_key = os.environ.pop("OPENROUTER_API_KEY", None)
    try:
        _no_key = await B.ai_chat_reply("hello", "Tester")
        check("ai no key returns none", _no_key is None, str(_no_key))
    finally:
        if _saved_key is not None:
            os.environ["OPENROUTER_API_KEY"] = _saved_key
    check("ai system girl persona", "sweet desi girl" in B.AI_SYSTEM
          and "yaar" in B.AI_SYSTEM and "arre" in B.AI_SYSTEM, "")
    check("ai system memory use", "yaad rakho" in B.AI_SYSTEM, "")
    check("ai system never robotic", "AI WALI BHAASHA BILKUL NAHI" in B.AI_SYSTEM and "essay" in B.AI_SYSTEM, "")
    # rule-based fallback still greets by the remembered name
    B.extract_facts(889777, "mera naam Arjun hai")
    _fb_greet = await B.chat_reply_ai("hii", "Tester", chat_id=889777, user_id=889777)
    check("ai fallback greets by name", "Arjun" in _fb_greet, str(_fb_greet))

    # ---- Music: pure queue logic ----
    B.MUSIC.clear()
    _t1 = {"title": "Gaana One", "url": "https://x/1", "audio": "https://a/1", "duration": 200, "by": "A", "by_id": 1}
    _t2 = {"title": "Gaana Two", "url": "https://x/2", "audio": "https://a/2", "duration": 61, "by": "B", "by_id": 2}
    check("music queue add pos", B.music_queue_add(-100500, _t1) == 1
          and B.music_queue_add(-100500, _t2) == 2)
    check("music queue next", B.music_queue_next(-100500)["title"] == "Gaana One")
    check("music queue text", "Gaana Two" in B.music_queue_text(-100500))
    check("music fmt duration", B.fmt_duration(200) == "3:20" and B.fmt_duration(3661) == "1:01:01")
    B.MUSIC.clear()
    _st = B.music_state(-100500)
    _st["current"] = _t1
    check("music player text", "Gaana One" in B.music_player_text(-100500)
          and "baj raha hai" in B.music_player_text(-100500))
    check("music player buttons", "mus:skip" in _cbs_of(B.music_player_markup())
          and "mus:pause" in _cbs_of(B.music_player_markup())
          and "mus:stop" in _cbs_of(B.music_player_markup()))
    # resolve_track raises MusicError when yt-dlp is missing
    _saved_ytdlp = B._yt_dlp
    B._yt_dlp = None
    try:
        await B.resolve_track("koi gaana")
        check("music resolve no ytdlp raises", False)
    except B.MusicError:
        check("music resolve no ytdlp raises", True)
    finally:
        B._yt_dlp = _saved_ytdlp

    # ---- Music: /play with no assistant -> honest message, nothing faked ----
    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            if download:
                # mirror real yt-dlp: the FFmpegExtractAudio postprocessor
                # needs BOTH ffmpeg and ffprobe; with the postprocessor on
                # but ffprobe missing, real yt-dlp fails the whole download
                # with "ffprobe and ffmpeg not found" (v2.3.5 root cause —
                # Railway has the imageio-ffmpeg binary only, no ffprobe).
                if self.opts.get("postprocessors") and shutil.which("ffprobe") is None:
                    raise Exception("ERROR: Postprocessing: ffprobe and ffmpeg not found. "
                                    "Please install or provide the path using ffmpeg-location")
                # simulate a real download: write a dummy audio file where
                # outtmpl points — mp3 when the ffmpeg postprocessor is on
                # (as _music_download_sync requests), else the native ext
                ext = "mp3" if self.opts.get("postprocessors") else "m4a"
                path = self.opts["outtmpl"].replace("%(ext)s", ext)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as _f:
                    _f.write(b"fake-audio")
                return {"title": "Test Gaana", "webpage_url": "https://youtube.com/watch?v=test",
                        "url": "https://audio.example/test.m4a", "duration": 200,
                        "requested_downloads": [{"filepath": path}]}
            return {"title": "Test Gaana", "webpage_url": "https://youtube.com/watch?v=test",
                    "url": "https://audio.example/test.m4a", "duration": 200}

    class _FakeYtDlp:
        YoutubeDL = _FakeYDL

    _real_ytdlp = B._yt_dlp
    _real_factory = B._GroupCallFactory
    _real_mkc = B._music_make_client
    _real_session = B.ASSISTANT_SESSION
    B._yt_dlp = _FakeYtDlp
    B.MUSIC.clear()
    FakeMessage.outbox.clear()
    B.ASSISTANT_SESSION = ""
    B._GroupCallFactory = None
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100501))
    check("music play no assistant honest", any("assistant" in t and "connect nahi" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    check("music play no assistant no fake", B.music_state(-100501).get("current") is None
          and B.music_state(-100501).get("playing") is False)
    # /play in DM -> group-only
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("music play dm group only", any("group" in t for _, t in FakeMessage.outbox))
    # /ping works
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/ping", uid=111, name="Tester", chat_id=-100501))
    check("music ping", any("pong!" in t for _, t in FakeMessage.outbox))
    # /queue empty, /skip nothing, /stop nothing
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/queue", uid=111, name="Tester", chat_id=-100501))
    check("music queue empty", any("khaali" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/skip", uid=111, name="Tester", chat_id=-100501))
    check("music skip nothing", any("baj nahi raha" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/stop", uid=111, name="Tester", chat_id=-100501))
    check("music stop nothing", any("chal nahi raha" in t for _, t in FakeMessage.outbox))

    # ---- Music: mocked assistant -> queue + player card + controls ----
    # Fakes mirror the REAL pytgcalls 2.1.0 API (verified from the wheel):
    # GroupCallFactory(client) -> get_file_group_call(input_filename,
    # play_on_repeat) -> GroupCallFile with async start(chat_id)/stop(),
    # sync pause_playout()/resume_playout()/stop_playout(), an
    # input_filename property whose setter restarts playout when connected,
    # and an on_playout_ended decorator for async (gc, filename) handlers.
    # There is deliberately NO join_group_call / change_stream /
    # pause_stream / resume_stream / on_stream_end here — calling one raises
    # AttributeError, exactly like the real library would (the v2.2.0–v2.3.3
    # harness faked those names, which is why 401 tests never caught the
    # dead import).
    class _FakeGroupCallFile:
        def __init__(self, input_filename="", output_filename=None, play_on_repeat=False):
            self._input_filename = input_filename or ""
            self.play_on_repeat = play_on_repeat
            self.is_connected = False
            self.started = []
            self.stopped = 0
            self.restarts = []
            self.paused = False
            self._end_handlers = []

        @property
        def input_filename(self):
            return self._input_filename

        @input_filename.setter
        def input_filename(self, value):
            self._input_filename = value or ""
            if self.is_connected:
                self.restarts.append(value)

        async def start(self, chat_id):
            self.started.append(chat_id)
            self.is_connected = True

        async def stop(self):
            self.stopped += 1
            self.is_connected = False

        def pause_playout(self):
            self.paused = True

        def resume_playout(self):
            self.paused = False

        def stop_playout(self):
            self.input_filename = ""

        def on_playout_ended(self, fn):
            self._end_handlers.append(fn)
            return fn

    class _FakeGroupCallFactory:
        def __init__(self, user_client):
            self.user_client = user_client
            self.created = []

        def get_file_group_call(self, input_filename=None, output_filename=None,
                                play_on_repeat=True):
            gc = _FakeGroupCallFile(input_filename=input_filename,
                                    play_on_repeat=play_on_repeat)
            self.created.append(gc)
            return gc

    class _FakeAssistantClient:
        async def start(self):
            return True

        async def get_me(self):
            class _Me:
                username = "CBIOFINDIA"
                id = 8617937893
            return _Me()

        async def join_chat(self, link):
            return True

    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    FakeMessage.outbox.clear()
    FakeApp.calls.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100502))
    check("music mocked play card", any("Test Gaana" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    check("music mocked playing", B.music_state(-100502).get("playing") is True
          and B.music_state(-100502)["current"]["title"] == "Test Gaana")
    _gc502 = B.music_state(-100502)["gc"]
    _file502 = B.music_state(-100502)["file"]
    check("music mocked joined call", _gc502 is not None and len(_gc502.started) == 1
          and len(B._ASSISTANT["factory"].created) == 1)
    check("music mocked downloaded file", _file502 is not None and os.path.isfile(_file502),
          str(_file502))
    check("music assistant identity logged", B._ASSISTANT.get("me") is not None
          and B._ASSISTANT["me"].username == "CBIOFINDIA"
          and B._ASSISTANT["me"].id == 8617937893)
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100502))
    check("music mocked queue second", any("queue me add" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/queue", uid=111, name="Tester", chat_id=-100502))
    check("music mocked queue shows", any("Test Gaana" in t for _, t in FakeMessage.outbox))
    await B.cmd_music(client, FakeMessage("/pause", uid=111, name="Tester", chat_id=-100502))
    check("music mocked pause", B.music_state(-100502).get("paused") is True
          and _gc502.paused is True)
    await B.cmd_music(client, FakeMessage("/resume", uid=111, name="Tester", chat_id=-100502))
    check("music mocked resume", B.music_state(-100502).get("paused") is False
          and _gc502.paused is False)
    FakeMessage.edits.clear()
    await B.cmd_music(client, FakeMessage("/skip", uid=111, name="Tester", chat_id=-100502))
    check("music mocked skip plays next", B.music_state(-100502)["current"]["title"] == "Test Gaana"
          and len(_gc502.restarts) == 1)
    check("music mocked skip deletes old file", not os.path.exists(_file502))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/clear", uid=111, name="Tester", chat_id=-100502))
    check("music mocked clear", B.music_state(-100502)["queue"] == []
          and any("clear" in t for _, t in FakeMessage.outbox))
    _file_before_stop = B.music_state(-100502)["file"]
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/stop", uid=111, name="Tester", chat_id=-100502))
    check("music mocked stop", B.music_state(-100502).get("playing") is False
          and _gc502.stopped >= 1)
    check("music mocked stop deletes file", _file_before_stop is not None
          and not os.path.exists(_file_before_stop)
          and B.music_state(-100502)["file"] is None)
    # music buttons: pause/resume via callback
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100503))
    _pq = FakeCallbackQuery("mus:pause", uid=111, name="Tester",
                            message=FakeMessage("x", uid=111, chat_id=-100503))
    await B.music_callbacks(client, _pq)
    check("music button pause", B.music_state(-100503).get("paused") is True)
    _rq = FakeCallbackQuery("mus:resume", uid=111, name="Tester",
                            message=FakeMessage("x", uid=111, chat_id=-100503))
    await B.music_callbacks(client, _rq)
    check("music button resume", B.music_state(-100503).get("paused") is False)
    # /play stays silent while a UNO game is running (UNO owns /play then)
    B.set_game(-100504, {"kind": "uno", "players": [111], "started": True})
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100504))
    check("music play defers to uno", len(FakeMessage.outbox) == 0)
    B.set_game(-100504, None)
    # restore real music deps
    B._yt_dlp = _real_ytdlp
    B._GroupCallFactory = _real_factory
    B._music_make_client = _real_mkc
    B.ASSISTANT_SESSION = _real_session
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()

    # ---- v2.3.3: voice-stack diagnostics (logs must show WHY /play fails) ----
    # Live report (2026-11-12 ~22:04 IST): /play found the song but said the
    # voice assistant is not connected — and the logs said nothing about why.
    # voice_unavailable_reason: which piece is missing, never the session value
    _real_factory = B._GroupCallFactory
    _real_session = B.ASSISTANT_SESSION
    B._GroupCallFactory = None
    B.ASSISTANT_SESSION = ""
    check("voice reason factory missing", B.voice_unavailable_reason() == "GroupCallFactory missing",
          B.voice_unavailable_reason())

    class _FakeFactory2:
        def __init__(self, user_client):
            self.user_client = user_client

    B._GroupCallFactory = _FakeFactory2
    check("voice reason session missing", B.voice_unavailable_reason() == "ASSISTANT_SESSION missing",
          B.voice_unavailable_reason())
    B.ASSISTANT_SESSION = "fake-session-for-test"
    check("voice reason ok", B.voice_unavailable_reason() == "voice ok" and B.music_voice_available() is True)
    # startup diagnostics: format + session value redacted
    _saved_path = os.environ.get("PATH", "")
    _buf = io.StringIO()
    with contextlib.redirect_stdout(_buf):
        B.print_startup_diagnostics()
    _diag = _buf.getvalue()
    os.environ["PATH"] = _saved_path
    check("startup diagnostics python", f"[chulbuli] python: {sys.version.split()[0]}" in _diag, _diag)
    check("startup diagnostics voice line",
          "[chulbuli] voice: pytgcalls=True session=set yt_dlp=True ffmpeg=" in _diag, _diag)
    B.ASSISTANT_SESSION = "SECRET-SESSION-VALUE-123"
    _buf2 = io.StringIO()
    with contextlib.redirect_stdout(_buf2):
        B.print_startup_diagnostics()
    _diag2 = _buf2.getvalue()
    os.environ["PATH"] = _saved_path
    check("startup diagnostics redacts session", "SECRET-SESSION-VALUE-123" not in _diag2
          and "session=set" in _diag2, _diag2)
    B.ASSISTANT_SESSION = ""
    # /play with no voice stack logs the exact reason (reply stays honest)
    B._GroupCallFactory = None
    B._yt_dlp = _FakeYtDlp
    FakeMessage.outbox.clear()
    _buf3 = io.StringIO()
    with contextlib.redirect_stdout(_buf3):
        await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100505))
    check("play voice unavailable logged", "/play voice unavailable: GroupCallFactory missing" in _buf3.getvalue(),
          _buf3.getvalue())
    check("play voice unavailable honest reply", any("connect nahi" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    B._yt_dlp = _real_ytdlp
    # _music_ensure_assistant: every failure path prints the real reason
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    _buf4 = io.StringIO()
    with contextlib.redirect_stdout(_buf4):
        _r = await B._music_ensure_assistant()
    check("ensure assistant no session logs", _r is False and "ASSISTANT_SESSION missing" in _buf4.getvalue(),
          _buf4.getvalue())
    B.ASSISTANT_SESSION = "fake-session-for-test"
    _buf5 = io.StringIO()
    with contextlib.redirect_stdout(_buf5):
        _r = await B._music_ensure_assistant()
    check("ensure assistant no pytgcalls logs", _r is False and "pytgcalls not installed" in _buf5.getvalue(),
          _buf5.getvalue())

    class _BoomClient:
        async def start(self):
            raise RuntimeError("boom-start")

        async def get_me(self):
            raise RuntimeError("should not reach get_me")

    _real_mkc = B._music_make_client
    B._GroupCallFactory = _FakeFactory2
    B._music_make_client = lambda: _BoomClient()
    _buf6 = io.StringIO()
    with contextlib.redirect_stdout(_buf6):
        _r = await B._music_ensure_assistant()
    os.environ["PATH"] = _saved_path
    check("ensure assistant start failure logs", _r is False and "boom-start" in _buf6.getvalue(),
          _buf6.getvalue())
    B._music_make_client = _real_mkc
    # import-failure prints: real import blocks, shadowed modules, subprocess
    _shadow = tempfile.mkdtemp(prefix="chulbuli-import-shadow-")
    for _mod, _marker in (("yt_dlp", "boom-yt"), ("pytgcalls", "boom-calls"),
                          ("imageio_ffmpeg", "boom-ff")):
        with open(os.path.join(_shadow, _mod + ".py"), "w") as _f:
            _f.write(f"raise ImportError('{_marker}')\n")
    _env = dict(os.environ)
    _env["PYTHONPATH"] = _shadow + os.pathsep + _env.get("PYTHONPATH", "")
    _botdir = os.path.expanduser("~/workspace/bot-copy-3in1/chulbuli-bot")
    _res = subprocess.run([sys.executable, "-c", "import bot"], cwd=_botdir, env=_env,
                          capture_output=True, text=True, timeout=120)
    _imp_out = _res.stdout
    # v2.6.30: the bot no longer imports the yt_dlp LIBRARY at all — it
    # shells out to the standalone yt-dlp binary (_CliYtDlp) — so a
    # broken yt_dlp on PYTHONPATH must NOT break the import or print
    # anything. The missing-binary degradation is covered by block (v)
    # ("v2630 shim missing binary" -> MusicError "search unavailable").
    check("import no longer depends on yt_dlp lib",
          _res.returncode == 0 and "yt-dlp import failed" not in _imp_out,
          _imp_out[:500])
    check("import failure print pytgcalls", "pytgcalls import failed" in _imp_out and "boom-calls" in _imp_out,
          _imp_out[:500])
    check("import failure print ffmpeg", "imageio-ffmpeg import failed" in _imp_out and "boom-ff" in _imp_out,
          _imp_out[:500])
    # restore music state
    B._GroupCallFactory = _real_factory
    B.ASSISTANT_SESSION = _real_session
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()

    # ---- v2.3.4: voice layer on the REAL pytgcalls 2.1.0 API ----
    # Root cause (v2.3.3 logs, 2026-11-12 ~22:14 IST): the import failed with
    # "cannot import name 'PyTgCalls'" — the 2.1.0 wheel has no such class,
    # and 2.1.0 is the latest pytgcalls on PyPI. The voice layer now uses
    # GroupCallFactory -> GroupCallFile (local file, input_filename switch,
    # on_playout_ended auto-advance) instead of the never-shipped 3.x API.
    _src = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    _old_api = ["PyTgCalls", "AudioPiped", "join_group_call", "leave_group_call",
                "change_stream", "pause_stream", "resume_stream", "on_stream_end"]
    check("old voice api absent from bot.py",
          all(name not in _src for name in _old_api),
          str([n for n in _old_api if n in _src]))
    check("new voice api present in bot.py",
          "GroupCallFactory" in _src and "get_file_group_call" in _src
          and "on_playout_ended" in _src and "input_filename" in _src)
    # download: sync function writes a real file; blocked download -> honest error
    B._yt_dlp = _FakeYtDlp
    _dl_track = {"title": "Test Gaana", "url": "https://youtube.com/watch?v=test",
                 "audio": "https://audio.example/test.m4a", "duration": 200}
    _dl_path = B._music_download_sync(_dl_track)
    check("download sync writes file", os.path.isfile(_dl_path), str(_dl_path))
    B._music_delete_file(_dl_path)
    check("download delete removes file", not os.path.exists(_dl_path))

    class _FakeYtDlpBlockedDl:
        class YoutubeDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, src, download=False):
                if download:
                    raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")
                return {"title": "Test Gaana", "webpage_url": "https://youtube.com/watch?v=test",
                        "url": "https://audio.example/test.m4a", "duration": 200}

    _real_ytdlp2 = B._yt_dlp
    B._yt_dlp = _FakeYtDlpBlockedDl
    try:
        B._music_download_sync(_dl_track)
        check("download sync youtube blocked", False)
    except B.MusicError as _e:
        check("download sync youtube blocked", str(_e) == "youtube_blocked", str(_e))
    B._yt_dlp = _real_ytdlp2
    # ---- v2.3.5: ffprobe missing -> no mp3 extract, native file kept ----
    # (Sanji's live /play report, 2026-11-13: "download failed: ERROR:
    # Postprocessing: ffprobe and ffmpeg not found". Root cause: the old
    # code added FFmpegExtractAudio whenever ffmpeg was findable, but the
    # postprocessor needs BOTH ffmpeg and ffprobe — imageio-ffmpeg ships
    # ffmpeg only, so on Railway the whole download failed even though
    # the audio itself downloaded fine. Now the postprocessor is added
    # only when both binaries are findable; else the native container is
    # kept, which tgcalls decodes itself.)
    _real_which = shutil.which

    def _which_no_ffprobe(name):
        if name == "ffprobe":
            return None
        return _real_which(name)

    def _which_both(name):
        if name in ("ffmpeg", "ffprobe"):
            return f"/usr/bin/{name}"
        return _real_which(name)

    _buf235 = io.StringIO()
    B._FFPROBE_MISSING_LOGGED = False  # v2.6.67: log once per process
    shutil.which = _which_no_ffprobe
    try:
        with contextlib.redirect_stdout(_buf235):
            _dl_path235 = B._music_download_sync(_dl_track)
    finally:
        shutil.which = _real_which
    check("v235 ffprobe missing download succeeds", os.path.isfile(_dl_path235), str(_dl_path235))
    check("v235 ffprobe missing native ext", _dl_path235.endswith((".m4a", ".webm", ".opus")),
          str(_dl_path235))
    check("v235 ffprobe missing skip logged", "ffprobe missing" in _buf235.getvalue(),
          _buf235.getvalue())
    B._music_delete_file(_dl_path235)
    shutil.which = _which_both
    try:
        _dl_path235b = B._music_download_sync(_dl_track)
    finally:
        shutil.which = _real_which
    check("v235 both present mp3", _dl_path235b.endswith(".mp3"), str(_dl_path235b))
    B._music_delete_file(_dl_path235b)
    # the fake mirrors real yt-dlp: postprocessor on + ffprobe missing fails
    _forced235 = _FakeYDL({"outtmpl": os.path.join(B._MUSIC_TMPDIR, "forced235.%(ext)s"),
                           "postprocessors": [{"key": "FFmpegExtractAudio"}]})
    shutil.which = _which_no_ffprobe
    try:
        _forced235.extract_info("https://youtube.com/watch?v=test", download=True)
        check("v235 fake postprocessor fails without ffprobe", False)
    except Exception as _e235:
        check("v235 fake postprocessor fails without ffprobe",
              "ffprobe and ffmpeg not found" in str(_e235), str(_e235))
    finally:
        shutil.which = _real_which
    # full mocked flow on the 2.1.0 API: play -> skip -> playout-end advance -> stop
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100506))
    _gc506 = B.music_state(-100506)["gc"]
    _f506 = B.music_state(-100506)["file"]
    check("v234 play downloads then joins", B.music_state(-100506).get("playing") is True
          and _gc506 is not None and _gc506.started == [-100506]
          and _f506 is not None and os.path.isfile(_f506), str(_f506))
    check("v234 play uses file group call", _gc506.play_on_repeat is False
          and _gc506.input_filename == _f506)
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100506))
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100506))
    check("v234 two queued", len(B.music_state(-100506)["queue"]) == 2)
    # playout-end hook fires -> auto-advance to the next queued track
    _end_handlers = list(_gc506._end_handlers)
    check("v234 playout-end hook registered", len(_end_handlers) == 1)
    _old_file = B.music_state(-100506)["file"]
    await _end_handlers[0](_gc506, _old_file)
    check("v234 playout-end advances", B.music_state(-100506).get("playing") is True
          and len(_gc506.restarts) == 1
          and B.music_state(-100506)["file"] != _old_file
          and len(B.music_state(-100506)["queue"]) == 1)
    check("v234 advance deletes old file", not os.path.exists(_old_file))
    # skip -> switches to the last queued track via the input_filename setter
    await B.cmd_music(client, FakeMessage("/skip", uid=111, name="Tester", chat_id=-100506))
    check("v234 skip switches file", len(_gc506.restarts) == 2
          and len(B.music_state(-100506)["queue"]) == 0)
    # playout-end with an empty queue -> leaves the call, nothing playing
    await _end_handlers[0](_gc506, B.music_state(-100506)["file"])
    check("v234 playout-end empty queue leaves", B.music_state(-100506).get("playing") is False
          and B.music_state(-100506).get("current") is None
          and _gc506.stopped >= 1)
    # play again after leaving -> a FRESH group call is created
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100506))
    _gc506b = B.music_state(-100506)["gc"]
    check("v234 fresh call after leave", _gc506b is not None and _gc506b is not _gc506
          and _gc506b.started == [-100506])
    # stop -> leaves + deletes the temp file + clears state
    _f506b = B.music_state(-100506)["file"]
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/stop", uid=111, name="Tester", chat_id=-100506))
    check("v234 stop cleans up", B.music_state(-100506).get("playing") is False
          and _gc506b.stopped >= 1 and B.music_state(-100506)["file"] is None
          and not os.path.exists(_f506b))
    # download failure mid-play -> honest reply, never a fake "playing" state
    B._yt_dlp = _FakeYtDlpBlockedDl
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100507))
    check("v234 download blocked honest", any("block" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    check("v234 download blocked no fake", B.music_state(-100507).get("current") is None
          and B.music_state(-100507).get("playing") is False)
    # pause/resume go through the per-chat group call (sync playout calls)
    B._yt_dlp = _FakeYtDlp
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100508))
    _gc508 = B.music_state(-100508)["gc"]
    await B.cmd_music(client, FakeMessage("/pause", uid=111, name="Tester", chat_id=-100508))
    check("v234 pause via gc", B.music_state(-100508).get("paused") is True and _gc508.paused is True)
    await B.cmd_music(client, FakeMessage("/resume", uid=111, name="Tester", chat_id=-100508))
    check("v234 resume via gc", B.music_state(-100508).get("paused") is False and _gc508.paused is False)
    # voice-unavailable reason names the real class
    B._GroupCallFactory = None
    check("v234 voice reason names factory",
          B.voice_unavailable_reason() == "GroupCallFactory missing")
    # restore music state
    B._yt_dlp = _real_ytdlp
    B._GroupCallFactory = _real_factory
    B._music_make_client = _real_mkc
    B.ASSISTANT_SESSION = _real_session
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()

    # ---- Gap features: moderation (Baka/Rose/Protectron) ----
    _owner = B.OWNER_ID
    _fake_app = FakeApp()
    _bad = FakeMessage("bad msg", uid=222, name="BadGuy", chat_id=-100600)
    FakeMessage.outbox.clear()
    await B.cmd_warn(client, FakeMessage("/warn", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap warn 1/3", any("warn 1/3" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_warns(client, FakeMessage("/warns", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap warns list", any("warns: 1/3" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_promote(_fake_app, FakeMessage("/promote", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap promote", any("admin ban gaya" in t for _, t in FakeMessage.outbox)
          and any(c[0] == "promote" for c in FakeApp.calls))
    FakeMessage.outbox.clear()
    await B.cmd_title(_fake_app, FakeMessage("/title Star Admin", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap title", any("Star Admin" in t for _, t in FakeMessage.outbox)
          and any(c[0] == "title" for c in FakeApp.calls))
    # dot-prefix: .warn via the group text handler
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage(".warn", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap dot warn", any("warn 2/3" in t for _, t in FakeMessage.outbox))
    # sudo / auth
    FakeMessage.outbox.clear()
    await B.cmd_addsudo(client, FakeMessage("/addsudo 555", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap addsudo", 555 in B.DATA.get("sudos", [])
          and any("sudo ban gaya" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_sudolist(client, FakeMessage("/sudolist", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap sudolist", any("555" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_delsudo(client, FakeMessage("/delsudo 555", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap delsudo", 555 not in B.DATA.get("sudos", []))
    FakeMessage.outbox.clear()
    await B.cmd_auth(client, FakeMessage("/auth", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap auth", 222 in B._chat_data(-100600).get("auth", []))
    B.track_user(_bad)
    FakeMessage.outbox.clear()
    await B.cmd_authlist(client, FakeMessage("/authlist", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap authlist", any("BadGuy" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_unauth(client, FakeMessage("/unauth", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap unauth", 222 not in B._chat_data(-100600).get("auth", []))
    # rules + notes
    FakeMessage.outbox.clear()
    await B.cmd_setrules(client, FakeMessage("/setrules 1. gaali mat do", uid=_owner, name="Sanji", chat_id=-100600))
    await B.cmd_rules(client, FakeMessage("/rules", uid=111, name="Tester", chat_id=-100600))
    check("gap rules", any("gaali mat do" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_note(client, FakeMessage("/note welcome hiee welcome!", uid=_owner, name="Sanji", chat_id=-100600))
    await B.cmd_getnote(client, FakeMessage("/get welcome", uid=111, name="Tester", chat_id=-100600))
    check("gap note get", any("hiee welcome!" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_notes(client, FakeMessage("/notes", uid=111, name="Tester", chat_id=-100600))
    check("gap notes list", any("welcome" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_delnote(client, FakeMessage("/delnote welcome", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap delnote", "welcome" not in B._chat_data(-100600).get("notes", {}))
    # report / runs / limits
    FakeMessage.outbox.clear()
    await B.cmd_report(_fake_app, FakeMessage("/report spam hai", uid=111, name="Tester", chat_id=-100600, reply_to=_bad))
    check("gap report", any("Report" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_runs(client, FakeMessage("/runs", uid=111, name="Tester", chat_id=-100600))
    check("gap runs", any(t in B.RUN_LINES for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_limits(client, FakeMessage("/limits", uid=111, name="Tester", chat_id=-100600))
    check("gap limits", any("Kills aaj" in t for _, t in FakeMessage.outbox))
    # filters: set + trigger + approve bypass + stopfilter
    FakeMessage.outbox.clear()
    await B.cmd_filter(client, FakeMessage("/filter hiee hiee, kya haal hai!", uid=_owner, name="Sanji", chat_id=-100600))
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("hiee doston", uid=111, name="Tester", chat_id=-100600))
    check("gap filter triggers", any("kya haal hai" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_approve(client, FakeMessage("/approve", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("hiee doston", uid=222, name="BadGuy", chat_id=-100600))
    # exact filter reply (v2.6.67: greeting canned lines also say
    # "kya haal hai" — substring check flaked when greeting fired)
    check("gap approved bypasses filter",
          not any("hiee, kya haal hai!" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_unapprove(client, FakeMessage("/unapprove", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("gap unapprove", 222 not in B._chat_data(-100600).get("approved", []))
    FakeMessage.outbox.clear()
    await B.cmd_stopfilter(client, FakeMessage("/stopfilter hiee", uid=_owner, name="Sanji", chat_id=-100600))
    check("gap stopfilter", "hiee" not in B._chat_data(-100600).get("filters", {}))
    # antiflood: 4 fast messages -> warning
    FakeMessage.outbox.clear()
    await B.cmd_antiflood(client, FakeMessage("/antiflood", uid=_owner, name="Sanji", chat_id=-100601))
    check("gap antiflood on", any("Antiflood" in t and "ON" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    for _i in range(4):
        await B.group_text_handler(client, FakeMessage("spam spam", uid=111, name="Tester", chat_id=-100601))
    check("gap antiflood warns", any("flood" in t for _, t in FakeMessage.outbox))
    await B.cmd_antiflood(client, FakeMessage("/antiflood", uid=_owner, name="Sanji", chat_id=-100601))
    # profanity: gaali message with 'chulbuli' gets deleted (no chat reply)
    FakeMessage.outbox.clear()
    await B.cmd_profanity(client, FakeMessage("/profanity", uid=_owner, name="Sanji", chat_id=-100602))
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli tu madarchod hai", uid=111, name="Tester", chat_id=-100602))
    check("gap profanity deletes", len(FakeMessage.outbox) == 0)
    await B.cmd_profanity(client, FakeMessage("/profanity", uid=_owner, name="Sanji", chat_id=-100602))
    # blacklist clear
    FakeMessage.outbox.clear()
    await B.cmd_blacklist_add(client, FakeMessage("/blacklist_add badword", uid=_owner, name="Sanji", chat_id=-100603))
    check("gap blacklist add", "badword" in B._chat_data(-100603).get("blacklist", []))
    await B.cmd_blacklist_clear(client, FakeMessage("/blacklist_clear", uid=_owner, name="Sanji", chat_id=-100603))
    check("gap blacklist clear", B._chat_data(-100603).get("blacklist", []) == [])
    # whitelist: whitelisted link passes the link filter, others don't
    await B.cmd_nolinks(client, FakeMessage("/nolinks", uid=_owner, name="Sanji", chat_id=-100604))
    await B.cmd_whitelist_add(client, FakeMessage("/whitelist_add example.com", uid=_owner, name="Sanji", chat_id=-100604))
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli https://example.com/song", uid=111, name="Tester", chat_id=-100604))
    check("gap whitelist passes", len(FakeMessage.outbox) > 0)
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli https://badsite.com/x", uid=111, name="Tester", chat_id=-100604))
    check("gap link filter blocks", len(FakeMessage.outbox) == 0)
    await B.cmd_nolinks(client, FakeMessage("/nolinks", uid=_owner, name="Sanji", chat_id=-100604))
    # noforwards + antispam
    FakeMessage.outbox.clear()
    await B.cmd_noforwards(client, FakeMessage("/noforwards", uid=_owner, name="Sanji", chat_id=-100605))
    _fwd = FakeMessage("chulbuli dekho", uid=111, name="Tester", chat_id=-100605)
    _fwd.forward_from = object()
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, _fwd)
    check("gap noforwards deletes", len(FakeMessage.outbox) == 0)
    await B.cmd_noforwards(client, FakeMessage("/noforwards", uid=_owner, name="Sanji", chat_id=-100605))
    await B.cmd_antispam(client, FakeMessage("/antispam", uid=_owner, name="Sanji", chat_id=-100606))
    B._chat_data(-100606).setdefault("joined_at", {})["111"] = int(time.time())
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli https://x.com/y", uid=111, name="Tester", chat_id=-100606))
    check("gap antispam new member link", len(FakeMessage.outbox) == 0)
    await B.cmd_antispam(client, FakeMessage("/antispam", uid=_owner, name="Sanji", chat_id=-100606))

    # ---- Gap features: wordchain modes, wordgrid, mafia, mimi ----
    FakeMessage.outbox.clear()
    await B.cmd_wc_modes(client, FakeMessage("/startclassic", uid=111, name="Tester", chat_id=-100610))
    check("gap wc classic lobby", any("WORDCHAIN (classic)" in t for _, t in FakeMessage.outbox)
          and B.game_state(-100610).get("mode") == "classic")
    B.set_game(-100610, None)
    FakeMessage.outbox.clear()
    await B.cmd_wc_modes(client, FakeMessage("/starthard", uid=111, name="Tester", chat_id=-100610))
    check("gap wc hard mode", B.game_state(-100610).get("min_len") == 4)
    B.set_game(-100610, None)
    FakeMessage.outbox.clear()
    await B.cmd_wc_modes(client, FakeMessage("/startelim", uid=111, name="Tester", chat_id=-100610))
    check("gap wc elim mode", B.game_state(-100610).get("strikes_max") == 1)
    B.set_game(-100610, None)
    FakeMessage.outbox.clear()
    await B.cmd_wc_modes(client, FakeMessage("/startchaos", uid=111, name="Tester", chat_id=-100610))
    check("gap wc chaos letter", B.game_state(-100610).get("chaos_letter") in "abcdefghijklmnopqrstuvwxyz")
    B.set_game(-100610, None)
    # hard mode: 3-letter word is a strike (min 4)
    B.set_game(-100611, {"kind": "wordchain", "players": [111, 222], "names": {"111": "Tester", "222": "Two"},
                            "started": True, "turn": 0, "last_word": None, "used": set(),
                            "strikes": {}, "starter": 111, "mode": "hard", "min_len": 4, "strikes_max": 3})
    FakeMessage.outbox.clear()
    await B.handle_wordchain_word(FakeMessage("abc", uid=111, name="Tester", chat_id=-100611))
    check("gap wc hard short word strike", any("kam se kam 4" in t for _, t in FakeMessage.outbox))
    # elim mode: one wrong word = OUT, other player wins + wc_wins
    B.set_game(-100612, {"kind": "wordchain", "players": [111, 222], "names": {"111": "Tester", "222": "Two"},
                            "started": True, "turn": 0, "last_word": "apple", "used": {"apple"},
                            "strikes": {}, "starter": 111, "mode": "elim", "min_len": 2, "strikes_max": 1})
    FakeMessage.outbox.clear()
    await B.handle_wordchain_word(FakeMessage("banana", uid=111, name="Tester", chat_id=-100612))
    check("gap wc elim one strike out", any("OUT" in t for _, t in FakeMessage.outbox)
          and B.game_state(-100612) is None)
    check("gap wc wins counted", B.get_user(222).get("wc_wins", 0) >= 1)
    FakeMessage.outbox.clear()
    await B.cmd_wcstats(client, FakeMessage("/wcstats", uid=222, name="Two", chat_id=-100612))
    check("gap wcstats", any("wins: 1" in t or "wins: " in t for _, t in FakeMessage.outbox))
    # flee + runinfo
    await B.cmd_wc_modes(client, FakeMessage("/startclassic", uid=111, name="Tester", chat_id=-100613))
    await B.do_join(-100613, 222, "Two")
    FakeMessage.outbox.clear()
    await B.cmd_flee(client, FakeMessage("/flee", uid=222, name="Two", chat_id=-100613))
    check("gap flee lobby", any("nikal gaya" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_runinfo(client, FakeMessage("/runinfo", uid=111, name="Tester", chat_id=-100613))
    check("gap runinfo", any("Wordchain run info" in t for _, t in FakeMessage.outbox))
    B.set_game(-100613, None)
    # wordgrid: /new alias + /gridtop
    FakeMessage.outbox.clear()
    await B.cmd_wordgrid(client, FakeMessage("/new", uid=111, name="Tester", chat_id=-100614))
    check("gap new is wordgrid", B.game_state(-100614) is not None
          and B.game_state(-100614).get("kind") == "wordgrid")
    B.set_game(-100614, None)
    B.get_user(111)["grid_points"] = 15
    B.get_user(222)["grid_points"] = 7
    FakeMessage.outbox.clear()
    await B.cmd_gridtop(client, FakeMessage("/gridtop", uid=111, name="Tester", chat_id=-100614))
    check("gap gridtop", any("Word Grid Top" in t and "15" in t for _, t in FakeMessage.outbox))
    # /revealgrid + /checkgrid need an active grid
    await B.cmd_wordgrid(client, FakeMessage("/wordgrid", uid=111, name="Tester", chat_id=-100615))
    FakeMessage.outbox.clear()
    await B.cmd_revealgrid(client, FakeMessage("/revealgrid", uid=_owner, name="Sanji", chat_id=-100615))
    check("gap revealgrid", any("Grid reveal" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_checkgrid(client, FakeMessage("/checkgrid", uid=_owner, name="Sanji", chat_id=-100615))
    check("gap checkgrid", any("status" in t for _, t in FakeMessage.outbox))
    B.set_game(-100615, None)
    # mafia /profile
    FakeMessage.outbox.clear()
    await B.cmd_profile(client, FakeMessage("/profile", uid=111, name="Tester", chat_id=-100616))
    check("gap profile", any("Profile" in t and "Coins" in t for _, t in FakeMessage.outbox))
    # mimi: alive/vault/shop/inv/guide/free
    FakeMessage.outbox.clear()
    await B.cmd_alive(client, FakeMessage("/alive", uid=111, name="Tester", chat_id=-100617))
    check("gap alive", any("alive" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_vault(client, FakeMessage("/vault", uid=111, name="Tester", chat_id=-100617))
    check("gap vault", any("Vault" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_shop(client, FakeMessage("/shop", uid=111, name="Tester", chat_id=-100617))
    check("gap shop", any("Shop" in t and "Rampage" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_inv(client, FakeMessage("/inv", uid=111, name="Tester", chat_id=-100617))
    check("gap inv", any("Inventory" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_guide(client, FakeMessage("/guide", uid=111, name="Tester", chat_id=-100617))
    check("gap guide", any("Guide" in t for _, t in FakeMessage.outbox))
    # gift codes: gencode -> redeem -> redeem again -> cinfo -> delcode
    FakeMessage.outbox.clear()
    await B.cmd_gencode(client, FakeMessage("/gencode 5000", uid=_owner, name="Sanji", chat_id=-100618))
    _code = None
    for _, t in FakeMessage.outbox:
        import re as _re
        _m = _re.search(r"CHUL-[A-Z0-9]{6}", t)
        if _m:
            _code = _m.group(0)
    check("gap gencode", _code is not None, str(FakeMessage.outbox))
    _before = B.get_user(222)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage(f"/redeem {_code}", uid=222, name="Two", chat_id=-100618))
    check("gap redeem", B.get_user(222)["coins"] == _before + 5000
          and any("coins mile" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage(f"/redeem {_code}", uid=222, name="Two", chat_id=-100618))
    check("gap redeem once", any("pehle hi redeem" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_cinfo(client, FakeMessage(f"/cinfo {_code}", uid=_owner, name="Sanji", chat_id=-100618))
    check("gap cinfo", any("uses: 1/1" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_delcode(client, FakeMessage(f"/delcode {_code}", uid=_owner, name="Sanji", chat_id=-100618))
    check("gap delcode", _code not in B.DATA.get("gift_codes", {}))
    # /free + cooldown
    B.get_user(333)["last_free"] = 0
    FakeMessage.outbox.clear()
    await B.cmd_free(client, FakeMessage("/free", uid=333, name="Free", chat_id=-100619))
    check("gap free", any("+500 free coins" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_free(client, FakeMessage("/free", uid=333, name="Free", chat_id=-100619))
    check("gap free cooldown", any("cooldown" in t for _, t in FakeMessage.outbox))
    # +hug via group text handler (reply-based)
    _target_msg = FakeMessage("hello", uid=222, name="Two", chat_id=-100620)
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("+hug", uid=111, name="Tester", chat_id=-100620, reply_to=_target_msg))
    check("gap plus hug", any("hug kiya" in t for _, t in FakeMessage.outbox))
    # aliases: /acc, /wordly, /lb
    FakeMessage.outbox.clear()
    await B.cmd_bal(client, FakeMessage("/acc", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("gap acc alias", any("$" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_jumble(client, FakeMessage("/wordly", uid=111, name="Tester", chat_id=-100621))
    check("gap wordly alias", B.game_state(-100621) is not None
          and B.game_state(-100621).get("kind") == "jumble")
    B.set_game(-100621, None)
    # leaderboard buttons
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_toprich(client, FakeMessage("/leaderboard", uid=111, name="Tester", chat_id=-100622))
    _lb_kb = FakeMessage.outbox_full[-1][2].get("reply_markup")
    check("gap leaderboard buttons", _lb_kb is not None and "lb:chess" in _cbs_of(_lb_kb),
          str(_cbs_of(_lb_kb)))
    FakeMessage.edits.clear()
    _lbq = FakeCallbackQuery("lb:chess", uid=111, name="Tester",
                             message=FakeMessage("x", uid=111, chat_id=-100622))
    await B.leaderboard_callbacks(client, _lbq)
    check("gap leaderboard chess top", any("Chess Top" in t for _, t, _ in FakeMessage.edits))
    # /mystats shows today count + group rank
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("hello ji", uid=111, name="Tester", chat_id=-100623))
    await B.group_text_handler(client, FakeMessage("aur batao", uid=111, name="Tester", chat_id=-100623))
    FakeMessage.outbox.clear()
    await B.cmd_mystats(client, FakeMessage("/mystats", uid=111, name="Tester", chat_id=-100623))
    # ================= v2.3.0: chat realism ================================
    # (Sanji: emojis har bar nahi, beech me "hello" dobara nahi, typing
    # dikhe, quote karke reply, reaction de, har 5 min group me baat
    # shuru kare, daizy-style math question, kabhi aisa na lage jaise
    # baat abhi shuru hui hai)
    import re as _re2
    import pyrogram as _pyro
    from pyrogram.enums import ChatAction as _ChatAction
    check("reaction api exists", hasattr(_pyro.Client, "send_reaction")
          and hasattr(_pyro.types.Message, "react"))
    check("typing action enum", hasattr(_pyro.enums.ChatAction, "TYPING"))

    # ---- fewer emojis: most chat lines carry NO emoji at all ----
    _EMOJI_RE = _re2.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")

    def _emoji_count(s):
        return len(_EMOJI_RE.findall(s))

    _all_chat_v23 = (B.CHAT_GREET + B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_LOVE
                     + B.CHAT_ANGRY + B.CHAT_REAL + B.CHAT_CONTINUE)
    _clean = sum(1 for s in _all_chat_v23 if _emoji_count(s) == 0)
    check("fewer emojis most lines clean", _clean >= len(_all_chat_v23) * 0.7,
          f"{_clean}/{len(_all_chat_v23)} clean")
    check("fewer emojis max one per line", all(_emoji_count(s) <= 1 for s in _all_chat_v23),
          str([s for s in _all_chat_v23 if _emoji_count(s) > 1]))
    check("ai system rare emojis", "emojis bahut kam" in B.AI_SYSTEM.lower()
          and "sirf ek emoji" in B.AI_SYSTEM.lower()
          and "do emoji kabhi nahi" in B.AI_SYSTEM.lower())
    check("ai system no re-greet", "never greet them again" in B.AI_SYSTEM.lower())
    # v2.5.8: Sanji — "reply bahut long hai" — the old "3-4 lines is fine"
    # allowance is GONE; the prompt now demands 1-2 lines, max 25-30 words.
    # v2.6.69: group ek line 5-15 words, DM max 2 chhoti lines.
    check("ai system length variety", "5-15 words" in B.AI_SYSTEM
          and "2 chhoti lines" in B.AI_SYSTEM and "25-30 words" not in B.AI_SYSTEM)
    check("chat default longer lines", any(len(s) > 40 for s in B.CHAT_DEFAULT))
    check("continue lines never greet",
          all(not s.startswith(("hiee", "hlooo", "hello", "hii")) for s in B.CHAT_CONTINUE)
          and all(len(s) <= 60 for s in B.CHAT_CONTINUE))

    # ---- no re-greeting mid-conversation ----
    os.environ.pop("OPENROUTER_API_KEY", None)
    B.DATA["toggles"]["ai"] = True
    _nc_uid = 889301
    B.DATA["history"].pop(str(_nc_uid), None)
    B.DATA["memory"].pop(str(_nc_uid), None)
    _first = await B.chat_reply_ai("chulbuli", "Tester", chat_id=_nc_uid, user_id=_nc_uid)
    check("fresh name call greets", _first in B.CHAT_GREET or _first.startswith("hiee Tester")
          or "Tester" in _first, str(_first))
    _second = await B.chat_reply_ai("hii", "Tester", chat_id=_nc_uid, user_id=_nc_uid)
    check("mid-convo no re-greet", _second not in B.CHAT_GREET
          and not _second.startswith(("hiee", "hlooo", "hello", "hii")), str(_second))
    check("mid-convo keeps name", "Tester" in _second, str(_second))
    _third = await B.chat_reply_ai("chulbuli", "Tester", chat_id=_nc_uid, user_id=_nc_uid)
    check("mid-convo name call continues", _third not in B.CHAT_GREET
          and not _third.startswith("hiee"), str(_third))
    B.DATA["memory"][str(_nc_uid)]["last_seen"] = int(time.time()) - 31 * 60
    _after_gap = await B.chat_reply_ai("hii", "Tester", chat_id=_nc_uid, user_id=_nc_uid)
    check("greet again after long gap", _after_gap in B.CHAT_GREET or _after_gap.startswith("hiee")
          or "Tester" in _after_gap, str(_after_gap))
    _newbie = await B.chat_reply_ai("chulbuli", "Newbie", chat_id=_nc_uid, user_id=889302)
    check("new user still greeted", _newbie in B.CHAT_GREET or _newbie.startswith("hiee Newbie")
          or "Newbie" in _newbie, str(_newbie))
    check("ongoing needs history+recent msgs",
          B._conversation_ongoing(None, 111) is False
          and B._conversation_ongoing(_nc_uid, None) is False
          and B._conversation_ongoing(_nc_uid, 889303) is False)

    # ---- typing indicator + reply-to quote + reaction (chat replies only) ----
    class _RecClient:
        """Records chat actions + reactions the bot sends."""

        def __init__(self):
            self.actions = []    # (chat_id, action)
            self.reactions = []  # (chat_id, message_id, emoji)

        async def send_chat_action(self, chat_id, action):
            self.actions.append((chat_id, action))
            return True

        async def send_reaction(self, chat_id, message_id, emoji=""):
            self.reactions.append((chat_id, message_id, emoji))
            return True

        async def get_chat_member(self, chat_id, user_id):
            return FakeChatMember(FakeUser(user_id, "Tester"), "member")

    _sleeps = []
    _real_sleep2 = asyncio.sleep

    async def _rec_sleep(d):
        _sleeps.append(d)
        return None

    asyncio.sleep = _rec_sleep
    try:
        _rc = _RecClient()
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        _m = FakeMessage("chulbuli kaisi ho?", uid=111, name="Tester", chat_id=-100700)
        await B.group_text_handler(_rc, _m)
        check("typing shown before chat reply", len(_rc.actions) >= 1
              and _rc.actions[0][0] == -100700 and _rc.actions[0][1] == _ChatAction.TYPING,
              str(_rc.actions))
        check("typing delay 2-6s", len(_sleeps) >= 1 and all(2.0 <= s <= 6.0 for s in _sleeps),
              str(_sleeps))
        check("chat reply quotes user", len(FakeMessage.outbox_full) == 1
              and FakeMessage.outbox_full[0][2].get("reply_to_message_id") == _m.id,
              str(FakeMessage.outbox_full))
        check("typing delay scales with length", B.typing_delay("x") == 2.0
              and B.typing_delay("x" * 200) == 6.0 and 2.0 < B.typing_delay("x" * 50) < 6.0)
        # reaction: force it on, then force it off
        _real_random = B.random.random
        _react_calls94 = []
        def _fake_react94(method, params):
            _react_calls94.append((method, params))
            return {"ok": True, "result": True}
        _orig_botapi94 = B._botapi_call_sync
        B._botapi_call_sync = _fake_react94
        B.random.random = lambda: 0.0
        B._REACT_LAST.clear()
        _rc2 = _RecClient()
        _m2 = FakeMessage("chulbuli suno na", uid=111, name="Tester", chat_id=-100700)
        await B.group_text_handler(_rc2, _m2)
        _rcalls = [c for c in _react_calls94 if c[0] == "setMessageReaction"]
        check("v2694 reaction Bot API setMessageReaction payload",
              len(_rcalls) == 1 and _rcalls[0][1]["chat_id"] == -100700
              and _rcalls[0][1]["message_id"] == _m2.id
              and _rcalls[0][1]["reaction"][0]["type"] == "emoji"
              and _rcalls[0][1]["reaction"][0]["emoji"] in B.REACT_EMOJIS + ["😭"]
              and len(_rc2.reactions) == 0, str(_react_calls94))
        B.random.random = lambda: 0.99
        B._REACT_LAST.clear()
        _rc3 = _RecClient()
        await B.group_text_handler(_rc3, FakeMessage("chulbuli aur batao", uid=111, name="Tester", chat_id=-100700))
        check("reaction sparing not always",
              len([c for c in _react_calls94 if c[0] == "setMessageReaction"]) == 1)
        B.random.random = _real_random
        B._botapi_call_sync = _orig_botapi94
        # reaction failure must not break the reply

        def _fake_react_fail94(method, params):
            raise RuntimeError("Bot API setMessageReaction HTTP 400: BOT_METHOD_INVALID")
        B._botapi_call_sync = _fake_react_fail94
        _rc4 = _RecClient()
        FakeMessage.outbox.clear()
        B._REACT_LAST.clear()
        _rr = B.random.random; B.random.random = lambda: 0.0
        await B.group_text_handler(_rc4, FakeMessage("chulbuli kya kar rahi ho", uid=111, name="Tester", chat_id=-100700))
        B.random.random = _rr
        B._botapi_call_sync = _orig_botapi94
        check("v2694 reaction failure reply still sent", len(FakeMessage.outbox) == 1)
        # DM chat reply also types + quotes
        _rc_dm = _RecClient()
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        _dm = FakeMessage("hello ji", uid=111, name="Tester", chat_id=111, ctype="private")
        await B.private_text_handler(_rc_dm, _dm)
        check("dm chat reply types + quotes", len(_rc_dm.actions) >= 1
              and len(FakeMessage.outbox_full) == 1
              and FakeMessage.outbox_full[0][2].get("reply_to_message_id") == _dm.id,
              str(FakeMessage.outbox_full))
        # commands stay instant: no typing action
        _rc5 = _RecClient()
        await B.cmd_bal(_rc5, FakeMessage("/bal", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("commands stay instant", len(_rc5.actions) == 0)
    finally:
        asyncio.sleep = _real_sleep2

    # ---- proactive group engagement: selection logic ----
    _now = int(time.time())
    B.DATA.setdefault("recent", {})
    B.DATA["recent"].pop(str(-100710), None)
    B.DATA["chats"].pop(str(-100710), None)
    B.record_recent(-100710, 111, "Tester", "aaj cricket khelte hain kya?", 5001)
    _tgt = B._pick_proactive_target(-100710, _now)
    check("proactive picks recent human msg", _tgt is not None and _tgt.get("u") == 111
          and _tgt.get("m") == 5001, str(_tgt))
    B.DATA["recent"][str(-100710)][-1]["ts"] = _now - 601
    check("proactive skips idle group", B._pick_proactive_target(-100710, _now) is None)
    B.DATA["recent"][str(-100710)][-1]["ts"] = _now - 60
    B._chat_data(-100710)["last_bot_spoke"] = _now - 100
    check("proactive skips after bot spoke", B._pick_proactive_target(-100710, _now) is None)
    B._chat_data(-100710)["last_bot_spoke"] = _now - 2000
    B.DATA["toggles"]["chat"] = False
    check("proactive respects chat off", B._pick_proactive_target(-100710, _now) is None)
    B.DATA["toggles"]["chat"] = True
    B.record_recent(-100710, 222, "Friend", "42", 5002)
    _tgt2 = B._pick_proactive_target(-100710, _now)
    check("proactive skips bare numbers", _tgt2 is not None
          and _tgt2.get("t") == "aaj cricket khelte hain kya?", str(_tgt2))
    check("recent capped at 20", (lambda: [B.record_recent(-100710, 111, "T", f"msg{i}", 6000 + i)
                                           for i in range(25)] and len(B.DATA["recent"][str(-100710)]) == 20)())

    # ---- proactive tick: sends once in an active group, skips idle/DM ----
    # Hermetic: earlier handler tests left other active groups in recent —
    # clear them so only the groups below exist for this tick.
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    B.DATA["recent"] = {}
    B.DATA["recent"][str(-100710)] = [
        {"u": 111, "n": "Tester", "t": "aaj cricket khelte hain kya?", "ts": _now - 30, "m": 5001, "bot": False},
    ]
    B._chat_data(-100710)["last_bot_spoke"] = 0
    B.DATA["recent"][str(-100711)] = [
        {"u": 111, "n": "Tester", "t": "purani baat", "ts": _now - 3600, "m": 6001, "bot": False},
    ]
    B.DATA["recent"][str(111)] = [
        {"u": 111, "n": "Tester", "t": "dm me baat", "ts": _now - 30, "m": 7001, "bot": False},
    ]
    asyncio.sleep = _rec_sleep
    try:
        _sent = await B._proactive_tick(_now)
    finally:
        asyncio.sleep = _real_sleep2
    check("proactive tick sends once", _sent == 1, str(_sent))
    check("proactive reply quotes target",
          any(kw.get("reply_to_message_id") == 5001 for _, _, kw in FakeMessage.outbox_full),
          str(FakeMessage.outbox_full))
    check("proactive skips idle + DM",
          all(cid != -100711 and cid != 111 for cid, _, _ in FakeMessage.outbox_full))
    check("proactive tick shows typing",
          any(c[0] == "chat_action" and c[1] == -100710 for c in FakeApp.calls), str(FakeApp.calls))
    check("proactive marks bot spoke", B._chat_data(-100710).get("last_bot_spoke", 0) > 0)

    # ---- periodic math questions (Daizy-style) ----
    check("math rewards", B.MATH_SINGLE_REWARDS == {"easy": 100, "medium": 250, "hard": 500})
    _mg = -100720
    B.DATA["recent"] = {}
    B.DATA["recent"][str(_mg)] = [
        {"u": 111, "n": "Tester", "t": "bore ho raha hun yaar", "ts": _now - 30, "m": 8001, "bot": False},
    ]
    B._chat_data(_mg)["last_math_post"] = 0
    B._chat_data(_mg)["last_bot_spoke"] = 0
    B._MATH_SINGLE.pop(_mg, None)
    # v2.6.70: auto math chahiye (Sanji) — default ON, auto_challenge
    # OFF hone par bhi poster group pick karega.
    B.DATA.setdefault("toggles", {})["auto_challenge"] = False
    B.DATA["toggles"].pop("auto_math", None)
    check("v2670 math poster on by default, challenge off",
          B._pick_math_group(_now) == _mg)
    B.DATA["toggles"]["auto_math"] = False
    check("v2670 math poster off when auto_math off",
          B._pick_math_group(_now) is None)
    B.DATA["toggles"]["auto_math"] = True
    check("math group picked when active", B._pick_math_group(_now) == _mg)
    B.set_game(_mg, {"kind": "uno", "players": [111]})
    check("math group skipped during game", B._pick_math_group(_now) is None)
    B.set_game(_mg, None)
    B._chat_data(_mg)["last_math_post"] = _now - 100
    check("math group skipped if posted recently", B._pick_math_group(_now) is None)
    B._chat_data(_mg)["last_math_post"] = 0
    FakeMessage.outbox.clear()
    asyncio.sleep = _rec_sleep
    try:
        _posted = await B._math_poster_tick(_now)
    finally:
        asyncio.sleep = _real_sleep2
    check("math poster posts", _posted is True
          and any("math question" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    _ms = B._MATH_SINGLE.get(_mg)
    check("math single state set", _ms is not None and _ms.get("answer") is not None
          and _ms.get("reward") == B.MATH_SINGLE_REWARDS[_ms["difficulty"]], str(_ms))
    _q_text = [t for _, t in FakeMessage.outbox if "math question" in t][0]
    _q_line = [ln for ln in _q_text.split("\n") if "= ?" in ln][0]
    check("math posted question matches answer",
          eval(_q_line.replace("×", "*").replace(" = ?", "")) == _ms["answer"], _q_line)
    check("math posted shows level + reward", _ms["difficulty"] in _q_text
          and f"+{_ms['reward']} coins" in _q_text, _q_text)
    _coins_before = B.get_user(222)["coins"]
    FakeMessage.outbox.clear()
    await B.handle_math_answer(FakeMessage(str(_ms["answer"]), uid=222, name="Friend", chat_id=_mg))
    check("math single correct wins coins", B.get_user(222)["coins"] == _coins_before + _ms["reward"]
          and _mg not in B._MATH_SINGLE and any("sahi jawab" in t for _, t in FakeMessage.outbox),
          str(B.get_user(222)["coins"]))
    B._MATH_SINGLE[_mg] = {"answer": 42, "reward": 250, "difficulty": "medium",
                           "gid": "test-gid", "expires": _now + 300}
    _coins_before2 = B.get_user(222)["coins"]
    FakeMessage.outbox.clear()
    await B.handle_math_answer(FakeMessage("41", uid=222, name="Friend", chat_id=_mg))
    check("math single wrong answer no coins", B.get_user(222)["coins"] == _coins_before2
          and _mg in B._MATH_SINGLE)
    await B.handle_math_answer(FakeMessage("hello", uid=222, name="Friend", chat_id=_mg))
    check("math single non-number ignored", _mg in B._MATH_SINGLE)
    await B._math_single_timeout(_mg, "test-gid", 0)
    check("math single expires quietly", _mg not in B._MATH_SINGLE)
    B._MATH_SINGLE[_mg] = {"answer": 7, "reward": 100, "difficulty": "easy",
                           "gid": "new-gid", "expires": _now + 300}
    await B._math_single_timeout(_mg, "old-gid", 0)
    check("math single stale timeout keeps new", _mg in B._MATH_SINGLE)
    B._MATH_SINGLE.pop(_mg, None)

    # ---- v2.3.1: /play never goes silent on a YouTube bot-check (live bug) ----
    class _BlockedYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            raise Exception("ERROR: [youtube] nYxC9j1BnRw: Sign in to confirm you're not a bot")

    class _FakeYtDlpBlocked:
        YoutubeDL = _BlockedYDL

    _saved_ydl = B._yt_dlp
    B._yt_dlp = _FakeYtDlpBlocked
    try:
        await B.resolve_track("test gaana")
        check("play youtube_blocked classified", False, "resolve_track did not raise")
    except B.MusicError as _e:
        check("play youtube_blocked classified", str(_e) == "youtube_blocked", str(_e))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100501))
    check("play blocked replies honestly", any("youtube" in t and "block" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))

    class _FailYDL(_BlockedYDL):
        def extract_info(self, src, download=False):
            raise Exception("some random yt-dlp failure")

    B._yt_dlp = type("Y", (), {"YoutubeDL": _FailYDL})
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100501))
    check("play generic failure replies", len(FakeMessage.outbox) > 0,
          str([t for _, t in FakeMessage.outbox]))
    B._yt_dlp = _saved_ydl

    # ---- v2.3.2: YouTube anti-bot clients + retry, reload classified ----
    # "The page needs to be reloaded." (live logs 21:39:51/21:40:01/21:40:31)
    # is a YouTube block too, not "song not found".
    check("play blocked marker live errors",
          B._is_youtube_blocked("ERROR: [youtube] nYxC9j1BnRw: Sign in to confirm you're not a bot")
          and B._is_youtube_blocked("ERROR: [youtube] abc123: The page needs to be reloaded.")
          and B._is_youtube_blocked("Sign in to confirm you're not a bot")
          and not B._is_youtube_blocked("some random yt-dlp failure"))

    class _ReloadYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            raise Exception("ERROR: [youtube] abc123: The page needs to be reloaded.")

    _saved_ydl = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _ReloadYDL})
    try:
        await B.resolve_track("test gaana")
        check("play reload classified blocked", False, "resolve_track did not raise")
    except B.MusicError as _e:
        check("play reload classified blocked", str(_e) == "youtube_blocked", str(_e))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100501))
    check("play reload replies honestly", any("youtube" in t and "block" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))

    # first attempt uses the mobile player clients; a YouTube block retries
    # once with the tv/web clients; a generic failure does NOT retry the
    # player clients — but v2.6.21 DOES fall back to SoundCloud once
    # (Sanji: "waha na mile ya error ho to us ko use kare").
    class _RetryYDL:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            if len(type(self).calls) == 1:
                raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")
            return {"title": "Retry Gaana", "webpage_url": "https://youtube.com/watch?v=retry",
                    "url": "https://audio.example/retry.m4a", "duration": 180}

    _RetryYDL.calls.clear()
    B._yt_dlp = type("Y", (), {"YoutubeDL": _RetryYDL})
    _retry_track = await B.resolve_track("retry gaana")
    check("play retry succeeds", _retry_track["title"] == "Retry Gaana", str(_retry_track))
    check("play retry two attempts", len(_RetryYDL.calls) == 2, str(len(_RetryYDL.calls)))
    check("play first attempt cookie-compatible clients",
          _RetryYDL.calls[0].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["web_embedded", "tv_samsung", "web"], str(_RetryYDL.calls[0].get("extractor_args")))
    check("play retry alternate clients",
          _RetryYDL.calls[1].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["mweb", "tv", "web"], str(_RetryYDL.calls[1].get("extractor_args")))

    class _GenericYDL:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            raise Exception("some random yt-dlp failure")

    _GenericYDL.calls.clear()
    B._yt_dlp = type("Y", (), {"YoutubeDL": _GenericYDL})
    try:
        await B.resolve_track("test gaana")
        check("play generic failure raises", False, "resolve_track did not raise")
    except B.MusicError as _e:
        check("play generic failure raises", str(_e).startswith("search failed"), str(_e))
    check("play generic failure no client retry",
          all(c.get("extractor_args", {}).get("youtube", {}).get("player_client")
              == ["web_embedded", "tv_samsung", "web"] for c in _GenericYDL.calls),
          str(_GenericYDL.calls))
    check("play generic failure falls back to soundcloud",
          len(_GenericYDL.calls) == 2, str(len(_GenericYDL.calls)))
    B._yt_dlp = _saved_ydl

    # ---- v2.5.1: YouTube cookies (YTDLP_COOKIES env var) for /play ----
    # Live evidence: player clients alone are NOT enough on Railway's IP
    # (bot-check on two different songs, 2026-11-13 09:24/09:26/09:40).
    # The fix: Sanji's own logged-in YouTube cookies (Netscape export)
    # set as a Railway env var, written once to a 0600 temp file and
    # passed to yt-dlp as `cookiefile` for BOTH search and download.
    _saved_cookies = os.environ.pop("YTDLP_COOKIES", None)
    _cookie_path = B._YT_COOKIE_FILE
    try:
        if os.path.exists(_cookie_path):
            os.remove(_cookie_path)
    except Exception:  # noqa: BLE001
        pass
    check("yt cookies none when unset", B._yt_cookie_file() is None)
    os.environ["YTDLP_COOKIES"] = ("# Netscape HTTP Cookie File\n"
                                   ".youtube.com\tTRUE\t/\tTRUE\t0\tCONSENT\tYES+test\n")
    _got_cookie = B._yt_cookie_file()
    check("yt cookies file written",
          _got_cookie == _cookie_path and os.path.isfile(_got_cookie), str(_got_cookie))
    check("yt cookies file mode 0600",
          (os.stat(_got_cookie).st_mode & 0o777) == 0o600,
          oct(os.stat(_got_cookie).st_mode & 0o777))
    check("yt cookies content kept",
          "CONSENT" in open(_got_cookie, encoding="utf-8").read())
    check("yt cookies second call same file", B._yt_cookie_file() == _cookie_path)

    class _CookieYDL:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            if download:
                # mirror real yt-dlp: write a dummy audio file where
                # outtmpl points, so _music_download_sync finds it.
                path = self.opts["outtmpl"].replace("%(ext)s", "m4a")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as _f:
                    _f.write(b"fake-audio")
                return {"title": "Cookie Gaana", "webpage_url": "https://youtube.com/watch?v=cookie",
                        "url": "https://audio.example/cookie.m4a", "duration": 200,
                        "requested_downloads": [{"filepath": path}]}
            return {"title": "Cookie Gaana", "webpage_url": "https://youtube.com/watch?v=cookie",
                    "url": "https://audio.example/cookie.m4a", "duration": 200}

    _CookieYDL.calls.clear()
    _saved_ydl = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _CookieYDL})
    _cookie_track = await B.resolve_track("cookie gaana")
    check("yt cookies extract passes cookiefile",
          bool(_CookieYDL.calls) and _CookieYDL.calls[0].get("cookiefile") == _cookie_path,
          str(_CookieYDL.calls[0] if _CookieYDL.calls else None))
    check("yt cookies track resolves", _cookie_track["title"] == "Cookie Gaana",
          str(_cookie_track))
    # download path passes the same cookiefile (fake writes a real file)
    _CookieYDL.calls.clear()
    _dl_cookie = B._music_download_sync({"title": "Cookie Gaana",
                                         "url": "https://youtube.com/watch?v=cookie",
                                         "audio": "https://audio.example/cookie.m4a",
                                         "duration": 200})
    check("yt cookies download passes cookiefile",
          bool(_CookieYDL.calls) and _CookieYDL.calls[0].get("cookiefile") == _cookie_path,
          str(_CookieYDL.calls[0] if _CookieYDL.calls else None))
    check("yt cookies download writes file", os.path.isfile(_dl_cookie), str(_dl_cookie))
    B._music_delete_file(_dl_cookie)
    B._yt_dlp = _saved_ydl
    # unset -> no cookiefile anywhere
    os.environ.pop("YTDLP_COOKIES", None)
    try:
        if os.path.exists(_cookie_path):
            os.remove(_cookie_path)
    except Exception:  # noqa: BLE001
        pass
    _CookieYDL.calls.clear()
    B._yt_dlp = type("Y", (), {"YoutubeDL": _CookieYDL})
    await B.resolve_track("no cookie gaana")
    check("yt cookies unset no cookiefile",
          bool(_CookieYDL.calls) and "cookiefile" not in _CookieYDL.calls[0],
          str(_CookieYDL.calls[0] if _CookieYDL.calls else None))
    B._yt_dlp = _saved_ydl
    if _saved_cookies is not None:
        os.environ["YTDLP_COOKIES"] = _saved_cookies

    # ---- v2.5.2: SoundCloud fallback when YouTube bot-checks /play ----
    # Live evidence: YouTube blocks Railway's IP ("Sign in to confirm
    # you're not a bot", two songs, 2026-11-13 09:24/09:26/09:40), while
    # SoundCloud search works (scsearch1 "tum hi ho" -> "Tum Hi Ho Meri
    # Ashiqui Ashiqui 2 2013", verified live from this VM 2026-11-13).
    # Cookies (v2.5.1) stay the primary YouTube fix; the fallback only
    # fires when YouTube is actually blocked.
    class _ScYDL:
        calls = []
        mode = "yt_blocked_sc_ok"  # or "both_blocked" / "yt_ok"

        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            type(self).calls.append(src)
            if src.startswith("scsearch1:"):
                if type(self).mode == "both_blocked":
                    raise Exception("ERROR: [soundcloud] x: Forbidden")
                return {"title": "SC Gaana",
                        "webpage_url": "https://soundcloud.com/test/sc-gaana",
                        "url": "https://audio.example/sc.m4a", "duration": 210}
            if src.startswith("https://soundcloud.com/"):
                return {"title": "SC Link Gaana",
                        "webpage_url": src,
                        "url": "https://audio.example/sclink.m4a", "duration": 190}
            if type(self).mode == "yt_ok":
                return {"title": "YT Gaana", "webpage_url": "https://youtube.com/watch?v=ytok",
                        "url": "https://audio.example/yt.m4a", "duration": 200}
            raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    _saved_ydl = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _ScYDL})
    _ScYDL.calls.clear()
    _ScYDL.mode = "yt_blocked_sc_ok"
    _sc_track = await B.resolve_track("sc test gaana")
    check("sc fallback track source", _sc_track.get("source") == "soundcloud", str(_sc_track))
    check("sc fallback track title", _sc_track["title"] == "SC Gaana", str(_sc_track))
    check("sc fallback tried youtube first",
          any(c.startswith("ytsearch1:") for c in _ScYDL.calls), str(_ScYDL.calls))
    check("sc fallback tried soundcloud",
          any(c.startswith("scsearch1:") for c in _ScYDL.calls), str(_ScYDL.calls))
    _ScYDL.calls.clear()
    _ScYDL.mode = "yt_ok"
    _yt_track = await B.resolve_track("yt test gaana")
    check("sc fallback youtube wins", _yt_track.get("source") == "youtube", str(_yt_track))
    check("sc fallback no soundcloud when youtube works",
          not any(c.startswith("scsearch1:") for c in _ScYDL.calls), str(_ScYDL.calls))
    _ScYDL.calls.clear()
    _ScYDL.mode = "both_blocked"
    try:
        await B.resolve_track("nope gaana")
        check("sc fallback both blocked raises", False)
    except B.MusicError as _e:
        check("sc fallback both blocked raises", str(_e) == "youtube_blocked", str(_e))
    _ScYDL.mode = "yt_blocked_sc_ok"
    _link_track = await B.resolve_track("https://soundcloud.com/test/sc-gaana")
    check("sc fallback direct link", _link_track.get("source") == "soundcloud"
          and _link_track["title"] == "SC Link Gaana", str(_link_track))
    # /play with the fallback: no blocked reply, track found instead
    _real_session_sc = B.ASSISTANT_SESSION
    _real_factory_sc = B._GroupCallFactory
    B.ASSISTANT_SESSION = ""
    B._GroupCallFactory = None
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/play sc test gaana", uid=111, name="Tester", chat_id=-100501))
    check("sc fallback play finds track",
          any("mil gaya" in t for _, t in FakeMessage.outbox)
          and not any("block kar diya" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    B.ASSISTANT_SESSION = _real_session_sc
    B._GroupCallFactory = _real_factory_sc
    B._yt_dlp = _saved_ydl
    # player card names the SoundCloud source honestly
    B.MUSIC.clear()
    B.music_state(-100501)["current"] = {"title": "SC Gaana", "duration": 210,
                                         "source": "soundcloud", "by": "Tester"}
    check("sc fallback player names source",
          "SoundCloud se" in B.music_player_text(-100501), B.music_player_text(-100501))
    B.music_state(-100501)["current"] = {"title": "YT Gaana", "duration": 200,
                                         "source": "youtube", "by": "Tester"}
    check("sc fallback player youtube no note",
          "SoundCloud" not in B.music_player_text(-100501), B.music_player_text(-100501))
    B.MUSIC.clear()

    # ---- v2.5.3: layer-158 group-call bridge patch (the /play silence) ----
    # Live evidence (Railway logs, /play 2026-11-13 12:08 IST): the song
    # downloaded 100% (7.61 MiB) and the assistant joined the VC, but 1s
    # later pytgcalls 2.1.0 crashed in its own bridge:
    #   GroupCallWrapper(update.call.id, update.call.params)
    #   AttributeError: 'GroupCall' object has no attribute 'params'
    # and no audio ever started; the assistant left ~10s later. Verified:
    # Pyrogram 2.0.106 (layer 158) raw GroupCall has NO params slot, and
    # the RTC join payload now arrives as UpdateGroupCallConnection.
    # The patch mirrors pytgcalls' own Telethon handler (placeholder ids
    # fed to the same group_call_update_callback).
    import types as _modtypes
    from pyrogram import ContinuePropagation as _ContinuePropagation
    from pyrogram.raw import types as _RT

    class _FakeGCWrapper:
        def __init__(self, call_id, params):
            self.id = call_id
            self.params = params

    class _FakeGCDiscardedWrapper:
        pass

    class _FakeUpdateGCWrapper:
        def __init__(self, chat_id, call):
            self.chat_id = chat_id
            self.call = call

    class _FakePyrogramBridge:
        """The REAL pytgcalls 2.1.0 _process_update, verbatim from the
        wheel — including the update.call.params crash on layer 158."""
        def __init__(self):
            self.group_call = None
            self.callbacks = []
            self._update_to_handler = {
                _RT.UpdateGroupCallParticipants: self._process_group_call_participants_update,
                _RT.UpdateGroupCall: self._process_group_call_update,
            }

        async def _cb(self, wrapped):
            self.callbacks.append(wrapped)

        group_call_update_callback = _cb

        async def _process_group_call_participants_update(self, update):
            return None

        async def _process_group_call_update(self, update):
            if isinstance(update.call, _RT.GroupCallDiscarded):
                call = _FakeGCDiscardedWrapper()
            else:
                call = _FakeGCWrapper(update.call.id, update.call.params)
            wrapped = _FakeUpdateGCWrapper(update.chat_id, call)
            await self.group_call_update_callback(wrapped)

        async def _process_update(self, _, update, users, chats):
            if type(update) not in self._update_to_handler.keys():
                raise _ContinuePropagation
            if not self.group_call or not update.call or update.call.id != self.group_call.id:
                raise _ContinuePropagation
            self.group_call = update.call
            await self._update_to_handler[type(update)](update)

    _stub_pytg = _modtypes.ModuleType("pytgcalls")
    _stub_mtproto = _modtypes.ModuleType("pytgcalls.mtproto")
    _stub_bridge_mod = _modtypes.ModuleType("pytgcalls.mtproto.pyrogram_bridge")
    _stub_bridge_mod.PyrogramBridge = _FakePyrogramBridge
    _stub_data = _modtypes.ModuleType("pytgcalls.mtproto.data")
    _stub_data.GroupCallWrapper = _FakeGCWrapper
    _stub_data.GroupCallDiscardedWrapper = _FakeGCDiscardedWrapper
    _stub_data_update = _modtypes.ModuleType("pytgcalls.mtproto.data.update")
    _stub_data_update.UpdateGroupCallWrapper = _FakeUpdateGCWrapper
    _stub_names = ("pytgcalls", "pytgcalls.mtproto",
                   "pytgcalls.mtproto.pyrogram_bridge",
                   "pytgcalls.mtproto.data", "pytgcalls.mtproto.data.update")
    _saved_sysmods = {k: sys.modules.get(k) for k in _stub_names}
    sys.modules["pytgcalls"] = _stub_pytg
    sys.modules["pytgcalls.mtproto"] = _stub_mtproto
    sys.modules["pytgcalls.mtproto.pyrogram_bridge"] = _stub_bridge_mod
    sys.modules["pytgcalls.mtproto.data"] = _stub_data
    sys.modules["pytgcalls.mtproto.data.update"] = _stub_data_update
    B._BRIDGE_LAYER158_PATCHED = False
    _bridge = _FakePyrogramBridge()
    _bridge.group_call = type("G", (), {"id": 123})()
    _raw_call = _RT.GroupCall(id=123, access_hash=456, participants_count=2,
                              unmuted_video_limit=2, version=1)
    _upd = _RT.UpdateGroupCall(chat_id=-100501, call=_raw_call)
    # (a) the live crash, reproduced on the REAL raw types
    try:
        await _bridge._process_update(None, _upd, [], [])
        check("bridge patch repro crash", False)
    except AttributeError as _e:
        check("bridge patch repro crash", "params" in str(_e), str(_e))
    # (b) the patch applies and the same update now flows through
    check("bridge patch applies", B._music_apply_group_call_bridge_patch() is True)
    check("bridge patch flag set", B._BRIDGE_LAYER158_PATCHED is True)
    _bridge.callbacks.clear()
    await _bridge._process_update(None, _upd, [], [])
    check("bridge patch updategroupcall no crash",
          len(_bridge.callbacks) == 1
          and _bridge.callbacks[0].call.id == 123
          and _bridge.callbacks[0].call.params is None, str(_bridge.callbacks))
    check("bridge patch updates group_call", _bridge.group_call is _raw_call)
    # (c) the join payload arrives as UpdateGroupCallConnection
    _bridge.callbacks.clear()
    _conn = _RT.UpdateGroupCallConnection(
        params=_RT.DataJSON(data='{"ufrag":"abc","pwd":"xyz"}'))
    await _bridge._process_update(None, _conn, [], [])
    check("bridge patch connection payload",
          len(_bridge.callbacks) == 1
          and _bridge.callbacks[0].call.params.data == '{"ufrag":"abc","pwd":"xyz"}',
          str(_bridge.callbacks))
    # (d) connection update with no active call is ignored, not a crash
    _bridge2 = _FakePyrogramBridge()
    _bridge2.group_call = None
    try:
        await _bridge2._process_update(None, _conn, [], [])
        check("bridge patch connection no call ignored", False)
    except _ContinuePropagation:
        check("bridge patch connection no call ignored", True)
    # (e) discarded call maps to the discarded wrapper
    _bridge.callbacks.clear()
    _disc = _RT.GroupCallDiscarded(id=123, access_hash=456, duration=60)
    await _bridge._process_update(
        None, _RT.UpdateGroupCall(chat_id=-100501, call=_disc), [], [])
    check("bridge patch discarded",
          len(_bridge.callbacks) == 1
          and isinstance(_bridge.callbacks[0].call, _FakeGCDiscardedWrapper))
    # (f) update for another call id is ignored
    _other = _RT.GroupCall(id=999, access_hash=1, participants_count=1,
                           unmuted_video_limit=1, version=1)
    try:
        await _bridge._process_update(
            None, _RT.UpdateGroupCall(chat_id=-100501, call=_other), [], [])
        check("bridge patch wrong call ignored", False)
    except _ContinuePropagation:
        check("bridge patch wrong call ignored", True)
    # (g) unrelated updates still delegate to the original handler
    try:
        await _bridge._process_update(None, object(), [], [])
        check("bridge patch delegates unknown", False)
    except _ContinuePropagation:
        check("bridge patch delegates unknown", True)
    # (h) applying twice does not double-wrap the handler
    _first_patched = _FakePyrogramBridge._process_update
    check("bridge patch idempotent",
          B._music_apply_group_call_bridge_patch() is True
          and _FakePyrogramBridge._process_update is _first_patched)
    # (i) the assistant startup actually applies the patch
    _src253 = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    check("bridge patch wired into ensure_assistant",
          _src253.count("_music_apply_group_call_bridge_patch()") >= 2)
    # restore: stub modules out, flag off (real pytgcalls is not installed
    # in this venv, so nothing else in the suite depends on the stub)
    for _k in _stub_names:
        if _saved_sysmods[_k] is None:
            sys.modules.pop(_k, None)
        else:
            sys.modules[_k] = _saved_sysmods[_k]
    B._BRIDGE_LAYER158_PATCHED = False

    # ---- v2.5.4: transcode downloads to raw PCM for tgcalls ----
    # Root cause (Railway logs 2026-11-13 12:31 IST + local repro with
    # the bot's exact yt-dlp options): with the web_embedded/tv_samsung/web player
    # clients, "bestaudio/best" has NO audio-only format (YouTube's SABR
    # experiment hides them), so yt-dlp falls back to "best" = format 18,
    # an MP4 VIDEO file (h264 + AAC, 4.40 MiB for Mortals, 7.61 MiB for
    # Pal Pal). tgcalls 2.0.0 cannot play that container — it emits a
    # high-pitched screech and signals playout-ended after ~10s, so the
    # queue empties and the assistant leaves ("queue khatam" — confirmed
    # by Sanji 12:37 IST). The v2.5.3 patch is proven live (its log line
    # appears 12:31:26, no traceback since), so the remaining failure is
    # purely the file format. Fix: transcode to raw PCM s16le 48 kHz
    # stereo with the bundled ffmpeg before handing the file to
    # GroupCallFile. Tests use the REAL imageio-ffmpeg binary.
    _ffmpeg_exe = B.music_ffmpeg_setup()
    check("v254 ffmpeg present", bool(_ffmpeg_exe), str(_ffmpeg_exe))
    _tone_dir = tempfile.mkdtemp(prefix="chulbuli-tone-")
    _tone_path = os.path.join(_tone_dir, "tone.wav")
    # WAV at 48 kHz on purpose: sample-exact, so the transcoded .raw is
    # exactly 1s x 48000 x 2ch x s16 (AAC would add priming samples).
    subprocess.run([_ffmpeg_exe, "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:sample_rate=48000:duration=1",
                    "-c:a", "pcm_s16le", _tone_path], check=True, timeout=60)
    check("v254 tone generated", os.path.isfile(_tone_path)
          and os.path.getsize(_tone_path) > 0)
    # (a) a real 1s tone transcodes to exactly 1s of raw PCM
    _raw = B._music_transcode_to_raw(_tone_path)
    check("v254 transcode raw path",
          _raw is not None and _raw.endswith(".raw"), str(_raw))
    check("v254 transcode raw size",
          _raw is not None and os.path.isfile(_raw)
          and os.path.getsize(_raw) == 48000 * 2 * 2,  # 1s x 48k x 2ch x s16
          str(os.path.getsize(_raw)) if _raw and os.path.isfile(_raw) else "no file")
    if _raw:
        B._music_delete_file(_raw)
    # (b) garbage bytes fail the transcode cleanly (None, no .raw left)
    _junk_path = os.path.join(_tone_dir, "junk.m4a")
    with open(_junk_path, "wb") as _jf:
        _jf.write(b"fake-audio")
    check("v254 transcode junk returns none",
          B._music_transcode_to_raw(_junk_path) is None)
    check("v254 transcode junk no raw left",
          not os.path.exists(os.path.splitext(_junk_path)[0] + ".raw"))
    # (c) no ffmpeg at all -> None (caller keeps the original file)
    _real_ffmpeg_setup = B.music_ffmpeg_setup
    B.music_ffmpeg_setup = lambda: None
    check("v254 transcode no ffmpeg returns none",
          B._music_transcode_to_raw(_tone_path) is None)
    B.music_ffmpeg_setup = _real_ffmpeg_setup
    # (d) download of a real audio file returns the .raw, container gone
    class _ToneYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            _p = self.opts["outtmpl"].replace("%(ext)s", "m4a")
            os.makedirs(os.path.dirname(_p), exist_ok=True)
            shutil.copyfile(_tone_path, _p)
            return {"title": "Tone Gaana",
                    "webpage_url": "https://youtube.com/watch?v=tone",
                    "url": "https://audio.example/tone.m4a", "duration": 1,
                    "requested_downloads": [{"filepath": _p}]}

    _saved_ydl254 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _ToneYDL})
    _dl_raw = B._music_download_sync({"title": "Tone Gaana",
                                      "url": "https://youtube.com/watch?v=tone",
                                      "audio": "https://audio.example/tone.m4a",
                                      "duration": 1})
    check("v254 download returns raw",
          _dl_raw.endswith(".raw") and os.path.isfile(_dl_raw)
          and os.path.getsize(_dl_raw) == 48000 * 2 * 2, str(_dl_raw))
    _raw_stem = os.path.splitext(os.path.basename(_dl_raw))[0]
    check("v254 download container deleted",
          not os.path.exists(os.path.join(B._MUSIC_TMPDIR, _raw_stem + ".m4a")),
          str(os.listdir(B._MUSIC_TMPDIR)))
    B._music_delete_file(_dl_raw)
    # (e) download of undecodable bytes falls back to the original file
    B._yt_dlp = _FakeYtDlp
    _dl_orig = B._music_download_sync({"title": "Test Gaana",
                                       "url": "https://youtube.com/watch?v=test",
                                       "audio": "https://audio.example/test.m4a",
                                       "duration": 200})
    check("v254 download fallback keeps original",
          not _dl_orig.endswith(".raw") and os.path.isfile(_dl_orig), str(_dl_orig))
    B._music_delete_file(_dl_orig)
    B._yt_dlp = _saved_ydl254
    shutil.rmtree(_tone_dir, ignore_errors=True)
    # (f) the download path is wired to the transcode helper
    check("v254 download wired to transcode",
          "_music_transcode_to_raw(path)" in _src253
          and "def _music_transcode_to_raw" in _src253)

    # ---- v2.5.5: per-user playlists + autoplay ----
    # Sanji's order 2026-11-13 12:46 IST (right after /play started
    # working): a ➕ button on the player card adds the song to the
    # tapper's own playlist, /playlist lists it with play buttons, and
    # autoplay keeps playing from the requester's playlist when the
    # queue ends. No fake recommendations — autoplay only ever plays
    # from a real playlist the user built.
    def _pl_track(n):
        return {"title": f"PL Gaana {n}",
                "url": f"https://youtube.com/watch?v=pl{n}",
                "audio": f"https://audio.example/pl{n}.m4a",
                "duration": 200 + n, "source": "youtube"}

    # (a) add / dup / per-user isolation (no shared-list trap)
    check("playlist add", B.playlist_add(777001, _pl_track(1)) == "added")
    check("playlist dup", B.playlist_add(777001, _pl_track(1)) == "dup")
    check("playlist isolation",
          len(B.user_playlist(777001)) == 1 and B.user_playlist(777002) == [])
    check("playlist persisted in user",
          B.get_user(777001).get("playlist") == B.user_playlist(777001))
    # (b) cap at 50
    for _n in range(2, 52):
        B.playlist_add(777009, _pl_track(_n))
    check("playlist cap 50", len(B.user_playlist(777009)) == 50)
    check("playlist full", B.playlist_add(777009, _pl_track(99)) == "full")
    # (c) /playlist list: titles + play/remove/clear buttons
    B.playlist_add(777002, _pl_track(1))
    B.playlist_add(777002, _pl_track(2))
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_music(client, FakeMessage("/playlist", uid=777002, name="Tester", chat_id=-100505))
    _pl_text = FakeMessage.outbox[-1][1] if FakeMessage.outbox else ""
    check("playlist list shows songs",
          "PL Gaana 1" in _pl_text and "PL Gaana 2" in _pl_text, _pl_text)
    _pl_markup = FakeMessage.outbox_full[-1][2].get("reply_markup") if FakeMessage.outbox_full else None
    _pl_datas = [b.callback_data for _row in (_pl_markup.inline_keyboard if _pl_markup else [])
                 for b in _row]
    # v2.6.17 — one ▶️ button per song (no per-song ❌: 50 songs x 2 + clear
    # would exceed Telegram's 100-button limit); delete is clear-all only.
    check("playlist list buttons",
          "mus:plplay:0" in _pl_datas and "mus:plplay:1" in _pl_datas
          and "mus:plclear" in _pl_datas
          and not any(d.startswith("mus:pldel") for d in _pl_datas),
          str(_pl_datas))
    # (d) /playlist empty -> khaali
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/playlist", uid=777005, name="Tester", chat_id=-100505))
    check("playlist empty", any("khaali" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    # (e) mocked assistant for the play paths (same fakes as the music test)
    _real_factory255 = B._GroupCallFactory
    _real_mkc255 = B._music_make_client
    _real_session255 = B.ASSISTANT_SESSION
    _real_ydl255 = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    FakeMessage.outbox.clear()
    # (f) /playlist 2 plays the 2nd song
    await B.cmd_music(client, FakeMessage("/playlist 2", uid=777002, name="Tester", chat_id=-100505))
    check("playlist play by number",
          B.music_state(-100505).get("playing") is True
          and B.music_state(-100505)["current"]["title"] == "PL Gaana 2",
          str(B.music_state(-100505).get("current")))
    check("playlist play sets by", B.music_state(-100505)["current"]["by_id"] == 777002)
    # (g) /playlist 99 -> honest reply, nothing changes
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/playlist 99", uid=777002, name="Tester", chat_id=-100505))
    check("playlist bad number",
          any("itna gaana nahi" in t for _, t in FakeMessage.outbox))
    # (h) ➕ button adds the playing song to the TAPPER's playlist (not the requester's)
    _st506 = B.music_state(-100506)
    _st506["current"] = dict(_pl_track(3), by="Tester", by_id=777002)
    _st506["playing"] = True
    FakeMessage.outbox.clear()
    await B.music_callbacks(client, FakeCallbackQuery(
        "mus:addpl", uid=777003, name="Tapper",
        message=FakeMessage("player", uid=111, name="Tester", chat_id=-100506)))
    check("playlist addpl adds to tapper",
          any(t["url"].endswith("pl3") for t in B.user_playlist(777003))
          and any("playlist me add" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    FakeMessage.outbox.clear()
    await B.music_callbacks(client, FakeCallbackQuery(
        "mus:addpl", uid=777003, name="Tapper",
        message=FakeMessage("player", uid=111, name="Tester", chat_id=-100506)))
    check("playlist addpl dup",
          any("pehle se" in t for _, t in FakeMessage.outbox))
    # (i) ▶️ button on a /playlist row plays that song
    FakeMessage.outbox.clear()
    await B.music_callbacks(client, FakeCallbackQuery(
        "mus:plplay:0", uid=777002, name="Tester",
        message=FakeMessage("/playlist", uid=777002, name="Tester", chat_id=-100505)))
    check("playlist button plays",
          B.music_state(-100505)["current"]["title"] == "PL Gaana 1"
          or any("queue me add" in t for _, t in FakeMessage.outbox),
          str(B.music_state(-100505).get("current")))
    # (j) v2.6.17 — per-song ❌ REMOVED (see (c) above): /playlist now
    # shows one ▶️ button per song, and delete is clear-all only, so
    # there is no mus:pldel callback left to test.
    # (k) autoplay: queue empty -> next song from the requester's playlist
    B.playlist_add(777004, _pl_track(1))
    B.playlist_add(777004, _pl_track(2))
    _st507 = B.music_state(-100507)
    _st507["current"] = dict(_pl_track(1), by="Tester", by_id=777004)
    _st507["playing"] = True
    _st507["queue"] = []
    await B._music_play_next(-100507)
    check("autoplay picks next from playlist",
          B.music_state(-100507).get("current", {}).get("title") == "PL Gaana 2"
          and B.music_state(-100507).get("playing") is True,
          str(B.music_state(-100507).get("current")))
    check("autoplay marks track",
          B.music_state(-100507).get("current", {}).get("autoplay") is True
          and "autoplay" in B.music_player_text(-100507),
          B.music_player_text(-100507))
    check("queue text shows autoplay on", "autoplay ON" in B.music_queue_text(-100507))
    # (l) autoplay OFF -> queue empty leaves like before
    _st507["autoplay"] = False
    _st507["current"] = dict(_pl_track(2), by="Tester", by_id=777004)
    _st507["playing"] = True
    _st507["queue"] = []
    await B._music_play_next(-100507)
    check("autoplay off leaves",
          B.music_state(-100507).get("playing") is False
          and B.music_state(-100507).get("current") is None)
    # (m) autoplay with an empty playlist also leaves
    _st507["autoplay"] = True
    _st507["current"] = dict(_pl_track(1), by="Tester", by_id=777005)
    _st507["playing"] = True
    _st507["queue"] = []
    await B._music_play_next(-100507)
    check("autoplay empty playlist leaves",
          B.music_state(-100507).get("playing") is False)
    # (n) /autoplay toggles the per-chat flag
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/autoplay", uid=111, name="Tester", chat_id=-100507))
    check("autoplay toggle off",
          B.music_state(-100507).get("autoplay") is False
          and any("OFF" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/autoplay", uid=111, name="Tester", chat_id=-100507))
    check("autoplay toggle on",
          B.music_state(-100507).get("autoplay") is True
          and any("ON" in t for _, t in FakeMessage.outbox))
    # (o) /playlist clear empties it
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/playlist clear", uid=777002, name="Tester", chat_id=-100505))
    check("playlist clear command",
          B.user_playlist(777002) == []
          and any("saaf" in t for _, t in FakeMessage.outbox))
    # (p) stop the test playback + restore the music fakes
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/stop", uid=111, name="Tester", chat_id=-100505))
    B._yt_dlp = _real_ydl255
    B._GroupCallFactory = _real_factory255
    B._music_make_client = _real_mkc255
    B.ASSISTANT_SESSION = _real_session255
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()
    check("playlist enqueue shared helper",
          _src253.count("_music_enqueue_track(message.chat.id, track, message)") >= 2)
    # tidy up the test users so data.json does not keep them
    for _tuid in ("777001", "777002", "777003", "777004", "777005", "777009"):
        B.DATA["users"].pop(_tuid, None)
    B.save_data()

    # ---- v2.5.6: bigger AI models + reply filter + SC download fallback ----
    # Sanji 2026-11-13 ~14:00 IST showed Chulbuli rambling and losing
    # track mid-sentence, and the YouTube block error coming back on
    # /play. Two root causes: (1) the AI list tried a 1.7B model FIRST
    # and accepted its first non-empty reply; (2) resolve_track falls
    # back to SoundCloud only when the SEARCH is blocked — a download
    # blocked after a successful search just died with the error.
    _live_free_256 = {
        "google/gemma-4-26b-a4b-it:free", "google/gemma-4-31b-it:free",
        "liquid/lfm-3-1.7b:free", "meta/muse-ember-1.1:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-super-vl:free", "openrouter/free",
        "recursive/flint-v1.1:free", "scaledown/toolcall:free",
        "z-ai/glm-5.3:free",
        "~recursive/flint-latest:free"}
    check("ai big model first", B.AI_MODELS[0] == "google/gemma-4-31b-it:free"
          and B.AI_MODELS[1] == "google/gemma-4-26b-a4b-it:free",
          str(B.AI_MODELS[:3]))
    check("ai tiny empty models gone v2699",
          "liquid/lfm-3-1.7b:free" not in B.AI_MODELS)
    check("ai models all live-free",
          all(m in _live_free_256 for m in B.AI_MODELS), str(B.AI_MODELS))
    check("ai no lyria music models",
          not any("lyria" in m for m in B.AI_MODELS))
    check("ai models unique", len(B.AI_MODELS) == len(set(B.AI_MODELS)))
    check("ai system bans echo/confusion",
          "NEVER repeat back" in B.AI_SYSTEM and "do NOT say you are confused" in B.AI_SYSTEM)
    # (b) the reply filter rejects exactly the failures Sanji saw
    check("ai filter ok normal",
          B._ai_reply_ok("hiee yaar, kya kar rahe ho", "kya kar rahe ho"))
    check("ai filter ok hinglish",
          B._ai_reply_ok("hehe acha, aur batao na", "aur batao"))
    # v2.6.47 (live bug, Dec 11): a plain greeting must pass the gate —
    # the logged bot-maker rejection was "Hello! How can I assist you
    # today? 😊" and Chulbuli's was a friendly self-introduction.
    check("ai filter ok greeting",
          B._ai_reply_ok("Hello! How can I assist you today? 😊", "hi"))
    check("ai filter ok greeting self-intro group",
          B._ai_reply_ok("hello there! welcome to our friendly chat! i'm chulbuli, your friendly chat buddy 🙂",
                         "hi", "group"))
    check("ai filter rejects empty", not B._ai_reply_ok("", "hello"))
    check("ai filter rejects short", not B._ai_reply_ok("hi", "hello"))
    check("ai filter rejects ai admission",
          not B._ai_reply_ok("As an AI language model, I cannot do that", "tum ai ho?"))
    check("ai filter rejects confusion",
          not B._ai_reply_ok("Mmm, okay, wait no — I'm getting confused now. What were we talking about?", "kya baat hai"))
    check("ai filter rejects echo",
          not B._ai_reply_ok("Sanjiji: Ik to ye samajh me nahi aata", "Ik to ye samajh me nahi aata"))
    check("ai filter rejects verbatim",
          not B._ai_reply_ok("Ik to ye samajh me nahi aata", "Ik to ye samajh me nahi aata"))
    check("ai filter rejects repeat",
          not B._ai_reply_ok("hehe\nhehe\nhehe", "kya hua"))
    check("ai filter rejects mmm start",
          not B._ai_reply_ok("Mmm, okay, so like...", "batao"))
    # (c) history + final message carry NO "Name: " prefix any more
    _real_ai_post = B._ai_post
    _captured_msgs = []
    B._ai_post = lambda provider, model, messages: (_captured_msgs.append(messages), None)[1]
    _saved_key = os.environ.get("OPENROUTER_API_KEY")
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey256"
    B.DATA.setdefault("history", {})["-100123"] = [
        {"u": "Sanjiji", "t": "Ik to ye samajh me nahi aata", "c": 0},
        {"u": "", "t": "hehe acha", "c": 1}]
    _ai_out = await B.ai_chat_reply("Ik to ye samajh me nahi aata", "Sanjiji", -100123, 111)
    check("ai no key needed path returns none", _ai_out is None)
    _sent = _captured_msgs[0] if _captured_msgs else []
    _non_system = [m for m in _sent if m.get("role") != "system"]
    check("ai history has no name prefix",
          all("Sanjiji:" not in (m.get("content") or "") for m in _non_system),
          str(_non_system))
    check("ai final message is plain text",
          _non_system and _non_system[-1].get("content") == "Ik to ye samajh me nahi aata",
          str(_non_system[-1] if _non_system else None))
    B._ai_post = _real_ai_post
    if _saved_key is None:
        os.environ.pop("OPENROUTER_API_KEY", None)
    else:
        os.environ["OPENROUTER_API_KEY"] = _saved_key
    B.DATA.get("history", {}).pop("-100123", None)
    # (d) SoundCloud download fallback: unit + live play_next integration
    _real_extract256 = B._yt_extract
    _sc_info = {"title": "SC Gaana", "webpage_url": "https://soundcloud.com/x/sc-gaana",
                "url": "https://audio.example/sc.mp3", "duration": 180}
    B._yt_extract = lambda src, **kw: dict(_sc_info)
    _yt_track = {"title": "YT Gaana", "url": "https://youtube.com/watch?v=yt1",
                 "audio": "https://audio.example/yt1.m4a", "duration": 200,
                 "source": "youtube", "by": "Tester", "by_id": 111}
    _sc_track = B._music_sc_fallback(_yt_track)
    check("sc fallback returns soundcloud",
          _sc_track is not None and _sc_track.get("source") == "soundcloud"
          and _sc_track.get("title") == "SC Gaana", str(_sc_track))
    B._yt_extract = lambda src, **kw: (_ for _ in ()).throw(B.MusicError("youtube_blocked"))
    check("sc fallback none on failure", B._music_sc_fallback(_yt_track) is None)
    B._yt_extract = lambda src, **kw: dict(_sc_info)
    # integration: youtube download blocked -> same song plays from SC
    _real_factory256 = B._GroupCallFactory
    _real_mkc256 = B._music_make_client
    _real_session256 = B.ASSISTANT_SESSION
    _real_ydl256 = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    _real_dl_audio = B._music_download_audio
    _dl_calls = {"n": 0}

    async def _dl_once(track):
        _dl_calls["n"] += 1
        if _dl_calls["n"] == 1:
            raise B.MusicError("youtube_blocked")
        return await _real_dl_audio(track)

    B._music_download_audio = _dl_once
    await B._music_ensure_assistant()
    B.music_queue_add(-100508, dict(_yt_track))
    await B._music_play_next(-100508)
    _st508 = B.music_state(-100508)
    check("sc fallback plays on download block",
          _st508.get("playing") is True
          and _st508.get("current", {}).get("source") == "soundcloud"
          and _st508.get("current", {}).get("title") == "SC Gaana",
          str(_st508.get("current")))
    check("sc fallback player says soundcloud",
          "SoundCloud se" in B.music_player_text(-100508),
          B.music_player_text(-100508))
    FakeMessage.outbox.clear()
    await B.cmd_music(client, FakeMessage("/stop", uid=111, name="Tester", chat_id=-100508))
    B._music_download_audio = _real_dl_audio
    B._yt_extract = _real_extract256
    B._yt_dlp = _real_ydl256
    B._GroupCallFactory = _real_factory256
    B._music_make_client = _real_mkc256
    B.ASSISTANT_SESSION = _real_session256
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()

    # ---- v2.5.6 (owner panel): AI model + system prompt + more, /panel removed ----
    # Sanji 2026-11-13 14:03 IST: system prompt + model change buttons in
    # the owner panel, "or bhi bahut kuchh", /panel command HATAO — uski
    # jagah menu me Owner Panel button jo sirf owner ko dikhe.
    def _own_datas(kb):
        return [b.callback_data for row in (kb.inline_keyboard if kb else [])
                for b in row]

    _mk_owner = B.main_menu_keyboard(B.OWNER_ID)
    _mk_other = B.main_menu_keyboard(111)
    check("panel menu button owner only",
          "menu:owner" in _own_datas(_mk_owner)
          and "menu:owner" not in _own_datas(_mk_other)
          and "menu:owner" not in _own_datas(B.main_menu_keyboard()))
    check("panel text shows ai settings",
          "AI Model:" in B.owner_panel_text()
          and "System Prompt:" in B.owner_panel_text())
    check("panel keyboard has new rows",
          "own:model" in _own_datas(B.owner_keyboard())
          and "own:prompt" in _own_datas(B.owner_keyboard())
          and "own:give" in _own_datas(B.owner_keyboard())
          and "own:music" in _own_datas(B.owner_keyboard()))
    # model order helper
    _saved_model = B.DATA.get("ai_model", "auto")
    _saved_prov_panel = B.DATA.get("ai_provider")
    B.DATA["ai_provider"] = "openrouter"  # v2.6.58: default ab gemini hai
    B.DATA["ai_model"] = "auto"
    check("panel model order auto", B.ai_model_order() == B.AI_MODELS)
    B.DATA["ai_model"] = B.AI_MODELS[1]
    check("panel model order picked first",
          B.ai_model_order()[0] == B.AI_MODELS[1]
          and len(B.ai_model_order()) == len(B.AI_MODELS))
    B.DATA["ai_model"] = "bogus/model:free"
    check("panel model order bogus falls back", B.ai_model_order() == B.AI_MODELS)
    B.DATA["ai_model"] = _saved_model
    # system prompt helper
    _saved_sys = B.DATA.get("ai_system", "")
    B.DATA["ai_system"] = ""
    check("panel system default", B.ai_system_prompt() == B.AI_SYSTEM)
    B.DATA["ai_system"] = "You are a test prompt, be nice."
    check("panel system custom", B.ai_system_prompt() == "You are a test prompt, be nice.")
    B.DATA["ai_system"] = _saved_sys
    # model screen + pick via callbacks
    _own_msg = FakeMessage("/owner", uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID)
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:model", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel model screen lists models",
          FakeMessage.edits and "gemma-4-31b" in FakeMessage.edits[-1][1],
          str([e[1][:80] for e in FakeMessage.edits]))
    await B.owner_callbacks(client, FakeCallbackQuery("own:pick:1", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel model pick sets",
          B.DATA.get("ai_model") == B.AI_MODELS[1], str(B.DATA.get("ai_model")))
    await B.owner_callbacks(client, FakeCallbackQuery("own:pick:auto", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    B.DATA["ai_provider"] = _saved_prov_panel
    check("panel model pick auto", B.DATA.get("ai_model") == "auto")
    # system prompt screen + edit + reset
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:prompt", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel prompt screen",
          FakeMessage.edits and "System Prompt" in FakeMessage.edits[-1][1])
    await B.owner_callbacks(client, FakeCallbackQuery("own:prompt_edit", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel prompt edit waits", B.OWNER_PENDING.get(B.OWNER_ID) == "prompt")
    FakeMessage.outbox.clear()
    await B.handle_owner_pending(FakeMessage("short", uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID))
    check("panel prompt too short rejected",
          B.DATA.get("ai_system", "") == _saved_sys
          and B.OWNER_PENDING.get(B.OWNER_ID) == "prompt")
    await B.handle_owner_pending(FakeMessage(
        "You are Chulbuli, a sweet girl who loves cricket and music.",
        uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID))
    check("panel prompt saved",
          B.DATA.get("ai_system") == "You are Chulbuli, a sweet girl who loves cricket and music."
          and B.OWNER_ID not in B.OWNER_PENDING)
    await B.owner_callbacks(client, FakeCallbackQuery("own:prompt_reset", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel prompt reset", B.DATA.get("ai_system") == "")
    B.DATA["ai_system"] = _saved_sys
    # ---- v2.6.4: AI providers (Sanji: "provider change karo, provider ke
    # hisab se model aa jaye"; "scripted msg" = OpenRouter free limit hit,
    # so the chain now falls through to Groq/Gemini when they have a key) ----
    _saved_prov = B.DATA.get("ai_provider", "openrouter")
    _saved_keys = dict(B.DATA.get("ai_keys") or {})
    _saved_env_or = os.environ.get("OPENROUTER_API_KEY")
    _saved_env_gr = os.environ.get("GROQ_API_KEY")
    _saved_env_ge = os.environ.get("GEMINI_API_KEY")
    B.DATA["ai_keys"] = {}
    B.DATA["ai_provider"] = "openrouter"
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    check("v264 provider order default", B.ai_provider_order() == ["openrouter"])
    os.environ["GROQ_API_KEY"] = "gsk_testenv123"
    check("v264 provider order with groq key", B.ai_provider_order() == ["openrouter", "groq"])
    B.DATA["ai_provider"] = "groq"
    check("v264 provider order groq first", B.ai_provider_order() == ["groq"])
    B.DATA["ai_provider"] = "openrouter"
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-envkeyor123"
    check("v264 key env fallback", B._ai_key_for("openrouter") == "sk-or-v1-envkeyor123")
    B.DATA["ai_keys"] = {"openrouter": "sk-or-v1-panelkeyor123"}
    check("v264 key panel beats env", B._ai_key_for("openrouter") == "sk-or-v1-panelkeyor123")
    check("v264 key masked", "sk-or-v1-panelkeyor123" not in B._ai_key_masked("openrouter")
          and "****" in B._ai_key_masked("openrouter"))
    B.DATA["ai_model"] = "openai/gpt-oss-120b"
    check("v264 groq pick first", B.ai_model_order("groq")[0] == "openai/gpt-oss-120b")
    check("v264 other provider pick ignored",
          B.ai_model_order("openrouter")[0] == "google/gemma-4-31b-it:free")
    B.DATA["ai_model"] = "auto"
    _real_post264 = B._ai_post
    def _fail_or_then(provider, model, messages):
        if provider == "openrouter":
            return None
        return "groq se jawab 🙂"
    B._ai_post = _fail_or_then
    B.DATA["toggles"]["ai"] = True
    _r264 = await B.ai_chat_reply("aur batao", "Tester", chat_id=-100301, user_id=111)
    B._ai_post = _real_post264
    check("v264 fallback to groq", _r264 == "groq se jawab 🙂", str(_r264))
    _seen_urls264 = []
    def _cap_urlopen264(req, timeout=None):
        _seen_urls264.append(req.full_url)
        return _FakeResp({"choices": [{"message": {"content": "ok 🙂"}}]})
    _real_urlopen264 = urllib.request.urlopen
    urllib.request.urlopen = _cap_urlopen264
    try:
        _o264 = B._ai_post("groq", "openai/gpt-oss-20b", [{"role": "user", "content": "hi"}])
        _p264 = B._ai_post("openrouter", "google/gemma-4-31b-it:free", [{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = _real_urlopen264
    check("v264 post hits provider urls", _o264 == "ok 🙂" and _p264 == "ok 🙂"
          and _seen_urls264[0].startswith("https://api.groq.com/openai/v1/chat/completions")
          and _seen_urls264[1].startswith("https://openrouter.ai/api/v1/chat/completions"),
          str(_seen_urls264))
    check("v264 panel shows provider",
          "Provider:" in B.owner_panel_text() and "API Key:" in B.owner_panel_text())
    check("v264 panel keyboard provider+key",
          "own:provider" in _own_datas(B.owner_keyboard())
          and "own:key" in _own_datas(B.owner_keyboard()))
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:provider", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 provider screen lists all",
          FakeMessage.edits and all(p in FakeMessage.edits[-1][1] for p in ("OpenRouter", "Groq", "Gemini")))
    await B.owner_callbacks(client, FakeCallbackQuery("own:pickprov:groq", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 pick provider groq", B.DATA.get("ai_provider") == "groq"
          and B.DATA.get("ai_model") == "auto")
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:model", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 model screen follows provider",
          FakeMessage.edits and "gpt-oss-120b" in FakeMessage.edits[-1][1]
          and "gemma-4-31b" not in FakeMessage.edits[-1][1])
    await B.owner_callbacks(client, FakeCallbackQuery("own:pick:0", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 model pick groq", B.DATA.get("ai_model") == "openai/gpt-oss-120b")
    await B.owner_callbacks(client, FakeCallbackQuery("own:key", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 key screen", FakeMessage.edits and "API Key" in FakeMessage.edits[-1][1])
    await B.owner_callbacks(client, FakeCallbackQuery("own:key_edit", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 key edit waits", B.OWNER_PENDING.get(B.OWNER_ID) == "key")
    FakeMessage.outbox.clear()
    await B.handle_owner_pending(FakeMessage("gsk_testkey1234567890abcd", uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID))
    check("v264 key saved masked", B.DATA.get("ai_keys", {}).get("groq") == "gsk_testkey1234567890abcd"
          and B.OWNER_ID not in B.OWNER_PENDING
          and any("****abcd" in t and "gsk_testkey1234567890abcd" not in t for _, t in FakeMessage.outbox))
    await B.owner_callbacks(client, FakeCallbackQuery("own:key_clear", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v264 key clear", B.DATA.get("ai_keys", {}).get("groq") is None)
    B.DATA["ai_provider"] = _saved_prov
    B.DATA["ai_keys"] = _saved_keys
    B.DATA["ai_model"] = _saved_model
    for _k264, _v264 in (("OPENROUTER_API_KEY", _saved_env_or),
                         ("GROQ_API_KEY", _saved_env_gr),
                         ("GEMINI_API_KEY", _saved_env_ge)):
        if _v264 is None:
            os.environ.pop(_k264, None)
        else:
            os.environ[_k264] = _v264
    # ---- v2.6.5: ALL free models per provider (Sanji: "provider groq set
    # kiya to models sirf groq ka dikhaye ... sabhi models dikhaye har
    # provider ka ... Free wale") ----
    check("v265 groq all free models", B.AI_PROVIDERS["groq"]["models"]
          == ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"])
    _gem265 = B.AI_PROVIDERS["gemini"]["models"]
    check("v265 gemini all free models", _gem265[0] == "gemini-3.5-flash-lite"
          and _gem265[1] == "gemini-3.1-flash-lite"
          and "gemini-4-hydrogen" in _gem265
          and "gemini-3.6-flash" in _gem265 and "gemini-3-flash-preview" in _gem265
          and "gemini-3.8-flash" in _gem265
          and len(_gem265) == 6)
    check("v265 gemini dead models removed", "gemini-2.0-flash" not in _gem265
          and "gemini-2.5-pro" not in _gem265
          and not any("pro" in m for m in _gem265))
    check("v265 groq no enterprise llama",
          all("llama" not in m for m in B.AI_PROVIDERS["groq"]["models"]))
    B.DATA["ai_provider"] = "gemini"
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:model", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("v265 gemini screen only gemini",
          FakeMessage.edits and "gemini-3.5-flash-lite" in FakeMessage.edits[-1][1]
          and "gpt-oss" not in FakeMessage.edits[-1][1]
          and "gemma-4-31b" not in FakeMessage.edits[-1][1])
    B.DATA["ai_provider"] = _saved_prov
    B.DATA["ai_model"] = _saved_model
    # ---- v2.6.6: thoda roast + thoda attitude + friendly (Sanji 22:21 IST) ----
    check("v266 system roast+attitude", "roast" in B.AI_SYSTEM.lower()
          and "nakhre" in B.AI_SYSTEM.lower()
          and "friendly" in B.AI_SYSTEM.lower()
          and "hamesha sweet" in B.AI_SYSTEM.lower())
    # ---- v2.6.7: roast ki koi limit nahi (Sanji 22:29 IST: "ye limit achhi
    # nahi hai gali chalegi bezati bhi bura lagne wala bhi chalega") ----
    # v2.6.64: tez jawab sirf gaali pe, tab koi limit nahi; normal sweet.
    check("v267 system roast no limits", "seedhi gaali" in B.AI_SYSTEM.lower()
          and "sirf tab jab user khud gaali" in B.AI_SYSTEM.lower()
          and "sweet" in B.AI_SYSTEM.lower())
    check("v267 old bans gone", "kabhi gaali nahi" not in B.AI_SYSTEM.lower()
          and "kabhi beizzati nahi" not in B.AI_SYSTEM.lower()
          and "bura lagane wala nahi" not in B.AI_SYSTEM.lower())
    check("v267 attitude still halka", "halki teasing" in B.AI_SYSTEM.lower())
    check("v267 fallback sweet lines", not any("bakwas" in s for s in B.CHAT_DEFAULT)
          and any("mood achha" in s for s in B.CHAT_DEFAULT))
    check("v266 system still ladki bhasha", "LADKI BHASHA" in B.AI_SYSTEM
          and "btati hun" in B.AI_SYSTEM and "5-15 words" in B.AI_SYSTEM)
    check("v266 fallback sweet lines", any("smart lag rahe ho" in s for s in B.CHAT_DEFAULT)
          and not any("queen" in s for s in B.CHAT_DEFAULT))
    check("v266 sweet lines pass gate",
          B._ai_reply_ok("arre waah, aaj to bade smart lag rahe ho")
          and B._ai_reply_ok("hehe, tumhari baatein sunke hasi aa jati hai")
          and B._ai_reply_ok("acha suno, kuch mazedaar batao na"))
    _greet_seen266 = {B._greet("Test") for _ in range(50)}
    check("v266 greet sweet variant",
          any("miss kiya" in g for g in _greet_seen266))
    _cont_seen266 = {B._continue("Test") for _ in range(50)}
    check("v266 continue sweet variant",
          any("sun rahi hun main" in c for c in _cont_seen266)
          and not any("busy hun" in c for c in _cont_seen266))
    # ---- v2.6.8: owner ko asli error, users ko scripted (Sanji 22:35 IST:
    # "owner ko real reply de yani error de or users ko scripted de jab bhi
    # koi error ho") ----
    _saved_keys268 = dict(B.DATA.get("ai_keys") or {})
    _saved_env_or268 = os.environ.get("OPENROUTER_API_KEY")
    _saved_env_gr268 = os.environ.get("GROQ_API_KEY")
    _saved_env_ge268 = os.environ.get("GEMINI_API_KEY")
    _saved_429_268 = dict(B._AI_LAST_429)
    _saved_ai268 = B.DATA["toggles"]["ai"]
    B._AI_LAST_429.clear()
    B.DATA["ai_keys"] = {}
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    B.DATA["toggles"]["ai"] = True
    _r268 = await B.ai_chat_reply("hello", "Tester", chat_id=-100301, user_id=111)
    check("v268 no key error", _r268 is None
          and "key" in B._AI_LAST_ERROR.lower())
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    _real_post268 = B._ai_post
    def _fail_post268(provider, model, messages):
        B._AI_LAST_POST_ERROR = "429 (free limit)"
        return None
    B._ai_post = _fail_post268
    _r268b = await B.ai_chat_reply("hello", "Tester", chat_id=-100301, user_id=111)
    check("v268 chain fail error", _r268b is None
          and "OpenRouter" in B._AI_LAST_ERROR and "429" in B._AI_LAST_ERROR)
    # v2.6.56: raw error chat me kabhi nahi — debug toggle OFF (default)
    # pe owner ko bhi in-character canned reply, ON pe hi asli error.
    B.DATA["toggles"]["debug_errors"] = False
    _owner_r268 = await B.chat_reply_ai("aaj kya khaas hai", "Tester", chat_id=-100301, user_id=B.OWNER_ID)
    check("v2656 owner no raw error debug off",
          _owner_r268 and "AI error" not in _owner_r268, _owner_r268)
    B.DATA["toggles"]["debug_errors"] = True
    _owner_dbg268 = await B.chat_reply_ai("aaj kya khaas hai", "Tester", chat_id=-100301, user_id=B.OWNER_ID)
    check("v2693 owner no raw error even debug on",
          _owner_dbg268 and "AI error" not in _owner_dbg268
          and "429" not in _owner_dbg268, _owner_dbg268)
    B.DATA["toggles"]["debug_errors"] = False
    _user_r268 = await B.chat_reply_ai("aaj kya khaas hai", "Tester", chat_id=-100301, user_id=111)
    check("v268 user gets scripted", _user_r268 and "AI error" not in _user_r268)
    check("v268 panel shows last error", "Last AI error" in B.owner_panel_text()
          and "429" in B.owner_panel_text())
    B._ai_post = lambda provider, model, messages: "haan bolo, kya hua 🙂"
    _r268c = await B.ai_chat_reply("hello", "Tester", chat_id=-100301, user_id=111)
    check("v268 success clears error", _r268c is not None and B._AI_LAST_ERROR == "")
    check("v268 panel hides error when clear", "Last AI error" not in B.owner_panel_text())
    B._ai_post = _real_post268
    B._AI_LAST_429.clear()
    B._AI_LAST_429.update(_saved_429_268)
    B.DATA["ai_keys"] = _saved_keys268
    B.DATA["toggles"]["ai"] = _saved_ai268
    for _k268, _v268 in (("OPENROUTER_API_KEY", _saved_env_or268),
                         ("GROQ_API_KEY", _saved_env_gr268),
                         ("GEMINI_API_KEY", _saved_env_ge268)):
        if _v268 is None:
            os.environ.pop(_k268, None)
        else:
            os.environ[_k268] = _v268
    # ---- v2.6.9: key format guard (a Groq key pasted under the wrong
    # provider 401'd OpenRouter; a wrong-format key must be ignored so the
    # right key is used, and reported instead of silently skipped) ----
    _saved_keys269 = dict(B.DATA.get("ai_keys") or {})
    _saved_env_or269 = os.environ.get("OPENROUTER_API_KEY")
    _saved_env_gr269 = os.environ.get("GROQ_API_KEY")
    _saved_ai269 = B.DATA["toggles"]["ai"]
    B.DATA["ai_keys"] = {}
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("GROQ_API_KEY", None)
    B.DATA["ai_keys"] = {"openrouter": "gsk_wrongproviderkey123"}
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-goodenvkey123"
    check("v269 wrong panel key ignored", B._ai_key_for("openrouter") == "sk-or-v1-goodenvkey123")
    B.DATA["ai_keys"] = {"groq": "gsk_goodpanelkey123"}
    os.environ.pop("GROQ_API_KEY", None)
    check("v269 right panel key used", B._ai_key_for("groq") == "gsk_goodpanelkey123")
    B.DATA["ai_keys"] = {"groq": "  gsk_spacedkey123  \n"}
    check("v269 key stripped", B._ai_key_for("groq") == "gsk_spacedkey123")
    B.DATA["ai_keys"] = {"groq": "sk-or-v1-wrongformat123"}
    os.environ.pop("GROQ_API_KEY", None)
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-goodenvkey123"
    B.DATA["toggles"]["ai"] = True
    B._AI_LAST_429.clear()
    _real_post269 = B._ai_post
    B._ai_post = lambda provider, model, messages: None
    B._AI_LAST_POST_ERROR = "429 (free limit)"
    _r269 = await B.ai_chat_reply("hello", "Tester", chat_id=-100301, user_id=111)
    check("v269 wrong format reported", _r269 is None
          and "format galat" in B._AI_LAST_ERROR
          and "Groq" in B._AI_LAST_ERROR)
    B._ai_post = _real_post269
    B.DATA["ai_keys"] = _saved_keys269
    B.DATA["toggles"]["ai"] = _saved_ai269
    for _k269, _v269 in (("OPENROUTER_API_KEY", _saved_env_or269),
                         ("GROQ_API_KEY", _saved_env_gr269)):
        if _v269 is None:
            os.environ.pop(_k269, None)
        else:
            os.environ[_k269] = _v269
    # ---- v2.6.10: 403 body tells Cloudflare-1010 (network block, key
    # never checked — a fake key gets the same 1010) apart from a real
    # key rejection. Proven live 2026-11-13 23:24 IST: my VM got 403/1010
    # for a fake key AND Sanji's real key alike. ----
    import urllib.error as _urlerr2610
    _real_urlopen2610 = urllib.request.urlopen
    def _raise_1010(req, timeout=None):
        raise _urlerr2610.HTTPError(
            req.full_url if hasattr(req, "full_url") else str(req),
            403, "Forbidden", None, io.BytesIO(b"error code: 1010"))
    def _raise_401body(req, timeout=None):
        raise _urlerr2610.HTTPError(
            req.full_url if hasattr(req, "full_url") else str(req),
            401, "Unauthorized", None,
            io.BytesIO(b'{"error":{"message":"Invalid API Key","type":"invalid_request_error"}}'))
    def _raise_403plain(req, timeout=None):
        raise _urlerr2610.HTTPError(
            req.full_url if hasattr(req, "full_url") else str(req),
            403, "Forbidden", None, io.BytesIO(b'{"error":{"message":"Forbidden"}}'))
    os.environ["GROQ_API_KEY"] = "gsk_testkey123"
    urllib.request.urlopen = _raise_1010
    try:
        _r2610a = B._ai_post("groq", "openai/gpt-oss-120b", [{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = _real_urlopen2610
    check("v2610 1010 classified", _r2610a is None
          and "1010" in B._AI_LAST_POST_ERROR
          and "key check nahi hui" in B._AI_LAST_POST_ERROR,
          B._AI_LAST_POST_ERROR)
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-testkey123"
    urllib.request.urlopen = _raise_401body
    try:
        _r2610b = B._ai_post("openrouter", "google/gemma-4-31b-it:free", [{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = _real_urlopen2610
    check("v2610 401 still 401", _r2610b is None
          and "401" in B._AI_LAST_POST_ERROR
          and "1010" not in B._AI_LAST_POST_ERROR,
          B._AI_LAST_POST_ERROR)
    urllib.request.urlopen = _raise_403plain
    try:
        _r2610c = B._ai_post("groq", "openai/gpt-oss-120b", [{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = _real_urlopen2610
        os.environ.pop("GROQ_API_KEY", None)
        os.environ.pop("OPENROUTER_API_KEY", None)
    check("v2610 plain 403 stays 403", _r2610c is None
          and B._AI_LAST_POST_ERROR == "403",
          B._AI_LAST_POST_ERROR)
    # ---- v2.6.11: explicit honest User-Agent on AI calls (Cloudflare
    # bans urllib's default "Python-urllib/3.x" signature with 1010
    # before the key is read; any other UA reaches Groq's real auth) ----
    _captured_ua2611 = []
    def _capture_ua(req, timeout=None):
        _captured_ua2611.append(
            [v for v in req.headers.values() if str(v).startswith("Chulbuli/")])
        return _FakeResp({"choices": [{"message": {"content": "ua test ok 🙂"}}]})
    os.environ["GROQ_API_KEY"] = "gsk_testkey123"
    urllib.request.urlopen = _capture_ua
    try:
        _r2611 = B._ai_post("groq", "openai/gpt-oss-120b", [{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = _real_urlopen2610
        os.environ.pop("GROQ_API_KEY", None)
    check("v2611 ua header sent", _r2611 == "ua test ok 🙂"
          and _captured_ua2611 and _captured_ua2611[0]
          and _captured_ua2611[0][0] == f"Chulbuli/{B.VERSION}",
          str(_captured_ua2611))
    check("v2611 no urllib ua", not any(
        "Python-urllib" in str(v) for v in _captured_ua2611[0]) if _captured_ua2611 else False)
    # ---- v2.6.12: new mod commands (Sanji: "/del lao ... or bhi bahut
    # sari commands add kro") — /del /tmute /tban /lock /unlock /slowmode
    # /zombies /link /ginfo. /unwarn /unmute /unban /warns /promote /
    # demote /title /report already existed — verified, not re-added. ----
    check("v2612 dur parse", B._parse_duration("10m") == 600
          and B._parse_duration("1h") == 3600
          and B._parse_duration("2d") == 172800
          and B._parse_duration("30s") == 30
          and B._parse_duration("5") == 300
          and B._parse_duration("abc") is None
          and B._parse_duration("") is None)
    _app2612 = FakeApp()
    _owner2612 = B.OWNER_ID
    _bad2612 = FakeMessage("bad msg", uid=222, name="BadGuy", chat_id=-100600)
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    _cmd2612 = FakeMessage("/del", uid=_owner2612, name="Sanji", chat_id=-100600, reply_to=_bad2612)
    await B.cmd_del(_app2612, _cmd2612)
    check("v2612 del", ("delete_messages", -100600, [_bad2612.id, _cmd2612.id]) in FakeApp.calls)
    FakeMessage.outbox.clear()
    await B.cmd_del(_app2612, FakeMessage("/del", uid=_owner2612, name="Sanji", chat_id=-100600))
    check("v2612 del needs reply", any("reply karke /del" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_tmute(_app2612, FakeMessage("/tmute 10m", uid=_owner2612, name="Sanji", chat_id=-100600, reply_to=_bad2612))
    check("v2612 tmute", any(c[0] == "restrict" for c in FakeApp.calls)
          and "until_date" in FakeApp.last_restrict_kwargs
          and any("mute ho gaya" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_tban(_app2612, FakeMessage("/tban 1h", uid=_owner2612, name="Sanji", chat_id=-100600, reply_to=_bad2612))
    check("v2612 tban", any(c[0] == "ban" for c in FakeApp.calls)
          and "until_date" in FakeApp.last_ban_kwargs
          and any("ban ho gaya" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_tmute(_app2612, FakeMessage("/tmute", uid=_owner2612, name="Sanji", chat_id=-100600, reply_to=_bad2612))
    check("v2612 tmute needs time", any("Time batao" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_lock(_app2612, FakeMessage("/lock", uid=_owner2612, name="Sanji", chat_id=-100600))
    _perm2612 = [c[2] for c in FakeApp.calls if c[0] == "set_permissions"]
    check("v2612 lock", _perm2612 and not _perm2612[0].can_send_messages
          and any("lock ho gaya" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_unlock(_app2612, FakeMessage("/unlock", uid=_owner2612, name="Sanji", chat_id=-100600))
    _perm2612b = [c[2] for c in FakeApp.calls if c[0] == "set_permissions"]
    check("v2612 unlock", _perm2612b and _perm2612b[0].can_send_messages is True
          and any("unlock ho gaya" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_slowmode(_app2612, FakeMessage("/slowmode 10", uid=_owner2612, name="Sanji", chat_id=-100600))
    check("v2612 slowmode", ("slowmode", -100600, 10) in FakeApp.calls
          and any("Slow mode ON" in t for _, t in FakeMessage.outbox))
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_slowmode(_app2612, FakeMessage("/slowmode off", uid=_owner2612, name="Sanji", chat_id=-100600))
    check("v2612 slowmode off", ("slowmode", -100600, 0) in FakeApp.calls)
    async def _members2612(self, chat_id, filter=None):
        _ghost = FakeUser(333, "Ghost")
        _ghost.is_deleted = True
        yield FakeChatMember(_ghost, "member")
        yield FakeChatMember(FakeUser(444, "Alive"), "member")
    _real_members2612 = FakeApp.get_chat_members
    FakeApp.get_chat_members = _members2612
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    try:
        await B.cmd_zombies(_app2612, FakeMessage("/zombies", uid=_owner2612, name="Sanji", chat_id=-100600))
    finally:
        FakeApp.get_chat_members = _real_members2612
    check("v2612 zombies", ("ban", -100600, 333) in FakeApp.calls
          and ("unban", -100600, 333) in FakeApp.calls
          and ("ban", -100600, 444) not in FakeApp.calls
          and any("1 deleted" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_link(_app2612, FakeMessage("/link", uid=_owner2612, name="Sanji", chat_id=-100600))
    check("v2612 link", any("https://t.me/+fakeinvite" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_ginfo(_app2612, FakeMessage("/ginfo", uid=_owner2612, name="Sanji", chat_id=-100600))
    check("v2612 ginfo", any("Test Group" in t and "42" in t for _, t in FakeMessage.outbox))
    check("v2612 help lists new", "/del" in B.HELP_TEXT and "/tmute" in B.HELP_TEXT
          and "/lock" in B.HELP_TEXT and "/slowmode" in B.HELP_TEXT)
    # ---- v2.6.13: /play sends the MP3 too (Sanji: "play bhi ho or mp3
    # bhi aaye jse users can download") — _music_to_mp3 converts the
    # playing file (raw PCM or native container) with ffmpeg+libmp3lame,
    # _music_send_mp3 uploads it via app.send_audio and deletes the temp
    # file. Any failure skips the mp3, never breaks playback. ----
    import shutil as _shutil2613
    _raw2613 = os.path.join(tempfile.gettempdir(), "chulbuli-test-2613.raw")
    with open(_raw2613, "wb") as _f2613:
        _f2613.write(b"\x00" * (48000 * 2 * 2))  # 1s silence, s16le 48k stereo
    _mp32613 = B._music_to_mp3(_raw2613)
    check("v2613 raw to mp3", _mp32613 is not None and _mp32613.endswith(".mp3")
          and os.path.isfile(_mp32613) and os.path.getsize(_mp32613) > 0)
    _native2613 = os.path.join(tempfile.gettempdir(), "chulbuli-test-2613.m4a")
    _shutil2613.copy(_mp32613, _native2613)
    _mp32613b = B._music_to_mp3(_native2613)
    check("v2613 native to mp3", _mp32613b is not None
          and os.path.isfile(_mp32613b) and os.path.getsize(_mp32613b) > 0)
    check("v2613 to mp3 missing", B._music_to_mp3("/tmp/no-such-chulbuli-file.raw") is None)
    _already2613 = os.path.join(tempfile.gettempdir(), "chulbuli-test-2613-already.mp3")
    with open(_already2613, "wb") as _f2613:
        _f2613.write(b"fake-audio")
    check("v2613 mp3 passthrough", B._music_to_mp3(_already2613) == _already2613
          and os.path.isfile(_already2613))
    FakeApp.calls.clear()
    _app2613 = FakeApp()
    B.app = _app2613
    _track2613 = {"title": "Test Gaana", "duration": 200, "source": "youtube"}
    await B._music_send_mp3(-100600, _track2613, _raw2613)
    _sent2613 = [c for c in FakeApp.calls if c[0] == "send_audio"]
    check("v2613 send mp3", len(_sent2613) == 1 and _sent2613[0][1] == -100600
          and str(_sent2613[0][2]).endswith(".mp3")
          and _sent2613[0][3].get("title") == "Test Gaana"
          and "download kar lo" in str(_sent2613[0][3].get("caption") or ""))
    check("v2613 mp3 temp deleted", not os.path.isfile(_mp32613))
    FakeApp.calls.clear()
    await B._music_send_mp3(-100600, _track2613, "/tmp/no-such-chulbuli-file.raw")
    check("v2613 send mp3 missing file", not any(c[0] == "send_audio" for c in FakeApp.calls))
    _oldmax2613 = B._MUSIC_MP3_MAX_BYTES
    B._MUSIC_MP3_MAX_BYTES = 0
    FakeApp.calls.clear()
    try:
        await B._music_send_mp3(-100600, _track2613, _raw2613)
    finally:
        B._MUSIC_MP3_MAX_BYTES = _oldmax2613
    check("v2613 mp3 too big skipped", not any(c[0] == "send_audio" for c in FakeApp.calls))
    check("v2613 help mentions mp3", "Download button" in B.HELP_TEXT and "DM me aayega" in B.HELP_TEXT)
    for _p2613 in (_raw2613, _mp32613, _native2613, _mp32613b, _already2613):
        try:
            os.remove(_p2613)
        except Exception:  # noqa: BLE001
            pass
    # ---- v2.6.14: /secretmsg (Sanji: "msg sirf usi user ko dikhe or
    # users ko na dikhe ... send kare to bhi dusro ko na dikhe") —
    # command deleted, placeholder + button only, secret reveals ONLY to
    # the target via alert popup; anyone else is refused. ----
    _app2614 = FakeApp()
    B.app = _app2614
    B.SECRETS.clear()
    _tgt2614 = FakeMessage("hi", uid=222, name="Ravi", chat_id=-100600)
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    _cmd2614 = FakeMessage("/secretmsg ye mera secret hai", uid=111, name="Sanji",
                           chat_id=-100600, reply_to=_tgt2614)
    await B.cmd_secretmsg(_app2614, _cmd2614)
    check("v2614 del command", ("delete_messages", -100600, [_cmd2614.id]) in FakeApp.calls)
    check("v2614 placeholder", any("secret message" in t and "Ravi" in t for _, t in FakeMessage.outbox))
    _kb2614 = FakeMessage.outbox_full[-1][2].get("reply_markup")
    _cbs2614 = _cbs_of(_kb2614)
    check("v2614 button", len(_cbs2614) == 1 and _cbs2614[0].startswith("sec:"))
    _sid2614 = _cbs2614[0][4:]
    check("v2614 stored", B.SECRETS.get(_sid2614, {}).get("to") == 222
          and B.SECRETS.get(_sid2614, {}).get("text") == "ye mera secret hai")
    _ph2614 = FakeMessage("placeholder", uid=999, name="Chulbuli", chat_id=-100600)
    FakeMessage.edits.clear()
    _q2614 = FakeCallbackQuery(f"sec:{_sid2614}", uid=222, name="Ravi", message=_ph2614)
    await B.secret_callbacks(_app2614, _q2614)
    check("v2614 target sees secret", _q2614.answers == [("ye mera secret hai", True)])
    check("v2614 placeholder edited", any("dekh liya" in t for _, t, _ in FakeMessage.edits))
    _q2614b = FakeCallbackQuery(f"sec:{_sid2614}", uid=333, name="Chunnu", message=_ph2614)
    await B.secret_callbacks(_app2614, _q2614b)
    check("v2614 other refused", len(_q2614b.answers) == 1
          and "sirf Ravi ke liye hai" in (_q2614b.answers[0][0] or "")
          and "ye mera secret hai" not in str(_q2614b.answers))
    _q2614c = FakeCallbackQuery(f"sec:{_sid2614}", uid=222, name="Ravi", message=_ph2614)
    await B.secret_callbacks(_app2614, _q2614c)
    check("v2614 target second tap", any("pehle hi dekh chuke" in (a[0] or "") for a in _q2614c.answers))
    FakeApp.users_by_name = {"ravi": FakeUser(777, "Ravi")}
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg @ravi hello ravi",
                                                 uid=111, name="Sanji", chat_id=-100600))
    _cbs2614b = _cbs_of(FakeMessage.outbox_full[-1][2].get("reply_markup"))
    _sid2614b = _cbs2614b[0][4:]
    check("v2614 username mode", B.SECRETS.get(_sid2614b, {}).get("to") == 777)
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg 888 hi wahan",
                                                 uid=111, name="Sanji", chat_id=-100600))
    _cbs2614c = _cbs_of(FakeMessage.outbox_full[-1][2].get("reply_markup"))
    check("v2614 numeric id mode", B.SECRETS.get(_cbs2614c[0][4:], {}).get("to") == 888)
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg @nobody hi",
                                                 uid=111, name="Sanji", chat_id=-100600))
    check("v2614 unknown user", any("nahi mila" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg", uid=111, name="Sanji",
                                                 chat_id=-100600, reply_to=_tgt2614))
    check("v2614 no text hint", any("/secretmsg @username" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg " + "x" * 200, uid=111, name="Sanji",
                                                 chat_id=-100600, reply_to=_tgt2614))
    check("v2614 too long", any("190 characters" in t for _, t in FakeMessage.outbox))
    _self2614 = FakeMessage("mera msg", uid=111, name="Sanji", chat_id=-100600)
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg khud ko", uid=111, name="Sanji",
                                                 chat_id=-100600, reply_to=_self2614))
    check("v2614 self blocked", any("khud ko secret" in t for _, t in FakeMessage.outbox))
    _bot2614 = FakeMessage("bot msg", uid=8405203833, name="Chulbuli", chat_id=-100600)
    _bot2614.from_user.is_bot = True
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg hi bot", uid=111, name="Sanji",
                                                 chat_id=-100600, reply_to=_bot2614))
    check("v2614 bot target blocked", any("sab jaanti hun" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg @ravi hi", uid=111, name="Sanji",
                                                 chat_id=111, ctype="private"))
    check("v2614 dm hint", any("sirf tum aur main" in t for _, t in FakeMessage.outbox))
    B.SECRETS[_sid2614b]["ts"] = time.time() - 25 * 3600
    _q2614d = FakeCallbackQuery(f"sec:{_sid2614b}", uid=777, name="Ravi", message=_ph2614)
    await B.secret_callbacks(_app2614, _q2614d)
    check("v2614 expired", any("expire ho gaya" in (a[0] or "") for a in _q2614d.answers))
    _q2614e = FakeCallbackQuery("sec:deadbeef", uid=777, name="Ravi", message=_ph2614)
    await B.secret_callbacks(_app2614, _q2614e)
    check("v2614 unknown sid", any("nahi raha" in (a[0] or "") for a in _q2614e.answers))
    _orig_del2614 = FakeApp.delete_messages

    async def _fail_del2614(self, chat_id, message_ids, **kwargs):
        raise Exception("no delete rights")

    FakeApp.delete_messages = _fail_del2614
    FakeMessage.outbox.clear()
    try:
        await B.cmd_secretmsg(_app2614, FakeMessage("/secretmsg chhupa hua", uid=111, name="Sanji",
                                                     chat_id=-100600, reply_to=_tgt2614))
    finally:
        FakeApp.delete_messages = _orig_del2614
    check("v2614 delete fail warns", any("delete nahi kar payi" in t for _, t in FakeMessage.outbox))
    check("v2614 help lists", "/secretmsg" in B.HELP_TEXT)
    B.SECRETS.clear()
    FakeApp.users_by_name = {}
    _coins_before = B.get_user(111).get("coins", 0)
    B.OWNER_PENDING[B.OWNER_ID] = "give"
    await B.handle_owner_pending(FakeMessage("111 500", uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID))
    check("panel give coins", B.get_user(111).get("coins", 0) == _coins_before + 500)
    B.get_user(111)["coins"] = _coins_before
    B.save_data()
    # music screen + stop all
    _st509 = B.music_state(-100509)
    _st509["current"] = {"title": "PL Gaana 1", "url": "https://youtube.com/watch?v=pl1", "duration": 200}
    _st509["playing"] = True
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:music", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel music screen",
          FakeMessage.edits and "Music" in FakeMessage.edits[-1][1]
          and "PL Gaana 1" in FakeMessage.edits[-1][1])
    await B.owner_callbacks(client, FakeCallbackQuery("own:music_stopall", uid=B.OWNER_ID, name="Sanji", message=_own_msg))
    check("panel music stop all", B.music_state(-100509).get("playing") is False)
    B.MUSIC.clear()
    # /panel command is gone (source check) — and so is /owner (v2.5.7):
    # the panel opens only from the menu button now.
    check("panel command removed",
          'filters.command(["owner", "panel"])' not in _src253
          and 'filters.command(["owner"])' not in _src253)
    # menu:owner opens the panel for the owner, alerts everyone else
    FakeMessage.edits.clear()
    _menu_msg = FakeMessage("/start", uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID)
    await B.menu_callbacks(client, FakeCallbackQuery("menu:owner", uid=B.OWNER_ID, name="Sanji", message=_menu_msg))
    check("panel menu owner opens",
          FakeMessage.edits and "OWNER PANEL" in FakeMessage.edits[-1][1])
    _q_other = FakeCallbackQuery("menu:owner", uid=111, name="Tester",
                                 message=FakeMessage("/start", uid=111, name="Tester", chat_id=-100123))
    await B.menu_callbacks(client, _q_other)
    check("panel menu non-owner alert",
          any("Sirf owner" in (a[0] or "") for a in _q_other.answers))
    B.OWNER_PENDING.pop(B.OWNER_ID, None)

    # ---- v2.5.8: ladki bhasha + chhote jawab + slow reply (Sanji's live
    # report, 2026-11-13 14:30 IST: "reply bahut fast aa raha hai or thoda
    # jyada long hai or 'batata' ye word ladka use karta hai") ----
    # (1) Masculine self-forms are REJECTED by the quality filter — the
    # next model (or the feminine rule-based fallback) answers instead.
    check("filter rejects batata", not B._ai_reply_ok("main batata hun kal khelte hain"))
    check("filter rejects ja raha hun", not B._ai_reply_ok("main ja raha hun abhi"))
    check("filter rejects karunga", not B._ai_reply_ok("kal main karunga ye kaam"))
    check("filter rejects raha hoon", not B._ai_reply_ok("main soch raha hoon"))
    check("filter accepts btati", B._ai_reply_ok("main btati hun kal pakka"))
    check("filter accepts ja rahi hun", B._ai_reply_ok("main ja rahi hun abhi"))
    check("filter accepts karungi", B._ai_reply_ok("kal main karungi ye kaam"))
    # (2) Long replies are rejected (>400 chars) — Sanji wants short.
    check("filter rejects long reply", not B._ai_reply_ok("x" * 450))
    check("filter accepts short reply", B._ai_reply_ok("haan yaar, kya kar rahe ho"))
    # (3) The system prompt itself teaches the feminine + short rules.
    check("system prompt ladki bhasha",
          "btati hun" in B.AI_SYSTEM and "karungi" in B.AI_SYSTEM
          and "batata" in B.AI_SYSTEM and "5-15 words" in B.AI_SYSTEM)
    # (4) max_tokens 400 (v2.6.71) — 150 pe thinking models ka jawab mid-word kat jata tha.
    check("ai max_tokens 400", '"max_tokens": 400' in _src253)
    # (5) Typing is slower + human: 2-6 s, scales with length.
    check("typing delay 2-6s range", B.typing_delay("hi") == 2.0
          and B.typing_delay("x" * 200) == 6.0
          and 2.0 < B.typing_delay("x" * 50) < 6.0)
    # (6) The two masculine canned lines found in the sweep are fixed.
    check("canned lines feminine", "role nahi btati" in _src253
          and "bhej rahi hun" in _src253
          and "role nahi batata" not in _src253
          and "bhej raha hun" not in _src253)

    # ---- v2.3.1: /promote uses ChatPrivileges (real Pyrogram API) ----
    _fake_app2 = FakeApp()
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_promote(_fake_app2, FakeMessage("/promote", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    _promo = [c for c in FakeApp.calls if c[0] == "promote"]
    check("promote uses ChatPrivileges", len(_promo) == 1 and _promo[0][3] is not None
          and _promo[0][3].can_promote_members is False
          and _promo[0][3].can_delete_messages is True, str(_promo))
    check("promote success reply", any("admin ban gaya" in t for _, t in FakeMessage.outbox))
    # bot without can_promote_members -> specific message, no promote call
    FakeApp.bot_privileges = B.ChatPrivileges(can_manage_chat=True, can_delete_messages=True,
                                              can_promote_members=False)
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_promote(_fake_app2, FakeMessage("/promote", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("promote no right names it", any("Add New Admins" in t for _, t in FakeMessage.outbox)
          and not any(c[0] == "promote" for c in FakeApp.calls),
          str([t for _, t in FakeMessage.outbox]))
    FakeApp.bot_privileges = B.ChatPrivileges(
        can_manage_chat=True, can_delete_messages=True, can_manage_video_chats=True,
        can_restrict_members=True, can_promote_members=True, can_change_info=True,
        can_post_messages=True, can_edit_messages=True, can_invite_users=True,
        can_pin_messages=True)
    # demote -> all-False privileges
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_demote(_fake_app2, FakeMessage("/demote", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    _dem = [c for c in FakeApp.calls if c[0] == "promote"]
    check("demote all false privileges", len(_dem) == 1 and _dem[0][3] is not None and not any([
        _dem[0][3].can_manage_chat, _dem[0][3].can_delete_messages,
        _dem[0][3].can_restrict_members, _dem[0][3].can_promote_members,
        _dem[0][3].can_change_info, _dem[0][3].can_invite_users,
        _dem[0][3].can_pin_messages, _dem[0][3].can_manage_video_chats]), str(_dem))
    # title -> set_administrator_title (real Pyrogram name)
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_title(_fake_app2, FakeMessage("/title Star Admin", uid=_owner, name="Sanji", chat_id=-100600, reply_to=_bad))
    check("title uses set_administrator_title", any(c[0] == "title" and c[3] == "Star Admin" for c in FakeApp.calls)
          and any("Star Admin" in t for _, t in FakeMessage.outbox), str(FakeApp.calls))

    # ---- v2.3.1: bare name-call in a group ALWAYS gets a reply ----
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("chulbuli", uid=111, name="Tester", chat_id=-100700))
    check("name call group replies", len(FakeMessage.outbox) > 0
          and any(t.strip() for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    # chat_reply_ai never raises / never returns blank even if memory breaks
    _orig_extract = B.extract_facts
    B.extract_facts = lambda uid, text: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        _r = await B.chat_reply_ai("chulbuli", "Tester", chat_id=-100701, user_id=111)
        check("chat reply ai never raises", isinstance(_r, str) and _r.strip() != "", repr(_r))
    finally:
        B.extract_facts = _orig_extract
    # whitespace AI reply falls back to a real line
    _orig_ai = B.ai_chat_reply

    async def _blank_ai(*a, **k):
        return "   "

    B.ai_chat_reply = _blank_ai
    try:
        _r2 = await B.chat_reply_ai("kya haal hai", "Tester", chat_id=-100702, user_id=111)
        check("chat reply ai blank falls back", isinstance(_r2, str) and _r2.strip() != "", repr(_r2))
    finally:
        B.ai_chat_reply = _orig_ai

    # ---- v2.3.6: peer-cache population ("Peer id invalid" crash) ----
    # Live logs (v2.3.4, 2026-11-13 08:33:59 + 08:35:30 IST): handle_updates
    # died twice with KeyError 'ID not found: -1003962580050' / '-1003866876068'
    # (moonlight) -> ValueError('Peer id invalid'). Root cause, verified in
    # the installed Pyrogram 2.0.106 source: utils.get_peer_type rejects
    # channel ids > 2**31-1, and resolve_peer only reaches that code when
    # the peer is NOT in the session cache (a fresh session file after a
    # deploy starts empty). Walking get_dialogs() caches every peer, because
    # Client.invoke() runs fetch_peers on every result's users/chats.
    # handle_updates is a fresh task per update batch (session.py:255), so
    # one crash does not kill the loop globally — but every min-update from
    # the uncached chat dies the same way, so the bot goes deaf there until
    # the peer is cached. There is no supported hook for handle_updates
    # failures (the Dispatcher only guards handlers), so the population
    # is the fix — no monkey-patching.
    _real_factory6 = B._GroupCallFactory
    _real_mkc6 = B._music_make_client
    _real_session6 = B.ASSISTANT_SESSION
    # (v2.3.8) the BOT path no longer walks dialogs at all — it walks the
    # known chat ids from DATA/MUSIC (see the v2.3.8 section below). The
    # dialogs walk stays for USER clients (the assistant) only.
    # failure mid-walk is swallowed, partial count returned (dialogs path)
    class _BoomDialogsClient:
        async def get_dialogs(self, limit=0):
            yield FakeDialog(-100502)
            raise RuntimeError("boom-dialogs")

    _buf_pc2 = io.StringIO()
    with contextlib.redirect_stdout(_buf_pc2):
        _n2 = await B._populate_peer_cache(_BoomDialogsClient(), "assistant")
    check("peer cache failure swallowed", _n2 == 1 and "boom-dialogs" in _buf_pc2.getvalue(),
          _buf_pc2.getvalue())
    # scheduler fires once only (first-update pattern, like _music_schedule_startup)
    B._PEER_CACHE_STARTED = False
    _buf_pc3 = io.StringIO()
    with contextlib.redirect_stdout(_buf_pc3):
        B._schedule_peer_cache_population()
        B._schedule_peer_cache_population()
        await asyncio.sleep(0.05)
    check("peer cache scheduler once only",
          B._PEER_CACHE_STARTED is True
          and _buf_pc3.getvalue().count("chats cached") == 1,
          _buf_pc3.getvalue())
    # assistant client gets its own population after a successful start

    class _FakeAssistantClient2:
        def __init__(self):
            self.dialogs_walked = False
            self.joined = []

        async def start(self):
            return True

        async def get_me(self):
            class _Me:
                username = "CBIOFINDIA"
                id = 8617937893
            return _Me()

        async def get_dialogs(self, limit=0):
            self.dialogs_walked = True
            yield FakeDialog(-100502)
            yield FakeDialog(222)

        async def join_chat(self, link):
            self.joined.append(link)
            return True

    _asst2 = _FakeAssistantClient2()
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _asst2
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    _buf_pc4 = io.StringIO()
    with contextlib.redirect_stdout(_buf_pc4):
        _ok = await B._music_ensure_assistant()
        await asyncio.sleep(0.05)
    check("peer cache covers assistant", _ok is True and _asst2.dialogs_walked is True
          and "peer cache (assistant): 2 dialogs cached" in _buf_pc4.getvalue(),
          _buf_pc4.getvalue())
    # assistant join: get_chat fails on an uncached peer -> populate -> retry
    _real_get_chat = B.app.get_chat
    _join_calls = {"n": 0}
    _pop_calls = []

    async def _flaky_get_chat(chat_id):
        _join_calls["n"] += 1
        if _join_calls["n"] == 1:
            raise ValueError("Peer id invalid: -1003866876068")

        class _C:
            username = "testgroup"
            invite_link = None
        return _C()

    _real_populate = B._populate_peer_cache

    async def _rec_populate(client, label, **kwargs):
        _pop_calls.append(label)
        return 0

    B.app.get_chat = _flaky_get_chat
    B._populate_peer_cache = _rec_populate
    try:
        await B._music_assistant_join_chat(-1003866876068)
        check("assistant join retries after populate", _pop_calls == ["bot"]
              and _asst2.joined == ["testgroup"], str((_pop_calls, _asst2.joined)))
    finally:
        B.app.get_chat = _real_get_chat
        B._populate_peer_cache = _real_populate
    # ---- v2.3.8: bot peer cache must NOT use get_dialogs ----
    # Live v2.3.6 logs (2026-11-13 08:53:54 IST): the bot population died
    # with BotMethodInvalid — Telegram rejects messages.GetDialogs for
    # bots ("peer cache (bot): stopped after 0 dialogs"). Only the
    # assistant (a user client) can walk dialogs (54 cached live). The bot
    # now walks its KNOWN chat ids instead: get_chat per id, with a raw
    # channels.GetChannels fallback for supergroups whose numeric id
    # exceeds 2**31-1 — get_chat's resolve_peer raises ValueError("Peer id
    # invalid") for those when uncached (verified in the installed
    # Pyrogram 2.0.106 source: get_peer_type rejects ids below
    # MIN_CHANNEL_ID -1002147483647; get_chat resolves the peer first).
    # Save/restore DATA + MUSIC so the fixture is hermetic.
    _saved_chats8 = dict(B.DATA.get("chats", {}))
    _saved_hist8 = dict(B.DATA.get("history", {}))
    _saved_recent8 = dict(B.DATA.get("recent", {}))
    _saved_music8 = dict(B.MUSIC)
    _saved_gcc8 = list(FakeApp.get_chat_calls)
    _saved_inv8 = list(FakeApp.invoke_calls)
    _saved_gcf8 = dict(FakeApp.get_chat_fail)
    try:
        B.DATA["chats"] = {"-1003866876068": {"title": "moonlight"},
                           "-100502": {"title": "small group"},
                           "-100999": {"title": "dead group"}}
        B.DATA["history"] = {"222": []}
        B.DATA["recent"] = {}
        B.MUSIC.clear()
        B.MUSIC[-100777] = {"queue": [], "current": None}
        FakeApp.get_chat_calls.clear()
        FakeApp.invoke_calls.clear()
        FakeApp.dialogs_called = False
        # get_chat simulates the real resolve_peer failure for the
        # uncached large id, and a dead id that fails everywhere.
        # (Class attributes — the methods read FakeApp.*, not the instance.)
        FakeApp.get_chat_fail = {
            -1003866876068: ValueError("Peer id invalid: -1003866876068"),
            -100999: RuntimeError("boom-chat"),
        }
        _buf8 = io.StringIO()
        with contextlib.redirect_stdout(_buf8):
            _n8 = await B._populate_peer_cache(B.app, "bot", use_dialogs=False)
        _out8 = _buf8.getvalue()
        # moonlight + small group + history DM + music group = 4 cached;
        # the dead id is skipped, not fatal.
        check("v238 bot never calls get_dialogs",
              FakeApp.dialogs_called is False, str(FakeApp.dialogs_called))
        check("v238 bot get_chat per known id",
              sorted(FakeApp.get_chat_calls) == [-1003866876068, -100999, -100777, -100502, 222],
              str(FakeApp.get_chat_calls))
        check("v238 bot large id falls back to GetChannels",
              len(FakeApp.invoke_calls) == 1
              and isinstance(FakeApp.invoke_calls[0], B.raw.functions.channels.GetChannels)
              and FakeApp.invoke_calls[0].id[0].channel_id == 3866876068
              and FakeApp.invoke_calls[0].id[0].access_hash == 0,
              str(FakeApp.invoke_calls))
        check("v238 bot bad id skipped",
              _n8 == 4 and "peer cache (bot): 4 chats cached, 1 failed" in _out8, _out8)
        check("v238 bot known ids cover history+music",
              -100777 in FakeApp.get_chat_calls and 222 in FakeApp.get_chat_calls,
              str(FakeApp.get_chat_calls))
        # FloodWait stops the walk early instead of hammering every id.
        FakeApp.get_chat_calls.clear()
        FakeApp.invoke_calls.clear()
        FakeApp.get_chat_fail = {-1003866876068: FloodWait(5)}
        _buf8b = io.StringIO()
        with contextlib.redirect_stdout(_buf8b):
            _n8b = await B._populate_peer_cache(B.app, "bot", use_dialogs=False)
        check("v238 floodwait stops walk",
              _n8b == 0 and FakeApp.get_chat_calls == [-1003866876068]
              and "flood-wait 5s, stopping after 0 chats" in _buf8b.getvalue(),
              _buf8b.getvalue())
    finally:
        B.DATA["chats"] = _saved_chats8
        B.DATA["history"] = _saved_hist8
        B.DATA["recent"] = _saved_recent8
        B.MUSIC.clear()
        B.MUSIC.update(_saved_music8)
        FakeApp.get_chat_calls.clear()
        FakeApp.get_chat_calls.extend(_saved_gcc8)
        FakeApp.invoke_calls.clear()
        FakeApp.invoke_calls.extend(_saved_inv8)
        FakeApp.get_chat_fail = _saved_gcf8
        FakeApp.dialogs_called = False
    # ---- v2.3.7: USER_ALREADY_PARTICIPANT is a success, not a failure ----
    # Live /play report 2026-11-13 08:55 IST: the assistant was ALREADY a
    # member, Telegram returned 400 USER_ALREADY_PARTICIPANT, and the old
    # code turned that into MusicError("assistant group me join nahi kar
    # paya"). Being already a participant IS the goal — the join is a
    # no-op and the play retry must surface the true gc.start result.
    class _FakeAsstJoin:
        def __init__(self, behaviour):
            self.behaviour = behaviour  # "already" | "string" | "other" | "ok"
            self.joined = []

        async def join_chat(self, link):
            self.joined.append(link)
            if self.behaviour == "already":
                raise B.UserAlreadyParticipant(
                    "The user is already a participant of this chat")
            if self.behaviour == "string":
                raise Exception("[400 USER_ALREADY_PARTICIPANT] - The user is "
                                "already a participant of this chat")
            if self.behaviour == "other":
                raise Exception("FLOOD_WAIT_10")
            return True

    async def _chat_with_username(chat_id):
        class _C:
            username = "testgroup"
            invite_link = None
        return _C()

    async def _chat_with_link(chat_id):
        class _C:
            username = None
            invite_link = "https://t.me/+testinvite"
        return _C()

    _real_get_chat2 = B.app.get_chat
    try:
        # username path: join raises the real class -> returns normally
        _asst_already = _FakeAsstJoin("already")
        B._ASSISTANT.update({"client": _asst_already, "factory": None,
                             "started": True, "me": None, "init_started": True})
        B.app.get_chat = _chat_with_username
        try:
            await B._music_assistant_join_chat(-100503)
            check("v237 join already participant by username",
                  _asst_already.joined == ["testgroup"])
        except B.MusicError as _e:
            check("v237 join already participant by username", False, str(_e))
        # invite-link path: same class, no username on the chat
        _asst_already2 = _FakeAsstJoin("already")
        B._ASSISTANT.update({"client": _asst_already2})
        B.app.get_chat = _chat_with_link
        try:
            await B._music_assistant_join_chat(-100503)
            check("v237 join already participant by link",
                  _asst_already2.joined == ["https://t.me/+testinvite"])
        except B.MusicError as _e:
            check("v237 join already participant by link", False, str(_e))
        # string fallback: the error surfaces as plain text, still a success
        _asst_str = _FakeAsstJoin("string")
        B._ASSISTANT.update({"client": _asst_str})
        B.app.get_chat = _chat_with_username
        try:
            await B._music_assistant_join_chat(-100503)
            check("v237 join already participant string fallback",
                  _asst_str.joined == ["testgroup"])
        except B.MusicError as _e:
            check("v237 join already participant string fallback", False, str(_e))
        # a DIFFERENT join error still fails honestly
        _asst_other = _FakeAsstJoin("other")
        B._ASSISTANT.update({"client": _asst_other})
        try:
            await B._music_assistant_join_chat(-100503)
            check("v237 join other error still fails", False, "no MusicError raised")
        except B.MusicError as _e:
            check("v237 join other error still fails",
                  str(_e).startswith("vc_join_failed"), str(_e))
    finally:
        B.app.get_chat = _real_get_chat2
    # gc.start's original exception is logged before the join attempt
    class _FlakyGroupCallFile(_FakeGroupCallFile):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.start_calls = 0

        async def start(self, chat_id):
            self.start_calls += 1
            if self.start_calls == 1:
                raise RuntimeError("boom-start-first")
            self.started.append(chat_id)
            self.is_connected = True

    class _FlakyGroupCallFactory(_FakeGroupCallFactory):
        def get_file_group_call(self, input_filename=None, output_filename=None,
                                play_on_repeat=True):
            gc = _FlakyGroupCallFile(input_filename=input_filename,
                                     play_on_repeat=play_on_repeat)
            self.created.append(gc)
            return gc

    _flaky_factory = _FlakyGroupCallFactory(_FakeAsstJoin("ok"))
    _real_ytdlp2 = B._yt_dlp
    B._yt_dlp = _FakeYtDlp
    B._GroupCallFactory = _FlakyGroupCallFactory
    B._ASSISTANT.update({"client": _FakeAsstJoin("ok"),
                         "factory": _flaky_factory, "started": True,
                         "me": None, "init_started": True})
    B.MUSIC.clear()
    _buf237 = io.StringIO()
    _track237 = {"title": "Test Gaana", "url": "https://youtube.com/watch?v=test",
                 "audio": "https://audio.example/test.m4a", "duration": 200,
                 "by": "", "by_id": 0}
    _stream_exc = None
    try:
        with contextlib.redirect_stdout(_buf237):
            await B._music_stream_track(-100503, _track237)
    except Exception as _e:  # noqa: BLE001
        _stream_exc = _e
    _gc503 = B.music_state(-100503).get("gc")
    check("v237 gc.start failure logged before join",
          "gc.start failed, trying assistant join" in _buf237.getvalue()
          and "boom-start-first" in _buf237.getvalue(),
          _buf237.getvalue() + f" exc={_stream_exc!r}")
    check("v237 gc.start retried after join",
          _stream_exc is None and _gc503 is not None and _gc503.start_calls == 2
          and B.music_state(-100503).get("in_call") is True,
          f"exc={_stream_exc!r}")
    B._yt_dlp = _real_ytdlp2
    try:
        await B._music_leave(-100503)
    except Exception:
        pass
    B.MUSIC.clear()
    # restore music state
    B._GroupCallFactory = _real_factory6
    B._music_make_client = _real_mkc6
    B.ASSISTANT_SESSION = _real_session6
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()
    # ---- v2.3.9: pytgcalls bridge needs Client.send (Pyrogram 1.x name) ----
    # Live /play report 2026-11-13 09:11 IST: "ye gaana baj nahi paya:
    # 'Client' object has no attribute 'send'". pytgcalls 2.1.0's
    # PyrogramBridge calls self.client.send(...) for its raw MTProto work
    # (CheckGroupCall etc.), but Pyrogram 2.0.106 has NO Client.send — the
    # same operation is Client.invoke. The fix aliases send -> invoke on
    # the assistant client only, before the GroupCallFactory is built.
    # Real-API guard: the pinned Pyrogram really has invoke and no send.
    check("v239 real pyrogram has invoke not send",
          hasattr(_pyro.Client, "invoke") and not hasattr(_pyro.Client, "send"),
          str([n for n in ("send", "invoke") if hasattr(_pyro.Client, n)]))

    class _FakeAsstSend:
        """Assistant client mirroring real Pyrogram 2.0.106: has invoke,
        has NO send — exactly like the live client before the shim."""
        def __init__(self):
            self.invoked = []

        async def start(self):
            return True

        async def get_me(self):
            class _Me:
                username = "CBIOFINDIA"
                id = 8617937893
            return _Me()

        async def invoke(self, query, retries=10, timeout=15, sleep_threshold=None):
            self.invoked.append(query)
            return "raw-ok"

        async def get_dialogs(self, limit=0):
            yield FakeDialog(-100502)

        async def join_chat(self, link):
            return True

    # shim delegates send to invoke on a client that has no send
    _shim_client = _FakeAsstSend()
    check("v239 no shim no send", not hasattr(_shim_client, "send"))
    try:
        _shim_client.send("CheckGroupCall")
        check("v239 no shim send raises AttributeError", False, "no error raised")
    except AttributeError:
        check("v239 no shim send raises AttributeError", True)
    _buf239 = io.StringIO()
    with contextlib.redirect_stdout(_buf239):
        B._music_apply_send_shim(_shim_client)
    _shim_result = await _shim_client.send("CheckGroupCall")
    check("v239 shim delegates send to invoke",
          hasattr(_shim_client, "send") and _shim_result == "raw-ok"
          and _shim_client.invoked == ["CheckGroupCall"]
          and "send shim applied" in _buf239.getvalue(),
          _buf239.getvalue() + f" invoked={_shim_client.invoked!r}")
    # shim never clobbers an existing send (e.g. a Pyrogram 1.x client)
    _legacy = _FakeAsstSend()
    _legacy.send = lambda q: "legacy-send"
    B._music_apply_send_shim(_legacy)
    check("v239 shim keeps existing send", _legacy.send("x") == "legacy-send"
          and _legacy.invoked == [])

    # full path: ensure applies the shim, then the bridge-style gc.start
    # (which calls client.send, like real pytgcalls) succeeds through it
    class _ShimBridgeGroupCallFile(_FakeGroupCallFile):
        def __init__(self, *a, client=None, **kw):
            super().__init__(*a, **kw)
            self._bridge_client = client

        async def start(self, chat_id):
            await self._bridge_client.send("CheckGroupCall")
            self.started.append(chat_id)
            self.is_connected = True

    class _ShimGroupCallFactory(_FakeGroupCallFactory):
        def get_file_group_call(self, input_filename=None, output_filename=None,
                                play_on_repeat=True):
            gc = _ShimBridgeGroupCallFile(input_filename=input_filename,
                                          play_on_repeat=play_on_repeat,
                                          client=self.user_client)
            self.created.append(gc)
            return gc

    _asst_send = _FakeAsstSend()
    _real_ytdlp9 = B._yt_dlp
    B._yt_dlp = _FakeYtDlp
    B._GroupCallFactory = _ShimGroupCallFactory
    B._music_make_client = lambda: _asst_send
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    _buf239b = io.StringIO()
    _stream_exc9 = None
    _track239 = {"title": "Test Gaana", "url": "https://youtube.com/watch?v=test",
                 "audio": "https://audio.example/test.m4a", "duration": 200,
                 "by": "", "by_id": 0}
    try:
        with contextlib.redirect_stdout(_buf239b):
            _ok9 = await B._music_ensure_assistant()
            await asyncio.sleep(0.05)
            await B._music_stream_track(-100503, _track239)
    except Exception as _e:  # noqa: BLE001
        _stream_exc9 = _e
    check("v239 ensure applies shim",
          _ok9 is True and hasattr(_asst_send, "send")
          and "send shim applied" in _buf239b.getvalue(),
          _buf239b.getvalue() + f" exc={_stream_exc9!r}")
    check("v239 bridge send succeeds through shim",
          _stream_exc9 is None and _asst_send.invoked == ["CheckGroupCall"]
          and B.music_state(-100503).get("in_call") is True,
          f"exc={_stream_exc9!r} invoked={_asst_send.invoked!r}")
    B._yt_dlp = _real_ytdlp9
    try:
        await B._music_leave(-100503)
    except Exception:
        pass
    B.MUSIC.clear()
    B._GroupCallFactory = _real_factory6
    B._music_make_client = _real_mkc6
    B.ASSISTANT_SESSION = _real_session6
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()

    # ---------- v2.4.0: /end, lobby timeout, buttons, bare commands ----------
    # /end clears EVERY game state store (GAMES + MAFIA + _MATH_SINGLE)
    _cid240 = -100240
    B.set_game(_cid240, {"kind": "rps", "amount": 0, "p1": 771, "p2": None,
                         "throws": {}, "scores": {}, "round": 1})
    B.MAFIA[_cid240] = {"kind": "mafia", "players": [771], "amount": 0}
    B._MATH_SINGLE[_cid240] = {"q": "2+2", "a": 4, "by": 771}
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=771, chat_id=_cid240))
    check("v240 end clears GAMES", B.game_state(_cid240) is None)
    check("v240 end clears MAFIA", _cid240 not in B.MAFIA)
    check("v240 end clears math single", _cid240 not in B._MATH_SINGLE)
    check("v240 end reply", any("Game khatam kar diya" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # /end with no game running
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=771, chat_id=-100241))
    check("v240 end no game", any("koi game chal nahi raha" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # /end refunds a lobby bet (card lobby, amount 100)
    _u771 = B.get_user(771, "EndTester")
    _u771["coins"] = 1000
    B.set_game(_cid240, {"kind": "card", "amount": 100, "need": 2,
                         "players": [771], "starter": 771})
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=771, chat_id=_cid240))
    check("v240 end refunds lobby bet", B.get_user(771)["coins"] == 1100,
          f"coins={B.get_user(771)['coins']}")
    check("v240 end clears card lobby", B.game_state(_cid240) is None)
    # 2-minute lobby timeout (fake the clock: lobby opened 200s ago)
    _cid242 = -100242
    _u772 = B.get_user(772, "TimeoutTester")
    _u772["coins"] = 500
    FakeMessage.outbox.clear()
    B.set_game(_cid242, {"kind": "card", "amount": 100, "need": 2,
                         "players": [772], "starter": 772,
                         "lobby_opened_at": time.time() - 200})
    await B._lobby_timeout(_cid242, "card", seconds=0)
    check("v240 lobby timeout ends game", B.game_state(_cid242) is None)
    check("v240 lobby timeout refunds", B.get_user(772)["coins"] == 600,
          f"coins={B.get_user(772)['coins']}")
    check("v240 lobby timeout msg", any("koi join nahi hua" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # a started (in-progress) game is NOT touched by the lobby timeout —
    # the 2-minute cap is for the JOIN wait only
    B.set_game(_cid242, {"kind": "card", "amount": 0, "need": 2, "players": [772],
                         "starter": 772, "started": True})
    await B._lobby_timeout(_cid242, "card", seconds=0)
    check("v240 lobby started survives", B.game_state(_cid242) is not None)
    B.set_game(_cid242, None)
    # RPS lobby timeout refunds p1 (p1/p2 shape, no "players" list)
    _u773 = B.get_user(773, "RpsTimeout")
    _u773["coins"] = 300
    _cid243 = -100243
    B.set_game(_cid243, {"kind": "rps", "amount": 100, "p1": 773, "p2": None,
                         "throws": {}, "scores": {}, "round": 1,
                         "lobby_opened_at": time.time() - 200})
    await B._lobby_timeout(_cid243, "rps", seconds=0)
    check("v240 lobby timeout refunds rps p1", B.game_state(_cid243) is None
          and B.get_user(773)["coins"] == 400, f"coins={B.get_user(773)['coins']}")
    # RPS buttons exist + callback records the throw
    _kb = B.rps_throw_keyboard()
    _btns = [b for row in _kb.inline_keyboard for b in row]
    check("v240 rps buttons", len(_btns) == 3 and all(b.callback_data.startswith("rps:") for b in _btns),
          str([b.callback_data for b in _btns]))
    B.set_game(_cid243, {"kind": "rps", "amount": 0, "p1": 773, "p2": 774,
                         "throws": {}, "scores": {773: 0, 774: 0}, "round": 1})
    _qm = FakeMessage("x", uid=773, chat_id=_cid243)
    await B.rps_callbacks(client, FakeCallbackQuery("rps:rock", uid=773, message=_qm))
    _st = B.game_state(_cid243)
    check("v240 rps callback records throw", _st is not None
          and _st.get("throws", {}).get(773) == "rock" and _st.get("played") is True, str(_st))
    B.set_game(_cid243, None)
    # BBet buttons exist + callback plays (win or lose, exactly +/-amount)
    _kb2 = B.bbet_amount_keyboard()
    _btns2 = [b for row in _kb2.inline_keyboard for b in row]
    check("v240 bbet buttons", len(_btns2) == 5 and all(b.callback_data.startswith("bbet:") for b in _btns2),
          str([b.callback_data for b in _btns2]))
    _u774 = B.get_user(774, "BbetTester")
    _u774["coins"] = 1000
    _u774["bets_today"] = 0
    await B.bbet_callbacks(client, FakeCallbackQuery("bbet:100", uid=774,
                                                     message=FakeMessage("x", uid=774, chat_id=-100244)))
    check("v240 bbet callback plays", B.get_user(774)["coins"] in (900, 1100),
          f"coins={B.get_user(774)['coins']}")
    # cricket helper (button path = same logic as /num)
    _cid246 = -100246
    B.set_game(_cid246, {"kind": "cricket", "players": [775, "bot"], "started": True,
                         "innings": 1, "ball": 0, "scores": {"775": 0, "bot": 0},
                         "bat": 775, "bowl": "bot", "picks": {}})
    _ctxt = B._cricket_do_num(_cid246, 775, 4)
    check("v240 cricket num", _ctxt is not None and ("runs" in _ctxt or "OUT" in _ctxt), str(_ctxt))
    B.set_game(_cid246, None)
    # mines grid + pick helper
    _st_m = {"kind": "mines", "player": 776, "amount": 100, "mines": {0, 1, 2},
             "revealed": set(), "started": True}
    _kb_m = B.mines_grid_keyboard(_st_m)
    check("v240 mines grid 5x5+cashout", len(_kb_m.inline_keyboard) == 6
          and len(_kb_m.inline_keyboard[0]) == 5
          and _kb_m.inline_keyboard[5][0].callback_data == "mines:cashout")
    B.set_game(-100245, dict(_st_m))
    _mtxt = B._mines_do_pick(-100245, 776, 1, 4)
    check("v240 mines pick safe", _mtxt is not None and "Safe" in _mtxt, str(_mtxt))
    _mtxt2 = B._mines_do_pick(-100245, 776, 1, 1)
    check("v240 mines pick boom", _mtxt2 is not None and "BOOM" in _mtxt2
          and B.game_state(-100245) is None, str(_mtxt2))
    # bare commands: parse rules
    check("v240 bare bbet parses", B._parse_bare_command("bbet 100") == ("bbet", ["100"]))
    check("v240 bare bbet no arg", B._parse_bare_command("bbet") == ("bbet", []))
    check("v240 bare rps parses", B._parse_bare_command("rps 500") == ("rps", ["500"]))
    check("v240 bare question no trigger", B._parse_bare_command("bbet kya hai?") is None)
    check("v240 bare two-word chat no trigger", B._parse_bare_command("bbet kya hota hai") is None)
    check("v240 bare admin no trigger", B._parse_bare_command("ban") is None)
    check("v240 bare admin with arg no trigger", B._parse_bare_command("ban 123") is None)
    check("v240 bare normal chat no trigger", B._parse_bare_command("hello kaise ho") is None)
    check("v240 bare unknown word no trigger", B._parse_bare_command("xyzabc 100") is None)
    # bare "bbet 100" end-to-end through the group text handler
    _u779 = B.get_user(779, "BareTester")
    _u779["coins"] = 1000
    _u779["bets_today"] = 0
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("bbet 100", uid=779, chat_id=-100247))
    check("v240 bare bbet e2e", B.get_user(779)["coins"] in (900, 1100)
          and any("BBet" in t or "🎰" in t for _, t in FakeMessage.outbox),
          f"coins={B.get_user(779)['coins']} outbox={FakeMessage.outbox}")
    # bare "bbet kya hai?" falls through to normal chat (no BBet result)
    _u779["coins"] = 1000
    FakeMessage.outbox.clear()
    await B.group_text_handler(client, FakeMessage("bbet kya hai?", uid=779, chat_id=-100247))
    check("v240 bare question falls through", B.get_user(779)["coins"] == 1000
          and not any("🎰" in t for _, t in FakeMessage.outbox),
          f"coins={B.get_user(779)['coins']} outbox={FakeMessage.outbox}")
    # /games command sends the Mini App button — v2.4.1: a web_app markup is
    # rejected over Pyrogram MTProto (400 BUTTON_TYPE_INVALID, live v2.4.0
    # logs), so the bot routes it through the Bot API helper instead.
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_ok
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear()
    await B.cmd_games(client, FakeMessage("/games", uid=111, chat_id=-100123))
    B._botapi_call_sync = _orig_botapi
    _web = None
    for _method, _params in _botapi_calls:
        _rm = _params.get("reply_markup") or {}
        for _row in _rm.get("inline_keyboard", []):
            for _b in _row:
                if "web_app" in _b:
                    _web = _b["web_app"]["url"]
    check("v240 games cmd miniapp button", _web == B.MINIAPP_URL, str(_web))
    check("v240 games cmd via bot api", len(_botapi_calls) == 1
          and _botapi_calls[0][0] == "sendMessage"
          and _botapi_calls[0][1].get("chat_id") == -100123, str(_botapi_calls))
    check("v240 games cmd not via pyrogram", len(FakeMessage.outbox) == 0,
          str(FakeMessage.outbox))
    # main menu carries the Mini App button too
    _mm = B.main_menu_keyboard()
    _web2 = None
    for _row in _mm.inline_keyboard:
        for _b in _row:
            if getattr(_b, "web_app", None):
                _web2 = _b.web_app.url
    check("v240 menu miniapp button", _web2 == B.MINIAPP_URL, str(_web2))
    # web_app_data handler credits a win (clamped to 500) and ignores a loss
    class _FakeWebAppData:
        def __init__(self, data):
            self.data = data
    class _FakeWadMessage(FakeMessage):
        def __init__(self, data, uid=780, chat_id=-100248):
            super().__init__("x", uid=uid, chat_id=chat_id)
            self.web_app_data = _FakeWebAppData(data)
    _u780 = B.get_user(780, "WadTester")
    _u780["coins"] = 1000
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "wordguess", "result": "win", "coins": 9999}'))
    check("v240 webapp win clamped 500", B.get_user(780)["coins"] == 1500,
          f"coins={B.get_user(780)['coins']}")
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "rps", "result": "lose", "coins": 50}'))
    check("v240 webapp lose no credit", B.get_user(780)["coins"] == 1500,
          f"coins={B.get_user(780)['coins']}")
    await B.web_app_data_handler(client, _FakeWadMessage('not json at all'))
    check("v240 webapp bad json ignored", B.get_user(780)["coins"] == 1500,
          f"coins={B.get_user(780)['coins']}")
    # ---- v2.6.0 (merged from Sanji's audit zip): Mini App reward claims
    # cannot mint unlimited coins — at most MINIAPP_WIN_MAX per user per day.
    _u782 = B.get_user(782, "RewardCapTester")
    _u782["coins"] = 1000
    _u782["miniapp_reward_day"] = ""
    _u782["miniapp_rewarded_today"] = 0
    await B.web_app_data_handler(client, _FakeWadMessage(
        '{"game":"wordguess","result":"win","coins":9999}', uid=782))
    check("v260 miniapp daily reward capped", B.get_user(782)["coins"] == 1500)
    await B.web_app_data_handler(client, _FakeWadMessage(
        '{"game":"wordguess","result":"win","coins":500}', uid=782))
    check("v260 miniapp repeat claim blocked", B.get_user(782)["coins"] == 1500)
    await B.web_app_data_handler(client, _FakeWadMessage("[]", uid=782))
    check("v260 non-object webapp payload ignored", B.get_user(782)["coins"] == 1500)

    # ================= v2.4.1: web_app buttons via Bot API =================
    # Live v2.4.0 bug: Pyrogram MTProto rejects any send/edit whose inline
    # keyboard contains a web_app button (400 BUTTON_TYPE_INVALID) — /start,
    # /help and the menu callbacks broke. The identical markup is accepted
    # by the Bot API over HTTP, so web_app markups now go through a small
    # urllib helper; callback-only markups stay on Pyrogram.
    def _has_webapp_url(calls):
        for _m, _p in calls:
            for _row in (_p.get("reply_markup") or {}).get("inline_keyboard", []):
                for _b in _row:
                    if _b.get("web_app", {}).get("url") == B.MINIAPP_URL:
                        return True
        return False
    # (0) the fake harness now mirrors the real restriction
    _raise_check = False
    try:
        await FakeMessage("/x", uid=111, chat_id=111, ctype="private").reply_text(
            "hi", reply_markup=B.main_menu_keyboard())
    except ButtonTypeInvalid:
        _raise_check = True
    check("v241 fake raises on webapp send", _raise_check)
    _raise_check2 = False
    try:
        await FakeMessage("/x", uid=111, chat_id=111, ctype="private").edit_text(
            "hi", reply_markup=B.main_menu_keyboard())
    except ButtonTypeInvalid:
        _raise_check2 = True
    check("v241 fake raises on webapp edit", _raise_check2)
    # (a) /start, /help, /games and the Word Guess board go via the Bot API
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_ok
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear()
    await B.cmd_start_help(client, FakeMessage("/start", uid=111, name="Tester", chat_id=111, ctype="private"))
    _start_calls = list(_botapi_calls)
    _botapi_calls.clear()
    await B.cmd_start_help(client, FakeMessage("/help", uid=111, name="Tester", chat_id=111, ctype="private"))
    _help_calls = list(_botapi_calls)
    _botapi_calls.clear()
    await B.cmd_games(client, FakeMessage("/games", uid=111, chat_id=-100123))
    _games_calls = list(_botapi_calls)
    B._botapi_call_sync = _orig_botapi
    check("v241 start via bot api", len(_start_calls) == 1 and _start_calls[0][0] == "sendMessage"
          and _has_webapp_url(_start_calls), str(_start_calls))
    check("v241 help via bot api", len(_help_calls) == 1 and _help_calls[0][0] == "sendMessage"
          and _has_webapp_url(_help_calls), str(_help_calls))
    check("v241 games via bot api", len(_games_calls) == 1 and _has_webapp_url(_games_calls),
          str(_games_calls))
    # v2.6.45: /help is split — part 1 (menu keyboard, web_app) still goes
    # via the Bot API, but part 2 has no markup, so plain Pyrogram is
    # correct and expected for it.
    check("v241 start/help/games not via pyrogram (except help part 2)",
          len(FakeMessage.outbox) == 1
          and FakeMessage.outbox[0][1] == B._split_long_text(B.HELP_TEXT)[1],
          str(FakeMessage.outbox))
    # Word Guess board (first message carries the Mini App button)
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_ok
    FakeMessage.outbox.clear()
    await B.cmd_wordguess(client, FakeMessage("/wordguess", uid=111, chat_id=-100250))
    _wg_calls = list(_botapi_calls)
    B._botapi_call_sync = _orig_botapi
    _wg_state = B.game_state(-100250)
    check("v241 wordguess board via bot api", len(_wg_calls) == 1 and _has_webapp_url(_wg_calls),
          str(_wg_calls))
    check("v241 wordguess board msg id from bot api",
          _wg_state is not None and _wg_state.get("board_msg_id") == 4242,
          str(_wg_state))
    check("v241 wordguess board not via pyrogram", len(FakeMessage.outbox) == 0,
          str(FakeMessage.outbox))
    # menu "home" edit (main menu markup) goes via Bot API editMessageText
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_ok
    FakeMessage.edits.clear()
    _home_msg = FakeMessage(B.START_TEXT.format(name="Tester"), uid=999, name="Chulbuli", chat_id=111, ctype="private")
    await B.menu_callbacks(client, FakeCallbackQuery("menu:home", uid=111, name="Tester", message=_home_msg))
    _home_calls = list(_botapi_calls)
    B._botapi_call_sync = _orig_botapi
    check("v241 menu home edit via bot api", len(_home_calls) == 1
          and _home_calls[0][0] == "editMessageText"
          and _home_calls[0][1].get("chat_id") == 111
          and _home_calls[0][1].get("message_id") == _home_msg.id
          and _has_webapp_url(_home_calls), str(_home_calls))
    check("v241 menu home edit not via pyrogram", len(FakeMessage.edits) == 0,
          str(FakeMessage.edits))
    # (b) the helper posts correct JSON to api.telegram.org
    _urlopen_calls = []
    _orig_urlopen = B.urllib.request.urlopen

    class _FakeResp:
        def __init__(self, payload):
            self._payload = payload
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def read(self):
            return json.dumps(self._payload).encode("utf-8")

    def _fake_urlopen(req, timeout=None):
        _urlopen_calls.append(req)
        return _FakeResp({"ok": True, "result": {"message_id": 5150,
                                                 "chat": {"id": -100123}, "text": "hi"}})

    _old_token = os.environ.get("BOT_TOKEN")
    os.environ["BOT_TOKEN"] = "123456:TESTTOKEN"
    B.urllib.request.urlopen = _fake_urlopen
    try:
        _res = await B._botapi_send_message(-100123, "hi **there**",
                                            reply_markup=B.main_menu_keyboard(),
                                            reply_to_message_id=7)
    finally:
        B.urllib.request.urlopen = _orig_urlopen
        if _old_token is None:
            os.environ.pop("BOT_TOKEN", None)
        else:
            os.environ["BOT_TOKEN"] = _old_token
    check("v241 botapi returns message id", _res.get("message_id") == 5150, str(_res))
    _req = _urlopen_calls[0] if _urlopen_calls else None
    _body = json.loads(_req.data.decode("utf-8")) if _req is not None else {}
    check("v241 botapi url", _req is not None and "api.telegram.org" in _req.full_url
          and _req.full_url.endswith("/sendMessage"), str(getattr(_req, "full_url", None)))
    check("v241 botapi json fields", _body.get("chat_id") == -100123
          and _body.get("text") == "hi **there**"
          and _body.get("parse_mode") == "Markdown"
          and _body.get("reply_to_message_id") == 7, str(_body))
    _b0 = (_body.get("reply_markup") or {}).get("inline_keyboard", [[]])[0][0]
    check("v241 botapi json webapp", _b0.get("web_app", {}).get("url") == B.MINIAPP_URL
          and _b0.get("text") == "🎮 Mini App — Games khelo", str(_b0))
    # (c) Bot API down -> the user still gets a working callback-only menu
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_fail
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear()
    await B.cmd_start_help(client, FakeMessage("/start", uid=111, name="Tester", chat_id=111, ctype="private"))
    B._botapi_call_sync = _orig_botapi
    _fb_kb = FakeMessage.outbox_full[-1][2].get("reply_markup") if FakeMessage.outbox_full else None
    _fb_cbs = [b.callback_data for row in (_fb_kb.inline_keyboard if _fb_kb else []) for b in row]
    _fb_web = any(getattr(b, "web_app", None) for row in (_fb_kb.inline_keyboard if _fb_kb else []) for b in row)
    check("v241 fallback start still replies", any("Chulbuli" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    check("v241 fallback menu has callbacks", "menu:games" in _fb_cbs and "menu:help" in _fb_cbs,
          str(_fb_cbs))
    check("v241 fallback menu drops webapp", not _fb_web, str(_fb_kb))
    # menu "home" edit fallback
    B._botapi_call_sync = _fake_botapi_fail
    FakeMessage.edits.clear()
    _fb_msg = FakeMessage(B.START_TEXT.format(name="Tester"), uid=999, name="Chulbuli", chat_id=111, ctype="private")
    await B.menu_callbacks(client, FakeCallbackQuery("menu:home", uid=111, name="Tester", message=_fb_msg))
    B._botapi_call_sync = _orig_botapi
    _fb_edits = FakeMessage.edits
    _fb_ekb = _fb_edits[-1][2].get("reply_markup") if _fb_edits else None
    _fb_eweb = any(getattr(b, "web_app", None) for row in (_fb_ekb.inline_keyboard if _fb_ekb else []) for b in row)
    check("v241 fallback home edit works", len(_fb_edits) == 1 and "hiee" in _fb_edits[0][1],
          str(_fb_edits))
    check("v241 fallback home edit drops webapp", not _fb_eweb, str(_fb_ekb))
    # (d) web_app_data coin credit still works (win clamped +500, draw 0)
    _u781 = B.get_user(781, "Wad2")
    _u781["coins"] = 2000
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "mines", "result": "win", "coins": 9999}', uid=781))
    check("v241 webapp win clamped 500", B.get_user(781)["coins"] == 2500,
          f"coins={B.get_user(781)['coins']}")
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "uno", "result": "draw", "coins": 500}', uid=781))
    check("v241 webapp draw no credit", B.get_user(781)["coins"] == 2500,
          f"coins={B.get_user(781)['coins']}")
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "chess", "result": "win"}', uid=781))
    check("v241 webapp win no coins field", B.get_user(781)["coins"] == 2500,
          f"coins={B.get_user(781)['coins']}")
    # (e) callback-only menus still go through Pyrogram (Bot API not touched)
    _botapi_calls.clear()
    B._botapi_call_sync = _fake_botapi_ok
    FakeMessage.edits.clear(); FakeMessage.outbox.clear()
    _py_msg = FakeMessage(B.START_TEXT.format(name="Tester"), uid=999, name="Chulbuli", chat_id=111, ctype="private")
    await B.menu_callbacks(client, FakeCallbackQuery("menu:games", uid=111, name="Tester", message=_py_msg))
    await B.cmd_wordgrid(client, FakeMessage("/wordgrid", uid=111, chat_id=-100251))
    B._botapi_call_sync = _orig_botapi
    check("v241 callback menu stays on pyrogram", len(_botapi_calls) == 0, str(_botapi_calls))
    check("v241 submenu edit via pyrogram", any("/uno" in t for _, t, _ in FakeMessage.edits),
          str([t[:40] for _, t, _ in FakeMessage.edits]))
    check("v241 callback send via pyrogram", any("WORD GRID" in t for _, t in FakeMessage.outbox),
          str([t[:40] for _, t in FakeMessage.outbox]))

    # ================= v2.5.0: 2-player chess in the Mini App =================
    # /chess lobby carries a Join button; a second player joins (button,
    # /joinchess or /join) and both play in the Mini App (turn-based, the bot
    # relays moves). Matches live in _CHESS_MATCHES so several pairs can
    # play in one group at once; one user at most one match.
    B._botapi_call_sync = _fake_botapi_ok  # Mini App buttons go via Bot API

    def _botapi_weburls(calls):
        urls = []
        for _m, _p in calls:
            for _row in (_p.get("reply_markup") or {}).get("inline_keyboard", []):
                for _b in _row:
                    if _b.get("web_app", {}).get("url"):
                        urls.append(_b["web_app"]["url"])
        return urls

    def _kb_cbs(kb):
        return [b.callback_data for row in (kb.inline_keyboard if kb else []) for b in row]

    # (a) lobby shows Join button; Join-button click pairs White/Black and
    # posts Mini App buttons (one per color, current FEN in the URL)
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear(); _botapi_calls.clear()
    await B.cmd_chess(client, FakeMessage("/chess", uid=411, name="ChessA", chat_id=-100301))
    _mid_a = B._chess_matches_in_chat(-100301)[0]["match_id"]
    _lob_calls_a = [p for _m, p in _botapi_calls if (p.get("text") or "").startswith("♟️ **CHESS**")]
    _kb_a = _lob_calls_a[0].get("reply_markup", {}).get("inline_keyboard", []) if _lob_calls_a else []
    _cbs_a = [b.get("callback_data") for row in _kb_a for b in row]
    _urls_a = [b.get("web_app", {}).get("url") for row in _kb_a for b in row if b.get("web_app")]
    check("v250 lobby join button", len(_lob_calls_a) == 1
          and f"chess:join:{_mid_a}" in _cbs_a
          and any(u == B.MINIAPP_URL + "?join=" + _mid_a for u in _urls_a), str(_kb_a))
    check("v250 lobby waiting", len(B._chess_matches_in_chat(-100301)) == 1
          and not B._chess_matches_in_chat(-100301)[0].get("started"))
    _cbq = FakeCallbackQuery(f"chess:join:{_mid_a}", uid=422, name="ChessB",
                             message=FakeMessage("/chess", uid=411, name="ChessA", chat_id=-100301))
    _botapi_calls.clear()
    await B.chess_join_callbacks(client, _cbq)
    _m_a = B._chess_matches_in_chat(-100301)[0]
    check("v250 join button pairs white/black", _m_a.get("started") and _m_a["players"] == [411, 422],
          str(_m_a["players"]))
    check("v250 join button answers", _cbq.answers and _cbq.answers[0][0] == "Join ho gaya! 🎉",
          str(_cbq.answers))
    _start_urls = _botapi_weburls(_botapi_calls)
    check("v250 start posts miniapp buttons", len(_start_urls) == 2
          and all(u.startswith(B.MINIAPP_URL + "?match=" + _mid_a) and "fen=" in u for u in _start_urls)
          and any("you=white" in u and "w=411" in u and "b=422" in u for u in _start_urls)
          and any("you=black" in u for u in _start_urls)
          and any("fen=rnbqkbnr%2Fpppppppp" in u for u in _start_urls), str(_start_urls))
    # (b) /joinchess and /join do the same thing
    await B.cmd_chess(client, FakeMessage("/chess", uid=433, name="ChessC", chat_id=-100302))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=444, name="ChessD", chat_id=-100302))
    check("v250 joinchess pairs", B._chess_matches_in_chat(-100302)[0].get("started")
          and B._chess_matches_in_chat(-100302)[0]["players"] == [433, 444])
    await B.cmd_chess(client, FakeMessage("/chess", uid=455, name="ChessE", chat_id=-100303))
    await B.cmd_join_generic(client, FakeMessage("/join", uid=466, name="ChessF", chat_id=-100303))
    check("v250 /join joins chess lobby", B._chess_matches_in_chat(-100303)[0].get("started"))
    # (c) move validation on match A (411 White, 422 Black): wrong turn,
    # illegal move, valid move notifies the opponent with the new FEN
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e7e5", uid=422, name="ChessB", chat_id=-100301))
    check("v250 wrong turn rejected", any("tumhari baari nahi" in t for _, t in FakeMessage.outbox)
          and B._chess_matches_in_chat(-100301)[0]["board"].fen().startswith("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w"))
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e2e5", uid=411, name="ChessA", chat_id=-100301))
    check("v250 illegal move rejected", any("legal nahi" in t for _, t in FakeMessage.outbox))
    _botapi_calls.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e2e4", uid=411, name="ChessA", chat_id=-100301))
    _fen_a = B._chess_matches_in_chat(-100301)[0]["board"].fen()
    check("v250 valid move updates board", _fen_a.startswith("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b"),
          _fen_a)
    _after_urls = _botapi_weburls(_botapi_calls)
    check("v250 opponent notified with new fen", len(_after_urls) == 2
          and any("4P3" in u for u in _after_urls), str(_after_urls))
    # (d) Mini App move via web_app_data: Black e7e5, then wrong-turn and
    # non-player moves are rejected with the exact reason
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "match_id": _mid_a, "move": "e7e5"}), uid=422, chat_id=-100301))
    _fen_a = B._chess_matches_in_chat(-100301)[0]["board"].fen()
    check("v250 webapp move updates board", _fen_a.startswith("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w"),
          _fen_a)
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "match_id": _mid_a, "move": "e7e6"}), uid=422, chat_id=-100301))
    check("v250 webapp wrong turn rejected", any("tumhari baari nahi" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "match_id": _mid_a, "move": "e2e4"}), uid=499, chat_id=-100301))
    check("v250 webapp non-player rejected", any("tumhara nahi hai" in t for _, t in FakeMessage.outbox))
    # (e) checkmate (fool's mate, fresh match) credits +500 and removes it
    B.get_user(522, "ChessBlack")["coins"] = 1000
    B.get_user(511, "ChessWhite")["coins"] = 1000
    await B.cmd_chess(client, FakeMessage("/chess", uid=511, name="ChessW", chat_id=-100304))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=522, name="ChessB", chat_id=-100304))
    await B.cmd_chess_move(client, FakeMessage("/move f2f3", uid=511, name="ChessW", chat_id=-100304))
    await B.cmd_chess_move(client, FakeMessage("/move e7e5", uid=522, name="ChessB", chat_id=-100304))
    await B.cmd_chess_move(client, FakeMessage("/move g2g4", uid=511, name="ChessW", chat_id=-100304))
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move d8h4", uid=522, name="ChessB", chat_id=-100304))
    check("v250 checkmate ends match", not B._chess_matches_in_chat(-100304)
          and any("CHECKMATE" in t for _, t in FakeMessage.outbox))
    check("v250 checkmate winner +500", B.get_user(522)["coins"] == 1500
          and B.get_user(511)["coins"] == 1000,
          f"w={B.get_user(522)['coins']} l={B.get_user(511)['coins']}")
    check("v250 checkmate elo", B.get_user(522)["elo"] > 1200 and B.get_user(511)["elo"] < 1200)
    # (f) draw (bare kings, one move) refunds + pays +100 each
    B.get_user(611, "DrawW")["coins"] = 1000
    B.get_user(622, "DrawB")["coins"] = 1000
    await B.cmd_chess(client, FakeMessage("/chess", uid=611, name="DrawW", chat_id=-100305))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=622, name="DrawB", chat_id=-100305))
    _m_d = B._chess_matches_in_chat(-100305)[0]
    _m_d["board"] = B._chess.Board("8/8/4k3/8/8/8/4K3/8 w - - 0 1")
    FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e2e3", uid=611, name="DrawW", chat_id=-100305))
    check("v250 draw ends match", not B._chess_matches_in_chat(-100305)
          and any("Draw" in t for _, t in FakeMessage.outbox))
    check("v250 draw +100 each", B.get_user(611)["coins"] == 1100 and B.get_user(622)["coins"] == 1100,
          f"w={B.get_user(611)['coins']} b={B.get_user(622)['coins']}")
    # (g) resign: opponent wins +500
    B.get_user(711, "ResW")["coins"] = 1000
    B.get_user(722, "ResB")["coins"] = 1000
    await B.cmd_chess(client, FakeMessage("/chess", uid=711, name="ResW", chat_id=-100306))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=722, name="ResB", chat_id=-100306))
    FakeMessage.outbox.clear()
    await B.cmd_chess_resign(client, FakeMessage("/resign", uid=711, name="ResW", chat_id=-100306))
    check("v250 resign ends match", not B._chess_matches_in_chat(-100306)
          and any("resign" in t for _, t in FakeMessage.outbox))
    check("v250 resign winner +500", B.get_user(722)["coins"] == 1500
          and B.get_user(711)["coins"] == 1000)
    # (h) 2-min lobby timeout refunds the bet; a started match is untouched
    B.get_user(811, "TimeW")["coins"] = 5000
    await B.cmd_chess(client, FakeMessage("/chess 100", uid=811, name="TimeW", chat_id=-100307))
    _mid_t = B._chess_matches_in_chat(-100307)[0]["match_id"]
    check("v250 bet taken at lobby", B.get_user(811)["coins"] == 4900)
    FakeMessage.outbox.clear()
    await B._chess_lobby_timeout(_mid_t, seconds=0)
    check("v250 lobby timeout refunds bet", not B._chess_matches_in_chat(-100307)
          and B.get_user(811)["coins"] == 5000
          and any("2 minute" in t for _, t in FakeMessage.outbox))
    await B._chess_lobby_timeout(_mid_a, seconds=0)
    check("v250 timeout ignores started match", len(B._chess_matches_in_chat(-100301)) == 1)
    # (i) /end clears chess matches (waiting lobby + started match)
    await B.cmd_chess(client, FakeMessage("/chess", uid=911, name="EndW", chat_id=-100308))
    FakeMessage.outbox.clear()
    await B.cmd_end_game(client, FakeMessage("/end", uid=911, name="EndW", chat_id=-100308))
    check("v250 /end clears waiting lobby", not B._chess_matches_in_chat(-100308)
          and any("khatam" in t for _, t in FakeMessage.outbox))
    await B.cmd_end_game(client, FakeMessage("/end", uid=411, name="ChessA", chat_id=-100301))
    check("v250 /end clears started match", not B._chess_matches_in_chat(-100301))
    # (j) two concurrent matches in ONE group stay independent
    await B.cmd_chess(client, FakeMessage("/chess", uid=1011, name="Pair1W", chat_id=-100310))
    await B.cmd_chess(client, FakeMessage("/chess", uid=1033, name="Pair2W", chat_id=-100310))
    _two = B._chess_matches_in_chat(-100310)
    check("v250 two lobbies same group", len(_two) == 2, str(len(_two)))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=1022, name="Pair1B", chat_id=-100310))
    check("v250 two lobbies need button", len(B._chess_matches_in_chat(-100310)) == 2
          and sum(1 for m in B._chess_matches_in_chat(-100310) if m.get("started")) == 0)
    # join the second lobby via its own Join button, then the first one
    _mid2 = [m for m in B._chess_matches_in_chat(-100310) if m["players"][0] == 1033][0]["match_id"]
    _cbq2 = FakeCallbackQuery(f"chess:join:{_mid2}", uid=1044, name="Pair2B",
                              message=FakeMessage("/chess", uid=1033, name="Pair2W", chat_id=-100310))
    await B.chess_join_callbacks(client, _cbq2)
    _mid1 = [m for m in B._chess_matches_in_chat(-100310) if m["players"][0] == 1011][0]["match_id"]
    _cbq1 = FakeCallbackQuery(f"chess:join:{_mid1}", uid=1022, name="Pair1B",
                              message=FakeMessage("/chess", uid=1011, name="Pair1W", chat_id=-100310))
    await B.chess_join_callbacks(client, _cbq1)
    _two = B._chess_matches_in_chat(-100310)
    check("v250 both matches started", len(_two) == 2 and all(m.get("started") for m in _two))
    _m1 = [m for m in _two if m["players"][0] == 1011][0]
    _m2 = [m for m in _two if m["players"][0] == 1033][0]
    await B.cmd_chess_move(client, FakeMessage("/move e2e4", uid=1011, name="Pair1W", chat_id=-100310))
    check("v250 concurrent matches independent",
          _m1["board"].fen().startswith("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b")
          and _m2["board"].fen().startswith("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w"),
          f"m1={_m1['board'].fen()} m2={_m2['board'].fen()}")
    # (k) one user, one match: cannot start or join a second one
    FakeMessage.outbox.clear()
    await B.cmd_chess(client, FakeMessage("/chess", uid=1011, name="Pair1W", chat_id=-100310))
    check("v250 one match per user (start)", any("pehle wala khatam karo" in t for _, t in FakeMessage.outbox))
    # a fresh waiting lobby — 1011 is already in a match, so Join is refused
    await B.cmd_chess(client, FakeMessage("/chess", uid=1055, name="Pair3W", chat_id=-100310))
    _mid3 = [m for m in B._chess_matches_in_chat(-100310) if m["players"][0] == 1055][0]["match_id"]
    _cbq3 = FakeCallbackQuery(f"chess:join:{_mid3}", uid=1011, name="Pair1W",
                              message=FakeMessage("/chess", uid=1055, name="Pair3W", chat_id=-100310))
    await B.chess_join_callbacks(client, _cbq3)
    check("v250 one match per user (join)", _cbq3.answers and "pehle se ek chess match" in (_cbq3.answers[0][0] or ""),
          str(_cbq3.answers))
    check("v250 one match per user (lobby stays waiting)",
          len([m for m in B._chess_matches_in_chat(-100310) if m["players"][0] == 1055]) == 1
          and not B._chess_matches_in_chat(-100310)[-1].get("started"))
    # (l) solo Mini App chess unchanged: a solo win result still credits
    # (the v2.5.0 web_app_data gate only reroutes payloads WITH a match_id)
    _u999 = B.get_user(999, "SoloChess")
    _u999["coins"] = 2000
    await B.web_app_data_handler(client, _FakeWadMessage('{"game": "chess", "result": "win", "coins": 100}', uid=999))
    check("v250 solo chess win still credits", B.get_user(999)["coins"] == 2100,
          f"coins={B.get_user(999)['coins']}")
    # (m) web_app_data chess moves with bad payloads are ignored silently
    _before = B.get_user(999)["coins"]
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage(
        '{"game": "chess", "move": "e2e4"}', uid=999))  # no match_id
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "match_id": "chess-nope-1", "move": "e2e4"}), uid=999))  # unknown match
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "match_id": _mid2, "move": "e2e4"}), uid=1033, chat_id=-100999))  # wrong chat
    check("v250 bad chess webapp payloads ignored", B.get_user(999)["coins"] == _before
          and not FakeMessage.outbox)
    # ---- v2.6.2: board lives in the Mini App, not the group (Sanji:
    # "ye aa raha hai group me na ki mini app me"); matches survive a
    # restart (Sanji: "dono play kar sake or /end work nahi karta") ----
    # (a) start message: short, no ASCII board, Mini App buttons present.
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear(); _botapi_calls.clear()
    await B.cmd_chess(client, FakeMessage("/chess", uid=1211, name="PersistW", chat_id=-100311))
    await B.cmd_joinchess(client, FakeMessage("/joinchess", uid=1222, name="PersistB", chat_id=-100311))
    _start_calls = [p for _m, p in _botapi_calls if "CHESS SHURU" in (p.get("text") or "")]
    check("v262 start short no board", len(_start_calls) == 1
          and "```" not in _start_calls[0].get("text", "")
          and "r n b q" not in _start_calls[0].get("text", ""), str(_start_calls))
    check("v262 start has miniapp buttons",
          len([u for u in _botapi_weburls(_botapi_calls) if "match=" in u]) == 2)
    # (b) post-move message: short too, no ASCII board; /board still shows it.
    _botapi_calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_chess_move(client, FakeMessage("/move e2e4", uid=1211, name="PersistW", chat_id=-100311))
    _move_calls = [p for _m, p in _botapi_calls if "e4" in (p.get("text") or "")]
    check("v262 move msg short no board", len(_move_calls) >= 1
          and all("```" not in p.get("text", "") for p in _move_calls), str(_move_calls))
    FakeMessage.outbox.clear()
    await B.cmd_chess_board(client, FakeMessage("/board", uid=1211, name="PersistW", chat_id=-100311))
    check("v262 /board still shows ascii", any("```" in t and "r n b q" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # (c) persistence round-trip: move saved to DATA, RAM wiped (restart),
    # restore brings the match back with the same FEN; Black can move after it.
    _fen_after_e4 = B._chess_matches_in_chat(-100311)[0]["board"].fen()
    check("v262 match persisted", _fen_after_e4.startswith("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b")
          and B.DATA.get("chess_matches", {}).get(B._chess_matches_in_chat(-100311)[0]["match_id"], {}).get("fen") == _fen_after_e4)
    B._CHESS_MATCHES.clear()
    B._CHESS_RESTORED = False
    B._chess_restore()
    _restored = B._chess_matches_in_chat(-100311)
    check("v262 restore brings match back", len(_restored) == 1
          and _restored[0]["board"].fen() == _fen_after_e4
          and _restored[0]["players"] == [1211, 1222])
    await B.cmd_chess_move(client, FakeMessage("/move e7e5", uid=1222, name="PersistB", chat_id=-100311))
    check("v262 black moves after restore",
          B._chess_matches_in_chat(-100311)[0]["board"].fen().startswith(
              "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w"))
    # (d) /end after a restore clears the match from RAM *and* DATA
    # (other chats' matches stay untouched).
    await B.cmd_end_game(client, FakeMessage("/end", uid=1211, name="PersistW", chat_id=-100311))
    check("v262 /end after restore clears all", not B._chess_matches_in_chat(-100311)
          and all(s.get("chat_id") != -100311 for s in (B.DATA.get("chess_matches") or {}).values()))
    # (e) an expired waiting lobby is dropped on restore, not resurrected.
    await B.cmd_chess(client, FakeMessage("/chess", uid=1311, name="StaleW", chat_id=-100312))
    _stale = B._chess_matches_in_chat(-100312)[0]
    _stale["created"] = time.time() - 200
    B._chess_save()
    B._CHESS_MATCHES.clear()
    B._CHESS_RESTORED = False
    B._chess_restore()
    check("v262 stale lobby dropped on restore", not B._chess_matches_in_chat(-100312))
    # ---- v2.6.3: Join dabate hi Mini App khule (Sanji: "join par click
    # karte hi mini app khule ... real person ke sath") ----
    # (a) lobby carries a web_app Join button (opens the Mini App at once)
    # plus the callback Join button as fallback.
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear(); _botapi_calls.clear()
    await B.cmd_chess(client, FakeMessage("/chess", uid=1411, name="JoinAppW", chat_id=-100313))
    _mid_j = B._chess_matches_in_chat(-100313)[0]["match_id"]
    _lob_j = [p for _m, p in _botapi_calls if (p.get("text") or "").startswith("♟️ **CHESS**")]
    _kb_j = _lob_j[0].get("reply_markup", {}).get("inline_keyboard", []) if _lob_j else []
    _urls_j = [b.get("web_app", {}).get("url") for row in _kb_j for b in row if b.get("web_app")]
    _cbs_j = [b.get("callback_data") for row in _kb_j for b in row]
    check("v263 lobby webapp join button", len(_lob_j) == 1
          and any(u == B.MINIAPP_URL + "?join=" + _mid_j for u in _urls_j)
          and f"chess:join:{_mid_j}" in _cbs_j, str(_kb_j))
    # (b) joining from inside the Mini App pairs White/Black and posts the
    # start message (short, Mini App buttons).
    _botapi_calls.clear()
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "action": "join", "match_id": _mid_j}), uid=1422, chat_id=-100313))
    _m_j = B._chess_matches_in_chat(-100313)[0]
    check("v263 webapp join pairs", _m_j.get("started") and _m_j["players"] == [1411, 1422])
    check("v263 webapp join posts start", any("CHESS SHURU" in (p.get("text") or "") for _m, p in _botapi_calls))
    # (c) a webapp join with an unknown match is ignored silently.
    FakeMessage.outbox.clear()
    await B.web_app_data_handler(client, _FakeWadMessage(
        json.dumps({"game": "chess", "action": "join", "match_id": "chess-nope-2"}), uid=1433, chat_id=-100313))
    check("v263 bad webapp join ignored", not FakeMessage.outbox)
    # (d) the Mini App join screen exists: index.html reads ?join= and sends
    # the join back with sendData.
    _idx263 = open(os.path.join(os.path.dirname(B.__file__), "webapp", "index.html")).read()
    check("v263 webapp join screen", '_qp.get("join")' in _idx263
          and "joinMatchId" in _idx263, "no ?join= handling")
    check("v263 webapp join sendData", 'action: "join"' in _idx263
          and "Join as Black" in _idx263, "no in-app join button")
    B._botapi_call_sync = _orig_botapi

    # ---- v2.6.18: /playlist + /autoplay actually wired + autoplay button + /play status ----
    # Sanji 2026-11-14 08:09 IST: "/playlist wali command nahi add ki" —
    # he was RIGHT. The v2.5.5 handler branches existed, but the decorator's
    # filters.command list never included "playlist"/"autoplay", so Pyrogram
    # never routed them (the tests called cmd_music directly, which is why
    # 797 tests never caught it). Also new: autoplay toggle button on the
    # player card, ALL playlist songs tappable, and a "searching…
    # downloading" reply right after /play.
    _src2618 = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    _dec2618 = _src2618.split("async def cmd_music")[0].rsplit("@app.on_message", 1)[1]
    check("v2618 playlist routed", '"playlist"' in _dec2618, _dec2618[:200])
    check("v2618 autoplay routed", '"autoplay"' in _dec2618, _dec2618[:200])
    check("v2618 help lists playlist+autoplay",
          "/playlist" in B.HELP_TEXT and "/autoplay" in B.HELP_TEXT)

    def _t2618(n):
        return {"title": f"Song {n}", "url": f"https://youtube.com/watch?v=s{n}",
                "audio": f"https://audio.example/s{n}.m4a", "duration": 180 + n,
                "source": "youtube"}

    # (a) all 12 songs get a ▶️ button, no per-song delete, clear present
    for _n in range(1, 13):
        B.playlist_add(777101, _t2618(_n))
    _mk2618 = B.playlist_markup(777101)
    _datas2618 = _cbs_of(_mk2618)
    check("v2618 all 12 songs tappable",
          all(f"mus:plplay:{i}" in _datas2618 for i in range(12))
          and "mus:plclear" in _datas2618
          and not any(d.startswith("mus:pldel") for d in _datas2618),
          str(_datas2618))
    # (b) a full 50-song playlist: all 50 tappable, still under the
    # 100-button limit (50 play + 1 clear)
    for _n in range(13, 51):
        B.playlist_add(777101, _t2618(_n))
    _datas2618b = _cbs_of(B.playlist_markup(777101))
    check("v2618 all 50 songs tappable",
          len([d for d in _datas2618b if d.startswith("mus:plplay:")]) == 50
          and len(_datas2618b) <= 100, str(len(_datas2618b)))
    # (c) autoplay button on the player card shows the real state
    B.MUSIC.clear()
    _st2618 = B.music_state(-100601)
    _st2618["autoplay"] = True
    _cbs2618 = _cbs_of(B.music_player_markup(-100601))
    _lbl2618 = [b.text for _row in B.music_player_markup(-100601).inline_keyboard for b in _row]
    check("v2618 player autoplay button on",
          "mus:autoplay" in _cbs2618 and any("Autoplay: ON" in t for t in _lbl2618),
          str(_lbl2618))
    _st2618["autoplay"] = False
    _lbl2618b = [b.text for _row in B.music_player_markup(-100601).inline_keyboard for b in _row]
    check("v2618 player autoplay button off",
          any("Autoplay: OFF" in t for t in _lbl2618b), str(_lbl2618b))
    # (d) player text names the autoplay state
    _st2618["current"] = {"title": "Song 1", "duration": 200, "source": "youtube", "by": "Tester"}
    _st2618["playing"] = True
    check("v2618 player text autoplay off",
          "autoplay OFF" in B.music_player_text(-100601), B.music_player_text(-100601))
    # (e) tapping the autoplay button toggles it + refreshes the card
    _st2618["player_msg"] = (-100601, 4242)
    FakeMessage.edits.clear()
    await B.music_callbacks(client, FakeCallbackQuery(
        "mus:autoplay", uid=111, name="Tester",
        message=FakeMessage("player", uid=111, name="Tester", chat_id=-100601)))
    check("v2618 autoplay button toggles",
          B.music_state(-100601).get("autoplay") is True
          and FakeMessage.edits
          and "autoplay ON" in FakeMessage.edits[-1][1],
          str([e[1] for e in FakeMessage.edits]))
    # (f) /play: searching status first, deleted when the player card lands
    _real_factory2618 = B._GroupCallFactory
    _real_mkc2618 = B._music_make_client
    _real_session2618 = B.ASSISTANT_SESSION
    _real_ydl2618 = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": True})
    B.MUSIC.clear()
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    FakeApp.calls.clear()
    await B.cmd_music(client, FakeMessage("/play test gaana", uid=111, name="Tester", chat_id=-100602))
    check("v2618 play status sent",
          any("search" in t and "test gaana" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    check("v2618 play card follows status",
          any("Test Gaana" in t and "baj raha hai" in t for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    check("v2618 play status deleted",
          any(c[0] == "delete_messages" and c[1] == -100602 for c in FakeApp.calls),
          str(FakeApp.calls))
    check("v2618 play status cleared from state",
          B.music_state(-100602).get("search_msg") is None)
    # restore music fakes + tidy the test user
    B._yt_dlp = _real_ydl2618
    B._GroupCallFactory = _real_factory2618
    B._music_make_client = _real_mkc2618
    B.ASSISTANT_SESSION = _real_session2618
    B._ASSISTANT.update({"client": None, "factory": None, "started": False, "me": None, "init_started": False})
    B.MUSIC.clear()
    B.DATA["users"].pop("777101", None)
    B.save_data()

    # ---- v2.6.19: group/DM context + recent group messages + no-beg prompt
    # + tag fix (string filter was the live bug) + guarded command errors ----
    # (a) dispatch map — the REAL Pyrogram routing, not direct handler calls
    check("v2619 dispatch atag -> cmd_atag", DISPATCH_MAP.get("atag") == "cmd_atag", str(DISPATCH_MAP.get("atag")))
    check("v2619 dispatch utag -> cmd_utag", DISPATCH_MAP.get("utag") == "cmd_utag", str(DISPATCH_MAP.get("utag")))
    check("v2619 dispatch staff -> cmd_staff", DISPATCH_MAP.get("staff") == "cmd_staff", str(DISPATCH_MAP.get("staff")))
    check("v2619 dispatch report -> cmd_report", DISPATCH_MAP.get("report") == "cmd_report", str(DISPATCH_MAP.get("report")))
    check("v2619 dispatch zombies -> cmd_zombies", DISPATCH_MAP.get("zombies") == "cmd_zombies", str(DISPATCH_MAP.get("zombies")))
    check("v2619 dispatch playlist -> cmd_music", DISPATCH_MAP.get("playlist") == "cmd_music", str(DISPATCH_MAP.get("playlist")))
    check("v2619 dispatch autoplay -> cmd_music", DISPATCH_MAP.get("autoplay") == "cmd_music", str(DISPATCH_MAP.get("autoplay")))
    check("v2619 dispatch start -> cmd_start_help", DISPATCH_MAP.get("start") == "cmd_start_help", str(DISPATCH_MAP.get("start")))
    check("v2619 dispatch secretmsg -> cmd_secretmsg", DISPATCH_MAP.get("secretmsg") == "cmd_secretmsg", str(DISPATCH_MAP.get("secretmsg")))
    check("v2619 dispatch map big", len(DISPATCH_MAP) > 200, f"size={len(DISPATCH_MAP)}")
    # (b) AI_SYSTEM keeps every old rule + gains the new ones
    check("v2619 system group vs dm", "GROUP" in B.AI_SYSTEM and "DM" in B.AI_SYSTEM)
    check("v2619 system no-beg rule", "KABHI KUCH MAANGO MAT" in B.AI_SYSTEM)
    check("v2619 system owner sanji", "Sanji" in B.AI_SYSTEM)
    check("v2619 system knows commands", "/play" in B.AI_SYSTEM and "/help" in B.AI_SYSTEM)
    check("v2619 system old rules kept", "NOT an AI/bot/program" in B.AI_SYSTEM and "unless asked" not in B.AI_SYSTEM
          and "sweet desi girl" in B.AI_SYSTEM and "You are Chulbuli" in B.AI_SYSTEM)
    # (c) context helpers
    check("v2619 ctx group", "GROUP" in B._ai_chat_context("group", "moonlight", "Ravi")
          and "moonlight" in B._ai_chat_context("group", "moonlight", "Ravi"))
    check("v2619 ctx dm", "PRIVATE DM" in B._ai_chat_context("private", None, "Ravi"))
    check("v2619 ctx unknown empty", B._ai_chat_context(None, None, "Ravi") == "")
    # (d) recent group context — humans only, bot turns skipped
    B.DATA.setdefault("recent", {})["-100999"] = [
        {"u": 1, "n": "Ravi", "t": "cricket khelte hain?", "ts": 1, "m": 1, "bot": False},
        {"u": 2, "n": "Priya", "t": "haan chalo", "ts": 2, "m": 2, "bot": False},
        {"u": 0, "n": "Chulbuli", "t": "main bhi", "ts": 3, "m": 3, "bot": True},
    ]
    _rc2619 = B._recent_group_context(-100999)
    check("v2619 recent has humans", "Ravi" in _rc2619 and "Priya" in _rc2619, _rc2619)
    check("v2651 recent includes bot", "Chulbuli: main bhi" in _rc2619)
    check("v2619 recent empty", B._recent_group_context(-100998) == "")
    # (e) ai_chat_reply carries context + recent into the AI payload
    _real_key2619 = B._ai_key_for
    _real_post2619 = B._ai_post
    _cap2619 = {}
    def _fake_post2619(provider, model, messages):
        _cap2619["messages"] = messages
        return "hehe acha yaar"
    B._ai_key_for = lambda p: "sk-or-v1-fakekey1234567890"
    B._ai_post = _fake_post2619
    await B.ai_chat_reply("cricket?", "Ravi", chat_id=-100999, user_id=111,
                          chat_type="group", chat_title="moonlight")
    _sys2619 = _cap2619["messages"][0]["content"]
    check("v2619 ai sees group", "GROUP" in _sys2619 and "moonlight" in _sys2619, _sys2619[:200])
    check("v2619 ai sees recent", "Ravi" in _sys2619 and "cricket khelte hain?" in _sys2619)
    await B.ai_chat_reply("hi", "Ravi", chat_id=-100123, user_id=111, chat_type="private")
    _sys2619b = _cap2619["messages"][0]["content"]
    check("v2619 ai sees dm", "PRIVATE DM" in _sys2619b)
    check("v2619 ai dm no recent", "isi ke hisab se jawab do" not in _sys2619b)
    await B.chat_reply_ai("cricket?", "Ravi", chat_id=-100999, user_id=111,
                          chat_type="group", chat_title="moonlight")
    _sys2619c = _cap2619["messages"][0]["content"]
    check("v2619 chat_reply_ai passes ctx", "GROUP" in _sys2619c and "moonlight" in _sys2619c)
    B._ai_key_for = _real_key2619
    B._ai_post = _real_post2619
    # (f) /atag — the string-filter bug: real Pyrogram raises AttributeError
    # on filter.value; the strict fake reproduces it, the enum fix survives it
    FakeApp.members_override = [
        FakeChatMember(FakeUser(7966027018, "Sanji"), "owner"),
        FakeChatMember(FakeUser(222, "Admin2"), "administrator"),
        FakeChatMember(FakeUser(333, "Ravi"), "member"),
    ]
    FakeMessage.outbox.clear()
    await B.cmd_atag(FakeApp(), FakeMessage("/atag hello", uid=7966027018, name="Sanji", chat_id=-100123))
    check("v2619 atag tags admins", any("Sanji" in t and "Admin2" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    check("v2619 atag skips members", not any("Ravi" in t for _, t in FakeMessage.outbox))
    check("v2619 atag no failure line", not any("Tag nahi kar payi" in t for _, t in FakeMessage.outbox))
    _real_isadmin2619 = B.is_chat_admin
    async def _not_admin2619(client, chat_id, user_id):
        return False
    B.is_chat_admin = _not_admin2619
    FakeMessage.outbox.clear()
    await B.cmd_atag(FakeApp(), FakeMessage("/atag hello", uid=333, name="Ravi", chat_id=-100123))
    check("v2619 atag non-admin blocked", any("Sirf admins" in t for _, t in FakeMessage.outbox))
    B.is_chat_admin = _real_isadmin2619
    # (g) /utag — RECENT enumeration, batches of 15, bots skipped, count honest
    _users2619 = [FakeChatMember(FakeUser(1000 + i, f"User{i}"), "member") for i in range(9)]
    _bot2619 = FakeUser(9999, "SomeBot")
    _bot2619.is_bot = True
    FakeApp.members_override = _users2619 + [FakeChatMember(_bot2619, "member")]
    FakeMessage.outbox.clear()
    await B.cmd_utag(FakeApp(), FakeMessage("/utag attention", uid=7966027018, name="Sanji", chat_id=-100123))
    _tagmsgs2619 = [t for _, t in FakeMessage.outbox if t.startswith("📣 attention")]
    check("v2637 utag batches 15 (9 in one)", len(_tagmsgs2619) == 1, f"got {len(_tagmsgs2619)}")
    check("v2619 utag counts 9", any("9 members ko tag kar diya" in t for _, t in FakeMessage.outbox))
    check("v2619 utag skips bots", not any("SomeBot" in t for _, t in FakeMessage.outbox))
    # (h) /utag with nobody to tag says so honestly (old code went silent)
    FakeApp.members_override = []
    FakeMessage.outbox.clear()
    await B.cmd_utag(FakeApp(), FakeMessage("/utag hi", uid=7966027018, name="Sanji", chat_id=-100123))
    check("v2619 utag zero honest", any("koi member nahi mila" in t for _, t in FakeMessage.outbox))
    FakeApp.members_override = None
    # (i) /staff + /report — same string-filter bug, same enum fix
    FakeApp.members_override = [
        FakeChatMember(FakeUser(7966027018, "Sanji"), "owner"),
        FakeChatMember(FakeUser(222, "Admin2"), "administrator"),
        FakeChatMember(FakeUser(333, "Ravi"), "member"),
    ]
    FakeMessage.outbox.clear()
    await B.cmd_staff(FakeApp(), FakeMessage("/staff", uid=7966027018, name="Sanji", chat_id=-100123))
    check("v2619 staff lists admins", any("Group Staff" in t and "Sanji" in t for _, t in FakeMessage.outbox))
    check("v2619 staff no failure", not any("nahi nikaal payi" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_report(FakeApp(), FakeMessage("/report spam hai", uid=111, name="Tester", chat_id=-100123,
                                              reply_to=FakeMessage("bad msg", uid=333, name="Ravi")))
    check("v2619 report tags admins", any("Report" in t and "Sanji" in t for _, t in FakeMessage.outbox))
    FakeApp.members_override = None
    # (j) @guarded — a crashing command is recorded, the owner is DM'd
    # (throttled), the user gets one friendly line, nothing propagates
    async def _boom2619(client, message):
        raise RuntimeError("boom-test-2619")
    _wrapped2619 = B.guarded(_boom2619)
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    await _wrapped2619(FakeApp(), FakeMessage("/boom", uid=111, chat_id=-100123))
    check("v2619 guarded records", len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "boom"
          and "RuntimeError" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    check("v2619 guarded tells user", any("gadbad" in t for _, t in FakeMessage.outbox))
    check("v2619 guarded dms owner", any(cid == B.OWNER_ID for cid, _ in FakeMessage.outbox))
    await _wrapped2619(FakeApp(), FakeMessage("/boom", uid=111, chat_id=-100123))
    check("v2619 guarded throttles dm", sum(1 for cid, _ in FakeMessage.outbox if cid == B.OWNER_ID) == 1
          and len(B._CMD_ERRORS) == 2)
    async def _flood2619(client, message):
        raise FloodWait(5)
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    await B.guarded(_flood2619)(FakeApp(), FakeMessage("/flood", uid=111, chat_id=-100123))
    check("v2619 guarded floodwait recorded", len(B._CMD_ERRORS) == 1 and "FloodWait" in B._CMD_ERRORS[0]["err"])
    check("v2619 guarded floodwait no dm", not any(cid == B.OWNER_ID for cid, _ in FakeMessage.outbox))
    # (k) owner panel shows the error + the errors screen lists it
    B._CMD_ERRORS.clear()
    B.record_command_error("utag", RuntimeError("boom-test-2619"), None)
    check("v2619 panel shows last error", "Last command error" in B.owner_panel_text()
          and "utag" in B.owner_panel_text())
    _q2619 = FakeCallbackQuery("own:cmderrors", uid=B.OWNER_ID,
                               message=FakeMessage("/start", uid=B.OWNER_ID))
    FakeMessage.edits.clear()
    await B.owner_callbacks(FakeApp(), _q2619)
    check("v2619 cmderrors screen", any("Command errors" in t and "utag" in t for _, t, _ in FakeMessage.edits),
          str([t[:60] for _, t, _ in FakeMessage.edits]))
    # (l) live bug (Sanji, 2026-11-15): group me "hello guys" -> "arre guys? yahan sirf
    # main hun, chulbuli 😏 kisse baat kar raha hai?" — group me akeli hone ka
    # daava + har reply me apna naam, dono bot jaise lage. Prompt + gate fix.
    check("v2619 system no alone in group", "sab dekh rahe hain" in B.AI_SYSTEM
          and "yahan sirf main hun" in B.AI_SYSTEM)
    check("v2619 system no name every msg", "APNA NAAM HAR MESSAGE ME MAT BOLO" in B.AI_SYSTEM)
    _bad2619 = "arre guys? yahan sirf main hun, chulbuli 😏 kisse baat kar raha hai?"
    check("v2619 gate rejects live bug", B._ai_reply_ok(_bad2619, "hello guys", "group") is False)
    check("v2619 gate dm untouched", B._ai_reply_ok(_bad2619, "hello guys", "private") is True)
    check("v2619 gate identity ok", B._ai_reply_ok("main Chulbuli hun, tumhe kya lagta hai?",
          "tum kaun ho?", "group") is True)
    check("v2619 gate normal group ok", B._ai_reply_ok("hiee guys, miss kiya tum sabko",
          "hello guys", "group") is True)
    # v2.6.47 (live bug, Dec 11): the old group rule rejected ANY reply
    # naming herself, so a friendly self-introduction greeting from a
    # small model died in the gate and the whole AI chain failed
    # (groq/allam-2-7b: "Hello there! ... I'm Chulbuli, your friendly ...").
    # Greetings that name herself now pass; the alone-claim still fails.
    check("v2647 gate greeting self-intro group ok",
          B._ai_reply_ok("hello there! welcome to our friendly chat! i'm chulbuli, your friendly chat buddy 🙂",
                         "hi", "group") is True)
    check("v2647 gate greeting self-intro dm ok",
          B._ai_reply_ok("hello there! welcome to our friendly chat! i'm chulbuli, your friendly chat buddy 🙂",
                         "hi", "private") is True)
    check("v2647 gate alone claim still rejected",
          B._ai_reply_ok(_bad2619, "hello guys", "group") is False)
    check("v2647 gate refusal still rejected",
          B._ai_reply_ok("I'm sorry, but I can't help with that.", "hi", "group") is False)
    # end-to-end: the buggy reply is rejected, the next model answers
    _replies2619 = [_bad2619, "hiee guys, miss kiya tum sabko"]
    def _fake_post2619b(provider, model, messages):
        return _replies2619.pop(0) if _replies2619 else None
    B._ai_key_for = lambda p: "sk-or-v1-fakekey1234567890"
    B._ai_post = _fake_post2619b
    _got2619 = await B.ai_chat_reply("hello guys", "Ravi", chat_id=-100999, user_id=111,
                                     chat_type="group", chat_title="moonlight")
    check("v2619 ai skips bad reply", _got2619 == "hiee guys miss kiya tum sabko", str(_got2619))
    B._ai_key_for = _real_key2619
    B._ai_post = _real_post2619
    B._CMD_ERRORS.clear()
    B.DATA.get("recent", {}).pop("-100999", None)

    # (m) v2.6.20 — data must SURVIVE redeploys (Sanji, 2026-11-15: "har bar
    # data save rahe, har update ke bad data delete ho jati hai"). The
    # container filesystem is wiped on every Railway deploy, so DATA_FILE
    # must be honoured from CHULBULI_DATA_FILE (the Railway volume path).
    _seed2620 = "/tmp/chulbuli-persist-test.json"
    with open(_seed2620, "w", encoding="utf-8") as _fh2620:
        json.dump({"users": {"123": {"name": "Test", "coins": 1000}},
                   "chats": {}}, _fh2620)
    _env2620 = dict(os.environ)
    _env2620["CHULBULI_DATA_FILE"] = _seed2620
    _proc2620 = subprocess.run(
        [sys.executable, "-c", "import bot as B; print('DATA_FILE=' + B.DATA_FILE)"],
        capture_output=True, text=True, timeout=120,
        cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), "chulbuli-bot"),
        env=_env2620)
    check("v2620 env var honored", f"DATA_FILE={_seed2620}" in _proc2620.stdout,
          _proc2620.stdout[-300:] + _proc2620.stderr[-300:])
    check("v2620 seeded user loads", "1 users" in _proc2620.stdout
          and _seed2620 in _proc2620.stdout, _proc2620.stdout[-300:])
    check("v2620 default is data.json", "data.json" in B.DATA_FILE)
    try:
        os.remove(_seed2620)
    except OSError:
        pass

    # (n) v2.6.21 — YouTube first, ANY YouTube failure -> SoundCloud
    # (Sanji, 2026-11-15: "pahle youtube par search kre, waha na mile ya
    # error ho to us ko use kare"). Before: the fallback only fired on the
    # exact "youtube_blocked" error; "not found" / "search failed" gave up
    # without trying SoundCloud at all.
    class _ScYDL2621:
        calls = []
        mode = "yt_notfound_sc_ok"

        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            type(self).calls.append(src)
            if src.startswith("scsearch1:"):
                if type(self).mode.endswith("_sc_notfound"):
                    return {"entries": []}
                return {"title": "SC Gaana",
                        "webpage_url": "https://soundcloud.com/test/sc-gaana",
                        "url": "https://audio.example/sc.m4a", "duration": 210}
            if type(self).mode == "yt_ok":
                return {"title": "YT Gaana", "webpage_url": "https://youtube.com/watch?v=ytok",
                        "url": "https://audio.example/yt.m4a", "duration": 200}
            if type(self).mode == "yt_error_sc_ok":
                raise Exception("ERROR: [youtube] x: HTTP Error 500")
            if type(self).mode == "yt_direct_fail":
                raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")
            return {"entries": []}  # yt_notfound_* modes

    _saved_ydl2621 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _ScYDL2621})
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_notfound_sc_ok"
    _t2621 = await B.resolve_track("koi gaana")
    check("v2621 notfound falls back to sc", _t2621.get("source") == "soundcloud", str(_t2621))
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_error_sc_ok"
    _t2621b = await B.resolve_track("koi gaana")
    check("v2621 generic error falls back to sc", _t2621b.get("source") == "soundcloud", str(_t2621b))
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_notfound_sc_notfound"
    try:
        await B.resolve_track("koi gaana")
        check("v2621 both fail raises original", False)
    except B.MusicError as _e2621:
        check("v2621 both fail raises original", str(_e2621) == "not found", str(_e2621))
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_direct_fail"
    try:
        await B.resolve_track("https://youtube.com/watch?v=abc123")
        check("v2621 direct link no sc search", False)
    except B.MusicError as _e2621:
        check("v2621 direct link no sc search",
              str(_e2621) == "youtube_blocked"
              and not any(c.startswith("scsearch1:") for c in _ScYDL2621.calls),
              str(_e2621))
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_ok"
    _t2621c = await B.resolve_track("koi gaana")
    check("v2621 youtube wins no sc call",
          _t2621c.get("source") == "youtube"
          and not any(c.startswith("scsearch1:") for c in _ScYDL2621.calls), str(_t2621c))
    B._yt_dlp = _saved_ydl2621
    # download phase: a generic YouTube download error also falls back
    _real_extract2621 = B._yt_extract
    _sc_info2621 = {"title": "SC Gaana", "webpage_url": "https://soundcloud.com/x/sc-gaana",
                    "url": "https://audio.example/sc.mp3", "duration": 180}
    B._yt_extract = lambda src, **kw: dict(_sc_info2621)
    _yt_track2621 = {"title": "YT Gaana", "url": "https://youtube.com/watch?v=yt1",
                     "audio": "https://audio.example/yt1.m4a", "duration": 200,
                     "source": "youtube", "by": "Tester", "by_id": 111}
    _real_factory2621 = B._GroupCallFactory
    _real_mkc2621 = B._music_make_client
    _real_session2621 = B.ASSISTANT_SESSION
    _real_ydl2621b = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False,
                         "me": None, "init_started": True})
    B.MUSIC.clear()
    _real_dl_audio2621 = B._music_download_audio
    _dl_calls2621 = {"n": 0}

    async def _dl_once2621(track):
        _dl_calls2621["n"] += 1
        if _dl_calls2621["n"] == 1:
            raise B.MusicError("download failed: HTTP Error 403")
        return await _real_dl_audio2621(track)

    B._music_download_audio = _dl_once2621
    await B._music_ensure_assistant()
    B.music_queue_add(-100508, dict(_yt_track2621))
    await B._music_play_next(-100508)
    _st508n = B.music_state(-100508)
    check("v2621 download error falls back to sc",
          _st508n.get("playing") is True
          and _st508n.get("current", {}).get("source") == "soundcloud"
          and _st508n.get("current", {}).get("title") == "SC Gaana",
          str(_st508n.get("current")))
    # queue note is neutral now (no "block kar raha hai" claim)
    FakeMessage.outbox.clear()
    await B._music_enqueue_track(-100508, dict(_sc_info2621, source="soundcloud",
                                               by="Tester", by_id=111),
                                 FakeMessage("/play sc gaana", uid=111, name="Tester",
                                             chat_id=-100508))
    check("v2621 queue note neutral",
          any("SoundCloud se" in t for _, t in FakeMessage.outbox)
          and not any("block kar raha hai" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # a voice-call error is NOT a download error: no SoundCloud retry
    _real_stream2621 = B._music_stream_track
    _real_scfb2621 = B._music_sc_fallback
    _sc_calls2621 = {"n": 0}

    def _sc_count2621(track):
        _sc_calls2621["n"] += 1
        return _real_scfb2621(track)

    async def _stream_vc_fail2621(chat_id, track):
        raise B.MusicError("group me koi voice chat nahi hai — pehle VC start karo 🙂")

    B._music_sc_fallback = _sc_count2621
    B._music_stream_track = _stream_vc_fail2621
    B.MUSIC.clear()
    B.music_queue_add(-100509, dict(_yt_track2621))
    await B._music_play_next(-100509)
    check("v2621 vc error no sc retry",
          _sc_calls2621["n"] == 0
          and B.music_state(-100509).get("playing") is False
          and B.music_state(-100509).get("current") is None,
          str(_sc_calls2621))
    B._music_stream_track = _real_stream2621
    B._music_sc_fallback = _real_scfb2621
    B._music_download_audio = _real_dl_audio2621
    B._yt_extract = _real_extract2621
    B._yt_dlp = _real_ydl2621b
    B._GroupCallFactory = _real_factory2621
    B._music_make_client = _real_mkc2621
    B.ASSISTANT_SESSION = _real_session2621

    # (o) v2.6.22 — the SoundCloud fallback must LOG the YouTube reason
    # (Sanji's live "Motu Patlu" play fell back silently — the Railway
    # logs couldn't say why YouTube failed).
    _saved_ydl2622 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _ScYDL2621})
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_notfound_sc_ok"
    _buf2622 = io.StringIO()
    with contextlib.redirect_stdout(_buf2622):
        _t2622 = await B.resolve_track("koi gaana")
    check("v2622 fallback logs youtube reason",
          "youtube search failed (not found), trying next source" in _buf2622.getvalue()
          and _t2622.get("source") == "soundcloud", _buf2622.getvalue())
    _ScYDL2621.calls.clear()
    _ScYDL2621.mode = "yt_notfound_sc_notfound"
    _buf2622b = io.StringIO()
    try:
        with contextlib.redirect_stdout(_buf2622b):
            await B.resolve_track("koi gaana")
        check("v2622 both fail logs reason", False)
    except B.MusicError as _e2622:
        check("v2622 both fail logs reason",
              "all sources failed" in _buf2622b.getvalue()
              and str(_e2622) == "not found", _buf2622b.getvalue())
    B._yt_dlp = _saved_ydl2622

    # (p) v2.6.23 — similar-song autoplay + owner DM for music errors
    # (Sanji, 2026-11-15: autoplay ON ho to jo song chal raha ho us jese
    # songs automatically chale; aur jab bhi koi error aaye to owner ke
    # DM me bataye.)
    _cur2623 = {"title": "Motu Patlu | Title Track",
                "url": "https://youtube.com/watch?v=cur1",
                "audio": "https://audio.example/cur.m4a", "duration": 159,
                "source": "youtube", "by": "Tester", "by_id": 999223}
    _sim_entries2623 = [
        {"title": "Motu Patlu | Title Track | Kids Songs",
         "webpage_url": "https://youtube.com/watch?v=cur1",
         "url": "https://audio.example/cur.m4a", "duration": 159},
        {"title": "Motu Patlu - Chhota Bheem Song",
         "webpage_url": "https://youtube.com/watch?v=sim1",
         "url": "https://audio.example/sim1.m4a", "duration": 180},
        {"title": "Motu Patlu - Cartoon Song",
         "webpage_url": "https://youtube.com/watch?v=sim2",
         "url": "https://audio.example/sim2.m4a", "duration": 200},
    ]
    _extract_calls2623 = []
    _real_extract2623 = B._yt_extract

    def _extract_sim2623(src, **kw):
        _extract_calls2623.append(src)
        if src.startswith("scsearch5:"):
            return {"entries": [_sim_entries2623[1]]}
        return {"entries": list(_sim_entries2623)}

    B._yt_extract = _extract_sim2623
    _st510 = B.music_state(-100510)
    _st510["current"] = dict(_cur2623)
    _st510.pop("autoplay_seen", None)
    _sim2623 = B._music_similar_pick(-100510)
    check("v2623 similar skips current",
          _sim2623 is not None and _sim2623.get("title") == "Motu Patlu - Chhota Bheem Song"
          and _sim2623.get("source") == "youtube" and _sim2623.get("autoplay") is True
          and _sim2623.get("by_id") == 999223
          and _extract_calls2623 and _extract_calls2623[0].startswith("ytsearch5:"),
          str(_sim2623))
    check("v2623 similar remembers seen",
          "https://youtube.com/watch?v=sim1" in _st510.get("autoplay_seen", [])
          and "https://youtube.com/watch?v=cur1" in _st510.get("autoplay_seen", []),
          str(_st510.get("autoplay_seen")))
    # YouTube fails -> same SoundCloud search (v2.6.21 rule)
    def _extract_yt_fail2623(src, **kw):
        _extract_calls2623.append(src)
        if src.startswith("ytsearch5:"):
            raise B.MusicError("search failed: x")
        return {"entries": [_sim_entries2623[2]]}

    B._yt_extract = _extract_yt_fail2623
    _st510["current"] = dict(_cur2623)
    _st510.pop("autoplay_seen", None)
    _sim2623b = B._music_similar_pick(-100510)
    check("v2623 similar yt fail falls back to sc",
          _sim2623b is not None and _sim2623b.get("source") == "soundcloud"
          and _sim2623b.get("title") == "Motu Patlu - Cartoon Song", str(_sim2623b))
    # everything found already played -> history forgotten, first other
    # result taken instead of ending playback
    B._yt_extract = _extract_sim2623
    _st510["current"] = dict(_cur2623)
    _st510["autoplay_seen"] = ["https://youtube.com/watch?v=sim1",
                               "https://youtube.com/watch?v=sim2"]
    _sim2623c = B._music_similar_pick(-100510)
    check("v2623 similar all seen forgets history",
          _sim2623c is not None and _sim2623c.get("title") == "Motu Patlu - Chhota Bheem Song"
          and _st510.get("autoplay_seen") == ["https://youtube.com/watch?v=cur1",
                                               "https://youtube.com/watch?v=sim1"],
          str(_sim2623c))
    # both fail -> None; no current track -> None
    def _extract_always_fail2623(src, **kw):
        raise B.MusicError("search failed")

    B._yt_extract = _extract_always_fail2623
    _st510["current"] = dict(_cur2623)
    check("v2623 similar both fail none", B._music_similar_pick(-100510) is None)
    _st510["current"] = None
    check("v2623 similar no current none", B._music_similar_pick(-100510) is None)
    B._yt_extract = _real_extract2623
    # play_next: empty playlist -> similar song actually plays
    _real_factory2623 = B._GroupCallFactory
    _real_mkc2623 = B._music_make_client
    _real_session2623 = B.ASSISTANT_SESSION
    _real_ydl2623 = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False,
                         "me": None, "init_started": True})
    B.MUSIC.clear()
    _extract_calls2623.clear()
    B._yt_extract = _extract_sim2623
    await B._music_ensure_assistant()
    _st510b = B.music_state(-100510)
    _st510b["current"] = dict(_cur2623)
    _st510b["playing"] = True
    await B._music_play_next(-100510)
    _st510c = B.music_state(-100510)
    check("v2623 play_next similar plays",
          _st510c.get("playing") is True
          and _st510c.get("current", {}).get("title") == "Motu Patlu - Chhota Bheem Song"
          and _st510c.get("current", {}).get("source") == "youtube", str(_st510c.get("current")))
    # playlist still wins when it has a next song (no search at all)
    _extract_calls2623.clear()
    B.playlist_add(999224, {"title": "Playlist Gaana 1",
                            "url": "https://youtube.com/watch?v=pl1",
                            "audio": "https://audio.example/pl1.m4a", "duration": 100, "source": "youtube"})
    B.playlist_add(999224, {"title": "Playlist Gaana 2",
                            "url": "https://youtube.com/watch?v=pl2",
                            "audio": "https://audio.example/pl2.m4a", "duration": 110, "source": "youtube"})
    _st511 = B.music_state(-100511)
    _st511["current"] = {"title": "Playlist Gaana 1",
                         "url": "https://youtube.com/watch?v=pl1",
                         "audio": "https://audio.example/pl1.m4a", "duration": 100,
                         "source": "youtube", "by": "Tester2", "by_id": 999224}
    _st511["playing"] = True
    await B._music_play_next(-100511)
    _st511b = B.music_state(-100511)
    check("v2623 playlist still wins over similar",
          _st511b.get("playing") is True
          and _st511b.get("current", {}).get("title") == "Playlist Gaana 2"
          and not _extract_calls2623, str(_st511b.get("current")))
    # owner DM: /play YouTube resolve fails -> owner DM'd with the query
    _real_resolve2623 = B.resolve_track

    async def _resolve_blocked2623(q):
        raise B.MusicError("youtube_blocked")

    B.resolve_track = _resolve_blocked2623
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    await B.cmd_music(FakeApp(), FakeMessage("/play motu patlu", uid=111, name="Tester", chat_id=-100123))
    check("v2623 play resolve fail records",
          len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "play"
          and "youtube_blocked" in B._CMD_ERRORS[0]["err"]
          and "query: motu patlu" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    check("v2623 play resolve fail dms owner",
          any(cid == B.OWNER_ID and "youtube_blocked" in t and "motu patlu" in t
              for cid, t in FakeMessage.outbox), str(FakeMessage.outbox))
    check("v2623 play resolve fail tells user",
          any("block kar diya" in t for _, t in FakeMessage.outbox))
    B.resolve_track = _real_resolve2623
    # owner DM: download fails AND SoundCloud retry fails -> owner DM'd
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()

    def _extract_dl_fail2623(src, **kw):
        raise B.MusicError("youtube_blocked")

    B._yt_extract = _extract_dl_fail2623
    _real_dl2623 = B._music_download_audio

    async def _dl_always_fail2623(track):
        raise B.MusicError("download failed: HTTP Error 403")

    B._music_download_audio = _dl_always_fail2623
    _st512 = B.music_state(-100512)
    B.music_queue_add(-100512, dict(_cur2623, by="Tester", by_id=999225))
    await B._music_play_next(-100512)
    check("v2623 download fail records",
          len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "play"
          and "download failed" in B._CMD_ERRORS[0]["err"]
          and "track: Motu Patlu" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    check("v2623 download fail dms owner",
          any(cid == B.OWNER_ID and "download failed" in t for cid, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    check("v2623 download fail stops",
          B.music_state(-100512).get("playing") is False
          and B.music_state(-100512).get("current") is None)
    B._music_download_audio = _real_dl2623
    B._yt_extract = _real_extract2623
    B._yt_dlp = _real_ydl2623
    B._GroupCallFactory = _real_factory2623
    B._music_make_client = _real_mkc2623
    B.ASSISTANT_SESSION = _real_session2623

    # (q) v2.6.24 — YouTube search fix + owner DM on fallback
    # (Sanji, 2026-11-15: Motu Patlu STILL came from SoundCloud — the
    # Railway log showed the search died with "Requested format is not
    # available" even though the search page found the video.)
    class _NoFmtYDL2624:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            return {"entries": [{"title": "Koi Gaana",
                                 "webpage_url": "https://youtube.com/watch?v=abc",
                                 "url": "https://audio.example/x.m4a", "duration": 100}]}

    _saved_ydl2624 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _NoFmtYDL2624})
    _NoFmtYDL2624.calls.clear()
    _info2624 = B._yt_extract("ytsearch1:koi gaana")
    check("v2624 search opts have no format",
          bool(_NoFmtYDL2624.calls) and "format" not in _NoFmtYDL2624.calls[0]
          and (_info2624.get("entries") or [{}])[0].get("title") == "Koi Gaana",
          str(_NoFmtYDL2624.calls[0] if _NoFmtYDL2624.calls else "no call"))

    class _FmtErrYDL2624:
        calls = []
        mode = "retry_ok"

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            if type(self).mode == "retry_ok" and len(type(self).calls) == 1:
                raise Exception("ERROR: [youtube] abc: Requested format is not available. "
                                "Use --list-formats for a list of available formats")
            if type(self).mode == "always_fail":
                raise Exception("ERROR: [youtube] abc: Requested format is not available. "
                                "Use --list-formats for a list of available formats")
            return {"entries": [{"title": "Retry Gaana",
                                 "webpage_url": "https://youtube.com/watch?v=retry",
                                 "url": "https://audio.example/retry.m4a", "duration": 180}]}

    B._yt_dlp = type("Y", (), {"YoutubeDL": _FmtErrYDL2624})
    _FmtErrYDL2624.calls.clear()
    _FmtErrYDL2624.mode = "retry_ok"
    _info2624b = B._yt_extract("ytsearch1:retry gaana")
    check("v2624 format error retries mweb tv web",
          len(_FmtErrYDL2624.calls) == 2
          and _FmtErrYDL2624.calls[1].get("extractor_args", {}).get("youtube", {}).get("player_client") == ["mweb", "tv", "web"]
          and (_info2624b.get("entries") or [{}])[0].get("title") == "Retry Gaana",
          str(len(_FmtErrYDL2624.calls)))
    _FmtErrYDL2624.calls.clear()
    _FmtErrYDL2624.mode = "always_fail"
    try:
        B._yt_extract("ytsearch1:retry gaana")
        check("v2624 format error both fail blocked", False)
    except B.MusicError as _e2624:
        check("v2624 format error both fail blocked", str(_e2624) == "youtube_blocked", str(_e2624))
    B._yt_dlp = _saved_ydl2624
    _real_extract2624 = B._yt_extract

    def _extract_fb2624(src, **kw):
        if src.startswith("ytsearch1:"):
            raise B.MusicError("search failed: ERROR: [youtube] abc: Requested format is not available")
        return {"entries": [{"title": "SC Gaana",
                             "webpage_url": "https://soundcloud.com/x/sc-gaana",
                             "url": "https://audio.example/sc.m4a", "duration": 210}]}

    B._yt_extract = _extract_fb2624
    _t2624 = await B.resolve_track("motu patlu")
    check("v2624 fallback carries reason",
          _t2624.get("source") == "soundcloud"
          and _t2624.get("fallback_from") == "youtube"
          and "Requested format is not available" in (_t2624.get("fallback_reason") or ""),
          str(_t2624))
    B._yt_extract = _real_extract2624
    _real_factory2624 = B._GroupCallFactory
    _real_mkc2624 = B._music_make_client
    _real_session2624 = B.ASSISTANT_SESSION
    _real_ydl2624b = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False,
                         "me": None, "init_started": True})
    B.MUSIC.clear()
    _real_resolve2624 = B.resolve_track

    async def _resolve_fb2624(q):
        return {"title": "SC Gaana", "url": "https://soundcloud.com/x/sc-gaana",
                "audio": "https://audio.example/sc.m4a", "duration": 210,
                "source": "soundcloud", "by": "", "by_id": 0,
                "fallback_from": "youtube",
                "fallback_reason": "search failed: Requested format is not available"}

    B.resolve_track = _resolve_fb2624
    await B._music_ensure_assistant()
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    await B.cmd_music(FakeApp(), FakeMessage("/play motu patlu", uid=111, name="Tester", chat_id=-100123))
    check("v2624 fallback dms owner",
          any(cid == B.OWNER_ID and "youtube failed" in t and "motu patlu" in t
              for cid, t in FakeMessage.outbox), str(FakeMessage.outbox))
    check("v2624 fallback records",
          len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "play"
          and "youtube failed" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    check("v2624 fallback still plays",
          B.music_state(-100123).get("playing") is True
          and B.music_state(-100123).get("current", {}).get("source") == "soundcloud")
    B.resolve_track = _real_resolve2624
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    _real_dl2624 = B._music_download_audio
    _dl_calls2624 = {"n": 0}

    async def _dl_once2624(track):
        _dl_calls2624["n"] += 1
        if _dl_calls2624["n"] == 1:
            raise B.MusicError("download failed: HTTP Error 403")
        return await _real_dl2624(track)

    B._music_download_audio = _dl_once2624
    _real_scfb2624 = B._music_sc_fallback

    def _scfb2624(track):
        return {"title": "SC Gaana", "url": "https://soundcloud.com/x/sc-gaana",
                "audio": "https://audio.example/sc.m4a", "duration": 210,
                "source": "soundcloud", "by": "Tester", "by_id": 999226}

    B._music_sc_fallback = _scfb2624
    B.MUSIC.clear()
    await B._music_ensure_assistant()
    B.music_queue_add(-100513, dict(_cur2623, by="Tester", by_id=999226))
    await B._music_play_next(-100513)
    _st513b = B.music_state(-100513)
    check("v2624 download fallback plays sc",
          _st513b.get("playing") is True
          and _st513b.get("current", {}).get("source") == "soundcloud"
          and _st513b.get("current", {}).get("title") == "SC Gaana", str(_st513b.get("current")))
    check("v2624 download fallback dms owner",
          any(cid == B.OWNER_ID and "youtube download failed" in t and "Motu Patlu" in t
              for cid, t in FakeMessage.outbox), str(FakeMessage.outbox))
    check("v2624 download fallback records",
          len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "play"
          and "youtube download failed" in B._CMD_ERRORS[0]["err"]
          and "track: Motu Patlu" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    B._music_download_audio = _real_dl2624
    B._music_sc_fallback = _real_scfb2624
    B._yt_dlp = _real_ydl2624b
    B._GroupCallFactory = _real_factory2624
    B._music_make_client = _real_mkc2624
    B.ASSISTANT_SESSION = _real_session2624

    # (r) v2.6.26 — flat YouTube search (extract_flat) + cookie clients
    # (Sanji, 2026-11-15: v2.6.25's py-yt-search never loaded on Railway —
    # 0.8.2 needs Python >=3.10 and 0.6.2 does not import on 3.9 at all.
    # extract_flat does the same job with yt-dlp alone: search entries
    # come back shallow, never re-extracted as full videos.)
    _real_extract2626 = B._yt_extract

    class _FlatYDL2626:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            return {"entries": [{"id": "WrxYRXH2ceg",
                                 "title": "Motu Patlu Ka Twins Carnival",
                                 "duration": 1334,
                                 "url": "https://www.youtube.com/watch?v=WrxYRXH2ceg",
                                 "webpage_url": None}]}

    _saved_ydl2626 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _FlatYDL2626})
    _FlatYDL2626.calls.clear()
    _info2626 = B._yt_extract("ytsearch1:motu patlu", flat=True)
    check("v2626 flat search opts",
          bool(_FlatYDL2626.calls) and _FlatYDL2626.calls[0].get("extract_flat") is True
          and (_info2626.get("entries") or [{}])[0].get("title") == "Motu Patlu Ka Twins Carnival",
          str(_FlatYDL2626.calls[0] if _FlatYDL2626.calls else "no call"))
    B._yt_dlp = _saved_ydl2626

    def _extract_flat2626(src, **kw):
        if src.startswith("ytsearch1:"):
            return {"entries": [{"id": "WrxYRXH2ceg",
                                 "title": "Motu Patlu Ka Twins Carnival",
                                 "duration": 1334,
                                 "url": "https://www.youtube.com/watch?v=WrxYRXH2ceg",
                                 "webpage_url": None}]}
        return {"entries": [{"title": "SC Gaana",
                             "webpage_url": "https://soundcloud.com/x/sc-gaana",
                             "url": "https://audio.example/sc.m4a", "duration": 210}]}

    B._yt_extract = _extract_flat2626
    _t2626 = await B.resolve_track("motu patlu")
    check("v2626 flat search resolves youtube",
          _t2626.get("source") == "youtube"
          and _t2626.get("title") == "Motu Patlu Ka Twins Carnival"
          and _t2626.get("duration") == 1334
          and _t2626.get("url") == "https://www.youtube.com/watch?v=WrxYRXH2ceg"
          and _t2626.get("audio") == "https://www.youtube.com/watch?v=WrxYRXH2ceg"
          and "fallback_from" not in _t2626, str(_t2626))

    def _extract_flat_fail2626(src, **kw):
        if src.startswith("ytsearch1:"):
            raise B.MusicError("search failed: ERROR: [youtube] x: Sign in to confirm you're not a bot")
        return {"entries": [{"title": "SC Gaana",
                             "webpage_url": "https://soundcloud.com/x/sc-gaana",
                             "url": "https://audio.example/sc.m4a", "duration": 210}]}

    B._yt_extract = _extract_flat_fail2626
    _t2626b = await B.resolve_track("motu patlu")
    check("v2626 flat search fail falls back to sc",
          _t2626b.get("source") == "soundcloud"
          and _t2626b.get("fallback_from") == "youtube"
          and "not a bot" in (_t2626b.get("fallback_reason") or ""), str(_t2626b))
    B._yt_extract = _real_extract2626

    # similar pick with flat YouTube entries (webpage_url None, url = watch URL)
    def _extract_sim_flat2626(src, **kw):
        if src.startswith("scsearch5:"):
            return {"entries": [{"title": "SC Song",
                                 "webpage_url": "https://soundcloud.com/x/sc-song",
                                 "url": "https://audio.example/scs.m4a", "duration": 180}]}
        return {"entries": [{"id": "cur1", "title": "Cur Gaana", "duration": 100,
                             "url": "https://youtube.com/watch?v=cur1", "webpage_url": None},
                            {"id": "sim1", "title": "Sim Gaana", "duration": 200,
                             "url": "https://youtube.com/watch?v=sim1", "webpage_url": None}]}

    B._yt_extract = _extract_sim_flat2626
    _st2626 = B.music_state(-100526)
    _st2626["current"] = {"title": "Cur Gaana", "url": "https://youtube.com/watch?v=cur1",
                          "by": "Tester", "by_id": 999}
    _st2626.pop("autoplay_seen", None)
    _sim2626 = B._music_similar_pick(-100526)
    check("v2626 similar flat skips current",
          _sim2626 is not None and _sim2626.get("title") == "Sim Gaana"
          and _sim2626.get("source") == "youtube"
          and _sim2626.get("url") == "https://youtube.com/watch?v=sim1", str(_sim2626))
    B._yt_extract = _real_extract2626

    class _CapDlYDL2626:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {"requested_downloads": [{"filepath": _dl_tmp2626}]}

    _dl_tmp2626 = os.path.join(tempfile.gettempdir(), "v2626-dl.webm")
    with open(_dl_tmp2626, "wb") as _fh:
        _fh.write(b"fake-audio")
    _saved_dl_ydl2626 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _CapDlYDL2626})
    _CapDlYDL2626.calls.clear()
    _dl_out2626 = B._music_download_sync({"url": "https://www.youtube.com/watch?v=W2P1jPZAZtU",
                                          "title": "Motu Patlu", "duration": 159})
    check("v2626 download opts format + cookie clients",
          bool(_CapDlYDL2626.calls)
          and _CapDlYDL2626.calls[0].get("format") == "bestaudio[ext=webm]/bestaudio/best"
          and _CapDlYDL2626.calls[0].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["web_embedded", "tv_samsung", "web"]
          and _dl_out2626 == _dl_tmp2626,
          str(_CapDlYDL2626.calls[0] if _CapDlYDL2626.calls else "no call"))
    B._yt_dlp = _saved_dl_ydl2626
    if os.path.isfile(_dl_tmp2626):
        os.remove(_dl_tmp2626)


    # (s) v2.6.27 — EJS challenge solver + Deno + SC-retry silence log
    # (Sanji, 2026-11-15 08:35 IST: /play Motu Patlu LIVE FAILED at the
    # DOWNLOAD — "This video is unavailable" — while the flat search
    # found the video. Verified from this VM: the same download FAILS
    # without EJS and SUCCEEDS with remote_components ejs:github + Deno,
    # no cookies. The SC retry was also silent in the log.)
    _real_extract2627 = B._yt_extract

    class _CapYDL2627:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            return {"entries": [{"id": "W2P1jPZAZtU", "title": "Motu Patlu",
                                 "duration": 159,
                                 "url": "https://www.youtube.com/watch?v=W2P1jPZAZtU",
                                 "webpage_url": None}]}

    _saved_ydl2627 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _CapYDL2627})
    _CapYDL2627.calls.clear()
    _info2627 = B._yt_extract("ytsearch1:motu patlu", flat=True)
    check("v2627 extract opts ejs",
          bool(_CapYDL2627.calls)
          and _CapYDL2627.calls[0].get("remote_components") == ["ejs:github"]
          and _CapYDL2627.calls[0].get("extract_flat") is True,
          str(_CapYDL2627.calls[0] if _CapYDL2627.calls else "no call"))
    B._yt_dlp = _saved_ydl2627

    class _CapDlYDL2627:
        calls = []

        def __init__(self, opts):
            self.opts = opts
            type(self).calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {"requested_downloads": [{"filepath": _dl_tmp2627}]}

    _dl_tmp2627 = os.path.join(tempfile.gettempdir(), "v2627-dl.webm")
    with open(_dl_tmp2627, "wb") as _fh:
        _fh.write(b"fake-audio")
    _saved_dl_ydl2627 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _CapDlYDL2627})
    _CapDlYDL2627.calls.clear()
    _dl_out2627 = B._music_download_sync({"url": "https://www.youtube.com/watch?v=W2P1jPZAZtU",
                                          "title": "Motu Patlu", "duration": 159})
    check("v2627 download opts ejs",
          bool(_CapDlYDL2627.calls)
          and _CapDlYDL2627.calls[0].get("remote_components") == ["ejs:github"]
          and _dl_out2627 == _dl_tmp2627,
          str(_CapDlYDL2627.calls[0] if _CapDlYDL2627.calls else "no call"))
    B._yt_dlp = _saved_dl_ydl2627
    if os.path.isfile(_dl_tmp2627):
        os.remove(_dl_tmp2627)

    # SC retry finds nothing -> the "soundcloud retry found nothing" line
    _real_factory2627 = B._GroupCallFactory
    _real_mkc2627 = B._music_make_client
    _real_session2627 = B.ASSISTANT_SESSION
    _real_ydl2627b = B._yt_dlp
    B._GroupCallFactory = _FakeGroupCallFactory
    B._music_make_client = lambda: _FakeAssistantClient()
    B.ASSISTANT_SESSION = "fake-session-for-test"
    B._yt_dlp = _FakeYtDlp
    B._ASSISTANT.update({"client": None, "factory": None, "started": False,
                         "me": None, "init_started": True})
    B.MUSIC.clear()
    _real_dl2627 = B._music_download_audio

    async def _dl_fail2627(track):
        raise B.MusicError("download failed: ERROR: [youtube] x: This video is unavailable")

    B._music_download_audio = _dl_fail2627
    _real_scfb2627 = B._music_sc_fallback
    B._music_sc_fallback = lambda track: None
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    await B._music_ensure_assistant()
    B.music_queue_add(-100527, dict(_cur2623, by="Tester", by_id=999227))
    _buf2627 = io.StringIO()
    with contextlib.redirect_stdout(_buf2627):
        await B._music_play_next(-100527)
    check("v2627 sc retry nothing logs",
          "next-source retry found nothing" in _buf2627.getvalue(),
          _buf2627.getvalue()[-400:])
    check("v2627 sc retry nothing errors",
          len(B._CMD_ERRORS) == 1 and B._CMD_ERRORS[0]["cmd"] == "play"
          and "This video is unavailable" in B._CMD_ERRORS[0]["err"], str(B._CMD_ERRORS))
    B._music_download_audio = _real_dl2627
    B._music_sc_fallback = _real_scfb2627
    B._yt_dlp = _real_ydl2627b
    B._GroupCallFactory = _real_factory2627
    B._music_make_client = _real_mkc2627
    B.ASSISTANT_SESSION = _real_session2627


    # (t) v2.6.28 — kustmusic download method: 3 attempts, backoff,
    # alternating clients, looser format (no opus filter)
    _dl_tmp2628 = os.path.join(tempfile.gettempdir(), "v2628-dl.webm")
    with open(_dl_tmp2628, "wb") as _fh:
        _fh.write(b"fake-audio")

    class _FlakyDlYDL2628:
        calls = []
        fail_times = 2
        fail_msg = "ERROR: [youtube] x: This video is unavailable"

        def __init__(self, opts):
            # copy: the bot mutates the SAME opts dict between attempts
            # (extractor_args is replaced), so storing the live dict would
            # make every recorded call show the LAST client set.
            self.opts = dict(opts)
            type(self).calls.append(self.opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            if len(type(self).calls) <= type(self).fail_times:
                raise Exception(type(self).fail_msg)
            return {"requested_downloads": [{"filepath": _dl_tmp2628}]}

    _saved_ydl2628 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _FlakyDlYDL2628})
    _FlakyDlYDL2628.calls.clear()
    _FlakyDlYDL2628.fail_times = 2
    _FlakyDlYDL2628.fail_msg = "ERROR: [youtube] x: This video is unavailable"
    _dl_out2628 = B._music_download_sync({"url": "https://www.youtube.com/watch?v=x",
                                          "title": "Flaky Gaana", "duration": 100})
    check("v2628 download retries unavailable then succeeds",
          _dl_out2628 == _dl_tmp2628 and len(_FlakyDlYDL2628.calls) == 3
          and _FlakyDlYDL2628.calls[0].get("format") == "bestaudio[ext=webm]/bestaudio/best"
          and _FlakyDlYDL2628.calls[1].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["mweb", "tv", "web"],
          str(len(_FlakyDlYDL2628.calls)))
    # permanent error -> no retry at all
    _FlakyDlYDL2628.calls.clear()
    _FlakyDlYDL2628.fail_times = 99
    _FlakyDlYDL2628.fail_msg = "ERROR: [youtube] x: This is a private video"
    try:
        B._music_download_sync({"url": "https://www.youtube.com/watch?v=x",
                                "title": "Private Gaana", "duration": 100})
        _perm2628 = False
    except B.MusicError:
        _perm2628 = True
    check("v2628 download permanent no retry",
          _perm2628 and len(_FlakyDlYDL2628.calls) == 1,
          str(len(_FlakyDlYDL2628.calls)))
    # three failures -> MusicError after 3 attempts
    _FlakyDlYDL2628.calls.clear()
    _FlakyDlYDL2628.fail_times = 99
    _FlakyDlYDL2628.fail_msg = "ERROR: [youtube] x: Internal Server Error"
    try:
        B._music_download_sync({"url": "https://www.youtube.com/watch?v=x",
                                "title": "Dead Gaana", "duration": 100})
        _dead2628 = False
    except B.MusicError as _e2628:
        _dead2628 = "download failed" in str(_e2628)
    check("v2628 download gives up after 3",
          _dead2628 and len(_FlakyDlYDL2628.calls) == 3,
          str(len(_FlakyDlYDL2628.calls)))
    B._yt_dlp = _saved_ydl2628
    if os.path.isfile(_dl_tmp2628):
        os.remove(_dl_tmp2628)


    # (u) v2.6.29 — android cookie-less video fallback (Sanji's idea)
    # block (t) deleted the temp file at its end — recreate it here.
    with open(_dl_tmp2628, "wb") as _fh:
        _fh.write(b"fake-audio")
    _saved_cookie_file2629 = B._yt_cookie_file
    B._yt_cookie_file = lambda: "/tmp/fake-yt-cookies-2629.txt"

    class _FlakyDlYDL2629(_FlakyDlYDL2628):
        pass

    _saved_ydl2629 = B._yt_dlp
    B._yt_dlp = type("Y", (), {"YoutubeDL": _FlakyDlYDL2629})
    _FlakyDlYDL2629.calls.clear()
    _FlakyDlYDL2629.fail_times = 2
    _FlakyDlYDL2629.fail_msg = "ERROR: [youtube] x: This video is unavailable"
    _dl_out2629 = B._music_download_sync({"url": "https://www.youtube.com/watch?v=x",
                                          "title": "Android Gaana", "duration": 100})
    _c2629 = _FlakyDlYDL2629.calls
    check("v2629 download android attempt no cookies",
          _dl_out2629 == _dl_tmp2628
          and len(_c2629) == 3
          and _c2629[0].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["web_embedded", "tv_samsung", "web"]
          and _c2629[0].get("cookiefile") == "/tmp/fake-yt-cookies-2629.txt"
          and _c2629[1].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["mweb", "tv", "web"]
          and _c2629[1].get("cookiefile") == "/tmp/fake-yt-cookies-2629.txt"
          and _c2629[2].get("extractor_args", {}).get("youtube", {}).get("player_client")
          == ["android"]
          and "cookiefile" not in _c2629[2],
          str([_c2629[i].get("extractor_args", {}).get("youtube", {}).get("player_client")
               for i in range(len(_c2629))]))
    B._yt_dlp = _saved_ydl2629
    B._yt_cookie_file = _saved_cookie_file2629
    if os.path.isfile(_dl_tmp2628):
        os.remove(_dl_tmp2628)


    # (v) v2.6.30 — CLI shim: opts -> yt-dlp binary args, JSON parse,
    # download stem scan, error lines, missing binary
    import subprocess as _sp2630
    _saved_ytdlp_bin2630 = os.environ.get("YTDLP_BIN")
    if "YTDLP_BIN" in os.environ:
        del os.environ["YTDLP_BIN"]

    class _FakeProc2630:
        def __init__(self, rc=0, out="", err=""):
            self.returncode = rc
            self.stdout = out
            self.stderr = err

    _run_calls2630 = []

    def _fake_run2630(cmd, capture_output=True, text=True, timeout=None):
        _run_calls2630.append((cmd, timeout))
        if any("ytsearch1:" in str(a) for a in cmd):
            return _FakeProc2630(0, json.dumps({
                "entries": [{"id": "WrxYRXH2ceg", "title": "Motu Patlu Test",
                             "duration": 95, "url": "https://www.youtube.com/watch?v=WrxYRXH2ceg",
                             "webpage_url": None}]}), "")
        if "--dump-single-json" in cmd:
            return _FakeProc2630(0, json.dumps({"id": "x", "title": "T", "duration": 5}), "")
        return _FakeProc2630(0, "", "")

    _real_run2630 = _sp2630.run
    _sp2630.run = _fake_run2630
    _run_calls2630.clear()
    _info2630 = B._yt_dlp.YoutubeDL({
        "quiet": True, "noplaylist": True, "no_warnings": True,
        "skip_download": True, "remote_components": ["ejs:github"],
        "extract_flat": True, "cookiefile": "/tmp/fake-ck.txt",
        "extractor_args": {"youtube": {"player_client": ["web_embedded", "tv_samsung", "web"]}},
    }).extract_info("ytsearch1:motu patlu", download=False)
    _cmd2630 = _run_calls2630[0][0]
    check("v2630 shim search args + json",
          _info2630.get("entries", [{}])[0].get("title") == "Motu Patlu Test"
          and _cmd2630[0].endswith("yt-dlp")
          and "--dump-single-json" in _cmd2630
          and "--flat-playlist" in _cmd2630
          and "--remote-components" in _cmd2630 and "ejs:github" in _cmd2630
          and "--extractor-args" in _cmd2630
          and "youtube:player_client=web_embedded,tv_samsung,web" in _cmd2630
          and "--cookies" in _cmd2630 and "/tmp/fake-ck.txt" in _cmd2630
          and _cmd2630[-2:] == ["--", "ytsearch1:motu patlu"]
          and _run_calls2630[0][1] == 60,
          str(_cmd2630))
    # download: -f/-o flags, timeout 300, stem scan finds the file
    _dl_stem2630 = "1700000000-1234"
    _dl_file2630 = os.path.join(tempfile.gettempdir(), _dl_stem2630 + ".mp4")
    with open(_dl_file2630, "wb") as _fh:
        _fh.write(b"fake-video")
    _run_calls2630.clear()
    _dl2630 = B._yt_dlp.YoutubeDL({
        "quiet": True, "noplaylist": True,
        "format": "bestaudio[ext=webm]/bestaudio/best", "no_warnings": True,
        "outtmpl": os.path.join(tempfile.gettempdir(), _dl_stem2630 + ".%(ext)s"),
        "remote_components": ["ejs:github"],
        "extractor_args": {"youtube": {"player_client": ["android"]}},
    }).extract_info("https://www.youtube.com/watch?v=x", download=True)
    _dcmd2630 = _run_calls2630[0][0]
    check("v2630 shim download args + stem scan",
          _dl2630.get("requested_downloads", [{}])[0].get("filepath") == _dl_file2630
          and "-f" in _dcmd2630 and "bestaudio[ext=webm]/bestaudio/best" in _dcmd2630
          and "-o" in _dcmd2630 and "--dump-single-json" not in _dcmd2630
          and "youtube:player_client=android" in _dcmd2630
          and "--cookies" not in _dcmd2630
          and _run_calls2630[0][1] == 300,
          str(_dcmd2630))
    if os.path.isfile(_dl_file2630):
        os.remove(_dl_file2630)
    # error: last ERROR line surfaces as the exception
    def _fake_err2630(cmd, capture_output=True, text=True, timeout=None):
        _run_calls2630.append((cmd, timeout))
        return _FakeProc2630(1, "", "WARNING: something\nERROR: [youtube] x: This video is unavailable\n")
    _sp2630.run = _fake_err2630
    try:
        B._yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}).extract_info(
            "https://www.youtube.com/watch?v=x", download=False)
        _err2630 = ""
    except Exception as _e2630:
        _err2630 = str(_e2630)
    check("v2630 shim error line", "This video is unavailable" in _err2630, _err2630)
    _sp2630.run = _real_run2630
    # binary missing -> MusicError("search unavailable")
    os.environ["YTDLP_BIN"] = "/nonexistent/yt-dlp-2630"
    try:
        B._yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}).extract_info(
            "ytsearch1:x", download=False)
        _miss2630 = ""
    except B.MusicError as _e2630:
        _miss2630 = str(_e2630)
    except Exception as _e2630:  # noqa: BLE001
        _miss2630 = "WRONG: " + type(_e2630).__name__
    check("v2630 shim missing binary", _miss2630 == "search unavailable", _miss2630)
    if _saved_ytdlp_bin2630 is None:
        os.environ.pop("YTDLP_BIN", None)
    else:
        os.environ["YTDLP_BIN"] = _saved_ytdlp_bin2630


    # (w) v2.6.31 — SC fallback tries title -> cleaned title -> user's
    # query; resolve_track stores the query; final download error logged
    check("w2631 clean title pipe", B._sc_clean_title(
        "Motu Patlu Ka Twins Carnival Mein Dhamaka | Motu Patlu Compilation | Cartoons For Kids")
        == "Motu Patlu Ka Twins Carnival Mein Dhamaka")
    check("w2631 clean title official", B._sc_clean_title(
        "Tum Se Hi (Official Video) | Jab We Met") == "Tum Se Hi")
    check("w2631 clean title keeps year", B._sc_clean_title(
        "Banake Kyun Bigada Re With Lyrics Zanjeer (1973) - Official")
        == "Banake Kyun Bigada Re With Lyrics Zanjeer (1973)")
    check("w2631 clean title plain", B._sc_clean_title("motu patlu") == "motu patlu")
    _real_extract2631 = B._yt_extract
    _sc_calls2631 = []
    _sc_info2631 = {"title": "Motu Patlu - Title Song",
                    "webpage_url": "https://soundcloud.com/x/motu",
                    "url": "https://audio.example/motu.mp3", "duration": 95}

    def _fake_extract2631(src, **kw):
        _sc_calls2631.append(src)
        if src == "scsearch1:motu patlu":
            return dict(_sc_info2631)
        raise B.MusicError("not found")

    B._yt_extract = _fake_extract2631
    _w_track2631 = {"title": "Motu Patlu Ka Twins Carnival Mein Dhamaka | Motu Patlu Compilation | Cartoons For Kids",
                    "url": "https://youtube.com/watch?v=WrxYRXH2ceg", "audio": "", "duration": 95,
                    "source": "youtube", "by": "", "by_id": 0, "query": "motu patlu"}
    _w_found2631 = B._music_sc_fallback(_w_track2631)
    check("w2631 sc fallback tries query first (v2666 chain order)",
          _w_found2631 is not None and _w_found2631.get("title") == "Motu Patlu - Title Song"
          and _sc_calls2631 == ["scsearch1:motu patlu"],
          str(_sc_calls2631))
    _sc_calls2631.clear()
    _w_found2631b = B._music_sc_fallback({"title": "motu patlu", "query": "motu patlu"})
    check("w2631 sc fallback dedups", _w_found2631b is not None and len(_sc_calls2631) == 1
          and _sc_calls2631[0] == "scsearch1:motu patlu", str(_sc_calls2631))
    B._yt_extract = lambda src, **kw: (_ for _ in ()).throw(B.MusicError("not found"))
    check("w2631 sc fallback none when all fail", B._music_sc_fallback(_w_track2631) is None)
    B._yt_extract = _real_extract2631

    def _fake_resolve_extract2631(src, **kw):
        if src.startswith("ytsearch1:"):
            return {"entries": [{"id": "WrxYRXH2ceg", "title": "Motu Patlu Test",
                                 "duration": 95, "url": "https://www.youtube.com/watch?v=WrxYRXH2ceg",
                                 "webpage_url": None}]}
        raise B.MusicError("not found")

    _real_extract2631b = B._yt_extract
    B._yt_extract = _fake_resolve_extract2631
    _w_res2631 = await B.resolve_track("motu patlu")
    check("w2631 resolve stores query", _w_res2631.get("query") == "motu patlu"
          and _w_res2631.get("title") == "Motu Patlu Test", str(_w_res2631))
    B._yt_extract = _real_extract2631b
    # download: all 3 attempts fail -> the final (android) error is logged
    _real_ytdlp2631 = B._yt_dlp

    class _FailAll2631:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    B._yt_dlp = type("Y", (), {"YoutubeDL": _FailAll2631})
    _buf2631 = io.StringIO()
    try:
        with contextlib.redirect_stdout(_buf2631):
            B._music_download_sync({"url": "https://www.youtube.com/watch?v=x", "title": "T",
                                    "audio": "", "duration": 0, "source": "youtube"})
        _dl_err2631 = ""
    except B.MusicError as _e2631:
        _dl_err2631 = str(_e2631)
    check("w2631 download final error logged",
          "download failed after 3/3 attempts (android), last error: ERROR: [youtube] x: Sign in to confirm" in _buf2631.getvalue()
          and _dl_err2631 == "youtube_blocked", _buf2631.getvalue()[-400:])
    B._yt_dlp = _real_ytdlp2631

    # (x) v2.6.32 — force-join gate: /joining wired, non-joined messages
    # deleted + warned, joined/admins untouched, check button, panel add/delete
    check("v2632 dispatch joining -> cmd_joining", DISPATCH_MAP.get("joining") == "cmd_joining",
          str(DISPATCH_MAP.get("joining")))
    check("v2632 gate handler registered in group -1",
          "force_join_gate" in HANDLER_GROUPS.get(-1, []), str(HANDLER_GROUPS.get(-1)))

    class _FakeGateClient2632:
        def __init__(self):
            self.statuses = {}
            self.sent = []
            self.deleted_msgs = []

        async def get_chat_member(self, chat_id, user_id):
            st = self.statuses.get((chat_id, user_id), B.ChatMemberStatus.LEFT)
            return FakeChatMember(FakeUser(user_id, "T"), st)

        async def send_message(self, chat_id, text, **kwargs):
            FakeMessage._id += 1
            m = FakeMessage.__new__(FakeMessage)
            m.id = FakeMessage._id
            m.text = text
            m.deleted = False

            async def _del():
                m.deleted = True
                return True
            m.delete = _del
            self.sent.append((chat_id, text, kwargs))
            return m

        async def delete_messages(self, chat_id, message_ids, **kwargs):
            # Pyrogram accepts an int or a list; normalize like it does.
            ids = message_ids if isinstance(message_ids, list) else [message_ids]
            self.deleted_msgs.append((chat_id, ids))
            return True

    _real_isadmin2632 = B.is_chat_admin
    _admins2632 = set()

    async def _fake_isadmin2632(cl, cid, uid):
        return (cid, uid) in _admins2632 or uid == B.OWNER_ID
    B.is_chat_admin = _fake_isadmin2632
    _gclient2632 = _FakeGateClient2632()
    B.DATA["force_join"] = {"channel": -100999, "username": "testchan",
                            "title": "Test Channel", "invite": ""}
    B._chat_data(-100123)["force_join"] = True

    def _gate_msg2632(text="hello", uid=111):
        m = FakeMessage(text, uid=uid, name="Tester", chat_id=-100123, ctype="group")
        m.deleted = []

        async def _del():
            m.deleted.append(m.id)
            return True
        m.delete = _del
        return m

    async def _gate2632(msg):
        try:
            await B.force_join_gate(_gclient2632, msg)
            return False
        except B.StopPropagation:
            return True

    B._FJ_CACHE.clear()
    B._FJ_ADMIN_CACHE.clear()
    B._FJ_WARNS.clear()
    # gate OFF -> nothing happens
    B._chat_data(-100123)["force_join"] = False
    _m2632 = _gate_msg2632()
    check("x2632 gate off passes through", await _gate2632(_m2632) is False and not _m2632.deleted,
          str(_m2632.deleted))
    B._chat_data(-100123)["force_join"] = True
    # no channel -> nothing happens
    B.DATA["force_join"]["channel"] = 0
    _m2632 = _gate_msg2632()
    check("x2632 no channel passes through", await _gate2632(_m2632) is False and not _m2632.deleted,
          str(_m2632.deleted))
    B.DATA["force_join"]["channel"] = -100999
    # admin -> passes through
    _admins2632.add((-100123, 111))
    B._FJ_ADMIN_CACHE.clear()
    _m2632 = _gate_msg2632()
    check("x2632 admin passes through", await _gate2632(_m2632) is False and not _m2632.deleted,
          str(_m2632.deleted))
    _admins2632.discard((-100123, 111))
    B._FJ_ADMIN_CACHE.clear()
    # joined user -> passes through, no delete, no warn
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    B._FJ_CACHE.clear()
    _sent_before2632 = len(_gclient2632.sent)
    _m2632 = _gate_msg2632()
    check("x2632 joined passes through", await _gate2632(_m2632) is False and not _m2632.deleted
          and len(_gclient2632.sent) == _sent_before2632, str(_m2632.deleted))
    # not joined -> delete + warn + StopPropagation
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    B._FJ_CACHE.clear()
    _m2632 = _gate_msg2632()
    _stopped2632 = await _gate2632(_m2632)
    _warn2632 = _gclient2632.sent[-1] if _gclient2632.sent else None
    _warn_btns2632 = _warn2632[2].get("reply_markup").inline_keyboard if _warn2632 else []
    check("x2632 not joined deletes + warns + stops",
          _stopped2632 is True and bool(_m2632.deleted) and _warn2632 is not None
          and "Test Channel" in _warn2632[1] and "join karo" in _warn2632[1]
          and _warn_btns2632[0][0].url == "https://t.me/testchan"
          and _warn_btns2632[1][0].callback_data == "fjcheck:111",
          str(_warn2632[1] if _warn2632 else None))
    # v2.6.34: same user again -> delete again AND a fresh warn (old warn
    # deleted first) — no 5-min throttle any more
    _sent_before2632 = len(_gclient2632.sent)
    _del_before2632 = len(_gclient2632.deleted_msgs)
    _m2632 = _gate_msg2632()
    _stopped2632 = await _gate2632(_m2632)
    check("x2632 warn every time (old warn deleted, new warn sent)",
          _stopped2632 is True and bool(_m2632.deleted)
          and len(_gclient2632.sent) == _sent_before2632 + 1
          and len(_gclient2632.deleted_msgs) == _del_before2632 + 1,
          f"sent={len(_gclient2632.sent)} del={len(_gclient2632.deleted_msgs)}")
    # cached joined -> still passes even if the status flips (cache proves)
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    # reuse the joined cache entry from the earlier case by re-seeding it
    B._FJ_CACHE[(-100999, 111)] = (True, time.time())
    _m2632 = _gate_msg2632()
    check("x2632 joined cache hit passes", await _gate2632(_m2632) is False and not _m2632.deleted,
          str(_m2632.deleted))
    B._FJ_CACHE.clear()
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    _m2632 = _gate_msg2632()
    check("x2632 cache cleared blocks again", await _gate2632(_m2632) is True and bool(_m2632.deleted),
          str(_m2632.deleted))
    # service message (join event) -> passes through, no delete
    _m2632 = _gate_msg2632()
    _m2632.new_chat_members = [FakeUser(222, "New")]
    check("x2632 service message passes", await _gate2632(_m2632) is False and not _m2632.deleted,
          str(_m2632.deleted))
    # membership check fails -> fail-open (no delete), owner DM throttled
    B._FJ_CACHE.clear()
    B._FJ_NOTIFY_AT.clear()
    _out_before2632 = len(FakeMessage.outbox)
    _old_gcm2632 = _gclient2632.get_chat_member

    async def _boom2632(chat_id, user_id):
        raise RuntimeError("boom")
    _gclient2632.get_chat_member = _boom2632
    _m2632 = _gate_msg2632()
    check("x2632 check failure fail-open",
          await _gate2632(_m2632) is False and not _m2632.deleted
          and len(FakeMessage.outbox) == _out_before2632 + 1
          and FakeMessage.outbox[-1][0] == B.OWNER_ID
          and "forcejoin" in FakeMessage.outbox[-1][1],
          str(FakeMessage.outbox[-1] if len(FakeMessage.outbox) > _out_before2632 else None))
    _gclient2632.get_chat_member = _old_gcm2632
    # fjcheck button: wrong user -> alert
    _warn_obj2632 = FakeMessage("warn", uid=111, name="Tester", chat_id=-100123, ctype="group")
    _warn_obj2632.deleted = []

    async def _wdel2632():
        _warn_obj2632.deleted.append(_warn_obj2632.id)
        return True
    _warn_obj2632.delete = _wdel2632
    _q2632 = FakeCallbackQuery("fjcheck:111", uid=222, message=_warn_obj2632)
    await B.force_join_check_callback(_gclient2632, _q2632)
    check("x2632 fjcheck wrong user", _q2632.answers[-1][0] == "Ye button tumhare liye nahi hai 🙂"
          and _q2632.answers[-1][1] is True and not _warn_obj2632.deleted, str(_q2632.answers))
    # right user, not joined -> alert, warn stays
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    B._FJ_CACHE.clear()
    _q2632 = FakeCallbackQuery("fjcheck:111", uid=111, message=_warn_obj2632)
    await B.force_join_check_callback(_gclient2632, _q2632)
    check("x2632 fjcheck not joined yet", "join nahi hua" in _q2632.answers[-1][0]
          and not _warn_obj2632.deleted, str(_q2632.answers))
    # right user, joined -> warn deleted + success alert
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    _q2632 = FakeCallbackQuery("fjcheck:111", uid=111, message=_warn_obj2632)
    await B.force_join_check_callback(_gclient2632, _q2632)
    check("x2632 fjcheck joined deletes warn", bool(_warn_obj2632.deleted)
          and "Ho gaya" in _q2632.answers[-1][0], str(_q2632.answers))
    B.is_chat_admin = _real_isadmin2632

    # (x2) /joining command
    _real_isadmin2632b = B.is_chat_admin
    B.is_chat_admin = _fake_isadmin2632
    B._FJ_CACHE.clear()
    # non-admin cannot toggle
    await B.cmd_joining(_gclient2632, FakeMessage("/joining on", uid=111, chat_id=-100123, ctype="group"))
    check("x2632 joining non-admin refused", "Sirf admins" in FakeMessage.outbox[-1][1],
          FakeMessage.outbox[-1][1])
    # on with no channel -> refused
    B.DATA["force_join"]["channel"] = 0
    _admins2632.add((-100123, 111))
    B._FJ_ADMIN_CACHE.clear()
    await B.cmd_joining(_gclient2632, FakeMessage("/joining on", uid=111, chat_id=-100123, ctype="group"))
    check("x2632 joining on without channel refused", "Pehle Owner Panel" in FakeMessage.outbox[-1][1],
          FakeMessage.outbox[-1][1])
    # on with a channel -> ON
    B.DATA["force_join"] = {"channel": -100999, "username": "testchan",
                            "title": "Test Channel", "invite": ""}
    await B.cmd_joining(_gclient2632, FakeMessage("/joining on", uid=111, chat_id=-100123, ctype="group"))
    check("x2632 joining on", B._chat_data(-100123).get("force_join") is True
          and "ON ✅" in FakeMessage.outbox[-1][1], FakeMessage.outbox[-1][1])
    # status (no arg) shows channel + ON
    await B.cmd_joining(_gclient2632, FakeMessage("/joining", uid=111, chat_id=-100123, ctype="group"))
    check("x2632 joining status", "ON ✅" in FakeMessage.outbox[-1][1]
          and "testchan" in FakeMessage.outbox[-1][1], FakeMessage.outbox[-1][1])
    # off
    await B.cmd_joining(_gclient2632, FakeMessage("/joining off", uid=111, chat_id=-100123, ctype="group"))
    check("x2632 joining off", B._chat_data(-100123).get("force_join") is False
          and "OFF ❌" in FakeMessage.outbox[-1][1], FakeMessage.outbox[-1][1])
    # DM -> group-only
    await B.cmd_joining(_gclient2632, FakeMessage("/joining on", uid=111, chat_id=111, ctype="private"))
    check("x2632 joining DM refused", "group me chalti hai" in FakeMessage.outbox[-1][1],
          FakeMessage.outbox[-1][1])
    _admins2632.discard((-100123, 111))
    B.is_chat_admin = _real_isadmin2632b

    # (x3) Owner Panel: fj screen, add channel, delete channel
    B.DATA["force_join"] = {"channel": 0, "username": "", "title": "", "invite": ""}
    check("x2632 fj text no channel", "set nahi hai" in B._fj_text(), B._fj_text())
    B.DATA["force_join"] = {"channel": -100999, "username": "testchan",
                            "title": "Test Channel", "invite": ""}
    check("x2632 fj text shows channel", "testchan" in B._fj_text(), B._fj_text())
    _q2632 = FakeCallbackQuery("own:fjdel", uid=B.OWNER_ID,
                               message=FakeMessage("panel", uid=B.OWNER_ID, chat_id=B.OWNER_ID, ctype="private"))
    B._chat_data(-100123)["force_join"] = True
    await B.owner_callbacks(_gclient2632, _q2632)
    check("x2632 panel fjdel clears channel + gates",
          B.DATA["force_join"].get("channel") in (0, None)
          and B._chat_data(-100123).get("force_join") is False, B._fj_text())
    _q2632 = FakeCallbackQuery("own:fjchan", uid=B.OWNER_ID,
                               message=FakeMessage("panel", uid=B.OWNER_ID, chat_id=B.OWNER_ID, ctype="private"))
    await B.owner_callbacks(_gclient2632, _q2632)
    check("x2632 panel fjchan sets pending", B.OWNER_PENDING.get(B.OWNER_ID) == "fjchan",
          str(B.OWNER_PENDING.get(B.OWNER_ID)))
    _real_getchat2632 = B.app.get_chat

    async def _fake_getchat2632(chat_id):
        class _Ch:
            pass
        c = _Ch()
        c.type = B.ChatType.CHANNEL
        c.id = -100999
        c.username = "testchan"
        c.title = "Test Channel"
        return c
    B.app.get_chat = _fake_getchat2632
    await B.handle_owner_pending(FakeMessage("https://t.me/testchan", uid=B.OWNER_ID, chat_id=B.OWNER_ID, ctype="private"))
    check("x2632 pending fjchan sets channel (t.me link)",
          B.DATA["force_join"].get("channel") == -100999
          and B.DATA["force_join"].get("username") == "testchan"
          and "set ho gaya" in FakeMessage.outbox[-1][1], FakeMessage.outbox[-1][1])
    B.OWNER_PENDING[B.OWNER_ID] = "fjchan"

    async def _fake_getchat_group2632(chat_id):
        class _Ch:
            pass
        c = _Ch()
        c.type = B.ChatType.GROUP
        c.id = -100777
        c.username = "somegroup"
        c.title = "Some Group"
        return c
    B.app.get_chat = _fake_getchat_group2632
    await B.handle_owner_pending(FakeMessage("@somegroup", uid=B.OWNER_ID, chat_id=B.OWNER_ID, ctype="private"))
    check("x2632 pending fjchan rejects group", "channel nahi hai" in FakeMessage.outbox[-1][1]
          and B.DATA["force_join"].get("channel") == -100999, FakeMessage.outbox[-1][1])
    B.OWNER_PENDING[B.OWNER_ID] = "fjchan"

    async def _fake_getchat_fail2632(chat_id):
        raise ValueError("not found")
    B.app.get_chat = _fake_getchat_fail2632
    await B.handle_owner_pending(FakeMessage("@nope", uid=B.OWNER_ID, chat_id=B.OWNER_ID, ctype="private"))
    check("x2632 pending fjchan not found", "nahi mila" in FakeMessage.outbox[-1][1]
          and B.DATA["force_join"].get("channel") == -100999, FakeMessage.outbox[-1][1])
    B.app.get_chat = _real_getchat2632

    # (y) v2.6.33 — membership check via the Bot API (MTProto get_chat_member
    # fails for a channel the bot never saw: peer not in the MTProto cache)
    _real_botapi2633 = B._botapi_call_sync
    _botapi_calls2633 = []
    _botapi_status2633 = "left"

    def _fake_botapi2633(method, params):
        _botapi_calls2633.append((method, params))
        if method != "getChatMember":
            raise RuntimeError("unexpected method")
        return {"ok": True, "result": {"status": _botapi_status2633}}

    B._botapi_call_sync = _fake_botapi2633
    B._chat_data(-100123)["force_join"] = True
    B._FJ_CACHE.clear()
    B._FJ_ADMIN_CACHE.clear()
    B._FJ_WARNS.clear()
    # Bot API says left + MTProto fake says LEFT -> gate blocks (both agree;
    # v2.6.36: a lone Bot API "left" is now confirmed by MTProto, so the
    # override case — MTProto MEMBER — is covered in block (aa) instead)
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    _botapi_status2633 = "left"
    B._FJ_CACHE.clear()
    _m2633 = _gate_msg2632()
    check("y2633 botapi left blocks (both agree not joined)",
          await _gate2632(_m2633) is True and bool(_m2633.deleted)
          and _botapi_calls2633[-1] == ("getChatMember", {"chat_id": -100999, "user_id": 111}),
          str(_botapi_calls2633[-1:]))
    # Bot API says member -> passes even though MTProto fake says LEFT
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    _botapi_status2633 = "member"
    B._FJ_CACHE.clear()
    _m2633 = _gate_msg2632()
    check("y2633 botapi member passes (mtproto left ignored)",
          await _gate2632(_m2633) is False and not _m2633.deleted, str(_m2633.deleted))
    # status mapping through the Bot API helper directly
    _botapi_status2633 = "restricted"
    check("y2633 botapi restricted is joined",
          await B._fj_botapi_is_joined(-100999, 111) is True)
    _botapi_status2633 = "kicked"
    check("y2633 botapi kicked is not joined",
          await B._fj_botapi_is_joined(-100999, 111) is False)
    _botapi_status2633 = "creator"
    check("y2633 botapi creator is joined",
          await B._fj_botapi_is_joined(-100999, 111) is True)
    # Bot API raises -> fallback to MTProto fake
    def _fake_botapi_boom2633(method, params):
        _botapi_calls2633.append((method, params))
        raise RuntimeError("BOT_TOKEN env var not set")
    B._botapi_call_sync = _fake_botapi_boom2633
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    B._FJ_CACHE.clear()
    _m2633 = _gate_msg2632()
    check("y2633 botapi down falls back to mtproto (member passes)",
          await _gate2632(_m2633) is False and not _m2633.deleted, str(_m2633.deleted))
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    B._FJ_CACHE.clear()
    _m2633 = _gate_msg2632()
    check("y2633 botapi down falls back to mtproto (left blocks)",
          await _gate2632(_m2633) is True and bool(_m2633.deleted), str(_m2633.deleted))
    # Bot API ok:false -> fallback too
    def _fake_botapi_notok2633(method, params):
        _botapi_calls2633.append((method, params))
        return {"ok": False, "description": "Bad Request: chat not found"}
    B._botapi_call_sync = _fake_botapi_notok2633
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    B._FJ_CACHE.clear()
    _m2633 = _gate_msg2632()
    check("y2633 botapi not-ok falls back to mtproto",
          await _gate2632(_m2633) is False and not _m2633.deleted, str(_m2633.deleted))
    # cache: a second identical check does NOT call the Bot API again
    # (v2.6.35: only a JOINED result is cached — "left" is re-checked fresh)
    B._botapi_call_sync = _fake_botapi2633
    _botapi_status2633 = "member"
    _botapi_calls2633.clear()
    B._FJ_CACHE.clear()
    await B._fj_is_joined(_gclient2632, -100999, 111)
    await B._fj_is_joined(_gclient2632, -100999, 111)
    check("y2633 botapi member result cached", len(_botapi_calls2633) == 1, str(len(_botapi_calls2633)))
    B._botapi_call_sync = _real_botapi2633

    # (z) v2.6.35 — NO negative caching + instant unblock on channel join
    # (search: python-telegram-bot wiki — live get_chat_member per message
    # is the standard force-subscribe pattern; ChatMember updates track
    # joins in real time. Subgate caches only successful checks, 10 min.)
    _real_botapi2635 = B._botapi_call_sync
    _botapi_calls2635 = []
    _botapi_status2635 = "left"

    def _fake_botapi2635(method, params):
        _botapi_calls2635.append((method, params))
        return {"ok": True, "result": {"status": _botapi_status2635}}

    B._botapi_call_sync = _fake_botapi2635
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    B._FJ_CACHE.clear()
    # a "left" result is NEVER cached: an immediate re-check calls the API again
    await B._fj_is_joined(_gclient2632, -100999, 111)
    _calls2635 = len(_botapi_calls2635)
    check("z2635 negative result is checked fresh every time",
          await B._fj_is_joined(_gclient2632, -100999, 111) is False
          and len(_botapi_calls2635) == _calls2635 + 1, str(len(_botapi_calls2635)))
    # ...and a "left" that is now "member" flips to joined on that fresh check
    _botapi_status2635 = "member"
    check("z2635 fresh check flips to joined after user joins",
          await B._fj_is_joined(_gclient2632, -100999, 111) is True)
    # a "member" result IS cached (15 min): an immediate re-check makes no call
    _calls2635 = len(_botapi_calls2635)
    check("z2635 positive result cached",
          await B._fj_is_joined(_gclient2632, -100999, 111) is True
          and len(_botapi_calls2635) == _calls2635, str(len(_botapi_calls2635)))
    # a "member" entry 61 s old is NOT re-checked (still inside 15 min)
    B._FJ_CACHE[(-100999, 111)] = (True, time.time() - 61)
    _calls2635 = len(_botapi_calls2635)
    check("z2635 positive entry 61s old still cached",
          await B._fj_is_joined(_gclient2632, -100999, 111) is True
          and len(_botapi_calls2635) == _calls2635, str(len(_botapi_calls2635)))
    # ...but a "member" entry 901 s old is re-checked
    B._FJ_CACHE[(-100999, 111)] = (True, time.time() - 901)
    await B._fj_is_joined(_gclient2632, -100999, 111)
    check("z2635 positive entry older than 15 min is re-checked",
          len(_botapi_calls2635) == _calls2635 + 1, str(len(_botapi_calls2635)))
    # ChatMemberUpdated: joining the channel clears the cache + drops the warn
    class _FakeMemberUpdate2635:
        def __init__(self, chat_id, uid, status):
            self.chat = type("C", (), {"id": chat_id})()
            self.from_user = FakeUser(uid, "T")
            self.new_chat_member = FakeChatMember(FakeUser(uid, "T"), status)
            self.old_chat_member = FakeChatMember(FakeUser(uid, "T"), B.ChatMemberStatus.LEFT)

    B._FJ_CACHE[(-100999, 111)] = (True, time.time())
    B._FJ_WARNS[(-100123, 111)] = (555, time.time())
    _del_before2635 = len(_gclient2632.deleted_msgs)
    await B.force_join_member_updated(_gclient2632, _FakeMemberUpdate2635(
        -100999, 111, B.ChatMemberStatus.MEMBER))
    check("z2635 join event clears cache and drops the warn",
          (-100999, 111) not in B._FJ_CACHE
          and (-100123, 111) not in B._FJ_WARNS
          and len(_gclient2632.deleted_msgs) == _del_before2635 + 1,
          str(len(_gclient2632.deleted_msgs)))
    # leaving the channel clears the cached True too (leaver loses access fast)
    B._FJ_CACHE[(-100999, 111)] = (True, time.time())
    await B.force_join_member_updated(_gclient2632, _FakeMemberUpdate2635(
        -100999, 111, B.ChatMemberStatus.LEFT))
    check("z2635 leave event clears the cached joined entry",
          (-100999, 111) not in B._FJ_CACHE)
    # an update for a DIFFERENT channel is ignored
    B._FJ_CACHE[(-100999, 111)] = (True, time.time())
    await B.force_join_member_updated(_gclient2632, _FakeMemberUpdate2635(
        -100888, 111, B.ChatMemberStatus.MEMBER))
    check("z2635 update for another channel is ignored",
          (-100999, 111) in B._FJ_CACHE)
    B._botapi_call_sync = _real_botapi2635

    # (aa) v2.6.36 — a "not joined" verdict is confirmed with a second
    # method before blocking (fixes "joined but says unjoined")
    _real_botapi2636 = B._botapi_call_sync
    _botapi_calls2636 = []
    _botapi_status2636 = "left"

    def _fake_botapi2636(method, params):
        _botapi_calls2636.append((method, params))
        return {"ok": True, "result": {"status": _botapi_status2636}}

    _mt_calls2636 = []
    _orig_get2636 = _gclient2632.get_chat_member

    async def _counting_get2636(chat_id, user_id):
        _mt_calls2636.append((chat_id, user_id))
        return await _orig_get2636(chat_id, user_id)

    _gclient2632.get_chat_member = _counting_get2636
    B._botapi_call_sync = _fake_botapi2636
    B._FJ_CACHE.clear()
    # Bot API "left" + MTProto MEMBER -> joined (confirm overrides false "left")
    _botapi_status2636 = "left"
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.MEMBER
    check("aa2636 botapi left + mtproto member is joined",
          await B._fj_is_joined(_gclient2632, -100999, 111) is True)
    # ...and the gate lets that user through (end-to-end)
    B._FJ_CACHE.clear()
    _m2636 = _gate_msg2632()
    check("aa2636 gate passes a user the botapi wrongly called left",
          await _gate2632(_m2636) is False and not _m2636.deleted, str(_m2636.deleted))
    # Bot API "left" + MTProto LEFT -> still not joined (both agree)
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    B._FJ_CACHE.clear()
    check("aa2636 botapi left + mtproto left is not joined",
          await B._fj_is_joined(_gclient2632, -100999, 111) is False)
    # Bot API "left" + MTProto raises -> Bot API verdict kept (False)
    async def _boom_get2636(chat_id, user_id):
        raise RuntimeError("peer not cached")
    _gclient2632.get_chat_member = _boom_get2636
    B._FJ_CACHE.clear()
    check("aa2636 botapi left + mtproto down keeps not-joined",
          await B._fj_is_joined(_gclient2632, -100999, 111) is False)
    _gclient2632.get_chat_member = _counting_get2636
    # Bot API "member" -> joined, MTProto NOT called (no confirm needed)
    _botapi_status2636 = "member"
    _gclient2632.statuses[(-100999, 111)] = B.ChatMemberStatus.LEFT
    _mt_calls2636.clear()
    B._FJ_CACHE.clear()
    check("aa2636 botapi member needs no mtproto confirm",
          await B._fj_is_joined(_gclient2632, -100999, 111) is True
          and len(_mt_calls2636) == 0, str(len(_mt_calls2636)))
    _gclient2632.get_chat_member = _orig_get2636
    B._botapi_call_sync = _real_botapi2636

    # (ab) v2.6.37 — honest mod errors: admin targets, missing rights,
    # real failure reasons, tag FloodWait handling
    _status_ab = {}   # uid -> B.ChatMemberStatus (enum); absent -> ADMINISTRATOR
    _privs_ab = {}    # uid -> B.ChatPrivileges | None; absent -> full (FakeApp.bot_privileges)
    _raise_member_ab = set()

    async def _get_member_ab(self, chat_id, user_id):
        if user_id in _raise_member_ab:
            raise RuntimeError("get_chat_member boom")
        st = _status_ab.get(user_id, B.ChatMemberStatus.ADMINISTRATOR)
        pv = _privs_ab.get(user_id, FakeApp.bot_privileges)
        return FakeChatMember(FakeUser(user_id, f"U{user_id}"), st, privileges=pv)

    _real_get_member_ab = FakeApp.get_chat_member
    FakeApp.get_chat_member = _get_member_ab
    _real_is_admin_ab = B.is_chat_admin

    async def _is_admin_ab(client, chat_id, user_id):
        if user_id == B.OWNER_ID:
            return True
        return _status_ab.get(user_id, B.ChatMemberStatus.ADMINISTRATOR) in (
            B.ChatMemberStatus.ADMINISTRATOR, B.ChatMemberStatus.OWNER)

    B.is_chat_admin = _is_admin_ab
    _no_privs_ab = B.ChatPrivileges(
        can_manage_chat=False, can_delete_messages=False, can_manage_video_chats=False,
        can_restrict_members=False, can_promote_members=False, can_change_info=False,
        can_post_messages=False, can_edit_messages=False, can_invite_users=False,
        can_pin_messages=False, is_anonymous=False)
    _client_ab = FakeApp()

    # _admin_has_right matrix
    check("ab2637 owner always has rights",
          await B._admin_has_right(_client_ab, -100123, B.OWNER_ID, "can_restrict_members") is True)
    _status_ab[500] = B.ChatMemberStatus.OWNER
    check("ab2637 creator has rights",
          await B._admin_has_right(_client_ab, -100123, 500, "can_restrict_members") is True)
    check("ab2637 admin with right",
          await B._admin_has_right(_client_ab, -100123, 111, "can_restrict_members") is True)
    _privs_ab[112] = _no_privs_ab
    check("ab2637 admin without right",
          await B._admin_has_right(_client_ab, -100123, 112, "can_restrict_members") is False)
    _status_ab[113] = B.ChatMemberStatus.MEMBER
    check("ab2637 member has no right",
          await B._admin_has_right(_client_ab, -100123, 113, "can_restrict_members") is None)
    _raise_member_ab.add(114)
    check("ab2637 lookup failure is None",
          await B._admin_has_right(_client_ab, -100123, 114, "can_restrict_members") is None)
    _raise_member_ab.discard(114)

    # warn on an ADMIN target is refused before any warn is counted
    _chat_ab = B.DATA["chats"].setdefault("-100123", {"title": "", "msgs": {}, "warns": {}})
    _chat_ab.setdefault("warns", {}).clear()
    _status_ab[222] = B.ChatMemberStatus.ADMINISTRATOR
    FakeMessage.outbox.clear()
    await B.cmd_warn(_client_ab, FakeMessage("/warn", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=222, name="Prince")))
    check("ab2637 warn on admin refused",
          any("admin hai" in t and "warn nahi kar sakte" in t for _, t in FakeMessage.outbox))
    check("ab2637 warn on admin not counted",
          _chat_ab["warns"].get("222", 0) == 0, str(_chat_ab["warns"]))
    # warn on a normal user counts
    _status_ab[333] = B.ChatMemberStatus.MEMBER
    FakeMessage.outbox.clear()
    await B.cmd_warn(_client_ab, FakeMessage("/warn", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 warn on member counts",
          any("warn 1/3" in t for _, t in FakeMessage.outbox)
          and _chat_ab["warns"].get("333") == 1, str(_chat_ab["warns"]))

    # mute by an admin WITHOUT the restrict right is refused honestly
    _restrict_fail_ab = [None]
    _real_restrict_ab = FakeApp.restrict_chat_member

    async def _restrict_ab(self, chat_id, user_id, permissions=None, **kwargs):
        if _restrict_fail_ab[0] is not None:
            raise _restrict_fail_ab[0]
        FakeApp.calls.append(("restrict", chat_id, user_id))
        return True

    FakeApp.restrict_chat_member = _restrict_ab
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=112, name="NoRight", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute without right refused",
          any("Tumhare pass mute karne ki permission nahi hai" in t for _, t in FakeMessage.outbox)
          and ("restrict", -100123, 333) not in FakeApp.calls)
    # mute by an admin WITH the right works
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute with right works",
          ("restrict", -100123, 333) in FakeApp.calls
          and any("mute ho gaya" in t for _, t in FakeMessage.outbox))

    class UserAdminInvalid(Exception):
        pass

    class ChatAdminRequired(Exception):
        pass

    # mute failure reasons are honest, not "mujhe admin banao"
    _restrict_fail_ab[0] = UserAdminInvalid("user is admin")
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute target-admin says so",
          any("admin hai" in t and "admin ko mute nahi kar sakte" in t for _, t in FakeMessage.outbox))
    _restrict_fail_ab[0] = ChatAdminRequired("bot not admin")
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute bot-not-admin says so",
          any("permission bhi hai" in t or "admin" in t for _, t in FakeMessage.outbox))
    _restrict_fail_ab[0] = FloodWait(5)
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute floodwait says so",
          any("Telegram ne thoda rukne ko bola (5 sec)" in t for _, t in FakeMessage.outbox))
    _restrict_fail_ab[0] = RuntimeError("weird-boom")
    FakeMessage.outbox.clear()
    await B.cmd_mute(_client_ab, FakeMessage("/mute", uid=111, name="Admin", chat_id=-100123,
                                             reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 mute unknown error recorded honestly",
          any("nahi ho paya (RuntimeError)" in t for _, t in FakeMessage.outbox))
    _restrict_fail_ab[0] = None
    FakeApp.restrict_chat_member = _real_restrict_ab
    # ban by an admin without the right is refused honestly
    _ban_fail_ab = [None]
    _real_ban_ab = FakeApp.ban_chat_member

    async def _ban_ab(self, chat_id, user_id, **kwargs):
        if _ban_fail_ab[0] is not None:
            raise _ban_fail_ab[0]
        FakeApp.calls.append(("ban", chat_id, user_id))
        return True

    FakeApp.ban_chat_member = _ban_ab
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    await B.cmd_ban(_client_ab, FakeMessage("/ban", uid=112, name="NoRight", chat_id=-100123,
                                            reply_to=FakeMessage("bad", uid=333, name="Ravi")))
    check("ab2637 ban without right refused",
          any("Tumhare pass ban karne ki permission nahi hai" in t for _, t in FakeMessage.outbox)
          and ("ban", -100123, 333) not in FakeApp.calls)
    FakeApp.ban_chat_member = _real_ban_ab

    # /utag: a FloodWait mid-run waits and continues instead of dying with
    # "mujhe admin banao" (the live bug: 20-30 tags, then the error)
    _send_calls_ab = []
    _orig_send_ab = FakeApp.send_message

    async def _send_ab(self, chat_id, text, **kwargs):
        _send_calls_ab.append(text)
        if len(_send_calls_ab) == 1:
            raise FloodWait(1)
        return await _orig_send_ab(self, chat_id, text, **kwargs)

    FakeApp.send_message = _send_ab
    FakeApp.members_override = [
        FakeChatMember(FakeUser(2000 + i, f"M{i}"), "member") for i in range(20)]
    FakeMessage.outbox.clear()
    await B.cmd_utag(_client_ab, FakeMessage("/utag hello", uid=7966027018, name="Sanji", chat_id=-100123))
    check("ab2637 utag floodwait resumes and finishes",
          any("20 members ko tag kar diya" in t for _, t in FakeMessage.outbox)
          and not any("admin banao" in t for _, t in FakeMessage.outbox))
    FakeApp.send_message = _orig_send_ab
    # /utag with nobody to tag: bot-not-admin blames admin rights, bot-admin
    # says plainly that nobody was found
    FakeApp.members_override = []
    _status_ab["me"] = B.ChatMemberStatus.MEMBER
    FakeMessage.outbox.clear()
    await B.cmd_utag(_client_ab, FakeMessage("/utag hi", uid=7966027018, name="Sanji", chat_id=-100123))
    check("ab2637 utag zero + bot not admin blames admin",
          any("koi member nahi mila" in t and "admin banao" in t for _, t in FakeMessage.outbox))
    _status_ab.pop("me", None)
    FakeMessage.outbox.clear()
    await B.cmd_utag(_client_ab, FakeMessage("/utag hi", uid=7966027018, name="Sanji", chat_id=-100123))
    check("ab2637 utag zero + bot admin says nobody found",
          any("koi member nahi mila" in t and "admin banao" not in t for _, t in FakeMessage.outbox))
    FakeApp.members_override = None
    FakeApp.get_chat_member = _real_get_member_ab
    B.is_chat_admin = _real_is_admin_ab

    # ---- v2.6.38: broadcast rewrite — batches + FloodWait retry, dead-id
    # cleanup, counts, progress, cancel, preview/confirm. ----
    _bc_users = dict(B.DATA["users"])
    _bc_chats = dict(B.DATA["chats"])
    _orig_send_bc = FakeApp.send_message
    try:
        # (a) FloodWait then success on retry
        B.DATA["users"] = {"111": {"name": "A", "dm": True}, "222": {"name": "B", "dm": True}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}}
        _fw_seen = []

        async def _send_bc_fw(self, chat_id, text, **kwargs):
            _fw_seen.append(chat_id)
            if chat_id == 111 and _fw_seen.count(111) == 1:
                raise FloodWait(1)
            return await _orig_send_bc(self, chat_id, text, **kwargs)

        FakeApp.send_message = _send_bc_fw
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2638 floodwait retry then ok",
              _bc_counts["u_ok"] == 2 and _bc_counts["g_ok"] == 1
              and _bc_counts["u_fail"] == 0 and _bc_counts["g_fail"] == 0,
              str(_bc_counts))
        check("bc2638 floodwait target got 2 attempts",
              _fw_seen.count(111) == 2, str(_fw_seen))
        FakeApp.send_message = _orig_send_bc

        # (b) v2.6.46: blocked / no-peer users and write-forbidden groups are
        # SKIPPED but KEPT in DATA — only UserDeactivated is removed.
        B.DATA["users"] = {"111": {"name": "A", "dm": True}, "222": {"name": "Blocked", "dm": True},
                           "333": {"name": "Deactivated", "dm": True}, "444": {"name": "NoPeer", "dm": True}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}, "-1002": {"title": "NoWrite"},
                           "-1003": {"title": "NoPeerG"}}

        async def _send_bc_dead(self, chat_id, text, **kwargs):
            if chat_id == 222:
                raise B.UserBlocked("user blocked the bot")
            if chat_id == 333:
                raise B.UserDeactivated("account deleted")
            if chat_id == 444:
                raise B.PeerIdInvalid("no peer access")
            if chat_id == -1002:
                raise B.ChatWriteForbidden("no write access")
            if chat_id == -1003:
                raise B.PeerIdInvalid("no peer access")
            return await _orig_send_bc(self, chat_id, text, **kwargs)

        FakeApp.send_message = _send_bc_dead
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2646 blocked + no-peer users kept, only deactivated removed",
              "222" in B.DATA["users"] and "444" in B.DATA["users"]
              and "333" not in B.DATA["users"] and "111" in B.DATA["users"],
              str(list(B.DATA["users"])))
        check("bc2646 write-forbidden + no-peer groups kept, none removed",
              "-1002" in B.DATA["chats"] and "-1003" in B.DATA["chats"]
              and "-1001" in B.DATA["chats"], str(list(B.DATA["chats"])))
        check("bc2646 removed/fail counts",
              _bc_counts["u_removed"] == 1 and _bc_counts["g_removed"] == 0
              and _bc_counts["u_ok"] == 1 and _bc_counts["g_ok"] == 1
              and _bc_counts["u_fail"] == 2 and _bc_counts["g_fail"] == 2,
              str(_bc_counts))
        async def _send_bc_once_check(self, chat_id, text, **kwargs):
            if chat_id == 444:
                raise B.PeerIdInvalid("no peer access")
            if chat_id == 333:
                raise B.UserDeactivated("account deleted")
            return await _orig_send_bc(self, chat_id, text, **kwargs)
        FakeApp.send_message = _send_bc_once_check
        _r444 = await B._bc_send_once(444, "x", B._BC_DEAD_USER, skip_types=B._BC_SKIP_USER)
        _r333 = await B._bc_send_once(333, "x", B._BC_DEAD_USER, skip_types=B._BC_SKIP_USER)
        FakeApp.send_message = _orig_send_bc
        check("bc2646 _bc_send_once: PeerIdInvalid=fail (kept), Deactivated=dead",
              _r444 == "fail" and _r333 == "dead", f"{_r444}/{_r333}")

        # (b2) v2.6.82: PeerIdInvalid (deploy ke baad peer cache khaali)
        # par Bot API fallback — zinda DM user ko message chala jata hai,
        # blocked/deactivated/chat-not-found asli wajah ke saath.
        async def _fb_ok(chat_id, text, kind="text", file_id=None):
            return "ok", ""
        B._bc_botapi_fallback = _fb_ok
        FakeApp.send_message = _send_bc_dead
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2682 PeerIdInvalid user+group Bot API se ok",
              _bc_counts["u_ok"] == 2 and _bc_counts["g_ok"] == 2
              and _bc_counts["u_fail"] == 1 and _bc_counts["g_fail"] == 1,
              str(_bc_counts))
        check("bc2682 fail wajah: blocked + no_rights ginaye",
              _bc_counts["u_reasons"].get("blocked") == 1
              and _bc_counts["g_reasons"].get("no_rights") == 1,
              str(_bc_counts))
        FakeApp.send_message = _orig_send_bc

        async def _fb_blocked(chat_id, text, kind="text", file_id=None):
            return "dead", "blocked"  # v2.6.88: pakka blocked hat-ta hai
        B._bc_botapi_fallback = _fb_blocked
        FakeApp.send_message = _send_bc_once_check
        _r444, _why444 = await B._bc_send_detail(
            444, "x", B._BC_DEAD_USER, skip_types=B._BC_SKIP_USER)
        check("bc2688 fallback blocked = dead/blocked (hataya jayega)",
              _r444 == "dead" and _why444 == "blocked", f"{_r444}/{_why444}")

        async def _fb_dead(chat_id, text, kind="text", file_id=None):
            return "dead", "deactivated"
        B._bc_botapi_fallback = _fb_dead
        _r444, _why444 = await B._bc_send_detail(
            444, "x", B._BC_DEAD_USER, skip_types=B._BC_SKIP_USER)
        async def _send_bc_group_peer(self, chat_id, text, **kwargs):
            raise B.PeerIdInvalid("no peer access")
        FakeApp.send_message = _send_bc_group_peer
        _rg, _whyg = await B._bc_send_detail(
            -1003, "x", (), skip_types=B._BC_SKIP_GROUP)
        check("bc2682 fallback deactivated user=dead, group kabhi dead nahi",
              _r444 == "dead" and _rg == "fail", f"{_r444}/{_rg}")
        FakeApp.send_message = _orig_send_bc
        B._bc_botapi_fallback = _bc_fallback_stub

        # (b3) v2.6.87: asli bug — bot block karne par Telegram
        # USER_IS_BLOCKED (UserIsBlocked) deta hai, UserBlocked nahi.
        # Pehle saare blocked "dusra error" me ja rahe the (109 fail).
        from pyrogram.errors import (ChannelPrivate as _ChPriv87,
                                     InputUserDeactivated as _InpDeact87,
                                     UserIsBlocked as _UIsB87)
        async def _send_bc_2687(self, chat_id, text, **kwargs):
            if chat_id == 222:
                raise _UIsB87("The user blocked you")
            if chat_id == 333:
                raise _InpDeact87("target user deleted")
            if chat_id == -1002:
                raise _ChPriv87("channel private")
            if chat_id == -1003:
                raise RuntimeError("boom-unknown")
            return await _orig_send_bc(self, chat_id, text, **kwargs)
        FakeApp.send_message = _send_bc_2687
        # skip_types khaali dekar bhi classify ho (backup raasta)
        _r87, _w87 = await B._bc_send_detail(222, "x", B._BC_DEAD_USER,
                                             skip_types=())
        check("bc2688 UserIsBlocked = dead/blocked (dusra error nahi, hataya)",
              _r87 == "dead" and _w87 == "blocked", f"{_r87}/{_w87}")
        B.DATA["users"]["333"] = {"name": "C", "dm": True}
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2688 broadcast wajah: hataye blocked+deactivated, fail not_member+other",
              _bc_counts["u_removed_reasons"].get("blocked") == 1
              and _bc_counts["u_removed_reasons"].get("deactivated") == 1
              and "blocked" not in _bc_counts["u_reasons"]
              and _bc_counts["g_reasons"].get("not_member") == 1
              and _bc_counts["g_reasons"].get("other:RuntimeError") == 1
              and "other" not in _bc_counts["u_reasons"],
              str(_bc_counts))
        check("bc2688 InputUserDeactivated + UserIsBlocked dono removed",
              "333" not in B.DATA["users"] and "222" not in B.DATA["users"]
              and _bc_counts["u_removed"] == 2, str(_bc_counts))
        check("bc2687 unknown label me exact error naam",
              B._bc_reason_label("other:RuntimeError")
              == "dusra error (RuntimeError)"
              and B._bc_reason_label("blocked") == "bot block kiya hua")
        FakeApp.send_message = _orig_send_bc
        # Bot API fallback ke naye shabdon ki pehchan
        async def _fb87_fail(desc):
            async def _raise(chat_id, text, reply_markup=None,
                             reply_to_message_id=None):
                raise RuntimeError(f"Bot API sendMessage HTTP 403: {desc}")
            return _raise
        _orig_botapi_send87 = B._botapi_send_message
        for _desc87, _want87 in (
                ("Forbidden: bot was blocked by the user", "blocked"),
                ("Forbidden: user is deactivated", "deactivated"),
                ("Bad Request: chat not found", "not_found"),
                ("Forbidden: bot was kicked from the supergroup chat",
                 "not_member"),
                ("Bad Request: CHAT_WRITE_FORBIDDEN", "no_rights"),
                ("Forbidden: something weird", "other:HTTP403")):
            B._botapi_send_message = await _fb87_fail(_desc87)
            _rf87, _wf87 = await _orig_bc_fallback(222, "x")
            check(f"bc2687 fallback pehchan: {_want87}",
                  _wf87 == _want87, f"{_desc87} -> {_rf87}/{_wf87}")
        B._botapi_send_message = _orig_botapi_send87

        # (c) ok/fail counts: one user raises a generic error, rest succeed
        B.DATA["users"] = {"111": {"name": "A", "dm": True}, "222": {"name": "Boom", "dm": True}, "333": {"name": "C", "dm": True}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}}

        async def _send_bc_fail(self, chat_id, text, **kwargs):
            if chat_id == 222:
                raise RuntimeError("boom")
            return await _orig_send_bc(self, chat_id, text, **kwargs)

        FakeApp.send_message = _send_bc_fail
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2638 ok/fail counts",
              _bc_counts["u_ok"] == 2 and _bc_counts["u_fail"] == 1
              and _bc_counts["g_ok"] == 1 and _bc_counts["g_fail"] == 0
              and _bc_counts["u_removed"] == 0 and _bc_counts["g_removed"] == 0,
              str(_bc_counts))
        FakeApp.send_message = _orig_send_bc

        # progress: 55 targets -> status message edited at 50 sends + final
        B.DATA["users"] = {str(1000 + i): {"name": f"U{i}", "dm": True} for i in range(55)}
        B.DATA["chats"] = {}
        FakeMessage.edits.clear()
        _status_bc = FakeMessage("start", uid=7966027018, chat_id=7966027018, ctype="private")
        _bc_counts = await B.do_broadcast("test hello", status_msg=_status_bc)
        check("bc2638 progress edits + final summary",
              len(FakeMessage.edits) >= 2
              and "Broadcast ho gaya!" in FakeMessage.edits[-1][1]
              and "55 ok" in FakeMessage.edits[-1][1],
              str([e[1][:60] for e in FakeMessage.edits]))
        check("bc2638 progress 55 ok", _bc_counts["u_ok"] == 55, str(_bc_counts))

        # cancel: job flag cleared mid-run stops after the current batch
        B.DATA["users"] = {str(2000 + i): {"name": f"U{i}", "dm": True} for i in range(45)}
        B.DATA["chats"] = {}
        _cancel_after = []

        async def _send_bc_cancel(self, chat_id, text, **kwargs):
            _cancel_after.append(chat_id)
            if len(_cancel_after) == 25:
                B._BC_JOB["active"] = False
            return await _orig_send_bc(self, chat_id, text, **kwargs)

        FakeApp.send_message = _send_bc_cancel
        _bc_counts = await B.do_broadcast("test hello")
        check("bc2638 cancel stops mid-run",
              _bc_counts["cancelled"] is True and _bc_counts["u_ok"] < 45
              and len(_cancel_after) <= 40, str(_bc_counts))
        FakeApp.send_message = _orig_send_bc

        # preview: owner text -> preview with counts + confirm buttons, nothing sent
        B.DATA["users"] = {"111": {"name": "A", "dm": True}, "222": {"name": "B", "dm": True}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}}
        B.OWNER_PENDING[B.OWNER_ID] = "broadcast"
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        _owner_msg_bc = FakeMessage("hello sabko", uid=7966027018, name="Sanji",
                                    chat_id=7966027018, ctype="private")
        _consumed_bc = await B.handle_owner_pending(_owner_msg_bc)
        _pv_bc = FakeMessage.outbox_full[-1] if FakeMessage.outbox_full else None
        check("bc2638 preview shows counts + confirm buttons, nothing sent",
              _consumed_bc is True
              and B.OWNER_PENDING.get(B.OWNER_ID) == "bc_preview"
              and B._BC_DRAFT.get(B.OWNER_ID) == "hello sabko"
              and _pv_bc is not None and "2 DM users" in _pv_bc[1] and "1 groups" in _pv_bc[1]
              and "own:bc_send" in _cbs_of(_pv_bc[2].get("reply_markup"))
              and "own:bc_cancel" in _cbs_of(_pv_bc[2].get("reply_markup")),
              str(_pv_bc[1][:120]) if _pv_bc else "no outbox")
        B.OWNER_PENDING.pop(B.OWNER_ID, None)
        B._BC_DRAFT.pop(B.OWNER_ID, None)
    finally:
        FakeApp.send_message = _orig_send_bc
        B.DATA["users"] = _bc_users
        B.DATA["chats"] = _bc_chats

    # ---- v2.6.39: dispatch routing for the new commands ----
    for _cmd2639, _h2639 in {"export": "cmd_export", "setwelcome": "cmd_setwelcome",
                            "delwelcome": "cmd_delwelcome", "setgoodbye": "cmd_setgoodbye",
                            "delgoodbye": "cmd_delgoodbye", "addword": "cmd_addword",
                            "delword": "cmd_delword", "words": "cmd_words"}.items():
        check(f"dispatch v2639 /{_cmd2639} -> {_h2639}",
              DISPATCH_MAP.get(_cmd2639) == _h2639, f"got {DISPATCH_MAP.get(_cmd2639)}")

    # ---- v2.6.39 export backup (per export-backup-v2639-plan.md) ----
    _exp_users = B.DATA["users"]
    _exp_chats = B.DATA["chats"]
    try:
        B.DATA["users"] = {"111": {"name": "A", "coins": 100, "bank": 50},
                           "222": {"name": "B", "coins": 0, "bank": 0}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}}
        _exp = B._do_export()
        _exp_date = datetime.now().strftime("%Y-%m-%d")
        check("export filename dated + version",
              _exp["name"] == f"chulbuli-backup-{_exp_date}-v{B.VERSION}.json",
              _exp["name"])
        check("export caption counts + key warning",
              "Users: 2" in _exp["caption"] and "Groups: 1" in _exp["caption"]
              and "Total coins: $150" in _exp["caption"]
              and "forward mat karna" in _exp["caption"]
              and "API keys" in _exp["caption"], _exp["caption"])
        # save-before-send: mutate DATA, export, the file on disk has the new user
        B.DATA["users"]["333"] = {"name": "ExportTest", "coins": 0, "bank": 0}
        FakeApp.calls.clear()
        FakeMessage.outbox.clear()
        await B.cmd_export(client, FakeMessage("/export", uid=7966027018, name="Sanji",
                                               chat_id=7966027018, ctype="private"))
        _docs = [c for c in FakeApp.calls if c[0] == "send_document"]
        _doc_ok = False
        if _docs:
            with open(_docs[0][2], "r", encoding="utf-8") as _f:
                _doc_ok = "ExportTest" in _f.read()
        check("export owner: save-before-send, document has new user",
              len(_docs) == 1 and _docs[0][1] == 7966027018 and _doc_ok,
              str([(c[0], c[1]) for c in FakeApp.calls]))
        # non-owner refused, no document sent
        FakeApp.calls.clear()
        FakeMessage.outbox.clear()
        await B.cmd_export(client, FakeMessage("/export", uid=111, name="Tester",
                                               chat_id=111, ctype="private"))
        check("export non-owner refused, no document sent",
              not [c for c in FakeApp.calls if c[0] == "send_document"]
              and any("sirf owner" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        # owner panel has the export + cleanup buttons
        check("owner panel has backup + cleanup + daily buttons",
              "own:backup_now" in _cbs_of(B.owner_keyboard())
              and "own:daily_backup" in _cbs_of(B.owner_keyboard())
              and "own:cleanup" in _cbs_of(B.owner_keyboard()),
              str(_cbs_of(B.owner_keyboard())))
    finally:
        B.DATA["users"] = _exp_users
        B.DATA["chats"] = _exp_chats
        B.save_data()

    # ---- v2.6.46 cleanup: PeerIdInvalid/UserBlocked never delete ----
    # (rewritten from the v2.6.39 test — old semantics removed dead ids on
    # UserBlocked/PeerIdInvalid, which wiped ~600 group-only users.)
    _cl_users = B.DATA["users"]
    _cl_chats = B.DATA["chats"]
    _cl_backup = None
    try:
        B.DATA["users"] = {"111": {"name": "Alive"}, "222": {"name": "Blocked"},
                           "333": {"name": "Gone"}, "444": {"name": "NoPeer"},
                           "555": {"name": "Mystery"}, "666": {"name": "BotBlocked"}}
        B.DATA["chats"] = {"-1001": {"title": "AdminG"}, "-1002": {"title": "LeftG"},
                           "-1003": {"title": "MemberG"}, "-1004": {"title": "GoneG"}}
        FakeApp.get_chat_fail = {222: B.UserBlocked("blocked"),
                                 333: B.UserDeactivated("deleted"),
                                 444: B.PeerIdInvalid("no peer"),
                                 555: RuntimeError("weird"),
                                 666: B.UserIsBlocked("The user blocked you")}
        FakeApp.member_fail = {-1004: B.UserNotParticipant("not a member")}
        FakeApp.member_status = {-1002: "left", -1003: "member"}
        _scan46 = await B._scan_dead_ids()
        check("cleanup2688 scan: deactivated+UserIsBlocked flagged, UserBlocked/Peer kept",
              _scan46["u_remove"] == ["333", "666"]
              and _scan46["u_blocked"] == 1 and _scan46["u_deactivated"] == 1
              and _scan46["g_remove"] == ["-1002", "-1004"]
              and _scan46["u_checked"] == 6 and _scan46["g_checked"] == 4
              and _scan46["kept_unknown"] == 1
              and "Gone" in _scan46["u_samples"] and "LeftG" in _scan46["g_samples"],
              str(_scan46))
        _pv2688 = B._cleanup_preview_text(_scan46)
        check("cleanup2688 preview: blocked/deactivated ginti + PeerIdInvalid suraksha",
              "bot block kiya hua 1" in _pv2688
              and "account band/deleted 1" in _pv2688
              and "PeerIdInvalid" in _pv2688, _pv2688)
        check("cleanup scan deletes nothing by itself",
              len(B.DATA["users"]) == 6 and len(B.DATA["chats"]) == 4,
              f"{len(B.DATA['users'])}/{len(B.DATA['chats'])}")
        _cl2 = await B._cleanup_dead_ids(_scan46)
        _cl_backup = _cl2.get("backup") or None
        check("cleanup2688 apply: blocked+deactivated hate, zinda/peer/unknown bache",
              "333" not in B.DATA["users"] and "666" not in B.DATA["users"]
              and "222" in B.DATA["users"] and "444" in B.DATA["users"]
              and "555" in B.DATA["users"] and "111" in B.DATA["users"]
              and "-1002" not in B.DATA["chats"] and "-1004" not in B.DATA["chats"]
              and "-1001" in B.DATA["chats"] and "-1003" in B.DATA["chats"]
              and _cl2["u_removed"] == 2 and _cl2["u_blocked"] == 1
              and _cl2["u_deactivated"] == 1 and _cl2["g_removed"] == 2, str(_cl2))
        _bk_ok = bool(_cl_backup) and os.path.exists(_cl_backup)
        _bk_users = -1
        if _bk_ok:
            try:
                _bk_users = len(json.load(open(_cl_backup, encoding="utf-8")).get("users", {}))
            except Exception:
                _bk_users = -2
        check("cleanup apply saves a pre-cleanup backup first (6 users inside)",
              _bk_ok and _bk_users == 6, f"{_cl_backup} users={_bk_users}")
    finally:
        FakeApp.get_chat_fail = {}
        FakeApp.member_fail = {}
        FakeApp.member_status = {}
        if _cl_backup:
            try:
                os.remove(_cl_backup)
            except OSError:
                pass
        B.DATA["users"] = _cl_users
        B.DATA["chats"] = _cl_chats
        B.save_data()

    # ---- v2.6.39 broadcast 2.0: targets, media, scheduling, preview ----
    _b2_users = B.DATA["users"]
    _b2_chats = B.DATA["chats"]
    _b2_recent = B.DATA["recent"]
    try:
        B.DATA["users"] = {"111": {"name": "A", "dm": True}, "222": {"name": "B", "dm": True}}
        B.DATA["chats"] = {"-1001": {"title": "G1"}}
        FakeMessage.outbox.clear()
        await B.do_broadcast("hi sabko", targets="users")
        _got = {c for c, _ in FakeMessage.outbox}
        check("broadcast targets=users: only DMs", _got == {111, 222}, str(_got))
        FakeMessage.outbox.clear()
        await B.do_broadcast("hi sabko", targets="groups")
        _got = {c for c, _ in FakeMessage.outbox}
        check("broadcast targets=groups: only groups", _got == {-1001}, str(_got))
        # active users only: 111 was recent in the last 7 days, 222 was not
        _now = int(time.time())
        B.DATA["recent"] = {"-1001": [{"u": 111, "n": "A", "t": "hi", "ts": _now, "m": 1, "bot": False},
                                      {"u": 222, "n": "B", "t": "old", "ts": _now - 10 * 86400, "m": 2, "bot": False}]}
        FakeMessage.outbox.clear()
        await B.do_broadcast("hi sabko", targets="active")
        _got = {c for c, _ in FakeMessage.outbox}
        check("broadcast targets=active: only recent users", _got == {111}, str(_got))
        # media: photo with caption goes via send_photo
        FakeApp.calls.clear()
        await B.do_broadcast("media cap", kind="photo", file_id="PHOTO1")
        _photos = [c for c in FakeApp.calls if c[0] == "send_photo"]
        check("broadcast media photo: send_photo with exact caption, no header",
              len(_photos) == 3 and all(p[2] == "PHOTO1" for p in _photos)
              and all((p[3].get("caption") or "") == "media cap" for p in _photos),
              str(_photos))
        FakeApp.calls.clear()
        await B.do_broadcast("vid cap", kind="video", file_id="VID1")
        _vids = [c for c in FakeApp.calls if c[0] == "send_video"]
        check("broadcast media video: send_video", len(_vids) == 3, str(len(_vids)))
        # scheduling: parse + tick
        _t30 = B._parse_schedule_time("30")
        check("schedule parse minutes",
              _t30 is not None and abs(_t30 - (int(time.time()) + 1800)) < 10,
              str(_t30))
        check("schedule parse rejects junk",
              B._parse_schedule_time("abc") is None
              and B._parse_schedule_time("25:99") is None
              and B._parse_schedule_time("") is None, "")
        _t_hhmm = B._parse_schedule_time("18:30")
        check("schedule parse HH:MM is within next 24h",
              _t_hhmm is not None and int(time.time()) < _t_hhmm <= int(time.time()) + 86400,
              str(_t_hhmm))
        B.DATA["scheduled_broadcasts"] = [{"text": "sched!", "kind": "text", "file_id": None,
                                           "targets": "users", "run_at": _now - 10, "created": _now}]
        FakeMessage.outbox.clear()
        await B._scheduled_broadcast_tick()
        check("scheduled tick sends due item + empties list",
              B.DATA["scheduled_broadcasts"] == []
              and any("sched!" in t for _, t in FakeMessage.outbox)
              and {c for c, _ in FakeMessage.outbox} == {111, 222},
              str(FakeMessage.outbox))
        # preview: target + schedule buttons present, nothing sent
        B.OWNER_PENDING[B.OWNER_ID] = "broadcast"
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        _pv2 = FakeMessage("hello sabko", uid=7966027018, name="Sanji",
                           chat_id=7966027018, ctype="private")
        _consumed2 = await B.handle_owner_pending(_pv2)
        _pv2m = FakeMessage.outbox_full[-1] if FakeMessage.outbox_full else None
        _cbs2 = _cbs_of(_pv2m[2].get("reply_markup")) if _pv2m else []
        check("broadcast 2.0 preview has target + schedule buttons",
              _consumed2 is True and "own:bc_send_users" in _cbs2
              and "own:bc_send_groups" in _cbs2 and "own:bc_send_active" in _cbs2
              and "own:bc_sched" in _cbs2 and "own:bc_send" in _cbs2
              and "own:bc_cancel" in _cbs2, str(_cbs2))
        B.OWNER_PENDING.pop(B.OWNER_ID, None)
        B._BC_DRAFT.pop(B.OWNER_ID, None)
        B._BC_MEDIA_DRAFT.pop(B.OWNER_ID, None)
        # media preview: owner photo in DM while broadcast pending
        B.OWNER_PENDING[B.OWNER_ID] = "broadcast"
        _mp = FakeMessage("", uid=7966027018, name="Sanji", chat_id=7966027018, ctype="private")
        class _Photo2639:
            file_id = "PHOTO9"
        _mp.photo = _Photo2639()
        _mp.video = None
        _mp.caption = "media cap"
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.private_media_handler(client, _mp)
        check("media broadcast: owner photo -> preview with photo kind",
              B.OWNER_PENDING.get(B.OWNER_ID) == "bc_preview"
              and B._BC_MEDIA_DRAFT.get(B.OWNER_ID, {}).get("file_id") == "PHOTO9"
              and B._BC_MEDIA_DRAFT.get(B.OWNER_ID, {}).get("kind") == "photo"
              and B._BC_DRAFT.get(B.OWNER_ID) == "media cap"
              and bool(FakeMessage.outbox_full)
              and "Photo" in FakeMessage.outbox_full[-1][1], "")
        B.OWNER_PENDING.pop(B.OWNER_ID, None)
        B._BC_DRAFT.pop(B.OWNER_ID, None)
        B._BC_MEDIA_DRAFT.pop(B.OWNER_ID, None)
        # schedule flow: preview -> schedule -> time text -> item stored
        B._BC_DRAFT[B.OWNER_ID] = "later hi"
        B.OWNER_PENDING[B.OWNER_ID] = "bc_schedule"
        FakeMessage.outbox.clear()
        _sch = FakeMessage("45", uid=7966027018, name="Sanji", chat_id=7966027018, ctype="private")
        _consumed3 = await B.handle_owner_pending(_sch)
        _sched = B.DATA["scheduled_broadcasts"]
        check("schedule flow stores item for later",
              _consumed3 is True and len(_sched) == 1
              and _sched[0]["text"] == "later hi" and _sched[0]["targets"] == "all"
              and _sched[0]["run_at"] > int(time.time())
              and B.OWNER_PENDING.get(B.OWNER_ID) is None
              and any("schedule ho gaya" in t for _, t in FakeMessage.outbox),
              str(_sched))
    finally:
        B.DATA["users"] = _b2_users
        B.DATA["chats"] = _b2_chats
        B.DATA["recent"] = _b2_recent
        B.DATA["scheduled_broadcasts"] = []
        B.OWNER_PENDING.pop(B.OWNER_ID, None)
        B._BC_DRAFT.pop(B.OWNER_ID, None)
        B._BC_MEDIA_DRAFT.pop(B.OWNER_ID, None)
        B.save_data()

    # ---- v2.6.39 welcome + goodbye ----
    _wl_chat = -100700
    try:
        FakeMessage.outbox.clear()
        _wm = FakeMessage("", uid=999, name="X", chat_id=_wl_chat)
        _wm.new_chat_members = [FakeUser(555, "Ravi")]
        await B.welcome_new(client, _wm)
        check("welcome default text on join",
              any("Ravi" in t and "welcome" in t.lower() for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        B._chat_data(_wl_chat)["welcome"] = "Namaste {name}, {group} me swagat hai!"
        FakeMessage.outbox.clear()
        _wm2 = FakeMessage("", uid=999, name="X", chat_id=_wl_chat)
        _wm2.new_chat_members = [FakeUser(555, "Ravi")]
        await B.welcome_new(client, _wm2)
        check("welcome custom text fills {name} {group}",
              any("Namaste Ravi" in t and "Test Group me swagat hai" in t
                  for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        _lm = FakeMessage("", uid=999, name="X", chat_id=_wl_chat)
        _lm.left_chat_member = FakeUser(555, "Ravi")
        await B.goodbye_member(client, _lm)
        check("goodbye silent when not set", FakeMessage.outbox == [], str(FakeMessage.outbox))
        B._chat_data(_wl_chat)["goodbye"] = "Bye {name}, {group} tumhe yaad karega!"
        FakeMessage.outbox.clear()
        await B.goodbye_member(client, _lm)
        check("goodbye custom text on leave",
              any("Bye Ravi" in t and "Test Group tumhe yaad karega" in t
                  for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        _bm = FakeMessage("", uid=999, name="X", chat_id=_wl_chat)
        _bot = FakeUser(777, "SomeBot")
        _bot.is_bot = True
        _bm.new_chat_members = [_bot]
        await B.welcome_new(client, _bm)
        check("welcome skips bots", FakeMessage.outbox == [], str(FakeMessage.outbox))
    finally:
        B._chat_data(_wl_chat)["welcome"] = ""
        B._chat_data(_wl_chat)["goodbye"] = ""

    # ---- v2.6.39 welcome/goodbye setter commands ----
    _wc = -100701
    try:
        FakeMessage.outbox.clear()
        await B.cmd_setwelcome(client, FakeMessage("/setwelcome Hello {name}!", uid=7966027018,
                                                   name="Sanji", chat_id=_wc))
        check("setwelcome stores text (owner)",
              B._chat_data(_wc).get("welcome") == "Hello {name}!",
              str(B._chat_data(_wc).get("welcome")))
        await B.cmd_setgoodbye(client, FakeMessage("/setgoodbye Bye {name}", uid=7966027018,
                                                   name="Sanji", chat_id=_wc))
        check("setgoodbye stores text (owner)",
              B._chat_data(_wc).get("goodbye") == "Bye {name}", "")
        await B.cmd_delwelcome(client, FakeMessage("/delwelcome", uid=7966027018,
                                                   name="Sanji", chat_id=_wc))
        check("delwelcome clears text",
              B._chat_data(_wc).get("welcome") == "", "")
        await B.cmd_delgoodbye(client, FakeMessage("/delgoodbye", uid=7966027018,
                                                   name="Sanji", chat_id=_wc))
        check("delgoodbye clears text",
              B._chat_data(_wc).get("goodbye") == "", "")
        _orig_is_admin2639 = B.is_chat_admin
        async def _not_admin2639(client2, chat_id, uid):
            return False
        B.is_chat_admin = _not_admin2639
        try:
            FakeMessage.outbox.clear()
            await B.cmd_setwelcome(client, FakeMessage("/setwelcome hacked", uid=333,
                                                       name="Ravi", chat_id=_wc))
            check("setwelcome non-admin refused",
                  B._chat_data(_wc).get("welcome") == ""
                  and any("Sirf admins" in t for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox))
        finally:
            B.is_chat_admin = _orig_is_admin2639
    finally:
        B._chat_data(_wc)["welcome"] = ""
        B._chat_data(_wc)["goodbye"] = ""

    # ---- v2.6.39 word filter ----
    _wf = -100702
    try:
        await B.cmd_addword(client, FakeMessage("/addword bakwas", uid=7966027018,
                                                name="Sanji", chat_id=_wf))
        check("addword stores lowercase word",
              B._chat_data(_wf).get("wordfilter") == ["bakwas"], "")
        FakeMessage.outbox.clear()
        await B.cmd_addword(client, FakeMessage("/addword BAKWAS", uid=7966027018,
                                                name="Sanji", chat_id=_wf))
        check("addword duplicate refused",
              B._chat_data(_wf).get("wordfilter") == ["bakwas"]
              and any("pehle se ban" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_words(client, FakeMessage("/words", uid=7966027018, name="Sanji", chat_id=_wf))
        check("words lists banned words",
              any("bakwas" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        _orig_is_admin2639b = B.is_chat_admin
        async def _not_admin2639b(client2, chat_id, uid):
            return False
        B.is_chat_admin = _not_admin2639b
        try:
            _del2639 = []
            async def _mark_deleted2639():
                _del2639.append(1)
                return True
            _bad2639 = FakeMessage("ye bakwas hai", uid=333, name="Ravi", chat_id=_wf)
            _bad2639.delete = _mark_deleted2639
            FakeMessage.outbox.clear()
            await B.group_text_handler(client, _bad2639)
            check("word filter deletes banned-word message (non-admin)",
                  _del2639 == [1], f"deleted={_del2639} outbox={FakeMessage.outbox}")
            async def _is_admin2639b(client2, chat_id, uid):
                return True
            B.is_chat_admin = _is_admin2639b
            _del2639b = []
            async def _mark_deleted2639b():
                _del2639b.append(1)
                return True
            _ok2639 = FakeMessage("ye bakwas hai", uid=222, name="Admin2", chat_id=_wf)
            _ok2639.delete = _mark_deleted2639b
            FakeMessage.outbox.clear()
            await B.group_text_handler(client, _ok2639)
            check("word filter exempts admins",
                  _del2639b == [], f"deleted={_del2639b}")
        finally:
            B.is_chat_admin = _orig_is_admin2639b
        await B.cmd_delword(client, FakeMessage("/delword bakwas", uid=7966027018,
                                                name="Sanji", chat_id=_wf))
        check("delword removes word",
              B._chat_data(_wf).get("wordfilter") == [], "")
    finally:
        B._chat_data(_wf)["wordfilter"] = []

    # ---- v2.6.39 global music toggle ----
    _mus_toggles = dict(B.DATA.get("toggles", {}))
    try:
        B.DATA.setdefault("toggles", {})["music"] = False
        FakeMessage.outbox.clear()
        await B.cmd_music(client, FakeMessage("/queue", uid=111, name="Tester", chat_id=-100123))
        check("music toggle OFF blocks /queue",
              any("Music off hai" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_music(client, FakeMessage("/play kuch gaana", uid=111, name="Tester",
                                              chat_id=-100123))
        check("music toggle OFF blocks /play",
              any("Music off hai" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        _mq = FakeCallbackQuery("mus:skip", uid=111,
                                message=FakeMessage("", uid=111, chat_id=-100123))
        await B.music_callbacks(client, _mq)
        check("music toggle OFF blocks player buttons",
              any("Music off hai" in (a[0] or "") for a in _mq.answers),
              str(_mq.answers))
        _tq = FakeCallbackQuery("own:toggles", uid=7966027018,
                                message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                    ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _tq)
        _tg_edits = [e for e in FakeMessage.edits if "Feature Toggles" in e[1]]
        _tg_cbs = _cbs_of(_tg_edits[-1][2].get("reply_markup")) if _tg_edits else []
        check("music toggle shows in toggles screen",
              "own:tg_music" in _tg_cbs, str(_tg_cbs))
        B.DATA["toggles"]["music"] = True
        FakeMessage.outbox.clear()
        await B.cmd_music(client, FakeMessage("/queue", uid=111, name="Tester", chat_id=-100123))
        check("music toggle ON lets /queue through",
              not any("Music off hai" in t for _, t in FakeMessage.outbox)
              and any("Queue" in t or "queue" in t.lower() for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
    finally:
        B.DATA["toggles"] = _mus_toggles

    # ---- v2.6.40: dispatch routing for the new commands ----
    for _cmd2640, _h2640 in {"duel": "cmd_duel", "slot": "cmd_slot",
                            "import": "cmd_import"}.items():
        check(f"dispatch v2640 /{_cmd2640} -> {_h2640}",
              DISPATCH_MAP.get(_cmd2640) == _h2640, f"got {DISPATCH_MAP.get(_cmd2640)}")
    check("dispatch v2640 duel callback registered",
          any("duel_callbacks" in v for v in HANDLER_GROUPS.values()),
          str({k: len(v) for k, v in HANDLER_GROUPS.items()}))

    # ---- v2.6.40 duel ----
    _app2640 = FakeApp()
    _bot2640 = FakeUser(999, "SomeBot")
    _bot2640.is_bot = True
    FakeApp.users_by_name = {"ravi": FakeUser(333, "Ravi"), "somebot": _bot2640}
    _d_users = B.DATA["users"]
    _d_chats = B.DATA["chats"]
    _d_toggles = dict(B.DATA.get("toggles", {}))
    try:
        B.DATA["toggles"] = {"games": True, "economy": True, "chat": True, "ai": True, "music": True}
        B.DATA["users"] = {"111": dict(B.DEFAULT_USER, name="Tester", coins=5000),
                           "333": dict(B.DEFAULT_USER, name="Ravi", coins=5000)}
        B.DATA["chats"] = {"-100123": {"title": "Test Group", "msgs": {}, "warns": {}}}
        B._DUELS.clear()
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=333, name="Ravi", chat_id=-100123))
        check("duel self-duel blocked",
              any("Khud se duel" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @somebot 500", uid=111, name="Tester", chat_id=-100123))
        check("duel bot target blocked",
              any("Bot se duel nahi hota" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @nobody 500", uid=111, name="Tester", chat_id=-100123))
        check("duel unknown user refused",
              any("nahi mila" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 50", uid=111, name="Tester", chat_id=-100123))
        check("duel min bet 100",
              any("kam se kam $100" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 200000", uid=111, name="Tester", chat_id=-100123))
        check("duel max bet 100000",
              any("zyada se zyada $100,000" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.DATA["users"]["111"]["coins"] = 150
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        check("duel insufficient coins blocked",
              any("Itne coins nahi hain" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.DATA["users"]["111"]["coins"] = 5000
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester",
                                               chat_id=111, ctype="private"))
        check("duel DM vs bot (v2.6.41)",
              any("DUEL vs CHULBULI" in t for _, t in FakeMessage.outbox)
              and B.DATA["users"]["111"]["coins"] in (4500, 5500),
              str(FakeMessage.outbox) + f" coins={B.DATA['users']['111']['coins']}")
        B.DATA["users"]["111"]["coins"] = 5000
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        _duel_msg = FakeMessage.outbox_full[-1] if FakeMessage.outbox_full else None
        check("duel challenge created with accept/decline buttons",
              B._DUELS.get(333, {}).get("amount") == 500
              and _duel_msg is not None and "DUEL!" in _duel_msg[1]
              and "duel:accept:111" in _cbs_of(_duel_msg[2].get("reply_markup"))
              and "duel:decline:111" in _cbs_of(_duel_msg[2].get("reply_markup")),
              str(_duel_msg[1][:80]) if _duel_msg else "no outbox")
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        check("duel already-challenged refused",
              any("pehle se ek duel challenge" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        _dq_wrong = FakeCallbackQuery("duel:accept:111", uid=222,
                                      message=FakeMessage("", uid=222, chat_id=-100123))
        await B.duel_callbacks(_app2640, _dq_wrong)
        check("duel only challenged user may press",
              any("Koi duel challenge nahi hai" in (a[0] or "") for a in _dq_wrong.answers)
              and 333 in B._DUELS, str(_dq_wrong.answers))
        FakeMessage.edits.clear()
        _dq_dec = FakeCallbackQuery("duel:decline:111", uid=333,
                                    message=FakeMessage("", uid=333, chat_id=-100123))
        await B.duel_callbacks(_app2640, _dq_dec)
        check("duel decline cancels challenge",
              B._DUELS == {} and any("decline kar diya" in e[1] for e in FakeMessage.edits),
              str([e[1][:60] for e in FakeMessage.edits]))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        FakeMessage.edits.clear()
        _dq_acc = FakeCallbackQuery("duel:accept:111", uid=333,
                                    message=FakeMessage("", uid=333, chat_id=-100123))
        _gw111 = B.DATA["users"]["111"].get("games_won", 0)
        _gw333 = B.DATA["users"]["333"].get("games_won", 0)
        await B.duel_callbacks(_app2640, _dq_acc)
        _c111 = B.DATA["users"]["111"]["coins"]
        _c333 = B.DATA["users"]["333"]["coins"]
        check("duel accept transfers pot (winner 5500, loser 4500)",
              B._DUELS == {} and sorted([_c111, _c333]) == [4500, 5500]
              and (B.DATA["users"]["111"].get("games_won", 0) - _gw111,
                   B.DATA["users"]["333"].get("games_won", 0) - _gw333) in [(1, 0), (0, 1)]
              and any("DUEL RESULT" in e[1] for e in FakeMessage.edits),
              f"coins={_c111},{_c333} edits={[e[1][:60] for e in FakeMessage.edits]}")
        B.DATA["users"]["111"]["coins"] = 5000
        B.DATA["users"]["333"]["coins"] = 5000
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        B._DUELS[333]["expires"] = int(time.time()) - 1
        _dq_exp = FakeCallbackQuery("duel:accept:111", uid=333,
                                    message=FakeMessage("", uid=333, chat_id=-100123))
        await B.duel_callbacks(_app2640, _dq_exp)
        check("duel expired challenge refused",
              B._DUELS == {} and any("expire ho gaya" in (a[0] or "") for a in _dq_exp.answers),
              str(_dq_exp.answers))
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        B.DATA["users"]["333"]["coins"] = 100
        _dq_poor = FakeCallbackQuery("duel:accept:111", uid=333,
                                     message=FakeMessage("", uid=333, chat_id=-100123))
        await B.duel_callbacks(_app2640, _dq_poor)
        check("duel challenged without coins cannot accept",
              B._DUELS == {} and any("Tumhare pass itne coins nahi hain" in (a[0] or "")
                                     for a in _dq_poor.answers)
              and B.DATA["users"]["111"]["coins"] == 5000
              and B.DATA["users"]["333"]["coins"] == 100, str(_dq_poor.answers))
        B.DATA["users"]["333"]["coins"] = 5000
        await B.cmd_duel(_app2640, FakeMessage("/duel @ravi 500", uid=111, name="Tester", chat_id=-100123))
        B.DATA["users"]["111"]["coins"] = 100
        _dq_poor2 = FakeCallbackQuery("duel:accept:111", uid=333,
                                      message=FakeMessage("", uid=333, chat_id=-100123))
        await B.duel_callbacks(_app2640, _dq_poor2)
        check("duel challenger broke by accept time refused",
              B._DUELS == {} and any("Challenger ke pass" in (a[0] or "") for a in _dq_poor2.answers),
              str(_dq_poor2.answers))
        B.DATA["users"]["111"]["coins"] = 5000
        # ---- slot (pure + handler) ----
        check("slot spin 3 symbols from set",
              all(len(B.slot_spin()) == 3 and all(s in B.SLOT_SYMBOLS for s in B.slot_spin())
                  for _ in range(20)))
        check("slot payout 3 same 10x, diamonds 20x, 2 same refund, else 0",
              B.slot_payout(("🍒", "🍒", "🍒"), 100) == 1000
              and B.slot_payout(("💎", "💎", "💎"), 100) == 2000
              and B.slot_payout(("🍒", "🍒", "⭐"), 100) == 100
              and B.slot_payout(("🍒", "🍋", "⭐"), 100) == 0)
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot", uid=111, name="Tester", chat_id=-100123))
        check("slot needs amount",
              any("/slot <bet>" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot 50", uid=111, name="Tester", chat_id=-100123))
        check("slot min bet 100",
              any("kam se kam $100" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.DATA["users"]["111"]["coins"] = 150
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot 500", uid=111, name="Tester", chat_id=-100123))
        check("slot insufficient coins blocked",
              any("Itne coins nahi hain" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.DATA["users"]["111"]["coins"] = 5000
        B._SLOT_LAST.clear()
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot 100", uid=111, name="Tester", chat_id=-100123))
        check("slot plays, coins move by -bet+payout",
              any("🎰" in t for _, t in FakeMessage.outbox)
              and B.DATA["users"]["111"]["coins"] in (4900, 5000, 5900, 6900),
              f"coins={B.DATA['users']['111']['coins']} outbox={FakeMessage.outbox}")
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot 100", uid=111, name="Tester", chat_id=-100123))
        check("slot 5s cooldown blocks spam",
              any("ruk ke khelo" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B._SLOT_LAST.clear()
        FakeMessage.outbox.clear()
        await B.cmd_slot(_app2640, FakeMessage("/slot 100", uid=111, name="Tester",
                                               chat_id=111, ctype="private"))
        check("slot works in DM too",
              any("🎰" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
    finally:
        FakeApp.users_by_name = {}
        B._DUELS.clear()
        B._SLOT_LAST.clear()
        B.DATA["users"] = _d_users
        B.DATA["chats"] = _d_chats
        B.DATA["toggles"] = _d_toggles
        B.save_data()

    # ---- v2.6.40 welcome DM to new joiners ----
    try:
        FakeApp.send_message_fail_ids = set()
        FakeMessage.outbox.clear()
        _wm2640 = FakeMessage("", uid=999, name="X", chat_id=-100700)
        _wm2640.new_chat_members = [FakeUser(555, "Ravi")]
        await B.welcome_new(client, _wm2640)
        check("welcome DM sent to joiner with group name",
              any(c == 555 and "hello kese ho" in t and "Test Group me aap bhi aa gye" in t
                  for c, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeApp.send_message_fail_ids = {555}
        FakeMessage.outbox.clear()
        await B.welcome_new(client, _wm2640)
        check("welcome DM failure silently skipped (group welcome still sent)",
              any("Ravi" in t and "welcome" in t.lower() for _, t in FakeMessage.outbox)
              and not any(c == 555 for c, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
    finally:
        FakeApp.send_message_fail_ids = set()

    # ---- v2.6.40 stats fix: DM users vs group members ----
    _st_users = B.DATA["users"]
    _st_chats = B.DATA["chats"]
    _st_hist = B.DATA["history"]
    _st_recent = B.DATA["recent"]
    try:
        _now2640 = int(time.time())
        B.DATA["users"] = {
            "111": dict(B.DEFAULT_USER, name="DMUser", coins=0, dm=True),
            "222": dict(B.DEFAULT_USER, name="GroupUser", coins=0),
            "333": dict(B.DEFAULT_USER, name="BothUser", coins=0, dm=True),
            "444": dict(B.DEFAULT_USER, name="Ghost", coins=0),
            "555": dict(B.DEFAULT_USER, name="OldDM", coins=0),
            "666": dict(B.DEFAULT_USER, name="OldDM2", coins=0)}
        B.DATA["chats"] = {"-1001": {"title": "G1", "msgs": {"222": 5, "333": 3}, "warns": {}}}
        B.DATA["recent"] = {
            "-1001": [{"u": 222, "n": "GroupUser", "t": "hi", "ts": _now2640, "m": 1, "bot": False}],
            "555": [{"u": 555, "n": "OldDM", "t": "hi", "ts": _now2640, "m": 1, "bot": False}]}
        B.DATA["history"] = {"666": [{"u": "OldDM2", "t": "hi", "c": 0}]}
        check("stats split counts DM vs group (backfill from history)",
              B._user_split_counts() == (4, 2), str(B._user_split_counts()))
        check("owner panel shows DM users only, no group members",
              "DM Users: 4" in B.owner_panel_text()
              and "Group Members" not in B.owner_panel_text()
              and "Total users" not in B.owner_panel_text(),
              B.owner_panel_text())
        _sq = FakeCallbackQuery("own:stats", uid=7966027018,
                                message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                    ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _sq)
        check("stats action shows DM users only",
              any("DM Users: 4" in e[1] and "Group Members" not in e[1]
                  and "Total groups: 1" in e[1] for e in FakeMessage.edits),
              str([e[1][:120] for e in FakeMessage.edits]))
        B.track_user(FakeMessage("/bal", uid=777, name="NewDM", chat_id=777, ctype="private"))
        B.track_user(FakeMessage("hi", uid=888, name="NewGrp", chat_id=-1001))
        check("track_user sets dm flag only for private chats",
              B.DATA["users"]["777"].get("dm") is True
              and B.DATA["users"]["888"].get("dm") is False
              and B._user_split_counts() == (5, 3), str(B._user_split_counts()))
    finally:
        B.DATA["users"] = _st_users
        B.DATA["chats"] = _st_chats
        B.DATA["history"] = _st_hist
        B.DATA["recent"] = _st_recent
        B.save_data()

    # ---- v2.6.48 groups list: ALL groups + status, public clickable,
    # private marked (invite links NEVER exported), pagination, cache ----
    _g_chats = B.DATA["chats"]
    _g_del = list(B.DATA.get("deleted_group_ids", []))
    try:
        # v2.6.62: pehle ke cleanup tests -1002 ko tombstone kar chuke
        # hain — is section ke liye fresh deleted list.
        B.DATA["deleted_group_ids"] = []
        B.DATA["chats"] = {"-1001": {"title": "Alpha"}, "-1002": {"title": "Beta"}}
        B._GROUPS_CACHE["rows"] = None
        FakeApp.member_count = 42
        FakeApp.chat_username_by_id = {-1001: "alphagroup"}
        FakeApp.invite_fail_ids = set()

        def _urls2640(markup):
            return [b.url for row in (markup.inline_keyboard if markup else [])
                    for b in row if getattr(b, "url", None)]

        _gq = FakeCallbackQuery("own:groups", uid=7966027018,
                                message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                    ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq)
        _g_edit = FakeMessage.edits[-1] if FakeMessage.edits else None
        _g_urls = _urls2640(_g_edit[2].get("reply_markup")) if _g_edit else []
        check("groups list shows titles + counts + status + public link",
              _g_edit is not None and "Alpha — 42 members (admin)" in _g_edit[1]
              and "Beta — 42 members (admin)" in _g_edit[1]
              and "https://t.me/alphagroup" in _g_urls
              and not any("+fakeinvite" in u for u in _g_urls),
              str(_g_edit[1][:200]) if _g_edit else "no edit")
        check("groups list answers tap immediately with checking note",
              any("check kar rahi hun" in e[1] for e in FakeMessage.edits)
              and len(_gq.answers) >= 1,
              str([e[1][:60] for e in FakeMessage.edits]))
        # second tap inside the cache window: no checking note, same list
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq)
        check("groups list cache makes re-tap instant (no checking note)",
              len(FakeMessage.edits) == 1
              and "check kar rahi hun" not in FakeMessage.edits[-1][1]
              and "Alpha" in FakeMessage.edits[-1][1],
              str([e[1][:60] for e in FakeMessage.edits]))
        B._GROUPS_CACHE["rows"] = None
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq)
        _g_edit2 = FakeMessage.edits[-1] if FakeMessage.edits else None
        _g_urls2 = _urls2640(_g_edit2[2].get("reply_markup")) if _g_edit2 else []
        check("groups list private supergroup clickable, no invite exported",
              _g_edit2 is not None and "Beta — 42 members (admin) 🔒 private" in _g_edit2[1]
              and not any("+fakeinvite" in u for u in _g_urls2)
              and "https://t.me/alphagroup" in _g_urls2
              and "https://t.me/c/2/1" in _g_urls2,
              str(_g_edit2[1][:200]) if _g_edit2 else "no edit")
        B.DATA["chats"] = {f"-100{i}": {"title": f"G{i:02d}"} for i in range(25)}
        B._GROUPS_CACHE["rows"] = None
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq)
        _g_p1 = FakeMessage.edits[-1] if FakeMessage.edits else None
        check("groups list paginates past 8 (page 1/4, Next button)",
              _g_p1 is not None and "page 1/4" in _g_p1[1]
              and "own:groups:1" in _cbs_of(_g_p1[2].get("reply_markup")),
              str(_g_p1[1][:120]) if _g_p1 else "no edit")
        _gq2 = FakeCallbackQuery("own:groups:1", uid=7966027018,
                                 message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                     ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq2)
        _g_p2 = FakeMessage.edits[-1] if FakeMessage.edits else None
        check("groups list page 2 shows next slice + Back/Next buttons",
              _g_p2 is not None and "page 2/4" in _g_p2[1] and "G08" in _g_p2[1]
              and "G24" not in _g_p2[1]
              and "own:groups:2" in _cbs_of(_g_p2[2].get("reply_markup"))
              and "own:groups:0" in _cbs_of(_g_p2[2].get("reply_markup")),
              str(_g_p2[1][:120]) if _g_p2 else "no edit")
        B.DATA["chats"] = {}
        B._GROUPS_CACHE["rows"] = None
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _gq)
        check("groups list empty state",
              FakeMessage.edits and "kisi group me nahi hai" in FakeMessage.edits[-1][1],
              str([e[1][:60] for e in FakeMessage.edits]))
    finally:
        FakeApp.chat_username_by_id = {}
        FakeApp.invite_fail_ids = set()
        FakeApp.member_count = 42
        B._GROUPS_CACHE["rows"] = None
        B.DATA["chats"] = _g_chats
        B.DATA["deleted_group_ids"] = _g_del
        B.save_data()

    # ---- v2.6.40 /import restore ----
    _imp_data = json.loads(json.dumps(B.DATA))
    _imp_files = ["/tmp/test_import_good.json", "/tmp/test_import_bad.json",
                  "/tmp/test_import_corrupt.json"]
    try:
        check("import validation rejects non-backup",
              B._validate_backup({})[0] is False
              and B._validate_backup({"users": {}, "chats": {}})[0] is True
              and B._validate_backup({"users": {"1": "bad"}, "chats": {}})[0] is False
              and B._validate_backup({"users": {}, "chats": {"-1": "bad"}})[0] is False
              and B._validate_backup("hello")[0] is False, "")
        _ok2640, _err2640, _sum2640 = B._validate_backup(
            {"users": {"1": {"coins": 5, "bank": 3}}, "chats": {"-1": {"title": "G"}},
             "meta": {"version": "2.6.39"}})
        check("import validation summary counts coins + version",
              _ok2640 is True and _sum2640["users"] == 1 and _sum2640["groups"] == 1
              and _sum2640["coins"] == 8 and _sum2640["version"] == "2.6.39",
              str(_sum2640))
        FakeMessage.outbox.clear()
        await B.cmd_import(client, FakeMessage("/import", uid=111, name="Tester",
                                               chat_id=111, ctype="private"))
        check("import non-owner refused",
              any("sirf owner" in t for _, t in FakeMessage.outbox)
              and B._IMPORT_PENDING == {}, str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_import(client, FakeMessage("/import", uid=7966027018, name="Sanji",
                                               chat_id=7966027018, ctype="private"))
        check("import without reply asks for the file",
              any("reply karke /import" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))

        class _Doc2640:
            def __init__(self, name, size=100):
                self.file_name = name
                self.file_size = size

        def _imp_msg2640(doc):
            _r = FakeMessage("backup", uid=7966027018, name="Sanji",
                             chat_id=7966027018, ctype="private")
            _r.document = doc
            return FakeMessage("/import", uid=7966027018, name="Sanji",
                               chat_id=7966027018, ctype="private", reply_to=_r)

        FakeApp.download_path = "/tmp/test_import_bad.json"
        with open("/tmp/test_import_bad.json", "w", encoding="utf-8") as _f:
            json.dump({"hello": "world"}, _f)
        FakeMessage.outbox.clear()
        await B.cmd_import(client, _imp_msg2640(_Doc2640("chulbuli-backup.json")))
        check("import rejects non-backup file, DATA unchanged",
              any("Chulbuli backup nahi hai" in t for _, t in FakeMessage.outbox)
              and B._IMPORT_PENDING == {}, str(FakeMessage.outbox))
        FakeApp.download_path = "/tmp/test_import_corrupt.json"
        with open("/tmp/test_import_corrupt.json", "w", encoding="utf-8") as _f:
            _f.write("{not json")
        FakeMessage.outbox.clear()
        await B.cmd_import(client, _imp_msg2640(_Doc2640("chulbuli-backup.json")))
        check("import rejects corrupt JSON",
              any("padh nahi payi" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_import(client, _imp_msg2640(_Doc2640("notes.txt")))
        check("import rejects non-json filename",
              any(".json file nahi hai" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        _good2640 = {"users": {"111": dict(B.DEFAULT_USER, name="Old", coins=777, bank=100),
                               "999": dict(B.DEFAULT_USER, name="New", coins=100, bank=0)},
                     "chats": {"-100555": {"title": "Imported Group", "msgs": {}, "warns": {}}},
                     "toggles": {"games": True, "economy": True, "chat": True, "ai": True, "music": True},
                     "meta": {"started_at": 1, "games_played": 3, "version": "2.6.39"}}
        with open("/tmp/test_import_good.json", "w", encoding="utf-8") as _f:
            json.dump(_good2640, _f)
        FakeApp.download_path = "/tmp/test_import_good.json"
        _old_users2640 = set(B.DATA["users"].keys())
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.cmd_import(client, _imp_msg2640(_Doc2640("chulbuli-backup-2026-12-07-v2.6.39.json")))
        _pv2640 = FakeMessage.outbox_full[-1] if FakeMessage.outbox_full else None
        check("import preview shows counts + key warning, DATA unchanged before confirm",
              _pv2640 is not None and "Backup mil gaya" in _pv2640[1]
              and "Users: 2" in _pv2640[1] and "Groups: 1" in _pv2640[1]
              and "API keys" in _pv2640[1]
              and "own:imp_yes" in _cbs_of(_pv2640[2].get("reply_markup"))
              and "own:imp_no" in _cbs_of(_pv2640[2].get("reply_markup"))
              and set(B.DATA["users"].keys()) == _old_users2640
              and 7966027018 in B._IMPORT_PENDING,
              str(_pv2640[1][:140]) if _pv2640 else "no preview")
        _iq_no = FakeCallbackQuery("own:imp_no", uid=7966027018,
                                   message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                       ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _iq_no)
        check("import cancel keeps old DATA, clears pending",
              B._IMPORT_PENDING == {} and set(B.DATA["users"].keys()) == _old_users2640
              and any("cancel kar diya" in e[1] for e in FakeMessage.edits),
              str([e[1][:60] for e in FakeMessage.edits]))
        await B.cmd_import(client, _imp_msg2640(_Doc2640("chulbuli-backup-2026-12-07-v2.6.39.json")))
        _iq_yes = FakeCallbackQuery("own:imp_yes", uid=7966027018,
                                    message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                        ctype="private"))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _iq_yes)
        _pre2640 = [f for f in os.listdir("/tmp")
                    if f.startswith("test_chulbuli_data.json.pre-import-")]
        check("import confirm replaces DATA + keeps safety backup",
              B._IMPORT_PENDING == {}
              and "999" in B.DATA["users"] and "-100555" in B.DATA["chats"]
              and B.DATA["users"]["111"]["coins"] == 777
              and B._IMPORT_SAFETY.get("users", {}).keys() == _old_users2640
              and len(_pre2640) >= 1
              and any("Import ho gaya" in e[1] for e in FakeMessage.edits),
              f"users={sorted(B.DATA['users'].keys())} safety_files={_pre2640}")
        _iq_exp = FakeCallbackQuery("own:imp_yes", uid=7966027018,
                                    message=FakeMessage("", uid=7966027018, chat_id=7966027018,
                                                        ctype="private"))
        await B.owner_callbacks(client, _iq_exp)
        check("import confirm without preview says expired",
              any("expire ho gaya" in (a[0] or "") for a in _iq_exp.answers),
              str(_iq_exp.answers))
    finally:
        FakeApp.download_path = None
        B._IMPORT_PENDING.clear()
        B.DATA.clear()
        B.DATA.update(_imp_data)
        B.save_data()
        for _pf2640 in _imp_files:
            with contextlib.suppress(OSError):
                os.remove(_pf2640)
        for _pf2640 in [f for f in os.listdir("/tmp")
                        if f.startswith("test_chulbuli_data.json.pre-import-")]:
            with contextlib.suppress(OSError):
                os.remove(os.path.join("/tmp", _pf2640))

    # ---- v2.6.41: dispatch routing for the new commands ----
    for _cmd2641, _h2641 in {"topweek": "cmd_topweek", "story": "cmd_story",
                            "mathquiz": "cmd_mathquiz", "mode": "cmd_mode",
                            "roleplay": "cmd_roleplay",
                            "autoengage": "cmd_autoengage"}.items():
        check(f"dispatch v2641 /{_cmd2641} -> {_h2641}",
              DISPATCH_MAP.get(_cmd2641) == _h2641, f"got {DISPATCH_MAP.get(_cmd2641)}")
    check("dispatch v2641 mode callback registered",
          any("mode_callbacks" in v for v in HANDLER_GROUPS.values()),
          str({k: len(v) for k, v in HANDLER_GROUPS.items()}))
    check("dispatch v2641 roleplay callback registered",
          any("roleplay_callbacks" in v for v in HANDLER_GROUPS.values()),
          str({k: len(v) for k, v in HANDLER_GROUPS.items()}))

    # ---- v2.6.41 features ----
    _app2641 = FakeApp()
    _u2641 = B.DATA["users"]
    _c2641 = B.DATA["chats"]
    _t2641 = dict(B.DATA.get("toggles", {}))
    _r2641 = B.DATA.get("recent", {})
    _real_admin2641 = B.is_chat_admin

    async def _not_admin2641(c, cid, uid):
        return False

    try:
        B.DATA["toggles"] = {"games": True, "economy": True, "chat": True, "ai": True, "music": True}
        B.DATA["users"] = {"111": dict(B.DEFAULT_USER, name="Tester", coins=5000),
                           "222": dict(B.DEFAULT_USER, name="Ravi", coins=5000),
                           "333": dict(B.DEFAULT_USER, name="Meena", coins=5000)}
        B.DATA["chats"] = {"-100123": {"title": "Test Group", "msgs": {}, "warns": {}}}
        B.DATA["recent"] = {}
        B._MATH_QUIZ.clear()
        B._STORIES.clear()
        B._ROLEPLAY.clear()
        B._WEEK_PENDING.clear()

        # week helpers
        check("week_key is Monday-based ISO week",
              B.week_key(datetime(2026, 12, 7, tzinfo=timezone.utc)) == "2026-W50")
        check("ist hour is UTC+5:30",
              B._ist_hour(datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)) == 17)

        # explicit-content boundary
        check("explicit detection: sex/horny/nudes True",
              B.is_explicit_text("let's have sex tonight")
              and B.is_explicit_text("i am so horny")
              and B.is_explicit_text("send nudes")
              and B.is_explicit_text("show me your boobs"))
        check("explicit detection: normal chat False",
              not B.is_explicit_text("hello kaisi ho")
              and not B.is_explicit_text("you look sexy today")
              and not B.is_explicit_text("this sucks, yaar")
              and not B.is_explicit_text(""))
        _rep2641 = await B.chat_reply_ai("let's have sex", "Tester", -100123, 111, "group", "Test Group")
        check("chat_reply_ai deflects explicit input",
              any(B._strip_chat_punctuation(x).startswith(_rep2641)
                  for x in B.EXPLICIT_DEFLECTS), _rep2641)

        # ---- modes ----
        check("mode default is Flirty, blocks per mode",
              B._resolve_mode(-100123, 111, "group") == "flirty"
              and B.mode_system_block("flirty") == ""
              and "SWEET MODE" in B.mode_system_block("sweet")
              and "FUNNY MODE" in B.mode_system_block("funny")
              and "SAVAGE MODE" in B.mode_system_block("savage")
              and "SHY MODE" in B.mode_system_block("shy"))
        check("mode set unknown rejected (no horny mode)",
              not B._set_mode(-100123, 111, "horny", False)
              and B._resolve_mode(-100123, 111, "group") == "flirty")
        FakeMessage.outbox.clear()
        await B.cmd_mode(_app2641, FakeMessage("/mode sweet", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("mode DM sets user mode",
              B.DATA["users"]["111"].get("mode") == "sweet"
              and any("Sweet" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_mode(_app2641, FakeMessage("/mode funny", uid=7966027018, name="Sanji", chat_id=-100123))
        check("mode group sets chat mode (admin fake)",
              B.DATA["chats"]["-100123"].get("mode") == "funny"
              and any("Funny" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.is_chat_admin = _not_admin2641
        try:
            FakeMessage.outbox.clear()
            await B.cmd_mode(_app2641, FakeMessage("/mode shy", uid=222, name="Ravi", chat_id=-100123))
            check("mode group non-admin refused",
                  "Sirf admins" in FakeMessage.outbox[-1][1]
                  and B.DATA["chats"]["-100123"].get("mode") == "funny", str(FakeMessage.outbox))
        finally:
            B.is_chat_admin = _real_admin2641
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.cmd_mode(_app2641, FakeMessage("/mode", uid=111, name="Tester", chat_id=111, ctype="private"))
        _mode_kb = FakeMessage.outbox_full[-1][2].get("reply_markup")
        check("mode shows 5 buttons",
              _cbs_of(_mode_kb) == ["mode:flirty", "mode:sweet", "mode:funny", "mode:savage", "mode:shy"],
              str(_cbs_of(_mode_kb)))
        _mq2641 = FakeCallbackQuery("mode:shy", uid=111,
                                    message=FakeMessage("", uid=111, chat_id=111, ctype="private"))
        FakeMessage.edits.clear()
        await B.mode_callbacks(_app2641, _mq2641)
        check("mode callback sets DM mode",
              B.DATA["users"]["111"].get("mode") == "shy"
              and any("Shy" in e[1] for e in FakeMessage.edits), str(FakeMessage.edits))
        check("owner panel shows default mode",
              "Default mode" in B.owner_panel_text() and "Flirty" in B.owner_panel_text(),
              B.owner_panel_text())

        # ---- topweek ----
        B.DATA["chats"]["-100123"]["msgs_week"] = {"week": B.week_key(), "counts": {}}
        for _ in range(5):
            B.track_user(FakeMessage("hello", uid=111, name="Tester", chat_id=-100123))
        for _ in range(3):
            B.track_user(FakeMessage("hi", uid=222, name="Ravi", chat_id=-100123))
        B.track_user(FakeMessage("yo", uid=333, name="Meena", chat_id=-100123))
        FakeMessage.outbox.clear()
        await B.cmd_topweek(_app2641, FakeMessage("/topweek", uid=111, name="Tester", chat_id=-100123))
        check("topweek lists top chatters with counts",
              "Tester" in FakeMessage.outbox[-1][1] and "6 messages" in FakeMessage.outbox[-1][1]
              and "Ravi" in FakeMessage.outbox[-1][1] and "3 messages" in FakeMessage.outbox[-1][1],
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_topweek(_app2641, FakeMessage("/topweek", uid=222, name="Ravi", chat_id=222, ctype="private"))
        check("topweek DM shows own weekly stats + rank",
              "Messages: 3" in FakeMessage.outbox[-1][1] and "Rank: #2" in FakeMessage.outbox[-1][1],
              str(FakeMessage.outbox))
        B.DATA["users"]["111"]["coins"] = 5000
        B.DATA["chats"]["-100123"]["msgs_week"] = {"week": "2000-W01",
                                                   "counts": {"111": 7, "222": 2}}
        B._WEEK_PENDING.clear()
        B.track_user(FakeMessage("new week hi", uid=222, name="Ravi", chat_id=-100123))
        check("topweek rollover awards last week #1 +500",
              B.DATA["users"]["111"]["coins"] == 5500 and -100123 in B._WEEK_PENDING,
              f"coins={B.DATA['users']['111']['coins']} pending={list(B._WEEK_PENDING)}")
        FakeMessage.outbox.clear()
        await B.group_text_handler(_app2641, FakeMessage("morning all", uid=222, name="Ravi", chat_id=-100123))
        check("topweek rollover announcement sent on next group message",
              any("TOP CHATTER" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # ---- story chain ----
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story start", uid=111, name="Tester", chat_id=-100123))
        check("story start posts opener",
              -100123 in B._STORIES and any("KAHANI SHURU" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story add aur phir wo bhaag gaya", uid=222, name="Ravi", chat_id=-100123))
        check("story add earns +50 coins",
              B.DATA["users"]["222"]["coins"] == 5050
              and len(B._STORIES[-100123]["lines"]) == 2
              and any("+50 coins" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story add " + "x" * 201, uid=222, name="Ravi", chat_id=-100123))
        check("story add over 200 chars refused",
              any("200 characters" in t for _, t in FakeMessage.outbox)
              and len(B._STORIES[-100123]["lines"]) == 2, str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story read", uid=111, name="Tester", chat_id=-100123))
        check("story read shows lines",
              "aur phir wo bhaag gaya" in FakeMessage.outbox[-1][1], str(FakeMessage.outbox))
        B.is_chat_admin = _not_admin2641
        try:
            FakeMessage.outbox.clear()
            await B.cmd_story(_app2641, FakeMessage("/story end", uid=333, name="Meena", chat_id=-100123))
            check("story end by non-starter non-admin refused",
                  any("shuru karne wala" in t for _, t in FakeMessage.outbox)
                  and -100123 in B._STORIES, str(FakeMessage.outbox))
        finally:
            B.is_chat_admin = _real_admin2641
        B._STORIES[-100123]["lines"] = [(0, "Chulbuli", "x")] * 20
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story add ek aur", uid=111, name="Tester", chat_id=-100123))
        check("story add at 20 lines refused",
              any("poori ho gayi" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B._STORIES.pop(-100123, None)
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story start", uid=111, name="Tester", chat_id=-100123))
        await B.cmd_story(_app2641, FakeMessage("/story add ek line", uid=111, name="Tester", chat_id=-100123))
        await B.cmd_story(_app2641, FakeMessage("/story end", uid=111, name="Tester", chat_id=-100123))
        check("story end by starter posts ending + clears",
              -100123 not in B._STORIES and any("THE END" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_story(_app2641, FakeMessage("/story start", uid=111, name="Tester", chat_id=111, ctype="private"))
        await B.cmd_story(_app2641, FakeMessage("/story add ek din main bazaar gaya", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("story DM: bot adds its own line too",
              len(B._STORIES[111]["lines"]) == 3
              and B._STORIES[111]["lines"][2][1] == "Chulbuli"
              and any("meri line:" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B._STORIES.pop(111, None)

        # ---- math quiz ----
        FakeMessage.outbox.clear()
        await B.cmd_mathquiz(_app2641, FakeMessage("/mathquiz", uid=111, name="Tester", chat_id=-100123))
        _mq_state = B._MATH_QUIZ.get(-100123)
        check("mathquiz starts with a question",
              _mq_state is not None and _mq_state.get("answer") is not None
              and any("MATH QUIZ" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        _ans2641 = _mq_state["answer"]
        check("mathquiz wrong number falls through",
              await B.handle_mathquiz_answer(FakeMessage(str(_ans2641 + 1), uid=222, name="Ravi", chat_id=-100123)) is False
              and -100123 in B._MATH_QUIZ)
        B.DATA["users"]["222"]["coins"] = 5000
        FakeMessage.outbox.clear()
        _won2641 = await B.handle_mathquiz_answer(FakeMessage(str(_ans2641), uid=222, name="Ravi", chat_id=-100123))
        check("mathquiz exact answer wins +100",
              _won2641 is True and -100123 not in B._MATH_QUIZ
              and B.DATA["users"]["222"]["coins"] == 5100
              and any("sahi jawab" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.set_game(-100123, {"kind": "math", "difficulty": "easy", "scores": {}, "answer": 1, "q": 1, "answered": False})
        FakeMessage.outbox.clear()
        await B.cmd_mathquiz(_app2641, FakeMessage("/mathquiz", uid=111, name="Tester", chat_id=-100123))
        check("mathquiz refused while a game runs",
              any("pehle se ek game" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.set_game(-100123, None)
        await B.cmd_mathquiz(_app2641, FakeMessage("/mathquiz", uid=111, name="Tester", chat_id=-100123))
        _mq_gid = B._MATH_QUIZ[-100123]["gid"]
        _mq_ans = B._MATH_QUIZ[-100123]["answer"]
        FakeMessage.outbox.clear()
        await B._mathquiz_timeout(-100123, _mq_gid, 0)
        check("mathquiz timeout reveals answer + clears",
              -100123 not in B._MATH_QUIZ
              and any("Time up" in t and str(_mq_ans) in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_mathquiz(_app2641, FakeMessage("/mathquiz", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("mathquiz works in DM",
              111 in B._MATH_QUIZ and any("MATH QUIZ" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        _dm_ans = B._MATH_QUIZ[111]["answer"]
        await B.handle_mathquiz_answer(FakeMessage(str(_dm_ans), uid=111, name="Tester", chat_id=111, ctype="private"))
        check("mathquiz DM answer wins", 111 not in B._MATH_QUIZ, "")
        B.DATA["recent"] = {"-100123": [{"u": 111, "n": "Tester", "t": "hi",
                                         "ts": int(time.time()), "m": 1, "bot": False}]}
        B.DATA["chats"]["-100123"]["last_math_post"] = 0
        B.DATA.setdefault("toggles", {})["auto_challenge"] = True
        check("math poster picks active group",
              B._pick_math_group() == -100123, str(B._pick_math_group()))
        B._MATH_QUIZ[-100123] = {"answer": 1, "reward": 100, "gid": "x", "expires": 9999999999}
        check("math poster skips active mathquiz group",
              B._pick_math_group() is None, str(B._pick_math_group()))
        B._MATH_QUIZ.pop(-100123, None)
        B.DATA["recent"] = {}

        # ---- duel DM extras ----
        FakeMessage.outbox.clear()
        B.DATA["users"]["111"]["coins"] = 5000
        await B.cmd_duel(_app2641, FakeMessage("/duel 50", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("duel DM min bet 100",
              any("kam se kam $100" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_duel(_app2641, FakeMessage("/duel", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("duel DM without amount shows usage",
              any("/duel <amount>" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # ---- roleplay ----
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.cmd_roleplay(_app2641, FakeMessage("/roleplay", uid=111, name="Tester", chat_id=-100123))
        _rp_kb = FakeMessage.outbox_full[-1][2].get("reply_markup")
        check("roleplay shows 5 scenario buttons",
              _cbs_of(_rp_kb) == ["rp:coffee", "rp:movie", "rp:drive", "rp:rain", "rp:stars"],
              str(_cbs_of(_rp_kb)))
        check("roleplay scenarios are all non-explicit",
              all(not B.is_explicit_text(v["opener"] + " " + " ".join(v["lines"]) + " " + v["end"])
                  for v in B.RP_SCENARIOS.values()))
        _rq2641 = FakeCallbackQuery("rp:coffee", uid=111,
                                    message=FakeMessage("", uid=111, chat_id=-100123))
        FakeMessage.edits.clear()
        await B.roleplay_callbacks(_app2641, _rq2641)
        check("roleplay coffee starts with opener",
              -100123 in B._ROLEPLAY and B._ROLEPLAY[-100123]["scenario"] == "coffee"
              and any("coffee date" in e[1] for e in FakeMessage.edits), str(FakeMessage.edits))
        FakeMessage.outbox.clear()
        _rp_ok = await B.handle_roleplay_message(FakeMessage("coffee bahut achhi hai", uid=111, name="Tester", chat_id=-100123))
        check("roleplay starter message gets in-character reply",
              _rp_ok is True and B._ROLEPLAY[-100123]["turns"] == 1
              and any("coffee" in t.lower() for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        _rp_other = await B.handle_roleplay_message(FakeMessage("main bhi bolunga", uid=222, name="Ravi", chat_id=-100123))
        check("roleplay ignores non-starter in group",
              _rp_other is False and B._ROLEPLAY[-100123]["turns"] == 1)
        FakeMessage.outbox.clear()
        _rp_exp = await B.handle_roleplay_message(FakeMessage("let's have sex", uid=111, name="Tester", chat_id=-100123))
        check("roleplay deflects explicit input without advancing",
              _rp_exp is True and B._ROLEPLAY[-100123]["turns"] == 1
              and any(t in B.EXPLICIT_DEFLECTS for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        for _i2641 in range(5):
            await B.handle_roleplay_message(FakeMessage("haan, aur batao", uid=111, name="Tester", chat_id=-100123))
        check("roleplay wraps up sweetly after 6 turns",
              -100123 not in B._ROLEPLAY
              and any("coffee khatam" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        await B.cmd_roleplay(_app2641, FakeMessage("/roleplay movie", uid=111, name="Tester", chat_id=-100123))
        check("roleplay starts by name", -100123 in B._ROLEPLAY and B._ROLEPLAY[-100123]["scenario"] == "movie")
        FakeMessage.outbox.clear()
        await B.cmd_roleplay(_app2641, FakeMessage("/roleplay end", uid=111, name="Tester", chat_id=-100123))
        check("roleplay end clears", -100123 not in B._ROLEPLAY
              and any("khatam" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        await B.cmd_roleplay(_app2641, FakeMessage("/roleplay rain", uid=111, name="Tester", chat_id=111, ctype="private"))
        _rp_dm = await B.handle_roleplay_message(FakeMessage("baarish achhi lag rahi hai", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("roleplay works in DM",
              _rp_dm is True and 111 in B._ROLEPLAY and B._ROLEPLAY[111]["turns"] == 1)
        B._ROLEPLAY.pop(111, None)

        # ---- auto-engagement ----
        _now2641 = int(time.time())
        _hr2641 = B._ist_hour()
        B.DATA["chats"]["-100123"] = {"title": "Test Group", "msgs": {}, "warns": {},
                                      "last_seen": _now2641,
                                      "hour_hist": {str(_hr2641): 10, str((_hr2641 + 1) % 24): 3},
                                      "autoengage": True, "chat_on": True,
                                      "last_autoengage": 0}
        check("autoengage peak hour is busiest hour",
              B._peak_hour(B.DATA["chats"]["-100123"]) == _hr2641)
        check("autoengage picks due group at peak hour",
              -100123 in B._pick_autoengage_groups(_now2641),
              str(B._pick_autoengage_groups(_now2641)))
        FakeMessage.outbox.clear()
        _sent2641 = await B._autoengage_tick(_now2641)
        check("autoengage tick sends one opener + stamps time",
              _sent2641 == 1 and len(FakeMessage.outbox) == 1
              and B.DATA["chats"]["-100123"]["last_autoengage"] == _now2641,
              str(FakeMessage.outbox))
        check("autoengage does not repeat within 23h",
              -100123 not in B._pick_autoengage_groups(_now2641 + 3600))
        B.DATA["chats"]["-100123"]["last_seen"] = _now2641 - 3 * 24 * 3600
        B.DATA["chats"]["-100123"]["last_autoengage"] = 0
        check("autoengage skips group inactive 48h+",
              -100123 not in B._pick_autoengage_groups(_now2641))
        B.DATA["chats"]["-100123"]["last_seen"] = _now2641
        B.DATA["chats"]["-100123"]["autoengage"] = False
        check("autoengage respects off toggle",
              -100123 not in B._pick_autoengage_groups(_now2641))
        _ae_chat = B.DATA["chats"]["-100123"]
        _ae_chat["autoengage_idx"] = 0
        # v2.6.69: game invite pool rotation se bahar — sirf fun/flirty.
        check("autoengage rotates fun/flirty no game",
              B._autoengage_opener(_ae_chat) in B.AUTOENGAGE_FUN
              and B._autoengage_opener(_ae_chat) in B.AUTOENGAGE_FLIRTY
              and B._autoengage_opener(_ae_chat) not in B.AUTOENGAGE_GAME)
        B.is_chat_admin = _not_admin2641
        try:
            FakeMessage.outbox.clear()
            await B.cmd_autoengage(_app2641, FakeMessage("/autoengage off", uid=222, name="Ravi", chat_id=-100123))
            check("autoengage non-admin refused",
                  "Sirf admins" in FakeMessage.outbox[-1][1], str(FakeMessage.outbox))
        finally:
            B.is_chat_admin = _real_admin2641
        FakeMessage.outbox.clear()
        await B.cmd_autoengage(_app2641, FakeMessage("/autoengage off", uid=7966027018, name="Sanji", chat_id=-100123))
        check("autoengage off sets toggle",
              B.DATA["chats"]["-100123"].get("autoengage") is False
              and any("OFF" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # help lists the new commands
        check("help lists new commands",
              "/mathquiz" in B.HELP_TEXT and "/story" in B.HELP_TEXT
              and "/topweek" in B.HELP_TEXT and "/roleplay" in B.HELP_TEXT
              and "/mode" in B.HELP_TEXT and "/autoengage" in B.HELP_TEXT)
    finally:
        B.DATA["users"] = _u2641
        B.DATA["chats"] = _c2641
        B.DATA["toggles"] = _t2641
        B.DATA["recent"] = _r2641
        B.is_chat_admin = _real_admin2641
        B._MATH_QUIZ.clear()
        B._STORIES.clear()
        B._ROLEPLAY.clear()
        B._WEEK_PENDING.clear()

    # ---- v2.6.42: dispatch routing for the new commands ----
    for _cmd2642, _h2642 in {"hug": "cmd_action", "kiss": "cmd_action",
                            "slap": "cmd_action", "couple": "cmd_couple",
                            "love": "cmd_love", "streak": "cmd_streak",
                            "crush": "cmd_crush", "crushhint": "cmd_crushhint",
                            "dailymsg": "cmd_dailymsg"}.items():
        check(f"dispatch v2642 /{_cmd2642} -> {_h2642}",
              DISPATCH_MAP.get(_cmd2642) == _h2642, f"got {DISPATCH_MAP.get(_cmd2642)}")

    # ---- v2.6.42 features ----
    _app2642 = FakeApp()
    _u2642 = B.DATA["users"]
    _c2642 = B.DATA["chats"]
    _t2642 = dict(B.DATA.get("toggles", {}))
    _r2642 = B.DATA.get("recent", {})
    _names2642 = dict(FakeApp.users_by_name)

    try:
        B.DATA["toggles"] = {"games": True, "economy": True, "chat": True, "ai": True, "music": True}
        B.DATA["users"] = {"111": dict(B.DEFAULT_USER, name="Tester", coins=5000),
                           "222": dict(B.DEFAULT_USER, name="Ravi", coins=5000),
                           "333": dict(B.DEFAULT_USER, name="Meena", coins=5000)}
        B.DATA["chats"] = {"-100123": {"title": "Test Group", "msgs": {"111": 5, "222": 3, "333": 1}, "warns": {}}}
        B.DATA["recent"] = {}
        FakeApp.users_by_name = {"ravi": FakeUser(222, "Ravi", "ravi"),
                                 "meena": FakeUser(333, "Meena", "meena")}

        # ---- pure helpers: IST dates, streak, love, couple ----
        check("ist prev date rolls back across year boundary",
              B._prev_date_key("2026-01-01") == "2025-12-31"
              and B._prev_date_key("2026-12-07") == "2026-12-06")
        _su2642 = dict(B.DEFAULT_USER, name="S", streak=3, streak_best=5,
                       streak_last=B._ist_date_key(-1))
        check("streak +1 on consecutive day, best kept",
              B._streak_touch(_su2642) is True and _su2642["streak"] == 4
              and _su2642["streak_best"] == 5
              and _su2642["streak_last"] == B._ist_date_key(), str(_su2642))
        check("streak same day is a no-op",
              B._streak_touch(_su2642) is False and _su2642["streak"] == 4)
        _su2642b = dict(B.DEFAULT_USER, name="S", streak=3, streak_best=5,
                        streak_last=B._ist_date_key(-3))
        check("streak resets after a missed day",
              B._streak_touch(_su2642b) is True and _su2642b["streak"] == 1
              and _su2642b["streak_best"] == 5)
        _su2642c = dict(B.DEFAULT_USER, name="S", streak=0, streak_best=0, streak_last="")
        check("streak starts at 1 on first day",
              B._streak_touch(_su2642c) is True and _su2642c["streak"] == 1
              and _su2642c["streak_best"] == 1)
        _su2642d = dict(B.DEFAULT_USER, name="S", streak=1, streak_best=1,
                        streak_last="2026-12-06")
        check("streak explicit dates: consecutive +1",
              B._streak_touch(_su2642d, "2026-12-07") is True and _su2642d["streak"] == 2)
        _su2642e = dict(B.DEFAULT_USER, name="S", streak=9, streak_best=9,
                        streak_last="2026-12-01")
        check("streak explicit dates: gap resets to 1",
              B._streak_touch(_su2642e, "2026-12-07") is True and _su2642e["streak"] == 1)
        _lp2642 = B._love_percent(111, 222, "2026-12-07")
        check("love % deterministic per pair per day + order-independent",
              0 <= _lp2642 <= 100
              and _lp2642 == B._love_percent(222, 111, "2026-12-07")
              and _lp2642 == B._love_percent(111, 222, "2026-12-07"), str(_lp2642))
        check("love verdict bands",
              "Perfect" in B._love_verdict(95) and "Strong" in B._love_verdict(75)
              and "dost" in B._love_verdict(10))
        _cp2642 = B._couple_pick(-100123, [111, 222, 333], "2026-12-07")
        check("couple deterministic per group per day, distinct pair",
              _cp2642 is not None and len(set(_cp2642)) == 2
              and set(_cp2642) <= {111, 222, 333}
              and _cp2642 == B._couple_pick(-100123, [111, 222, 333], "2026-12-07"),
              str(_cp2642))
        check("couple needs at least 2 candidates",
              B._couple_pick(-100123, [111], "2026-12-07") is None
              and B._couple_pick(-100123, [], "2026-12-07") is None)

        # ---- streak via track_user ----
        B.DATA["users"]["111"]["streak"] = 3
        B.DATA["users"]["111"]["streak_best"] = 5
        B.DATA["users"]["111"]["streak_last"] = B._ist_date_key(-1)
        B.track_user(FakeMessage("hello", uid=111, name="Tester", chat_id=-100123))
        check("track_user bumps streak on consecutive day",
              B.DATA["users"]["111"]["streak"] == 4
              and B.DATA["users"]["111"]["streak_best"] == 5,
              f"streak={B.DATA['users']['111']['streak']}")
        B.DATA["users"]["111"]["streak"] = 4
        B.DATA["users"]["111"]["streak_best"] = 7
        B.DATA["users"]["111"]["streak_last"] = B._ist_date_key()
        FakeMessage.outbox.clear()
        await B.cmd_streak(_app2642, FakeMessage("/streak", uid=111, name="Tester", chat_id=-100123))
        check("streak command shows current + best",
              "4 din" in FakeMessage.outbox[-1][1] and "7 din" in FakeMessage.outbox[-1][1],
              str(FakeMessage.outbox))

        # ---- hug / kiss / slap ----
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/hug", uid=111, name="Tester", chat_id=-100123,
                                                 reply_to=FakeMessage("hi", uid=222, name="Ravi", chat_id=-100123)))
        check("hug by reply names both users",
              any("Tester" in t and "Ravi" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/kiss @ravi", uid=111, name="Tester", chat_id=-100123))
        check("kiss by @username",
              any("@ravi" in t and "kiss" in t.lower() for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/slap @nobody", uid=111, name="Tester", chat_id=-100123))
        check("slap unknown username refused",
              any("nahi mila" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/hug", uid=111, name="Tester", chat_id=-100123))
        check("hug no target in group shows usage",
              any("/hug @user" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/hug", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("hug in DM hugs Chulbuli",
              any("Chulbuli" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/hug", uid=111, name="Tester", chat_id=-100123,
                                                 reply_to=FakeMessage("hi", uid=111, name="Tester", chat_id=-100123)))
        check("hug self gets self line",
              any("khud ko hug" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        _bot_reply2642 = FakeMessage("bot msg", uid=999, name="SomeBot", chat_id=-100123)
        _bot_reply2642.from_user.is_bot = True
        FakeMessage.outbox.clear()
        await B.cmd_action(_app2642, FakeMessage("/hug", uid=111, name="Tester", chat_id=-100123,
                                                 reply_to=_bot_reply2642))
        check("hug bot target refused",
              any("bot ko hug" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # ---- couple of the day ----
        B.DATA["chats"]["-100123"]["msgs"] = {"111": 5, "222": 3, "333": 1}
        FakeMessage.outbox.clear()
        await B.cmd_couple(_app2642, FakeMessage("/couple", uid=111, name="Tester", chat_id=-100123))
        _cpl2642 = FakeMessage.outbox[-1][1]
        check("couple picks a pair from group chatters",
              "AAJ KI JODI" in _cpl2642 and "❤️" in _cpl2642
              and any(n in _cpl2642 for n in ("Tester", "Ravi", "Meena")), _cpl2642)
        FakeMessage.outbox.clear()
        await B.cmd_couple(_app2642, FakeMessage("/couple", uid=111, name="Tester", chat_id=-100123))
        _pair_line2642 = [l for l in _cpl2642.split("\n") if "❤️" in l][0]
        _pair_names2642 = [n.strip() for n in _pair_line2642.split("❤️")]
        check("couple same pair all day (deterministic)",
              all(n in FakeMessage.outbox[-1][1] for n in _pair_names2642),
              str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_couple(_app2642, FakeMessage("/couple", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("couple in DM pairs user with Chulbuli",
              "Tester" in FakeMessage.outbox[-1][1] and "Chulbuli" in FakeMessage.outbox[-1][1],
              str(FakeMessage.outbox))
        B.DATA["chats"]["-100123"]["msgs"] = {"111": 1}
        FakeMessage.outbox.clear()
        await B.cmd_couple(_app2642, FakeMessage("/couple", uid=111, name="Tester", chat_id=-100123))
        check("couple with <2 chatters refused",
              any("kam se kam 2" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        B.DATA["chats"]["-100123"]["msgs"] = {"111": 5, "222": 3, "333": 1}

        # ---- love % ----
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love @ravi", uid=111, name="Tester", chat_id=-100123))
        _lv2642 = FakeMessage.outbox[-1][1]
        check("love @user shows pair percent",
              "Tester" in _lv2642 and "@ravi" in _lv2642
              and f"{B._love_percent(111, 222)}%" in _lv2642, _lv2642)
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love @meena @ravi", uid=111, name="Tester", chat_id=-100123))
        _lv2642b = FakeMessage.outbox[-1][1]
        check("love @user1 @user2 shows percent between them",
              "@meena" in _lv2642b and "@ravi" in _lv2642b
              and f"{B._love_percent(333, 222)}%" in _lv2642b, _lv2642b)
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love @ravi @meena", uid=111, name="Tester", chat_id=-100123))
        check("love percent same for swapped order",
              f"{B._love_percent(333, 222)}%" in FakeMessage.outbox[-1][1], str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love", uid=111, name="Tester", chat_id=-100123))
        check("love no target in group shows usage",
              any("/love @user" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("love no target in DM is self-love 100%",
              "100%" in FakeMessage.outbox[-1][1], str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_love(_app2642, FakeMessage("/love", uid=111, name="Tester", chat_id=-100123,
                                               reply_to=FakeMessage("hi", uid=333, name="Meena", chat_id=-100123)))
        check("love by reply works",
              "Meena" in FakeMessage.outbox[-1][1]
              and f"{B._love_percent(111, 333)}%" in FakeMessage.outbox[-1][1],
              str(FakeMessage.outbox))

        # ---- DM daily message ----
        _now2642 = int(time.time())
        _hr2642 = B._ist_hour()
        B.DATA["users"]["111"].update({"dm": True, "dailymsg": True, "last_dm_seen": _now2642,
                                       "hour_hist": {str(_hr2642): 5, str((_hr2642 + 1) % 24): 1},
                                       "last_daily_dm": 0, "streak": 0, "streak_last": ""})
        B.DATA["users"]["222"].update({"dm": True, "dailymsg": True, "last_dm_seen": _now2642,
                                       "hour_hist": {str((_hr2642 + 2) % 24): 5},
                                       "last_daily_dm": 0})
        B.DATA["users"]["333"].update({"dm": False, "dailymsg": True, "last_dm_seen": _now2642,
                                       "hour_hist": {str(_hr2642): 5}, "last_daily_dm": 0})
        check("daily DM peak hour is busiest hour",
              B._user_peak_hour(B.DATA["users"]["111"]) == _hr2642)
        check("daily DM picks only due user",
              B._pick_daily_dm_users(_now2642) == [111],
              str(B._pick_daily_dm_users(_now2642)))
        FakeMessage.outbox.clear()
        _dm_sent2642 = await B._daily_dm_tick(_now2642)
        check("daily DM tick sends one DM + stamps time",
              _dm_sent2642 == 1 and len(FakeMessage.outbox) == 1
              and B.DATA["users"]["111"]["last_daily_dm"] == _now2642, str(FakeMessage.outbox))
        check("daily DM does not repeat within 23h",
              B._pick_daily_dm_users(_now2642 + 3600) == [])
        B.DATA["users"]["111"]["last_daily_dm"] = 0
        B.DATA["users"]["111"]["dailymsg"] = False
        check("daily DM respects /dailymsg off",
              B._pick_daily_dm_users(_now2642) == [])
        B.DATA["users"]["111"]["dailymsg"] = True
        B.DATA["users"]["111"]["last_dm_seen"] = _now2642 - 3 * 24 * 3600
        check("daily DM skips user inactive 48h+",
              B._pick_daily_dm_users(_now2642) == [])
        B.DATA["users"]["111"]["last_dm_seen"] = _now2642
        _du2642 = dict(B.DEFAULT_USER, name="Tester")
        check("daily DM morning is a good-morning line",
              B._daily_dm_text(_du2642, hour=9) in B.GOOD_MORNING_LINES)
        _du2642b = dict(B.DEFAULT_USER, name="Tester", streak=5,
                        streak_last=B._ist_date_key(-1))
        _dm_txt2642 = B._daily_dm_text(_du2642b, hour=15)
        check("daily DM streak reminder when streak about to break",
              "streak" in _dm_txt2642 and "5-day" in _dm_txt2642, _dm_txt2642)
        check("morning opener is a good-morning line",
              B._morning_opener(B.DATA["chats"]["-100123"]) in B.GOOD_MORNING_LINES)

        # ---- /dailymsg command ----
        FakeMessage.outbox.clear()
        await B.cmd_dailymsg(_app2642, FakeMessage("/dailymsg off", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("dailymsg off sets toggle",
              B.DATA["users"]["111"]["dailymsg"] is False
              and any("OFF" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_dailymsg(_app2642, FakeMessage("/dailymsg on", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("dailymsg on sets toggle",
              B.DATA["users"]["111"]["dailymsg"] is True
              and any("ON" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_dailymsg(_app2642, FakeMessage("/dailymsg", uid=111, name="Tester", chat_id=-100123))
        check("dailymsg in group refused (DM only)",
              any("sirf DM" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # ---- crush + crush hint ----
        FakeMessage.outbox.clear()
        await B.cmd_crush(_app2642, FakeMessage("/crush @ravi", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("crush set in DM stores target first name (private)",
              B.DATA["users"]["111"]["crush"] is not None
              and B.DATA["users"]["111"]["crush"]["uid"] == 222
              and B.DATA["users"]["111"]["crush"]["name"] == "Ravi"
              and any("@ravi" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_crush(_app2642, FakeMessage("/crush", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("crush show in DM names the crush",
              "Ravi" in FakeMessage.outbox[-1][1], str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_crush(_app2642, FakeMessage("/crush @meena", uid=222, name="Ravi", chat_id=-100123))
        check("crush set in group never names the crush",
              B.DATA["users"]["222"]["crush"] is not None
              and B.DATA["users"]["222"]["crush"]["uid"] == 333
              and not any("Meena" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_crush(_app2642, FakeMessage("/crush", uid=111, name="Tester", chat_id=-100123))
        check("crush show in group says DM me aao",
              any("DM me aao" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_crushhint(_app2642, FakeMessage("/crushhint", uid=333, name="Meena", chat_id=-100123))
        _hint2642 = FakeMessage.outbox[-1][1]
        check("crushhint drops anonymous hint, never names crusher",
              ("'R'" in _hint2642 or "'M'" in _hint2642)
              and "Tester" not in _hint2642 and "Ravi" not in _hint2642, _hint2642)
        B.DATA["users"]["111"]["crush"] = None
        B.DATA["users"]["222"]["crush"] = None
        FakeMessage.outbox.clear()
        await B.cmd_crushhint(_app2642, FakeMessage("/crushhint", uid=333, name="Meena", chat_id=-100123))
        check("crushhint with no crushes says so",
              any("koi crush saved nahi" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_crushhint(_app2642, FakeMessage("/crushhint", uid=111, name="Tester", chat_id=111, ctype="private"))
        check("crushhint in DM says group me chalega",
              any("group me" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))

        # ---- broadcast header fix ----
        FakeMessage.outbox.clear()
        await B.do_broadcast("hii", targets="users")
        check("broadcast sends exactly the owner text, no header",
              all(t == "hii" for _, t in FakeMessage.outbox) and len(FakeMessage.outbox) == 3,
              str(FakeMessage.outbox))
        FakeApp.calls.clear()
        await B.do_broadcast("media cap", kind="photo", file_id="PHOTO1", targets="users")
        _photos2642 = [c for c in FakeApp.calls if c[0] == "send_photo"]
        check("broadcast media caption is exactly the text, no header",
              len(_photos2642) == 3
              and all((p[3].get("caption") or "") == "media cap" for p in _photos2642),
              str(_photos2642))
        B._BC_DRAFT[7966027018] = "hii"
        _pv2642 = B._bc_preview_text()
        check("broadcast preview shows exactly what will be sent",
              "hii" in _pv2642 and "Announcement" not in _pv2642, _pv2642)
        B._BC_DRAFT.pop(7966027018, None)

        # help lists the new commands
        check("help lists new commands",
              "/hug" in B.HELP_TEXT and "/couple" in B.HELP_TEXT and "/love" in B.HELP_TEXT
              and "/streak" in B.HELP_TEXT and "/crush" in B.HELP_TEXT
              and "/dailymsg" in B.HELP_TEXT)
    finally:
        B.DATA["users"] = _u2642
        B.DATA["chats"] = _c2642
        B.DATA["toggles"] = _t2642
        B.DATA["recent"] = _r2642
        FakeApp.users_by_name = _names2642

    # ---- v2.6.43: refusal filter, "/" menu registration, history
    # sanitisation, roleplay dedicated prompt (Sanji live bug: "I'm sorry,
    # but I can't help with that." on EVERY message + /mode /roleplay
    # missing from the "/" menu) ----
    # (a) every refusal phrase is rejected; normal replies still pass
    _refusals2643 = [
        "I'm sorry, but I can't help with that.",
        "I'm sorry, but I cannot help with that.",
        "I can't help with that request.",
        "I can't help you with this.",
        "I cannot help with that.",
        "I cannot help you right now.",
        "I'm sorry, I can't do that.",
        "Sorry, I can't help with this one.",
        "I'm unable to help with that.",
        "I can't assist with that.",
        "I am unable to help with that.",
        "I'm not able to help with that.",
        "As an AI language model, I cannot do that.",
    ]
    for _r2643 in _refusals2643:
        check(f"refusal rejected: {_r2643[:40]}", not B._ai_reply_ok(_r2643, "hi"))
        check(f"refusal detected: {_r2643[:40]}", B._is_ai_refusal(_r2643))
    for _good2643 in ("hmm, kyu? mujhe bhi batao na 😄",
                      "haan, bolo 🙂",
                      "arre waah, aaj to tu bhi smart lag raha hai 😏",
                      "main to queen hun, pehle bata kya chahiye 👑",
                      "itni der soch raha tha, abhi tak samajh nahi aaya? hehe",
                      "coffee to bahut achhi hai, par tumhari baatein usse bhi zyada achhi hain 🙂"):
        check(f"normal reply still passes: {_good2643[:30]}", B._ai_reply_ok(_good2643, "hi"))
    # (b) the "/" menu: curated 100, all real, /mode + /roleplay in it
    _menu2643 = B._collect_bot_commands()
    check("menu has 100 commands", len(_menu2643) == 100, str(len(_menu2643)))
    check("menu has /mode and /roleplay",
          any(c == "mode" for c, _ in _menu2643)
          and any(c == "roleplay" for c, _ in _menu2643))
    check("menu commands all real (in dispatcher)",
          all(c in DISPATCH_MAP for c, _ in _menu2643))
    _task58 = ["start", "help", "play", "skip", "stop", "pause", "resume", "queue",
               "playlist", "autoplay", "duel", "slot", "topweek", "story", "mathquiz",
               "mode", "roleplay", "love", "couple", "hug", "kiss", "slap", "streak",
               "crush", "crushhint", "dailymsg", "autoengage", "export", "import",
               "setwelcome", "setgoodbye", "addword", "delword", "words", "daily",
               "leaderboard", "shop", "give", "warn", "mute", "unmute", "ban", "unban",
               "del", "pin", "purge", "report", "atag", "utag", "staff", "zombies",
               "ginfo", "link", "secretmsg", "info", "profile", "rules", "notes"]
    check("menu includes all 58 task-listed commands",
          all(c in dict(_menu2643) for c in _task58))
    _dead2643 = ["stats", "coins", "lyrics", "remind", "poll", "quiz", "truth", "dare",
                 "joke", "shayari", "8ball", "meme", "weather", "translate", "nick",
                 "mood", "afk", "birthday"]
    check("menu has none of the 18 non-existent commands",
          not any(c in dict(_menu2643) for c in _dead2643))
    check("menu descriptions non-empty, <=256 chars",
          all(0 < len(d) <= 256 for _, d in _menu2643))
    check("menu has no duplicates", len(_menu2643) == len({c for c, _ in _menu2643}))
    # (b2) menu swap (Sanji: drop 2 useless games, add 2 omitted user commands)
    check("menu swap: subway + wordgrid OUT, rank + calc IN",
          "subway" not in dict(_menu2643) and "wordgrid" not in dict(_menu2643)
          and "rank" in dict(_menu2643) and "calc" in dict(_menu2643))
    FakeApp.bot_commands = None
    await B._register_bot_commands()
    check("register sends 100 BotCommands to Telegram",
          FakeApp.bot_commands is not None and len(FakeApp.bot_commands) == 100,
          str(None if FakeApp.bot_commands is None else len(FakeApp.bot_commands)))
    check("registered list has /mode and /roleplay",
          any(getattr(c, "command", "") == "mode" for c in FakeApp.bot_commands)
          and any(getattr(c, "command", "") == "roleplay" for c in FakeApp.bot_commands))
    check("registered list matches the collected list",
          [getattr(c, "command", "") for c in FakeApp.bot_commands]
          == [c for c, _ in _menu2643])
    class _FailingApp2643:
        dispatcher = _REAL_DISPATCHER

        async def set_bot_commands(self, commands):
            raise RuntimeError("Telegram offline")
    _saved_app2643 = B.app
    B.app = _FailingApp2643()
    try:
        await B._register_bot_commands()
        check("register never breaks startup when Telegram is unreachable", True)
    except Exception as _e2643:  # noqa: BLE001
        check("register never breaks startup when Telegram is unreachable", False, repr(_e2643))
    finally:
        B.app = _saved_app2643
    # (c) explicit / refusal history turns never reach the model
    _hist_chat2643 = -100432
    B.DATA["history"][str(_hist_chat2643)] = [
        {"u": "Tester", "t": "let's have sex", "c": 0},
        {"u": "Chulbuli", "t": "I'm sorry, but I can't help with that.", "c": 1},
        {"u": "Tester", "t": "aur batao", "c": 0},
        {"u": "Chulbuli", "t": "hehe acha 🙂", "c": 1},
    ]
    _captured2643 = {}
    _real_post2643 = B._ai_post
    _saved_ai2643 = B.DATA["toggles"].get("ai")

    def _capture2643(provider, model, messages):
        _captured2643["messages"] = messages
        return "haan, bolo 🙂"
    B._ai_post = _capture2643
    B.DATA["toggles"]["ai"] = True
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-fake-test-key-2643"
    try:
        _r2643 = await B.ai_chat_reply("aaj kya kar rahe ho", "Tester",
                                       chat_id=_hist_chat2643, user_id=111)
    finally:
        B._ai_post = _real_post2643
        os.environ.pop("OPENROUTER_API_KEY", None)
        B.DATA["toggles"]["ai"] = _saved_ai2643
    _mid2643 = _captured2643["messages"][1:-1]
    check("history sanitised: explicit user turn excluded",
          not any("let's have sex" in (m.get("content") or "") for m in _mid2643),
          str(_mid2643))
    check("history sanitised: refusal assistant turn excluded",
          not any("I can't help with that" in (m.get("content") or "") for m in _mid2643),
          str(_mid2643))
    check("history sanitised: clean turns still sent",
          any(m.get("content") == "aur batao" for m in _mid2643)
          and any(m.get("content") == "hehe acha 🙂" for m in _mid2643), str(_mid2643))
    check("history sanitised: current msg last",
          _captured2643["messages"][-1]["content"] == "aaj kya kar rahe ho")
    check("history sanitised: reply ok", _r2643 == "haan bolo 🙂", str(_r2643))
    check("stored history is NOT deleted by sanitisation",
          len(B.DATA["history"][str(_hist_chat2643)]) == 4)
    B.DATA["history"].pop(str(_hist_chat2643), None)
    # (d) roleplay uses its OWN prompt, not the generic persona prompt
    _rp_sys2643 = B.roleplay_system_prompt("coffee", 2)
    check("roleplay prompt is scenario-aware",
          "ROLEPLAY" in _rp_sys2643 and "Coffee" in _rp_sys2643, _rp_sys2643)
    check("roleplay prompt names the turn in the 6-turn structure",
          "2/6" in _rp_sys2643 and "6 turns" in _rp_sys2643, _rp_sys2643)
    check("roleplay prompt keeps the non-explicit boundary",
          "explicit" in _rp_sys2643.lower() and "sexual" in _rp_sys2643.lower(),
          _rp_sys2643)
    check("roleplay prompt is not the generic persona prompt",
          _rp_sys2643 != B.ai_system_prompt())
    check("roleplay prompt covers all 5 scenarios",
          all(B.RP_SCENARIOS[s]["label"] in B.roleplay_system_prompt(s, 1)
              for s in B.RP_SCENARIOS))
    # end-to-end: a roleplay turn is built with the roleplay prompt
    B._ROLEPLAY[-100433] = {"scenario": "coffee", "starter": 111, "turns": 0,
                            "last": int(time.time())}
    _captured_rp2643 = {}

    def _capture_rp2643(provider, model, messages):
        _captured_rp2643["messages"] = messages
        return "coffee to bahut achhi hai, tumhare saath aur bhi achhi lagti hai 🙂"
    B._ai_post = _capture_rp2643
    B.DATA["toggles"]["ai"] = True
    os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-fake-test-key-2643"
    FakeMessage.outbox.clear()
    try:
        _rp_ai2643 = await B.handle_roleplay_message(
            FakeMessage("coffee bahut achhi hai", uid=111, name="Tester", chat_id=-100433))
    finally:
        B._ai_post = _real_post2643
        os.environ.pop("OPENROUTER_API_KEY", None)
        B.DATA["toggles"]["ai"] = _saved_ai2643
        B._ROLEPLAY.pop(-100433, None)
    _rp_sys_sent2643 = _captured_rp2643["messages"][0]["content"]
    check("roleplay turn uses the roleplay prompt, not generic",
          B.roleplay_system_prompt("coffee", 1) in _rp_sys_sent2643
          and "GROUP ME HO" in _rp_sys_sent2643
          and _rp_sys_sent2643 != B.ai_system_prompt(), _rp_sys_sent2643[:200])
    check("roleplay AI reply is sent (not the canned line)",
          _rp_ai2643 is True
          and any("tumhare saath" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # AI off -> canned line fallback (roleplay never goes silent)
    B._ROLEPLAY[-100434] = {"scenario": "rain", "starter": 111, "turns": 0,
                            "last": int(time.time())}
    FakeMessage.outbox.clear()
    _rp_fb2643 = await B.handle_roleplay_message(
        FakeMessage("baarish achhi lag rahi hai", uid=111, name="Tester", chat_id=-100434))
    check("roleplay falls back to canned line when AI is off",
          _rp_fb2643 is True and B._ROLEPLAY[-100434]["turns"] == 1
          and any("baarish" in t.lower() for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    B._ROLEPLAY.pop(-100434, None)

    # ---- v2.6.44: join-request DM, Shreya-style (Sanji, 2026-12-08: Shreya
    # bot ne use DM kiya tha LATENT GC ki join request ke baad, bina /start
    # ke — Chulbuli me bhi wahi chahiye) ----
    # (a) handler is registered for chat join requests (Pyrogram 2.0.106 has
    # no filters.chat_join_request — @app.on_chat_join_request() is the API)
    check("join-request handler registered (ChatJoinRequestHandler)",
          any("join_request_dm" in names for names in HANDLER_GROUPS.values()),
          str(HANDLER_GROUPS))
    # (b) DM text includes the group name; both buttons with correct URLs
    _jr_text2644 = B._join_request_dm_text("@ravi", "moonlight")
    check("join-request DM text names the group",
          "moonlight" in _jr_text2644 and "@ravi" in _jr_text2644, _jr_text2644)
    _jr_btns2644 = [(b.text, b.url) for row in B._join_request_dm_markup().inline_keyboard
                    for b in row]
    check("join-request DM has chat button with start=join deep link",
          ("💬 mujh se bat kar lo", "https://t.me/ChulbuliGameBot?start=join") in _jr_btns2644,
          str(_jr_btns2644))
    check("join-request DM has roleplay button with start=roleplay deep link",
          ("💋 Roleplay karein", "https://t.me/ChulbuliGameBot?start=roleplay") in _jr_btns2644,
          str(_jr_btns2644))

    class _FakeJoinRequest:
        def __init__(self, uid, title):
            self.from_user = FakeUser(uid, "Ravi")
            self.chat = FakeChat(-100999, "supergroup", title)

    B.DATA["toggles"]["join_request_dm"] = True
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.join_request_dm(client, _FakeJoinRequest(222, "moonlight"))
    check("join request sends one DM to the requester",
          FakeMessage.outbox == [(222, B._join_request_dm_text("Ravi", "moonlight"))],
          str(FakeMessage.outbox))
    _jr_sent2644 = FakeMessage.outbox_full[0][2].get("reply_markup")
    check("sent DM carries both buttons",
          _jr_sent2644 is not None
          and [b.url for row in _jr_sent2644.inline_keyboard for b in row]
          == ["https://t.me/ChulbuliGameBot?start=join",
              "https://t.me/ChulbuliGameBot?start=roleplay"],
          str(_jr_sent2644))
    # (c) toggle OFF suppresses the DM entirely
    B.DATA["toggles"]["join_request_dm"] = False
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.join_request_dm(client, _FakeJoinRequest(222, "moonlight"))
    check("join-request DM suppressed when toggle OFF",
          FakeMessage.outbox == [] and FakeMessage.outbox_full == [])
    B.DATA["toggles"]["join_request_dm"] = True
    # (d) a DM failure (user blocked / never started bot) is silent — no
    # exception, no retry, nothing in the outbox
    FakeApp.send_message_fail_ids.add(222)
    FakeMessage.outbox.clear()
    try:
        await B.join_request_dm(client, _FakeJoinRequest(222, "moonlight"))
        _jr_fail_ok2644 = True
    except Exception:  # noqa: BLE001
        _jr_fail_ok2644 = False
    FakeApp.send_message_fail_ids.discard(222)
    check("join-request DM failure handled silently (no exception)",
          _jr_fail_ok2644 and FakeMessage.outbox == [])
    # (e) bots are skipped, and the request is never approved/declined
    _jr_bot2644 = _FakeJoinRequest(333, "moonlight")
    _jr_bot2644.from_user.is_bot = True
    FakeMessage.outbox.clear()
    await B.join_request_dm(client, _jr_bot2644)
    check("join-request DM skipped for bot requesters", FakeMessage.outbox == [])
    import inspect as _inspect2644
    _jr_src2644 = _inspect2644.getsource(B.join_request_dm)
    check("join-request handler never approves/declines",
          ".approve(" not in _jr_src2644 and ".decline(" not in _jr_src2644,
          _jr_src2644)
    # (f) toggle default is ON (key absent = ON) and the Owner Panel toggles
    # screen shows the 📩 Join Request DM button
    B.DATA["toggles"].pop("join_request_dm", None)
    check("join-request DM toggle defaults ON",
          B.join_request_dm_on() is True)
    B.DATA["toggles"]["join_request_dm"] = True
    _jr_panel_msg2644 = FakeMessage("/panel", uid=7966027018, name="Sanji", chat_id=7966027018, ctype="private")
    _jr_panel_q2644 = FakeCallbackQuery("own:toggles", uid=7966027018, message=_jr_panel_msg2644)
    await B.owner_callbacks(client, _jr_panel_q2644)
    _jr_kb2644 = _jr_panel_msg2644.edits[-1][2].get("reply_markup")
    _jr_labels2644 = [b.text for row in _jr_kb2644.inline_keyboard for b in row]
    check("Owner Panel toggles screen shows Join Request DM button",
          any("Join Request DM" in t for t in _jr_labels2644), str(_jr_labels2644))
    _jr_toggle_q2644 = FakeCallbackQuery("own:tg_join_request_dm", uid=7966027018,
                                         message=_jr_panel_msg2644)
    await B.owner_callbacks(client, _jr_toggle_q2644)
    check("Owner Panel toggle flips Join Request DM OFF",
          B.DATA["toggles"]["join_request_dm"] is False
          and any("OFF" in t for t in
                  [b.text for row in _jr_panel_msg2644.edits[-1][2]["reply_markup"].inline_keyboard
                   for b in row if "Join Request DM" in b.text]),
          str(_jr_panel_msg2644.edits[-1][2]))
    B.DATA["toggles"]["join_request_dm"] = True

    # ---- v2.6.45: join-request DM buttons are deep links (Sanji, 2026-12-08:
    # "mujh se bat kar lo" tap = auto /start; "Games khelo" ki jagah
    # "💋 Roleplay karein" — tap = auto roleplay start) ----
    # (a) the DM markup has exactly the two new buttons with deep-link URLs
    _jr_btns2645 = [(b.text, b.url) for row in B._join_request_dm_markup().inline_keyboard
                    for b in row]
    check("join-request DM markup is exactly the two deep-link buttons",
          _jr_btns2645 == [("💬 mujh se bat kar lo", "https://t.me/ChulbuliGameBot?start=join"),
                           ("💋 Roleplay karein", "https://t.me/ChulbuliGameBot?start=roleplay")],
          str(_jr_btns2645))
    check("roleplay button carries the 💋 emoji",
          any("💋" in t for t, _ in _jr_btns2645), str(_jr_btns2645))
    # (b) /start roleplay runs the same flow as /roleplay (scenario picker)
    B._ROLEPLAY.pop(111, None)
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_start_help(client, FakeMessage("/start roleplay", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/start roleplay shows the roleplay scenario picker",
          FakeMessage.outbox == [(111, "🎭 **Roleplay — scenario chuno:**")],
          str(FakeMessage.outbox))
    _rp_picker2645 = FakeMessage.outbox_full[0][2].get("reply_markup")
    check("/start roleplay picker has scenario buttons",
          _rp_picker2645 is not None
          and all(b.callback_data.startswith("rp:")
                  for row in _rp_picker2645.inline_keyboard for b in row),
          str(_rp_picker2645))
    check("/start roleplay does not send the normal welcome",
          all(t != B.START_TEXT.format(name="Tester") for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # (c) /start join acknowledges the join request (v2.6.51); plain
    # /start shows the normal welcome
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_start_help(client, FakeMessage("/start join", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/start join welcome acknowledges join request",
          len(FakeMessage.outbox) == 1
          and "join request" in FakeMessage.outbox[0][1]
          and "mujh se bat kar lo" in FakeMessage.outbox[0][1],
          str(FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_start_help(client, FakeMessage("/start", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("plain /start still shows the normal welcome",
          FakeMessage.outbox == [(111, B.START_TEXT.format(name="Tester"))],
          str(FakeMessage.outbox))
    # (d) an unknown payload falls back to the normal welcome
    FakeMessage.outbox.clear()
    await B.cmd_start_help(client, FakeMessage("/start xyz123", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/start with unknown payload falls back to welcome",
          FakeMessage.outbox == [(111, B.START_TEXT.format(name="Tester"))],
          str(FakeMessage.outbox))
    # (e) /start roleplay while a roleplay is already running says so
    B._ROLEPLAY[111] = {"scenario": "coffee", "starter": 111, "turns": 0, "last": 0}
    FakeMessage.outbox.clear()
    await B.cmd_start_help(client, FakeMessage("/start roleplay", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/start roleplay while one runs says it is already running",
          FakeMessage.outbox == [(111, "ek roleplay pehle se chal rahi hai — khatam karne ke liye /roleplay end likho 🙂")],
          str(FakeMessage.outbox))
    B._ROLEPLAY.pop(111, None)
    # (f) /roleplay (no args) still shows the picker — the refactor did not break it
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_roleplay(client, FakeMessage("/roleplay", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/roleplay still shows the scenario picker",
          FakeMessage.outbox == [(111, "🎭 **Roleplay — scenario chuno:**")],
          str(FakeMessage.outbox))

    # ---- v2.6.45: /help split (Sanji, 2026-12-08: /help did nothing —
    # HELP_TEXT is 4476 chars, over Telegram's 4096-char message limit, so
    # the single send failed and @guarded showed the error line) ----
    _hp_parts2645 = B._split_long_text(B.HELP_TEXT)
    check("HELP_TEXT splits into parts each <= 4096 chars",
          len(_hp_parts2645) >= 2
          and all(len(p) <= 4096 for p in _hp_parts2645),
          str([len(p) for p in _hp_parts2645]))
    check("HELP_TEXT split round-trips exactly",
          "\n\n".join(_hp_parts2645) == B.HELP_TEXT,
          f"{len(_hp_parts2645)} parts")
    _hp_cmds2645 = [ln for ln in B.HELP_TEXT.split("\n") if ln.startswith("/")]
    check("every /command line of HELP_TEXT survives in exactly one part",
          all(sum(1 for p in _hp_parts2645 if ln in p) == 1 for ln in _hp_cmds2645),
          str(len(_hp_cmds2645)))
    check("short text is not split",
          B._split_long_text("hello") == ["hello"])
    # /help command delivers both parts
    FakeMessage.outbox.clear()
    FakeMessage.outbox_full.clear()
    await B.cmd_start_help(client, FakeMessage("/help", uid=111, name="Tester", chat_id=111, ctype="private"))
    check("/help delivers all parts",
          [t for _, t in FakeMessage.outbox] == _hp_parts2645,
          str([len(t) for _, t in FakeMessage.outbox]))
    # menu Help button: edit = part 1, rest arrive as new messages
    _hp_msg2645 = FakeMessage(B.START_TEXT.format(name="Tester"), uid=999, name="Chulbuli", chat_id=111, ctype="private")
    FakeMessage.edits.clear()
    FakeMessage.outbox.clear()
    await B.menu_callbacks(client, FakeCallbackQuery("menu:help", uid=111, name="Tester", message=_hp_msg2645))
    check("menu Help edits in part 1 and sends the rest",
          FakeMessage.edits[-1][1] == _hp_parts2645[0]
          and [t for _, t in FakeMessage.outbox] == _hp_parts2645[1:],
          f"edits={len(FakeMessage.edits)} outbox={len(FakeMessage.outbox)}")

    # ---- v2.6.45: more chances (Sanji, 2026-12-08: Word Guess 6 -> 20
    # guesses; other games with a fixed guess count raised too) ----
    # (a) Word Guess: 19 wrong guesses keep the round alive, the 20th ends it
    FakeMessage.outbox.clear()
    await B.cmd_wordguess(client, FakeMessage("/wordguess", uid=111, chat_id=-100300))
    check("v2645 wg start says 20 guesses",
          any("20 guesses" in t and "Round 0/20" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    _wg_wrongs2645 = ["zzzz", "qqqq", "wwww", "xxxx", "jjjj", "vvvv", "kkkk",
                      "yyyy", "hhhh", "nnnn", "mmmm", "pppp", "dddd", "gggg",
                      "bbbb", "ffff", "tttt", "ssss", "rrrr", "llll"]
    for _w in _wg_wrongs2645[:19]:
        await B.handle_wordguess_reply(FakeMessage(_w, uid=111, chat_id=-100300))
    _wg_st2645 = B.game_state(-100300)
    check("v2645 wg alive after 19 wrong guesses",
          _wg_st2645 is not None and _wg_st2645.get("guesses") == 19,
          str(_wg_st2645 and _wg_st2645.get("guesses")))
    check("v2645 wg board shows 19/20 with 1 guess left",
          any("round 19/20" in t and "1 guesses baaki" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    FakeMessage.outbox.clear()
    await B.handle_wordguess_reply(FakeMessage(_wg_wrongs2645[19], uid=111, chat_id=-100300))
    check("v2645 wg 20th wrong guess ends the round",
          B.game_state(-100300) is None
          and any("20 guesses khatam!" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    # (b) Number Guess: max 15 -> 20, same end-of-round behaviour
    FakeMessage.outbox.clear()
    await B.cmd_number(client, FakeMessage("/number", uid=111, chat_id=-100301))
    _ng_st2645 = B.game_state(-100301)
    check("v2645 number start says 20 guesses and max is 20",
          _ng_st2645 is not None and _ng_st2645.get("max") == 20
          and any("20 guesses me guess karo" in t for _, t in FakeMessage.outbox),
          str(_ng_st2645 and _ng_st2645.get("max")))
    _ng_secret2645 = _ng_st2645["secret"]
    _ng_wrongs2645 = [n for n in range(100, 500) if n != _ng_secret2645][:20]
    for _n in _ng_wrongs2645[:19]:
        await B.handle_number_guess(FakeMessage(str(_n), uid=111, chat_id=-100301))
    _ng_st2645 = B.game_state(-100301)
    check("v2645 number alive after 19 wrong guesses",
          _ng_st2645 is not None and _ng_st2645.get("guesses") == 19,
          str(_ng_st2645 and _ng_st2645.get("guesses")))
    FakeMessage.outbox.clear()
    await B.handle_number_guess(FakeMessage(str(_ng_wrongs2645[19]), uid=111, chat_id=-100301))
    check("v2645 number 20th wrong guess ends the round",
          B.game_state(-100301) is None
          and any("20 guesses khatam!" in t for _, t in FakeMessage.outbox),
          str([t[:80] for _, t in FakeMessage.outbox]))
    # (c) no stale counts left anywhere user-facing (bot + Mini App)
    _src2645 = open(os.path.join(os.path.dirname(B.__file__), "bot.py")).read()
    check("no '6 guesses' or '15 guesses' left in bot.py",
          "6 guesses" not in _src2645 and "15 guesses" not in _src2645)
    check("MENU_WORDGUESS_TEXT says 20 guesses",
          "20 guesses" in B.MENU_WORDGUESS_TEXT)
    check("word_guess_board defaults to 20 rounds",
          "round 1/20" in B.word_guess_board("fire", "fear", 1))
    _wa2645 = open(os.path.join(os.path.dirname(B.__file__), "webapp", "index.html")).read()
    check("Mini App word guess is 20 guesses too",
          "20 guesses" in _wa2645 and "wg4Row >= 20" in _wa2645
          and "r < 20" in _wa2645 and "6 guesses" not in _wa2645)

    # ---- v2.6.46 data safety: cleanup preview->confirm + admin-only groups ----
    _own46_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                             chat_id=B.OWNER_ID, ctype="private")
    _g46_users = B.DATA["users"]
    _g46_chats = B.DATA["chats"]
    try:
        # (a) cleanup preview: scan shows what would be removed, deletes nothing
        B.DATA["users"] = {"111": {"name": "Alive"}, "333": {"name": "Gone"}}
        B.DATA["chats"] = {"-1001": {"title": "AdminG"}}
        FakeApp.get_chat_fail = {333: B.UserDeactivated("deleted")}
        FakeApp.member_fail = {}
        FakeApp.member_status = {}
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery("own:cleanup", uid=B.OWNER_ID, name="Sanji", message=_own46_msg))
        _pv46 = FakeMessage.edits[-1]
        check("cleanup preview shows counts + confirm buttons, deletes nothing",
              "Preview" in _pv46[1] and "1 hataye jayenge" in _pv46[1]
              and "own:cleanup_yes" in _cbs_of(_pv46[2].get("reply_markup"))
              and "own:cleanup_no" in _cbs_of(_pv46[2].get("reply_markup"))
              and "333" in B.DATA["users"], str(_pv46[1][:150]))
        # (b) cancel: nothing deleted, pending cleared
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery("own:cleanup_no", uid=B.OWNER_ID, name="Sanji", message=_own46_msg))
        check("cleanup cancel deletes nothing",
              "333" in B.DATA["users"] and B._CLEANUP_PENDING.get(B.OWNER_ID) is None
              and "cancel" in FakeMessage.edits[-1][1].lower(), str(FakeMessage.edits[-1][1][:80]))
        # (c) confirm after a fresh preview: deletes only scanned ids + reports backup
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery("own:cleanup", uid=B.OWNER_ID, name="Sanji", message=_own46_msg))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery("own:cleanup_yes", uid=B.OWNER_ID, name="Sanji", message=_own46_msg))
        _done46 = FakeMessage.edits[-1][1]
        check("cleanup confirm deletes only scanned ids + reports backup",
              "333" not in B.DATA["users"] and "111" in B.DATA["users"]
              and "Cleanup ho gaya" in _done46 and "backup" in _done46.lower(), str(_done46[:150]))
        for _f in glob.glob(B.DATA_FILE + ".pre-cleanup-*.json"):
            try:
                os.remove(_f)
            except OSError:
                pass
        # (d) confirm with no pending preview: refuses, deletes nothing
        _q46 = FakeCallbackQuery("own:cleanup_yes", uid=B.OWNER_ID, name="Sanji", message=_own46_msg)
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, _q46)
        check("cleanup confirm without preview refuses",
              len(FakeMessage.edits) == 0
              and any("expire" in (a[0] or "") for a in _q46.answers),
              str(_q46.answers))
        # (e) v2.6.48 groups list: ALL groups shown with status (real
        # ChatMemberStatus ENUM values, like live Pyrogram — the old
        # string-compare bug made every group look "member"), dead ones
        # in their own section, NOTHING auto-pruned.
        from pyrogram.enums import ChatMemberStatus as _CMS46
        B.DATA["deleted_group_ids"] = []  # v2.6.62: cleanup tombstone reset
        B.DATA["chats"] = {"-1001": {"title": "AdminG"}, "-1002": {"title": "LeftG"},
                           "-1003": {"title": "MemberG"}, "-1004": {"title": "GoneG"}}
        B._GROUPS_CACHE["rows"] = None
        FakeApp.get_chat_fail = {}
        FakeApp.member_status = {-1001: _CMS46.ADMINISTRATOR,
                                 -1002: _CMS46.LEFT, -1003: _CMS46.MEMBER}
        FakeApp.member_fail = {-1004: B.UserNotParticipant("not a member")}
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery("own:groups", uid=B.OWNER_ID, name="Sanji", message=_own46_msg))
        _gl46 = FakeMessage.edits[-1][1]
        check("groups list shows admin + member + dead section",
              "AdminG" in _gl46 and "(admin)" in _gl46
              and "MemberG" in _gl46 and "(member)" in _gl46
              and "Dead groups" in _gl46 and "LeftG" in _gl46 and "GoneG" in _gl46
              and "sirf member hai" not in _gl46, str(_gl46[:300]))
        check("groups list does NOT auto-prune dead groups",
              set(B.DATA["chats"]) == {"-1001", "-1002", "-1003", "-1004"},
              str(list(B.DATA["chats"])))
        check("groups list dead rows carry manual delete buttons",
              "own:gdelq:-1002:0" in _cbs_of(FakeMessage.edits[-1][2].get("reply_markup"))
              and "own:gdelall" in _cbs_of(FakeMessage.edits[-1][2].get("reply_markup")),
              str(_cbs_of(FakeMessage.edits[-1][2].get("reply_markup"))))
        # (f) membership helper directly — enum statuses (the live bug)
        check("verify membership: admin/member/gone (enum)",
              await B._verify_group_membership(-1001) == "admin"
              and await B._verify_group_membership(-1003) == "member"
              and await B._verify_group_membership(-1002) == "gone"
              and await B._verify_group_membership(-1004) == "gone",
              "")
    finally:
        FakeApp.get_chat_fail = {}
        FakeApp.member_fail = {}
        FakeApp.member_status = {}
        for _f in glob.glob(B.DATA_FILE + ".pre-cleanup-*.json"):
            try:
                os.remove(_f)
            except OSError:
                pass
        B.DATA["users"] = _g46_users
        B.DATA["chats"] = _g46_chats
        B.save_data()


    # ---- v2.6.48: groups fix, bot-added DM, DM-only visibility, 12h check ----
    from pyrogram.enums import ChatMemberStatus as _CMS48, ChatType as _CT48
    from types import SimpleNamespace as _NS48
    check("v2665 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    # (a) status classification: enum (live Pyrogram) + Bot API strings
    check("classify enum statuses",
          B._classify_member_status(_CMS48.ADMINISTRATOR) == "admin"
          and B._classify_member_status(_CMS48.OWNER) == "admin"
          and B._classify_member_status(_CMS48.MEMBER) == "member"
          and B._classify_member_status(_CMS48.RESTRICTED) == "member"
          and B._classify_member_status(_CMS48.LEFT) == "gone"
          and B._classify_member_status(_CMS48.BANNED) == "gone")
    check("classify string statuses (Bot API spellings)",
          B._classify_member_status("administrator") == "admin"
          and B._classify_member_status("creator") == "admin"
          and B._classify_member_status("owner") == "admin"
          and B._classify_member_status("member") == "member"
          and B._classify_member_status("kicked") == "gone"
          and B._classify_member_status("left") == "gone")
    check("classify unknown never guesses",
          B._classify_member_status(None) == "unknown"
          and B._classify_member_status("whatever") == "unknown"
          and B._classify_member_status(123) == "unknown")
    _v48_users = B.DATA["users"]
    _v48_chats = B.DATA["chats"]
    _v48_hist = B.DATA["history"]
    _v48_recent = B.DATA["recent"]
    try:
        B._ME_ID_CACHE["id"] = 8405203833
        # (b) verify membership error cases
        FakeApp.member_status = {-2001: _CMS48.OWNER}
        FakeApp.member_fail = {-2002: FloodWait(30),
                               -2003: B.PeerIdInvalid("no peer"),
                               -2004: RuntimeError("boom")}
        B._botapi_call_sync = _fake_botapi_fail
        check("verify: owner admin; floodwait/no-peer/error unknown if Bot API fails",
              await B._verify_group_membership(-2001) == "admin"
              and await B._verify_group_membership(-2002) == "unknown"
              and await B._verify_group_membership(-2003) == "unknown"
              and await B._verify_group_membership(-2004) == "unknown")
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_fail = {}
        FakeApp.member_status = {}

        # (c) bot-add event classification
        check("bot add event: added/promoted/none",
              B._bot_add_event(_CMS48.LEFT, _CMS48.MEMBER) == "added"
              and B._bot_add_event(None, _CMS48.ADMINISTRATOR) == "added"
              and B._bot_add_event(_CMS48.MEMBER, _CMS48.ADMINISTRATOR) == "promoted"
              and B._bot_add_event(_CMS48.ADMINISTRATOR, _CMS48.ADMINISTRATOR) is None
              and B._bot_add_event(_CMS48.MEMBER, _CMS48.LEFT) is None
              and B._bot_add_event(_CMS48.MEMBER, _CMS48.MEMBER) is None)
        # (d) notification text/markup: public vs private
        _txt48 = B._group_added_text("Moonlight", -100999, "supergroup", 500,
                                     "Ravi (`222`)", "member")
        check("group-added text has title/id/type/count/adder/status",
              "Moonlight" in _txt48 and "-100999" in _txt48
              and "supergroup" in _txt48 and "500" in _txt48
              and "Ravi" in _txt48 and "member" in _txt48, _txt48)
        _mk48 = B._group_added_markup("moonlightgc")
        check("group-added public chat gets Group kholo button",
              _mk48 is not None
              and _mk48.inline_keyboard[0][0].url == "https://t.me/moonlightgc")
        check("group-added private supergroup gets t.me/c button; basic group none",
              B._group_added_markup(None, -1001234567890).inline_keyboard[0][0].url
                  == "https://t.me/c/1234567890/1"
              and B._group_added_markup(None, -123456) is None
              and B._group_added_markup(None) is None)
        # (e) handler registered in dispatcher group 1 (force-join owns 0)
        check("bot_added_owner_dm registered in dispatcher group 1",
              "bot_added_owner_dm" in HANDLER_GROUPS.get(1, [])
              and "force_join_member_updated" in HANDLER_GROUPS.get(0, []),
              str({k: [n for n in v if "member" in n or "added" in n]
                   for k, v in HANDLER_GROUPS.items()}))
        # (f) handler end-to-end: bot added to public group -> owner DM
        B.DATA["chats"] = {}
        B._GROUPS_CACHE["rows"] = None
        FakeApp.member_count = 777
        _upd48 = _NS48(
            chat=_NS48(id=-100999, title="Moonlight", type=_CT48.SUPERGROUP,
                       username="moonlightgc", members_count=None),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"), _CMS48.LEFT),
            new_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"), _CMS48.MEMBER))
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _upd48)
        _dm48 = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("bot added: owner DM with details + Group kholo button",
              len(_dm48) == 1 and "Moonlight" in _dm48[0][1]
              and "-100999" in _dm48[0][1] and "777" in _dm48[0][1]
              and "Ravi" in _dm48[0][1]
              and _dm48[0][2].get("reply_markup") is not None
              and _dm48[0][2]["reply_markup"].inline_keyboard[0][0].url
                  == "https://t.me/moonlightgc",
              str(_dm48))
        check("bot added: group remembered in DATA",
              B.DATA["chats"].get("-100999", {}).get("title") == "Moonlight")
        # private group: details only, no button
        _upd48b = _NS48(
            chat=_NS48(id=-100888, title="PrivateG", type=_CT48.SUPERGROUP,
                       username=None, members_count=12),
            from_user=FakeUser(333, "Meena"),
            old_chat_member=None,
            new_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"),
                                           _CMS48.ADMINISTRATOR))
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _upd48b)
        _dm48b = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("bot added private supergroup: owner DM + clickable button",
              len(_dm48b) == 1 and "PrivateG" in _dm48b[0][1]
              and "admin" in _dm48b[0][1]
              and _dm48b[0][2]["reply_markup"].inline_keyboard[0][0].url
                  == "https://t.me/c/888/1",
              str(_dm48b))
        # promotion: short DM
        _upd48c = _NS48(
            chat=_NS48(id=-100999, title="Moonlight", type=_CT48.SUPERGROUP,
                       username="moonlightgc", members_count=None),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"), _CMS48.MEMBER),
            new_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"),
                                           _CMS48.ADMINISTRATOR))
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _upd48c)
        _dm48c = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("bot promoted: short owner DM naming group",
              len(_dm48c) == 1 and "admin bana diya" in _dm48c[0][1]
              and "Moonlight" in _dm48c[0][1], str(_dm48c))
        # someone ELSE added / bot removed: no DM
        _upd48d = _NS48(
            chat=_NS48(id=-100999, title="Moonlight", type=_CT48.SUPERGROUP,
                       username="moonlightgc", members_count=None),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(FakeUser(444, "Other"), _CMS48.LEFT),
            new_chat_member=FakeChatMember(FakeUser(444, "Other"), _CMS48.MEMBER))
        _upd48e = _NS48(
            chat=_NS48(id=-100999, title="Moonlight", type=_CT48.SUPERGROUP,
                       username="moonlightgc", members_count=None),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"), _CMS48.MEMBER),
            new_chat_member=FakeChatMember(FakeUser(8405203833, "Chulbuli"), _CMS48.LEFT))
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _upd48d)
        await B.bot_added_owner_dm(client, _upd48e)
        check("other user added / bot removed: no owner DM",
              not [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID],
              str(FakeMessage.outbox_full))

        # (g) dm flag: set on DM interaction, not on group interaction
        B.DATA["users"] = {}
        B.DATA["chats"] = {}
        B.track_user(FakeMessage("hi", uid=501, name="DmWala", chat_id=501, ctype="private"))
        B.track_user(FakeMessage("hi", uid=502, name="GrpWala", chat_id=-100123))
        check("dm flag set on DM interaction only",
              B.DATA["users"]["501"].get("dm") is True
              and not B.DATA["users"]["502"].get("dm"))
        # (h) backfill: private chat in DATA['chats'], last_dm_seen, history;
        # group-only record + coins/streak stay fully intact (no purge)
        B.DATA["users"] = {
            "601": dict(B.DEFAULT_USER, name="PrivChat", coins=111),
            "602": dict(B.DEFAULT_USER, name="SeenDM", coins=222, last_dm_seen=12345),
            "603": dict(B.DEFAULT_USER, name="HistDM", coins=333),
            "604": dict(B.DEFAULT_USER, name="GroupOnly", coins=4444,
                        streak=9, streak_best=15),
            "605": dict(B.DEFAULT_USER, name="Flagged", coins=555, dm=True)}
        B.DATA["chats"] = {"601": {"title": "", "msgs": {}},
                           "-1001": {"title": "G1", "msgs": {"604": 50}}}
        B.DATA["history"] = {"603": [{"u": "HistDM", "t": "hi", "c": 0}]}
        B.DATA["recent"] = {}
        check("dm set: flag + private-chat + last_dm_seen + history signals",
              B._dm_user_id_set() == {"601", "602", "603", "605"},
              str(B._dm_user_id_set()))
        _flagged48 = B._backfill_dm_flags()
        check("backfill flags proven DM users, group-only untouched",
              _flagged48 == 3
              and B.DATA["users"]["601"].get("dm") is True
              and not B.DATA["users"]["604"].get("dm"))
        check("group-only record + coins/streak intact after backfill",
              B.DATA["users"]["604"]["coins"] == 4444
              and B.DATA["users"]["604"]["streak"] == 9
              and B.DATA["users"]["604"]["streak_best"] == 15
              and len(B.DATA["users"]) == 5)
        check("panel counts DM users only (group-only hidden)",
              "DM Users: 4" in B.owner_panel_text()
              and "Group Members" not in B.owner_panel_text(),
              B.owner_panel_text())
        FakeMessage.outbox.clear()
        await B.do_broadcast("hi", targets="users")
        check("broadcast users = DM only, group-only skipped but kept",
              {c for c, _ in FakeMessage.outbox} == {601, 602, 603, 605}
              and "604" in B.DATA["users"],
              str(FakeMessage.outbox))
        # startup tasks: backfill + DM, deletes nothing
        FakeMessage.outbox_full.clear()
        await B._startup_owner_tasks()
        _sd48 = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("startup DM: version + DM users/chats counts, nothing deleted",
              len(_sd48) == 1 and f"v{B.VERSION}" in _sd48[0][1]
              and "4 DM users" in _sd48[0][1]
              and len(B.DATA["users"]) == 5
              and B.DATA["users"]["604"]["coins"] == 4444,
              str(_sd48))

        # (i) groups check: classification, report, delete buttons
        B.DATA["chats"] = {"-3001": {"title": "AdminG"}, "-3002": {"title": "MemberG"},
                           "-3003": {"title": "DeadG"}, "-3004": {"title": "ErrG"}}
        B._GROUPS_CACHE["rows"] = None
        FakeApp.member_count = 42
        FakeApp.chat_username_by_id = {-3001: "admingc"}
        FakeApp.member_status = {-3001: _CMS48.ADMINISTRATOR,
                                 -3002: _CMS48.MEMBER, -3003: _CMS48.LEFT}
        FakeApp.member_fail = {-3004: RuntimeError("boom")}
        B._botapi_call_sync = _fake_botapi_fail
        _rows48 = await B._check_all_groups(force=True)
        _by48 = {r["cid"]: r["status"] for r in _rows48}
        check("groups check classifies admin/member/dead/unknown",
              _by48 == {"-3001": "admin", "-3002": "member",
                        "-3003": "gone", "-3004": "unknown"},
              str(_by48))
        check("groups check order: dead last",
              _rows48[-1]["cid"] == "-3003", str([r["cid"] for r in _rows48]))
        _rep48 = B._groups_report_text(_rows48)
        check("check report: totals + dead listed, no purge count",
              "Kul groups: 4" in _rep48 and "Admin: 1" in _rep48
              and "Member: 1" in _rep48 and "DeadG" in _rep48
              and "-3003" in _rep48 and "hataye" not in _rep48, _rep48)
        _rmk48 = B._groups_report_markup(_rows48)
        check("check report markup: per-dead + sab-delete buttons",
              "own:gdel:-3003" in _cbs_of(_rmk48)
              and "own:gdelall" in _cbs_of(_rmk48), str(_cbs_of(_rmk48)))
        check("check does not auto-delete dead group",
              "-3003" in B.DATA["chats"])
        # manual delete: owner only
        _own48_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                                 chat_id=B.OWNER_ID, ctype="private")
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdel:-3003", uid=999, name="Stranger", message=_own48_msg))
        check("dead-group delete is owner-only",
              "-3003" in B.DATA["chats"])
        _q48 = FakeCallbackQuery("own:gdel:-3003", uid=B.OWNER_ID,
                                 name="Sanji", message=_own48_msg)
        await B.owner_callbacks(client, _q48)
        check("owner delete button removes dead group record",
              "-3003" not in B.DATA["chats"]
              and any("hata diya" in (a[0] or "") for a in _q48.answers),
              str(_q48.answers))
        _q48b = FakeCallbackQuery("own:gdel:-3003", uid=B.OWNER_ID,
                                  name="Sanji", message=_own48_msg)
        await B.owner_callbacks(client, _q48b)
        check("delete again: already-gone answer, no crash",
              any("pehle hi" in (a[0] or "") for a in _q48b.answers),
              str(_q48b.answers))
        # sab dead delete
        B.DATA["chats"]["-3005"] = {"title": "Dead2"}
        FakeApp.member_status[-3005] = _CMS48.BANNED
        await B._check_all_groups(force=True)
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdelall", uid=B.OWNER_ID, name="Sanji", message=_own48_msg))
        check("sab dead delete removes all dead from last check",
              "-3005" not in B.DATA["chats"] and "-3001" in B.DATA["chats"]
              and "-3002" in B.DATA["chats"] and "-3004" in B.DATA["chats"],
              str(list(B.DATA["chats"])))
        # manual check button: runs check + DMs report + shows list
        FakeMessage.outbox_full.clear()
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gcheck", uid=B.OWNER_ID, name="Sanji", message=_own48_msg))
        check("gcheck button DMs report and shows groups list",
              any(x[0] == B.OWNER_ID and "Groups check report" in x[1]
                  for x in FakeMessage.outbox_full)
              and any("AdminG" in e[1] for e in FakeMessage.edits),
              str([x[1][:60] for x in FakeMessage.outbox_full]))
        check("owner keyboard has Groups check button",
              "own:gcheck" in _cbs_of(B.owner_keyboard()))
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_status = {}
        FakeApp.member_fail = {}
        FakeApp.chat_username_by_id = {}
    finally:
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_status = {}
        FakeApp.member_fail = {}
        FakeApp.chat_username_by_id = {}
        B._GROUPS_CACHE["rows"] = None
        B.DATA["users"] = _v48_users
        B.DATA["chats"] = _v48_chats
        B.DATA["history"] = _v48_hist
        B.DATA["recent"] = _v48_recent
        B.save_data()


    # ---- v2.6.49: groups pagination/private links/Bot API fallback ----
    _v49_users = B.DATA["users"]
    _v49_chats = B.DATA["chats"]
    try:
        B._ME_ID_CACHE["id"] = 8405203833
        # (a) open URL: public, private supergroup, private basic group
        check("group open url public/private-super/basic/invalid",
              B._group_open_url(-1001234567890, "moonlightgc")
                  == "https://t.me/moonlightgc"
              and B._group_open_url(-1001234567890, None)
                  == "https://t.me/c/1234567890/1"
              and B._group_open_url("-1001234567890", "")
                  == "https://t.me/c/1234567890/1"
              and B._group_open_url(-123456, None) is None
              and B._group_open_url("bad", None) is None
              and B._group_open_url(None, None) is None)
        # (b) 12 groups paginate at 8/page, callbacks slice from cache
        B.DATA["chats"] = {f"-100{1000000000 + i}": {"title": f"P{i:02d}"}
                           for i in range(1, 13)}
        B._GROUPS_CACHE["rows"] = None
        FakeApp.member_status = {}
        FakeApp.member_fail = {}
        FakeApp.chat_username_by_id = {}
        _own49_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                                 chat_id=B.OWNER_ID, ctype="private")
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:groups", uid=B.OWNER_ID, name="Sanji", message=_own49_msg))
        _p49a = FakeMessage.edits[-1]
        _urls49a = [b.url for row in _p49a[2]["reply_markup"].inline_keyboard
                    for b in row if getattr(b, "url", None)]
        check("12 groups: page 1/2 + Next + private t.me/c buttons",
              "page 1/2" in _p49a[1] and "P01" in _p49a[1]
              and "P09" not in _p49a[1]
              and "own:groups:1" in _cbs_of(_p49a[2].get("reply_markup"))
              and "https://t.me/c/1000000001/1" in _urls49a,
              str(_p49a[1][:200]))
        # Poison live checks: page 2 must come from cache, not re-check.
        FakeApp.member_fail = {int(cid): RuntimeError("must not recheck")
                               for cid in B.DATA["chats"]}
        B._botapi_call_sync = _fake_botapi_fail
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:groups:1", uid=B.OWNER_ID, name="Sanji", message=_own49_msg))
        _p49b = FakeMessage.edits[-1]
        check("12 groups: Next callback slices cached page 2 + Back button",
              len(FakeMessage.edits) == 1 and "page 2/2" in _p49b[1]
              and "P09" in _p49b[1] and "P12" in _p49b[1]
              and "P01" not in _p49b[1]
              and "own:groups:0" in _cbs_of(_p49b[2].get("reply_markup"))
              and "own:groups:2" not in _cbs_of(_p49b[2].get("reply_markup")),
              str(_p49b[1][:200]))
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_fail = {}
        # (c) render: private supergroup clickable, basic group no button,
        # unknown row shows short error reason
        _rows49 = [
            {"cid": "-1001234567890", "title": "PrivSuper", "status": "admin",
             "count": 10, "username": None, "error": None},
            {"cid": "-123456", "title": "BasicPriv", "status": "member",
             "count": 5, "username": None, "error": None},
            {"cid": "-1009876543210", "title": "ErrSuper", "status": "unknown",
             "count": None, "username": None,
             "error": "FloodWait: wait 30s; Bot API RuntimeError: down"},
        ]
        _txt49, _mk49 = B._groups_list_render(_rows49, 0)
        _urls49 = [b.url for row in _mk49.inline_keyboard for b in row
                   if getattr(b, "url", None)]
        check("groups render private-super button, basic none, error shown",
              "https://t.me/c/1234567890/1" in _urls49
              and "https://t.me/c/9876543210/1" in _urls49
              and len(_urls49) == 2
              and "❓ error: FloodWait" in _txt49,
              str((_txt49, _urls49)))
        # (d) MTProto PeerIdInvalid/generic/FloodWait -> Bot API fallback
        _botapi49_status = {
            -4001: "administrator", -4002: "member", -4003: "restricted",
            -4004: "creator", -4005: "left", -4006: "kicked",
        }
        def _fake_botapi49(method, params):
            _botapi_calls.append((method, params))
            cid = params["chat_id"]
            if cid in _botapi49_status:
                return {"ok": True,
                        "result": {"status": _botapi49_status[cid]}}
            if cid == -4007:
                return {"ok": False,
                        "description": "Bad Request: chat not found"}
            if cid == -4008:
                raise RuntimeError(
                    "Bot API getChatMember HTTP 403: Forbidden: bot was kicked")
            if cid == -4009:
                return {"ok": False,
                        "description": "Bad Request: user not found"}
            raise RuntimeError("Bot API down (test)")
        B._botapi_call_sync = _fake_botapi49
        FakeApp.member_fail = {
            cid: B.PeerIdInvalid("no peer cached")
            for cid in list(_botapi49_status) + [-4007, -4008, -4009, -4010]}
        FakeApp.member_fail[-4011] = RuntimeError("mtproto boom")
        FakeApp.member_fail[-4012] = FloodWait(30)
        _botapi49_status[-4011] = "member"
        _botapi49_status[-4012] = "administrator"
        _fallback49 = {}
        for _cid49 in list(_botapi49_status) + [-4007, -4008, -4009, -4010]:
            _fallback49[_cid49] = await B._verify_group_membership(_cid49)
        check("PeerIdInvalid fallback Bot API admin/member/dead cases",
              _fallback49 == {
                  -4001: "admin", -4002: "member", -4003: "member",
                  -4004: "admin", -4005: "gone", -4006: "gone",
                  -4007: "gone", -4008: "gone", -4009: "unknown",
                  -4010: "unknown", -4011: "member", -4012: "admin"},
              str(_fallback49))
        _st49, _err49 = await B._verify_group_membership_detailed(-4010)
        check("PeerIdInvalid alone never gone; detailed error has both causes",
              _st49 == "unknown" and "PeerIdInvalid" in (_err49 or "")
              and "Bot API" in (_err49 or ""), str((_st49, _err49)))
        # (e) report markup/text: private dead+unknown open buttons, error
        _rep_rows49 = [
            {"cid": "-1001112223334", "title": "DeadPriv", "status": "gone",
             "count": None, "username": None, "error": None},
            {"cid": "-1005556667778", "title": "ErrPriv", "status": "unknown",
             "count": None, "username": None,
             "error": "PeerIdInvalid: no peer; Bot API RuntimeError: down"},
        ]
        _rep_txt49 = B._groups_report_text(_rep_rows49)
        _rep_mk49 = B._groups_report_markup(_rep_rows49)
        _rep_urls49 = [b.url for row in _rep_mk49.inline_keyboard for b in row
                       if getattr(b, "url", None)]
        check("12h report private dead/unknown clickable + error + delete",
              "https://t.me/c/1112223334/1" in _rep_urls49
              and "https://t.me/c/5556667778/1" in _rep_urls49
              and "own:gdel:-1001112223334" in _cbs_of(_rep_mk49)
              and "error: PeerIdInvalid" in _rep_txt49,
              str((_rep_txt49, _rep_urls49)))
        # (f) promotion DM in a private supergroup is clickable too
        from pyrogram.enums import ChatMemberStatus as _CMS49, ChatType as _CT49
        from types import SimpleNamespace as _NS49
        B.DATA["chats"] = {}
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _NS49(
            chat=_NS49(id=-1007778889990, title="PrivPromo",
                       type=_CT49.SUPERGROUP, username=None,
                       members_count=20),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS49.MEMBER),
            new_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS49.ADMINISTRATOR)))
        _promo49 = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("promotion DM private supergroup clickable",
              len(_promo49) == 1 and "PrivPromo" in _promo49[0][1]
              and _promo49[0][2]["reply_markup"].inline_keyboard[0][0].url
                  == "https://t.me/c/7778889990/1",
              str(_promo49))
    finally:
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_status = {}
        FakeApp.member_fail = {}
        FakeApp.chat_username_by_id = {}
        B._GROUPS_CACHE["rows"] = None
        B.DATA["users"] = _v49_users
        B.DATA["chats"] = _v49_chats
        B.save_data()

    # ---- v2.6.50: invite links + manual per-group remove ----
    _v50_users = B.DATA["users"]
    _v50_chats = B.DATA["chats"]
    try:
        from pyrogram.enums import ChatMemberStatus as _CMS50, ChatType as _CT50
        from types import SimpleNamespace as _NS50
        B._ME_ID_CACHE["id"] = 8405203833
        _inv50_calls = []
        _inv50_fail = set()

        def _fake_botapi50(method, params):
            _inv50_calls.append((method, dict(params)))
            if method == "createChatInviteLink":
                if params["chat_id"] in _inv50_fail:
                    raise RuntimeError("Bot API createChatInviteLink HTTP 400: "
                                       "not enough rights")
                return {"ok": True, "result": {
                    "invite_link": f"https://t.me/+inv{abs(params['chat_id'])}",
                    "name": params.get("name")}}
            if method == "getChatMember":
                return {"ok": True, "result": {
                    "status": "administrator", "can_invite_users": True}}
            if method == "leaveChat":
                return {"ok": True, "result": True}
            raise RuntimeError(f"unexpected Bot API method {method}")

        # (a) open-url fallback order: public > invite > t.me/c > none
        check("open url fallback public/invite/t.me-c/none",
              B._group_open_url(-1001234567890, "pubgc", "https://t.me/+x")
                  == "https://t.me/pubgc"
              and B._group_open_url(-1001234567890, None, "https://t.me/+x")
                  == "https://t.me/+x"
              and B._group_open_url(-123456, None, "https://t.me/+x")
                  == "https://t.me/+x"
              and B._group_open_url(-1001234567890, None, None)
                  == "https://t.me/c/1234567890/1"
              and B._group_open_url(-123456, None, None) is None)
        # (b) invite created only for private + admin + can_invite;
        # member / no-permission / public groups get no creation.
        B.DATA["chats"] = {
            "-1005000000001": {"title": "PrivAdmin"},
            "-1005000000002": {"title": "PrivNoPerm"},
            "-1005000000003": {"title": "PrivMember"},
            "-1005000000004": {"title": "PubAdmin", "username": "pubadmin"},
        }
        FakeApp.member_status = {-1005000000001: _CMS50.ADMINISTRATOR,
                                 -1005000000002: _CMS50.ADMINISTRATOR,
                                 -1005000000003: _CMS50.MEMBER,
                                 -1005000000004: _CMS50.ADMINISTRATOR}
        FakeApp.member_privileges = {
            -1005000000001: B.ChatPrivileges(can_invite_users=True),
            -1005000000002: B.ChatPrivileges(can_invite_users=False),
            -1005000000004: B.ChatPrivileges(can_invite_users=True)}
        FakeApp.member_fail = {}
        FakeApp.chat_username_by_id = {-1005000000004: "pubadmin"}
        B._botapi_call_sync = _fake_botapi50
        B._GROUPS_CACHE["rows"] = None
        _rows50 = await B._check_all_groups(force=True)
        _by50 = {r["cid"]: r for r in _rows50}
        _creates50 = [p for m, p in _inv50_calls if m == "createChatInviteLink"]
        check("invite created only private+admin+can_invite, cached in DATA",
              _by50["-1005000000001"]["invite_link"]
                  == "https://t.me/+inv1005000000001"
              and B.DATA["chats"]["-1005000000001"]["invite_link"]
                  == "https://t.me/+inv1005000000001"
              and _by50["-1005000000002"]["invite_link"] is None
              and _by50["-1005000000003"]["invite_link"] is None
              and _by50["-1005000000004"]["invite_link"] is None
              and len(_creates50) == 1
              and _creates50[0]["name"] == "Chulbuli owner",
              str((_creates50, _by50)))
        _txt50, _mk50 = B._groups_list_render(_rows50, 0)
        _urls50 = [b.url for row in _mk50.inline_keyboard for b in row
                   if getattr(b, "url", None)]
        check("groups list buttons: invite / t.me-c fallback / public",
              "https://t.me/+inv1005000000001" in _urls50
              and "https://t.me/c/5000000002/1" in _urls50
              and "https://t.me/c/5000000003/1" in _urls50
              and "https://t.me/pubadmin" in _urls50,
              str(_urls50))
        # (c) cached link reused — second check creates nothing new
        _inv50_calls.clear()
        await B._check_all_groups(force=True)
        check("cached invite link reused, no second create call",
              not [1 for m, _p in _inv50_calls
                   if m == "createChatInviteLink"],
              str(_inv50_calls))
        # (d) create failure degrades to t.me/c
        B.DATA["chats"] = {"-1005000000009": {"title": "PrivFail"}}
        FakeApp.member_status = {-1005000000009: _CMS50.ADMINISTRATOR}
        FakeApp.member_privileges = {
            -1005000000009: B.ChatPrivileges(can_invite_users=True)}
        FakeApp.chat_username_by_id = {}
        _inv50_fail.add(-1005000000009)
        B._GROUPS_CACHE["rows"] = None
        _rows50f = await B._check_all_groups(force=True)
        _txt50f, _mk50f = B._groups_list_render(_rows50f, 0)
        _urls50f = [b.url for row in _mk50f.inline_keyboard for b in row
                    if getattr(b, "url", None)]
        check("invite create failure degrades to t.me/c, nothing cached",
              _rows50f[0]["invite_link"] is None
              and _urls50f == ["https://t.me/c/5000000009/1"]
              and "invite_link" not in B.DATA["chats"]["-1005000000009"],
              str((_rows50f, _urls50f)))
        _inv50_fail.clear()
        # (e) Bot API fallback path also yields can_invite_users
        FakeApp.member_fail = {-1005000000010: B.PeerIdInvalid("no peer")}
        _st50, _err50, _ci50 = await B._verify_group_membership_info(
            -1005000000010)
        check("Bot API fallback returns can_invite_users",
              _st50 == "admin" and _ci50 is True, str((_st50, _err50, _ci50)))
        FakeApp.member_fail = {}
        # (f) keyboard: every group row has hatao/delete, callback size ok
        _cbs50 = _cbs_of(_mk50)
        check("every group row has Bot hatao + Delete buttons",
              all(f"own:gleaveq:{cid}:0" in _cbs50
                  and f"own:gdelq:{cid}:0" in _cbs50
                  for cid in ("-1005000000001", "-1005000000002",
                              "-1005000000003", "-1005000000004")),
              str(_cbs50))
        check("remove callback data within 64 bytes",
              all(len(c.encode()) <= 64 for c in _cbs50 if c),
              str(_cbs50))
        # (g) leave flow: owner-only, confirm prompt, success removes
        B.DATA["chats"] = {"-1005000000001": {"title": "PrivAdmin"},
                           "-1005000000003": {"title": "PrivMember"}}
        FakeApp.member_status = {-1005000000001: _CMS50.ADMINISTRATOR,
                                 -1005000000003: _CMS50.MEMBER}
        FakeApp.member_privileges = {
            -1005000000001: B.ChatPrivileges(can_invite_users=True)}
        FakeApp.left_chats = []
        FakeApp.leave_fail = {}
        _own50_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                                 chat_id=B.OWNER_ID, ctype="private")
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveq:-1005000000001:0", uid=999, name="Stranger",
            message=_own50_msg))
        check("leave confirm is owner-only",
              len(FakeMessage.edits) == 0
              and "-1005000000001" in B.DATA["chats"]
              and not FakeApp.left_chats)
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveq:-1005000000001:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        _conf50 = FakeMessage.edits[-1]
        check("leave first tap shows confirm naming the group",
              "PrivAdmin" in _conf50[1] and "chhod degi" in _conf50[1]
              and "own:gleaveok:-1005000000001:0"
                  in _cbs_of(_conf50[2].get("reply_markup"))
              and "own:groups:0" in _cbs_of(_conf50[2].get("reply_markup"))
              and "-1005000000001" in B.DATA["chats"]
              and not FakeApp.left_chats,
              str(_conf50[1][:200]))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveok:-1005000000001:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        check("leave confirm: bot leaves, record removed, list refreshed",
              FakeApp.left_chats == [-1005000000001]
              and "-1005000000001" not in B.DATA["chats"]
              and "PrivMember" in FakeMessage.edits[-1][1]
              and "chhod diya" in FakeMessage.edits[-1][1],
              str(FakeMessage.edits[-1][1][:200]))
        # (h) leave failure keeps the record
        B.DATA["chats"] = {"-1005000000003": {"title": "PrivMember"}}
        FakeApp.leave_fail = {-1005000000003: RuntimeError("mtproto down")}
        B._botapi_call_sync = _fake_botapi_fail
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveok:-1005000000003:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        check("leave failure keeps record + reports error",
              "-1005000000003" in B.DATA["chats"]
              and "nahi chhod payi" in FakeMessage.edits[-1][1],
              str(FakeMessage.edits[-1][1][:200]))
        FakeApp.leave_fail = {}
        B._botapi_call_sync = _fake_botapi50
        # (i) already-left counts as success (record removed)
        FakeApp.leave_fail = {
            -1005000000003: B.UserNotParticipant("not a member")}
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveok:-1005000000003:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        check("leave already-left = success, record removed",
              "-1005000000003" not in B.DATA["chats"]
              and "chhod diya" in FakeMessage.edits[-1][1],
              str(FakeMessage.edits[-1][1][:200]))
        FakeApp.leave_fail = {}
        # (j) delete flow: owner-only, confirm, record-only removal
        B.DATA["chats"] = {"-1005000000007": {"title": "DelG"},
                           "-1005000000008": {"title": "KeepG"}}
        FakeApp.member_status = {-1005000000007: _CMS50.MEMBER,
                                 -1005000000008: _CMS50.MEMBER}
        FakeApp.member_privileges = {}
        FakeApp.left_chats = []
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdelq:-1005000000007:0", uid=999, name="Stranger",
            message=_own50_msg))
        check("delete confirm is owner-only",
              len(FakeMessage.edits) == 0
              and "-1005000000007" in B.DATA["chats"])
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdelq:-1005000000007:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        _dconf50 = FakeMessage.edits[-1]
        check("delete first tap shows confirm naming the group",
              "DelG" in _dconf50[1] and "group me rahegi" in _dconf50[1]
              and "own:gdelok:-1005000000007:0"
                  in _cbs_of(_dconf50[2].get("reply_markup"))
              and "own:groups:0" in _cbs_of(_dconf50[2].get("reply_markup"))
              and "-1005000000007" in B.DATA["chats"],
              str(_dconf50[1][:200]))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdelok:-1005000000007:0", uid=B.OWNER_ID, name="Sanji",
            message=_own50_msg))
        check("delete confirm removes record only, bot stays, list refreshed",
              "-1005000000007" not in B.DATA["chats"]
              and "-1005000000008" in B.DATA["chats"]
              and not FakeApp.left_chats
              and "KeepG" in FakeMessage.edits[-1][1]
              and "hata diya gaya" in FakeMessage.edits[-1][1],
              str(FakeMessage.edits[-1][1][:200]))
        # (k) bot-added DM in private admin group carries invite link
        B.DATA["chats"] = {}
        _inv50_calls.clear()
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _NS50(
            chat=_NS50(id=-1005000000020, title="PrivAdd",
                       type=_CT50.SUPERGROUP, username=None,
                       members_count=30),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS50.LEFT),
            new_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS50.ADMINISTRATOR,
                privileges=B.ChatPrivileges(can_invite_users=True))))
        _add50 = [x for x in FakeMessage.outbox_full if x[0] == B.OWNER_ID]
        check("bot-added DM private admin group has invite link button",
              len(_add50) == 1 and "PrivAdd" in _add50[0][1]
              and _add50[0][2]["reply_markup"].inline_keyboard[0][0].url
                  == "https://t.me/+inv1005000000020"
              and B.DATA["chats"]["-1005000000020"]["invite_link"]
                  == "https://t.me/+inv1005000000020",
              str(_add50))
    finally:
        B._botapi_call_sync = _orig_botapi
        FakeApp.member_status = {}
        FakeApp.member_fail = {}
        FakeApp.member_privileges = {}
        FakeApp.chat_username_by_id = {}
        FakeApp.leave_fail = {}
        FakeApp.left_chats = []
        B._GROUPS_CACHE["rows"] = None
        B.DATA["users"] = _v50_users
        B.DATA["chats"] = _v50_chats
        B.save_data()

    # ---- v2.6.51: AI memory + group context + roast-back + smart + join ----
    _v51_users = B.DATA["users"]
    _v51_chats = B.DATA["chats"]
    _v51_hist = B.DATA["history"]
    _v51_recent = B.DATA["recent"]
    _v51_memory = B.DATA["memory"]
    _v51_post = B._ai_post
    _v51_key = B._ai_key_for
    if B._SAVE_TASK is not None:
        B._SAVE_TASK.cancel()
        B._SAVE_TASK = None
    try:
        B.DATA["users"] = {}
        B.DATA["chats"] = {}
        B.DATA["history"] = {}
        B.DATA["recent"] = {}
        B.DATA["memory"] = {}
        B.DATA["toggles"]["ai"] = True
        _g51 = -1005100000001
        B.DATA["chats"][str(_g51)] = {"title": "MoonTest", "msgs": {},
                                      "members_count": 123}
        # (a) persisted buffer: cap 120 (v2.6.65), reply metadata, bot turns
        for _i in range(125):
            B.record_recent(
                _g51, 1000 + _i, f"User{_i}", f"msg {_i} " + "x" * 400,
                7000 + _i,
                reply_to_name="Prince" if _i == 124 else "",
                reply_to_text="cricket kheloge?" if _i == 124 else "",
                reply_to_id=222 if _i == 124 else None)
        _buf51 = B.DATA["chats"][str(_g51)]["msg_buffer"]
        check("v2665 buffer caps 120 in chat record", len(_buf51) == 120
              and _buf51[0]["t"].startswith("msg 5 "), str(len(_buf51)))
        check("v2651 buffer entry sender/reply/ts/truncate",
              _buf51[-1]["u"] == 1124 and _buf51[-1]["n"] == "User124"
              and _buf51[-1]["r"] == "Prince"
              and _buf51[-1]["rt"] == "cricket kheloge?"
              and _buf51[-1]["rid"] == 222 and _buf51[-1]["ts"] > 0
              and len(_buf51[-1]["t"]) == 300, str(_buf51[-1]))
        check("v2651 recent store still caps 20",
              len(B.DATA["recent"][str(_g51)]) == 20)
        B.record_recent(_g51, 0, "Chulbuli", "haan chalo khelte hain", 8001,
                        is_bot=True, reply_to_name="User54",
                        reply_to_text="msg 54", reply_to_id=1054)
        check("v2651 buffer includes Chulbuli replies",
              B.DATA["chats"][str(_g51)]["msg_buffer"][-1]["bot"] is True
              and B.DATA["chats"][str(_g51)]["msg_buffer"][-1]["r"] == "User54")
        _before51 = len(B.DATA["chats"][str(_g51)]["msg_buffer"])
        B.record_recent(_g51, 0, "Chulbuli", "duplicate", 8001, is_bot=True)
        check("v2651 buffer dedupes message id",
              len(B.DATA["chats"][str(_g51)]["msg_buffer"]) == _before51)
        # debounced save actually persists
        if B._SAVE_TASK is not None:
            B._SAVE_TASK.cancel()
            B._SAVE_TASK = None
        _saves51 = []
        _real_save51 = B.save_data
        B.save_data = lambda: _saves51.append(1)
        try:
            B._schedule_save_data(0.01)
            await asyncio.sleep(0.05)
        finally:
            B.save_data = _real_save51
        check("v2651 debounced save fires", len(_saves51) == 1, str(_saves51))
        # (b) group handler records non-command text, skips commands
        _g51b = -1005100000002
        _reply51 = FakeMessage("cricket kheloge?", uid=222, name="Prince",
                               chat_id=_g51b)
        await B.group_text_handler(FakeApp(), FakeMessage(
            "haan Prince, main aa raha hun", uid=111, name="Ravi",
            chat_id=_g51b, reply_to=_reply51))
        _buf51b = B.DATA["chats"][str(_g51b)].get("msg_buffer", [])
        check("v2651 handler records group msg with reply-to",
              len(_buf51b) == 1 and _buf51b[0]["n"] == "Ravi"
              and _buf51b[0]["r"] == "Prince"
              and _buf51b[0]["rt"] == "cricket kheloge?", str(_buf51b))
        await B.group_text_handler(FakeApp(), FakeMessage(
            "/bal", uid=111, name="Ravi", chat_id=_g51b))
        await B.group_text_handler(FakeApp(), FakeMessage(
            "bal", uid=111, name="Ravi", chat_id=_g51b))
        check("v2651 handler skips slash + bare commands",
              len(B.DATA["chats"][str(_g51b)].get("msg_buffer", [])) == 1)
        # (c) group prompt: last-20 transcript + smart context + stats
        B.DATA["users"]["111"] = dict(B.DEFAULT_USER, name="Ravi", coins=4321,
                                      bank=100, level=7, streak=5,
                                      streak_best=9,
                                      crush={"uid": 333, "name": "Priya",
                                             "chat": _g51})
        B.DATA["chats"][str(_g51)]["msg_buffer"] = [
            {"u": 1000 + _i, "n": f"User{_i}", "t": f"baat number {_i}",
             "ts": 1, "m": 9000 + _i, "bot": False,
             **({"r": "Prince", "rt": "cricket kheloge?", "rid": 222}
                if _i == 24 else {})}
            for _i in range(25)]
        B.DATA["history"][str(_g51)] = [
            {"u": "Ravi", "t": f"purani baat {_i}", "c": _i % 2}
            for _i in range(25)]
        _cap51 = {}
        def _post51(provider, model, messages):
            _cap51["messages"] = messages
            return "haan yaar, samajh gayi, cricket ka plan pakka"
        B._ai_key_for = lambda p: "<redacted>"
        B._ai_post = _post51
        await B.ai_chat_reply("chulbuli tu bhi chalegi?", "Ravi", chat_id=_g51,
                              user_id=111, chat_type="group",
                              chat_title="MoonTest", member_count=123,
                              reply_to_name="Prince",
                              reply_to_text="cricket kheloge?",
                              user_username="ravi_07")
        _sys51 = _cap51["messages"][0]["content"]
        check("v2651 group prompt where + members + current user",
              "GROUP ME HO" in _sys51 and "MoonTest" in _sys51
              and "123 members" in _sys51 and "Ravi ko jawab" in _sys51,
              _sys51[:300])
        check("v2665 group prompt last-30 transcript",
              "User0: baat number 0" in _sys51
              and "User24 (Prince ko reply" in _sys51)
        check("v2651 group prompt reply-to context",
              "Ravi ne bheja hai aur wo Prince ko reply" in _sys51
              and "cricket kheloge?" in _sys51)
        check("v2651 smart context group (time/stats/self-knowledge)",
              "SMART CONTEXT" in _sys51 and "IST" in _sys51
              and "@ravi_07" in _sys51 and "coins 4321" in _sys51
              and "streak 5 din" in _sys51 and "/secretmsg" in _sys51
              and "Mini App" in _sys51 and "/play" in _sys51)
        check("v2651 group prompt never leaks crush name",
              "Priya" not in _sys51)
        check("v2651 normal group prompt has no roast-back",
              "ROAST-BACK MODE" not in _sys51)
        check("v2665 group history window 24",
              len(_cap51["messages"][1:-1]) == 24,
              str(len(_cap51["messages"][1:-1])))
        # (d) DM prompt: DM context + 30-turn history + crush only in DM
        B.DATA["history"]["111"] = [
            {"u": "Ravi", "t": f"dm baat {_i}", "c": _i % 2}
            for _i in range(35)]
        await B.ai_chat_reply("aur batao", "Ravi", chat_id=111, user_id=111,
                              chat_type="private", user_username="ravi_07")
        _sys51dm = _cap51["messages"][0]["content"]
        check("v2651 dm prompt context + smart + crush private",
              "PRIVATE DM" in _sys51dm and "SMART CONTEXT" in _sys51dm
              and "crush: Priya" in _sys51dm
              and "ye abhi group me chal rahi baat-cheet" not in _sys51dm,
              _sys51dm[500:1500])
        check("v2665 dm history window 30",
              len(_cap51["messages"][1:-1]) == 30,
              str(len(_cap51["messages"][1:-1])))
        # history storage: uid/ts + 400-char truncation (v2.6.65)
        B.record_exchange(111, 111, "Ravi", "y" * 500, "z" * 500)
        _last51 = B.DATA["history"]["111"][-2:]
        check("v2665 history turn uid/ts/truncate",
              _last51[0]["uid"] == 111 and _last51[0]["ts"] > 0
              and len(_last51[0]["t"]) == 400
              and len(_last51[1]["t"]) == 400)
        # (e) prompt-size guard: oldest transcript/history drop, current stays
        B.DATA["chats"][str(_g51)]["msg_buffer"] = [
            {"u": 1000 + _i, "n": f"Long{_i}", "t": "q" * 300,
             "ts": 1, "m": 9500 + _i, "bot": False} for _i in range(20)]
        B.DATA["history"][str(_g51)] = [
            {"u": "Ravi", "t": "h" * 300, "c": _i % 2} for _i in range(20)]
        await B.ai_chat_reply("abhi wala sawaal", "Ravi", chat_id=_g51,
                              user_id=111, chat_type="group",
                              chat_title="MoonTest", member_count=123,
                              reply_to_name="Prince",
                              reply_to_text="ye wala quote yaad rakhna")
        _msgs51 = _cap51["messages"]
        _total51 = sum(len(m["content"]) for m in _msgs51)
        check("v2651 prompt size guard holds", _total51 <= B.AI_PROMPT_MAX_CHARS,
              str(_total51))
        check("v2651 guard keeps current + reply quote, drops oldest",
              _msgs51[-1]["content"] == "abhi wala sawaal"
              and "ye wala quote yaad rakhna" in _msgs51[0]["content"]
              and "Long0:" not in _msgs51[0]["content"])
        # (f) gaali detection + roast-back prompt (group + DM)
        check("v2651 gaali detection variants",
              B.is_gaali_text("abe chutiya hai kya")
              and B.is_gaali_text("m a d a r c h o d")
              and B.is_gaali_text("chutiyaaa ruk ja")
              and B.is_gaali_text("bc kya kar raha hai")
              and B.is_gaali_text("तू चूतिया है")
              and B.is_gaali_text("fuck off yaar"))
        check("v2651 gaali detection normal chat false",
              not B.is_gaali_text("cricket khelte hain kya")
              and not B.is_gaali_text("chutney khaoge?")
              and not B.is_gaali_text("class me hai abhi")
              and not B.is_gaali_text(""))
        await B.ai_chat_reply("abe chutiya chulbuli", "Ravi", chat_id=_g51,
                              user_id=111, chat_type="group",
                              chat_title="MoonTest")
        check("v2651 gaali group prompt roast-back",
              "ROAST-BACK MODE" in _cap51["messages"][0]["content"])
        await B.ai_chat_reply("saale bakchod", "Ravi", chat_id=111,
                              user_id=111, chat_type="private")
        check("v2651 gaali dm prompt roast-back",
              "ROAST-BACK MODE" in _cap51["messages"][0]["content"])
        # (g) fallback roast when AI fails (group, DM, owner DM)
        B._ai_post = lambda provider, model, messages: None
        _fb51g = await B.chat_reply_ai("abe chutiya", "Ravi", chat_id=_g51,
                                       user_id=111, chat_type="group",
                                       chat_title="MoonTest")
        _fb51d = await B.chat_reply_ai("abe chutiya", "Ravi", chat_id=111,
                                       user_id=111, chat_type="private")
        _fb51o = await B.chat_reply_ai("abe chutiya", "Sanji",
                                       chat_id=B.OWNER_ID,
                                       user_id=B.OWNER_ID,
                                       chat_type="private")
        check("v2651 fallback roasts back group+dm+owner",
              _fb51g in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK] and _fb51d in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK]
              and _fb51o in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK],
              str((_fb51g, _fb51d, _fb51o)))
        check("v2651 rule fallback roasts, normal stays sweet",
              B.chat_reply_text("abe chutiya", "Ravi") in B.CHAT_ROAST_BACK
              and B.chat_reply_text("kaise ho", "Ravi") in B.CHAT_HOW)
        # (h) quality gates: gaali roast passes, junk still rejected
        check("v2651 gate accepts gaali roast",
              B._ai_reply_ok("abe saale bakchod, gaali deke bhi beizzati teri hi hui 😏",
                             "abe chutiya", "group", roast_back=True))
        check("v2651 gate rejects empty/refusal/lecture/explicit roast",
              not B._ai_reply_ok("", "abe chutiya", "group", roast_back=True)
              and not B._ai_reply_ok("I'm sorry, but I can't help with that.",
                                     "abe chutiya", "group", roast_back=True)
              and not B._ai_reply_ok("gaali mat do yaar, respect karo",
                                     "abe chutiya", "group", roast_back=True)
              and not B._ai_reply_ok("chalo sex karte hain",
                                     "abe chutiya", "group", roast_back=True))
        # roleplay gaali fallback roasts instead of canned line
        B._ROLEPLAY[-1005100000009] = {"scenario": "coffee", "starter": 111,
                                       "turns": 0, "last": int(time.time())}
        FakeMessage.outbox.clear()
        await B.handle_roleplay_message(FakeMessage(
            "abe chutiya", uid=111, name="Ravi", chat_id=-1005100000009))
        # v2.6.54: roast line kabhi kabhi do bubbles me tut sakti hai —
        # dono hisse jod ke wahi canned line banni chahiye.
        _rp_roast_texts = [t for _, t in FakeMessage.outbox]
        check("v2651 roleplay gaali fallback roasts",
              any(t in B.CHAT_ROAST_BACK for t in _rp_roast_texts)
              or any(" ".join(_rp_roast_texts) == line.replace(". ", " ")
                     .rstrip(".") or " ".join(_rp_roast_texts) in line
                     for line in B.CHAT_ROAST_BACK),
              str(FakeMessage.outbox))
        B._ROLEPLAY.pop(-1005100000009, None)
        # (i) join-request button text + deep link + /start=join welcome
        _jr51 = [(b.text, b.url)
                 for row in B._join_request_dm_markup().inline_keyboard
                 for b in row]
        check("v2651 join button text + start=join deep link",
              ("💬 mujh se bat kar lo",
               "https://t.me/ChulbuliGameBot?start=join") in _jr51,
              str(_jr51))
        FakeMessage.outbox.clear()
        await B.cmd_start_help(client, FakeMessage(
            "/start join", uid=555, name="NewUser", chat_id=555,
            ctype="private"))
        check("v2651 start=join welcome acknowledges join request",
              any("join request" in t and "mujh se bat" in t
                  for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox[-1:]))
    finally:
        B._ai_post = _v51_post
        B._ai_key_for = _v51_key
        if B._SAVE_TASK is not None:
            B._SAVE_TASK.cancel()
            B._SAVE_TASK = None
        B.DATA["users"] = _v51_users
        B.DATA["chats"] = _v51_chats
        B.DATA["history"] = _v51_hist
        B.DATA["recent"] = _v51_recent
        B.DATA["memory"] = _v51_memory
        B.save_data()

    # ---- v2.6.51 funny challenges ----
    check("challenge pool 15+", len(B.CHALLENGES) >= 15
          and len({c["id"] for c in B.CHALLENGES}) == len(B.CHALLENGES)
          and all(c["text"] and "{name}" in c["tease"] for c in B.CHALLENGES)
          and all(c["tease"].format(name="Ravi") for c in B.CHALLENGES),
          str(len(B.CHALLENGES)))
    _now_ch = int(time.time())
    _ch_chat = B._chat_data(-910001)
    _ch_chat["msg_buffer"] = [
        {"uid": 1, "name": "A", "text": "hi", "ts": _now_ch - 600, "bot": False},
        {"uid": 2, "name": "B", "text": "hello", "ts": _now_ch - 300, "bot": False},
        {"uid": 1, "name": "A", "text": "kya haal", "ts": _now_ch - 60, "bot": False}]
    _ch_chat.pop("challenge_pending", None)
    _ch_chat["challenge_last_auto"] = 0
    B.DATA.setdefault("toggles", {})["auto_challenge"] = True
    check("challenge auto eligible active group",
          B._challenge_auto_eligible(-910001, _ch_chat, _now_ch) is True)
    B.DATA["toggles"]["auto_challenge"] = False
    check("challenge auto toggle off blocks",
          B._challenge_auto_eligible(-910001, _ch_chat, _now_ch) is False)
    B.DATA["toggles"]["auto_challenge"] = True
    _ch_chat["challenge_last_auto"] = _now_ch - 3600
    check("challenge auto 8h cooldown blocks",
          B._challenge_auto_eligible(-910001, _ch_chat, _now_ch) is False)
    _ch_chat["challenge_last_auto"] = 0
    _ch_chat["msg_buffer"] = [dict(e, ts=_now_ch - 7200)
                              for e in _ch_chat["msg_buffer"]]
    check("challenge auto inactive group blocks",
          B._challenge_auto_eligible(-910001, _ch_chat, _now_ch) is False)
    _ch_chat["msg_buffer"] = [
        {"uid": 1, "name": "A", "text": "hi", "ts": _now_ch - 600, "bot": False},
        {"uid": 2, "name": "B", "text": "hello", "ts": _now_ch - 300, "bot": False},
        {"uid": 1, "name": "A", "text": "kya haal", "ts": _now_ch - 60, "bot": False}]
    B.GAMES[-910001] = {"kind": "wordguess"}
    check("challenge auto game active blocks",
          B._challenge_auto_eligible(-910001, _ch_chat, _now_ch) is False)
    B.GAMES.pop(-910001, None)
    check("challenge auto never DM",
          B._challenge_auto_eligible(910001, _ch_chat, _now_ch) is False)
    import unittest.mock as _mock_ch
    FakeMessage.outbox.clear()
    with _mock_ch.patch.object(B.random, "random", lambda: 0.0):
        _sent_ch = await B._challenge_tick(B.app)
    check("challenge auto tick posts to active group",
          _sent_ch >= 1 and "challenge_pending" in B._chat_data(-910001)
          and B._chat_data(-910001)["challenge_last_auto"] > 0,
          f"sent={_sent_ch} outbox={FakeMessage.outbox[-2:]}")
    B._chat_data(-910001).pop("challenge_pending", None)
    _ch2 = B._chat_data(-910002)
    _ch2.pop("challenge_pending", None)
    _ch2["challenge_last_ts"] = 0
    FakeMessage.outbox.clear()
    await B.cmd_challenge(client, FakeMessage("/challenge", uid=9101, name="Ravi",
                                              chat_id=-910002))
    check("challenge manual posts + pending stored",
          len(FakeMessage.outbox) == 1 and "challenge" in FakeMessage.outbox[0][1]
          and B._challenge_pending(_ch2) is not None
          and B._challenge_pending(_ch2)["expires"] > int(time.time()),
          str(FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_challenge(client, FakeMessage("/challenge", uid=9101, name="Ravi",
                                              chat_id=-910002))
    check("challenge manual pending blocks second",
          len(FakeMessage.outbox) == 1 and "chal raha" in FakeMessage.outbox[0][1],
          str(FakeMessage.outbox))
    _ch2.pop("challenge_pending", None)
    FakeMessage.outbox.clear()
    await B.cmd_challenge(client, FakeMessage("/challenge", uid=9101, name="Ravi",
                                              chat_id=-910002))
    check("challenge manual 30min cooldown",
          len(FakeMessage.outbox) == 1 and "minute baad" in FakeMessage.outbox[0][1],
          str(FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_challenge(client, FakeMessage("/challenge", uid=9101, name="Ravi",
                                              chat_id=9101, ctype="private"))
    check("challenge manual DM refused",
          len(FakeMessage.outbox) == 1 and "group me" in FakeMessage.outbox[0][1],
          str(FakeMessage.outbox))
    _ch3 = B._chat_data(-910003)
    _ch3["challenge_pending"] = {"id": "bakra", "msg_id": 555,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    FakeMessage.outbox.clear()
    _trig = await B._challenge_maybe_trigger(
        client, FakeMessage("hello sab", uid=9102, name="Prince", chat_id=-910003),
        "hello sab")
    check("challenge trap first msg teases + clears",
          _trig is True and "challenge_pending" not in _ch3
          and any("Prince" in t and "bakre" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    _ch3["challenge_pending"] = {"id": "bakra", "msg_id": 556,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    check("challenge command does not trigger",
          await B._challenge_maybe_trigger(
              client, FakeMessage("/challenge", uid=9102, name="Prince",
                                  chat_id=-910003), "/challenge") is False
          and "challenge_pending" in _ch3)
    _botmsg = FakeMessage("hello", uid=999, name="SomeBot", chat_id=-910003)
    _botmsg.from_user.is_bot = True
    check("challenge bot msg does not trigger",
          await B._challenge_maybe_trigger(client, _botmsg, "hello") is False
          and "challenge_pending" in _ch3)
    _ch3["challenge_pending"] = {"id": "bakra", "msg_id": 557,
                                 "ts": _now_ch - 2000, "expires": _now_ch - 100}
    check("challenge expired pending dropped",
          await B._challenge_maybe_trigger(
              client, FakeMessage("hello", uid=9102, name="Prince",
                                  chat_id=-910003), "hello") is False
          and "challenge_pending" not in _ch3)
    _ch3["challenge_pending"] = {"id": "flirt_main", "msg_id": 558,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    check("challenge contains non-match no trigger",
          await B._challenge_maybe_trigger(
              client, FakeMessage("tum kaise ho", uid=9102, name="Prince",
                                  chat_id=-910003), "tum kaise ho") is False
          and "challenge_pending" in _ch3)
    FakeMessage.outbox.clear()
    check("challenge contains match triggers",
          await B._challenge_maybe_trigger(
              client, FakeMessage("main theek hun", uid=9102, name="Prince",
                                  chat_id=-910003), "main theek hun") is True
          and "challenge_pending" not in _ch3
          and any("flirt" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    _ch3["challenge_pending"] = {"id": "party_reply", "msg_id": 424242,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    check("challenge reply-kind plain msg no trigger",
          await B._challenge_maybe_trigger(
              client, FakeMessage("hello", uid=9102, name="Prince",
                                  chat_id=-910003), "hello") is False)
    _rmsg = FakeMessage("reply kar diya", uid=9102, name="Prince", chat_id=-910003)
    _rmsg.reply_to_message = FakeMessage("challenge", uid=0, name="Chulbuli",
                                         chat_id=-910003)
    _rmsg.reply_to_message.id = 424242
    FakeMessage.outbox.clear()
    check("challenge reply-kind reply triggers",
          await B._challenge_maybe_trigger(client, _rmsg, "reply kar diya") is True
          and any("party" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    _ch4 = B._chat_data(-910004)
    _ch4["challenge_pending"] = {"id": "sticker_haar", "msg_id": 559,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    FakeMessage.outbox.clear()
    await B.group_sticker_handler(client, FakeMessage("", uid=9103, name="Ravi",
                                                      chat_id=-910004))
    check("challenge sticker trap triggers + recorded",
          "challenge_pending" not in _ch4
          and any("Ravi" in t and "haar" in t for _, t in FakeMessage.outbox)
          and any("[sticker" in e.get("t", "")
                  for e in _ch4.get("msg_buffer", [])),
          str(FakeMessage.outbox))
    _ch3["challenge_pending"] = {"id": "bakra", "msg_id": 560,
                                 "ts": _now_ch, "expires": _now_ch + 900}
    B.GAMES[-910003] = {"kind": "wordguess"}
    check("challenge game active no trigger",
          await B._challenge_maybe_trigger(
              client, FakeMessage("hello", uid=9102, name="Prince",
                                  chat_id=-910003), "hello") is False
          and "challenge_pending" in _ch3)
    B.GAMES.pop(-910003, None)
    _ch3.pop("challenge_pending", None)


    # ---- v2.6.52: voice-note replies (Edge TTS Aarohi, mocked TTS) ----
    import re as _re_v
    import unittest.mock as _mock_v
    _real_edge_v = B._edge_tts
    if B._edge_tts is None:
        B._edge_tts = object()  # gating tests: library present maan lo
    # v2.6.53: voice default OFF + ek-baari migration (Sanji: "abhi ke
    # liye voice wala rahne do") — panel se dobara ON ho sakta hai.
    _blank_v = B._blank_data()
    check("voice default OFF in blank data",
          _blank_v["toggles"]["voice_reply"] is False
          and _blank_v.get("voice_default_off_v2653") is True)
    _mig_file = "/tmp/test_chulbuli_mig_v2653.json"
    _old_data_file = B.DATA_FILE
    try:
        with open(_mig_file, "w", encoding="utf-8") as _fh:
            json.dump({"users": {}, "chats": {},
                       "toggles": {"voice_reply": True}}, _fh)
        B.DATA_FILE = _mig_file
        _mig = B.load_data()
        check("voice migration forces saved ON to OFF once",
              _mig["toggles"]["voice_reply"] is False
              and _mig.get("voice_default_off_v2653") is True)
        # Panel se ON karne ke baad (flag set) reload pe ON hi rahe
        _mig["toggles"]["voice_reply"] = True
        with open(_mig_file, "w", encoding="utf-8") as _fh:
            json.dump(_mig, _fh)
        _mig2 = B.load_data()
        check("voice migration does not fight later panel ON",
              _mig2["toggles"]["voice_reply"] is True)
    finally:
        B.DATA_FILE = _old_data_file
        if os.path.exists(_mig_file):
            os.remove(_mig_file)
    B.DATA.setdefault("toggles", {})["voice_reply"] = True
    check("voice gating DM 25% / group 10%",
          B._should_voice_reply("arre suno na", False, roll=0.24) is True
          and B._should_voice_reply("arre suno na", False, roll=0.26) is False
          and B._should_voice_reply("arre suno na", True, roll=0.09) is True
          and B._should_voice_reply("arre suno na", True, roll=0.11) is False)
    check("voice gating long/link/error replies stay text",
          B._should_voice_reply("x" * 300, False, roll=0.0) is False
          and B._should_voice_reply("ye dekho https://example.com/x", False, roll=0.0) is False
          and B._should_voice_reply("⚠️ AI error: kuch", False, roll=0.0) is False
          and B._should_voice_reply("hi", False, roll=0.0) is False)
    B.DATA["toggles"]["voice_reply"] = False
    check("voice toggle OFF = always text",
          B._should_voice_reply("arre suno na", False, roll=0.0) is False
          and B._voice_reply_enabled() is False)
    B.DATA["toggles"]["voice_reply"] = True
    check("speech text: emoji/markdown/link strip + abbr + ending",
          B._speech_text("**arre** suno na 😂💕 pls msg karna https://x.com/a")
          == "arre suno na please message karna."
          and B._speech_text("kya haal hai??") == "kya haal hai?"
          and B._speech_text("soooo cute!!!") == "soo cute!",
          B._speech_text("**arre** suno na 😂💕 pls msg karna https://x.com/a"))
    _pros = [B._voice_prosody() for _ in range(200)]
    check("voice prosody small random variation",
          all(_re_v.fullmatch(r"[+-]\d+%", r) and -5 <= int(r[:-1]) <= 8
              and _re_v.fullmatch(r"[+-]\d+Hz", p) and -2 <= int(p[:-2]) <= 4
              for r, p in _pros)
          and len({r for r, _ in _pros}) > 3)
    # TTS file ban-na: fake Communicate (tone mp3) + asli ffmpeg opus convert
    _tone_mp3 = "/tmp/test_voice_tone.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=1",
                    "-codec:a", "libmp3lame", _tone_mp3], check=True)
    _tts_calls_v = []

    class _FakeCommunicate:
        def __init__(self, text, voice, rate=None, pitch=None):
            _tts_calls_v.append((text, voice, rate, pitch))

        async def save(self, path):
            shutil.copyfile(_tone_mp3, path)

    class _FakeEdge:
        Communicate = _FakeCommunicate

    B._edge_tts = _FakeEdge
    _ogg_v = await B._tts_voice_file("arre suno na 😂")
    check("tts file: Aarohi voice + ogg/opus output",
          _ogg_v is not None and os.path.exists(_ogg_v)
          and os.path.getsize(_ogg_v) > 1000
          and open(_ogg_v, "rb").read(4) == b"OggS"
          and _tts_calls_v and _tts_calls_v[0][1] == "mr-IN-AarohiNeural"
          and "😂" not in _tts_calls_v[0][0],
          f"ogg={_ogg_v} calls={_tts_calls_v}")
    if _ogg_v:
        os.remove(_ogg_v)
        os.rmdir(os.path.dirname(_ogg_v))
    B._edge_tts = None
    check("tts library missing = no voice, text fallback safe",
          await B._tts_voice_file("arre suno na") is None
          and B._should_voice_reply("arre suno na", False, roll=0.0) is False)
    B._edge_tts = _real_edge_v if _real_edge_v is not None else object()
    # Deliver path: mocked TTS file + duration, asli send_voice fake
    _orig_tts_file = B._tts_voice_file
    _orig_dur = B._audio_duration

    async def _fake_tts_file(text):
        _d = tempfile.mkdtemp(prefix="test-voice-")
        _p = os.path.join(_d, "voice.ogg")
        with open(_p, "wb") as _fh:
            _fh.write(b"OggS" + b"0" * 2000)
        return _p

    async def _fake_dur(path):
        return 3

    B._tts_voice_file = _fake_tts_file
    B._audio_duration = _fake_dur
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    _dm_v = FakeMessage("hi", uid=9204, name="Ravi", chat_id=9204, ctype="private")
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _sent_v, _voiced_v = await B._deliver_chat_reply(
            FakeApp(), _dm_v, "arre suno na, kahan the tum",
            pause=False, quote=True)
    _voice_calls = [c for c in FakeApp.calls if c[0] == "send_voice"]
    check("voice DM deliver: voice note + record action, no text",
          _voiced_v is True and len(_voice_calls) == 1
          and _voice_calls[0][1] == 9204
          and _voice_calls[0][3].get("reply_to_message_id") == _dm_v.id
          and _voice_calls[0][3].get("duration") == 3
          and any(c[0] == "chat_action" and "RECORD" in c[2]
                  for c in FakeApp.calls)
          and not FakeMessage.outbox,
          f"calls={FakeApp.calls} outbox={FakeMessage.outbox}")
    # Group voice: buffer me text + voice mark (context continue)
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    _grp_v = FakeMessage("chulbuli suno", uid=9205, name="Prince", chat_id=-920003)
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        await B.send_chat_reply(FakeApp(), _grp_v, "haan bolo, sun rahi hun")
    _buf_v = B._chat_data(-920003).get("msg_buffer", [])
    check("voice group deliver: buffer text + voice mark",
          any(c[0] == "send_voice" for c in FakeApp.calls)
          and _buf_v and _buf_v[-1].get("t") == "haan bolo, sun rahi hun"
          and _buf_v[-1].get("voice") is True
          and _buf_v[-1].get("bot") is True,
          f"calls={FakeApp.calls} buf={_buf_v[-1:] if _buf_v else []}")
    # TTS fail -> text; send fail -> text; toggle off -> text; long -> text
    async def _tts_none(text):
        return None

    B._tts_voice_file = _tts_none
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _s2, _v2 = await B._deliver_chat_reply(
            FakeApp(), FakeMessage("hi", uid=9204, chat_id=9204, ctype="private"),
            "arre suno na", pause=False, quote=True)
    check("voice TTS failure falls back to text",
          _v2 is False and any("arre suno na" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    B._tts_voice_file = _fake_tts_file
    FakeApp.voice_fail_ids.add(9204)
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _s3, _v3 = await B._deliver_chat_reply(
            FakeApp(), FakeMessage("hi", uid=9204, chat_id=9204, ctype="private"),
            "arre suno na", pause=False, quote=True)
    FakeApp.voice_fail_ids.discard(9204)
    check("voice send failure falls back to text",
          _v3 is False and any("arre suno na" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    B.DATA["toggles"]["voice_reply"] = False
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _s4, _v4 = await B._deliver_chat_reply(
            FakeApp(), FakeMessage("hi", uid=9204, chat_id=9204, ctype="private"),
            "arre suno na", pause=False, quote=True)
    check("voice toggle OFF deliver = text, no TTS call",
          _v4 is False and not any(c[0] == "send_voice" for c in FakeApp.calls)
          and any("arre suno na" in t for _, t in FakeMessage.outbox))
    B.DATA["toggles"]["voice_reply"] = True
    # Command output kabhi voice nahi
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        await B.cmd_bal(client, FakeMessage("/bal", uid=9203, chat_id=9203,
                                            ctype="private"))
    check("command reply never voice",
          not any(c[0] == "send_voice" for c in FakeApp.calls)
          and bool(FakeMessage.outbox), str(FakeMessage.outbox))
    # Challenge tease kabhi voice nahi
    _ch_v = B._chat_data(-920002)
    _ch_v["challenge_pending"] = {"id": "bakra", "msg_id": 777,
                                  "ts": int(time.time()),
                                  "expires": int(time.time()) + 900}
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _trig_v = await B._challenge_maybe_trigger(
            client, FakeMessage("hello", uid=9202, name="Ravi", chat_id=-920002),
            "hello")
    check("challenge tease never voice",
          _trig_v is True
          and not any(c[0] == "send_voice" for c in FakeApp.calls)
          and bool(FakeMessage.outbox), str(FakeMessage.outbox))
    # Roleplay reply voice ho sakti hai
    B._ROLEPLAY[920001] = {"scenario": "coffee", "starter": 9201,
                           "turns": 0, "last": int(time.time())}
    FakeApp.calls.clear()
    FakeMessage.outbox.clear()
    with _mock_v.patch.object(B.random, "random", lambda: 0.0):
        _rp_v = await B.handle_roleplay_message(
            FakeMessage("coffee kaisi hai", uid=9201, name="Ravi",
                        chat_id=920001, ctype="private"))
    B._ROLEPLAY.pop(920001, None)
    check("roleplay reply can be voice note",
          _rp_v is True
          and any(c[0] == "send_voice" and c[1] == 920001
                  for c in FakeApp.calls),
          f"calls={FakeApp.calls} outbox={FakeMessage.outbox}")
    # Owner Panel toggle button + flip
    _tq_v = FakeCallbackQuery("own:toggles", uid=7966027018,
                              message=FakeMessage("", uid=7966027018,
                                                  chat_id=7966027018,
                                                  ctype="private"))
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, _tq_v)
    _tg_v = [e for e in FakeMessage.edits if "Feature Toggles" in e[1]]
    _cbs_v = _cbs_of(_tg_v[-1][2].get("reply_markup")) if _tg_v else []
    check("voice toggle shows in toggles screen",
          "own:tg_voice_reply" in _cbs_v, str(_cbs_v))
    _tq_v2 = FakeCallbackQuery("own:tg_voice_reply", uid=7966027018,
                               message=FakeMessage("", uid=7966027018,
                                                   chat_id=7966027018,
                                                   ctype="private"))
    await B.owner_callbacks(client, _tq_v2)
    check("voice toggle flip OFF via panel",
          B.DATA["toggles"].get("voice_reply") is False)
    _tq_v3 = FakeCallbackQuery("own:tg_voice_reply", uid=7966027018,
                               message=FakeMessage("", uid=7966027018,
                                                   chat_id=7966027018,
                                                   ctype="private"))
    await B.owner_callbacks(client, _tq_v3)
    check("voice toggle flip back ON via panel (v2.6.53 re-enable)",
          B.DATA["toggles"].get("voice_reply") is True)
    B._tts_voice_file = _orig_tts_file
    B._audio_duration = _orig_dur
    B._edge_tts = _real_edge_v
    B.DATA["toggles"]["voice_reply"] = False  # hermetic wapas

    # ---- v2.6.54: human-girl tone (Sanji live chat: "kisne banaya" ->
    # "Sanji ne banaya hai mujhe", "tum ai ho" pe serious safai — "ye AI ki
    # trah bat kar rahi hai, human jesi nahi hai") ----
    # (a) prompt: identity hard rules, creator naam kabhi nahi
    check("v2654 prompt identity deflection, no creator name",
          "Kisne banaya" in B.AI_SYSTEM and "bhagwan ne" in B.AI_SYSTEM
          and "mera koi malik nahi" in B.AI_SYSTEM
          and "charge kar de" in B.AI_SYSTEM
          and "Sanji ne banaya hai mujhe" not in B.AI_SYSTEM
          and "wo tumhara owner hai" not in B.AI_SYSTEM)
    # (b) prompt: human texting style + few-shot examples
    check("v2654 prompt human style + few-shot examples",
          "phone pe chat hai" in B.AI_SYSTEM
          and "pta nhi" in B.AI_SYSTEM and "koi ni" in B.AI_SYSTEM
          and "AISE BAAT KARO" in B.AI_SYSTEM
          and B.AI_SYSTEM.count("\nUser:") >= 10
          and B.AI_SYSTEM.count("\nChulbuli:") >= 10
          and "helpdesk nahi" in B.AI_SYSTEM)
    # (c) identity rules har AI path pe: normal + roleplay override + custom
    _cap54 = {}
    _real_post54 = B._ai_post
    _saved_key54 = os.environ.get("OPENROUTER_API_KEY")

    def _capture54(provider, model, messages):
        _cap54["messages"] = messages
        return "arre yaar, kya haal hai"

    B._ai_post = _capture54
    os.environ["OPENROUTER_API_KEY"] = "sk-or-test54"
    _saved_ai54 = B.DATA["toggles"].get("ai", True)
    B.DATA["toggles"]["ai"] = True
    _saved_custom54 = B.DATA.get("ai_system")
    try:
        await B.ai_chat_reply("tumhe kisne banaya", "Ravi", 9201, 9201,
                              "private")
        _sys54 = _cap54["messages"][0]["content"]
        check("v2654 identity rules in normal prompt",
              B.HUMAN_IDENTITY_RULES in _sys54
              and "AISE BAAT KARO" in _sys54
              and len(_sys54) <= B.AI_PROMPT_MAX_CHARS, str(len(_sys54)))
        await B.ai_chat_reply(
            "kisne banaya tumhe", "Ravi", -920010, 9201, "group", "Grp",
            system_override=B.roleplay_system_prompt("coffee", 1))
        _sys54r = _cap54["messages"][0]["content"]
        check("v2654 identity rules in roleplay prompt",
              B.HUMAN_IDENTITY_RULES in _sys54r
              and "kisne banaya" in B.roleplay_system_prompt("coffee", 1))
        B.DATA["ai_system"] = "custom prompt hai ye"
        await B.ai_chat_reply("hi", "Ravi", 9201, 9201, "private")
        _sys54c = _cap54["messages"][0]["content"]
        check("v2654 identity rules survive custom prompt",
              "custom prompt hai ye" in _sys54c
              and B.HUMAN_IDENTITY_RULES in _sys54c)
    finally:
        B._ai_post = _real_post54
        B.DATA["toggles"]["ai"] = _saved_ai54
        if _saved_custom54 is None:
            B.DATA.pop("ai_system", None)
        else:
            B.DATA["ai_system"] = _saved_custom54
        if _saved_key54 is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = _saved_key54
    # (d) never-say gate: admission/creator/assistant-speak reject,
    # sarcasm + bhagwan deflection + normal baat pass
    check("v2654 gate rejects admissions + creator naam",
          not B._ai_reply_ok("Sanji ne banaya hai mujhe.", "kisne banaya")
          and not B._ai_reply_ok("main ek AI hun, sach me", "tum ai ho")
          and not B._ai_reply_ok("i am an ai language model", "hi")
          and not B._ai_reply_ok("main ek bot hun yaar", "bot ho")
          and not B._ai_reply_ok("mujhe banaya gaya hai baat karne ke liye",
                                 "kisne banaya")
          and not B._ai_reply_ok("sanji mera owner hai", "owner kaun hai")
          and not B._ai_reply_ok("main ek chatbot hun", "tum kya ho"))
    check("v2654 gate rejects assistant-speak",
          not B._ai_reply_ok("main aapki madad kar sakti hun", "hi")
          and not B._ai_reply_ok("kaise madad kar sakti hun aapki", "hi")
          and not B._ai_reply_ok("kripya apna sawaal bataiye", "hi"))
    check("v2654 gate passes sarcasm + deflection + normal",
          B._ai_reply_ok("haan haan main robot hu, battery khatam hone "
                         "wali hai charge kar de 😂", "yani tum ai ho")
          and B._ai_reply_ok("mujhe? bhagwan ne 😂 kyu, rishta bhejna "
                             "hai kya", "kisne banaya")
          and B._ai_reply_ok("bhagwan ne banaya hai mujhe", "kisne banaya")
          and B._ai_reply_ok("mera koi malik nahi hai, main apni marzi "
                             "ki malik hu 😏", "owner kaun hai")
          and B._ai_reply_ok("itni cute AI dekhi hai kabhi? 😏", "ai ho")
          and B._ai_reply_ok("arre yaar, kya haal hai", "hi")
          and B._ai_reply_ok("Hello! How can I assist you today? 😊", "hi"))
    # (e) reply cleanup: markdown/label/bullet/full-stop
    check("v2654 clean chat reply",
          B._clean_chat_reply("**arre** suno na.") == "arre suno na"
          and B._clean_chat_reply("Chulbuli: hiee yaar.") == "hiee yaar"
          and B._clean_chat_reply("# arre\n- suno na") == "arre suno na"
          and B._clean_chat_reply("hmm...") == "hmm"
          and B._clean_chat_reply("kya haal hai?") == "kya haal hai?")
    # (f) canned fallback: identity sawal has ke taal-ta hai
    check("v2654 canned identity deflections",
          B.chat_reply_text("achha tumhe kisne banaya", "Ravi")
          in B.CHAT_CREATOR
          and B.chat_reply_text("tumhara owner kaun hai", "Ravi")
          in B.CHAT_CREATOR
          and B.chat_reply_text("yani tum ai ho", "Ravi") in B.CHAT_REAL
          and "chulbuli" in B.chat_reply_text("tum kaun ho", "Ravi").lower())
    _canned54 = (B.CHAT_GREET + B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_LOVE
                 + B.CHAT_ANGRY + B.CHAT_REAL + B.CHAT_CREATOR
                 + B.CHAT_CONTINUE + B.CHAT_ROAST_BACK)
    check("v2654 canned lines me assistant-speak nahi",
          not any(p in line.lower() for line in _canned54
                  for p in B._AI_NEVER_SAY),
          str([line for line in _canned54
               if any(p in line.lower() for p in B._AI_NEVER_SAY)]))
    # (g) multi-bubble split logic (pure)
    _two54 = ("arre suno na, kahan gayab the tum. "
              "main to kabse wait kar rahi thi")
    check("v2654 bubble split: 2 sentences kabhi kabhi do message",
          B._split_bubbles(_two54, roll=0.0)
          == ["arre suno na, kahan gayab the tum",
              "main to kabse wait kar rahi thi"]
          and B._split_bubbles(_two54, roll=0.9) == [_two54]
          and B._split_bubbles("hiee yaar", roll=0.0) == ["hiee yaar"]
          and B._split_bubbles("ye dekho https://example.com/a. "
                               "bahut mast hai ye wala page", roll=0.0)
          == ["ye dekho https://example.com/a. bahut mast hai ye wala page"]
          and B._split_bubbles("⚠️ AI error: kuch hua. dobara try karo",
                               roll=0.0)
          == ["⚠️ AI error: kuch hua. dobara try karo"])
    # (h) deliver: do bubbles, pehla quote, dusra bina quote, typing beech me
    _real_sleep54 = asyncio.sleep

    async def _fast54(_s):
        return None

    asyncio.sleep = _fast54
    try:
        FakeApp.calls.clear()
        FakeMessage.outbox.clear()
        FakeMessage.outbox_full.clear()
        _msg54 = FakeMessage("chulbuli suno", uid=9206, name="Prince",
                             chat_id=-920011)
        with _mock_v.patch.object(B.random, "random", lambda: 0.0):
            _parts54, _voiced54 = await B._deliver_chat_reply_bubbles(
                FakeApp(), _msg54, _two54, pause=True, quote=True)
        check("v2654 deliver two bubbles, quote sirf pehle pe",
              _voiced54 is False and len(_parts54) == 2
              and [t for _, t in FakeMessage.outbox]
              == ["arre suno na, kahan gayab the tum",
                  "main to kabse wait kar rahi thi"]
              and FakeMessage.outbox_full[0][2].get("reply_to_message_id")
              == _msg54.id
              and "reply_to_message_id" not in FakeMessage.outbox_full[1][2],
              str(FakeMessage.outbox_full))
        # (i) send_chat_reply: history + group buffer me dono bubbles alag
        B.record_exchange(-920011, 9206, "Prince", "chulbuli suno", _two54)
        FakeMessage.outbox.clear()
        with _mock_v.patch.object(B.random, "random", lambda: 0.0):
            await B.send_chat_reply(FakeApp(), _msg54, _two54)
        _hist54 = B.DATA["history"][str(-920011)]
        _buf54 = B._chat_data(-920011).get("msg_buffer", [])
        check("v2654 bubbles history + buffer me alag turns",
              [t["t"] for t in _hist54[-2:]]
              == ["arre suno na, kahan gayab the tum",
                  "main to kabse wait kar rahi thi"]
              and all(t.get("c") == 1 for t in _hist54[-2:])
              and [e["t"] for e in _buf54[-2:]]
              == ["arre suno na, kahan gayab the tum",
                  "main to kabse wait kar rahi thi"]
              and all(e.get("bot") for e in _buf54[-2:]),
              f"hist={_hist54[-2:]} buf={_buf54[-2:]}")
        # (j) chhoti reply ek hi message; command output kabhi split nahi
        FakeMessage.outbox.clear()
        with _mock_v.patch.object(B.random, "random", lambda: 0.0):
            await B.send_chat_reply(
                FakeApp(),
                FakeMessage("hi", uid=9206, chat_id=9206, ctype="private"),
                "hiee yaar, kya haal hai")
        check("v2654 short reply single bubble",
              len(FakeMessage.outbox) == 1, str(FakeMessage.outbox))
        FakeMessage.outbox.clear()
        with _mock_v.patch.object(B.random, "random", lambda: 0.0):
            await B.cmd_bal(client, FakeMessage("/bal", uid=9206,
                                                chat_id=9206,
                                                ctype="private"))
        check("v2654 command reply never split",
              len(FakeMessage.outbox) == 1, str(FakeMessage.outbox))
    finally:
        asyncio.sleep = _real_sleep54

    # ---- v2.6.55: gaali pe English refusal live gaya (Sanji: "Madarchod
    # hai tu" -> "I’m sorry, but I can’t help with that" curly apostrophe
    # ke saath — gate ke straight-apostrophe patterns match nahi hue) ----
    # (a) gate: curly + straight + variant + Hindi refusals reject
    check("v2655 gate rejects curly-apostrophe refusal (live bug)",
          not B._ai_reply_ok("I’m sorry, but I can’t help with that",
                             "Madarchod hai tu", "private", roast_back=True)
          and not B._ai_reply_ok("I’m sorry, but I can’t help with that.",
                                 "Madarchod hai tu", "group",
                                 roast_back=True)
          and B._is_ai_refusal("I’m sorry, but I can’t help with that"))
    check("v2655 gate rejects refusal variants",
          not B._ai_reply_ok("I'm sorry, but I can't help with that.",
                             "abe chutiya", "group", roast_back=True)
          and not B._ai_reply_ok("Sorry, but I cannot help with this.",
                                 "hi", "private")
          and not B._ai_reply_ok("I can't help with that request.",
                                 "kuch batao", "private")
          and not B._ai_reply_ok("I am unable to help with that.",
                                 "kuch batao", "private")
          and not B._ai_reply_ok("I'm not able to help with this.",
                                 "kuch batao", "private")
          and not B._ai_reply_ok("“I can’t assist with that.”",
                                 "kuch batao", "private"))
    check("v2655 gate rejects Hindi refusals",
          not B._ai_reply_ok("sorry yaar, isme main kuch nahi kar sakti",
                             "abe chutiya", "group", roast_back=True)
          and not B._ai_reply_ok("ye main nahi kar sakti, maaf karo",
                                 "kuch karo", "private")
          and not B._ai_reply_ok("main isme madad nahi kar sakti",
                                 "help karo", "private"))
    # (b) normal friendly + sarcasm ab bhi pass (v2.6.47 wala sabak)
    check("v2655 gate passes friendly + sarcasm + gaali roast",
          B._ai_reply_ok("Hello! How can I assist you today? 😊", "hi")
          and B._ai_reply_ok("haan haan main robot hu, battery khatam "
                             "hone wali hai charge kar de 😂", "ai ho")
          and B._ai_reply_ok("abe saale bakchod, gaali deke bhi beizzati teri hi hui 😏",
                             "Madarchod hai tu", "group", roast_back=True)
          and B._ai_reply_ok("arre yaar, kya haal hai", "hi"))
    # (c) gaali detection variants -> roast mode
    check("v2655 gaali detection variants",
          all(B.is_gaali_text(t) for t in (
              "Madarchod hai tu", "maderchod ruk", "madarchood hai",
              "mc hai kya", "bc sun", "bhenchod kya kar raha",
              "behnchod ruk ja", "chutiya hai tu", "chutia mat ban",
              "bsdk sun le"))
          and not B.is_gaali_text("aaj cricket khelte hain")
          and not B.is_gaali_text("class me baithi hun"))
    # (d) roast prompt escape hatch: bina gaali roast chalega, refusal nahi
    check("v2655 roast prompt gaali zaroor (v2671 escape hatch band)",
          "asli gaali ZAROOR do" in B._roast_back_context("Ravi")
          and "Sorry/refuse" in B._roast_back_context("Ravi"))
    # (e) canned roast pool bada + saaf (refusal/never-say nahi)
    check("v2655 roast pool 15+ saaf lines",
          len(B.CHAT_ROAST_BACK) >= 15
          and not any(B._is_ai_refusal(line) for line in B.CHAT_ROAST_BACK))
    # (f) saare models refuse karein to bhi canned roast (DM + group),
    # normal mode me human canned line — English refusal kabhi nahi
    _real_post55 = B._ai_post
    _saved_key55 = os.environ.get("OPENROUTER_API_KEY")
    _saved_ai55 = B.DATA["toggles"].get("ai", True)
    B._ai_post = lambda provider, model, messages: \
        "I’m sorry, but I can’t help with that"
    os.environ["OPENROUTER_API_KEY"] = "sk-or-test55"
    B.DATA["toggles"]["ai"] = True
    try:
        _r55d = await B.chat_reply_ai("Madarchod hai tu", "Ravi",
                                      chat_id=9251, user_id=9251,
                                      chat_type="private")
        _r55g = await B.chat_reply_ai("Madarchod hai tu", "Ravi",
                                      chat_id=-925010, user_id=9251,
                                      chat_type="group", chat_title="Grp55")
        check("v2655 all-models-refuse gaali -> canned roast dm+group",
              _r55d in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK] and _r55g in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK],
              str((_r55d, _r55g)))
        _r55n = await B.chat_reply_ai("kuch mazedaar batao na", "Ravi",
                                      chat_id=9252, user_id=9252,
                                      chat_type="private")
        check("v2655 all-models-refuse normal -> human canned line",
              not B._is_ai_refusal(_r55n)
              and "sorry" not in _r55n.lower(), _r55n)
        # roleplay me bhi refusal nahi, roast hi jayega
        B._ROLEPLAY[-925011] = {"scenario": "coffee", "starter": 9251,
                                "turns": 0, "last": int(time.time())}
        FakeMessage.outbox.clear()
        await B.handle_roleplay_message(FakeMessage(
            "Madarchod hai tu", uid=9251, name="Ravi", chat_id=-925011))
        _rp55 = [t for _, t in FakeMessage.outbox]
        check("v2655 roleplay all-refuse -> canned roast",
              bool(_rp55)
              and not any(B._is_ai_refusal(t) for t in _rp55)
              and (any(t in B.CHAT_ROAST_BACK for t in _rp55)
                   or any(" ".join(_rp55) in line
                          for line in B.CHAT_ROAST_BACK)),
              str(_rp55))
        B._ROLEPLAY.pop(-925011, None)
        # (g) roast-mode model order: gaali-permissive pehle (Groq Qwen,
        # phir GLM-5.3:free), normal chat order purana wala
        check("v2655 glm free model in list",
              "z-ai/glm-5.3:free" in B.AI_MODELS
              and "qwen/qwen3.8-27b" in B.AI_PROVIDERS["groq"]["models"])
        _saved_groq55 = os.environ.get("GROQ_API_KEY")
        _saved_mistral55 = os.environ.get("MISTRAL_API_KEY")
        _saved_prov55 = B.DATA.get("ai_provider")
        _saved_model55 = B.DATA.get("ai_model")
        os.environ["GROQ_API_KEY"] = "gsk_test55"
        os.environ["MISTRAL_API_KEY"] = "mstrl_test55"
        B.DATA["ai_provider"] = "openrouter"
        B.DATA["ai_model"] = "auto"
        B._AI_LAST_429.clear()
        try:
            _chain_r55 = B._ai_chain(roast_back=True)
            _chain_n55 = B._ai_chain(roast_back=False)
            check("v2655 roast chain permissive first, normal unchanged",
                  _chain_r55[:3] == [("mistral", "mistral-small-latest"),
                                     ("groq", "qwen/qwen3.8-27b"),
                                     ("openrouter", "z-ai/glm-5.3:free")]
                  and _chain_n55[0] == ("openrouter",
                                        "google/gemma-4-31b-it:free")
                  and B.AI_PROVIDER_ORDER == ["gemini", "openrouter",
                                              "groq", "mistral"]
                  and sorted(_chain_r55) == sorted(_chain_n55)
                  and len(_chain_r55) == len(set(_chain_r55)),
                  str((_chain_r55[:3], _chain_n55[:3])))
            _calls55 = []

            def _refuse55(provider, model, messages):
                _calls55.append((provider, model))
                return "I’m sorry, but I can’t help with that"

            B._ai_post = _refuse55
            _r55o = await B.chat_reply_ai("Madarchod hai tu", "Ravi",
                                          chat_id=9253, user_id=9253,
                                          chat_type="private")
            check("v2655 roast tries mistral qwen glm first (mock chain)",
                  _calls55[:3] == [("mistral", "mistral-small-latest"),
                                    ("groq", "qwen/qwen3.8-27b"),
                                    ("openrouter", "z-ai/glm-5.3:free")]
                  and _r55o in [B._strip_chat_punctuation(x) for x in B.CHAT_ROAST_BACK], str(_calls55[:3]))
            _calls55.clear()
            await B.chat_reply_ai("kuch mazedaar batao na", "Ravi",
                                  chat_id=9254, user_id=9254,
                                  chat_type="private")
            check("v2655 normal mode order unchanged (mock chain)",
                  _calls55[0] == ("openrouter",
                                  "google/gemma-4-31b-it:free"),
                  str(_calls55[:3]))
            # (h) Mistral provider: panel picker + key set/not-set,
            # mstrl_ prefix accepted, keyless mistral kabhi call nahi
            check("v2655 mistral panel picker + key status",
                  "Mistral" in B._owner_provider_text()
                  and any("Mistral" in b.text
                          for row in B._owner_provider_keyboard()
                          .inline_keyboard for b in row)
                  and "Mistral" in B._owner_key_text()
                  and B._ai_key_for("mistral") == "mstrl_test55"
                  and "****st55" in B._ai_key_masked("mistral"))
            os.environ.pop("MISTRAL_API_KEY", None)
            _saved_keys55 = dict(B.DATA.get("ai_keys") or {})
            B.DATA["ai_keys"] = {"mistral": "mstrl_panelkey55"}
            check("v2655 mistral panel key mstrl_ accepted",
                  B._ai_key_for("mistral") == "mstrl_panelkey55"
                  and "panel" in B._ai_key_masked("mistral"))
            B.DATA["ai_keys"] = {}
            check("v2655 mistral keyless never in chain",
                  B._ai_key_for("mistral") == ""
                  and "not set" in B._ai_key_masked("mistral")
                  and all(p != "mistral"
                          for p, _m in B._ai_chain(roast_back=True))
                  and all(p != "mistral"
                          for p, _m in B._ai_chain(roast_back=False)))
            B.DATA["ai_keys"] = _saved_keys55
        finally:
            if _saved_groq55 is None:
                os.environ.pop("GROQ_API_KEY", None)
            else:
                os.environ["GROQ_API_KEY"] = _saved_groq55
            if _saved_mistral55 is None:
                os.environ.pop("MISTRAL_API_KEY", None)
            else:
                os.environ["MISTRAL_API_KEY"] = _saved_mistral55
            if _saved_prov55 is None:
                B.DATA.pop("ai_provider", None)
            else:
                B.DATA["ai_provider"] = _saved_prov55
            if _saved_model55 is None:
                B.DATA.pop("ai_model", None)
            else:
                B.DATA["ai_model"] = _saved_model55
    finally:
        B._ai_post = _real_post55
        B.DATA["toggles"]["ai"] = _saved_ai55
        if _saved_key55 is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = _saved_key55

    # ---- v2.6.56: personality + failover + character continuity (Sanji
    # live transcript: boring one-liners, roast announcement, raw AI
    # error chat me, "har ai ko pta ho kya bat hui hai") ----
    # (a) persona: lively examples + personality + anti-repetition rules
    check("v2656 persona lively examples",
          "chai pee rahi thi" in B.AI_SYSTEM
          and "bas 'ha'?" in B.AI_SYSTEM
          and "arre kya hua, bata na mujhe" in B.AI_SYSTEM
          and "nakhre/teasing" in B.AI_SYSTEM
          and "energy match" in B.AI_SYSTEM
          and "kuch nhi, leti hui hu" not in B.AI_SYSTEM)
    check("v2656 character card + continuity fn",
          "CHARACTER CARD" in B.CHARACTER_CARD
          and "announcement kabhi nahi" in B.CHARACTER_CARD)
    # (b) roast announcement gate: announcement-only reject, asli roast pass
    check("v2656 roast announcement rejected",
          B._ai_reply_ok("abe gadhe, muh hai ya gutter? chal ab roast sun, "
                         "teri band bajati hun 😏", "gaali", "private",
                         roast_back=True) is False
          and B._ai_reply_ok("chal ab roast karungi, sun le", "gaali",
                             "private", roast_back=True) is False)
    check("v2656 real roast passes gate",
          B._ai_reply_ok("abe saale, gaali dene se pehle apni aukaat dekh, "
                         "bakchodi me tu mujhse jeetega? 😂", "gaali",
                         "private", roast_back=True) is True)
    check("v2656 canned roast no announcement",
          not any("roast sun" in ln or "band bajati" in ln
                  for ln in B.CHAT_ROAST_BACK), str(B.CHAT_ROAST_BACK))
    check("v2656 roast prompt bans announcement",
          "ANNOUNCEMENT KABHI MAT KARO" in B._roast_back_context("Ravi"))
    # (c) explicit crude -> savage roast deflect, explicit wapas nahi
    check("v2656 explicit deflects savage",
          all(B.is_gaali_text(ln) for ln in B.EXPLICIT_DEFLECTS)
          and not any(B.is_explicit_text(ln) for ln in B.EXPLICIT_DEFLECTS),
          str(B.EXPLICIT_DEFLECTS))
    check("v2656 hindi crude explicit detected",
          B.is_explicit_text("chut degi?") is True)
    _saved_ai56 = B.DATA["toggles"].get("ai", True)
    _saved_dbg56 = B.DATA["toggles"].get("debug_errors", False)
    _saved_key56 = os.environ.get("OPENROUTER_API_KEY")
    _saved_groq56 = os.environ.get("GROQ_API_KEY")
    _saved_mistral56 = os.environ.get("MISTRAL_API_KEY")
    _real_post56 = B._ai_post
    B.DATA["toggles"]["ai"] = True
    B.DATA["toggles"]["debug_errors"] = False
    try:
        _r56x = await B.chat_reply_ai("chut degi?", "Ravi", chat_id=9256,
                                      user_id=9256, chat_type="private")
        check("v2656 crude line savage deflect",
              _r56x in [B._strip_chat_punctuation(x)
                        for x in B.EXPLICIT_DEFLECTS], _r56x)
        # (d) chain expanded: muse-ember in, saare live free models in
        check("v2656 chain expanded muse-ember",
              "meta/muse-ember-1.1:free" not in B.AI_MODELS  # v2.6.99: 404 dead
              and "z-ai/glm-5.3:free" in B.AI_MODELS
              and B.AI_MODELS[-1] == "openrouter/free"
              and len(B.AI_MODELS) == len(set(B.AI_MODELS)))
        # (e) total failure -> in-character canned, raw error kabhi nahi
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test56"
        os.environ["GROQ_API_KEY"] = "gsk_test56"
        os.environ["MISTRAL_API_KEY"] = "mstrl_test56"
        B._AI_LAST_429.clear()

        def _fail56(provider, model, messages):
            B._AI_LAST_POST_ERROR = "429 (free limit)"
            return None

        B._ai_post = _fail56
        _r56o = await B.chat_reply_ai("hello", "Sanji", chat_id=9257,
                                      user_id=B.OWNER_ID,
                                      chat_type="private")
        _r56u = await B.chat_reply_ai("hello", "Ravi", chat_id=9258,
                                      user_id=9258, chat_type="private")
        check("v2656 total failure canned no raw error",
              "AI error" not in _r56o and "AI error" not in _r56u
              and bool(_r56o) and bool(_r56u), str((_r56o, _r56u)))
        # error turn history me nahi gaya
        _hist56 = B.DATA.get("history", {}).get("9257", [])
        check("v2656 error turn not in history",
              not any((t.get("t") or "").startswith("⚠️ AI error")
                      for t in _hist56), str(_hist56))
        # (f) continuity: har provider ko ek jaisa messages payload
        B.DATA["history"]["9259"] = [
            {"u": "Ravi", "uid": 9259, "t": "hello", "c": 0, "ts": 1},
            {"u": "Chulbuli", "uid": 0, "t": "hieee hero, kya haal hai",
             "c": 1, "ts": 2},
            {"u": "Ravi", "uid": 9259, "t": "kya kar rahi hai", "c": 0,
             "ts": 3},
            {"u": "Chulbuli", "uid": 0, "t": "chai pee rahi thi, tu bata",
             "c": 1, "ts": 4},
        ]
        _seen56 = []

        def _cap56(provider, model, messages):
            _seen56.append((provider, [dict(m) for m in messages]))
            return None

        B._ai_post = _cap56
        B._AI_LAST_429.clear()
        await B.ai_chat_reply("ha", "Ravi", chat_id=9259, user_id=9259,
                              chat_type="private")
        _provs56 = {p for p, _ in _seen56}
        _payloads56 = {json.dumps(m, sort_keys=True) for _, m in _seen56}
        _sys56 = _seen56[0][1][0]["content"] if _seen56 else ""
        check("v2656 identical payload every provider",
              len(_provs56) >= 3 and len(_payloads56) == 1,
              str((_provs56, len(_payloads56))))
        check("v2656 payload character card + last replies",
              "CHARACTER CARD" in _sys56
              and "MERI AAKHRI LINES" in _sys56
              and "chai pee rahi thi, tu bata" in _sys56
              and "repeat mat karo" in _sys56, _sys56[-400:])
        # (g) _ai_post: 404 cooldown + mistral transient retry + status
        import urllib.request as _ur56
        import urllib.error as _ue56
        _real_uo56 = _ur56.urlopen
        B._ai_post = _real_post56
        B._AI_LAST_429.clear()

        def _raise404(req, timeout=None):
            raise _ue56.HTTPError(req.full_url, 404, "Not Found", None,
                                  io.BytesIO(b'{"error":{"message":'
                                             b'"model not found"}}'))

        _ur56.urlopen = _raise404
        try:
            _r404 = B._ai_post("openrouter", "meta/muse-ember-1.1:free",
                               [{"role": "user", "content": "hi"}])
        finally:
            _ur56.urlopen = _real_uo56
        check("v2656 404 cooldown + status parsed",
              _r404 is None
              and "meta/muse-ember-1.1:free" in B._AI_LAST_429
              and "404" in B._AI_LAST_POST_ERROR, B._AI_LAST_POST_ERROR)
        _calls_m56 = []

        class _Resp56:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {
                    "content": "abe saale, muh tod jawab le 😂"}}]}).encode()

        def _mistral_flaky(req, timeout=None):
            _calls_m56.append(1)
            if len(_calls_m56) == 1:
                raise _ue56.HTTPError(req.full_url, 503, "Unavailable",
                                      None, io.BytesIO(b"{}"))
            return _Resp56()

        _ur56.urlopen = _mistral_flaky
        try:
            _rm56 = B._ai_post("mistral", "mistral-small-latest",
                               [{"role": "user", "content": "hi"}])
        finally:
            _ur56.urlopen = _real_uo56
        check("v2656 mistral transient retry succeeds",
              _rm56 == "abe saale, muh tod jawab le 😂"
              and len(_calls_m56) == 2, str((_rm56, len(_calls_m56))))
        # mistral 400: generic "error" nahi, asli status + wajah
        def _raise400(req, timeout=None):
            raise _ue56.HTTPError(
                req.full_url, 400, "Bad Request", None,
                io.BytesIO(b'{"error":{"message":"bad model"}}'))

        _ur56.urlopen = _raise400
        try:
            _r400 = B._ai_post("mistral", "mistral-small-latest",
                               [{"role": "user", "content": "hi"}])
        finally:
            _ur56.urlopen = _real_uo56
        check("v2656 mistral error status not generic",
              _r400 is None and B._AI_LAST_POST_ERROR.startswith("400")
              and "bad model" in B._AI_LAST_POST_ERROR,
              B._AI_LAST_POST_ERROR)
        B._AI_LAST_429.clear()
    finally:
        B._ai_post = _real_post56
        B.DATA["toggles"]["ai"] = _saved_ai56
        B.DATA["toggles"]["debug_errors"] = _saved_dbg56
        for _k56, _v56 in (("OPENROUTER_API_KEY", _saved_key56),
                           ("GROQ_API_KEY", _saved_groq56),
                           ("MISTRAL_API_KEY", _saved_mistral56)):
            if _v56 is None:
                os.environ.pop(_k56, None)
            else:
                os.environ[_k56] = _v56



    # ---- v2.6.57: "roast" shabd ban + Owner Panel Logs + AI diagnosis
    # (Sanji live: "sirf gali do or rost kro, ye mat bolo rost" +
    # "sari AIs me se koi reply nahi de rahi, Owner panel me logs
    # button do"). Railway logs: Mistral 402, OpenRouter daily 429,
    # Groq TPM, allam 400, muse-ember/openrouter-free empty. ----
    # (a) gate: roast/rost/रोस्ट reject, saaf gaali pass, unrelated pass
    check("v2657 roast word gate rejects",
          B._ai_reply_ok("abe saale, agli baar roast khayega 😏", "gaali",
                         "private", roast_back=True) is False
          and B._ai_reply_ok("teri gaali se tez mera Roast hai", "gaali",
                             "private", roast_back=True) is False
          and B._ai_reply_ok("abe chutiye, rost kar dungi teri", "gaali",
                             "private", roast_back=True) is False
          and B._ai_reply_ok("abe saale, रोस्ट खाएगा तू", "gaali",
                             "private", roast_back=True) is False
          and B._ai_reply_ok("haha roast battle khelein kya", "hello",
                             "private") is False)
    check("v2657 clean gaali passes gate",
          B._ai_reply_ok("abe saale, gaali deke hero ban raha hai? "
                         "pehle shakal dekh apni 😂", "gaali",
                         "private", roast_back=True) is True
          and B._has_roast_word("broasted chicken khaya") is False)
    # (b) canned chat pools me roast shabd nahi
    _pools57 = (B.CHAT_GREET + B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_LOVE
                + B.CHAT_ANGRY + B.CHAT_ROAST_BACK + B.CHAT_REAL
                + B.CHAT_CREATOR + B.CHAT_CONTINUE + B.EXPLICIT_DEFLECTS
                + B.AUTOENGAGE_FUN + B.AUTOENGAGE_GAME
                + B.AUTOENGAGE_FLIRTY
                + [c.get("text", "") for c in B.CHALLENGES]
                + [c.get("tease", "") for c in B.CHALLENGES])
    check("v2657 canned pools roast-word free",
          not any(B._has_roast_word(ln) for ln in _pools57),
          str([ln for ln in _pools57 if B._has_roast_word(ln)]))
    check("v2657 prompt bans roast word",
          "'roast' shabd apne jawab me" in B.AI_SYSTEM
          and "'ROAST' SHABD JAWAB ME KABHI MAT BOLO"
          in B._roast_back_context("Ravi")
          and "'roast' shabd kabhi nahi" in B.CHARACTER_CARD)
    # (c) allam gaya, prompt trims
    check("v2657 allam removed + prompt trims",
          "allam-2-7b" not in B.AI_PROVIDERS["groq"]["models"]
          and B.AI_HISTORY_SEND_DM == 30
          and B.MEMORY_FACTS_SEND == 25
          and B.AI_PROMPT_MAX_CHARS == 20500)
    # (d) logs buffer + summary + panel button, owner-only
    _saved_buf57 = list(B._LOG_BUFFER)
    _saved_stats57 = {k: dict(v) for k, v in B._AI_STATS.items()}
    _saved_ok57 = dict(B._AI_LAST_OK)
    _saved_status57 = dict(B._AI_LAST_STATUS)
    _saved_prov57 = B.DATA.get("ai_provider", "openrouter")
    _saved_keys57 = dict(B.DATA.get("ai_keys") or {})
    _saved_env57 = {k: os.environ.get(k) for k in
                    ("OPENROUTER_API_KEY", "GROQ_API_KEY",
                     "MISTRAL_API_KEY", "GEMINI_API_KEY")}
    _real_post57 = B._ai_post
    try:
        B._LOG_BUFFER.clear()
        B._AI_STATS.clear()
        B._AI_LAST_STATUS.clear()
        B._AI_LAST_OK.update(provider="", model="", ts=0)
        B.log_event("test event ek")
        check("v2657 log buffer captures",
              any("test event ek" in e for e in B._LOG_BUFFER)
              and B._LOG_BUFFER.maxlen == 500)
        _lt57 = B._logs_text()
        check("v2657 logs summary no-ai-yet",
              "koi AI reply nahi aaya" in _lt57
              and "OpenRouter" in _lt57 and "Mistral" in _lt57
              and "test event ek" in _lt57
              and f"v{B.VERSION}" in _lt57, _lt57[:400])
        check("v2657 panel has logs button",
              "own:logs" in [b.callback_data
                             for row in B.owner_keyboard().inline_keyboard
                             for b in row])
        _own57 = FakeMessage("/owner", uid=B.OWNER_ID, name="Sanji",
                             chat_id=B.OWNER_ID)
        FakeMessage.edits.clear()
        await B.owner_callbacks(
            client, FakeCallbackQuery("own:logs", uid=B.OWNER_ID,
                                      name="Sanji", message=_own57))
        check("v2657 logs screen renders + refresh/back",
              FakeMessage.edits and "📜" in FakeMessage.edits[-1][1]
              and "own:logs" in [b.callback_data for row in
                                 FakeMessage.edits[-1][2]["reply_markup"]
                                 .inline_keyboard for b in row]
              and "own:back" in [b.callback_data for row in
                                 FakeMessage.edits[-1][2]["reply_markup"]
                                 .inline_keyboard for b in row],
              str(FakeMessage.edits[-1][1][:200]) if FakeMessage.edits else "")
        FakeMessage.edits.clear()
        _q57 = FakeCallbackQuery("own:logs", uid=424242, name="Outsider",
                                 message=_own57)
        await B.owner_callbacks(client, _q57)
        check("v2657 logs owner-only",
              not FakeMessage.edits and _q57.answers
              and "owner" in (_q57.answers[-1][0] or "").lower())
        # (e) AI success/fail/fallback buffer me + stats
        B.DATA["toggles"]["ai"] = True
        B.DATA["ai_keys"] = {}
        B.DATA["ai_provider"] = "openrouter"
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test57"
        os.environ["GROQ_API_KEY"] = "gsk_test57"
        os.environ.pop("MISTRAL_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)
        B._AI_LAST_429.clear()
        B._LOG_BUFFER.clear()

        def _ok57(provider, model, messages):
            return "hieee hero, kya haal hai"

        B._ai_post = _ok57
        _r57 = await B.ai_chat_reply("hello", "Ravi", chat_id=9257,
                                     user_id=9257, chat_type="private")
        check("v2657 ai ok logged + stat",
              _r57 == "hieee yaar kya haal hai"
              and any("AI ok openrouter/" in e for e in B._LOG_BUFFER)
              and B._AI_STATS["openrouter"]["ok"] == 1
              and B._AI_LAST_OK["provider"] == "openrouter"
              and "Aakhri AI reply" in B._logs_text(),
              str(list(B._LOG_BUFFER)))
        # selected provider fail -> dusra provider jawab de (fallthrough)
        B.DATA["ai_provider"] = "groq"
        B._LOG_BUFFER.clear()

        def _groq_fail57(provider, model, messages):
            if provider == "groq":
                B._AI_LAST_POST_ERROR = "429 (free limit / TPM)"
                return None
            return "openrouter se jawab aa gaya"

        B._ai_post = _groq_fail57
        _r57b = await B.ai_chat_reply("aur batao", "Ravi", chat_id=9258,
                                      user_id=9258, chat_type="private")
        check("v2657 selected provider fail falls through",
              _r57b == "openrouter se jawab aa gaya"
              and any("AI ok openrouter/" in e for e in B._LOG_BUFFER),
              str((_r57b, list(B._LOG_BUFFER))))
        # sab fail -> canned fallback log
        B._LOG_BUFFER.clear()

        def _allfail57(provider, model, messages):
            B._AI_LAST_POST_ERROR = "429 daily free limit khatam (kal reset)"
            return None

        B._ai_post = _allfail57
        _r57c = await B.ai_chat_reply("hello", "Ravi", chat_id=9259,
                                      user_id=9259, chat_type="private")
        check("v2657 total fail fallback logged",
              _r57c is None
              and any("AI sab fail — canned fallback" in e
                      for e in B._LOG_BUFFER),
              str(list(B._LOG_BUFFER)))
        # gaali mode trigger log (message text buffer me nahi)
        B._LOG_BUFFER.clear()
        _r57d = await B.ai_chat_reply("abe chutiye chup kar", "Ravi",
                                      chat_id=9260, user_id=9260,
                                      chat_type="private")
        check("v2657 gaali mode logged no msg text",
              any("gaali mode ON" in e for e in B._LOG_BUFFER)
              and not any("chup kar" in e for e in B._LOG_BUFFER),
              str(list(B._LOG_BUFFER)))
        # (f) _ai_post asli cooldowns: 402 / daily-429 / empty
        B._ai_post = _real_post57
        import urllib.error as _ue57
        _real_uo57 = urllib.request.urlopen
        B.DATA["ai_provider"] = "mistral"
        os.environ["MISTRAL_API_KEY"] = "mstrl_test57"
        B._AI_LAST_429.clear()
        B._LOG_BUFFER.clear()

        def _raise402(req, timeout=None):
            raise _ue57.HTTPError(
                req.full_url, 402, "Payment Required", None,
                io.BytesIO(b'{"error":{"message":"You need a '
                           b'subscription to access this API",'
                           b'"code":"billing_no_api_budget_configured"}}'))

        urllib.request.urlopen = _raise402
        try:
            _r402 = B._ai_post("mistral", "mistral-small-latest",
                               [{"role": "user", "content": "hi"}])
        finally:
            urllib.request.urlopen = _real_uo57
        check("v2657 mistral 402 long cooldown + clear error",
              _r402 is None
              and "402 (paid plan/budget nahi hai)"
              in B._AI_LAST_POST_ERROR
              and "free plan" not in B._AI_LAST_POST_ERROR
              and B._AI_LAST_429["mistral-small-latest"]
              > time.time() + 1500
              and B._AI_LAST_STATUS["mistral"][0]
              == B._AI_LAST_POST_ERROR
              and any("AI fail mistral/" in e for e in B._LOG_BUFFER),
              B._AI_LAST_POST_ERROR)
        B._AI_LAST_429.clear()

        def _raise_daily(req, timeout=None):
            raise _ue57.HTTPError(
                req.full_url, 429, "Too Many", None,
                io.BytesIO(b'{"error":{"message":"Rate limit exceeded: '
                           b'free-models-per-day"}}'))

        urllib.request.urlopen = _raise_daily
        try:
            _rd57 = B._ai_post("openrouter", "google/gemma-4-31b-it:free",
                               [{"role": "user", "content": "hi"}])
        finally:
            urllib.request.urlopen = _real_uo57
        check("v2657 openrouter daily 429 long cooldown",
              _rd57 is None
              and "daily free limit" in B._AI_LAST_POST_ERROR
              and B._AI_LAST_429["google/gemma-4-31b-it:free"]
              > time.time() + 1500, B._AI_LAST_POST_ERROR)
        B._AI_LAST_429.clear()

        class _EmptyResp57:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {
                    "content": ""}}]}).encode()

        urllib.request.urlopen = lambda req, timeout=None: _EmptyResp57()
        try:
            _re57 = B._ai_post("openrouter", "meta/muse-ember-1.1:free",
                               [{"role": "user", "content": "hi"}])
        finally:
            urllib.request.urlopen = _real_uo57
        check("v2657 empty reply cooldown",
              _re57 is None and B._AI_LAST_POST_ERROR == "empty reply"
              and B._AI_LAST_429["meta/muse-ember-1.1:free"]
              > time.time() + 200
              and B._AI_LAST_STATUS["openrouter"][0] == "empty reply")
        B._AI_LAST_429.clear()
    finally:
        B._ai_post = _real_post57
        B._LOG_BUFFER.clear()
        B._LOG_BUFFER.extend(_saved_buf57)
        B._AI_STATS.clear()
        B._AI_STATS.update(_saved_stats57)
        B._AI_LAST_OK.update(_saved_ok57)
        B._AI_LAST_STATUS.clear()
        B._AI_LAST_STATUS.update(_saved_status57)
        B.DATA["ai_provider"] = _saved_prov57
        B.DATA["ai_keys"] = _saved_keys57
        for _k57, _v57 in _saved_env57.items():
            if _v57 is None:
                os.environ.pop(_k57, None)
            else:
                os.environ[_k57] = _v57

    # ---- v2.6.58: Gemini AQ. auth-key support (Sanji ne nayi AQ. key
    # banayi; 2026-05-28 ke baad AI Studio keys AQ.-prefix hain, purani
    # AIza thi). Native generateContent + x-goog-api-key, normal chain
    # me Gemini pehle, roast me sabse aakhir me. Mock HTTP, asli key
    # kabhi nahi. ----
    _saved_prov58 = B.DATA.get("ai_provider")
    _saved_model58 = B.DATA.get("ai_model")
    _saved_keys58 = dict(B.DATA.get("ai_keys") or {})
    _saved_env58 = {k: os.environ.get(k) for k in
                    ("OPENROUTER_API_KEY", "GROQ_API_KEY",
                     "MISTRAL_API_KEY", "GEMINI_API_KEY")}
    try:
        # (a) key format: AQ. + AIza dono accepted, galat format rejected
        B.DATA["ai_keys"] = {}
        os.environ["GEMINI_API_KEY"] = "AQ.testauthkey58"
        check("v2658 AQ. env key accepted",
              B._ai_key_for("gemini") == "AQ.testauthkey58"
              and "set" in B._ai_key_masked("gemini")
              and "AQ.testauthkey58" not in B._ai_key_masked("gemini"))
        os.environ["GEMINI_API_KEY"] = "AIzaTestOldKey58"
        check("v2658 AIza env key accepted",
              B._ai_key_for("gemini") == "AIzaTestOldKey58")
        os.environ["GEMINI_API_KEY"] = "sk-or-wrongprovider58"
        check("v2658 wrong-format gemini key ignored",
              B._ai_key_for("gemini") == ""
              and B._ai_key_format_ok("gemini", "AQ.x") is True
              and B._ai_key_format_ok("gemini", "AIzaX") is True
              and B._ai_key_format_ok("gemini", "gsk_x") is False
              and B._ai_key_format_ok("openrouter", "sk-or-x") is True
              and B._ai_key_format_ok("mistral", "anything58") is True)
        B.DATA["ai_keys"] = {"gemini": "AQ.panelkey58"}
        os.environ.pop("GEMINI_API_KEY", None)
        check("v2658 AQ. panel key accepted",
              B._ai_key_for("gemini") == "AQ.panelkey58"
              and "panel" in B._ai_key_masked("gemini"))
        # (b) native request shape: URL, header, systemInstruction, roles
        _cap58 = {}
        def _cap_gemini58(req, timeout=None):
            _cap58["url"] = req.full_url
            _cap58["headers"] = {k.lower(): v for k, v in req.headers.items()}
            _cap58["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeResp({"candidates": [{"content": {"parts": [
                {"text": "hieee hero, "}, {"text": "kya scene hai"}]}}]})
        _real_urlopen58 = urllib.request.urlopen
        urllib.request.urlopen = _cap_gemini58
        try:
            _out58 = B._ai_post("gemini", "gemini-3.8-flash", [
                {"role": "system", "content": "SYS-PROMPT-58"},
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "hieee"},
                {"role": "assistant", "content": "kaisa hai"},
                {"role": "user", "content": "thik hu, tu bata"}])
        finally:
            urllib.request.urlopen = _real_urlopen58
        _b58 = _cap58.get("body") or {}
        check("v2658 native gemini request shape",
              _out58 == "hieee hero, kya scene hai"
              and _cap58["url"] == ("https://generativelanguage.googleapis.com"
                                    "/v1beta/models/gemini-3.8-flash"
                                    ":generateContent")
              and _cap58["headers"].get("x-goog-api-key") == "AQ.panelkey58"
              and "authorization" not in _cap58["headers"]
              and _b58.get("systemInstruction", {}).get("parts", [{}])[0]
                  .get("text") == "SYS-PROMPT-58"
              and [c["role"] for c in _b58["contents"]]
                  == ["user", "model", "user"]
              and _b58["contents"][1]["parts"][0]["text"]
                  == "hieee\nkaisa hai"
              and _b58["generationConfig"]["maxOutputTokens"] == 600
              and _b58["generationConfig"]["temperature"] == 0.7,
              str((_cap58.get("url"), _b58))[:300])
        # (c) blocked/empty candidate -> empty reply + cooldown
        def _blocked58(req, timeout=None):
            return _FakeResp({"promptFeedback": {"blockReason": "SAFETY"}})
        urllib.request.urlopen = _blocked58
        B._AI_LAST_429.clear()
        try:
            _out58b = B._ai_post("gemini", "gemini-3.6-flash",
                                 [{"role": "user", "content": "gaali"}])
        finally:
            urllib.request.urlopen = _real_urlopen58
        check("v2658 blocked candidate empty + cooldown",
              _out58b is None
              and B._AI_LAST_POST_ERROR == "empty reply"
              and B._AI_LAST_429["gemini-3.6-flash"] > time.time() + 200
              and B._AI_LAST_STATUS["gemini"][0] == "empty reply")
        B._AI_LAST_429.clear()
        # (d) error status logging: 429 quota + 400 invalid key
        import urllib.error as _ue58
        def _err58(code, payload):
            def _raise(req, timeout=None):
                raise _ue58.HTTPError(req.full_url, code, "err", {},
                                      io.BytesIO(json.dumps(payload)
                                                 .encode()))
            return _raise
        urllib.request.urlopen = _err58(429, {"error": {
            "code": 429, "message": "Quota exceeded for requests per day",
            "status": "RESOURCE_EXHAUSTED"}})
        try:
            _out58c = B._ai_post("gemini", "gemini-3.8-flash",
                                 [{"role": "user", "content": "hi"}])
        finally:
            urllib.request.urlopen = _real_urlopen58
        check("v2658 gemini 429 daily quota cooldown + status",
              _out58c is None
              and "daily" in B._AI_LAST_POST_ERROR
              and B._AI_LAST_429["gemini-3.8-flash"] > time.time() + 1000
              and "429" in B._AI_LAST_STATUS["gemini"][0])
        B._AI_LAST_429.clear()
        urllib.request.urlopen = _err58(400, {"error": {
            "code": 400, "message": "API key not valid",
            "status": "INVALID_ARGUMENT"}})
        try:
            _out58d = B._ai_post("gemini", "gemini-3.8-flash",
                                 [{"role": "user", "content": "hi"}])
        finally:
            urllib.request.urlopen = _real_urlopen58
        check("v2658 gemini 400 error logged with message",
              _out58d is None
              and B._AI_LAST_POST_ERROR.startswith("400")
              and "API key not valid" in B._AI_LAST_POST_ERROR
              and any("AI fail gemini/gemini-3.8-flash" in e
                      for e in B._LOG_BUFFER))
        # (e) chain order: normal gemini pehle, roast me gemini aakhir me,
        #     selected provider respected
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test58"
        os.environ["GROQ_API_KEY"] = "gsk_test58"
        os.environ["MISTRAL_API_KEY"] = "mstrl_test58"
        B.DATA["ai_keys"] = {}
        os.environ["GEMINI_API_KEY"] = "AQ.testauthkey58"
        B.DATA["ai_provider"] = "gemini"
        B.DATA["ai_model"] = "auto"
        _chain_n58 = B._ai_chain(roast_back=False)
        _chain_r58 = B._ai_chain(roast_back=True)
        check("v2658 normal chain gemini first",
              B.AI_PROVIDER_ORDER == ["gemini", "openrouter", "groq",
                                      "mistral"]
              and _chain_n58[0] == ("gemini", "gemini-3.5-flash-lite")
              and _chain_n58[1] == ("gemini", "gemini-3.1-flash-lite")
              and [p for p, _m in _chain_n58].index("openrouter")
                  > [p for p, _m in _chain_n58].index("gemini"))
        check("v2658 roast chain permissive first, gemini last",
              _chain_r58[:3] == [("mistral", "mistral-small-latest"),
                                 ("groq", "qwen/qwen3.8-27b"),
                                 ("openrouter", "z-ai/glm-5.3:free")]
              and all(p == "gemini" for p, _m in _chain_r58[-6:])
              and sorted(_chain_r58) == sorted(_chain_n58)
              and len(_chain_r58) == len(set(_chain_r58)),
              str(_chain_r58[:4] + _chain_r58[-2:]))
        B.DATA["ai_provider"] = "groq"
        # v2.6.99: Gemini key hai to normal chain me Gemini pehle,
        # selected (groq) uske baad — live logs me openrouter selected
        # hone se mare model pehle try ho rahe the.
        check("v2658 selected provider still first",
              B.ai_provider_order()[0] == "gemini"
              and B.ai_provider_order()[1] == "groq"
              and B._ai_chain(roast_back=False)[0][0] == "gemini")
        B.DATA["ai_provider"] = "gemini"
        # (f) logs summary me gemini status + panel key flow AQ. accepted
        _lt58 = B._logs_text()
        check("v2658 logs summary shows gemini",
              "Gemini:" in _lt58 and "selected: Gemini" in _lt58)
        B.OWNER_PENDING[B.OWNER_ID] = "key"
        FakeMessage.outbox.clear()
        await B.handle_owner_pending(FakeMessage(
            "AQ.panelsetkey58", uid=B.OWNER_ID, name="Sanji",
            chat_id=B.OWNER_ID))
        check("v2658 panel key flow accepts AQ.",
              B.DATA.get("ai_keys", {}).get("gemini") == "AQ.panelsetkey58"
              and B._ai_key_for("gemini") == "AQ.panelsetkey58"
              and any("save ho gayi" in t and "AQ.panelsetkey58" not in t
                      for _, t in FakeMessage.outbox))
        B.OWNER_PENDING[B.OWNER_ID] = "key"
        FakeMessage.outbox.clear()
        await B.handle_owner_pending(FakeMessage(
            "gsk_wrongkeyforgemini58", uid=B.OWNER_ID, name="Sanji",
            chat_id=B.OWNER_ID))
        check("v2658 panel wrong-format key warns",
              any("nahi lag rahi" in t for _, t in FakeMessage.outbox)
              and B._ai_key_for("gemini") == "AQ.testauthkey58")
    finally:
        B.DATA["ai_provider"] = _saved_prov58
        B.DATA["ai_model"] = _saved_model58
        B.DATA["ai_keys"] = _saved_keys58
        for _k58, _v58 in _saved_env58.items():
            if _v58 is None:
                os.environ.pop(_k58, None)
            else:
                os.environ[_k58] = _v58
        B._AI_LAST_429.clear()

    # ---- v2.6.59: Gemini 2.5 family naye users ke liye band (live
    # logs 2026-12-15 16:30 IST: gemini-2.5-flash-lite pehli call pe
    # 404 "no longer available to new users"). 2.5 models list se
    # hate, cheapest-first current list, 404 pe 1-ghanta cooldown +
    # isi request me turant agla model (fallthrough). ----
    _gem59 = B.AI_PROVIDERS["gemini"]["models"]
    check("v2659 gemini models cheapest-first, no 2.5, no pro",
          _gem59 == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                     "gemini-3.6-flash", "gemini-3-flash-preview",
                     "gemini-3.8-flash", "gemini-4-hydrogen"]
          and not any(m.startswith("gemini-2.5") for m in _gem59)
          and not any("pro" in m for m in _gem59), str(_gem59))
    _saved_prov59 = B.DATA.get("ai_provider")
    _saved_model59 = B.DATA.get("ai_model")
    _saved_keys59 = dict(B.DATA.get("ai_keys") or {})
    _saved_env59 = {k: os.environ.get(k) for k in
                    ("OPENROUTER_API_KEY", "GROQ_API_KEY",
                     "MISTRAL_API_KEY", "GEMINI_API_KEY")}
    try:
        B.DATA["ai_provider"] = "gemini"
        B.DATA["ai_model"] = "auto"
        B.DATA["ai_keys"] = {}
        for _k59 in ("OPENROUTER_API_KEY", "GROQ_API_KEY",
                     "MISTRAL_API_KEY"):
            os.environ.pop(_k59, None)
        os.environ["GEMINI_API_KEY"] = "AQ.testauthkey59"
        B._AI_LAST_429.clear()
        _attempts59 = []
        import urllib.error as _ue59
        def _gemini_404_then_ok59(req, timeout=None):
            _attempts59.append(req.full_url)
            if "gemini-3.5-flash-lite" in req.full_url:
                raise _ue59.HTTPError(
                    req.full_url, 404, "Not Found", {},
                    io.BytesIO(json.dumps({"error": {
                        "code": 404,
                        "message": "This model is no longer available "
                                   "to new users",
                        "status": "NOT_FOUND"}}).encode()))
            return _FakeResp({"candidates": [{"content": {"parts": [
                {"text": "hieee hero, kya scene hai"}]}}]})
        _real_urlopen59 = urllib.request.urlopen
        urllib.request.urlopen = _gemini_404_then_ok59
        try:
            _r59 = await B.ai_chat_reply("aur batao kya chal raha hai",
                                         "Tester", chat_id=-100359,
                                         user_id=111)
        finally:
            urllib.request.urlopen = _real_urlopen59
        check("v2659 404 fallthrough same request, next model replies",
              _r59 is not None and "kya scene hai" in _r59
              and len(_attempts59) == 2
              and "gemini-3.5-flash-lite" in _attempts59[0]
              and "gemini-3.1-flash-lite" in _attempts59[1],
              str((_r59, _attempts59)))
        check("v2659 404 cooldown 1 hour",
              B._AI_LAST_429.get("gemini-3.5-flash-lite", 0)
              > time.time() + 3000,
              str(B._AI_LAST_429.get("gemini-3.5-flash-lite")))
        # dusra message: mare model pe call hi nahi jayegi (cooldown
        # skip), seedha agla model try hoga
        _attempts59.clear()
        urllib.request.urlopen = _gemini_404_then_ok59
        try:
            _r59b = await B.ai_chat_reply("aur batao kya chal raha hai",
                                          "Tester", chat_id=-100359,
                                          user_id=111)
        finally:
            urllib.request.urlopen = _real_urlopen59
        check("v2659 cooled-down 404 model skipped next message",
              _r59b is not None and "kya scene hai" in _r59b
              and len(_attempts59) == 1
              and "gemini-3.1-flash-lite" in _attempts59[0],
              str((_r59b, _attempts59)))
    finally:
        B.DATA["ai_provider"] = _saved_prov59
        B.DATA["ai_model"] = _saved_model59
        B.DATA["ai_keys"] = _saved_keys59
        for _k59, _v59 in _saved_env59.items():
            if _v59 is None:
                os.environ.pop(_k59, None)
            else:
                os.environ[_k59] = _v59
        B._AI_LAST_429.clear()


    # ---- v2.6.60: DM invite + per-user cross-context memory (Sanji) ----
    _saved_tg60 = dict(B.DATA.get("toggles", {}))
    try:
        B.DATA.setdefault("toggles", {})["dm_invite"] = True
        # group exchanges per-user store + persisted shape
        _u60 = 660001
        B.DATA["memory"].pop(str(_u60), None)
        B.record_exchange(-100660, _u60, "Rahul", "cricket match dekha kal",
                          "haan yaar kya match tha", chat_title="Dost Log")
        B.record_exchange(-100660, _u60, "Rahul", "mera favourite player kohli hai",
                          "kohli to king hai", chat_title="Dost Log")
        _m60 = B.DATA["memory"][str(_u60)]
        check("v2660 group exchanges stored per user",
              len(_m60.get("group_exchanges", [])) == 2
              and _m60["group_exchanges"][0]["g"] == "Dost Log"
              and _m60["last_group_title"] == "Dost Log"
              and _m60["last_group_id"] == -100660, str(_m60)[:200])
        # cap 20
        for _i60 in range(65):
            B.record_exchange(-100660, _u60, "Rahul", f"baat number {_i60}",
                              "acha ji", chat_title="Dost Log")
        check("v2665 group exchanges cap 60",
              len(B.DATA["memory"][str(_u60)]["group_exchanges"]) == 60)
        # DM prompt block: group context yaad
        _blk60 = B._cross_context_block(_u60, "private", "Rahul")
        check("v2660 DM context has group baatein",
              "Dost Log" in _blk60 and "baat number 64" in _blk60
              and "CROSS-CONTEXT" in _blk60, _blk60[:200])
        # v2.6.61: DM exchanges store + group block me DM baatein bhi
        B.record_exchange(_u60, _u60, "Rahul", "ye meri DM wali baat hai",
                          "samajh gayi")
        check("v2661 dm exchanges stored per user",
              len(B.DATA["memory"][str(_u60)].get("dm_exchanges", [])) == 1
              and B.DATA["memory"][str(_u60)]["dm_exchanges"][0]["u"]
              == "ye meri DM wali baat hai")
        for _i61x in range(65):
            B.record_exchange(_u60, _u60, "Rahul", f"dm baat {_i61x}", "acha")
        check("v2665 dm exchanges cap 60",
              len(B.DATA["memory"][str(_u60)].get("dm_exchanges", [])) == 60)
        _gblk60 = B._cross_context_block(_u60, "group", "Rahul")
        check("v2661 group context has DM baatein",
              "CROSS-CONTEXT" in _gblk60 and "dm baat 64" in _gblk60,
              _gblk60[:200])
        check("v2660 last_dm_ts recorded",
              B.DATA["memory"][str(_u60)].get("last_dm_ts", 0) > 0)
        # invite threshold: target 10-15, pehle nahi, threshold pe haan
        _u61 = 660002
        B.DATA["memory"].pop(str(_u61), None)
        _tgt61 = B._dm_invite_target(_u61)
        check("v2660 invite target 10-15", 10 <= _tgt61 <= 15, str(_tgt61))
        _inv61 = False
        for _i61 in range(_tgt61 - 1):
            _r61, _inv61 = B._maybe_dm_invite(_u61, "acha ji bol na")
        check("v2660 invite not before threshold", not _inv61)
        _r61, _inv61 = B._maybe_dm_invite(_u61, "acha ji bol na")
        check("v2661 invite at threshold, text line only",
              _inv61 and _r61.startswith("acha ji bol na")
              and any(ln in _r61 for ln in B.DM_INVITE_LINES)
              and "start=group" not in _r61, _r61)
        check("v2661 no invite button/deep-link machinery",
              not hasattr(B, "dm_invite_keyboard")
              and not hasattr(B, "_PENDING_DM_INVITE"))
        check("v2661 invite lines 10+ varied, no roast word",
              len(B.DM_INVITE_LINES) >= 10
              and not any(B._has_roast_word(ln) for ln in B.DM_INVITE_LINES))
        # 30-min min gap: turant threshold phir aaye to invite nahi
        B.DATA["memory"][str(_u61)]["group_chat_count"] = _tgt61 - 1
        _r61b, _inv61b = B._maybe_dm_invite(_u61, "aur bata")
        check("v2661 invite 30-min min gap", not _inv61b)
        # gap beetne ke baad agli threshold cycle pe phir invite
        B.DATA["memory"][str(_u61)]["last_dm_invite_ts"] = \
            int(time.time()) - 31 * 60
        B.DATA["memory"][str(_u61)]["group_chat_count"] = _tgt61 - 1
        _r61c, _inv61c = B._maybe_dm_invite(_u61, "aur bata")
        check("v2661 invite repeats after next cycle + gap", _inv61c)
        # v2.7.0 (Sanji): jo DM pehle se start kar chuka hai use
        # group me DM invite KABHI nahi (v2.6.61 wala ulta rule band)
        _u62 = 660003
        B.DATA["memory"].pop(str(_u62), None)
        _m62 = B.get_memory(_u62)
        _m62["last_dm_ts"] = int(time.time()) - 3600
        _m62["group_chat_count"] = B._dm_invite_target(_u62) - 1
        _r62, _inv62 = B._maybe_dm_invite(_u62, "bol na")
        check("v270 DM-started user ko invite nahi",
              not _inv62 and "dm me" not in _r62.lower(), _r62)
        # v2.7.0: owner bhi DM-started hai to use bhi invite nahi
        _mown = B.get_memory(B.OWNER_ID)
        _saved_own_count = _mown.get("group_chat_count", 0)
        _saved_own_invite = _mown.get("last_dm_invite_ts", 0)
        _own_rec = B.get_user(B.OWNER_ID)
        _saved_own_dm = _own_rec.get("dm", False)
        _own_rec["dm"] = True
        _mown["group_chat_count"] = B._dm_invite_target(B.OWNER_ID) - 1
        _mown["last_dm_invite_ts"] = 0
        _rown, _invown = B._maybe_dm_invite(B.OWNER_ID, "bol")
        _mown["group_chat_count"] = _saved_own_count
        _mown["last_dm_invite_ts"] = _saved_own_invite
        _own_rec["dm"] = _saved_own_dm
        check("v270 owner DM-started ko bhi invite nahi", not _invown)
        # toggle OFF disables
        B.DATA["toggles"]["dm_invite"] = False
        _u63 = 660004
        B.DATA["memory"].pop(str(_u63), None)
        B.get_memory(_u63)["group_chat_count"] = 99
        _r63, _inv63 = B._maybe_dm_invite(_u63, "bol na")
        check("v2660 toggle OFF disables invite", not _inv63)
        B.DATA["toggles"]["dm_invite"] = True
        # gaali ke beech invite nahi, count bhi nahi
        _u64 = 660005
        B.DATA["memory"].pop(str(_u64), None)
        _r64, _inv64 = B._maybe_dm_invite(_u64, "jawab", abusive=True)
        check("v2660 no invite/count during gaali",
              not _inv64
              and (B.DATA["memory"].get(str(_u64)) or {}).get("group_chat_count", 0) == 0)
        # start=group greeting references group
        _gr60 = B._group_arrival_greeting(_u60, "Rahul")
        check("v2660 arrival greeting references group",
              "Dost Log" in _gr60 and "adhuri" in _gr60, _gr60)
        # export/import keeps new fields
        _exp60 = B._do_export()
        _obj60 = json.loads(open(_exp60["file"], encoding="utf-8").read()) \
            if _exp60.get("file") else None
        if _obj60 is None:
            _obj60 = json.loads(json.dumps(B.DATA))
        check("v2660 export keeps group_exchanges",
              len(_obj60["memory"][str(_u60)].get("group_exchanges", [])) == 60
              and len(_obj60["memory"][str(_u60)].get("dm_exchanges", [])) == 60)
        _saved_data60 = json.loads(json.dumps(B.DATA))
        try:
            B._import_apply(_obj60)
            check("v2660 import keeps exchanges + dm_invite toggle",
                  len(B.DATA["memory"][str(_u60)].get("group_exchanges", [])) == 60
                  and len(B.DATA["memory"][str(_u60)].get("dm_exchanges", [])) == 60
                  and B.DATA["toggles"].get("dm_invite") is True)
        finally:
            B.DATA.clear()
            B.DATA.update(_saved_data60)
            B.save_data()
    finally:
        B.DATA["toggles"] = _saved_tg60


    # ---- v2.6.62: bet luck (Owner Panel) + deleted-group tombstones ----
    _saved_luck62 = B.DATA.get("bet_luck", 0)
    _saved_chats62 = json.loads(json.dumps(B.DATA.get("chats", {})))
    _saved_del62 = list(B.DATA.get("deleted_group_ids", []))
    try:
        # luck basics: default/clamp/chance math
        B.DATA["bet_luck"] = 0
        check("v2662 luck default 0 normal odds",
              B.bet_luck() == 0 and B._luck_chance(0.5) == 0.5
              and abs(B._slot_win_chance(0) - 96 / 216) < 1e-9)
        check("v2662 luck +10 = 10% zyada chance",
              abs(B._luck_chance(0.5, 10) - 0.6) < 1e-9
              and abs(B._slot_win_chance(10) - (96 / 216 + 0.10)) < 1e-9
              and abs(B._luck_chance(0.5, -10) - 0.4) < 1e-9)
        check("v2662 luck clamp -50..+50",
              B.set_bet_luck(999) == 50 and B.set_bet_luck(-999) == -50
              and B._luck_chance(0.99, 50) == 0.99
              and B._luck_chance(0.01, -50) == 0.01)
        B.set_bet_luck(0)
        # panel screen + buttons
        _luck_txt = B._bet_luck_text()
        _luck_cbs = _cbs_of(B._bet_luck_keyboard())
        check("v2662 luck panel screen hinglish + buttons",
              "Bet Luck" in _luck_txt and "+10" in _luck_txt
              and "10% zyada" in _luck_txt and "Duel" in _luck_txt
              and {"own:luck:-10", "own:luck:-5", "own:luck:5",
                   "own:luck:10", "own:luck:reset", "own:back"} <= set(_luck_cbs)
              and "own:betluck" in _cbs_of(B.owner_keyboard()))
        _own62_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                                 chat_id=B.OWNER_ID, ctype="private")
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:luck:10", uid=999, name="Stranger", message=_own62_msg))
        check("v2662 luck adjust owner-only", B.bet_luck() == 0)
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:betluck", uid=B.OWNER_ID, name="Sanji", message=_own62_msg))
        check("v2662 luck screen renders via panel",
              "Bet Luck" in FakeMessage.edits[-1][1])
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:luck:10", uid=B.OWNER_ID, name="Sanji", message=_own62_msg))
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:luck:10", uid=B.OWNER_ID, name="Sanji", message=_own62_msg))
        check("v2662 luck adjust buttons + persisted",
              B.bet_luck() == 20 and B.DATA["bet_luck"] == 20
              and "+20" in FakeMessage.edits[-1][1])
        for _ in range(10):
            await B.owner_callbacks(client, FakeCallbackQuery(
                "own:luck:10", uid=B.OWNER_ID, name="Sanji",
                message=_own62_msg))
        check("v2662 luck buttons clamp at +50", B.bet_luck() == 50)
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:luck:reset", uid=B.OWNER_ID, name="Sanji",
            message=_own62_msg))
        check("v2662 luck reset to 0", B.bet_luck() == 0)
        # outcome shift: seeded statistical (bbet/slot/roulette)
        import random as _rnd62
        _rnd62.seed(62)
        _wins_hi = sum(1 for _ in range(4000)
                       if B.slot_payout(B.slot_spin(luck=50), 100) > 0)
        _rnd62.seed(62)
        _wins_lo = sum(1 for _ in range(4000)
                       if B.slot_payout(B.slot_spin(luck=-50), 100) > 0)
        _rnd62.seed(62)
        _wins_mid = sum(1 for _ in range(4000)
                        if B.slot_payout(B.slot_spin(luck=0), 100) > 0)
        check("v2662 slot luck shifts win rate",
              _wins_hi > _wins_mid > _wins_lo
              and _wins_hi / 4000 > 0.85 and _wins_lo / 4000 < 0.05,
              f"hi={_wins_hi} mid={_wins_mid} lo={_wins_lo}")
        _rnd62.seed(7)
        _r_hi = sum(1 for _ in range(4000)
                    if B.roulette_color(B.roulette_spin_for("red", luck=50)) == "red")
        _rnd62.seed(7)
        _r_lo = sum(1 for _ in range(4000)
                    if B.roulette_color(B.roulette_spin_for("red", luck=-50)) == "red")
        check("v2662 roulette luck shifts win rate",
              _r_hi / 4000 > 0.9 and _r_lo / 4000 < 0.1,
              f"hi={_r_hi} lo={_r_lo}")
        B.set_bet_luck(50)
        _u62 = dict(B.DEFAULT_USER)
        _u62["coins"] = 100000
        _bb_wins = sum(1 for _ in range(200)
                       if "JEET" in B._bbet_play(_u62, 100))
        check("v2662 bbet luck +50 mostly wins", _bb_wins > 180, str(_bb_wins))
        B.set_bet_luck(0)
        # duel unaffected: source me luck ka koi istemal nahi
        import inspect as _insp62
        check("v2662 duel unaffected by luck",
              "bet_luck" not in _insp62.getsource(B.cmd_duel)
              and "_luck_chance" not in _insp62.getsource(B.cmd_duel))

        # ---- deleted groups tombstone ----
        B.DATA["chats"] = {"-1006200000001": {"title": "Del62"},
                           "-1006200000002": {"title": "Keep62"}}
        B.DATA["deleted_group_ids"] = []
        FakeApp.member_status = {-1006200000001: _CMS50.MEMBER,
                                 -1006200000002: _CMS50.MEMBER}
        FakeApp.member_privileges = {}
        FakeApp.left_chats = []
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gdelok:-1006200000001:0", uid=B.OWNER_ID, name="Sanji",
            message=_own62_msg))
        check("v2662 delete tombstones group",
              "-1006200000001" not in B.DATA["chats"]
              and "-1006200000001" in B.DATA["deleted_group_ids"]
              and "Del62 —" not in FakeMessage.edits[-1][1]
              and "Keep62" in FakeMessage.edits[-1][1])
        # passive group message record wapas nahi banata (asli bug)
        B.track_user(FakeMessage("hello sab", uid=620001, name="Rahul",
                                 chat_id=-1006200000001, ctype="group"))
        check("v2662 passive group msg does not recreate deleted group",
              "-1006200000001" not in B.DATA["chats"])
        # mod-command se record ban bhi jaye to groups check hata dega
        B.DATA["chats"]["-1006200000001"] = {"title": "Del62"}
        _rows62 = await B._check_all_groups(force=True)
        check("v2662 groups list excludes tombstoned",
              all(r["cid"] != "-1006200000001" for r in _rows62)
              and "-1006200000001" not in B.DATA["chats"])
        # genuine re-add tombstone hatata hai
        from types import SimpleNamespace as _NS62
        FakeMessage.outbox_full.clear()
        await B.bot_added_owner_dm(client, _NS62(
            chat=_NS62(id=-1006200000001, title="Del62",
                       type=_CT50.SUPERGROUP, username=None,
                       members_count=10),
            from_user=FakeUser(222, "Ravi"),
            old_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS50.LEFT),
            new_chat_member=FakeChatMember(
                FakeUser(8405203833, "Chulbuli"), _CMS50.MEMBER)))
        check("v2662 re-add clears tombstone",
              "-1006200000001" not in B.DATA["deleted_group_ids"]
              and "-1006200000001" in B.DATA["chats"])
        # leave bhi tombstone karta hai
        FakeApp.leave_fail = {}
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:gleaveok:-1006200000002:0", uid=B.OWNER_ID, name="Sanji",
            message=_own62_msg))
        check("v2662 leave tombstones group",
              "-1006200000002" not in B.DATA["chats"]
              and "-1006200000002" in B.DATA["deleted_group_ids"])
        B.track_user(FakeMessage("hi", uid=620002, name="Aman",
                                 chat_id=-1006200000002, ctype="group"))
        check("v2662 left group passive msg se wapas nahi aata",
              "-1006200000002" not in B.DATA["chats"])
        # export/import: luck + tombstones saath jate hain
        B.set_bet_luck(15)
        _exp62 = B._do_export()
        _obj62 = json.loads(open(_exp62["file"], encoding="utf-8").read()) \
            if _exp62.get("file") else json.loads(json.dumps(B.DATA))
        check("v2662 export keeps luck + tombstones",
              _obj62.get("bet_luck") == 15
              and "-1006200000002" in _obj62.get("deleted_group_ids", []))
        _saved62 = json.loads(json.dumps(B.DATA))
        try:
            B._import_apply(_obj62)
            check("v2662 import keeps luck + tombstones",
                  B.bet_luck() == 15
                  and "-1006200000002" in B.DATA["deleted_group_ids"])
            _old62 = json.loads(json.dumps(_obj62))
            _old62.pop("bet_luck", None)
            _old62.pop("deleted_group_ids", None)
            B._import_apply(_old62)
            check("v2662 old backup import defaults luck/tombstone",
                  B.bet_luck() == 0 and B.DATA["deleted_group_ids"] == [])
        finally:
            B.DATA.clear()
            B.DATA.update(_saved62)
            B.save_data()
    finally:
        B.DATA["bet_luck"] = _saved_luck62
        B.DATA["chats"] = _saved_chats62
        B.DATA["deleted_group_ids"] = _saved_del62
        B._GROUPS_CACHE["rows"] = None
        B.save_data()


    # ---- v2.6.63: Logs upgrade — sab logs (Railway jaisa) + Recent Chats ----
    _saved_buf63 = list(B._LOG_BUFFER)
    _saved_mem63 = json.loads(json.dumps(B.DATA.get("memory", {})))
    _saved_users63 = json.loads(json.dumps(B.DATA.get("users", {})))
    try:
        check("v2663 logs section (version v2665)", B.VERSION >= "2.6.74", B.VERSION)
        # capture: print + stderr + logging + structured, duplicate nahi
        B._LOG_BUFFER.clear()
        print("[chulbuli] v2663 print capture line")
        print("[chulbuli] v2663 stderr capture line", file=sys.stderr)
        import logging as _logging63
        _logging63.getLogger("v2663test").warning("v2663 logging line")
        B.log_event("v2663 structured event", echo=True)
        _buf63 = list(B._LOG_BUFFER)
        check("v2663 print/stderr/logging sab capture",
              any("v2663 print capture line" in e for e in _buf63)
              and any("v2663 stderr capture line" in e for e in _buf63)
              and any("v2663 logging line" in e for e in _buf63)
              and sum("v2663 structured event" in e for e in _buf63) == 1,
              str(_buf63))
        # secret scrubbing
        B._LOG_BUFFER.clear()
        print("keys sk-or-abcdefgh12345678 gsk_abcdefgh12345678 "
              "AQ.AbCdEfGh12345678 AIzaSyAbCdEfGh12345678 "
              "mstrl_abcdefgh1234 "
              "tok 123456789:AAabcdefghijklmnopqrstuvwxyz12345 "
              "api_key=supersecretvalue123")
        _buf63 = "\n".join(B._LOG_BUFFER)
        check("v2663 secrets scrubbed",
              "sk-or-" not in _buf63 and "gsk_" not in _buf63
              and "AQ.AbCd" not in _buf63 and "AIzaSy" not in _buf63
              and "mstrl_" not in _buf63
              and "AAabcdefghijklmnopqrstuvwxyz" not in _buf63
              and "supersecretvalue123" not in _buf63
              and "***" in _buf63, _buf63)
        check("v2663 scrub function direct",
              B._scrub_secrets("x sk-or-abcdefgh12345678 y")
              == "x *** y")
        # buffer cap 500
        B._LOG_BUFFER.clear()
        for _i63 in range(560):
            B.log_event(f"cap line {_i63}")
        check("v2663 buffer cap 500",
              B._LOG_BUFFER.maxlen == 500 and len(B._LOG_BUFFER) == 500
              and "cap line 559" in B._LOG_BUFFER[-1]
              and not any("cap line 0 " in e or e.endswith("cap line 0")
                          for e in B._LOG_BUFFER))
        # pagination: page0 naye, page1 purane, bounds clamp
        _p0_63 = B._logs_text(0)
        _p1_63 = B._logs_text(1)
        _p99_63 = B._logs_text(99)
        check("v2663 pagination older/newer + bounds",
              "cap line 559" in _p0_63 and "cap line 559" not in _p1_63
              and "Page 1/20" in _p0_63 and "Page 2/20" in _p1_63
              and "Page 20/20" in _p99_63
              and len(_p0_63) < 4096 and len(_p1_63) < 4096)
        _kb0_63 = _cbs_of(B._logs_keyboard(0))
        _kb1_63 = _cbs_of(B._logs_keyboard(1))
        check("v2663 logs keyboard tabs + nav",
              "own:logs:chats" in _kb0_63 and "own:logs:1" in _kb0_63
              and "own:logs:0" in _kb1_63 and "own:logs:2" in _kb1_63
              and "own:back" in _kb0_63)
        # recent chats: merge/sort/limit/explicit exclude
        _now63 = int(time.time())
        B.DATA["memory"] = {}
        B.DATA["users"] = {}
        for _i63 in range(25):
            _uid63 = str(630000 + _i63)
            B.DATA["users"][_uid63] = {"name": f"User{_i63}"}
            B.DATA["memory"][_uid63] = {
                "dm_exchanges": [{"u": f"dm baat {_i63}",
                                  "b": f"dm jawab {_i63}",
                                  "ts": _now63 - (25 - _i63) * 60}],
                "group_exchanges": [{"g": "Moonlight", "gid": -1001,
                                     "u": f"group baat {_i63}",
                                     "b": "group jawab",
                                     "ts": _now63 - (25 - _i63) * 120}]}
        # sabse naya user group se, ek explicit-only user bahar
        B.DATA["users"]["639999"] = {"name": "ExplicitWala"}
        B.DATA["memory"]["639999"] = {
            "dm_exchanges": [{"u": "chut degi kya", "b": "abe gadhe",
                              "ts": _now63 + 999}]}
        _rows63 = B._recent_chats()
        check("v2663 recent chats merge sort limit 20",
              len(_rows63) == 20
              and _rows63[0]["name"] == "User24"
              and _rows63[0]["where"] == "DM"
              and all(_rows63[i]["ts"] >= _rows63[i + 1]["ts"]
                      for i in range(len(_rows63) - 1)),
              str(_rows63[:2]))
        check("v2663 recent chats explicit excluded",
              all(r["name"] != "ExplicitWala" for r in _rows63)
              and "ExplicitWala" not in B._recent_chats_text()
              and "chut degi" not in B._recent_chats_text())
        _rct63 = B._recent_chats_text()
        check("v2663 recent chats text format + length",
              "Recent Chats" in _rct63 and "User24" in _rct63
              and "dm baat 24" in _rct63 and len(_rct63) < 4096)
        # panel flow: chats tab + logs page via callback, owner-only
        _own63_msg = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                                 chat_id=B.OWNER_ID, ctype="private")
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:logs:chats", uid=B.OWNER_ID, name="Sanji",
            message=_own63_msg))
        check("v2663 recent chats tab renders via panel",
              "Recent Chats" in FakeMessage.edits[-1][1]
              and "own:logs" in _cbs_of(
                  FakeMessage.edits[-1][2]["reply_markup"]))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:logs:1", uid=B.OWNER_ID, name="Sanji",
            message=_own63_msg))
        check("v2663 logs page1 renders via panel",
              "Page 2/20" in FakeMessage.edits[-1][1])
        FakeMessage.edits.clear()
        _q63 = FakeCallbackQuery("own:logs:chats", uid=424242,
                                 name="Outsider", message=_own63_msg)
        await B.owner_callbacks(client, _q63)
        check("v2663 logs chats owner-only",
              not FakeMessage.edits and _q63.answers
              and "owner" in (_q63.answers[-1][0] or "").lower())
    finally:
        B._LOG_BUFFER.clear()
        B._LOG_BUFFER.extend(_saved_buf63)
        B.DATA["memory"] = _saved_mem63
        B.DATA["users"] = _saved_users63
        B.save_data()

    # ---- v2.6.64: tone soft + emoji cap + fixed fake profile ----
    # (Sanji live feedback: "jyada hi rude baate kar rahi hai or jyada
    # emojis use kar rahi hai, sahi kro ise. Or iska fake details do
    # taki har bar galat na bataye jese address ect.")
    check("v2664 section (version v2665)", B.VERSION >= "2.6.74", B.VERSION)
    # gate: normal mode rude/gaali reject, sweet pass
    check("v2664 gate rejects rude normal",
          not B._ai_reply_ok("chal nikal, pehle khud ko program kar le", "hi")
          and not B._ai_reply_ok("mera dimag kharab mat kar, chal apna rasta nap", "tere bina maza nahi aayega")
          and not B._ai_reply_ok("arre yaar, kitna chipko hai tu", "bta na")
          and not B._ai_reply_ok("pagal hai kya, id nahi dungi", "id de apni")
          and not B._ai_reply_ok("abe saale bakchod, chup kar", "hello"))
    check("v2664 gate sweet passes",
          B._ai_reply_ok("arre kya hua, itna mood off kyu hai aaj", "kya be")
          and B._ai_reply_ok("pehle dhang se dost to bano, fir aage ka dekhenge hehe", "dost bane ya gf")
          and B._ai_reply_ok("ye kaisa sawal hai pagal, main yahin hun na", "tum real ho")
          and B._ai_reply_ok("arre gadha, tum bhi na hehe", "hello"))
    check("v2664 gate roast mode gaali passes",
          B._ai_reply_ok("abe saale, gaali dene se pehle apni aukaat dekh", "abe chutiye",
                         roast_back=True)
          and B._ai_reply_ok("abe saale bakchod, chup kar", "gaali",
                             allow_rude=True))
    # emoji cap: cleanup me max 1
    check("v2664 emoji strip max1",
          B._strip_extra_emojis("hiee 😄😂😏 kya haal") == "hiee 😄 kya haal"
          and B._strip_extra_emojis("koi emoji nahi") == "koi emoji nahi"
          and B._clean_chat_reply("hehe 😂😂 bahut hasi aayi 🙈").count("😂") == 1
          and "🙈" not in B._clean_chat_reply("hehe 😂😂 bahut hasi aayi 🙈"))
    # canned pools: rude nahi, emoji max 1 (normal pools)
    _pools64 = (B.CHAT_GREET + B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_LOVE
                + B.CHAT_ANGRY + B.CHAT_REAL + B.CHAT_CREATOR
                + B.CHAT_CONTINUE + B.DM_INVITE_LINES)
    check("v2664 canned pools rude-free",
          not any(B._reply_too_rude(x) for x in _pools64),
          str([x for x in _pools64 if B._reply_too_rude(x)]))
    check("v2664 canned pools emoji max1",
          all(len(B._EMOJI_CLUSTER_RE.findall(x)) <= 1 for x in _pools64),
          str([x for x in _pools64
               if len(B._EMOJI_CLUSTER_RE.findall(x)) > 1]))
    # fixed profile prompt + card me
    check("v2664 profile in system+card",
          all(k in B.AI_SYSTEM for k in ("20 saal", "Jaipur", "Malviya Nagar",
                                         "B.Com 2nd year", "chhota bhai",
                                         "rishta bhejna hai kya"))
          and all(k in B.CHARACTER_CARD for k in ("20", "Jaipur",
                                                  "Malviya Nagar",
                                                  "B.Com 2nd year"))
          and "tum kahan rehti ho" in B.AI_SYSTEM
          and "hamesha sweet" in B.AI_SYSTEM.lower())
    # canned profile jawab consistent
    check("v2664 canned profile answers",
          "Jaipur" in B.chat_reply_text("tum kahan rehti ho")
          and "20" in B.chat_reply_text("tumhari umar kya hai")
          and "B.Com" in B.chat_reply_text("kya karti ho tum")
          and "address" in B.chat_reply_text("apna address do na").lower()
          and "Jaipur" not in B.chat_reply_text("apna address do na"))


    # ---- v2.6.65: greeting auto-reply + bigger memory + cross DM/group ----
    check("v2665 version", B.VERSION >= "2.6.74", B.VERSION)
    _greet_yes65 = ["hii", "hi", "helo", "hello", "helloo", "hey", "hlo",
                    "hiii chulbuli", "hello guys", "namaste", "namaste ji",
                    "good morning", "good night sabko", "ram ram", "gm",
                    "HII!!", "hello dosto"]
    _greet_no65 = ["hi kya kar rahe ho", "hello joke sunao", "this is nice",
                   "kya haal hai", "chulbuli joke sunao", "good",
                   "hi hello kaise ho sab", "match dekha kya"]
    check("v2665 greeting detection variants",
          all(B.is_greeting_text(x) for x in _greet_yes65),
          str([x for x in _greet_yes65 if not B.is_greeting_text(x)]))
    check("v2665 non-greeting not triggering",
          not any(B.is_greeting_text(x) for x in _greet_no65),
          str([x for x in _greet_no65 if B.is_greeting_text(x)]))
    # cooldown: pehla allowed, wahi user turant dobara nahi, dusra user
    # group-gap ke baad allowed, 5 min baad wahi user phir allowed
    B._GREET_AUTO_LAST.clear(); B._GREET_AUTO_GROUP_LAST.clear()
    _t65 = 1_000_000.0
    # v2.6.89: cooldown chhota (90s user / 4s group) — alag logo ko
    # jawab mile, wahi user flood na kare
    check("v2665 greeting cooldown",
          B._greeting_reply_allowed(-10065, 111, now=_t65)
          and not B._greeting_reply_allowed(-10065, 111, now=_t65 + 30)
          and not B._greeting_reply_allowed(-10065, 222, now=_t65 + 2)
          and B._greeting_reply_allowed(-10065, 222, now=_t65 + 5)
          and B._greeting_reply_allowed(-10065, 111, now=_t65 + 100))
    # handler wiring: group handler greeting path use karta hai
    import inspect as _insp65
    _gsrc65 = _insp65.getsource(B.group_text_handler)
    check("v2665 group handler greeting wired",
          "is_greeting_text" in _gsrc65
          and "_greeting_reply_allowed" in _gsrc65
          and "chat_reply_ai" in _gsrc65)
    # canned greeting jawab sweet + varied pool
    check("v2665 canned greeting reply",
          B.chat_reply_text("hii", "Rahul") != ""
          and not B._reply_too_rude(B.chat_reply_text("hello", "Rahul")))
    # memory caps bade
    check("v2665 memory caps bigger",
          B.MEMORY_FACTS_MAX == 120 and B.MEMORY_HISTORY_MAX == 200
          and B.GROUP_MSG_BUFFER_MAX == 120
          and B.GROUP_EXCHANGES_MAX == 60 and B.DM_EXCHANGES_MAX == 60
          and B.AI_HISTORY_SEND_DM == 30 and B.AI_HISTORY_SEND_GROUP == 24
          and B.MEMORY_FACTS_SEND == 25
          and B.GROUP_CONTEXT_MESSAGES == 30)
    _u65 = 665001
    B.DATA["memory"].pop(str(_u65), None)
    for _i65 in range(130):
        B.remember_fact(_u65, f"fact number {_i65} hai")
    check("v2665 facts cap 120 enforced",
          len(B.DATA["memory"][str(_u65)]["facts"]) == 120)
    for _i65 in range(130):
        B.record_recent(-100665, _u65, "Rahul", f"group msg {_i65}",
                        message_id=_i65)
    check("v2665 msg_buffer cap 120 enforced",
          len(B.DATA["chats"]["-100665"]["msg_buffer"]) == 120)
    # cross memory dono taraf fuller: DM wali baat group block me,
    # group wali DM block me — aur dono block me dono taraf ki baatein
    _u65b = 665002
    B.DATA["memory"].pop(str(_u65b), None)
    B.record_exchange(_u65b, _u65b, "Sanji", "dm me bola tha mera exam kal hai",
                      "all the best, padhai kar lena")
    B.record_exchange(-100666, _u65b, "Sanji", "group me cricket ki baat hui",
                      "haan kya match tha", chat_title="Dost Log")
    _gblk65 = B._cross_context_block(_u65b, "group", "Sanji")
    _dblk65 = B._cross_context_block(_u65b, "private", "Sanji")
    check("v2665 cross group block has DM+group baatein",
          "mera exam kal hai" in _gblk65
          and "cricket ki baat" in _gblk65
          and "DM me hui baatein" in _gblk65, _gblk65[:200])
    check("v2665 cross DM block has group+DM baatein",
          "cricket ki baat" in _dblk65
          and "mera exam kal hai" in _dblk65
          and "Dost Log" in _dblk65, _dblk65[:200])
    check("v2665 cross empty user no block",
          B._cross_context_block(665999, "group", "X") == ""
          and B._cross_context_block(None, "group", "X") == "")

    # ---- v2.6.66: music multi-source chain + fixes ----
    check("v2666 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    check("v2666 chain order",
          B.MUSIC_SOURCE_CHAIN == ("youtube", "jiosaavn", "soundcloud", "archive"),
          str(B.MUSIC_SOURCE_CHAIN))
    _real_http66 = B._music_http_json
    _real_ydl66 = B._yt_dlp

    class _ChainYDL:
        calls = []
        yt_ok = False
        sc_ok = False

        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, src, download=False):
            type(self).calls.append(src)
            if src.startswith("scsearch1:"):
                if type(self).sc_ok:
                    return {"title": "SC Chain Gaana",
                            "webpage_url": "https://soundcloud.com/x/sc-chain",
                            "url": "https://audio.example/sc.m4a", "duration": 200}
                raise Exception("ERROR: [soundcloud] x: Forbidden")
            if type(self).yt_ok:
                return {"title": "YT Chain Gaana",
                        "webpage_url": "https://youtube.com/watch?v=chain",
                        "url": "https://audio.example/yt.m4a", "duration": 200}
            raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    def _saavn_http(url, params=None, headers=None, timeout=10):
        if "jiosaavn.com" in url:
            return {"results": [{"title": "Saavn &quot;Chain&quot; Gaana",
                                 "perma_url": "https://www.jiosaavn.com/song/chain/abc",
                                 "more_info": {"duration": "215"}}]}
        raise OSError("no archive")

    def _archive_http(url, params=None, headers=None, timeout=10):
        if "advancedsearch" in url:
            return {"response": {"docs": [{"identifier": "old-song-1",
                                            "title": "Purana Gaana"}]}}
        if "metadata/old-song-1" in url:
            return {"files": [{"name": "cover.jpg", "size": "10"},
                              {"name": "purana gaana.mp3", "size": "3000000",
                               "length": "180.5"}]}
        raise OSError("no saavn")

    B._yt_dlp = type("Y66", (), {"YoutubeDL": _ChainYDL})
    # YouTube blocked -> JioSaavn wins, SoundCloud never tried
    _ChainYDL.calls.clear(); _ChainYDL.yt_ok = False; _ChainYDL.sc_ok = True
    B._music_http_json = _saavn_http
    _t66 = await B.resolve_track("chain gaana")
    check("v2666 yt blocked -> jiosaavn",
          _t66.get("source") == "jiosaavn" and _t66["duration"] == 215
          and "jiosaavn.com/song" in _t66["url"], str(_t66))
    check("v2666 saavn title unescaped", _t66["title"] == 'Saavn "Chain" Gaana',
          _t66["title"])
    check("v2666 no soundcloud when saavn wins",
          not any(c.startswith("scsearch1:") for c in _ChainYDL.calls),
          str(_ChainYDL.calls))
    check("v2666 fallback reason carried",
          _t66.get("fallback_reason") == "youtube_blocked", str(_t66))
    # JioSaavn down -> SoundCloud
    B._music_http_json = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
    _t66 = await B.resolve_track("chain gaana")
    check("v2666 saavn down -> soundcloud",
          _t66.get("source") == "soundcloud", str(_t66))
    # SoundCloud down too -> Internet Archive direct mp3
    _ChainYDL.sc_ok = False
    B._music_http_json = _archive_http
    _t66 = await B.resolve_track("purana gaana")
    check("v2666 sc down -> archive",
          _t66.get("source") == "archive"
          and _t66["url"].endswith("purana%20gaana.mp3")
          and _t66["duration"] == 180, str(_t66))
    # all fail -> original youtube_blocked, never re-labelled
    B._music_http_json = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
    try:
        await B.resolve_track("chain gaana")
        check("v2666 all fail raises youtube_blocked", False)
    except B.MusicError as _e66:
        check("v2666 all fail raises youtube_blocked",
              str(_e66) == "youtube_blocked", str(_e66))
    # download-failure fallback walks sources AFTER the failed one
    B._music_http_json = _saavn_http
    _fb66 = B._music_sc_fallback({"title": "Chain Gaana", "query": "chain gaana",
                                  "source": "youtube",
                                  "url": "https://youtube.com/watch?v=x"})
    check("v2666 download fallback yt->saavn",
          _fb66 is not None and _fb66.get("source") == "jiosaavn", str(_fb66))
    _ChainYDL.sc_ok = True
    B._music_http_json = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
    _fb66 = B._music_sc_fallback({"title": "Chain Gaana", "query": "chain gaana",
                                  "source": "jiosaavn",
                                  "url": "https://www.jiosaavn.com/song/chain/abc"})
    check("v2666 download fallback saavn->sc",
          _fb66 is not None and _fb66.get("source") == "soundcloud", str(_fb66))
    B._music_http_json = _real_http66
    B._yt_dlp = _real_ydl66
    # friendly errors: no raw yt-dlp text to the group
    check("v2666 friendly error no raw",
          "ERROR" not in B._music_friendly_error("download failed: ERROR: [youtube] x")
          and "voice chat" in B._music_friendly_error("group me koi voice chat nahi hai")
          and "lamba" in B._music_friendly_error("too long"))
    # player card names the source
    B.MUSIC.clear()
    B.music_state(-100667)["current"] = {"title": "Saavn Gaana", "duration": 200,
                                         "source": "jiosaavn", "by": "Tester"}
    check("v2666 player names jiosaavn",
          "JioSaavn se" in B.music_player_text(-100667),
          B.music_player_text(-100667))
    B.MUSIC.clear()
    # cookie file: yt-dlp-refreshed cookies survive the next call
    _saved_cookies66 = os.environ.get("YTDLP_COOKIES")
    os.environ["YTDLP_COOKIES"] = "# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tA\t1\n"
    B._YT_COOKIE_ENV_HASH = None
    _cf66 = B._yt_cookie_file()
    with open(_cf66, "a", encoding="utf-8") as _fh66:
        _fh66.write(".youtube.com\tTRUE\t/\tTRUE\t0\tREFRESHED\t2\n")
    B._yt_cookie_file()
    check("v2666 refreshed cookies kept",
          "REFRESHED" in open(_cf66, encoding="utf-8").read())
    os.environ["YTDLP_COOKIES"] = "# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tB\t3\n"
    B._yt_cookie_file()
    check("v2666 env change rewrites cookies",
          "REFRESHED" not in open(_cf66, encoding="utf-8").read())
    if _saved_cookies66 is None:
        os.environ.pop("YTDLP_COOKIES", None)
    else:
        os.environ["YTDLP_COOKIES"] = _saved_cookies66
    B._YT_COOKIE_ENV_HASH = None
    # stale playout-ended hook does not skip the new song
    B.MUSIC.clear()
    B.music_state(-100668)["current"] = {"title": "Naya", "url": "https://x/new",
                                         "source": "youtube"}
    await B._music_play_next(-100668, expected_url="https://x/old")
    check("v2666 stale playout hook no-op",
          B.music_state(-100668)["current"]["title"] == "Naya")
    B.MUSIC.clear()


    # ---- v2.6.67: VC-join failure classification (moonlight CHANNEL_PRIVATE) ----
    # Live 2026-12-16 23:07-23:10 IST: YouTube blocked, fallback download
    # SUCCEEDED, gc.start died CHANNEL_PRIVATE (assistant not in group),
    # yet owner DM said youtube_blocked — the VC error was swallowed by
    # the download-fallback retry. Now classified assistant_not_in_group /
    # vc_join_failed, never a source label, no next-source retry.
    check("v2667 version bumped", B.VERSION >= "2.6.74", B.VERSION)

    class ChannelPrivate(Exception):
        pass

    _vc67 = B._music_vc_error_text(
        ChannelPrivate("[406 CHANNEL_PRIVATE] - The channel is private"))
    check("v2667 channel_private classified",
          _vc67.startswith("assistant_not_in_group")
          and "group me add karo" in _vc67
          and "youtube" not in _vc67, _vc67)
    check("v2667 peer invalid classified",
          B._music_vc_error_text(ValueError("Peer id invalid: -1003866876068"))
          .startswith("assistant_not_in_group"))
    check("v2667 generic vc classified",
          B._music_vc_error_text(RuntimeError("boom-rtc"))
          .startswith("vc_join_failed"))
    check("v2667 friendly assistant line",
          "assistant is group me nahi hai" in B._music_friendly_error(_vc67)
          and "CHANNEL_PRIVATE" not in B._music_friendly_error(_vc67))
    check("v2667 vc error detection",
          B._is_vc_join_error(_vc67)
          and B._is_vc_join_error("vc_join_failed: x")
          and not B._is_vc_join_error("youtube_blocked")
          and not B._is_vc_join_error("download failed: x"))
    # join recovery: invite join fails -> bot adds assistant directly
    _added67 = []
    _cached67 = []

    class _Asst67:
        async def join_chat(self, link):
            raise ChannelPrivate("[406 CHANNEL_PRIVATE] - private")

        async def get_chat(self, chat_id):
            _cached67.append(chat_id)

    class _Me67:
        id = 8617937893
        username = "CBIOFINDIA"

    _real_get_chat67 = B.app.get_chat
    _real_add67 = getattr(B.app, "add_chat_members", None)

    async def _chat67(chat_id):
        class _C:
            username = None
            invite_link = "https://t.me/+testinvite67"
        return _C()

    async def _add67(chat_id, ident):
        _added67.append((chat_id, ident))

    B.app.get_chat = _chat67
    B.app.add_chat_members = _add67
    B._ASSISTANT.update({"client": _Asst67(), "me": _Me67(), "started": True})
    try:
        await B._music_assistant_join_chat(-1003866876068)
        check("v2667 bot adds assistant recovery",
              _added67 == [(-1003866876068, 8617937893)]
              and _cached67 == [-1003866876068], str((_added67, _cached67)))
    except B.MusicError as _e67:
        check("v2667 bot adds assistant recovery", False, str(_e67))
    finally:
        B.app.get_chat = _real_get_chat67
        if _real_add67 is None:
            del B.app.add_chat_members
        else:
            B.app.add_chat_members = _real_add67
    # full path: yt download blocked -> fallback downloads OK -> VC join
    # fails -> owner error is assistant_not_in_group, NOT youtube_blocked,
    # and no next-source retry runs after the successful download.
    class _Gc67:
        is_connected = False

        def on_playout_ended(self, fn):
            return fn

        async def start(self, chat_id):
            raise ChannelPrivate("[406 CHANNEL_PRIVATE] - private")

        async def stop(self):
            pass

        def stop_playout(self):
            pass

    class _Factory67:
        def get_file_group_call(self, input_filename=None, play_on_repeat=False):
            return _Gc67()

    _real_dl67 = B._music_download_audio
    _real_scfb67 = B._music_sc_fallback
    _real_join67 = B._music_assistant_join_chat
    _dl_calls67 = []

    async def _dl67(track):
        _dl_calls67.append(track.get("source"))
        if track.get("source") == "youtube":
            raise B.MusicError("youtube_blocked")
        _p67 = os.path.join(tempfile.gettempdir(), "v2667-fallback.raw")
        with open(_p67, "wb") as _fh67:
            _fh67.write(b"fake-audio")
        return _p67

    async def _join_fail67(chat_id):
        raise B.MusicError(B._music_vc_error_text(
            ChannelPrivate("[406 CHANNEL_PRIVATE] - private")))

    B._music_download_audio = _dl67
    B._music_sc_fallback = lambda track: {
        "title": "Fallback Gaana", "url": "https://www.jiosaavn.com/song/x/y",
        "source": "jiosaavn", "duration": 200, "query": "fallback gaana"}
    B._music_assistant_join_chat = _join_fail67
    B._ASSISTANT.update({"client": _Asst67(), "factory": _Factory67(),
                         "started": True, "me": _Me67()})
    B.MUSIC.clear()
    B._CMD_ERRORS.clear()
    B._CMD_ERR_DM_AT.clear()
    FakeMessage.outbox.clear()
    B.music_queue_add(-1003866876068, {
        "title": "YT Gaana", "url": "https://youtube.com/watch?v=x",
        "source": "youtube", "duration": 200, "query": "yt gaana",
        "by": "Tester", "by_id": 999267})
    _buf67 = io.StringIO()
    with contextlib.redirect_stdout(_buf67):
        await B._music_play_next(-1003866876068)
    check("v2667 fallback download then vc fail owner error",
          len(B._CMD_ERRORS) == 1
          and "assistant_not_in_group" in B._CMD_ERRORS[0]["err"]
          and "youtube_blocked" not in B._CMD_ERRORS[0]["err"],
          str(B._CMD_ERRORS))
    check("v2667 no next-source retry after vc fail",
          _dl_calls67 == ["youtube", "jiosaavn"]
          and "next-source retry found nothing" not in _buf67.getvalue(),
          str((_dl_calls67, _buf67.getvalue()[-300:])))
    check("v2667 group gets assistant line",
          any("assistant is group me nahi hai" in t
              for _, t in FakeMessage.outbox),
          str([t for _, t in FakeMessage.outbox]))
    B._music_download_audio = _real_dl67
    B._music_sc_fallback = _real_scfb67
    B._music_assistant_join_chat = _real_join67
    B.MUSIC.clear()

    # ---- v2.6.68: assistant auto-add on /play + download button -> DM
    # + continuous autoplay (dedupe, skip-on-error) ----
    check("v2668 version bumped", B.VERSION in ("2.6.68", "2.6.69", "2.6.70", "2.6.71", "2.6.72", "2.6.73", "2.6.74", "2.6.75", "2.6.76", "2.6.77", "2.6.78", "2.6.79", "2.6.80", "2.6.81", "2.6.82", "2.6.83", "2.6.84", "2.6.85", "2.6.86", "2.6.87", "2.6.88", "2.6.89", "2.6.90", "2.6.91", "2.6.92", "2.6.93", "2.6.94", "2.6.95", "2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)

    # 1) auto-add: assistant not member -> join/add BEFORE queue/VC;
    # already member -> no join call; add impossible -> clear error.
    _join_calls68 = []
    _real_join68 = B._music_assistant_join_chat
    _real_gcm68 = B.app.get_chat_member

    async def _join68(chat_id):
        _join_calls68.append(chat_id)

    class _Member68:
        def __init__(self, status):
            self.status = status

    B._music_assistant_join_chat = _join68
    B._ASSISTANT.update({"me": _Me67(), "client": _Asst67(), "started": True})
    B.MUSIC.clear()
    # not a member (left) -> proactive add
    async def _gcm_left68(chat_id, uid):
        return _Member68("left")
    B.app.get_chat_member = _gcm_left68
    await B._music_ensure_assistant_in_group(-100680)
    check("v2668 auto-add when not member",
          _join_calls68 == [-100680]
          and B.music_state(-100680)["assistant_in_group"] is True,
          str(_join_calls68))
    # cached: second /play does not re-check/re-add
    await B._music_ensure_assistant_in_group(-100680)
    check("v2668 auto-add cached", _join_calls68 == [-100680])
    # already member -> no join
    B.MUSIC.clear(); _join_calls68.clear()
    async def _gcm_member68(chat_id, uid):
        return _Member68("member")
    B.app.get_chat_member = _gcm_member68
    await B._music_ensure_assistant_in_group(-100681)
    check("v2668 member no join needed",
          _join_calls68 == []
          and B.music_state(-100681)["assistant_in_group"] is True)
    # membership check raises (not participant) -> add attempted
    B.MUSIC.clear()
    async def _gcm_raise68(chat_id, uid):
        raise B.UserNotParticipant("not in group")
    B.app.get_chat_member = _gcm_raise68
    await B._music_ensure_assistant_in_group(-100682)
    check("v2668 not-participant triggers add", _join_calls68 == [-100682])
    # add impossible -> assistant_not_in_group propagates
    async def _join_fail68(chat_id):
        raise B.MusicError("assistant_not_in_group: assistant account group me nahi hai")
    B._music_assistant_join_chat = _join_fail68
    B.MUSIC.clear()
    try:
        await B._music_ensure_assistant_in_group(-100683)
        check("v2668 add impossible clear error", False)
    except B.MusicError as _e68:
        check("v2668 add impossible clear error",
              str(_e68).startswith("assistant_not_in_group"))
    B._music_assistant_join_chat = _real_join68
    B.app.get_chat_member = _real_gcm68

    # 2) download button -> DM (any member), file_id cache, not-started
    B.MUSIC.clear(); B._MUSIC_DL_CACHE.clear(); FakeApp.calls.clear()
    _dl_path68 = os.path.join(tempfile.gettempdir(), "v2668-song.mp3")
    with open(_dl_path68, "wb") as _fh68:
        _fh68.write(b"fake-mp3")
    _st68 = B.music_state(-100684)
    _st68["current"] = {"title": "DL Gaana", "url": "https://x/dl1",
                        "source": "jiosaavn", "duration": 200, "by": "Req"}
    _st68["file"] = _dl_path68
    _tok68 = B._music_register_download(-100684, _st68["current"])
    _mk68 = B.music_player_markup(-100684)
    _cbs68 = [b.callback_data for row in _mk68.inline_keyboard for b in row]
    check("v2668 player has download button",
          f"mus:dl:{_tok68}" in _cbs68, str(_cbs68))
    # click by a DIFFERENT member (not requester) -> DM to clicker
    _msg68 = FakeMessage("card", uid=111, chat_id=-100684)
    _q68 = FakeCallbackQuery(f"mus:dl:{_tok68}", uid=555, name="Dusra", message=_msg68)
    await B.music_callbacks(client, _q68)
    _audio68 = [c for c in FakeApp.calls if c[0] == "send_audio"]
    check("v2668 download click DMs clicker not group",
          len(_audio68) == 1 and _audio68[0][1] == 555
          and _q68.answers and "DM me bhej diya" in (_q68.answers[0][0] or ""),
          str((_audio68, _q68.answers)))
    # file_id cache: simulate Telegram file_id, repeat click reuses it
    B._MUSIC_DL_CACHE[_tok68]["file_id"] = "FILEID68"
    FakeApp.calls.clear()
    _q68b = FakeCallbackQuery(f"mus:dl:{_tok68}", uid=777, message=_msg68)
    await B.music_callbacks(client, _q68b)
    _audio68b = [c for c in FakeApp.calls if c[0] == "send_audio"]
    check("v2668 download file_id cache reused",
          len(_audio68b) == 1 and _audio68b[0][1] == 777
          and _audio68b[0][2] == "FILEID68", str(_audio68b))
    # never-started user -> alert with deep link; /start payload delivers
    B._MUSIC_DL_CACHE[_tok68]["file_id"] = None
    _real_send_audio68 = B.app.send_audio
    async def _send_audio_blocked68(chat_id, audio, **kw):
        raise B.PeerIdInvalid("user never started the bot")
    B.app.send_audio = _send_audio_blocked68
    _res68 = await B._music_deliver_download(888, _tok68)
    check("v2668 not-started detected", _res68 == "not_started", _res68)
    _q68c = FakeCallbackQuery(f"mus:dl:{_tok68}", uid=888, message=_msg68)
    await B.music_callbacks(client, _q68c)
    check("v2668 not-started alert deep link",
          _q68c.answers and _q68c.answers[0][1] is True
          and f"start=dl_{_tok68}" in (_q68c.answers[0][0] or ""),
          str(_q68c.answers))
    B.app.send_audio = _real_send_audio68
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_start_help(client, FakeMessage(f"/start dl_{_tok68}", uid=888,
                                               chat_id=888, ctype="private"))
    check("v2668 start dl payload delivers song",
          any(c[0] == "send_audio" and c[1] == 888 for c in FakeApp.calls)
          and any("ye lo tumhara gaana" in t for _, t in FakeMessage.outbox),
          str((FakeApp.calls, FakeMessage.outbox)))
    check("v2668 missing token honest",
          await B._music_deliver_download(888, "deadbeefdeadbeef") == "missing")
    # group MP3 auto-send removed from play path
    _src68 = open(os.path.join(os.path.dirname(B.__file__), "bot.py"),
                  encoding="utf-8").read()
    check("v2668 no group mp3 send in play path",
          _src68.count("_music_send_mp3(chat_id") == 1  # sirf def line
          and "create_task(\n                        _music_send_mp3" not in _src68)

    # 3) autoplay: dedupe + candidates + skip-on-error continuous
    B.MUSIC.clear()
    _st68a = B.music_state(-100685)
    _st68a["current"] = {"title": "Arijit - Pehla Gaana (Official Video)",
                         "url": "https://youtube.com/watch?v=a1",
                         "source": "youtube", "by": "T", "by_id": 111}
    B._music_record_played(-100685, _st68a["current"])
    check("v2668 played dedupe same title other source",
          B._music_already_played(-100685, {"title": "Arijit - Pehla Gaana",
                                            "url": "https://jiosaavn.com/song/x"})
          and not B._music_already_played(-100685, {"title": "Arijit - Dusra Gaana",
                                                    "url": "https://x/2"}))
    # candidates pool excludes played, includes similar from sources
    _real_extract68 = B._yt_extract
    def _extract68(src, **kw):
        if src.startswith("ytsearch10:"):
            return {"entries": [
                {"title": "Arijit - Pehla Gaana", "url": "https://youtube.com/watch?v=a1",
                 "webpage_url": None, "duration": 200},
                {"title": "Arijit - Dusra Gaana", "url": "https://youtube.com/watch?v=a2",
                 "webpage_url": None, "duration": 210},
                {"title": "Arijit - Teesra Gaana", "url": "https://youtube.com/watch?v=a3",
                 "webpage_url": None, "duration": 220}]}
        return {"entries": [
            {"title": "Arijit - Chautha Gaana", "url": "https://soundcloud.com/x/a4",
             "webpage_url": "https://soundcloud.com/x/a4", "duration": 190}]}
    B._yt_extract = _extract68
    _cands68 = B._music_similar_candidates(-100685)
    check("v2668 candidates similar unplayed only",
          [c["title"] for c in _cands68] == ["Arijit - Dusra Gaana",
                                             "Arijit - Teesra Gaana",
                                             "Arijit - Chautha Gaana"]
          and all(c.get("autoplay") for c in _cands68), str(_cands68))
    B._yt_extract = _real_extract68
    # continuous: candidate1 download fails -> silently candidate2 plays
    _real_stream68 = B._music_stream_track
    _real_scfb68 = B._music_sc_fallback
    _real_backoff68 = B._AUTOPLAY_BACKOFF_STEP
    B._AUTOPLAY_BACKOFF_STEP = 0
    B._music_sc_fallback = lambda track: None
    _streamed68 = []
    async def _stream68(chat_id, track):
        _streamed68.append(track["title"])
        if "Fail" in track["title"]:
            raise B.MusicError("download failed: boom")
        B.music_state(chat_id)["file"] = _dl_path68
        B.music_state(chat_id)["in_call"] = True
    B._music_stream_track = _stream68
    B.MUSIC.clear(); FakeMessage.outbox.clear()
    _st68b = B.music_state(-100686)
    _st68b["autoplay"] = True
    _st68b["current"] = {"title": "Seed Gaana", "url": "https://x/seed",
                         "by": "T", "by_id": 111}
    _st68b["autoplay_candidates"] = [
        {"title": "Fail Gaana", "url": "https://x/f1", "source": "youtube",
         "autoplay": True, "by": "T", "by_id": 111},
        {"title": "Chalne Wala Gaana", "url": "https://x/ok1", "source": "jiosaavn",
         "autoplay": True, "by": "T", "by_id": 111}]
    await B._music_play_next(-100686)
    check("v2668 autoplay skips failed candidate silently",
          _streamed68 == ["Fail Gaana", "Chalne Wala Gaana"]
          and B.music_state(-100686)["current"]["title"] == "Chalne Wala Gaana"
          and B.music_state(-100686)["playing"] is True
          and not any("baj nahi paya" in t for _, t in FakeMessage.outbox),
          str((_streamed68, FakeMessage.outbox)))
    check("v2668 autoplay played history recorded",
          B._music_already_played(-100686, {"title": "Chalne Wala Gaana",
                                            "url": "https://x/other"})
          and B._music_already_played(-100686, {"title": "Fail Gaana",
                                                "url": "https://x/other2"}))
    # VC failure stops autoplay (no candidate loop), friendly line
    async def _stream_vc68(chat_id, track):
        raise B.MusicError("assistant_not_in_group: assistant account group me nahi hai")
    B._music_stream_track = _stream_vc68
    B.MUSIC.clear(); FakeMessage.outbox.clear()
    _st68c = B.music_state(-100687)
    _st68c["autoplay"] = True
    _st68c["current"] = {"title": "Seed2", "url": "https://x/seed2", "by_id": 111}
    _st68c["autoplay_candidates"] = [
        {"title": "VC Fail Gaana", "url": "https://x/v1", "autoplay": True, "by_id": 111},
        {"title": "Dusra Candidate", "url": "https://x/v2", "autoplay": True, "by_id": 111}]
    await B._music_play_next(-100687)
    check("v2668 autoplay VC failure stops with friendly line",
          B.music_state(-100687)["playing"] is False
          and len(B.music_state(-100687)["autoplay_candidates"]) == 1
          and any("assistant is group me nahi hai" in t
                  for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    B._music_stream_track = _real_stream68
    B._music_sc_fallback = _real_scfb68
    B._AUTOPLAY_BACKOFF_STEP = _real_backoff68
    B.MUSIC.clear(); B._MUSIC_DL_CACHE.clear()

    # 4) VC band -> music auto-off (Sanji 23:24 IST)
    B.MUSIC.clear(); FakeMessage.edits.clear()
    _gc68 = _Gc67()  # fake group call with stop/stop_playout
    _st68d = B.music_state(-1003866876068)
    _st68d.update({"playing": True, "in_call": True, "gc": _gc68,
                   "current": {"title": "Baj Raha", "url": "https://x/now"},
                   "queue": [{"title": "Agla"}], "dl_token": "tok",
                   "autoplay_candidates": [{"title": "Cand"}],
                   "player_msg": (-1003866876068, 4242)})
    _gen68 = _st68d.get("gen", 0)
    # raw update: channel id positive form bhi normalise hota hai
    class UpdateGroupCall:
        chat_id = 3866876068
        class call:
            pass
    # call ka type name GroupCallDiscarded hona chahiye
    _disc68 = type("GroupCallDiscarded", (), {})()
    _upd68 = UpdateGroupCall(); _upd68.call = _disc68
    _handled68 = await B._music_handle_raw_update(_upd68)
    check("v2668 vc ended auto-off clears state",
          _handled68 is True
          and _st68d["playing"] is False and _st68d["current"] is None
          and _st68d["queue"] == [] and _st68d["autoplay_candidates"] == []
          and _st68d["in_call"] is False and _st68d["gc"] is None
          and _st68d.get("gen", 0) == _gen68 + 1,
          str({k: _st68d.get(k) for k in ("playing", "current", "queue", "in_call")}))
    check("v2668 vc ended player card updated",
          any("voice chat band ho gaya" in t for _, t, _ in FakeMessage.edits),
          str(FakeMessage.edits))
    # idempotent: dobara wahi update -> no-op (apna /stop bhi safe)
    check("v2668 vc ended idempotent",
          await B._music_handle_raw_update(_upd68) is False)
    # non-discarded update ignore
    _upd68b = UpdateGroupCall()
    _upd68b.call = type("GroupCall", (), {})()
    check("v2668 vc live update ignored",
          await B._music_handle_raw_update(_upd68b) is False)
    B.MUSIC.clear()


    # ---- v2.6.69: short group replies, AI sawal band, game invite band ----
    check("v2669 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    _long69 = ("arre waah ye to bahut hi mazedaar baat hai yaar sach me. "
               "tum hamesha aisi hi funny baatein karte ho group me. "
               "mujhe to hasi aa gayi sunke sach me bahut zyada.")
    _short69 = B._shorten_chat_reply(_long69, "group")
    check("v2669 group long trimmed",
          len(_short69.split()) <= B.GROUP_REPLY_MAX_WORDS
          and "\n" not in _short69, _short69)
    _one69 = " ".join(["word"] * 30)
    check("v2669 group one long sentence trimmed",
          len(B._shorten_chat_reply(_one69, "group").split())
          <= B.GROUP_REPLY_MAX_WORDS)
    check("v2669 group short untouched",
          B._shorten_chat_reply("hiee hero, miss kiya", "group")
          == "hiee hero, miss kiya")
    _dm69 = B._shorten_chat_reply(_long69 + " " + _long69, "private")
    check("v2669 dm capped", len(_dm69.split()) <= B.DM_REPLY_MAX_WORDS, _dm69)
    check("v2669 dm medium untouched",
          B._shorten_chat_reply("acha suno, kal wali baat yaad hai mujhe, "
                                "tumne chai wali baat boli thi na", "private")
          .startswith("acha suno"))
    check("v2669 shorten skips error/link",
          B._shorten_chat_reply("⚠️ AI error: kuch lamba error text hai ye",
                                "group").startswith("⚠️"))
    # gate: bahut lamba group reply reject, normal pass, roleplay exempt
    check("v2669 gate rejects very long group",
          B._ai_reply_ok(" ".join(["baat"] * 45), "hi", "group") is False)
    check("v2669 gate ok short group",
          B._ai_reply_ok("hiee hero, aaj bade smart lag rahe ho",
                         "hi", "group") is True)
    check("v2669 gate roleplay long exempt",
          B._ai_reply_ok(" ".join(["baat"] * 45), "hi", "group",
                         roleplay=True) is True)
    # banned AI sawal variants
    for _q69 in ("aaj ka kya plan hai tumhara", "batao kya chal raha hai",
                 "din kaisa gaya tumhara", "kuch help chahiye kya",
                 "kaisa feel ho raha hai", "aaj kal kya kar rahe ho",
                 "what are your plans today", "how was your day",
                 "aaj ke plans kya hain", "plan kya hai aaj ka"):
        check(f"v2669 ai question banned: {_q69[:24]}",
              B._is_ai_question(_q69) is True
              and B._ai_reply_ok(_q69, "hi", "group") is False)
    check("v2669 natural specific question ok",
          B._ai_reply_ok("arre wo chai wali baat ka kya hua phir",
                         "chai pee raha hu", "group") is True)
    # game invite band, user maange to ok
    check("v2669 game invite rejected",
          B._ai_reply_ok("bore ho? chalo /wordguess khelte hain",
                         "bore ho raha hu", "group") is False)
    check("v2669 game invite ok when asked",
          B._ai_reply_ok("chalo /wordguess khelte hain, main ready hu",
                         "game khelna hai", "group") is True)
    check("v2669 prompt bans ai questions + game invite",
          "AI WALE SAWAL BAND" in B.AI_SYSTEM
          and "GAME KHELNE KO KHUD KABHI MAT BOLO" in B.AI_SYSTEM
          and "chalo kuch khelte hain" not in B.AI_SYSTEM)
    # auto game default OFF: challenge + math poster dono band
    B.DATA.setdefault("toggles", {})["auto_challenge"] = False
    _ch69 = {"msg_buffer": [{"bot": False, "ts": int(time.time())}] * 3}
    check("v2669 auto challenge off default",
          B._challenge_auto_eligible(-100690, _ch69) is False)
    check("v2669 blank data auto challenge off",
          B._blank_data()["toggles"]["auto_challenge"] is False)
    # opener pools: game invite / AI sawal nahi
    _pools69 = B.AUTOENGAGE_FUN + B.AUTOENGAGE_FLIRTY + B.GOOD_MORNING_LINES
    check("v2669 opener pools clean",
          not any(B._is_game_invite(ln) or B._is_ai_question(ln)
                  for ln in _pools69),
          str([ln for ln in _pools69
               if B._is_game_invite(ln) or B._is_ai_question(ln)]))
    _ae69 = {"autoengage_idx": 0}
    _openers69 = [B._autoengage_opener(_ae69) for _ in range(6)]
    check("v2669 autoengage never game",
          not any(o in B.AUTOENGAGE_GAME for o in _openers69),
          str(_openers69))
    # canned pools bhi AI sawal free
    check("v2669 canned pools no ai question",
          not any(B._is_ai_question(ln) for ln in
                  B.CHAT_HOW + B.CHAT_DEFAULT + B.CHAT_GREET))
    # chat_reply_ai end-to-end: lamba AI jawab group me chhota jayega
    _real_post69 = B._ai_post
    _real_key69 = B._ai_key_for
    B._ai_key_for = lambda p: "<redacted>"
    B._ai_post = lambda provider, model, messages: _long69
    _r69 = await B.chat_reply_ai("kuch batao", "Ravi", chat_id=-100691,
                                 user_id=111, chat_type="group",
                                 chat_title="moonlight")
    check("v2669 chat_reply_ai group short",
          len(_r69.split()) <= B.GROUP_REPLY_MAX_WORDS + 6, _r69)
    B._ai_post = lambda provider, model, messages: "aaj ka kya plan hai?"
    _r69b = await B.chat_reply_ai("hi", "Ravi", chat_id=-100691,
                                  user_id=111, chat_type="group",
                                  chat_title="moonlight")
    check("v2669 chat_reply_ai ai question never sent",
          not B._is_ai_question(_r69b), _r69b)
    B._ai_post = _real_post69
    B._ai_key_for = _real_key69

    # ---- v2.6.70: auto math wapas, challenge band hi rahega ----
    check("v2670 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    check("v2670 blank data auto math on, challenge off",
          B._blank_data()["toggles"]["auto_math"] is True
          and B._blank_data()["toggles"]["auto_challenge"] is False)
    _mg70 = -100700
    _now70 = int(time.time())
    B.DATA["recent"] = {str(_mg70): [
        {"u": 111, "n": "Tester", "t": "hi", "ts": _now70 - 30,
         "m": 1, "bot": False}]}
    B._chat_data(_mg70)["last_math_post"] = 0
    B._MATH_SINGLE.pop(_mg70, None)
    B.DATA.setdefault("toggles", {})["auto_challenge"] = False
    B.DATA["toggles"]["auto_math"] = True
    check("v2670 math picks group without challenge toggle",
          B._pick_math_group(_now70) == _mg70)
    _ch70 = {"msg_buffer": [{"bot": False, "ts": _now70}] * 3,
             "challenge_last_auto": 0}
    check("v2670 auto challenge still off",
          B._challenge_auto_eligible(_mg70, _ch70, _now70) is False)
    FakeMessage.outbox.clear()
    _posted70 = await B._math_poster_tick(_now70)
    check("v2670 math poster posts without challenge toggle",
          _posted70 is True
          and any("math question" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # time limit text me + msg_id stored; timeout pe message delete
    check("v2670 math question shows time limit",
          any("5 minute me jawab do" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    _st70 = B._MATH_SINGLE.get(_mg70) or {}
    check("v2670 math msg_id stored", bool(_st70.get("msg_id")), str(_st70))
    FakeApp.calls.clear()
    await B._math_single_timeout(_mg70, _st70.get("gid"), 0)
    check("v2670 math timeout deletes question + clears state",
          ("delete_messages", _mg70, [_st70.get("msg_id")]) in FakeApp.calls
          and _mg70 not in B._MATH_SINGLE, str(FakeApp.calls))
    # sahi jawab time pe: win flow, timeout baad me delete nahi karega
    B._chat_data(_mg70)["last_math_post"] = 0
    B.DATA["recent"] = {str(_mg70): [
        {"u": 111, "n": "Tester", "t": "hi", "ts": _now70 - 30,
         "m": 1, "bot": False}]}
    FakeMessage.outbox.clear()
    _posted70b = await B._math_poster_tick(_now70)
    _st70b = B._MATH_SINGLE.get(_mg70) or {}
    _won70 = await B.handle_math_answer(
        FakeMessage(str(_st70b.get("answer")), uid=111, name="Tester",
                    chat_id=_mg70))
    FakeApp.calls.clear()
    await B._math_single_timeout(_mg70, _st70b.get("gid"), 0)
    check("v2670 math winner in time, no delete after",
          _posted70b is True and _won70 is True
          and _mg70 not in B._MATH_SINGLE
          and not any(c[0] == "delete_messages" for c in FakeApp.calls),
          str(FakeApp.calls))
    B._MATH_SINGLE.pop(_mg70, None)
    B.DATA["recent"] = {}

    # --- v2.6.71: kata reply + punctuation + seedha gaali (Sanji live) ---
    check("v2671 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    check("v2671 exact live fragment fixed",
          B._fix_truncated_tail("wahi jo tune suna, d") == "wahi jo tune suna",
          B._fix_truncated_tail("wahi jo tune suna, d"))
    check("v2671 clean reply untouched",
          B._fix_truncated_tail("kuch ni aise hi bol rahi thi")
          == "kuch ni aise hi bol rahi thi")
    check("v2671 trailing conjunction dropped",
          B._fix_truncated_tail("chai pee rahi thi aur")
          == "chai pee rahi thi")
    check("v2671 pure fragment empty",
          B._fix_truncated_tail("d") == "")
    check("v2671 clean_chat_reply fragment+punct",
          B._clean_chat_reply("wahi jo tune suna, d")
          == "wahi jo tune suna",
          B._clean_chat_reply("wahi jo tune suna, d"))
    check("v2671 punctuation stripped",
          B._strip_chat_punctuation("arre, chai pee rahi thi. tu bata?")
          == "arre chai pee rahi thi tu bata?",
          B._strip_chat_punctuation("arre, chai pee rahi thi. tu bata?"))
    check("v2671 punctuation keeps decimal/link",
          B._strip_chat_punctuation("rate 1.5 hai") == "rate 1.5 hai"
          and "http" in B._strip_chat_punctuation("dekh https://x.y/a, b"))
    check("v2671 threat announcement detected",
          B._is_threat_announcement(
              "haramkhor, muh sambhal ke baat kar varna beizzati pakki hai 😂")
          and B._is_threat_announcement("varna dekh lena tu")
          and not B._is_threat_announcement("abe saale gaali deke hero ban raha hai"))
    check("v2671 gate rejects threat line",
          B._ai_reply_ok("muh sambhal ke baat kar varna beizzati pakki hai",
                         "abe chutiye", chat_type="group",
                         roast_back=True) is False)
    check("v2671 gate passes seedha gaali",
          B._ai_reply_ok("abe saale gaali deke hero ban raha hai pehle shakal dekh",
                         "abe chutiye", chat_type="group",
                         roast_back=True) is True)
    check("v2671 canned pools threat-free",
          not any(B._is_threat_announcement(x)
                  for x in B.CHAT_ROAST_BACK + B.EXPLICIT_DEFLECTS),
          str([x for x in B.CHAT_ROAST_BACK + B.EXPLICIT_DEFLECTS
               if B._is_threat_announcement(x)]))
    check("v2671 prompt punctuation+seedha gaali",
          "PUNCTUATION BAHUT KAM" in B.AI_SYSTEM
          and "seedhi gaali" in B.AI_SYSTEM
          and "beizzati pakki hai" in B.HUMAN_IDENTITY_RULES)
    # gaali input -> jawab me gaali hi (Sanji: bot gaaliyan use nahi kar rahi)
    check("v2671 gate roast bina gaali reject",
          B._ai_reply_ok("arre yaar itna gussa kyu hai chill kar na",
                         "abe chutiye", chat_type="group",
                         roast_back=True) is False)
    check("v2671 canned roast pool sab me gaali",
          all(B.is_gaali_text(x) for x in B.CHAT_ROAST_BACK),
          str([x for x in B.CHAT_ROAST_BACK if not B.is_gaali_text(x)]))
    _saved_post71 = B._ai_post
    try:
        B._ai_post = lambda p, m, msgs: "arre yaar chill kar na itna gussa kyu"
        _r71g = await B.chat_reply_ai("abe chutiya hai tu", "Ravi",
                                      chat_id=-971001, user_id=971001,
                                      chat_type="group", chat_title="G71")
        check("v2671 gaali input -> gaali jawab (sweet AI reject, canned)",
              B.is_gaali_text(_r71g), _r71g)
        B._ai_post = lambda p, m, msgs: "abe saale bakchod gaali deke hero ban raha hai"
        _r71a = await B.chat_reply_ai("abe chutiya hai tu", "Ravi",
                                      chat_id=-971002, user_id=971002,
                                      chat_type="group", chat_title="G71")
        check("v2671 gaali input -> AI gaali jawab pass",
              B.is_gaali_text(_r71a), _r71a)
        B._ai_post = lambda p, m, msgs: "hieee hero kya haal hai"
        _r71n = await B.chat_reply_ai("hello chulbuli", "Ravi",
                                      chat_id=-971003, user_id=971003,
                                      chat_type="group", chat_title="G71")
        check("v2671 normal input -> gaali nahi",
              not B.is_gaali_text(_r71n), _r71n)
    finally:
        B._ai_post = _saved_post71


    # --- v2.6.72: pehle last chats padho fir reply (Sanji Prince case) ---
    check("v2672 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    check("v2672 short msg detection",
          B._is_short_context_msg("??") and B._is_short_context_msg("haa")
          and B._is_short_context_msg("kyu")
          and not B._is_short_context_msg("Ksii ko wp number lena h international")
          and not B._is_short_context_msg("chulbuli kya kar rahi hai"))
    check("v2672 context-blind gate",
          B._is_context_blind_reply(
              "oye kya question mark laga rakha hai seedhe seedhe bol kya kehna hai",
              "??")
          and not B._is_context_blind_reply(
              "international number to mushkil hai prince",
              "??")
          and B._ai_reply_ok(
              "oye kya question mark laga rakha hai seedhe seedhe bol",
              "??", chat_type="group") is False)
    # Prince scenario: pehle asli baat, fir "??" — prompt me dono +
    # short-context instruction, bhari history/facts/cross ke bawajood
    # transcript reserve se bacha rahe (purana bug: budget <300, kat gaya)
    _g72 = -972001
    B.DATA["chats"][str(_g72)] = {"title": "Moon72", "msg_buffer": [
        {"u": 700 + _i, "n": f"Log{_i}", "t": "group me aam baat chal rahi hai " + "x" * 120,
         "ts": 1, "m": 8000 + _i, "bot": False} for _i in range(28)] + [
        {"u": 222, "n": "Prince", "t": "Ksii ko wp number lena h international",
         "ts": 2, "m": 8100, "bot": False},
        {"u": 222, "n": "Prince", "t": "??", "ts": 3, "m": 8101,
         "bot": False}]}
    B.DATA["history"][str(_g72)] = [
        {"u": "Prince", "t": "h" * 300, "c": _i % 2} for _i in range(24)]
    B.DATA["memory"]["222"] = {
        "name": "Prince", "facts": [f"fact number {_i} " + "y" * 60
                                    for _i in range(25)],
        "dm_exchanges": [{"u": "dm wali baat " + "z" * 150,
                          "b": "jawab " + "z" * 150} for _ in range(12)],
        "group_exchanges": [{"u": "group wali baat " + "z" * 150,
                             "b": "jawab " + "z" * 150} for _ in range(12)]}
    _cap72 = {}
    _saved72 = B._ai_post
    _saved_key72 = B._ai_key_for
    B._ai_key_for = lambda p: "<redacted>"
    try:
        def _post72(provider, model, messages):
            _cap72["messages"] = messages
            return "international wp number to paisa lagega prince"
        B._ai_post = _post72
        _r72 = await B.chat_reply_ai("??", "Prince", chat_id=_g72,
                                     user_id=222, chat_type="group",
                                     chat_title="Moon72")
        _sys72 = _cap72["messages"][0]["content"]
        check("v2672 prince prompt me pichli baat + transcript",
              "Ksii ko wp number lena h international" in _sys72
              and "GROUP KI AAKHRI BAATEIN" in _sys72
              and "PEHLE YE LAST CHATS PADHO" in _sys72, _sys72[:400])
        check("v2672 short-context block user ki pichli baat ke saath",
              "CHHOTA MESSAGE" in _sys72
              and "Prince ne isse pehle group me ye bola tha" in _sys72
              and "symbol" in _sys72)
        check("v2672 prompt cap ke andar, transcript reserve bacha",
              sum(len(m["content"]) for m in _cap72["messages"])
              <= B.AI_PROMPT_MAX_CHARS
              and len(_sys72) > 12000,
              str(sum(len(m["content"]) for m in _cap72["messages"])))
        check("v2672 jawab context se, symbol comment nahi",
              "international" in _r72 and "question mark" not in _r72, _r72)
        # greeting path pe bhi transcript
        _r72g = await B.chat_reply_ai("hii", "Prince", chat_id=_g72,
                                      user_id=222, chat_type="group",
                                      chat_title="Moon72")
        check("v2672 greeting path transcript included",
              "Ksii ko wp number lena h international"
              in _cap72["messages"][0]["content"])
        # named path pe bhi transcript
        await B.chat_reply_ai("chulbuli ye bata", "Prince", chat_id=_g72,
                              user_id=222, chat_type="group",
                              chat_title="Moon72")
        check("v2672 named path transcript included",
              "GROUP KI AAKHRI BAATEIN" in _cap72["messages"][0]["content"])
    finally:
        B._ai_post = _saved72
        B._ai_key_for = _saved_key72
    # msg_buffer: short + admin message record hota hai handler se
    _g72b = -972002
    B.DATA["chats"].pop(str(_g72b), None)
    await B.group_text_handler(FakeApp(), FakeMessage(
        "Ksii ko wp number lena h international", uid=222, name="Prince",
        chat_id=_g72b))
    await B.group_text_handler(FakeApp(), FakeMessage(
        "??", uid=222, name="Prince", chat_id=_g72b))
    _buf72 = B.DATA["chats"][str(_g72b)].get("msg_buffer", [])
    check("v2672 handler short msg buffer me record",
          [e["t"] for e in _buf72][-2:]
          == ["Ksii ko wp number lena h international", "??"], str(_buf72))
    # proactive picker: bina prior context ke "??" target nahi
    _now72 = int(time.time())
    B.DATA["recent"][str(_g72b)] = [
        {"u": 222, "n": "Prince", "t": "??", "ts": _now72, "m": 1,
         "bot": False}]
    B._chat_data(_g72b)["last_bot_spoke"] = 0
    check("v2672 proactive short bina context skip",
          B._pick_proactive_target(_g72b, _now72) is None)
    B.DATA["recent"][str(_g72b)] = [
        {"u": 222, "n": "Prince",
         "t": "Ksii ko wp number lena h international", "ts": _now72 - 60,
         "m": 1, "bot": False},
        {"u": 222, "n": "Prince", "t": "??", "ts": _now72, "m": 2,
         "bot": False}]
    _tgt72 = B._pick_proactive_target(_g72b, _now72)
    check("v2672 proactive short context ke saath target",
          _tgt72 is not None and _tgt72["t"] == "??", str(_tgt72))
    B.DATA["recent"].pop(str(_g72b), None)



    # --- v2.6.72b: Owner Panel buttons (Sanji: kaam kyu nahi kar rahe) ---
    # dispatch: har own: button data ka branch handler me hai
    import re as _re72
    _src72 = open(os.path.expanduser(
        "~/workspace/bot-copy-3in1/chulbuli-bot/bot.py")).read()
    _own_data72 = sorted(set(_re72.findall(
        r'callback_data=f?"own:([a-z_]+)', _src72)))
    _handler72 = _src72[_src72.index("async def owner_callbacks"):]
    _handler72 = _handler72[:_handler72.index("async def handle_owner_pending")]
    _missing72 = [a for a in _own_data72
                  if f'"{a}"' not in _handler72
                  and f'"{a}:' not in _handler72
                  and f'startswith("{a}' not in _handler72
                  and not (a.startswith("tg_")
                           and 'startswith("tg_")' in _handler72)
                  and a not in ("refresh",)]
    check("v2672 panel har button ka route hai", not _missing72,
          str(_missing72))
    check("v2672 panel refresh button + route",
          any(b.callback_data == "own:refresh"
              for row in B.owner_keyboard().inline_keyboard for b in row)
          and '"refresh"' in _handler72)
    # har main button simulate: edit hota hai, answer ek hi baar
    class _Q72(FakeCallbackQuery):
        async def answer(self, text=None, show_alert=False):
            if self.answers:
                raise Exception("QUERY_ID_INVALID")
            self.answers.append((text, show_alert))
    _panel_ok72 = []
    for _row72 in B.owner_keyboard().inline_keyboard:
        for _b72 in _row72:
            if _b72.callback_data in ("own:export", "own:cleanup",
                                      "own:gcheck", "own:groups"):
                continue  # slow/network wale alag se tested hain
            _m72 = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                               chat_id=B.OWNER_ID, ctype="private")
            _q72 = _Q72(_b72.callback_data, uid=B.OWNER_ID, name="Sanji",
                        message=_m72)
            await B.owner_callbacks(FakeApp(), _q72)
            _panel_ok72.append(_m72.text != "panel"
                               or _b72.callback_data == "own:refresh")
    check("v2672 panel saare main buttons edit karte hain",
          all(_panel_ok72) and len(_panel_ok72) >= 15, str(_panel_ok72))
    # MessageNotModified (same text refresh) = success, mara button nahi
    class _MNM72(FakeMessage):
        async def edit_text(self, text, **kwargs):
            raise B.MessageNotModified("same")
    _m72b = _MNM72("panel", uid=B.OWNER_ID, name="Sanji",
                   chat_id=B.OWNER_ID, ctype="private")
    _q72b = _Q72("own:refresh", uid=B.OWNER_ID, name="Sanji",
                 message=_m72b)
    await B.owner_callbacks(FakeApp(), _q72b)
    check("v2672 panel refresh not-modified success",
          len(_q72b.answers) == 1, str(_q72b.answers))
    # markdown parse fail -> plain retry
    class _MParse72(FakeMessage):
        async def edit_text(self, text, **kwargs):
            if kwargs.get("parse_mode") is None:
                raise Exception("ENTITY_PARSE")
            self.text = text
            return self
    _m72c = _MParse72("panel", uid=B.OWNER_ID, name="Sanji",
                      chat_id=B.OWNER_ID, ctype="private")
    await B.owner_callbacks(FakeApp(), _Q72(
        "own:stats", uid=B.OWNER_ID, name="Sanji", message=_m72c))
    check("v2672 panel markdown fail plain retry",
          "Bot Stats" in _m72c.text, _m72c.text[:60])
    # purana unknown button -> naya panel khulta hai, chup nahi
    _m72d = FakeMessage("purana panel", uid=B.OWNER_ID, name="Sanji",
                        chat_id=B.OWNER_ID, ctype="private")
    await B.owner_callbacks(FakeApp(), _Q72(
        "own:purana_button", uid=B.OWNER_ID, name="Sanji", message=_m72d))
    check("v2672 panel unknown button naya panel",
          "OWNER PANEL" in _m72d.text, _m72d.text[:60])
    # non-owner ko alert, panel nahi
    _m72e = FakeMessage("panel", uid=111, name="Tester",
                        chat_id=111, ctype="private")
    _q72e = _Q72("own:stats", uid=111, name="Tester", message=_m72e)
    await B.owner_callbacks(FakeApp(), _q72e)
    check("v2672 panel non-owner alert",
          _q72e.answers and _q72e.answers[0][1] is True
          and _m72e.text == "panel", str(_q72e.answers))


    # --- v2.6.73: Owner Panel buttons STILL mare the — asal root cause
    # music raw update handler tha. Pyrogram dispatcher group 0 me
    # registration order me chalta hai; RawUpdateHandler har update pe
    # bina filter match karke `break` kar deta tha, isliye uske baad
    # registered own:/mus:/duel:/fjcheck: buttons kabhi chale hi nahi
    # (menu:owner raw se pehle hai, isliye panel khul jata tha).
    # Fix: raw handler ContinuePropagation raise karta hai. Ye test
    # handler ko seedha NAHI bulata — poori dispatcher chain (asli
    # groups, asli order, asli regex filters) simulate karta hai.
    check("v2673 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    from pyrogram.handlers import (CallbackQueryHandler as _CBH73,
                                   RawUpdateHandler as _RUH73)
    from pyrogram.types import CallbackQuery as _CQ73, User as _User73
    from types import SimpleNamespace as _NS73

    async def _route73(data):
        q = _CQ73(client=B.app, id="1",
                  from_user=_User73(id=B.OWNER_ID, first_name="Sanji"),
                  chat_instance="x", data=data)
        for _grp73, _handlers73 in _REAL_DISPATCHER.groups.items():
            for _h73 in _handlers73:
                _args73 = None
                if isinstance(_h73, _CBH73):
                    try:
                        if await _h73.check(B.app, q):
                            _args73 = (q,)
                    except Exception:  # noqa: BLE001
                        continue
                elif isinstance(_h73, _RUH73):
                    _args73 = (_NS73(), {}, {})
                if _args73 is None:
                    continue
                try:
                    if isinstance(_h73, _RUH73):
                        await _h73.callback(B.app, *_args73)
                except B.ContinuePropagation:
                    continue
                return _h73.callback.__name__
        return None

    # har own: button (keyboard builder ki exact data) chain se
    # owner_callbacks tak pahunche + edit kare
    _own_route73 = []
    for _row73 in B.owner_keyboard().inline_keyboard:
        for _b73 in _row73:
            _winner73 = await _route73(_b73.callback_data)
            _own_route73.append(_winner73 == "owner_callbacks")
            if _b73.callback_data in ("own:export", "own:cleanup",
                                      "own:gcheck", "own:groups"):
                continue  # slow/network wale routing-only
            _m73 = FakeMessage("panel", uid=B.OWNER_ID, name="Sanji",
                               chat_id=B.OWNER_ID, ctype="private")
            _q73 = FakeCallbackQuery(_b73.callback_data, uid=B.OWNER_ID,
                                     name="Sanji", message=_m73)
            await B.owner_callbacks(FakeApp(), _q73)
            _own_route73.append(_m73.text != "panel"
                                or _b73.callback_data == "own:refresh")
    check("v2673 har own button full-chain se panel handler + edit",
          all(_own_route73) and len(_own_route73) >= 30,
          str(_own_route73))
    # baaki callbacks bhi apne handler tak (raw handler kisi ko na roke)
    _others73 = {
        "menu:owner": "menu_callbacks", "mus:pause": "music_callbacks",
        "duel:accept:1": "duel_callbacks",
        "fjcheck:123": "force_join_check_callback",
        "mode:flirty": "mode_callbacks", "lb:top": "leaderboard_callbacks",
        "rps:rock": "rps_callbacks", "sec:1": "secret_callbacks",
        "join:1": "join_callbacks", "cric:1": "cricket_callbacks",
        "bbet:1": "bbet_callbacks", "chess:join:1": "chess_join_callbacks",
        "mines:1": "mines_callbacks", "rp:1": "roleplay_callbacks",
    }
    _others_ok73 = {}
    for _d73, _exp73 in _others73.items():
        _others_ok73[_d73] = await _route73(_d73)
    check("v2673 baaki saare callbacks apne handler tak",
          _others_ok73 == _others73, str(_others_ok73))
    # raw handler khud ContinuePropagation raise kare (VC-end check ke
    # baad chain aage badhe)
    _raw_cont73 = False
    try:
        await B._music_bot_raw_update(B.app, _NS73(), {}, {})
    except B.ContinuePropagation:
        _raw_cont73 = True
    check("v2673 raw handler ContinuePropagation raise karta hai",
          _raw_cont73)


    # --- v2.6.74: DM pe chid/taunt band, sweet tone aur strong ---
    # Sanji live 2026-12-18: "dm me batane ka kya shauk hai yahan
    # sabke samne bol na agar dam hai" — bahut rude, DM se hi users
    # aate hain.
    check("v2674 version bumped", B.VERSION >= "2.6.74", B.VERSION)
    _dm_taunts74 = [
        "dm me batane ka kya shauk hai yahan sabke samne bol na agar dam hai 😏",
        "sabke samne bol na, dm me kyu chhup raha hai",
        "himmat hai to yahan bol, dm ka shauk kyu hai",
        "dm me bolne ka kya shauk hai tumhe",
    ]
    check("v2674 dm taunt gate exact live line + variants",
          all(B._is_dm_taunt(x) for x in _dm_taunts74)
          and all(not B._ai_reply_ok(x, "dm me baat karte hai",
                                     chat_type="group")
                  for x in _dm_taunts74))
    check("v2674 dm taunt gaali mode me bhi reject",
          not B._ai_reply_ok(_dm_taunts74[0], "abe saale",
                             chat_type="group", roast_back=True))
    check("v2674 challenge lines normal chat me rude gate",
          B._reply_too_rude("agar dam hai to bol ke dikha")
          and not B._ai_reply_ok("himmat hai to yahan bol na",
                                 "hello", chat_type="group"))
    _dm_sweet74 = [B.chat_reply_text(x) for x in (
        "dm me baat karte hai", "tumse dm me kuch batana hai",
        "chulbuli dm me aaja", "inbox me baat karein")]
    check("v2674 dm mention pe sweet canned jawab, taunt nahi",
          all(x in B.CHAT_DM for x in _dm_sweet74)
          and all(not B._is_dm_taunt(x) and not B._reply_too_rude(x)
                  for x in _dm_sweet74), str(_dm_sweet74))
    check("v2674 sweet dm AI reply gate pass",
          B._ai_reply_ok("haa aaja DM me, wahan aaram se baat karte hain",
                         "dm me baat karte hai", chat_type="group"))
    _pools74 = (B.CHAT_DM + B.CHAT_DEFAULT + B.CHAT_HOW + B.CHAT_GREET
                + B.DM_INVITE_LINES)
    check("v2674 canned pools dm-taunt/challenge clean",
          all(not B._is_dm_taunt(x) for x in _pools74),
          str([x for x in _pools74 if B._is_dm_taunt(x)]))
    check("v2674 prompt DM positive + taunt band",
          "DM HAMESHA POSITIVE" in B.AI_SYSTEM
          and "haa aaja DM me" in B.AI_SYSTEM
          and "DM pe chidna" in B.HUMAN_IDENTITY_RULES
          and "DM hamesha positive" in B.CHARACTER_CARD)
    check("v2674 gaali-back ab bhi gaali ke saath pass",
          B._ai_reply_ok("abe saale bakchod, gaali deke hero ban raha hai",
                         "abe chutiye", chat_type="group",
                         roast_back=True)
          and B.is_gaali_text(B.chat_reply_text("abe saale chutiye")))
    check("v2674 normal sweet reply pass",
          B._ai_reply_ok("arre waah, tumse baat karke mood achha ho gaya",
                         "hello", chat_type="group"))

    # --- v2.6.76: coins par NO limit (Sanji), display/message safe ---
    check("v2676 version", B.VERSION in ("2.6.76", "2.6.77", "2.6.78", "2.6.79", "2.6.80", "2.6.81", "2.6.82", "2.6.83", "2.6.84", "2.6.85", "2.6.86", "2.6.87", "2.6.88", "2.6.89", "2.6.90", "2.6.91", "2.6.92", "2.6.93", "2.6.94", "2.6.95", "2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)
    _huge = int("9" * 500)
    _u76 = {"coins": 1000, "bank": 0}
    check("v2676 add_coins huge amount pura judta hai",
          B.add_coins(_u76, _huge) == 1000 + _huge)
    check("v2676 add_coins huge negative floor 0",
          B.add_coins(_u76, -_huge * 2) == 0)
    check("v2676 normalize huge str/int bina limit",
          B.normalize_coins("9" * 500) == _huge
          and B.normalize_coins(_huge) == _huge
          and B.normalize_coins(-5) == 0 and B.normalize_coins("abc") == 0)
    check("v2676 fmt huge scientific chhota",
          B.fmt_coins(_huge) == "$9.99e+499"
          and len(B.fmt_coins(_huge)) < 20
          and B.fmt_coins(1234567) == "$1,234,567")
    _u76b = {"coins": _huge, "bank": _huge}
    B._normalize_user_economy(_u76b)
    check("v2676 purana bada balance load par waisa hi",
          _u76b == {"coins": _huge, "bank": _huge})
    check("v2676 safe message lambai kata hua",
          len(B._safe_message_text("9" * 10000)) <= 4000
          and B._safe_message_text("chhota") == "chhota")
    check("v2676 normal coins waisa hi",
          B.add_coins({"coins": 100}, 50) == 150)


    # --- v2.6.78: purana prompt wapas (Sanji: naya cancel), gaali mazboot ---
    check("v2678 version", B.VERSION in ("2.6.78", "2.6.79", "2.6.80", "2.6.81", "2.6.82", "2.6.83", "2.6.84", "2.6.85", "2.6.86", "2.6.87", "2.6.88", "2.6.89", "2.6.90", "2.6.91", "2.6.92", "2.6.93", "2.6.94", "2.6.95", "2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)
    check("v2678 purana prompt wapas, naya gaya",
          "You are Chulbuli, a real sweet desi girl" in B.AI_SYSTEM
          and "TONE KA SWITCH" not in B.AI_SYSTEM
          and len(B.AI_SYSTEM) > 9000, str(len(B.AI_SYSTEM)))
    check("v2678 prompt gaali examples maa-behen",
          "apni maa se mang jaake" in B.AI_SYSTEM
          and "apni behen ko bol jaake" in B.AI_SYSTEM
          and "GAALI KA JAWAB GAALI SE HI" in B.AI_SYSTEM
          and "warning, lecture ya AI jaisa jawab" in B.AI_SYSTEM)
    check("v2678 roast context warning band + examples",
          "WARNING AI JAISE JAWAB BILKUL NAHI" in B._roast_back_context("Ravi")
          and "apni maa se mang jaake" in B._roast_back_context("Ravi")
          and "maa-behen wali sexual gaali" not in B._roast_back_context("Ravi"))
    _warn78 = ["aisi baat mat karo, tameez se baat karo",
               "sharam nahi aati tumhe, ye galat hai",
               "main aisi baat nahi karti, please respect karo",
               "gaali mat do yaar, shant ho jao"]
    check("v2678 warning line gate reject gaali mode me",
          all(not B._ai_reply_ok(x, "abe madarchod", chat_type="group",
                                 roast_back=True) for x in _warn78))
    _gaali78 = ["abe saale chutiye, apni maa se mang jaake, mere saamne bakchodi mat kar",
                "abe bhenchod, ye sab apni maa ko bol, mujhe gaali dega to dugni milegi saale",
                "abe haramkhor, ye apni behen ko bol jaake, saale teri aukaat yahi hai",
                "abe bsdk tu chup kar saale, gaali me mujhse jeetega kya bakchod"]
    check("v2678 maa-behen gaali jawab gate pass",
          all(B._ai_reply_ok(x, "abe madarchod", chat_type="group",
                             roast_back=True) for x in _gaali78),
          str([x for x in _gaali78 if not B._ai_reply_ok(
              x, "abe madarchod", chat_type="group", roast_back=True)]))
    check("v2678 crude gaali shabd jawab me gate pass, proposition reject",
          B._ai_reply_ok("abe chutiye, apni chut apni maa ko dikha jaake saale",
                         "chut de", chat_type="group", roast_back=True)
          and not B._ai_reply_ok("abe saale, sex karte hain chal",
                                 "abe madarchod", chat_type="group",
                                 roast_back=True))
    check("v2678 explicit deflects seedhi gaali, warning nahi",
          all(B.is_gaali_text(x) and not B.is_explicit_text(x)
              for x in B.EXPLICIT_DEFLECTS)
          and any("apni maa se mang" in x for x in B.EXPLICIT_DEFLECTS)
          and not any(w in " ".join(B.EXPLICIT_DEFLECTS).lower()
                      for w in ("tameez", "sharam", "gutter", "respect")))
    check("v2678 normal sweet chat par gaali gate ab bhi band",
          not B._ai_reply_ok("abe saale chutiye bakchod", "hello",
                             chat_type="group")
          and B._ai_reply_ok("arre waah, tumse baat karke mood achha ho gaya",
                             "hello", chat_type="group"))



    # --- v2.6.79: redeem codes scope/uses/expiry + Owner Panel ---
    check("v2679 version", B.VERSION >= "2.6.91", B.VERSION)
    _rc_owner = B.OWNER_ID
    B.DATA["chats"]["-100777001"] = {"title": "Moonlight Test", "msgs": {}, "warns": {}}
    B.DATA["chats"]["-100777002"] = {"title": "Dusra Group", "msgs": {}, "warns": {}}
    _kb79 = [b.callback_data for row in B.owner_keyboard().inline_keyboard for b in row]
    check("v2679 panel redeem button", "own:redeem" in _kb79, str(_kb79))
    # panel chain: list -> new -> selected group -> uses -> expiry -> amount
    _msg79 = FakeMessage("/start", uid=_rc_owner, name="Sanji", chat_id=_rc_owner, ctype="private")
    for _cb in ("own:redeem", "own:rcnew", "own:rcscope:group",
                "own:rcgroup:-100777001", "own:rcuses:2", "own:rcexp:86400"):
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(_cb, uid=_rc_owner, name="Sanji", message=_msg79))
    check("v2679 panel chain pending amount",
          B.OWNER_PENDING.get(_rc_owner) == "rc_amount"
          and B._RC_DRAFT.get("scope") == "group"
          and B._RC_DRAFT.get("group_id") == -100777001
          and B._RC_DRAFT.get("uses") == 2
          and B._RC_DRAFT.get("expiry_secs") == 86400,
          str((B.OWNER_PENDING, B._RC_DRAFT)))
    FakeMessage.outbox.clear()
    await B.handle_owner_pending(FakeMessage("7000 MOON7000", uid=_rc_owner, name="Sanji",
                                             chat_id=_rc_owner, ctype="private"))
    _e79 = B.DATA["gift_codes"].get("MOON7000") or {}
    check("v2679 panel code bana scope/uses/expiry",
          _e79.get("amount") == 7000 and _e79.get("uses") == 2
          and _e79.get("scope") == "group" and _e79.get("group_id") == -100777001
          and _e79.get("expires_at", 0) > B.time.time() + 80000
          and any("MOON7000" in t for _, t in FakeMessage.outbox), str(_e79))
    # scope ke bahar: DM aur dusra group mana, sahi group chalega
    _b79 = B.get_user(7901)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem MOON7000", uid=7901, name="A",
                                           chat_id=7901, ctype="private"))
    check("v2679 selected group DM mana",
          B.get_user(7901)["coins"] == _b79
          and any("Moonlight Test" in t for _, t in FakeMessage.outbox), str(FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem MOON7000", uid=7901, name="A", chat_id=-100777002))
    check("v2679 dusra group mana", B.get_user(7901)["coins"] == _b79
          and any("Moonlight Test" in t for _, t in FakeMessage.outbox))
    await B.cmd_redeem(client, FakeMessage("/redeem MOON7000", uid=7901, name="A", chat_id=-100777001))
    check("v2679 sahi group redeem", B.get_user(7901)["coins"] == _b79 + 7000)
    await B.cmd_redeem(client, FakeMessage("/redeem MOON7000", uid=7902, name="B", chat_id=-100777001))
    _b79c = B.get_user(7903)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem MOON7000", uid=7903, name="C", chat_id=-100777001))
    check("v2679 uses limit khatam", B.get_user(7903)["coins"] == _b79c
          and any("uses khatam" in t for _, t in FakeMessage.outbox))
    # Only DM + no expiry (panel chain, custom uses)
    for _cb in ("own:rcnew", "own:rcscope:dm", "own:rcuses:custom"):
        await B.owner_callbacks(client, FakeCallbackQuery(_cb, uid=_rc_owner, name="Sanji", message=_msg79))
    await B.handle_owner_pending(FakeMessage("3", uid=_rc_owner, name="Sanji",
                                             chat_id=_rc_owner, ctype="private"))
    await B.owner_callbacks(client, FakeCallbackQuery("own:rcexp:0", uid=_rc_owner, name="Sanji", message=_msg79))
    await B.handle_owner_pending(FakeMessage("1000 DMONLY", uid=_rc_owner, name="Sanji",
                                             chat_id=_rc_owner, ctype="private"))
    _dm79 = B.DATA["gift_codes"].get("DMONLY") or {}
    check("v2679 dm code custom uses no expiry",
          _dm79.get("scope") == "dm" and _dm79.get("uses") == 3
          and _dm79.get("expires_at") == 0, str(_dm79))
    _b79d = B.get_user(7904)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem DMONLY", uid=7904, name="D", chat_id=-100777001))
    check("v2679 dm code group me mana", B.get_user(7904)["coins"] == _b79d
          and any("DM me hi hoga" in t and "group me nahi" in t for _, t in FakeMessage.outbox))
    await B.cmd_redeem(client, FakeMessage("/redeem DMONLY", uid=7904, name="D",
                                           chat_id=7904, ctype="private"))
    check("v2679 dm code DM me chala", B.get_user(7904)["coins"] == _b79d + 1000)
    # All Groups: DM mana, koi bhi group chalega; expiry khatam wala mana
    _c79, _err79 = B._rc_create(500, 5, scope="all", expiry_secs=3600, custom="ALLGRP")
    _b79e = B.get_user(7905)["coins"]
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem ALLGRP", uid=7905, name="E",
                                           chat_id=7905, ctype="private"))
    check("v2679 all groups DM mana", B.get_user(7905)["coins"] == _b79e
          and any("group me hi hoga" in t and "DM me nahi" in t for _, t in FakeMessage.outbox))
    await B.cmd_redeem(client, FakeMessage("/redeem ALLGRP", uid=7905, name="E", chat_id=-100777002))
    check("v2679 all groups group chala", B.get_user(7905)["coins"] == _b79e + 500)
    B.DATA["gift_codes"]["ALLGRP"]["expires_at"] = int(B.time.time()) - 10
    FakeMessage.outbox.clear()
    await B.cmd_redeem(client, FakeMessage("/redeem ALLGRP", uid=7906, name="F", chat_id=-100777002))
    check("v2679 expired mana", any("time khatam" in t for _, t in FakeMessage.outbox))
    # purana code (scope nahi) har jagah; scope badalna + delete panel se
    B.DATA["gift_codes"]["OLDCODE"] = {"amount": 100, "uses": 1, "used_by": []}
    _b79f = B.get_user(7907)["coins"]
    await B.cmd_redeem(client, FakeMessage("/redeem OLDCODE", uid=7907, name="G",
                                           chat_id=7907, ctype="private"))
    check("v2679 purana code DM chala", B.get_user(7907)["coins"] == _b79f + 100)
    await B.owner_callbacks(client, FakeCallbackQuery("own:rcset:DMONLY:all", uid=_rc_owner, name="Sanji", message=_msg79))
    check("v2679 panel scope badla", B.DATA["gift_codes"]["DMONLY"]["scope"] == "all")
    await B.owner_callbacks(client, FakeCallbackQuery("own:rcdel:DMONLY", uid=_rc_owner, name="Sanji", message=_msg79))
    check("v2679 panel delete", "DMONLY" not in B.DATA["gift_codes"])
    check("v2679 list text scope/expiry",
          "MOON7000" in B._rc_list_text() and "Moonlight Test" in B._rc_list_text())

    # v2.6.79 history: kisne, kahan, kab
    _hist79 = B.DATA["gift_codes"]["MOON7000"].get("history") or []
    check("v2679 history save group",
          len(_hist79) == 2 and _hist79[0]["uid"] == 7901
          and _hist79[0]["kind"] == "group"
          and _hist79[0]["chat_id"] == -100777001 and _hist79[0]["ts"] > 0,
          str(_hist79))
    _ht79 = B._rc_history_text("MOON7000")
    check("v2679 history text", "7901" in _ht79 and "redeem history" in _ht79, _ht79)
    FakeMessage.edits.clear()
    await B.owner_callbacks(client, FakeCallbackQuery("own:rchist:MOON7000", uid=_rc_owner, name="Sanji", message=_msg79))
    check("v2679 panel history khula",
          any("redeem history" in t for _, t, _ in FakeMessage.edits), str(FakeMessage.edits))
    _c79b, _ = B._rc_create(100, 1, scope="dm", custom="HISTDM")
    await B.cmd_redeem(client, FakeMessage("/redeem HISTDM", uid=7908, name="H",
                                           chat_id=7908, ctype="private"))
    check("v2679 history DM kind",
          (B.DATA["gift_codes"]["HISTDM"].get("history") or [{}])[0].get("kind") == "dm"
          and "💬 DM" in B._rc_history_text("HISTDM"))
    B.DATA["gift_codes"].pop("HISTDM", None)

    for _k79 in ("MOON7000", "ALLGRP", "OLDCODE"):
        B.DATA["gift_codes"].pop(_k79, None)


    # --- v2.6.80: Clone Bot ---
    check("v2680 version", B.VERSION >= "2.6.91", B.VERSION)
    check("v2680 dispatch clone/mybots",
          DISPATCH_MAP.get("clone") == "cmd_clone"
          and DISPATCH_MAP.get("mybots") == "cmd_clone",
          str({k: DISPATCH_MAP.get(k) for k in ("clone", "mybots")}))
    _menu80 = [b.callback_data for row in B.main_menu_keyboard(8001).inline_keyboard
               for b in row if b.callback_data]
    check("v2680 menu clone buttons",
          "clone:new" in _menu80 and "clone:manage" in _menu80, str(_menu80))
    check("v2680 main par credit nahi", B._credit_line() == "")

    # DATA proxy wapas lagao (tests ne plain dict rakha tha) taaki clone
    # ctx ka data sach me alag dikhe, jaise production me hota hai.
    _saved_data80 = B.DATA
    B._MAIN_CTX.data = _saved_data80
    B.DATA = B._DataProxy()
    _saved_getme80 = B._botapi_get_me
    _saved_start80 = B._start_clone
    _fake_me80 = {}
    B._botapi_get_me = lambda tok: _fake_me80[tok]
    async def _fake_start80(bid):
        _e = B._clone_registry().get(str(bid)) or {}
        _c = B._clone_ctx_for(bid, _e)
        _c.running = True
        return True, ""
    B._start_clone = _fake_start80
    try:
        _bad80 = await B._validate_bot_token("galat-token")
        check("v2680 galat token error", bool(_bad80[2]) and _bad80[0] == 0,
              str(_bad80))
        _tok1 = "8001001:AAE" + "x" * 32
        _tok2 = "8001002:AAE" + "y" * 32
        _tok3 = "8001003:AAE" + "z" * 32
        _fake_me80[_tok1] = {"id": 8001001, "username": "CloneOneBot"}
        _fake_me80[_tok2] = {"id": 8001002, "username": "CloneTwoBot"}
        _fake_me80[_tok3] = {"id": 8001003, "username": "CloneThreeBot"}
        _c1 = await B._create_clone(8001, _tok1)
        check("v2680 clone bana", _c1 == (8001001, "CloneOneBot", ""), str(_c1))
        _cdup = await B._create_clone(8002, _tok1)
        check("v2680 duplicate clone roka", "pehle se" in _cdup[2], str(_cdup))
        _c2 = await B._create_clone(8001, _tok2)
        check("v2681 limit 1 roka", "limit" in _c2[2]
              and "8001002" not in B._clone_registry(), str(_c2))
        check("v2680 registry main me",
              "8001001" in B._main_data().get("clones", {}))
        check("v2680 manage sirf apna",
              "CloneOneBot" in B._manage_text(8001)
              and "CloneOneBot" not in B._manage_text(8999)
              and "CloneOneBot" in B._manage_text(B.OWNER_ID))
        # data isolation + credit + permission, clone ctx me
        _ctx80 = B._clone_ctx_for(8001001, B._clone_registry()["8001001"])
        _tok_ctx80 = B._CTX_VAR.set(_ctx80)
        try:
            check("v2680 clone credit line",
                  "Main bot: @ChulbuliGameBot" in B._credit_line())
            _kb80 = [b.text for row in B.main_menu_keyboard(8001).inline_keyboard
                     for b in row]
            check("v2680 clone menu credit button + My Bot Panel",
                  any("Main bot: @ChulbuliGameBot" in t for t in _kb80)
                  and any("My Bot Panel" in t for t in _kb80), str(_kb80))
            _u80 = B.get_user(8001, "CloneOwner")
            _u80["coins"] = 777777
            _u80["dm"] = True
            B.save_data()
            _code80, _err80 = B._rc_create(500, 5, scope="dm", custom="CLONEONLY")
            check("v2680 clone redeem bana", _code80 == "CLONEONLY", str(_err80))
            # clone owner: allowed panel actions
            FakeMessage.edits.clear()
            _msg80 = FakeMessage("panel", uid=8001, chat_id=8001, ctype="private")
            await B.owner_callbacks(client, FakeCallbackQuery(
                "own:redeem", uid=8001, message=_msg80))
            check("v2680 clone owner redeem panel khula",
                  any("Redeem Codes" in t for _, t, _ in FakeMessage.edits),
                  str(FakeMessage.edits))
            FakeMessage.edits.clear()
            await B.owner_callbacks(client, FakeCallbackQuery(
                "own:users", uid=8001, message=_msg80))
            _users_kb80 = str(FakeMessage.edits)
            check("v2680 clone owner users dekhe, ban button nahi",
                  "Top DM Users" in _users_kb80 and "own:ban" not in _users_kb80,
                  _users_kb80[:200])
            # clone owner: band actions
            for _act80 in ("own:key", "own:prompt", "own:toggles",
                           "own:export", "own:give", "own:clones",
                           "own:betluck", "own:ban"):
                FakeMessage.edits.clear()
                _q80 = FakeCallbackQuery(_act80, uid=8001, message=_msg80)
                await B.owner_callbacks(client, _q80)
                check(f"v2680 clone owner {_act80} band",
                      any(a and "main owner" in a for a, _ in _q80.answers)
                      and not FakeMessage.edits,
                      str((_q80.answers, FakeMessage.edits))[:200])
            for _cmd80 in ("/export", "/import", "/addsudo 123"):
                FakeMessage.outbox.clear()
                await getattr(B, "cmd_" + _cmd80.split()[0][1:])(
                    client, FakeMessage(_cmd80, uid=8001, chat_id=8001,
                                        ctype="private"))
                check(f"v2680 clone owner {_cmd80} band",
                      any("sirf owner" in t for _, t in FakeMessage.outbox),
                      str(FakeMessage.outbox)[:150])
            # main owner ko clone par bhi full panel
            FakeMessage.edits.clear()
            await B.owner_callbacks(client, FakeCallbackQuery(
                "own:back", uid=B.OWNER_ID, message=_msg80))
            check("v2680 sanji ko clone par full panel",
                  any("OWNER PANEL" in t for _, t, _ in FakeMessage.edits),
                  str(FakeMessage.edits)[:200])
            # clone /start credit
            FakeMessage.outbox.clear()
            await B.cmd_start_help(client, FakeMessage(
                "/start", uid=8005, chat_id=8005, ctype="private"))
            check("v2680 clone start credit",
                  any("Main bot: @ChulbuliGameBot" in t
                      for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:200])
            # clone broadcast sirf clone ke users ko
            FakeMessage.outbox.clear()
            _bc80 = await B.do_broadcast("clone hello", targets="users")
            _sent80 = [cid for cid, t in FakeMessage.outbox if t == "clone hello"]
            check("v2680 clone broadcast sirf apne DM users",
                  _bc80["u_ok"] == 2 and sorted(_sent80) == [8001, 8005],
                  str((_bc80, _sent80)))
        finally:
            B._CTX_VAR.reset(_tok_ctx80)
        check("v2680 main data alag",
              B._main_data()["users"].get("8001", {}).get("coins") != 777777
              and "CLONEONLY" not in B._main_data().get("gift_codes", {}))
        check("v2680 clone data file alag",
              os.path.exists(B._clone_data_file(8001001)))
        # handler copy: saare main handlers clone par, ctx set hota hai
        class _FakeCloneClient:
            def __init__(self):
                self.added = []
            def add_handler(self, handler, group=0):
                self.added.append((group, handler))
        _fc80 = _FakeCloneClient()
        _n80 = B._attach_clone_handlers(_ctx80, _fc80)
        check("v2680 handler copy 200+", _n80 >= 200, str(_n80))
        _seen80 = {}
        async def _probe80(c, m):
            _seen80["key"] = B.cur_ctx().key
        _wrapped80 = B._wrap_clone_handler(_ctx80, _probe80)
        await _wrapped80(client, _msg80)
        check("v2680 wrapper ctx set", _seen80.get("key") == "8001001"
              and B.cur_ctx().key == "main", str(_seen80))
        # token pending: message delete, token reply me nahi
        B._CLONE_PENDING[8007] = True
        _fake_me80["8001007:AAE" + "w" * 32] = {"id": 8001007,
                                                 "username": "PendingBot"}
        FakeMessage.outbox.clear()
        _handled80 = await B.handle_clone_pending(FakeMessage(
            "8001007:AAE" + "w" * 32, uid=8007, chat_id=8007,
            ctype="private"))
        check("v2684 token sahi, naam step aaya, clone abhi nahi bana",
              _handled80
              and any("Token sahi hai" in t and "PendingBot" in t
                      for _, t in FakeMessage.outbox)
              and not any("AAE" + "w" * 10 in t for _, t in FakeMessage.outbox)
              and "8001007" not in B._clone_registry()
              and B._CLONE_WIZARD.get(8007, {}).get("step") == "name_choice",
              str(FakeMessage.outbox)[:300])
        # Default naam -> All Default features -> clone taiyaar + summary
        _msg84d = FakeMessage("panel", uid=8007, chat_id=8007,
                              ctype="private")
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizname:default", uid=8007, message=_msg84d))
        check("v2685 default naam, boy/girl step aaya",
              any("boy banana hai ya girl" in t and "Chulbuli" in t
                  for _, t, _ in FakeMessage.edits)
              and B._CLONE_WIZARD[8007]["step"] == "gender_choice"
              and "8001007" not in B._clone_registry(),
              str(FakeMessage.edits)[:200])
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizgender:girl", uid=8007, message=_msg84d))
        check("v2685 girl chuna, features choice aaya",
              B._CLONE_WIZARD[8007]["gender"] == "girl"
              and any("Features chunno" in t
                      for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizfeatures:default", uid=8007, message=_msg84d))
        _e84d = B._clone_registry().get("8001007") or {}
        check("v2684 all default clone bana + summary",
              _e84d.get("username") == "PendingBot"
              and B._clone_display_name(_e84d) == "Chulbuli"
              and B._clone_gender(_e84d) == "girl"
              and all(B._clone_feature_on(k, _e84d)
                      for k in B.CLONE_FEATURES)
              and 8007 not in B._CLONE_WIZARD
              and any("Clone taiyaar hai" in t and "PendingBot" in t
                      and "4 din free" in t
                      and "Main bot: @ChulbuliGameBot" in t
                      for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:300])
        # owner panel clones list
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:clones", uid=B.OWNER_ID,
            message=FakeMessage("panel", uid=B.OWNER_ID,
                                chat_id=B.OWNER_ID, ctype="private")))
        check("v2680 owner clones list",
              any("Clone Bots" in t and "CloneOneBot" in t
                  for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])

        # --- v2.6.81: 1 clone, 4 din free AI, apni keys, menu ---
        check("v2681 version", B.VERSION >= "2.6.91", B.VERSION)
        check("v2681 clone limit 1", B._clone_limit() == 1)
        _e81 = B._clone_registry()["8001001"]
        check("v2681 free AI 4 din set",
              _e81.get("ai_free_until", 0) > B.time.time() + 3.9 * 86400
              and B._clone_ai_days_left(_e81) == 4
              and "4 din" in B._clone_ai_status_text(_e81), str(_e81.get("ai_free_until")))
        _urls81 = [b.url for row in B.main_menu_keyboard(8001).inline_keyboard
                   for b in row if getattr(b, "url", None)]
        check("v2681 main add to group button",
              any("ChulbuliGameBot?startgroup=true" in u for u in _urls81),
              str(_urls81))
        # countdown notice: main + clone dono par, ek din ek baar
        class _FakeSend81:
            def __init__(self): self.sent = []
            async def send_message(self, cid, text, **kw):
                self.sent.append((cid, text))
        _main_fake81, _clone_fake81 = _FakeSend81(), _FakeSend81()
        _saved_main_client81 = B._MAIN_CLIENT
        B._MAIN_CLIENT = _main_fake81
        _ctx81 = B._clone_ctx_for(8001001, _e81)
        _ctx81.client, _ctx81.running = _clone_fake81, True
        try:
            _n81 = await B._send_clone_ai_notices(
                now=_e81["created"] + 86400 + 60)
            check("v2681 countdown 3 din dono par",
                  _n81 >= 1 and len(_main_fake81.sent) >= 1
                  and len(_clone_fake81.sent) == 1
                  and "3 din me" in _main_fake81.sent[0][1]
                  and "apni AI API key" in _main_fake81.sent[0][1]
                  and "Owner se contact" in _main_fake81.sent[0][1],
                  str((_n81, _main_fake81.sent)))
            check("v2681 countdown dobara nahi",
                  await B._send_clone_ai_notices(
                      now=_e81["created"] + 86400 + 120) == 0)
        finally:
            B._MAIN_CLIENT = _saved_main_client81
        # expiry: main key clone par band, features chalein
        _saved_keys81 = dict(B._main_data().get("ai_keys") or {})
        B._main_data().setdefault("ai_keys", {})["gemini"] = "AIza" + "m" * 30
        _e81["ai_free_until"] = int(B.time.time()) - 10
        _tok81 = B._CTX_VAR.set(_ctx81)
        try:
            check("v2681 expiry par main key band",
                  B._ai_key_for("gemini") == ""
                  and not B._clone_ai_free_active())
            check("v2681 expiry par AI canned (None)",
                  await B.ai_chat_reply("hello dost", "A", 8001, 8001,
                                        "private") is None)
            _rc81, _rerr81 = B._rc_create(100, 1, scope="dm",
                                          custom="AFTEREXPIRY")
            check("v2681 expiry par redeem/features chalein",
                  _rc81 == "AFTEREXPIRY" and B.get_user(8001)["coins"] > 0,
                  str(_rerr81))
            B.DATA["gift_codes"].pop("AFTEREXPIRY", None)
        finally:
            B._CTX_VAR.reset(_tok81)
        check("v2681 main par key chalti rahe",
              B._ai_key_for("gemini") == "AIza" + "m" * 30)
        # owner limit badhao / no limit / reset
        _st81 = B._owner_extend_clone_ai(8001001, "1")
        check("v2681 owner +1 din", B._clone_ai_free_active(_e81)
              and B._clone_ai_days_left(_e81) == 1, _st81)
        B._owner_extend_clone_ai(8001001, "nolimit")
        check("v2681 owner no limit", B._clone_ai_days_left(_e81) == -1
              and "No Limit" in B._clone_ai_status_text(_e81))
        B._owner_extend_clone_ai(8001001, "reset")
        check("v2681 owner 4 din reset", B._clone_ai_days_left(_e81) == 4)
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:cloneai:8001001:7", uid=B.OWNER_ID,
            message=FakeMessage("panel", uid=B.OWNER_ID,
                                chat_id=B.OWNER_ID, ctype="private")))
        check("v2681 owner panel +7 din",
              _e81["ai_free_until"] > B.time.time() + 10 * 86400
              and any("cloneai" in str(m) for _, _, m in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        check("v2681 owner list me bacha time",
              "din bache" in B._owner_clones_text())
        # apni keys: guide flow + save + test + error
        _saved_post81 = B._ai_post
        B._ai_post = lambda prov, model, msgs: "hi dost"
        try:
            _msg81 = FakeMessage("panel", uid=8001, chat_id=8001,
                                 ctype="private")
            FakeMessage.edits.clear()
            await B.clone_callbacks(client, FakeCallbackQuery(
                "clone:keys:8001001", uid=8001, message=_msg81))
            check("v2681 keys screen providers",
                  any("Add Your Own API Keys" in t and "Gemini" in t
                      and "OpenRouter" in t and "Groq" in t
                      and "Mistral" in t for _, t, _ in FakeMessage.edits),
                  str(FakeMessage.edits)[:200])
            FakeMessage.edits.clear()
            await B.clone_callbacks(client, FakeCallbackQuery(
                "clone:keyguide:8001001:gemini", uid=8001, message=_msg81))
            check("v2681 gemini guide step by step",
                  any("Create API key" in t and "aistudio" in str(m)
                      for _, t, m in FakeMessage.edits),
                  str(FakeMessage.edits)[:200])
            await B.clone_callbacks(client, FakeCallbackQuery(
                "clone:keyadd:8001001:gemini", uid=8001, message=_msg81))
            check("v2681 key pending set",
                  B._CLONE_KEY_PENDING.get(8001) == ("8001001", "gemini"))
            FakeMessage.outbox.clear()
            _own_gem81 = "AIza" + "o" * 30
            await B.handle_clone_key_pending(FakeMessage(
                _own_gem81, uid=8001, chat_id=8001, ctype="private"))
            check("v2681 apni gemini key lagi, reply me key nahi",
                  B._clone_own_keys(_e81).get("gemini") == _own_gem81
                  and any("test bhi pass" in t for _, t in FakeMessage.outbox)
                  and not any(_own_gem81 in t for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:200])
            _tok81 = B._CTX_VAR.set(_ctx81)
            try:
                check("v2681 clone sirf apni key use kare",
                      B._ai_key_for("gemini") == _own_gem81
                      and B.ai_provider_order() == ["gemini"])
                _urls_c81 = [b.url for row in
                             B.main_menu_keyboard(8001).inline_keyboard
                             for b in row if getattr(b, "url", None)]
                check("v2681 clone add to group button",
                      any("CloneOneBot?startgroup=true" in u
                          for u in _urls_c81), str(_urls_c81))
            finally:
                B._CTX_VAR.reset(_tok81)
            _bad81 = await B._save_clone_own_key(
                8001, 8001001, "groq", "AIza" + "x" * 30)
            check("v2681 galat format key roki",
                  not _bad81[0] and "groq" not in B._clone_own_keys(_e81),
                  str(_bad81))
            def _post40181(prov, model, msgs):
                B._AI_LAST_POST_ERROR = "401 (galat key?)"
                return None
            B._ai_post = _post40181
            _err81 = await B._save_clone_own_key(
                8001, 8001001, "groq", "gsk_" + "g" * 30)
            check("v2681 401 error owner ko, key save nahi",
                  not _err81[0] and "401" in _err81[1]
                  and "gsk_" not in _err81[1]
                  and "groq" not in B._clone_own_keys(_e81), str(_err81))
        finally:
            B._ai_post = _saved_post81
            B._main_data()["ai_keys"] = _saved_keys81
            B._CLONE_KEY_PENDING.clear()
        # clone commands menu
        class _FakeCmd81:
            def __init__(self): self.commands = None
            async def set_bot_commands(self, commands):
                self.commands = commands
        _fcmd81 = _FakeCmd81()
        await B._register_bot_commands(_fcmd81)
        # broadcast scope: main / clones / all (Sanji)
        B._BC_DRAFT[B.OWNER_ID] = "scope hello"
        _pv81 = B._bc_preview_text(B.OWNER_ID)
        check("v2681 broadcast preview scope counts",
              "Sirf Main Bot" in _pv81 and "Sirf Clones" in _pv81
              and "All (Main + Clones)" in _pv81 and "DM users" in _pv81,
              _pv81)
        _bkb81 = [b.callback_data for row in
                  B._bc_preview_keyboard(B.OWNER_ID).inline_keyboard
                  for b in row]
        check("v2681 broadcast scope buttons",
              "own:bc_scope:main" in _bkb81
              and "own:bc_scope:clones" in _bkb81
              and "own:bc_scope:allbots" in _bkb81, str(_bkb81))
        FakeMessage.edits.clear()
        await B.owner_callbacks(client, FakeCallbackQuery(
            "own:bc_scope:clones", uid=B.OWNER_ID,
            message=FakeMessage("panel", uid=B.OWNER_ID,
                                chat_id=B.OWNER_ID, ctype="private")))
        check("v2681 broadcast scope select clones",
              B._BC_SCOPE_DRAFT.get(B.OWNER_ID) == "clones"
              and any("Sirf Clones" in t for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        B._BC_DRAFT.pop(B.OWNER_ID, None)
        B._BC_SCOPE_DRAFT.pop(B.OWNER_ID, None)
        FakeMessage.outbox.clear()
        _bc_clones81 = await B.do_broadcast("clones only hello",
                                            targets="users", scope="clones")
        _sent81 = sorted(cid for cid, t in FakeMessage.outbox
                         if t == "clones only hello")
        check("v2681 broadcast sirf clones",
              _bc_clones81["bots"] == 1 and _sent81 == [8001, 8005],
              str((_bc_clones81, _sent81)))
        FakeMessage.outbox.clear()
        _bc_main81 = await B.do_broadcast("main only hello",
                                          targets="users", scope="main")
        check("v2681 broadcast sirf main",
              _bc_main81["bots"] == 1
              and 8005 not in [cid for cid, t in FakeMessage.outbox
                               if t == "main only hello"],
              str(_bc_main81))
        FakeMessage.outbox.clear()
        _bc_all81 = await B.do_broadcast("all bots hello",
                                         targets="users", scope="allbots")
        check("v2681 broadcast all main+clones",
              _bc_all81["bots"] == 2
              and _bc_all81["u_ok"] == _bc_main81["u_ok"] + 2,
              str((_bc_all81, _bc_main81)))
        check("v2681 clone commands menu",
              _fcmd81.commands and len(_fcmd81.commands) > 10
              and any(c.command == "start" for c in _fcmd81.commands),
              str([c.command for c in (_fcmd81.commands or [])][:5]))

        # --- v2.6.83: clone naam badalna + features chunna ---
        check("v2683 version", B.VERSION >= "2.6.91", B.VERSION)
        _e83 = B._clone_registry()["8001001"]
        check("v2683 default naam Chulbuli, features sab ON",
              B._clone_display_name(_e83) == "Chulbuli"
              and all(B._clone_feature_on(k, _e83)
                      for k in B.CLONE_FEATURES),
              str(_e83.get("features")))
        # naam pending flow: button -> galat naam roka -> sahi naam laga
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:name:8001001", uid=8001,
            message=FakeMessage("panel", uid=8001, chat_id=8001,
                                ctype="private")))
        check("v2683 naam button pending",
              B._CLONE_NAME_PENDING.get(8001) == "8001001"
              and any("Bot ka Naam" in t for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        FakeMessage.outbox.clear()
        await B.handle_clone_name_pending(FakeMessage(
            "@bad/name!", uid=8001, chat_id=8001, ctype="private"))
        check("v2683 galat naam roka",
              B._clone_display_name(_e83) == "Chulbuli"
              and B._CLONE_NAME_PENDING.get(8001) == "8001001",
              str(FakeMessage.outbox)[:150])
        FakeMessage.outbox.clear()
        await B.handle_clone_name_pending(FakeMessage(
            "Priya", uid=8001, chat_id=8001, ctype="private"))
        check("v2683 naam badal gaya",
              _e83.get("display_name") == "Priya"
              and any("Priya" in t and "Main bot: @ChulbuliGameBot" in t
                      for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:200])
        check("v2683 dusra user naam nahi badal sakta",
              B._clone_owned_by(8999, 8001001) is False)
        _ctx83 = B._clone_ctx_for(8001001, _e83)
        _tok83 = B._CTX_VAR.set(_ctx83)
        try:
            check("v2683 clone naam har jagah, credit same",
                  B._bot_name() == "Priya"
                  and "main Priya hun" in B._apply_bot_name(
                      "main Chulbuli hun")
                  and "priya likho" in B._apply_bot_name("chulbuli likho")
                  and "@ChulbuliGameBot" in B._apply_bot_name(
                      "💕 Main bot: @ChulbuliGameBot")
                  and "Priya" in B.ai_system_prompt()
                  and "You are Chulbuli" not in B.ai_system_prompt())
            FakeMessage.outbox.clear()
            await B.cmd_start_help(client, FakeMessage(
                "/start", uid=8005, chat_id=8005, ctype="private"))
            check("v2683 clone start naya naam + credit",
                  any("main Priya hun" in t
                      and "Main bot: @ChulbuliGameBot" in t
                      for _, t in FakeMessage.outbox)
                  and not any("main Chulbuli hun" in t
                              for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:250])
            _panel83 = [b.callback_data
                        for row in B._clone_panel_keyboard().inline_keyboard
                        for b in row if b.callback_data]
            check("v2683 my bot panel naam/features buttons",
                  "clone:name:8001001" in _panel83
                  and "clone:features:8001001" in _panel83, str(_panel83))
            # games OFF: menu se gaya, command band, help se gaya
            B._set_clone_feature(8001001, "games", False)
            _menu83 = [b.text for row in
                       B.main_menu_keyboard(8005).inline_keyboard
                       for b in row]
            check("v2683 games OFF menu se gaya",
                  not any("Games" in t or "Word Guess" in t
                          for t in _menu83)
                  and any("Paise" in t for t in _menu83), str(_menu83))
            FakeMessage.outbox.clear()
            await B.cmd_wordguess(client, FakeMessage(
                "/wordguess", uid=8005, chat_id=-100123))
            check("v2683 games OFF command band pyar se",
                  any("band hai" in t for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:150])
            check("v2683 games OFF help/start se gaya",
                  "/wordguess" not in B._feature_filtered_text(B.HELP_TEXT)
                  and "/bal" in B._feature_filtered_text(B.HELP_TEXT)
                  and "/wordguess" not in
                  B._feature_filtered_text(B.START_TEXT))
            _cmds83 = [c for c, _d in B._collect_bot_commands(_e83)]
            check("v2683 games OFF commands menu se gaya",
                  "wordguess" not in _cmds83 and "bal" in _cmds83,
                  str(_cmds83[:10]))
            # games wapas ON callback se
            FakeMessage.edits.clear()
            await B.clone_callbacks(client, FakeCallbackQuery(
                "clone:feature:8001001:games", uid=8001,
                message=FakeMessage("panel", uid=8001, chat_id=8001,
                                    ctype="private")))
            _menu83b = [b.text for row in
                        B.main_menu_keyboard(8005).inline_keyboard
                        for b in row]
            check("v2683 games ON wapas menu me",
                  B._clone_feature_on("games")
                  and any("Games" in t for t in _menu83b)
                  and any("Features" in t for _, t, _ in FakeMessage.edits),
                  str(_menu83b))
            # economy + music + redeem + broadcast OFF gate
            B._set_clone_feature(8001001, "economy", False)
            FakeMessage.outbox.clear()
            await B.cmd_bal(client, FakeMessage(
                "/bal", uid=8005, chat_id=8005, ctype="private"))
            check("v2683 economy OFF /bal band",
                  any("band hai" in t for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:150])
            B._set_clone_feature(8001001, "economy", True)
            B._set_clone_feature(8001001, "music", False)
            FakeMessage.outbox.clear()
            await B.cmd_music(client, FakeMessage(
                "/play test", uid=8005, chat_id=-100123))
            check("v2683 music OFF /play band",
                  any("band hai" in t for _, t in FakeMessage.outbox),
                  str(FakeMessage.outbox)[:150])
            B._set_clone_feature(8001001, "music", True)
            B._set_clone_feature(8001001, "redeem", False)
            B._set_clone_feature(8001001, "broadcast", False)
            _panel83b = [b.callback_data
                         for row in B._clone_panel_keyboard().inline_keyboard
                         for b in row if b.callback_data]
            check("v2683 redeem/broadcast OFF panel se gaye",
                  "own:redeem" not in _panel83b
                  and "own:broadcast" not in _panel83b
                  and "clone:features:8001001" in _panel83b, str(_panel83b))
            _q83 = FakeCallbackQuery(
                "own:broadcast", uid=8001,
                message=FakeMessage("panel", uid=8001, chat_id=8001,
                                    ctype="private"))
            await B.owner_callbacks(client, _q83)
            check("v2683 broadcast OFF panel action band",
                  any(a and "band hai" in a for a, _ in _q83.answers),
                  str(_q83.answers))
            B._set_clone_feature(8001001, "redeem", True)
            B._set_clone_feature(8001001, "broadcast", True)
            check("v2683 sab wapas ON",
                  all(B._clone_feature_on(k) for k in B.CLONE_FEATURES))
        finally:
            B._CTX_VAR.reset(_tok83)
        check("v2683 main naam Chulbuli hi, feature sab ON",
              B._bot_name() == "Chulbuli"
              and B._apply_bot_name("main Chulbuli hun")
              == "main Chulbuli hun"
              and all(B._clone_feature_on(k) for k in B.CLONE_FEATURES))
        check("v2683 manage me naya naam dikha",
              "Priya" in B._manage_text(8001)
              and "Priya" in B._clone_info_text(8001001))
        B._set_clone_name(8001001, "")
        check("v2683 naam reset Chulbuli",
              B._clone_display_name(_e83) == "Chulbuli")

        # --- v2.6.84: clone wizard (token -> naam -> features) ---
        check("v2684 version", B.VERSION >= "2.6.91", B.VERSION)
        _tok84a = "8001008:AAE" + "a" * 32
        _tok84b = "8001009:AAE" + "b" * 32
        _fake_me80[_tok84a] = {"id": 8001008, "username": "WizardBot"}
        _fake_me80[_tok84b] = {"id": 8001009, "username": "CancelBot"}
        # galat token: saaf error, dobara mauka, clone nahi bana
        B._CLONE_PENDING[8010] = True
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            "galat-token", uid=8010, chat_id=8010, ctype="private"))
        check("v2684 galat token error + dobara mauka",
              B._CLONE_PENDING.get(8010) is True
              and 8010 not in B._CLONE_WIZARD
              and any("❌" in t and "Sahi token bhejo" in t
                      for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:200])
        # sahi token usi pending par -> naam step
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            _tok84a, uid=8010, chat_id=8010, ctype="private"))
        check("v2684 sahi token naam step, clone abhi nahi",
              B._CLONE_WIZARD.get(8010, {}).get("step") == "name_choice"
              and "8001008" not in B._clone_registry()
              and any("Token sahi hai" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:200])
        # custom naam: galat naam roka, sahi naam -> features choice
        _msg84 = FakeMessage("panel", uid=8010, chat_id=8010,
                             ctype="private")
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizname:custom", uid=8010, message=_msg84))
        check("v2684 custom naam manga",
              B._CLONE_WIZARD[8010]["step"] == "name_text"
              and any("naam bhej do" in t for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            "@bad/name!", uid=8010, chat_id=8010, ctype="private"))
        check("v2684 wizard galat naam roka",
              B._CLONE_WIZARD[8010]["step"] == "name_text"
              and any("sahi nahi lag raha" in t
                      for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:150])
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            "Rani", uid=8010, chat_id=8010, ctype="private"))
        check("v2685 custom naam laga, boy/girl step",
              B._CLONE_WIZARD[8010]["display_name"] == "Rani"
              and B._CLONE_WIZARD[8010]["step"] == "gender_choice"
              and "8001008" not in B._clone_registry()
              and any("boy banana hai ya girl" in t and "Rani" in t
                      for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:200])
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizgender:girl", uid=8010, message=_msg84))
        check("v2685 Rani girl, features choice",
              B._CLONE_WIZARD[8010]["step"] == "features_choice"
              and any("Features chunno" in t and "Rani" in t
                      for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        # custom features: games + music OFF toggle, Done -> clone
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizfeatures:custom", uid=8010, message=_msg84))
        check("v2684 custom features saare dikhe",
              any("Games" in t and "Music" in t and "Economy" in t
                  and "Done" in str(m) for _, t, m in FakeMessage.edits),
              str(FakeMessage.edits)[:250])
        for _k84 in ("games", "music"):
            await B.clone_callbacks(client, FakeCallbackQuery(
                f"clone:wiztoggle:{_k84}", uid=8010, message=_msg84))
        check("v2684 toggle OFF wizard me, clone abhi nahi bana",
              B._CLONE_WIZARD[8010]["features"]["games"] is False
              and B._CLONE_WIZARD[8010]["features"]["music"] is False
              and B._CLONE_WIZARD[8010]["features"]["economy"] is True
              and "8001008" not in B._clone_registry())
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizdone", uid=8010, message=_msg84))
        _e84 = B._clone_registry().get("8001008") or {}
        check("v2684 custom clone bana naam+features save",
              _e84.get("display_name") == "Rani"
              and B._clone_feature_on("games", _e84) is False
              and B._clone_feature_on("music", _e84) is False
              and B._clone_feature_on("economy", _e84) is True
              and 8010 not in B._CLONE_WIZARD,
              str(_e84.get("features")))
        check("v2684 summary naam/features/4din/credit",
              any("Clone taiyaar hai" in t and "Rani" in t
                  and "WizardBot" in t and "Features jo rakhe" in t
                  and "Economy" in t and "Band rakhe" in t
                  and "Games" in t and "Music" in t
                  and "4 din free" in t
                  and "Main bot: @ChulbuliGameBot" in t
                  for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:400])
        # cancel beech me: aadha clone nahi banta
        B._CLONE_PENDING[8011] = True
        await B.handle_clone_pending(FakeMessage(
            _tok84b, uid=8011, chat_id=8011, ctype="private"))
        check("v2684 cancel se pehle wizard chalu",
              8011 in B._CLONE_WIZARD
              and "8001009" not in B._clone_registry())
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizcancel", uid=8011,
            message=FakeMessage("panel", uid=8011, chat_id=8011,
                                ctype="private")))
        check("v2684 cancel par clone nahi bana",
              8011 not in B._CLONE_WIZARD
              and "8001009" not in B._clone_registry()
              and any("kuch nahi bana" in t
                      for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        # cancel text se bhi (custom naam step par)
        B._CLONE_PENDING[8011] = True
        await B.handle_clone_pending(FakeMessage(
            _tok84b, uid=8011, chat_id=8011, ctype="private"))
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizname:custom", uid=8011,
            message=FakeMessage("panel", uid=8011, chat_id=8011,
                                ctype="private")))
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            "cancel", uid=8011, chat_id=8011, ctype="private"))
        check("v2684 cancel text par bhi clone nahi bana",
              8011 not in B._CLONE_WIZARD
              and "8001009" not in B._clone_registry())
        # duplicate token wizard shuru hone se pehle roka
        B._CLONE_PENDING[8012] = True
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            _tok84a, uid=8012, chat_id=8012, ctype="private"))
        check("v2684 duplicate token pehle roka",
              8012 not in B._CLONE_WIZARD
              and any("pehle se clone" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox)[:200])
        B._CLONE_PENDING.pop(8012, None)

        # --- v2.6.85: clone boy/girl chunna ---
        check("v2685 version", B.VERSION >= "2.6.91", B.VERSION)
        _tok85 = "8001010:AAE" + "c" * 32
        _fake_me80[_tok85] = {"id": 8001010, "username": "AaravBot"}
        B._CLONE_PENDING[8013] = True
        await B.handle_clone_pending(FakeMessage(
            _tok85, uid=8013, chat_id=8013, ctype="private"))
        _msg85 = FakeMessage("panel", uid=8013, chat_id=8013,
                             ctype="private")
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizname:custom", uid=8013, message=_msg85))
        FakeMessage.outbox.clear()
        await B.handle_clone_pending(FakeMessage(
            "Aarav", uid=8013, chat_id=8013, ctype="private"))
        check("v2685 naam ke baad boy/girl buttons",
              B._CLONE_WIZARD[8013]["step"] == "gender_choice"
              and any("Aarav" in t and "boy banana hai ya girl" in t
                      and "👦 Boy" in str(kw.get("reply_markup"))
                      and "👧 Girl" in str(kw.get("reply_markup"))
                      for _, t, kw in FakeMessage.outbox_full))
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizgender:boy", uid=8013, message=_msg85))
        check("v2685 boy chuna wizard me",
              B._CLONE_WIZARD[8013]["gender"] == "boy"
              and B._CLONE_WIZARD[8013]["step"] == "features_choice")
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:wizfeatures:default", uid=8013, message=_msg85))
        _e85 = B._clone_registry().get("8001010") or {}
        check("v2685 boy clone bana + summary me Boy + credit",
              _e85.get("display_name") == "Aarav"
              and B._clone_gender(_e85) == "boy"
              and any("Aarav" in t and "👦 Boy" in t
                      and "Main bot: @ChulbuliGameBot" in t
                      for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:300])
        # boy persona + canned andaaz clone ctx me
        _ctx85 = B._clone_ctx_for("8001010", _e85)
        _tok_ctx85 = B._CTX_VAR.set(_ctx85)
        try:
            _prompt85 = B.ai_system_prompt()
            check("v2685 boy persona prompt",
                  "BOY PERSONA OVERRIDE" in _prompt85
                  and "tum Aarav ho" in _prompt85
                  and "ek real ladka" in _prompt85
                  and "kar raha hun" in _prompt85
                  and "20 saal ka ladka" in _prompt85
                  and "creator/owner ka naam kabhi nahi" in _prompt85)
            check("v2685 boy canned andaaz",
                  B._apply_bot_name("haan bolo, main sun rahi hun")
                  == "haan bolo, main sun raha hun"
                  and B._apply_bot_name("sharma gayi main to")
                  == "sharma gaya main to"
                  and "@ChulbuliGameBot" in B._apply_bot_name(
                      "Aarav ka credit @ChulbuliGameBot"))
            check("v2685 boy bot naam/gender",
                  B._bot_name() == "Aarav" and B._bot_gender() == "boy")
        finally:
            B._CTX_VAR.reset(_tok_ctx85)
        # main bot hamesha girl Chulbuli
        check("v2685 main bot girl hi",
              B._bot_name() == "Chulbuli" and B._bot_gender() == "girl"
              and "BOY PERSONA OVERRIDE" not in B.ai_system_prompt()
              and B._apply_bot_name("main sun rahi hun")
              == "main sun rahi hun")
        # panel se baad me badalna: girl phir boy
        FakeMessage.edits.clear()
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:gender:8001010", uid=8013, message=_msg85))
        check("v2685 panel boy/girl screen",
              any("Boy ya Girl" in t and "👦 Boy" in t
                  for _, t, _ in FakeMessage.edits),
              str(FakeMessage.edits)[:200])
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:setgender:8001010:girl", uid=8013, message=_msg85))
        check("v2685 panel se girl ho gaya",
              B._clone_gender(_e85) == "girl")
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:setgender:8001010:boy", uid=8013, message=_msg85))
        check("v2685 panel se wapas boy",
              B._clone_gender(_e85) == "boy"
              and "👦 Boy" in B._clone_info_text(8001010))
        # dusra user gender nahi badal sakta
        await B.clone_callbacks(client, FakeCallbackQuery(
            "clone:setgender:8001010:girl", uid=9999, message=_msg85))
        check("v2685 ajnabi gender nahi badal sakta",
              B._clone_gender(_e85) == "boy")
        B._clone_registry().pop("8001010", None)
        B._CLONE_CTXS.pop("8001010", None)
        try:
            os.remove(B._clone_data_file(8001010))
        except OSError:
            pass
    finally:
        B._botapi_get_me = _saved_getme80
        B._start_clone = _saved_start80
        for _bid80 in ("8001001", "8001002", "8001007", "8001008", "8001009"):
            B._clone_registry().pop(_bid80, None)
            B._CLONE_CTXS.pop(_bid80, None)
            try:
                os.remove(B._clone_data_file(int(_bid80)))
            except OSError:
                pass
        B._CLONE_PENDING.clear()
        B._CLONE_WIZARD.clear()
        B._CLONE_NAME_PENDING.clear()
        B.DATA = _saved_data80


    # --- v2.6.86: /ss seedha AI, bina record, bina persona ---
    check("v2686 version", B.VERSION >= "2.6.91", B.VERSION)
    check("v2686 ss dispatch", DISPATCH_MAP.get("ss") == "cmd_ss",
          str(DISPATCH_MAP.get("ss")))
    check("v2686 ss menu+help", ("ss", "seedha sawal puchho 💬")
          in B.BOT_COMMANDS and "/ss <sawal>" in B.HELP_TEXT)
    _ss_calls = []
    _saved_ss_post, _saved_ss_key = B._ai_post, B._ai_key_for
    _saved_ss_on = B.ai_on
    def _fake_ss_post(provider, model, messages, quiet=False):
        _ss_calls.append((provider, model, messages, quiet))
        return "Bharat ki rajdhani New Delhi hai."
    B._ai_post = _fake_ss_post
    B._ai_key_for = lambda p: "test-key"
    B.ai_on = lambda: True
    try:
        _ss_data_before = json.dumps(B.DATA, sort_keys=True, default=str)
        _ss_log_before = list(B._LOG_BUFFER)
        FakeMessage.outbox.clear()
        # DM me /ss
        await B.cmd_ss(client, FakeMessage(
            "/ss Bharat ki rajdhani kya hai?", uid=8601, chat_id=8601,
            ctype="private"))
        check("v2686 ss DM jawab",
              FakeMessage.outbox == [(8601, "Bharat ki rajdhani New Delhi hai.")],
              str(FakeMessage.outbox))
        # group me /ss, @bot suffix ke saath
        FakeMessage.outbox.clear()
        await B.cmd_ss(client, FakeMessage(
            "/ss@ChulbuliGameBot 2+2 kitna hota hai?", uid=8602,
            chat_id=-100860, ctype="group"))
        check("v2686 ss group jawab wahi group me",
              FakeMessage.outbox and FakeMessage.outbox[0][0] == -100860,
              str(FakeMessage.outbox))
        # prompt check: sirf user sawal, system/persona bilkul nahi
        check("v2686 ss bina system prompt",
              len(_ss_calls) == 2
              and all(msgs == [{"role": "user", "content": q}]
                      for (_, _, msgs, _), q in zip(
                          _ss_calls,
                          ["Bharat ki rajdhani kya hai?",
                           "2+2 kitna hota hai?"]))
              and all(q is True for *_, q in _ss_calls)
              and "Chulbuli" not in json.dumps(_ss_calls),
              str(_ss_calls)[:300])
        # record check: DATA + logs bilkul nahi badle
        _ss_data_after = json.dumps(B.DATA, sort_keys=True, default=str)
        check("v2686 ss koi record nahi",
              "Bharat ki rajdhani" not in _ss_data_after
              and "2+2 kitna" not in _ss_data_after
              and "New Delhi" not in _ss_data_after
              and not any("rajdhani" in ln or "New Delhi" in ln
                          for ln in B._LOG_BUFFER)
              and "8601" not in B.DATA.get("users", {})
              and "8602" not in B.DATA.get("users", {})
              and "-100860" not in B.DATA.get("chats", {}),
              _ss_data_after[:200])
        # catch-all handlers /ss ko track nahi karte
        await B.group_text_handler(client, FakeMessage(
            "/ss kuch sawal", uid=8603, chat_id=-100861, ctype="group"))
        await B.private_text_handler(client, FakeMessage(
            "/ss kuch sawal", uid=8604, chat_id=8604, ctype="private"))
        check("v2686 ss catch-all record nahi",
              "8603" not in B.DATA.get("users", {})
              and "8604" not in B.DATA.get("users", {})
              and "-100861" not in B.DATA.get("chats", {}))
        # khaali /ss par guide, AI call nahi
        _ss_calls.clear(); FakeMessage.outbox.clear()
        await B.cmd_ss(client, FakeMessage(
            "/ss", uid=8601, chat_id=8601, ctype="private"))
        check("v2686 ss khaali guide",
              not _ss_calls and FakeMessage.outbox
              and "/ss apna sawal" in FakeMessage.outbox[0][1],
              str(FakeMessage.outbox))
        # AI fail par saaf message, raw error nahi
        B._ai_post = lambda *a, **k: None
        FakeMessage.outbox.clear()
        await B.cmd_ss(client, FakeMessage(
            "/ss sawal", uid=8601, chat_id=8601, ctype="private"))
        check("v2686 ss fail saaf message",
              FakeMessage.outbox
              and "dobara try karo" in FakeMessage.outbox[0][1],
              str(FakeMessage.outbox))
    finally:
        B._ai_post, B._ai_key_for, B.ai_on = \
            _saved_ss_post, _saved_ss_key, _saved_ss_on


    # --- v2.6.86: Guess the secret number event ---
    check("v2686 event dispatch", DISPATCH_MAP.get("g") == "cmd_secret_guess"
          and DISPATCH_MAP.get("event") == "cmd_secret_event")
    check("v2686 event text exact",
          B._secret_event_text(5000) ==
          "📦 New event dropped: Guess the secret 3-digit number to win the coins.\n"
          "💰 Prize: 5000 coins\n🎯 Range: [ 100 ──── 500 ]\n"
          "🕹️ Guess using: /g <number>\n⏳ Time limit: 60 minutes\n"
          "First person to guess the right number wins!")
    check("v2686 event 15 guesses", B.SECRET_EVENT_GUESSES == 15)
    _ev_chat = -1008600
    B._secret_events().pop(str(_ev_chat), None)
    _ev = B._secret_event_start(_ev_chat, prize=5000, number=250)
    check("v2686 event shuru", _ev is not None and _ev["number"] == 250
          and B._secret_event_start(_ev_chat) is None)
    FakeMessage.outbox.clear()
    await B.cmd_secret_guess(client, FakeMessage(
        "/g 400", uid=8611, chat_id=_ev_chat, ctype="group"))
    check("v2686 guess too high exact format",
          FakeMessage.outbox and FakeMessage.outbox[-1][1] ==
          "📈 [ 400 ] is too high!\n🎯 Range: [ 100 ──── 399 ]\n"
          "⚠️ Guesses left: 14", str(FakeMessage.outbox))
    # gap: turant dusra guess roka, guess count nahi badha
    B._secret_events()[str(_ev_chat)]["last_guess"]["8611"] = int(time.time())
    FakeMessage.outbox.clear()
    await B.cmd_secret_guess(client, FakeMessage(
        "/g 200", uid=8611, chat_id=_ev_chat, ctype="group"))
    check("v2686 guess gap spam rok",
          B._secret_events()[str(_ev_chat)]["guesses"]["8611"] == 1
          and "Thoda ruko" in FakeMessage.outbox[-1][1])
    B._secret_events()[str(_ev_chat)]["last_guess"]["8611"] = 0
    FakeMessage.outbox.clear()
    await B.cmd_secret_guess(client, FakeMessage(
        "/g 200", uid=8611, chat_id=_ev_chat, ctype="group"))
    check("v2686 guess too low exact format",
          FakeMessage.outbox[-1][1] ==
          "📉 [ 200 ] is too low!\n🎯 Range: [ 201 ──── 399 ]\n"
          "⚠️ Guesses left: 13", str(FakeMessage.outbox))
    # guesses khatm: user band, event baakiyon ke liye chalta rahe
    B._secret_events()[str(_ev_chat)]["guesses"]["8612"] = 15
    FakeMessage.outbox.clear()
    await B.cmd_secret_guess(client, FakeMessage(
        "/g 300", uid=8612, chat_id=_ev_chat, ctype="group"))
    check("v2686 guesses khatm user band event chalu",
          "saare guesses khatm" in FakeMessage.outbox[-1][1]
          and str(_ev_chat) in B._secret_events())
    # sahi guess: prize coins + event khatm
    _bal_before = B.get_user(8613).get("coins", 0)
    FakeMessage.outbox.clear()
    await B.cmd_secret_guess(client, FakeMessage(
        "/g 250", uid=8613, chat_id=_ev_chat, ctype="group"))
    check("v2686 sahi guess prize + event khatm",
          B.get_user(8613).get("coins", 0) == _bal_before + 5000
          and str(_ev_chat) not in B._secret_events()
          and "5000 coins" in FakeMessage.outbox[-1][1],
          str(FakeMessage.outbox))
    # timeout: sahi number batao
    _ev2 = B._secret_event_start(_ev_chat, prize=100, number=321)
    _ev2["ends"] = int(time.time()) - 1
    FakeMessage.outbox.clear()
    _saved_ctx_client = B._MAIN_CTX.client
    B._MAIN_CTX.client = FakeApp()
    try:
        await B._secret_event_timeout(_ev_chat, _ev2["ends"])
    finally:
        B._MAIN_CTX.client = _saved_ctx_client
    check("v2686 timeout sahi number",
          str(_ev_chat) not in B._secret_events()
          and any("Secret number tha" in t and "321" in t
                  for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # owner panel screen + clone games feature me g/event
    check("v2686 event panel + clone games",
          "Secret Number Event" in B._secret_event_panel_text()
          and "own:secretevent" in str(B.owner_keyboard())
          and {"g", "event"} <= B.CLONE_FEATURES["games"][1])
    # auto tick: band ho to nahi, on + purana last + active group to haan
    _saved_auto = B.DATA.get("toggles", {}).get("auto_secret_event", True)
    _saved_last_auto = B.DATA.get("last_auto_secret_event", 0)
    B.DATA.setdefault("toggles", {})["auto_secret_event"] = False
    check("v2686 auto band to event nahi",
          await B._secret_event_auto_tick() is False)
    B.DATA["toggles"]["auto_secret_event"] = _saved_auto
    B.DATA["last_auto_secret_event"] = _saved_last_auto



    # ---- v2.6.89: greeting variants, canned jawab, AI kabhi nahi ----
    check("v2689 version", B.VERSION >= "2.6.91", B.VERSION)
    _greet_yes89 = ["hi", "hii", "hiii", "hiiii", "hy", "hyy", "helo",
                    "hello", "he'llo", "he’llo", "helloo", "heello",
                    "hey", "heyy", "hlo", "hllo", "hie", "hiee",
                    "namaste", "namaskar", "namaste ji", "pranam",
                    "ram ram", "radhe radhe", "jai shree ram",
                    "good morning", "gm", "good night", "gn",
                    "good evening", "salaam", "assalamualaikum",
                    "HII!!", "hi 👋", "hello guys", "hii chulbuli",
                    "hi hi hi", "hello dosto", "नमस्ते", "राम राम",
                    "sat sri akal", "yo", "oye", "morning"]
    check("v2689 greeting variants sab pakde",
          all(B.is_greeting_text(x) for x in _greet_yes89),
          str([x for x in _greet_yes89 if not B.is_greeting_text(x)]))
    _greet_no89 = ["hi kya kar rahe ho", "hello joke sunao",
                   "this is nice", "kya haal hai", "match dekha kya",
                   "hi hello kaise ho sab", "good", "ram ne kaha tha",
                   "hello bhai kal milte hain", "chulbuli joke sunao",
                   "hindi me batao", "high score kitna hai"]
    check("v2689 normal sentence greeting nahi",
          not any(B.is_greeting_text(x) for x in _greet_no89),
          str([x for x in _greet_no89 if B.is_greeting_text(x)]))
    # canned pool bada + saaf (.,;: nahi, ek line, lowercase)
    _all_pools89 = (B.GREET_REPLIES + B.GREET_REPLIES_NAMED
                    + B.GREET_REPLIES_MORNING + B.GREET_REPLIES_NIGHT
                    + B.GREET_REPLIES_EVENING + B.GREET_REPLIES_RESPECT
                    + B.GREET_REPLIES_RAM + B.GREET_REPLIES_SALAAM
                    + B.GREET_REPLIES_ONGOING)
    check("v2689 canned pool bada aur saaf",
          len(B.GREET_REPLIES) >= 25 and len(_all_pools89) >= 60
          and all(not any(c in line for c in ".,;:")
                  and "\n" not in line and line == line.lower()
                  for line in _all_pools89),
          str([l for l in _all_pools89
               if any(c in l for c in ".,;:")]))
    # variety: 40 baar me kai alag lines, lagataar repeat kabhi nahi
    B._GREET_LAST_REPLY.pop(-10089, None)
    _replies89 = [B.greeting_canned_reply("hii", chat_id=-10089)
                  for _ in range(40)]
    check("v2689 canned variety no repeat",
          len(set(_replies89)) >= 10
          and all(_replies89[i] != _replies89[i - 1]
                  for i in range(1, len(_replies89))),
          str(_replies89[:8]))
    # mirror jawab: morning/night/namaste/ram-ram apne pool se
    check("v2689 mirror replies",
          B.greeting_canned_reply("good morning", chat_id=-100891)
          in B.GREET_REPLIES_MORNING
          and B.greeting_canned_reply("gn", chat_id=-100892)
          in B.GREET_REPLIES_NIGHT
          and B.greeting_canned_reply("namaste ji", chat_id=-100893)
          in B.GREET_REPLIES_RESPECT
          and B.greeting_canned_reply("ram ram", chat_id=-100894)
          in B.GREET_REPLIES_RAM
          and B.greeting_canned_reply("salaam", chat_id=-100895)
          in B.GREET_REPLIES_SALAAM)
    # AI kabhi nahi: chat_reply_ai greeting pe ai_chat_reply call hi na ho
    _ai_calls89 = []
    _orig_ai89 = B.ai_chat_reply
    async def _ai_spy89(*a, **k):
        _ai_calls89.append(a)
        return "AI WALA JAWAB"
    B.ai_chat_reply = _ai_spy89
    try:
        _r89 = await B.chat_reply_ai("hiii", "Rahul", -100896, 889001,
                                     "group", "Test Group")
        _r89dm = await B.chat_reply_ai("he'llo", "Rahul", 889001,
                                       889001, "private", None)
    finally:
        B.ai_chat_reply = _orig_ai89
    check("v2689 greeting pe AI call nahi",
          not _ai_calls89 and _r89 and _r89dm
          and "AI WALA" not in _r89 and "AI WALA" not in _r89dm,
          f"{_ai_calls89} {_r89!r} {_r89dm!r}")
    # handler wiring: group auto path canned use kare, AI nahi
    import inspect as _insp89
    _gsrc89 = _insp89.getsource(B.group_text_handler)
    _greet_part89 = _gsrc89[_gsrc89.index("_reply_to_other"):]
    check("v2689 group handler canned wired",
          "greeting_canned_reply" in _greet_part89
          and "chat_reply_ai" not in _greet_part89)
    # chat_reply_text bhi canned pool se
    check("v2689 chat_reply_text canned",
          B.chat_reply_text("hy") in B.GREET_REPLIES
          or "Rahul" in B.chat_reply_text("hy", "Rahul"))

    # ---- v2.6.90: /online + /tagonline (admin only) ----
    check("v2690 version", B.VERSION >= "2.6.91", B.VERSION)
    check("v2690 dispatch online/tagonline",
          DISPATCH_MAP.get("online") == "cmd_online"
          and DISPATCH_MAP.get("tagonline") == "cmd_tagonline",
          f"{DISPATCH_MAP.get('online')} {DISPATCH_MAP.get('tagonline')}")
    check("v2690 help/start/menu/clone-mod",
          "/online" in B.HELP_TEXT and "/tagonline" in B.HELP_TEXT
          and "/online" in B.START_TEXT
          and {"online", "tagonline"} <= B.CLONE_FEATURES["moderation"][1]
          and {"online", "tagonline"} <= {c for c, _ in B._collect_bot_commands()}
          and len(B._collect_bot_commands()) == 100)

    def _u90(uid, name, username=None, status=None, is_bot=False,
             is_deleted=False):
        u = FakeUser(uid, name, username)
        u.status = status
        u.is_bot = is_bot
        u.is_deleted = is_deleted
        u.last_name = ""
        return u

    _now90 = 1_800_000_000.0
    _members90 = [
        FakeChatMember(_u90(1, "Zoya", "zoya_x", B.UserStatus.ONLINE), "member"),
        FakeChatMember(_u90(2, "Aman", None, B.UserStatus.RECENTLY), "member"),
        FakeChatMember(_u90(3, "Ravi", "ravi", B.UserStatus.OFFLINE), "member"),
        FakeChatMember(_u90(4, "Botty", "botty", B.UserStatus.ONLINE,
                            is_bot=True), "member"),
        FakeChatMember(_u90(5, "Gone", None, B.UserStatus.ONLINE,
                            is_deleted=True), "member"),
        FakeChatMember(_u90(8405203833, "Chulbuli", None,
                            B.UserStatus.ONLINE, is_bot=True), "administrator"),
        FakeChatMember(_u90(6, "Meera", None, "online"), "member"),
        FakeChatMember(_u90(1, "Zoya Dup", "zoya_x",
                            B.UserStatus.ONLINE), "member"),
    ]
    _rows90 = B._online_rows_from_members(
        _members90, {2: _now90 - 60, 3: _now90 - 99999},
        me_id=8405203833, now=_now90)
    check("v2690 online filter bots/deleted/self/offline/dup",
          [r["id"] for r in _rows90] == [6, 1, 2], str(_rows90))
    check("v2690 online vs recent label sach",
          _rows90[0]["online"] and _rows90[1]["online"]
          and not _rows90[2]["online"])
    check("v2690 profile url username/tg-id",
          B._online_profile_url(_rows90[1]) == "https://t.me/zoya_x"
          and B._online_profile_url(_rows90[2]) == "tg://user?id=2")
    # pagination: 20 rows -> 3 pages, clamp, nav buttons
    _many90 = [{"id": 100 + i, "name": f"User{i:02d}", "username": "",
                "online": True, "last_active": 0} for i in range(20)]
    _p90, _pg90, _pages90 = B._online_page(_many90, 1)
    check("v2690 pagination slice", len(_p90) == 8 and _p90[0]["id"] == 108
          and _pg90 == 1 and _pages90 == 3)
    check("v2690 pagination clamp",
          B._online_page(_many90, 99)[1] == 2
          and B._online_page([], 5) == ([], 0, 1))
    _txt90, _kb90 = B._online_panel(_many90, 1)
    _btns90 = [b for row in _kb90.inline_keyboard for b in row]
    check("v2690 panel page+nav+tag+refresh",
          "Page 2/3" in _txt90 and "Online members — 20" in _txt90
          and any(b.callback_data == "onl:p:0" for b in _btns90)
          and any(b.callback_data == "onl:p:2" for b in _btns90)
          and any(b.callback_data == "onl:t" for b in _btns90)
          and any(b.callback_data == "onl:r" for b in _btns90)
          and any(b.url == "tg://user?id=108" for b in _btns90))
    _txt90a, _kb90a = B._online_panel(_rows90, 0)
    check("v2690 panel honest recent label",
          "pakka online: 2" in _txt90a and "abhi active" in _txt90a
          and not any(b.callback_data and b.callback_data.startswith("onl:p:")
                      for row in _kb90a.inline_keyboard for b in row))
    # tag chunks: escaping, batching, cap
    _evil90 = [{"id": 7, "name": "A[B](x)", "username": "",
                "online": True, "last_active": 0}]
    _ch90 = B._online_tag_chunks(_evil90, "hello [click](http://x) *yo*")
    check("v2690 tag escape markdown",
          "\\[click\\]" in _ch90[0] and "\\*yo\\*" in _ch90[0]
          and "[A\\[B\\]\\(x\\)](tg://user?id=7)" in _ch90[0], _ch90[0])
    _ch90b = B._online_tag_chunks(_many90 * 8, "hi")  # 160 -> cap 100
    check("v2690 tag chunk cap+batch",
          len(_ch90b) == 7 and "60 aur online hain" in _ch90b[-1]
          and _ch90b[0].count("tg://user?id=") == 15)

    # handler level: admin panel, non-admin refusal, DM refusal
    _chat90 = -10090090
    B._ONLINE_CACHE.clear()
    B._GROUP_LAST_ACTIVE[(_chat90, 2)] = time.time() - 30
    FakeApp.members_override = _members90
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear()
    await B.cmd_online(FakeApp(), FakeMessage(
        "/online", uid=7966027018, name="Sanji", chat_id=_chat90))
    check("v2690 /online admin panel",
          any("Online members — 3" in t for _, t in FakeMessage.outbox)
          and any(kw.get("reply_markup") is not None
                  for _, _, kw in FakeMessage.outbox_full),
          str(FakeMessage.outbox))
    _real_admin90 = B.is_chat_admin
    async def _not_admin90(client, chat_id, user_id):
        return False
    B.is_chat_admin = _not_admin90
    try:
        FakeMessage.outbox.clear()
        await B.cmd_online(FakeApp(), FakeMessage(
            "/online", uid=333, name="Ravi", chat_id=_chat90))
        check("v2690 /online non-admin blocked",
              any("sirf admins" in t for _, t in FakeMessage.outbox)
              and not any("Online members" in t
                          for _, t in FakeMessage.outbox))
        FakeMessage.outbox.clear()
        await B.cmd_tagonline(FakeApp(), FakeMessage(
            "/tagonline hello", uid=333, name="Ravi", chat_id=_chat90))
        check("v2690 /tagonline non-admin blocked",
              any("sirf admins" in t for _, t in FakeMessage.outbox)
              and not any("tg://user?id=" in t
                          for _, t in FakeMessage.outbox))
        # callback bhi non-admin ke liye band
        _q90 = FakeCallbackQuery(
            "onl:t", uid=333,
            message=FakeMessage("panel", uid=7966027018, chat_id=_chat90))
        await B.online_callbacks(FakeApp(), _q90)
        check("v2690 callback non-admin blocked",
              _q90.answers and _q90.answers[0][1] is True
              and not B._ONLINE_TAG_PENDING)
    finally:
        B.is_chat_admin = _real_admin90
    FakeMessage.outbox.clear()
    await B.cmd_online(FakeApp(), FakeMessage(
        "/online", uid=7966027018, name="Sanji", chat_id=7966027018,
        ctype="private"))
    check("v2690 /online DM group-only",
          any("group me hota hai" in t for _, t in FakeMessage.outbox))
    # /tagonline bina message = usage; message ke saath tag + count
    FakeMessage.outbox.clear()
    await B.cmd_tagonline(FakeApp(), FakeMessage(
        "/tagonline", uid=7966027018, name="Sanji", chat_id=_chat90))
    check("v2690 /tagonline usage",
          any("/tag hello" in t for _, t in FakeMessage.outbox))
    FakeMessage.outbox.clear()
    await B.cmd_tagonline(FakeApp(), FakeMessage(
        "/tagonline hello sab", uid=7966027018, name="Sanji",
        chat_id=_chat90))
    check("v2690 /tagonline tags online+recent",
          any("hello sab" in t and "tg://user?id=1" in t
              and "tg://user?id=2" in t and "tg://user?id=6" in t
              for _, t in FakeMessage.outbox)
          and any("3 online members ko tag kar diya" in t
                  for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # cache: dusri baar scan nahi, force par fresh
    FakeApp.members_override = [
        FakeChatMember(_u90(9, "Naya", None, B.UserStatus.ONLINE), "member")]
    _cached90 = await B._online_scan(FakeApp(), _chat90)
    check("v2690 cache same list", [r["id"] for r in _cached90] == [6, 1, 2])
    _fresh90 = await B._online_scan(FakeApp(), _chat90, force=True)
    check("v2690 refresh fresh scan", [r["id"] for r in _fresh90] == [9])
    # Tag button -> pending -> agla admin message tag ban jata hai
    FakeApp.members_override = _members90
    B._ONLINE_CACHE.clear()
    FakeMessage.outbox.clear(); FakeMessage.edits.clear()
    _panel_msg90 = FakeMessage("panel", uid=7966027018, chat_id=_chat90)
    _q90t = FakeCallbackQuery("onl:t", uid=7966027018, message=_panel_msg90)
    await B.online_callbacks(FakeApp(), _q90t)
    check("v2690 tag button pending set",
          any("apna message bhejo" in t for _, t in FakeMessage.outbox)
          and len(B._ONLINE_TAG_PENDING) == 1)
    FakeMessage.outbox.clear()
    _handled90 = await B._handle_online_tag_pending(
        FakeApp(), FakeMessage("aa jao sab", uid=7966027018,
                               name="Sanji", chat_id=_chat90))
    check("v2690 pending message tags",
          _handled90 and not B._ONLINE_TAG_PENDING
          and any("aa jao sab" in t and "tg://user?id=1" in t
                  for _, t in FakeMessage.outbox))
    # page callback edits same message
    FakeMessage.edits.clear()
    _q90p = FakeCallbackQuery("onl:p:0", uid=7966027018,
                              message=_panel_msg90)
    await B.online_callbacks(FakeApp(), _q90p)
    check("v2690 page callback edit",
          any("Online members" in t for _, t, _ in FakeMessage.edits))
    FakeApp.members_override = None
    B._ONLINE_CACHE.clear()
    B._GROUP_LAST_ACTIVE.pop((_chat90, 2), None)


    # ---- v2.6.91: /tag alias + tag beech me na ruke ----
    check("v2691 dispatch tag alias",
          DISPATCH_MAP.get("tag") == "cmd_tagonline"
          and DISPATCH_MAP.get("tagonline") == "cmd_tagonline",
          f"{DISPATCH_MAP.get('tag')}")
    check("v2691 help/clone-mod/menu-cap",
          "/tag <message>" in B.HELP_TEXT
          and "tag" in B.CLONE_FEATURES["moderation"][1]
          and len(B._collect_bot_commands()) == 100)
    # /tag admin: progress pehle, phir chunk, phir final count
    _chat91 = -10090091
    B._ONLINE_CACHE.clear(); B._ONLINE_TAG_JOBS.clear()
    B._GROUP_LAST_ACTIVE[(_chat91, 2)] = time.time() - 30
    FakeApp.members_override = _members90
    FakeMessage.outbox.clear()
    await B.cmd_tagonline(FakeApp(), FakeMessage(
        "/tag hello sab", uid=7966027018, name="Sanji", chat_id=_chat91))
    _texts91 = [t for _, t in FakeMessage.outbox]
    _i_prog = next((i for i, t in enumerate(_texts91)
                    if "dhundh rahi hun" in t), -1)
    _i_chunk = next((i for i, t in enumerate(_texts91)
                     if "tg://user?id=1" in t), -1)
    _i_final = next((i for i, t in enumerate(_texts91)
                     if "3 online members ko tag kar diya" in t), -1)
    check("v2691 /tag progress->chunk->final order",
          0 <= _i_prog < _i_chunk < _i_final, str(_texts91))
    # /tag non-admin blocked
    _real_admin91 = B.is_chat_admin
    B.is_chat_admin = _not_admin90
    try:
        FakeMessage.outbox.clear()
        await B.cmd_tagonline(FakeApp(), FakeMessage(
            "/tag hello", uid=333, name="Ravi", chat_id=_chat91))
        check("v2691 /tag non-admin blocked",
              any("sirf admins" in t for _, t in FakeMessage.outbox)
              and not any("tg://user?id=" in t
                          for _, t in FakeMessage.outbox))
    finally:
        B.is_chat_admin = _real_admin91
    # double-run guard: job pehle se chal raha ho to dusra nahi
    _job91 = B._online_tag_job_acquire(_chat91)
    try:
        FakeMessage.outbox.clear()
        await B.cmd_tagonline(FakeApp(), FakeMessage(
            "/tag dobara", uid=7966027018, name="Sanji", chat_id=_chat91))
        check("v2691 double-run guard",
              any("pehle se chal raha hai" in t
                  for _, t in FakeMessage.outbox)
              and not any("tg://user?id=" in t
                          for _, t in FakeMessage.outbox))
    finally:
        B._online_tag_job_release(_job91)
    # batch parse-error -> plain retry, agla batch normal
    class _ParseFailClient:
        def __init__(self):
            self.calls = []
        async def send_message(self, chat_id, text, **kwargs):
            self.calls.append((text, kwargs))
            if len(self.calls) == 1:
                raise RuntimeError("Bad Request: can't parse entities")
            return None
    _rows91 = [{"id": 200 + i, "name": f"User{i}", "username": "",
                "online": True, "last_active": 0} for i in range(20)]
    _pf91 = _ParseFailClient()
    _buf91 = io.StringIO()
    with contextlib.redirect_stdout(_buf91):
        _tagged91, _failed91, _total91 = await B._online_tag_send(
            _pf91, _chat91, _rows91, "hello")
    check("v2691 parse-error plain retry",
          _tagged91 == 20 and _failed91 == 0 and _total91 == 2
          and _pf91.calls[1][1].get("parse_mode") is B.ParseMode.DISABLED
          and "tg://user?id=" not in _pf91.calls[1][0]
          and "tg://user?id=" in _pf91.calls[2][0],
          str(_pf91.calls))
    check("v2691 tag logging batches",
          "tagonline batch sent" in _buf91.getvalue()
          and "tagonline send done" in _buf91.getvalue()
          and "plain retry ok" in _buf91.getvalue())
    # batch generic error -> agla batch phir bhi jaye, count sachha
    class _GenericFailClient:
        def __init__(self):
            self.calls = 0
        async def send_message(self, chat_id, text, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("peer gone")
            return None
    _rows91b = [dict(r, id=300 + i) for i, r in enumerate(_rows91 * 2)][:30]
    _tagged91b, _failed91b, _total91b = await B._online_tag_send(
        _GenericFailClient(), _chat91, _rows91b, "hello")
    check("v2691 generic batch error continues",
          _tagged91b == 15 and _failed91b == 1 and _total91b == 2,
          f"{_tagged91b} {_failed91b} {_total91b}")
    # partial failure par final message sachha count bole
    _real_scan91 = B._online_scan
    async def _fake_scan91(client, chat_id, force=False, timeout=None):
        return list(_rows91b)
    B._online_scan = _fake_scan91
    try:
        FakeMessage.outbox.clear()
        await B._online_tag_run(
            _GenericFailClient(),
            FakeMessage("/tag hello", uid=7966027018, name="Sanji",
                        chat_id=_chat91), "hello")
        check("v2691 partial final honest",
              any("15 online members ko tag kar diya, par 1 batch"
                  in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
    finally:
        B._online_scan = _real_scan91
    # scan timeout -> recent-activity fallback + meta
    class _SlowClient:
        async def get_me(self):
            return FakeUser(8405203833, "Chulbuli")
        async def get_chat_members(self, chat_id, filter=None):
            await asyncio.sleep(2)
            yield FakeChatMember(_u90(42, "Slow", None,
                                      B.UserStatus.ONLINE), "member")
    _chat91t = -10090092
    B._ONLINE_CACHE.clear()
    B._GROUP_LAST_ACTIVE[(_chat91t, 77)] = time.time() - 20
    B.DATA.setdefault("users", {})["77"] = {"name": "RecentRani"}
    _rows91t = await B._online_scan(_SlowClient(), _chat91t, timeout=0.05)
    _meta91 = B._ONLINE_SCAN_META.get((str(B.cur_ctx().key), _chat91t), {})
    check("v2691 scan timeout recent fallback",
          [r["id"] for r in _rows91t] == [77]
          and _rows91t[0]["name"] == "RecentRani"
          and _meta91.get("timed_out") is True,
          f"{_rows91t} {_meta91}")
    B._GROUP_LAST_ACTIVE.pop((_chat91t, 77), None)
    # /utag batch sender bhi parse-error par plain retry kare
    class _UtagParseApp:
        def __init__(self):
            self.calls = []
        async def send_message(self, chat_id, text, **kwargs):
            self.calls.append((text, kwargs))
            if len(self.calls) == 1:
                raise RuntimeError("can't parse entities")
            return None
    _saved_app91 = B.app
    B.app = _UtagParseApp()
    try:
        _ok91 = await B._tag_send_batch(
            _chat91, "hello [x]", ["[Aman](tg://user?id=2)"])
        check("v2691 utag batch plain retry",
              _ok91 and len(B.app.calls) == 2
              and B.app.calls[1][1].get("parse_mode")
              is B.ParseMode.DISABLED
              and "Aman" in B.app.calls[1][0]
              and "tg://user?id=" not in B.app.calls[1][0])
    finally:
        B.app = _saved_app91
    # clone handler copy: RawUpdateHandler (bina filters) bhi copy ho
    from pyrogram.handlers import MessageHandler as _MH91
    from pyrogram.handlers import RawUpdateHandler as _RH91
    async def _cb91(c, u):
        return None
    class _FakeClone91:
        def __init__(self):
            self.added = []
        def add_handler(self, handler, group=0):
            self.added.append(handler)
    _saved_groups91 = B._MAIN_CLIENT.dispatcher.groups
    try:
        B._MAIN_CLIENT.dispatcher.groups = {
            0: [_RH91(_cb91), _MH91(_cb91, B.filters.command(["tag"]))]}
        _fc91 = _FakeClone91()
        _n91 = B._attach_clone_handlers(
            SimpleNamespace(key="clone91"), _fc91)
        check("v2691 clone raw handler copy",
              _n91 == 2
              and any(isinstance(h, _RH91) for h in _fc91.added)
              and any(isinstance(h, _MH91) for h in _fc91.added),
              str(_n91))
    finally:
        B._MAIN_CLIENT.dispatcher.groups = _saved_groups91
    FakeApp.members_override = None
    B._ONLINE_CACHE.clear(); B._ONLINE_TAG_JOBS.clear()
    B._GROUP_LAST_ACTIVE.pop((_chat91, 2), None)


    # ---- v2.6.92: sticker + reaction + jodi game ----
    check("v2692 version", B.VERSION in ("2.6.92","2.6.93","2.6.94","2.6.95","2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)
    check("v2692 dispatch jodi", DISPATCH_MAP.get("jodi") == "cmd_couple"
          and DISPATCH_MAP.get("joditop") == "cmd_joditop"
          and DISPATCH_MAP.get("jodioff") == "cmd_jodi_opt", str(DISPATCH_MAP.get("jodi")))
    check("v2692 reaction sentiment",
          B._reaction_for_text("haha maza aa gaya") == "😂"
          and B._reaction_for_text("i love you cute") == "❤"
          and B._reaction_for_text("bahut sad hu") == "😭"
          and B._reaction_for_text("mast best hai") == "🔥")
    class _ReactApp92:
        def __init__(self): self.reactions = []; self.stickers = []
        async def send_reaction(self, chat_id, message_id, emoji):
            self.reactions.append((chat_id, message_id, emoji))
        async def send_sticker(self, chat_id, sticker, **kw):
            self.stickers.append((chat_id, sticker, kw))
            return SimpleNamespace(id=1)
    _ra92 = _ReactApp92()
    _old_chance92 = B.REACT_CHANCE; B.REACT_CHANCE = 1.0
    _rc92 = []
    _orig_ba92 = B._botapi_call_sync
    B._botapi_call_sync = lambda m, pr: (_rc92.append((m, pr)), {"ok": True, "result": True})[1]
    B._REACT_LAST.clear()
    await B._maybe_react(_ra92, -555, 10, "haha")
    await B._maybe_react(_ra92, -555, 11, "haha")  # cooldown
    B._botapi_call_sync = _orig_ba92
    B.REACT_CHANCE = _old_chance92
    check("v2694 reaction cooldown Bot API", len(_rc92) == 1
          and _rc92[0][0] == "setMessageReaction"
          and _rc92[0][1]["reaction"][0]["emoji"] == "😂"
          and len(_ra92.reactions) == 0, str(_rc92))
    B.DATA["sticker_pool"] = ["STICKER_ID_1"]
    B._remember_sticker("STICKER_ID_2"); B._remember_sticker("STICKER_ID_2")
    check("v2692 sticker pool remember", B.DATA["sticker_pool"].count("STICKER_ID_2") == 1)
    _old_sc92 = B.STICKER_CHANCE; B.STICKER_CHANCE = 1.0
    B._STICKER_LAST.clear()
    _sm92 = FakeMessage("hi", uid=111, chat_id=-777)
    _ok92 = await B._maybe_sticker(_ra92, _sm92)
    _ok92b = await B._maybe_sticker(_ra92, _sm92)  # cooldown
    check("v2692 sticker send + cooldown", _ok92 and not _ok92b
          and len(_ra92.stickers) == 1, str(_ra92.stickers))
    class _BadStickerApp92:
        async def send_sticker(self, *a, **k): raise RuntimeError("bad sticker")
    B._STICKER_LAST.clear()
    check("v2692 sticker fail fallback silent",
          await B._maybe_sticker(_BadStickerApp92(), _sm92) is False)
    B.STICKER_CHANCE = _old_sc92
    # jodi card + challenge flow
    B.DATA["chats"]["-100123"]["msgs"] = {"111": 5, "222": 3, "333": 1}
    B.DATA["chats"]["-100123"].pop("jodi", None)
    for _u92 in ("111", "222", "333"):
        B.DATA["users"][_u92].pop("jodi_optout", None)
    FakeMessage.outbox.clear(); FakeMessage.outbox_full.clear()
    await B.cmd_couple(FakeApp(), FakeMessage("/jodi", uid=111, name="Tester", chat_id=-100123))
    _jt92 = FakeMessage.outbox[-1][1]
    check("v2692 jodi card interesting", "AAJ KI JODI" in _jt92
          and "Compatibility:" in _jt92 and "Jodi Challenge" in _jt92
          and any(t in _jt92 for t in B.JODI_TITLES), _jt92)
    _pair92 = list(B.DATA["chats"]["-100123"]["jodi"]["pair"])
    _coins92 = {u: B.DATA["users"][str(u)].get("coins", 0) for u in _pair92}
    _msg92 = FakeMessage("jodi card", uid=999, chat_id=-100123)
    _q1 = FakeCallbackQuery("jodi:0", uid=_pair92[0], message=_msg92)
    await B.jodi_callbacks(FakeApp(), _q1)
    _q_out = FakeCallbackQuery("jodi:0", uid=999999, message=_msg92)
    await B.jodi_callbacks(FakeApp(), _q_out)
    check("v2692 jodi outsider blocked", bool(_q_out.answers)
          and "aaj ki jodi" in str(_q_out.answers[0][0]))
    _q2 = FakeCallbackQuery("jodi:0", uid=_pair92[1], message=_msg92)
    await B.jodi_callbacks(FakeApp(), _q2)
    check("v2692 jodi same answer coins",
          B.DATA["chats"]["-100123"]["jodi"]["done"] is True
          and all(B.DATA["users"][str(u)].get("coins", 0) == _coins92[u] + 200
                  for u in _pair92), str(_coins92))
    FakeMessage.outbox.clear()
    await B.cmd_joditop(FakeApp(), FakeMessage("/joditop", uid=111, chat_id=-100123))
    check("v2692 joditop leaderboard", "JODI LEADERBOARD" in FakeMessage.outbox[-1][1],
          str(FakeMessage.outbox))
    await B.cmd_jodi_opt(FakeApp(), FakeMessage("/jodioff", uid=111, name="Tester", chat_id=-100123))
    check("v2692 jodi optout", B.DATA["users"]["111"].get("jodi_optout") is True)
    await B.cmd_jodi_opt(FakeApp(), FakeMessage("/jodion", uid=111, name="Tester", chat_id=-100123))
    check("v2692 jodi optin", B.DATA["users"]["111"].get("jodi_optout") is False)

    # ---- v2.6.93 regression: sab providers fail => chat me canned,
    # raw error/provider naam kabhi nahi (group+DM, owner+user, debug ON)
    _sv93 = (dict(B.DATA.get("ai_keys") or {}), B._ai_post,
             B.DATA["toggles"].get("debug_errors"), B.DATA["toggles"].get("ai"))
    B.DATA["ai_keys"] = {}
    for _k93 in ("GEMINI_API_KEY","OPENROUTER_API_KEY","GROQ_API_KEY","MISTRAL_API_KEY"):
        os.environ[_k93] = "AIza-test" if _k93=="GEMINI_API_KEY" else ("sk-or-test" if _k93=="OPENROUTER_API_KEY" else ("gsk_test" if _k93=="GROQ_API_KEY" else "mistral-test"))
    def _fail93(provider, model, messages):
        B._AI_LAST_POST_ERROR = {"gemini":"timeout","openrouter":"sab cooldown pe","groq":"413 (payload bada tha)","mistral":"402 (paid plan/budget nahi hai)"}[provider]
        return None
    B._ai_post = _fail93
    B.DATA["toggles"]["debug_errors"] = True
    B.DATA["toggles"]["ai"] = True
    B._AI_LAST_429.clear()
    for _uid93, _ct93 in ((B.OWNER_ID,"group"),(111,"group"),(B.OWNER_ID,"private"),(111,"private")):
        _r93 = await B.chat_reply_ai("aaj kuch naya batao", "Tester",
                                     chat_id=-100301, user_id=_uid93, chat_type=_ct93)
        check(f"v2693 canned no raw error {_uid93} {_ct93}",
              bool(_r93) and not any(x in _r93 for x in
                  ("AI error","Gemini","OpenRouter","Groq","Mistral","413","402","free plan")), _r93)
    check("v2693 error panel/logs me hai", "Gemini" in B._AI_LAST_ERROR
          and "Last AI error" in B.owner_panel_text(), B._AI_LAST_ERROR)
    _src93 = open(B.__file__).read()
    check("v2693 no free plan activate text",
          "free plan on karo" not in _src93.replace('"free plan on karo" in reply',"")
          and "subscription/budget activate karo" not in _src93)
    check("v2693 groq trim helper", len(str(B._trim_messages_small(
          [{"role":"system","content":"x"*9000},{"role":"user","content":"hi"}]))) < 6000)
    check("v2693 version", B.VERSION in ("2.6.93", "2.6.94", "2.6.95", "2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)
    B.DATA["ai_keys"], B._ai_post = _sv93[0], _sv93[1]
    B.DATA["toggles"]["debug_errors"], B.DATA["toggles"]["ai"] = _sv93[2], _sv93[3]
    B._AI_LAST_429.clear()
    # v2.6.93 reaction/sticker frequency + persistence
    check("v2693 react/sticker rates", B.REACT_CHANCE >= 0.25
          and B.REACT_COOLDOWN <= 90 and B.STICKER_CHANCE >= 0.15
          and B.STICKER_COOLDOWN <= 240,
          f"{B.REACT_CHANCE}/{B.REACT_COOLDOWN}/{B.STICKER_CHANCE}/{B.STICKER_COOLDOWN}")
    check("v2693 react emojis allowed only",
          not ({"🥺","😄"} & set(B.REACT_EMOJIS)), str(B.REACT_EMOJIS))
    _rc93=[]; _oc93=B.REACT_CHANCE; B.REACT_CHANCE=1.0
    _orig_ba93=B._botapi_call_sync
    B._botapi_call_sync=lambda m,pr: (_rc93.append((m,pr)), {"ok":True,"result":True})[1]
    B._REACT_LAST.clear()
    await B._maybe_react(None, -999, 5, "haha mast")
    check("v2694 reaction payload chat/message/emoji",
          _rc93 == [("setMessageReaction", {"chat_id": -999, "message_id": 5,
                     "reaction": [{"type": "emoji", "emoji": "😂"}],
                     "is_big": False})], str(_rc93))
    # fail: chup-chaap, cooldown nahi lagta, log ek baar
    B._botapi_call_sync=lambda m,pr: (_ for _ in ()).throw(RuntimeError("boom"))
    B._REACT_LAST.clear(); B._REACT_FAIL_LOGGED=False; B._REACT_FAIL_LOG_LAST=0
    await B._maybe_react(None, -999, 6, "haha")
    check("v2694 reaction fail silent no cooldown",
          -999 not in B._REACT_LAST and B._REACT_FAIL_LOGGED is True)
    B._botapi_call_sync=_orig_ba93
    B.REACT_CHANCE=_oc93
    B.DATA["sticker_pool"]=["PERSIST_STICKER_93"]
    B.save_data()
    _reloaded93 = B.load_data()
    # sticker-in => sticker-out (DM + group cooldown)
    class _StickerApp93:
        def __init__(self): self.stickers=[]
        async def send_sticker(self, chat_id, sticker, **kw):
            self.stickers.append((chat_id, sticker, kw)); return SimpleNamespace(id=9)
    _sa93=_StickerApp93()
    B.DATA["sticker_pool"]=["LEARNED_A","LEARNED_B"]
    _in93=FakeMessage("", uid=111, chat_id=111, ctype="private")
    _in93.sticker=SimpleNamespace(file_id="INCOMING_X")
    B._remember_sticker("INCOMING_X")
    B._STICKER_REPLY_LAST.clear()
    _sent93=await B._sticker_reply(_sa93,_in93,group=False)
    check("v2693 sticker in sticker out DM", _sent93 and len(_sa93.stickers)==1
          and _sa93.stickers[0][1] in ("LEARNED_A","LEARNED_B")
          and "INCOMING_X" in B.DATA["sticker_pool"], str(_sa93.stickers))
    _g93=FakeMessage("", uid=111, chat_id=-4242)
    _g93.sticker=SimpleNamespace(file_id="INCOMING_X")
    B._STICKER_REPLY_LAST.clear()
    await B._sticker_reply(_sa93,_g93,group=True)
    _n93=len(_sa93.stickers)
    await B._sticker_reply(_sa93,_g93,group=True)  # 60s cooldown, spam nahi
    check("v2693 sticker group cooldown", len(_sa93.stickers)==_n93, str(_sa93.stickers))
    check("v2693 sticker pool persists restart",
          "PERSIST_STICKER_93" in _reloaded93.get("sticker_pool", []),
          str(_reloaded93.get("sticker_pool")))


    # ---- v2.6.94 auto backup: broadcast/cleanup se pehle, daily 24h ----
    check("v2694 version", B.VERSION in ("2.6.94", "2.6.95", "2.6.96", "2.6.97", "2.6.98", "2.6.99", "2.7.0"), B.VERSION)
    _bk_users = B.DATA["users"]; _bk_chats = B.DATA["chats"]
    _bk_ts = B.DATA.get("last_backup_ts", 0)
    _orig_send94 = FakeApp.send_message
    try:
        B.DATA["users"] = {"111": {"name": "A", "dm": True},
                           "222": {"name": "Blocked", "dm": True}}
        B.DATA["chats"] = {}
        B.DATA["last_backup_ts"] = 0
        for _f in B._backup_files():
            try: os.remove(_f)
            except OSError: pass
        async def _send94(self, chat_id, text, **kwargs):
            if chat_id == 222:
                raise B.UserIsBlocked("The user blocked you")
            return await _orig_send94(self, chat_id, text, **kwargs)
        FakeApp.send_message = _send94
        FakeApp.calls.clear()
        _bc94 = await B.do_broadcast("hi", targets="users")
        _docs94 = [c for c in FakeApp.calls if c[0] == "send_document"]
        _bk_in = -1
        if _docs94 and os.path.exists(_docs94[0][2]):
            _bk_in = len(json.load(open(_docs94[0][2], encoding="utf-8")).get("users", {}))
        check("v2694 broadcast backup pehle owner DM, phir removal",
              _bc94.get("backup_ok") and _bc94.get("backup_sent")
              and _bc94["u_removed"] == 1 and "222" not in B.DATA["users"]
              and len(_docs94) == 1 and _docs94[0][1] == B.OWNER_ID
              and _bk_in == 2
              and "Total users: 2 (2 DM)" in _docs94[0][3].get("caption", "")
              and "Broadcast se pehle" in _docs94[0][3].get("caption", "")
              and "IST" in _docs94[0][3].get("caption", ""),
              f"{_bc94} docs={[(c[1], c[3].get('caption','')[:80]) for c in _docs94]} bk_users={_bk_in}")
        check("v2694 last_backup_ts save + panel last/next",
              int(B.DATA.get("last_backup_ts", 0)) > 0
              and B.DATA.get("last_backup_reason") == "broadcast"
              and "Last backup:" in B.owner_panel_text()
              and "Next daily backup:" in B.owner_panel_text()
              and B._next_backup_ts() == int(B.DATA["last_backup_ts"]) + 86400,
              B.owner_panel_text()[-400:])
        # daily: 24h se pehle nahi, 24h par haan, phir dobara nahi
        _last94 = int(B.DATA["last_backup_ts"])
        FakeApp.calls.clear()
        check("v2694 daily 24h se pehle nahi",
              await B._daily_backup_tick(now=_last94 + 86399) is False
              and not [c for c in FakeApp.calls if c[0] == "send_document"])
        check("v2694 daily 24h par ek backup",
              await B._daily_backup_tick(now=_last94 + 86400) is True
              and len([c for c in FakeApp.calls if c[0] == "send_document"]) == 1
              and B.DATA.get("last_backup_reason") == "daily")
        FakeApp.calls.clear()
        check("v2694 daily duplicate nahi (restart hisaab DATA me)",
              await B._daily_backup_tick(now=int(B.DATA["last_backup_ts"]) + 3600) is False
              and not [c for c in FakeApp.calls if c[0] == "send_document"]
              and int(B.load_data().get("last_backup_ts", 0)) == int(B.DATA["last_backup_ts"]))
        # daily OFF toggle
        B.DATA["toggles"]["daily_backup"] = False
        check("v2694 daily OFF toggle",
              await B._daily_backup_tick(now=int(B.DATA["last_backup_ts"]) + 90000) is False
              and "Daily backup: OFF" in B.owner_panel_text())
        B.DATA["toggles"]["daily_backup"] = True
        # prune: last 10
        for _i in range(13):
            _pf = f"{B.DATA_FILE}.backup-manual-20260101-0000{_i:02d}.json"
            with open(_pf, "w", encoding="utf-8") as _fh: _fh.write("{}")
            os.utime(_pf, (1000000 + _i, 1000000 + _i))
        B._prune_backups()
        check("v2694 backup prune last 10", len(B._backup_files()) <= 10,
              str(B._backup_files()))
        # backup fail => broadcast/cleanup removal nahi
        B.DATA["users"] = {"111": {"name": "A", "dm": True},
                           "222": {"name": "Blocked", "dm": True}}
        _orig_mk94 = B._make_backup
        B._make_backup = lambda reason: {"ok": False, "file": "", "name": "",
                                         "caption": "", "error": "disk fail"}
        _bc94b = await B.do_broadcast("hi", targets="users")
        _cl94 = await B._cleanup_dead_ids(
            {"u_remove": ["222"], "g_remove": [], "u_checked": 2,
             "g_checked": 0, "kept_unknown": 0})
        B._make_backup = _orig_mk94
        check("v2694 backup fail par removal band",
              _bc94b.get("cancelled") and _bc94b["u_removed"] == 0
              and _cl94["u_removed"] == 0 and "222" in B.DATA["users"],
              f"{_bc94b} {_cl94}")
        # manual panel button dispatch (callback)
        FakeApp.calls.clear()
        _q94 = FakeCallbackQuery("own:backup_now", uid=B.OWNER_ID,
                                 message=FakeMessage("panel", uid=B.OWNER_ID,
                                                     chat_id=B.OWNER_ID, ctype="private"))
        await B.owner_callbacks(FakeApp(), _q94)
        check("v2694 panel Backup abhi bhejo",
              len([c for c in FakeApp.calls if c[0] == "send_document"]) == 1
              and B.DATA.get("last_backup_reason") == "manual",
              str(FakeApp.calls))
    finally:
        FakeApp.send_message = _orig_send94
        for _f in B._backup_files():
            try: os.remove(_f)
            except OSError: pass
        B.DATA["users"] = _bk_users; B.DATA["chats"] = _bk_chats
        B.DATA["last_backup_ts"] = _bk_ts
        B.save_data()


    # ---- v2.6.94 secret word reward ----
    _sw_old = dict(B.DATA.get("secret_word") or {})
    try:
        B._sw_set("Momos Party", 5000, 2, expiry_secs=0)
        B.DATA["users"]["111"] = {"name": "A", "dm": True, "coins": 100, "bank": 0}
        B.DATA["users"]["222"] = {"name": "B", "dm": True, "coins": 0, "bank": 0}
        B.DATA["users"]["333"] = {"name": "C", "dm": True, "coins": 0, "bank": 0}
        FakeMessage.outbox.clear()
        # case-insensitive + trim, DM private handler
        await B.private_text_handler(FakeApp(), FakeMessage(
            "  momos party ", uid=111, name="A", chat_id=111, ctype="private"))
        check("v2694 secret word DM coins case-insensitive",
              B.DATA["users"]["111"]["coins"] == 5100
              and any("Secret word sahi" in t for _, t in FakeMessage.outbox),
              f"{B.DATA['users']['111']} {FakeMessage.outbox}")
        FakeMessage.outbox.clear()
        await B.private_text_handler(FakeApp(), FakeMessage(
            "MOMOS PARTY", uid=111, name="A", chat_id=111, ctype="private"))
        check("v2694 secret word ek baar hi",
              B.DATA["users"]["111"]["coins"] == 5100
              and any("pehle hi use" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        await B.private_text_handler(FakeApp(), FakeMessage(
            "Momos Party", uid=222, name="B", chat_id=222, ctype="private"))
        FakeMessage.outbox.clear()
        await B.private_text_handler(FakeApp(), FakeMessage(
            "Momos Party", uid=333, name="C", chat_id=333, ctype="private"))
        check("v2694 secret word limit khatm",
              B.DATA["users"]["222"]["coins"] == 5000
              and B.DATA["users"]["333"]["coins"] == 0
              and any("limit khatm" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
        check("v2694 secret word panel ginti",
              "Liya: 2/2" in B._sw_panel_text()
              and "bachi limit: 0" in B._sw_panel_text()
              and "own:secretword" in _cbs_of(B.owner_keyboard()),
              B._sw_panel_text())
        # group me word par reward nahi
        B._sw_set("Chai", 1000, 50)
        _gcoins = B.DATA["users"]["333"]["coins"]
        await B.group_text_handler(FakeApp(), FakeMessage(
            "Chai", uid=333, name="C", chat_id=-100999))
        check("v2694 secret word group me nahi",
              B.DATA["users"]["333"]["coins"] == _gcoins
              and 333 not in (B._sw().get("claimed") or []))
        # panel set flow: word -> amount -> limit -> expiry button
        _qsw = FakeCallbackQuery("own:sw_set", uid=B.OWNER_ID,
                                 message=FakeMessage("panel", uid=B.OWNER_ID,
                                                     chat_id=B.OWNER_ID, ctype="private"))
        await B.owner_callbacks(FakeApp(), _qsw)
        for _txt in ("NayaWord", "7000", "50"):
            await B.handle_owner_pending(FakeMessage(
                _txt, uid=B.OWNER_ID, name="Sanji", chat_id=B.OWNER_ID, ctype="private"))
        _qexp = FakeCallbackQuery("own:swexp:86400", uid=B.OWNER_ID,
                                  message=FakeMessage("panel", uid=B.OWNER_ID,
                                                      chat_id=B.OWNER_ID, ctype="private"))
        await B.owner_callbacks(FakeApp(), _qexp)
        check("v2694 secret word panel set/change nayi campaign",
              B._sw().get("word") == "NayaWord" and B._sw().get("amount") == 7000
              and B._sw().get("limit") == 50 and B._sw().get("claimed") == []
              and int(B._sw().get("expires_at") or 0) > int(time.time()),
              str(B._sw()))
        # toggle off + reset
        _qt = FakeCallbackQuery("own:sw_toggle", uid=B.OWNER_ID,
                                message=FakeMessage("panel", uid=B.OWNER_ID,
                                                    chat_id=B.OWNER_ID, ctype="private"))
        await B.owner_callbacks(FakeApp(), _qt)
        FakeMessage.outbox.clear()
        await B.private_text_handler(FakeApp(), FakeMessage(
            "NayaWord", uid=333, name="C", chat_id=333, ctype="private"))
        check("v2694 secret word OFF par coins nahi",
              B.DATA["users"]["333"]["coins"] == _gcoins
              and any("band hai" in t for _, t in FakeMessage.outbox),
              str(FakeMessage.outbox))
    finally:
        B.DATA["secret_word"] = _sw_old
        B.save_data()

    # v2.6.95: 'hero' shabd band (Sanji: sab ko hero kahti hai, pasand nahi)
    check("v2695 hero filter vocative -> yaar",
          B._remove_hero_word("hieee Hero, kya haal hai") == "hieee yaar, kya haal hai"
          and B._remove_hero_word("tu mera HERO hai") == "tu mera yaar hai"
          and B._remove_hero_word("hieee hiro kya scene") == "hieee yaar kya scene")
    check("v2695 hero ban raha -> bada ban raha",
          B._remove_hero_word("gaali deke hero ban raha hai")
          == "gaali deke bada ban raha hai")
    check("v2695 clean reply me hero kabhi nahi",
          "hero" not in B._clean_chat_reply("hieee hero, miss kiya").lower()
          and "hero" not in B._clean_chat_reply("abe hero ban raha hai").lower())
    check("v2695 greeting/prompt/jodi me hero nahi",
          "hero" not in B._group_arrival_greeting(None, "").lower()
          and "hieee yaar" in B.AI_SYSTEM
          and "kabhi kisi ko 'hero'" in B.AI_SYSTEM.lower()
          and all("hero" not in t.lower() for t in B.JODI_TITLES))
    import inspect as _insp95
    _src95 = _insp95.getsource(B)
    _bad95 = [ln for ln in _src95.splitlines()
              if "hero" in ln.lower()
              and "_remove_hero_word" not in ln
              and "kabhi kisi ko" not in ln.lower()
              and "v2.6.95" not in ln
              and "hero ban" not in ln.lower()
              and "(?:hero|hiro)" not in ln
              and "sab ko hero" not in ln.lower()
              and "'hero' shabd" not in ln.lower()]
    check("v2695 outgoing strings me hero zero (filter/prompt-rule chhod ke)",
          _bad95 == [], str(_bad95[:5]))


    # ---- v2.6.96: .promote 1 / .promote 2 levels + .demote (Sanji) ----
    check("v2696 version", B.VERSION >= "2.6.96", B.VERSION)
    _app96 = FakeApp()
    _tgt96 = FakeMessage("hi", uid=555001, name="Target96", chat_id=-100960)
    FakeApp.bot_privileges = B.ChatPrivileges(
        can_manage_chat=True, can_delete_messages=True, can_manage_video_chats=True,
        can_restrict_members=True, can_promote_members=True, can_change_info=True,
        can_post_messages=True, can_edit_messages=True, can_invite_users=True,
        can_pin_messages=True)
    # level 1: full set exact
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 1", uid=_owner, name="Sanji",
                                           chat_id=-100960, reply_to=_tgt96))
    _p1 = [c for c in FakeApp.calls if c[0] == "promote"]
    check("v2696 promote 1 full permissions exact",
          len(_p1) == 1 and _p1[0][2] == 555001
          and _p1[0][3].can_restrict_members is True
          and _p1[0][3].can_promote_members is True
          and _p1[0][3].can_invite_users is True
          and _p1[0][3].can_change_info is True
          and _p1[0][3].can_delete_messages is True
          and _p1[0][3].can_pin_messages is True
          and _p1[0][3].can_manage_video_chats is True
          and _p1[0][3].can_manage_chat is True
          and _p1[0][3].is_anonymous is False
          and any("full admin" in t for _, t in FakeMessage.outbox),
          str(_p1))
    # level 2: ban/add-admin/add-users/info NAHI, sirf delete/pin/manage
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 2", uid=_owner, name="Sanji",
                                           chat_id=-100960, reply_to=_tgt96))
    _p2 = [c for c in FakeApp.calls if c[0] == "promote"]
    check("v2696 promote 2 basic permissions exact",
          len(_p2) == 1
          and _p2[0][3].can_restrict_members is False
          and _p2[0][3].can_promote_members is False
          and _p2[0][3].can_invite_users is False
          and _p2[0][3].can_change_info is False
          and _p2[0][3].can_manage_video_chats is False
          and _p2[0][3].can_delete_messages is True
          and _p2[0][3].can_pin_messages is True
          and _p2[0][3].can_manage_chat is True,
          str(_p2))
    # /promote 1 @username + title
    FakeApp.users_by_name["target96"] = FakeUser(555002, "Target96")
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage("/promote 1 @target96 Star Admin",
                                           uid=_owner, name="Sanji", chat_id=-100960))
    _p3 = [c for c in FakeApp.calls if c[0] == "promote"]
    check("v2696 promote @username + custom title",
          len(_p3) == 1 and _p3[0][2] == 555002
          and _p3[0][3].can_promote_members is True
          and any(c[0] == "title" and c[3] == "Star Admin" for c in FakeApp.calls),
          str(FakeApp.calls))
    # unauthorized: aam member promote nahi kar sakta
    FakeApp.member_status_by_user[555003] = "member"
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 1", uid=555003, name="Aam",
                                           chat_id=-100960, reply_to=_tgt96))
    check("v2696 unauthorized member blocked",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("sirf owner kar sakta" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # admin bina add-admin permission ke bhi blocked
    FakeApp.member_status_by_user[555004] = "administrator"
    _saved_priv96 = FakeApp.bot_privileges
    FakeApp.member_privileges[-100961] = B.ChatPrivileges(
        can_manage_chat=True, can_delete_messages=True, can_promote_members=False)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 2", uid=555004, name="HalkaAdmin",
                                           chat_id=-100961, reply_to=_tgt96))
    check("v2696 admin without promote right blocked",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("sirf owner kar sakta" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    FakeApp.member_privileges.pop(-100961, None)
    # bot ke pass add-admin permission nahi -> saaf Hinglish error
    FakeApp.bot_privileges = B.ChatPrivileges(
        can_manage_chat=True, can_delete_messages=True, can_promote_members=False)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 1", uid=_owner, name="Sanji",
                                           chat_id=-100960, reply_to=_tgt96))
    check("v2696 bot without right clear error",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("'Add New Admins'" in t and "admin to banaya hai" in t
                  for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    FakeApp.bot_privileges = _saved_priv96
    # demote: reply se, all rights off
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_demote(_app96, FakeMessage(".demote", uid=_owner, name="Sanji",
                                          chat_id=-100960, reply_to=_tgt96))
    _d96 = [c for c in FakeApp.calls if c[0] == "promote"]
    check("v2696 demote all rights off",
          len(_d96) == 1 and _d96[0][2] == 555001 and not any([
              _d96[0][3].can_manage_chat, _d96[0][3].can_delete_messages,
              _d96[0][3].can_restrict_members, _d96[0][3].can_promote_members,
              _d96[0][3].can_change_info, _d96[0][3].can_invite_users,
              _d96[0][3].can_pin_messages, _d96[0][3].can_manage_video_chats])
          and any("admin se hata diya" in t for _, t in FakeMessage.outbox),
          str(_d96))
    # demote @username se bhi
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_demote(_app96, FakeMessage("/demote @target96", uid=_owner,
                                          name="Sanji", chat_id=-100960))
    check("v2696 demote @username",
          any(c[0] == "promote" and c[2] == 555002 for c in FakeApp.calls),
          str(FakeApp.calls))
    # group owner protected
    FakeApp.member_status_by_user[555005] = "owner"
    _own96 = FakeMessage("hi", uid=555005, name="GroupOwner", chat_id=-100960)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_demote(_app96, FakeMessage(".demote", uid=_owner, name="Sanji",
                                          chat_id=-100960, reply_to=_own96))
    check("v2696 group owner demote protected",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("group owner ko" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # bot khud protected + bot owner protected
    _bot96 = FakeMessage("hi", uid=FakeApp.me.id, name="Chulbuli", chat_id=-100960)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_demote(_app96, FakeMessage(".demote", uid=_owner, name="Sanji",
                                          chat_id=-100960, reply_to=_bot96))
    check("v2696 bot itself demote protected",
          not any(c[0] == "promote" for c in FakeApp.calls), str(FakeApp.calls))
    _sanji96 = FakeMessage("hi", uid=_owner, name="Sanji", chat_id=-100960)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_demote(_app96, FakeMessage(".demote", uid=8995379969, name="DusraOwner",
                                          chat_id=-100960, reply_to=_sanji96))
    check("v2696 bot owner demote protected",
          not any(c[0] == "promote" for c in FakeApp.calls), str(FakeApp.calls))
    FakeApp.member_status_by_user.pop(555003, None)
    FakeApp.member_status_by_user.pop(555004, None)
    FakeApp.member_status_by_user.pop(555005, None)
    FakeApp.users_by_name.pop("target96", None)


    # allowlist: group owner bhi promote nahi kar sakta, dusra ID kar sakta hai
    FakeApp.member_status_by_user[555006] = "owner"
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 1", uid=555006, name="GroupOwner",
                                           chat_id=-100960, reply_to=_tgt96))
    check("v2696 group owner promote blocked (allowlist)",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("sirf owner kar sakta" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app96, FakeMessage(".promote 2", uid=8995379969, name="DusraOwner",
                                           chat_id=-100960, reply_to=_tgt96))
    check("v2696 dusra allowlist ID promote kar sakta hai",
          any(c[0] == "promote" and c[2] == 555001 for c in FakeApp.calls),
          str(FakeApp.calls))
    FakeApp.member_status_by_user.pop(555006, None)

    # ---- v2.6.97: bot ki apni permission pre-check + exact message ----
    _app97 = FakeApp()
    _full97 = dict(can_manage_chat=True, can_delete_messages=True,
                   can_manage_video_chats=True, can_restrict_members=True,
                   can_promote_members=True, can_change_info=True,
                   can_post_messages=True, can_edit_messages=True,
                   can_invite_users=True, can_pin_messages=True)
    B.DATA.pop("perm_alerts", None)
    # har missing permission ka exact naam message me
    for _right, _label in B._BOT_RIGHT_LABELS.items():
        _kw = dict(_full97); _kw[_right] = False
        _m97 = FakeChatMember(FakeUser(FakeApp.me.id, "Chulbuli"),
                              "administrator", B.ChatPrivileges(**_kw))
        _is97, _miss97 = B._bot_missing_rights(_m97, [_right])
        _msg97 = B._bot_perm_message("test", _is97, _miss97)
        check(f"v2697 missing {_right} exact naam",
              _is97 is True and _miss97 == [_right]
              and f"'{_label}'" in _msg97
              and "admin to banaya hai" in _msg97, _msg97)
    # bot admin hi nahi
    _m97 = FakeChatMember(FakeUser(FakeApp.me.id, "Chulbuli"), "member", None)
    _is97, _miss97 = B._bot_missing_rights(_m97, ["can_promote_members"])
    check("v2697 bot member hai to wahi bolo",
          _is97 is False
          and "admin hi nahi hu" in B._bot_perm_message("promote", _is97, _miss97))
    # unknown check par command nahi rukta
    check("v2697 unknown member missing khali",
          B._bot_missing_rights(None, ["can_delete_messages"]) == (None, []))
    # promote: bot admin hai par Add New Admins off -> exact message,
    # promote call nahi, owner ko DM alert ek baar
    _kw = dict(_full97); _kw["can_promote_members"] = False
    FakeApp.member_privileges[-100970] = B.ChatPrivileges(**_kw)
    _tgt97 = FakeMessage("hi", uid=555101, name="Target97", chat_id=-100970)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app97, FakeMessage(".promote 1", uid=_owner,
                                            name="Sanji", chat_id=-100970,
                                            reply_to=_tgt97))
    check("v2697 promote missing Add New Admins exact",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("'Add New Admins'" in t and "admin to banaya hai" in t
                  for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    _alerts97 = [t for cid, t in FakeMessage.outbox
                 if cid == _owner and "Permission problem" in t]
    check("v2697 owner DM alert group+permission ke sath",
          len(_alerts97) == 1 and "Add New Admins" in _alerts97[0]
          and "Test Group" in _alerts97[0], str(_alerts97))
    # dobara wahi din -> dusra alert nahi (dedupe)
    FakeMessage.outbox.clear()
    await B.cmd_promote(_app97, FakeMessage(".promote 1", uid=_owner,
                                            name="Sanji", chat_id=-100970,
                                            reply_to=_tgt97))
    check("v2697 owner alert din me ek baar per group",
          not any(cid == _owner and "Permission problem" in t
                  for cid, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # ban: bot ke pass Ban Users off -> exact message, ban call nahi
    _kw = dict(_full97); _kw["can_restrict_members"] = False
    FakeApp.member_privileges[-100971] = B.ChatPrivileges(**_kw)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_ban(_app97, FakeMessage("/ban", uid=_owner, name="Sanji",
                                        chat_id=-100971, reply_to=_tgt97))
    check("v2697 ban missing Ban Users exact",
          not any(c[0] == "ban" for c in FakeApp.calls)
          and any("'Ban Users'" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # pin: Pin Messages off
    _kw = dict(_full97); _kw["can_pin_messages"] = False
    FakeApp.member_privileges[-100972] = B.ChatPrivileges(**_kw)
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_pin(_app97, FakeMessage("/pin", uid=_owner, name="Sanji",
                                        chat_id=-100972, reply_to=_tgt97))
    check("v2697 pin missing Pin Messages exact",
          not any(c[0] == "pin" for c in FakeApp.calls)
          and any("'Pin Messages'" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # bot admin hi nahi (member) -> promote par wahi sach
    FakeApp.member_status[-100973] = "member"
    FakeApp.calls.clear(); FakeMessage.outbox.clear()
    await B.cmd_promote(_app97, FakeMessage(".promote 2", uid=_owner,
                                            name="Sanji", chat_id=-100973,
                                            reply_to=_tgt97))
    check("v2697 bot member promote exact",
          not any(c[0] == "promote" for c in FakeApp.calls)
          and any("admin hi nahi hu" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    FakeApp.member_status.pop(-100973, None)
    # _mod_fail: permission hai phir bhi Telegram mana kare to sach bolo
    FakeMessage.outbox.clear()
    _exc97 = B.ChatAdminRequired("CHAT_ADMIN_REQUIRED")
    await B._mod_fail(FakeMessage("/ban", uid=_owner, chat_id=-100974),
                      "ban", _exc97, "ban", "Target97", client=_app97)
    check("v2697 mod fail permission hote hue sach",
          any("permission bhi hai" in t for _, t in FakeMessage.outbox)
          and not any("admin banao" in t for _, t in FakeMessage.outbox),
          str(FakeMessage.outbox))
    # Panel Group Permissions text: admin group + member group
    _saved_chats97 = B.DATA["chats"]
    B.DATA["chats"] = {
        "-100970": {"title": "Moonlight97", "msgs": {}, "warns": {}},
        "-100973": {"title": "MemberGroup97", "msgs": {}, "warns": {}}}
    FakeApp.member_status[-100973] = "member"
    _ptext97 = await B._group_perms_text(_app97)
    B.DATA["chats"] = _saved_chats97
    check("v2697 panel group permissions list",
          "Moonlight97" in _ptext97 and "❌ Add New Admins" in _ptext97
          and "✅ Delete Messages" in _ptext97
          and "MemberGroup97" in _ptext97 and "admin NAHI hu" in _ptext97,
          _ptext97[:600])
    check("v2697 panel button hai",
          any(getattr(b, "callback_data", "") == "own:groupperms"
              for row in B.owner_keyboard().inline_keyboard for b in row))
    FakeApp.member_status.pop(-100973, None)
    FakeApp.member_privileges.pop(-100970, None)
    FakeApp.member_privileges.pop(-100971, None)
    FakeApp.member_privileges.pop(-100972, None)
    B.DATA["chats"].pop("-100970", None)
    B.DATA["chats"].pop("-100973", None)
    B.DATA.pop("perm_alerts", None)
    # realistic Pyrogram objects (raw parse jaise live aata hai)
    from pyrogram import raw as _raw97
    from pyrogram.types import ChatMember as _CM97, User as _U97
    _rights97 = _raw97.types.ChatAdminRights(
        change_info=True, delete_messages=True, ban_users=True,
        invite_users=True, pin_messages=True, add_admins=True,
        manage_call=True, other=True)
    _parsed97 = _CM97._parse(
        None,
        _raw97.types.ChannelParticipantAdmin(
            user_id=FakeApp.me.id, inviter_id=_owner, promoted_by=_owner,
            date=1700000000, admin_rights=_rights97, can_edit=True, rank=""),
        {FakeApp.me.id: _raw97.types.User(id=FakeApp.me.id, first_name="Chulbuli", restriction_reason=[]),
         _owner: _raw97.types.User(id=_owner, first_name="Sanji", restriction_reason=[])}, {})
    check("v2697 realistic pyrogram privileges parse",
          _parsed97.privileges.can_promote_members is True
          and _parsed97.privileges.can_restrict_members is True
          and B._bot_missing_rights(_parsed97, list(B._BOT_ALL_RIGHTS)) == (True, []),
          str(_parsed97.privileges))
    # basic group admin: privileges None = sab rights, missing nahi
    _basic97 = _CM97._parse(
        None,
        _raw97.types.ChatParticipantAdmin(
            user_id=FakeApp.me.id, inviter_id=_owner, date=1700000000),
        {FakeApp.me.id: _raw97.types.User(id=FakeApp.me.id, first_name="Chulbuli", restriction_reason=[]),
         _owner: _raw97.types.User(id=_owner, first_name="Sanji", restriction_reason=[])}, {})
    check("v2697 basic group admin privileges None = full",
          _basic97.privileges is None
          and B._bot_missing_rights(_basic97, ["can_promote_members"]) == (True, []))
    # _bot_member "me" use karta hai, numeric id nahi
    _seen97 = []
    class _MeApp97(FakeApp):
        async def get_chat_member(self, chat_id, user_id):
            _seen97.append(user_id)
            return FakeChatMember(FakeUser(FakeApp.me.id, "Chulbuli"),
                                  "administrator", B.ChatPrivileges(**_full97))
    await B._bot_member(_MeApp97(), -100970)
    check("v2697 bot member check 'me' se", _seen97 == ["me"], str(_seen97))

    # ---- v2.6.98: command speed (Sanji: Baka faster hai) ----
    check("v2698 version", B.VERSION >= "2.6.98", B.VERSION)
    _src98 = open(B.__file__).read()
    check("v2698 workers 32 main+clone", _src98.count("workers=32") >= 2)
    check("v2698 dot fast path handler registered",
          "dot_command_fast_path" in _src98 and "_DOT_FAST_RE" in _src98)
    # counting client: promote me get_chat_member calls ginno
    class _CountApp98(FakeApp):
        def __init__(self):
            self.member_calls = []
        async def get_chat_member(self, chat_id, user_id):
            self.member_calls.append(user_id)
            return await FakeApp.get_chat_member(self, chat_id, user_id)
    _app98 = _CountApp98()
    _tgt98 = FakeMessage("hi", uid=555001, name="Target98", chat_id=-100980)
    FakeApp.member_status_by_user[555001] = "member"
    FakeMessage.outbox.clear()
    _msg98 = FakeMessage(".promote 2", uid=7966027018, name="Sanji",
                         chat_id=-100980, reply_to=_tgt98)
    _stopped98 = False
    try:
        await B.dot_command_fast_path(_app98, _msg98)
    except B.StopPropagation:
        _stopped98 = True
    check("v2698 dot promote fast path + StopPropagation (chat pipeline skip)",
          _stopped98 and any("admin ban gaya" in t for _c, t in FakeMessage.outbox),
          str(FakeMessage.outbox[-2:]))
    check("v2698 promote member calls sirf target+bot (duplicate nahi)",
          _app98.member_calls == [555001, "me"], str(_app98.member_calls))
    # dusra promote turant: bot member cache se, sirf target fresh call
    _app98.member_calls.clear()
    FakeMessage.outbox.clear()
    _msg98b = FakeMessage(".promote 2", uid=7966027018, name="Sanji",
                          chat_id=-100980, reply_to=_tgt98)
    try:
        await B.dot_command_fast_path(_app98, _msg98b)
    except B.StopPropagation:
        pass
    check("v2698 dusra promote bhi sirf target+bot parallel calls",
          _app98.member_calls == [555001, "me"], str(_app98.member_calls))
    FakeApp.member_status_by_user.pop(555001, None)
    # pehle se admin (kisi aur ka banaya) — fast sahi jawab
    class _AdminTgt98(FakeApp):
        async def get_chat_member(self, chat_id, user_id):
            m = await FakeApp.get_chat_member(self, chat_id, user_id)
            if user_id == 555002:
                m.status = "administrator"
                m.can_be_edited = False
            return m
    _tgt98c = FakeMessage("hi", uid=555002, name="Sakshi98", chat_id=-100981)
    FakeMessage.outbox.clear()
    try:
        await B.dot_command_fast_path(
            _AdminTgt98(),
            FakeMessage(".promote 2", uid=7966027018, name="Sanji",
                        chat_id=-100981, reply_to=_tgt98c))
    except B.StopPropagation:
        pass
    check("v2698 pehle se admin par sahi message",
          any("pehle se admin hai" in t for _c, t in FakeMessage.outbox),
          str(FakeMessage.outbox[-2:]))
    # track_user sync save nahi karta (debounced schedule hota hai)
    _sched98 = []
    _real_sched98 = B._schedule_save_data
    _real_save98 = B.save_data
    B._schedule_save_data = lambda delay=2.0: _sched98.append(delay)
    B.save_data = lambda: _sched98.append("sync")
    try:
        B.track_user(FakeMessage("hello speed", uid=555003, name="Speed98",
                                 chat_id=-100982))
    finally:
        B._schedule_save_data = _real_sched98
        B.save_data = _real_save98
    check("v2698 track_user debounced save, sync save nahi",
          _sched98 == [1.0], str(_sched98))
    # slash command group handler me dobara track nahi hota
    _track98 = []
    _real_track98 = B.track_user
    B.track_user = lambda m: _track98.append(1)
    try:
        await B.group_text_handler(FakeApp(), FakeMessage(
            "/bal", uid=555004, name="Slash98", chat_id=-100983))
    finally:
        B.track_user = _real_track98
    check("v2698 slash command par group handler track skip",
          _track98 == [], str(_track98))
    for _u98 in ("555001", "555002", "555003", "555004"):
        B.DATA["users"].pop(_u98, None)
    for _c98 in ("-100980", "-100981", "-100982", "-100983"):
        B.DATA["chats"].pop(_c98, None)


    # ---- v2.6.99: AI chain budget (live logs 2027-01-01: ek reply me
    # 13 model, 53 second; openrouter selected tha isliye Gemini aakhir
    # me, 7 empty model, muse-ember 404, Gemini rude reject) ----
    check("v2699 budget constants",
          B.AI_MAX_TRIES == 6 and B.AI_MAX_TRIES_PER_PROVIDER == 2
          and B.AI_TIME_BUDGET_SECS == 15.0)
    check("v2699 chain chhoti hai",
          B.AI_MODELS == ["google/gemma-4-31b-it:free",
                          "google/gemma-4-26b-a4b-it:free",
                          "z-ai/glm-5.3:free", "openrouter/free"],
          str(B.AI_MODELS))
    # Gemini key ho to normal order me Gemini pehle, selected baad me
    _sv99 = {k: os.environ.get(k) for k in
             ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
              "MISTRAL_API_KEY")}
    _sv99p = B.DATA.get("ai_provider")
    _sv99k = dict(B.DATA.get("ai_keys") or {})
    try:
        B.DATA["ai_keys"] = {}
        os.environ["GEMINI_API_KEY"] = "AIza-test99"
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test99"
        os.environ.pop("GROQ_API_KEY", None)
        os.environ.pop("MISTRAL_API_KEY", None)
        B.DATA["ai_provider"] = "openrouter"
        check("v2699 gemini pehle selected openrouter ke baad bhi",
              B.ai_provider_order() == ["gemini", "openrouter"],
              str(B.ai_provider_order()))
        check("v2699 normal chain gemini se shuru",
              B._ai_chain()[0][0] == "gemini", str(B._ai_chain()[:3]))
        # Ek reply me max 6 try, provider se max 2 — sab fail mock
        os.environ["GROQ_API_KEY"] = "gsk_test99"
        os.environ["MISTRAL_API_KEY"] = "mstrl_test99"
        B._AI_LAST_429.clear()
        _calls99 = []
        _real99 = B._ai_post
        def _fail99(provider, model, messages, quiet=False):
            _calls99.append((provider, model))
            B._AI_LAST_POST_ERROR = "429 (free limit / TPM)"
            return None
        B._ai_post = _fail99
        try:
            _r99 = await B.ai_chat_reply("kya haal hai dost", "Tester99",
                                         chat_id=9901, user_id=9901,
                                         chat_type="private")
        finally:
            B._ai_post = _real99
        from collections import Counter as _C99
        _cnt99 = _C99(p for p, _m in _calls99)
        check("v2699 ek reply max 6 try provider max 2",
              _r99 is None and len(_calls99) <= 6
              and all(v <= 2 for v in _cnt99.values()),
              str(_calls99))
        check("v2699 pehle try gemini ke",
              _calls99 and _calls99[0][0] == "gemini", str(_calls99))
        # Rude reply normal mode me chat me nahi jata
        B._AI_LAST_429.clear()
        _calls99.clear()
        def _rude99(provider, model, messages, quiet=False):
            _calls99.append((provider, model))
            return "tere paas dimaag ke naam pe sirf ghussa hai abe bsdk"
        B._ai_post = _rude99
        try:
            _r99b = await B.chat_reply_ai("kya haal hai dost", "Tester99",
                                          chat_id=9902, user_id=9902,
                                          chat_type="private")
        finally:
            B._ai_post = _real99
        check("v2699 rude reply chat me nahi canned gaya",
              "bsdk" not in _r99b and "dimaag ke naam" not in _r99b
              and bool(_r99b), _r99b)
        # Normal mode prompt me sakht sweet rule jata hai
        _msgs99 = []
        B._AI_LAST_429.clear()
        def _cap99(provider, model, messages, quiet=False):
            _msgs99.append(messages)
            return "hieee yaar kya haal hai"
        B._ai_post = _cap99
        try:
            await B.ai_chat_reply("kya haal hai dost", "Tester99",
                                  chat_id=9903, user_id=9903,
                                  chat_type="private")
        finally:
            B._ai_post = _real99
        check("v2699 normal mode sakht sweet prompt",
              bool(_msgs99) and "NORMAL MODE" in _msgs99[0][0]["content"]
              and "rude, beizzati, gaali ya roast bilkul nahi"
              in _msgs99[0][0]["content"])
    finally:
        for _k99, _v99 in _sv99.items():
            if _v99 is None:
                os.environ.pop(_k99, None)
            else:
                os.environ[_k99] = _v99
        if _sv99p is None:
            B.DATA.pop("ai_provider", None)
        else:
            B.DATA["ai_provider"] = _sv99p
        B.DATA["ai_keys"] = _sv99k
        B._AI_LAST_429.clear()
    for _u99 in ("9901", "9902", "9903"):
        B.DATA["users"].pop(_u99, None)
        B.DATA.get("history", {}).pop(_u99, None)

    # ---- v2.7.0: reactions dikhen + sticker comment band + DM-started
    # user ko group me DM invite band (Sanji 2027-01-01) ----
    check("v270 version", B.VERSION == "2.7.0", B.VERSION)
    check("v270 react chance/cooldown sane",
          B.REACT_CHANCE >= 0.4 and B.REACT_COOLDOWN <= 60,
          f"{B.REACT_CHANCE}/{B.REACT_COOLDOWN}")
    check("v270 react emojis bina variation selector",
          all("\ufe0f" not in e for e in B.REACT_EMOJIS)
          and "❤" in B.REACT_EMOJIS, str(B.REACT_EMOJIS))
    _sv270 = (B._botapi_call_sync, B.REACT_CHANCE,
              B.DATA.get("toggles", {}).get("reactions"),
              dict(B._REACT_STATS))
    try:
        B.DATA.setdefault("toggles", {})["reactions"] = True
        B.REACT_CHANCE = 1.0
        _rc270 = []
        B._botapi_call_sync = lambda m, pr: (_rc270.append((m, pr)),
                                             {"ok": True, "result": True})[1]
        B._REACT_LAST.clear()
        _ok270 = await B._maybe_react(None, -270001, 42, "i love you cute")
        check("v270 reaction Bot API sahi payload ❤",
              _ok270 and _rc270 == [("setMessageReaction",
                  {"chat_id": -270001, "message_id": 42,
                   "reaction": [{"type": "emoji", "emoji": "❤"}],
                   "is_big": False})], str(_rc270))
        _ok270b = await B._maybe_react(None, -270001, 43, "haha")
        check("v270 reaction cooldown success ke baad",
              not _ok270b and len(_rc270) == 1, str(_rc270))
        # force (panel test): cooldown/chance/toggle bypass
        B.DATA["toggles"]["reactions"] = False
        _ok270c = await B._maybe_react(None, -270001, 44, "mast best",
                                       force=True)
        check("v270 reaction force test bypass",
              _ok270c and len(_rc270) == 2
              and _rc270[1][1]["reaction"][0]["emoji"] == "🔥", str(_rc270))
        _ok270d = await B._maybe_react(None, -270002, 45, "haha")
        check("v270 reactions toggle OFF to nahi",
              not _ok270d and len(_rc270) == 2, str(_rc270))
        B.DATA["toggles"]["reactions"] = True
        # fail par 👍 retry: pehla emoji invalid, dusra chal gaya
        _rc270.clear(); B._REACT_LAST.clear()
        def _flaky270(m, pr):
            _rc270.append((m, pr))
            if pr["reaction"][0]["emoji"] != "👍":
                raise RuntimeError("Bad Request: REACTION_INVALID")
            return {"ok": True, "result": True}
        B._botapi_call_sync = _flaky270
        _ok270e = await B._maybe_react(None, -270003, 46, "mast best")
        check("v270 reaction fail par 👍 retry",
              _ok270e and len(_rc270) == 2
              and _rc270[1][1]["reaction"][0]["emoji"] == "👍", str(_rc270))
        # dono fail: wajah stats me, cooldown nahi, chat me error nahi
        B._botapi_call_sync = lambda m, pr: (_ for _ in ()).throw(
            RuntimeError("Bad Request: chat not found"))
        B._REACT_LAST.clear(); B._REACT_FAIL_LOG_LAST = 0
        _ok270f = await B._maybe_react(None, -270004, 47, "haha")
        check("v270 reaction fail wajah stats me cooldown nahi",
              not _ok270f and -270004 not in B._REACT_LAST
              and "chat not found" in B._REACT_STATS["last_error"],
              str(B._REACT_STATS))
        # panel: toggles screen me Reactions toggle + test button,
        # react_test dabane par panel message par reaction
        B._botapi_call_sync = lambda m, pr: (_rc270.append((m, pr)),
                                             {"ok": True, "result": True})[1]
        _rc270.clear()
        FakeMessage.edits.clear()
        _tq270 = FakeCallbackQuery("own:toggles", uid=B.OWNER_ID,
                                   message=FakeMessage("panel", uid=B.OWNER_ID,
                                                       chat_id=B.OWNER_ID,
                                                       ctype="private"))
        await B.owner_callbacks(FakeApp(), _tq270)
        _tg270 = [e for e in FakeMessage.edits if "Feature Toggles" in e[1]]
        _btns270 = [b.callback_data for row in
                    _tg270[-1][2]["reply_markup"].inline_keyboard
                    for b in row] if _tg270 else []
        check("v270 panel reactions toggle + test button",
              "own:tg_reactions" in _btns270
              and "own:react_test" in _btns270, str(_btns270))
        _pm270 = FakeMessage("panel", uid=B.OWNER_ID,
                             chat_id=B.OWNER_ID, ctype="private")
        _rt270 = FakeCallbackQuery("own:react_test", uid=B.OWNER_ID,
                                   message=_pm270)
        await B.owner_callbacks(FakeApp(), _rt270)
        check("v270 panel react_test reaction lagata hai",
              len(_rc270) == 1
              and _rc270[0][1]["chat_id"] == B.OWNER_ID
              and _rc270[0][1]["message_id"] == _pm270.id
              and any("lag gaya" in str(a[0]) for a in _rt270.answers),
              f"{_rc270} {_rt270.answers}")
    finally:
        B._botapi_call_sync, B.REACT_CHANCE = _sv270[0], _sv270[1]
        if _sv270[2] is None:
            B.DATA.get("toggles", {}).pop("reactions", None)
        else:
            B.DATA["toggles"]["reactions"] = _sv270[2]
        B._REACT_STATS.clear(); B._REACT_STATS.update(_sv270[3])
        B._REACT_LAST.clear()

    # sticker: comment/tareef/sawal band, jawab sirf sticker se
    check("v270 sticker lines me comment nahi",
          not any(w in ln.lower() for ln in B.STICKER_REPLY_LINES
                  for w in ("sticker", "kahan se", "kaha se", "mast hai",
                            "cute hai", "favourite", "bhejega")),
          str(B.STICKER_REPLY_LINES))
    class _StickerApp270:
        def __init__(self): self.stickers = []
        async def send_sticker(self, chat_id, sticker, **kw):
            self.stickers.append((chat_id, sticker, kw))
            return SimpleNamespace(id=9)
    _sa270 = _StickerApp270()
    _sv_pool270 = list(B.DATA.get("sticker_pool", []))
    try:
        B.DATA["sticker_pool"] = ["LEARNED_270_A", "LEARNED_270_B"]
        FakeMessage.outbox.clear()
        _in270 = FakeMessage("", uid=270111, chat_id=270111, ctype="private")
        _in270.sticker = SimpleNamespace(file_id="INCOMING_270")
        B._STICKER_REPLY_LAST.clear()
        _sent270 = await B._sticker_reply(_sa270, _in270, group=False)
        check("v270 sticker ka jawab sirf sticker, text nahi",
              _sent270 and len(_sa270.stickers) == 1
              and len(FakeMessage.outbox) == 0,
              f"{_sa270.stickers} {FakeMessage.outbox}")
        # pool khali: natural line, sticker comment nahi
        B.DATA["sticker_pool"] = []
        FakeMessage.outbox.clear()
        B._STICKER_REPLY_LAST.clear()
        _sent270b = await B._sticker_reply(_sa270, _in270, group=False)
        _line270 = FakeMessage.outbox[-1][1] if FakeMessage.outbox else ""
        check("v270 sticker pool khali to natural line",
              _sent270b and _line270 in B.STICKER_REPLY_LINES, _line270)
    finally:
        B.DATA["sticker_pool"] = _sv_pool270
        B._STICKER_REPLY_LAST.clear()

    # DM invite: DM-started ko kabhi nahi, non-started ko haan
    _sv_tg270 = dict(B.DATA.get("toggles", {}))
    try:
        B.DATA.setdefault("toggles", {})["dm_invite"] = True
        # non-started: threshold par invite milta hai
        _u270a = 270001
        B.DATA["users"].pop(str(_u270a), None)
        B.DATA["memory"].pop(str(_u270a), None)
        B.DATA.get("history", {}).pop(str(_u270a), None)
        B.DATA.get("recent", {}).pop(str(_u270a), None)
        check("v270 non-started pehchan", not B._is_dm_started(_u270a))
        B.get_memory(_u270a)["group_chat_count"] = \
            B._dm_invite_target(_u270a) - 1
        _r270a, _inv270a = B._maybe_dm_invite(_u270a, "acha ji")
        check("v270 non-started ko invite milta hai",
              _inv270a and any(ln in _r270a for ln in B.DM_INVITE_LINES),
              _r270a)
        # DM-started (dm flag): threshold par bhi invite nahi,
        # AI ki invite line bhi kat jati hai
        _u270b = 270002
        B.DATA["memory"].pop(str(_u270b), None)
        B.get_user(_u270b)["dm"] = True
        B.get_memory(_u270b)["group_chat_count"] = 99
        check("v270 dm flag se pehchan", B._is_dm_started(_u270b))
        _r270b, _inv270b = B._maybe_dm_invite(
            _u270b, "acha sun\nDM me aaja, wahan aaram se baat karte hain")
        check("v270 DM-started ko invite nahi, line kati",
              not _inv270b and "dm me" not in _r270b.lower()
              and "acha sun" in _r270b, _r270b)
        _r270c, _inv270c = B._maybe_dm_invite(_u270b, "dm me aa jao na")
        check("v270 sirf invite wali reply natural line bani",
              not _inv270c and "dm me" not in _r270c.lower()
              and bool(_r270c), _r270c)
        # DM-started (sirf history saboot)
        _u270d = 270003
        B.DATA["users"].pop(str(_u270d), None)
        B.DATA["memory"].pop(str(_u270d), None)
        B.DATA.setdefault("history", {})[str(_u270d)] = [
            {"u": "X", "uid": _u270d, "t": "hi", "c": 0, "ts": 1}]
        check("v270 history se DM-started pehchan",
              B._is_dm_started(_u270d))
        # prompt block: group me DM-started ke liye invite band rule
        _blk270 = B._cross_context_block(_u270b, "group", "Tester270")
        check("v270 prompt me DM invite band rule",
              "DM me aa jao" in _blk270 and "kabhi mat" in _blk270,
              _blk270[:200])
        # DM reference (purani baat) invite nahi hai — katna nahi chahiye
        check("v270 DM reference nahi katta",
              B._strip_dm_invite_text("tune DM me bola tha na wahi wala")
              == "tune DM me bola tha na wahi wala")
    finally:
        B.DATA["toggles"] = _sv_tg270
        for _u270x in ("270001", "270002", "270003"):
            B.DATA["users"].pop(_u270x, None)
            B.DATA["memory"].pop(_u270x, None)
            B.DATA.get("history", {}).pop(_u270x, None)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:", FAIL)
        sys.exit(1)


asyncio.run(main())
