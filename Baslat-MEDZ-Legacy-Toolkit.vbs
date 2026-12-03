' MEDZ Legacy Toolkit - konsol penceresi acmayan baslatici.
' Depoyu nereye klonlarsan calisir: yol, bu dosyanin bulundugu klasorden gelir.
Option Explicit
Dim sh, fso, root, py, pyw, exe, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)

' venv pythonw -> venv python -> sistem Python sirasiyla denenir
pyw = root & "\.venv\Scripts\pythonw.exe"
py  = root & "\.venv\Scripts\python.exe"
If fso.FileExists(pyw) Then
  exe = pyw
ElseIf fso.FileExists(py) Then
  exe = py
Else
  MsgBox "Sanal ortam bulunamadi: " & root & "\.venv" & vbCrLf & _
         "Kurulum: python -m venv .venv && .venv\Scripts\pip install -r requirements.txt", _
         vbCritical, "MEDZ Legacy Toolkit"
  WScript.Quit 1
End If

sh.CurrentDirectory = root
cmd = """" & exe & """ """ & root & "\app\main.py"""
sh.Run cmd, 1, False
