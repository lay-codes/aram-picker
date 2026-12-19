import io
import queue
import threading

import requests
from PIL import Image, ImageDraw, ImageEnhance
from urllib3.exceptions import InsecureRequestWarning

requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

AVATAR_SIZE = 52
MY_AVATAR_SIZE = 24
COOLDOWN_BRIGHTNESS = 0.55


def load_icon(data):
    if not data:
        return None
    try:
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None


def prepare_avatar(source, brightness=1.0):
    """把方形头像裁成圆角；压暗时保留色相，只降低亮度。"""
    size = min(source.size)
    left = (source.width - size) // 2
    top = (source.height - size) // 2
    image = source.crop((left, top, left + size, top + size)).convert("RGB")
    if brightness != 1.0:
        image = ImageEnhance.Brightness(image).enhance(brightness)
    image = image.convert("RGBA")

    mask = Image.new("L", (size, size), 0)
    radius = max(2, round(size / 7))
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=radius, fill=255
    )
    image.putalpha(mask)
    return image


class IconLoader:
    """从客户端本地资源配置按需取方形头像，独立会话避免和监控线程抢锁。"""

    def __init__(self, lcu, sink):
        self.lcu = lcu
        self._sink = sink
        self._queue = queue.SimpleQueue()
        self._session = None
        self._port = None
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def request(self, champion_id):
        self._queue.put(champion_id)

    def close(self):
        self._closing.set()
        self._queue.put(None)
        session, self._session = self._session, None
        if session is not None:
            try:
                session.close()
            except OSError:
                pass

    def _connection(self):
        # 客户端重连会换端口和令牌，端口变了就重建会话。
        if not self.lcu.connected:
            return None
        if self._session is None or self._port != self.lcu.port:
            if self._session is not None:
                self._session.close()
            self._session = requests.Session()
            self._session.auth = ("riot", self.lcu.auth_token)
            self._session.verify = False
            self._port = self.lcu.port
        return self._session

    def _fetch(self, champion_id):
        session = self._connection()
        if session is None:
            return None
        try:
            response = session.get(
                f"https://127.0.0.1:{self._port}"
                f"/lol-game-data/assets/v1/champion-icons/{champion_id}.png",
                timeout=5,
            )
        except requests.RequestException:
            return None
        if response.status_code != 200:
            return None
        return response.content

    def _run(self):
        while not self._closing.is_set():
            champion_id = self._queue.get()
            if champion_id is None:
                return
            # 线程必须活着：单个英雄取图失败只影响那一张，不能拖垮后续请求
            try:
                data = self._fetch(champion_id)
            except Exception:
                data = None
            self._sink(champion_id, data)
