# Music Kit

A dedicated toolkit for handling music

### Currently

This version supports downloading music from YouTube and Spotify with album covers and lyrics built right into the file, plus converting your audio files between formats.

## What you need

- Python 3.10+
- **FFmpeg** installed and available in your PATH (yt-dlp, spotdl and the converter all need it)
  - Windows: `winget install ffmpeg`, then restart your terminal
  - Check with `ffmpeg -version`

## What can you do with Music Kit

- [Download music](#download-music) from YouTube and Spotify, by link or by name
- [Convert files](#convert-files) to another audio format
- [Redownload songs](#redownload-songs) that are broken or wrong

Also: [Setup](#setup) · [Run it](#run-it) · [Where do my songs go?](#where-do-my-songs-go) · [If something breaks](#if-something-breaks) · [License](#license)

## Setup

Keep `Music Kit.bat` and the `python/` folder together. Music Kit checks for missing Python packages at startup and installs them automatically.

Optional: if you have your own Spotify API keys, make a file called `.env.local` next to `Music Kit.bat`. An existing `python/.env.local` still works if there's no file beside the launcher.

```
SPOTIFY_CLIENT_ID=your_id_here
SPOTIFY_CLIENT_SECRET=your_secret_here
```

No keys? No problem, it falls back to spotdl's defaults.

## Run it

On Windows, double-click **Music Kit.bat**. The launcher opens Music Kit in a terminal. Quitting normally closes the launcher immediately. If startup fails or Music Kit crashes, the error stays visible until you press a key.

To run it directly from the project root, use `python python/main.py`.

Click an option to select it immediately, or use the arrow keys and press Enter. At the main menu, press **Q** or **Esc** to quit, or select **Exit (Q / Esc)**. If your terminal doesn't support mouse input, all keyboard controls still work.

## Download music

After picking your preferred platform, you type one line:

```
<quality> <format> <link or a name>
```

Suggestions pop up as you type. **Tab** shows all options, and the bar at the bottom tells you which part you're on. Type `-h` for help, or press **Esc** or **Ctrl+C** to return to the main menu without downloading.

**Examples**

```
320 mp3 https://www.youtube.com/watch?v=xxxxxxxxxxx
192 m4a https://open.spotify.com/track/7rdlpVEwdhbCyGz2Wf5r4U
320 mp3 never gonna give you up
0 flac https://youtu.be/xxxxxxxxxxx
```

- **quality**: bitrate number, like `128`, `192`, `256`, `320`
  - For lossless formats (`flac`, `alac`, `wav`) quality doesn't matter, just use `0`
  - On YouTube, `mp3`, `m4a`, `aac` and `vorbis` also take `0`-`10` for variable bitrate (lower is better)
- **format**: depends on where you download from

  | YouTube                                               | Spotify                               |
  | ----------------------------------------------------- | ------------------------------------- |
  | `mp3` `m4a` `aac` `opus` `vorbis` `flac` `alac` `wav` | `mp3` `m4a` `opus` `ogg` `flac` `wav` |

  Yes, Ogg is `vorbis` on YouTube and `ogg` on Spotify. Blame the libraries, not me. Prefer `m4a` over `aac`, raw aac can't really hold lyrics or covers.

- **link or name**: any link, or just a song name

Keep one space between the parts.

For one YouTube or Spotify track, a direct link or a name match scoring **80% or higher** uses one status line: Searching → Downloading → All done. For weaker matches, the queue lets you **Accept**, **Check** the result in your browser, or **Skip** it.

Playlists, albums, and failed downloads also open the queue. Select a row with **↑/↓** to see the output path or error. Click **Skip** on a queued song, or **Retry** or **Skip** on a failed song. You can also use **←/→** and **Enter**. Press **Esc** to leave the queue; if work is pending, you'll be asked before stopping.

### YouTube

- Paste a video link and it downloads that one song. Short links (`youtu.be`) and YouTube Music links work too.
- Type a song name and it grabs the top search result.
- Paste a link that's part of a playlist and it asks if you want the whole playlist.
- Lyrics get added in the background while the next songs download.
- Dead or private videos in a playlist get skipped.

### Spotify

- Paste a track, playlist or album link, or type a song name.
- For multiple tracks, confirm the batch before the queue starts.

Either way, the album cover and lyrics end up inside the file, no extra files lying around.

## Convert files

Pick **Convert** from the menu, choose the format you want (type it or pick it, `-h` lists them all), then select your files in the file explorer window. That's it.

- Everything converts at the highest quality that format allows, no settings needed.
- Covers, tags and lyrics get carried over to the new file.
- Your original files are never touched or overwritten.

**Heads up:** converting can't add quality that wasn't there. An mp3 turned into flac is just a bigger mp3. Lossless to anything is the clean direction.

## Redownload songs

Pick **Redownloader** and select one or more songs in the same file picker as the converter. At **Save redownloads separately?**, click a choice or use the arrow keys or a shortcut followed by Enter:

- **Y — Yes** (default): write new tracks to `Redownloaded/` beside each original, numbering duplicates.
- **N — No**: back up each original in `Originals/` before replacing it. Changing formats changes the extension. If that would overwrite another track, the row fails instead.
- **D — Dry run**: search and review without downloading audio or writing files.

Click a format, use the arrow keys, or type a format like `mp3` or `flac` to filter the list. For lossy formats, type a bitrate from 32 to 320 kbps, press Tab for clickable presets, or press Enter for 320. Lossless formats skip this step. The settings apply to the whole batch.

FFmpeg and FFprobe must both be on PATH for downloads. New tracks use the YouTube metadata, with artwork and lyrics where available. Original tags aren't copied.

Music Kit searches YouTube with the cleaned filename first. If the result isn't strong, it tries available title, artist and album tags. These search terms are sent to YouTube, not the local audio. The score compares titles, artists, duration, channel and version (live, remix, etc.). It's a heuristic, not audio fingerprinting. A single file uses the compact status line at **80% or higher**. Batches always open the queue and automatically accept matches at **90% or higher**. Weaker matches, manual searches and alternatives after a decline wait for review.

Use **↑/↓** to choose a song and **←/→** then **Enter** to select an action, or click a button. Other songs keep processing while you review.

- **Accept** uses that specific video. **Decline** excludes it and tries the remaining searches or alternatives.
- **Check** (`C`) compares candidates. **Open** previews a candidate on YouTube in your browser. **Search** takes a new query or a YouTube video URL. **Esc** goes back.
- **Retry** reruns a failed operation. **Skip** leaves the original alone. **Esc** leaves the queue; unfinished queues ask for confirmation.

Each download is staged and checked for an audio stream, duration and decode errors before saving. Stopping the queue doesn't undo finished tracks.

## Where do my songs go?

YouTube and Spotify downloads go to `OutputAudio/` next to `Music Kit.bat`, regardless of which folder you launch from. Redownloads go beside the original files as described above.

## If something breaks

- **Weird crash from inside `yt_dlp/extractor/`**: YouTube changed something. Run `pip install -U yt-dlp`.
- **"ffmpeg not found"**: install FFmpeg and restart your terminal.
- **No lyrics for a song**: it just isn't on LRCLIB (remixes and obscure uploads often aren't). Nothing you did wrong.
- **Playlist says `Downloaded 18/20`**: two videos were dead or private and got skipped.
- **Don't see yt-dlp's own progress output**: Music Kit displays progress on each song's row instead.

## Coming Soon

Other platforms, such as SoundCloud and Apple Music.
Audio export from social media platforms.
Metadata and cover editor.
Media player, and visualizer.
Custom sorting for songs.
Stem splitter.
UI version of the finished build.

## License

MIT License

Copyright (c) 2026 RyuKam1

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
