"""Cầu nối Telegram private chat → API phiên; chạy riêng bằng long polling."""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import os
from vectoriis.paths import REPO_ROOT
from pathlib import Path
import re
import sqlite3
import time

import httpx
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)
VN_TIME = timezone(timedelta(hours=7))
ROOT = REPO_ROOT

# Người chưa được cấp quyền nhận một câu trả lời, không phải im lặng. Câu này không nêu mã mời hay ID nào.
DENIED_TEXT = (
    "Bạn chưa được cấp quyền dùng trợ lý này. "
    "Nếu bạn có link mời, hãy mở lại link đó và bấm Start; nếu không, vui lòng liên hệ người quản trị."
)
# Mỗi người chỉ nhận câu trên một lần trong khoảng này, để người lạ không dùng bot để spam.
DENIED_COOLDOWN_SECONDS = 600
DENIED_MAX_TRACKED = 1000


class TelegramError(RuntimeError):
    """Chỉ chứa mã lỗi, không chứa URL có bot token hoặc payload khách."""


class Sender(BaseModel):
    id: int
    is_bot: bool = False


class Chat(BaseModel):
    id: int
    type: str


class Message(BaseModel):
    message_id: int
    date: int
    chat: Chat
    sender: Sender = Field(alias="from")
    text: str | None = None


class Update(BaseModel):
    update_id: int
    message: Message | None = None


class StateStore:
    """Lưu offset/phiên và claim bền vững; không lưu token hay nội dung chat."""

    def __init__(self, path: Path, bot_id: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.bot_id = bot_id
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS tg_offsets (bot INTEGER PRIMARY KEY, value INTEGER);"
            "CREATE TABLE IF NOT EXISTS tg_sessions (key TEXT PRIMARY KEY, session TEXT);"
            "CREATE TABLE IF NOT EXISTS tg_updates "
            "(bot INTEGER, id INTEGER, status TEXT, PRIMARY KEY(bot, id));"
            "CREATE TABLE IF NOT EXISTS tg_members (key TEXT PRIMARY KEY);"
        )

    def close(self) -> None:
        self.db.close()

    def key(self, chat_id: int) -> str:
        return hashlib.sha256(f"{self.bot_id}:{chat_id}".encode()).hexdigest()

    def session(self, chat_id: int) -> str | None:
        row = self.db.execute(
            "SELECT session FROM tg_sessions WHERE key = ?", (self.key(chat_id),)
        ).fetchone()
        return row[0] if row else None

    def set_session(self, chat_id: int, session_id: str | None) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO tg_sessions VALUES (?, ?)",
                (self.key(chat_id), session_id),
            )

    def member_key(self, user_id: int, invite_code: str) -> str:
        # Key gồm mã mời: đổi TELEGRAM_INVITE_CODE là thu hồi mọi người đã tham gia bằng mã cũ.
        return hashlib.sha256(f"{self.bot_id}:{invite_code}:{user_id}".encode()).hexdigest()

    def is_member(self, user_id: int, invite_code: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM tg_members WHERE key = ?", (self.member_key(user_id, invite_code),)
        ).fetchone() is not None

    def add_member(self, user_id: int, invite_code: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO tg_members VALUES (?)",
                (self.member_key(user_id, invite_code),),
            )

    def claim(self, update_id: int) -> bool:
        with self.db:
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO tg_updates VALUES (?, ?, 'started')",
                (self.bot_id, update_id),
            )
        return cursor.rowcount == 1

    def finish(self, update_id: int, status: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE tg_updates SET status = ? WHERE bot = ? AND id = ?",
                (status, self.bot_id, update_id),
            )

    def offset(self) -> int:
        row = self.db.execute(
            "SELECT value FROM tg_offsets WHERE bot = ?", (self.bot_id,)
        ).fetchone()
        return row[0] if row else 0

    def advance(self, update_id: int) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO tg_offsets VALUES (?, ?) ON CONFLICT(bot) "
                "DO UPDATE SET value = MAX(value, excluded.value)",
                (self.bot_id, update_id + 1),
            )


