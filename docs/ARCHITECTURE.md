# Teknik Mimari Dokümanı — `autodoc` Çok Dilli Sürüm

## 1. Mimari Kararlar

### 1.1 Deterministik Gerçeklik vs. Anlam Ayrımı
- **Karar:** Parametre isimleri, tip ipuçları, dönüş değerleri (`return`/`yield`) ve fırlatılan istisnalar (`raise`) hiçbir zaman LLM'e bırakılmaz; Python için `ast` (`autodoc/analyze/python_ast.py`), diğer diller için `tree-sitter` / doğrusal-zamanlı fallback ayrıştırıcılar (`autodoc/analyze/regex_adapters.py`) tarafından çıkarılır.
- **Gerekçe:** LLM halüsinasyonlarının dokümantasyon güvenilirliğini bozmasını engellemek ve `validate_llm_output` ile imzada olmayan parametrelerin elenmesini garanti etmek.

### 1.2 Sıfır Zorunlu Bağımlılık Çekirdeği
- **Karar:** Çekirdek boru hattı (`ingest`, `analyze`, `llm`, `output`, `audit`, `eval`) yalnızca Python standart kütüphanesi (`ast`, `urllib.request`, `zipfile`, `difflib`, `unittest`, `concurrent.futures`) ile çalışır; `tree-sitter` opsiyonel hızlandırıcı/CST katmanı olarak entegre edilmiştir.
- **Gerekçe:** CI ortamlarında ve çevrimdışı/kısıtlı ortamlarda kurulum sürtünmesini sıfıra indirmek.

### 1.3 Tahribatsız Geri Yazma (`ast.unparse` Yasağı)
- **Karar:** Kaynak dosyalara docstring/yorum eklerken `ast.unparse` kullanılmaz. Bunun yerine satır numaraları üzerinden alttan yukarıya (bottom-up) satır ekleme yapılır; tek satırlı gövdeler (`def f(x): return x`) güvenli biçimde bölünür ve CRLF/LF satır sonları korunur.
- **Doğrulama:** Python dosyalarında her değişiklikten sonra `verify_python_ast_invariance` çalıştırılarak docstring'leri soyulmuş `ast.dump` çıktısının birebir aynı kaldığı doğrulanır.

### 1.4 Güvenlik ve Prompt Injection Savunması
- **Alım:** Yalnızca `https://` Git URL'lerine izin verilir (`protocol.ext.allow=never`, `--depth 1`, `--no-recurse-submodules`); symlink'ler, binary dosyalar ve ZIP bombaları (sıkıştırma oranı > 100x, path traversal) reddedilir.
- **LLM Sınırlandırması:** Depo kodu ve yorumları rastgele nonce etiketleri (`BEGIN_UNTRUSTED_REPO_DATA_<nonce>`) içine alınır. LLM çıktıları `validate_llm_output` ile taranarak kaynakta geçmeyen URL'ler ve kabuk/kod çalıştırma kalıpları (`rm -rf`, `curl | sh`, `os.system`, `eval(` vb.) engellenir.
- **Yazma Onayı:** `document` komutu varsayılan olarak yalnızca unified diff önizlemesi üretir; diske yazmak için `--write` (ve etkileşimli onay veya `--yes`) gerekir.

### 1.5 Değerlendirme Çerçevesi ve ROUGE Sınırlaması
- **Karar:** `autodoc/eval/benchmark.py` yalnızca metinsel benzerlik ölçen ROUGE skoruna dayanmaz; bunun yerine AST tabanlı **parametre halüsinasyon oranı**, **istisna halüsinasyon oranı**, **engellenen çıktı sayısı** ve **`--check` kapsam artışı** metriklerini ölçer.
- **Gerekçe:** ROUGE yüzeysel n-gram örtüşmesini ölçtüğü için, imzada olmayan bir parametreyi veya yanlış bir `Raises:` istisnasını akıcı bir cümleyle halüsinasyon olarak üreten bir model yine yüksek ROUGE puanı alabilir.

## 2. Açık Kalan Riskler ve Sınırlamalar

1. **Fallback Parser Kapsamı:** `tree-sitter` kurulu olmadığında devreye giren `RegexPolyglotAdapter`, karmaşık çok satırlı jenerik imzaları (ör. derinlemesine iç içe C++ şablonları veya karmaşık Rust `where` blokları) kaçırabilir. Çözüm: `pip install .[treesitter]` ile `tree-sitter-language-pack` etkinleştirilmesi.
2. **Dinamik Import Çözümleme:** `graph.py` içindeki import çözümleyici statik dosya eşleştirmesi yapar; çalışma zamanında dinamik olarak yüklenen modülleri (`importlib`, dinamik `require`) çözemez.
3. **Eskimiş Doküman Denetimi (`audit.py`):** Python dışı dillerde `raise`/exception akışı çıkarımı yapılmadığı için `stale_raises_doc` ve `stale_return_doc` kontrolleri şimdilik Python AST ground-truth ile sınırlıdır.

## 3. Canlı API Kota, Gizlilik, Lisans ve Senkronizasyon Notları

- **Güvenli Varsayılan & BYOK Gizliliği:** Varsayılan sağlayıcı `heuristic` tamamen çevrimdışı çalışır. Harici bir sağlayıcı (`gemini`, `openai`, `openai-compat`, `anthropic`) seçildiğinde CLI kullanıcıyı kaynak kod parçacıklarının üçüncü taraf uç noktaya gönderileceği konusunda uyarır; anahtarlar yalnızca ortam değişkenlerinden veya açıkça verilen `--env-file` üzerinden okunur ve asla önbelleğe/repoya yazılmaz.
- **Kota ve 429 Dayanıklılığı:** `--max-retries`, `--base-delay` ve `--fallback-heuristic` bayrakları ile geçici 429/ağ hatalarında ham traceback yerine temiz hata yönetimi ve isteğe bağlı deterministik fallback sağlanır.
- **Lisans & Çıktı Sorumluluğu:** Üretilen dokümantasyon/yorumlar hedef deponun lisansına tabidir; `--write` öncesi diff önizlemesi ve Python AST değişmezlik doğrulaması zorunludur.
- **Senkronizasyon / Yedekleme Klasörleri:** OneDrive/Dropbox gibi dosya senkronizasyon araçlarının aktif olduğu dizinlerde `.autodoc_cache/*.tmp` atomik yeniden adlandırma (`os.replace`) sırasında geçici kilit çakışmaları yaşanabilir; bu ortamlarda `--no-cache` kullanılması veya `.autodoc_cache/` dizininin senkronizasyondan hariç tutulması önerilir.
- **Canlı API Test Durumu:** Bu ortamda ağ erişimi kapalı olduğu için canlı harici API çağrısı yapılmamıştır; HTTP 429 backoff, JSON/fence çıkarımı, atomik önbellek ve `--fallback-heuristic` davranışları birim testleriyle deterministik olarak doğrulanmıştır.
