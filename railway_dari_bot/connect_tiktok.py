"""Connect the TikTok Sandbox account and optionally send one MP4 to its inbox."""
import argparse
import getpass
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets
import shutil
import subprocess
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from tiktok_upload import API, TikTokError, payload, request, upload_short

HOST, PORT = "127.0.0.1", 8765
CALLBACK = "/callback"
REDIRECT_URI = f"http://{HOST}:{PORT}{CALLBACK}"
SCOPE = "video.upload"


def authorize(client_key):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    callback = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            received_state = params.get("state", [""])[0]
            if url.path != CALLBACK or received_state != state:
                self.send_error(404)
                return
            callback.update(params)
            message = b"Received. Return to the SnapScrap terminal."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

    query = urlencode({
        "client_key": client_key,
        "scope": SCOPE,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "state": state,
        "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(),
        "code_challenge_method": "S256",
    })
    with HTTPServer((HOST, PORT), Handler) as server:
        print("Approve SnapScrap with the TikTok account listed under Sandbox Target Users.")
        if not webbrowser.open(f"https://www.tiktok.com/v2/auth/authorize/?{query}"):
            raise TikTokError("Could not open the browser.")
        server.timeout = 1
        deadline = time.monotonic() + 300
        while not callback and time.monotonic() < deadline:
            server.handle_request()
    code = callback.get("code", [""])[0]
    if not code:
        raise TikTokError("TikTok did not return an authorization code. Check the browser.")
    return code, verifier


def save_github_secrets(values):
    gh = shutil.which("gh")
    if gh is None:
        windows_gh = Path(r"C:\Program Files\GitHub CLI\gh.exe")
        if windows_gh.is_file():
            gh = str(windows_gh)
        else:
            raise TikTokError("Install GitHub CLI and sign in first.")
    for name, value in values.items():
        result = subprocess.run(
            [gh, "secret", "set", name, "--repo", "bakirLakaf/SnapScrapLocale"],
            input=value, text=True, capture_output=True, timeout=60,
        )
        if result.returncode:
            raise TikTokError(f"Could not save {name}. Check GitHub CLI access and retry.")
    print("TikTok credentials saved to GitHub Actions secrets.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save-github", action="store_true",
                        help="Save authorized TikTok credentials to SnapScrapLocale Actions secrets.")
    parser.add_argument("--video", type=Path, help="Optional MP4 you want to send to the test inbox.")
    parser.add_argument("--secret-name", default="TIKTOK_REFRESH_TOKEN",
                        help="Secret for the refresh token (second TikTok account for bot 2: TIKTOK2_REFRESH_TOKEN).")
    args = parser.parse_args()
    if args.video and (not args.video.is_file() or args.video.suffix.lower() != ".mp4"):
        parser.error("--video must point to an existing MP4")
    client_key = getpass.getpass("Sandbox Client key: ").strip()
    client_secret = getpass.getpass("Sandbox Client secret: ").strip()
    if not client_key or not client_secret:
        parser.error("Enter both Sandbox credentials.")
    try:
        code, verifier = authorize(client_key)
        result = payload(request("POST", f"{API}/v2/oauth/token/", "OAuth", data={
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": REDIRECT_URI,
        }), "OAuth")
        token = result.get("access_token")
        if not token or SCOPE not in result.get("scope", "").split(","):
            raise TikTokError("The account did not grant video.upload.")
        print("TikTok authorization succeeded.")
        if args.save_github:
            refresh = result.get("refresh_token")
            if not refresh:
                raise TikTokError("TikTok did not return a refresh token.")
            save_github_secrets({
                "TIKTOK_CLIENT_KEY": client_key,
                "TIKTOK_CLIENT_SECRET": client_secret,
                args.secret_name: refresh,
            })
        if args.video:
            upload_short(args.video, token)
            print("Video sent. Look for the notification in your TikTok inbox.")
    except (OSError, TikTokError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
