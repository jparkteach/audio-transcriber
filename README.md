# Audio Transcriber

A Mac app that transcribes audio files locally using [OpenAI Whisper](https://github.com/openai/whisper). No account, no cloud — audio never leaves your computer.

- Drag-and-drop audio files (mp3, mp4, wav, m4a, ogg, flac, webm — up to 500 MB)
- Language auto-detect, or pick English / Chinese / Spanish / Portuguese / Korean
- Timestamped transcript, exported as a Word document (.docx)
- Optional upload of finished transcripts to Google Drive

## Download (Mac, Apple Silicon)

1. Download `Audio-Transcriber-mac-arm64.zip` from the [Releases](../../releases) page and unzip it.
2. Move **Audio Transcriber.app** to your Applications folder.
3. **First launch:** right-click the app → **Open** → **Open**. (The app is not notarized with Apple, so a normal double-click is blocked the first time. This is only needed once.)
4. Your browser opens to the transcriber automatically.

The first transcription downloads the Whisper model (~150 MB for "base"), so it takes a minute. After that, everything runs offline.

Transcripts are saved to `~/Documents/Audio Transcriber/transcripts/`.

## Google Drive upload (optional)

To enable the "Upload to Drive" button, create an OAuth client in the
[Google Cloud Console](https://console.cloud.google.com/) (Desktop app type, with the
Drive API enabled), download the `credentials.json`, and place it in
`~/Documents/Audio Transcriber/`. The first upload opens a browser window to authorize.

## Running from source

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
brew install ffmpeg   # if you don't already have it
python app.py
# → http://localhost:5001
```

## Building the .app

```bash
source venv/bin/activate
pip install pyinstaller imageio-ffmpeg
pyinstaller --noconfirm --windowed --name "Audio Transcriber" \
  --add-data "templates:templates" \
  --collect-data whisper \
  --collect-all imageio_ffmpeg \
  --hidden-import tiktoken_ext --hidden-import tiktoken_ext.openai_public \
  app.py
```

The bundle is created at `dist/Audio Transcriber.app`. Zip it for distribution with:

```bash
cd dist && ditto -c -k --keepParent "Audio Transcriber.app" Audio-Transcriber-mac-arm64.zip
```
