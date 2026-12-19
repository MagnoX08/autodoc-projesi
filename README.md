# autodoc (Çok Dilli / Multilingual)

Tüm programlama dilleri ve dosya türleri için **AST/parser tabanlı**, güvenlik korumalı, deterministik ayrımı koruyan otomatik `README.md`, docstring/yorum ve Mermaid mimari diyagram üretim aracı.

## 4 Aşamalı Boru Hattı

1. **Alım (`autodoc/ingest.py`)**: Yerel dizin, `.zip` arşivi veya `https://` Git deposunu alır (`protocol.ext.allow=never`, `--depth 1`, `--no-recurse-submodules`). Binary dosyaları, symlink'leri ve boyut/adet sınırlarını aşan dosyaları atlar; ZIP bombası ve path traversal koruması uygular.
2. **Yapı Çıkarımı (`autodoc/analyze/`)**:
   - Python için `ast` modülünü ground-truth olarak kullanır (imza, tip ipuçları, `raise`, `return`, `yield`, dekoratörler, tek satırlı gövdeler).
   - JS/TS, Go, Rust, Java, C#, C/C++, SQL, YAML/JSON/TOML/Markdown için opsiyonel `tree-sitter` ve güvenli doğrusal-zamanlı fallback ayrıştırıcılar ile sembol/bağımlılık grafı çıkarır.
3. **Anlam Üretimi (`autodoc/llm/` & `autodoc/security.py`)**:
   - Sıfır maliyetli `heuristic` baseline, Gemini / OpenAI uyumlu uç nokta (`AUTODOC_BASE_URL`) ve Anthropic arayüzünü destekler.
   - Yapısal gerçekler AST/parser katmanından gelir; LLM yalnızca özet ve açıklama üretir.
   - Disk önbelleği (`.autodoc_cache/`), opsiyonel eşzamanlılık (`--concurrency`) ve HTTP 429 üstel geri çekilme (backoff) içerir.
4. **Çıktı, Denetim ve Geri Yazma (`autodoc/output/` & `autodoc/audit.py`)**:
   - `--lang tr` / `--lang en` ile `README.md` ve Mermaid bağımlılık diyagramı üretir.
   - Kaynak kodu `ast.unparse` ile bozmadan yalnızca satır ekler; CRLF/LF satır sonlarını korur ve Python'da docstring çıkarılmış `ast.dump` değişmezliğini doğrular.
   - `audit` / `--check` ile eskimiş dokümantasyonu ve kapsam oranını raporlayıp CI çıkış kodu (`0`/`1`) üretir.

## Hızlı Kullanım

```bash
# Birim testleri çalıştırma
python -m unittest discover -s tests -v

# Örnek çok dilli depo için Türkçe README ve Mermaid diyagramı üretme
python -m autodoc readme examples/polyglot_sample --lang tr

# Eksik docstring/yorumlar için diff önizlemesi (yazmadan önce)
python -m autodoc document examples/polyglot_sample --lang tr

# Onaylı geri yazma
python -m autodoc document examples/polyglot_sample --lang tr --write

# CI kapsam ve eskimiş doküman kontrolü
python -m autodoc check examples/polyglot_sample --min-coverage 70

# Heuristic baseline vs LLM halüsinasyon ve kapsam kıyaslaması
python -m autodoc eval examples/polyglot_sample --lang tr
```

## Gemini / Yerel LLM Yapılandırması

```bash
# Gemini OpenAI-uyumlu uç nokta (varsayılan)
set GEMINI_API_KEY=your_key
python -m autodoc readme examples/polyglot_sample --provider gemini --lang tr

# Yerel Ollama / vLLM veya özel OpenAI-uyumlu uç nokta
set AUTODOC_BASE_URL=http://localhost:11434/v1
set AUTODOC_MODEL=qwen2.5-coder:7b
python -m autodoc readme examples/polyglot_sample --provider openai-compat --lang tr
```

Masaustu arayuzu (Windows): Releases altindan AutodocGUI_Windows.zip indirip cikarin ve AutodocGUI.exe dosyasina cift tiklayin.
