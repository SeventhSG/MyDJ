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
  ; An NVIDIA card gets the CUDA build of PyTorch for vocal separation (about 2.5 GB). If that
  ; fails, the CPU build from the lock stays and everything still works, only slower.
  nsExec::ExecToStack 'nvidia-smi -L'
  Pop $2
  Pop $3
  StrCmp $2 "0" 0 mydj_no_gpu
  DetailPrint "NVIDIA graphics card found: downloading the GPU build of PyTorch (about 2.5 GB)..."
  nsExec::ExecToLog '"$INSTDIR\engine\uv.exe" pip install --python "$INSTDIR\engine\.venv\Scripts\python.exe" "torch==2.14.1+cu126" --index-url https://download.pytorch.org/whl/cu126 --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match --color never'
  Pop $2
  StrCmp $2 "0" +2 0
  DetailPrint "The GPU build could not be installed; MyDJ uses the CPU instead."
  mydj_no_gpu:
  DetailPrint "Downloading the AI models (beat tracking, vocal separation, lyrics)..."
  System::Call 'Kernel32::SetEnvironmentVariable(t "PYTHONPATH", t "$INSTDIR\engine\src")i'
  System::Call 'Kernel32::SetEnvironmentVariable(t "PYTHONIOENCODING", t "utf-8")i'
  nsExec::ExecToLog '"$INSTDIR\engine\.venv\Scripts\python.exe" -m mydj.prefetch'
  Pop $2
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
