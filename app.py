import os
import shutil
import sys
import uuid
import threading
import webbrowser
from pathlib import Path
from datetime import datetime

import whisper
from flask import Flask, render_template, request, jsonify, send_file
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH

# ---------------------------------------------------------------------------
# Bundle support (PyInstaller .app)
# ---------------------------------------------------------------------------
FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

if FROZEN:
    # A .app can't write inside itself; keep user data in Documents.
    DATA_DIR = os.path.join(Path.home(), "Documents", "Audio Transcriber")
else:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

os.makedirs(DATA_DIR, exist_ok=True)
# google_drive.py uses relative paths for credentials.json / token.pickle,
# and a Finder-launched .app starts with cwd "/".
os.chdir(DATA_DIR)


def ensure_ffmpeg():
    """Whisper shells out to `ffmpeg`. Finder launches apps with a minimal
    PATH, so expose the static binary shipped by imageio-ffmpeg under the
    name whisper expects."""
    if shutil.which("ffmpeg"):
        return
    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    shim_dir = os.path.join(DATA_DIR, "bin")
    os.makedirs(shim_dir, exist_ok=True)
    shim = os.path.join(shim_dir, "ffmpeg")
    if os.path.lexists(shim):
        os.remove(shim)
    os.symlink(exe, shim)
    os.environ["PATH"] = shim_dir + os.pathsep + os.environ["PATH"]


ensure_ffmpeg()

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------
app = Flask(__name__, template_folder=os.path.join(BUNDLE_DIR, "templates"))
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024  # 500 MB

