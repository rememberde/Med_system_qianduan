# QPTIFF viewer Vue 源码位置记录

更新时间：2026-10-15

## 源码位置

QPTIFF viewer 的 Vue 源码在：

```text
C:\Users\jmxjiamingxu\person\cdut\tasks\qptiff\frontend
```

这个目录是完整的 Vue 项目，包含：

- `src/`：Vue 源码
- `package.json`：构建脚本与依赖
- `dist/`：打包后的前端静态文件
- `node_modules/`：本地依赖
- `vue.config.js`：Vue CLI 配置

当前 Flask / workflow 项目中实际加载的 viewer 静态文件在：

```text
C:\Users\jmxjiamingxu\person\cdut\tasks\testVPN\Annotationsystem\qptiff_workflow\viewer
```

## 当前对应关系

`qptiff/frontend` 是 QPTIFF viewer 的源码项目。2026-10-15 已从该源码分别构建普通标注页和 workflow viewer，并部署到：

```text
dist\js\app.a8587c28.js
qptiff_workflow\viewer\js\app.4e71828c.js
```

workflow 的 `index.html` 仍额外加载 `fish-probes.js`、`polygon-drag-redraw-fix.js` 和 `signature-panel.js`；更新 viewer bundle 时要保留这些脚本及其引用。

## 已同步到 Vue 源码的 workflow 功能

### 1. PDF 转交审核弹窗的探针默认值

当前源码和 workflow viewer 已包含：

- 转交审核弹窗里的探针信息应优先读取当前病例的探针名称；
- 不能默认回到第一项 `1p32/1q21探针FISH检测`；
- 否则会出现“医生控制台是 BCL2，但转交审核里显示 1p32/1q21”的问题。

相关文件：

```text
qptiff_workflow\viewer\signature-panel.js
qptiff_workflow\viewer\js\app.4e71828c.js
qptiff_workflow\viewer\index.html
qptiff_workflow\fish-probes.js
```

Vue 源码中对应位置主要在：

```text
C:\Users\jmxjiamingxu\person\cdut\tasks\qptiff\frontend\src\components\PdfExportDialog.vue
```

源码会优先读取 workflow 注入的病例探针，并从 `window.FISH_PROBES` 获取统一探针列表；非 workflow 页面保留 fallback 探针列表。

### 2. 探针列表来源

workflow 项目通过以下文件注入统一探针列表：

```text
qptiff_workflow\fish-probes.js
```

Vue 源码优先使用该列表，避免 workflow 与普通页面的探针配置分叉。

### 3. 探针面板和 AI 提示词

源码中的 PDF 弹窗只保留一个“探针信息”区域；完整 AI 提示词也已在弹窗中展示并可编辑，后端直接使用该文本，不另加隐藏判读规则。选择或切换探针时，提示词中的探针名称、检测类型和正常预期信号会自动更新，同时保留其余编辑内容。

提示词每次打开 PDF 弹窗时恢复默认，医生可针对当前病例修改；点击“恢复默认”会重新填入默认文本。

## 区域级 W/L 和 RGB 滤镜实现判断

当前后端和区域提交接口已经有这些参数：

```text
filter_enable
filter_window
filter_level
filter_red
filter_green
filter_blue
```

Vue 源码中，区域提交位置在：

```text
C:\Users\jmxjiamingxu\person\cdut\tasks\qptiff\frontend\src\components\LeftButtonFunction.vue
```

现在提交区域时使用的是“当前全局滤镜参数”。后续要实现“每个选定区域使用自己的 W/L/RGB 参数”，主要改法是：

1. 在区域对象或区域 feature 上保存一份 `regionFilter`；
2. 用户选中某个区域后，可将当前 W/L/RGB 参数应用到该区域；
3. 区域提交时优先读取该区域自己的 `regionFilter`；
4. 如果区域没有单独设置参数，则继续沿用当前全局滤镜参数，保持旧功能不受影响。

后端目前看不需要大改，因为区域提交接口已经支持这些滤镜参数。

## 打包注意事项

Vue 项目构建命令：

```text
npm run build
```

普通标注页和 workflow viewer 使用不同的 public path，需分别构建并更新各自 `index.html` 引用的 hash 文件。更新 workflow viewer 时，保留 `fish-probes.js`、`polygon-drag-redraw-fix.js`、`signature-panel.js` 及相关脚本引用，不要覆盖它们。

更新后检查病例探针名称、区域提交、PDF 预览、读取/保存标注、AI 提示词请求，以及 AI 请求中不含患者姓名、病理号和样本号。

## 当前源码状态提醒

2026-10-18：分割模型显示使用 `src/utils/segmentationModelDisplay.js` 的通用名称，模型下拉框、后训练列表、任务消息及展示编号不出现架构名。内部 model.id、表单提交值、删除接口 ID 均保持原值。现有打包页面由 `dist/segmentation-model-display.js` 和 `qptiff_workflow/viewer/segmentation-model-display.js` 做显示兼容，各自 index.html 已引用；源文件在 frontend/public 同步保存。仅替换展示文本和只读选择框标签，不改标注或请求数据。此为界面隐藏，并非接口或代码层面的技术保密。

截至 2026-10-15，`qptiff/frontend` 工作区已有修改；后续改动前先检查 Git 状态，保留尚未提交的源码更改。

