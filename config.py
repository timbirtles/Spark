import json
import os
from pathlib import Path
from gi.repository import GLib

DEFAULT_CONFIG = {
    "show_sidebar": True,
    "volume_level": 100,  # keep 0-100 consistently, or store 0.0-1.0 everywhere
    "play_on_open": False,
}


class ConfigStore:

    SETTINGS_SCHEMA = [
    {
        "key": "play_on_open",
        "title": "Play on open",
        "subtitle": "Opening a track from a file manager replaces the track currently playing. Does not effect tracks added via drag and drop.",
        "type": "bool",
    },
]


    def __init__(self, app_dir: str = "spark"):
        base = Path(GLib.get_user_config_dir())
        self.path = base / app_dir / "config.json"
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
        except (OSError, json.JSONDecodeError) as e:
            print(f"Config load failed, using defaults: {e}")

    def get(self, key: str):
        return self.data.get(key, DEFAULT_CONFIG.get(key))

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)