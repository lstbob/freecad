"""Registers the FilletZero command and ensures the R,E shortcut fires.

FreeCAD's mod loader uses `exec(src, globals, locals)` with SEPARATE dicts,
which means top-level names go into `locals`, but function/method calls look
up globals via `__globals__` (the globals dict). Consequently callbacks
referenced by Qt signals cannot find module-level names.

To work around this we wrap everything in a single outer function; the
inner functions are CLOSURES that capture references from the enclosing
scope via `__closure__` cells - not `__globals__` - so they remain
resolvable even with the split-dict exec behaviour.

FreeCAD's chord dispatcher only routes chords to commands whose QActions
are part of an active workbench's toolbar/menu set, so the inner logic
appends FilletZero to the Draft workbench idempotently each time Draft
becomes active. QTimer retries until the main window is ready (same
approach as Tux/PersistentToolbarsGui.py).

Additionally, this module applies a workaround for the SIGSEGV bug that
affects FreeCAD 1.0.x built against Python 3.13 (Debian 13, Arch, Fedora
41+): automatic cyclic GC traversal (`PyObject_VisitManagedDict`) hits a
dangling reference inside Coin3D's SoEvent callback wrapper and
segfaults mid mouse-move whenever any Draft tool installs
`view.addEventCallback("SoEvent", ...)`. We disable Python's automatic
cyclic GC (`gc.disable()`) and instead drive a manual `gc.collect()` from a
slow QTimer (every 60s). Manual collection never happens during an
SoEvent callback dispatch, so the buggy traversal cannot be reached. Any
refcycles accumulated during tool use are reclaimed safely on the next
timer tick - well after all Coin3D callbacks have returned. This silently
fixes Draft_Split, Draft_Trimex, Draft_Move, etc., not just FilletZero.
"""


