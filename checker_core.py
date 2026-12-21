import json
import os
import random
import re
import threading
import time
import unittest
from collections import OrderedDict
from datetime import datetime
import html as html_lib
import io
from urllib.parse import parse_qs, unquote, urlparse

try:
    from curl_cffi import requests as cffi_requests
    HAS_CURL_CFFI = True
except ImportError:
    cffi_requests = None
    HAS_CURL_CFFI = False

try:
    import requests as std_requests
    from requests.adapters import HTTPAdapter
    HAS_STD_REQUESTS = True
except ImportError:
    std_requests = None
    HTTPAdapter = None
    HAS_STD_REQUESTS = False


MAX_CACHE_ENTRIES = 12000

# --- BIỂU THỨC CHÍNH QUY ĐÃ BIÊN DỊCH SẴN ---
PC_LINK_RE = re.compile(
    r"^https?://(?:www\.|m\.)?threads\.(?:net|com)/(?:@[^/?#]+/)?(?:post|t)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
MOBILE_SHARE_RE = re.compile(
    r"^https?://(?:www\.|m\.)?threads\.(?:net|com)/share/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
POST_PATH_RE = re.compile(r"/(?:post|t)/([A-Za-z0-9_-]+)")
EMBEDDED_POST_URL_RE = re.compile(
    r"https?:\\?/\\?/(?:www\.)?threads\.(?:net|com)\\?/@[A-Za-z0-9_.]+\\?/(?:post|t)\\?/[A-Za-z0-9_-]+"
)
SCRIPT_JSON_RE = re.compile(
    r'<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
NON_VISIBLE_RE = re.compile(
    r"<(?:script|style|svg|title)[^>]*>.*?</(?:script|style|svg|title)>",
    re.IGNORECASE | re.DOTALL,
)
META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
META_ATTR_RE = re.compile(r'([a-zA-Z_:.-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
CANONICAL_LINK_RE = re.compile(
    r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']|'
    r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']canonical["\']',
    re.IGNORECASE,
)
TITLE_TAG_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
POST_ID_RE = re.compile(r'"post_id"\s*:\s*"\d{10,}"')
DESC_PREFIX_RE = re.compile(
    r"^[^:]+?\(@[^)]+\)\s+(?:on|trên)\s+Threads:\s*",
    re.IGNORECASE,
)
TITLE_AUTHOR_RE = re.compile(r"^(.+?)\s*\(@([A-Za-z0-9_.]+)\)", re.IGNORECASE)
EMBED_BODY_RE = re.compile(
    r'<div[^>]+class=["\'][^"\']*BodyTextContainer[^"\']*["\'][^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
TIME_TAG_RE = re.compile(r'<time[^>]+datetime=["\']([^"\']+)["\']', re.IGNORECASE)
TAG_STRIP_RE = re.compile(r"<[^>]+>")
GENERIC_POST_BY_RE = re.compile(r"^(?:post|bài viết)\s+(?:by|của)\s+@", re.IGNORECASE)
WHITESPACE_RE = re.compile(r"\s+")
UID_COOKIE_RE = re.compile(r"(?:^|;\s*)ds_user_id=(\d+)")

# --- BỘ NHẬN DIỆN NGÔN NGỮ BÀI VIẾT NƯỚC NGOÀI ---
URL_STRIP_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
MENTION_TAG_STRIP_RE = re.compile(r"[@#][A-Za-z0-9_.]+")
FOREIGN_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
    r"\u0e00-\u0e7f\u0400-\u04ff\u0600-\u06ff\u0900-\u097f\u0590-\u05ff\u1100-\u11ff]"
)
SHARED_ACCENT_RE = re.compile(r"[àáâãèéêìíòóôõùúýÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝ]")
EN_CONTRACTION_RE = re.compile(r"\b[a-z]+['’](?:s|t|re|ve|ll|m|d)\b", re.IGNORECASE)
WORD_TOKEN_RE = re.compile(r"[a-zA-ZÀ-ỹ]{2,}")

VN_UNIQUE_CHARS = frozenset(
    "ăơưđĂƠƯĐ"
    "ảẳẩẻểỉỏổởủửỷẢẲẨẺỂỈỎỔỞỦỬỶ"
    "ạặậẹệịọộợụựỵẠẶẬẸỆỊỌỘỢỤỰỴ"
    "ằắẵầấẫềếễồốỗờớỡừứữẰẮẴẦẤẪỀẾỄỒỐỖỜỚỠỪỨỮ"
    "ĩũỹĨŨỸ"
)
NON_VN_LATIN_CHARS = frozenset("ñÑçÇ¿¡ßäöüÄÖÜëïîûËÏÎÛşğışŞĞİłźżćńśŁŹŻĆŃŚåøæœÅØÆŒ")

VN_ACCENTED_COMMON = frozenset({
    "tôi", "yêu", "em", "anh", "là", "và", "của", "nhà", "có", "không", "làm",
    "gì", "tối", "nay", "ngày", "mai", "sáng", "chiều", "đêm", "này", "thế",
    "nào", "mà", "thì", "nên", "vì", "nhưng", "nếu", "còn", "đã", "sẽ", "cho",
    "với", "trong", "trên", "ngoài", "đây", "đó", "kia", "đâu", "ai", "sao",
    "quá", "lắm", "rồi", "chưa", "mới", "cũ", "người", "mình", "bạn", "các",
    "những", "một", "hai", "ba", "cái", "con", "về", "đi", "đến", "từ", "tại",
    "vào", "ra", "lên", "xuống", "được", "bị", "phải", "biết", "thấy", "nói",
    "muốn", "cần", "cũng", "rất", "hơn", "nhất", "lúc", "khi", "bây", "giờ",
    "thích", "quán", "chơi", "học", "ngon", "đẹp", "buồn", "vui", "chúc",
})

FOREIGN_ACCENTED_STOPWORDS = frozenset({
    "qué", "para", "por", "una", "uno", "las", "los", "del", "con", "sin",
    "sobre", "pero", "porque", "como", "más", "muy", "todo", "toda", "todos",
    "gracias", "hola", "amigo", "amigos", "día", "días", "noche", "noches",
    "vida", "amor", "buenas", "buenos", "est", "une", "des", "les", "pour",
    "dans", "avec", "mais", "vous", "nous", "ils", "elles", "sur", "pas",
    "plus", "très", "bien", "bonjour", "merci", "tout", "monde", "beaucoup",
    "não", "você", "vocês", "muito", "está", "estão", "são", "com", "sem",
    "mas", "tudo", "bom", "boa", "obrigado", "obrigada", "über", "nicht",
    "und", "der", "die", "das", "ist", "sind", "ich", "wir", "sie", "für", "mit",
})

VN_ASCII_WORDS = frozenset({
    "khong", "ko", "kg", "hok", "hong", "hem", "dc", "duoc", "cua", "nhung",
    "thi", "nay", "kia", "day", "sao", "vay", "zay", "dzay", "nhe", "nha",
    "nhi", "qua", "lam", "troi", "oi", "gi", "dau", "nao", "roi", "chua",
    "dang", "cung", "cx", "den", "trong", "ngoai", "tren", "duoi", "nguoi",
    "minh", "tui", "toi", "tao", "anh", "chi", "chu", "bac", "ong", "cai",
    "thang", "dua", "yeu", "thich", "ghet", "buon", "vui", "dep", "xau",
    "ngon", "rat", "hoi", "luon", "nua", "thoi", "chao", "xin", "loi",
    "phai", "dung", "sai", "biet", "hieu", "nghi", "thay", "noi", "xem",
    "coi", "uong", "ngu", "choi", "hoc", "mua", "tien", "ngay", "thang",
    "sang", "chieu", "dem", "hom", "tuan", "gio", "phut", "giay", "mn",
    "mng", "ae", "ck", "vk", "ny", "nyc", "dt", "xe", "chuc", "mung", "tet",
    "hanh", "phuc", "gia", "dinh", "cong", "viec", "phim", "nhac", "quan",
    "giay", "xinh", "thuong", "cuoi", "khoc", "met", "doi", "khat", "nong",
    "lanh", "nang", "bao", "nhieu", "nhanh", "cham", "cao", "thap", "nho",
    "dai", "ngan", "moi", "tot", "that", "len", "xuong", "vao", "lai",
    "ngoi", "chay", "nhay", "doc", "viet", "nghe", "nhin", "giac", "tinh",
    "kieu", "chuyen", "truoc", "tiep", "tuc", "tuyet", "vong", "di", "ve",
    "hay", "khac", "nhau", "bua", "nua", "chut", "xiu", "xong", "nhat",
})

FOREIGN_ASCII_WORDS = frozenset({
    "the", "is", "are", "was", "were", "been", "being", "have", "has", "had",
    "does", "did", "would", "could", "should", "must", "shall", "this", "that",
    "these", "those", "what", "which", "who", "whom", "whose", "where", "when",
    "why", "how", "with", "from", "into", "about", "between", "through",
    "during", "before", "after", "because", "while", "although", "though",
    "unless", "until", "since", "and", "but", "not", "you", "your", "yours",
    "they", "them", "their", "theirs", "she", "her", "hers", "him", "his",
    "our", "ours", "its", "just", "really", "very", "much", "more", "most",
    "some", "every", "please", "thank", "thanks", "sorry", "hello", "everyone",
    "today", "tomorrow", "yesterday", "people", "life", "time", "good", "best",
    "better", "worst", "think", "know", "want", "need", "going", "gonna",
    "wanna", "gotta", "never", "always", "maybe", "actually", "literally",
    "basically", "seriously", "honestly", "someone", "anyone", "nobody",
    "everybody", "everything", "nothing", "something", "anything", "happy",
    "birthday", "morning", "night", "friend", "friends", "world", "money",
    "still", "even", "only", "also", "then", "than", "here", "there",
    "for", "will", "can", "all", "out", "now", "get", "make", "like", "just",
    "aku", "kamu", "saya", "kita", "kami", "mereka", "yang", "dan", "ini",
    "itu", "tidak", "bukan", "nggak", "gak", "banget", "bisa", "untuk",
    "dengan", "kalau", "tapi", "udah", "sudah", "lagi", "sama", "sekali",
    "sayang", "ang", "mga", "nang", "hindi", "ako", "ikaw", "siya", "naman",
    "talaga", "pero", "para", "bakit", "kailan", "saan", "paano",
    "hola", "gracias", "buenas", "noches", "amigos", "bonjour", "merci",
    "tout", "monde", "beaucoup", "avec", "pour", "dans", "mais",
})

DEAD_MARKERS = (
    "sorry, this page isn't available",
    "sorry, this page isn&#039;t available",
    "the link you followed may be broken",
    "trang này không khả dụng",
    "liên kết bạn theo dõi có thể bị hỏng",
    "post unavailable",
    "bài viết không khả dụng",
    "this post was deleted",
    "bài viết này đã bị xóa",
    "content isn't available",
    "content is unavailable",
    "nội dung này không khả dụng",
)

GENERIC_DESCRIPTIONS = (
    "say more with threads",
    "instagram's text-based conversation app",
    "nói nhiều hơn với threads",
    "ứng dụng trò chuyện bằng văn bản của instagram",
    "see this post by @",
    "xem bài viết này của @",
    "see more from @",
)

NOISE_TEXTS = frozenset({
    "threads",
    "log in",
    "sign up",
    "đăng nhập",
    "đăng ký",
    "view on threads",
    "xem trên threads",
    "reply",
    "trả lời",
    "repost",
    "đăng lại",
    "share",
    "chia sẻ",
    "like",
    "thích",
    "thread not available",
    "thread isn't available",
    "something went wrong",
    "đã xảy ra lỗi",
})

PREVIEW_USER_AGENTS = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "WhatsApp/2.24.16.76 A",
)

BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}


def clean_single_line(text):
    return WHITESPACE_RE.sub(" ", (text or "")).strip()


class BoundedLRU:
    """Bộ nhớ đệm LRU có giới hạn dung lượng, an toàn đa luồng."""

    def __init__(self, capacity=MAX_CACHE_ENTRIES):
        self.capacity = capacity
        self._data = OrderedDict()

    def get(self, key, default=None):
        if key not in self._data:
            return default
        self._data.move_to_end(key)
        return self._data[key]

    def set(self, key, value):
        if key in self._data:
            self._data.move_to_end(key)
        self._data[key] = value
        if len(self._data) > self.capacity:
            self._data.popitem(last=False)

    def clear(self):
        self._data.clear()


class CookieNormalizer:
    """Chuẩn hóa chuỗi Cookie từ raw text, header Cookie, cURL bash và cURL Windows CMD."""

    _SINGLE_COOKIE_RE = re.compile(r"(?:-b|--cookie)\s+'([^']+)'")
    _DOUBLE_COOKIE_RE = re.compile(r'(?:-b|--cookie)\s+"((?:[^"\\]|\\.)+)"')
    _HEADER_SINGLE_RE = re.compile(r"-H\s+'cookie:\s*([^']+)'", re.IGNORECASE)
    _HEADER_DOUBLE_RE = re.compile(r'-H\s+"cookie:\s*((?:[^"\\]|\\.)+)"', re.IGNORECASE)
    _CMD_ESCAPE_RE = re.compile(r'\^([\\"&|<>()%!^])')

    @classmethod
    def normalize(cls, raw_text):
        s = (raw_text or "").strip()
        if not s:
            return ""

        if s.lower().startswith("curl "):
            m = cls._SINGLE_COOKIE_RE.search(s) or cls._HEADER_SINGLE_RE.search(s)
            if m:
                return m.group(1).strip()

            m = cls._DOUBLE_COOKIE_RE.search(s) or cls._HEADER_DOUBLE_RE.search(s)
            if m:
                return m.group(1).replace('\\"', '"').strip()

            unescaped = s.replace("^%^", "%").replace('^\\^"', '\\"')
            unescaped = cls._CMD_ESCAPE_RE.sub(r"\1", unescaped)

            m = cls._DOUBLE_COOKIE_RE.search(unescaped) or cls._HEADER_DOUBLE_RE.search(unescaped)
            if m:
                return m.group(1).replace('\\"', '"').strip()

            m = cls._SINGLE_COOKIE_RE.search(unescaped) or cls._HEADER_SINGLE_RE.search(unescaped)
            if m:
                return m.group(1).strip()

        return re.sub(r"^cookie:\s*", "", s, flags=re.IGNORECASE).strip()

    @staticmethod
    def extract_uid(cookie_str):
        m = UID_COOKIE_RE.search(cookie_str or "")
        return m.group(1) if m else ""


class LanguageDetector:
    """Phát hiện bài viết gốc tiếng nước ngoài chính xác cao."""

    @classmethod
    def is_foreign_post_text(cls, text):
        if not text:
            return False, ""

        stripped = URL_STRIP_RE.sub(" ", text)
        stripped = MENTION_TAG_STRIP_RE.sub(" ", stripped)
        stripped = clean_single_line(stripped)
        if not stripped:
            return False, ""

        vn_unique_cnt = sum(1 for ch in stripped if ch in VN_UNIQUE_CHARS)
        foreign_script_cnt = len(FOREIGN_SCRIPT_RE.findall(stripped))

        if foreign_script_cnt >= 2:
            if vn_unique_cnt >= 3 and vn_unique_cnt >= foreign_script_cnt:
                return False, ""
            return True, "Bài viết chữ nước ngoài"

        if vn_unique_cnt >= 1:
            return False, ""

        if any(ch in NON_VN_LATIN_CHARS for ch in stripped):
            return True, "Bài viết tiếng nước ngoài"

        raw_words = [w.lower() for w in WORD_TOKEN_RE.findall(stripped)]
        if not raw_words:
            return False, ""

        if SHARED_ACCENT_RE.search(stripped):
            vn_acc_hits = sum(1 for w in raw_words if w in VN_ACCENTED_COMMON)
            fr_acc_hits = sum(1 for w in raw_words if w in FOREIGN_ACCENTED_STOPWORDS)
            if vn_acc_hits >= 1 and vn_acc_hits >= fr_acc_hits:
                return False, ""
            if fr_acc_hits >= 1:
                return True, "Bài viết tiếng nước ngoài"
            ascii_words = [w for w in raw_words if w.isascii()]
            vn_hits = sum(1 for w in ascii_words if w in VN_ASCII_WORDS)
            fr_hits = sum(1 for w in ascii_words if w in FOREIGN_ASCII_WORDS)
            if fr_hits >= 1 and vn_hits == 0:
                return True, "Bài viết tiếng nước ngoài"
            return False, ""

        has_contraction = bool(EN_CONTRACTION_RE.search(stripped))
        vn_hits = sum(1 for w in raw_words if w in VN_ASCII_WORDS)
        fr_hits = sum(1 for w in raw_words if w in FOREIGN_ASCII_WORDS)

        if has_contraction and vn_hits == 0:
            return True, "Bài viết tiếng nước ngoài"
        if fr_hits >= 1 and vn_hits == 0:
            return True, "Bài viết tiếng nước ngoài"
        if fr_hits >= 2 and fr_hits > vn_hits * 2:
            return True, "Bài viết tiếng nước ngoài"
        if len(raw_words) >= 4 and vn_hits == 0:
            return True, "Bài viết tiếng nước ngoài"

        return False, ""


class ThreadsParser:
    """Phân tích URL, HTML, thẻ Meta, /embed và JSON SSR của Threads tối ưu CPU."""

    @staticmethod
    def clean_canonical_url(raw_url):
        parsed = urlparse(raw_url)
        return f"https://www.threads.com{parsed.path}".rstrip("/")

    @staticmethod
    def extract_shortcode(url):
        m = POST_PATH_RE.search(url or "")
        return m.group(1) if m else None

    @classmethod
    def extract_next_post_url(cls, login_url):
        parsed = urlparse(login_url)
        qs = parse_qs(parsed.query)
        for candidate in qs.get("next", []):
            decoded = unquote(candidate)
            if POST_PATH_RE.search(urlparse(decoded).path):
                return cls.clean_canonical_url(decoded)
        return None

    @staticmethod
    def extract_all_metas(html_text):
        metas = {}
        if not html_text:
            return metas
        for m in META_TAG_RE.finditer(html_text):
            tag = m.group(0)
            key = ""
            content = ""
            for am in META_ATTR_RE.finditer(tag):
                attr_name = am.group(1).lower()
                attr_val = am.group(2) if am.group(2) is not None else (am.group(3) or "")
                if attr_name in ("property", "name") and not key:
                    key = attr_val.lower()
                elif attr_name == "content":
                    content = attr_val
            if key and content and key not in metas:
                metas[key] = html_lib.unescape(content).strip()
        return metas

    @classmethod
    def find_post_url_in_html(cls, html_text, metas=None):
        meta_map = metas if metas is not None else cls.extract_all_metas(html_text)
        og_url = meta_map.get("og:url", "")
        if og_url and POST_PATH_RE.search(og_url):
            return cls.clean_canonical_url(og_url)

        m = CANONICAL_LINK_RE.search(html_text)
        if m:
            href = html_lib.unescape((m.group(1) or m.group(2) or "").strip())
            if POST_PATH_RE.search(href):
                return cls.clean_canonical_url(href)

        embedded = EMBEDDED_POST_URL_RE.search(html_text)
        if embedded:
            return cls.clean_canonical_url(html_lib.unescape(embedded.group(0).replace("\\/", "/")))
        return None

    @staticmethod
    def is_valid_text(text):
        cleaned = clean_single_line(text)
        if not cleaned:
            return False
        low = cleaned.lower()
        if low in NOISE_TEXTS:
            return False
        if any(m in low for m in DEAD_MARKERS):
            return False
        if any(g in low for g in GENERIC_DESCRIPTIONS):
            return False
        if GENERIC_POST_BY_RE.match(low):
            return False
        return True

    @staticmethod
    def has_dead_message(html_text):
        if not html_text:
            return False
        visible = NON_VISIBLE_RE.sub(" ", html_text).lower()
        return any(m in visible for m in DEAD_MARKERS)

    @staticmethod
    def normalize_timestamp(val):
        if val is None or isinstance(val, bool):
            return None
        try:
            ts = float(val)
        except (TypeError, ValueError):
            return None
        if ts > 1e11:
            ts /= 1000.0
        if ts < 1_577_836_800 or ts > 4_102_444_800:
            return None
        return ts

    @classmethod
    def parse_iso_datetime(cls, dt_str):
        if not dt_str:
            return None
        s = dt_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            return cls.normalize_timestamp(dt.timestamp())
        except Exception:
            return None

    @classmethod
    def extract_html_time_tags(cls, html_text):
        if not html_text or "<time" not in html_text.lower():
            return []
        timestamps = []
        for m in TIME_TAG_RE.finditer(html_text):
            ts = cls.parse_iso_datetime(m.group(1))
            if ts is not None and (not timestamps or abs(ts - timestamps[-1]) > 0.5):
                timestamps.append(ts)
        return timestamps

    @staticmethod
    def format_ts(ts):
        if ts is None:
            return "?"
        try:
            return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")
        except Exception:
            return "?"

    @staticmethod
    def format_duration(diff_seconds):
        sec = max(0, int(round(diff_seconds)))
        if sec < 60:
            return f"{sec} giây"
        if sec < 3600:
            return f"{sec // 60} phút"
        if sec < 86400:
            h = sec // 3600
            m = (sec % 3600) // 60
            return f"{h}h {m:02d}p"
        days = sec // 86400
        rem_h = (sec % 86400) // 3600
        total_h = diff_seconds / 3600.0
        return f"{days} ngày {rem_h:02d}h ({total_h:.1f}h)"

    @staticmethod
    def unwrap_post_obj(item):
        if not isinstance(item, dict):
            return None
        if isinstance(item.get("post"), dict):
            return item["post"]
        if "code" in item or "taken_at" in item or "pk" in item:
            return item
        return None

    @classmethod
    def extract_text_from_post_dict(cls, post):
        caption = post.get("caption")
        if isinstance(caption, dict):
            txt = caption.get("text")
            if isinstance(txt, str) and cls.is_valid_text(txt):
                return clean_single_line(txt)

        tpai = post.get("text_post_app_info")
        if isinstance(tpai, dict):
            tf = tpai.get("text_fragments")
            if isinstance(tf, dict) and isinstance(tf.get("fragments"), list):
                parts = [
                    frag["plaintext"]
                    for frag in tf["fragments"]
                    if isinstance(frag, dict) and isinstance(frag.get("plaintext"), str)
                ]
                joined = clean_single_line("".join(parts))
                if cls.is_valid_text(joined):
                    return joined
        return ""

    @classmethod
    def extract_from_ssr_json(cls, html_text, shortcode):
        empty = {
            "found_node": False,
            "text": "",
            "post_ts": None,
            "cmt_ts": None,
            "is_root_post": False,
            "root_text": "",
            "found_root_post": False,
            "root_id": "",
            "root_code": "",
        }
        if not html_text or not shortcode or shortcode not in html_text:
            return empty

        priority_raws = []
        secondary_raws = []
        for m in SCRIPT_JSON_RE.finditer(html_text):
            raw = m.group(1).strip()
            if shortcode in raw:
                priority_raws.append(raw)
            elif "taken_at" in raw:
                secondary_raws.append(raw)

        if not priority_raws:
            return empty

        target_nodes = []
        all_posts = []
        posts_by_pk = {}
        thread_root_ts = None
        thread_root_text = ""
        thread_root_id = ""
        thread_root_code = ""
        found_root_post = False
        explicit_reply_chain = False
        root_post_candidate = False

        def record_root(root_obj):
            nonlocal thread_root_ts, thread_root_text, thread_root_id, thread_root_code, found_root_post
            if not isinstance(root_obj, dict):
                return
            found_root_post = True
            if not thread_root_id:
                thread_root_id = str(root_obj.get("pk") or root_obj.get("id") or "").split("_")[0]
            if not thread_root_code and isinstance(root_obj.get("code"), str):
                thread_root_code = root_obj["code"]
            if thread_root_ts is None:
                r_ts = cls.normalize_timestamp(root_obj.get("taken_at"))
                if r_ts is not None:
                    thread_root_ts = r_ts
            if not thread_root_text:
                r_txt = cls.extract_text_from_post_dict(root_obj)
                if r_txt:
                    thread_root_text = r_txt

        def walk(node):
            nonlocal explicit_reply_chain, root_post_candidate
            if isinstance(node, dict):
                has_target = node.get("code") == shortcode

                t_items = node.get("thread_items")
                if isinstance(t_items, list) and t_items:
                    chain = [p for p in (cls.unwrap_post_obj(it) for it in t_items) if p]
                    for idx_p, p in enumerate(chain):
                        if p.get("code") == shortcode:
                            has_target = True
                            if idx_p > 0:
                                explicit_reply_chain = True
                                record_root(chain[0])
                            elif idx_p == 0 and len(chain) > 1:
                                tpai = p.get("text_post_app_info") or {}
                                if not (
                                    tpai.get("reply_to_author")
                                    or tpai.get("reply_to_post_id")
                                    or tpai.get("is_reply")
                                ):
                                    root_post_candidate = True

                if isinstance(node.get("code"), str):
                    all_posts.append(node)
                    pk_raw = str(node.get("pk") or node.get("id") or "").split("_")[0]
                    if pk_raw:
                        posts_by_pk[pk_raw] = node
                    if node.get("code") == shortcode:
                        target_nodes.append(node)

                for val in node.values():
                    if isinstance(val, (dict, list)):
                        if walk(val):
                            has_target = True

                if has_target:
                    ct = node.get("containing_thread")
                    if isinstance(ct, dict) and isinstance(ct.get("thread_items"), list) and ct["thread_items"]:
                        root_p = cls.unwrap_post_obj(ct["thread_items"][0])
                        if root_p and root_p.get("code") != shortcode:
                            explicit_reply_chain = True
                            record_root(root_p)

                return has_target

            if isinstance(node, list):
                found_any = False
                for item in node:
                    if isinstance(item, (dict, list)) and walk(item):
                        found_any = True
                return found_any
            return False

        for raw in priority_raws:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            walk(data)

        if not target_nodes:
            return empty

        if (thread_root_ts is None or not thread_root_text) and secondary_raws:
            for raw in secondary_raws:
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                walk(data)

        is_root_post = root_post_candidate and not explicit_reply_chain
        text = ""
        cmt_ts = None
        target_ref = target_nodes[0]

        for node in target_nodes:
            if not text:
                txt = cls.extract_text_from_post_dict(node)
                if txt:
                    text = txt
            if cmt_ts is None:
                ts_val = cls.normalize_timestamp(node.get("taken_at"))
                if ts_val is not None:
                    cmt_ts = ts_val
                    target_ref = node

        tpai_target = (
            target_ref.get("text_post_app_info")
            if isinstance(target_ref.get("text_post_app_info"), dict)
            else {}
        )
        hint_root_id = str(tpai_target.get("root_post_id") or "").split("_")[0]
        if hint_root_id and not thread_root_id:
            thread_root_id = hint_root_id

        if (thread_root_ts is None or not thread_root_text) and not is_root_post:
            if hint_root_id and hint_root_id in posts_by_pk:
                record_root(posts_by_pk[hint_root_id])

            if thread_root_ts is None or not thread_root_text:
                cur = target_ref
                visited = set()
                for _ in range(10):
                    c_tpai = cur.get("text_post_app_info") if isinstance(cur.get("text_post_app_info"), dict) else {}
                    parent_id = str(c_tpai.get("reply_to_post_id") or "").split("_")[0]
                    if not parent_id or parent_id in visited or parent_id not in posts_by_pk:
                        break
                    visited.add(parent_id)
                    cur = posts_by_pk[parent_id]
                if cur is not target_ref:
                    record_root(cur)

        if (thread_root_ts is None or not thread_root_text) and not is_root_post and cmt_ts is not None:
            for p in all_posts:
                if p is target_ref:
                    break
                if p.get("code") != shortcode:
                    p_ts = cls.normalize_timestamp(p.get("taken_at"))
                    if p_ts is not None and p_ts <= cmt_ts + 60:
                        record_root(p)
                        break

        if thread_root_ts is not None and cmt_ts is not None and thread_root_ts > cmt_ts + 60:
            thread_root_ts = None

        if thread_root_ts is None and not found_root_post and not is_root_post:
            if (
                tpai_target.get("is_reply") is False
                and not tpai_target.get("reply_to_author")
                and not tpai_target.get("reply_to_post_id")
            ):
                is_root_post = True

        return {
            "found_node": True,
            "text": text,
            "post_ts": thread_root_ts,
            "cmt_ts": cmt_ts,
            "is_root_post": is_root_post,
            "root_text": thread_root_text,
            "found_root_post": found_root_post,
            "root_id": thread_root_id,
            "root_code": thread_root_code,
        }

    @classmethod
    def extract_meta_text(cls, html_text, metas=None):
        meta_map = metas if metas is not None else cls.extract_all_metas(html_text)
        desc = meta_map.get("og:description") or meta_map.get("twitter:description") or meta_map.get("description") or ""
        if not desc:
            return ""
        stripped = DESC_PREFIX_RE.sub("", desc).strip()
        return clean_single_line(stripped) if cls.is_valid_text(stripped) else ""

    @classmethod
    def extract_embed_html_texts(cls, html_text, metas=None):
        if not html_text or "BodyTextContainer" not in html_text:
            return "", ""

        meta_map = metas if metas is not None else cls.extract_all_metas(html_text)
        ignored_names = set()
        og_title = meta_map.get("og:title", "")
        if og_title:
            m_auth = TITLE_AUTHOR_RE.match(og_title)
            if m_auth:
                ignored_names.add(clean_single_line(m_auth.group(1)).lower())
                ignored_names.add(m_auth.group(2).lower())

        matches = []
        for m in EMBED_BODY_RE.finditer(html_text):
            raw = TAG_STRIP_RE.sub(" ", m.group(1))
            cleaned = clean_single_line(html_lib.unescape(raw))
            if cleaned.lower() not in ignored_names and cls.is_valid_text(cleaned):
                matches.append(cleaned)

        if len(matches) >= 2:
            return matches[0], matches[-1]
        if len(matches) == 1:
            return "", matches[0]
        return "", ""

    @classmethod
    def verify_live_html(cls, html_text, shortcode=None, metas=None):
        if not html_text or cls.has_dead_message(html_text):
            return False

        title_m = TITLE_TAG_RE.search(html_text)
        if title_m:
            title_txt = html_lib.unescape(title_m.group(1)).strip()
            low_t = title_txt.lower()
            if "(@" in title_txt or "on threads" in low_t or "trên threads" in low_t:
                return True

        meta_map = metas if metas is not None else cls.extract_all_metas(html_text)
        og_title = meta_map.get("og:title", "")
        if og_title and ("(@" in og_title or "on threads" in og_title.lower() or "trên threads" in og_title.lower()):
            return True

        if cls.extract_meta_text(html_text, meta_map):
            return True
        if cls.extract_embed_html_texts(html_text, meta_map)[1]:
            return True
        if POST_ID_RE.search(html_text):
            return True
        if shortcode and f'"code":"{shortcode}"' in html_text:
            return True
        if shortcode and re.search(rf'"code"\s*:\s*"{re.escape(shortcode)}"', html_text):
            return True
        return False

    @classmethod
    def evaluate_comment_rules(
        cls, post_ts, cmt_ts, is_root_post, max_hours, root_text="", block_foreign_post=False
    ):
        if is_root_post:
            post_str = cls.format_ts(cmt_ts)
            return (
                "INVALID",
                "Link bài gốc (không phải cmt)",
                f"Bài viết gốc ({post_str}) - Không phải cmt",
                None,
                "ROOT_POST",
            )

        diff_hours = None
        if post_ts is not None and cmt_ts is not None and cmt_ts >= post_ts - 60:
            diff_hours = max(0.0, cmt_ts - post_ts) / 3600.0

        if block_foreign_post and root_text:
            is_foreign, foreign_reason = LanguageDetector.is_foreign_post_text(root_text)
            if is_foreign:
                preview = clean_single_line(root_text)
                if len(preview) > 58:
                    preview = preview[:55] + "..."
                summary = f'Bài ngoại: "{preview}"' if preview else foreign_reason
                return ("INVALID", foreign_reason, summary, diff_hours, "FOREIGN")

        if post_ts is None or cmt_ts is None:
            if cmt_ts is not None:
                return (
                    "UNKNOWN_TIME",
                    "Không lấy được giờ bài gốc",
                    f"Cmt: {cls.format_ts(cmt_ts)} | Bài gốc: bị ẩn/xóa",
                    None,
                    "",
                )
            return (
                "UNKNOWN_TIME",
                "Thiếu dữ liệu thời gian",
                "Không lấy được giờ đăng bài & cmt",
                None,
                "",
            )

        if cmt_ts < post_ts - 60:
            return (
                "UNKNOWN_TIME",
                "Lệch mốc giờ bài gốc/cmt",
                f"Bài: {cls.format_ts(post_ts)} > Cmt: {cls.format_ts(cmt_ts)}",
                None,
                "",
            )

        diff_sec = max(0.0, cmt_ts - post_ts)
        max_sec = max_hours * 3600.0
        dur_str = cls.format_duration(diff_sec)
        post_str = cls.format_ts(post_ts)
        cmt_str = cls.format_ts(cmt_ts)
        time_summary = f"Sau {dur_str} | Bài: {post_str} → Cmt: {cmt_str}"

        if diff_sec <= max_sec:
            return ("VALID", f"Hợp lệ (≤{max_hours:g}h)", time_summary, diff_hours, "")
        return ("INVALID", f"Quá {max_hours:g}h ({dur_str})", time_summary, diff_hours, "TIME_EXCEEDED")


class AdaptiveRateLimiter:
    """Bộ điều tiết AIMD tốc độ cao: xoay vòng Cookie, chịu lỗi 429, không khóa nhầm Cookie sống."""

    def __init__(self, cookie_pool=None, stop_event=None, base_interval=0.03, login_fail_threshold=3):
        self.lock = threading.Lock()
        self.stop_event = stop_event or threading.Event()
        self.cookie_pool = list(cookie_pool or [])
        self.cookie_cooldowns = {}
        self.cookie_login_fails = {}
        self.cookie_expired = set()
        self.cookie_rr_idx = 0
        self.next_slot_time = 0.0
        self.global_cooldown_until = 0.0
        self.backoff_factor = 1.0
        self.base_interval = base_interval
        self.login_fail_threshold = login_fail_threshold

    def reset(self, cookie_pool):
        with self.lock:
            self.cookie_pool = list(cookie_pool or [])
            self.cookie_cooldowns.clear()
            self.cookie_login_fails.clear()
            self.cookie_expired.clear()
            self.cookie_rr_idx = 0
            self.next_slot_time = 0.0
            self.global_cooldown_until = 0.0
            self.backoff_factor = 1.0

    def interruptible_sleep(self, seconds):
        deadline = time.monotonic() + max(0.0, seconds)
        while not self.stop_event.is_set():
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            time.sleep(min(0.04, rem))

    def acquire(self, exclude_indices=None):
        exclude = exclude_indices or set()
        wait_cookie = 0.0
        selected_idx = None
        selected_cookie = ""

        with self.lock:
            now = time.monotonic()
            n = len(self.cookie_pool)
            valid_indices = [i for i in range(n) if i not in self.cookie_expired and i not in exclude]

            if valid_indices:
                for offset in range(n):
                    idx = (self.cookie_rr_idx + offset) % n
                    if idx in valid_indices and self.cookie_cooldowns.get(idx, 0.0) <= now:
                        self.cookie_rr_idx = (idx + 1) % n
                        selected_idx = idx
                        selected_cookie = self.cookie_pool[idx]
                        break

                if selected_idx is None:
                    best_idx = min(valid_indices, key=lambda i: self.cookie_cooldowns.get(i, 0.0))
                    self.cookie_rr_idx = (best_idx + 1) % n
                    selected_idx = best_idx
                    selected_cookie = self.cookie_pool[best_idx]
                    wait_cookie = max(0.0, self.cookie_cooldowns.get(best_idx, 0.0) - now)

            active_cnt = max(1, len(valid_indices))
            base_gap = max(0.01, (self.base_interval / active_cnt) * self.backoff_factor)
            jitter = base_gap * random.uniform(0.85, 1.15)
            start_at = max(now + wait_cookie, self.global_cooldown_until, self.next_slot_time)
            self.next_slot_time = start_at + jitter
            total_wait = start_at - now

        if total_wait > 0:
            self.interruptible_sleep(total_wait)

        return selected_idx, selected_cookie

    def mark_429(self, cookie_idx, attempt):
        with self.lock:
            now = time.monotonic()
            if cookie_idx is not None:
                cooldown = min(25.0, 10.0 * (attempt + 1))
                self.cookie_cooldowns[cookie_idx] = max(self.cookie_cooldowns.get(cookie_idx, 0.0), now + cooldown)
            self.backoff_factor = min(3.5, self.backoff_factor * 1.45 + 0.15)
            valid_ready = [
                i
                for i in range(len(self.cookie_pool))
                if i not in self.cookie_expired and self.cookie_cooldowns.get(i, 0.0) <= now
            ]
            if not valid_ready:
                pause = min(5.0, 1.0 * (attempt + 1) + random.uniform(0.1, 0.4))
                self.global_cooldown_until = max(self.global_cooldown_until, now + pause)

    def mark_login_redirect(self, cookie_idx):
        if cookie_idx is None:
            return False
        with self.lock:
            fails = self.cookie_login_fails.get(cookie_idx, 0) + 1
            self.cookie_login_fails[cookie_idx] = fails
            if fails >= self.login_fail_threshold:
                self.cookie_expired.add(cookie_idx)
                return True
            return False

    def mark_ok(self, cookie_idx=None):
        with self.lock:
            if cookie_idx is not None:
                self.cookie_login_fails[cookie_idx] = 0
            if self.backoff_factor > 1.0:
                self.backoff_factor = max(1.0, self.backoff_factor - 0.08)

    def has_other_valid_cookie(self, tried_indices):
        with self.lock:
            return any(
                i not in self.cookie_expired and i not in tried_indices
                for i in range(len(self.cookie_pool))
            )


class ThreadsCheckerEngine:
    """Động cơ quét đa luồng độ trễ thấp với Cache LRU và Singleflight."""

    def __init__(self, stop_event=None, session_factory=None, preview_session_factory=None, base_interval=0.03):
        self.stop_event = stop_event or threading.Event()
        self.rate_limiter = AdaptiveRateLimiter(stop_event=self.stop_event, base_interval=base_interval)
        self._session_factory = session_factory
        self._preview_session_factory = preview_session_factory

        self.thread_local = threading.local()
        self._sessions_lock = threading.Lock()
        self._created_sessions = []

        self._cache_lock = threading.Lock()
        self._root_cache = BoundedLRU(MAX_CACHE_ENTRIES)
        self._result_cache = BoundedLRU(MAX_CACHE_ENTRIES)
        self._share_cache = BoundedLRU(MAX_CACHE_ENTRIES)
        self._inflight_events = {}

    def reset_for_run(self, cookie_pool, clear_caches=True):
        self.rate_limiter.reset(cookie_pool)
        if clear_caches:
            with self._cache_lock:
                self._result_cache.clear()
                self._inflight_events.clear()

    def clear_all_caches(self):
        with self._cache_lock:
            self._root_cache.clear()
            self._result_cache.clear()
            self._share_cache.clear()
            self._inflight_events.clear()

    def close_all_sessions(self):
        with self._sessions_lock:
            sessions = list(self._created_sessions)
            self._created_sessions.clear()
        for sess in sessions:
            try:
                sess.close()
            except Exception:
                pass
        self.thread_local = threading.local()

    def _register_session(self, sess):
        with self._sessions_lock:
            self._created_sessions.append(sess)
        return sess

    def _create_browser_session(self):
        if self._session_factory is not None:
            return self._session_factory()
        if HAS_CURL_CFFI:
            return cffi_requests.Session(impersonate="chrome")
        if HAS_STD_REQUESTS:
            sess = std_requests.Session()
            adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            sess.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    )
                }
            )
            return sess
        raise RuntimeError("Thiếu thư viện HTTP (hãy cài curl_cffi hoặc requests).")

    def _create_preview_session(self):
        if self._preview_session_factory is not None:
            return self._preview_session_factory()
        if HAS_CURL_CFFI:
            return cffi_requests.Session()
        if HAS_STD_REQUESTS:
            sess = std_requests.Session()
            adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            return sess
        raise RuntimeError("Thiếu thư viện HTTP (hãy cài curl_cffi hoặc requests).")

    def _get_browser_session(self, cookie_idx=None, reset=False):
        sessions = getattr(self.thread_local, "browser_sessions", None)
        if sessions is None:
            sessions = {}
            self.thread_local.browser_sessions = sessions

        key = cookie_idx if cookie_idx is not None else -1
        sess = sessions.get(key)
        if reset and sess is not None:
            try:
                sess.close()
            except Exception:
                pass
            sess = None

        if sess is None:
            sess = self._register_session(self._create_browser_session())
            sessions[key] = sess
        elif key == -1:
            try:
                sess.cookies.clear()
            except Exception:
                pass
        return sess

    def _get_preview_session(self, reset=False):
        sess = getattr(self.thread_local, "preview_sess", None)
        if reset and sess is not None:
            try:
                sess.close()
            except Exception:
                pass
            sess = None

        if sess is None:
            sess = self._register_session(self._create_preview_session())
            self.thread_local.preview_sess = sess
        return sess

    def _cache_root_info(self, root_id, root_code, post_ts, root_text):
        if post_ts is None and not root_text:
            return
        with self._cache_lock:
            for key in (root_id, root_code):
                if not key:
                    continue
                old_ts, old_txt = self._root_cache.get(key, (None, ""))
                self._root_cache.set(
                    key,
                    (post_ts if post_ts is not None else old_ts, root_text or old_txt),
                )

    def _lookup_root_info(self, root_id, root_code):
        with self._cache_lock:
            for key in (root_id, root_code):
                if key:
                    val = self._root_cache.get(key)
                    if val is not None:
                        return val
        return None, ""

    @staticmethod
    def _make_dead_result(idx, original_url, canonical_url, reason):
        return {
            "idx": idx,
            "url": original_url,
            "canonical_url": canonical_url,
            "resolved_path": "",
            "content": "",
            "root_text": "",
            "status": "DEAD",
            "reason": reason,
            "time_summary": "",
            "diff_hours": None,
            "invalid_type": "",
        }

    @staticmethod
    def _build_live_time_result(
        idx,
        original_url,
        canonical_url,
        resolved_path,
        content,
        post_ts,
        cmt_ts,
        is_root_post,
        max_hours,
        root_text="",
        block_foreign_post=False,
    ):
        status, reason, time_summary, diff_hours, invalid_type = ThreadsParser.evaluate_comment_rules(
            post_ts,
            cmt_ts,
            is_root_post,
            max_hours,
            root_text=root_text,
            block_foreign_post=block_foreign_post,
        )
        return {
            "idx": idx,
            "url": original_url,
            "canonical_url": canonical_url,
            "resolved_path": resolved_path,
            "content": content or "",
            "root_text": root_text or "",
            "status": status,
            "reason": reason,
            "time_summary": time_summary,
            "diff_hours": diff_hours,
            "invalid_type": invalid_type,
        }

    def test_cookie_health(self, cookie_str):
        cleaned = CookieNormalizer.normalize(cookie_str)
        if not cleaned:
            return False, "Cookie trống"
        if "sessionid=" not in cleaned:
            return False, "Thiếu trường sessionid trong Cookie"

        sess = self._create_browser_session()
        try:
            headers = dict(BROWSER_HEADERS)
            headers["Cookie"] = cleaned
            resp = sess.get("https://www.threads.com/settings", headers=headers, timeout=6.5, allow_redirects=True)
            final_url = str(resp.url)
            if resp.status_code == 429:
                return False, "Bị giới hạn tốc độ (HTTP 429) - thử lại sau ít phút"
            if "/login" in urlparse(final_url).path:
                return False, "Cookie đã hết hạn (bị đẩy về trang đăng nhập)"
            if resp.status_code == 200:
                uid = CookieNormalizer.extract_uid(cleaned)
                return True, f"Cookie hoạt động tốt (UID: {uid or 'hợp lệ'})"
            return False, f"Phản hồi bất thường (HTTP {resp.status_code})"
        except Exception as exc:
            return False, f"Lỗi kết nối ({type(exc).__name__})"
        finally:
            try:
                sess.close()
            except Exception:
                pass

    def _resolve_mobile_share_url(self, share_url, reset=False):
        with self._cache_lock:
            cached = self._share_cache.get(share_url)
        if cached is not None:
            return cached

        p_sess = self._get_preview_session(reset=reset)
        headers = {"User-Agent": PREVIEW_USER_AGENTS[0], "Accept": "text/html,*/*;q=0.8"}
        try:
            r_init = p_sess.get(share_url, headers=headers, timeout=4.5, allow_redirects=False)
            code = r_init.status_code
            if code in (404, 410):
                res = ("DEAD", None)
                with self._cache_lock:
                    self._share_cache.set(share_url, res)
                return res

            if code in (301, 302, 303, 307, 308):
                loc = r_init.headers.get("Location", "")
                if loc:
                    if loc.startswith("/"):
                        loc = f"https://www.threads.com{loc}"
                    parsed_loc = urlparse(loc)
                    if parsed_loc.path in ("", "/"):
                        res = ("DEAD", None)
                        with self._cache_lock:
                            self._share_cache.set(share_url, res)
                        return res
                    if POST_PATH_RE.search(parsed_loc.path):
                        res = ("OK", ThreadsParser.clean_canonical_url(loc))
                        with self._cache_lock:
                            self._share_cache.set(share_url, res)
                        return res
                    if "/login" in parsed_loc.path:
                        nxt = ThreadsParser.extract_next_post_url(loc)
                        if nxt:
                            res = ("OK", nxt)
                            with self._cache_lock:
                                self._share_cache.set(share_url, res)
                            return res

                p_resp = p_sess.get(share_url, headers=headers, timeout=5.5, allow_redirects=True)
                if p_resp.status_code in (404, 410):
                    return ("DEAD", None)
                if p_resp.status_code == 200:
                    p_final = str(p_resp.url)
                    parsed_p = urlparse(p_final)
                    if parsed_p.path in ("", "/"):
                        return ("DEAD", None)
                    if POST_PATH_RE.search(parsed_p.path):
                        res = ("OK", ThreadsParser.clean_canonical_url(p_final))
                        with self._cache_lock:
                            self._share_cache.set(share_url, res)
                        return res
                    if "/login" in parsed_p.path:
                        nxt = ThreadsParser.extract_next_post_url(p_final)
                        if nxt:
                            res = ("OK", nxt)
                            with self._cache_lock:
                                self._share_cache.set(share_url, res)
                            return res
                    found = ThreadsParser.find_post_url_in_html(p_resp.text)
                    if found:
                        res = ("OK", found)
                        with self._cache_lock:
                            self._share_cache.set(share_url, res)
                        return res
                    if ThreadsParser.has_dead_message(p_resp.text):
                        return ("DEAD", None)
            elif code == 200:
                found = ThreadsParser.find_post_url_in_html(r_init.text)
                if found:
                    res = ("OK", found)
                    with self._cache_lock:
                        self._share_cache.set(share_url, res)
                    return res
                if ThreadsParser.has_dead_message(r_init.text):
                    return ("DEAD", None)
        except Exception:
            pass
        return ("UNKNOWN", None)

    def _parse_public_html(self, html_text, shortcode, is_embed=False):
        if ThreadsParser.has_dead_message(html_text):
            return ("DEAD", "Cmt đã bị xóa", "", None, None, False, "")

        metas = ThreadsParser.extract_all_metas(html_text)
        ssr = ThreadsParser.extract_from_ssr_json(html_text, shortcode)
        post_ts = ssr["post_ts"]
        cmt_ts = ssr["cmt_ts"]
        is_root = ssr["is_root_post"]
        root_txt = ssr["root_text"]
        json_txt = ssr["text"]

        if ssr["root_id"] or ssr["root_code"]:
            if post_ts is not None or root_txt:
                self._cache_root_info(ssr["root_id"], ssr["root_code"], post_ts, root_txt)
            else:
                c_ts, c_txt = self._lookup_root_info(ssr["root_id"], ssr["root_code"])
                post_ts = post_ts if post_ts is not None else c_ts
                root_txt = root_txt or c_txt

        if post_ts is None or cmt_ts is None:
            times = ThreadsParser.extract_html_time_tags(html_text)
            if len(times) >= 2 and times[0] <= times[-1]:
                if cmt_ts is None:
                    cmt_ts = times[-1]
                if post_ts is None and times[0] <= cmt_ts + 60:
                    post_ts = times[0]
            elif len(times) == 1 and cmt_ts is None:
                cmt_ts = times[0]

        emb_root_txt, emb_cmt_txt = ("", "")
        if is_embed:
            emb_root_txt, emb_cmt_txt = ThreadsParser.extract_embed_html_texts(html_text, metas)

        final_root = root_txt or emb_root_txt
        final_txt = json_txt or emb_cmt_txt or ThreadsParser.extract_meta_text(html_text, metas)
        if ssr["found_node"] or final_txt or ThreadsParser.verify_live_html(html_text, shortcode, metas):
            return ("ALIVE", "", final_txt, post_ts, cmt_ts, is_root, final_root)
        return None

    def _check_via_embed_only(self, canonical_url, shortcode, reset=False):
        if not canonical_url or not POST_PATH_RE.search(urlparse(canonical_url).path):
            return None
        p_sess = self._get_preview_session(reset=reset)
        com_url = ThreadsParser.clean_canonical_url(canonical_url)
        try:
            r_emb = p_sess.get(
                f"{com_url}/embed",
                headers={"Accept": "text/html,*/*;q=0.8", "Referer": com_url},
                timeout=4.8,
                allow_redirects=True,
            )
            if r_emb.status_code in (404, 410):
                return ("DEAD", "Cmt đã bị xóa", "", None, None, False, "")
            if r_emb.status_code == 200 and "/login" not in str(r_emb.url):
                return self._parse_public_html(r_emb.text, shortcode, is_embed=True)
        except Exception:
            pass
        return None

    def _check_via_public_fallback(self, canonical_url, shortcode, reset=False, skip_embed=False):
        if not canonical_url or not POST_PATH_RE.search(urlparse(canonical_url).path):
            return None

        if not skip_embed:
            emb_res = self._check_via_embed_only(canonical_url, shortcode, reset=reset)
            if emb_res is not None:
                return emb_res

        if not self.stop_event.is_set():
            p_sess = self._get_preview_session(reset=reset)
            com_url = ThreadsParser.clean_canonical_url(canonical_url)
            try:
                r_bot = p_sess.get(
                    com_url,
                    headers={"User-Agent": PREVIEW_USER_AGENTS[0], "Accept": "text/html,*/*;q=0.8"},
                    timeout=5.5,
                    allow_redirects=True,
                )
                if r_bot.status_code in (404, 410):
                    return ("DEAD", "Cmt đã bị xóa", "", None, None, False, "")
                if r_bot.status_code == 200 and "/login" not in str(r_bot.url):
                    return self._parse_public_html(r_bot.text, shortcode, is_embed=False)
            except Exception:
                pass
        return None

    def check_single_url(
        self,
        idx,
        original_url,
        max_hours=24.0,
        block_foreign_post=True,
        turbo_mode=True,
    ):
        if self.stop_event.is_set():
            return None

        url = original_url.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        is_pc = bool(PC_LINK_RE.match(url))
        is_mobile = bool(MOBILE_SHARE_RE.match(url))
        if not (is_pc or is_mobile):
            return self._make_dead_result(idx, original_url, original_url, "Sai định dạng link")

        target_url = ThreadsParser.clean_canonical_url(url) if is_pc else url
        display_path = ""

        if is_mobile:
            m_state, resolved = self._resolve_mobile_share_url(url)
            if m_state == "DEAD":
                return self._make_dead_result(idx, original_url, target_url, "Link hết hạn / Không tồn tại")
            if m_state == "OK" and resolved:
                target_url = resolved
                display_path = urlparse(resolved).path

        shortcode = ThreadsParser.extract_shortcode(target_url)

        cache_key = (shortcode, float(max_hours), bool(block_foreign_post)) if shortcode else None
        is_owner = False
        wait_event = None
        if cache_key is not None:
            with self._cache_lock:
                cached = self._result_cache.get(cache_key)
                if cached is not None:
                    cloned = dict(cached)
                    cloned["idx"] = idx
                    cloned["url"] = original_url
                    return cloned
                wait_event = self._inflight_events.get(cache_key)
                if wait_event is None:
                    wait_event = threading.Event()
                    self._inflight_events[cache_key] = wait_event
                    is_owner = True

            if not is_owner:
                while not wait_event.is_set() and not self.stop_event.is_set():
                    wait_event.wait(0.03)
                if self.stop_event.is_set():
                    return None
                with self._cache_lock:
                    cached = self._result_cache.get(cache_key)
                    if cached is not None:
                        cloned = dict(cached)
                        cloned["idx"] = idx
                        cloned["url"] = original_url
                        return cloned

        result = None
        try:
            result = self._execute_check_pipeline(
                idx=idx,
                original_url=original_url,
                target_url=target_url,
                display_path=display_path,
                shortcode=shortcode,
                is_mobile=is_mobile,
                max_hours=max_hours,
                block_foreign_post=block_foreign_post,
                turbo_mode=turbo_mode,
            )
            if cache_key is not None and result is not None and not self.stop_event.is_set():
                if not result["reason"].startswith(("HTTP 429", "Lỗi mạng")):
                    with self._cache_lock:
                        self._result_cache.set(cache_key, dict(result))
            return result
        finally:
            if is_owner and cache_key is not None:
                with self._cache_lock:
                    ev = self._inflight_events.pop(cache_key, None)
                if ev is not None:
                    ev.set()

    def _execute_check_pipeline(
        self,
        idx,
        original_url,
        target_url,
        display_path,
        shortcode,
        is_mobile,
        max_hours,
        block_foreign_post,
        turbo_mode,
    ):
        embed_cache = None

        if turbo_mode and shortcode and POST_PATH_RE.search(urlparse(target_url).path):
            emb = self._check_via_embed_only(target_url, shortcode, reset=False)
            if emb is not None:
                st, rsn, cnt, p_ts, c_ts, is_root, r_txt = emb
                if st == "DEAD":
                    return self._make_dead_result(idx, original_url, target_url, rsn)
                embed_cache = emb
                has_times = p_ts is not None and c_ts is not None
                has_root_ok = (not block_foreign_post) or bool(r_txt)
                if is_root or (has_times and has_root_ok):
                    return self._build_live_time_result(
                        idx,
                        original_url,
                        target_url,
                        display_path,
                        cnt,
                        p_ts,
                        c_ts,
                        is_root,
                        max_hours,
                        root_text=r_txt,
                        block_foreign_post=block_foreign_post,
                    )

        tried_cookies = set()
        pool_size = len(self.rate_limiter.cookie_pool)
        max_attempts = max(2, min(4, pool_size + 1))

        for attempt in range(max_attempts):
            if self.stop_event.is_set():
                return None

            cookie_idx, cookie_str = self.rate_limiter.acquire(exclude_indices=tried_cookies)
            if self.stop_event.is_set():
                return None
            if cookie_idx is not None:
                tried_cookies.add(cookie_idx)

            b_sess = self._get_browser_session(cookie_idx=cookie_idx, reset=(attempt > 0))
            req_headers = dict(BROWSER_HEADERS)
            if cookie_str:
                req_headers["Cookie"] = cookie_str

            try:
                resp = b_sess.get(target_url, headers=req_headers, timeout=7.0, allow_redirects=True)
                code = resp.status_code

                if code in (404, 410):
                    self.rate_limiter.mark_ok(cookie_idx)
                    return self._make_dead_result(idx, original_url, target_url, f"HTTP {code}")

                if code == 429:
                    self.rate_limiter.mark_429(cookie_idx, attempt)
                    pub_res = embed_cache or self._check_via_public_fallback(
                        target_url, shortcode, reset=(attempt > 0)
                    )
                    if pub_res:
                        st, rsn, cnt, p_ts, c_ts, is_root, r_txt = pub_res
                        if st == "DEAD":
                            return self._make_dead_result(idx, original_url, target_url, rsn)
                        return self._build_live_time_result(
                            idx,
                            original_url,
                            target_url,
                            display_path,
                            cnt,
                            p_ts,
                            c_ts,
                            is_root,
                            max_hours,
                            root_text=r_txt,
                            block_foreign_post=block_foreign_post,
                        )
                    if attempt < max_attempts - 1:
                        continue
                    return self._make_dead_result(idx, original_url, target_url, "HTTP 429 - Quá tải request")

                if code >= 500:
                    if attempt < max_attempts - 1:
                        self.rate_limiter.interruptible_sleep(0.25 * (attempt + 1))
                        continue
                    return self._make_dead_result(idx, original_url, target_url, f"HTTP {code}")

                if code != 200:
                    return self._make_dead_result(idx, original_url, target_url, f"HTTP {code}")

                final_url = str(resp.url)
                parsed_final = urlparse(final_url)
                html_text = resp.text

                if parsed_final.path in ("", "/"):
                    self.rate_limiter.mark_ok(cookie_idx)
                    return self._make_dead_result(idx, original_url, target_url, "Chuyển hướng trang chủ")

                if "/login" in parsed_final.path:
                    self.rate_limiter.mark_login_redirect(cookie_idx)
                    nxt_url = ThreadsParser.extract_next_post_url(final_url) or (
                        target_url if POST_PATH_RE.search(urlparse(target_url).path) else None
                    )
                    if nxt_url:
                        target_url = nxt_url
                        shortcode = ThreadsParser.extract_shortcode(nxt_url) or shortcode
                        if is_mobile:
                            display_path = urlparse(nxt_url).path

                    if self.rate_limiter.has_other_valid_cookie(tried_cookies) and attempt < max_attempts - 1:
                        continue

                    if nxt_url:
                        pub_res = embed_cache or self._check_via_public_fallback(nxt_url, shortcode)
                        if pub_res:
                            st, rsn, cnt, p_ts, c_ts, is_root, r_txt = pub_res
                            if st == "DEAD":
                                return self._make_dead_result(idx, original_url, nxt_url, rsn)
                            return self._build_live_time_result(
                                idx,
                                original_url,
                                nxt_url,
                                display_path,
                                cnt,
                                p_ts,
                                c_ts,
                                is_root,
                                max_hours,
                                root_text=r_txt,
                                block_foreign_post=block_foreign_post,
                            )

                    reason = "Cookie hết hạn / Cần đăng nhập" if cookie_str else "Yêu cầu đăng nhập / Đã xóa"
                    return self._make_dead_result(idx, original_url, target_url, reason)

                self.rate_limiter.mark_ok(cookie_idx)
                metas = ThreadsParser.extract_all_metas(html_text)
                landed_on_post = bool(POST_PATH_RE.search(parsed_final.path))
                canonical_url = (
                    ThreadsParser.clean_canonical_url(final_url)
                    if landed_on_post
                    else ThreadsParser.find_post_url_in_html(html_text, metas)
                )

                if not canonical_url:
                    if ThreadsParser.has_dead_message(html_text):
                        return self._make_dead_result(idx, original_url, target_url, "Cmt đã bị xóa")
                    if POST_ID_RE.search(html_text):
                        times = ThreadsParser.extract_html_time_tags(html_text)
                        p_ts = times[0] if len(times) >= 2 and times[0] <= times[-1] else None
                        c_ts = times[-1] if times else None
                        cnt = ThreadsParser.extract_meta_text(html_text, metas)
                        return self._build_live_time_result(
                            idx,
                            original_url,
                            final_url,
                            parsed_final.path if is_mobile else "",
                            cnt,
                            p_ts,
                            c_ts,
                            False,
                            max_hours,
                            block_foreign_post=block_foreign_post,
                        )
                    return self._make_dead_result(idx, original_url, target_url, "Link hết hạn / Không tồn tại")

                shortcode = ThreadsParser.extract_shortcode(canonical_url) or shortcode
                if is_mobile:
                    display_path = urlparse(canonical_url).path

                if not landed_on_post:
                    c2_idx, c2_str = self.rate_limiter.acquire()
                    if self.stop_event.is_set():
                        return None
                    s2 = self._get_browser_session(cookie_idx=c2_idx, reset=False)
                    h2 = dict(BROWSER_HEADERS)
                    if c2_str:
                        h2["Cookie"] = c2_str
                    post_resp = s2.get(canonical_url, headers=h2, timeout=7.0, allow_redirects=True)
                    if post_resp.status_code == 429:
                        self.rate_limiter.mark_429(c2_idx, attempt)
                        pub_res = embed_cache or self._check_via_public_fallback(canonical_url, shortcode)
                        if pub_res:
                            st, rsn, cnt, p_ts, c_ts, is_root, r_txt = pub_res
                            if st == "DEAD":
                                return self._make_dead_result(idx, original_url, canonical_url, rsn)
                            return self._build_live_time_result(
                                idx,
                                original_url,
                                canonical_url,
                                display_path,
                                cnt,
                                p_ts,
                                c_ts,
                                is_root,
                                max_hours,
                                root_text=r_txt,
                                block_foreign_post=block_foreign_post,
                            )
                        if attempt < max_attempts - 1:
                            continue
                        return self._make_dead_result(idx, original_url, canonical_url, "HTTP 429 - Quá tải request")
                    if post_resp.status_code in (404, 410):
                        return self._make_dead_result(idx, original_url, canonical_url, "Cmt đã bị xóa")
                    if post_resp.status_code != 200:
                        if attempt < max_attempts - 1:
                            self.rate_limiter.interruptible_sleep(0.25 * (attempt + 1))
                            continue
                        return self._make_dead_result(
                            idx, original_url, canonical_url, f"HTTP {post_resp.status_code}"
                        )
                    p_dest = urlparse(str(post_resp.url))
                    if p_dest.path in ("", "/"):
                        return self._make_dead_result(idx, original_url, canonical_url, "Chuyển hướng trang chủ")
                    html_text = post_resp.text
                    metas = ThreadsParser.extract_all_metas(html_text)

                if ThreadsParser.has_dead_message(html_text):
                    return self._make_dead_result(idx, original_url, canonical_url, "Cmt đã bị xóa")

                ssr = ThreadsParser.extract_from_ssr_json(html_text, shortcode)
                if ssr["found_node"]:
                    post_ts = ssr["post_ts"]
                    cmt_ts = ssr["cmt_ts"]
                    is_root = ssr["is_root_post"]
                    root_txt = ssr["root_text"]
                    json_text = ssr["text"]

                    if ssr["root_id"] or ssr["root_code"]:
                        if post_ts is not None or root_txt:
                            self._cache_root_info(ssr["root_id"], ssr["root_code"], post_ts, root_txt)
                        else:
                            c_ts, c_txt = self._lookup_root_info(ssr["root_id"], ssr["root_code"])
                            post_ts = post_ts if post_ts is not None else c_ts
                            root_txt = root_txt or c_txt

                    if post_ts is None or cmt_ts is None:
                        times = ThreadsParser.extract_html_time_tags(html_text)
                        if len(times) >= 2 and times[0] <= times[-1]:
                            if cmt_ts is None:
                                cmt_ts = times[-1]
                            if post_ts is None and times[0] <= cmt_ts + 60:
                                post_ts = times[0]
                        elif len(times) == 1 and cmt_ts is None:
                            cmt_ts = times[0]

                    if embed_cache and embed_cache[0] == "ALIVE":
                        if post_ts is None and embed_cache[3] is not None:
                            post_ts = embed_cache[3]
                        if cmt_ts is None and embed_cache[4] is not None:
                            cmt_ts = embed_cache[4]
                        if not root_txt and embed_cache[6]:
                            root_txt = embed_cache[6]
                        if not json_text and embed_cache[2]:
                            json_text = embed_cache[2]

                    need_root_info = post_ts is None or (
                        block_foreign_post and not ssr["found_root_post"] and not root_txt
                    )
                    if need_root_info and not is_root:
                        pub_extra = self._check_via_public_fallback(
                            canonical_url, shortcode, skip_embed=(embed_cache is not None)
                        )
                        if pub_extra and pub_extra[0] == "ALIVE":
                            if post_ts is None and pub_extra[3] is not None:
                                post_ts = pub_extra[3]
                            if cmt_ts is None and pub_extra[4] is not None:
                                cmt_ts = pub_extra[4]
                            if not root_txt and pub_extra[6]:
                                root_txt = pub_extra[6]

                    if (ssr["root_id"] or ssr["root_code"]) and (post_ts is not None or root_txt):
                        self._cache_root_info(ssr["root_id"], ssr["root_code"], post_ts, root_txt)

                    content = json_text or ThreadsParser.extract_meta_text(html_text, metas)
                    return self._build_live_time_result(
                        idx,
                        original_url,
                        canonical_url,
                        display_path,
                        content,
                        post_ts,
                        cmt_ts,
                        is_root,
                        max_hours,
                        root_text=root_txt,
                        block_foreign_post=block_foreign_post,
                    )

                if ThreadsParser.verify_live_html(html_text, shortcode, metas):
                    times = ThreadsParser.extract_html_time_tags(html_text)
                    post_ts = times[0] if len(times) >= 2 and times[0] <= times[-1] else None
                    cmt_ts = times[-1] if times else None
                    root_txt = ""
                    if embed_cache and embed_cache[0] == "ALIVE":
                        post_ts = post_ts if post_ts is not None else embed_cache[3]
                        cmt_ts = cmt_ts if cmt_ts is not None else embed_cache[4]
                        root_txt = root_txt or embed_cache[6]
                    if post_ts is None or (block_foreign_post and not root_txt):
                        pub_extra = self._check_via_public_fallback(
                            canonical_url, shortcode, skip_embed=(embed_cache is not None)
                        )
                        if pub_extra and pub_extra[0] == "ALIVE":
                            if post_ts is None:
                                post_ts = pub_extra[3]
                            if cmt_ts is None:
                                cmt_ts = pub_extra[4]
                            if not root_txt and pub_extra[6]:
                                root_txt = pub_extra[6]
                    content = ThreadsParser.extract_meta_text(html_text, metas) or (
                        embed_cache[2] if embed_cache and embed_cache[0] == "ALIVE" else ""
                    )
                    return self._build_live_time_result(
                        idx,
                        original_url,
                        canonical_url,
                        display_path,
                        content,
                        post_ts,
                        cmt_ts,
                        False,
                        max_hours,
                        root_text=root_txt,
                        block_foreign_post=block_foreign_post,
                    )

                pub_res = embed_cache or self._check_via_public_fallback(
                    canonical_url, shortcode, reset=(attempt > 0)
                )
                if pub_res:
                    st, rsn, cnt, p_ts, c_ts, is_root, r_txt = pub_res
                    if st == "DEAD":
                        return self._make_dead_result(idx, original_url, canonical_url, rsn)
                    return self._build_live_time_result(
                        idx,
                        original_url,
                        canonical_url,
                        display_path,
                        cnt,
                        p_ts,
                        c_ts,
                        is_root,
                        max_hours,
                        root_text=r_txt,
                        block_foreign_post=block_foreign_post,
                    )

                return self._make_dead_result(idx, original_url, canonical_url, "Cmt đã bị xóa / Không tồn tại")

            except Exception as exc:
                if attempt < max_attempts - 1:
                    self.rate_limiter.interruptible_sleep(0.20 * (attempt + 1))
                    continue
                return self._make_dead_result(idx, original_url, target_url, f"Lỗi mạng ({type(exc).__name__})")

        return self._make_dead_result(idx, original_url, target_url, "Không thể kiểm tra sau nhiều lần thử")


