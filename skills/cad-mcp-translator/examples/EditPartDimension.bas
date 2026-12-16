Attribute VB_Name = "EditPartDimension"
Option Explicit

' Edit these five inputs in the recipient's SOLIDWORKS VBA project.
Private Const SOURCE_PART As String = "C:\CAD\source\Bracket.SLDPRT"
Private Const DIMENSION_NAME As String = "D1@Sketch1"
Private Const TARGET_MM As Double = 12#
Private Const NATIVE_OUTPUT As String = "C:\CAD\job\Bracket-Revised.SLDPRT"
Private Const STEP_OUTPUT As String = "C:\CAD\job\Bracket-Revised.step"

' Numerical readback tolerance for this example. Set it for the job.
Private Const READBACK_TOLERANCE_MM As Double = 0.000001
Private Const MM_PER_METRE As Double = 1000#

Public Sub main()
    Dim app As SldWorks.SldWorks
    Dim fileSystem As Object
    Dim part As SldWorks.ModelDoc2
    Dim namedDimension As SldWorks.Dimension
    Dim sourcePath As String
    Dim nativePath As String
    Dim stepPath As String
    Dim scratchPath As String
    Dim stage As String
    Dim errors As Long
    Dim warnings As Long
    Dim setStatus As Long
    Dim rebuilt As Boolean
    Dim previousMm As Double
    Dim readbackMm As Double
    Dim stagedNative As String
    Dim stagedStep As String
    Dim persisted As SldWorks.ModelDoc2

    On Error GoTo Failed

    stage = "Check inputs"
    Set app = Application.SldWorks
    Set fileSystem = CreateObject("Scripting.FileSystemObject")
    sourcePath = LocalPath(fileSystem, SOURCE_PART)
    nativePath = LocalPath(fileSystem, NATIVE_OUTPUT)
    stepPath = LocalPath(fileSystem, STEP_OUTPUT)
    Require LCase$(fileSystem.GetExtensionName(sourcePath)) = "sldprt", "Source must be .SLDPRT."
    Require LCase$(fileSystem.GetExtensionName(nativePath)) = "sldprt", "Native output must be .SLDPRT."
    Require LCase$(fileSystem.GetExtensionName(stepPath)) = "step", "Exchange output must be .step."
    Require fileSystem.FileExists(sourcePath), "Source part file is missing."
    RequireFreshPath fileSystem, nativePath
    RequireFreshPath fileSystem, stepPath
    Require Len(Trim$(DIMENSION_NAME)) > 0, "Enter the SOLIDWORKS dimension name."
    Require TARGET_MM > 0#, "Enter a positive linear size in millimetres."

    Require READBACK_TOLERANCE_MM >= 0#, "Enter a nonnegative dimension tolerance."
    stagedNative = StagePath(fileSystem, nativePath)
    stagedStep = StagePath(fileSystem, stepPath)
    stage = "Copy source to the job folder"
    scratchPath = fileSystem.BuildPath(fileSystem.GetParentFolderName(nativePath), _
                                      "edit-" & fileSystem.GetTempName & ".SLDPRT")
    fileSystem.CopyFile sourcePath, scratchPath, False
    Debug.Print "Working copy: " & scratchPath

    stage = "Open and activate working copy"
    Set part = app.OpenDoc6(scratchPath, swDocPART, swOpenDocOptions_Silent, "", errors, warnings)
    Debug.Print "OpenDoc6 errors=" & errors & " warnings=" & warnings
    Require Not part Is Nothing And errors = 0, "SOLIDWORKS could not open the working copy."
    Require SamePath(part.GetPathName, scratchPath), "SOLIDWORKS opened a different part."
    Set part = ActivatePart(app, part.GetTitle, scratchPath)
    Require part.GetConfigurationCount = 1, "Use a part with one configuration."

    stage = "Identify driving linear dimension"
    Set namedDimension = part.Parameter(DIMENSION_NAME)
    Require Not namedDimension Is Nothing, "Dimension was not found."
    Require namedDimension.GetType = swDimensionParamTypeDoubleLinear, "Dimension is not a linear size."
    Require namedDimension.DrivenState = swDimensionDriving, "Dimension is not driving."
    Require Not namedDimension.ReadOnly, "Dimension is read-only."
    previousMm = ReadMillimetres(namedDimension)

    stage = "Set dimension"
    setStatus = namedDimension.SetSystemValue3(TARGET_MM / MM_PER_METRE, swSetValue_InThisConfiguration, Empty)
    Debug.Print "SetSystemValue3 status=" & setStatus
    Require setStatus = swSetValue_Successful, "SOLIDWORKS refused the dimension write."

    stage = "Rebuild and read back"
    rebuilt = part.ForceRebuild3(False)
    Debug.Print "ForceRebuild3 result=" & rebuilt
    Require rebuilt, "ForceRebuild3 returned False."
    Set namedDimension = part.Parameter(DIMENSION_NAME)
    Require Not namedDimension Is Nothing, "Dimension is missing after rebuild."
    readbackMm = ReadMillimetres(namedDimension)
    Debug.Print DIMENSION_NAME & ": previous=" & previousMm & " mm, target=" & TARGET_MM & _
                " mm, readback=" & readbackMm & " mm, tolerance=" & READBACK_TOLERANCE_MM & " mm"
    Require Abs(readbackMm - TARGET_MM) <= READBACK_TOLERANCE_MM, "Dimension readback is outside tolerance."

    stage = "Stage native copy and STEP export"
    SaveFresh part, fileSystem, stagedNative, swSaveAsOptions_Silent Or swSaveAsOptions_Copy
    Require SamePath(part.GetPathName, scratchPath), "Native copy changed the working path."
    Set part = ActivatePart(app, part.GetTitle, scratchPath)
    Debug.Print "SOLIDWORKS STEP application protocol setting=" & app.GetUserPreferenceIntegerValue(swStepAP)
    SaveFresh part, fileSystem, stagedStep, swSaveAsOptions_Silent
    Require SamePath(part.GetPathName, scratchPath), "STEP export changed the working path."

    stage = "Publish native revision"
    Name stagedNative As nativePath
    Debug.Print "Published native revision: " & nativePath
    stage = "Publish STEP"
    Name stagedStep As stepPath
    Debug.Print "Published STEP: " & stepPath

    stage = "Check persisted native dimension"
    Set persisted = app.GetOpenDocumentByName(nativePath)
    Require persisted Is Nothing, "Published revision already open."
    Set persisted = app.OpenDoc6(nativePath, swDocPART, swOpenDocOptions_Silent, "", errors, warnings)
    Debug.Print "Persisted OpenDoc6 errors=" & errors & " warnings=" & warnings
    Require Not persisted Is Nothing And errors = 0, "Could not reopen the published revision."
    Require SamePath(persisted.GetPathName, nativePath), "Reopened part path differs."
    Set namedDimension = persisted.Parameter(DIMENSION_NAME)
    Require Not namedDimension Is Nothing, "Saved dimension is missing."
    readbackMm = ReadMillimetres(namedDimension)
    Debug.Print "Persisted " & DIMENSION_NAME & "=" & readbackMm & " mm"
    Require Abs(readbackMm - TARGET_MM) <= READBACK_TOLERANCE_MM, "Saved dimension is outside tolerance."
    MsgBox "Native file: " & nativePath & vbCrLf & "STEP file: " & stepPath & vbCrLf & _
           "Saved dimension: " & readbackMm & " mm. Complete the independent STEP checks " & _
           "before closing the job documents. Working copy: " & scratchPath, _
           vbInformation, "SOLIDWORKS dimension edit"
    Exit Sub

