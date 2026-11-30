# BBOSAK2143's Linux `.deb` Tools

A collection of custom-built Debian/Ubuntu utilities designed to streamline local storage, media conversion and playback, TV library organization, and package inspection.

## 📦 Included Packages

* **`roku-fullscreen_5.9_all.deb`** — An all-in-one Linux media processing and playback powerhouse. Built to handle heavy-duty video transcoding, batch format conversion, and direct theater-style fullscreen streaming—packing more versatility and encoding muscle than HandBrake and WinFF combined.
* **`series-organizer_1.6_all.deb`** — An automated TV series media organizer that sorts, renames, and structures season and episode folders cleanly for media servers.
* **`drive-mounter_1.0.0_all.deb`** — A fast, lightweight utility for mounting and managing local or external drives on Linux with minimal fuss.
* **`deb-inspector-build.deb`** — A quick inspection tool for examining `.deb` package contents, control metadata, and dependencies before installation.

---

## 🚀 Quick Installation

Download any `.deb` package from this repository (or from the [Releases](../../releases) page) and install it via terminal:

```bash
sudo apt install ./package-name.deb
```

### Install All Four Packages at Once
```bash
sudo apt install ./roku-fullscreen_5.9_all.deb ./series-organizer_1.6_all.deb ./drive-mounter_1.0.0_all.deb ./deb-inspector-build.deb
```

---

## 🛠️ Uninstalling

To remove any package cleanly:

```bash
sudo apt remove roku-fullscreen
```
*(Replace `roku-fullscreen` with `series-organizer`, `drive-mounter`, or `deb-inspector` as needed.)*

```
