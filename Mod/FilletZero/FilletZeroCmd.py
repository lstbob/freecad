"""FilletZero command - AutoCAD-style FILLET r=0 for two Draft lines.

Pick the end of each line you want to KEEP. Both lines are extended (if
they don't yet cross) or trimmed back to their mathematical intersection.
The end nearest your pick survives; the far end is replaced by the
intersection. Lines must be non-parallel and coplanar.

This uses FreeCAD's standard `view.addEventCallback("SoEvent", ...)`. The
known SIGSEGV on FreeCAD 1.0 + Python 3.13 is handled separately by
`gc.disable()` in InitGui.py (cyclic GC disabled, manual collect on a
slow timer) so the buggy PyObject_VisitManagedDict traversal can never
run during an SoEvent callback dispatch.
"""
import FreeCAD as App
import FreeCADGui as Gui

try:
    from draftutils.translate import translate
    from draftutils.messages import _msg, _err
except Exception:
    def translate(_ctx, text):
        return text
    def _msg(t):
        App.Console.PrintMessage(t + "\n")
    def _err(t):
        App.Console.PrintError(t + "\n")


class FilletZeroCommand:
    """AutoCAD fillet, r=0, pick-the-surviving-end."""

    def __init__(self):
        self.call = None
        self.selection = []

    def GetResources(self):
        return {"Pixmap": "Draft_Fillet",
                "Accel": "R, E",
                "MenuText": "Fillet r=0 (pick side)",
                "ToolTip": "Pick the end of each of two non-parallel "
                           "Draft lines to keep; both lines trim/extend to "
                           "their mathematical intersection. Shortcut: R, E.",
                "CmdType": "ForEdit"}

    def IsActive(self):
        return App.ActiveDocument is not None and \
               Gui.ActiveDocument is not None and \
               Gui.ActiveDocument.ActiveView is not None

    def Activated(self):
        if self.call is not None:
            self.finish()
        view = Gui.ActiveDocument.ActiveView
        self.view = view
        self.selection = []
        self.call = view.addEventCallback("SoEvent", self.action)
        App.activeDraftCommand = self
        Gui.Selection.clearSelection()
        _msg("FilletZero (r=0): click the END you want to keep of the "
             "first line, then the second. ESC cancels.")

    def action(self, arg):
        try:
            if arg["Type"] == "SoKeyboardEvent":
                if arg["Key"] == "ESCAPE":
                    self.finish()
                return
            if (arg["Type"] == "SoMouseButtonEvent"
                    and arg["Button"] == "BUTTON1"
                    and arg["State"] == "DOWN"):
                self.pick(arg["Position"])
        except Exception as e:
            App.Console.PrintError(f"FilletZero event error: {e}\n")
            self.finish()

    def pick(self, cursor):
        view = Gui.ActiveDocument.ActiveView
        info = view.getObjectInfo(cursor)
        if not info or "Object" not in info:
            return
        obj = App.ActiveDocument.getObject(info["Object"])
        if not self._is_two_point_wire(obj):
            _err("FilletZero expects a Draft Line or 2-point Draft Wire.")
            return
        pick_global = self._pick_point(view, cursor)
        if pick_global is None:
            return
        for o, _ in self.selection:
            if o is obj:
                _err("Pick a different second line.")
                return
        self.selection.append((obj, pick_global))
        App.Console.PrintMessage(
            f"FilletZero: picked {obj.Name} @ "
            f"({pick_global.x:.3f}, {pick_global.y:.3f}, {pick_global.z:.3f})\n")
        if len(self.selection) == 2:
            try:
                self._do_fillet()
            finally:
                self.finish()

    @staticmethod
    def _is_two_point_wire(obj):
        return (hasattr(obj, "Points")
                and len(obj.Points) == 2
                and hasattr(obj, "Placement")
                and not obj.Closed)

    @staticmethod
    def _pick_point(view, cursor):
        try:
            return App.Vector(view.getPoint(cursor))
        except Exception:
            return None

    @staticmethod
    def _line_line_intersection(o1, o2):
        plm1, plm2 = o1.Placement, o2.Placement
        a = plm1.multVec(o1.Points[0])
        d1 = plm1.multVec(o1.Points[-1]).sub(a)
        b = plm2.multVec(o2.Points[0])
        d2 = plm2.multVec(o2.Points[-1]).sub(b)
        n = d1.cross(d2)
        if n.Length < 1e-9:
            return None
        ab = b.sub(a)
        s = ab.cross(d2).dot(n) / n.dot(n)
        return a.add(d1.multiply(s))

    @staticmethod
    def _trim_extend(obj, pick_global, inter):
        plm = obj.Placement
        ipl = plm.inverse()
        a = plm.multVec(obj.Points[0])
        b = plm.multVec(obj.Points[-1])
        keep_first = a.distanceToPoint(pick_global) <= b.distanceToPoint(pick_global)
        inter_local = ipl.multVec(inter)
        # Guard against producing a zero-length line (which tripped
        # draftobjects.wire.execute into the buggy in-place
        # `obj.Points.pop()` mutation, and triggers the SoEvent GC segfault
        # in selection). If the trim would collapse the wire to a point,
        # leave it unchanged - the user has picked an intersection already
        # at one endpoint, so no trim is needed anyway.
        EPS = 1e-7
        if keep_first:
            new_local = [obj.Points[0], inter_local]
            if (obj.Points[0] - inter_local).Length < EPS:
                return  # would be zero-length; no-op
        else:
            new_local = [inter_local, obj.Points[-1]]
            if (obj.Points[-1] - inter_local).Length < EPS:
                return  # would be zero-length; no-op
        obj.Points = new_local

    def _do_fillet(self):
        (o1, p1g), (o2, p2g) = self.selection
        inter = self._line_line_intersection(o1, o2)
        if inter is None:
            _err("Lines are parallel or coincident - no fillet point.")
            return
        doc = App.ActiveDocument
        doc.openTransaction("FilletZero (r=0)")
        try:
            self._trim_extend(o1, p1g, inter)
            self._trim_extend(o2, p2g, inter)
            doc.recompute()
        except Exception as e:
            doc.abortTransaction()
            _err(f"FilletZero failed: {e}")
            return
        doc.commitTransaction()
        App.Console.PrintMessage(
            f"FilletZero OK at ({inter.x:.3f}, {inter.y:.3f}, {inter.z:.3f})\n")

    def finish(self, cont=False):
        if self.call is not None:
            try:
                view = getattr(self, "view", None) or \
                       (Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None)
                if view is not None:
                    view.removeEventCallback("SoEvent", self.call)
            except RuntimeError:
                pass
            except Exception:
                pass
            self.call = None
        if getattr(App, "activeDraftCommand", None) is self:
            App.activeDraftCommand = None
        self.selection = []