Failed:
    Debug.Print "STOP at " & stage & ": " & Err.Number & " " & Err.Description
    MsgBox "Stopped at " & stage & "." & vbCrLf & Err.Description & vbCrLf & _
           "See the Immediate window for paths and status codes.", vbExclamation, "SOLIDWORKS dimension edit"
End Sub

Private Function LocalPath(ByVal fileSystem As Object, ByVal path As String) As String
    Require Mid$(path, 2, 2) = ":\", "Use an absolute drive-letter Windows path: " & path
    LocalPath = fileSystem.GetAbsolutePathName(path)
End Function

Private Function StagePath(ByVal fileSystem As Object, ByVal destination As String) As String
    Dim folder As Object
    Set folder = fileSystem.CreateFolder(fileSystem.BuildPath(fileSystem.GetParentFolderName(destination), _
                                         "edit-" & fileSystem.GetTempName))
    StagePath = fileSystem.BuildPath(folder.Path, fileSystem.GetFileName(destination))
    Debug.Print "Staging path: " & StagePath
End Function

Private Sub RequireFreshPath(ByVal fileSystem As Object, ByVal path As String)
    Require fileSystem.FolderExists(fileSystem.GetParentFolderName(path)), "Output folder is missing: " & path
    Require Not fileSystem.FileExists(path) And Not fileSystem.FolderExists(path), "Output path already exists: " & path
End Sub

Private Function ActivatePart(ByVal app As SldWorks.SldWorks, ByVal title As String, _
                              ByVal expectedPath As String) As SldWorks.ModelDoc2
    Dim status As Long
    Dim activated As SldWorks.ModelDoc2

    Set activated = app.ActivateDoc3(title, False, swDontRebuildActiveDoc, status)
    Debug.Print "ActivateDoc3 status=" & status
    Require Not activated Is Nothing, "SOLIDWORKS could not activate the part."
    Set activated = app.ActiveDoc
    Require Not activated Is Nothing, "SOLIDWORKS has no active document."
    Require SamePath(activated.GetPathName, expectedPath), "Active document has a different path."
    Set ActivatePart = activated
End Function

Private Function ReadMillimetres(ByVal dimension As SldWorks.Dimension) As Double
    Dim values As Variant

    values = dimension.GetSystemValue3(swThisConfiguration, Empty)
    Require IsArray(values), "SOLIDWORKS returned no configuration value."
    ReadMillimetres = CDbl(values(LBound(values))) * MM_PER_METRE
End Function

Private Sub SaveFresh(ByVal part As SldWorks.ModelDoc2, ByVal fileSystem As Object, _
                      ByVal path As String, ByVal options As Long)
    Dim errors As Long
    Dim warnings As Long
    Dim saved As Boolean

    RequireFreshPath fileSystem, path
    part.ClearSelection2 True
    saved = part.Extension.SaveAs3(path, swSaveAsCurrentVersion, options, _
                                  Nothing, Nothing, errors, warnings)
    Debug.Print "SaveAs3 " & path & " saved=" & saved & " errors=" & errors & " warnings=" & warnings
    Require saved And errors = 0, "SOLIDWORKS reported a write error: " & path
    Require fileSystem.FileExists(path), "SOLIDWORKS did not create: " & path
    Require fileSystem.GetFile(path).Size > 0, "SOLIDWORKS created an empty file: " & path
End Sub

Private Function SamePath(ByVal actual As String, ByVal expected As String) As Boolean
    SamePath = StrComp(actual, expected, vbTextCompare) = 0
End Function

Private Sub Require(ByVal condition As Boolean, ByVal message As String)
    If Not condition Then Err.Raise vbObjectError + 701, "EditPartDimension", message
End Sub
