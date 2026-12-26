"""Dedicated window for inspecting and editing one audio file's metadata."""

from __future__ import annotations

import ctypes
import re
import tkinter as tk
from ctypes import wintypes
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

from PIL import Image, ImageTk

import metadata
import settings

DEFAULT_WIDTH = 860
DEFAULT_HEIGHT = 620

BG = "#2b2b2b"
PANEL = "#333333"
CARD = "#3a3a3a"
LINE = "#4a4a4a"
TEXT = "#ffffff"
DIM = "#d0d0d0"
BUTTON = "#454545"
SELECT = "#555555"
COVER_SIZE = 160
EDITOR_KEY = "metadata_window"
COVER_KEY = "cover_window"
TAG_COLUMN_KEY = "tag_columns"
TAG_COLUMNS = (
    ("group", 70, 48),
    ("field", 110, 64),
    ("stored", 130, 64),
)
VALUE_COLUMN_MIN = 80
LYRICS_PREVIEW_WIDTH = 280
STANDARD_TAG_FIELDS = (
    ("title", "Title", "Identity"),
    ("artist", "Artist", "Identity"),
    ("album", "Album", "Identity"),
    ("album_artist", "Album artist", "Identity"),
    ("date", "Year", "Release"),
    ("track", "Track", "Release"),
    ("disc", "Disc", "Release"),
    ("genre", "Genre", "Release"),
    ("composer", "Composer", "Release"),
    ("comment", "Comment", "Text"),
    ("lyrics", "Lyrics", "Text"),
    ("description", "Description", "Text"),
)


