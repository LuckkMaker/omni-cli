; OMNI CLI NSIS 安装器
; 由 scripts/make-installer.ps1 调用，需通过 /D 传入 VERSION / OUTFILE / BUILD_DIR / SCRIPT_DIR。
;
; 安装形态与 scripts/cli-install/install.ps1 一致：
;   %LOCALAPPDATA%\Programs\OMNI CLI\bin\omni.exe   + 用户 PATH
; 可选：安装 link / esp / bus / motor backend bundle 到共享 store（OMNI_BACKEND_HOME）。
; 另带：应用与功能里的卸载入口、静默安装/卸载（/S；静默默认仅装 CLI，加 /WITH_BACKENDS 装全部后端）。

Unicode true

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinMessages.nsh"
!include "nsDialogs.nsh"
!include "FileFunc.nsh"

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
SetCompressor /SOLID lzma
SetCompressorDictSize 32
BrandingText "OMNI CLI ${VERSION}"

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_NOAUTOCLOSE

Var BackendHome
Var BackendHomeEdit
Var BackendEnvSet

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${SCRIPT_DIR}\..\LICENSE"
!ifdef HAS_BACKENDS
  !insertmacro MUI_PAGE_COMPONENTS
!endif
!insertmacro MUI_PAGE_DIRECTORY
!ifdef HAS_BACKENDS
  Page custom BackendPageCreate BackendPageLeave
!endif
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

Section "OMNI CLI" SecMain
  SectionIn RO

  SetOutPath "${CLI_BIN}"
  File "${BUILD_DIR}\omni.exe"

  SetOutPath "$INSTDIR"
  File /oname=omni-path.ps1 "${SCRIPT_DIR}\installer-path.ps1"
  File /oname=omni-shell.ps1 "${SCRIPT_DIR}\omni-shell.ps1"
  File /oname=README.md "${SCRIPT_DIR}\..\README.md"
  File /oname=LICENSE "${SCRIPT_DIR}\..\LICENSE"

  ; 开始菜单里的「OMNI CLI Shell」：打开已配置好 omni 的终端（类似 ESP-IDF Command Prompt）。
  ; 打开后显示 CLI 路径与 backend 状态，提示 `omni --help` 查看帮助。
  CreateDirectory "$SMPROGRAMS\OMNI CLI"
  CreateShortCut "$SMPROGRAMS\OMNI CLI\OMNI CLI Shell.lnk" "${POWERSHELL}" \
    '-NoLogo -NoExit -ExecutionPolicy Bypass -File "$INSTDIR\omni-shell.ps1"' \
    "${CLI_BIN}\omni.exe" 0 SW_SHOWNORMAL "" "OMNI CLI 命令行终端"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; 用户 PATH：交给随包 PowerShell 助手做幂等增删（避免 NSIS 字符串处理的长脚本）
  nsExec::ExecToStack '"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "${HELPER}" add "${CLI_BIN}"'
  Pop $0
  ${If} $0 != "0"
    DetailPrint "警告：写入用户 PATH 失败（$0），可手动把 ${CLI_BIN} 加入 PATH。"
  ${Else}
    SendMessage ${HWND_BROADCAST} ${WM_SETTINGCHANGE} 0 "STR:Environment" /TIMEOUT=5000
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

!macro InstallBackend SERVICE LABEL
  DetailPrint "正在安装 ${LABEL} backend..."
  System::Call 'Kernel32::SetEnvironmentVariable(t "OMNI_BACKEND_HOME", t "$BackendHome")i'
  nsExec::ExecToStack '"${CLI_BIN}\omni.exe" backend install "$PLUGINSDIR\omni-${SERVICE}-backend.zip"'
  Pop $0
  Pop $1
  ${If} $0 != 0
    MessageBox MB_OK|MB_ICONSTOP "安装 ${LABEL} backend 失败（退出码 $0）。$\r$\n$1" /SD IDOK
    Abort
  ${EndIf}
  ${If} $BackendEnvSet != 1
    WriteRegStr HKCU "Environment" "OMNI_BACKEND_HOME" "$BackendHome"
    SendMessage ${HWND_BROADCAST} ${WM_SETTINGCHANGE} 0 "STR:Environment" /TIMEOUT=5000
    StrCpy $BackendEnvSet 1
  ${EndIf}
