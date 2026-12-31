; OMNI CLI NSIS 安装器
; 由 scripts/make-installer.ps1 调用，需通过 /D 传入 VERSION / OUTFILE / BUILD_DIR / SCRIPT_DIR。
;
; 安装形态与 scripts/cli-install/install.ps1 一致：
;   %LOCALAPPDATA%\Programs\OMNI CLI\bin\omni.exe   + 用户 PATH
; 只安装 CLI；后端不随安装器分发，由用户用 `omni backend install <zip>` 单独安装。
; 另带：应用与功能里的卸载入口、静默安装/卸载（/S）。

Unicode true

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinMessages.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!ifndef OUTFILE
  !define OUTFILE "OMNI-CLI-setup.exe"
!endif
!ifndef BUILD_DIR
  !define BUILD_DIR "."
!endif
!ifndef SCRIPT_DIR
  !define SCRIPT_DIR "."
!endif
!ifndef ICON_FILE
  !define ICON_FILE "${SCRIPT_DIR}\..\assets\images\icon.ico"
!endif

; 安装器 / 卸载器图标（assets/images/icon.ico，由 icon.png 生成多尺寸）
Icon "${ICON_FILE}"
!define MUI_ICON "${ICON_FILE}"
!define MUI_UNICON "${ICON_FILE}"

!define CLI_BIN "$INSTDIR\bin"
!define REG_APP "Software\OMNI\CLI"
!define REG_UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\OMNI CLI"
!define HELPER "$INSTDIR\omni-path.ps1"
!define POWERSHELL "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"

Name "OMNI CLI ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\OMNI CLI"
InstallDirRegKey HKCU "${REG_APP}" "InstallDir"
RequestExecutionLevel user
; 安装器/卸载器的版本资源：任务管理器、文件属性里显示产品名而不是脚本文件名。
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "OMNI CLI"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "FileDescription" "OMNI CLI 安装程序"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Copyright (c) 2026 LuckkMaker"
VIAddVersionKey /LANG=1033 "CompanyName" "LuckkMaker"
; backend bundle 本身已经是 deflate 压缩数据，LZMA 收益很小但安装时解压更慢；
; 改用 zlib 让安装阶段解压明显更快（安装器体积约增加 5%）。
SetCompressor /SOLID zlib
BrandingText "OMNI CLI ${VERSION}"
; 应用包用 NSIS 内置 File 直接写入安装目录，本身没有临时解压再复制；
; 状态行只显示下面的阶段提示，不再展开 NSIS 的细节列表。
ShowInstDetails nevershow

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_NOAUTOCLOSE

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${SCRIPT_DIR}\..\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

Section "OMNI CLI" SecMain
  SectionIn RO

  ${IfNot} ${Silent}
    SetDetailsPrint textonly
    DetailPrint "正在复制 OMNI CLI 程序文件…"
    SetDetailsPrint none
  ${EndIf}

  SetOutPath "${CLI_BIN}"
  File "${BUILD_DIR}\omni.exe"

  SetOutPath "$INSTDIR"
  File /oname=omni-path.ps1 "${SCRIPT_DIR}\installer-path.ps1"
  File /oname=omni-shell.ps1 "${SCRIPT_DIR}\omni-shell.ps1"
  File /oname=README.md "${SCRIPT_DIR}\..\README.md"
  File /oname=LICENSE "${SCRIPT_DIR}\..\LICENSE"

  ; 开始菜单里的「OMNI CLI Shell」：打开已配置好 omni 的终端（类似 ESP-IDF Command Prompt）。
  ; 打开后显示 CLI 路径与 backend 状态，提示 `omni --help` 查看帮助。
  ${IfNot} ${Silent}
    SetDetailsPrint textonly
    DetailPrint "正在创建开始菜单快捷方式…"
    SetDetailsPrint none
  ${EndIf}
  CreateDirectory "$SMPROGRAMS\OMNI CLI"
  CreateShortCut "$SMPROGRAMS\OMNI CLI\OMNI CLI Shell.lnk" "${POWERSHELL}" \
    '-NoLogo -NoExit -ExecutionPolicy Bypass -File "$INSTDIR\omni-shell.ps1"' \
    "${CLI_BIN}\omni.exe" 0 SW_SHOWNORMAL "" "OMNI CLI 命令行终端"

  ${IfNot} ${Silent}
    SetDetailsPrint textonly
    DetailPrint "正在写入卸载程序…"
    SetDetailsPrint none
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; 用户 PATH：交给随包 PowerShell 助手做幂等增删（避免 NSIS 字符串处理的长脚本）
  ${IfNot} ${Silent}
    SetDetailsPrint textonly
    DetailPrint "正在配置用户 PATH…"
    SetDetailsPrint none
  ${EndIf}
  nsExec::ExecToStack '"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "${HELPER}" add "${CLI_BIN}"'
  Pop $0
  ${If} $0 != "0"
    DetailPrint "警告：写入用户 PATH 失败（$0），可手动把 ${CLI_BIN} 加入 PATH。"
    ${IfNot} ${Silent}
      MessageBox MB_OK|MB_ICONEXCLAMATION "警告：写入用户 PATH 失败（$0）。$\r$\n可手动把 ${CLI_BIN} 加入 PATH。"
    ${EndIf}
  ${Else}
    SendMessage ${HWND_BROADCAST} ${WM_SETTINGCHANGE} 0 "STR:Environment" /TIMEOUT=5000
  ${EndIf}

  ${IfNot} ${Silent}
    SetDetailsPrint textonly
    DetailPrint "正在写入卸载信息…"
    SetDetailsPrint none
  ${EndIf}

  WriteRegStr HKCU "${REG_APP}" "InstallDir" "$INSTDIR"

  WriteRegStr HKCU "${REG_UNINST}" "DisplayName" "OMNI CLI"
  WriteRegStr HKCU "${REG_UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${REG_UNINST}" "Publisher" "LuckkMaker"
  WriteRegStr HKCU "${REG_UNINST}" "DisplayIcon" "${CLI_BIN}\omni.exe"
  WriteRegStr HKCU "${REG_UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REG_UNINST}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${REG_UNINST}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${REG_UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${REG_UNINST}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  ; 先移除 PATH（助手还在），再删文件。CLI 管理的 backend store 不在这里删除。
  nsExec::ExecToStack '"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "${HELPER}" remove "${CLI_BIN}"'
  Pop $0
  ${If} $0 == "0"
    SendMessage ${HWND_BROADCAST} ${WM_SETTINGCHANGE} 0 "STR:Environment" /TIMEOUT=5000
  ${EndIf}

  Delete "$SMPROGRAMS\OMNI CLI\OMNI CLI Shell.lnk"
  RMDir "$SMPROGRAMS\OMNI CLI"

  Delete "${CLI_BIN}\omni.exe"
  Delete "$INSTDIR\omni-path.ps1"
  Delete "$INSTDIR\omni-shell.ps1"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "${CLI_BIN}"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "${REG_UNINST}"
  DeleteRegKey HKCU "${REG_APP}"
SectionEnd
