<img src="app/spark-logo.png" width="250">

# Spark - Media player


> [!NOTE]
> Whilst this project is public, it is purely a passion project born out of the desire for a music player that has the features and functionality **I** want. It is and always will be far from perfect.

### Functionality
- Supports mp3, flac, wav, aac and m4a
- Features all expected media controls
- Simple play queue
- Features an MPRIS2 D-bus helper to enable keyboard media keys and OS media controls

### Gallery

<img src="demo.png" width="700">

### Install (Linux)
> [!WARNING]
> Tested only on CachyOS
- Clone repo
- Make `main.py` executable
- Create a `.desktop` file to make the app visible to the OS: (edit exec and icon)
```
[Desktop Entry]
Type=Application
Name=Spark
Exec=<PATH TO main.py> %F
Icon=<PATH TO spark-logo.png>
Terminal=false
Categories=AudioVideo;Audio;Player;
MimeType=audio/mpeg;audio/flac;audio/wav;audio/x-wav;audio/aac;audio/mp4;audio/x-m4a;
StartupNotify=true

```

### Known issues
- Adding multiple files at once to the queue causes the UI to freeze temporarily. This is due to metadata being processed for each track.
