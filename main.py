"""Search VK audio by query and download the first result."""

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
LOGIN_URL = "https://login.vk.ru/?act=web_token"
API_URL = "https://web.api.vk.ru/method/catalog.getAudioSearch"
CLIENT_ID = "6287487"
QUERY_PARAMS = {
    "v": "5.291",
    "client_id": CLIENT_ID,
    "vk_platform": "web2",
}
HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": "https://vk.ru",
    "Referer": "https://vk.ru/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}
REQUEST_TIMEOUT = 30
CHUNK_SIZE = 64 * 1024
MAX_FILENAME_LENGTH = 120
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(slots=True)
class Track:
    artist: str
    title: str
    duration: int
    url: str


def load_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def build_cookie_header(env: dict[str, str]) -> str:
    cookie = env.get("COOKIE", "").strip()
    if cookie:
        return cookie

    remixsid = env.get("REMIXSID", "").strip()
    if not remixsid:
        return ""
    return f"remixsid={remixsid}"


def fetch_access_token(cookie_header: str) -> str:
    response = requests.post(
        LOGIN_URL,
        data={"version": "1", "app_id": CLIENT_ID},
        headers={**HEADERS, "Cookie": cookie_header},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    payload: Any = response.json()
    accounts = payload if isinstance(payload, list) else payload.get("data", payload)
    if isinstance(accounts, dict):
        accounts = [accounts]
    if not accounts or not accounts[0].get("access_token"):
        raise RuntimeError(
            f"VK не принял cookie: {payload}. "
            "Проверь REMIXSID или COOKIE в .env."
        )
    return str(accounts[0]["access_token"])


def search_audio(token: str, query: str) -> list[Track]:
    response = requests.post(
        API_URL,
        params=QUERY_PARAMS,
        headers=HEADERS,
        data={
            "query": query,
            "suggest_trackcode": "",
            "need_blocks": "1",
            "screen_ref": "search_music_service",
            "access_token": token,
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    payload: dict[str, Any] = response.json()
    error = payload.get("error")
    if error:
        raise RuntimeError(
            f"VK error {error.get('error_code')}: {error.get('error_msg')}"
        )

    tracks: list[Track] = []
    for audio in payload.get("response", {}).get("audios", []):
        url = audio.get("url")
        if not url:
            continue
        tracks.append(
            Track(
                artist=audio.get("artist", ""),
                title=audio.get("title", ""),
                duration=int(audio.get("duration", 0)),
                url=url,
            )
        )
    return tracks


def build_filename(artist: str, title: str) -> str:
    name = f"{artist} - {title}" if artist and title else artist or title
    name = INVALID_FILENAME_CHARS.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:MAX_FILENAME_LENGTH] or "track"


def download_track(track: Track) -> Path:
    base = build_filename(track.artist, track.title)
    target = BASE_DIR / f"{base}.mp3"
    counter = 1
    while target.exists():
        target = BASE_DIR / f"{base} ({counter}).mp3"
        counter += 1

    with requests.get(track.url, stream=True, timeout=REQUEST_TIMEOUT) as response:
        response.raise_for_status()
        with target.open("wb") as file:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                file.write(chunk)
    return target


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    cookie_header = build_cookie_header(load_env(ENV_FILE))
    if not cookie_header:
        print(f"Не найден REMIXSID (или COOKIE) в {ENV_FILE.name}.")
        return

    query = input("Поиск трека: ").strip()
    if not query:
        print("Пустой запрос.")
        return

    try:
        token = fetch_access_token(cookie_header)
        tracks = search_audio(token, query)
        if not tracks:
            print("Ничего не найдено.")
            return

        track = tracks[0]
        print(f"Скачиваю: {track.artist} — {track.title}")
        path = download_track(track)
    except (RuntimeError, requests.RequestException) as exc:
        print(f"Ошибка: {exc}")
        raise SystemExit(1) from exc

    print(f"Готово: {path}")


if __name__ == "__main__":
    main()
