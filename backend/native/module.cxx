#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <BRepOffset_MakeOffset.hxx>
#include <STEPControl_Writer.hxx>
#include <Standard_Version.hxx>
#include <TopoDS_Shape.hxx>
#include <TopTools_ListOfShape.hxx>

#if OCC_VERSION_HEX != 0x070903
#error "Topology history requires the fixed OCCT 7.9.3 headers"
#endif

namespace py = pybind11;

std::vector<int> step_entity_ids(STEPControl_Writer&, const std::vector<TopoDS_Shape>&);

PYBIND11_MODULE(_native_topology_history, module) {
  py::module_::import("OCP.BRepOffset");
  py::module_::import("OCP.TopoDS");
  py::module_::import("OCP.STEPControl");
  module.attr("protocol_version") = 1;
  module.attr("occt_version") = OCC_VERSION_COMPLETE;
  module.attr("internals_id") = PYBIND11_INTERNALS_ID;
  module.def("step_entity_ids", &step_entity_ids, py::arg("writer"), py::arg("shapes"),
             "Return model indices from all writer results; require unique entities and owners within the input group.");
  module.def("generated", [](BRepOffset_MakeOffset& builder, const TopoDS_Shape& source) {
    const TopTools_ListOfShape& history = builder.Generated(source);
    py::list result;
    for (TopTools_ListOfShape::Iterator item(history); item.More(); item.Next())
      result.append(py::cast(item.Value(), py::return_value_policy::copy));
    return result;
  });
}
