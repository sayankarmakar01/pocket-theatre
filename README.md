# Local Folder Video Player: stream your PC videos to your phone

Watch the videos in any folder on your computer from a browser, on the same computer, on a phone over Wi-Fi, or over the internet through a Cloudflare Tunnel. It uses a small Python server and a React page.

## Features
- Asks for the video folder path at startup
- Browse by folder and subfolder
- Video thumbnails
- Search, seeking and autoplay of the next video
- Mobile responsive, light and dark mode

## Requirements
- Python 3.7 or later (no pip packages)
- Internet access in the browser (React and mpegts.js load from a CDN)
- Optional: [FFmpeg](https://ffmpeg.org/download.html) on PATH, for thumbnails of all formats

## How to run
Keep `start.py` and `index.html` in the same folder.

| Command | Access |
|---|---|
| `python start.py` | This computer (opens the browser) |
| `python start.py --lan` | Phones on the same Wi-Fi |
| `python start.py --online` | Anywhere, through Cloudflare |

Enter the video folder path, then set your access key (typing is hidden). Open the link shown and log in with that key. Press `Ctrl+C` to stop.

For `--online`, install [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/). The script runs `cloudflared tunnel --url` for you with the correct port. Quick tunnels are intended for testing, with no uptime guarantee, and video streaming is subject to Cloudflare's terms.

## Formats
MP4 (H.264) and WebM play in modern browsers. TS, M2TS and FLV use mpegts.js and need a supporting browser. MKV and MOV depend on the codec. AVI and WMV are listed but usually do not play.

## Security
**Recommended: set a strong (hard) key**, especially with `--online`.

- Use 12 or more characters mixing upper and lower case letters, numbers and symbols. The script requires at least 8, with letters and numbers.
- Do not use your name, phone number, birth date, or a password from another account.
- The key is asked at every start and is not saved to disk. Enter it on the login page.
- The server stops itself after 5 wrong keys, on common attack paths, or on upload/delete style requests.
- Only scanned video files are served.
- These are basic safeguards, not antivirus or a firewall, and they cannot detect every attack.
