import os
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib
import utils

class TrackRow(Gtk.ListBoxRow):
    __gtype_name__ = 'TrackRow'

    def __init__(self, file_path, window_ref):
        super().__init__()
        self.file_path = file_path
        self.window = window_ref

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(16)
        box.set_margin_end(16)
        
        self.icon = Gtk.Image.new_from_icon_name("image-missing-symbolic")
        box.append(self.icon)
        
        label = Gtk.Label(label=os.path.basename(file_path))
        track_info = next((t for t in window_ref.queue if t["path"] == file_path), None)

        if track_info:
            label.set_text(track_info["title"])
        label.set_halign(Gtk.Align.START)
        box.append(label)

        self.set_child(box)

        # Drag Source Setup
        drag_source = Gtk.DragSource.new()
        drag_source.set_actions(Gdk.DragAction.MOVE)
        drag_source.connect("prepare", self._on_drag_prepare)
        self.add_controller(drag_source)

        # Drop Target Setup
        drop_target = Gtk.DropTarget.new(TrackRow.__gtype__, Gdk.DragAction.MOVE)
        drop_target.connect("drop", self._on_row_dropped)
        self.add_controller(drop_target)

        GLib.idle_add(self._safe_load_thumbnail)

    def _on_drag_prepare(self, source, x, y):
        return Gdk.ContentProvider.new_for_value(self)

    def _on_row_dropped(self, drop_target, src_row, x, y):
        if not isinstance(src_row, TrackRow) or src_row == self:
            return False

        listbox = self.get_parent()
        if not listbox:
            return False

        src_index = src_row.get_index()
        dest_index = self.get_index()

        listbox.remove(src_row)
        listbox.insert(src_row, dest_index)

        self.window.reorder_queue_data(src_index, dest_index)
        
        GLib.idle_add(lambda: listbox.select_row(src_row))
        return True

    def _safe_load_thumbnail(self):
        art_file_path = utils.get_directory_art_path(self.file_path)
        if art_file_path:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    art_file_path, 32, 32, True
                )
                texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                self.icon.set_from_paintable(texture)
            except Exception as e:
                print(f"Failed loading row thumbnail: {e}")
        return False