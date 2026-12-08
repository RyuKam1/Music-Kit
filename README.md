# Music Kit 
 
A dedicated toolkit for handling music

### Currently
This version supports downloading music from Youtube and Sptotify, album covers and lyrics integration
 
## What you need
 
- Python 3.10+ (you're on 3.15, so you're good)
- **FFmpeg** installed and available in your PATH (yt-dlp and spotdl both need it)
  - Windows: `winget install ffmpeg`, then restart your terminal
  - Check with `ffmpeg -version`
 
## Setup
 
```
pip install -r requirements.txt
```
 
Optional: if you have your own Spotify API keys, make a file called `.env.local` in the same folder as `main.py`:
 
```
SPOTIFY_CLIENT_ID=your_id_here
SPOTIFY_CLIENT_SECRET=your_secret_here
```
 
No keys? No problem, it falls back to spotdl's defaults.
 
## Run it
 
```
python main.py
```
 
Pick an option with the arrow keys and press Enter.
 
## How to use it

After picking **Youtube** or **Spotify**, you type one line:
 
```
<quality> <format> <link or name>
```
 
**Examples**
 
```
320 mp3 https://www.youtube.com/watch?v=xxxxxxxxxxx
192 m4a https://open.spotify.com/track/7rdlpVEwdhbCyGz2Wf5r4U
320 mp3 never gonna give you up
```
 
- **quality**: bitrate number, like `128`, `192`, `320`
- **format**: `mp3`, `m4a`, `flac`, `opus`, `ogg`, `wav`... (use `m4a` instead of `aac`, raw aac can't hold lyrics)
- **link or name**: a link, or just a song name (Spotify only, Youtube will be very soon)
 
Spelling matters, the program searching is fairly simple, so keep exactly one space between the three parts.
 
### YouTube
 
- Paste a video link and it downloads that one song.
- Paste a link that's part of a playlist and it asks if you want the whole playlist.
- While downloading you'll see a live counter of the progress.
- Dead or private videos in a playlist get skipped.
 
### Spotify
 
- Paste a track link, or type a song name.
- If you typed a name, it shows you what it found and asks `Download This?`
 
## Where do my songs go?
 
`OutputAudio/` folder, next to `main.py`.
 
## If something breaks
 
- **Weird crash from inside `yt_dlp/extractor/`**: YouTube changed something. Run `pip install -U yt-dlp`.
- **"ffmpeg not found"**: install FFmpeg and restart your terminal.
- **No lyrics for a song**: it just isn't on LRCLIB (remixes and obscure uploads often aren't). Nothing you did wrong.
- **Don't see yt-dlp's own progress output**: on purpose, it's silenced so the spinner stays clean. Set `quiet` and `no_warnings` to `False` in `ytdl_opts` if you want it back while debugging.
 
## Coming Soon
 
Other platforms, such as SoundCloud and Apple Music.
Format converting.
Redownloading and recovering songs.
