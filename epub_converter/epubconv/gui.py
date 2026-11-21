"""Tkinter GUI: a list of files, per-book properties, options, one big Convert button."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

try:  # drag & drop is optional: the app works without it
    from tkinterdnd2 import DND_FILES, TkinterDnD

    HAS_DND = True
except Exception:  # pragma: no cover
    HAS_DND = False

from . import __version__
from .convert import EXT_FORMAT, FORMAT_NAMES, SUPPORTED_EXTENSIONS, convert_file
from .model import ConvertError, Meta, Options

APP_NAME = "EPUB Конвертер"

LANGUAGES = [
    "Авто", "ru — Русский", "en — English", "uk — Українська", "be — Беларуская", "de — Deutsch",
    "fr — Français", "es — Español", "it — Italiano", "pl — Polski", "cs — Čeština", "pt — Português",
    "tr — Türkçe", "zh — 中文", "ja — 日本語",
]
IMAGE_SIZES = {
    "480 × 800 — маленькие экраны (Xteink X4)": (480, 800),
    "800 × 1200 — универсально": (800, 1200),
    "1264 × 1680 — большие экраны": (1264, 1680),
    "Не уменьшать": None,
}
ENCODINGS = {
    "Авто": None,
    "UTF-8": "utf-8",
    "Windows-1251 (кириллица)": "cp1251",
    "KOI8-R": "koi8-r",
    "CP866 (DOS)": "cp866",
    "UTF-16": "utf-16",
    "Windows-1252 (Европа)": "cp1252",
}
FILE_TYPES = [
    ("Документы", " ".join(f"*{e}" for e in SUPPORTED_EXTENSIONS)),
    ("Все файлы", "*.*"),
]
IMAGE_TYPES = [("Картинки", "*.jpg *.jpeg *.png *.gif *.bmp *.webp"), ("Все файлы", "*.*")]


def resource_path(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def settings_path() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "EpubConverter" / "settings.json"


def reveal(path: Path) -> None:
    try:
        if path.is_file():
            subprocess.Popen(["explorer", f"/select,{path}"])
        else:
            os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception:
        pass


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} КБ"
    return f"{n / 1024 / 1024:.1f} МБ"


@dataclass
class Item:
    path: Path
    title: str = ""
    author: str = ""
    lang: str = ""
    cover: str = ""
    result: Path | None = None
    message: str = ""  # full status text (the list column may cut it)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.items: dict[str, Item] = {}
        self.queue: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.cancel = threading.Event()
        self.running = False
        self.loading = False  # True while the property fields are being filled programmatically
        self.last_out: Path | None = None
        self.settings = self.load_settings()

        root.title(f"{APP_NAME} {__version__}")
        root.minsize(820, 640)
        size = str(self.settings.get("geometry", "940x720")).split("+")[0]  # remember the size, not the position
        try:
            root.geometry(size)
        except tk.TclError:
            root.geometry("940x720")
        try:
            root.iconbitmap(str(resource_path("assets/app.ico")))
        except Exception:
            pass
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Big.TButton", padding=(18, 8), font=("Segoe UI", 10, "bold"))

        self.build()
        self.load_options()
        self.update_properties()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self.poll)

    # ------------------------------------------------------------------ UI
    def build(self) -> None:
        root = self.root
        outer = ttk.Frame(root, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # toolbar
        bar = ttk.Frame(outer)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.btn_add = ttk.Button(bar, text="Добавить файлы…", command=self.add_files)
        self.btn_folder = ttk.Button(bar, text="Добавить папку…", command=self.add_folder)
        self.btn_remove = ttk.Button(bar, text="Убрать", command=self.remove_selected)
        self.btn_clear = ttk.Button(bar, text="Очистить список", command=self.clear)
        for b in (self.btn_add, self.btn_folder, self.btn_remove, self.btn_clear):
            b.pack(side="left", padx=(0, 6))

        # file list
        box = ttk.Frame(outer)
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        cols = ("name", "fmt", "size", "status")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="extended", height=8)
        for c, text, w, anchor in (
            ("name", "Файл", 380, "w"), ("fmt", "Формат", 90, "w"), ("size", "Размер", 80, "e"),
            ("status", "Состояние", 280, "w"),
        ):
            self.tree.heading(c, text=text, anchor="w")
            self.tree.column(c, width=w, anchor=anchor, stretch=(c in ("name", "status")))
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.tag_configure("ok", foreground="#1a7f37")
        self.tree.tag_configure("err", foreground="#c62828")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.update_properties())
        self.tree.bind("<Delete>", lambda _e: self.remove_selected())
        self.tree.bind("<Double-1>", self.on_double_click)
        self.hint = tk.Label(  # tk.Label, not ttk: it must match the white list background
            box,
            text="Перетащите сюда файлы\nили нажмите «Добавить файлы…»\n\n"
            "TXT · FB2 · DOCX · HTML · Markdown · PDF · RTF · ODT · ZIP",
            justify="center", fg="#808080", bg="white", font=("Segoe UI", 10),
        )
        self.hint.place(relx=0.5, rely=0.5, anchor="center")

        # properties + options
        mid = ttk.Frame(outer)
        mid.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        mid.columnconfigure(0, weight=3)
        mid.columnconfigure(1, weight=2)

        props = ttk.LabelFrame(mid, text=" Свойства выбранной книги ", padding=10)
        props.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        props.columnconfigure(1, weight=1)
        self.title_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.lang_var = tk.StringVar(value=LANGUAGES[0])
        self.cover_var = tk.StringVar()
        self.prop_widgets: list = []

        def row(r: int, label: str, widget) -> None:
            ttk.Label(props, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 8))
            widget.grid(row=r, column=1, sticky="ew", pady=3)
            self.prop_widgets.append(widget)

        row(0, "Название:", ttk.Entry(props, textvariable=self.title_var))
        row(1, "Автор:", ttk.Entry(props, textvariable=self.author_var))
        self.lang_box = ttk.Combobox(props, textvariable=self.lang_var, values=LANGUAGES, state="readonly")
        row(2, "Язык:", self.lang_box)
        cover_row = ttk.Frame(props)
        cover_row.columnconfigure(0, weight=1)
        self.cover_entry = ttk.Entry(cover_row, textvariable=self.cover_var)
        self.cover_entry.grid(row=0, column=0, sticky="ew")
        self.btn_cover = ttk.Button(cover_row, text="Выбрать…", width=10, command=self.choose_cover)
        self.btn_cover.grid(row=0, column=1, padx=(6, 0))
        self.btn_cover_clear = ttk.Button(cover_row, text="✕", width=3, command=lambda: self.cover_var.set(""))
        self.btn_cover_clear.grid(row=0, column=2, padx=(4, 0))
        row(3, "Обложка:", cover_row)
        self.prop_note = ttk.Label(props, text="", foreground="#808080", wraplength=430, justify="left")
        self.prop_note.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        for v in (self.title_var, self.author_var, self.lang_var, self.cover_var):
            v.trace_add("write", lambda *_: self.on_property_change())

        opts = ttk.LabelFrame(mid, text=" Параметры ", padding=10)
        opts.grid(row=0, column=1, sticky="nsew")
        opts.columnconfigure(1, weight=1)
        self.split_var = tk.BooleanVar(value=True)
        self.images_var = tk.BooleanVar(value=True)
        self.size_var = tk.StringVar(value=list(IMAGE_SIZES)[1])
        self.enc_var = tk.StringVar(value="Авто")
        ttk.Checkbutton(opts, text="Делить на главы", variable=self.split_var).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Checkbutton(opts, text="Сохранять картинки", variable=self.images_var,
                        command=self.sync_options).grid(row=1, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Label(opts, text="Размер картинок:").grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.size_box = ttk.Combobox(opts, textvariable=self.size_var, values=list(IMAGE_SIZES), state="readonly")
        self.size_box.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 4))
        ttk.Label(opts, text="Кодировка текста:").grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Combobox(opts, textvariable=self.enc_var, values=list(ENCODINGS), state="readonly").grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(2, 0))

        # output
        out = ttk.LabelFrame(outer, text=" Куда сохранить ", padding=10)
        out.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        out.columnconfigure(2, weight=1)
        self.out_mode = tk.StringVar(value="source")
        self.out_dir = tk.StringVar()
        ttk.Radiobutton(out, text="Рядом с исходным файлом", variable=self.out_mode, value="source",
                        command=self.sync_options).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Radiobutton(out, text="В папку:", variable=self.out_mode, value="folder",
                        command=self.sync_options).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.out_entry = ttk.Entry(out, textvariable=self.out_dir)
        self.out_entry.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(6, 6), pady=(4, 0))
        self.btn_out = ttk.Button(out, text="Обзор…", command=self.choose_out_dir)
        self.btn_out.grid(row=1, column=3, pady=(4, 0))

        # run
        run = ttk.Frame(outer)
        run.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        run.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(run, mode="determinate", maximum=100)
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.btn_open = ttk.Button(run, text="Открыть папку", command=self.open_out, state="disabled")
        self.btn_open.grid(row=0, column=1, padx=(0, 8))
        self.btn_run = ttk.Button(run, text="Конвертировать", style="Big.TButton", command=self.on_run_click)
        self.btn_run.grid(row=0, column=2)
        self.summary = ttk.Label(outer, text="Добавьте файлы, затем нажмите «Конвертировать».", foreground="#555555")
        self.summary.grid(row=5, column=0, sticky="w", pady=(6, 0))

        if HAS_DND:
            for w in (self.root, self.tree, self.hint):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    pass

    # ----------------------------------------------------------- settings
    def load_settings(self) -> dict:
        try:
            return json.loads(settings_path().read_text(encoding="utf-8"))
        except Exception:
            return {}

    def load_options(self) -> None:
        s = self.settings
        self.out_mode.set(s.get("out_mode", "source"))
        self.out_dir.set(s.get("out_dir", ""))
        self.split_var.set(s.get("split", True))
        self.images_var.set(s.get("images", True))
        if s.get("image_size") in IMAGE_SIZES:
            self.size_var.set(s["image_size"])
        if s.get("encoding") in ENCODINGS:
            self.enc_var.set(s["encoding"])
        self.sync_options()

    def save_settings(self) -> None:
        data = {
            "out_mode": self.out_mode.get(), "out_dir": self.out_dir.get(), "split": self.split_var.get(),
            "images": self.images_var.get(), "image_size": self.size_var.get(), "encoding": self.enc_var.get(),
            "geometry": self.root.geometry(), "last_dir": self.settings.get("last_dir", ""),
        }
        try:
            p = settings_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def on_close(self) -> None:
        if self.running and not messagebox.askyesno(APP_NAME, "Конвертация ещё идёт. Закрыть программу?"):
            return
        self.cancel.set()
        self.save_settings()
        self.root.destroy()

    def sync_options(self) -> None:
        self.out_entry.configure(state="normal" if self.out_mode.get() == "folder" else "disabled")
        self.btn_out.configure(state="normal" if self.out_mode.get() == "folder" else "disabled")
        self.size_box.configure(state="readonly" if self.images_var.get() else "disabled")

    # ------------------------------------------------------------ file list
    def initial_dir(self) -> str | None:
        d = self.settings.get("last_dir")
        return d if d and Path(d).is_dir() else None

    def remember_dir(self, path: str) -> None:
        self.settings["last_dir"] = str(Path(path) if Path(path).is_dir() else Path(path).parent)

    def add_files(self) -> None:
        names = filedialog.askopenfilenames(parent=self.root, title="Выберите файлы", filetypes=FILE_TYPES,
                                            initialdir=self.initial_dir())
        if names:
            self.remember_dir(names[0])
            self.add_paths(names)

    def add_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.root, title="Выберите папку с книгами", initialdir=self.initial_dir())
        if d:
            self.remember_dir(d)
            self.add_paths([d])

    def on_drop(self, event) -> None:
        if not self.running:
            self.add_paths(self.root.tk.splitlist(event.data))

    def add_paths(self, paths) -> None:
        if self.running:
            return
        found: list[Path] = []
        skipped = 0
        for raw in paths:
            p = Path(raw)
            if p.is_dir():
                for sub, _dirs, files in os.walk(p):
                    for f in sorted(files):
                        fp = Path(sub) / f
                        if fp.suffix.lower() in SUPPORTED_EXTENSIONS:
                            found.append(fp)
            elif p.is_file():
                found.append(p)
        known = {i.path for i in self.items.values()}
        for p in found:
            if p in known:
                skipped += 1
                continue
            known.add(p)
            fmt = FORMAT_NAMES.get(EXT_FORMAT.get(p.suffix.lower(), "txt"), "Текст")
            try:
                size = human_size(p.stat().st_size)
            except OSError:
                size = ""
            iid = self.tree.insert("", "end", values=(p.name, fmt, size, "Ожидает"))
            self.items[iid] = Item(p)
        self.refresh_hint()
        if found:
            self.summary.configure(text=f"В списке файлов: {len(self.items)}")
        elif not skipped:
            self.summary.configure(text="В выбранном месте не нашлось поддерживаемых файлов")

    def remove_selected(self) -> None:
        if self.running:
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.items.pop(iid, None)
        self.refresh_hint()
        self.update_properties()

    def clear(self) -> None:
        if self.running:
            return
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        self.refresh_hint()
        self.update_properties()
        self.summary.configure(text="Список пуст")

    def refresh_hint(self) -> None:
        if self.items:
            self.hint.place_forget()
        else:
            self.hint.place(relx=0.5, rely=0.5, anchor="center")

    def on_double_click(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        item = self.items.get(iid)
        if item and item.result:
            reveal(item.result)

    # ------------------------------------------------------------ properties
    def selected_item(self) -> Item | None:
        sel = self.tree.selection()
        return self.items.get(sel[0]) if len(sel) == 1 else None

    def update_properties(self) -> None:
        item = self.selected_item()
        if item is not None and item.message and not self.running:
            self.summary.configure(text=item.message)  # the list cell may cut long errors
        self.loading = True
        try:
            if item is None:
                for v in (self.title_var, self.author_var, self.cover_var):
                    v.set("")
                self.lang_var.set(LANGUAGES[0])
            else:
                self.title_var.set(item.title)
                self.author_var.set(item.author)
                self.cover_var.set(item.cover)
                self.lang_var.set(next((l for l in LANGUAGES if l.split(" ")[0] == item.lang), LANGUAGES[0]))
        finally:
            self.loading = False
        state = "normal" if item is not None and not self.running else "disabled"
        for w in self.prop_widgets:
            if isinstance(w, ttk.Combobox):
                w.configure(state="readonly" if state == "normal" else "disabled")
            elif isinstance(w, ttk.Frame):
                self.cover_entry.configure(state=state)
                self.btn_cover.configure(state=state)
                self.btn_cover_clear.configure(state=state)
            else:
                w.configure(state=state)
        n = len(self.tree.selection())
        if item is not None:
            self.prop_note.configure(
                text="Пустые поля заполняются сами: название и автор — из файла или из его имени, язык — по тексту.")
        elif n > 1:
            self.prop_note.configure(text=f"Выбрано книг: {n}. Свойства редактируются по одной.")
        else:
            self.prop_note.configure(text="Выберите книгу в списке, чтобы задать название, автора или обложку.")

    def on_property_change(self) -> None:
        if self.loading:
            return
        item = self.selected_item()
        if item is None:
            return
        item.title = self.title_var.get().strip()
        item.author = self.author_var.get().strip()
        item.cover = self.cover_var.get().strip()
        code = self.lang_var.get().split(" ")[0]
        item.lang = "" if code == LANGUAGES[0] else code

    def choose_cover(self) -> None:
        f = filedialog.askopenfilename(parent=self.root, title="Выберите обложку", filetypes=IMAGE_TYPES,
                                       initialdir=self.initial_dir())
        if f:
            self.cover_var.set(f)

    def choose_out_dir(self) -> None:
        d = filedialog.askdirectory(parent=self.root, title="Папка для готовых книг", initialdir=self.out_dir.get() or None)
        if d:
            self.out_dir.set(d)

    # ------------------------------------------------------------ conversion
    def options(self) -> Options:
        return Options(
            split_chapters=self.split_var.get(),
            keep_images=self.images_var.get(),
            image_limit=IMAGE_SIZES.get(self.size_var.get()),
            encoding=ENCODINGS.get(self.enc_var.get()),
        )

    def on_run_click(self) -> None:
        if self.running:
            self.cancel.set()
            self.btn_run.configure(state="disabled", text="Останавливаю…")
        else:
            self.start()

    def start(self) -> None:
        if self.running:
            return
        if not self.items:
            messagebox.showinfo(APP_NAME, "Сначала добавьте файлы.")
            return
        out_dir = None
        if self.out_mode.get() == "folder":
            out_dir = self.out_dir.get().strip()
            if not out_dir:
                messagebox.showinfo(APP_NAME, "Выберите папку для сохранения.")
                return
        jobs = [(iid, item) for iid, item in self.items.items()]
        for iid, item in jobs:
            item.result = None
            item.message = ""
            self.tree.item(iid, tags=())
            self.tree.set(iid, "status", "В очереди")
        options = self.options()
        self.cancel.clear()
        self.set_running(True)
        self.progress.configure(value=0)
        self.thread = threading.Thread(target=self.worker, args=(jobs, options, out_dir), daemon=True)
        self.thread.start()

    def set_running(self, running: bool) -> None:
        self.running = running
        state = "disabled" if running else "normal"
        for b in (self.btn_add, self.btn_folder, self.btn_remove, self.btn_clear):
            b.configure(state=state)
        self.btn_run.configure(text="Остановить" if running else "Конвертировать", state="normal")
        self.update_properties()

    def worker(self, jobs, options: Options, out_dir) -> None:
        ok = failed = 0
        total = len(jobs)
        reserved: set[str] = set()
        for n, (iid, item) in enumerate(jobs):
            if self.cancel.is_set():
                self.queue.put(("status", iid, "Пропущено", None))
                continue
            self.queue.put(("status", iid, "Конвертация…", None))
            meta = Meta(item.title, item.author, item.lang, item.cover)
            try:
                res = convert_file(item.path, out_dir, options, meta, reserved)
                ok += 1
                self.queue.put(("done", iid, res, None))
            except ConvertError as e:
                failed += 1
                self.queue.put(("status", iid, f"Ошибка: {e}", "err"))
            except Exception as e:  # a bug or an unusual file: keep going with the next one
                failed += 1
                self.log_exception()
                self.queue.put(("status", iid, f"Внутренняя ошибка: {type(e).__name__}: {e}", "err"))
            self.queue.put(("progress", (n + 1) / total * 100, None, None))
        self.queue.put(("finished", ok, failed, self.cancel.is_set()))

    @staticmethod
    def log_exception() -> None:
        try:
            p = settings_path().with_name("error.log")
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except OSError:
            pass

    def poll(self) -> None:
        try:
            while True:
                kind, a, b, c = self.queue.get_nowait()
                if kind == "status":
                    self.tree.set(a, "status", b)
                    if c:
                        self.tree.item(a, tags=(c,))
                        self.items[a].message = f"{self.items[a].path.name}: {b}"
                elif kind == "done":
                    self.items[a].result = b.path
                    self.items[a].message = f"Сохранено: {b.path}"
                    self.last_out = b.path
                    self.tree.set(a, "status", f"Готово: {b.chapters} гл., {human_size(b.size)}")
                    self.tree.item(a, tags=("ok",))
                elif kind == "progress":
                    self.progress.configure(value=a)
                elif kind == "finished":
                    self.set_running(False)
                    self.btn_open.configure(state="normal" if self.last_out else "disabled")
                    msg = f"Готово: {a} из {a + b}" if not c else f"Остановлено. Готово книг: {a}"
                    if b:
                        msg += f", с ошибками: {b}"
                    self.summary.configure(text=msg + ". Двойной щелчок по строке покажет файл.")
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def open_out(self) -> None:
        if self.last_out:
            reveal(self.last_out)


def main(paths: list[str] | None = None) -> None:
    try:  # sharp text on high-DPI screens
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    app = App(root)
    if paths:
        app.add_paths(paths)
    root.mainloop()
