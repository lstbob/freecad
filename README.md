# FreeCAD setup

Custom keyboard shortcuts and macros for FreeCAD (1.1.x).

## Contents

- `FilletZero.FCMacro` — Fillet0Radius macro (sets fillet radius to 0).
- `Shortcuts.cfg` — custom keyboard shortcut map (XML, `BaseApp/Preferences/Dialogs/Shortcut`).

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

## Installation

- **Macro:** copy `FilletZero.FCMacro` into your FreeCAD Macro directory
  (`~/.local/share/FreeCAD/Macro/` on Linux).
- **Shortcuts:** in FreeCAD, open `Edit → Preferences → General → Keyboard`
  and re-enter the shortcuts above, or merge `Shortcuts.cfg` into your
  `user.cfg` (`~/.config/FreeCAD/v1-1/user.cfg`).
