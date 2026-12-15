# Components

Track Radio Version is distributed under GPL-3.0. The portable Windows archive includes
the following third-party software. Each component retains its own license.

* Python 3.12 (PSF License), https://www.python.org/downloads/source/
* NumPy (BSD and bundled numerical libraries), https://github.com/numpy/numpy
* Mutagen (GPL-2.0-or-later), https://github.com/quodlibet/mutagen
* Qt for Python / PySide6 Essentials, Addons and Shiboken6 (GPLv3 option), https://download.qt.io/official_releases/QtForPython/
* Qt Multimedia uses shared FFmpeg libraries from the Qt distribution for local playback, https://ffmpeg.org/releases/
* Qt 6 libraries (GPLv3 option), https://download.qt.io/official_releases/qt/
* FFmpeg essentials Windows executable by Gyan (GPLv3), distributed by imageio-ffmpeg.
  Source and build configuration at https://www.gyan.dev/ffmpeg/builds/ and https://ffmpeg.org/releases/
  Run _internal/ffmpeg.exe -version for exact configuration. Imageio-ffmpeg is available
  at https://github.com/imageio/imageio-ffmpeg.
* PyInstaller bootloader (GPL with bootloader exception), https://github.com/pyinstaller/pyinstaller

See _internal/licenses for license texts, requirements.txt for exact dependency versions
and the project repository for the application source, build script and specification.
