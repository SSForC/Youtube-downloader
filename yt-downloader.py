"""
YT İndirici - yt-dlp tabanlı basit toplu indirme arayüzü

Kurulum:
    pip install yt-dlp
    (MP3 ve 1080p+ video birleştirme için ffmpeg gerekir)
    Windows:  winget install ffmpeg
    Mac:      brew install ffmpeg
    Linux:    sudo apt install ffmpeg

Çalıştırma:
    python yt_indirici.py
"""

import os
import re
import shutil
import subprocess
import sys
import threading
import queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import yt_dlp
except ImportError:
    print("yt-dlp bulunamadı, kuruluyor...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-U", "yt-dlp"])
    import yt_dlp

# ---------------------------------------------------------------- formatlar
FORMATS = {
    "Video - En iyi kalite (MP4)": {
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "merge_output_format": "mp4",
    },
    "Video - 1080p (MP4)": {
        "format": "bv*[height<=1080]+ba/b[height<=1080]",
        "merge_output_format": "mp4",
    },
    "Video - 720p (MP4)": {
        "format": "bv*[height<=720]+ba/b[height<=720]",
        "merge_output_format": "mp4",
    },
    "Video - 480p (MP4)": {
        "format": "bv*[height<=480]+ba/b[height<=480]",
        "merge_output_format": "mp4",
    },
    "Ses - MP3 (192 kbps)": {
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    },
    "Ses - M4A (orijinal kalite)": {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
    },
}

