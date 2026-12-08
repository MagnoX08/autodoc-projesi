# autodoc

AST tabanlı, LLM destekli README ve docstring üreticisi. Bağımlılık yok (yalnızca stdlib, Python 3.9+).

```bash
python -m autodoc ingest  PATH|https://git-url -o digest.txt        # gitingest benzeri
python -m autodoc readme  PATH|URL [--backend anthropic|openai|heuristic --model M --lang tr] -o README.md
python -m autodoc docstrings PATH [--write | --check] [--backend ... --model M]
python -m unittest discover -s tests -t .
```

LLM için: `ANTHROPIC_API_KEY` (anthropic) veya `AUTODOC_API_KEY` + `AUTODOC_BASE_URL` (OpenAI uyumlu, Ollama dahil); model `--model` / `AUTODOC_MODEL`.