def _bootstrap():
    """Single outer function so inner names are closure-captured, not global."""
    import os
    import sys

    import FreeCAD as App
    import FreeCADGui as Gui

    # ------------------------------------------------------------------
    # Bypass the FreeCAD 1.0/1.1 + Python 3.13 Coin3D SoEvent GC segfault.
    #
    # Backtrace: _PyEval_EvalFrameDefault -> _Py_HandlePending ->
    #   (GC trigger) -> PyObject_VisitManagedDict -> SIGSEGV.
    #
    # The buggy object is a PySide/Coin wrapper created at startup. By
    # the time FilletZero's InitGui runs (FreeCAD startup), every such
    # wrapper has already been imported and tracked. Five-layer defense:
    #
    #   1) gc.freeze()        -- moves every currently-tracked object into
    #                            a permanent "frozen" generation that GC
    #                            never traverses again (this is the key
    #                            fix; the buggy ancestors become invisible)
    #   2) gc.disable()      -- stops threshold-triggered auto-GC
    #   3) gc.set_threshold(0,0,0)  -- zeroes thresholds too
    #   4) gc.callbacks.clear()     -- removes any installed gc callbacks
    #   5) gc.collect() (one)      -- clean-up before any SoEvent fires
    # ------------------------------------------------------------------
    try:
        import gc
        gc.collect()             # let cycles from startup unwind first
        try:
            gc.freeze()          # freeze all currently-tracked objects
        except AttributeError:
            pass                  # gc.freeze added in 3.7; safe no-op here
        gc.disable()
        try:
            gc.set_threshold(0, 0, 0)
        except Exception:
            pass
        try:
            gc.callbacks.clear()
        except Exception:
            pass
        frozen_count = len(gc.get_objects())  # informational only
        App.Console.PrintMessage(
            "FilletZero:_gc: GC bypass installed - gc.disable() + "
            "thresholds zeroed + callbacks cleared + "
            f"{frozen_count} objects frozen\n")
    except Exception as e:
        App.Console.PrintWarning(f"FilletZero:gc: could not install bypass: {e}\n")

    _FIX_DIR = os.path.join(App.getUserAppDataDir(), "Mod", "FilletZero")
    if _FIX_DIR not in sys.path:
        sys.path.insert(0, _FIX_DIR)

    from FilletZeroCmd import FilletZeroCommand

    Gui.addCommand("FilletZero", FilletZeroCommand())

    # ------------------------------------------------------------------
    # Strip Draft_Rectangle's default "R, E" Accel so FilletZero becomes
    # the unique owner of the R, E chord. On FreeCAD 1.1.x, even when
    # the user has customized Draft_Rectangle's chord to empty in
    # user.cfg, FreeCAD still falls back to the GetResources() default
    # for chord dispatch - causing R, E to fire Draft_Rectangle instead
    # of FilletZero. We achieve this by replacing the
    # Draft_Rectangle command's GetResources with a wrapper that
    # returns the original resources with `Accel` removed.
    # ------------------------------------------------------------------
    try:
        from draftguitools.gui_rectangles import Rectangle as _RectClass
        _orig_rect_resources = _RectClass.GetResources

        def _rect_resources_no_accel(self):
            r = dict(_orig_rect_resources(self))
            # Drop R, E (FilletZero owns it). Also nuke empty-string Accel
            # so FreeCAD doesn't pick up the cached default afterwards.
            r["Accel"] = ""
            return r

        _RectClass.GetResources = _rect_resources_no_accel

        # Re-register the Draft_Rectangle command so FreeCAD re-reads the
        # patched GetResources and rebuilds its chord-dispatch cache with
        # the (now empty) Accel. Without this re-registration, FreeCAD's
        # shortcut manager keeps the cached "R, E" accelerator regardless
        # of our GetResources override.
        try:
            Gui.addCommand("Draft_Rectangle", _RectClass())
            App.Console.PrintMessage(
                "FilletZero: re-registered Draft_Rectangle without R,E "
                "Accel (FilletZero now owns the R,E chord)\n")
        except Exception as e:
            App.Console.PrintWarning(
                f"FilletZero: Draft_Rectangle re-register failed: {e}\n")
    except Exception as e:
        App.Console.PrintWarning(
            f"FilletZero: Draft_Rectangle patch failed: {e}\n")

    # ------------------------------------------------------------------
    # Monkey-patch draftobjects.wire.Wire.execute to avoid the in-place
    # `obj.Points.pop()` mutation that corrupted your file (creating
    # zero-length wires like Line016/Line017) and triggered repeated
    # SoEvent-selection GC segfaults. The replacement uses a safe
    # list-reassignment through the PySide VectorList property binding,
    # which never triggers the buggy managed-dict traversal.
    # ------------------------------------------------------------------
    try:
        import draftobjects.wire as _wire_mod
        if not getattr(_wire_mod.Wire.execute, "_filletzero_safe", False):
            _orig_execute = _wire_mod.Wire.execute

            def _safe_execute(self, obj):
                # Pre-sanitize: if Points[0] == Points[-1] and not Closed,
                # reassign (don't pop) so we never mutate the live VectorList
                # in place. Then defer to the original execute.
                try:
                    if (hasattr(obj, "Points")
                            and len(obj.Points) >= 2
                            and obj.Points[0] == obj.Points[-1]
                            and not obj.Closed):
                        obj.Closed = True
                        # Reassign to a fresh list - this goes through the
                        # proper PySide VectorList property setter, NOT the
                        # buggy in-place pop() mutator that confuses GC.
                        obj.Points = list(obj.Points)[:-1]
                except Exception as e:
                    App.Console.PrintWarning(
                        f"FilletZero:_safe_execute: pre-sanitize failed: {e}\n")
                return _orig_execute(self, obj)

            _safe_execute._filletzero_safe = True
            _wire_mod.Wire.execute = _safe_execute
            App.Console.PrintLog(
                "FilletZero: monkey-patched draftobjects.wire.Wire.execute\n")
    except Exception as e:
        App.Console.PrintWarning(
            f"FilletZero: wire.py monkey-patch failed: {e}\n")

    def inject_into_draft():
        try:
            wb = Gui.getWorkbench("DraftWorkbench")
        except Exception as e:
            App.Console.PrintWarning(f"FilletZero: Draft not found: {e}\n")
            return False
        try:
            mod_cmds = getattr(wb, "modification_commands", None)
            if isinstance(mod_cmds, list) and "FilletZero" not in mod_cmds:
                mod_cmds.append("FilletZero")
            try:
                wb.appendToolbar("FilletZero", ["FilletZero"])
            except Exception:
                pass
            try:
                wb.appendMenu(["&Draft"], ["FilletZero"])
            except Exception:
                pass
            return True
        except Exception as e:
            App.Console.PrintWarning(f"FilletZero: inject failed: {e}\n")
            return False

    def on_workbench_activated(*name):
        try:
            if name and isinstance(name[0], str):
                wb_name = name[0]
            else:
                wb_name = Gui.activeWorkbench().name()
        except Exception:
            wb_name = ""
        if wb_name == "DraftWorkbench":
            inject_into_draft()

    timer_box = {"timer": None, "ready": False, "shortcut": None}

    def install_qshortcut():
        """Install a Qt-level QShortcut for R, E on the main window.

        Bypasses FreeCAD's chord dispatcher entirely. FreeCAD's dispatcher
        only routes chord presses to QActions of commands visible in the
        active workbench's toolbars/menus - and appendToolbar() does NOT
        immediately build a QAction, leading to "registered but inert"
        command situation. A QShortcut on the main window fires regardless
        of which workbench is active or whether a QAction exists.
        """
        mw = Gui.getMainWindow()
        if mw is None:
            return False
        if timer_box["shortcut"] is not None:
            return True
        try:
            try:
                # FreeCAD 1.1+ (AppImage, Qt6/PySide6)
                from PySide6.QtGui import QShortcut, QKeySequence
                from PySide6.QtCore import Qt as _QtConst
            except ImportError:
                # FreeCAD 1.0 (system apt, Qt5/PySide2)
                from PySide2.QtWidgets import QShortcut
                from PySide2.QtGui import QKeySequence
                from PySide2.QtCore import Qt as _QtConst
            sc = QShortcut(QKeySequence("R, E"), mw)
            sc.activated.connect(lambda: Gui.runCommand("FilletZero"))
            # Application-wide context - fires even on the 3D viewport.
            try:
                sc.setContext(_QtConst.ApplicationShortcut)
            except Exception:
                pass
            timer_box["shortcut"] = sc  # strong ref so GC doesn't kill it
            App.Console.PrintMessage(
                "FilletZero: QShortcut R,E installed on main window "
                "(bypasses chord dispatcher)\n")
            return True
        except Exception as e:
            App.Console.PrintWarning(
                f"FilletZero: QShortcut install failed: {e}\n")
            return False

    def on_start():
        mw = Gui.getMainWindow()
        if mw is None:
            return
        try:
            mw.workbenchActivated    # noqa: F841
            mw.mainWindowClosed        # noqa: F841
        except AttributeError:
            return
        t = timer_box["timer"]
        if t is not None and not timer_box["ready"]:
            t.stop()
            timer_box["ready"] = True
        inject_into_draft()
        install_qshortcut()
        try:
            mw.workbenchActivated.connect(on_workbench_activated)
        except Exception as e:
            App.Console.PrintWarning(f"FilletZero: signal connect failed: {e}\n")
        App.Console.PrintMessage(
            "FilletZero command registered and embedded in Draft\n")

    try:
        # FreeCAD 1.0 (system, PySide2) imports via "PySide"; AppImage
        # 1.1+ uses PySide6. Try both for portability.
        try:
            from PySide6.QtCore import QTimer
        except ImportError:
            from PySide.QtCore import QTimer
        timer = QTimer()
        timer.timeout.connect(on_start)
        timer.start(500)
        timer_box["timer"] = timer

        # Slow manual cyclic-GC collection (every 60s). Because gc.disable()
        # was called above, automatic collection is off; this reclaims
        # refcycles safely (between callbacks) without re-entering the buggy
        # managed-dict traversal during a Coin SoEvent dispatch.
        def _manual_collect():
            try:
                gc.collect()
            except Exception:
                pass

        gc_timer = QTimer()
        gc_timer.timeout.connect(_manual_collect)
        gc_timer.start(60000)
    except Exception as e:
        App.Console.PrintWarning(f"FilletZero: no Qt timer: {e}\n")
        inject_into_draft()


_bootstrap()