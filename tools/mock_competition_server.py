"""
Sahte yarışma sunucusu — SIHA haberleşme dokümanı 2026'daki uç noktaları taklit eder.

Saha öncesi GCS / main.py entegrasyonunu donanımsız test etmek için. Sadece standart kütüphane.

Kullanım:
  python tools/mock_competition_server.py --port 5000
  # başka terminalde:
  set AQUILA_API_BASE_URL=http://127.0.0.1:5000
  set AQUILA_API_USER=aquila
  set AQUILA_API_PASS=aquila
  python gui_main.py

Doküman kurallarından taklit edilenler:
  - /api/giris {"kadi","sifre"} → 200 + takım numarası, yanlışsa 400
  - Oturumsuz istek → 401
  - Telemetri 2 Hz üzerindeyse → 400 (içerik "3")
  - Telemetri alanı eksik / aralık dışı → 400 (içerikte hatalı alan)
  - Telemetri cevabı: sunucusaati + konumBilgileri (rakipler dairesel uçar)
  - HSS: --hss verilirse dolu, yoksa boş liste (hakem duyurusu yok)
"""

from __future__ import annotations

import argparse
import json
import math
import secrets
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TELEMETRY_RANGES: dict[str, tuple[float, float]] = {
    "iha_enlem": (-90.0, 90.0),
    "iha_boylam": (-180.0, 180.0),
    "iha_irtifa": (-1000.0, 10000.0),
    "iha_dikilme": (-90.0, 90.0),
    "iha_yonelme": (0.0, 360.0),
    "iha_yatis": (-90.0, 90.0),
    "iha_hiz": (0.0, 200.0),
    "iha_batarya": (0.0, 100.0),
    "iha_otonom": (0.0, 1.0),
    "iha_kilitlenme": (0.0, 1.0),
    "hedef_merkez_X": (0.0, 10000.0),
    "hedef_merkez_Y": (0.0, 10000.0),
    "hedef_genislik": (0.0, 10000.0),
    "hedef_yukseklik": (0.0, 10000.0),
}


def server_time_obj(epoch_s: float | None = None) -> dict[str, int]:
    dt = datetime.fromtimestamp(time.time() if epoch_s is None else epoch_s, tz=UTC)
    return {
        "gun": dt.day,
        "saat": dt.hour,
        "dakika": dt.minute,
        "saniye": dt.second,
        "milisaniye": dt.microsecond // 1000,
    }


def validate_telemetry(body: Any) -> str | None:
    """Hata metni veya None."""
    if not isinstance(body, dict):
        return "govde obje degil"
    for key in ("takim_numarasi", *TELEMETRY_RANGES, "gps_saati"):
        if key not in body:
            return f"eksik alan: {key}"
    for key, (lo, hi) in TELEMETRY_RANGES.items():
        v = body[key]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not (lo <= v <= hi):
            return f"aralik disi: {key}={v!r}"
    if body["iha_kilitlenme"] == 1 and (
        body["hedef_genislik"] == 0 or body["hedef_yukseklik"] == 0
    ):
        return "kilitlenme=1 iken hedef alani sifir"
    gps = body["gps_saati"]
    if not isinstance(gps, dict) or not all(
        k in gps for k in ("saat", "dakika", "saniye", "milisaniye")
    ):
        return "gps_saati formati hatali"
    return None


class MockState:
    def __init__(self, username: str, password: str, team: int, hss: list[dict[str, Any]]) -> None:
        self.username = username
        self.password = password
        self.team = team
        self.hss = hss
        self.sessions: set[str] = set()
        self.last_telemetry_mono: float | None = None
        self.telemetry: list[dict[str, Any]] = []
        self.locks: list[dict[str, Any]] = []
        self.kamikaze: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.t0 = time.monotonic()

    def rivals(self, center_lat: float, center_lon: float) -> list[dict[str, Any]]:
        t = time.monotonic() - self.t0
        out = []
        for i, team in enumerate((self.team + 1, self.team + 2)):
            ang = 0.05 * t + i * math.pi
            r_m = 300.0 + 100.0 * i
            dlat = (r_m * math.cos(ang)) / 111_320.0
            dlon = (r_m * math.sin(ang)) / (111_320.0 * math.cos(math.radians(center_lat)))
            out.append(
                {
                    "takim_numarasi": team,
                    "iha_enlem": round(center_lat + dlat, 7),
                    "iha_boylam": round(center_lon + dlon, 7),
                    "iha_irtifa": 60.0 + 10 * i,
                    "iha_dikilme": 0.0,
                    "iha_yonelme": round(math.degrees(ang + math.pi / 2) % 360, 1),
                    "iha_yatis": -20.0,
                    "iha_hizi": 25.0,
                    "zaman_farki": 120 + 80 * i,
                }
            )
        return out


