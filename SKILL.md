---
name: clm
description: 将图片、截图或单页 PDF 重建为可编辑 PPTX。使用拆了么 CLI 提取文字层和图标，使用 Image2 分别生成背景和前景，使用随 skill 安装的脚本拆分前景元素，最后合成为包含背景、矢量承载物、前景元素、ICON、文字的可编辑 PowerPoint，并做不重新生图的显示检查。
metadata:
  decklens:
    version: "0.3.0"
    min_cli_version: "0.3.0"
    update_channel: stable
    source: clm
---

# clm Image2 PPT Rebuild

当用户要求把图片、截图或单页 PDF 还原为可编辑 PPTX 时，执行本流程。每个主要阶段都要计时，完成后向用户汇总总耗时和分阶段耗时。

公开命令只使用 `clm`。不要写开发机上的 Node 路径；不要要求用户手动提供 DeckLens 仓库路径。辅助脚本以当前 skill 目录为基准调用，例如 `<skill-dir>/scripts/extract_text_shapes.py`。

如果当前 Agent 环境没有 Image2 生图能力，停止执行并说明缺少 Image2；不要回退到旧的程序分层、review create/apply 或把原图直接裁切交付。

## 主流程

1. 确认输入是 CLI 可读取的本地文件路径。没有本地路径时，先要求用户保存文件。

2. 用拆了么 CLI 生成 text-only PPTX。

   ```bash
   clm convert "<图片路径>" \
     --text-only \
     --output "<workspace>/ppt/text-only.pptx" \
     --overwrite \
     --json
   ```

3. 用 skill 自带脚本提取文字布局。

   ```bash
   python "<skill-dir>/scripts/extract_text_shapes.py" \
     --pptx "<workspace>/ppt/text-only.pptx" \
     --source-size <宽>x<高> \
     --out "<workspace>/layout/text-shapes.json"
   ```

4. 将页面语义拆解为：

   - 背景：页面最底层的纯色、渐变、纹理、照片或大面积视觉基底。
   - 承载物：卡片、矩形区域、圆形区域等可用基础矢量表达的结构容器。
   - 前景元素：脱离背景图层顺序、位于承载物之上的图片化内容。
   - ICON：扁平纯色或近似纯色的小图标。
   - 文字：由 CLI text-only 结果承载。

5. 通过 Image2 派生一个 subagent 生成背景。背景应尽量不包含文字，也不包含之后由前景元素或 ICON 承载的对象。纯色或简单渐变背景可改用 PPT 矢量背景，不强制生图。

6. 通过 Image2 派生不同 subagent 生成前景。前景元素生成在显著色背景上，优先放在一张图里；元素大于 16 个时使用两张图。单个 subagent 不得生成多张图片。

   生图前必须规划 `foreground-grid-plan.json`：

   ```json
   {
     "canvas": { "width": 2048, "height": 2048 },
     "grid": { "cols": 4, "rows": 4, "cellWidth": 512, "cellHeight": 512 },
     "background": "#ff00ff",
     "elements": [
       { "id": "element_id", "cell": [0, 0], "description": "元素描述" }
     ]
   }
   ```

7. 用 skill 自带脚本拆分前景元素。

   ```bash
   python "<skill-dir>/scripts/split_foreground_by_alpha.py" \
     --image "<workspace>/assets/foreground-grid-image2.png" \
     --plan "<workspace>/layout/foreground-grid-plan.json" \
     --out-dir "<workspace>/assets/foreground"
   ```

   输出包括 `item01.png`、`split-manifest.json`、`contact-sheet.jpg`、`debug-components.png`、`debug-alpha-source.png`。

8. 使用拆了么 CLI 内置图标库检索和渲染扁平 ICON。

   ```bash
   clm icons find "<语义关键词>" --style outline --json
   clm icons render "<图标名>" \
     --style outline \
     --color <hex颜色> \
     --format svg \
     --output "<workspace>/assets/icons/<name>.svg" \
     --json
   ```

   多个图标可使用：

   ```bash
   node "<skill-dir>/scripts/render_decklens_icons.mjs" \
     --manifest "<workspace>/layout/icons-manifest.json"
   ```

9. 合成最终 PPTX。图层顺序必须是：

   ```text
   背景 < 承载物 < 前景元素 < ICON < 文字
   ```

10. 做一次不重新生图的显示检查，只修正合成问题。

## 质量规则

以下规则是执行约束，不做额外质疑或自动改写：

1. 图片必须通过 Image2 生图的方式生成；如果无法使用，停止执行。
2. 每个图片必须让不同的 subagent 生图，严禁单个 subagent 生成多张图片。
3. 下发 subagent 任务前必须规划好每个 subagent 的任务，禁止把拆分思考任务下发给 subagent。
4. 插图、LOGO 等元素依旧通过生图实现；扁平纯色 ICON 通过拆了么 CLI 渲染。
5. 如果内容中不包含承载物，不强求绘制。
6. 纯色、简单渐变或不适合生成图片的背景可用 PPT 矢量背景。
7. 流程图、图表（不包含柱状图和条形图）、小到看不清内容的流程图、表格、3D 图表等都视为前景元素图片。
8. 矢量绘制仅绘制基础矩形、圆形等基础形状；其他元素都应包含在生成图片中。
9. 图片不得拉伸，必须保持原图比例。
10. 前景元素必须在 `h*v` 网格中生成，每个元素在对应区域内生成。
11. 前景元素优先在一张图内生成，元素大于 16 个时使用两张图。
12. 文字必须在最上层。
13. 最终 PPT 必须复用 CLI text-only 输出中的 `text` / `px` / `emu` / `fontFamily` / `fontSize` / `bold` / `color` / `run` 等样式字段；字体效果差异太大导致还原度不高时可调整。
14. 文字覆盖后必须检查是否有一部分文字应当居中但没有居中，并修正居中。
15. ICON 不得被拉伸，必须保持 1:1 比例。
16. 不使用 emoji 或普通字符替代图标。

## 输出结构

每个任务使用独立 workspace：

```text
workspace/
  source/
  layout/
    text-shapes.json
    foreground-grid-plan.json
    icons-manifest.json
  assets/
    background-image2.png
    foreground-grid-image2.png
    foreground/
    icons/
  ppt/
    text-only.pptx
    final.pptx
  report/
    timing.json
    qa-notes.md
```

多图任务每张图独立走完整流程，最后再合并为一个 PPTX；页面之间不共享不该共享的图标风格、拆分结果或布局判断。

## 失败和降级

停止执行：

- 无法访问 Image2 生图能力。
- 无法获得本地输入文件。
- `clm convert --text-only` 不可用。
- 必需辅助脚本缺失。
- 前景生图无法按网格输出。

可以继续：

- 没有检测到扁平 ICON。
- 图标库找不到合适图标，改为前景图片元素。
- 没有承载物，跳过承载物矢量绘制。
- 背景适合纯色矢量，跳过背景生图。

不允许：

- 回退到旧程序分层作为主流程。
- 用 emoji 或字符替代 ICON。
- 用视觉记忆手写文字层。
- 单个 subagent 生成多张图片。
- 生图失败后用旧原图直接裁切交付。

## 验收

完成前必须检查：

- 文字在最上层。
- 图片没有拉伸。
- ICON 没有被字符或 emoji 替代。
- 扁平 ICON 没有明显遗漏。
- 复杂插图、流程图、表格、3D 图保持图片化。
- 基础承载物可用矢量绘制。
- 图层顺序正确。
- 页面没有明显错误重叠。
- 输出包含耗时汇总。
