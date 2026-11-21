"""Drive the real GUI without a human: add files, edit properties, convert, take screenshots.

Usage: py -3 tests/gui_smoke.py OUTDIR
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ctypes  # noqa: E402

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

import tkinter as tk  # noqa: E402

import samples  # noqa: E402
from epubconv import gui  # noqa: E402

out = Path(sys.argv[1])
src = out / "src"
src.mkdir(parents=True, exist_ok=True)
(src / "Автор Книги - Часовщик.txt").write_bytes(samples.txt_wrapped_ru().encode("cp1251"))
(src / "roman.fb2").write_bytes(samples.fb2_doc())
(src / "doc.docx").write_bytes(samples.docx_doc())
(src / "page.html").write_text(samples.html_doc(), encoding="utf-8")
(src / "notes.md").write_text(samples.md_doc(), encoding="utf-8")
(src / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 64)

root = gui.TkinterDnD.Tk() if gui.HAS_DND else tk.Tk()
print("drag&drop available:", gui.HAS_DND)
app = gui.App(root)


def pump(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def shot(name: str) -> None:
    from PIL import ImageGrab

    root.update()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(out / name)


root.geometry("+40+40")
pump(0.6)
shot("1_empty.png")

app.add_paths(sorted(str(p) for p in src.iterdir()))
pump(0.3)
first = app.tree.get_children()[0]
app.tree.selection_set(first)
pump(0.2)
app.title_var.set("Часовщик (моя версия)")
app.author_var.set("Автор Книги")
app.lang_var.set("ru — Русский")
pump(0.2)
shot("2_list.png")

app.out_mode.set("folder")
app.out_dir.set(str(out / "epub"))
app.sync_options()
app.start()
t0 = time.time()
while app.running and time.time() - t0 < 60:
    pump(0.1)
pump(0.5)
shot("3_done.png")

for iid in app.tree.get_children():
    print(app.tree.set(iid, "name"), "|", app.tree.set(iid, "fmt"), "|", app.tree.set(iid, "status"))
print("summary:", app.summary.cget("text"))
root.destroy()