def make_handler(state: MockState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # sessiz
            return

        def _send(self, code: int, body: Any = None, cookie: str | None = None) -> None:
            raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if cookie:
                self.send_header("Set-Cookie", f"session={cookie}; Path=/")
            self.end_headers()
            self.wfile.write(raw)

        def _authed(self) -> bool:
            cookie = self.headers.get("Cookie", "")
            for part in cookie.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "session" and v in state.sessions:
                    return True
            return False

        def _body(self) -> Any:
            n = int(self.headers.get("Content-Length", "0") or 0)
            try:
                return json.loads(self.rfile.read(n).decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return None

        def do_POST(self) -> None:
            body = self._body()
            if self.path == "/api/giris":
                if (
                    isinstance(body, dict)
                    and body.get("kadi") == state.username
                    and body.get("sifre") == state.password
                ):
                    sid = secrets.token_hex(8)
                    state.sessions.add(sid)
                    self._send(200, state.team, cookie=sid)
                else:
                    self._send(400, "kullanici adi veya sifre gecersiz")
                return
            if not self._authed():
                self._send(401, "Kimliksiz erisim denemesi")
                return
            if self.path == "/api/telemetri_gonder":
                now = time.monotonic()
                with state.lock:
                    last = state.last_telemetry_mono
                    state.last_telemetry_mono = now
                if last is not None and (now - last) < 0.5:
                    self._send(400, 3)
                    return
                err = validate_telemetry(body)
                if err:
                    self._send(400, err)
                    return
                with state.lock:
                    state.telemetry.append(body)
                self._send(
                    200,
                    {
                        "sunucusaati": server_time_obj(),
                        "konumBilgileri": [
                            {
                                "takim_numarasi": state.team,
                                "iha_enlem": body["iha_enlem"],
                                "iha_boylam": body["iha_boylam"],
                                "iha_irtifa": body["iha_irtifa"],
                                "iha_dikilme": body["iha_dikilme"],
                                "iha_yonelme": body["iha_yonelme"],
                                "iha_yatis": body["iha_yatis"],
                                "iha_hizi": body["iha_hiz"],
                                "zaman_farki": 0,
                            },
                            *state.rivals(body["iha_enlem"], body["iha_boylam"]),
                        ],
                    },
                )
                return
            if self.path == "/api/kilitlenme_bilgisi":
                if not isinstance(body, dict) or "kilitlenmeBitisZamani" not in body:
                    self._send(204)
                    return
                with state.lock:
                    state.locks.append(body)
                self._send(200, "ok")
                return
            if self.path == "/api/kamikaze_bilgisi":
                if not isinstance(body, dict) or "kamikazeBitisZamani" not in body:
                    self._send(204)
                    return
                with state.lock:
                    state.kamikaze.append(body)
                self._send(200, "ok")
                return
            self._send(404, "Gecersiz URL")

        def do_GET(self) -> None:
            if not self._authed():
                self._send(401, "Kimliksiz erisim denemesi")
                return
            if self.path == "/api/sunucusaati":
                self._send(200, server_time_obj())
            elif self.path == "/api/hss_koordinatlari":
                self._send(
                    200, {"sunucusaati": server_time_obj(), "hss_koordinat_bilgileri": state.hss}
                )
            elif self.path == "/api/qr_koordinati":
                self._send(200, {"qrEnlem": 41.51238882, "qrBoylam": 36.11935778})
            else:
                self._send(404, "Gecersiz URL")

    return Handler


def start_server(
    host: str = "127.0.0.1",
    port: int = 0,
    username: str = "aquila",
    password: str = "aquila",
    team: int = 7,
    hss: list[dict[str, Any]] | None = None,
) -> tuple[ThreadingHTTPServer, MockState]:
    """Arka planda başlatır (testler için). ``port=0`` → boş port."""
    state = MockState(username, password, team, hss or [])
    server = ThreadingHTTPServer((host, port), make_handler(state))
    threading.Thread(target=server.serve_forever, name="MockCompetitionServer", daemon=True).start()
    return server, state


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--user", default="aquila")
    ap.add_argument("--password", default="aquila")
    ap.add_argument("--team", type=int, default=7)
    ap.add_argument("--hss", action="store_true", help="Örnek HSS bölgelerini aktif et")
    args = ap.parse_args()
    hss = (
        [
            {"id": 0, "hssEnlem": 41.0080, "hssBoylam": 29.0000, "hssYaricap": 150},
            {"id": 1, "hssEnlem": 41.0120, "hssBoylam": 29.0060, "hssYaricap": 100},
        ]
        if args.hss
        else []
    )
    server, _state = start_server(args.host, args.port, args.user, args.password, args.team, hss)
    print(f"Sahte yarışma sunucusu: http://{args.host}:{server.server_address[1]}  (Ctrl+C)")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
