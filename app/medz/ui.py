# SPDX-License-Identifier: GPL-3.0-or-later
# This file is part of MEDZ Legacy Toolkit.
# Copyright (C) 2026 Threnos Games
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# See the LICENSE file for the full license text.
"""MEDZ Legacy Toolkit — Tkinter arayüzü (koyu tema, tek pencere, 5 bölüm).

Başlatma:  pythonw app/main.py   (veya Baslat-MEDZ-Legacy-Toolkit.vbs)
Bağımlılık: yalnız stdlib tkinter + numpy + mutagen + FFmpeg. Electron/arka plan servisi yok.
"""
from __future__ import annotations

import threading
import traceback
from pathlib import Path
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

from . import analysis, config, device, engine, quality
from .eq import chain_response_db, fir_response_db, load_catalog, load_ir, save_catalog


def list_profiles():
    from .eq import list_profiles as lp

    return lp()


BG = "#0e1116"
PANEL = "#161b22"
PANEL2 = "#1c2430"
FG = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#d9a441"
OK = "#3fb950"
BAD = "#f85149"
WARN = "#e3b341"
LINE = "#30363d"

PROFILE_LABELS = {
    "pure": "PURE — orijinal master",
    "reference": "REFERENCE — PEQ kalibrasyon",
    "precision": "PRECISION — minimum-phase FIR",
    "soundstage": "SOUNDSTAGE — kalibrasyon + crossfeed",
}


# ------------------------------------------------------------------- tema
def style_app(root: tk.Tk) -> None:
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    root.configure(bg=BG)
    st.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor=LINE,
                 font=("Segoe UI", 10))
    st.configure("TNotebook", background=BG, borderwidth=0)
    st.configure("TNotebook.Tab", background=PANEL2, foreground=MUTED, padding=[16, 8],
                 font=("Segoe UI", 10, "bold"))
    st.map("TNotebook.Tab", background=[("selected", ACCENT)], foreground=[("selected", "#11141a")])
    st.configure("TFrame", background=BG)
    st.configure("Card.TFrame", background=PANEL)
    st.configure("TLabel", background=BG, foreground=FG)
    st.configure("Card.TLabel", background=PANEL, foreground=FG)
    st.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
    st.configure("Title.TLabel", background=BG, foreground=ACCENT, font=("Segoe UI", 15, "bold"))
    st.configure("Warn.TLabel", background=BG, foreground=WARN)
    st.configure("TButton", background=PANEL2, foreground=FG, bordercolor=LINE, padding=[10, 5])
    st.map("TButton", background=[("active", "#2a3646"), ("disabled", "#20262e")])
    st.configure("Accent.TButton", background=ACCENT, foreground="#11141a", font=("Segoe UI", 10, "bold"))
    st.map("Accent.TButton", background=[("active", "#e9b95a")])
    st.configure("Danger.TButton", background="#7a2f35", foreground=FG)
    st.configure("TEntry", fieldbackground=PANEL2, foreground=FG, insertcolor=FG)
    st.configure("TSpinbox", fieldbackground=PANEL2, foreground=FG)
    st.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=FG)
    st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                 rowheight=22, bordercolor=LINE)
    st.configure("Treeview.Heading", background=PANEL2, foreground=ACCENT, font=("Segoe UI", 10, "bold"))
    st.map("Treeview", background=[("selected", "#2f4258")])
    st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL2, bordercolor=LINE)
    st.configure("TCheckbutton", background=BG, foreground=FG)
    st.map("TCheckbutton", background=[("active", BG)])
    st.configure("TLabelframe", background=PANEL, bordercolor=LINE)
    st.configure("TLabelframe.Label", background=PANEL, foreground=ACCENT, font=("Segoe UI", 10, "bold"))


