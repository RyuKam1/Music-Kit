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
- [Redownload songs](#redownload-songs) that came out broken *(next update)*

Also: [Setup](#setup) · [Run it](#run-it) · [Where do my songs go?](#where-do-my-songs-go) · [If something breaks](#if-something-breaks) · [License](#license)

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

## Download music

After picking your preferred platform, you type one line:

```
<quality> <format> <link or a name>
```

You don't have to remember anything. Suggestions pop up as you type, **Tab** shows all options, and the bar at the bottom tells you which part you're on. If you mess something up, it tells you what's wrong instead of crashing. Stuck? Type `-h` for the full list.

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

  | YouTube | Spotify |
  |---|---|
  | `mp3` `m4a` `aac` `opus` `vorbis` `flac` `alac` `wav` | `mp3` `m4a` `opus` `ogg` `flac` `wav` |

  Yes, Ogg is `vorbis` on YouTube and `ogg` on Spotify. Blame the libraries, not me. Prefer `m4a` over `aac`, raw aac can't really hold lyrics or covers.
- **link or name**: any link, or just a song name

Keep one space between the parts.

### YouTube

- Paste a video link and it downloads that one song. Short links (`youtu.be`) and YouTube Music links work too.
- Type a song name and it grabs the top search result.
- Paste a link that's part of a playlist and it asks if you want the whole playlist.
- While downloading you'll see a live counter like `Downloaded 7/20 | Lyrics 5/7`. Lyrics get added in the background while the next songs download.
- Dead or private videos in a playlist get skipped.

### Spotify

- Paste a track link, or type a song name.
- If you typed a name, it shows you what it found and asks `Download This?`

Either way, the album cover and lyrics end up inside the file, no extra files lying around.

## Convert files

Pick **Convert** from the menu, choose the format you want (type it or pick it, `-h` lists them all), then select your files in the file explorer window. That's it.

- Everything converts at the highest quality that format allows, no settings needed.
- Covers, tags and lyrics get carried over to the new file.
- Your original files are never touched or overwritten.

**Heads up:** converting can't add quality that wasn't there. An mp3 turned into flac is just a bigger mp3. Lossless to anything is the clean direction.

## Redownload songs

Coming in the next update. Point it at a song that came out broken or wrong, and it'll find it again and replace it.

## Where do my songs go?

`OutputAudio/` folder, next to `main.py`.

## If something breaks

- **Weird crash from inside `yt_dlp/extractor/`**: YouTube changed something. Run `pip install -U yt-dlp`.
- **"ffmpeg not found"**: install FFmpeg and restart your terminal.
- **No lyrics for a song**: it just isn't on LRCLIB (remixes and obscure uploads often aren't). Nothing you did wrong.
- **Playlist says `Downloaded 18/20`**: two videos were dead or private and got skipped.
- **Don't see yt-dlp's own progress output**: on purpose, it's silenced so the counter stays clean. Set `quiet` and `no_warnings` to `False` in `ytdl_opts` if you want it back while debugging.

## Coming Soon

Redownloading and recovering songs.
Other platforms, such as SoundCloud and Apple Music.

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
