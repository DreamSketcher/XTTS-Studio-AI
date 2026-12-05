# -*- coding: utf-8 -*-
"""engine/gui/presets.py — пресеты качества с RVC и ограниченным скроллом без overscroll."""

import hashlib
import os
import tempfile
import threading
import uuid
import tkinter as tk

import customtkinter as ctk

try:
    import soundfile as sf
except ImportError:
    sf = None

from i18n import t
from engine.paths import BASE_DIR
from engine.diagnostics import emit as diagnostic_emit

try:
    from engine.paths import ICON_PATH
except ImportError:
    ICON_PATH = os.path.join(str(BASE_DIR), "icon.ico")

from engine.gui.colors import Colors, scaled_font_size, scaled_size
from engine.gui.tooltip import ToolTip
from engine.gui.widgets import CompatCTkFrame, CompatCTkButton, CompatCTkLabel

try:
    from engine.settings_store import load_settings as _load_app_settings
except Exception:

    def _load_app_settings():
        return {}


from engine.gui.rvc_model_dropdown import RVCModelDropdown
from engine import rvc_catalog

# set_progress ждёт int 0-100 (не долю 0..1) — см. engine/gui/statusbar.py.
# try/except на импорт — на случай если модуль ещё не инициализирован через
# init() на момент импорта presets.py (тот же паттерн, что и в остальном файле).
try:
    from engine.gui.statusbar import (
        set_status,
        set_progress,
        show_cancel_button,
        hide_cancel_button,
    )
except ImportError:

    def set_status(*a, **k):
        pass

    def set_progress(*a, **k):
        pass

    def show_cancel_button(*a, **k):
        pass

    def hide_cancel_button(*a, **k):
        pass


def _safe_call(fn, *args):
    """Обёртка для колбэков statusbar — RVCModelDropdown не должен падать целиком
    из-за проблемы в статус-баре (тот же защитный стиль, что и в остальном файле)."""
    try:
        fn(*args)
    except Exception:
        pass


root = None
use_gpt = None
save_settings = None

quality_params = {}
PRESET_DESCRIPTIONS = {}


def init(**deps):
    globals().update(deps)


def build_quality_params():
    global quality_params, PRESET_DESCRIPTIONS
    quality_params = {
        "Высокое качество": {
            "qc_enabled": tk.BooleanVar(value=True),
            "declick_joins": tk.BooleanVar(value=False),
            "temperature": tk.DoubleVar(value=0.70),
            "top_p": tk.DoubleVar(value=0.30),
            "top_k": tk.IntVar(value=80),
            "repetition_penalty": tk.DoubleVar(value=13.0),
            "prosody_intensity": tk.DoubleVar(value=0.0),
            "de_esser_intensity": tk.DoubleVar(value=0.8),
            "trim_ms": tk.IntVar(value=100),
            "speed": tk.DoubleVar(value=1.0),
            "trim_mode": tk.StringVar(value="auto"),
            "export_format": tk.StringVar(value="wav"),
            "use_gpt": tk.BooleanVar(value=use_gpt.get() if use_gpt else False),
            "ai_conductor_enabled": tk.BooleanVar(value=False),
            # RVC параметры для пресета "Высокое качество"
            "rvc_enable": tk.BooleanVar(value=False),
            "rvc_model": tk.StringVar(value="Не выбрана"),
            "rvc_index_rate": tk.DoubleVar(value=0.75),
            "rvc_pitch_shift": tk.IntVar(value=0),
            "rvc_f0_method": tk.StringVar(value="rmvpe"),
            "rvc_protect": tk.DoubleVar(value=0.33),
            "rvc_rms_mix_rate": tk.DoubleVar(value=0.25),
            "rvc_filter_radius": tk.IntVar(value=3),
        },
        "Нарратив": {
            "qc_enabled": tk.BooleanVar(value=True),
            "declick_joins": tk.BooleanVar(value=False),
            "temperature": tk.DoubleVar(value=0.75),
            "top_p": tk.DoubleVar(value=0.25),
            "top_k": tk.IntVar(value=85),
            "repetition_penalty": tk.DoubleVar(value=18.0),
            "prosody_intensity": tk.DoubleVar(value=0.5),
            "de_esser_intensity": tk.DoubleVar(value=0.7),
            "trim_ms": tk.IntVar(value=80),
            "speed": tk.DoubleVar(value=0.9),
            "trim_mode": tk.StringVar(value="auto"),
            "export_format": tk.StringVar(value="wav"),
            "use_gpt": tk.BooleanVar(value=use_gpt.get() if use_gpt else False),
            "ai_conductor_enabled": tk.BooleanVar(value=False),
            # RVC параметры для пресета "Нарратив"
            "rvc_enable": tk.BooleanVar(value=False),
            "rvc_model": tk.StringVar(value="Не выбрана"),
            "rvc_index_rate": tk.DoubleVar(value=0.85),
            "rvc_pitch_shift": tk.IntVar(value=0),
            "rvc_f0_method": tk.StringVar(value="rmvpe"),
            "rvc_protect": tk.DoubleVar(value=0.33),
            "rvc_rms_mix_rate": tk.DoubleVar(value=0.25),
            "rvc_filter_radius": tk.IntVar(value=3),
        },
        "Динамика": {
            "qc_enabled": tk.BooleanVar(value=True),
            "declick_joins": tk.BooleanVar(value=False),
            "temperature": tk.DoubleVar(value=0.82),
            "top_p": tk.DoubleVar(value=0.20),
            "top_k": tk.IntVar(value=100),
            "repetition_penalty": tk.DoubleVar(value=16.0),
            "prosody_intensity": tk.DoubleVar(value=1.1),
            "de_esser_intensity": tk.DoubleVar(value=1.0),
            "trim_ms": tk.IntVar(value=60),
            "speed": tk.DoubleVar(value=1.1),
            "trim_mode": tk.StringVar(value="auto"),
            "export_format": tk.StringVar(value="wav"),
            "use_gpt": tk.BooleanVar(value=use_gpt.get() if use_gpt else False),
            "ai_conductor_enabled": tk.BooleanVar(value=False),
            # RVC параметры для пресета "Динамика"
            "rvc_enable": tk.BooleanVar(value=False),
            "rvc_model": tk.StringVar(value="Не выбрана"),
            "rvc_index_rate": tk.DoubleVar(value=0.65),
            "rvc_pitch_shift": tk.IntVar(value=0),
            "rvc_f0_method": tk.StringVar(value="pm"),
            "rvc_protect": tk.DoubleVar(value=0.33),
            "rvc_rms_mix_rate": tk.DoubleVar(value=0.25),
            "rvc_filter_radius": tk.IntVar(value=3),
        },
        "Экспрессия": {
            "qc_enabled": tk.BooleanVar(value=True),
            "declick_joins": tk.BooleanVar(value=False),
            "temperature": tk.DoubleVar(value=0.88),
            "top_p": tk.DoubleVar(value=0.30),
            "top_k": tk.IntVar(value=90),
            "repetition_penalty": tk.DoubleVar(value=14.0),
            "prosody_intensity": tk.DoubleVar(value=1.3),
            "de_esser_intensity": tk.DoubleVar(value=1.3),
            "trim_ms": tk.IntVar(value=100),
            "speed": tk.DoubleVar(value=1.0),
            "trim_mode": tk.StringVar(value="auto"),
            "export_format": tk.StringVar(value="wav"),
            "use_gpt": tk.BooleanVar(value=use_gpt.get() if use_gpt else False),
            "ai_conductor_enabled": tk.BooleanVar(value=False),
            # RVC параметры для пресета "Экспрессия"
            "rvc_enable": tk.BooleanVar(value=False),
            "rvc_model": tk.StringVar(value="Не выбрана"),
            "rvc_index_rate": tk.DoubleVar(value=0.75),
            "rvc_pitch_shift": tk.IntVar(value=0),
            "rvc_f0_method": tk.StringVar(value="harvest"),
            "rvc_protect": tk.DoubleVar(value=0.33),
            "rvc_rms_mix_rate": tk.DoubleVar(value=0.25),
            "rvc_filter_radius": tk.IntVar(value=3),
        },
    }
    PRESET_DESCRIPTIONS = {
        "Нарратив": t("preset_narrative_desc"),
        "Динамика": t("preset_dynamic_desc"),
        "Экспрессия": t("preset_expressive_desc"),
    }
    return quality_params


