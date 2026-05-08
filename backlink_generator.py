from gi.repository import Nemo, GObject, Gtk, Gio, Gdk  
import os  
  
GO_UP_LABEL = "UP ⇑"  
TOOLTIP = "Ir a la carpeta padre"  
  
class UpButtonWidget(Gtk.Box):
    KEY_UP = Gdk.KEY_Up
    KEY_ALT = Gdk.ModifierType.MOD1_MASK

    def __init__(self, window, uri):  
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)  
        self.window = window  
        self.uri = uri  
        self._focus_before_click = None  
          
        btn = Gtk.Button.new_with_label(GO_UP_LABEL)  
        btn.set_tooltip_text(TOOLTIP)  
        btn.set_focus_on_click(False)  
        btn.set_hexpand(True)  
        btn.get_style_context().add_class("linked")  
          
        # Desactivar si este panel está en raíz  
        if self.is_at_root():  
            btn.set_sensitive(False)  
            btn.set_tooltip_text("Ya estás en la raíz del sistema de archivos")  
          
        btn.connect("button-press-event", self.on_button_press)  
        btn.connect("clicked", self.on_clicked)  
          
        self.pack_start(btn, True, True, 10)  
        self.set_margin_bottom(5)
        self.show_all()  
  
    def is_at_root(self):  
        return self.uri == "file:///"  
  
    def on_button_press(self, button, event):  
        self._focus_before_click = self.window.get_focus()  
        return False  
  
    def find_parent_pane(self, widget):  
        while widget:  
            if "NemoWindowPane" in type(widget).__name__:  
                return widget  
            widget = widget.get_parent()  
        return None  
  
    def is_button_in_focused_pane(self, button):  
        if not self._focus_before_click:  
            return True  
          
        focused_pane = self.find_parent_pane(self._focus_before_click)  
        button_pane = self.find_parent_pane(button)  
          
        return focused_pane == button_pane  
  
    def change_to_button_pane(self, button):  
        if not self.is_button_in_focused_pane(button):  
            toplevel = self.window.get_toplevel()  
            Gtk.accel_groups_activate(toplevel, Gdk.KEY_F6, Gdk.ModifierType(0))  
  
    def navigate_up(self):  
        toplevel = self.window.get_toplevel()  
        Gtk.accel_groups_activate(toplevel, self.KEY_UP, self.KEY_ALT)  
  
    def on_clicked(self, button):  
        if not button.get_sensitive():  
            return  
              
        if not self.is_button_in_focused_pane(button):  
            self.change_to_button_pane(button)  
          
        self.navigate_up()  
              
class UpButtonExtension(GObject.GObject, Nemo.LocationWidgetProvider):  
    def __init__(self):  
        pass  
  
    def get_widget(self, uri, window):  
        return UpButtonWidget(window, uri)
