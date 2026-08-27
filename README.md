# FreeCAD setup

Custom keyboard shortcuts, macros, and startup fixes for FreeCAD 1.1.x.

## Contents

- `FilletZero.FCMacro` — Fillet r=0 macro (AutoCAD-style fillet for two Draft lines).
- `Shortcuts.cfg` — custom keyboard shortcut map (XML, `BaseApp/Preferences/Dialogs/Shortcut`).
- `Mod/FilletZero/` — FreeCAD startup module (`InitGui.py`, `FilletZeroCmd.py`)
  that registers the FilletZero command and applies runtime workarounds,
  including handling of exceptions raised from Python at startup.

## Shortcuts

| Command | Shortcut |
| --- | --- |
| Draft Trimex | `R R` |
| Draft Offset | `F D` |
| Draft Line | `F F` |
| Draft Split | `S S` |
| Std Delete | `D D` |
| Draft Move | `W W` |
| Draft Rotate | `R W` |
| Draft Rectangle | — |
| Draft Edit | `E E` |
| Draft Dimension | `A A` |
| FilletZero (macro) | `R E` |

---

## Installing on a fresh FreeCAD 1.1.3 (Debian 13 + Wayland)

Live FreeCAD 1.1.3 (AppImage) on Debian 13, using Wayland and Python 3.13,
crashes for some Draft commands — e.g. **Split**, then **Trimex** or **Move** —
with a `SIGSEGV`. The `Mod/FilletZero/` module fixes this at startup by
disabling Python's automatic cyclic garbage collector (which hits a dangling
reference inside Coin3D's `SoEvent` callback wrapper, `PyObject_VisitManagedDict`)
and driving a safe manual `gc.collect()` from a slow timer instead. It also
patches `draftobjects.wire.Wire.execute` to avoid an in-place `obj.Points.pop()`
that created zero-length wires and re-triggered the segfault.

### 1. Install the fix module

FreeCAD 1.1 uses a versioned user data directory. Copy the module into it:

```bash
mkdir -p ~/.local/share/FreeCAD/v1-1/Mod/FilletZero
cp -r Mod/FilletZero/InitGui.py Mod/FilletZero/FilletZeroCmd.py \
      ~/.local/share/FreeCAD/v1-1/Mod/FilletZero/
```

FreeCAD discovers `InitGui.py` inside `.../Mod/FilletZero/` at startup, so
**no further configuration is needed** — the fixes apply automatically the
next time FreeCAD starts.

> Verify it loaded: open the FreeCAD console (`View → Panels → Python console`)
> and look for lines starting with `FilletZero:` (e.g.
> `FilletZero:_gc: GC bypass installed - gc.disable() + thresholds zeroed +
> callbacks cleared + N objects frozen`). If you see `FilletZero:gc: could not
> install bypass: ...` instead, the module wasn't found or Python startup
> differed — check the path above.

### 2. Install the FilletZero macro

```bash
cp FilletZero.FCMacro ~/.local/share/FreeCAD/v1-1/Macro/
```

If the Macro directory doesn't exist yet, create it first:
`mkdir -p ~/.local/share/FreeCAD/v1-1/Macro`.

### 3. Restore keyboard shortcuts

Open `Edit → Preferences → General → Keyboard` and re-enter the shortcuts
from the table above, **or** merge `Shortcuts.cfg` into your user config:

```bash
cp ~/.config/FreeCAD/v1-1/user.cfg ~/.config/FreeCAD/v1-1/user.cfg.bak-$(date +%s)
```

Then replace the `<FCParamGroup Name="Shortcut"> ... </FCParamGroup>` block in
`~/.config/FreeCAD/v1-1/user.cfg` with the one in `Shortcuts.cfg` (or re-add
them by hand in the Preferences dialog).

> Do the merge only while FreeCAD is **not** running, and keep the `.bak` file
> you just made.

### Notes / troubleshooting

- **Fresh install path check:** older FreeCAD 1.0.x used
  `~/.local/share/FreeCAD/Mod/` (no versioned folder). For 1.1.3 the versioned
  path is `~/.local/share/FreeCAD/v1-1/Mod/`. If commands still crash, place
  the module in whichever of these matches your install.
- **The `R, E` chord:** the module strips Draft_Rectangle's default `R, E`
  accelerator and installs a Qt-level `QShortcut` for FilletZero, so the chord
  fires FilletZero on the main window regardless of workbench.
- **Split/Trimex/Move still crashing?** The manual GC fix applies only after
  the module loads at startup. If you previously had a crash, restart FreeCAD
  once so `InitGui.py` runs and installs the bypass before you do any Draft
  editing.
