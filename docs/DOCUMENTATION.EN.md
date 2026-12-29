# 📖 XTTS Studio AI — Documentation

**[English](./DOCUMENTATION.EN.md)** · **[Русский](./DOCUMENTATION.RU.md)**

This guide explains how to use XTTS Studio, what actually affects the result, and where to look when something goes wrong.

> Quick overview: **[README.EN.md](./README.md)** · **[README.RU.md](./README.ru.md)**  
> Glossary: **[GLOSSARY.md](./GLOSSARY.md)**  
> Source code: **[github.com/DreamSketcher/XTTS-Studio-AI](https://github.com/DreamSketcher/XTTS-Studio-AI)**

---

## Contents

1. [What the application does](#what-the-application-does)
2. [Quick start](#quick-start)
3. [Preparing a good reference](#preparing-a-good-reference)
4. [Practical workflows](#practical-workflows)
5. [How generation works](#how-generation-works)
6. [Quality presets and parameters](#quality-presets-and-parameters)
7. [RVC: models, previews, and cache](#rvc-models-previews-and-cache)
8. [Text processing](#text-processing)
9. [Queue, history, and batch processing](#queue-history-and-batch-processing)
10. [AI features and offline use](#ai-features-and-offline-use)
11. [CPU, CUDA, and performance](#cpu-cuda-and-performance)
12. [System environment and recovery](#system-environment-and-recovery)
13. [Files, caches, and settings](#files-caches-and-settings)
14. [Troubleshooting](#troubleshooting)
15. [Project architecture](#project-architecture)
16. [Development and tests](#development-and-tests)
17. [Licenses](#licenses)

---

## What the application does

**XTTS Studio** is a portable Windows application for local speech synthesis and voice cloning based on **XTTS v2**.

The basic workflow is:

```text
short voice sample + text → finished WAV or MP3
```

The following features work locally after installation:

- XTTS generation;
- reference processing;
- text normalization and chunking;
- task queue and generation history;
- local RVC conversion after an RVC model has been installed;
- local GGUF models through `llama-cpp-python`.

The application does not always need an internet connection. Internet access is used by cloud AI providers, RVC model search/download, local-LLM catalogue downloads, update checks, and installation of some optional components.

> **Important:** “offline” describes synthesis and installed local models. Online catalogues and cloud APIs require a network connection by design.

---

## Quick start

> **First start without Python.** Run `XTTS Studio.exe` or `Start_XTTS.bat` from the fully extracted application directory. When `python\runtime\python.exe` is missing, the script asks permission to download pinned Python 3.11.18 (~49 MB) from the python-build-standalone GitHub release, verifies SHA-256 and checks pip and Tk. It does not overwrite an existing runtime directory. After CPML consent, the app offers to install pinned base packages and CPU PyTorch into a staged environment; this can require several gigabytes and building some packages from source. After successful checks, a missing XTTS v2 model is offered separately (~1.9 GB). Declining stops the respective installation. RVC and llama.cpp remain optional and are installed separately on request. This new path still needs testing on real Windows with real network packages.
>
> **TTS and Visual C++ on Windows.** First setup keeps TTS 0.22.0: it downloads the official CPython 3.11 wheel from PyPI, verifies SHA-256 and the absence of native binaries, then adapts its compatibility tag for Windows. When the Cython module is absent TTS uses its own NumPy fallback, which does not need the Microsoft C++ compiler. Other source packages may still require build tools. TTS repair uses the same wheel; if files are locked by another process, close the application and retry recovery.

> **c10.dll / WinError 126.** PyTorch needs the Microsoft Visual C++ Redistributable **x64**, which is a runtime, not a compiler. If required DLLs are missing, the app offers the [official Microsoft installer](https://aka.ms/vs/17/release/vc_redist.x64.exe). Install it and start the app again (restart Windows if the installer requests it). WinError 126 can also have other causes; keep the log if updating the runtime does not help.

> **Progress and resume.** The Python installer shows the current stage, downloaded size and percentage. Pause/Resume preserves the partial archive; after an interruption, press Resume or restart the installer. Downloads resume if the server supports Range, otherwise they restart. FFmpeg also supports pause, cancellation with a retained partial file and retry. XTTS model downloads have pause and retain `.part` files; saved bytes are displayed on restart but remain unverified until the download passes its integrity check. If a server ignores Range, the existing prefix is preserved while the response is re-read and compared, so that prefix must be transferred again. A mismatched prefix stops without deleting the partial file. A file that fails its final check is kept separately as `.part.invalid-*`. Size and SHA-256 are checked before installation. Pause takes effect after the current network read (up to its timeout); extraction and verification cannot be interrupted. Pip installation shows a log and activity animation but does not support safe pause: pip may reuse its cache on retry, but per-package resume is not guaranteed.
>
> If setup reports another installation, find its window and wait. Older versions could run the installer without a window: in Task Manager inspect the PowerShell command line and terminate only the process running `bootstrap_runtime.ps1` if it is actually stuck. Do not delete `.runtime-bootstrap.lock`; the OS releases the lock when its process exits.

> **If setup fails:** record the error dialog and check local logs: `logs/bootstrap_runtime_error.log` (Python setup), `logs/startup_recovery_error.log` and `logs/recovery_pip_output.log` (dependencies), and `logs/launcher_output.log` (process output). Logs may not be created if the folder is unwritable; alternatively run `Start_XTTS.bat` to see console output. Logs may contain local paths; review them before sharing.

> Package versions are pinned but package hashes are not checked; build dependencies may be downloaded separately. FFmpeg/ffprobe 6.1.1 (for MP3) are offered separately (~59 MB, both files SHA-256 checked); a nearly complete archive from the previous version can still be resumed; WAV remains available if declined. Optional llama.cpp installation offers its missing dependencies, including `diskcache` 5.6.3: CVE-2025-69872 makes caches writable by untrusted users unsafe. The application does not use its own diskcache cache.
>
> Alternatively, [release v1.1.100](https://github.com/DreamSketcher/XTTS-Studio-AI/releases/tag/v1.1.100) offers `XTTS.Studio.7z.001` and `XTTS.Studio.7z.002`; place both together and extract `.001` using 7-Zip. The old small `XTTS-Studio-portable.zip` and new `XTTS-Studio-update.zip` are update archives, not complete builds with Python. The multipart archive has not been verified here on a new PC.

![Main window and generation](./screenshots/01_main_generation.png)

1. Unpack XTTS Studio into a path without Cyrillic characters.
2. Run `Start_XTTS.bat` for first-time setup, or `XTTS Studio.exe` when the runtime is already present.
3. On first launch, open the XTTS v2 license text and accept the CPML (see «First launch: XTTS v2 license screen (CPML)» below).
4. Select a voice reference of roughly **10–20 seconds**.
5. Enter your text.
6. Choose a preset.
7. Click **🚀 GENERATE**.
8. The result appears in `outputs/` and in the **🎵 Audio** window.

```text
✔ C:\XTTS\
✔ D:\Apps\XTTS-Studio\
✘ C:\Новая папка\XTTS\
```

### What `XTTS Studio.exe` is

`XTTS Studio.exe` is a lightweight Windows launcher that offers to bootstrap Python when the runtime is missing. It does not contain heavy AI models or core source logic; it stores the runtime launch environment configuration, paths to `python\runtime\python.exe` and `gui.py`, and startup parameters.

The launcher is tracked in Git (`!XTTS Studio.exe` in `.gitignore`) and included in release update payloads (`json/version.json`). If the portable folder layout or runtime paths ever change in future updates, the launcher executable is automatically updated on client installations. All application configurations and release manifests reside under the `json/` directory.

### How release updates work

The full release archive is required for the first installation or for a rare incompatible upgrade. Normal releases are installed by the client-side updater:

1. the application receives a list of changed files;
2. only those files are downloaded into temporary staging;
3. SHA256 is checked when a hash is present in the manifest;
4. files that will be replaced are backed up;
5. the update is applied and waits for a successful-start confirmation;
6. a failed startup can trigger rollback.

This means users do not need to download and unpack the multi-gigabyte portable archive for every normal release. A full reinstall is requested only when the installed version is below `min_app_version` or the portable folder layout changed incompatibly.

`XTTS Studio.exe` is part of the update manifest as well. If launch paths change, the updater replaces the launcher together with the other changed files.

### XTTS v2 engine: separate download

The application code and the voice engine are two independent components:

- the **code** is updated by the built-in updater (see above) or installed from the portable archive published on GitHub Releases;
- the **XTTS v2 engine** — the core model files (~1.9 GB, under `models/xtts_v2/`) — is not in the repository and is downloaded automatically on first launch.

If the engine is missing (or files are damaged) at startup, the app immediately shows the «⬇ Download XTTS v2 engine» dialog:

- **“Download”** — the files are fetched from the official Coqui repository on HuggingFace (`coqui/XTTS-v2`, pinned revision): SHA-256 for the `.pth` files, exact sizes for all files, JSON validation of config/vocab, atomic installation; interrupted downloads resume where they stopped on the next attempt;
- **“Later”** — generation is unavailable until the engine is installed; you can also place the files into `models/xtts_v2/` manually (same official source): `model.pth`, `speakers_xtts.pth`, `config.json`, `vocab.json`, `hash.md5`.

The engine is downloaded only once; files that are already valid are not re-downloaded. A full portable build still ships the engine — no download is then required. By downloading the engine you accept the CPML (see below).

### First launch: XTTS v2 license screen (CPML)

The XTTS v2 voice engine is distributed under the [Coqui Public Model License (CPML)](https://coqui.ai/cpml). On first launch the app shows a one-time «📜 Coqui Public Model License (CPML)» screen — press «Accept and continue» to accept the license. Speech generation is unavailable until you accept: the task fails with `CoquiTosNotAgreedError` and the app shows the same consent screen on top of the main window — you can then accept the license and press Generate again without restarting.

The consent check does not depend on importing `num2words`, `pydub`, `torch` or any other TTS dependency, and it runs before dependency recovery — a broken TTS stack never hides the license screen. A consent SAVE failure is reported directly in the dialog (check write access to `json/` and free disk space): consent counts as granted only after the flag file has been written.

**Where else you can confirm the license (at any time):**

- **⚙ Settings → 📜 XTTS v2 License (CPML) → Review / accept license** — status and re-review button;
- pressing **Generate** or starting batch processing without consent opens the confirmation before tasks are queued;
- delete `json/cpml_consent.json` and start the app again to see the screen again.

The consent flag is stored in `json/cpml_consent.json` (next to the app) and is never part of the release payload. If the app folder is read-only and consent cannot be saved, the dialog reports the error; startup does not continue without explicit consent.

If you prefer to consent explicitly via the environment (as the Coqui TTS documentation instructs), set `COQUI_TOS_AGREED=1` and restart the app:

```bat
set COQUI_TOS_AGREED=1
"XTTS Studio.exe"
```

This counts as explicit consent and is also persisted to `json/cpml_consent.json` (best-effort, `source: "env:COQUI_TOS_AGREED"`) so the state is visible and independent of how the app is launched (shortcut / cmd / scheduler).

To see the consent screen again, delete `json/cpml_consent.json` and start the app.

### First run on CPU

The application can run on CPU immediately. This is the most compatible mode, but long texts and RVC take more time.

### Enabling NVIDIA CUDA

If a compatible NVIDIA GPU is installed:

```text
⚙ Settings → Acceleration → install the GPU PyTorch variant
```

Do not install dependencies into system Python. XTTS Studio uses its own environment in `python/xtts_env`.

---

## Preparing a good reference

The reference recording affects the result more than most sliders.

A good sample contains:

- one speaker;
- 10–20 seconds of continuous speech;
- no music or other voices;
- little room echo, reverb, or aggressive denoising;
- no clipping;
- preferably the same language and a similar speaking style to the desired result.

Poor example: quiet speech under music in a large reverberant room.  
Good example: normal speech recorded 15–30 cm from a microphone in a quiet room.

### What the application does with a reference

`engine/reference_processor.py`:

1. creates a voice folder under `library/`;
2. converts the file to mono 24 kHz WAV;
3. trims a limited amount of silence from both ends;
4. processes at most 30 seconds;
5. applies compression and normalizes to roughly −16 dBFS;
6. saves `normalized.wav`;
7. estimates signal-to-noise ratio (SNR).

SNR ratings:

| SNR | Rating | Expected result |
|-----|--------|-----------------|
| ≥25 dB | excellent | clean and stable reference |
| 15–25 dB | good | normally sufficient |
| 8–15 dB | poor | possible noise, unstable timbre, or breathing artifacts |
| <8 dB | bad | record a cleaner sample if possible |

A previously prepared `library/<voice>/normalized.wav` is not normalized again. This prevents compression from accumulating every time the voice is selected.

---

## Practical workflows

### 1. An audiobook chapter

1. Choose a clean, calm reference.
2. Start with the **Narrative** preset.
3. Paste the whole chapter.
4. Keep QC enabled.
5. After generation, use the waveform in **History** to inspect questionable places.
6. Use **↩** to return the text of a history item to the editor and regenerate only the problematic part.

The application splits the text into chunks and merges them with pauses. The UI has no hard text-length limit, but processing time, RAM use, and cache size grow with the input.

### 2. A character voice through RVC

1. First make sure the XTTS output is intelligible without RVC.
2. Enable RVC and select an installed `.pth` model.
3. Test it with the separate parameter-preview button.
4. Adjust Pitch shift.
5. Adjust Index only if the matching `.index` exists.
6. Compare the result with RVC disabled, not only with the website demo.

If the base XTTS audio is unintelligible, RVC normally will not repair pronunciation. It changes the timbre of audio that has already been generated.

### 3. Multiple TXT files

Use batch processing for multiple chapters, dialogue files, or ad variants. Every item enters the same queue with its own text and selected settings. A task can be cancelled before it starts or while it is running.

### 4. Russian text with numbers and abbreviations

Example:

```text
В 2026 году А. С. Пушкин не мог пользоваться GPU, API и OpenAI.
```

Before XTTS, the text goes through normalization, pronunciation rules, and safe chunking. Initials such as `А. С. Пушкин` should not become three separate sentences.

### 5. Narration with AI Conductor

Conductor is useful when one long text contains different scenes: a calm introduction, dialogue, and an emotional ending. It can assign different parameters and pauses to individual chunks. For a uniform technical text, a normal preset is often more predictable.

---

## How generation works

```text
reference
  → conversion / normalization / SNR
  → speaker embedding and embedding cache

text
  → optional AI preprocessing
  → normalizer
  → pronunciation dictionary
  → chunker
  → optional AI Conductor / prosody / smart pauses

each chunk
  → XTTS
  → QC and optional retry
  → optional RVC
  → chunk cache

final output
  → merge with pauses
  → loudness normalization
  → optional de-esser
  → WAV or MP3
```

### What a chunk is

A chunk is a small piece of text generated independently by XTTS. `TextChunker` uses approximately:

```text
minimum: 50 characters
target:  150 characters
maximum: 175 characters
```

The split is selected around punctuation. The chunker also tries not to leave standalone conjunctions such as “and”, “but”, or relative words at a boundary.

### QC

When `qc_enabled` is active, a rejected chunk can be generated up to three times. Checks include suspicious repetition and implausible duration.

### Chunk cache

Text generated with the same voice and parameters can be reused. The cache key includes RVC settings, so an XTTS-only result is not confused with an RVC-processed result.

---

## Quality presets and parameters

XTTS Studio includes four presets:

| Preset | Typical use |
|--------|-------------|
| **High Quality** | general starting point |
| **Narrative** | books, lectures, calm voice-over |
| **Dynamic** | videos, short ads, energetic delivery |
| **Expressive** | emotional lines and scenes; needs a suitable reference |

Each preset stores its own values. Changing Narrative does not have to change Dynamic.

Settings tabs:

- **RVC** — model, Index, Pitch shift, f0;
- **Trim** — trim mode and amount;
- **Output** — WAV/MP3, QC, de-esser;
- **XTTS** — temperature, top_p, top_k, repetition penalty, speed, prosody.

Preset values are stored under `quality_params` in `settings.json`. Saving uses read-modify-write, so unrelated theme and UI keys should not disappear.

### A controlled way to tune parameters

![Quality settings](./screenshots/04_quality_settings.png)

1. Start with the preset defaults.
2. Change one parameter at a time.
3. Compare on the same short text.
4. Test a question, a statement, and a longer sentence before judging a voice.
5. Theme/layout presets are for UI appearance; voice-generation values belong to quality presets.

### Default values for the "High Quality" preset

Factory defaults (source: `engine/gui/presets.py`). Helps you understand the scale of each parameter without launching the app.

| Parameter | Default | Range |
|-----------|---------|-------|
| Temperature | 0.70 | 0.10–1.00 (higher — more varied, lower — more stable) |
| Top P | 0.30 | 0.10–1.00 (nucleus sampling) |
| Top K | 80 | 10–100 (how many top variants the model considers) |
| Repetition Penalty | 13.0 | 1.0–20.0 (penalty for repeats) |
| Speed | 1.0 | 0.75–2.25 (1.0 — normal speech rate) |
| Prosody | 0.0 | 0.0–2.0 (expressiveness/intonation) |

Other presets ("Narrative", "Dynamic", "Expressive") have their own values in `engine/gui/presets.py` (the `build_quality_params`/`reset` function).

---

## RVC: models, previews, and cache

RVC is a second processing stage: it receives a WAV generated by XTTS and changes its timbre. In this project RVC runs **for every chunk accepted by QC**. If RVC fails, the whole job is not discarded: the original XTTS chunk is kept.

### Model files

```text
models/rvc/<name>.pth       required model weights
models/rvc/<name>.index     optional feature index
```

- `.pth` is always required;
- `.index` can improve similarity for models trained with an index;
- the Index slider cannot provide the expected effect without a matching `.index`;
- a model of unknown origin may still sound poor regardless of its epoch count.

### Model catalogues

The browser contains:

| Section | Data source |
|---------|-------------|
| **★ Curated** | local seed and `catalog_cache.json`; available offline |
| **🆕 New** | first page of the public voice-models.com catalogue |
| **🔥 Top** | public `/top` section |
| Search | local entries plus live voice-models.com search |

The network catalogue is a convenient index, not a quality or license guarantee.

Row actions:

- **▶ / ■** — play/stop a demo;
- **⬇** — download a direct `.pth` or `.zip`;
- **✕** — cancel a download;
- **🔗** — open the model page when no direct file is available;
- **🗑** — delete a local model and its matching `.index`.

### Two different previews

A **catalogue demo** is a finished example supplied by the model source. It helps identify the general timbre, but it does not show how the model will process your own reference.

The **parameter preview** beside the model selector performs a real local RVC pass:

- source: the first 6 seconds of the current voice reference;
- current Index, Pitch shift, and f0 method are used;
- rendering runs in the background;
- an identical combination is reused from cache;
- up to six recent variants are kept per model;
- if parameters change during rendering, the stale result is not played automatically.

This is the most useful way to compare parameters on your own source voice.

### Practical tuning

![RVC browser with preview](./screenshots/02_rvc_browser.png)

- **Pitch shift**: change it one semitone at a time until the result sounds natural. `+12` and `−12` are octave shifts, not universal “gender” presets.
- **Index**: start around the middle of the range. Excessive values may strengthen artifacts; without `.index` it will not help.
- **f0 method**: `rmvpe` is a reasonable default. Alternatives are useful when one model tracks the source pitch poorly.

### Cache and metadata

| Path | Contents |
|------|----------|
| `.preview_cache/` | short demos from the website |
| `.parameter_preview_cache/<model>/` | WAV variants of your parameter preview |
| `.metadata/<model>.json` | model page, URL, author, and local preview path |
| `catalog_cache.json` | catalogue cache |

The **🧹** button calls `clear_rvc_cache()`. It removes orphan previews, temporary files, and interrupted downloads. It does not remove installed `.pth`, `.index`, or previews attached to an installed model. Model-specific cache is removed together with the model.

### A local model has no ▶ button

A `.pth` file does not contain demo audio. For an older download, the application tries to restore metadata from the seed, New/Top catalogues, and the current search results. If no match is found, the model remains usable for conversion but preview is unavailable.

---

## Text processing

| Stage | Purpose | Example |
|-------|---------|---------|
| `normalizer.py` | numbers, dates, abbreviations, safe characters | `2026` → words |
| `word_replacer.py` | user-defined and automatically discovered pronunciations | `GPU`, brand names, foreign terms |
| `chunker.py` | splits long text into safe parts | does not treat `А. С. Пушкин` as three sentences |
| `prosody_layer.py` | semantic pauses and emphasis | a list, contrast, or conclusion |
| `smart_pauses.py` | pause duration during merge | a period is longer than a comma |

Dictionary priority:

```text
builtin → auto → ai_corrected → custom
```

A custom rule has the highest priority. Backups are created before changes; up to 30 are retained.

When AI Conductor is active, normal prosody/smart pauses are skipped because pauses come from `conductor_map`.

---

## Queue, history, and batch processing

### Queue

`TaskManager` runs tasks sequentially in a worker thread. Cancelling the current task sets a flag checked inside `run_tts`. A queued task can be marked cancelled before it starts.

When the application closes, the manager:

- cancels the current task;
- drains waiting tasks;
- wakes a blocked `queue.get()` with a sentinel;
- waits for the worker with a timeout.

### History

![History with waveform](./screenshots/03_history_waveform.png)

`history.json` stores the last **100** generations: date, text, voice, preset, output path, duration, and chunk count.

In the History window:

- each card contains its waveform;
- clicking the waveform seeks;
- **▶ / ■** plays and stops;
- volume is next to playback;
- **↩** returns the text to the editor.

### Batch processing

Batch mode is intended for multiple TXT files. It uses the same queue and quality parameters as normal generation.

---

## AI features and offline use

### What may use the network

| Action | Internet required? |
|--------|--------------------|
| XTTS with a local reference | no |
| RVC with an installed model | no |
| RVC catalogue/search/download | yes |
| Cloud AI provider | yes |
| Installed local GGUF model | no |
| Update checks / CUDA component installation | yes |

### AI preprocessing

When AI edit is enabled, raw text is sent to the selected AI provider before the local normalizer runs. If AI is unavailable, the function should return the original text rather than aborting TTS.

### AI Conductor

Conductor can:

- assign parameters per chunk;
- set `pause_after_ms`;
- add pronunciation corrections;
- rewrite the text style when rewrite is enabled.

For maximum privacy, use a local GGUF model or disable AI features.

### API settings

Keys are stored in `gpt_settings.json`. Providers can form a fallback chain: active → other configured built-ins → custom. Never publish `gpt_settings.json` with real API keys.

### AI providers: catalogue, live model loading and state tracking

The **AI Settings → Cloud and custom API providers** tab manages every AI provider in the app:

- **Built-in catalogue (21 providers)**: Groq, OpenRouter, Together AI, Mistral, DeepInfra, OpenAI, Anthropic (Claude), Google Gemini, DeepSeek, xAI (Grok), Cerebras, SambaNova, Fireworks, Novita, Hyperbolic, NVIDIA NIM, Chutes AI, VseGPT, AITUNNEL, ProxyAPI and local Ollama / LM Studio. The list is **not fixed forever**: actual models are fetched automatically from each provider's `GET /v1/models` endpoint (OpenAI format `{"data":[{"id":…}]}`; the Gemini format `{"models":[{"name":…}]}` is supported as well).
- **Automatic model loading**: opening the page, expanding a provider card or pressing «🔄 Refresh models» updates the list in the background; results are cached in `json/provider_cache.json` (24-hour TTL, timestamp always visible). If the endpoint is unreachable, the last good list is shown with an error marker. Built-in seed lists cover the fully-offline case.
- **Provider state tracking**: every check (key/models/network) is recorded in `provider_cache.json` and shown on the card (🟢 working / 🟠 rate limit 429 / 🔴 key rejected · network unavailable · model-list error / ⬜ unchecked). «🔄 Check all» polls every configured provider via its `/models` endpoint without spending tokens.
- **Custom providers**: «➕ Add provider» (form with URL, models, fallback, extra headers and an **optional models-list URL**) or «🌐 Catalogue» for one-click add with auto model loading. The models endpoint can be filled via «🔄 Load models from endpoint» right in the form; when empty it is derived automatically (`…/chat/completions` → `…/models`). Catalogue and custom providers join the fallback chain like built-ins.
- **Probe ALL models with one key**: the «🔍 Probe models» button on the provider card pings every model in its list (1 token each, may cost a fraction of a cent on paid models) and marks the result 🟢/🔴/🟠. Models confirmed gone (404) are automatically skipped by the AI fallback chain.
- **Automatic model discovery**: the AI chain (primary → fallback → up to 5 live models from the cache) skips models removed by the provider — a working model is found automatically without manual settings changes.
- `json/provider_cache.json` never contains keys — only model ids, timestamps, health states and error texts; it is safe to delete (it will be recreated).

---

## CPU, CUDA, and performance

| Mode | Advantages | Limitations |
|------|------------|-------------|
| CPU | works on most systems; no NVIDIA required | XTTS, RVC, and local LLM are significantly slower |
| CUDA | faster XTTS and some local workloads | requires a compatible NVIDIA GPU and matching PyTorch |

Practical advice:

- test a short sentence first;
- start a chapter or batch only after the short test succeeds;
- RVC adds a separate stage for every chunk;
- parameter preview may take several seconds on CPU;
- a stationary progress bar does not always mean a hang: model loading and the first inference are the slowest steps;
- do not manually install a different torch build over the portable environment.

---

## System environment and recovery

![Startup recovery / diagnostics](./screenshots/05_startup_recovery.png)

XTTS Studio does not use system Python. Managed packages are installed into:

```text
python/xtts_env/Lib/site-packages
```

Build files and the shared pip cache live in `python/temp` and `python/pip_cache`. Torch, RVC, and llama.cpp use these locations together, so multiple installers must not run at the same time.

The public facade is `engine/env_core/__init__.py`. It re-exports hardware detection, Torch/llama.cpp/RVC installers, diagnostics, cleanup, and recovery.

| Area | Main public API |
|------|-----------------|
| Hardware | `detect_cpu`, `detect_gpu`, `PYTHON_EXE`, `PROJECT_ROOT` |
| Torch | `install_torch`, `uninstall_torch`, `torch_status`, `cancel_install_torch`, checkpoints, broken variants |
| llama.cpp | `install_llama_cpp`, `uninstall_llama_cpp`, `llama_cpp_status`, `resolve_backend`, startup state |
| RVC | `install_rvc`, `uninstall_rvc`, `rvc_status` |
| Diagnostics | `run_full_diagnostics`, `scan_for_garbage`, `finalize_deletion`, `run_error_recovery`, cache helpers |

### CPU and GPU detection

`engine/env_core/cpu_gpu.py` collects hardware information without importing heavy ML libraries.

**CPU**

- uses `py-cpuinfo`;
- can install that small pure-Python package into the bundled `site-packages` if it is missing;
- reads CPU name and AVX, AVX2, FMA/FMA3, and F16C flags;
- these flags control which instructions are disabled for a local CPU build of `llama-cpp-python`.

**GPU**

- NVIDIA is detected through `nvidia-smi`;
- GPU name, reported CUDA version, and VRAM are collected;
- AMD/Intel are detected through PowerShell/WMI;
- AMD/Intel VRAM is also read from the 64-bit registry value because `Win32_VideoController.AdapterRAM` is limited to 32 bits.

An AMD/Intel GPU does not provide CUDA. In this project Torch GPU acceleration means NVIDIA CUDA, while local llama.cpp may separately use Vulkan on AMD/Intel.

### Torch installation

`engine/env_core/torch_setup.py` manages a matching package set:

```text
torch       2.2.2
torchaudio  2.2.2
torchvision 0.17.2
```

The installer supports `cu121` (official CUDA 12.1 wheels for NVIDIA) and `cpu`. The CUDA version reported by `nvidia-smi` describes driver capability, not an installed toolkit or a guarantee of operation. CUDA requires a driver reporting at least CUDA 12.1 and a detectable compute capability. Blackwell devices (compute capability 10.x/12.x) are incompatible with this frozen stack; the installer does not silently upgrade it.

The installer downloads wheels and dependencies with `requirements.txt` constraints, copies the entire target `site-packages`, and runs `pip --target --upgrade` **inside the copy**. Versions, imports and, for GPU, a CUDA operation are checked before and after promotion. Errors or cancellation trigger rollback; if the process dies between renames, the journal is recovered before the GUI starts. Do not delete `.xtts-torch-transaction.json` or its backup manually if recovery reports an error.

The two directory renames are not an atomic exchange for external readers. Recovery cannot be guaranteed after disk failure or sudden power loss. Allow extra disk space for a complete environment copy and the wheels, and use a filesystem supporting directory renames; symlinks and junctions inside the environment are unsupported. On Windows, locked files can prevent promotion or rollback: close other processes and restart the app. Cancellation during copying takes effect after the current copy completes.

The inter-process lock covers cooperating in-app installers and cleanup, not external pip, scripts, or programs that do not take the same lock. PyTorch, RVC and llama.cpp installation and removal use a staged copy, checks and rollback. Other individual-package recovery paths are not yet transactional. Direct pip repair in the legacy `XTTS_DIAG.bat` has been disabled; use the application settings. Resume rechecks dependencies rather than continuing a partial write.

Isolated tests do not replace validation on Windows, a real GPU, and actual XTTS/RVC models. If compute capability cannot be determined CUDA installation stops with an error.

Sources: [official PyTorch versions](https://pytorch.org/get-started/previous-versions/), [NVIDIA driver compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html).

### Local llama.cpp installation

`engine/env_core/llama_setup.py` chooses its backend independently from Torch:

| Hardware | Preferred backend |
|----------|-------------------|
| NVIDIA + CUDA | CUDA prebuilt wheel |
| AMD / Intel | Vulkan prebuilt wheel |
| no GPU detected | CPU build |

The CPU variant may be built from source. `build_cmake_args()` disables AVX/AVX2/FMA/F16C instructions that the detected CPU does not support, and compilation uses the available cores.

`llama_cpp_status()` first checks package integrity (`__init__.py`, `llama.py`, `llama_cache.py`), then imports it in a separate process. An incomplete directory is treated as an interrupted installation, not a working package.

Installation uses a staged environment. GPU builds must report `llama_supports_gpu_offload()`; when a GGUF model is available, the installer also creates `Llama(..., n_gpu_layers=-1)`. Without a model it warns that initialization was not tested. These checks alone do not establish how many layers actually run on the GPU. A failure rolls back rather than silently installing CPU. A documented CUDA wheel index is selected conservatively using driver capability and compute capability, not by equating driver and wheel versions; wheel availability for a particular platform is not guaranteed. Source: [llama-cpp-python](https://pypi.org/project/llama-cpp-python/).

Interrupted state is stored in `.llama_install_checkpoint.json`; the successful backend is stored in `.llama_installed_backend.json`. An orphan checkpoint is cleared automatically when the library already works.

After separate consent, missing pinned direct dependencies including `diskcache` 5.6.3 are installed before the wheel with `--no-deps`. diskcache uses pickle and is vulnerable to cache tampering by untrusted writers (CVE-2025-69872); protect the cache directory and do not use untrusted cache files. The application does not use its own diskcache cache. The installer checks direct mandatory dependency metadata and versions in the target before and after promotion and runs the import in an isolated subprocess (`-I -S`); a failure rolls back. This does not fully verify transitive dependencies, file integrity or security. Do not modify the live environment during an operation. `diskcache` was intentionally removed from the base due to pickle-cache risks (see `SECURITY_BASELINE.md`).

During a long CPU build, a watchdog checks file activity. During pip, cancellation does not kill pip alone: the installer holds the lock and waits for pip and its output to finish before discarding the staged copy. This can take a long time or hang if the build hangs. Cancellation during copying or verification is only observed between steps. A forcibly terminated application or independently detached children are not protected by this mechanism; Windows builds have not been tested.

### RVC environment installation

`engine/env_core/rvc_setup.py` installs `rvc-python` and its dependency tree into the same portable environment.

Why this is more involved than a normal `pip install`:

- fairseq often requires compilation on Windows;
- old dependency metadata contains incompatible strict pins;
- `pip --target` does not always recognize Torch already present in the target;
- a naive install could download multi-gigabyte CUDA Torch again;
- the running application may temporarily lock `.pyd`/DLL files.

The installer:

- detects the installed Torch build (`cpu`, `cu121` or an existing `cu128`) and reuses the same package index;
- creates dynamic constraints from versions actually present in `site-packages`;
- installs `rvc-python --no-deps`, then reads real `Requires-Dist` entries from its METADATA;
- uses prebuilt fairseq wheels for Windows Python 3.10/3.11/3.12 when available;
- avoids installing the obsolete `dataclasses` backport over Python 3.11;
- installs fairseq/sacrebleu dependencies separately while preserving shared `portalocker`;
- force-restores compatible NumPy and PyYAML;
- installs into a staged copy without retrying a failed update without `--upgrade`;
- attempts to install only known missing modules with frozen versions;
- finally verifies `from rvc_python.infer import RVCInference` in a separate process.

Before and after promotion, RVC checks versions of already installed pinned distributions and the working Torch stack. Version metadata is not a full integrity check: same-version file changes and unpinned packages are not independently verified.

`uninstall_rvc()` removes only RVC files and retains shared dependencies, including fairseq, Hydra and PyAV.

**Real case:** RVC is installed into a CPU environment. Dynamic constraints pin the existing `torch+cpu`, preventing pip from replacing it with `cu128` and downloading several gigabytes again.

### Full diagnostics

`run_full_diagnostics()` checks 11 components in **one isolated subprocess**:

```text
critical:
  numpy, torch, torchaudio, torchvision, TTS,
  soundfile, pygame, customtkinter, num2words

optional:
  llama_cpp, rvc_python
```

An optional component can simply be absent. That is a normal state and does not block base XTTS startup. `get_optional_status()` distinguishes `ok`, `not_installed`, and `broken`; only the last state should be reported as an actual failure.

Isolation is also important for recovery. Importing Torch/TTS inside the GUI process may keep `.pyd` and DLL files locked on Windows; a finished subprocess releases them before pip repair begins.

If NumPy fails, dependent Torch/TTS checks are marked `SKIPPED`: repair the root cause before reinstalling everything else.

A fully successful result is cached in `.env_diagnostics_cache.json`. The cache remains valid only while these values match:

- Python executable path;
- `site-packages` mtime;
- number of entries in `site-packages`.

Diagnostics does not automatically delete the `dataclasses` backport; removal is part of an explicit recovery operation.

`clear_diagnostics_cache()` forces the next check to run again. `clean_pip_download_cache()` removes the shared `python/temp` and `python/pip_cache` for Torch, RVC, and llama.cpp; it must not be used during an active installation.

### Garbage scan and quarantine

`scan_for_garbage(mode="fast" | "deep")` does not delete candidates immediately.

Flow:

1. run baseline diagnostics;
2. scan `python/temp`, `python/pip_cache`, `logs`, `__pycache__`, `.pytest_cache`, and known temporary extensions;
3. exclude `models`, `outputs`, `library`, `reference`, and `.git` from the broad project scan;
4. move candidates to `python/xtts_env/Quarantine`;
5. run diagnostics again;
6. restore files automatically and mark them unsafe if a new failure appears;
7. permanently remove only the confirmed list through `finalize_deletion()`.

**Fast** mode reuses the known-safe cache and skips new unknown files.  
**Deep** mode tests the full candidate set through quarantine and post-scan diagnostics.

Safe/unsafe/deleted history is stored in `.known_safe_files.json` and later used by recovery.

### Dependency recovery

`run_error_recovery()` maps deletion history to packages and pinned versions from `requirements.txt`, then checks the live environment before installing anything. A working package is not reinstalled merely because an old deletion record still exists.

Special cases:

- RVC recovery delegates to specialized `install_rvc()`;
- Torch variant is inferred from installed metadata and saved backend state;
- working Torch is not downloaded again while repairing SoundFile or torchvision;
- incompatible PyAV (`av.logging`) is repaired before/after torchvision;
- pip exit code 0 is not enough — imports are tested again;
- the shadowing `dataclasses` backport is removed both before and after recovery;
- full output is stored in `logs/recovery_pip_output.log`.

**Real case:** garbage cleanup removed an `av`-related file and torchvision stopped importing. Recovery repairs the compatible PyAV build and checks `av.logging`; if torchvision imports again, its wheel is not downloaded unnecessarily.

### Diagnostics before the main window (`gui.py`)

`gui.py` does more than call `mainloop()`. Before heavy GUI and Torch imports, it runs a startup preflight so damaged packages can be replaced before the current process locks their DLL/PYD files.

| Function | Responsibility |
|----------|----------------|
| `_acquire_single_instance_lock()` | prevent a second instance through a Windows named mutex; fallback to `%TEMP%/XTTS Studio.lock` |
| `_show_already_running_error()` | show a clear dialog when another instance owns the lock |
| `_log_startup_error()` | write startup-recovery traceback to `logs/startup_recovery_error.log` |
| `_show_startup_install_window(variant)` | install/resume the selected Torch build before the main GUI, with progress and install lock |
| `_show_startup_recovery_window(broken_packages)` | repair critical packages before importing the main application |
| `_run_scan_with_splash(diagnostics_fn)` | run diagnostics in a background thread under a minimal Tk splash without CustomTkinter/PIL |
| `_ensure_dependencies_before_startup()` | process startup flags, run diagnostics, separate critical/optional, and offer recovery |
| `main()` | check previous-update health, create the main window, and enter Tk mainloop |

#### Why the single-instance lock exists

On Windows the application first creates `Global\\XTTS_Studio_Single_Instance_Mutex`. If that fails, it uses a cross-platform file lock containing the PID.

This prevents two processes from modifying these resources simultaneously:

- `settings.json` and `theme_settings.json`;
- queue/history data;
- portable `site-packages`;
- installer checkpoints and caches.

If no window is visible but the lock is held, the dialog asks the user to inspect the tray or Task Manager instead of starting a second process.

#### Startup order

```text
add bundled site-packages to sys.path
  → single-instance lock
  → Cyrillic-path check
  → CPML consent (license screen, no TTS imports)
  → startup install flags
  → optional safe Torch install before GUI
  → isolated full diagnostics under Tk splash
  → broken critical only → recovery prompt
  → import updater and main_window
  → updater.check_startup_health()
  → create_main_window()
  → confirm_update_success() after the complete UI is built
  → mainloop()
```

A comment in `main()` calls `check_startup_health()` the first update operation. Process-wide, lock/path/CPML consent/environment preflight has already run before `main()` is entered. This is intentional: recovery must happen before heavy imports.

#### Safe Torch installation before GUI imports

When `settings.json` contains `install_variant_on_startup`, `_ensure_dependencies_before_startup()`:

1. clears the one-shot flag;
2. opens the lightweight `_show_startup_install_window()`;
3. acquires the shared install lock;
4. runs `install_torch(..., resume=True, variant=...)` in a worker thread;
5. parses percentages and `MB / MB` from pip output for the progress bar;
6. releases the lock before closing the window;
7. opens the regular environment settings afterwards.

This allows Torch files to be replaced before TTS/GUI modules import and lock them.

#### Startup recovery for critical components

The normal startup scan runs through `_run_scan_with_splash()`. The splash uses only standard `tkinter` and `colorsys`, so it can still appear when `customtkinter` or PIL is damaged. If even the splash cannot be created, diagnostics still runs without it.

`_ensure_dependencies_before_startup()` evaluates `get_broken_critical()`:

- all critical components healthy → continue startup;
- missing `llama_cpp` or `rvc_python` → no recovery prompt;
- broken critical component → show the list and request recovery confirmation;
- declining recovery exits because starting GUI/TTS without a critical package is considered unsafe.

`_show_startup_recovery_window()` records the damaged package names in recovery history, acquires the install lock, and calls `run_error_recovery()` in a background thread. Real pip output is stored independently from the window. A failure of startup recovery itself is also written to `logs/startup_recovery_error.log`.

**Real case:** `customtkinter` is damaged. The full main GUI cannot be imported safely, but the minimal Tk splash and recovery window do not depend on CustomTkinter, so the package can be repaired before `main_window` is created.

#### Connection to safe updates

After preflight, `main()` calls `updater.check_startup_health()`:

- normal startup → `ok`;
- first startup after update → `first_attempt`;
- another startup without confirmation → rollback and `rolled_back` status.

`create_main_window()` calls `confirm_update_success()` only after the UI has been built completely. An update is therefore not accepted when the application crashes between file replacement and a ready main window.

---

### Important environment files

| Path | Purpose |
|------|---------|
| `json/cpml_consent.json` | local explicit CPML consent of this user |
| `.env_diagnostics_cache.json` | cache of a fully successful diagnostics run |
| `.known_safe_files.json` | scanner safe/unsafe/deleted history |
| `.torch_install_checkpoint.json` | interrupted Torch installation stage |
| `.torch_installed_variant.json` | last successful `cpu` / `cu121` selection |
| `.torch_broken_variants.json` | Torch variants that automatic selection should skip |
| `.llama_install_checkpoint.json` | llama.cpp installation stage |
| `.llama_installed_backend.json` | last successful llama.cpp backend |
| `.llama_broken_backends.json` | CUDA/Vulkan backends that failed verification |
| `python/temp/` | temporary pip/build files |
| `python/pip_cache/` | shared installer download cache |
| `python/xtts_env/Quarantine/` | temporary isolation for deletion candidates |
| `logs/recovery_pip_output.log` | complete package-recovery pip log |
| `logs/startup_recovery_error.log` | traceback from startup preflight/recovery failures |
| `%TEMP%/XTTS Studio.lock` | persistent fallback single-instance lock file |

Do not delete a checkpoint file during an active installation: it is needed for resume and interrupted-stage diagnostics. Do not remove the lock file while an XTTS Studio process is actually running.

---

## Files, caches, and settings

| Path | Purpose | Safe to delete manually? |
|------|---------|--------------------------|
| `XTTS Studio.exe` | launcher executable wrapper; launches `python\runtime\python.exe gui.py` with custom icon | no, if this is how you start the application |
| `json/version.json`, `checksums.txt` | installed version, update manifest (`json/version.json.sig`), and file verification | not recommended |
| `json/settings.json` | GUI settings and all quality presets | yes, but settings reset |
| `json/cpml_consent.json` | explicit CPML consent, per installation | yes; the app asks for it again |
| `json/theme_settings.json` | theme, layout, neon, UI presets | yes, but theme settings reset |
| `json/gpt_settings.json` | AI providers, models, and encrypted API keys | only if you are ready to configure them again |
| `json/word_rules.json` | pronunciation dictionary | avoid without a backup |
| `json/history.json` | last 100 generations | yes; history is cleared |
| `json/chat_history.json` | AI chat session history | yes; chat history is cleared |
| `json/sbom.cdx.json` | CycloneDX Software Bill of Materials | no |
| `library/<voice>/` | `normalized.wav`, converted audio, and embedding cache; the source file may remain at its original path | use the UI when possible |
| `outputs/` | finished audio | yes, after saving needed files elsewhere |
| `outputs/_cache/` | chunk cache | yes; repeated generation becomes slower |
| `models/rvc/` | RVC models and related caches | remove models through the RVC browser |
| `models/` | XTTS, RVC, and local GGUF files | do not delete blindly |
| `.env_diagnostics_cache.json` | cache of successful diagnostics | yes; the next check will be full |
| `.known_safe_files.json` | quarantine/safe/unsafe/deleted history | do not remove before recovery |
| `.torch_*`, `.llama_*` | checkpoints and selected/broken backends | do not remove during installation or investigation |
| `python/temp/`, `python/pip_cache/` | shared installer temp and cache | clear through the UI, never during installation |
| `python/xtts_env/Quarantine/` | files temporarily isolated by the scanner | do not delete manually before diagnostics finishes |
| `logs/` | diagnostics and recovery logs | yes, when no investigation is needed |

Quality presets are saved as a complete tree. Theme and other independent keys should survive changes to language or voice because `settings_ui.save_settings()` uses read-modify-write.

---

## Troubleshooting

### The application does not start after moving it

Check the path. Cyrillic characters and some unusual symbols break parts of the portable dependency stack.

### “XTTS Studio is already running” appears

Check the tray and Task Manager first. If no process is actually running, the operating system releases the lock automatically; the lock file should not be deleted. The Windows named mutex disappears automatically when its process exits.

### Startup recovery failed

The main traceback is in `logs/startup_recovery_error.log`; detailed pip output is in `logs/recovery_pip_output.log`. Do not run Torch, RVC, and llama.cpp installers concurrently because they share the target and installer cache.

### The cloned voice is not similar enough

1. Disable RVC.
2. Test XTTS with a clean reference.
3. Remove music, echo, and other speakers.
4. Try a sample with the same language and speaking style.
5. Add RVC only after the base voice is intelligible.

### The result sounds noisy or metallic

Typical causes are a poor reference, excessive Index, a weak RVC model, or an extreme Pitch shift. Compare with RVC disabled and change one parameter at a time.

### Index does not change anything

Check for a matching file:

```text
models/rvc/<model name>.index
```

Without it, `index_rate` cannot have the expected effect.

### A local RVC model has no preview

The `.pth` file does not contain audio. Preview requires stored metadata or a match in the catalogue.

### An RVC model downloaded but cannot be loaded

An error such as `invalid load key, '<'` usually means an HTML page was saved instead of model weights. Such files should be rejected by checkpoint validation. Download a direct `.pth`/`.zip` or open the source page through **🔗**.

### CPU generation is slow

This is expected for XTTS, RVC, and local LLM. Test a short sentence, close heavy applications, or enable CUDA on a compatible NVIDIA GPU.

### GPU was selected, but the application fell back to CPU

Check runtime verification, not only wheel installation: Torch runs a CUDA operation; llama.cpp checks GPU-offload support and opens a GGUF model with `n_gpu_layers=-1` only when one is available. Neither check measures the actual number of GPU layers. Failures roll back without silently switching to CPU.

### Torch or llama.cpp installation was interrupted

Do not delete the checkpoint manually. Open environment settings: the installer can identify the stage and offer resume. If the package already works, an orphan checkpoint is cleaned automatically.

### Diagnostics says RVC or llama.cpp is not installed

These are optional components. Their absence is not a base-XTTS failure. Install RVC only for voice conversion and llama.cpp only for local AI.

### Something stopped importing after garbage cleanup

The scanner uses quarantine and post-move diagnostics before permanent deletion. Do not manually delete `python/xtts_env/Quarantine`: files may need to be restored automatically. If deletion was already confirmed, run recovery and inspect `logs/recovery_pip_output.log`.

### A cloud AI provider does not respond

Check the API key, selected model and provider availability (see the live model list and status on the provider card). For a fully local workflow, select a GGUF model or disable AI.

### Generation fails with CoquiTosNotAgreedError

This means the XTTS v2 license (CPML) has not been accepted yet — it is a license requirement, not an app bug. Open **⚙ Settings → 📜 XTTS v2 License (CPML) → Review / accept license**, read the terms and click **Accept and continue**, then retry generation. Pressing **Generate** or starting batch processing without consent also opens the confirmation automatically before tasks are queued; if a generation error occurs, the consent screen is shown on top of the main window — no restart needed. If consent cannot be saved, check the dialog message, the write access to `json/cpml_consent.json` and free disk space, or set `COQUI_TOS_AGREED=1` and restart. Do not copy the consent file between installations. If the app folder is read-only, consent applies to the current session — see `logs/startup_recovery_error.log` for details.

### The application rolled back after an update

The updater first applies files through staging and writes a confirmation marker. If the next startup is not confirmed, the backup is restored. Check logs and the system-settings window for diagnostics.

---

## Project architecture

Code is separated by responsibility:

| Path | Responsibility |
|------|----------------|
| `gui.py` | single-instance lock, path validation, pre-GUI diagnostics/recovery, and updater-status handoff |
| `engine/tts/` | generation pipeline, QC, export, and cache |
| `engine/cpml_consent.py` | explicit CPML consent (stdlib-only): consent storage and pre-generation check |
| `engine/gui/license_consent.py` | reusable CPML consent screen (startup, preflight gates, Settings) |
| `engine/gui/` | main window and user-facing panels |
| `engine/env_core/__init__.py` | public system-environment facade |
| `engine/env_core/cpu_gpu.py` | CPU flags and GPU vendor/CUDA/VRAM detection |
| `engine/env_core/torch_setup.py` | Torch install, resume, and verification |
| `engine/env_core/llama_setup.py` | CPU/CUDA/Vulkan selection and llama.cpp verification |
| `engine/env_core/rvc_setup.py` | Windows-safe `rvc-python`/fairseq installation |
| `engine/env_core/diagnostics.py` | isolated probes, cache, quarantine, and recovery |
| `engine/reference_processor.py` | reference preparation and SNR |
| `engine/normalizer.py` | text normalization |
| `engine/chunker.py` | safe text splitting |
| `engine/word_replacer.py` | pronunciation dictionary |
| `engine/rvc_pipeline.py` | local RVC inference |
| `engine/rvc_catalog.py` | catalogues, parsing, download, previews, metadata, cache lifecycle |
| `engine/task_manager.py` | task queue and worker |
| `engine/updater.py` | staging, SHA256, backup, rollback |
| `engine/gui/chat_window/` | AI chat and AI settings |

### Main entry points

```text
XTTS Studio.exe
  → gui.py: lock → path check → environment preflight/recovery
  → updater.check_startup_health()
  → engine/gui/main_window.py
  → engine/gui/layout.py + panels
  → updater.confirm_update_success() after the complete UI is built

GENERATE button
  → engine/gui/generation.py
  → engine/task_manager.py
  → engine/tts/run_tts()
```

### Modular AI settings

AI settings are divided by responsibility:

```text
engine/gui/chat_window/chat_settings.py        facade
engine/gui/chat_window/engine/settings_window.py
engine/gui/chat_window/engine/settings_api.py
engine/gui/chat_window/engine/settings_local.py
engine/gui/chat_window/engine/settings_environment.py
engine/gui/chat_window/engine/settings_general.py
engine/gui/chat_window/engine/settings_context.py
```

`chat_settings.py` keeps the existing `open_gpt_settings` import while specialized modules build individual pages.

---

## UI performance and animation quality

The UI uses one `AnimationManager`, event-driven timers, and adaptive motion profiles. No 60-FPS loop runs while idle. High-frequency progress/status events are rate-limited, and worker results reach Tk through `UIThreadBridge`.

### Motion profiles

Choose a profile under **AI Chat → Settings → Theme customizer → Motion and effects**:

| Profile | Purpose |
|---|---|
| `ultra` | maximum decorative animation rate |
| `balanced` | recommended; may temporarily slow effects when measured frame p95 is poor |
| `performance` | minimal decorative updates |
| `reduced` | reduced motion for comfort and slower systems |
| `off` | visual transitions disabled |

Set `XTTS_UI_PERF=1` to show a developer overlay with last/avg/p95 frame time, dropped frames, and active animations. It is disabled by default.


---

## Security and supply chain

- `version.json` is signed with Ed25519 (`version.json.sig`) and verified before JSON parsing;
- updater paths are confined to the application root and every update file requires SHA-256;
- API credentials are protected by Windows DPAPI with legacy plaintext migration;
- RVC `.pth` checkpoints require explicit user trust bound to the exact SHA-256;
- embedding cache uses `weights_only=True` and strict schema validation;
- cloud AI endpoints require HTTPS; HTTP is allowed only for loopback;
- `pip-audit` runs in CI as a blocking gate for High/Critical CVE with an explicit allowlist;
- the CycloneDX SBOM is published as `sbom.cdx.json`;
- the release workflow checks for the presence of an Authenticode signature on the EXE. Until a real code-signing certificate is applied, release integrity is ensured by the Ed25519 signature of the update manifest; the release archive is built twice and verified byte-identical.

See [SECURITY.md](./SECURITY.md), [PRIVACY.md](./PRIVACY.md), and [SECURITY_BASELINE.md](./SECURITY_BASELINE.md). The current EXE must not be described as Authenticode-signed until the owner's real code-signing certificate is applied.

---

## Development and tests

Configuration is stored in `pyproject.toml`:

- Black and Ruff target Python 3.10/3.11;
- Ruff checks E/F/W; `F821` remains enabled for real undefined names;
- pytest adds the project root to `pythonpath`;
- `pytest-timeout` limits one test to 60 seconds.

Run:

```text
test\run_tests.bat
```

or from a prepared environment:

```bash
pytest test
```

Tests cover the pipeline, chunker, normalizer, updater, environment setup, RVC, task manager, UI modules, and other project areas. The exact count changes with the code; check the current CI run instead of keeping a hard-coded number in documentation.

When refactoring GUI code, keep public facades stable. For example, `chat_settings.py` remains a compatible import/re-export layer even though the settings implementation is split across several files.

---

## Requirements

| | Minimum | Comfortable |
|---|---------|-------------|
| OS | Windows 10/11 x64 | Windows 10/11 x64 |
| RAM | 8 GB | 16+ GB for long jobs and local LLM |
| CPU | modern x64 | more cores reduce waiting time |
| GPU | not required | NVIDIA, 4+ GB VRAM, CC 6.0+ |
| Disk | portable build + model storage | extra space for XTTS, RVC, GGUF, and caches |

---

## Licenses

Check the license of each component before use — especially for commercial work.

| Component | License | Commercial use |
|-----------|---------|----------------|
| XTTS Studio (project code) | [LICENSE.md](./LICENSE.md) | permitted under license terms |
| XTTS v2 (model) | [Coqui Public Model License (CPML)](https://coqui.ai/cpml) | restricted by CPML |
| PyTorch | BSD-3-Clause | OK |
| RVC models | depends on the model author | not implied |
| GGUF models | depends on the model author | not implied |

The full list of runtime dependencies is in [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md), auto-generated from the SBOM (`tools/generate_third_party_notices.py`). An RVC/GGUF entry in the catalogue or the ability to download a model **does not** imply permission for commercial use — check the specific model's license with its author.

**CPML consent for XTTS v2.** The app requests explicit confirmation before the first XTTS load and stores it only locally (`json/cpml_consent.json`, excluded from Git and from the release payload). The license can be reopened at any time from the system settings. The `COQUI_TOS_AGREED=1` variable is honoured as an explicit user opt-in and additionally persisted to the file (best-effort).

**License notice on first download.** Before an RVC or GGUF model download starts, the application shows a modal license notice: the model may carry restrictions on commercial use; confirmation is required before the download begins.

---

## How to report a problem

Before opening an issue, gather the minimum set of data — it speeds up triage.

**Bug report checklist:**

1. **Version** — from `json/version.json` (or the "About" window).
2. **OS, CPU, GPU** — and the Torch mode (CPU/CUDA, CUDA version).
3. **Logs** — `logs/recovery_pip_output.log`, `logs/startup_recovery_error.log`.
4. **Diagnostics output** — ⚙ → System Settings → Diagnostics.
5. **Steps to reproduce** — a minimal sequence.
6. **GitHub Issues link** with the template: [Issues](https://github.com/DreamSketcher/XTTS-Studio-AI/issues) (use the Bug report template; required fields: version, OS, CPU, GPU, steps).

⚠️ **Remove** API keys, personal text, voice paths and private audio from logs before posting. **Do not** report security vulnerabilities publicly — use [Private Vulnerability Reporting](https://github.com/DreamSketcher/XTTS-Studio-AI/security/advisories/new).

---

## Support

**BTC:** `bc1qz78u3lvagt3v886359glv57ct6rnlh506wjmdy`

---

**XTTS Studio** · by EXIZ10TION · [GitHub](https://github.com/DreamSketcher/XTTS-Studio-AI) · [README EN](./README.md) · [README RU](./README.ru.md) · [License](./LICENSE.md)
