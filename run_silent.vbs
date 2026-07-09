Option Explicit

Dim shell
Dim fso
Dim root
Dim batch

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

root = fso.GetParentFolderName(WScript.ScriptFullName)
batch = fso.BuildPath(root, "run.bat")

shell.CurrentDirectory = root
shell.Run """" & batch & """ --hidden", 0, False
