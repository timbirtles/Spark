
from gi.repository import Gio, GLib, Gst

MPRIS_BUS_NAME = "org.mpris.MediaPlayer2.SparkPlayer"
MPRIS_OBJECT_PATH = "/org/mpris/MediaPlayer2"

MPRIS_XML = """
<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek">
      <arg name="Offset" type="x" direction="in"/>
    </method>
    <method name="SetPosition">
      <arg name="TrackId" type="o" direction="in"/>
      <arg name="Position" type="x" direction="in"/>
    </method>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="LoopStatus" type="s" access="readwrite"/>
    <property name="Rate" type="d" access="read"/>
    <property name="Shuffle" type="b" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="readwrite"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
    <signal name="Seeked">
      <arg name="Position" type="x"/>
    </signal>
  </interface>
</node>
"""


class MprisServer:
    def __init__(self, window):
        self.window = window
        self.bus = None
        self.owner_id = None
        self.reg_ids = []
        self._node_info = Gio.DBusNodeInfo.new_for_xml(MPRIS_XML)

        Gio.bus_own_name(
            Gio.BusType.SESSION,
            MPRIS_BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            self._on_bus_acquired,
            None,
            None,
        )

    def _on_bus_acquired(self, connection, _name):
        self.bus = connection
        for iface_name in ("org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"):
            iface_info = self._node_info.lookup_interface(iface_name)
            reg_id = connection.register_object(
                MPRIS_OBJECT_PATH,
                iface_info,
                self._handle_method_call,
                self._handle_get_property,
                self._handle_set_property,
            )
            self.reg_ids.append(reg_id)

    def _handle_method_call(self, _conn, _sender, _path, interface, method, params, invocation):
        win = self.window
        if interface == "org.mpris.MediaPlayer2":
            if method == "Raise":
                win.present()
            elif method == "Quit":
                app = win.get_application()
                if app:
                    app.quit()
            invocation.return_value(None)
            return

        if interface == "org.mpris.MediaPlayer2.Player":
            if method == "PlayPause":
                win.toggle_playback(None)
            elif method == "Play":
                if not win.is_playing and win.queue:
                    win.toggle_playback(None)
            elif method == "Pause":
                if win.is_playing:
                    win.toggle_playback(None)
            elif method == "Stop":
                win.player.set_state(Gst.State.NULL)
                win.is_playing = False
                win.play_btn.set_icon_name("spark-media-playback-start")
                self.emit_properties_changed()
            elif method == "Next":
                win.skip_track(forward=True)
            elif method == "Previous":
                win.skip_track(forward=False)
            elif method == "Seek":
                offset_us = params.unpack()[0]
                pos_ns = max(0, win.current_position + offset_us * 1000)
                if win.track_duration > 0:
                    pos_ns = min(pos_ns, win.track_duration)
                win.player.seek_simple(
                    Gst.Format.TIME,
                    Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                    pos_ns,
                )
                win.current_position = pos_ns
                win.waveform_area.queue_draw()
                self._emit_seeked(pos_ns // 1000)
            elif method == "SetPosition":
                _track_id, pos_us = params.unpack()
                pos_ns = max(0, pos_us * 1000)
                if win.track_duration > 0:
                    pos_ns = min(pos_ns, win.track_duration)
                win.player.seek_simple(
                    Gst.Format.TIME,
                    Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                    pos_ns,
                )
                win.current_position = pos_ns
                win.waveform_area.queue_draw()
                self._emit_seeked(pos_ns // 1000)
            invocation.return_value(None)

    def _playback_status(self) -> str:
        win = self.window
        if win.current_track_index < 0 or not win.queue:
            return "Stopped"
        return "Playing" if win.is_playing else "Paused"

    def _metadata_variant(self) -> GLib.Variant:
        win = self.window
        if win.current_track_index < 0 or win.current_track_index >= len(win.queue):
            return GLib.Variant("a{sv}", {})
        track = win.queue[win.current_track_index]
        meta = {
            "mpris:trackid": GLib.Variant(
                "o", f"/org/mpris/MediaPlayer2/Track/{win.current_track_index}"
            ),
            "xesam:title": GLib.Variant("s", str(track.get("title", ""))),
            "xesam:artist": GLib.Variant("as", [str(track.get("artist", "Unknown Artist"))]),
            "xesam:album": GLib.Variant("s", str(track.get("album", "Unknown Album"))),
            "mpris:length": GLib.Variant("x", int(track.get("duration", 0)) * 1_000_000),
        }
        art_uri = getattr(win, "art_file_path", None)
        if art_uri:
            meta["mpris:artUrl"] = GLib.Variant("s", str(art_uri))
        return GLib.Variant("a{sv}", meta)

    def _handle_get_property(self, _conn, _sender, _path, interface, prop):
        win = self.window
        if interface == "org.mpris.MediaPlayer2":
            props = {
                "CanQuit": GLib.Variant("b", True),
                "CanRaise": GLib.Variant("b", True),
                "HasTrackList": GLib.Variant("b", False),
                "Identity": GLib.Variant("s", "Spark"),
                "DesktopEntry": GLib.Variant("s", "com.example.SparkPlayer"),
                "SupportedUriSchemes": GLib.Variant("as", ["file"]),
                "SupportedMimeTypes": GLib.Variant(
                    "as", ["audio/mpeg", "audio/flac", "audio/wav", "audio/aac", "audio/mp4"]
                ),
            }
            return props.get(prop)

        if interface == "org.mpris.MediaPlayer2.Player":
            has_tracks = len(win.queue) > 0
            props = {
                "PlaybackStatus": GLib.Variant("s", self._playback_status()),
                "LoopStatus": GLib.Variant("s", "Track" if win.repeat_current else "None"),
                "Rate": GLib.Variant("d", 1.0),
                "Shuffle": GLib.Variant("b", bool(win.shuffle_enabled)),
                "Metadata": self._metadata_variant(),
                "Volume": GLib.Variant("d", float(win.audio_scale.get_value()) / 100.0),
                "Position": GLib.Variant("x", int(win.current_position // 1000)),
                "MinimumRate": GLib.Variant("d", 1.0),
                "MaximumRate": GLib.Variant("d", 1.0),
                "CanGoNext": GLib.Variant("b", has_tracks),
                "CanGoPrevious": GLib.Variant("b", has_tracks),
                "CanPlay": GLib.Variant("b", has_tracks),
                "CanPause": GLib.Variant("b", has_tracks),
                "CanSeek": GLib.Variant("b", win.track_duration > 0),
                "CanControl": GLib.Variant("b", True),
            }
            return props.get(prop)
        return None

    def _handle_set_property(self, _conn, _sender, _path, interface, prop, value):
        win = self.window
        if interface != "org.mpris.MediaPlayer2.Player":
            return False

        if prop == "Volume":
            vol_pct = max(0.0, min(100.0, value.unpack() * 100.0))
            win.audio_scale.set_value(vol_pct)
            return True
        if prop == "Shuffle":
            desired = bool(value.unpack())
            if desired != bool(win.shuffle_enabled):
                win.toggle_shuffle(None)
            return True
        if prop == "LoopStatus":
            mode = str(value.unpack())
            desired_repeat = mode in ("Track", "Playlist")
            if desired_repeat != bool(win.repeat_current):
                win.repeat_current_track(None)
            return True
        return False

    def _emit_seeked(self, position_us: int):
        if not self.bus:
            return
        self.bus.emit_signal(
            None,
            MPRIS_OBJECT_PATH,
            "org.mpris.MediaPlayer2.Player",
            "Seeked",
            GLib.Variant("(x)", (position_us,)),
        )

    def emit_properties_changed(self):
        if not self.bus:
            return
        has_tracks = len(self.window.queue) > 0
        changed = {
            "PlaybackStatus": GLib.Variant("s", self._playback_status()),
            "Metadata": self._metadata_variant(),
            "Shuffle": GLib.Variant("b", bool(self.window.shuffle_enabled)),
            "LoopStatus": GLib.Variant("s", "Track" if self.window.repeat_current else "None"),
            "Volume": GLib.Variant("d", float(self.window.audio_scale.get_value()) / 100.0),
            "CanGoNext": GLib.Variant("b", has_tracks),
            "CanGoPrevious": GLib.Variant("b", has_tracks),
            "CanPlay": GLib.Variant("b", has_tracks),
            "CanPause": GLib.Variant("b", has_tracks),
        }
        self.bus.emit_signal(
            None,
            MPRIS_OBJECT_PATH,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", ("org.mpris.MediaPlayer2.Player", changed, [])),
        )