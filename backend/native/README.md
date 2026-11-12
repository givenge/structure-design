# 固定 OCCT 拓扑历史补充

`generated.cxx`保留官方 OCCT 7.9.3 的完整`BRepOffset_MakeOffset::Generated`方法，仅取消高阶 Vertex 首次重复端点后的提前停止，并对返回后代去重。构造、几何与其余方法仍来自已安装的固定`cadquery-ocp==7.9.3.1.1`，不替换 wheel 动态库。

`module.cxx`导出`app._native_topology_history`：`protocol_version=1`、`occt_version="7.9.3"`、真实`internals_id`及`generated(BRepOffset_MakeOffset, TopoDS_Shape) -> list[TopoDS_Shape]`。复用 OCP 注册类，只调用编译的原生方法，不注册第二套类或全局 hook。`topology.history`仅为实际完成且输出身份一致的 Offset/ThickSolid Join builder 的 Vertex 查询使用本方法，避免 Simple 算法残留旧 Join history；其它查询保留原 API。

`step_entities.cxx`另提供`step_entity_ids(STEPControl_Writer, list[TopoDS_Shape]) -> list[int]`。在同一个已完成 Transfer 的 writer 上，对完整待处理 Edge/Face/Vertex 输入组返回等长的 STEP model 索引；调用者通过该 writer 的`Model().Value(index)`取得 typed entity。索引只属于当前 writer/model，不能持久化为作者身份。

该接口按原生`IsSame`（包含 location，忽略 orientation）遍历全部 ShapeMapper，展开 SimpleBinder、MultipleBinder、TransientListBinder 的全部结果和完整 NextResult 链；结果必须在当前 model 中，每个输入恰有一个同类拓扑实体，输入组内反向 owner 也必须唯一。重复输入、缺失、额外不同实体、循环链及不支持的结果 binder 均抛`ValueError`。同一成员的方向别名及重复的同一实体只计一次。OCCT ShapeProcessor 会通过真实 modified map 把内部 processed copy 的 binder 绑定给原输入，所以额外内部 mapper 不视为另一个用户输入；调用者必须传入完整的待处理输入组。这里不使用几何相似或最近点配对，也不依赖只返回首项的`STEPConstruct.FindEntity`与 OCP 通用 Handle 入参转换。

用项目 Python 构建：

```sh
make native-topology-history
```

源码 archive/cache 在 ignored `.artifacts/native-topology-history-cache`；生成的`backend/app/_native_topology_history<EXT_SUFFIX>`与`_native_topology_history.build.json`亦不进入源码。`--cache-dir/--output-dir`可显式设置。构建核官方 archive SHA、固定 wheel、原生库路径、编译器与现有 OCP pybind internals ABI，验证实际模块、原生 box Generated 与 writer 映射调用后才发布输出；独立`step_entities_test.cxx`在 C++ 内构造真实多结果 binder，检查首项、完整链、列表结果与逆向输入歧义。四份 C++ 源均记录 SHA；新增链接来自同一固定 wheel 的`TKXSBase/TKDESTEP`。失败保旧模块，日志留在 cache 下本次`build-*`目录。

`make setup`安装固定 backend 后构建；CI在 backend/browser 验证前构建。缺模块时保留旧高阶 Vertex ambiguous 保护，协议或内核版本不符则拒绝加载并要求重建。真实多后代保持重复来源 key/ambiguous，不能因此绑定为唯一点。当前平台验收见[开发计划](../../docs/development-plan.md#当前接续点)。

Mac 使用已选 Xcode SDK，必要时用`--sdk`明确指定。Linux 命令相同，默认`c++ -fabi-version=13 -D_GLIBCXX_USE_CXX11_ABI=0`：固定 wheel 使用 GCC 9.4/ABI 13 与 libstdc++旧字符串布局，两项参数选择真实编译/库 ABI；pybind internals ID本身不包含字符串dual ABI，不能仅改标签或只匹配编号。可用`CXX`或`--cxx`完整指定匹配工具链；构建仍核实际预处理ID、从wheel元数据定位含hash的`.so`并设置加载路径。

2026-11-10已在独立Ubuntu24.04 amd64/Python3.12.3/GCC13.3容器实际构建、导入并通过正式两Vertex后代API/native与Box三面角的3项几何/原样STEP验收。宿主为本机ARM64 Podman/Rosetta，未挂项目目录；不代表独立x86服务器、其它CPU/Python或旧Linux产物可移植性已验收。命令、wheel/库/源码SHA与原失败保留在[Linux收据](../../.artifacts/p93-native-history-linux-20261110-01/report.md)。

2026-11-11新增 writer 映射已在本机固定运行环境通过10项原生 binder 检查、17项定向 backend/build 回归与35项选择器检查；现成三截面 loft 的20 Edge/10 Face/12 Vertex全映射通过，12对内部 copy 均实证共享原输入的同一 binder，单station实体仍为已验证 typed writer 的288。没有重新读转 STEP、材料或支持验证；见[映射报告](../../.artifacts/p93-native-step-mapping-20261111-01/report.md)。同日已在原Podman/Rosetta的Ubuntu24.04 amd64/Python3.12.3环境实际构建新增接口，通过10项binder自检、Generated/writer smoke及17项相关后端检查；恢复后的113系统包、71Python锁包及runtime/source SHA均核对一致。临时容器已删除、VM恢复stopped；这仍不是独立x86硬件或部署服务器验收。见[新增映射Linux报告](../../.artifacts/p93-native-step-mapping-linux-20261111-01/report.md)。

固定来源：

- [OCCT V7_9_3](https://github.com/Open-Cascade-SAS/OCCT/tree/V7_9_3)，archive SHA-256`5ecf094ec6b12d5413dfb851d8c3590c354058aee556e32e408bdfbf8c357d57`。
- [pybind11 v2.13.6](https://github.com/pybind/pybind11/tree/v2.13.6)，archive SHA-256`e08cb87f4773da97fa7b5f035de8763abc656d87d5773e62f6da0587d1f0ec20`。headers 只在构建 cache 中取得，不安装新 Python 依赖或 vendor 全部 OCCT headers。

OCCT 方法保留原 Matra/Open Cascade 版权，适用 LGPL 2.1 与官方例外，见`LICENSE_LGPL_21.txt`和`OCCT_LGPL_EXCEPTION.txt`；pybind11 的 BSD 许可见`LICENSE_pybind11.txt`。打包分发本模块时保留上述来源、修改说明和许可。