## 研究快照可视化（2026-10-26）

`qptiff_workflow/viewer/research-annotations.js` 在快照操作区和各历史记录旁增加“可视化”入口；`research-snapshot-preview.js` 实现独立的只读弹窗，已在 viewer 的 index.html 中加载。后续重建前端时保留这两个脚本及其引用。

- 可选择区域、模型预测版本和医生复核版本，查看原图、单一来源或三列对照。
- 2026-10-27：修复区域编号复用造成组数减少的问题。快照列表返回 `roi_l0_bounds`，可视化按切片、区域名称和取整至 0.01 像素的区域位置分组，不再使用编辑会话中的数字 `region_id` 作为唯一标识。case 33 的 ROI512_1 与 ROI512_3 都为编号 1，但坐标不同；现已验证三组各自匹配对应模型/医生快照和裁剪图，未改写历史数据。
- 通过受病例权限保护的 `GET /api/qptiff_workflow/cases/<case_id>/research_annotations/<snapshot_id>` 读取完整快照。
- 同一区域的各列使用同一份未启用 WL 的原始裁剪底图；依据 `X-Region-Start-X/Y` 和实际宽高映射保存的物理坐标，避免把 511×511 的返回图强行当成 512×512。
- 可以调节轮廓颜色、线宽，隐藏操作栏并下载不含 UI/标题的 2 倍像素尺寸 PNG。放大导出不增加原图采样细节。
- 2026-10-27：增加独立的“下载原图 PNG（2×）”按钮，可在模型、医生或对照视图下直接导出同一区域的无轮廓底图，无需切换显示方式。其尺寸和像素与对照图的原图列一致；切换区域、加载失败和关闭弹窗时清除可导出状态，避免误导出上一视野。浏览器测试已逐像素验证原图导出与原图列一致。
- 同日将下载区改为“下载原图”“下载自动分割”“下载医生复核”三个独立 PNG 按钮，移除合并下载。无论当前显示方式为何，均按选定版本单独绘制同区域、同尺寸的图像；缺少某来源时只禁用对应按钮。浏览器测试逐像素验证三个导出各自等于三列对照中的对应画面，且下载时不切换预览模式、不修改标注。
- 同日增加同步配图对照框。点击“添加对照框”后，在任一列拖动；以原图 L0 像素坐标记录矩形，三列同步绘制框与编号（①、②等）。支持反向拖动、框颜色、撤销、清除及 Escape 停止画框；按病例和区域分别保留于页面内存，关闭重开仍保留，刷新页面清除。对照框不写入细胞核标签或 Vuex。勾选“导出包含对照框与编号”时，各独立 PNG 带框且文件名增加 `_boxed`；取消勾选则输出原来的干净图。浏览器夹具测试已验证三列框像素位置一致、带框/无框导出、按区域隔离、撤销清除及标签源不变。
- 不向 Vuex 或标注控制器写入快照；不影响日常标注、撤销记录和快照保存。不会重新运行模型。历史 WL 参数没有保存在旧快照中，因此界面明确说明当前采用原始底图。
- 关闭时取消未完成请求并释放图像缓存；坐标不一致、缺少某一来源或网络错误均在弹窗提示，失败时禁用 PNG 导出。

验证：`scratch/clinical_application_analysis/test_snapshot_detail.py` 在 Flask 容器中检查匿名请求、病例权限、快照 ID 和图像归属；`test_snapshot_preview.cjs` 用真实 case 34 快照及对应缓存图进行浏览器夹具测试，覆盖三列、单来源、导出、坐标错配与标注源不变。该浏览器测试的 API/图像响应使用本地夹具，并非登录真实账号后的完整用户会话测试。

### 加载研究快照到原查看器（2026-10-27）

配图对照框还提供“显示框编号”开关：取消后仅保留矩形框，预览与 PNG 导出同步生效；“导出包含对照框”独立控制导出是否包含框。浏览器测试验证取消/恢复编号不删除框，且无编号导出与预览像素一致。

每条记录旁新增“加载并定位”，在覆盖确认后复用控制器的 `clearAll` / `restoreSavedFeatures`，将当前所有区域及细胞替换为所选快照，保留快照原始实例 ID 和标签，自动定位到其物理坐标范围。支持查看器继续编辑，底部常驻提示显示当前来源与区域，并提供“恢复加载前状态”。

首次成功加载前，临时备份当前区域、细胞、标签、统计调整和基线、区域滤镜、图层可见性及地图中心/分辨率/旋转；继续切换快照不覆盖该首次备份。恢复会替换当前工作状态并取回首次备份，不写服务器；刷新页面会清除临时备份。此功能不会恢复历史全局 WL 参数，未将配图对照框当作细胞核标注加载。

读取或校验失败时不改变画布；应用过程失败时尝试回滚至本次操作前的状态。原快照仍为不可覆盖文件，日常 viewer_state 只通过既有手动保存操作更新。接口复用受病例权限保护的快照详情 GET，无新增写接口。

`test_snapshot_load.cjs` 采用真实 case 33 快照、控制器与 Vuex 行为夹具测试取消操作、加载定位、来源切换、首次备份保留、完整恢复、应用失败回滚、不同切片拒绝，以及整个过程零 API 写操作。既有三列可视化和独立导出测试继续保留。
