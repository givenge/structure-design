#include <BRepPrimAPI_MakeBox.hxx>
#include <STEPControl_Writer.hxx>
#include <StepData_StepModel.hxx>
#include <TopExp.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <Transfer_FinderProcess.hxx>
#include <Transfer_MultipleBinder.hxx>
#include <Transfer_SimpleBinderOfTransient.hxx>
#include <Transfer_TransientListBinder.hxx>
#include <TransferBRep_ShapeMapper.hxx>
#include <XSControl_TransferWriter.hxx>
#include <XSControl_WorkSession.hxx>

#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

std::vector<int> step_entity_ids(STEPControl_Writer&, const std::vector<TopoDS_Shape>&);

int main() {
  STEPControl_Writer writer;
  const auto box = BRepPrimAPI_MakeBox(10, 10, 10).Shape();
  if (writer.Transfer(box, STEPControl_AsIs) != IFSelect_RetDone)
    throw std::runtime_error("native mapping test transfer failed");
  TopTools_IndexedMapOfShape edges;
  TopExp::MapShapes(box, TopAbs_EDGE, edges);
  const auto ids = step_entity_ids(writer, {edges(1), edges(2)});
  const auto model = writer.Model();
  const auto process = writer.WS()->TransferWriter()->FinderProcess();
  const auto simple = [&](int id) {
    Handle(Transfer_SimpleBinderOfTransient) binder = new Transfer_SimpleBinderOfTransient;
    binder->SetResult(model->Value(id));
    return binder;
  };
  const auto bind = [&](const TopoDS_Shape& shape, const Handle(Transfer_Binder)& binder) {
    process->Bind(new TransferBRep_ShapeMapper(shape), binder);
  };
  const auto check = [&]() {
    if (step_entity_ids(writer, {edges(1)}) != std::vector<int>{ids[0]})
      throw std::runtime_error("native mapping test returned a different entity");
  };
  const auto reject = [&](const std::string& reason) {
    try { step_entity_ids(writer, {edges(1)}); }
    catch (const std::invalid_argument& error) {
      if (std::string(error.what()).find(reason) != std::string::npos) return;
      throw;
    }
    throw std::runtime_error("native mapping test accepted ambiguous history");
  };
  process->Clear();
  bind(edges(1), simple(ids[0]));
  check();
  bind(edges(1).Reversed(), simple(ids[0]));
  check();
  std::cout << "same-member orientation mapper count: " << process->NbMapped() << '\n';

  process->Clear();
  auto first = simple(ids[0]);
  first->AddResult(simple(ids[0]));
  bind(edges(1), first);
  check();
  first->AddResult(simple(ids[1]));
  reject("one unique entity");

  process->Clear();
  Handle(Transfer_MultipleBinder) multiple = new Transfer_MultipleBinder;
  multiple->AddResult(model->Value(ids[0]));
  multiple->AddResult(model->Value(ids[0]));
  bind(edges(1), multiple);
  check();
  multiple->AddResult(model->Value(ids[1]));
  reject("one unique entity");

  process->Clear();
  multiple = new Transfer_MultipleBinder;
  multiple->AddResult(model->Value(ids[0]));
  Handle(Transfer_Binder) chain = multiple;
  chain->AddResult(simple(ids[1]));
  bind(edges(1), chain);
  reject("one unique entity");

  process->Clear();
  bind(edges(1), simple(ids[0]));
  bind(edges(2), simple(ids[0]));
  try { step_entity_ids(writer, {edges(1), edges(2)}); }
  catch (const std::invalid_argument& error) {
    if (std::string(error.what()).find("multiple input owners") == std::string::npos) throw;
    process->Clear();
  }
  if (process->NbMapped() != 0) throw std::runtime_error("native mapping accepted multiple input owners");

  Handle(Transfer_TransientListBinder) list = new Transfer_TransientListBinder;
  list->AddResult(model->Value(ids[0]));
  list->AddResult(model->Value(ids[0]));
  bind(edges(1), list);
  check();
  list->AddResult(model->Value(ids[1]));
  reject("one unique entity");
  std::cout << "10 native writer-history binder checks passed\n";
}