UPLOAD_FOLDER = os.path.join(DATA_DIR, "uploads")
TRANSCRIPTS_FOLDER = os.path.join(DATA_DIR, "transcripts")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(TRANSCRIPTS_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp3", ".mp4", ".wav", ".m4a", ".ogg", ".flac", ".webm"}

LANGUAGE_MAP = {
    "auto": None,
    "en": "en",
    "zh": "zh",
    "es": "es",
    "pt": "pt",
    "ko": "ko",
}

LANGUAGE_DISPLAY = {
    "en": "English",
    "zh": "Chinese",
    "es": "Spanish",
    "pt": "Portuguese",
    "ko": "Korean",
}

# ---------------------------------------------------------------------------
# Whisper model cache (load once per size)
# ---------------------------------------------------------------------------
_model_cache: dict = {}
_model_lock = threading.Lock()


def get_model(size: str):
    with _model_lock:
        if size not in _model_cache:
            _model_cache[size] = whisper.load_model(size)
        return _model_cache[size]


# ---------------------------------------------------------------------------
# In-memory job store
# ---------------------------------------------------------------------------
_jobs: dict = {}
_jobs_lock = threading.Lock()


def set_job(job_id: str, data: dict):
    with _jobs_lock:
        _jobs[job_id] = data


def get_job(job_id: str) -> dict | None:
    with _jobs_lock:
        return _jobs.get(job_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def format_ts(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:05.2f}"


def build_docx(segments: list, source_filename: str, detected_lang: str) -> Document:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1.25)
        section.right_margin = Inches(1.25)

    # Title
    title = doc.add_heading("Audio Transcription", 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Metadata
    doc.add_paragraph()
    for label, value in [
        ("Source File", source_filename),
        ("Language", LANGUAGE_DISPLAY.get(detected_lang, detected_lang or "Unknown")),
        ("Transcribed", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    ]:
        p = doc.add_paragraph()
        run = p.add_run(f"{label}: ")
        run.bold = True
        p.add_run(value)

    doc.add_paragraph()
    doc.add_heading("Transcript", level=1)
    doc.add_paragraph()

    for seg in segments:
        text = seg["text"].strip()
        if not text:
            continue
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)

        ts_run = p.add_run(f"[{format_ts(seg['start'])}]  ")
        ts_run.font.color.rgb = RGBColor(0x77, 0x77, 0x77)
        ts_run.font.bold = True
        ts_run.font.size = Pt(9)

        body_run = p.add_run(text)
        body_run.font.size = Pt(11)

    return doc


# ---------------------------------------------------------------------------
# Background transcription worker
# ---------------------------------------------------------------------------
def _run_transcription(job_id: str, audio_path: str, original_name: str,
                       whisper_lang: str | None, model_size: str):
    try:
        model = get_model(model_size)
        opts = {}
        if whisper_lang:
            opts["language"] = whisper_lang

        result = model.transcribe(audio_path, verbose=False, **opts)

        segments = result.get("segments", [])
        detected_lang = result.get("language", "unknown")

        # Build word doc
        safe_stem = "".join(
            c for c in Path(original_name).stem if c.isalnum() or c in (" ", "-", "_")
        ).strip() or "transcript"
        doc_name = f"{safe_stem}_transcript.docx"
        doc_path = os.path.join(TRANSCRIPTS_FOLDER, doc_name)
        doc = build_docx(segments, original_name, detected_lang)
        doc.save(doc_path)

        formatted = [
            {
                "start": seg["start"],
                "end": seg["end"],
                "timestamp": format_ts(seg["start"]),
                "text": seg["text"].strip(),
            }
            for seg in segments
            if seg["text"].strip()
        ]

        set_job(job_id, {
            "status": "done",
            "segments": formatted,
            "detected_language": LANGUAGE_DISPLAY.get(detected_lang, detected_lang),
            "doc_filename": doc_name,
        })

    except Exception as exc:
        set_job(job_id, {"status": "error", "error": str(exc)})

    finally:
        if os.path.exists(audio_path):
            os.remove(audio_path)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/transcribe", methods=["POST"])
def transcribe():
    if "audio" not in request.files:
        return jsonify({"error": "No audio file provided"}), 400

    file = request.files["audio"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({"error": f"Unsupported file type: {ext}"}), 400

    language_key = request.form.get("language", "auto")
    model_size = request.form.get("model_size", "base")
    whisper_lang = LANGUAGE_MAP.get(language_key)

    # Save upload to a temp path
    temp_name = f"upload_{uuid.uuid4().hex}{ext}"
    temp_path = os.path.join(UPLOAD_FOLDER, temp_name)
    file.save(temp_path)

    job_id = uuid.uuid4().hex
    set_job(job_id, {"status": "processing"})

    thread = threading.Thread(
        target=_run_transcription,
        args=(job_id, temp_path, file.filename, whisper_lang, model_size),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id})


@app.route("/status/<job_id>")
def job_status(job_id: str):
    job = get_job(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


@app.route("/download/<path:filename>")
def download(filename: str):
    safe = Path(filename).name
    path = os.path.join(TRANSCRIPTS_FOLDER, safe)
    if not os.path.exists(path):
        return jsonify({"error": "File not found"}), 404
    return send_file(path, as_attachment=True, download_name=safe)


# ---------------------------------------------------------------------------
# Google Drive routes
# ---------------------------------------------------------------------------
@app.route("/drive/status")
def drive_status():
    try:
        from google_drive import get_drive_service
        svc = get_drive_service(interactive=False)
        return jsonify({"authenticated": svc is not None})
    except Exception:
        return jsonify({"authenticated": False})


@app.route("/drive/auth", methods=["POST"])
def drive_auth():
    try:
        from google_drive import get_drive_service
        get_drive_service(interactive=True)
        return jsonify({"success": True})
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/drive/upload", methods=["POST"])
def drive_upload():
    data = request.get_json() or {}
    filename = data.get("filename", "")
    folder_id = data.get("folder_id", "").strip() or None

    if not filename:
        return jsonify({"error": "No filename provided"}), 400

    safe = Path(filename).name
    path = os.path.join(TRANSCRIPTS_FOLDER, safe)
    if not os.path.exists(path):
        return jsonify({"error": "Transcript not found locally"}), 404

    try:
        from google_drive import upload_to_drive
        file_id, link = upload_to_drive(path, safe, folder_id)
        return jsonify({"success": True, "file_id": file_id, "link": link})
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("\n  Audio Transcriber running at http://localhost:5001\n")
    if FROZEN:
        threading.Timer(1.5, webbrowser.open, args=("http://localhost:5001",)).start()
    app.run(debug=False, host="127.0.0.1", port=5001)