!macroend

!ifdef BACKEND_LINK_FILE
Section "Link backend (${BACKEND_LINK_VERSION})" SecLink
  SetOutPath "$PLUGINSDIR"
  File /oname=$PLUGINSDIR\omni-link-backend.zip "${BACKEND_DIR}\${BACKEND_LINK_FILE}"
  !insertmacro InstallBackend link "Link"
SectionEnd
!endif

!ifdef BACKEND_ESP_FILE
Section "ESP backend (${BACKEND_ESP_VERSION})" SecEsp
  SetOutPath "$PLUGINSDIR"
  File /oname=$PLUGINSDIR\omni-esp-backend.zip "${BACKEND_DIR}\${BACKEND_ESP_FILE}"
  !insertmacro InstallBackend esp "ESP"
SectionEnd
!endif

!ifdef BACKEND_BUS_FILE
Section "Bus backend (${BACKEND_BUS_VERSION})" SecBus
  SetOutPath "$PLUGINSDIR"
  File /oname=$PLUGINSDIR\omni-bus-backend.zip "${BACKEND_DIR}\${BACKEND_BUS_FILE}"
  !insertmacro InstallBackend bus "Bus"
SectionEnd
!endif

!ifdef BACKEND_MOTOR_FILE
Section "Motor backend (${BACKEND_MOTOR_VERSION})" SecMotor
  SetOutPath "$PLUGINSDIR"
  File /oname=$PLUGINSDIR\omni-motor-backend.zip "${BACKEND_DIR}\${BACKEND_MOTOR_FILE}"
  !insertmacro InstallBackend motor "Motor"
SectionEnd
!endif

Section "Uninstall"
  ; 先移除 PATH（助手还在），再删文件。共享 backend store 不在这里删除。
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

!ifdef HAS_BACKENDS
Function BackendPageCreate
  !insertmacro MUI_HEADER_TEXT "Backend 安装位置" "选择 OMNI CLI 与桌面应用共用的 backend store 根目录。"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 28u "选中的 backend 将安装到：$\r$\n<目录>\<服务>\<版本>，供 OMNI CLI / Link / Bus / Motor 共用。"
  Pop $1
  ${NSD_CreateText} 0 34u 100% 14u "$BackendHome"
  Pop $BackendHomeEdit
  ${NSD_CreateButton} 0 54u 80u 16u "恢复默认路径"
  Pop $2
  ${NSD_OnClick} $2 BackendDefaultClick
  ${NSD_CreateLabel} 0 78u 100% 18u "只有在组件页勾选至少一个 backend 时才会写入 OMNI_BACKEND_HOME。"
  Pop $3
  nsDialogs::Show
FunctionEnd

Function BackendDefaultClick
  ${NSD_SetText} $BackendHomeEdit "$LOCALAPPDATA\omni\bundles"
FunctionEnd

Function BackendPageLeave
  ${NSD_GetText} $BackendHomeEdit $BackendHome
  ${If} $BackendHome == ""
    MessageBox MB_OK|MB_ICONEXCLAMATION "请填写 backend 安装目录。"
    Abort
  ${EndIf}
FunctionEnd
!endif

Function .onInit
  InitPluginsDir
  StrCpy $BackendEnvSet 0
  ReadEnvStr $0 "OMNI_BACKEND_HOME"
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Environment" "OMNI_BACKEND_HOME"
  ${EndIf}
  ${If} $0 == ""
    StrCpy $0 "$LOCALAPPDATA\omni\bundles"
  ${EndIf}
  StrCpy $BackendHome $0

  !ifdef HAS_BACKENDS
  ${If} ${Silent}
    ${GetParameters} $R0
    ClearErrors
    ${GetOptions} $R0 "/WITH_BACKENDS" $R1
    ${If} ${Errors}
      !ifdef BACKEND_LINK_FILE
        SectionSetFlags ${SecLink} 0
      !endif
      !ifdef BACKEND_ESP_FILE
        SectionSetFlags ${SecEsp} 0
      !endif
      !ifdef BACKEND_BUS_FILE
        SectionSetFlags ${SecBus} 0
      !endif
      !ifdef BACKEND_MOTOR_FILE
        SectionSetFlags ${SecMotor} 0
      !endif
    ${EndIf}
  ${EndIf}
  !endif
FunctionEnd
