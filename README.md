# My Ubuntu & Linux Mint `.deb` Packages (`BBOSAK2143/my-debs`)

Beginner-friendly, single-click `.deb` tools built to fix everyday Ubuntu and Linux Mint rough spots and save hours of manual work.

---

## Featured Suite: **Videos to Roku Fullscreen & Media Organizer (`videos-to-roku-fullscreen_6.3_all.deb`)**

**One single `.deb` file. Two seamlessly connected desktop apps. Zero guesswork.**

> **Unified All-in-One Package:** `videos-to-roku-fullscreen_6.3_all.deb` includes **both** **Videos to Roku Fullscreen** and **Media Organizer** in one single download, and automatically replaces/upgrades any older standalone `roku-fullscreen`, `media-organizer`, or `series-organizer` packages.

### What's Inside
1. **Media Organizer (`media-organizer`)**
   * **Local Computer Folders & Phones:** Organize messy personal DVD rips, TV series, and movies already on your PC (with a 1-click **Undo Last Move** safety net), or copy videos safely off a USB-connected phone (phone originals are **never** deleted automatically).
   * **Automatic TVMaze Episode Naming:** Looks up official show and episode titles automatically (`Organized_Series/Show Name/Season XX/01 Episode Title.mp4`) and routes 16:9 widescreen videos to `~/Videos/Roku_Step1` and 4:3 fullscreen videos to `~/Videos/Roku_Step2`.
   * **3. Collect Roku_Final:** One click collects finished MP4s from `~/Videos/Roku_Final` (including standalone personal DVD rips) and files them automatically into `~/Videos/Movies/` or `~/Videos/Organized_Series/`.

2. **Videos to Roku Fullscreen (`videos-to-roku-fullscreen`)**
   * **10-Disc Batch DVD Rip & Auto-Sort:** Rips personal DVDs, reads disc titles automatically, detects 16:9 vs. 4:3, and ejects each disc when done.
   * **Compact, Roku-Ready 960×720 Fullscreen MP4s:** Produces smooth, space-saving H.264/AAC MP4s ideal for Roku TV USB/SSD drives and loading onto phones/tablets for airplane travel.
   * **Row 1 Auto-Cleanup Checkbox:** Automatically deletes temporary staging files in `Roku_Step1` and `Roku_Step2` *only after* your final MP4 is verified safe in `Roku_Final`.
   * **Built-In Beginner Guides:** Both apps include complete **Instructions** tabs right inside the window.

### Quick Install
Download **`videos-to-roku-fullscreen_6.3_all.deb`** above, then double-click it—or run in a terminal:

```bash
sudo apt update
sudo apt install -y ./videos-to-roku-fullscreen_6.3_all.deb
```

---

## Other Tools in This Repository
* **`drive-mounter_1.0.0_all.deb`** — Easy desktop drive mounting utility for Ubuntu/Linux Mint.
* **`deb-inspector-build.deb`** — Quick `.deb` package inspection helper.
