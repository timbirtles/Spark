import os
import random
from datetime import timedelta
import itertools
from gi.repository import Gtk, Adw, Gst, GLib, Gdk, Gio
from showinfm import show_in_file_manager
import utils
from widgets import TrackRow
from config import ConfigStore
from concurrent.futures import ThreadPoolExecutor

APP_DIR = os.path.dirname(os.path.abspath(__file__))

def resolve_app_asset(filename: str) -> str:
    if os.path.isabs(filename):
        return filename
    return os.path.join(APP_DIR, filename)

class MusicPlayerWindow(Adw.ApplicationWindow):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._batch_buffers = {}
        self._pending_batch_generation =  0
        self._io_executor = ThreadPoolExecutor(max_workers=6)  # Background worker that handles waveform generation
        
        self.set_title("Spark")
        self.set_default_size(850, 500)

        Gst.init(None)
        self.player = Gst.ElementFactory.make("playbin", "player")
        
        self.is_playing = False
        self.queue = []
        self.shuffled_indices = []
        self.shuffle_enabled = False
        self.current_track_index = -1
        self.repeat_current = False
        self.art_file_path = None

        self._track_uid_counter = itertools.count(1)
        self.consumed_track_ids = set()
        
        self.waveform_peaks = []
        self.track_duration = 0 
        self.current_position = 0
        self.track_duration_seconds = 0

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        window_title = Adw.WindowTitle(title="Spark")
        header_bar.set_title_widget(window_title)
        toolbar_view.add_top_bar(header_bar)

        main_layout = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        toolbar_view.set_content(main_layout)

        self.mpris = None


        # LEFT PANEL
        self.left_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.left_panel.set_margin_top(20)
        self.left_panel.set_margin_bottom(20)
        self.left_panel.set_margin_start(20)
        self.left_panel.set_margin_end(10)
        self.left_panel.set_hexpand(False)
        self.left_panel.set_halign(Gtk.Align.FILL)
        self.left_panel.set_size_request(320, 300)
        main_layout.append(self.left_panel)

        main_layout.add_css_class("spark-window-bg")
        
        self.dynamic_bg_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self.dynamic_bg_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.queue_group = Adw.PreferencesGroup(title="Play Queue")
        self.left_panel.append(self.queue_group)

        scrolled_window = Gtk.ScrolledWindow()
        scrolled_window.set_vexpand(True)
        scrolled_window.set_propagate_natural_height(True)
        
        self.queue_listbox = Gtk.ListBox()
        self.queue_listbox.add_css_class("boxed-list")
        self.queue_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        scrolled_window.set_child(self.queue_listbox)

        self.queue_overlay = Gtk.Overlay()
        self.queue_overlay.set_child(scrolled_window)
        self.queue_group.add(self.queue_overlay)

        self.placeholder_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.placeholder_box.set_valign(Gtk.Align.CENTER)
        self.placeholder_box.set_halign(Gtk.Align.CENTER)
        self.placeholder_box.add_css_class("dim-label")
        
        placeholder_icon = Gtk.Image.new_from_icon_name("spark-list-add")
        placeholder_icon.set_pixel_size(32)
        
        placeholder_label = Gtk.Label(label="Click to add tracks\nor drag and drop")
        placeholder_label.set_justify(Gtk.Justification.CENTER)
        placeholder_label.set_wrap(True)
        
        self.placeholder_box.append(placeholder_icon)
        self.placeholder_box.append(placeholder_label)
        
        
        placeholder_click = Gtk.GestureClick.new()
        placeholder_click.set_button(1)
        placeholder_click.connect("pressed", lambda gesture, n_press, x, y: self.on_open_file(None))
        self.placeholder_box.add_controller(placeholder_click)
        self.left_panel.append(self.placeholder_box)

        self.separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        main_layout.append(self.separator)

        # RIGHT PANEL
        right_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        right_panel.set_margin_top(32)
        right_panel.set_margin_bottom(32)
        right_panel.set_margin_start(24)
        right_panel.set_margin_end(24)
        right_panel.set_hexpand(True)
        right_panel.set_vexpand(True)
        right_panel.set_halign(Gtk.Align.FILL)
        main_layout.append(right_panel)

        self.albumart_frame = Gtk.AspectFrame(ratio=1.0, obey_child=False)
        self.albumart_frame.set_hexpand(True)
        self.albumart_frame.set_vexpand(True)
        self.albumart_frame.set_halign(Gtk.Align.FILL)
        self.albumart_frame.set_valign(Gtk.Align.FILL)
        self.albumart_frame.set_overflow(Gtk.Overflow.HIDDEN)
        self.albumart_frame.add_css_class("rounded-album-art")

        self.albumart = Gtk.Picture()
        self.albumart.set_hexpand(True)
        self.albumart.set_vexpand(True)
        self.albumart.set_can_shrink(True)
        self.albumart.set_content_fit(Gtk.ContentFit.COVER)
        # Prevent huge JPEGs/PNGs from inflating the window's natural size
        self.albumart.set_size_request(1, 1)
        self.albumart_frame.set_size_request(160, 160)

        self.albumart_frame.set_child(self.albumart)
        right_panel.append(self.albumart_frame)
        self.update_artwork_to_app_logo()

        timeline_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        timeline_container.set_hexpand(False)
        timeline_container.set_halign(Gtk.Align.CENTER)
        timeline_container.set_size_request(350, 85)

        self.waveform_area = Gtk.DrawingArea()
        self.waveform_area.set_content_height(65)
        self.waveform_area.set_content_width(350)
        self.waveform_area.set_hexpand(False)
        self.waveform_area.set_vexpand(False)
        self.waveform_area.set_halign(Gtk.Align.CENTER)
        self.waveform_area.set_size_request(350, 65)
        self.waveform_area.set_draw_func(self.render_waveform)

        self.waveform_area = Gtk.DrawingArea()
        self.waveform_area.set_content_height(65)
        self.waveform_area.set_hexpand(True)
        self.waveform_area.set_size_request(350, 65)
        self.waveform_area.set_draw_func(self.render_waveform)

        waveform_click = Gtk.GestureClick.new()
        waveform_click.set_button(1)
        waveform_click.connect("pressed", self.on_waveform_seek)
        self.waveform_area.add_controller(waveform_click)
        timeline_container.append(self.waveform_area)

        labels_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        labels_row.set_hexpand(True)

        self.current_time_label = Gtk.Label(label="")
        self.current_time_label.add_css_class("dim-label")
        self.current_time_label.set_halign(Gtk.Align.START)
        labels_row.append(self.current_time_label)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        labels_row.append(spacer)

        self.remaining_time_label = Gtk.Label(label="")
        self.remaining_time_label.add_css_class("dim-label")
        self.remaining_time_label.set_halign(Gtk.Align.END)
        labels_row.append(self.remaining_time_label)

        timeline_container.append(labels_row)
        right_panel.append(timeline_container)

        text_meta_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text_meta_box.set_halign(Gtk.Align.CENTER)
        text_meta_box.set_valign(Gtk.Align.CENTER) 

        self.title_label = Gtk.Label(label="No track loaded")
        self.title_label.add_css_class("bold")
        self.title_label.add_css_class("text-large")
        self.title_label.set_wrap(True)
        self.title_label.set_justify(Gtk.Justification.CENTER)
        self.title_label.set_ellipsize(3)
        self.title_label.set_max_width_chars(30)
        text_meta_box.append(self.title_label)

        self.subtitle_label = Gtk.Label(label="")
        self.subtitle_label.add_css_class("body")
        self.subtitle_label.add_css_class("dim-label")
        self.subtitle_label.set_wrap(True)
        self.subtitle_label.set_justify(Gtk.Justification.CENTER)
        self.subtitle_label.set_valign(Gtk.Align.START) 
        self.subtitle_label.set_ellipsize(3)
        self.subtitle_label.set_max_width_chars(40)
        text_meta_box.append(self.subtitle_label)
        right_panel.append(text_meta_box)

        # CONTROL BOX 1
        controls_box1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=15)
        controls_box1.set_halign(Gtk.Align.CENTER)

        self.skipbackward_btn = Gtk.Button(icon_name="spark-media-skip-backward")
        self.skipbackward_btn.add_css_class("circular")
        self.skipbackward_btn.connect("clicked", lambda b: self.skip_track(forward=False))
        controls_box1.append(self.skipbackward_btn)
        self.skipbackward_btn.set_sensitive(False)
        

        self.play_btn = Gtk.Button(icon_name="spark-media-playback-start")
        self.play_btn.connect("clicked", self.toggle_playback)
        self.play_btn.add_css_class("suggested-action")
        self.play_btn.add_css_class("pill") 
        controls_box1.append(self.play_btn)
        self.play_btn.set_sensitive(False)

        self.skipforward_btn = Gtk.Button(icon_name="spark-media-skip-forward")
        self.skipforward_btn.add_css_class("circular")
        self.skipforward_btn.connect("clicked", lambda b: self.skip_track(forward=True))
        controls_box1.append(self.skipforward_btn)
        right_panel.append(controls_box1)
        self.skipforward_btn.set_sensitive(False)

        # CONTROL BOX 2 
        controls_box2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=15)
        controls_box2.set_halign(Gtk.Align.CENTER)

        self.lowvolume_icon = Gtk.Image.new_from_icon_name("spark-audio-volume-low")
        self.lowvolume_icon.add_css_class("dim-label")
        controls_box2.append(self.lowvolume_icon)

        self.audio_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL)
        self.audio_scale.add_css_class("custom-volume-slider")
        self.audio_scale.set_range(0, 100)
        self.audio_scale.set_size_request(150, -1)
        self.audio_scale.set_value(100)
        self.audio_scale.connect("value-changed", self.on_volume_changed)
        controls_box2.append(self.audio_scale)

        self.highvolume_icon = Gtk.Image.new_from_icon_name("spark-audio-volume-high")
        self.highvolume_icon.add_css_class("dim-label")
        controls_box2.append(self.highvolume_icon)
        right_panel.append(controls_box2)

        # CONTROL BOX 3
        controls_box3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=15)
        controls_box3.set_halign(Gtk.Align.CENTER)

        self.toggle_sidebar_btn = Gtk.Button(icon_name="spark-sidebar-expand-left")
        self.toggle_sidebar_btn.connect("clicked", self.on_toggle_sidebar_clicked)
        controls_box3.append(self.toggle_sidebar_btn)

        self.shuffle_btn = Gtk.Button(icon_name="spark-media-playlist-shuffle")
        self.shuffle_btn.connect("clicked", self.toggle_shuffle)
        controls_box3.append(self.shuffle_btn)

        self.repeat_btn = Gtk.Button(icon_name="spark-media-playlist-repeat")
        self.repeat_btn.connect("clicked", self.repeat_current_track)
        controls_box3.append(self.repeat_btn)

        self.other_btn = Gtk.MenuButton()
        self.other_btn.set_icon_name("spark-view-more")

        self.settings_btn = Gtk.Button(icon_name="spark-configure")
        self.settings_btn.connect("clicked", lambda b: [context_popover.popdown(), self.open_settings_dialog()])
        controls_box3.append(self.settings_btn)
        
        context_popover = Gtk.Popover()
        popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        popover_box.set_margin_top(6)
        popover_box.set_margin_bottom(6)
        popover_box.set_margin_start(6)
        popover_box.set_margin_end(6)
        
        open_action_btn = Gtk.Button(label="Open File...", has_frame=False)
        open_action_btn.set_halign(Gtk.Align.START)
        open_action_btn.connect("clicked", lambda b: [context_popover.popdown(), self.on_open_file(b)])
        popover_box.append(open_action_btn)
        
        clear_action_btn = Gtk.Button(label="Clear Queue", has_frame=False)
        clear_action_btn.set_halign(Gtk.Align.START)
        clear_action_btn.add_css_class("destructive-action")
        clear_action_btn.connect("clicked", lambda b: [context_popover.popdown(), self.clear_queue()])
        popover_box.append(clear_action_btn)
        
        context_popover.set_child(popover_box)
        self.other_btn.set_popover(context_popover)
        controls_box3.append(self.other_btn)
        right_panel.append(controls_box3)

        drop_target = Gtk.DropTarget.new(Gdk.FileList.__gtype__, Gdk.DragAction.COPY)
        drop_target.connect("drop", self.on_file_drop)
        self.add_controller(drop_target)

        queue_click = Gtk.GestureClick.new()
        queue_click.set_button(1)
        queue_click.connect("pressed", self.on_queue_row_clicked)
        self.queue_listbox.add_controller(queue_click)

        queue_right_click = Gtk.GestureClick.new()
        queue_right_click.set_button(3)
        queue_right_click.connect("pressed", self.on_queue_row_right_clicked)
        self.queue_listbox.add_controller(queue_right_click)

        bus = self.player.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_gst_message)

        GLib.timeout_add(200, self.update_playback_timeline)

        self.config = ConfigStore()
        self.init_with_config()
        self.apply_custom_spacing()

    def _notify_mpris(self):
        app = self.get_application()
        mpris = getattr(app, "mpris", None)
        if mpris:
            mpris.emit_properties_changed()

    def on_toggle_sidebar_clicked(self, button):
            is_visible = not self.left_panel.get_visible()
            self.left_panel.set_visible(is_visible)
            self.separator.set_visible(is_visible)
            self.config.set("show_sidebar", is_visible)

    def on_open_file(self, button):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Select Audio File")
        dialog.open(self, None, self.on_file_selected)

    def on_file_selected(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            path = file.get_path() if file else None
            if path:
                self.enqueue_files([path])
        except Exception as e:
            print(f"Error selecting file: {e}")

    def _set_albumart_icon(self, icon_name, size=200):
        display = Gdk.Display.get_default()
        icon_theme = Gtk.IconTheme.get_for_display(display)
        paintable = icon_theme.lookup_icon(
            icon_name,
            None,
            size,
            self.get_scale_factor(),
            self.get_direction(),
            Gtk.IconLookupFlags.NONE,
        )
        self.albumart.set_paintable(paintable)


    def update_artwork_to_app_logo(self):
        path = "spark-logo.png"
        self.update_artwork_from_image(path, self.albumart)

    def update_artwork_from_image(self, path, image_widget):
        resolved_path = resolve_app_asset(path)
        try:
            texture = Gdk.Texture.new_from_filename(resolved_path)
            image_widget.set_paintable(texture)
            self.art_file_path = Gio.File.new_for_path(resolved_path).get_uri()
            return True
        except Exception as e:
            print(f"Failed to load image file {resolved_path}: {e}")
            return False

    def update_artwork_from_track_directory(self, image_widget, audio_file_path, target_size=200):
        art_file_path = utils.get_directory_art_path(audio_file_path)
        if art_file_path and self.update_artwork_from_image(art_file_path, image_widget):
            return

        self.art_file_path = None
        self._set_albumart_icon("spark-image-missing", target_size)


    def render_waveform(self, drawing_area, cr, width, height):
        if not self.waveform_peaks:
            return

        percentage = 0.0
        if self.track_duration > 0:
            percentage = self.current_position / self.track_duration

        total_bars = len(self.waveform_peaks)
        bar_spacing = 2
        bar_width = max(1.0, (width - (total_bars * bar_spacing)) / total_bars)
        center_y = height / 2

        for i, peak in enumerate(self.waveform_peaks):
            x = i * (bar_width + bar_spacing)
            bar_height = peak * height * 0.8

            if (i / total_bars) <= percentage:
                cr.set_source_rgba(0.2, 0.55, 0.94, 1.0) 
            else:
                cr.set_source_rgba(0.7, 0.7, 0.7, 0.25)   

            cr.set_line_width(bar_width)
            cr.set_line_cap(1)
            cr.move_to(x + (bar_width / 2), center_y - (bar_height / 2))
            cr.line_to(x + (bar_width / 2), center_y + (bar_height / 2))
            cr.stroke()

    def on_waveform_seek(self, gesture, n_press, x, y):
        if self.track_duration <= 0:
            return

        width = self.waveform_area.get_width()
        click_percentage = max(0.0, min(1.0, x / width))
        target_nanoseconds = int(click_percentage * self.track_duration)

        success = self.player.seek_simple(
            Gst.Format.TIME, 
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT, 
            target_nanoseconds
        )
        if success:
            self.current_position = target_nanoseconds
            self.waveform_area.queue_draw()

    def update_playback_timeline(self):
        if not self.is_playing:
            return True

        # Update UI when track first loaded
        if self.track_duration <= 0:
            success, duration = self.player.query_duration(Gst.Format.TIME)
            if success:
                self.track_duration = duration

        success, position = self.player.query_position(Gst.Format.TIME)
        limit = 0
        if success:
            self.current_position = position
            self.waveform_area.queue_draw()

            track_info = self.queue[self.current_track_index]
            limit = track_info.get("playable_duration_limit", self.track_duration)
            
            if self.current_position >= limit and limit > 0:
                if self.repeat_current:
                    self.play_track_at_index(self.current_track_index)
                else:
                    self.skip_track(forward=True)
                return True

        self.current_time_label.set_text(utils.format_time_string(self.current_position))
        remaining_nanos = max(0, limit - self.current_position)
        self.remaining_time_label.set_text(f"-{utils.format_time_string(remaining_nanos)}")
        return True

    def determine_and_update_seek_options(self):
        if self.shuffle_enabled:
            can_skip_backward = len(self.shuffled_indices) > 1 and self.current_track_index != self.shuffled_indices[0]
            can_skip_forward = len(self.shuffled_indices) > 1 and self.current_track_index != self.shuffled_indices[-1]
        else:
            can_skip_backward = self.current_track_index > 0
            can_skip_forward = self.current_track_index < len(self.queue) - 1
        self.update_seek_buttons(can_skip_backward, can_skip_forward)

    def update_seek_buttons(self, can_skip_backward, can_skip_forward):
        self.skipbackward_btn.set_sensitive(can_skip_backward)
        self.skipforward_btn.set_sensitive(can_skip_forward)

    def update_play_button(self, can_toggle):
        self.play_btn.set_sensitive(can_toggle)

    def enqueue_files(self, file_paths):
        paths = [p for p in file_paths if p]
        if not paths:
            return

        self._pending_batch_generation += 1
        gen = self._pending_batch_generation
        self._batch_buffers[gen] = {
            "next_idx": 0,
            "ready": {},
            "total": len(paths),
        }

        trim_silence = bool(self.config.get("trim_silence"))

        def _prepare_one(idx, file_path):
            if gen != self._pending_batch_generation:
                return
            try:
                meta = utils.get_track_metadata(file_path)
                waveform = utils.generate_track_waveform_shape(file_path)
                meta["path"] = file_path
                meta["waveform"] = waveform

                cut_mark_seconds = meta["duration"]
                if trim_silence and len(waveform) > 0:
                    silence_threshold = 0.03
                    for w_idx in range(len(waveform) - 1, -1, -1):
                        if waveform[w_idx] > silence_threshold:
                            cut_mark_seconds = meta["duration"] * ((w_idx + 1) / len(waveform))
                            break
                meta["playable_duration_limit"] = int(cut_mark_seconds * Gst.SECOND)

                GLib.idle_add(self._commit_ordered_track, gen, idx, meta)
            except Exception as exc:
                print(f"Failed to prepare {file_path}: {exc}")
                GLib.idle_add(self._commit_ordered_track, gen, idx, None)

        for idx, file_path in enumerate(paths):
            self._io_executor.submit(_prepare_one, idx, file_path)


    def _commit_ordered_track(self, gen, idx, meta):
        if gen != self._pending_batch_generation:
            return False

        buf = self._batch_buffers.get(gen)
        if not buf:
            return False

        buf["ready"][idx] = meta
        committed_any = False

        while buf["next_idx"] in buf["ready"]:
            track_metadata = buf["ready"].pop(buf["next_idx"])
            buf["next_idx"] += 1

            if track_metadata is None:
                continue
            
            track_metadata["uid"] = next(self._track_uid_counter)
            first_new_index = len(self.queue)
            self.queue.append(track_metadata)
            row = TrackRow(track_metadata["path"], self)
            self.queue_listbox.append(row)
            if self.shuffle_enabled:
                self.shuffled_indices.append(len(self.queue) - 1)

            if self.current_track_index == -1:
                self.play_track_at_index(first_new_index)
            else:
                self.update_queue_length_label()
            committed_any = True

        if buf["next_idx"] >= buf["total"]:
            self._batch_buffers.pop(gen, None)

        if committed_any:
            self.determine_and_update_seek_options()
            self._notify_mpris()
        return False

    def update_queue_length_label(self):
        remaining_seconds = 0.0
        for idx in self._candidate_remaining_indices():
            track = self.queue[idx]
            if track["uid"] in self.consumed_track_ids:
                continue
            remaining_seconds += self._track_duration_seconds(track)

        if remaining_seconds <= 0:
            self.queue_group.set_description("")
            return

        formatted = str(timedelta(seconds=int(round(remaining_seconds))))
        self.queue_group.set_description(f"Remainig queue length: {formatted}")


    def play_track_at_index(self, index):
        if index < 0 or index >= len(self.queue):
            self.player.set_state(Gst.State.NULL)
            self.play_btn.set_icon_name("spark-media-playback-start")
            self.is_playing = False
            self.current_track_index = -1
            self.current_time_label.set_text("")
            self.remaining_time_label.set_text("")
            self.update_queue_length_label()
            self.update_seek_buttons(False, False)
            self._notify_mpris()
            return
            
        self.current_track_index = index
        self._mark_track_consumed(index)
        self.update_queue_length_label()
        track_info = self.queue[index]
        file_path = track_info["path"]

        row = self.queue_listbox.get_row_at_index(index)
        self.queue_listbox.select_row(row)

        self.player.set_state(Gst.State.NULL)
        
        uri = f"file://{file_path}"
        self.player.set_property("uri", uri)
        self.waveform_peaks = track_info["waveform"]
    
        self.current_position = 0
        self.waveform_area.queue_draw()
        
        self.current_time_label.set_text("00:00")
        self.remaining_time_label.set_text("-" + utils.format_time_string(track_info["duration"] * Gst.SECOND))
        self.track_duration_seconds = track_info["duration"]
        self.track_duration = track_info["duration"] * Gst.SECOND


        self.title_label.set_text(track_info["title"])
        combined_subtitle = f"{track_info['artist']} • {track_info['album']}"
        self.subtitle_label.set_text(combined_subtitle)

        self.title_label.queue_resize()
        self.subtitle_label.queue_resize()

        self.player.set_state(Gst.State.PLAYING)
        self.play_btn.set_icon_name("spark-media-playback-pause")
        self.is_playing = True
        self.update_play_button(True)
        self.update_artwork_from_track_directory(self.albumart, file_path, target_size=200)
        self._notify_mpris()

        self.determine_and_update_seek_options()
        self.update_background_gradient(file_path)
        self._notify_mpris()

    def on_volume_changed(self, scale):
        volume_percent = round(scale.get_value())
        self.change_volume(volume_percent / 100.0)
        self.config.set("volume_level", volume_percent)
        self._notify_mpris()

    def change_volume(self, volume_level):
        self.player.set_property("volume", volume_level)

    def clear_queue(self):
        self.queue.clear()
        self.queue_listbox.remove_all()
        self._batch_buffers.clear()
        self.player.set_state(Gst.State.NULL)
        self.current_track_index = -1
        self.title_label.set_text("No track loaded")
        self.consumed_track_ids.clear()
        self.update_queue_length_label()
        self.subtitle_label.set_text("")
        self.current_time_label.set_text("")
        self.remaining_time_label.set_text("")
        self.update_artwork_to_app_logo()
        self.waveform_peaks = []
        self.waveform_area.queue_draw()
        self.is_playing = False
        self.play_btn.set_icon_name("spark-media-playback-start")
        self._notify_mpris()

    def repeat_current_track(self, button):
        if not self.repeat_current:
            self.repeat_current = True
            self.repeat_btn.add_css_class("suggested-action")
        else:
            self.repeat_current = False
            self.repeat_btn.remove_css_class("suggested-action")
        self._notify_mpris()

    def toggle_shuffle(self, button):
        self.shuffle_enabled = not self.shuffle_enabled
        if self.shuffle_enabled:
            self.shuffle_btn.add_css_class("suggested-action")
            self.shuffled_indices = list(range(len(self.queue)))
            if self.current_track_index in self.shuffled_indices:
                self.shuffled_indices.remove(self.current_track_index)
                random.shuffle(self.shuffled_indices)
                self.shuffled_indices.insert(0, self.current_track_index)
            else:
                random.shuffle(self.shuffled_indices)
        else:
            self.shuffle_btn.remove_css_class("suggested-action")
            self.shuffled_indices.clear()
        self.update_queue_length_label()
        self._notify_mpris()

    def skip_track(self, forward=True):
        if not self.queue:
            return

        if 0 <= self.current_track_index < len(self.queue):
            self._mark_track_consumed(self.current_track_index)

        if self.shuffle_enabled and self.shuffled_indices:
            if self.current_track_index in self.shuffled_indices:
                current_shuf_pos = self.shuffled_indices.index(self.current_track_index)
                next_shuf_pos = current_shuf_pos + (1 if forward else -1)
                if 0 <= next_shuf_pos < len(self.shuffled_indices):
                    self.play_track_at_index(self.shuffled_indices[next_shuf_pos])
                    return
            self.update_queue_length_label()
            return

        next_index = self.current_track_index + (1 if forward else -1)
        if 0 <= next_index < len(self.queue):
            self.play_track_at_index(next_index)
        else:
            self.update_queue_length_label()
    



    def add_track_to_queue(self, file_path):
        track_metadata = utils.get_track_metadata(file_path)
        waveform = utils.generate_track_waveform_shape(file_path)
       
        track_metadata["path"] = file_path
        track_metadata["waveform"] = waveform
        track_metadata["uid"] = next(self._track_uid_counter)
        self.queue.append(track_metadata)
        new_index = len(self.queue) - 1

        cut_mark_seconds = track_metadata["duration"]
        silence_threshold = 0.03
        for idx in range(len(waveform) - 1, -1, -1):
            if waveform[idx] > silence_threshold:
                completion_percentage = (idx + 1) / len(waveform)
                cut_mark_seconds = track_metadata["duration"] * completion_percentage
                break
        track_metadata["playable_duration_limit"] = int(cut_mark_seconds * Gst.SECOND)
        
        row = TrackRow(file_path, self)
        self.queue_listbox.append(row)

        if self.shuffle_enabled:
            self.shuffled_indices.append(new_index)

        if self.current_track_index == -1:
            self.play_track_at_index(0)

        self.determine_and_update_seek_options()
        self._notify_mpris()

    def on_file_drop(self, drop_target, value, x, y):
        if not isinstance(value, Gdk.FileList):
            return False

        dropped_paths = [
            f.get_path()
            for f in value.get_files()
            if f.get_path()
            and f.get_path().lower().endswith((".mp3", ".flac", ".wav", ".aac", ".m4a"))
        ]
        if not dropped_paths:
            return False


        self.enqueue_files(dropped_paths)
        return True


    def reorder_queue_data(self, src_index, dest_index):
            if (
                src_index == dest_index
                or src_index < 0
                or dest_index < 0
                or src_index >= len(self.queue)
                or dest_index >= len(self.queue)
            ):
                return

            track_data = self.queue.pop(src_index)
            self.queue.insert(dest_index, track_data)

            if self.current_track_index == src_index:
                self.current_track_index = dest_index
            elif src_index < self.current_track_index <= dest_index:
                self.current_track_index -= 1
            elif dest_index <= self.current_track_index < src_index:
                self.current_track_index += 1

            # Keep listbox row order aligned when reordering programmatically (e.g., move-to-top)
            row = self.queue_listbox.get_row_at_index(src_index)
            if row is not None:
                self.queue_listbox.remove(row)
                self.queue_listbox.insert(row, dest_index)

            if self.shuffle_enabled:
                self.shuffled_indices = list(range(len(self.queue)))
                if self.current_track_index in self.shuffled_indices:
                    self.shuffled_indices.remove(self.current_track_index)
                    random.shuffle(self.shuffled_indices)
                    self.shuffled_indices.insert(0, self.current_track_index)

            self.update_queue_length_label()
            self.determine_and_update_seek_options()
            self._notify_mpris()

    def on_queue_row_clicked(self, gesture, n_press, x, y):
        if n_press == 2:
            selected_row = self.queue_listbox.get_selected_row()
            if selected_row:
                self.play_track_at_index(selected_row.get_index())

    def on_queue_row_right_clicked(self, gesture, n_press, x, y):
        selected_row = self.queue_listbox.get_row_at_y(int(y))
        if not selected_row:
            selected_row = self.queue_listbox.get_selected_row()
            
        if selected_row:
            index = selected_row.get_index()
            track_info = self.queue[index]
            file_path = track_info["path"]

            self.queue_listbox.select_row(selected_row)

            menu_model = Gio.Menu.new()
            action_group = Gio.SimpleActionGroup.new()

            remove_action = Gio.SimpleAction.new("remove", None)
            remove_action.connect("activate", lambda *_: self.remove_track_from_queue(index))
            action_group.add_action(remove_action)
            menu_model.append("Remove from Queue", "row.remove")

            reveal_action = Gio.SimpleAction.new("reveal", None)
            reveal_action.connect("activate", lambda *_: self.reveal_in_file_manager(file_path))
            action_group.add_action(reveal_action)
            menu_model.append("Reveal in File Manager", "row.reveal")

            selected_row.insert_action_group("row", action_group)

            popover = Gtk.PopoverMenu.new_from_model(menu_model)
            popover.set_parent(selected_row)
            popover.set_has_arrow(False)
            popover.set_pointing_to(Gdk.Rectangle())
            popover.popup()

    def remove_track_from_queue(self, index):
        if index < 0 or index >= len(self.queue):
            return

        removed_track = self.queue[index]
        self.consumed_track_ids.discard(removed_track["uid"])
        del self.queue[index]
        row = self.queue_listbox.get_row_at_index(index)
        if row:
            self.queue_listbox.remove(row)

        if self.shuffle_enabled and index in self.shuffled_indices:
            self.shuffled_indices.remove(index)

        if index == self.current_track_index:
            if self.queue:
                self.play_track_at_index(0)
            else:
                self.clear_queue()
        elif index < self.current_track_index:
            self.current_track_index -= 1

        self.update_queue_length_label()
        self.determine_and_update_seek_options()
        self._notify_mpris()

    def reveal_in_file_manager(self, file_path):
        if os.path.exists(file_path):
            try:
                show_in_file_manager(file_path)
            except Exception as e:
                print(f"Error opening file manager: {e}")
                self.make_alert("Error", "Could not open file manager.")
        else:
            self.make_alert("File Not Found", "The selected file does not exist.")

    def toggle_playback(self, button):
        if self.current_track_index == -1 and self.queue:
            self.play_track_at_index(0)
            self._notify_mpris()
            return
        if self.is_playing:
            self.player.set_state(Gst.State.PAUSED)
            self.play_btn.set_icon_name("spark-media-playback-start")
            self.is_playing = False
        elif len(self.queue) > 0:
            self.player.set_state(Gst.State.PLAYING)
            self.play_btn.set_icon_name("spark-media-playback-pause")
            self.is_playing = True
        else:
            return
        self._notify_mpris()
        

    def on_gst_message(self, bus, message):
        t = message.type
        if t == Gst.MessageType.EOS:
            if self.repeat_current:
                self.play_track_at_index(self.current_track_index)
                return
            self.skip_track(forward=True)
        elif t == Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            print(f"GStreamer Error: {err}")
            self.make_alert("Playback Error", f"An error occurred during playback:\n{err}")
            self.player.set_state(Gst.State.NULL)

    def update_background_gradient(self, file_path):
        art_path = utils.get_directory_art_path(file_path)
        r, g, b = utils.get_dominant_color_from_art(art_path)
        css_data = f"""
        .spark-window-bg {{
            background: linear-gradient(134deg, rgb({r}, {g}, {b}) 0%, rgb(24, 24, 24) 70%, rgb(15, 15, 15) 100%);
            transition: all 0.5s ease-in-out;
        }}
        """
        self.dynamic_bg_provider.load_from_data(css_data, -1)

    def apply_custom_spacing(self):
        css_provider = Gtk.CssProvider()
        custom_css = """
        .custom-volume-slider slider {
            min-width: 0px;
            min-height: 0px;
            opacity: 0;
            margin: 0px;
        }
        .custom-volume-slider trough {
            min-height: 10px;
            background-color: #4a4a4a;
            border-radius: 3px;
        }
        .custom-volume-slider highlight {
            background-color: #a0a0a0;
            border-radius: 3px;
        }
        .rounded-album-art,
        .rounded-album-art picture {
            border-radius: 12px;
        }
        .text-large {
            font-size: 24px;
        }
        """
        css_provider.load_from_string(custom_css)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def init_with_config(self):
        show_sidebar = self.config.get("show_sidebar")
        volume_level = self.config.get("volume_level")
        self.left_panel.set_visible(show_sidebar)
        self.separator.set_visible(show_sidebar)
        self.change_volume(volume_level)
        self.audio_scale.set_value(volume_level)

    def make_alert(self, title, message):
        alert_dialog = Adw.AlertDialog.new(heading=title, body=message)
        alert_dialog.add_response(id='cancel', label='Cancel')
        alert_dialog.set_response_appearance(
            response='cancel',
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
        )
        alert_dialog.set_default_response(response='cancel')
        alert_dialog.set_close_response(response='cancel')
        alert_dialog.present()

    def open_settings_dialog(self, *_args):
            dialog = Adw.PreferencesDialog()
            dialog.set_title("Settings")

            page = Adw.PreferencesPage()
            group = Adw.PreferencesGroup(title="Playback")
            page.add(group)

            for item in self.config.SETTINGS_SCHEMA:
                key = item["key"]
                kind = item["type"]
                current_val = self.config.get(key)

                if kind == "bool":
                    row = Adw.SwitchRow(
                        title=item["title"],
                        subtitle=item.get("subtitle", ""),
                    )
                    row.set_active(bool(current_val))
                    row.connect("notify::active", self._on_bool_setting_changed, key)
                    group.add(row)

                elif kind == "int":
                    adj = Gtk.Adjustment(
                        value=float(current_val),
                        lower=item.get("min", 0),
                        upper=item.get("max", 100),
                        step_increment=item.get("step", 1),
                    )
                    row = Adw.SpinRow(
                        title=item["title"],
                        subtitle=item.get("subtitle", ""),
                        adjustment=adj,
                    )
                    row.connect("notify::value", self._on_int_setting_changed, key)
                    group.add(row)

            dialog.add(page)
            dialog.present(self)

    def _on_bool_setting_changed(self, row, _pspec, key):
        self.config.set(key, row.get_active())

    def _on_int_setting_changed(self, row, _pspec, key):
        self.config.set(key, int(round(row.get_value())))

    def _track_duration_seconds(self, track: dict) -> float:
        limit_ns = track.get("playable_duration_limit")
        if limit_ns is None:
            limit_ns = int(track.get("duration", 0.0) * Gst.SECOND)
        return max(0.0, limit_ns / Gst.SECOND)

    def _mark_track_consumed(self, index: int):
        if 0 <= index < len(self.queue):
            self.consumed_track_ids.add(self.queue[index]["uid"])

    def _candidate_remaining_indices(self) -> list[int]:
        """Return queue indices that still count as 'left' in the current play order."""
        n = len(self.queue)
        if n == 0:
            return []

        if self.shuffle_enabled and self.shuffled_indices:
            order = [i for i in self.shuffled_indices if 0 <= i < n]
            # Include any newly appended tracks not yet in shuffled_indices
            seen = set(order)
            for i in range(n):
                if i not in seen:
                    order.append(i)

            if self.current_track_index in order:
                pos = order.index(self.current_track_index)
                return order[pos + 1 :]
            return order

        start = self.current_track_index + 1 if self.current_track_index >= 0 else 0
        return list(range(start, n))