class TelegramAPI:
    def __init__(self, token: str, client: httpx.Client) -> None:
        self.root = f"https://api.telegram.org/bot{token}"
        self.client = client

    def call(self, method: str, payload: dict | None = None) -> object:
        """Không retry write: Telegram có thể đã nhận tin trước khi timeout."""
        try:
            response = self.client.post(f"{self.root}/{method}", json=payload or {})
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise TelegramError("telegram_transport_error") from None
        if not isinstance(body, dict) or not body.get("ok"):
            code = (
                body.get("error_code", response.status_code)
                if isinstance(body, dict) else response.status_code
            )
            raise TelegramError(f"telegram_api_error_{code}")
        return body["result"]

    def send(self, chat_id: int, text: str) -> None:
        # Giới hạn theo UTF-16, kể cả emoji; gửi plain text, không parse Markdown.
        chunks: list[str] = []
        chunk, size = "", 0
        for char in text or "Hệ thống chưa có phản hồi.":
            units = len(char.encode("utf-16-le")) // 2
            if size + units > 4000:
                chunks.append(chunk)
                chunk, size = "", 0
            chunk += char
            size += units
        chunks.append(chunk)
        for part in chunks:
            self.call("sendMessage", {"chat_id": chat_id, "text": part})


class TelegramAdapter:
    def __init__(
        self, telegram: TelegramAPI, backend: httpx.Client,
        state: StateStore, allowed_users: set[int], invite_code: str = "",
        public_access: bool = False,
    ) -> None:
        self.telegram = telegram
        self.backend = backend
        self.state = state
        self.allowed_users = allowed_users
        self.invite_code = invite_code
        self.public_access = public_access
        self._denied_at: dict[int, float] = {}
    def is_allowed(self, message: Message) -> bool:
        """Allowlist, link mời ``/start <mã>``, hoặc mọi user private khi public."""
        if self.public_access:
            return True
        user_id = message.sender.id
        if user_id in self.allowed_users:
            return True
        if not self.invite_code:
            return False
        if self.state.is_member(user_id, self.invite_code):
            return True
        parts = (message.text or "").split()
        if (len(parts) == 2 and parts[0] == "/start"
                and hmac.compare_digest(parts[1].encode(), self.invite_code.encode())):
            self.state.add_member(user_id, self.invite_code)
            return True
        return False

    def deny(self, message: Message) -> None:
        """Báo cho người chưa được cấp quyền, tối đa một lần mỗi DENIED_COOLDOWN_SECONDS.

        Không tạo phiên, không gọi backend, không ghi gì ngoài bộ nhớ. Lỗi gửi (ví dụ người dùng đã chặn
        bot) chỉ được ghi log: một câu từ chối không được làm dừng vòng polling của người khác."""
        now = time.monotonic()
        last = self._denied_at.get(message.sender.id)
        if last is not None and now - last < DENIED_COOLDOWN_SECONDS:
            return
        if len(self._denied_at) >= DENIED_MAX_TRACKED:
            self._denied_at = {user: at for user, at in self._denied_at.items()
                               if now - at < DENIED_COOLDOWN_SECONDS}
            if len(self._denied_at) >= DENIED_MAX_TRACKED:
                return  # Bị quét: bỏ qua thay vì để bộ nhớ lớn dần.
        # Ghi mốc trước khi gửi: gửi lỗi cũng không bị thử lại ngay ở tin kế tiếp.
        self._denied_at[message.sender.id] = now
        try:
            self.telegram.send(message.chat.id, DENIED_TEXT)
            logger.info("Đã báo một người dùng chưa được cấp quyền.")
        except TelegramError as error:
            logger.warning("Không gửi được thông báo chưa cấp quyền (%s).", error)

    def post(self, path: str, payload: dict) -> dict:
        response = self.backend.post(path, json=payload)
        response.raise_for_status()
        return response.json()

    def dispatch(self, update: Update) -> None:
        """Chỉ private chat; Telegram ID không được coi là customer_id/SĐT."""
        message = update.message
        if (message is None or message.chat.type != "private" or message.sender.is_bot
                or message.chat.id != message.sender.id):
            return
        if not self.is_allowed(message):
            self.deny(message)
            return
        if not self.state.claim(update.update_id):
            logger.warning("Bỏ update đã claim; không tự chạy lại write chưa rõ kết quả.")
            return
        try:
            self.handle(message, update.update_id)
        except TelegramError:
            self.state.finish(update.update_id, "uncertain")
            logger.error("Gửi phản hồi chưa rõ kết quả; không tự gửi lại.")
            return
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            self.state.finish(update.update_id, "uncertain")
            logger.error("Backend xử lý chưa rõ kết quả; kiểm tra phiên/đơn trước khi thử lại.")
            try:
                self.telegram.send(message.chat.id,
                    "Kết nối hệ thống đang gián đoạn. Lượt vừa rồi chưa xác định được kết quả; "
                    "vui lòng chờ người vận hành kiểm tra trước khi gửi lại yêu cầu đặt đơn.")
            except TelegramError:
                logger.error("Không xác nhận được việc gửi thông báo lỗi; không retry.")
            return
        self.state.finish(update.update_id, "done")

    def handle(self, message: Message, update_id: int) -> None:
        chat_id = message.chat.id
        text = (message.text or "").strip()
        command = text.split(maxsplit=1)[0].split("@")[0] if text else ""
        if command in {"/start", "/help"}:
            self.telegram.send(chat_id,
                "Xin chào, tôi là trợ lý AI của Vectoriis. Bạn có thể nhắn để được tư vấn. "
                "Dùng /end để kết thúc và ghi nhớ phiên; /new để mở phiên mới. "
                "Bản này hỗ trợ tin nhắn văn bản trong chat riêng.")
            return
        session_id = self.state.session(chat_id)
        if command in {"/end", "/new"}:
            if session_id:
                result = self.post(f"/api/sessions/{session_id}/end", {})
                if result.get("status") not in {"finalized", "already_finalized", "empty_session"}:
                    raise ValueError("session_not_finalized")
                self.state.set_session(chat_id, None)
            self.telegram.send(chat_id, "Đã kết thúc phiên. Tin nhắn tiếp theo sẽ mở phiên mới.")
            return
        if not text or len(text) > 4000 or command.startswith("/"):
            self.telegram.send(
                chat_id, "Vui lòng gửi văn bản tối đa 4000 ký tự; /help để xem hướng dẫn."
            )
            return
        call_date = datetime.fromtimestamp(message.date, VN_TIME).date().isoformat()
        if session_id:
            response = self.backend.get(f"/api/sessions/{session_id}")
            if response.status_code == 404:
                # Phiên trống đã bị xóa (idle discard) hoặc không còn tồn tại.
                self.state.set_session(chat_id, None)
                session_id = None
            else:
                response.raise_for_status()
                if response.json().get("status") == "ended":
                    self.state.set_session(chat_id, None)
                    session_id = None
        if not session_id:
            result = self.post("/api/sessions", {"channel": "telegram", "call_date": call_date})
            session_id = result["session_id"]
            self.state.set_session(chat_id, session_id)
        # Cùng bot/update luôn cùng key, không dùng số điện thoại giả hoặc đổi key khi lỗi.
        digest = hashlib.sha256(f"tg:{self.state.bot_id}:{update_id}".encode()).digest()[:16]
        turn_id = "T" + base64.urlsafe_b64encode(digest).decode().rstrip("=")
        result = self.post(f"/api/sessions/{session_id}/turns", {
            "turn_id": turn_id, "message": text, "input_mode": "chat_teencode",
            "metadata": {"call_date": call_date, "channel": "telegram"},
        })
        self.telegram.send(chat_id, result["reply"])


