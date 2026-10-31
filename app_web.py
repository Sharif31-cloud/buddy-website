import os
import sys
import shutil
import tempfile
import subprocess
import requests
import yt_dlp
from flask import Flask, request, render_template_string, send_file, jsonify
from audd import AudD

# Google GenAI SDK
from google import genai
from google.genai import types

app = Flask(__name__)

# --- CONFIG ---
AUDD_TOKEN = "YOUR_AUDD_TOKEN_HERE"
GEMINI_KEYS = [
    "YOUR_FIRST_GEMINI_KEY_HERE",
    "YOUR_SECOND_GEMINI_KEY_HERE"
]

client = AudD(AUDD_TOKEN)
gemini_clients = [genai.Client(api_key=key) for key in GEMINI_KEYS if key and "YOUR_" not in key]


# ---------------------------------------------------------
# BACKEND LOGIC (Moved from SongID)
# ---------------------------------------------------------
def get_ffmpeg_path():
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, "ffmpeg.exe")
    return "ffmpeg"


def download_video_locally(url: str) -> tuple[str, str]:
    tmpdir = tempfile.mkdtemp()
    ydl_opts = {
        "format": "best[ext=mp4]/best",  # Mobile friendly format
        "outtmpl": os.path.join(tmpdir, "video.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filepath = ydl.prepare_filename(info)
            caption = info.get("description", "")[:600]
            return filepath, caption
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise RuntimeError(f"Download failed: {str(e)}")


def extract_frame(video_path: str, timestamp: str, out_dir: str, index: int) -> str:
    output_path = os.path.join(out_dir, f"frame_{index}.jpg")
    subprocess.run(
        [get_ffmpeg_path(), "-y", "-ss", timestamp, "-i", video_path, "-vframes", "1", "-q:v", "2", output_path],
        capture_output=True)
    return output_path


def try_gemini_with_rotation(prompt: str, image_parts: list, model_name: str) -> str:
    for g_client in gemini_clients:
        try:
            response = g_client.models.generate_content(model=model_name, contents=[prompt] + image_parts)
            return response.text.strip()
        except Exception:
            continue
    raise Exception("All Gemini keys failed.")


# ---------------------------------------------------------
# WEB UI (Mobile Responsive)
# ---------------------------------------------------------
HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Media AI & Downloader</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#1e1e2e; color:#cdd6f4; margin:0; padding: 20px; }
    .container { max-width: 500px; margin: 0 auto; }
    h1 { color: #89b4fa; font-size: 1.5rem; text-align: center; }
    .card { background: #2a2a3c; border-radius: 12px; padding: 20px; margin-bottom: 20px; box-shadow: 0 4px 6px rgba(0,0,0,0.3); }
    input, select, button { width: 100%; padding: 12px; margin: 8px 0; border-radius: 8px; border: none; box-sizing: border-box; font-size: 1rem; }
    input, select { background: #313244; color: #cdd6f4; }
    button { background: #89b4fa; color: #1e1e2e; font-weight: bold; cursor: pointer; }
    button:disabled { background: #45475a; color: #a6adc8; }
    .btn-group { display: flex; gap: 10px; }
    .btn-group button { flex: 1; }
    .result { margin-top: 15px; padding: 10px; background: #11111b; border-radius: 8px; font-size: 0.9rem; white-space: pre-wrap; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="container">
    <h1>🎧 🎬 Media AI & Downloader</h1>

    <!-- VIDEO DOWNLOADER -->
    <div class="card">
      <h2>Download Video</h2>
      <input type="url" id="dl-url" placeholder="Paste video link here">
      <button onclick="downloadVideo()" id="dl-btn">Download</button>
      <div id="dl-result" class="result hidden"></div>
    </div>

    <!-- AI IDENTIFIER -->
    <div class="card">
      <h2>Identify Song / Movie</h2>
      <input type="url" id="ai-url" placeholder="Paste link for AI analysis">
      <button onclick="identifyMedia('music')" id="ai-music-btn">🎵 Identify Music</button>
      <button onclick="identifyMedia('movie')" id="ai-movie-btn">🎬 Identify Movie</button>
      <div id="ai-result" class="result hidden"></div>
    </div>
  </div>

  <script>
    async function downloadVideo() {
        const btn = document.getElementById('dl-btn');
        const url = document.getElementById('dl-url').value;
        btn.disabled = true; btn.innerText = "Downloading...";

        try {
            const res = await fetch('/api/download', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({url: url})
            });
            if (res.ok) {
                // Trigger file download on the phone
                window.location.href = '/api/get-file';
            } else {
                const err = await res.json();
                alert("Error: " + err.error);
            }
        } catch (e) {
            alert("Network error: " + e);
        } finally {
            btn.disabled = false; btn.innerText = "Download";
        }
    }

    async function identifyMedia(type) {
        const btn = document.getElementById(type === 'music' ? 'ai-music-btn' : 'ai-movie-btn');
        const url = document.getElementById('ai-url').value;
        const resultDiv = document.getElementById('ai-result');

        btn.disabled = true; 
        btn.innerText = "Analyzing...";
        resultDiv.classList.add('hidden');

        try {
            const res = await fetch('/api/identify', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({url: url, type: type})
            });
            const data = await res.json();
            resultDiv.innerText = data.result || data.error;
            resultDiv.classList.remove('hidden');
        } catch (e) {
            resultDiv.innerText = "Network error: " + e;
            resultDiv.classList.remove('hidden');
        } finally {
            btn.disabled = false; 
            btn.innerText = type === 'music' ? "🎵 Identify Music" : "🎬 Identify Movie";
        }
    }
  </script>
</body>
</html>
"""


# ---------------------------------------------------------
# ROUTES
# ---------------------------------------------------------
@app.route('/')
def home():
    return render_template_string(HTML)


# --- Download Endpoint ---
@app.route('/api/download', methods=['POST'])
def api_download():
    url = request.json.get('url')
    try:
        # Download to a temp file
        file_path, _ = download_video_locally(url)
        # Save the path globally so /get-file can access it
        global _last_downloaded_file
        _last_downloaded_file = file_path
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route('/api/get-file')
def get_file():
    global _last_downloaded_file
    if _last_downloaded_file and os.path.exists(_last_downloaded_file):
        return send_file(_last_downloaded_file, as_attachment=True)
    return "File not found", 404


# --- AI Endpoint ---
@app.route('/api/identify', methods=['POST'])
def api_identify():
    data = request.json
    url = data.get('url')
    mode = data.get('type')

    try:
        # 1. Download Video
        video_path, caption = download_video_locally(url)

        if mode == 'music':
            # Pass directly to AudD
            result = client.recognize_enterprise(video_path, limit=1)
            if result and isinstance(result, list):
                result = result[0]
            text = f"🎵 {result.title} by {result.artist}" if result else "No music found."
        else:
            # Extract frames for AI
            frame_dir = tempfile.mkdtemp()
            frame_path = extract_frame(video_path, "00:00:05", frame_dir, 0)

            with open(frame_path, "rb") as f:
                image_parts = [types.Part.from_bytes(data=f.read(), mime_type="image/jpeg")]

            prompt = "Identify this movie/TV show. Reply exactly: 'Movie: Title (Year)' or 'Unknown'."
            text = try_gemini_with_rotation(prompt, image_parts, 'gemini-3.6-flash')
            shutil.rmtree(frame_dir, ignore_errors=True)

        # Cleanup
        shutil.rmtree(os.path.dirname(video_path), ignore_errors=True)
        return jsonify({"result": text})

    except Exception as e:
        return jsonify({"error": str(e)}), 400


if __name__ == "__main__":
    # Use 0.0.0.0 to allow phones on the same WiFi to connect
    app.run(host="0.0.0.0", port=5000, debug=True)