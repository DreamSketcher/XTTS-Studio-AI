<div align="center">

**[Русский](./README.ru.md)** · **[English](./README.md)**

# 🎙️ XTTS Studio AI

### Local voice cloning and text-to-speech without a subscription

**A portable Windows application built on XTTS v2: reference + text → WAV or MP3**

<br/>

[![CI](https://github.com/DreamSketcher/XTTS-Studio-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/DreamSketcher/XTTS-Studio-AI/actions/workflows/ci.yml)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078D6?logo=windows&logoColor=white)](https://github.com/DreamSketcher/XTTS-Studio-AI/releases)
[![Core Offline](https://img.shields.io/badge/Core-Offline-2da44e)](https://github.com/DreamSketcher/XTTS-Studio-AI)
[![Portable](https://img.shields.io/badge/Portable-no%20install-orange)](https://github.com/DreamSketcher/XTTS-Studio-AI/releases)
[![RU/EN](https://img.shields.io/badge/UI-RU%20%2F%20EN-58a6ff)](https://github.com/DreamSketcher/XTTS-Studio-AI)
[![RVC](https://img.shields.io/badge/RVC-voice%20conversion-e11d48)](https://github.com/DreamSketcher/XTTS-Studio-AI)

<br/>

**[📥 Download](https://github.com/DreamSketcher/XTTS-Studio-AI/releases)** · **[📖 Documentation EN](./docs/DOCUMENTATION.EN.md)** · **[📖 Документация RU](./docs/DOCUMENTATION.RU.md)** · **[📜 License](./LICENSE.md)**

</div>

---

## Linux and macOS: experimental source setup

The published portable application is still Windows-only. Linux and macOS source
support is **experimental**, not a packaged or signed release. CI exercises CPU
first installation, real XTTS synthesis and isolated RVC conversion with synthetic
fixtures, plus WAV/MP3 export; this is not a guarantee for every machine or voice.
GUI creation is also tested on macOS and on Linux under Xvfb. Apple MPS is an
experimental, explicit XTTS device choice on macOS: it requires confirmation and
restart, uses CPU for the spectrogram workaround and PyTorch fallback for unsupported
operations; RVC remains on CPU. MPS is not guaranteed for every machine or model.
NVIDIA CUDA wheels and rollback were checked without a GPU, but real NVIDIA inference
has not been tested because no GPU runner is available.

For CUDA test coverage and real GPU runner requirements, see [NVIDIA CI](docs/NVIDIA_CI.ru.md) (Russian).

For a trial, use a writable checkout, Python 3.11 with `pip` and `tkinter`, and
install system FFmpeg/ffprobe and libsndfile (for example via your Linux package
manager; on macOS FFmpeg can be installed with `brew install ffmpeg`). Confirm
`python3.11 -m tkinter` opens a window, then run `./Start_XTTS.sh` from the
checkout in a desktop session (or `python3.11 gui.py`). On macOS, `Start_XTTS.command`
is a Finder entry point when executable permissions and PATH are configured. Set
`XTTS_PYTHON` to the Python 3.11 executable if it is not named `python3.11` on PATH. The first-run prompt asks before installing pinned
packages into `python/xtts_env`; allow several gigabytes and an internet connection.
XTTS model download and its license consent are separate. RVC is optional and
can use its own environment. Back up your data before trying experimental builds.
The Windows release updater is disabled on Linux and macOS until a compatible
signed channel exists. Do not reuse a Windows environment directory on another OS.

---

## What it is

XTTS Studio runs XTTS v2 locally and provides the surrounding workflow that otherwise has to be assembled by hand:

- voice-reference preparation;
- long-text normalization and chunking;
- task queue and chunk quality control;
- voice library and embedding cache;
- RVC post-processing;
- generation history with waveforms;
- WAV/MP3 export;
- optional cloud or local AI.

Core synthesis does not send the reference or text to a cloud service. A network connection is used only for features that inherently need one: cloud AI, model catalogues/downloads, update checks, and installation of some optional components.

| Task | Internet |
|------|----------|
| XTTS with a local reference | not required |
| RVC with an installed model | not required |
| Installed local GGUF model | not required |
| RVC catalogue, model downloads, updates | required |
| Groq / OpenRouter / another cloud AI | required |

---

## Why XTTS Studio

- **Local core:** normal XTTS/RVC generation does not upload your reference or text.
- **Portable:** no separate Python installation or manual environment assembly.
- **Long-form workflow:** chunking, queue, QC, cache, and history are built for more than one short sentence.
- **RVC is part of the workflow:** catalogue, demos, parameter preview, downloads, and cache cleanup are in the same UI.
- **AI is optional:** use cloud providers, a local GGUF model, or no AI at all.
- **The application maintains its environment:** diagnostics, quarantine, recovery, checkpoints, and CPU fallback.
- **Normal updates do not require the full archive:** the updater downloads changed files, verifies SHA256, and can roll back.

### More than another XTTS wrapper

The project is not only a button around `TTS.api`. It handles the less glamorous parts of a portable desktop application: reference preparation, dependency health, recovery before heavy GUI imports, safe backup/rollback updates, and useful generation history.

It also does not promise that every reference or RVC model will sound good. The practical order is: **clean reference → short XTTS test → preset tuning → only then RVC and AI**.

---

## What you can do

### 🎤 Clone a voice

- use a reference of roughly **10–20 seconds**;
- automatically convert to mono 24 kHz WAV, trim, normalize, and estimate SNR;
- keep voices under `library/<voice>/`;
- reuse cached speaker embeddings;
- process long-form text in chunks and merge it into one file.

### 🎭 Change timbre with RVC

- use local `.pth` and optional `.index` files;
- browse **★ Curated · 🆕 New · 🔥 Top** and live search;
- hear a model demo before downloading;
- preview an already installed model;
- render a separate parameter preview on the first 6 seconds of your reference;
- adjust Index, Pitch shift, and f0 method;
- clear preview cache and leftovers from interrupted downloads.

In quality settings, **A** plays up to the first six seconds of the selected reference and **B** plays that same excerpt after RVC. This compares RVC processing, not a newly synthesized XTTS sample. Preview cache is limited to six variants per model. On a cache miss, B checks auxiliary weights separately from the voice model and asks consent before downloading missing files. Verified weights from the other RVC environment are reused with hardlinks when supported; otherwise the download is offered. Protect, RMS mixing and pitch filtering are optional advanced controls with the previous defaults retained; in this RVC release the filter affects Harvest (3 enables a width-3 median filter, 0–2 disable it).

The console warns about possible clipping, silence, short chunks and abrupt direct joins. These checks are heuristic. The optional join-smoothing setting is off by default; when enabled, short edge fades are applied only to detected discontinuities at joins without pauses. Listen to the result: the feature preserves duration but may affect sound near a join.

> Index is meaningful only when a matching `.index` exists. RVC changes the timbre of generated audio, but it does not repair poor base-XTTS pronunciation.

### 🔍 Diagnostic trace

Enable **Diagnostic trace in console** in theme settings and repeat the action; the console context menu can copy the entire log. Turn it off afterwards. RVC preview events share an `id` and cover cache, audio preparation, asset verification, isolated worker progress, errors and playback. `hit=True` means the cached preview was used rather than a fresh conversion. The trace can contain local paths, model names and exception details, so review it before sharing; third-party errors may contain personal information. Speech text is not intentionally included in diagnostic events.

### 📚 Produce long-form narration

- chapters, scripts, lectures, and voice-over;
- four presets: **High Quality · Narrative · Dynamic · Expressive**;
- QC with automatic retries for suspicious chunks;
- smart pauses, prosody, trim, and de-esser;
- batch processing for multiple TXT files;
- sequential queue with cancellation.

QC is heuristic and does not guarantee transcript accuracy. If every attempt for a chunk fails QC, the job stops with an error: check the text and reference, or deliberately disable QC in the preset. A failed enabled RVC conversion also stops the job rather than presenting unconverted speech as the requested output. Cancellation waits for the current model call to finish. Published audio never overwrites an existing file; atomic publication requires a filesystem that supports hard links.

### 📝 Prepare text for speech

- numbers and dates → spoken words;
- pronunciation dictionary with custom rules taking priority;
- Russian ё restoration;
- protected initials such as `А. С. Пушкин`;
- automatic chunking at roughly 50–175 characters;
- RU/EN text and adaptive language detection.

### 🤖 Use AI only when needed

- AI Conductor assigns parameters and pauses per chunk;
- optional style rewrite;
- AI chat with provider fallback;
- a built-in catalogue of 21 providers (Groq, OpenAI, Anthropic, Gemini, DeepSeek, xAI, Mistral, OpenRouter, …) plus custom OpenAI-compatible APIs;
- live model lists auto-loaded from each provider's `/v1/models` endpoint, cached and health-tracked per provider;
- one-key availability check of every model («🔍 Проверить модели») with automatic discovery of a working model — removed/dead models are skipped automatically;
- local GGUF models through `llama-cpp-python`.

### 🎧 Return to previous results

History keeps the latest 100 generations. Every card has a waveform: play, stop, click to seek, and use **↩** to return the text to the editor.

---

## Practical workflows

- **Audiobook:** clean calm reference → Narrative preset → full chapter → inspect questionable places in History.
- **Character voice:** intelligible XTTS first → `.pth` model → parameter preview → tune Pitch/Index/f0.
- **A set of lines:** multiple TXT files through batch → queue → separate WAV/MP3 outputs.
- **Private text:** disable cloud AI or use a local GGUF model; synthesis and installed RVC stay on the machine.

---

## Interface

- dark and light themes;
- theme constructor for colors, font size, layout, and neon effects;
- sidebar on the left or right;
- RU/EN interface;
- persistent quality-preset settings;
- normal Ctrl+A/C/V/X/Z/Y and context menu in API-key fields.

### Performance and security

- event-driven animation scheduling keeps no 60-FPS timer alive while idle;
- `ultra / balanced / performance / reduced / off` profiles affect visual motion only;
- the update manifest is verified with Ed25519 and SHA-256 before application;
- API credentials are protected by Windows DPAPI;
- unsigned RVC `.pth` checkpoints require explicit trust bound to SHA-256;
- the project publishes a CycloneDX SBOM plus security and privacy policies.

See **[Security](./docs/SECURITY.md)** (**[RU](./docs/SECURITY.RU.md)**) · **[Privacy](./docs/PRIVACY.md)** (**[RU](./docs/PRIVACY.RU.md)**) · **[Dependency baseline](./docs/SECURITY_BASELINE.md)** (**[RU](./docs/SECURITY_BASELINE.RU.md)**).

### Screenshots

<p align="center">
  <img src="images/main.PNG" width="45%" alt="Main window" />
  <img src="images/mail-light.PNG" width="45%" alt="Light theme" />
</p>

<p align="center">
  <img src="images/ai-assist.PNG" width="45%" alt="AI assistant" />
  <img src="images/settings.PNG" width="45%" alt="Settings" />
</p>

<p align="center">
  <img src="images/ai-settings.PNG" width="45%" alt="AI settings" />
  <img src="images/preset-settings.PNG" width="45%" alt="Preset settings" />
</p>

<!--
Optional README improvement: one 20–30 second GIF.
Flow: select a voice → enter a short text → Generate → open the finished WAV.
When `images/quick-start.gif` exists, this is the best place to show it.
-->

---

## What is inside

| Component | Responsibility |
|-----------|----------------|
| **XTTS v2** | speech synthesis and cloning from a short reference |
| **PyTorch** | CPU/CUDA inference |
| **RVC / fairseq** | optional timbre conversion |
| **FFmpeg + pydub + SoundFile** | audio conversion, reading, merge, and export |
| **llama.cpp** | local GGUF models for AI chat and Conductor |
| **Tkinter + CustomTkinter** | desktop interface |
| **pygame** | reference, history, and RVC-preview playback |
| **env_core** | hardware detection, installation, diagnostics, quarantine, and recovery |

Heavy optional components are installed into portable `python/xtts_env`, not system Python.

---

## Installation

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

1. Unpack the source tree containing this change, or both parts of the full archive above.
2. Unpack it into a path without Cyrillic characters.
3. Run `Start_XTTS.bat` for first-time setup, or `XTTS Studio.exe` when the runtime is already present.
4. Select a reference and generate a short test sentence.
5. Start a chapter or batch only after the short test succeeds.

```text
✔ C:\XTTS\
✔ D:\Apps\XTTS-Studio\
✘ C:\Новая папка\XTTS\
```

The build runs on CPU immediately. For a compatible NVIDIA GPU, install the CUDA variant through **⚙ Settings → Acceleration**.

> The portable archive is several gigabytes because it includes the Python environment and models. Do not install its dependencies over system Python.
>
> **The engine can also be downloaded separately.** If the XTTS v2 model files (~1.9 GB, `models/xtts_v2/`) are missing at startup, the app offers to download them from the official Coqui repository on HuggingFace (`coqui/XTTS-v2`, pinned revision) and verifies every file by SHA-256/exact size before use. Interrupted downloads resume. The full portable build still ships the engine for offline installs.

---

## What `XTTS Studio.exe` is

`XTTS Studio.exe` is a lightweight Windows launcher that offers to bootstrap Python when the runtime is missing. It does not contain heavy AI models or source logic, but it stores the runtime launch environment configuration, paths to `python\runtime\python.exe` and `gui.py`, and startup parameters.

The launcher is tracked in Git (`!XTTS Studio.exe` in `.gitignore`) and included in release update payloads (`json/version.json`). If the portable folder layout or runtime paths ever change in future updates, the launcher executable is automatically updated on client machines. All application settings, theme configurations, and release manifests live under the `json/` directory.

---

## How updates work

The full archive is needed for the first installation or for a rare incompatible upgrade. Normal releases are installed by the built-in client-side updater without downloading the entire heavy build again.

```text
version check
  → changed-file list
  → staging download
  → SHA256
  → backup
  → file replacement
  → successful-start confirmation
```

If the new startup is not confirmed, the updater can restore the backup. A full reinstall is required when the installed version is below `min_app_version` or the portable folder structure changed incompatibly.

---

## Requirements

| | Minimum | Recommended |
|---|---------|-------------|
| OS | Windows 10/11 x64 | Windows 10/11 x64 |
| RAM | 8 GB | 16+ GB for long jobs and local LLM |
| CPU | modern x64 | more cores reduce waiting time |
| GPU | not required | NVIDIA, 4+ GB VRAM, CC 6.0+ |
| Disk | portable build + models | extra space for RVC, GGUF, outputs, and caches |

CPU works out of the box, but XTTS, RVC, and local LLM may be noticeably slower than real time. CUDA accelerates supported workloads but requires a compatible NVIDIA GPU and the matching PyTorch build.

---

## Documentation and help

- [Full documentation in English](./docs/DOCUMENTATION.EN.md)
- [Полная документация на русском](./docs/DOCUMENTATION.RU.md)
- [License](./LICENSE.md)
- [Issues](https://github.com/DreamSketcher/XTTS-Studio-AI/issues)

If a result sounds poor, start with the reference rather than the sliders: disable RVC, test base XTTS on a short sentence, and add RVC and AI only after the base output is intelligible.

---

## Licenses

- XTTS Studio code is covered by [LICENSE.md](./LICENSE.md).
- XTTS v2 is used under the [Coqui Public Model License (CPML)](https://coqui.ai/cpml).
- RVC and GGUF models may have their own licenses. A file being listed in a catalogue does not imply permission for commercial use.

---

## Support the project

If XTTS Studio saves you time or money:

**BTC:** `bc1qz78u3lvagt3v886359glv57ct6rnlh506wjmdy`

---

<div align="center">

**XTTS Studio** · by EXIZ10TION · Made with ❤️

[Download](https://github.com/DreamSketcher/XTTS-Studio-AI/releases) · [Documentation](./docs/DOCUMENTATION.EN.md) · [Contributing](./CONTRIBUTING.md) · [License](./LICENSE.md)

</div>