def main() -> None:
    """Entry point tách khỏi FastAPI; chỉ một poller cho mỗi bot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true",
        help="Kiểm tra kết nối, không nhận/gửi chat",
    )
    args = parser.parse_args()
    from vectoriis.settings import load_env_files
    load_env_files()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # httpx log request URL có bot token; không bật HTTP debug khi chạy worker.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Thiếu TELEGRAM_BOT_TOKEN trong .env.")
    public_setting = os.getenv("TELEGRAM_PUBLIC", "false").strip().lower()
    if public_setting not in {"true", "false"}:
        raise SystemExit("TELEGRAM_PUBLIC chỉ chấp nhận true hoặc false.")
    public_access = public_setting == "true"
    backend_url = os.getenv("TELEGRAM_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    headers = {"X-Internal-Token": os.getenv("BACKEND_INTERNAL_TOKEN", "")}
    state: StateStore | None = None
    try:
        with httpx.Client(timeout=40) as client, httpx.Client(
            base_url=backend_url, headers=headers, timeout=180,
        ) as backend:
            telegram = TelegramAPI(token, client)
            bot = telegram.call("getMe")
            webhook = telegram.call("getWebhookInfo")
            logger.info("Bot @%s: token hợp lệ.", bot["username"])
            if webhook.get("url"):
                raise SystemExit("Bot đang dùng webhook; dừng cấu hình đó trước khi dùng polling.")
            health = backend.get("/health")
            health.raise_for_status()
            if health.json().get("status") != "ok":
                raise SystemExit("Backend health chưa sẵn sàng.")
            logger.info("Backend health OK (chưa chứng minh DB/LLM sẵn sàng).")
            if args.check:
                return
            try:
                allowed = {
                    int(value.strip())
                    for value in os.getenv("TELEGRAM_ALLOWED_USER_IDS", "").split(",")
                    if value.strip()
                }
            except ValueError:
                raise SystemExit(
                    "TELEGRAM_ALLOWED_USER_IDS phải là danh sách số, cách nhau bằng dấu phẩy."
                ) from None
            invite_code = os.getenv("TELEGRAM_INVITE_CODE", "").strip()
            # Telegram chỉ nhận tham số deep link gồm A-Z a-z 0-9 _ - (tối đa 64 ký tự).
            if invite_code and not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", invite_code):
                raise SystemExit("TELEGRAM_INVITE_CODE phải dài 16–64 ký tự A-Z, a-z, 0-9, _ hoặc -.")
            if not public_access and not allowed and not invite_code:
                raise SystemExit(
                    "Đặt TELEGRAM_PUBLIC=true, TELEGRAM_ALLOWED_USER_IDS hoặc "
                    "TELEGRAM_INVITE_CODE trước khi chạy."
                )
            path = Path(os.getenv("TELEGRAM_STATE_PATH") or ROOT / "runs/telegram/state.db")
            state = StateStore(path, bot["id"])
            adapter = TelegramAdapter(
                telegram, backend, state, allowed, invite_code, public_access,
            )
            if invite_code:
                logger.info(
                    "Link mời: https://t.me/%s?start=<TELEGRAM_INVITE_CODE>", bot["username"]
                )
            logger.info("Đang chờ tin nhắn private từ allowlist/link mời; Ctrl+C để dừng.")
            while True:
                try:
                    updates = telegram.call("getUpdates", {
                        "offset": state.offset(), "timeout": 25, "allowed_updates": ["message"],
                    })
                except TelegramError as error:
                    if str(error) != "telegram_transport_error":
                        raise  # 409: poller khác; 401/429: cần kiểm tra trước khi chạy lại.
                    logger.warning("Mất kết nối polling; thử lại sau 3 giây.")
                    time.sleep(3)
                    continue
                for raw in updates:
                    try:
                        update = Update.model_validate(raw)
                    except ValidationError:
                        if isinstance(raw.get("update_id"), int):
                            state.advance(raw["update_id"])
                        continue
                    adapter.dispatch(update)
                    state.advance(update.update_id)
    except KeyboardInterrupt:
        logger.info("Đã dừng worker; offset và phiên được giữ lại.")
    except (TelegramError, httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        # Không dùng str/traceback của HTTP exception vì URL có thể chứa token.
        raise SystemExit(
            f"Kết nối chưa sẵn sàng ({type(error).__name__}); kiểm tra mạng/backend/token."
        ) from None
    finally:
        if state:
            state.close()


if __name__ == "__main__":
    main()
