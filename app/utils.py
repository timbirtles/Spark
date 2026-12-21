import os
import random
from pathlib import Path
import numpy as np
import soundfile as sf
import mutagen
from gi.repository import Gst, GdkPixbuf

def generate_track_waveform_shape(file_path):
    try:
        data, samplerate = sf.read(file_path)
        if len(data.shape) > 1:
            data = data.mean(axis=1)

        # Rigidly fix the number of visual bars so the container NEVER stretches
        FIXED_BAR_COUNT = 80
        
        abs_data = np.abs(data)
        
        # Downsample the audio array into exactly 80 uniform segments
        chunks = np.array_split(abs_data, FIXED_BAR_COUNT)
        
        # Extract the maximum peak from each segment
        peaks = [float(np.max(chunk)) if len(chunk) > 0 else 0.0 for chunk in chunks]
        
        # Normalize peak heights between 0.1 and 1.0 so low-volume tracks display well
        max_peak = max(peaks) if peaks else 0
        if max_peak > 0:
            peaks = [max(0.1, p / max_peak) for p in peaks]
        else:
            peaks = [0.1] * FIXED_BAR_COUNT
            
        return peaks
    except Exception as e:
        print(f"Error extracting accurate audio waveform bounds: {e}")
        return [random.uniform(0.2, 0.9) for _ in range(80)]

def get_track_metadata(file_path):
    metadata = {
        "title": os.path.basename(file_path),
        "artist": "Unknown Artist",
        "album": "Unknown Album",
        "duration": 0
    }
    try:
        audio = mutagen.File(file_path)
        if audio is not None:
            if hasattr(audio, "info") and audio.info is not None:
                metadata["duration"] = int(audio.info.length)
            if 'TIT2' in audio:
                metadata["title"] = str(audio['TIT2'])
            elif 'title' in audio:
                metadata["title"] = str(audio['title'][0])
            elif '\xa9nam' in audio:
                metadata["title"] = str(audio['\xa9nam'][0])

            if 'TPE1' in audio:
                metadata["artist"] = str(audio['TPE1'])
            elif 'artist' in audio:
                metadata["artist"] = str(audio['artist'][0])
            elif '\xa9ART' in audio:
                metadata["artist"] = str(audio['\xa9ART'][0])

            if 'TALB' in audio:
                metadata["album"] = str(audio['TALB'])
            elif 'album' in audio:
                metadata["album"] = str(audio['album'][0])
            elif '\xa9alb' in audio:
                metadata["album"] = str(audio['\xa9alb'][0])
    except Exception as e:
        print(f"Error reading text tags from {file_path}: {e}")
    return metadata

def get_directory_art_path(audio_file_path):
    try:
        audio_path = Path(audio_file_path)
        parent_dir = audio_path.parent
        common_names = ['cover.jpg', 'cover.png', 'folder.jpg', 'folder.png', 'album.png', 'album.jpg']
        
        for name in common_names:
            target_path = parent_dir / name
            if target_path.is_file():
                return str(target_path)
                
        valid_extensions = ('.jpg', '.jpeg', '.png', '.webp')
        for entry in os.scandir(parent_dir):
            if entry.is_file() and entry.name.lower().endswith(valid_extensions):
                if any(k in entry.name.lower() for k in ['cover', 'folder', 'front', 'album']):
                    return entry.path
                    
        for entry in os.scandir(parent_dir):
            if entry.is_file() and entry.name.lower().endswith(valid_extensions):
                return entry.path
    except Exception as e:
        print(f"Error scanning directory for art: {e}")
    return None

def format_time_string(nanoseconds):
    if nanoseconds <= 0:
        return "00:00"
    total_seconds = int(nanoseconds / Gst.SECOND)
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    return f"{minutes:02d}:{seconds:02d}"

def get_dominant_color_from_art(art_path):
    default_rgb = (30, 30, 30)
    if not art_path or not os.path.exists(art_path):
        return default_rgb

    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(art_path, 16, 16, True)
        pixels = pixbuf.get_pixels()
        rowstride = pixbuf.get_rowstride()
        n_channels = pixbuf.get_n_channels()
        width = pixbuf.get_width()
        height = pixbuf.get_height()

        r_total, g_total, b_total, count = 0, 0, 0, 0

        for y in range(height):
            row_start = y * rowstride
            for x in range(width):
                pos = row_start + (x * n_channels)
                r_total += pixels[pos]
                g_total += pixels[pos + 1]
                b_total += pixels[pos + 2]
                count += 1

        if count == 0:
            return default_rgb

        r = int(r_total / count)
        g = int(g_total / count)
        b = int(b_total / count)

        # Mix 30% of dominant color with 70% dark gray/black background tones
        r = int(r * 0.3 + 20 * 0.7)
        g = int(g * 0.3 + 20 * 0.7)
        b = int(b * 0.3 + 20 * 0.7)

        return (r, g, b)
    except Exception as e:
        print(f"Error calculating artwork color profile: {e}")
        return default_rgb

        