' Membuka Kontools tanpa jendela hitam (cadangan jika ikon Desktop terhapus)
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = dir
If Not fso.FileExists(dir & "\.venv\Scripts\pythonw.exe") Then
  MsgBox "Aplikasi belum dipasang. Klik 2x file 'PASANG (klik 2x).bat' dulu.", 48, "Kontools"
Else
  sh.Run """" & dir & "\.venv\Scripts\pythonw.exe"" -m app", 0, False
End If
