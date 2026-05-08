import os
import sys
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Nemo', '3.0')
gi.require_version('Vte', '2.91')
gi.require_version('Gdk', '3.0')

from gi.repository import Nemo, Gtk, GLib, GObject, Vte, Gio, Gdk

class NemoConsoleExtension(GObject.GObject, Nemo.LocationWidgetProvider):
    KEY_SWITCH_PANE   = Gdk.KEY_F6
    KEY_LOCATION_BAR  = Gdk.KEY_l
    MOD_LOCATION_BAR  = Gdk.ModifierType.CONTROL_MASK

    def __init__(self):
        super().__init__()
        self.sessions = {}
        self._sync_lock = False 
        self._focus_before_click = None

    def get_widget(self, uri, window):
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        container.set_name("nemo-console-root")
        GLib.idle_add(self._sync_console, container, window, uri)
        return container

    def find_parent_pane(self, widget):
        while widget:
            if "NemoWindowPane" in type(widget).__name__:
                return widget
            widget = widget.get_parent()
        return None

    def is_widget_in_focused_pane(self, widget, window):
        focus_now = self._focus_before_click or window.get_focus()
        if not focus_now:
            return True
        target_pane = self.find_parent_pane(widget)
        focused_pane = self.find_parent_pane(focus_now)
        if not target_pane or not focused_pane:
            return True
        return target_pane == focused_pane

    def ensure_correct_pane_active(self, widget, window):
        if not self.is_widget_in_focused_pane(widget, window):
            toplevel = window.get_toplevel()
            Gtk.accel_groups_activate(toplevel, self.KEY_SWITCH_PANE, Gdk.ModifierType(0))

    def _ensure_panel_active_for_terminal(self, terminal, window):
        focus_widget = window.get_focus()
        if not focus_widget:
            return
        target_pane = self.find_parent_pane(terminal)
        focused_pane = self.find_parent_pane(focus_widget)
        if target_pane and focused_pane and target_pane != focused_pane:
            toplevel = window.get_toplevel()
            Gtk.accel_groups_activate(toplevel, self.KEY_SWITCH_PANE, Gdk.ModifierType(0))

    def _on_button_pressed(self, btn, event, window):
        self._focus_before_click = window.get_focus()
        return False

    def _on_terminal_button_press(self, terminal, event, window):
        self._ensure_panel_active_for_terminal(terminal, window)
        GLib.idle_add(terminal.grab_focus)
        return False

    def _on_button_toggled(self, btn, pane_id, window):
        session = self.sessions.get(pane_id)
        if not session:
            return
        if btn.get_active():
            self._activate_terminal(pane_id)
        else:
            self._deactivate_terminal(pane_id)
        self._focus_before_click = None
    
    def _on_key_press(self, terminal, event):
        key = event.keyval
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK

        if ctrl and shift and key == Gdk.KEY_C:
            terminal.copy_clipboard()
            return True
        elif ctrl and shift and key == Gdk.KEY_V:
            terminal.paste_clipboard()
            return True
        return False

    def _activate_terminal(self, pane_id):
        session = self.sessions[pane_id]
        container = session['container']
        window   = session['window']
        uri      = session['state']['uri']

        terminal = Vte.Terminal()
        terminal.set_size(80, 10)
        terminal.set_can_focus(True)
        terminal.connect("current-directory-uri-changed", self._on_directory_changed, pane_id)
        terminal.connect("button-press-event", self._on_terminal_button_press, window)
        terminal.connect("key-press-event", self._on_key_press)

        path = self._uri_to_path(uri)
        terminal.spawn_sync(Vte.PtyFlags.DEFAULT, path, ["/bin/bash", "--login"],
                            None, GLib.SpawnFlags.DEFAULT, None, None, None)
        
        terminal.set_margin_start(5)   
        terminal.set_margin_end(5)     
        terminal.set_margin_bottom(10)

        GLib.timeout_add(500, self._inject_bash_sync, pane_id)
        
        # Agregamos margen inferior a la terminal para mantener consistencia visual
        terminal.set_margin_bottom(10)
        
        container.pack_start(terminal, True, True, 0)
        container.show_all()

        session['terminal'] = terminal
        session['state']['active'] = True
        session['is_internal_cd'] = True
        
        self._send_cd(terminal, uri)
        GLib.timeout_add(800, self._release_internal_flag, session)
        GLib.timeout_add(150, self._safe_focus_terminal, pane_id)

    def _deactivate_terminal(self, pane_id):
        session = self.sessions[pane_id]
        terminal = session.get('terminal')
        if terminal:
            terminal.disconnect_by_func(self._on_directory_changed)
            terminal.disconnect_by_func(self._on_terminal_button_press)
            container = session['container']
            if terminal.get_parent() == container:
                container.remove(terminal)
            terminal.destroy()
            session['terminal'] = None

        session['state']['active'] = False
        window = session['window']
        btn = session['btn']

        self.ensure_correct_pane_active(btn, window)
        pane = session.get('pane')
        if pane:
            slot = None
            if hasattr(pane, 'get_slot'):
                slot = pane.get_slot()
            else:
                for s in getattr(window, 'get_slots', lambda: getattr(window, 'slots', []))():
                    if hasattr(s, 'get_pane') and s.get_pane() == pane:
                        slot = s
                        break
            if slot:
                view = slot.get_current_view()
                if view and hasattr(view, 'grab_focus'):
                    view.grab_focus()
                    return

        window.grab_focus()

    def _safe_focus_terminal(self, pane_id):
        session = self.sessions.get(pane_id)
        if session and session['state']['active'] and session.get('terminal'):
            term = session['terminal']
            if term.get_realized():
                self.ensure_correct_pane_active(session['btn'], session['window'])
                term.grab_focus()
        return False

    def _sync_console(self, container, window, uri):
        pane = self.find_parent_pane(container)
        if not pane:
            GLib.idle_add(self._sync_console, container, window, uri)
            return False

        pane_id = id(pane)

        if pane_id not in self.sessions:
            self.sessions[pane_id] = self._create_new_session(uri, window, container, pane, pane_id)
        else:
            session = self.sessions[pane_id]
            session['container'] = container
            if session['state']['uri'] != uri:
                session['state']['uri'] = uri
            self._reparent_widgets(session, container)

            if session['state']['active'] and session.get('terminal'):
                session['is_internal_cd'] = True
                self._send_cd(session['terminal'], uri)
                GLib.timeout_add(800, self._release_internal_flag, session)

        self._ensure_top_priority(container)
        return False

    def _create_new_session(self, uri, window, container, pane, pane_id):
        action_bar = Gtk.ActionBar()
        btn = Gtk.ToggleButton()
        btn.set_image(Gtk.Image.new_from_icon_name("utilities-terminal-symbolic", Gtk.IconSize.MENU))
        btn.set_focus_on_click(False)
        btn.connect("button-press-event", self._on_button_pressed, window)
        btn.connect("toggled", self._on_button_toggled, pane_id, window)

        # CONFIGURACIÓN DE EXPANSIÓN Y MÁRGENES (Padding manual)
        btn.set_hexpand(True)  # El botón se estirará para ocupar todo el ancho disponible
        
        action_bar.set_margin_start(10)   # Padding de 10px a la izquierda
        action_bar.set_margin_end(10)     # Padding de 10px a la derecha
        action_bar.set_margin_bottom(10)  # Padding de 10px abajo
        
        # Agregamos el botón a la ActionBar asegurando que se expanda horizontalmente
        action_bar.pack_start(btn)
        container.pack_start(action_bar, False, False, 0)
        container.show_all()

        return {
            'container': container,
            'window': window,
            'btn': btn,
            'action_bar': action_bar,
            'terminal': None,
            'state': {'active': False, 'uri': uri},
            'pane': pane,           
            'is_internal_cd': False
        }

    def _reparent_widgets(self, session, container):
        ab = session['action_bar']
        if ab.get_parent() != container:
            if ab.get_parent():
                ab.get_parent().remove(ab)
            container.pack_start(ab, False, False, 0)

        term = session.get('terminal')
        if term and session['state']['active']:
            if term.get_parent() != container:
                if term.get_parent():
                    term.get_parent().remove(term)
                container.pack_start(term, True, True, 0)
        container.show_all()
        if session['state']['active']:
            if term: term.show()
        else:
            if term: term.hide()

    def _inject_bash_sync(self, pane_id):
        session = self.sessions.get(pane_id)
        if not session or not session['state']['active']:
            return False
        terminal = session.get('terminal')
        if not terminal or not terminal.get_realized():
            return False
            
        script = (
            b"function vte_osc7 { printf \"\\033]7;file://%s%s\\033\\\\\" \"$HOSTNAME\" \"$PWD\"; }; "
            b"PROMPT_COMMAND=\"history -a; vte_osc7; $PROMPT_COMMAND\"; "
            b"printf '\\033[r\\033[H\\033[2J'; "
            b"history -d $HISTCMD\n"
        )
        terminal.feed_child(script)
        return False

    def _on_directory_changed(self, terminal, pane_id):
        if self._sync_lock:
            return
        session = self.sessions.get(pane_id)
        if not session or not session['state']['active'] or session.get('is_internal_cd'):
            return

        uri = terminal.get_current_directory_uri()
        if not uri:
            return
        try:
            path = GLib.filename_from_uri(uri)[0]
        except:
            return

        window = session['window']
        if not window:
            return
        self._sync_lock = True
        GLib.idle_add(self._emulate_location_change, window, path, pane_id)

    def _emulate_location_change(self, window, path, pane_id):
        toplevel = window.get_toplevel() or window
        Gtk.accel_groups_activate(toplevel, self.KEY_LOCATION_BAR, self.MOD_LOCATION_BAR)
        GLib.timeout_add(150, self._type_path_and_enter, window, path, pane_id)
        return False

    def _type_path_and_enter(self, window, path, pane_id):
        entry = window.get_focus()
        if isinstance(entry, Gtk.Entry):
            entry.set_text(path)
            entry.emit("activate")
        GLib.timeout_add(200, self._refocus_terminal, pane_id)
        return False

    def _refocus_terminal(self, pane_id):
        session = self.sessions.get(pane_id)
        if session and session['state']['active']:
            terminal = session.get('terminal')
            if terminal and terminal.get_realized():
                terminal.grab_focus()
        GLib.timeout_add(300, self._release_sync_lock)
        return False

    def _release_sync_lock(self):
        self._sync_lock = False
        return False

    def _release_internal_flag(self, session):
        session['is_internal_cd'] = False
        return False

    def _uri_to_path(self, uri):
        try:
            if uri.startswith("file://"):
                return GLib.filename_from_uri(uri)[0]
        except:
            pass
        return os.path.expanduser("~")

    def _send_cd(self, terminal, uri):
        path = self._uri_to_path(uri)
        comando = f" cd '{path}' && printf '\\033[r\\033[H\\033[2J' ; history -d $HISTCMD\n".encode('utf-8')
        terminal.feed_child(comando)

    def _ensure_top_priority(self, container):
        parent = container.get_parent()
        if parent:
            parent.reorder_child(container, 0)