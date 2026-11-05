# 构形 Web 编辑器

React + TypeScript + Three.js 前端。完整安装、账号和操作说明见 [项目 README](../README.md)；继续开发先读 [开发计划](../docs/development-plan.md) 与 [接口契约](../docs/contract.md)。

在本目录运行：

```sh
npm ci
npm run dev
npm test -- --run
npm run build
```

打开 [本地编辑器](http://127.0.0.1:5173)。Vite 将 `/api` 代理至 `http://127.0.0.1:8000`，需先按项目 README 启动后端；服务不可用时显示连接错误。

人工编辑先暂存，顶部“保存版本”统一提交；已暂存命令可撤销/重做和本机恢复，未暂存的弹窗/画布操作仍可能丢失。完整边界见 [当前文档索引](../docs/README.md)，过期首期描述见 [归档原文](../docs/archive/frontend-readme-history.md)。