def _apply_window_icon(win):
    try:
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("XTTSStudio.App")
        except Exception:
            pass
    except Exception:
        pass
    ico = ICON_PATH if os.path.isfile(ICON_PATH) else os.path.join(str(BASE_DIR), "icon.ico")
    if os.path.isfile(ico):
        try:
            win.iconbitmap(default=ico)
            win.iconbitmap(ico)
            win.after(200, lambda: win.iconbitmap(ico))
        except Exception:
            pass
    try:
        png = os.path.join(str(BASE_DIR), "icon.png")
        if os.path.isfile(png):
            photo = tk.PhotoImage(file=png)
            win.iconphoto(True, photo)
            win._icon_photo_ref = photo
    except Exception:
        pass


def open_quality_settings(preset_name):
    if preset_name not in quality_params:
        preset_name = "Высокое качество"
    win = tk.Toplevel(root)
    win.title(t("win_settings_title", preset_name))
    win.geometry("640x660")
    win.minsize(560, 500)
    win.resizable(True, True)
    win.configure(bg=Colors.BG_DARK)
    _apply_window_icon(win)
    win.grab_set()

    params = quality_params[preset_name]

    # Последняя открытая вкладка (sticky tabbar) — живёт весь lifetime окна
    _active_tab = tk.StringVar(value="rvc")

    def _round_btn(parent, text, cmd, primary=False, width=None):
        bg = Colors.BG_ACTIVE if primary else Colors.BG_INPUT
        hover = "#2ea043" if primary else Colors.BG_HOVER
        return CompatCTkButton(
            parent,
            text=text,
            command=cmd,
            width=width if width else scaled_size(120, min_size=110),
            height=scaled_size(34, min_size=32),
            corner_radius=12,
            fg_color=bg,
            text_color=Colors.TEXT_MAIN,
            hover_color=hover,
            font=("Segoe UI", scaled_font_size(12)),
        )

    def _strip_check_mark(s, fallback=""):
        text = (s or "").replace("☑", "").replace("✓", "").strip()
        return text or fallback

    def _section_card(parent, title, subtitle=None, accent=None):
        """Крупная секция: заголовок + опциональный подзаголовок + body."""
        card = CompatCTkFrame(
            parent,
            fg_color=Colors.BG_CARD,
            corner_radius=10,
            border_width=1,
            border_color=Colors.BORDER,
        )
        card.pack(fill="x", padx=1, pady=(0, 8))
        head = tk.Frame(card, bg=Colors.BG_CARD)
        head.pack(fill="x", padx=10, pady=(8, 2))
        if accent:
            strip = tk.Frame(head, bg=accent, width=scaled_size(4, min_size=3))
            strip.pack(side="left", fill="y", padx=(0, 8))
            strip.pack_propagate(False)
        title_col = tk.Frame(head, bg=Colors.BG_CARD)
        title_col.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_col,
            text=title,
            anchor="w",
            bg=Colors.BG_CARD,
            fg=Colors.TEXT_MAIN,
            font=("Segoe UI", scaled_font_size(12), "bold"),
        ).pack(anchor="w")
        if subtitle:
            tk.Label(
                title_col,
                text=subtitle,
                anchor="w",
                bg=Colors.BG_CARD,
                fg=Colors.TEXT_DIM,
                font=("Segoe UI", scaled_font_size(9)),
                wraplength=scaled_size(520, min_size=420),
                justify="left",
            ).pack(anchor="w", pady=(1, 0))
        body = tk.Frame(card, bg=Colors.BG_CARD)
        body.pack(fill="x", padx=10, pady=(4, 10))
        return card, body

    def _slider_row(parent, label, var, from_, to, res, tip, font_label=10, font_val=10):
        wrap = tk.Frame(parent, bg=Colors.BG_CARD)
        wrap.pack(fill="x", pady=3)
        top = tk.Frame(wrap, bg=Colors.BG_CARD)
        top.pack(fill="x")
        lbl = tk.Label(
            top,
            text=label,
            anchor="w",
            bg=Colors.BG_CARD,
            fg=Colors.TEXT_MAIN,
            font=("Segoe UI", scaled_font_size(font_label)),
        )
        lbl.pack(side="left")
        if tip:
            ToolTip(lbl, tip)
        val = tk.Label(
            top,
            textvariable=var,
            width=5,
            bg=Colors.BG_CARD,
            fg=Colors.ACCENT,
            font=("Consolas", scaled_font_size(font_val), "bold"),
        )
        val.pack(side="right")
        scale = tk.Scale(
            wrap,
            variable=var,
            from_=from_,
            to=to,
            resolution=res,
            orient="horizontal",
            bg=Colors.BG_CARD,
            fg=Colors.TEXT_MAIN,
            troughcolor=Colors.BG_INPUT,
            highlightthickness=0,
            sliderrelief="flat",
            sliderlength=16,
            font=("Segoe UI", scaled_font_size(9)),
        )
        scale.pack(fill="x", pady=(1, 0))
        return scale, lbl, val

    # ── Header ──
    header = CompatCTkFrame(
        win, fg_color=Colors.BG_CARD, corner_radius=10, border_width=1, border_color=Colors.BORDER
    )
    header.pack(fill="x", padx=8, pady=(8, 4))
    h_inner = tk.Frame(header, bg=Colors.BG_CARD)
    h_inner.pack(fill="x", padx=10, pady=8)
    CompatCTkLabel(
        h_inner,
        text=f"⚙ {preset_name}",
        fg_color=Colors.BG_CARD,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(12), "bold"),
        anchor="w",
    ).pack(side="left")
    CompatCTkLabel(
        h_inner,
        text=PRESET_DESCRIPTIONS.get(preset_name, ""),
        fg_color=Colors.BG_CARD,
        text_color=Colors.TEXT_DIM,
        font=("Segoe UI", scaled_font_size(9)),
        anchor="w",
        wraplength=280,
        justify="left",
    ).pack(side="left", padx=(8, 0))

    # ── Footer (фиксирован снизу) ──
    bottom_wrap = tk.Frame(win, bg=Colors.BG_DARK)
    bottom_wrap.pack(fill="x", side="bottom")
    bottom_card = CompatCTkFrame(
        bottom_wrap,
        fg_color=Colors.BG_CARD,
        corner_radius=10,
        border_width=1,
        border_color=Colors.BORDER,
    )
    bottom_card.pack(fill="x", padx=8, pady=6)
    bottom_row = tk.Frame(bottom_card, bg=Colors.BG_CARD)
    bottom_row.pack(fill="x", padx=10, pady=6)

    tk.Label(
        bottom_row,
        text=f"Пресет: {preset_name}",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_DIM,
        font=("Segoe UI", scaled_font_size(9)),
    ).pack(side="left")

    def _close_and_save():
        try:
            from engine.gui import player as shared_player

            shared_player.stop_rvc_preview()
        except Exception:
            pass
        # quality_params (включая RVC: enable/model/index/pitch/f0) сериализуются
        # целиком в settings.json → quality_params[preset] через settings_ui.save_settings.
        # Дополнительно пишем последнюю вкладку окна.
        extra = {}
        try:
            extra["quality_settings_last_tab"] = _active_tab.get()
        except Exception:
            pass
        try:
            save_settings(extra if extra else None)
        except Exception:
            try:
                save_settings()
            except Exception:
                pass
        try:
            win.destroy()
        except Exception:
            pass

    _round_btn(
        bottom_row,
        t("btn_reset"),
        lambda: reset(),
        width=scaled_size(120, min_size=110),
    ).pack(side="left", padx=(12, 0))
    _round_btn(
        bottom_row,
        t("btn_close"),
        _close_and_save,
        primary=True,
        width=scaled_size(140, min_size=120),
    ).pack(side="right")

    # Закрытие крестиком — тоже сохраняем (в т.ч. RVC и последнюю вкладку)
    try:
        win.protocol("WM_DELETE_WINDOW", _close_and_save)
    except Exception:
        pass

    # ── Tabbar (фиксирован, НЕ внутри scroll) ──
    tabbar = CompatCTkFrame(
        win,
        fg_color=Colors.BG_CARD,
        corner_radius=10,
        border_width=1,
        border_color=Colors.BORDER,
    )
    tabbar.pack(fill="x", padx=10, pady=(0, 4))
    tabbar_inner = tk.Frame(tabbar, bg=Colors.BG_CARD)
    tabbar_inner.pack(fill="x", padx=6, pady=6)

    # ── Scroll — только контент вкладок ──
    scroll = ctk.CTkScrollableFrame(win, fg_color=Colors.BG_DARK, corner_radius=10)
    scroll.pack(fill="both", expand=True, padx=10, pady=(0, 6))

    _SCROLL_STEP = 28
    _SCROLL_EPSILON = 0.002

    def _normalize_scroll_position():
        """Запрещает overscroll, когда содержимое ниже высоты viewport."""
        try:
            canvas = scroll._parent_canvas
            canvas.update_idletasks()
            bbox = canvas.bbox("all")
            if not bbox:
                canvas.yview_moveto(0.0)
                return False
            canvas.configure(scrollregion=bbox)
            content_height = max(0, bbox[3] - bbox[1])
            viewport_height = max(1, canvas.winfo_height())
            if content_height <= viewport_height + 1:
                # Tk Canvas допускает отрицательный origin, если scrollregion
                # меньше viewport. Именно это сдвигало карточку вниз колесом.
                canvas.yview_moveto(0.0)
                return False
            first, last = canvas.yview()
            if first < _SCROLL_EPSILON:
                canvas.yview_moveto(0.0)
            elif last > 1.0 - _SCROLL_EPSILON:
                canvas.yview_moveto(max(0.0, 1.0 - (last - first)))
            return True
        except Exception:
            return False

    def _scroll_content(units):
        """Скроллит только при реальном переполнении и строго в его границах."""
        try:
            canvas = scroll._parent_canvas
            if not _normalize_scroll_position():
                return "break"
            first, last = canvas.yview()
            if units < 0 and first <= _SCROLL_EPSILON:
                canvas.yview_moveto(0.0)
                return "break"
            if units > 0 and last >= 1.0 - _SCROLL_EPSILON:
                return "break"
            canvas.yview_scroll(int(units), "units")
            return "break"
        except Exception:
            return "break"

    def _fast_scroll_up(e=None):
        return _scroll_content(-_SCROLL_STEP)

    def _fast_scroll_down(e=None):
        return _scroll_content(_SCROLL_STEP)

    def _fast_wheel(e):
        try:
            if hasattr(e, "delta") and e.delta:
                steps = int(e.delta / 120)
                if steps == 0:
                    steps = 1 if e.delta > 0 else -1
                return _scroll_content(-steps * _SCROLL_STEP)
            num = getattr(e, "num", None)
            if num == 4:
                return _scroll_content(-_SCROLL_STEP)
            if num == 5:
                return _scroll_content(_SCROLL_STEP)
        except Exception:
            pass
        return "break"

    try:
        scroll._parent_canvas.bind("<MouseWheel>", _fast_wheel, add=True)
        scroll._parent_canvas.bind("<Button-4>", lambda e: _fast_scroll_up() or "break", add=True)
        scroll._parent_canvas.bind("<Button-5>", lambda e: _fast_scroll_down() or "break", add=True)
        win.bind("<MouseWheel>", _fast_wheel, add=True)
        scroll.bind("<MouseWheel>", _fast_wheel, add=True)
        win.bind("<Button-4>", lambda e: _fast_scroll_up() or "break", add=True)
        win.bind("<Button-5>", lambda e: _fast_scroll_down() or "break", add=True)

        def _bind_recursive_fast(w):
            try:
                w.bind("<MouseWheel>", _fast_wheel, add=True)
                w.bind("<Button-4>", lambda e: _fast_scroll_up() or "break", add=True)
                w.bind("<Button-5>", lambda e: _fast_scroll_down() or "break", add=True)
                for child in w.winfo_children():
                    _bind_recursive_fast(child)
            except Exception:
                pass

        win.after(100, lambda: _bind_recursive_fast(scroll))
        win.after(300, lambda: _bind_recursive_fast(scroll))
        win.after(600, lambda: _bind_recursive_fast(scroll))
    except Exception:
        pass

    # ══════════════════════════════════════════
    #  Вкладки: кнопки сверху (sticky) заменяют содержимое
    # ══════════════════════════════════════════
    _tabs = {}  # key -> frame (panel)
    _tab_buttons = {}  # key -> button
    # _active_tab создан выше (нужен _close_and_save)

    # Контейнер панелей внутри scroll: одна видима, остальные pack_forget
    panels_host = tk.Frame(scroll, bg=Colors.BG_DARK)
    panels_host.pack(fill="both", expand=True)

    def _style_tab_btn(key, active):
        btn = _tab_buttons.get(key)
        if not btn:
            return
        try:
            if active:
                btn.configure(
                    fg_color=Colors.BG_ACTIVE,
                    hover_color=Colors.BG_ACTIVE,
                    text_color=Colors.TEXT_MAIN,
                )
            else:
                btn.configure(
                    fg_color=Colors.BG_INPUT,
                    hover_color=Colors.BG_HOVER,
                    text_color=Colors.TEXT_MAIN,
                )
        except Exception:
            pass

    def _show_tab(key):
        if key not in _tabs:
            return
        _active_tab.set(key)
        for k, frame in _tabs.items():
            try:
                if k == key:
                    frame.pack(fill="both", expand=True)
                else:
                    frame.pack_forget()
            except Exception:
                pass
        for k in _tab_buttons:
            _style_tab_btn(k, k == key)
        # при смене вкладки — в начало + пересчёт scrollregion
        try:
            scroll._parent_canvas.yview_moveto(0)
        except Exception:
            pass
        _force_scroll_update()
        # Запоминаем вкладку (не блокируем UI; полный save — на закрытии)
        try:
            win.after(300, lambda k=key: save_settings({"quality_settings_last_tab": k}))
        except Exception:
            pass

    def _make_tab_btn(text, key, tip):
        b = CompatCTkButton(
            tabbar_inner,
            text=text,
            command=lambda k=key: _show_tab(k),
            width=scaled_size(110, min_size=90),
            height=scaled_size(30, min_size=28),
            corner_radius=8,
            fg_color=Colors.BG_INPUT,
            hover_color=Colors.BG_HOVER,
            text_color=Colors.TEXT_MAIN,
            font=("Segoe UI", scaled_font_size(10), "bold"),
        )
        b.pack(side="left", padx=3)
        ToolTip(b, tip)
        _tab_buttons[key] = b
        return b

    _make_tab_btn("🎙️ RVC", "rvc", "Пост-обработка голоса RVC")
    _make_tab_btn("✂️ Обрезка", "trim", "Ползунок и режим trim")
    _make_tab_btn("💾 Вывод", "out", "Формат, де-эссер и контроль качества")
    _make_tab_btn("🎛 XTTS", "xtts", "Параметры генерации модели")

    def _panel(key):
        f = tk.Frame(panels_host, bg=Colors.BG_DARK)
        _tabs[key] = f
        return f

    # ══════════════════════════════════════════
    #  A. RVC
    # ══════════════════════════════════════════
    panel_rvc = _panel("rvc")
    rvc_card, rvc_body = _section_card(
        panel_rvc,
        title="🎙️ RVC · улучшение голоса",
        subtitle="Накладывает тембр RVC-модели на XTTS. Включите и выберите модель.",
        accent=Colors.ACCENT if hasattr(Colors, "ACCENT") else None,
    )

    _rvc_enable_text = _strip_check_mark(t("chk_rvc_enable"), "Использовать RVC пост-обработку")
    chk_rvc = ctk.CTkCheckBox(
        rvc_body,
        text=_rvc_enable_text,
        variable=params["rvc_enable"],
        fg_color=Colors.BG_ACTIVE,
        hover_color=Colors.BG_HOVER,
        border_color=Colors.BORDER,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(12), "bold"),
    )
    chk_rvc.pack(anchor="w", pady=(0, 6))
    ToolTip(chk_rvc, t("tip_rvc_enable"))

    rvc_controls = tk.Frame(rvc_body, bg=Colors.BG_CARD)
    rvc_controls.pack(fill="x")

    model_row = tk.Frame(rvc_controls, bg=Colors.BG_CARD)
    model_row.pack(fill="x", pady=4)
    lbl_model_title = tk.Label(
        model_row,
        text=t("lbl_rvc_model"),
        anchor="w",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
    )
    lbl_model_title.pack(side="left")
    ToolTip(lbl_model_title, t("tip_rvc_model"))
    model_dropdown = RVCModelDropdown(
        model_row,
        params["rvc_model"],
        t,
        on_status=lambda text: _safe_call(set_status, text),
        on_progress=lambda pct: _safe_call(set_progress, pct),
        on_show_cancel=lambda cb: _safe_call(show_cancel_button, cb),
        on_hide_cancel=lambda: _safe_call(hide_cancel_button),
    )
    model_dropdown.pack(side="right")

    parameter_preview_state = {
        "loading": False,
        "playing": False,
        "token": 0,
        "play_token": 0,
        "path": None,
    }
    parameter_preview_btn = CompatCTkButton(
        model_row,
        text="▶",
        command=lambda: _toggle_parameter_preview(),
        width=scaled_size(30, min_size=28),
        height=scaled_size(30, min_size=28),
        corner_radius=8,
        fg_color=Colors.BG_INPUT,
        hover_color=Colors.BG_HOVER,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
        state="disabled",
    )
    parameter_preview_btn.pack(side="right", padx=(0, 6))
    ToolTip(
        parameter_preview_btn,
        t("tip_rvc_parameter_preview"),
    )

    source_preview_btn = CompatCTkButton(
        model_row,
        text="A",
        command=lambda: _play_source_preview(),
        width=scaled_size(30, min_size=28),
        height=scaled_size(30, min_size=28),
        corner_radius=8,
        fg_color=Colors.BG_INPUT,
        hover_color=Colors.BG_HOVER,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
        state="disabled",
    )
    source_preview_btn.pack(side="right", padx=(0, 6))
    ToolTip(source_preview_btn, t("tip_rvc_preview_source"))

    index_scale, lbl_index_title, lbl_index_val = _slider_row(
        rvc_controls,
        t("lbl_rvc_index"),
        params["rvc_index_rate"],
        0.0,
        1.0,
        0.05,
        "Насколько сильно подмешивается index-файл модели.\n"
        "Выше — ближе к тембру RVC, но возможны артефакты.",
    )
    pitch_scale, lbl_pitch_title, lbl_pitch_val = _slider_row(
        rvc_controls,
        t("lbl_rvc_pitch"),
        params["rvc_pitch_shift"],
        -12,
        12,
        1,
        "Сдвиг тона в полутонах (+ выше, − ниже).\n" "0 — без изменения высоты.",
    )

    f0_row = tk.Frame(rvc_controls, bg=Colors.BG_CARD)
    f0_row.pack(fill="x", pady=4)
    lbl_f0_title = tk.Label(
        f0_row,
        text=t("lbl_rvc_f0_method"),
        anchor="w",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
    )
    lbl_f0_title.pack(side="left")
    ToolTip(
        lbl_f0_title,
        "Алгоритм извлечения высоты тона.\n"
        "rmvpe — обычно лучший баланс; harvest/pm — альтернативы;\n"
        "crepe — точнее, но медленнее (особенно на CPU).",
    )
    f0_menu = ctk.CTkOptionMenu(
        f0_row,
        variable=params["rvc_f0_method"],
        values=["rmvpe", "harvest", "pm", "crepe"],
        fg_color=Colors.BG_INPUT,
        button_color=Colors.BG_INPUT,
        button_hover_color=Colors.BG_HOVER,
        dropdown_fg_color=Colors.BG_INPUT,
        dropdown_hover_color=Colors.BG_HOVER,
        text_color=Colors.TEXT_MAIN,
        dropdown_text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
        height=scaled_size(30, min_size=28),
        width=scaled_size(140, min_size=120),
    )
    f0_menu.pack(side="right")
    ToolTip(f0_menu, "Метод Pitch (f0) для RVC")

    advanced_label = tk.Label(
        rvc_controls,
        text=t("rvc_advanced_title"),
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10), "bold"),
    )
    advanced_label.pack(anchor="w", pady=(12, 2))
    protect_scale, protect_title, protect_value = _slider_row(
        rvc_controls,
        t("rvc_protect_label"),
        params["rvc_protect"],
        0,
        0.5,
        0.01,
        t("rvc_protect_tip"),
    )
    rms_scale, rms_title, rms_value = _slider_row(
        rvc_controls, t("rvc_rms_label"), params["rvc_rms_mix_rate"], 0, 1, 0.05, t("rvc_rms_tip")
    )
    radius_scale, radius_title, radius_value = _slider_row(
        rvc_controls,
        t("rvc_filter_label"),
        params["rvc_filter_radius"],
        0,
        3,
        1,
        t("rvc_filter_tip"),
    )

    def _update_parameter_preview_button():
        try:
            model_name = str(params["rvc_model"].get() or "")
            model_path = os.path.join(rvc_catalog.RVC_MODELS_DIR, f"{model_name}.pth")
            available = bool(
                params["rvc_enable"].get()
                and model_name
                and model_name != "Не выбрана"
                and os.path.isfile(model_path)
            )
            loading = parameter_preview_state["loading"]
            playing = parameter_preview_state["playing"]
            source_playing = playing and str(parameter_preview_state.get("path") or "").endswith(
                ".source.wav"
            )
            parameter_preview_btn.configure(
                text="…" if loading else ("■" if playing and not source_playing else "B"),
                state="normal" if available and not loading else "disabled",
                fg_color=Colors.BG_ACTIVE if playing else Colors.BG_INPUT,
                hover_color="#a3342e" if playing else Colors.BG_HOVER,
            )
            source_preview_btn.configure(
                text="■" if source_playing else "A",
                state="normal" if available and not loading else "disabled",
            )
        except Exception:
            pass

    def _resolve_parameter_preview_reference():
        try:
            from engine.gui import player as shared_player

            variable = getattr(shared_player, "ref_var", None)
            raw_path = variable.get().strip() if variable is not None else ""
            cleaner = getattr(shared_player, "clean_path", None)
            path = cleaner(raw_path) if callable(cleaner) else raw_path
            path = str(path or "")
            return path if os.path.isfile(path) else ""
        except Exception:
            return ""

    def _build_parameter_preview_request():
        model_name = str(params["rvc_model"].get() or "")
        if not model_name or model_name == "Не выбрана":
            return None, "model"
        model_path = os.path.join(rvc_catalog.RVC_MODELS_DIR, f"{model_name}.pth")
        if not os.path.isfile(model_path):
            return None, "model"
        reference_path = _resolve_parameter_preview_reference()
        if not reference_path:
            return None, "reference"

        index_rate = float(params["rvc_index_rate"].get())
        pitch_shift = int(params["rvc_pitch_shift"].get())
        f0_method = str(params["rvc_f0_method"].get() or "rmvpe")
        protect = float(params["rvc_protect"].get())
        rms_mix_rate = float(params["rvc_rms_mix_rate"].get())
        filter_radius = int(params["rvc_filter_radius"].get())
        reference_stat = os.stat(reference_path)
        model_stat = os.stat(model_path)
        index_path = os.path.join(
            rvc_catalog.RVC_MODELS_DIR,
            f"{model_name}.index",
        )
        if os.path.isfile(index_path):
            index_stat = os.stat(index_path)
            index_signature = f"{index_stat.st_size}:{index_stat.st_mtime_ns}"
        else:
            index_signature = "no-index-file"
        signature = "|".join(
            [
                os.path.abspath(reference_path),
                str(reference_stat.st_size),
                str(reference_stat.st_mtime_ns),
                os.path.abspath(model_path),
                str(model_stat.st_size),
                str(model_stat.st_mtime_ns),
                index_signature,
                f"{index_rate:.4f}",
                str(pitch_shift),
                f0_method,
                f"protect={protect:.4f}",
                f"rms={rms_mix_rate:.4f}",
                f"filter={filter_radius}",
                "source_seconds=6",
            ]
        )
        fingerprint = hashlib.sha256(signature.encode("utf-8", "replace")).hexdigest()
        cache_path = rvc_catalog.get_parameter_preview_cache_path(
            model_name,
            fingerprint,
        )
        return {
            "model_name": model_name,
            "model_path": model_path,
            "reference_path": reference_path,
            "index_rate": index_rate,
            "pitch_shift": pitch_shift,
            "f0_method": f0_method,
            "protect": protect,
            "rms_mix_rate": rms_mix_rate,
            "filter_radius": filter_radius,
            "fingerprint": fingerprint,
            "cache_path": cache_path,
        }, None

    def _prepare_parameter_preview_source(reference_path, seconds=6.0, trace_id=""):
        if sf is None:
            diagnostic_emit(
                "RVC preview audio metadata",
                f"id={trace_id}; soundfile unavailable; using original",
            )
            return reference_path, None
        temp_handle = tempfile.NamedTemporaryFile(
            prefix="xtts_rvc_parameter_source_",
            suffix=".wav",
            delete=False,
        )
        temp_path = temp_handle.name
        temp_handle.close()
        try:
            with sf.SoundFile(reference_path, "r") as source:
                diagnostic_emit(
                    "RVC preview audio metadata",
                    f"id={trace_id}; sample_rate={source.samplerate}; channels={source.channels}; frames={source.frames}; format={source.format}",
                )
                frame_count = min(
                    source.frames,
                    max(1, int(source.samplerate * float(seconds))),
                )
                data = source.read(
                    frame_count,
                    dtype="float32",
                    always_2d=True,
                )
                if data.size == 0:
                    raise ValueError("empty reference")
                sf.write(
                    temp_path,
                    data,
                    source.samplerate,
                    format="WAV",
                    subtype="PCM_16",
                )
            return temp_path, temp_path
        except Exception as error:
            diagnostic_emit(
                "RVC preview audio preparation fallback",
                f"id={trace_id}; using original reference",
                error=error,
            )
            try:
                os.remove(temp_path)
            except Exception:
                pass
            return reference_path, None

    def _on_parameter_preview_player_state(playing):
        diagnostic_emit(
            "RVC preview playback state",
            f"id={parameter_preview_state.get('trace_id', '')}; playing={bool(playing)}; path={parameter_preview_state.get('path')!r}",
        )
        parameter_preview_state["playing"] = bool(playing)
        if not playing:
            parameter_preview_state["path"] = None
        _update_parameter_preview_button()
        if playing:
            if str(parameter_preview_state.get("path") or "").endswith(".source.wav"):
                _safe_call(set_status, t("status_rvc_preview_source_playing"))
            else:
                _safe_call(
                    set_status, t("status_rvc_parameter_preview_playing", params["rvc_model"].get())
                )

    def _play_parameter_preview(path, trace_id=""):
        try:
            from engine.gui import player as shared_player

            size = os.path.getsize(path) if os.path.isfile(path) else None
            mixer = None
            try:
                mixer = shared_player.pygame.mixer.get_init() if shared_player.PYGAME_OK else None
            except Exception:
                pass
            diagnostic_emit(
                "RVC preview playback request",
                f"id={trace_id}; path={path!r}; size={size}; pygame_available={shared_player.PYGAME_OK}; mixer={mixer!r}",
            )

            parameter_preview_state["play_token"] += 1
            play_token = parameter_preview_state["play_token"]

            def on_state_change(playing):
                try:
                    win.after(
                        0,
                        lambda: (
                            _on_parameter_preview_player_state(bool(playing))
                            if play_token == parameter_preview_state["play_token"]
                            else None
                        ),
                    )
                except Exception as error:
                    diagnostic_emit(
                        "RVC preview playback callback failed", f"id={trace_id}", error=error
                    )

            parameter_preview_state["path"] = path
            parameter_preview_state["trace_id"] = trace_id
            started = shared_player.play_rvc_preview(
                path,
                on_state_change=on_state_change,
            )
            diagnostic_emit(
                "RVC preview playback dispatched", f"id={trace_id}; started={started!r}"
            )
        except Exception as error:
            diagnostic_emit(
                "RVC preview playback failed", f"id={trace_id}; path={path!r}", error=error
            )
            parameter_preview_state["playing"] = False
            parameter_preview_state["path"] = None
            _update_parameter_preview_button()
            _safe_call(
                set_status,
                t("status_rvc_parameter_preview_failed", error),
            )

    def _finish_parameter_preview(token, request, ok, error=None, trace_id=""):
        diagnostic_emit(
            "RVC preview UI completion",
            f"id={trace_id}; token={token}; current_token={parameter_preview_state['token']}; ok={ok}; error={error!r}",
        )
        if token != parameter_preview_state["token"]:
            diagnostic_emit("RVC preview ignored", f"id={trace_id}; reason=obsolete-token")
            return
        parameter_preview_state["loading"] = False
        _update_parameter_preview_button()
        if not ok:
            _safe_call(
                set_status,
                t("status_rvc_parameter_preview_failed", error or "unknown error"),
            )
            return

        try:
            current_request, reason = _build_parameter_preview_request()
            if current_request is None or current_request["fingerprint"] != request["fingerprint"]:
                diagnostic_emit(
                    "RVC preview ignored",
                    f"id={trace_id}; reason=selection-changed; missing={reason!r}",
                )
                _safe_call(set_status, t("status_rvc_parameter_preview_stale"))
                return
            _play_parameter_preview(request["cache_path"], trace_id)
        except Exception as error:
            diagnostic_emit("RVC preview UI completion failed", f"id={trace_id}", error=error)
            _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))

    def _start_parameter_preview_render(request, trace_id):
        parameter_preview_state["loading"] = True
        parameter_preview_state["token"] += 1
        token = parameter_preview_state["token"]
        diagnostic_emit(
            "RVC preview requested",
            f"id={trace_id}; model={request['model_name']!r}; reference={request['reference_path']!r}",
        )
        _update_parameter_preview_button()
        _safe_call(
            set_status,
            t(
                "status_rvc_parameter_preview_rendering",
                request["model_name"],
                request["index_rate"],
                request["pitch_shift"],
                request["f0_method"],
            ),
        )

        def worker():
            from engine.rvc_preview import render_parameter_preview

            ok = False
            error = None
            try:
                diagnostic_emit("RVC preview processor", f"id={trace_id}; initializing")
                from engine.tts import get_rvc_processor

                processor = get_rvc_processor()
                diagnostic_emit("RVC preview processor", f"id={trace_id}; ready")
                render_parameter_preview(
                    request,
                    processor,
                    lambda path: _prepare_parameter_preview_source(path, trace_id=trace_id),
                    rvc_catalog.prune_parameter_preview_cache,
                    trace_id,
                )
                ok = True
            except Exception as exc:
                error = str(exc)
                # The rendering helper reports conversion exceptions; this also
                # covers a failure while obtaining the processor.
                diagnostic_emit(
                    "RVC preview worker failed", f"id={trace_id}; error={exc}", error=exc
                )
            try:
                win.after(
                    0,
                    lambda: _finish_parameter_preview(token, request, ok, error, trace_id),
                )
            except Exception as exc:
                diagnostic_emit(
                    "RVC preview UI dispatch failed",
                    f"id={trace_id}; window may be closed",
                    error=exc,
                )

        threading.Thread(target=worker, daemon=True).start()

    def _play_source_preview():
        trace_id = uuid.uuid4().hex[:12]
        diagnostic_emit(
            "RVC preview A button",
            f"id={trace_id}; loading={parameter_preview_state['loading']}; playing={parameter_preview_state['playing']}",
        )
        if parameter_preview_state["loading"]:
            diagnostic_emit("RVC preview ignored", f"id={trace_id}; reason=already-loading")
            return
        if parameter_preview_state["playing"]:
            from engine.gui import player as shared_player

            same_source = str(parameter_preview_state.get("path") or "").endswith(".source.wav")
            shared_player.stop_rvc_preview()
            if same_source:
                return
        try:
            request, reason = _build_parameter_preview_request()
        except Exception as error:
            diagnostic_emit("RVC preview request failed", f"id={trace_id}", error=error)
            _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))
            return
        if request is None:
            diagnostic_emit("RVC preview unavailable", f"id={trace_id}; reason={reason}")
            key = (
                "status_rvc_parameter_preview_no_reference"
                if reason == "reference"
                else "status_rvc_parameter_preview_no_model"
            )
            _safe_call(set_status, t(key))
            return
        source_cache = request["cache_path"] + ".source.wav"
        cached = os.path.isfile(source_cache)
        diagnostic_emit(
            "RVC preview source cache", f"id={trace_id}; path={source_cache!r}; hit={cached}"
        )
        if not cached:
            # Prepare the same bounded reference used by B, without launching RVC.
            temp = None
            try:
                source, temp = _prepare_parameter_preview_source(
                    request["reference_path"], trace_id=trace_id
                )
                import shutil

                shutil.copyfile(source, source_cache + ".part")
                os.replace(source_cache + ".part", source_cache)
                rvc_catalog.prune_parameter_preview_cache(request["model_name"], keep=6)
            except Exception as error:
                diagnostic_emit("RVC source preview failed", f"id={trace_id}", error=error)
                _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))
                return
            finally:
                for path in (temp, source_cache + ".part"):
                    if path:
                        try:
                            os.remove(path)
                        except OSError:
                            pass
        _play_parameter_preview(source_cache, trace_id)

    def _toggle_parameter_preview():
        trace_id = uuid.uuid4().hex[:12]
        diagnostic_emit(
            "RVC preview B button",
            f"id={trace_id}; loading={parameter_preview_state['loading']}; playing={parameter_preview_state['playing']}",
        )
        if parameter_preview_state["loading"]:
            diagnostic_emit("RVC preview ignored", f"id={trace_id}; reason=already-loading")
            return
        if parameter_preview_state["playing"]:
            was_source = str(parameter_preview_state.get("path") or "").endswith(".source.wav")
            try:
                from engine.gui import player as shared_player

                shared_player.stop_rvc_preview()
            except Exception:
                parameter_preview_state["playing"] = False
                parameter_preview_state["path"] = None
                _update_parameter_preview_button()
            if not was_source:
                return

        try:
            request, reason = _build_parameter_preview_request()
        except Exception as error:
            diagnostic_emit("RVC preview request failed", f"id={trace_id}", error=error)
            _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))
            return
        if request is None:
            diagnostic_emit("RVC preview unavailable", f"id={trace_id}; reason={reason}")
            key = (
                "status_rvc_parameter_preview_no_reference"
                if reason == "reference"
                else "status_rvc_parameter_preview_no_model"
            )
            _safe_call(set_status, t(key))
            return
        cache_path = request["cache_path"]
        try:
            cached_ready = os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44
        except Exception:
            cached_ready = False
        diagnostic_emit(
            "RVC preview cache",
            f"id={trace_id}; path={cache_path!r}; hit={cached_ready}; fingerprint={request['fingerprint'][:16]}",
        )
        if cached_ready:
            diagnostic_emit(
                "RVC preview cache hit",
                f"id={trace_id}; model={request['model_name']!r}; path={cache_path!r}",
            )
            _play_parameter_preview(cache_path, trace_id)
            return
        # Preview previously bypassed the generation preflight, so missing
        # auxiliary weights could never prompt for consented preparation here.
        parameter_preview_state["loading"] = True
        _update_parameter_preview_button()
        try:
            from engine.gui.rvc_validation import confirm_rvc_selection

            diagnostic_emit("RVC preview preflight", f"id={trace_id}; starting")
            ready = confirm_rvc_selection(
                {"rvc_enable": True, "rvc_model": request["model_name"]},
                win,
                models_dir=rvc_catalog.RVC_MODELS_DIR,
                trace_id=trace_id,
            )
            diagnostic_emit("RVC preview preflight", f"id={trace_id}; ready={ready}")
        except Exception as error:
            diagnostic_emit("RVC preview preflight failed", f"id={trace_id}", error=error)
            _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))
            return
        finally:
            parameter_preview_state["loading"] = False
            _update_parameter_preview_button()
        if not ready:
            return
        try:
            if not win.winfo_exists():
                diagnostic_emit(
                    "RVC preview ignored", f"id={trace_id}; reason=window-closed-during-preflight"
                )
                return
            current, reason = _build_parameter_preview_request()
            if current is None or current["fingerprint"] != request["fingerprint"]:
                diagnostic_emit(
                    "RVC preview ignored",
                    f"id={trace_id}; reason=selection-changed-during-preflight; missing={reason!r}",
                )
                _safe_call(set_status, t("status_rvc_parameter_preview_stale"))
                return
            _start_parameter_preview_render(request, trace_id)
        except Exception as error:
            diagnostic_emit("RVC preview start failed", f"id={trace_id}", error=error)
            _safe_call(set_status, t("status_rvc_parameter_preview_failed", error))

    def _on_parameter_preview_setting_changed(*_args):
        if parameter_preview_state["playing"]:
            try:
                from engine.gui import player as shared_player

                shared_player.stop_rvc_preview()
            except Exception:
                parameter_preview_state["playing"] = False
                parameter_preview_state["path"] = None
        _update_parameter_preview_button()

    def update_rvc_state(*args):
        try:
            enabled = params["rvc_enable"].get()
            state = "normal" if enabled else "disabled"
            model_dropdown.set_enabled(enabled)
            if not enabled and parameter_preview_state["playing"]:
                try:
                    from engine.gui import player as shared_player

                    shared_player.stop_rvc_preview()
                except Exception:
                    parameter_preview_state["playing"] = False
                    parameter_preview_state["path"] = None
            _update_parameter_preview_button()
            f0_menu.configure(state=state)
            index_scale.config(
                state=state,
                fg=Colors.TEXT_MAIN if enabled else Colors.TEXT_DIM,
                troughcolor=Colors.BG_INPUT if enabled else Colors.BG_DARK,
            )
            pitch_scale.config(
                state=state,
                fg=Colors.TEXT_MAIN if enabled else Colors.TEXT_DIM,
                troughcolor=Colors.BG_INPUT if enabled else Colors.BG_DARK,
            )
            for scale in (protect_scale, rms_scale, radius_scale):
                scale.config(
                    state=state,
                    fg=Colors.TEXT_MAIN if enabled else Colors.TEXT_DIM,
                    troughcolor=Colors.BG_INPUT if enabled else Colors.BG_DARK,
                )
            dim = Colors.TEXT_MAIN if enabled else Colors.TEXT_DIM
            for w in (
                lbl_model_title,
                lbl_index_title,
                lbl_pitch_title,
                lbl_f0_title,
                advanced_label,
                protect_title,
                rms_title,
                radius_title,
            ):
                w.config(fg=dim)
            accent_or_dim = Colors.ACCENT if enabled else Colors.TEXT_DIM
            lbl_index_val.config(fg=accent_or_dim)
            lbl_pitch_val.config(fg=accent_or_dim)
            for w in (protect_value, rms_value, radius_value):
                w.config(fg=accent_or_dim)
            if enabled:
                rvc_controls.pack(fill="x")
            else:
                rvc_controls.pack_forget()
            _force_scroll_update()
        except Exception:
            pass

    params["rvc_enable"].trace_add("write", update_rvc_state)
    for preview_key in (
        "rvc_model",
        "rvc_index_rate",
        "rvc_pitch_shift",
        "rvc_f0_method",
        "rvc_protect",
        "rvc_rms_mix_rate",
        "rvc_filter_radius",
    ):
        params[preview_key].trace_add(
            "write",
            _on_parameter_preview_setting_changed,
        )
    update_rvc_state()

    # ══════════════════════════════════════════
    #  B. Trim
    # ══════════════════════════════════════════
    panel_trim = _panel("trim")
    trim_card, trim_body = _section_card(
        panel_trim,
        title="✂️ Обрезка хвоста",
        subtitle="Убирает тишину/хвост в конце. Ползунок активен только в режиме Manual.",
    )

    trim_scale, lbl_trim, _lbl_trim_val = _slider_row(
        trim_body,
        t("lbl_trim"),
        params["trim_ms"],
        0,
        300,
        10,
        "Длина обрезки конца в миллисекундах.\n" "Работает при режиме Trim = Manual.",
    )

    lbl_trim_mode = tk.Label(
        trim_body,
        text=t("lbl_trim_mode"),
        anchor="w",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(11)),
    )
    lbl_trim_mode.pack(anchor="w", pady=(8, 2))
    ToolTip(
        lbl_trim_mode,
        "Auto — умная обрезка; Manual — ваш ползунок; Off — без обрезки.",
    )

    mode_row = tk.Frame(trim_body, bg=Colors.BG_CARD)
    mode_row.pack(fill="x")
    for txt_key, val, tip in [
        (t("trim_auto"), "auto", "Автоматическая обрезка хвоста"),
        (t("trim_manual"), "manual", "Ручная обрезка — задайте длину ползунком выше"),
        (t("trim_off"), "off", "Не обрезать конец"),
    ]:
        rb = tk.Radiobutton(
            mode_row,
            text=txt_key,
            variable=params["trim_mode"],
            value=val,
            bg=Colors.BG_CARD,
            fg=Colors.TEXT_MAIN,
            selectcolor=Colors.BG_INPUT,
            activebackground=Colors.BG_CARD,
            font=("Segoe UI", scaled_font_size(9)),
        )
        rb.pack(side="left", padx=(0, 10))
        ToolTip(rb, tip)

    def update_trim_state(*args):
        if not trim_scale:
            return
        try:
            if params["trim_mode"].get() == "manual":
                trim_scale.config(state="normal", fg=Colors.TEXT_MAIN, troughcolor=Colors.BG_INPUT)
                lbl_trim.config(fg=Colors.TEXT_MAIN)
            else:
                trim_scale.config(state="disabled", fg=Colors.TEXT_DIM, troughcolor=Colors.BG_DARK)
                lbl_trim.config(fg=Colors.TEXT_DIM)
        except Exception:
            pass

    params["trim_mode"].trace_add("write", update_trim_state)
    update_trim_state()

    # ══════════════════════════════════════════
    #  C. Output
    # ══════════════════════════════════════════
    panel_out = _panel("out")
    out_card, out_body = _section_card(
        panel_out,
        title="💾 Вывод",
        subtitle="Формат файла, де-эссер и авто-проверка качества чанков.",
    )

    lbl_fmt = tk.Label(
        out_body,
        text=t("lbl_export_format"),
        anchor="w",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(11)),
    )
    lbl_fmt.pack(anchor="w", pady=(0, 2))
    ToolTip(lbl_fmt, "Итоговый формат файла после генерации.")

    fmt_row = tk.Frame(out_body, bg=Colors.BG_CARD)
    fmt_row.pack(fill="x", pady=(0, 8))
    rb_wav = tk.Radiobutton(
        fmt_row,
        text="WAV",
        variable=params["export_format"],
        value="wav",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        selectcolor=Colors.BG_INPUT,
        activebackground=Colors.BG_CARD,
        font=("Segoe UI", scaled_font_size(9)),
    )
    rb_wav.pack(side="left", padx=(0, 10))
    ToolTip(rb_wav, "Без потерь, больше размер — лучше для монтажа.")
    rb_mp3 = tk.Radiobutton(
        fmt_row,
        text="MP3 192k",
        variable=params["export_format"],
        value="mp3",
        bg=Colors.BG_CARD,
        fg=Colors.TEXT_MAIN,
        selectcolor=Colors.BG_INPUT,
        activebackground=Colors.BG_CARD,
        font=("Segoe UI", scaled_font_size(9)),
    )
    rb_mp3.pack(side="left")
    ToolTip(rb_mp3, "Меньший размер, сжатие с потерями.")

    # Де-эссер — постобработка вывода (рядом с форматом/QC), не параметр модели
    _slider_row(
        out_body,
        t("lbl_deesser"),
        params["de_esser_intensity"],
        0.0,
        2.0,
        0.1,
        "Подавление шипящих (s/sh) в итоговом аудио.\n0 — выкл, выше — сильнее фильтрация.",
    )

    _qc_text = _strip_check_mark(t("chk_qc"), "Контроль качества (перегенерация брака)")
    qc_cb = ctk.CTkCheckBox(
        out_body,
        text=_qc_text,
        variable=params["qc_enabled"],
        fg_color=Colors.BG_ACTIVE,
        hover_color=Colors.BG_HOVER,
        border_color=Colors.BORDER,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(12), "bold"),
    )
    qc_cb.pack(anchor="w", pady=(8, 0))
    ToolTip(qc_cb, t("tip_qc"))

    declick_cb = ctk.CTkCheckBox(
        out_body,
        text=t("audio_declick_option"),
        variable=params["declick_joins"],
        fg_color=Colors.BG_ACTIVE,
        hover_color=Colors.BG_HOVER,
        border_color=Colors.BORDER,
        text_color=Colors.TEXT_MAIN,
        font=("Segoe UI", scaled_font_size(10)),
    )
    declick_cb.pack(anchor="w", pady=(8, 0))
    ToolTip(declick_cb, t("audio_declick_tip"))

    # ══════════════════════════════════════════
    #  D. XTTS (параметры генерации модели)
    # ══════════════════════════════════════════
    panel_xtts = _panel("xtts")
    xtts_card, xtts_body = _section_card(
        panel_xtts,
        title="🎛 Параметры XTTS",
        subtitle="Тонкая настройка генерации. Обычно достаточно значений пресета.",
    )

    fields = [
        (
            "temperature",
            t("lbl_temperature"),
            0.1,
            1.0,
            0.05,
            "Случайность голоса.\nВыше — разнообразнее, ниже — стабильнее.",
        ),
        (
            "top_p",
            t("lbl_top_p"),
            0.1,
            1.0,
            0.05,
            "Ограничивает набор вероятных вариантов (nucleus sampling).",
        ),
        ("top_k", t("lbl_top_k"), 10, 100, 5, "Сколько лучших вариантов рассматривает модель."),
        (
            "repetition_penalty",
            t("lbl_rep_penalty"),
            1.0,
            20.0,
            0.5,
            "Штраф за повторы. Выше — меньше зацикливаний.",
        ),
        ("speed", t("lbl_speed"), 0.75, 2.25, 0.05, "Скорость речи. 1.0 — нормальная."),
        (
            "prosody_intensity",
            t("lbl_prosody"),
            0.0,
            2.0,
            0.1,
            "Выразительность / интонация (просодия).",
        ),
    ]
    for key, label, from_, to, res, hint in fields:
        _slider_row(xtts_body, label, params[key], from_, to, res, hint)

    def reset():
        defaults = {
            "Высокое качество": (0.70, 0.30, 80, 13.0, 1.0, 100, "auto", 0.0, 0.8),
            "Нарратив": (0.75, 0.25, 85, 18.0, 0.9, 80, "auto", 0.5, 0.7),
            "Динамика": (0.82, 0.20, 100, 16.0, 1.1, 60, "auto", 1.1, 1.0),
            "Экспрессия": (0.88, 0.30, 90, 14.0, 1.0, 100, "auto", 1.3, 1.3),
        }
        d = defaults.get(preset_name, (0.70, 0.30, 80, 13.0, 1.0, 80, "auto", 0.8, 1.0))
        params["temperature"].set(d[0])
        params["top_p"].set(d[1])
        params["top_k"].set(d[2])
        params["repetition_penalty"].set(d[3])
        params["speed"].set(d[4])
        params["trim_ms"].set(d[5])
        params["trim_mode"].set(d[6])
        params["prosody_intensity"].set(d[7])
        params["de_esser_intensity"].set(d[8])
        params["export_format"].set("wav")
        params["declick_joins"].set(False)

        rvc_defaults = {
            "Высокое качество": (False, "Не выбрана", 0.75, 0, "rmvpe"),
            "Нарратив": (False, "Не выбрана", 0.85, 0, "rmvpe"),
            "Динамика": (False, "Не выбрана", 0.65, 0, "pm"),
            "Экспрессия": (False, "Не выбрана", 0.75, 0, "harvest"),
        }
        rd = rvc_defaults.get(preset_name, (False, "Не выбрана", 0.75, 0, "rmvpe"))
        params["rvc_enable"].set(rd[0])
        params["rvc_model"].set(rd[1])
        params["rvc_index_rate"].set(rd[2])
        params["rvc_pitch_shift"].set(rd[3])
        params["rvc_f0_method"].set(rd[4])
        params["rvc_protect"].set(0.33)
        params["rvc_rms_mix_rate"].set(0.25)
        params["rvc_filter_radius"].set(3)

    def _force_scroll_update():
        try:
            win.update_idletasks()
            canvas = scroll._parent_canvas
            bbox = canvas.bbox("all")
            if bbox:
                canvas.configure(scrollregion=bbox)
            _normalize_scroll_position()
        except Exception:
            pass

    # Стартовая вкладка: последняя из settings.json, иначе RVC
    _start_tab = "rvc"
    try:
        _st = _load_app_settings() if callable(_load_app_settings) else {}
        cand = (_st or {}).get("quality_settings_last_tab")
        if cand in ("rvc", "trim", "out", "xtts"):
            _start_tab = cand
    except Exception:
        pass
    _show_tab(_start_tab)

    win.after(200, _force_scroll_update)
    win.after(500, _force_scroll_update)
    win.after(150, lambda: _apply_window_icon(win))