def _virtual_box():
    try:
        user32 = ctypes.windll.user32
        return (
            user32.GetSystemMetrics(76),
            user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78),
            user32.GetSystemMetrics(79),
        )
    except Exception:
        user32 = ctypes.windll.user32
        return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def _centered(width, height, anchor=None):
    left, top, right, bottom = settings.screen_work(anchor)
    x = left + max(0, (right - left - width) // 2)
    y = top + max(0, (bottom - top - height) // 2)
    return x, y


def _visible(width, height, x, y):
    screen_x, screen_y, screen_w, screen_h = _virtual_box()
    if x + width < screen_x + 80 or x > screen_x + screen_w - 80:
        return None
    if y + 40 < screen_y or y > screen_y + screen_h - 40:
        return None
    x = min(max(x, screen_x - width + 80), screen_x + screen_w - 80)
    y = min(max(y, screen_y), screen_y + screen_h - 40)
    return width, height, x, y


def _load_geometry(key):
    saved = settings.load_settings().get(key)
    if not isinstance(saved, dict):
        return None
    try:
        return int(saved["width"]), int(saved["height"]), int(saved["x"]), int(saved["y"])
    except (KeyError, TypeError, ValueError):
        return None


def _resolve_place(key, width, height, restore_size=True, min_width=0, min_height=0, anchor=None):
    saved = _load_geometry(key)
    if saved:
        saved_w, saved_h, saved_x, saved_y = saved
        use_w = saved_w if restore_size else width
        use_h = saved_h if restore_size else height
        if use_w >= min_width and use_h >= min_height:
            place = _visible(use_w, use_h, saved_x, saved_y)
            if place and settings.same_screen(place[2], place[3], place[0], place[1], anchor):
                return place
            width, height = use_w, use_h
    x, y = _centered(width, height, anchor)
    return width, height, x, y


def _save_tk_window(key, window):
    match = re.fullmatch(
        r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", window.geometry() or "")
    if not match:
        return
    width, height, x, y = (int(part) for part in match.groups())
    data = settings.load_settings()
    data[key] = {"width": width, "height": height, "x": x, "y": y}
    try:
        settings.save_settings(data)
    except OSError:
        pass


def _tag_column_widths():
    saved = settings.load_settings().get(TAG_COLUMN_KEY)
    widths = {}
    saved = saved if isinstance(saved, dict) else {}
    for name, default, minimum in TAG_COLUMNS:
        try:
            widths[name] = max(minimum, min(2000, int(saved[name])))
        except (KeyError, TypeError, ValueError):
            widths[name] = default
    return widths


DETAIL_FIELDS = (
    "title",
    "artist",
    "album",
    "album_artist",
    "date",
    "track",
    "disc",
    "genre",
    "composer",
    "comment",
)
FIELD_TO_KEYS = {
    "title": {"TIT2", "©nam", "title", "TITLE", "Title"},
    "artist": {"TPE1", "©ART", "artist", "ARTIST", "Author"},
    "album": {"TALB", "©alb", "album", "ALBUM", "WM/AlbumTitle"},
    "album_artist": {"TPE2", "aART", "albumartist", "ALBUMARTIST", "WM/AlbumArtist"},
    "date": {"TDRC", "TYER", "©day", "date", "DATE", "year", "WM/Year"},
    "track": {"TRCK", "trkn", "tracknumber", "TRACKNUMBER", "WM/TrackNumber"},
    "disc": {"TPOS", "disk", "discnumber", "DISCNUMBER", "WM/PartOfSet"},
    "genre": {"TCON", "©gen", "genre", "GENRE", "WM/Genre"},
    "composer": {"TCOM", "©wrt", "composer", "COMPOSER", "WM/Composer"},
    "comment": {"COMM", "©cmt", "comment", "COMMENT", "WM/Comments"},
    "lyrics": {"USLT", "©lyr", "lyrics", "LYRICS", "WM/Lyrics"},
    "description": {"TXXX:description", "TXXX:synopsis", "desc", "ldes", "description", "DESCRIPTION"},
}


def _dpi():
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _channels(count: int) -> str:
    return {1: "Mono", 2: "Stereo"}.get(count, f"{count} ch" if count else "")


def _copy_image_windows(image: Image.Image) -> None:
    rgb = image.convert("RGB")
    buffer = BytesIO()
    rgb.save(buffer, format="BMP")
    dib = buffer.getvalue()[14:]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    if not user32.OpenClipboard(None):
        raise OSError("Could not open the clipboard.")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(dib))
        if not handle:
            raise OSError("Could not allocate clipboard memory.")
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, dib, len(dib))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(8, handle):
            kernel32.GlobalFree(handle)
            raise OSError("Could not copy the image.")
    finally:
        user32.CloseClipboard()


def _bind_wheel(widget, canvas):
    def on_wheel(event):
        canvas.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def bind(target):
        target.bind("<MouseWheel>", on_wheel)
        for child in target.winfo_children():
            bind(child)

    bind(widget)
    canvas.bind("<MouseWheel>", on_wheel)


def _scroll_area(parent, bg):
    wrap = tk.Frame(parent, bg=bg)
    canvas = tk.Canvas(wrap, bg=bg, highlightthickness=0,
                       bd=0, width=1, height=1)
    scroll = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
    inner = tk.Frame(canvas, bg=bg)
    window = canvas.create_window((0, 0), window=inner, anchor="nw")

    def sync_scroll(_event=None):
        canvas.configure(scrollregion=canvas.bbox("all") or (0, 0, 0, 0))
        needed = inner.winfo_reqheight() > max(canvas.winfo_height(), 1) + 2
        if needed:
            if not scroll.winfo_ismapped():
                scroll.pack(side="right", fill="y")
        elif scroll.winfo_ismapped():
            scroll.pack_forget()
            canvas.yview_moveto(0)

    def sync_width(event):
        canvas.itemconfigure(window, width=max(event.width, 1))
        wrap.after_idle(sync_scroll)

    inner.bind("<Configure>", sync_scroll)
    canvas.bind("<Configure>", sync_width)
    canvas.configure(yscrollcommand=scroll.set)
    canvas.pack(side="left", fill="both", expand=True)
    wrap.after_idle(sync_scroll)
    return wrap, canvas, inner


class Editor:
    def __init__(self, inventory: metadata.Inventory, anchor=None):
        self.inventory = inventory
        self.anchor = anchor
        self.fields = dict(inventory.fields)
        self.extras = dict(inventory.extras)
        self.cover = inventory.cover
        self.remove_cover = False
        self.dirty = False
        self.result = "closed"
        self.preview = None
        self.full_preview = None
        self.cover_window = None
        self.tag_editor = None
        self.tag_edit_key = None
        self.tag_edit_original = ""
        self.tag_tip = None
        self.clean_state = None

        _dpi()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(f"Music Kit  ·  {inventory.name}")
        self.root.configure(bg=BG)
        self.root.minsize(720, 520)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-s>", lambda _event: self.save())
        self.root.bind("<Control-S>", lambda _event: self.save())
        self._window_size = None
        self.root.bind("<Configure>", self._on_resize)

        self._style()
        self._build()
        self._fill()
        self._set_status()
        self._place_window()
        self.root.deiconify()
        self.root.after_idle(self._fit_value_column)

    def _place_window(self):
        width, height, x, y = _resolve_place(
            EDITOR_KEY,
            DEFAULT_WIDTH,
            DEFAULT_HEIGHT,
            min_width=720,
            min_height=520,
            anchor=self.anchor or settings.terminal_window(),
        )
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _save_window(self):
        _save_tk_window(EDITOR_KEY, self.root)
        self._save_cover_window()
        self._save_tag_columns()

    def _save_tag_columns(self):
        if not getattr(self, "tree", None):
            return
        data = settings.load_settings()
        data[TAG_COLUMN_KEY] = {name: int(self.tree.column(
            name, "width")) for name, _default, _minimum in TAG_COLUMNS}
        try:
            settings.save_settings(data)
        except OSError:
            pass

    def _save_cover_window(self):
        window = self.cover_window
        if window is not None and window.winfo_exists():
            _save_tk_window(COVER_KEY, window)

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT,
                        fieldbackground=CARD, bordercolor=LINE)
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG,
                        foreground=TEXT, font=("Segoe UI", 9))
        style.configure("Dim.TLabel", background=BG,
                        foreground=DIM, font=("Segoe UI", 9))
        style.configure("Panel.TLabel", background=PANEL,
                        foreground=TEXT, font=("Segoe UI", 9))
        style.configure("PanelDim.TLabel", background=PANEL,
                        foreground=DIM, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG,
                        foreground=TEXT, font=("Segoe UI Semibold", 14))
        style.configure("Head.TLabel", background=PANEL,
                        foreground=TEXT, font=("Segoe UI Semibold", 10))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL,
                        foreground=TEXT, padding=(10, 6), font=("Segoe UI", 9))
        style.map("TNotebook.Tab", background=[
                  ("selected", CARD)], foreground=[("selected", TEXT)])
        style.configure("TEntry", fieldbackground=CARD,
                        foreground=TEXT, insertcolor=TEXT, padding=4)
        style.configure("Treeview", background=CARD, fieldbackground=CARD,
                        foreground=TEXT, rowheight=24, font=("Segoe UI", 9))
        style.configure(
            "Treeview.Heading",
            background=PANEL,
            foreground=TEXT,
            font=("Segoe UI Semibold", 9),
            relief="flat",
            bordercolor=LINE,
            lightcolor=PANEL,
            darkcolor=PANEL,
        )
        style.map(
            "Treeview.Heading",
            background=[("active", BUTTON), ("pressed", SELECT)],
            foreground=[("active", TEXT), ("pressed", TEXT)],
            relief=[("active", "flat"), ("pressed", "flat")],
            lightcolor=[("active", BUTTON), ("pressed", SELECT)],
            darkcolor=[("active", BUTTON), ("pressed", SELECT)],
        )
        style.map("Treeview", background=[
                  ("selected", SELECT)], foreground=[("selected", TEXT)])
        style.configure("TButton", background=BUTTON,
                        foreground=TEXT, font=("Segoe UI", 9), padding=(10, 4))
        style.map("TButton", background=[
                  ("active", LINE), ("pressed", SELECT)])
        style.layout(
            "Vertical.TScrollbar",
            [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
              ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
        )
        style.layout(
            "Horizontal.TScrollbar",
            [("Horizontal.Scrollbar.trough", {"sticky": "ew", "children": [
              ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
        )
        style.configure(
            "Vertical.TScrollbar",
            width=5,
            background=BUTTON,
            troughcolor=PANEL,
            bordercolor=PANEL,
            darkcolor=PANEL,
            lightcolor=PANEL,
            arrowcolor=TEXT,
        )
        style.configure(
            "Horizontal.TScrollbar",
            width=10,
            background="#6e6e6e",
            troughcolor="#2f2f2f",
            bordercolor=PANEL,
            darkcolor="#6e6e6e",
            lightcolor="#6e6e6e",
            arrowcolor=TEXT,
        )
        style.map("TScrollbar", background=[("active", "#8a8a8a")])

    def _build(self):
        footer = ttk.Frame(self.root)
        footer.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        self.footer = footer
        self.status_full = ""
        self.status_tip = None
        ttk.Button(footer, text="Close", command=self.close).pack(side="right")
        ttk.Button(footer, text="Revert", command=self.revert).pack(
            side="right", padx=6)
        ttk.Button(footer, text="Save", command=self.save).pack(side="right")
        self.status = ttk.Label(footer, style="Dim.TLabel", anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.status.bind("<Enter>", self._show_status_tip)
        self.status.bind("<Leave>", self._hide_status_tip)
        footer.bind("<Configure>", lambda _event: self._fit_status())

        header = ttk.Frame(self.root)
        header.pack(fill="x", padx=12, pady=(10, 8))
        self.title_label = ttk.Label(header, style="Title.TLabel")
        self.title_label.pack(anchor="w")
        self.subtitle_label = ttk.Label(header, style="Dim.TLabel")
        self.subtitle_label.pack(anchor="w", pady=(2, 0))
        self.path_label = ttk.Label(header, style="Dim.TLabel")
        self.path_label.pack(anchor="w")

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        left = tk.Frame(body, bg=PANEL, highlightbackground=LINE,
                        highlightthickness=1, width=210)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        left_wrap, self.left_canvas, left_inner = _scroll_area(left, PANEL)
        left_wrap.pack(fill="both", expand=True)

        ttk.Label(left_inner, text="Cover", style="Head.TLabel").pack(
            anchor="w", padx=10, pady=(10, 6))
        self.cover_canvas = tk.Canvas(
            left_inner, width=COVER_SIZE, height=COVER_SIZE, bg=CARD, highlightthickness=0, cursor="hand2"
        )
        self.cover_canvas.pack(padx=10)
        self.cover_canvas.bind("<Button-1>", lambda _event: self.open_cover())
        self.cover_meta = ttk.Label(
            left_inner, style="PanelDim.TLabel", wraplength=180, justify="left")
        self.cover_meta.pack(anchor="w", padx=10, pady=(8, 6))
        cover_buttons = ttk.Frame(left_inner, style="Panel.TFrame")
        cover_buttons.pack(fill="x", padx=10, pady=(0, 8))
        ttk.Button(cover_buttons, text="Replace",
                   command=self.replace_cover).pack(fill="x", pady=2)
        ttk.Button(cover_buttons, text="Extract",
                   command=self.extract_cover).pack(fill="x", pady=2)
        ttk.Button(cover_buttons, text="Remove",
                   command=self.clear_cover).pack(fill="x", pady=2)
        ttk.Label(left_inner, text="File", style="Head.TLabel").pack(
            anchor="w", padx=10, pady=(4, 4))
        self.file_facts = ttk.Label(
            left_inner, style="PanelDim.TLabel", wraplength=180, justify="left")
        self.file_facts.pack(anchor="w", padx=10, pady=(0, 12))
        self.left_inner = left_inner
        _bind_wheel(left_inner, self.left_canvas)
        _bind_wheel(self.cover_canvas, self.left_canvas)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)

        self.details = ttk.Frame(self.tabs, style="Panel.TFrame")
        self.lyrics_tab = ttk.Frame(self.tabs, style="Panel.TFrame")
        self.desc_tab = ttk.Frame(self.tabs, style="Panel.TFrame")
        self.tags_tab = ttk.Frame(self.tabs, style="Panel.TFrame")
        self.tabs.add(self.details, text="Details")
        self.tabs.add(self.lyrics_tab, text="Lyrics")
        self.tabs.add(self.desc_tab, text="Description")
        self.tabs.add(self.tags_tab, text="All tags")
        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab)

        details_wrap, self.details_canvas, details_inner = _scroll_area(
            self.details, PANEL)
        details_wrap.pack(fill="both", expand=True)
        self.entries = {}
        form = ttk.Frame(details_inner, style="Panel.TFrame")
        form.pack(fill="both", expand=True, padx=10, pady=10)
        grid_fields = [name for name in DETAIL_FIELDS if name != "comment"]
        for index, name in enumerate(grid_fields):
            row, column = divmod(index, 2)
            cell = ttk.Frame(form, style="Panel.TFrame")
            cell.grid(row=row, column=column, sticky="ew",
                      padx=(0, 8) if column == 0 else 0, pady=4)
            ttk.Label(cell, text=metadata.FIELD_LABELS[name], style="PanelDim.TLabel").pack(
                anchor="w")
            entry = ttk.Entry(cell)
            entry.pack(fill="x", pady=(2, 0))
            entry.bind("<KeyRelease>", lambda _event: self.mark_dirty())
            entry.bind("<<Paste>>", lambda _event: self.root.after_idle(self.mark_dirty))
            entry.bind("<<Cut>>", lambda _event: self.root.after_idle(self.mark_dirty))
            self.entries[name] = entry
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)
        comment_box = ttk.Frame(details_inner, style="Panel.TFrame")
        comment_box.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Label(comment_box, text="Comment", style="PanelDim.TLabel").pack(anchor="w")
        comment_wrap = ttk.Frame(comment_box, style="Panel.TFrame")
        comment_wrap.pack(fill="x", pady=(2, 0))
        self.comment = tk.Text(
            comment_wrap,
            height=3,
            wrap="word",
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
            padx=6,
            pady=4,
            undo=True,
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=TEXT,
        )
        comment_scroll = ttk.Scrollbar(comment_wrap, orient="vertical", command=self.comment.yview)
        self.comment.configure(yscrollcommand=comment_scroll.set)
        self.comment.pack(side="left", fill="x", expand=True)
        comment_scroll.pack(side="right", fill="y")
        self.comment.bind("<KeyRelease>", lambda _event: self.mark_dirty())
        self.comment.bind("<<Paste>>", lambda _event: self.root.after_idle(self.mark_dirty))
        self.comment.bind("<<Cut>>", lambda _event: self.root.after_idle(self.mark_dirty))
        _bind_wheel(details_inner, self.details_canvas)

        self.lyrics = self._text_tab(
            self.lyrics_tab, "Unsynced lyrics stored in the file")
        self.description = self._text_tab(
            self.desc_tab, "Description, synopsis, or long comment stored in the file")

        tag_actions = ttk.Frame(self.tags_tab, style="Panel.TFrame")
        tag_actions.pack(fill="x", padx=8, pady=(8, 0))
        ttk.Button(tag_actions, text="Add tag", command=self.add_tag).pack(side="left")
        ttk.Button(tag_actions, text="Remove tag", command=self.remove_tag).pack(side="left", padx=6)
        tags_wrap = ttk.Frame(self.tags_tab, style="Panel.TFrame")
        tags_wrap.pack(fill="both", expand=True, padx=8, pady=8)
        columns = ("group", "field", "stored", "value")
        self.tree = ttk.Treeview(
            tags_wrap, columns=columns, show="headings", selectmode="browse")
        self.tree.heading("group", text="Group", anchor="w")
        self.tree.heading("field", text="What it is", anchor="w")
        self.tree.heading("stored", text="Stored as", anchor="w")
        self.tree.heading("value", text="What is inside", anchor="w")
        widths = _tag_column_widths()
        for name, _default, minimum in TAG_COLUMNS:
            self.tree.column(
                name, width=widths[name], minwidth=minimum, stretch=False, anchor="w")
        self.tree.column("value", width=220,
                         minwidth=VALUE_COLUMN_MIN, stretch=False, anchor="w")
        self._fitting_value = False
        self._value_fit_pending = False
        self._value_fit_tries = 0
        yscroll = ttk.Scrollbar(
            tags_wrap, orient="vertical", command=self._scroll_tags)
        self.xscroll = ttk.Scrollbar(
            tags_wrap, orient="horizontal", command=self._scroll_tags_x)
        self.tree.configure(yscrollcommand=yscroll.set,
                            xscrollcommand=self._set_tag_xscroll)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.xscroll.grid(row=1, column=0, sticky="ew")
        tags_wrap.rowconfigure(0, weight=1)
        tags_wrap.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", self._edit_tag_value)
        self.tree.bind("<MouseWheel>", self._on_tag_wheel)
        self.tree.bind("<Shift-MouseWheel>", self._on_tag_wheel_x)
        self.tree.bind("<Button-6>", lambda _event: self._on_tag_wheel_x_step(-1))
        self.tree.bind("<Button-7>", lambda _event: self._on_tag_wheel_x_step(1))
        self.tree.bind("<Motion>", self._tag_cursor)
        self.tree.bind(
            "<Leave>", lambda _event: self.tree.configure(cursor=""))
        self.tree.bind("<ButtonPress-1>", self._tag_resize_start)
        self.tree.bind("<B1-Motion>", self._tag_resize_move)
        self.tree.bind("<ButtonRelease-1>", self._tag_resize_end)
        self.tree.bind("<Configure>", self._on_tag_tree_resize)
        self.tree.bind("<F2>", self._edit_selected_tag)
        self.tree.bind("<Return>", self._edit_selected_tag)
        self.tree.bind("<Delete>", lambda _event: self.remove_tag())
        self.tree.bind("<Motion>", self._tag_hover, add="+")
        self.tree.bind("<Leave>", lambda _event: self._hide_tag_tip(), add="+")
        self.tree.tag_configure("readonly", foreground=DIM)
        self.tree.tag_configure("changed", foreground=TEXT)
        self._tag_resize = None

    def _text_tab(self, parent, hint):
        wrap = ttk.Frame(parent, style="Panel.TFrame")
        wrap.pack(fill="both", expand=True, padx=10, pady=10)
        ttk.Label(wrap, text=hint, style="PanelDim.TLabel").pack(
            anchor="w", pady=(0, 6))
        body = ttk.Frame(wrap, style="Panel.TFrame")
        body.pack(fill="both", expand=True)
        text = tk.Text(
            body,
            wrap="word",
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Segoe UI", 10),
            padx=8,
            pady=8,
            undo=True,
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=TEXT,
        )
        scroll = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.bind("<KeyRelease>", lambda _event: self.mark_dirty())
        text.bind("<<Paste>>", lambda _event: self.root.after_idle(self.mark_dirty))
        text.bind("<<Cut>>", lambda _event: self.root.after_idle(self.mark_dirty))
        return text

    def _on_resize(self, event):
        if event.widget is not self.root:
            return
        size = (event.width, event.height)
        if size != self._window_size:
            self._window_size = size
            self._finish_tag_edit(True)
            self.root.after_idle(self._fit_value_column)
        wrap = max(160, event.width - 40)
        self.subtitle_label.configure(wraplength=wrap)
        self.path_label.configure(wraplength=wrap)
        self._fit_status()

    def _fill(self):
        inventory = self.inventory
        fields = self.fields
        title = fields.get("title") or inventory.path.stem
        artist = fields.get("artist") or "Unknown artist"
        album = fields.get("album") or "No album"
        facts = "  ·  ".join(
            part
            for part in (
                inventory.format,
                metadata.format_bitrate(inventory.bitrate),
                f"{inventory.sample_rate / 1000:g} kHz" if inventory.sample_rate else "",
                _channels(inventory.channels),
                metadata.format_duration(inventory.duration),
                metadata.format_size(inventory.size),
            )
            if part
        )
        self.title_label.configure(text=title)
        self.subtitle_label.configure(
            text=f"{artist}   ·   {album}   ·   {facts}")
        self.path_label.configure(text=str(inventory.path))
        lyrics_state = "Present" if fields.get("lyrics") else "None"
        description_state = "Present" if fields.get("description") else "None"
        self.file_facts.configure(
            text="\n".join(
                (
                    inventory.name,
                    f"{inventory.tag_count} tags",
                    f"Lyrics: {lyrics_state}",
                    f"Description: {description_state}",
                    metadata.format_size(inventory.size),
                )
            )
        )
        for name, entry in self.entries.items():
            entry.delete(0, "end")
            entry.insert(0, fields.get(name, ""))
        self._set_text(self.comment, fields.get("comment", ""))
        self._set_text(self.lyrics, fields.get("lyrics", ""))
        self._set_text(self.description, fields.get("description", ""))
        self._fill_tags()
        self._draw_cover()
        self._set_window_title()
        self.left_canvas.yview_moveto(0)
        self.details_canvas.yview_moveto(0)
        _bind_wheel(self.left_inner, self.left_canvas)
        self.clean_state = self._edit_state()
        self.dirty = False
        self._refresh_header()

    def _tag_preview(self, value):
        preview = value.replace("\n", " ").strip()
        return preview or "—"

    def _clean_fields(self):
        if not self.clean_state:
            return {}
        return dict(self.clean_state[0])

    def _clean_extras(self):
        if not self.clean_state:
            return {}
        return dict(self.clean_state[1])

    def _row_changed(self, key):
        if self.clean_state is None:
            return False
        tag = self._tag(key)
        if tag and tag.kind == "cover":
            cover = None if self.remove_cover or self.cover is None else self.cover.data
            return cover != self.clean_state[2]
        field = self._field_for_key(key)
        if field:
            return self._current_fields().get(field, "") != self._clean_fields().get(field, "")
        return self.extras.get(key, "") != self._clean_extras().get(key, "")

    def _tag_row_values(self, tag):
        label = tag.label
        if self._row_changed(tag.key):
            label = f"• {label}"
        return (tag.group, label, tag.key, self._tag_preview(self._tag_value(tag.key)))

    def _tag_row_style(self, tag):
        styles = []
        if not tag.editable:
            styles.append("readonly")
        if self._row_changed(tag.key):
            styles.append("changed")
        return tuple(styles)

    def _is_lyrics_tag(self, key):
        tag = self._tag(key)
        if not tag:
            return False
        if tag.kind == "lyrics" or self._field_for_key(key) == "lyrics":
            return True
        base = key.split(":")[0]
        return key in metadata.LYRICS_KEYS or base in metadata.LYRICS_KEYS

    def _clip_preview(self, text, font, limit):
        if font.measure(text) <= limit:
            return text
        ellipsis = "…"
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid].rstrip() + ellipsis) <= limit:
                low = mid
            else:
                high = mid - 1
        clipped = text[:low].rstrip()
        return (clipped + ellipsis) if clipped else ellipsis

    def _tag_value(self, key):
        tag = self._tag(key)
        if tag and tag.kind == "cover":
            cover = None if self.remove_cover else self.cover
            return metadata.cover_summary(cover)
        if not tag:
            return ""
        field = self._field_for_key(key)
        if field:
            return self._current_fields().get(field, tag.value)
        if key in self.extras:
            return self.extras[key]
        return tag.value

    def _display_tags(self):
        tags = list(self.inventory.tags)
        present = {self._field_for_key(tag.key) for tag in tags}
        fields = self._current_fields()
        for name, label, group in STANDARD_TAG_FIELDS:
            if name in present or not fields.get(name):
                continue
            key = metadata.field_storage_key(self.inventory.family, name)
            tags.append(
                metadata.Tag(
                    key=key,
                    label=label,
                    group=group,
                    value=fields[name],
                    kind="lyrics" if name == "lyrics" else (
                        "long" if name in {"comment", "description"} else "text"),
                    editable=True,
                    multiline=name in {"lyrics", "comment", "description"},
                )
            )
        known = {tag.key for tag in tags}
        for key, value in self.extras.items():
            if key in known:
                continue
            tags.append(
                metadata.Tag(
                    key=key,
                    label=metadata._label_for(key),
                    group=metadata._group_for(key, metadata._label_for(key)),
                    value=value,
                    editable=True,
                    multiline="\n" in value or len(value) > 120,
                )
            )
        if (self.cover or self.remove_cover) and not any(tag.kind == "cover" for tag in tags):
            tags.append(
                metadata.Tag(
                    key=metadata.cover_storage_key(self.inventory.family, self.inventory.path),
                    label="Cover",
                    group="Cover",
                    value=metadata.cover_summary(None if self.remove_cover else self.cover),
                    kind="cover",
                    editable=False,
                )
            )
        return tags

    def _fill_tags(self):
        self._finish_tag_edit(False)
        self.tree.delete(*self.tree.get_children())
        order = {"Identity": 0, "Release": 1, "Text": 2,
                 "Cover": 3, "Source": 4, "Technical": 5, "Other": 6}
        tags = sorted(self._display_tags(), key=lambda tag: (
            order.get(tag.group, 9), tag.label, tag.key))
        for tag in tags:
            self.tree.insert(
                "",
                "end",
                iid=tag.key,
                values=self._tag_row_values(tag),
                tags=self._tag_row_style(tag),
            )
        self._fit_value_column()

    def _refresh_tag_rows(self):
        if not hasattr(self, "tree"):
            return
        self._finish_tag_edit(True)
        if set(self.tree.get_children()) != {tag.key for tag in self._display_tags()}:
            self._fill_tags()
            return
        for key in self.tree.get_children():
            tag = self._tag(key)
            if not tag:
                continue
            self.tree.item(key, values=self._tag_row_values(tag), tags=self._tag_row_style(tag))
        self._fit_value_column()

    def _on_tab(self, _event=None):
        if self.tabs.select() == str(self.tags_tab):
            self._refresh_tag_rows()
        else:
            self._finish_tag_edit(True)

    def _set_text(self, widget, value):
        widget.delete("1.0", "end")
        if value:
            widget.insert("1.0", value)

    def _draw_cover(self):
        self.cover_canvas.delete("all")
        self.preview = None
        mid = COVER_SIZE // 2
        cover = None if self.remove_cover else self.cover
        if not cover:
            self.cover_canvas.create_text(
                mid, mid, text="No cover in this file", fill=DIM, font=("Segoe UI", 9))
            self.cover_meta.configure(
                text="This file has no embedded artwork.")
            return
        try:
            image = Image.open(BytesIO(cover.data))
            image.thumbnail((COVER_SIZE, COVER_SIZE))
            self.preview = ImageTk.PhotoImage(image)
        except Exception:
            self.cover_canvas.create_text(
                mid, mid, text="Cover could not be shown", fill=DIM, font=("Segoe UI", 9))
            self.cover_meta.configure(text=metadata.cover_summary(cover))
            return
        self.cover_canvas.create_image(mid, mid, image=self.preview)
        self.cover_meta.configure(
            text=f"{metadata.cover_summary(cover)}\nClick the image to view it larger.")

    def _current_fields(self):
        values = {name: entry.get() for name, entry in self.entries.items()}
        values["comment"] = self.comment.get("1.0", "end-1c")
        values["lyrics"] = self.lyrics.get("1.0", "end-1c")
        values["description"] = self.description.get("1.0", "end-1c")
        return values

    def _tag(self, key):
        found = next((tag for tag in self.inventory.tags if tag.key == key), None)
        if found:
            return found
        return next((tag for tag in self._display_tags() if tag.key == key), None)

    def _primary_key(self, prefix):
        return metadata._preferred_id3_key([tag.key for tag in self.inventory.tags], prefix)

    def _field_for_key(self, key):
        if key.startswith("SYLT"):
            return None
        if key.startswith("COMM"):
            primary = self._primary_key("COMM")
            return "comment" if primary in {None, key} else None
        if key.startswith("USLT"):
            primary = self._primary_key("USLT")
            return "lyrics" if primary in {None, key} else None
        for name, keys in FIELD_TO_KEYS.items():
            if key in keys or key.split(":")[0] in keys:
                return name
        for name, _label, _group in STANDARD_TAG_FIELDS:
            if key == metadata.field_storage_key(self.inventory.family, name):
                return name
        return None

    def _scroll_tags(self, *args):
        self._finish_tag_edit(True)
        self.tree.yview(*args)

    def _scroll_tags_x(self, *args):
        self._finish_tag_edit(True)
        self.tree.xview(*args)

    def _on_tag_wheel(self, event):
        self._finish_tag_edit(True)
        self.tree.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def _on_tag_wheel_x(self, event):
        self._finish_tag_edit(True)
        self.tree.xview_scroll(int(-event.delta / 120), "units")
        return "break"

    def _on_tag_wheel_x_step(self, step):
        self._finish_tag_edit(True)
        self.tree.xview_scroll(step, "units")
        return "break"

    def _set_tag_xscroll(self, first, last):
        if not hasattr(self, "xscroll"):
            return
        self.xscroll.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.xscroll.grid_remove()
        elif not self.xscroll.winfo_ismapped():
            self.xscroll.grid()

    def _on_tag_tree_resize(self, event):
        if event.widget is self.tree:
            self._fit_value_column()

    def _value_column_space(self):
        if not self.tree.winfo_ismapped():
            return None
        width = self.tree.winfo_width()
        if width <= 1:
            return None
        used = sum(int(self.tree.column(name, "width"))
                   for name, _default, _minimum in TAG_COLUMNS)
        return max(VALUE_COLUMN_MIN, width - used - 4)

    def _lyrics_agreed_width(self, other_widths):
        widths = sorted(other_widths, reverse=True)
        if len(widths) >= 2:
            second = widths[1]
        elif widths:
            second = widths[0]
        else:
            second = LYRICS_PREVIEW_WIDTH
        return max(LYRICS_PREVIEW_WIDTH, second)

    def _queue_value_fit(self):
        if self._value_fit_pending:
            return
        self._value_fit_pending = True
        self.root.after(40, self._run_queued_value_fit)

    def _run_queued_value_fit(self):
        self._value_fit_pending = False
        self._fit_value_column()

    def _fit_value_column(self):
        if not getattr(self, "tree", None) or self._fitting_value:
            return
        space = self._value_column_space()
        if space is None:
            if self.tree.winfo_exists() and self.tabs.select() == str(self.tags_tab) and self._value_fit_tries < 8:
                self._value_fit_tries += 1
                self._queue_value_fit()
            return
        self._value_fit_tries = 0
        self._fitting_value = True
        try:
            heading = tkfont.Font(font=("Segoe UI Semibold", 9))
            body = tkfont.Font(font=("Segoe UI", 9))
            rows = []
            other_widths = []
            for item in self.tree.get_children():
                text = self._tag_preview(self._tag_value(item))
                lyrics = self._is_lyrics_tag(item)
                rows.append((item, text, lyrics))
                if not lyrics:
                    other_widths.append(body.measure(text))
            available = max(20, space - 24)
            agreed = self._lyrics_agreed_width(other_widths)
            limit = available if available >= agreed else agreed
            content = heading.measure(self.tree.heading("value", "text")) + 24
            for item, text, lyrics in rows:
                shown = self._clip_preview(
                    text, body, limit) if lyrics else text
                values = list(self.tree.item(item, "values"))
                if len(values) > 3 and values[3] != shown:
                    values[3] = shown
                    self.tree.item(item, values=values)
                content = max(content, body.measure(shown) + 24)
            width = max(space, content)
            self.tree.column("value", minwidth=VALUE_COLUMN_MIN)
            self.tree.column("value", width=width,
                             minwidth=VALUE_COLUMN_MIN, stretch=False)
        finally:
            self._fitting_value = False

    def _tag_on_separator(self, event):
        return any(self.tree.identify_region(sample, event.y) == "separator" for sample in (event.x, event.x - 5, event.x + 5))

    def _tag_separator_column(self, event):
        for sample in (event.x, event.x - 5, event.x + 5):
            if self.tree.identify_region(sample, event.y) != "separator":
                continue
            column = self.tree.identify_column(sample)
            if column and column not in {"#0", "#4"}:
                return self.tree["columns"][int(column[1:]) - 1]
        return None

    def _tag_cursor(self, event):
        if self._tag_resize or self._tag_separator_column(event):
            self.tree.configure(cursor="sb_h_double_arrow")
        else:
            self.tree.configure(cursor="")

    def _tag_resize_start(self, event):
        column = self._tag_separator_column(event)
        if not column:
            self._tag_resize = None
            if self._tag_on_separator(event):
                return "break"
            return
        self._finish_tag_edit(True)
        self._tag_resize = (column, event.x, int(
            self.tree.column(column, "width")))
        return "break"

    def _tag_resize_move(self, event):
        if not self._tag_resize:
            return
        column, start_x, start_width = self._tag_resize
        minimum = int(self.tree.column(column, "minwidth"))
        self.tree.column(column, width=max(
            minimum, start_width + event.x - start_x))
        self._fit_value_column()
        return "break"

    def _tag_resize_end(self, _event):
        if self._tag_resize:
            self._save_tag_columns()
            self._fit_value_column()
        self._tag_resize = None

    def _fit_tag_column(self, column):
        heading = tkfont.Font(font=("Segoe UI Semibold", 9))
        body = tkfont.Font(font=("Segoe UI", 9))
        width = heading.measure(self.tree.heading(column, "text")) + 24
        index = list(self.tree["columns"]).index(column)
        for item in self.tree.get_children():
            width = max(width, body.measure(
                str(self.tree.item(item, "values")[index])) + 24)
        minimum = int(self.tree.column(column, "minwidth"))
        self.tree.column(column, width=max(minimum, width))
        self._save_tag_columns()
        self._fit_value_column()

    def _edit_tag_value(self, event):
        column = self._tag_separator_column(event)
        if column:
            self._fit_tag_column(column)
            return
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#4":
            return
        key = self.tree.identify_row(event.y)
        if not key:
            return
        self._finish_tag_edit(True)
        tag = self._tag(key)
        if not tag:
            return
        self.tree.selection_set(key)
        self.tree.focus(key)
        if not tag.editable:
            self._set_status(f"{tag.label} is read only.")
            return
        box = self.tree.bbox(key, "value")
        if not box:
            self.tree.see(key)
            box = self.tree.bbox(key, "value")
        if not box:
            return
        value = self._tag_value(key)
        x, y, width, height = box
        tree_width = max(self.tree.winfo_width(), 80)
        tree_height = max(self.tree.winfo_height(), height)
        if x < 0:
            width += x
            x = 0
        width = max(80, min(width, tree_width - x - 4))
        if tag.multiline or "\n" in value:
            lines = min(6, max(3, value.count("\n") + 1))
            editor = tk.Text(
                self.tree,
                wrap="word",
                bg=CARD,
                fg=TEXT,
                insertbackground=TEXT,
                relief="solid",
                bd=1,
                highlightthickness=1,
                highlightbackground=TEXT,
                highlightcolor=TEXT,
                font=("Segoe UI", 9),
                padx=4,
                pady=2,
                undo=True,
                height=lines,
            )
            editor.insert("1.0", value)
            editor.bind("<Control-Return>",
                        lambda _event: self._finish_tag_edit(True))
            editor.bind("<Escape>", self._cancel_tag_edit)
            place_height = min(max(height, lines * 18 + 10), max(height, tree_height - y - 2))
        else:
            editor = ttk.Entry(self.tree)
            editor.insert(0, value)
            editor.select_range(0, "end")
            editor.bind("<Return>", lambda _event: self._finish_tag_edit(True))
            editor.bind("<Escape>", self._cancel_tag_edit)
            place_height = height
        editor.place(x=x, y=y, width=max(width, 80), height=place_height)
        editor.focus_set()
        editor.bind("<FocusOut>", lambda _event: self.root.after_idle(
            lambda: self._finish_tag_edit(True)))
        self.tag_editor = editor
        self.tag_edit_key = key
        self.tag_edit_original = value

    def _editor_text(self):
        editor = self.tag_editor
        if isinstance(editor, tk.Text):
            return editor.get("1.0", "end-1c")
        return editor.get()

    def _finish_tag_edit(self, commit=True):
        editor = self.tag_editor
        if editor is None:
            return
        key = self.tag_edit_key
        original = self.tag_edit_original
        value = self._editor_text() if commit else original
        self.tag_editor = None
        self.tag_edit_key = None
        self.tag_edit_original = ""
        editor.destroy()
        if commit and key and value != original:
            self._apply_tag_value(key, value)

    def _apply_tag_value(self, key, value):
        field = self._field_for_key(key)
        if field in self.entries:
            self.entries[field].delete(0, "end")
            self.entries[field].insert(0, value)
        elif field == "comment":
            self._set_text(self.comment, value)
        elif field == "lyrics":
            self._set_text(self.lyrics, value)
        elif field == "description":
            self._set_text(self.description, value)
        else:
            self.extras[key] = value
        if self.tree.exists(key):
            current = list(self.tree.item(key, "values"))
            current[3] = self._tag_preview(value)
            self.tree.item(key, values=current)
            self._fit_value_column()
        self.mark_dirty()
        self._set_status("Tag updated. Save to write it into the file.")

    def _edit_state(self):
        cover = None if self.remove_cover or self.cover is None else self.cover.data
        return (
            tuple(sorted(self._current_fields().items())),
            tuple(sorted(self.extras.items())),
            cover,
        )

    def _audio_facts(self):
        inventory = self.inventory
        return "  ·  ".join(
            part
            for part in (
                inventory.format,
                metadata.format_bitrate(inventory.bitrate),
                f"{inventory.sample_rate / 1000:g} kHz" if inventory.sample_rate else "",
                _channels(inventory.channels),
                metadata.format_duration(inventory.duration),
                metadata.format_size(inventory.size),
            )
            if part
        )

    def _set_window_title(self):
        mark = "  ·  Unsaved" if self.dirty else ""
        self.root.title(f"Music Kit  ·  {self.inventory.name}{mark}")

    def _refresh_header(self):
        fields = self._current_fields()
        inventory = self.inventory
        title = fields.get("title") or inventory.path.stem
        artist = fields.get("artist") or "Unknown artist"
        album = fields.get("album") or "No album"
        self.title_label.configure(text=title)
        self.subtitle_label.configure(
            text=f"{artist}   ·   {album}   ·   {self._audio_facts()}")
        lyrics_state = "Present" if fields.get("lyrics") else "None"
        description_state = "Present" if fields.get("description") else "None"
        self.file_facts.configure(
            text="\n".join(
                (
                    inventory.name,
                    f"{len(self._display_tags())} tags",
                    f"Lyrics: {lyrics_state}",
                    f"Description: {description_state}",
                    metadata.format_size(inventory.size),
                )
            )
        )
        self._set_window_title()

    def mark_dirty(self):
        self.dirty = self.clean_state is not None and self._edit_state() != self.clean_state
        self._refresh_header()
        if self.tag_editor is None and self.tabs.select() == str(self.tags_tab):
            self._refresh_tag_rows()
        self._set_status()

    def _set_status(self, message=""):
        cover = "cover present" if self.cover and not self.remove_cover else "no cover"
        state = "Unsaved changes" if self.dirty else "Saved"
        tag_count = len(self._display_tags()) if hasattr(self, "tree") else self.inventory.tag_count
        self.status_full = message or f"{tag_count} tags  ·  {cover}  ·  {state}"
        self._fit_status()

    def _status_font(self):
        return tkfont.Font(font=("Segoe UI", 9))

    def _fit_status(self):
        if not hasattr(self, "status"):
            return
        self.footer.update_idletasks()
        reserved = 12
        for child in self.footer.winfo_children():
            if child is not self.status:
                reserved += child.winfo_width() + 6
        available = max(40, self.footer.winfo_width() - reserved)
        text = self.status_full
        font = self._status_font()
        if font.measure(text) > available:
            ellipsis = "…"
            while text and font.measure(text + ellipsis) > available:
                text = text[:-1]
            text = (text.rstrip() + ellipsis) if text else ellipsis
        self.status.configure(text=text)

    def _show_status_tip(self, _event=None):
        if not self.status_full or self.status.cget("text") == self.status_full:
            return
        self._hide_status_tip()
        tip = tk.Toplevel(self.root)
        tip.wm_overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.configure(bg=LINE)
        tk.Label(
            tip,
            text=self.status_full,
            bg=CARD,
            fg=TEXT,
            font=("Segoe UI", 9),
            wraplength=max(280, self.root.winfo_width() - 48),
            justify="left",
            padx=8,
            pady=5,
        ).pack(padx=1, pady=1)
        tip.update_idletasks()
        tip_w = tip.winfo_reqwidth()
        tip_h = tip.winfo_reqheight()
        root_x = self.root.winfo_rootx()
        root_y = self.root.winfo_rooty()
        root_w = self.root.winfo_width()
        x = min(self.status.winfo_rootx(), root_x + root_w - tip_w - 8)
        x = max(x, root_x + 8)
        y = max(root_y + 8, self.footer.winfo_rooty() - tip_h - 4)
        tip.geometry(f"+{x}+{y}")
        self.status_tip = tip

    def _hide_status_tip(self, _event=None):
        if self.status_tip is not None:
            self.status_tip.destroy()
            self.status_tip = None

    def _hide_tag_tip(self, _event=None):
        if self.tag_tip is not None:
            self.tag_tip.destroy()
            self.tag_tip = None

    def _tag_hover(self, event):
        if self.tag_editor is not None or self._tag_resize:
            return
        if self.tree.identify_region(event.x, event.y) != "cell" or self.tree.identify_column(event.x) != "#4":
            self._hide_tag_tip()
            return
        key = self.tree.identify_row(event.y)
        if not key:
            self._hide_tag_tip()
            return
        full = self._tag_preview(self._tag_value(key))
        shown = self.tree.item(key, "values")[3]
        if full == shown:
            self._hide_tag_tip()
            return
        if self.tag_tip is not None and getattr(self.tag_tip, "tip_key", None) == key:
            return
        self._hide_tag_tip()
        tip = tk.Toplevel(self.root)
        tip.wm_overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.configure(bg=LINE)
        tk.Label(
            tip,
            text=full,
            bg=CARD,
            fg=TEXT,
            font=("Segoe UI", 9),
            wraplength=max(280, self.root.winfo_width() - 48),
            justify="left",
            padx=8,
            pady=5,
        ).pack(padx=1, pady=1)
        tip.tip_key = key
        tip.update_idletasks()
        x = min(event.x_root + 12, self.root.winfo_rootx() + self.root.winfo_width() - tip.winfo_reqwidth() - 8)
        y = min(event.y_root + 16, self.root.winfo_rooty() + self.root.winfo_height() - tip.winfo_reqheight() - 8)
        tip.geometry(f"+{max(x, self.root.winfo_rootx() + 8)}+{max(y, self.root.winfo_rooty() + 8)}")
        self.tag_tip = tip

    def _edit_selected_tag(self, _event=None):
        key = self.tree.focus() or (self.tree.selection()[0] if self.tree.selection() else "")
        if not key:
            return "break"
        box = self.tree.bbox(key, "value")
        if not box:
            self.tree.see(key)
            box = self.tree.bbox(key, "value")
        if not box:
            return "break"
        x, y, width, height = box
        event = type("Event", (), {"x": x + 4, "y": y + height // 2})()
        self._edit_tag_value(event)
        return "break"

    def _cancel_tag_edit(self, _event=None):
        self._finish_tag_edit(False)
        return "break"

    def _close_cover_preview(self):
        window = self.cover_window
        if window is not None and window.winfo_exists():
            self._close_cover(window)

    def replace_cover(self):
        settings.center_dialog("Choose a cover image", self.root.winfo_id())
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose a cover image", filetypes=metadata.IMAGE_TYPES)
        if not path:
            return
        try:
            self.cover = metadata.replace_cover(path)
            self.remove_cover = False
        except Exception as error:
            messagebox.showerror(
                "Cover", f"Could not read that image.\n{error}")
            return
        self._draw_cover()
        self._close_cover_preview()
        self.mark_dirty()

    def extract_cover(self):
        cover = None if self.remove_cover else self.cover
        if not cover:
            messagebox.showinfo("Cover", "This file has no cover to extract.")
            return
        self._save_cover_image(cover)

    def clear_cover(self):
        if not self.cover and not self.remove_cover:
            return
        self.remove_cover = True
        self._draw_cover()
        self._close_cover_preview()
        self.mark_dirty()

    def open_cover(self):
        cover = None if self.remove_cover else self.cover
        if not cover:
            return
        if self.cover_window is not None and self.cover_window.winfo_exists():
            self.cover_window.lift()
            self.cover_window.focus_set()
            return
        window = tk.Toplevel(self.root)
        window.withdraw()
        window.title("Cover")
        window.configure(bg=BG)
        try:
            image = Image.open(BytesIO(cover.data))
            image.thumbnail((640, 640))
            self.full_preview = ImageTk.PhotoImage(image)
        except Exception as error:
            window.destroy()
            messagebox.showerror("Cover", f"Could not show that image.\n{error}")
            return
        preview = tk.Label(window, image=self.full_preview,
                           bg=BG, cursor="hand2")
        preview.pack(padx=12, pady=12)
        preview.bind(
            "<Button-3>", lambda event: self._cover_menu(event, cover, window))
        ttk.Label(window, text=metadata.cover_summary(
            cover), style="Dim.TLabel").pack(pady=(0, 10))
        window.update_idletasks()
        width = max(window.winfo_reqwidth(), 1)
        height = max(window.winfo_reqheight(), 1)
        _width, _height, x, y = _resolve_place(
            COVER_KEY,
            width,
            height,
            restore_size=False,
            anchor=self.root.winfo_id(),
        )
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.bind("<Escape>", lambda _event: self._close_cover(window))
        window.protocol("WM_DELETE_WINDOW", lambda: self._close_cover(window))
        self.cover_window = window
        window.deiconify()

    def _close_cover(self, window):
        if window.winfo_exists():
            _save_tk_window(COVER_KEY, window)
            window.destroy()
        if self.cover_window is window:
            self.cover_window = None

    def _cover_menu(self, event, cover, window):
        menu = tk.Menu(window, tearoff=0, bg=PANEL, fg=TEXT,
                       activebackground=SELECT, activeforeground=TEXT)
        menu.add_command(label="Save image",
                         command=lambda: self._save_cover_image(cover))
        menu.add_command(label="Copy image",
                         command=lambda: self._copy_cover_image(cover))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _save_cover_image(self, cover):
        extension = ".png" if cover.mime == "image/png" else ".jpg"
        settings.center_dialog("Save cover image", self.root.winfo_id())
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save cover image",
            defaultextension=extension,
            initialfile=f"{self.inventory.path.stem} cover{extension}",
            filetypes=metadata.IMAGE_TYPES,
        )
        if not path:
            return
        try:
            Path(path).write_bytes(cover.data)
        except OSError as error:
            messagebox.showerror("Cover", f"Could not save that image.\n{error}")
            return
        self._set_status(f"Cover saved to {path}")

    def _copy_cover_image(self, cover):
        try:
            _copy_image_windows(Image.open(BytesIO(cover.data)))
        except Exception as error:
            messagebox.showerror(
                "Cover", f"Could not copy that image.\n{error}")
            return
        self._set_status("Cover copied to the clipboard.")

    def add_tag(self):
        self._finish_tag_edit(True)
        dialog = tk.Toplevel(self.root)
        dialog.title("Add tag")
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        ttk.Label(dialog, text="Name", style="Dim.TLabel").pack(anchor="w", padx=12, pady=(12, 2))
        name_entry = ttk.Entry(dialog, width=36)
        name_entry.pack(padx=12)
        ttk.Label(dialog, text="Value", style="Dim.TLabel").pack(anchor="w", padx=12, pady=(8, 2))
        value_entry = ttk.Entry(dialog, width=36)
        value_entry.pack(padx=12)
        buttons = ttk.Frame(dialog)
        buttons.pack(fill="x", padx=12, pady=12)

        def close_dialog():
            dialog.destroy()

        def accept():
            try:
                key = metadata.custom_tag_key(self.inventory.family, name_entry.get())
            except ValueError as error:
                messagebox.showerror("Add tag", str(error), parent=dialog)
                return
            value = value_entry.get()
            if not value.strip():
                messagebox.showerror("Add tag", "Enter a tag value.", parent=dialog)
                return
            existing = {tag.key for tag in self._display_tags()}
            if key in existing and self._tag_value(key):
                messagebox.showerror("Add tag", "That tag is already in this file.", parent=dialog)
                return
            self.extras[key] = value
            close_dialog()
            self.mark_dirty()
            self._set_status("Tag added. Save to write it into the file.")

        ttk.Button(buttons, text="Cancel", command=close_dialog).pack(side="right")
        ttk.Button(buttons, text="Add", command=accept).pack(side="right", padx=6)
        dialog.bind("<Return>", lambda _event: accept())
        dialog.bind("<Escape>", lambda _event: close_dialog())
        dialog.update_idletasks()
        width = dialog.winfo_reqwidth()
        height = dialog.winfo_reqheight()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - width) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - height) // 2)
        dialog.geometry(f"+{x}+{y}")
        name_entry.focus_set()
        dialog.grab_set()

    def remove_tag(self):
        self._finish_tag_edit(True)
        selected = self.tree.selection()
        key = selected[0] if selected else self.tree.focus()
        if not key:
            self._set_status("Select a tag to remove.")
            return
        tag = self._tag(key)
        if not tag:
            return
        if tag.kind == "cover":
            self.clear_cover()
            return
        if not tag.editable:
            self._set_status(f"{tag.label} is read only.")
            return
        if not messagebox.askyesno("Remove tag", f"Remove {tag.label} from this file?"):
            return
        field = self._field_for_key(key)
        if field in self.entries:
            self.entries[field].delete(0, "end")
        elif field == "comment":
            self._set_text(self.comment, "")
        elif field == "lyrics":
            self._set_text(self.lyrics, "")
        elif field == "description":
            self._set_text(self.description, "")
        elif key in self.inventory.extras or any(item.key == key for item in self.inventory.tags):
            self.extras[key] = ""
        else:
            self.extras.pop(key, None)
        self.mark_dirty()
        self._set_status("Tag removed. Save to write it into the file.")

    def revert(self):
        if self.dirty and not messagebox.askyesno("Revert", "Discard unsaved changes and reload the file?"):
            return
        self.inventory = metadata.load_file(self.inventory.path)
        self.fields = dict(self.inventory.fields)
        self.extras = dict(self.inventory.extras)
        self.cover = self.inventory.cover
        self.remove_cover = False
        self._close_cover_preview()
        self._fill()
        self._set_status("Reloaded from the file.")

    def save(self):
        self._finish_tag_edit(True)
        fields = self._current_fields()
        try:
            saved = metadata.save_file(
                self.inventory,
                fields,
                self.extras,
                None if self.remove_cover else self.cover,
                remove_cover=self.remove_cover,
            )
        except Exception as error:
            messagebox.showerror("Save failed", str(error))
            return
        self.inventory = saved
        self.fields = dict(saved.fields)
        self.extras = dict(saved.extras)
        self.cover = saved.cover
        self.remove_cover = False
        self.result = "saved"
        self._close_cover_preview()
        self._fill()
        self._set_status("Saved to the file.")

    def close(self):
        self._finish_tag_edit(True)
        if self.dirty and not messagebox.askyesno("Unsaved changes", "Close without saving?"):
            return
        self._save_window()
        self._hide_status_tip()
        self._hide_tag_tip()
        if self.cover_window is not None and self.cover_window.winfo_exists():
            self.cover_window.destroy()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
        return self.result


