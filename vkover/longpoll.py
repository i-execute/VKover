import time

import httpx

from .client import TokenExpired
from .models import Event


class LongPoll:
    MODE = 234
    VERSION = 3

    def __init__(self, client, wait: int = 25):
        self.client = client
        self.wait = wait
        self.server = self.key = None
        self.ts = self.pts = 0
        self._http = httpx.Client(timeout=wait + 20, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/153.0.8010.12 Safari/537.36",
        })

    def connect(self):
        r = self.client.call("messages.getLongPollServer",
                             need_pts=1, lp_version=self.VERSION)
        self.server = r["server"]
        self.key = r["key"]
        self.ts = r["ts"]
        self.pts = r.get("pts", 0)

    def events(self):
        if not self.server:
            self.connect()
        while True:
            try:
                r = self._http.get(
                    f"https://{self.server}",
                    params={"act": "a_check", "key": self.key, "ts": self.ts,
                            "wait": self.wait, "mode": self.MODE,
                            "version": self.VERSION},
                ).json()
            except (httpx.HTTPError, ValueError):
                time.sleep(2)
                try:
                    self.connect()
                except TokenExpired:
                    self._http.close()
                    raise
                continue

            if "failed" in r:
                code = r["failed"]
                if code == 1:
                    self.ts = r["ts"]
                    continue
                missed = []
                try:
                    self.connect()
                    missed = self.catch_up()
                except TokenExpired:
                    self._http.close()
                    raise
                for u in missed:
                    yield u
                continue

            self.ts = r["ts"]
            if r.get("pts"):
                self.pts = r["pts"]
            for u in r.get("updates", []):
                yield list(u)

    def catch_up(self) -> list:
        """Fetch missed events since self.pts via messages.getLongPollHistory."""
        if not self.pts:
            return []
        out = []
        while True:
            r = self.client.call("messages.getLongPollHistory",
                                 pts=self.pts, msgs_limit=256,
                                 lp_version=self.VERSION, onlines=True)
            h = r.get("history", [])
            more = r.get("more", 0)
            pts_new = r.get("new_pts", self.pts)
            if h or pts_new != self.pts:
                out.extend(list(u) for u in h)
            self.pts = pts_new
            if not more:
                break
        return out

    def close(self):
        self._http.close()
