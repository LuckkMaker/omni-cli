<!-- 发布模板：{{VERSION}} 由 python/scripts/cli-release.ps1 在打包时替换。 -->
# OMNI CLI {{VERSION}}（Windows x64 · portable）

这是 OMNI CLI 的独立便携版，不包含 Electron 应用和调试后端。

## 内容

```text
omni.exe           OMNI CLI 可执行文件（单文件，无需安装 Python）
README.md          本文档
LICENSE            MIT 许可证
install.ps1        安装到用户目录并加入 PATH
uninstall.ps1      卸载
SHA256SUMS.txt     文件校验和
```

## 安装

在解压目录中执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

默认安装到：

```text
%LOCALAPPDATA%\Programs\OMNI CLI\bin
```

并把该目录加入**当前用户**的 PATH，不需要管理员权限。安装后新开一个终端：

```powershell
omni --version
omni build -b stm32f407ig --project-dir examples\basic\template --configure-only
```

### 自定义目录 / 不修改 PATH

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 `
  -InstallDir "D:\tools\omni-cli" -NoPath
```

### 卸载

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```

## 能做什么

**完全独立（不需要 OMNI Link 应用/后端）**：

```powershell
omni build -b stm32f407ig --project-dir examples\basic\template --configure-only
omni build -b stm32f407ig --project-dir examples\basic\template -t export
omni build -b stm32f407ig --project-dir examples\basic\template -t menuconfig
```

配置、`omni_config.h` 与 devicetree 生成物由 `omni build` 的 CMake configure 生成；
Keil/cbuild 导出走 `-t export`。旧 `omni config generate|bsp|menuconfig|sync-keil`
已移除，调用会提示迁移目标并返回退出码 2。

**需要 OMNI Link 后端**：

```powershell
omni probe list
omni flash program .\app.hex
omni rtt read --follow
omni debug ...
```

portable 包不带后端。可以连接正在运行的 OMNI Link 应用后端；或者设置
`OMNI_BACKEND_DIR` / `OMNI_BACKEND_SERVER` 指向已有的后端目录。

## `menuconfig` 说明

`omni build ... -t menuconfig` 触发 omni-embedded 的 CMake `menuconfig` target；交互界面
使用该仓随附的 `kconfiglib`/`menuconfig`，由 CMake 所用的 Python 运行。
Windows 上需要给该 Python 安装 `windows-curses`。改动会写回 `prj.conf` 或
`boards/<board>/board.conf` 的受管块，随后 CLI 重新 configure。
该命令需要交互式终端，不支持 `--json`/`--quiet`，CI 请直接修改配置片段。

Keil/cbuild 构建钩子应使用 `omni build ... -t export` 刷新导出物；旧
`omni_config.py ... config --sync-keil` 启动器路径已随 `omni config` 一起移除。

## 校验

```powershell
Get-FileHash .\omni.exe -Algorithm SHA256
```

与 `SHA256SUMS.txt` 对比。

## 版本

- CLI: {{VERSION}}
- 最低要求: Windows 10 x64
- 平台: win64
