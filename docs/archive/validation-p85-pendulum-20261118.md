# P8.5小角度摆与峰值数值验收归档

原日期与失败、命令、SHA保留；后续源码改变不表示本节重新验证。当前分析工具和真实模型接续见[开发计划](../development-plan.md)。

## 2026-11-18：P8.5小角度摆与峰值数值验收

已补第4节小角度摆与冻结响应峰值数值缺项，P8.5整项继续[ ]。真实Service/Store项目v3的均匀圆杆与正质量ground生成实际STEP，独立回读材料/质心/完整world惯量，再以同版输入调用当前worker。固定ARM64 Neoverse-N1/Python3.12.16/PyChrono10.0.0源码build、生产积分器与MINRES约束设置，1s、1/.5ms，各1001/2001实际采样。

最大归一角误差0.2447%/0.1093%、角速度0.0660%/0.0664%；首反向角峰细步分母变化0.0002359%、全时段角速度峰0.0002735%，均≤2%。关节最大位置残差1.0079e-8/2.5198e-9m，轴残差0。两worker exit0/0.352s、0.458s；源码/input opening-closing SHA一致，原output download SHA核过。全部原材料/STEP/输入/输出与环境详情见[工况与结果](../p85-dynamics-acceptance.md)、[完整收据](../../.artifacts/p85-pendulum-20261118/final-receipt.json)和[说明](../../.artifacts/p85-pendulum-20261118/README.md)。

定向命令：`P85_EVIDENCE_DIR=.artifacts/p85-pendulum-20261118/cad-04 sh scripts/test-backend.sh backend/tests/test_p85_pendulum_cad.py::test_p85_pendulum_saved_cad_step_and_production_inputs -q --tb=short`1passed/2.48s；真实输出返回后只跑同文件`::test_p85_pendulum_worker_results`1passed/3.15s，未重跑CAD。判据首次8项/0.888s通过，后只补真实CLI坏JSON收据1项/3子例/0.187s；初8项与后1项分别保原源码时点，不称一次最终9项运行。checker对两实际结果首次exit0。CI10定向节点/0.917s及workflow命令替身通过，未运行GitHub流水或旧42全组。

原CAD01–03 fixture包装/depends_on/project-CNC stock限制错误全保留；产品规则未放宽，使用通用blank根体后为制造件绑定cnc-45。只读review发现null/list/sample-null会跳过CLI失败report；按旧8208cf源码SHA单例复现RED已保留，当前显式object guard/AttributeError处理与3真实CLI子例通过，原input/output不变。本机VM随后探测缺旧命名卷/镜像，改用已核ARMruntime，不把旧本机记录当当前可用。

所有本轮测试/solver进程退出，ARM专用临时目录已在完整下载后清理、VM关闭；未读取正式库/模型凭据、未改部署服务或模型配置、未提交推送、迁移或全量重验。P8.1独立卷仍缺，真实模型四工艺/混合机构与综合首版基线仍待验，production_validated=false。下一步接现有分析方法到受控模型工具及结果读取，按最短五场景验证真实模型闭环。
