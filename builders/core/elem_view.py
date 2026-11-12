"""elem-view.atz: the element view, what values.atz's element aspect (`elem_i`) of a composite whose components drop
gives for an element used where its container's storage holds it (`v.at(i)`, a map's value place).

`of(under)` is the view type over the composite type `under` (a host function); `view_m` is the views' interface
(`under`), `view_m_id` its aspect id. A view is the element's place viewed as its own type (the runtime
representation of the place): a field read is the field type's in-place use of the component's place (an owned
component is a mutable borrow of it, a dropping composite one a view again); assigning it drops the element there
(taken out of the place) and puts the new value; it is never bound and converts to nothing but itself (the element
stays in its container: its fields are used, or it is moved out through the container's own operations); a view
itself drops nothing (it has no drop aspect). Every target's composites use it; lifetimes.atz's borrows take one as their own place.
"""

from .. import target_mb as tm
from . import values
from ..eco_mb import p
from ..target_mb import bind_value_aspects, body, fn_def, fn_impl, mk, ty

FILE = "elem-view.atz"


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    tm.elem_view(e, x)
    fn_def(e, x, "elem_view", "of", ty(e), ty(e))
    fn_impl(e, x, "of", body(e, e.ret(e.mb.as_(mk(e, "eview", p("under", e.v("arg"))), e.mb.eval_type()))))
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("of", e.v("of")),
                p("view_m", e.fld(e.v("eview_m"), "type")),
                p("view_m_id", e.v("eview_m_id")),
            )
        )
    )
    return x
