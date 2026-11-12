#include <STEPControl_Writer.hxx>
#include <StepData_StepModel.hxx>
#include <StepShape_AdvancedFace.hxx>
#include <StepShape_EdgeCurve.hxx>
#include <StepShape_VertexPoint.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <Transfer_FinderProcess.hxx>
#include <Transfer_MultipleBinder.hxx>
#include <Transfer_SimpleBinderOfTransient.hxx>
#include <Transfer_TransientListBinder.hxx>
#include <TransferBRep_ShapeMapper.hxx>
#include <XSControl_TransferWriter.hxx>
#include <XSControl_WorkSession.hxx>

#include <map>
#include <set>
#include <stdexcept>
#include <vector>

static TopAbs_ShapeEnum entity_kind(const Handle(Standard_Transient)& entity) {
  if (entity->IsKind(STANDARD_TYPE(StepShape_EdgeCurve))) return TopAbs_EDGE;
  if (entity->IsKind(STANDARD_TYPE(StepShape_AdvancedFace))) return TopAbs_FACE;
  if (entity->IsKind(STANDARD_TYPE(StepShape_VertexPoint))) return TopAbs_VERTEX;
  return TopAbs_SHAPE;
}

std::vector<int> step_entity_ids(STEPControl_Writer& writer,
                                 const std::vector<TopoDS_Shape>& shapes) {
  const auto model = writer.Model();
  const auto process = writer.WS()->TransferWriter()->FinderProcess();
  if (model.IsNull() || process.IsNull())
    throw std::invalid_argument("STEP writer has no transfer model");
  TopTools_IndexedMapOfShape requested;
  for (const auto& shape : shapes) {
    if (shape.IsNull() || (shape.ShapeType() != TopAbs_EDGE && shape.ShapeType() != TopAbs_FACE
                          && shape.ShapeType() != TopAbs_VERTEX))
      throw std::invalid_argument("STEP history requires an edge, face or vertex");
    if (requested.Contains(shape))
      throw std::invalid_argument("STEP history input repeats the same native member");
    requested.Add(shape);
  }
  std::vector<std::set<int>> candidates(shapes.size());
  // FindEntity returns only the first typed result; inspect every mapper and binder instead.
  for (int index = 1; index <= process->NbMapped(); ++index) {
    const auto mapper = Handle(TransferBRep_ShapeMapper)::DownCast(process->Mapped(index));
    if (mapper.IsNull()) continue;
    const auto& source = mapper->Value();
    const int requested_index = requested.FindIndex(source);
    // ShapeProcessor also binds internal processed copies; ownership is relative to the input group.
    if (requested_index == 0) continue;
    const auto collect = [&](const Handle(Standard_Transient)& entity) {
      if (entity.IsNull()) throw std::invalid_argument("STEP history contains a null result");
      const auto kind = entity_kind(entity);
      if (kind == TopAbs_SHAPE) return;
      const int id = model->Number(entity);
      if (id <= 0) throw std::invalid_argument("STEP history result is outside the writer model");
      if (kind == source.ShapeType())
        candidates[requested_index - 1].insert(id);
    };
    std::set<const Transfer_Binder*> seen;
    for (auto binder = process->MapItem(index); !binder.IsNull(); binder = binder->NextResult()) {
      if (!seen.insert(binder.get()).second)
        throw std::invalid_argument("STEP history contains a cyclic result chain");
      const auto simple = Handle(Transfer_SimpleBinderOfTransient)::DownCast(binder);
      const auto multiple = Handle(Transfer_MultipleBinder)::DownCast(binder);
      const auto list = Handle(Transfer_TransientListBinder)::DownCast(binder);
      if (!simple.IsNull()) {
        if (simple->HasResult()) collect(simple->Result());
      } else if (!multiple.IsNull()) {
        for (int result = 1; result <= multiple->NbResults(); ++result)
          collect(multiple->ResultValue(result));
      } else if (!list.IsNull()) {
        for (int result = 1; result <= list->NbTransients(); ++result)
          collect(list->Transient(result));
      } else if (binder->HasResult()) {
        throw std::invalid_argument("STEP history contains an unsupported result binder");
      }
    }
  }
  std::vector<int> result;
  std::set<int> claimed;
  for (std::size_t index = 0; index < shapes.size(); ++index) {
    if (candidates[index].size() != 1)
      throw std::invalid_argument("STEP history member does not have one unique entity");
    const int id = *candidates[index].begin();
    if (!claimed.insert(id).second)
      throw std::invalid_argument("STEP history entity has multiple input owners");
    result.push_back(id);
  }
  return result;
}
