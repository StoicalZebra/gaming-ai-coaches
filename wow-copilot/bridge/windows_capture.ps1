param(
    [string]$Mode = "wow",
    [int]$Display = 1,
    [int]$MaxDim = 1600,
    [string]$OutPath = ""
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

Add-Type @"
using System;
using System.Runtime.InteropServices;

public struct RECT {
    public int Left;
    public int Top;
    public int Right;
    public int Bottom;
}

public static class WinCap {
    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("user32.dll")]
    public static extern bool IsIconic(IntPtr hWnd);
}
"@

[WinCap]::SetProcessDPIAware() | Out-Null

$x = 0
$y = 0
$w = 0
$h = 0
$targetLabel = "Main Display"
$fallback = $false

if ($Mode -eq "wow") {
    $wowProc = Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.MainWindowHandle -ne [IntPtr]::Zero -and (
            $_.ProcessName -match "^Wow(Classic|T|B)?$" -or
            ($_.MainWindowTitle -like "*World of Warcraft*" -and $_.ProcessName -notlike "*Battle.net*")
        )
    } | Select-Object -First 1

    if ($null -ne $wowProc -and -not [WinCap]::IsIconic($wowProc.MainWindowHandle)) {
        $rect = New-Object RECT
        if ([WinCap]::GetWindowRect($wowProc.MainWindowHandle, [ref]$rect)) {
            $rw = $rect.Right - $rect.Left
            $rh = $rect.Bottom - $rect.Top
            if ($rw -ge 300 -and $rh -ge 200) {
                $x = $rect.Left
                $y = $rect.Top
                $w = $rw
                $h = $rh
                $targetLabel = "World of Warcraft window (${w}x${h})"
            }
        }
    }

    if ($w -le 0) {
        $fallback = $true
        $targetLabel = "Main Display (WoW window not detected)"
    }
}

if ($w -le 0) {
    $screens = [System.Windows.Forms.Screen]::AllScreens
    $idx = [Math]::Max(0, [Math]::Min($Display - 1, $screens.Length - 1))
    $bounds = $screens[$idx].Bounds
    $x = $bounds.X
    $y = $bounds.Y
    $w = $bounds.Width
    $h = $bounds.Height
    if (-not $fallback) {
        $targetLabel = "Display $($idx + 1) (${w}x${h})"
    }
}

$bmp = New-Object System.Drawing.Bitmap($w, $h)
$gfx = [System.Drawing.Graphics]::FromImage($bmp)
$gfx.CopyFromScreen($x, $y, 0, 0, $bmp.Size, [System.Drawing.CopyPixelOperation]::SourceCopy)
$gfx.Dispose()

# Downscale if larger than MaxDim while keeping crisp aspect ratio
$finalBmp = $bmp
if ($w -gt $MaxDim -or $h -gt $MaxDim) {
    $scale = [Math]::Min($MaxDim / [double]$w, $MaxDim / [double]$h)
    $nw = [Math]::Max(1, [int][Math]::Round($w * $scale))
    $nh = [Math]::Max(1, [int][Math]::Round($h * $scale))
    $resized = New-Object System.Drawing.Bitmap($nw, $nh)
    $rg = [System.Drawing.Graphics]::FromImage($resized)
    $rg.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $rg.DrawImage($bmp, 0, 0, $nw, $nh)
    $rg.Dispose()
    $bmp.Dispose()
    $finalBmp = $resized
}

$jpegCodec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq "image/jpeg" } | Select-Object -First 1
$encParams = New-Object System.Drawing.Imaging.EncoderParameters(1)
$encParams.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::Quality, [long]86)
$finalBmp.Save($OutPath, $jpegCodec, $encParams)
$finalBmp.Dispose()

$result = @{
    ok = $true
    capturedTarget = $targetLabel
    fallback = $fallback
} | ConvertTo-Json -Compress
Write-Output $result
