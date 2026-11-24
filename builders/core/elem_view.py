"""elem-view.atz: the element view, what values.atz's element aspect (`element_aspect`) of a composite whose components
drop gives for an element used where its container's storage holds it (`v.at(i)`, a map's value place).

`of(under)` is the view type over the composite type `under` (a host function); `element_view_interface` is the views'
interface (`under`), `element_view_interface_id` its aspect id. A view is the element's place viewed as its own type
(the runtime representation of the place): a field read is the field type's in-place use of the component's place (an
owned component is a mutable borrow of it, a dropping composite one a view again); assigning it drops the element there
(taken out of the place) and puts the new value; it is never bound and converts to nothing but itself (the element stays
in its container: its fields are used, or it is moved out through the container's own operations); a view itself drops
nothing (it has no drop aspect). Every target's composites use it; lifetimes.atz's borrows take one as their own place.
"""

from .. import target_builder
from . import values
from ..source_builder import entry
from ..target_builder import (
    bind_value_aspects,
    body,
    function_definition,
    function_implementation,
    construct,
    eval_type,
)

FILE = "elem-view.atz"


def module(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    target_builder.element_view(builder, statements)
    function_definition(builder, statements, "elem_view", "of", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        statements,
        "of",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "element_view", entry("under", builder.use("arg"))),
                    builder.module_builder.eval_type(),
                )
            ),
        ),
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("of", builder.use("of")),
                entry("element_view_interface", builder.field(builder.use("element_view_interface"), "type")),
                entry("element_view_interface_id", builder.use("element_view_interface_id")),
            )
        )
    )
    return statements
