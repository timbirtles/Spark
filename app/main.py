#!/usr/bin/env python3
import shutil
import subprocess
import sys
from mpris import MprisServer

def _show_fatal_error(title: str, message: str) -> None:
    print(f"{title}: {message}", file=sys.stderr)

    if shutil.which("zenity"):
        subprocess.run(["zenity", "--error", "--title", title, "--text", message], check=False)
        return
    if shutil.which("kdialog"):
        subprocess.run(["kdialog", "--title", title, "--error", message], check=False)
        return
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Spark", "-u", "critical", title, message], check=False)
        return


def check_dependencies() -> None:
    missing_packages = []

    for module, package in [
        ("gi", "python-gobject"),
        ("numpy", "python-numpy"),
        ("soundfile", "python-soundfile"),
        ("mutagen", "python-mutagen"),
        ("showinfm", "python-show-in-file-manager"),
    ]:
        try:
            __import__(module)
        except ImportError:
            missing_packages.append(package)

    gi_errors = []
    if "python-gobject" not in missing_packages:
        import gi
        for ns, ver in [("Gtk", "4.0"), ("Adw", "1"), ("Gst", "1.0")]:
            try:
                gi.require_version(ns, ver)
            except ValueError as exc:
                gi_errors.append(f"{ns} {ver}: {exc}")

    if missing_packages or gi_errors:
        lines = ["Spark cannot start because required dependencies are missing:\n"]
        if missing_packages:
            lines.append("Missing packages: " + ", ".join(missing_packages))
            lines.append("Install with: sudo pacman -S " + " ".join(missing_packages))
        if gi_errors:
            lines.append("\nGI / typelib errors:")
            lines.extend(f"- {e}" for e in gi_errors)
        _show_fatal_error("Missing Dependencies", "\n".join(lines))
        sys.exit(1)

check_dependencies()

import os
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gst', '1.0')

from gi.repository import Adw, Gtk, Gdk, Gio
from window import MusicPlayerWindow

Adw.init()
current_dir = os.path.dirname(os.path.abspath(__file__))
bundled_icons = os.path.join(current_dir, "icons", "hicolor")
if os.path.isdir(bundled_icons):
    display = Gdk.Display.get_default()
    icon_theme = Gtk.IconTheme.get_for_display(display)
    icon_theme.add_search_path(os.path.join(current_dir, "icons"))

class MusicPlayerApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="com.example.SparkPlayer",
            flags=Gio.ApplicationFlags.HANDLES_OPEN
        )
        self.window = None

    def do_activate(self):
        if not self.window:
            style_manager = Adw.StyleManager.get_default()
            style_manager.set_color_scheme(Adw.ColorScheme.PREFER_DARK) 

            self.window = MusicPlayerWindow(application=self)
            self.mpris = MprisServer(self.window)
            
            current_dir = os.path.dirname(os.path.abspath(__file__))
            if os.path.exists(os.path.join(current_dir, "spark-logo.png")):
                display = Gdk.Display.get_default()
                icon_theme = Gtk.IconTheme.get_for_display(display)
                icon_theme.add_search_path(current_dir)
                self.window.set_icon_name("spark-logo")
            
        self.window.present()

    def do_open(self, files, n_files, hint):
        # Fire standard activation routines to create window allocations
        self.do_activate()
        
        # Loop through incoming file vectors dropped onto application wrappers
        for gfile in files:
            file_path = gfile.get_path()
            if file_path and file_path.lower().endswith(('.mp3', '.flac', '.wav', '.aac', '.m4a')):
                auto_play = self.window.config.get("play_on_open")
                if self.window.current_track_index == -1:
                    self.window.clear_queue()
                if auto_play:
                    self.window.remove_track_from_queue(self.window.current_track_index)
                self.window.add_track_to_queue(file_path, auto_play)

if __name__ == "__main__":
    app = MusicPlayerApp()
    sys.exit(app.run(sys.argv))