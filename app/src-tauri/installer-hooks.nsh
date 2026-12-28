; The installer downloads nothing, so it finishes in seconds. MyDJ sets up its AI engine itself
; when it opens (src/setup.rs), with progress on screen, retries and resume.

!macro NSIS_HOOK_POSTINSTALL
  ; Installing again repairs the engine: the next start checks it.
  Delete "$INSTDIR\engine\.installed"
!macroend
