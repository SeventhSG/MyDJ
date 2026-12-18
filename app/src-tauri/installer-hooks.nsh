; The installer sets up the AI engine itself: a private Python 3.12 and the engine's locked
; libraries go into $INSTDIR, so MyDJ opens ready to play. If this step fails (no internet during
; the install), MyDJ finishes it on its first start instead.

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Setting up the AI engine: downloading Python and its libraries (a few minutes)..."
  System::Call 'Kernel32::SetEnvironmentVariable(t "UV_PYTHON_INSTALL_DIR", t "$INSTDIR\python")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "UV_PYTHON_PREFERENCE", t "only-managed")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "UV_CACHE_DIR", t "$INSTDIR\uv-cache")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "UV_LINK_MODE", t "copy")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "UV_NO_PROGRESS", t "1")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "VIRTUAL_ENV", i 0)i'
  SetOutPath "$INSTDIR\engine"
  Delete "$INSTDIR\engine\.installed"
  nsExec::ExecToLog '"$INSTDIR\engine\uv.exe" sync --frozen --no-dev --no-install-project --color never'
  Pop $0
  StrCmp $0 "0" 0 mydj_engine_failed
  IfFileExists "$INSTDIR\engine\.venv\Scripts\python.exe" 0 mydj_engine_failed
  FileOpen $1 "$INSTDIR\engine\.installed" w
  FileWrite $1 "${VERSION}"
  FileClose $1
  RMDir /r "$INSTDIR\uv-cache"
  DetailPrint "The AI engine is set up."
  Goto mydj_engine_done
  mydj_engine_failed:
  DetailPrint "The AI engine could not be set up now (code $0). MyDJ will finish it when it opens."
  mydj_engine_done:
  SetOutPath "$INSTDIR"
!macroend
