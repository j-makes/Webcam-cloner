<p align="center"><img src="assets/logo.png" alt="Cam Multiplier" width="160"></p>


Webcam-Cloner 1.2.0

## Renamed

**Cam Multiplier is now Webcam-Cloner.** Settings and plugins are taken over automatically on the first start.
Please uninstall the old version "Cam Multiplier" first (Windows Settings -> Apps) and then install Webcam-Cloner.
The virtual cameras are now called "Webcam-Cloner", "Webcam-Cloner #2" and so on.

## New

- **Stream from link:** choose "Stream from link ..." in the camera list and paste a link. This can be the link
  shown by the LAN Stream plugin of another Webcam-Cloner (for example from a second PC), or any http/rtsp
  video stream.
- **Settings per copy:** every virtual camera has a **Settings** button with output frame rate, zoom, rotation,
  brightness and contrast. Mirroring and size are right in the list. Most changes apply while running.
- **Camera settings:** resolution and frame rate of the camera moved to a **Settings** button next to the camera list.
- **Online Stream (built-in plugin):** let a friend watch a copy over the internet. The viewer joins with a
  session ID in the camera list, shows a code, and the host types it in. The picture is encrypted end to end and
  sent through a relay server that cannot read it (see `ONLINE.md`, including how to run your own server).
- **Plugins:** extend Webcam-Cloner with extra features (**Plugins** button). External plugins go into
  `%APPDATA%\WebcamCloner\plugins` (see `PLUGINS.md`).
- **LAN Stream (built-in plugin):** watch the copies in a browser on another device in the same network, for
  example on a phone. A random access key protects the link.
- **Automatic reconnect:** if the webcam is unplugged or the stream stops, the virtual cameras keep the last
  frame and reconnect as soon as the source is back.
- **Own driver interface:** the `pyvirtualcam` package is no longer needed. The program talks to the Unity Capture
  driver directly.
- **New app icon.**
- **More robust camera setup:** it runs in the background and the program restarts afterwards. Log files are written
  to `%APPDATA%\WebcamCloner\` (`app.log`, `crash.log`).

## Notes

- Webcam-Cloner is now licensed under the Apache License 2.0.
- Windows SmartScreen may warn because the installer is not code-signed: **More info -> Run anyway**.
- Administrator permission is needed once to register the virtual cameras.
- LAN Stream is not encrypted. Use it only in networks you trust. Windows may ask to allow network access the first
  time: choose private networks.
- Close all other programs that use the physical webcam before pressing Start.
- Individual names per virtual camera and more features are in development.