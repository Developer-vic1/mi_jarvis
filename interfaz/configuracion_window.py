"""
interfaz/configuracion_window.py — Ventana independiente GTK4 de Configuración de Jarvis.

Implementa una ventana de escritorio real (Gtk.Window):
- HeaderBar de sistema GTK4 (título, subtítulo, minimizar, cerrar)
- Arrastrable, movible y redimensionable libremente por el escritorio
- Posición y tamaño recordados
- Estructurada en 7 secciones accesibles mediante Stack/Sidebar:
  1. GENERAL
  2. AUDIO
  3. VOZ
  4. APARIENCIA (11 paletas de color con vista previa en vivo)
  5. COMPORTAMIENTO
  6. SISTEMA
  7. DIAGNÓSTICO
"""

import json
import logging
import os
import subprocess
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, GLib, Gio

from temas.gestor_temas import gestor_temas
from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.interfaz.configuracion")

CONFIG_WINDOW_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "datos", "ui_config_window.json"
)


class ConfiguracionJarvisWindow(Gtk.Window):
    """
    Ventana independiente GTK4 de Configuración de Jarvis.
    """

    DEFAULT_W, DEFAULT_H = 380, 520

    def __init__(self, parent_window=None) -> None:
        super().__init__()

        self.set_title("JARVIS Configuración")
        self.set_default_size(self.DEFAULT_W, self.DEFAULT_H)
        self.set_resizable(True)

        if parent_window:
            self.set_transient_for(parent_window)

        # ── 1. Construir HeaderBar ───────────────────────────────────────────
        self._construir_headerbar()

        # ── 2. Construir UI Principal con Stack y Sidebar ────────────────────
        self._construir_ui()

        # ── 3. Cargar CSS de la paleta activa ────────────────────────────────
        self._actualizar_css()

        # ── 4. Restaurar Posición/Tamaño ─────────────────────────────────────
        self._restaurar_posicion()

        # ── 5. Escuchar cambios de tema en tiempo real ──────────────────────
        bus.suscribir(Eventos.CAMBIO_TEMA, self._on_cambio_tema_evento)

        self.connect("close-request", self._on_close_request)
        logger.info("ConfiguracionJarvisWindow creada.")

    def _construir_headerbar(self) -> None:
        """Construye la HeaderBar nativa GTK4."""
        header = Gtk.HeaderBar()
        header.set_show_title_buttons(True)

        # Título y subtítulo
        lbl_titulo = Gtk.Label(label="JARVIS Configuración")
        lbl_titulo.set_markup("<b>J A R V I S</b>  —  <small>Configuración</small>")
        header.set_title_widget(lbl_titulo)

        self.set_titlebar(header)

    def _construir_ui(self) -> None:
        """Construye la distribución de pestañas/secciones."""
        main_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.set_child(main_box)

        # Stack de contenidos
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._stack.set_transition_duration(200)

        # Sidebar para cambiar de pestaña
        self._sidebar = Gtk.StackSidebar()
        self._sidebar.set_stack(self._stack)
        self._sidebar.set_size_request(180, -1)

        main_box.append(self._sidebar)
        main_box.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        main_box.append(self._stack)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)

        # ── Crear las 7 secciones ─────────────────────────────────────────────
        self._stack.add_titled(self._crear_seccion_general(), "general", "GENERAL")
        self._stack.add_titled(self._crear_seccion_audio(), "audio", "AUDIO")
        self._stack.add_titled(self._crear_seccion_voz(), "voz", "VOZ")
        self._stack.add_titled(self._crear_seccion_apariencia(), "apariencia", "APARIENCIA")
        self._stack.add_titled(self._crear_seccion_comportamiento(), "comportamiento", "COMPORTAMIENTO")
        self._stack.add_titled(self._crear_seccion_sistema(), "sistema", "SISTEMA")
        self._stack.add_titled(self._crear_seccion_diagnostico(), "diagnostico", "DIAGNÓSTICO")

    def _crear_contenedor_seccion(self) -> tuple[Gtk.ScrolledWindow, Gtk.Box]:
        """Helper para crear una sección scrolleable limpia."""
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_start(24)
        box.set_margin_end(24)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        scroll.set_child(box)
        return scroll, box

    # ── 1. SECCIÓN GENERAL ───────────────────────────────────────────────────
    def _crear_seccion_general(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>CONFIGURACIÓN GENERAL DEL ASISTENTE</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        # Autostart Linux
        box_auto = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl_auto = Gtk.Label(label="Iniciar automáticamente al encender Linux:")
        lbl_auto.set_hexpand(True)
        lbl_auto.set_halign(Gtk.Align.START)
        sw_auto = Gtk.Switch()
        desktop_file = os.path.expanduser("~/.config/autostart/jarvis.desktop")
        sw_auto.set_active(os.path.exists(desktop_file))
        sw_auto.connect("state-set", self._on_autostart_toggled)
        box_auto.append(lbl_auto)
        box_auto.append(sw_auto)
        box.append(box_auto)

        # Saludo Inicial
        box_saludo = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl_saludo = Gtk.Label(label="Activar saludo dinámico con clima al iniciar:")
        lbl_saludo.set_hexpand(True)
        lbl_saludo.set_halign(Gtk.Align.START)
        sw_saludo = Gtk.Switch()
        sw_saludo.set_active(True)
        box_saludo.append(lbl_saludo)
        box_saludo.append(sw_saludo)
        box.append(box_saludo)

        # Confirmación para oraciones compuestas
        box_comp = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl_comp = Gtk.Label(label="Pedir confirmación en comandos compuestos o múltiples:")
        lbl_comp.set_hexpand(True)
        lbl_comp.set_halign(Gtk.Align.START)
        sw_comp = Gtk.Switch()
        sw_comp.set_active(True)
        box_comp.append(lbl_comp)
        box_comp.append(sw_comp)
        box.append(box_comp)

        return scroll

    # ── 2. SECCIÓN AUDIO ─────────────────────────────────────────────────────
    def _crear_seccion_audio(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()
        from nucleo.audio_security import gestor_audio_security

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>CAPTURA DE MICRÓFONO Y SELECCIÓN DE DISPOSITIVO</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        lbl_mic = Gtk.Label(label="Dispositivo de micrófono físico:")
        lbl_mic.set_halign(Gtk.Align.START)
        box.append(lbl_mic)

        combo_mic = Gtk.ComboBoxText()
        dispositivos = gestor_audio_security.listar_dispositivos()
        idx_actual, _ = gestor_audio_security.resolver_microfono_fisico()

        active_pos = -1
        combo_map = []
        for d in dispositivos:
            if d.tipo == "INPUT_PHYSICAL":
                txt = f"🎤 {d.nombre} (Índice {d.index})"
                combo_map.append((d.index, True))
                combo_mic.append_text(txt)
                if idx_actual == d.index:
                    active_pos = len(combo_map) - 1
            elif d.tipo == "SYSTEM_MONITOR_BLOCKED":
                txt = f"🚫 [BLOQUEADO] {d.nombre}"
                combo_map.append((d.index, False))
                combo_mic.append_text(txt)

        if active_pos >= 0:
            combo_mic.set_active(active_pos)

        def _on_mic_changed(cb):
            pos = cb.get_active()
            if 0 <= pos < len(combo_map):
                idx_target, es_permitido = combo_map[pos]
                if es_permitido:
                    gestor_audio_security.fijar_microfono_seleccionado(idx_target)

        combo_mic.connect("changed", _on_mic_changed)
        box.append(combo_mic)

        # Botón recalibrar
        btn_recal = Gtk.Button(label="Recalibrar Ruido Ambiental Ahora")
        btn_recal.connect("clicked", self._on_recalibrar_clicked)
        box.append(btn_recal)

        return scroll

    # ── 3. SECCIÓN VOZ ───────────────────────────────────────────────────────
    def _crear_seccion_voz(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>SÍNTESIS DE VOZ Y TTS PIPER</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        lbl_modelo = Gtk.Label(label="Modelo ONNX actual: es_ES-davefx-medium")
        lbl_modelo.set_halign(Gtk.Align.START)
        box.append(lbl_modelo)

        # Botón de prueba de voz
        btn_prueba = Gtk.Button(label="🔊 Probar Voz de JARVIS")
        btn_prueba.connect("clicked", lambda b: self._probar_voz())
        box.append(btn_prueba)

        return scroll

    # ── 4. SECCIÓN APARIENCIA (11 PALETAS CON PREVIEW) ───────────────────────
    def _crear_seccion_apariencia(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>PALETAS DE COLORES Y TEMAS DEL SISTEMA</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        # Grid de paletas
        flow = Gtk.FlowBox()
        flow.set_valign(Gtk.Align.START)
        flow.set_max_children_per_line(2)
        flow.set_selection_mode(Gtk.SelectionMode.NONE)

        for nombre_tema in gestor_temas.listar_temas():
            paleta = gestor_temas.PALETAS_DISPONIBLES[nombre_tema]
            btn_paleta = Gtk.Button()

            box_item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box_item.set_margin_start(8)
            box_item.set_margin_end(8)
            box_item.set_margin_top(8)
            box_item.set_margin_bottom(8)

            lbl_nombre = Gtk.Label(label=nombre_tema.replace("jarvis_", "").upper())
            lbl_nombre.set_halign(Gtk.Align.START)

            # Previews de parches de color (Primary, Surface, Accent)
            box_swatches = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for col in [paleta.PRIMARY, paleta.SURFACE, paleta.ACCENT, paleta.TEXT]:
                lbl_swatch = Gtk.Label(label="   ")
                lbl_swatch.set_markup(f'<span background="{col}">     </span>')
                box_swatches.append(lbl_swatch)

            box_item.append(lbl_nombre)
            box_item.append(box_swatches)
            btn_paleta.set_child(box_item)

            def _hacer_cambio(b, nt=nombre_tema):
                gestor_temas.cambiar_tema(nt)

            btn_paleta.connect("clicked", _hacer_cambio)
            flow.append(btn_paleta)

        box.append(flow)
        return scroll

    # ── 5. SECCIÓN COMPORTAMIENTO ────────────────────────────────────────────
    def _crear_seccion_comportamiento(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>TIEMPOS DE ESPERA Y ACTIVACIÓN POR WAKE WORD</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        lbl_words = Gtk.Label(label="Wake words activas: 'Jarvis', 'oye jarvis', 'hey jarvis', 'yarvis', 'jarbi'")
        lbl_words.set_halign(Gtk.Align.START)
        box.append(lbl_words)

        return scroll

    # ── 6. SECCIÓN SISTEMA ───────────────────────────────────────────────────
    def _crear_seccion_sistema(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>ESTADO DEL SISTEMA Y PROCESOS DE LINUX</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        lbl_info = Gtk.Label(label="SingleInstance: Unix Domain Socket activo (/tmp/jarvis_instance.lock)")
        lbl_info.set_halign(Gtk.Align.START)
        box.append(lbl_info)

        return scroll

    # ── 7. SECCIÓN DIAGNÓSTICO ───────────────────────────────────────────────
    def _crear_seccion_diagnostico(self) -> Gtk.Widget:
        scroll, box = self._crear_contenedor_seccion()

        lbl_hdr = Gtk.Label()
        lbl_hdr.set_markup("<b>DIAGNÓSTICO AUTOMÁTICO DE COMPONENTES</b>")
        lbl_hdr.set_halign(Gtk.Align.START)
        box.append(lbl_hdr)

        btn_diag = Gtk.Button(label="⚙️ Ejecutar Diagnóstico Completo del Sistema")
        btn_diag.connect("clicked", self._on_ejecutar_diagnostico_clicked)
        box.append(btn_diag)

        self._lbl_diag_resultado = Gtk.Label(label="Haz clic para ejecutar diagnóstico.")
        self._lbl_diag_resultado.set_halign(Gtk.Align.START)
        box.append(self._lbl_diag_resultado)

        return scroll

    # ── CALLBACKS & UTILIDADES ───────────────────────────────────────────────

    def _probar_voz(self) -> None:
        from nucleo.voz import hablar
        hablar("Probando síntesis de voz de Jarvis. Sistemas de audio funcionando correctamente.")

    def _on_recalibrar_clicked(self, btn) -> None:
        try:
            from nucleo.escucha import recalibrar_microfono
            recalibrar_microfono()
            logger.info("Recalibración ejecutada desde interfaz.")
        except Exception as e:
            logger.error("Error al recalibrar: %s", e)

    def _on_autostart_toggled(self, sw, state) -> bool:
        desktop_file = os.path.expanduser("~/.config/autostart/jarvis.desktop")
        if state:
            os.makedirs(os.path.dirname(desktop_file), exist_ok=True)
            launcher = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "jarvis_launcher.sh"
            )
            content = f"""[Desktop Entry]
Type=Application
Name=JARVIS
Exec={launcher}
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
"""
            with open(desktop_file, "w", encoding="utf-8") as f:
                f.write(content)
        else:
            if os.path.exists(desktop_file):
                os.remove(desktop_file)
        return False

    def _on_ejecutar_diagnostico_clicked(self, btn) -> None:
        try:
            diag_script = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "diagnostico.py"
            )
            venv_py = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "venv", "bin", "python"
            )
            res = subprocess.run([venv_py, diag_script], capture_output=True, text=True, timeout=10)
            self._lbl_diag_resultado.set_text(res.stdout[-300:] if res.stdout else "Diagnóstico ejecutado.")
        except Exception as e:
            self._lbl_diag_resultado.set_text(f"Error al ejecutar diagnóstico: {e}")

    def _on_cambio_tema_evento(self, evento, datos) -> None:
        self._actualizar_css()

    DEFAULT_W, DEFAULT_H = 380, 520

    def _actualizar_css(self) -> None:
        paleta = gestor_temas.obtener_paleta()
        css = f"""
        window {{
            background-color: {paleta.BACKGROUND};
            color: {paleta.TEXT};
        }}
        headerbar {{
            background-color: {paleta.SURFACE};
            color: {paleta.TEXT};
            border-bottom: 1px solid {paleta.BORDER};
        }}
        headerbar label {{
            color: {paleta.PRIMARY};
        }}
        stacksidebar list {{
            background-color: {paleta.SURFACE};
            color: {paleta.TEXT};
            border-right: 1px solid {paleta.BORDER};
        }}
        stacksidebar row {{
            padding: 8px 12px;
            color: {paleta.TEXT_DIM};
        }}
        stacksidebar row:selected {{
            background-color: {paleta.PRIMARY}33;
            color: {paleta.PRIMARY};
            font-weight: bold;
        }}
        stacksidebar row:hover {{
            background-color: {paleta.SURFACE_2};
            color: {paleta.TEXT};
        }}
        button {{
            background-color: {paleta.SURFACE_2};
            color: {paleta.TEXT};
            border: 1px solid {paleta.BORDER};
            border-radius: 6px;
            padding: 6px 12px;
        }}
        button:hover {{
            background-color: {paleta.PRIMARY}33;
            border-color: {paleta.PRIMARY};
            color: {paleta.PRIMARY};
        }}
        button:active {{
            background-color: {paleta.PRIMARY}55;
            border-color: {paleta.PRIMARY};
        }}
        entry {{
            background-color: {paleta.SURFACE_2};
            color: {paleta.TEXT};
            border: 1px solid {paleta.BORDER};
            border-radius: 6px;
            padding: 6px 10px;
        }}
        entry:focus {{
            border-color: {paleta.PRIMARY};
            background-color: {paleta.SURFACE};
        }}
        combobox, dropdown {{
            background-color: {paleta.SURFACE_2};
            color: {paleta.TEXT};
            border: 1px solid {paleta.BORDER};
            border-radius: 6px;
        }}
        popover, popover contents, popover listview, popover row {{
            background-color: {paleta.SURFACE};
            color: {paleta.TEXT};
        }}
        popover row:hover {{
            background-color: {paleta.PRIMARY}33;
            color: {paleta.PRIMARY};
        }}
        switch {{
            background-color: {paleta.SURFACE_2};
            border: 1px solid {paleta.BORDER};
            border-radius: 12px;
        }}
        switch:checked {{
            background-color: {paleta.PRIMARY};
        }}
        label {{
            color: {paleta.TEXT};
        }}
        label.dim-label {{
            color: {paleta.TEXT_DIM};
        }}
        separator {{
            background-color: {paleta.BORDER};
        }}
        scrollbar slider {{
            background-color: {paleta.BORDER};
            border-radius: 4px;
        }}
        """
        provider = Gtk.CssProvider()
        provider.load_from_string(css)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _on_close_request(self, window) -> bool:
        self._guardar_posicion()
        return False  # Permitir cerrar

    def _guardar_posicion(self) -> None:
        try:
            w, h = self.get_default_size()
            os.makedirs(os.path.dirname(CONFIG_WINDOW_PATH), exist_ok=True)
            with open(CONFIG_WINDOW_PATH, "w") as f:
                json.dump({"width": w, "height": h}, f)
        except Exception as e:
            logger.debug("No se pudo guardar posición de configuración: %s", e)

    def _restaurar_posicion(self) -> None:
        try:
            if os.path.exists(CONFIG_WINDOW_PATH):
                with open(CONFIG_WINDOW_PATH) as f:
                    cfg = json.load(f)
                w = cfg.get("width", self.DEFAULT_W)
                h = cfg.get("height", self.DEFAULT_H)
                self.set_default_size(w, h)
        except Exception as e:
            logger.debug("No se pudo restaurar posición de configuración: %s", e)
