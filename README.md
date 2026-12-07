# Ubuntu & Linux Mint `.deb` Utility Suite (`BBOSAK2143/my-debs`)

Beginner-friendly, GUI-driven `.deb` packages built to fix everyday Ubuntu and Linux Mint rough spots—no complex terminal gymnastics required.

---

## Featured Tools

### 🛡️ SafeUninstaller (`safe-uninstaller_1.0_all.deb`)
* **Never accidentally nuke your desktop again:** Inspects reverse dependencies (`apt-cache rdepends`) before removing any package and warns you if removing an app will drag critical desktop packages (like `ubuntu-desktop`, `cinnamon`, or `nemo`) down with it.
* **Clean removal:** Offers straightforward GUI uninstalls with clear safety checks for newer Ubuntu and Linux Mint users.

### 🔍 Deb Inspector (`deb-inspector-build.deb` — v1.4)
* **Look inside any `.deb` before installing:** View package metadata, dependencies, file paths, and maintainer scripts (`preinst`, `postinst`, `prerm`, `postrm`) in a clean graphical window.
* **1-Click Install & Uninstall:** Safely install local `.deb` files or remove installed packages right from the inspector.

### 📺 Videos to Roku Fullscreen & Media Organizer (`videos-to-roku-fullscreen_7.8_all.deb`)
* **True 4:3 Fullscreen & 16:9 Roku Converter:** Automatically crops pillarboxed 4:3 video, scales to crisp Roku-ready MP4 (`960×720` / `854×480`, H.264 + stereo AAC) using Intel VAAPI hardware acceleration when available, and rips personal DVDs cleanly.
* **Smart Media Organizer & Roku Router:** Separates full TV series (with collapsible Season tree selection and automatic TVMaze episode naming) from single episodes and movies, and routes files straight into the Roku converter.

---

## Complete Package Lineup

### System & Package Safety

| Package | File | What It Does |
| :--- | :--- | :--- |
| **SafeUninstaller v1.0** | `safe-uninstaller_1.0_all.deb` | Dependency-checked GUI uninstaller that prevents accidental desktop breakage |
| **Deb Inspector v1.4** | `deb-inspector-build.deb` | Inspect `.deb` contents, scripts, and dependencies with 1-click install/remove |
| **Ubuntu Upgrade Doctor** | `ubuntu-upgrade-doctor_1.0_all.deb` | Diagnoses and repairs common `apt` / `dpkg` lock, broken dependency, and upgrade snags |
| **Ubuntu Repo Manager** | `ubuntu-repo-manager_1.1_all.deb` | Clean GUI tool to view, toggle, and safely manage third-party APT repositories and PPAs |

### Desktop & Workflow Fixes

| Package | File | What It Does |
| :--- | :--- | :--- |
| **Drive Mounter v2.0** | `drive-mounter_2.0_all.deb` | Simple GUI helper for mounting and managing internal/external drives |
| **Nemo Default Switcher v2.0** | `nemo-default-switcher_2.0_all.deb` | Set Nemo as your default file manager cleanly without desktop quirks |
| **Laptop Typing Guard** | `laptop-typing-guard_1.0_all.deb` | Prevents accidental touchpad palm-clicks while typing on laptops |
| **LibreOffice Windows Ready** | `libreoffice-windows-ready_1.0_all.deb` | Configures LibreOffice defaults for smoother Windows Office compatibility |
| **GIMP Photoshop Pro Suite** | `gimp-photoshop-pro-suite_1.0_all.deb` | Photoshop-familiar layout, shortcuts, and workflow tweaks for GIMP |
| **Walenty Walewski 3D Icons** | `walenty-walewski-3d-icons_1.0_all.deb` | Classic glossy 3D desktop icon theme |

### QuickNSimple Media & Productivity Suite

| Package | File | What It Does |
| :--- | :--- | :--- |
| **QuickNSimple Audio v2.7** | `quicknsimple-audio_2.7_all.deb` | Fast, no-nonsense audio conversion and trimming |
| **QuickNSimple Video v1.0** | `quicknsimple-video_1.0_all.deb` | Straightforward everyday video conversions |
| **QuickNSimple Photo v1.0** | `quicknsimple-photo_1.0_all.deb` | Quick batch image resizing and format conversion |
| **QuickNSimple Office v1.4** | `quicknsimple-office_1.4_all.deb` | Lightweight everyday document helpers |
| **QuickNSimple 3D v1.1** | `quicknsimple-3d_1.1_all.deb` | Accessible 3D model viewing and conversion tools |

---

## How to Install Any Package

1. Download the `.deb` file you want from the list above.
2. Open a terminal in your `Downloads` folder and run:
   ```bash
   sudo apt update
   sudo apt install ./package-name.deb
   ```
   *(Using `sudo apt install ./file.deb` automatically installs any required dependencies.)*

### Optional: Add as an APT Repository
Because this repository includes an up-to-date `Packages.gz`, advanced users can also pull updates directly via `apt`.

---

## Feedback & Testing Welcome
Tested on **Ubuntu 22.04 LTS** and **Linux Mint 21.x**. If you spot a bug or have an idea for an improvement, feel free to open an Issue!