URL_RE = re.compile(r"https?://\S+")


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("YT İndirici")
        root.geometry("820x640")
        root.minsize(700, 520)

        self.ui_q = queue.Queue()
        self.jobs = queue.Queue()
        self.worker = None
        self.cancel = threading.Event()

        self.folder = tk.StringVar(
            value=os.path.join(os.path.expanduser("~"), "Downloads", "YT-Indirilenler")
        )
        self.fmt = tk.StringVar(value=list(FORMATS)[0])
        self.playlist = tk.BooleanVar(value=False)

        self._build_ui()
        self.root.after(100, self._poll_ui)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 12, "pady": 6}

        # Linkler
        top = ttk.LabelFrame(self.root, text="Linkler (her satıra bir tane)")
        top.pack(fill="x", **pad)

        self.text = tk.Text(top, height=7, wrap="none", font=("Segoe UI", 10))
        self.text.pack(fill="x", padx=8, pady=(8, 4))

        row = ttk.Frame(top)
        row.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row, text="Panodan yapıştır", command=self.paste).pack(side="left")
        ttk.Button(row, text="Kutuyu temizle", command=lambda: self.text.delete("1.0", "end")).pack(
            side="left", padx=6
        )

        # Ayarlar
        opt = ttk.LabelFrame(self.root, text="Ayarlar")
        opt.pack(fill="x", **pad)
        opt.columnconfigure(1, weight=1)

        ttk.Label(opt, text="Format:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ttk.Combobox(
            opt, textvariable=self.fmt, values=list(FORMATS), state="readonly", width=34
        ).grid(row=0, column=1, sticky="w", padx=8, pady=6)

        ttk.Label(opt, text="Klasör:").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(opt, textvariable=self.folder).grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        ttk.Button(opt, text="Seç...", command=self.choose_folder).grid(row=1, column=2, padx=8)

        ttk.Checkbutton(
            opt,
            text="Oynatma listesi linkiyse tüm listeyi indir",
            variable=self.playlist,
        ).grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        if not shutil.which("ffmpeg"):
            ttk.Label(
                opt,
                text="⚠ ffmpeg bulunamadı: MP3 ve 720p üstü video birleştirme çalışmayabilir.",
                foreground="#b45309",
            ).grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        # Kuyruk
        qf = ttk.LabelFrame(self.root, text="İndirme kuyruğu")
        qf.pack(fill="both", expand=True, **pad)

        cols = ("baslik", "durum", "ilerleme")
        self.tree = ttk.Treeview(qf, columns=cols, show="headings", height=8)
        self.tree.heading("baslik", text="Video / Link")
        self.tree.heading("durum", text="Durum")
        self.tree.heading("ilerleme", text="%")
        self.tree.column("baslik", width=420)
        self.tree.column("durum", width=240)
        self.tree.column("ilerleme", width=60, anchor="center")
        sb = ttk.Scrollbar(qf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        sb.pack(side="right", fill="y", padx=(0, 8), pady=8)

        # Alt butonlar
        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", padx=12, pady=(0, 12))
        self.btn_start = ttk.Button(bottom, text="⬇ İndir", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(bottom, text="■ Durdur", command=self.stop, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        ttk.Button(bottom, text="Tamamlananları temizle", command=self.clear_done).pack(side="left")
        ttk.Button(bottom, text="Klasörü aç", command=self.open_folder).pack(side="right")

        self.status = ttk.Label(self.root, text="Hazır.", anchor="w")
        self.status.pack(fill="x", padx=12, pady=(0, 8))

    # ------------------------------------------------------------ eylemler
    def paste(self):
        try:
            clip = self.root.clipboard_get()
        except tk.TclError:
            return
        cur = self.text.get("1.0", "end").strip()
        if cur:
            self.text.insert("end", "\n")
        self.text.insert("end", clip.strip() + "\n")

    def choose_folder(self):
        d = filedialog.askdirectory(initialdir=self.folder.get())
        if d:
            self.folder.set(d)

    def open_folder(self):
        path = self.folder.get()
        os.makedirs(path, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    def clear_done(self):
        for iid in self.tree.get_children():
            st = self.tree.set(iid, "durum")
            if st.startswith("✔") or st.startswith("✖") or st.startswith("Durduruldu"):
                self.tree.delete(iid)

    def start(self):
        urls = URL_RE.findall(self.text.get("1.0", "end"))
        if not urls:
            messagebox.showwarning("Link yok", "Lütfen en az bir geçerli link gir.")
            return

        folder = self.folder.get().strip()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Klasör hatası", str(e))
            return

        snapshot = {
            "fmt": FORMATS[self.fmt.get()],
            "folder": folder,
            "playlist": self.playlist.get(),
        }

        # Tekrarlı linkleri ele
        seen = set()
        for u in urls:
            if u in seen:
                continue
            seen.add(u)
            iid = self.tree.insert("", "end", values=(u, "Sırada", "0%"))
            self.jobs.put((iid, u, snapshot))

        self.text.delete("1.0", "end")

        if not self.worker or not self.worker.is_alive():
            self.cancel.clear()
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()
            self.btn_start.config(state="disabled")
            self.btn_stop.config(state="normal")
        self.status.config(text="İndirme sürüyor...")

    def stop(self):
        self.cancel.set()
        self.status.config(text="Durduruluyor...")

    # --------------------------------------------------------------- worker
    def _run(self):
        done = failed = 0
        while True:
            try:
                iid, url, cfg = self.jobs.get_nowait()
            except queue.Empty:
                break

            if self.cancel.is_set():
                self.ui_q.put(("row", iid, None, "Durduruldu", None))
                continue

            self.ui_q.put(("row", iid, None, "Bilgi alınıyor...", None))
            try:
                self._download(iid, url, cfg)
                self.ui_q.put(("row", iid, None, "✔ Tamamlandı", "100%"))
                done += 1
            except yt_dlp.utils.DownloadCancelled:
                self.ui_q.put(("row", iid, None, "Durduruldu", None))
            except Exception as e:  # noqa: BLE001
                msg = str(e).replace("ERROR: ", "").split("\n")[0][:90]
                self.ui_q.put(("row", iid, None, f"✖ Hata: {msg}", None))
                failed += 1

        self.ui_q.put(("finish", done, failed))

    def _download(self, iid, url, cfg):
        def hook(d):
            if self.cancel.is_set():
                raise yt_dlp.utils.DownloadCancelled()

            info = d.get("info_dict") or {}
            title = info.get("title")
            idx, total_items = info.get("playlist_index"), info.get("n_entries")
            prefix = f"[{idx}/{total_items}] " if idx and total_items else ""

            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done_b = d.get("downloaded_bytes") or 0
                pct = f"{done_b / total * 100:.0f}%" if total else "..."
                speed = (d.get("_speed_str") or "").strip()
                eta = (d.get("_eta_str") or "").strip()
                txt = f"{prefix}İndiriliyor  {speed}  ETA {eta}".strip()
                self.ui_q.put(("row", iid, title, txt, pct))
            elif d["status"] == "finished":
                self.ui_q.put(("row", iid, title, f"{prefix}İşleniyor...", "100%"))

        outtmpl = os.path.join(cfg["folder"], "%(playlist_title&{}/|)s%(title)s.%(ext)s")

        opts = {
            "outtmpl": outtmpl,
            "noplaylist": not cfg["playlist"],
            "progress_hooks": [hook],
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": False,
            "windowsfilenames": True,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
        }
        opts.update(cfg["fmt"])

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

    # --------------------------------------------------------- UI güncelleme
    def _poll_ui(self):
        try:
            while True:
                msg = self.ui_q.get_nowait()
                if msg[0] == "row":
                    _, iid, title, status, pct = msg
                    if not self.tree.exists(iid):
                        continue
                    if title:
                        self.tree.set(iid, "baslik", title)
                    if status is not None:
                        self.tree.set(iid, "durum", status)
                    if pct is not None:
                        self.tree.set(iid, "ilerleme", pct)
                elif msg[0] == "finish":
                    _, done, failed = msg
                    self.btn_start.config(state="normal")
                    self.btn_stop.config(state="disabled")
                    if self.cancel.is_set():
                        self.status.config(text="Durduruldu.")
                    else:
                        self.status.config(text=f"Bitti: {done} başarılı, {failed} hatalı.")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_ui)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if sys.platform.startswith("win") else "clam")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()