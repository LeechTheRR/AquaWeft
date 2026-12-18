<p align="center"><img src="brand/AquaWeft-Editable.png" width="440" alt="AquaWeft"></p>

# AquaWeft · 水织

**Particle and mesh sequences to rendered liquid surfaces in Blender.**

AquaWeft 是一款 Blender 流体后处理插件。导入粒子与网格序列后，可以拖动时间轴查看运动，使用几何节点重建液面，在独立摄影棚中渲染。无需额外安装 Python 包。

[**下载插件 ZIP**](https://github.com/LeechTheRR/AquaWeft/releases/download/v1.1.0/AquaWeft-1.1.0.zip)　·　[**下载「溃坝冲击」示例**](https://github.com/LeechTheRR/AquaWeft/releases/download/demo-3/AquaWeft-Demo.zip)　·　[6 秒预览 MP4](https://github.com/LeechTheRR/AquaWeft/releases/download/demo-3/Dam-Break.mp4)　·　[**中文指南**](使用指南.md)　·　[Releases](https://github.com/LeechTheRR/AquaWeft/releases)

![溃坝水流冲上右壁，形成向左回卷的水幕。AquaWeft 与 Cycles 第 88 帧实渲](AquaWeft_Cycles.png)

**溃坝冲击 · Dam Break**　左侧水柱在重力下坍塌，绕开金色方柱，撞上右壁后回卷。AquaWeft 逐帧重建 WanPhys 求解器导出的 52,020 个粒子。144 帧按 120 Hz 采集，以 24 fps 慢放。

早期示例仍可下载　[金珠涟漪](https://github.com/LeechTheRR/AquaWeft/releases/download/demo-2/AquaWeft-Demo.zip)　·　[旧版双水滴示例](https://github.com/LeechTheRR/AquaWeft/releases/download/v1.1.0/AquaWeft-Demo.zip)

## 从空工程开始

1. 下载 `AquaWeft-1.1.0.zip`，保持压缩状态。GitHub 的 **Code → Download ZIP** 提供整个源码仓库，不能直接当作插件安装。
2. 在 Blender 的 **编辑 → 偏好设置 → 插件** 中选择 **安装** 或右上角的 **从磁盘安装**，选择插件 ZIP 并启用 AquaWeft。
3. 在 3D 视图按 **N**，进入 **AquaWeft**，勾选 **导入后直接创建摄影棚**。选择清单、序列中的一帧或目录。
4. 拖动时间轴，按 **F12** 渲染。新摄影棚默认使用 50 mm 透视相机、1920 × 1080、Cycles GPU 计算。没有可用显卡时回退到 CPU。

**试用示例**　完整解压 `AquaWeft-Demo.zip`，保留 `data` 目录。Blender 2.93 打开 `AquaWeft_293.blend`，3.0 及以上打开 `AquaWeft_Demo.blend`。在场景 **02 · 溃坝冲击** 按 **F12** 渲染第 88 帧，切换到 **01 · 粒子与挡水柱** 查看原始粒子。若从空工程导入 `Demo/data/manifest.json`，请同时勾选 **包含同组网格**。定制镜头、材质和灯光保存在工程中。

## 功能与兼容性

| 环节 | 功能 |
| --- | --- |
| 导入 | PLY、OBJ、NPY、NPZ、带时间信息的 JSON 清单。支持同步网格、粒子属性和速度 |
| 重建 | 表面、轻预览、粒子三种模式。可调体素、影响半径和平滑次数，支持提取单帧网格 |
| 材质 | 浅蓝水、清水、深海水、琥珀蜂蜜、牛奶、金色油液、液态银 |
| 渲染 | 独立灯光与镜头、按动画范围取景、逐帧检查缓存后输出序列 |

插件使用 Blender 传统插件格式，最低版本为 **2.93**。2.93 使用旧版点实例和体积节点。3.x 及以上使用实例化节点。若 Blender 同时提供所需的 SDF 节点，自动模式优先使用有符号距离场。其他情况使用体积密度法。不同版本的几何节点和色彩管理会影响最终画面。

### 兼容测试

| 平台 | 版本 | 检查范围 |
| --- | --- | --- |
| Windows x64 | 2.93.18、3.0.1、3.5.1、3.6.23、4.0.0、4.5.18、5.2.1（bpy）、5.3.1 | 已验证插件安装、回放、重建、材质和短动画渲染 |
| Linux x64 | 2.93、3.0–3.6、4.0–4.5、5.0–5.3 | [逐版本运行结果](https://github.com/LeechTheRR/AquaWeft/actions/workflows/blender.yml) · 合成粒子与网格、重建、相机、材质、设备选择和 CPU 渲染 |
| macOS | 未实测 | 包含 Metal 设备选择逻辑 |

新版示例已在 Windows 的 Blender 2.93.18、3.0.1、3.5.1、4.0.0 和 5.2.1（bpy）中通过解压重开、轨迹核对、表面重建与试渲。

跨大版本迁移工程时建议保留原始缓存，在目标版本中重新导入。自动测试使用小尺寸画面检查渲染功能，实际性能取决于粒子数、体素尺寸和设备。

## Quick start

Install the **add-on ZIP** from Releases in **Preferences → Add-ons → Install / Install from Disk**. Enable AquaWeft. In the 3D Viewport press **N → AquaWeft**. The panel is in Chinese. Select **导入后直接创建摄影棚** to create a studio on import, then choose **清单 / 文件** for a manifest or sequence frame. Press **F12** to render.

Extract the demo separately and keep its `data` directory beside the projects. Use `AquaWeft_293.blend` with Blender 2.93 and `AquaWeft_Demo.blend` with Blender 3.0 or newer. In **Dam Break**, a water column collapses, splits around a stationary block and surges back from the far wall. Open scene 02 at frame 88 for the studio shot or switch to scene 01 to inspect the particles. The 144 solver samples play at one fifth speed. [Watch the Cycles preview (MP4)](https://github.com/LeechTheRR/AquaWeft/releases/download/demo-3/Dam-Break.mp4).

## Build and test

Run these commands from the repository root. Building the add-on only requires Python 3.9 or later. The standalone reader tests require NumPy. The Blender test creates synthetic caches, reconstructs the surface, checks the materials and renders a small frame on the CPU.

```sh
python scripts/package.py
python tests/test_formats.py
python tests/test_sources.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python tests/smoke.py
```

[Blender compatibility](https://github.com/LeechTheRR/AquaWeft/actions/workflows/blender.yml) is a manually triggered Linux test matrix with SHA-256 checks for each Blender download.