# ==============================================================================
# BỘ TỰ ĐỘNG TEST TÍCH HỢP
# ==============================================================================

class _FakeResponse:
    def __init__(self, status_code=200, url="https://www.threads.com/", text="", headers=None):
        self.status_code = status_code
        self.url = url
        self.text = text
        self.headers = headers or {}


class _FakeSession:
    def __init__(self, router_fn):
        self.router_fn = router_fn
        self.cookies = {}
        self.closed = False

    def get(self, url, headers=None, timeout=10, allow_redirects=True):
        return self.router_fn(url, headers or {}, allow_redirects)

    def close(self):
        self.closed = True


class ThreadsCheckerSelfTest(unittest.TestCase):
    def test_01_cookie_normalization_formats(self):
        curl_bash = (
            "curl 'https://www.threads.com/@a/post/123' "
            "-b 'ig_did=ABC; ds_user_id=999; rur=\"GAZ\\054999\"' "
            "-H 'accept: text/html'"
        )
        norm_bash = CookieNormalizer.normalize(curl_bash)
        self.assertIn('rur="GAZ\\054999"', norm_bash)
        self.assertEqual(CookieNormalizer.extract_uid(norm_bash), "999")

        curl_dq = 'curl "https://www.threads.com/" -b "sessionid=abc; rur=\\"GAZ\\""'
        self.assertEqual(CookieNormalizer.normalize(curl_dq), 'sessionid=abc; rur="GAZ"')

        curl_cmd = 'curl ^"https://www.threads.com/^" -b ^"sessionid=1^%^3A2; rur=^\\^"GAZ^\\^"^"'
        self.assertEqual(CookieNormalizer.normalize(curl_cmd), 'sessionid=1%3A2; rur="GAZ"')

        self.assertEqual(CookieNormalizer.normalize("Cookie: a=1; b=2"), "a=1; b=2")

    def test_02_language_detector_accuracy(self):
        self.assertFalse(LanguageDetector.is_foreign_post_text("Hôm nay đi cafe chill quá mọi người ơi!")[0])
        self.assertFalse(LanguageDetector.is_foreign_post_text("Mình rất thích chữ 日本 và món sushi ở đây")[0])
        self.assertFalse(LanguageDetector.is_foreign_post_text("Hom nay troi dep qua moi nguoi oi")[0])
        self.assertFalse(LanguageDetector.is_foreign_post_text("Review phim nay hay lam nha mn")[0])
        self.assertFalse(LanguageDetector.is_foreign_post_text("🔥🔥🔥 10/10")[0])

        self.assertTrue(LanguageDetector.is_foreign_post_text("The cat isn't here today")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("So I want to be happy with my friends")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("It may rain tomorrow morning")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("Buenas noches amigos, gracias por todo")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("Bonjour tout le monde, merci beaucoup")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("Aku sayang kamu banget sih")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("今日はいい天気ですね")[0])
        self.assertTrue(LanguageDetector.is_foreign_post_text("오늘 날씨 정말 좋아요")[0])

    def test_03_ssr_json_extraction_and_root_detection(self):
        payload = {
            "containing_thread": {
                "thread_items": [
                    {
                        "post": {
                            "pk": "1001",
                            "code": "ROOTCODE",
                            "taken_at": 1730000000,
                            "caption": {"text": "Bài viết tiếng Việt rất hay"},
                        }
                    }
                ]
            },
            "reply_threads": [
                {
                    "thread_items": [
                        {
                            "post": {
                                "pk": "2002",
                                "code": "CMTCODE1",
                                "taken_at": 1730003600,
                                "caption": {"text": "Chuẩn luôn bạn ơi"},
                                "text_post_app_info": {"root_post_id": "1001", "is_reply": True},
                            }
                        }
                    ]
                }
            ],
        }
        html = f'<script type="application/json">{json.dumps(payload)}</script>'
        ssr = ThreadsParser.extract_from_ssr_json(html, "CMTCODE1")
        self.assertTrue(ssr["found_node"])
        self.assertFalse(ssr["is_root_post"])
        self.assertEqual(ssr["post_ts"], 1730000000.0)
        self.assertEqual(ssr["cmt_ts"], 1730003600.0)
        self.assertEqual(ssr["text"], "Chuẩn luôn bạn ơi")
        self.assertEqual(ssr["root_text"], "Bài viết tiếng Việt rất hay")
        self.assertEqual(ssr["root_id"], "1001")

        root_payload = {
            "post": {
                "pk": "3003",
                "code": "ONLYROOT",
                "taken_at": 1730000000,
                "caption": {"text": "Đây là bài gốc"},
                "text_post_app_info": {"is_reply": False},
            }
        }
        root_html = f'<script type="application/json">{json.dumps(root_payload)}</script>'
        ssr_root = ThreadsParser.extract_from_ssr_json(root_html, "ONLYROOT")
        self.assertTrue(ssr_root["found_node"])
        self.assertTrue(ssr_root["is_root_post"])

    def test_04_evaluate_comment_rules(self):
        t0 = 1730000000.0
        st, _, _, diff_h, _ = ThreadsParser.evaluate_comment_rules(t0, t0 + 7200, False, 24.0, "Bài tiếng Việt", True)
        self.assertEqual(st, "VALID")
        self.assertAlmostEqual(diff_h, 2.0, places=2)

        st, _, _, _, inv = ThreadsParser.evaluate_comment_rules(t0, t0 + 90000, False, 24.0, "Bài tiếng Việt", True)
        self.assertEqual(st, "INVALID")
        self.assertEqual(inv, "TIME_EXCEEDED")

        st, _, _, _, inv = ThreadsParser.evaluate_comment_rules(
            t0, t0 + 600, False, 24.0, "The weather is so good today", True
        )
        self.assertEqual(st, "INVALID")
        self.assertEqual(inv, "FOREIGN")

        st, _, _, _, _ = ThreadsParser.evaluate_comment_rules(t0 + 500, t0, False, 24.0, "", False)
        self.assertEqual(st, "UNKNOWN_TIME")

    def test_05_rate_limiter_rotation_and_resilience(self):
        rl = AdaptiveRateLimiter(["c1=1", "c2=2"], base_interval=0.0, login_fail_threshold=3)
        i1, c1 = rl.acquire()
        i2, c2 = rl.acquire()
        self.assertNotEqual(i1, i2)
        self.assertEqual({c1, c2}, {"c1=1", "c2=2"})

        self.assertFalse(rl.mark_login_redirect(0))
        self.assertFalse(rl.mark_login_redirect(0))
        self.assertTrue(rl.mark_login_redirect(0))
        self.assertIn(0, rl.cookie_expired)

        rl.mark_429(1, 0)
        self.assertGreater(rl.backoff_factor, 1.0)
        old_b = rl.backoff_factor
        rl.mark_ok(1)
        self.assertLess(rl.backoff_factor, old_b)

    def test_06_engine_turbo_dedupe(self):
        call_log = []

        embed_complete_html = (
            '<meta property="og:title" content="Tester (@tester) on Threads">'
            '<time datetime="2026-01-01T00:00:00Z"></time>'
            '<div class="BodyTextContainer">Hôm nay trời đẹp quá mọi người ơi</div>'
            '<time datetime="2026-01-01T02:00:00Z"></time>'
            '<div class="BodyTextContainer">Đúng rồi bạn ơi</div>'
        )
        embed_missing_root_html = (
            '<meta property="og:title" content="User2 (@user2) on Threads">'
            '<time datetime="2026-01-01T03:00:00Z"></time>'
            '<div class="BodyTextContainer">Cmt thiếu giờ bài gốc</div>'
        )
        ssr_fallback_payload = {
            "thread_items": [
                {"post": {"pk": "555", "code": "ROOT555", "taken_at": 1767225600, "caption": {"text": "Bài viết Việt Nam"}}},
                {"post": {"pk": "556", "code": "FALLBACK2", "taken_at": 1767236400, "caption": {"text": "Cmt lấy qua SSR"}}},
            ]
        }
        ssr_fallback_html = f'<script type="application/json">{json.dumps(ssr_fallback_payload)}</script>'

        def router(url, headers, allow_redirects):
            call_log.append(url)
            if "/share/M1" in url:
                return _FakeResponse(
                    status_code=302,
                    url=url,
                    headers={"Location": "https://www.threads.com/@tester/post/FAST1"},
                )
            if url.endswith("/FAST1/embed"):
                return _FakeResponse(200, url, embed_complete_html)
            if url.endswith("/FALLBACK2/embed"):
                return _FakeResponse(200, url, embed_missing_root_html)
            if "/FALLBACK2" in url:
                return _FakeResponse(200, "https://www.threads.com/@u/post/FALLBACK2", ssr_fallback_html)
            return _FakeResponse(404, url, "Not found")

        engine = ThreadsCheckerEngine(
            session_factory=lambda: _FakeSession(router),
            preview_session_factory=lambda: _FakeSession(router),
            base_interval=0.0,
        )
        engine.reset_for_run(["sessionid=valid_mock_cookie"])

        try:
            r1 = engine.check_single_url(0, "https://www.threads.net/@tester/post/FAST1?xmt=abc", 24.0, True, True)
            self.assertEqual(r1["status"], "VALID")
            self.assertEqual(r1["content"], "Đúng rồi bạn ơi")
            self.assertEqual(len(call_log), 1)

            r2 = engine.check_single_url(1, "https://www.threads.com/@tester/post/FAST1", 24.0, True, True)
            self.assertEqual(r2["status"], "VALID")
            self.assertEqual(r2["idx"], 1)
            self.assertEqual(len(call_log), 1)

            r3 = engine.check_single_url(2, "https://www.threads.net/share/M1", 24.0, True, True)
            self.assertEqual(r3["status"], "VALID")
            self.assertEqual(r3["idx"], 2)
            self.assertEqual(len(call_log), 2)

            r4 = engine.check_single_url(3, "https://www.threads.com/@u/post/FALLBACK2", 24.0, True, True)
            self.assertEqual(r4["status"], "VALID")
            self.assertEqual(r4["content"], "Cmt lấy qua SSR")
        finally:
            engine.close_all_sessions()


def run_self_tests():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ThreadsCheckerSelfTest)
    buf = io.StringIO()
    runner = unittest.TextTestRunner(stream=buf, verbosity=2)
    result = runner.run(suite)
    passed = result.wasSuccessful()
    total = result.testsRun
    failed = len(result.failures) + len(result.errors)
    summary = f"Đạt {total - failed}/{total} bài test" + (" ✓" if passed else f" ({failed} lỗi)")
    return passed, summary, buf.getvalue()