class Worker:
    """UI thread'ini kilitlemeyen işler + iptal bayrağı."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self._poll()

    def run(self, fn, label: str, done_cb) -> bool:
        if self.busy:
            messagebox.showwarning("Meşgul", "Zaten bir iş çalışıyor. Önce İptal et.")
            return False
        self.busy = True
        self.cancel.clear()
        self.root.after(0, lambda: self.root.status_var.set(f"Çalışıyor: {label}"))

        def wrapper():
            try:
                res = fn(self.cancel)
                self.q.put(("ok", done_cb, res))
            except Exception as exc:
                self.q.put(("err", done_cb, (exc, traceback.format_exc())))
        threading.Thread(target=wrapper, daemon=True).start()
        return True

    def _poll(self):
        try:
            while True:
                kind, cb, payload = self.q.get_nowait()
                self.busy = False
                if kind == "err":
                    exc, tb = payload
                    self.root.status_var.set(f"HATA: {exc}")
                    self.root.log(tb)
                else:
                    try:
                        cb(payload)
                    except Exception:
                        self.root.log(traceback.format_exc())
                    self.root.status_var.set("Hazır")
        except queue.Empty:
            pass
        self.root.after(120, self._poll)


def _text(parent: tk.Widget, height: int, **kw) -> tk.Text:
    return tk.Text(parent, height=height, bg=PANEL, fg=FG, insertbackground=FG, wrap="word",
                   relief="flat", highlightthickness=1, highlightbackground=LINE, **kw)


def _fmt(obj) -> str:
    import json

    try:
        return json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    except Exception:
        return str(obj)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MEDZ Legacy Toolkit")
        self.geometry("1280x800")
        self.minsize(1080, 660)
        style_app(self)

        self.status_var = tk.StringVar(value="Hazır")
        self.ram_var = tk.StringVar(value="")
        # Kişisel varsayılan yok: config.json backup_dir tanımlıysa doldurulur.
        self.scan_dir = tk.StringVar(value=str(config.BACKUP_DEFAULT or ""))
        self.out_dir = tk.StringVar(value=str(config.OUTPUT))
        self.rows: list[dict] = []
        self.worker = Worker(self)
        ff_ok, ff_msg = config.ffmpeg_status()
        if not ff_ok:
            self.status_var.set(ff_msg)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        self.nb = nb
        for name in ("SOURCE LAB", "ACOUSTIC LAB", "DSP ENGINE", "QUALITY LAB", "DEVICE MANAGER"):
            fr = ttk.Frame(nb)
            nb.add(fr, text=f"  {name}  ")
            setattr(self, "tab_" + name.split()[0].lower(), fr)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=(6, 10))
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        ttk.Label(bar, textvariable=self.ram_var, foreground=MUTED).pack(side="right")

        self._build_source()
        self._build_acoustic()
        self._build_dsp()
        self._build_quality()
        self._build_device()

        self._refresh_ram()
        self._refresh_profiles()
        self.protocol("WM_DELETE_WINDOW", self._quit)

    # ------------------------------------------------------------------- ortak
    def log(self, text) -> None:
        try:
            self.logbox.configure(state="normal")
            self.logbox.insert("end", str(text).rstrip() + "\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        except tk.TclError:
            pass

    def _quit(self) -> None:
        self.worker.cancel.set()
        self.destroy()

    def _refresh_ram(self) -> None:
        free = config.free_ram_mib()
        ok = free is None or free >= config.RAM_MIN_FREE_MIB
        self.ram_var.set(f"serbest RAM {free} MiB" +
                         ("" if ok else f"  ⚠ {config.RAM_MIN_FREE_MIB} MiB eşiği altında"))
        self.after(30000, self._refresh_ram)

    def _pick(self, var: tk.StringVar) -> None:
        d = filedialog.askdirectory(initialdir=var.get() or str(config.ROOT))
        if d:
            var.set(d)

    def _pickfile(self, var: tk.StringVar) -> None:
        p = filedialog.askopenfilename(filetypes=[("Ses/M4A", "*.m4a *.flac *.wav *.mp3 *.aiff *.aac"),
                                                 ("Tümü", "*.*")])
        if p:
            var.set(p)

    # ------------------------------------------------------------------- SOURCE LAB
    def _build_source(self) -> None:
        f = getattr(self, "tab_source")
        top = ttk.Frame(f); top.pack(fill="x", padx=10, pady=10)
        ttk.Label(top, text="Taranacak klasör:").pack(side="left")
        ttk.Entry(top, textvariable=self.scan_dir, width=58).pack(side="left", padx=6)
        ttk.Button(top, text="Klasör seç", command=lambda: self._pick(self.scan_dir)).pack(side="left")
        ttk.Button(top, text="HIZLI TARA", command=self._scan_quick).pack(side="left", padx=6)
        ttk.Button(top, text="DERİN ANALİZ", style="Accent.TButton", command=self._scan_deep).pack(side="left")
        ttk.Button(top, text="Master karşılaştır", command=self._compare_masters).pack(side="right")

        cols = ("dosya", "codec", "sr", "bit", "ch", "sure", "lufs", "tp", "sinif")
        heads = {"dosya": "Dosya", "codec": "Codec", "sr": "Hz", "bit": "Bit", "ch": "Kanal",
                 "sure": "Süre", "lufs": "LUFS-I", "tp": "TruePeak", "sinif": "Sınıf"}
        widths = {"dosya": 380, "codec": 80, "sr": 62, "bit": 44, "ch": 46,
                  "sure": 62, "lufs": 68, "tp": 72, "sinif": 200}
        self.src_tree = ttk.Treeview(f, columns=cols, show="headings", height=16)
        for c in cols:
            self.src_tree.heading(c, text=heads[c])
            self.src_tree.column(c, width=widths[c], anchor="w")
        self.src_tree.pack(fill="both", expand=True, padx=10)
        self.src_tree.bind("<<TreeviewSelect>>", self._show_row)

        det = ttk.LabelFrame(f, text="Seçili dosya — gerekçeli sınıf ve ölçümler")
        det.pack(fill="x", padx=10, pady=10)
        self.src_detail = _text(det, 8)
        self.src_detail.pack(fill="x", padx=8, pady=6)

    def _run_scan(self, deep: bool) -> None:
        path = self.scan_dir.get()
        if not Path(path).exists():
            messagebox.showerror("Yol yok", path)
            return
        self.src_tree.delete(*self.src_tree.get_children())

        def job(cancel):
            return analysis.scan(path, deep=deep, limit=None)
        self.worker.run(job, "kaynak taraması" + (" (derin)" if deep else " (hızlı)"), self._fill_scan)

    def _scan_quick(self) -> None:
        self._run_scan(False)

    def _scan_deep(self) -> None:
        self._run_scan(True)

    def _fill_scan(self, rows) -> None:
        self.rows = rows
        for r in rows:
            a = r.get("analysis") or {}
            self.src_tree.insert("", "end", values=(
                Path(r["path"]).name, r.get("codec") or "?", r.get("sample_rate") or "?",
                r.get("bit_depth") or "?", r.get("channels") or "?",
                f"{(r.get('duration') or 0):.1f}",
                a.get("lufs_i") if a.get("lufs_i") is not None else "?",
                a.get("true_peak_db") if a.get("true_peak_db") is not None else "?",
                r.get("class") or "?"))
        rep = analysis.write_report(rows, "ui_scan")
        self.log(f"tarama tamam: {len(rows)} dosya → {rep['json']}")

    def _show_row(self, _ev=None) -> None:
        sel = self.src_tree.selection()
        if not sel:
            return
        i = self.src_tree.index(sel[0])
        if i >= len(self.rows):
            return
        r = self.rows[i]
        a = r.get("analysis") or {}
        lines = [str(r["path"])]
        lines.append(f"codec={r.get('codec')}  sr={r.get('sample_rate')} Hz  bit={r.get('bit_depth')}  "
                     f"kanal={r.get('channels')}  süre={r.get('duration')}  boyut={r.get('size')} B")
        lines.append(f"LUFS-I={a.get('lufs_i')}  LRA={a.get('lra')}  TruePeak={a.get('true_peak_db')} dBTP  "
                     f"sample peak={a.get('peak_db')} dB  clipping={a.get('clipped_samples')} örnek  "
                     f"DR={a.get('dr_db')} dB  PLR={a.get('plr_db')} dB")
        lines.append(f"16-20 kHz / 1-4 kHz farkı = {a.get('hf_vs_ref_db')} dB   rolloff = {a.get('rolloff_hz')} Hz")
        if r.get("integrity"):
            lines.append(f"FLAC bütünlük: {r['integrity']}")
        lines.append(f"SINIF: {r.get('class')}")
        for reason in r.get("reasons", []):
            lines.append(f"  • {reason}")
        tags = r.get("meta_tags") or {}
        if tags:
            lines.append("etiket: " + ", ".join(f"{k}={v}" for k, v in list(tags.items())[:10]))
        lines.append(f"albüm kapağı: {r.get('has_cover')}")
        self.src_detail.delete("1.0", "end")
        self.src_detail.insert("1.0", "\n".join(str(x) for x in lines))

    def _compare_masters(self) -> None:
        if not self.rows:
            messagebox.showinfo("Veri yok", "Önce tarama yap.")
            return
        groups = analysis.compare_masters(self.rows)
        out = [f"{len(groups)} adet çok-sürümlü grup"]
        for g in groups[:40]:
            out.append("\n" + g["key"])
            for v in g["variants"]:
                out.append(f"   {Path(v['path']).name}: {v['codec']} {v['sr']}Hz/{v['bits']}bit "
                           f"{(v['dur'] or 0):.1f}s LUFS={v['lufs_i']} TP={v['true_peak_db']} "
                           f"HF={v['hf_vs_ref_db']} → {v['class']}")
        self.src_detail.delete("1.0", "end")
        self.src_detail.insert("1.0", "\n".join(out))

    # ------------------------------------------------------------------- ACOUSTIC LAB
    def _build_acoustic(self) -> None:
        f = getattr(self, "tab_acoustic")
        left = ttk.Frame(f); left.pack(side="left", fill="y", padx=10, pady=10)
        ttk.Label(left, text="ATH-M40x kalibrasyon profilleri", style="Title.TLabel").pack(anchor="w")
        self.prof_list = tk.Listbox(left, bg=PANEL, fg=FG, selectbackground="#2f4258",
                                    selectforeground=FG, height=9, width=46, relief="flat")
        self.prof_list.pack(pady=6)
        self.prof_list.bind("<<ListboxSelect>>", self._draw_response)
        self.prof_enable = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Doğrulanmamış profili etkinleştir", variable=self.prof_enable,
                        command=self._toggle_enable).pack(anchor="w")
        ttk.Button(left, text="Tepkiyi yeniden çiz", command=self._draw_response).pack(anchor="w", pady=8)
        self.prof_info = _text(left, 18, width=52)
        self.prof_info.pack(fill="x")

        right = ttk.Frame(f); right.pack(side="left", fill="both", expand=True, padx=10, pady=10)
        ttk.Label(right, text="Filtre frekans tepkisi (dB)", style="Title.TLabel").pack(anchor="w")
        self.plot = tk.Canvas(right, bg="#0b0f14", height=360, highlightthickness=1, highlightbackground=LINE)
        self.plot.pack(fill="x")
        self.plot.bind("<Configure>", lambda e: self._draw_response())
        note = ("Ölçüm temelli profil; pedlerin yaşı ve kişisel kulak anatomisi nedeniyle senin "
                "kulaklığının birebir kalibrasyonu DEĞİLDİR. PEQ ve FIR aynı anda uygulanmaz; "
                "preamp/FIR gain düzeltmesi iki kez uygulanmaz.")
        ttk.Label(right, text=note, style="Warn.TLabel", wraplength=620).pack(anchor="w", pady=12)

    def _refresh_profiles(self) -> None:
        self.prof_list.delete(0, "end")
        for p in list_profiles():
            mark = "✓ " if p.verified else "✗ "
            self.prof_list.insert("end", f"{mark}{p.id}")
            if not p.verified:
                self.prof_list.itemconfig(self.prof_list.size() - 1, foreground=WARN)
            elif p.enabled:
                self.prof_list.itemconfig(self.prof_list.size() - 1, foreground=OK)
        if list_profiles():
            self.prof_list.selection_set(0)
            self._draw_response()

    def _selected_profile(self):
        sel = self.prof_list.curselection()
        ps = list_profiles()
        return ps[sel[0]] if sel and sel[0] < len(ps) else None

    def _toggle_enable(self) -> None:
        p = self._selected_profile()
        if p is None:
            return
        if not p.verified and self.prof_enable.get():
            if not messagebox.askyesno("Doğrulanmamış profil",
                                       f"'{p.id}' birincil kaynaktan doğrulanamadı. Yine de etkinleştirilsin mi?"):
                self.prof_enable.set(False)
                return
        cat = load_catalog()
        for d in cat["profiles"]:
            if d["id"] == p.id:
                d["enabled"] = bool(self.prof_enable.get())
        save_catalog(cat)
        self.log(f"profil {p.id} → etkin={self.prof_enable.get()}")
        self._refresh_profiles()

    def _draw_response(self, _ev=None) -> None:
        p = self._selected_profile()
        if p is None:
            return
        w = max(self.plot.winfo_width(), 260)
        h = max(self.plot.winfo_height(), 200)
        self.plot.delete("all")
        x0, x1, y0, y1 = 36, w - 14, 14, h - 26
        fmin, fmax, dmin, dmax = 20.0, 20000.0, -30.0, 20.0

        def X(fr):
            return x0 + (np.log10(fr / fmin) / np.log10(fmax / fmin)) * (x1 - x0)

        def Y(db):
            return y1 - (db - dmin) / (dmax - dmin) * (y1 - y0)

        for db in (-20, -10, 0, 10):
            self.plot.create_line(x0, Y(db), x1, Y(db), fill="#22303d")
            self.plot.create_text(x0 - 6, Y(db), text=str(db), fill=MUTED, anchor="e")
        for fr in (50, 100, 500, 1000, 5000, 10000, 20000):
            self.plot.create_line(X(fr), y0, X(fr), y1, fill="#1a2530")
            self.plot.create_text(X(fr), y1 + 10, text=str(fr), fill=MUTED)
        self.plot.create_line(x0, Y(0), x1, Y(0), fill="#4a5a6a")

        fs = 44100
        freqs = np.geomspace(fmin, 20000, 900)
        if p.kind == "peq" and p.filters:
            db = chain_response_db(p.filters, freqs, fs, include_preamp=True)
            title = "PEQ zincir tepkisi (preamp dahil)"
        elif p.kind == "fir" and p.ir_path:
            try:
                ir = load_ir(p.ir_path)
                corr = min(0.0, -ir["peak_response_db"]) + p.ir_gain_db
                db = fir_response_db(ir, freqs) + corr
                title = f"FIR IR tepkisi ({ir['sample_rate']} Hz, {ir['channels']} kanal, {ir['samples']} örnek)"
            except Exception as exc:
                db = np.zeros_like(freqs)
                title = f"IR okunamadı: {exc}"
        else:
            db = np.zeros_like(freqs)
            title = "filtre yok"
        flat = [c for f, d in zip(freqs, db) for c in (float(X(f)), float(Y(d)))]
        self.plot.create_line(*flat, fill=ACCENT, width=2)
        self.plot.create_text(x0 + 4, y0 + 8, text=title, fill=ACCENT, anchor="w")
        if p.filters:
            maxg = float(chain_response_db(p.filters, freqs, fs, include_preamp=False).max())
            net = maxg + p.preamp_db
            self.plot.create_text(x1 - 6, y0 + 8,
                                  text=f"tepe kazanç {maxg:.1f} dB → preamp sonrası {net:.1f} dB",
                                  fill=(BAD if net > 6 else OK), anchor="e")

        info = [p.name, f"tür: {p.kind}", f"kaynak: {p.source}", f"url: {p.source_url or '—'}",
                f"hedef eğrisi: {p.target or '—'}", f"doğrulanmış: {p.verified}", f"etkin: {p.enabled}",
                f"preamp: {p.preamp_db} dB"]
        if p.kind == "fir" and p.ir_path:
            try:
                ir = load_ir(p.ir_path)
                info += [f"IR dosyası: {Path(p.ir_path).name}",
                         f"IR tepe tepki: {ir['peak_response_db']:.2f} dB",
                         f"1 kHz civarı: {ir['response_at_1k_db']:.2f} dB",
                         f"uygulanacak gain düzeltme: {min(0.0, -ir['peak_response_db']) + p.ir_gain_db:.2f} dB",
                         f"grup gecikmesi: {ir['delay_samples']} örnek ({ir['delay_ms']:.1f} ms)"]
            except Exception as exc:
                info.append(f"IR hatası: {exc}")
        if p.filters:
            info.append("filtreler:")
            info += [f"  {i + 1}. {b.label}" for i, b in enumerate(p.filters)]
        if p.notes:
            info.append(f"not: {p.notes}")
        self.prof_info.delete("1.0", "end")
        self.prof_info.insert("1.0", "\n".join(info))

    # ------------------------------------------------------------------- DSP ENGINE
    def _build_dsp(self) -> None:
        f = getattr(self, "tab_dsp")
        opts = ttk.LabelFrame(f, text="Dönüştürme ayarları")
        opts.pack(fill="x", padx=10, pady=10)

        self.dsp_profile = tk.StringVar(value="PURE — orijinal master")
        self.dsp_peq = tk.StringVar(value="autoeq_m40x_peq")
        self.dsp_fir = tk.StringVar(value="autoeq_m40x_fir_44100")
        self.dsp_ssbase = tk.StringVar(value="peq")
        self.dsp_sr = tk.IntVar(value=config.TARGET_SR)
        self.dsp_bits = tk.IntVar(value=16)
        self.dsp_tp = tk.DoubleVar(value=config.TP_LIMIT_DB)
        self.dsp_cf = tk.DoubleVar(value=0.35)
        self.dsp_lossy = tk.BooleanVar(value=False)
        self.dsp_album = tk.BooleanVar(value=True)

        r1 = ttk.Frame(opts); r1.pack(fill="x", pady=4)
        ttk.Label(r1, text="Dinleme profili").pack(side="left")
        ttk.Combobox(r1, textvariable=self.dsp_profile, values=list(PROFILE_LABELS.values()),
                     state="readonly", width=32).pack(side="left", padx=6)
        ttk.Label(r1, text="PEQ profili").pack(side="left", padx=(14, 0))
        ttk.Combobox(r1, textvariable=self.dsp_peq,
                     values=[p.id for p in list_profiles() if p.kind == "peq"],
                     state="readonly", width=26).pack(side="left", padx=6)
        ttk.Label(r1, text="FIR profili").pack(side="left", padx=(14, 0))
        ttk.Combobox(r1, textvariable=self.dsp_fir,
                     values=[p.id for p in list_profiles() if p.kind == "fir"],
                     state="readonly", width=26).pack(side="left", padx=6)

        r2 = ttk.Frame(opts); r2.pack(fill="x", pady=4)
        ttk.Label(r2, text="Hedef SR").pack(side="left")
        ttk.Combobox(r2, textvariable=self.dsp_sr, values=[44100, 48000], state="readonly", width=8).pack(side="left", padx=6)
        ttk.Label(r2, text="Bit").pack(side="left", padx=(12, 0))
        ttk.Combobox(r2, textvariable=self.dsp_bits, values=[16, 24], state="readonly", width=6).pack(side="left", padx=6)
        ttk.Label(r2, text="True Peak tavanı (dBTP)").pack(side="left", padx=(12, 0))
        ttk.Spinbox(r2, from_=-6, to=0, increment=0.5, textvariable=self.dsp_tp, width=6).pack(side="left", padx=6)
        ttk.Label(r2, text="SOUNDSTAGE kalibrasyonu").pack(side="left", padx=(12, 0))
        ttk.Combobox(r2, textvariable=self.dsp_ssbase, values=["peq", "fir"], state="readonly", width=6).pack(side="left", padx=6)

        r3 = ttk.Frame(opts); r3.pack(fill="x", pady=4)
        ttk.Label(r3, text="Crossfeed").pack(side="left")
        ttk.Scale(r3, from_=0.0, to=0.7, variable=self.dsp_cf, length=170).pack(side="left", padx=6)
        self.cf_lbl = ttk.Label(r3, text="0.35")
        self.cf_lbl.pack(side="left")
        self.dsp_cf.trace_add("write", lambda *a: self.cf_lbl.set(f"{self.dsp_cf.get():.2f}"))
        ttk.Checkbutton(r3, text="Kayıplı kaynaklara da DSP kopyası (lossless iddiası taşımaz)",
                        variable=self.dsp_lossy).pack(side="left", padx=14)
        ttk.Checkbutton(r3, text="Albüm içinde ortak gain", variable=self.dsp_album).pack(side="left")

        io = ttk.LabelFrame(f, text="Girdi / çıktı")
        io.pack(fill="x", padx=10)
        row = ttk.Frame(io); row.pack(fill="x", pady=4)
        ttk.Label(row, text="Girdi").pack(side="left")
        ttk.Entry(row, textvariable=self.scan_dir, width=52).pack(side="left", padx=6)
        ttk.Button(row, text="…", command=lambda: self._pick(self.scan_dir)).pack(side="left")
        row2 = ttk.Frame(io); row2.pack(fill="x", pady=4)
        ttk.Label(row2, text="Çıktı").pack(side="left")
        ttk.Entry(row2, textvariable=self.out_dir, width=52).pack(side="left", padx=6)
        ttk.Button(row2, text="…", command=lambda: self._pick(self.out_dir)).pack(side="left")

        btns = ttk.Frame(f); btns.pack(fill="x", padx=10, pady=8)
        ttk.Button(btns, text="DÖNÜŞTÜR", style="Accent.TButton", command=self._convert).pack(side="left")
        ttk.Button(btns, text="İPTAL", style="Danger.TButton",
                   command=lambda: self.worker.cancel.set()).pack(side="left", padx=8)
        self.prog = ttk.Progressbar(btns, mode="determinate", length=300)
        self.prog.pack(side="left", padx=14)
        self.prog_lbl = ttk.Label(btns, text="0/0")
        self.prog_lbl.pack(side="left")

        cols = ("dosya", "profil", "durum", "gain", "tp", "bitperfect", "not")
        heads = {"dosya": "Dosya", "profil": "Profil", "durum": "Durum", "gain": "Gain dB",
                 "tp": "Çıktı TP", "bitperfect": "Bit-perfect", "not": "Not"}
        self.dsp_tree = ttk.Treeview(f, columns=cols, show="headings", height=8)
        for c in cols:
            self.dsp_tree.heading(c, text=heads[c])
            self.dsp_tree.column(c, width={"dosya": 260, "profil": 90, "durum": 150, "gain": 60,
                                          "tp": 80, "bitperfect": 70, "not": 320}[c], anchor="w")
        self.dsp_tree.pack(fill="x", padx=10, pady=8)

        lg = ttk.LabelFrame(f, text="İşlem günlüğü")
        lg.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.logbox = _text(lg, 8, state="disabled")
        self.logbox.pack(fill="both", expand=True, padx=8, pady=6)

    def _engine_options(self) -> engine.EngineOptions:
        label = self.dsp_profile.get()
        pid = next(k for k, v in PROFILE_LABELS.items() if v == label)
        return engine.EngineOptions(
            profile=pid, target_sr=int(self.dsp_sr.get()), bitdepth=int(self.dsp_bits.get()),
            peq_profile=self.dsp_peq.get(), fir_profile=self.dsp_fir.get(),
            soundstage_base=self.dsp_ssbase.get(), crossfeed=float(self.dsp_cf.get()),
            tp_limit_db=float(self.dsp_tp.get()),
            keep_source_format=not bool(self.dsp_lossy.get()),
            album_gain=bool(self.dsp_album.get()),
        )

    def _convert(self) -> None:
        src = Path(self.scan_dir.get())
        if not src.exists():
            messagebox.showerror("Yol yok", str(src))
            return
        files = analysis.collect_files(src)
        if not files:
            messagebox.showinfo("Dosya yok", "Girdi klasöründe ses dosyası yok.")
            return
        opts = self._engine_options()
        ok, free = config.ram_ok()
        if not ok:
            messagebox.showwarning("RAM eşiği",
                                   f"Serbest RAM {free} MiB; {config.RAM_MIN_FREE_MIB} MiB altına "
                                   "inince dönüştürme başlatılmıyor.")
            return
        self.dsp_tree.delete(*self.dsp_tree.get_children())
        self.prog["maximum"] = len(files)
        self.prog["value"] = 0
        out = Path(self.out_dir.get())

        def cb(i, n, r):
            self.after(0, lambda: self._dsp_row(i, n, r))

        def job(cancel):
            return engine.convert_batch(files, out, opts, progress_cb=cb, cancel=cancel)
        self.worker.run(job, f"{len(files)} dosya → {opts.profile}", self._convert_done)

    def _dsp_row(self, i: int, n: int, r: dict) -> None:
        self.prog["value"] = i
        self.prog_lbl.set(f"{i}/{n}")
        self.dsp_tree.insert("", "end", values=(
            Path(r["src"]).name, r.get("profile"), r.get("status"),
            r.get("gain_db", 0), r.get("out_true_peak_db"),
            r.get("bit_exact_to_source"), "; ".join((r.get("notes") or [])[:2])[:180]))

    def _convert_done(self, results) -> None:
        name = results[0]["profile"] if results else "is"
        rep = engine.write_job_report(results, f"ui_{name}")
        ok = sum(1 for r in results if str(r.get("status", "")).startswith("PASS"))
        self.log(f"dönüşüm bitti: {ok}/{len(results)} PASS — rapor {rep}")

    # ------------------------------------------------------------------- QUALITY LAB
    def _build_quality(self) -> None:
        f = getattr(self, "tab_quality")
        q1 = ttk.LabelFrame(f, text="Kaynak ↔ çıktı karşılaştırması")
        q1.pack(fill="x", padx=10, pady=10)
        r = ttk.Frame(q1); r.pack(fill="x", pady=6)
        self.q_src = tk.StringVar(value="")
        self.q_dst = tk.StringVar(value="")
        ttk.Label(r, text="Kaynak").pack(side="left")
        ttk.Entry(r, textvariable=self.q_src, width=44).pack(side="left", padx=4)
        ttk.Label(r, text="Çıktı").pack(side="left", padx=(10, 0))
        ttk.Entry(r, textvariable=self.q_dst, width=44).pack(side="left", padx=4)
        ttk.Button(r, text="KAYNAK", command=lambda: self._pickfile(self.q_src)).pack(side="left")
        ttk.Button(r, text="ÇIKTI", command=lambda: self._pickfile(self.q_dst)).pack(side="left", padx=4)
        ttk.Button(r, text="KARŞILAŞTIR", style="Accent.TButton", command=self._do_compare).pack(side="right")
        self.q_text = _text(q1, 12)
        self.q_text.pack(fill="x", padx=8, pady=(0, 8))

        q2 = ttk.LabelFrame(f, text="Kör dinleme (ABX) — ses seviyesi eşlenmiş çiftler")
        q2.pack(fill="x", padx=10)
        r2 = ttk.Frame(q2); r2.pack(fill="x", pady=6)
        self.abx_pure = tk.StringVar(value="")
        self.abx_cal = tk.StringVar(value="")
        self.abx_name = tk.StringVar(value="karsilastirma")
        ttk.Label(r2, text="PURE").pack(side="left")
        ttk.Entry(r2, textvariable=self.abx_pure, width=38).pack(side="left", padx=4)
        ttk.Label(r2, text="KALİBRE").pack(side="left", padx=(10, 0))
        ttk.Entry(r2, textvariable=self.abx_cal, width=38).pack(side="left", padx=4)
        ttk.Button(r2, text="PURE", command=lambda: self._pickfile(self.abx_pure)).pack(side="left")
        ttk.Button(r2, text="KALİBRE", command=lambda: self._pickfile(self.abx_cal)).pack(side="left", padx=4)
        ttk.Button(r2, text="ABX ÜRET", style="Accent.TButton", command=self._do_abx).pack(side="right")
        ttk.Label(q2, text="Kulakla dinleme yapılmadan hiçbir kalite artışı doğrulanmış sayılmaz. "
                          "A/B seviyesi sabit gain ile eşitlenir; sıkıştırma uygulanmaz.",
                  style="Warn.TLabel", wraplength=900).pack(anchor="w", padx=8, pady=(0, 8))
        self.abx_text = _text(q2, 6)
        self.abx_text.pack(fill="x", padx=8, pady=(0, 8))

    def _do_compare(self) -> None:
        s, d = self.q_src.get(), self.q_dst.get()
        if not (s and d) or not (Path(s).exists() and Path(d).exists()):
            messagebox.showerror("Dosya", "Her iki dosya da seçilmeli.")
            return

        def job(cancel):
            return quality.compare(s, d)
        self.worker.run(job, "kalite karşılaştırması", self._show_compare)

    def _show_compare(self, res) -> None:
        self.q_text.delete("1.0", "end")
        self.q_text.insert("1.0", _fmt(res))

    def _do_abx(self) -> None:
        p, c = self.abx_pure.get(), self.abx_cal.get()
        if not (p and c) or not (Path(p).exists() and Path(c).exists()):
            messagebox.showerror("Dosya", "PURE ve KALİBRE dosyaları seçilmeli.")
            return
        out = Path(self.out_dir.get()) / "abx"

        def job(cancel):
            return quality.abx_pair(p, c, out, name=self.abx_name.get() or "abx")
        self.worker.run(job, "ABX çifti", self._show_abx)

    def _show_abx(self, res) -> None:
        self.abx_text.delete("1.0", "end")
        self.abx_text.insert("1.0", _fmt(res))

    # ------------------------------------------------------------------- DEVICE MANAGER
    def _build_device(self) -> None:
        f = getattr(self, "tab_device")
        ttk.Label(f, text="Bu sekme salt okunurdur: iPod'a hiçbir yazma/silme/senkronizasyon buradan "
                          "yapılmaz. Cihaz işlemlerini iOpenPod içinde, sen onaylayarak yaparsın.",
                  style="Warn.TLabel", wraplength=1000).pack(anchor="w", padx=10, pady=(10, 4))

        top = ttk.Frame(f); top.pack(fill="x", padx=10, pady=6)
        ttk.Button(top, text="iPod'u algıla", style="Accent.TButton", command=self._detect).pack(side="left")
        ttk.Button(top, text="Yedeği kontrol", command=self._backup).pack(side="left", padx=8)
        ttk.Button(top, text="Senkron önizleme", command=self._preview).pack(side="left")
        ttk.Button(top, text="iOpenPod Başlat", command=self._launch).pack(side="left", padx=8)
        ttk.Button(top, text="Temizleme önizleme (salt okunur)", command=self._cleanup).pack(side="left")

        self.dev_text = _text(f, 9)
        self.dev_text.pack(fill="x", padx=10, pady=6)

        cols = ("dosya", "baslik", "sanatci", "album", "codec", "sure")
        heads = {"dosya": "Dosya", "baslik": "Başlık", "sanatci": "Sanatçı", "album": "Albüm",
                 "codec": "Codec", "sure": "Süre"}
        self.dev_tree = ttk.Treeview(f, columns=cols, show="headings", height=9)
        for c in cols:
            self.dev_tree.heading(c, text=heads[c])
            self.dev_tree.column(c, width={"dosya": 260, "baslik": 220, "sanatci": 160,
                                          "album": 180, "codec": 80, "sure": 60}[c], anchor="w")
        self.dev_tree.pack(fill="both", expand=True, padx=10, pady=6)

        ttk.Label(f, text=(
            "Güvenli temizleme / yükleme sırası:\n"
            "1. Yedek klasörünün (config.json → backup_dir) güncel olduğunu doğrula "
            "(bu uygulama silme yapmaz).\n"
            "2. iOpenPod'u aç → cihazı seç → Music sayfasında silinecek parçaları/albümleri işaretle.\n"
            "3. 'Draft all changes' önizlemesini oku: silme + veritabanı güncellemesi birlikte görünür.\n"
            "4. Lossy→AAC otomatik dönüşümünü KAPAT; metadata ve kapak korumasını doğrula.\n"
            "5. Sync'i başlat, bitince güvenli çıkar. iPod_Control/DCIM/Recordings klasörlerini elle silme."),
            wraplength=1000, foreground=MUTED).pack(anchor="w", padx=10, pady=(0, 10))

    def _detect(self) -> None:
        def job(cancel):
            return device.device_status()
        self.worker.run(job, "cihaz algılama", lambda st: self._dev_append("\n--- CİHAZ ---\n" + _fmt(st)))

    def _backup(self) -> None:
        def job(cancel):
            return device.backup_status()
        self.worker.run(job, "yedek kontrolü", lambda bk: self._dev_append("\n--- YEDEK ---\n" + _fmt(bk)))

    def _preview(self) -> None:
        def job(cancel):
            return device.sync_preview(None, self.out_dir.get())
        self.worker.run(job, "senkron önizleme", lambda p: self._dev_append("\n--- SENKRON ÖNİZLEME ---\n" + _fmt(p)))

    def _launch(self) -> None:
        if not messagebox.askyesno("iOpenPod", "iOpenPod penceresi açılacak. Senkronizasyon ve "
                                              "temizleme onayları sana ait — devam?"):
            return
        self._dev_append("\n--- iOpenPod ---\n" + _fmt(device.launch_iopenpod()))

    def _cleanup(self) -> None:
        def job(cancel):
            return device.cleanup_preview(limit=80)
        self.worker.run(job, "temizleme önizleme", self._fill_cleanup)

    def _fill_cleanup(self, res) -> None:
        self.dev_tree.delete(*self.dev_tree.get_children())
        for row in res.get("rows", []):
            self.dev_tree.insert("", "end", values=(
                Path(row["file"]).name, row.get("title") or "", row.get("artist") or "",
                row.get("album") or "", row.get("codec") or "",
                f"{(row.get('duration') or 0):.0f}s"))
        self._dev_append(f"\n--- TEMİZLEME ÖNİZLEME ---\ntoplam {res.get('total_files')} dosya, "
                         f"gösterilen {res.get('shown')}\n{res.get('warning', '')}\n")

    def _dev_append(self, text: str) -> None:
        self.dev_text.insert("end", text)
        self.dev_text.see("end")


def run() -> None:
    config.ensure_dirs()
    App().mainloop()


if __name__ == "__main__":
    run()