class BatchEditor:
    def __init__(self, inventories: list[metadata.Inventory], anchor=None):
        self.inventories = inventories
        self.anchor = anchor
        self.cover = None
        self.remove_cover = False
        self.result = "closed"
        self.apply = {}
        self.entries = {}

        _dpi()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(f"Music Kit  ·  {len(inventories)} songs")
        self.root.configure(bg=BG)
        self.root.minsize(680, 520)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-s>", lambda _event: self.save())
        self._style()
        self._build()
        width, height, x, y = _resolve_place(
            "batch_window", 760, 640, min_width=680, min_height=520, anchor=anchor or settings.terminal_window())
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.deiconify()

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, fieldbackground=CARD, bordercolor=LINE)
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 9))
        style.configure("Dim.TLabel", background=BG, foreground=DIM, font=("Segoe UI", 9))
        style.configure("Panel.TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI", 9))
        style.configure("PanelDim.TLabel", background=PANEL, foreground=DIM, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 14))
        style.configure("TEntry", fieldbackground=CARD, foreground=TEXT, insertcolor=TEXT, padding=4)
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", PANEL)], foreground=[("active", TEXT)])
        style.configure("TButton", background=BUTTON, foreground=TEXT, font=("Segoe UI", 9), padding=(10, 4))
        style.map("TButton", background=[("active", LINE), ("pressed", SELECT)])

    def _shared(self, name):
        values = {inventory.fields.get(name, "") for inventory in self.inventories}
        return values.pop() if len(values) == 1 else ""

    def _build(self):
        footer = ttk.Frame(self.root)
        footer.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        ttk.Button(footer, text="Close", command=self.close).pack(side="right")
        ttk.Button(footer, text="Save", command=self.save).pack(side="right", padx=6)
        self.status = ttk.Label(footer, text="Check a field to write it to every selected song.", style="Dim.TLabel")
        self.status.pack(side="left")

        header = ttk.Frame(self.root)
        header.pack(fill="x", padx=12, pady=(10, 8))
        ttk.Label(header, text="Edit several songs", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Only checked fields are written. A blank checked field clears that value.",
            style="Dim.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        files = tk.Frame(body, bg=PANEL, highlightbackground=LINE, highlightthickness=1, width=220)
        files.pack(side="left", fill="y", padx=(0, 10))
        files.pack_propagate(False)
        ttk.Label(files, text="Songs", style="Panel.TLabel").pack(anchor="w", padx=10, pady=(10, 6))
        listing = tk.Listbox(
            files, bg=CARD, fg=TEXT, selectbackground=SELECT, relief="flat",
            highlightthickness=0, font=("Segoe UI", 9), activestyle="none")
        listing.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        for inventory in self.inventories:
            listing.insert("end", inventory.name)

        form_wrap, _canvas, form = _scroll_area(body, PANEL)
        form_wrap.pack(side="left", fill="both", expand=True)
        for name in DETAIL_FIELDS:
            row = ttk.Frame(form, style="Panel.TFrame")
            row.pack(fill="x", padx=10, pady=4)
            chosen = tk.BooleanVar(value=False)
            self.apply[name] = chosen
            ttk.Checkbutton(row, text=metadata.FIELD_LABELS[name], variable=chosen, style="TCheckbutton").pack(anchor="w")
            entry = ttk.Entry(row)
            entry.insert(0, self._shared(name))
            entry.pack(fill="x", pady=(2, 0))
            self.entries[name] = entry
        for name, label in (("lyrics", "Lyrics"), ("description", "Description")):
            row = ttk.Frame(form, style="Panel.TFrame")
            row.pack(fill="both", expand=True, padx=10, pady=4)
            chosen = tk.BooleanVar(value=False)
            self.apply[name] = chosen
            ttk.Checkbutton(row, text=label, variable=chosen, style="TCheckbutton").pack(anchor="w")
            text = tk.Text(
                row, height=5, wrap="word", bg=CARD, fg=TEXT, insertbackground=TEXT,
                relief="flat", font=("Segoe UI", 9), padx=6, pady=4,
                highlightthickness=1, highlightbackground=LINE, highlightcolor=TEXT)
            shared = self._shared(name)
            if shared:
                text.insert("1.0", shared)
            text.pack(fill="x", pady=(2, 0))
            self.entries[name] = text
        cover_row = ttk.Frame(form, style="Panel.TFrame")
        cover_row.pack(fill="x", padx=10, pady=(8, 12))
        ttk.Label(cover_row, text="Cover", style="PanelDim.TLabel").pack(anchor="w")
        ttk.Button(cover_row, text="Replace cover on all", command=self.replace_cover).pack(fill="x", pady=2)
        ttk.Button(cover_row, text="Remove cover from all", command=self.clear_cover).pack(fill="x", pady=2)
        self.cover_label = ttk.Label(cover_row, text="Cover stays as it is on each song.", style="PanelDim.TLabel")
        self.cover_label.pack(anchor="w", pady=(4, 0))
        _bind_wheel(form, _canvas)

    def replace_cover(self):
        settings.center_dialog("Choose a cover image", self.root.winfo_id())
        path = filedialog.askopenfilename(parent=self.root, title="Choose a cover image", filetypes=metadata.IMAGE_TYPES)
        if not path:
            return
        try:
            self.cover = metadata.replace_cover(path)
            self.remove_cover = False
        except Exception as error:
            messagebox.showerror("Cover", f"Could not read that image.\n{error}")
            return
        self.cover_label.configure(text=f"New cover: {metadata.cover_summary(self.cover)}")

    def clear_cover(self):
        self.cover = None
        self.remove_cover = True
        self.cover_label.configure(text="Cover will be removed from every selected song.")

    def _value(self, name):
        widget = self.entries[name]
        if isinstance(widget, tk.Text):
            return widget.get("1.0", "end-1c")
        return widget.get()

    def save(self):
        updates = {name: self._value(name) for name, chosen in self.apply.items() if chosen.get()}
        if not updates and not self.remove_cover and self.cover is None:
            self.status.configure(text="Check at least one field, or choose a cover change.")
            return
        if not messagebox.askyesno("Save", f"Write these changes to {len(self.inventories)} songs?"):
            return
        failed = []
        for inventory in self.inventories:
            try:
                metadata.apply_shared_fields(
                    inventory.path,
                    updates,
                    self.cover,
                    replace_cover=self.cover is not None and not self.remove_cover,
                    remove_cover=self.remove_cover,
                )
            except Exception as error:
                failed.append(f"{inventory.name}: {error}")
        if failed:
            messagebox.showerror("Save failed", "\n".join(failed))
            self.status.configure(text=f"Saved with {len(failed)} failures.")
            return
        self.result = "saved"
        self.status.configure(text="Saved to the selected songs.")
        _save_tk_window("batch_window", self.root)
        self.root.destroy()

    def close(self):
        _save_tk_window("batch_window", self.root)
        self.root.destroy()

    def run(self):
        self.root.mainloop()
        return self.result


def open_editor(inventory: metadata.Inventory, anchor=None) -> str:
    return Editor(inventory, anchor).run()


def open_batch_editor(inventories: list[metadata.Inventory], anchor=None) -> str:
    return BatchEditor(inventories, anchor).run()
