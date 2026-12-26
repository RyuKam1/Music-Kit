# Music Kit

A dedicated toolkit for handling music

### Currently

This version downloads audio from YouTube, Spotify, SoundCloud, Apple Music, Tidal, Deezer, TikTok, Instagram, Facebook, Bandcamp, Mixcloud, and Audiomack, with album covers and lyrics built into the file, plus converting audio files between formats.

## What you need

- Python 3.10+
- **FFmpeg** installed and available in your PATH (yt-dlp, spotdl and the converter all need it)
  - Windows: `winget install ffmpeg`, then restart your terminal
  - Check with `ffmpeg -version`

## What can you do with Music Kit

- [Download music](#download-music) from several platforms by pasting a link
- [Convert files](#convert-files) to another audio format
- [Redownload songs](#redownload-songs) that are broken or wrong

Also: [Setup](#setup) · [Run it](#run-it) · [Where do my songs go?](#where-do-my-songs-go) · [If something breaks](#if-something-breaks) · [License](#license)

## Setup

Keep `Music Kit.bat` and the `python/` folder together. Music Kit checks for missing Python packages at startup and installs them automatically.

Spotify credentials are optional. To use the official Spotify API, open **Settings → Spotify credentials → Add credentials**. Paste the Client ID and Client Secret from your [Spotify developer app](https://developer.spotify.com/dashboard), not your Spotify login. Both inputs are masked. Press **Esc** to cancel without saving.

Music Kit stores the pair in plain text in `.env.local` beside `Music Kit.bat`. Keep this file private. If an existing environment file is present, Music Kit uses the first one it finds in this order: `.env.local`, `python/.env.local`, `.env`, `python/.env`. You can also set the values manually:

```
SPOTIFY_CLIENT_ID=your_id_here
SPOTIFY_CLIENT_SECRET=your_secret_here
```

Environment variables take precedence over file entries. To go back to SpotDL's defaults, choose **Remove credentials**. If you already used Spotify in the current session, restart Music Kit after changing credentials.

## Run it

On Windows, double-click **Music Kit.bat**. The launcher opens Music Kit in a terminal. Quitting normally closes the launcher immediately. If startup fails or Music Kit crashes, the error stays visible until you press a key.

To run it directly from the project root, use `python python/main.py`.

Click an option to select it immediately, or use the arrow keys and press Enter. At the main menu, press **Ctrl+Q** or **Esc** to quit, or select **Exit (Ctrl+Q / Esc)**. If your terminal doesn't support mouse input, all keyboard controls still work.

## Download music

Quality comes from **Settings → Download quality** (default 320 kbps). Paste a link and Music Kit detects the platform. You can also type a song name; Music Kit then asks which searchable platform to use. To use a different format for this download, put the format first:

```
<link or a song name>
<format> <link or a song name>
```

Suggestions pop up as you type. **Tab** shows formats, and the bar at the bottom shows the saved format and quality. Type `-p` or `-platforms` to list supported platforms, `-h` for help, or press **Esc** or **Ctrl+C** to return to the main menu without downloading.

**Examples**

```
https://www.youtube.com/watch?v=xxxxxxxxxxx
flac https://open.spotify.com/track/7rdlpVEwdhbCyGz2Wf5r4U
m4a https://youtu.be/xxxxxxxxxxx
mp4 https://youtu.be/xxxxxxxxxxx
720 mp4 https://youtu.be/xxxxxxxxxxx
never gonna give you up
-p
```

- **quality**: saved in Settings. Lossless formats ignore it.
- **format**: optional. If omitted, Music Kit uses **Settings → Default format**. Available formats depend on the source:

  | Most sources                                          | Spotify                               | YouTube video        |
  | ----------------------------------------------------- | ------------------------------------- | -------------------- |
  | `mp3` `m4a` `aac` `opus` `vorbis` `flac` `alac` `wav` | `mp3` `m4a` `opus` `ogg` `flac` `wav` | `mp4` `webm` `mkv` |

  Yes, Ogg is `vorbis` everywhere except Spotify, where it is `ogg`. Prefer `m4a` over `aac`, raw aac can't really hold lyrics or covers.

  YouTube video formats ignore the saved audio bitrate and download the best available video. Put a height first to cap the resolution, for example `720 mp4 <link>`. Video downloads skip lyrics.

- **link or song name**: a link from a supported platform, or a song name. Name search works on YouTube, Spotify, SoundCloud, Apple Music, Deezer, Bandcamp, and Mixcloud. Tidal, Audiomack, TikTok, Instagram, and Facebook still need a link.

Keep one space between the format and the link or name. You can still type the old `<quality> <format> <link>` form if you want a one-off bitrate.

For one track, a direct link or a name match at or above **Settings → Auto-accept single matches** (default 80%) uses one status line: Searching → Downloading → All done. For weaker matches, the queue lets you **Accept**, **Check** the candidates, search again, or **Skip**.

Links skip the platform menu. A song name opens a searchable platform list: click a choice, use the arrow keys, or type to filter. Esc or **Back** returns to the download prompt.

Playlists, albums, and failed downloads also open the queue. Select a row with **↑/↓** to see the output path or error. Click **Skip** on a queued song, or **Retry** or **Skip** on a failed song. You can also use **←/→** and **Enter**. Press **Esc** to leave the queue; if work is pending, you'll be asked before stopping.

### YouTube

- Paste a video link and it downloads that one song. Short links (`youtu.be`) and YouTube Music links work too.
- Put `mp4`, `webm`, or `mkv` first to download the video instead of extracting audio. Video files go to `OutputVideo/`.
- Type a song name and choose YouTube to use the top search result.
- Paste a link that's part of a playlist and it asks if you want the whole playlist.
- Lyrics get added in the background while the next songs download.
- Dead or private videos in a playlist get skipped.

### Spotify

- Paste a track, playlist, or album link, or type a song name and choose Spotify.
- For multiple tracks, confirm the batch before the queue starts.

### SoundCloud, Bandcamp, Mixcloud, and Audiomack

- Paste a track, playlist, album, or set link.
- Type a song name and choose SoundCloud, Bandcamp, or Mixcloud. A weak or uncertain match opens review before download.
- Audiomack currently needs a link.
- Playlists, albums, and sets ask before the queue starts.

### Apple Music, Tidal, and Deezer

- These services do not give Music Kit the audio file. Music Kit reads the public title and artist, then finds a matching upload, the same way Spotify downloads work.
- Apple Music accepts a song, album, or public playlist link, or a song name.
- Deezer accepts a track, album, or playlist link, or a song name.
- Tidal currently accepts a track link. Album and playlist pages do not list their tracks, and Tidal search pages are not publicly available.

### TikTok, Instagram, and Facebook

- Paste a public video, reel, or post link.
- These clips are often short, and some posts need a login. If the site refuses the link, the row fails with that error.

Either way, the album cover and lyrics end up inside the file when the source provides them, no extra files lying around.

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

Click a format, use the arrow keys, or type a format like `mp3` or `flac` to filter the list. Lossy formats use the bitrate from **Settings → Download quality**. The format choice applies to the whole batch.

FFmpeg and FFprobe must both be on PATH for downloads. New tracks keep artwork and lyrics where available. Original tags aren't copied, except the Music Kit source tags written onto the new file.

Songs downloaded with Music Kit store the platform and original link in the file. Redownloader reads that first and fetches the song from the same place again. Spotify, Apple Music, Tidal, and Deezer files keep the catalog link and the audio link that was actually used. Files from other tools have no Music Kit source tags, so those still search YouTube.

For files without a saved source, Music Kit searches YouTube with the cleaned filename first. If the result isn't strong, it tries available title, artist and album tags. These search terms are sent to YouTube, not the local audio. The score compares titles, artists, duration, channel and version (live, remix, etc.). It's a heuristic, not audio fingerprinting. A single file uses the compact status line when the match is at or above **Settings → Auto-accept single matches**. Batches always open the queue and automatically accept matches at or above **Auto-accept batch matches**. Weaker matches, manual searches and alternatives after a decline wait for review.

Use **↑/↓** to choose a song and **←/→** then **Enter** to select an action, or click a button. Other songs keep processing while you review.

- **Accept** uses that specific video. **Decline** excludes it and tries the remaining searches or alternatives.
- **Check** (`C`) compares candidates. **Open** previews a candidate on YouTube in your browser. **Search** takes a new query or a YouTube video URL. **Esc** goes back.
- **Retry** reruns a failed operation. **Skip** leaves the original alone. **Esc** leaves the queue; unfinished queues ask for confirmation.

Each download is staged and checked for an audio stream, duration and decode errors before saving. Stopping the queue doesn't undo finished tracks.

## Where do my songs go?

Audio downloads go to the folder in **Settings → Download location**. The default is `OutputAudio/` next to `Music Kit.bat`, regardless of which folder you launch from. YouTube video downloads go to `OutputVideo/` beside that audio folder. Redownloads go beside the original files as described above.

## Settings

Open **Settings** from the main menu. Choices are saved between launches.

- **Playlist workers**: Low, Medium or Max. This only changes playlist downloads.
- **Spotify credentials**: add, replace or remove Client ID and Client Secret.
- **Download quality**: bitrate used for lossy downloads. Custom values from 32 to 320 kbps are allowed.
- **Default format**: used when you don't type a format.
- **Download location**: pick a folder, or restore `OutputAudio`.
- **Existing files**: keep both, skip, or overwrite. Overwrite asks for confirmation.
- **Filename**: `Artist - Title`, `Title - Artist`, or title only.
- **Separate playlist folders**: save each playlist or album in its own folder.
- **Embed lyrics** and **Embed artwork**: turn either one off independently.
- **Auto-accept single matches** and **Auto-accept batch matches**: raise these to review more songs, or lower them to accept weaker matches automatically.
- **Automatic retries**: retry failed downloads before the row needs attention.

## If something breaks

- **Weird crash from inside `yt_dlp/extractor/`**: YouTube changed something. Run `pip install -U yt-dlp`.
- **"ffmpeg not found"**: install FFmpeg and restart your terminal.
- **No lyrics for a song**: it just isn't on LRCLIB (remixes and obscure uploads often aren't). Nothing you did wrong.
- **Playlist says `Downloaded 18/20`**: two videos were dead or private and got skipped.
- **Don't see yt-dlp's own progress output**: Music Kit displays progress on each song's row instead.

## Coming Soon

Amazon Music.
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
