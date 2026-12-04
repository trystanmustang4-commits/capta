' Abre o Capta sem janela de console. Argumentos (ex.: --tray) são repassados.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
args = ""
For Each a In WScript.Arguments
  args = args & " " & a
Next
py = dir & "\python\pythonw.exe"
If Not CreateObject("Scripting.FileSystemObject").FileExists(py) Then py = dir & "\.venv\Scripts\pythonw.exe"
sh.Run """" & py & """ -m capta" & args, 0, False
