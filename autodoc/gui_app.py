from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from autodoc.ingest import ingest_source
from autodoc.llm.runner import create_provider, generate_docs_for_graph
from autodoc.output.checker import audit_graph, format_check_report, run_check
from autodoc.output.readme_gen import generate_readme
from autodoc.output.writer import apply_write_previews, build_write_previews


class AutodocGUI(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("autodoc v2 — Yerel Masaustu Arayuzu")
        self.geometry("920x680")
        self.minsize(780, 560)

        self.target_var = tk.StringVar()
        self.project_var = tk.StringVar(value="Autodoc Demo")
        self.lang_var = tk.StringVar(value="tr")
        self.provider_var = tk.StringVar(value="heuristic")
        self.model_var = tk.StringVar(value="gemini-2.5-flash")
        self.base_url_var = tk.StringVar(value="")
        self.api_key_var = tk.StringVar(value="")
        self.min_cov_var = tk.StringVar(value="50")
        self.fallback_var = tk.BooleanVar(value=True)
        self.write_var = tk.BooleanVar(value=False)

        self._last_readme_text = ""
        self._build_ui()

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 5}

        top = ttk.LabelFrame(self, text="Kaynak ve Ayarlar")
        top.pack(fill="x", **pad)

        ttk.Label(top, text="Klasor / Zip:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(top, textvariable=self.target_var).grid(row=0, column=1, columnspan=3, sticky="ew", **pad)
        ttk.Button(top, text="Klasor Sec", command=self._pick_dir).grid(row=0, column=4, **pad)
        ttk.Button(top, text="Zip Sec", command=self._pick_zip).grid(row=0, column=5, **pad)

        ttk.Label(top, text="Proje Adi:").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(top, textvariable=self.project_var, width=22).grid(row=1, column=1, sticky="w", **pad)

        ttk.Label(top, text="Dil:").grid(row=1, column=2, sticky="e", **pad)
        ttk.Combobox(top, textvariable=self.lang_var, values=["tr", "en"], width=6, state="readonly").grid(row=1, column=3, sticky="w", **pad)

        ttk.Label(top, text="Min Kapsam %:").grid(row=1, column=4, sticky="e", **pad)
        ttk.Entry(top, textvariable=self.min_cov_var, width=8).grid(row=1, column=5, sticky="w", **pad)

        ttk.Label(top, text="Saglayici:").grid(row=2, column=0, sticky="w", **pad)
        ttk.Combobox(
            top,
            textvariable=self.provider_var,
            values=["heuristic", "gemini", "openai-compat", "anthropic"],
            width=18,
            state="readonly",
        ).grid(row=2, column=1, sticky="w", **pad)

        ttk.Label(top, text="Model:").grid(row=2, column=2, sticky="e", **pad)
        ttk.Entry(top, textvariable=self.model_var, width=22).grid(row=2, column=3, sticky="w", **pad)

        ttk.Checkbutton(top, text="429 Fallback", variable=self.fallback_var).grid(row=2, column=4, sticky="w", **pad)
        ttk.Checkbutton(top, text="--write (Dikkat)", variable=self.write_var).grid(row=2, column=5, sticky="w", **pad)

        ttk.Label(top, text="BYOK Key:").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(top, textvariable=self.api_key_var, show="*", width=26).grid(row=3, column=1, sticky="w", **pad)

        ttk.Label(top, text="Base URL:").grid(row=3, column=2, sticky="e", **pad)
        ttk.Entry(top, textvariable=self.base_url_var, width=34).grid(row=3, column=3, columnspan=3, sticky="ew", **pad)

        top.columnconfigure(1, weight=1)
        top.columnconfigure(3, weight=1)

        actions = ttk.Frame(self)
        actions.pack(fill="x", **pad)

        self.buttons = [
            ttk.Button(actions, text="README Uret", command=lambda: self._run_bg(self._action_readme)),
            ttk.Button(actions, text="Docstring Onizle", command=lambda: self._run_bg(self._action_document)),
            ttk.Button(actions, text="Audit", command=lambda: self._run_bg(self._action_audit)),
            ttk.Button(actions, text="Check", command=lambda: self._run_bg(self._action_check)),
            ttk.Button(actions, text="README Kaydet", command=self._save_readme),
            ttk.Button(actions, text="HTML Onizle", command=self._open_html_preview),
        ]
        for idx, btn in enumerate(self.buttons):
            btn.grid(row=0, column=idx, padx=4, pady=4)

        self.status_var = tk.StringVar(value="Hazir (varsayilan: heuristic, cevrimdisi).")
        ttk.Label(self, textvariable=self.status_var).pack(fill="x", padx=10, pady=(0, 4))

        self.output_box = scrolledtext.ScrolledText(self, wrap="word", font=("Consolas", 10))
        self.output_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _pick_dir(self) -> None:
        selected = filedialog.askdirectory(title="Analiz edilecek klasoru sec")
        if selected:
            self.target_var.set(selected)

    def _pick_zip(self) -> None:
        selected = filedialog.askopenfilename(title="Zip arsivi sec", filetypes=[("Zip dosyasi", "*.zip")])
        if selected:
            self.target_var.set(selected)

    def _apply_env_overrides(self) -> None:
        key = self.api_key_var.get().strip()
        url = self.base_url_var.get().strip()
        if key:
            os.environ["GEMINI_API_KEY"] = key
            os.environ.setdefault("OPENAI_API_KEY", key)
        if url:
            os.environ["AUTODOC_BASE_URL"] = url

    def _set_busy(self, busy: bool, message: str) -> None:
        state = "disabled" if busy else "normal"
        for btn in self.buttons:
            btn.configure(state=state)
        self.status_var.set(message)

    def _append_output(self, text: str, clear: bool = False) -> None:
        def _write() -> None:
            if clear:
                self.output_box.delete("1.0", "end")
            self.output_box.insert("end", text + "\n")
            self.output_box.see("end")

        self.after(0, _write)

    def _run_bg(self, fn) -> None:
        target = self.target_var.get().strip()
        if not target:
            messagebox.showwarning("Eksik Secim", "Once bir klasor veya .zip dosyasi sec.")
            return
        self._set_busy(True, "Calisiyor...")

        def _worker() -> None:
            try:
                fn(Path(target))
                self.after(0, lambda: self._set_busy(False, "Tamamlandi."))
            except Exception as exc:
                self._append_output(f"[HATA] {exc}")
                self.after(0, lambda: self._set_busy(False, "Hata olustu."))

        threading.Thread(target=_worker, daemon=True).start()

    def _build_graph(self, target: Path):
        from autodoc.analyze.graph import analyze_repository
        ingested = ingest_source(str(target))
        try:
            graph = analyze_repository(ingested)
        except TypeError:
            graph = analyze_repository(str(target))
        if hasattr(graph, "symbols") and getattr(graph, "symbols"):
            return graph
        if hasattr(ingested, "graph") and getattr(ingested.graph, "symbols", None):
            return ingested.graph
        return graph

    def _generate_docs(self, graph):
        provider_name = self.provider_var.get().strip() or "heuristic"
        model = self.model_var.get().strip() or None
        lang = self.lang_var.get().strip() or "tr"
        provider = create_provider(provider_name, model=model)
        try:
            return generate_docs_for_graph(graph, provider=provider, lang=lang)
        except TypeError:
            return generate_docs_for_graph(graph, provider, lang)

    def _action_readme(self, target: Path) -> None:
        self._apply_env_overrides()
        graph = self._build_graph(target)
        suggestions = self._generate_docs(graph)
        project_name = self.project_var.get().strip() or "Autodoc Demo"
        lang = self.lang_var.get().strip() or "tr"
        try:
            md = generate_readme(graph, suggestions, project_name=project_name, lang=lang)
        except TypeError:
            md = generate_readme(graph, suggestions)
        self._last_readme_text = md
        self._append_output(md, clear=True)

    def _action_document(self, target: Path) -> None:
        self._apply_env_overrides()
        graph = self._build_graph(target)
        suggestions = self._generate_docs(graph)
        previews = build_write_previews(graph, suggestions)
        mode = "WRITE" if self.write_var.get() else "DRY-RUN"
        if self.write_var.get():
            applied = apply_write_previews(previews)
            count = len(applied) if hasattr(applied, "__len__") else len(previews)
        else:
            count = len(previews)
        diffs = [getattr(p, "diff", None) or getattr(p, "unified_diff", None) or str(p) for p in previews]
        header = f"[{mode}] {count} onizleme/dosya.\n"
        self._append_output(header + "\n".join(diffs or ["Degisiklik bulunamadi."]), clear=True)

    def _action_audit(self, target: Path) -> None:
        graph = self._build_graph(target)
        findings = audit_graph(graph)
        lines = [
            f"[{getattr(f, 'kind', 'stale')}] {getattr(f, 'file', '')}:{getattr(f, 'line', '')} ({getattr(f, 'symbol', '')}): {getattr(f, 'message', f)}"
            for f in findings
        ]
        self._append_output("\n".join(lines or ["Bayat dokuman bulunamadi."]), clear=True)

    def _action_check(self, target: Path) -> None:
        min_cov = float(self.min_cov_var.get().strip() or "50")
        graph = self._build_graph(target)
        report = run_check(graph, min_coverage=min_cov)
        try:
            text = format_check_report(report)
        except Exception:
            text = str(report)
        self._append_output(text, clear=True)

    def _open_html_preview(self) -> None:
        if not self._last_readme_text:
            messagebox.showinfo("Bos", "Once 'README Uret' ile cikti olustur.")
            return
        try:
            from autodoc.output import write_html_preview
            import tempfile
            raw_path = self.source_var.get().strip() if hasattr(self, "source_var") else ""
            base_name = Path(raw_path).stem if raw_path else "autodoc_readme"
            preview_path = Path(tempfile.gettempdir()) / f"{base_name}.preview.html"
            title = self.project_var.get().strip() if hasattr(self, "project_var") else "Autodoc Preview"
            write_html_preview(self._last_readme_text, preview_path, title=title or "Autodoc Preview")
            os.startfile(str(preview_path))
            self.status_var.set(f"Onizleme acildi: {preview_path.name}")
        except Exception as exc:
            messagebox.showerror("Onizleme Hatasi", str(exc))

    def _save_readme(self) -> None:
        if not self._last_readme_text:
            messagebox.showinfo("Bos", "Once 'README Uret' ile cikti olustur.")
            return
        out_path = filedialog.asksaveasfilename(
            defaultextension=".md",
            initialfile="README_demo.md",
            filetypes=[("Markdown", "*.md"), ("Tum dosyalar", "*.*")],
        )
        if out_path:
            Path(out_path).write_text(self._last_readme_text, encoding="utf-8")
            self.status_var.set(f"Kaydedildi: {out_path}")


def main() -> None:
    app = AutodocGUI()
    app.mainloop()


if __name__ == "__main__":
    main()

