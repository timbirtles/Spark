<img src="app/spark-logo.png" width="250">

# Spark - Media player
![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)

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
- Install latest version of Python
- Clone repo
- Make `main.py` executable: `chmod +x /path/to/spark/main.py`
- Create a `.desktop` file to make the app 'visible' to the OS if you desire ability to open files with Spark from your file manager: (edit exec and icon)
```
[Desktop Entry]
Type=Application
Name=Spark
Exec=/path/to/spark/main.py %F
Icon=/path/to/spark/spark-logo.png
Terminal=false
Categories=AudioVideo;Audio;Player;
MimeType=audio/mpeg;audio/flac;audio/wav;audio/x-wav;audio/aac;audio/mp4;audio/x-m4a;
StartupNotify=true
```
