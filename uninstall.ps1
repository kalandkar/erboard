<#
.SYNOPSIS
  uninstall.ps1 - One-line uninstaller for ERBoard (Engineering Review Board) on Windows

.DESCRIPTION
  Uninstalls ERBoard global CLI tool and cleans up assets on Windows PowerShell 5.1 and PowerShell 7+.

.PARAMETER Purge
  Remove CLI binary AND permanently delete all data in ~/.erboard (credentials, config, reports).
  Alias: -All

.PARAMETER KeepData
  Remove CLI binary non-interactively, keeping ~/.erboard configuration and reports.
  Aliases: -Yes, -y

.PARAMETER Help
  Show usage instructions and exit.

.EXAMPLE
  irm https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.ps1 | iex

.EXAMPLE
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.ps1))) -Purge

.EXAMPLE
  .\uninstall.ps1 -KeepData
#>

[CmdletBinding()]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Uninstaller CLI prints formatted interactive console output directly to host')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingInvokeExpression', '', Justification = 'One-line uninstaller executes standard scriptblock without persistent state')]
param(
    [Alias('All')]
    [switch]$Purge,

    [Alias('Yes', 'y')]
    [switch]$KeepData,

    [switch]$Help,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RemainingArgs
)

$origErrorAction = $ErrorActionPreference
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$global:LASTEXITCODE = 0

# Determine execution context (file vs irm | iex / scriptblock)
$script:IsDirectFileExecution = (-not [string]::IsNullOrEmpty($PSCommandPath))

function Exit-Script {
    param([int]$ExitCode = 0)
    $global:LASTEXITCODE = $ExitCode
    if ($script:IsDirectFileExecution) {
        exit $ExitCode
    }
}

# Configuration
$script:RepoOwner = "kalandkar"
$script:PackageName = "erboard"

# Terminal ANSI color detection (ASCII-only fallback)
$script:SupportsAnsi = $false
try {
    if ((-not [Console]::IsOutputRedirected) -and (-not [Console]::IsErrorRedirected)) {
        $uiProp = $Host.UI.PSObject.Properties['SupportsVirtualTerminal']
        if ($null -ne $uiProp -and [bool]$uiProp.Value) {
            $script:SupportsAnsi = $true
        }
    }
} catch {
    $script:SupportsAnsi = $false
}

$ESC = [char]27
$script:ColorReset  = if ($script:SupportsAnsi) { "$ESC[0m" } else { "" }
$script:ColorBold   = if ($script:SupportsAnsi) { "$ESC[1m" } else { "" }
$script:ColorRed    = if ($script:SupportsAnsi) { "$ESC[31m" } else { "" }
$script:ColorGreen  = if ($script:SupportsAnsi) { "$ESC[32m" } else { "" }
$script:ColorYellow = if ($script:SupportsAnsi) { "$ESC[33m" } else { "" }
$script:ColorCyan   = if ($script:SupportsAnsi) { "$ESC[36m" } else { "" }

function Write-InfoMessage {
    param([string]$Message)
    Write-Host "$($script:ColorCyan)==>$($script:ColorReset) $Message"
}

function Write-OkMessage {
    param([string]$Message)
    Write-Host "$($script:ColorGreen)[OK]$($script:ColorReset) $Message"
}

function Write-WarnMessage {
    param([string]$Message)
    Write-Host "$($script:ColorYellow)[!]$($script:ColorReset)  $Message"
}

function Write-ErrorMessage {
    param([string]$Message)
    [Console]::Error.WriteLine("$($script:ColorRed)[x]$($script:ColorReset)  $Message")
}

function Show-UninstallHelp {
    Write-Host "Usage: .\uninstall.ps1 [OPTIONS]"
    Write-Host ""
    Write-Host "Uninstall ERBoard (Engineering Review Board) global CLI tool and clean up assets."
    Write-Host ""
    Write-Host "One-liner with switches:"
    Write-Host "  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/$script:RepoOwner/erboard/main/uninstall.ps1))) -Purge"
    Write-Host ""
    Write-Host "Options:"
    Write-Host "  -Purge, -All      Remove CLI binary AND permanently delete all data in ~/.erboard"
    Write-Host "  -KeepData, -y     Remove CLI binary non-interactively, keeping ~/.erboard data"
    Write-Host "  -Help             Show this help message and exit"
}

function Request-UserConfirmation {
    param([string]$Prompt)
    $reply = Read-Host "$Prompt [y/N]"
    return ($reply -match '^[yY]([eE][sS])?$')
}

try {
    if ($Help) {
        Show-UninstallHelp
        Exit-Script 0
        return
    }

    if ($RemainingArgs -and $RemainingArgs.Count -gt 0) {
        Write-ErrorMessage "Unknown option: $($RemainingArgs -join ' ')"
        Show-UninstallHelp
        Exit-Script 2
        return
    }

    # 1. Banner & OS check
    Write-Host ""
    Write-Host "$($script:ColorBold)$($script:ColorCyan)============================================================$($script:ColorReset)"
    Write-Host "$($script:ColorBold)$($script:ColorCyan)  ERBoard (Engineering Review Board) Windows Global Uninstaller$($script:ColorReset)"
    Write-Host "$($script:ColorBold)$($script:ColorCyan)============================================================$($script:ColorReset)"
    Write-Host ""

    $runningOnWindows = $false
    if ($env:ERB_TEST_FORCE_WINDOWS -eq "1") {
        $runningOnWindows = $true
    } elseif ($null -ne (Get-Variable -Name 'IsWindows' -ErrorAction SilentlyContinue)) {
        $runningOnWindows = [bool]$IsWindows
    } else {
        $runningOnWindows = ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT)
    }

    if (-not $runningOnWindows) {
        Write-WarnMessage "Native Windows detected: False."
        Write-InfoMessage "This PowerShell script is designed for Windows."
        Write-InfoMessage "Please use uninstall.sh for Linux and macOS:"
        Write-Host "  curl -fsSL https://raw.githubusercontent.com/$script:RepoOwner/erboard/main/uninstall.sh | bash"
        Write-Host ""
        Exit-Script 0
        return
    }

    $uninstalledAny = $false
    $userProfile = if ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath('UserProfile') }
    $localAppData = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $userProfile "AppData\Local" }
    $erbHome = if ($env:ERB_HOME) { Join-Path $env:ERB_HOME ".erboard" } else { Join-Path $userProfile ".erboard" }

    # 1. Shell autocomplete cleanup
    $prevPwshProfileEnv = $env:ERB_PWSH_PROFILE
    $hostProfile = $null
    if (Get-Variable -Name 'PROFILE' -ErrorAction SilentlyContinue) {
        if ($null -ne $PROFILE -and $null -ne $PROFILE.PSObject.Properties['CurrentUserCurrentHost']) {
            $hostProfile = [string]$PROFILE.CurrentUserCurrentHost
        } elseif ($PROFILE -is [string]) {
            $hostProfile = $PROFILE
        }
    }
    try {
        if (-not [string]::IsNullOrWhiteSpace($hostProfile) -and [string]::IsNullOrWhiteSpace($prevPwshProfileEnv)) {
            $env:ERB_PWSH_PROFILE = $hostProfile
        }
        if ($null -ne (Get-Command erboard -ErrorAction SilentlyContinue)) {
            try {
                & erboard completion uninstall 2>$null | Out-Null
            } catch {
                Write-Verbose "Completion uninstall ignored error: $($_.Exception.Message)"
            }
        }
    } finally {
        if ($null -eq $prevPwshProfileEnv) {
            Remove-Item Env:ERB_PWSH_PROFILE -ErrorAction SilentlyContinue
        } else {
            $env:ERB_PWSH_PROFILE = $prevPwshProfileEnv
        }
    }

    $completionsDir = Join-Path $erbHome "completions"
    if (Test-Path -LiteralPath $completionsDir) {
        Remove-Item -LiteralPath $completionsDir -Recurse -Force -ErrorAction SilentlyContinue
    }

    function Remove-ERBoardProfileHook {
        [CmdletBinding(SupportsShouldProcess = $true)]
        param(
            [string]$FilePath,
            [string]$Mode
        )
        if ([string]::IsNullOrWhiteSpace($FilePath) -or (-not (Test-Path -LiteralPath $FilePath))) {
            return
        }
        if (-not $PSCmdlet.ShouldProcess($FilePath, "Remove ERBoard autocomplete hook")) {
            return
        }
        $bakPath = "$FilePath.bak"
        try {
            Copy-Item -LiteralPath $FilePath -Destination $bakPath -Force -ErrorAction Stop
            $lines = Get-Content -LiteralPath $FilePath -ErrorAction Stop
            $newLines = [System.Collections.Generic.List[string]]::new()
            $skip = $false
            $modified = $false
            foreach ($line in $lines) {
                if ($line -match '#\s*ERBOARD\s+CLI\s+Autocomplete') {
                    $skip = $true
                    $modified = $true
                    continue
                }
                if ($skip) {
                    if ($Mode -eq 'powershell') {
                        if (
                            $line -match '\$_erboardBase' -or
                            $line -match '\$_erboardComp' -or
                            $line -match 'Remove-Variable\s+-Name\s+.*_erboard(?:Base|Comp)' -or
                            $line -match 'erboard\.ps1'
                        ) {
                            $modified = $true
                            continue
                        }
                    } else {
                        if ($line -match '\.erboard/completions/erboard\.' -or $line -match '^\s*source\s+') {
                            $skip = $false
                            $modified = $true
                            continue
                        }
                    }
                    $skip = $false
                }
                if ($Mode -eq 'powershell') {
                    if (
                        $line -match '\.erboard[/\\]completions[/\\]erboard\.ps1' -or
                        $line -match '\$_erboardBase' -or
                        $line -match '\$_erboardComp' -or
                        $line -match 'Remove-Variable\s+-Name\s+.*_erboard(?:Base|Comp)'
                    ) {
                        $modified = $true
                        continue
                    }
                } else {
                    if ($line -match '\.erboard/completions/erboard\.') {
                        $modified = $true
                        continue
                    }
                }
                $newLines.Add($line)
            }
            if ($modified) {
                [System.IO.File]::WriteAllLines($FilePath, $newLines)
            }
            Remove-Item -LiteralPath $bakPath -Force -ErrorAction SilentlyContinue
        } catch {
            if (Test-Path -LiteralPath $bakPath) {
                Copy-Item -LiteralPath $bakPath -Destination $FilePath -Force -ErrorAction SilentlyContinue
                Remove-Item -LiteralPath $bakPath -Force -ErrorAction SilentlyContinue
            }
        }
    }

    # Clean Git-Bash .bashrc safely with backup copy
    $bashrc = Join-Path $userProfile ".bashrc"
    Remove-ERBoardProfileHook -FilePath $bashrc -Mode 'bash'

    # Defensive cleanup of PowerShell profiles (host $PROFILE, PS 7+, PS 5.1)
    $psDocsDir = Join-Path $userProfile "Documents"
    $psProfiles = [System.Collections.Generic.List[string]]::new()
    if (-not [string]::IsNullOrWhiteSpace($env:ERB_PWSH_PROFILE)) {
        $psProfiles.Add($env:ERB_PWSH_PROFILE)
    }
    if (-not [string]::IsNullOrWhiteSpace($hostProfile)) {
        $psProfiles.Add($hostProfile)
    }
    $psProfiles.Add((Join-Path (Join-Path $psDocsDir "PowerShell") "Microsoft.PowerShell_profile.ps1"))
    $psProfiles.Add((Join-Path (Join-Path $psDocsDir "WindowsPowerShell") "Microsoft.PowerShell_profile.ps1"))

    $seenPsProfiles = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($psProfilePath in $psProfiles) {
        if ([string]::IsNullOrWhiteSpace($psProfilePath)) { continue }
        if ($seenPsProfiles.Add($psProfilePath)) {
            Remove-ERBoardProfileHook -FilePath $psProfilePath -Mode 'powershell'
        }
    }

    # 2. Package uninstallation
    # 2.1 uv tool
    if ($null -ne (Get-Command uv -ErrorAction SilentlyContinue)) {
        $uvList = & uv tool list 2>$null
        if ($uvList -and ($uvList -match $script:PackageName)) {
            Write-InfoMessage "Uninstalling $script:PackageName from uv tool..."
            & uv tool uninstall $script:PackageName
            if ($LASTEXITCODE -eq 0) {
                Write-OkMessage "Uninstalled via uv tool."
                $uninstalledAny = $true
            }
        }
    }

    # 2.2 pipx
    if ($null -ne (Get-Command pipx -ErrorAction SilentlyContinue)) {
        $pipxList = & pipx list 2>$null
        if ($pipxList -and ($pipxList -match $script:PackageName)) {
            Write-InfoMessage "Uninstalling $script:PackageName from pipx..."
            & pipx uninstall $script:PackageName
            if ($LASTEXITCODE -eq 0) {
                Write-OkMessage "Uninstalled via pipx."
                $uninstalledAny = $true
            }
        }
    }

    # 2.3 Standalone virtual environment at %LOCALAPPDATA%\erboard
    $standaloneVenv = Join-Path $localAppData "erboard"
    if (Test-Path -LiteralPath $standaloneVenv) {
        Write-InfoMessage "Removing standalone environment at $standaloneVenv..."
        Remove-Item -LiteralPath $standaloneVenv -Recurse -Force
        Write-OkMessage "Removed $standaloneVenv."
        $uninstalledAny = $true
    }

    # 2.4 Binary and shim cleanup in %USERPROFILE%\.local\bin
    $toolBinDir = Join-Path $userProfile ".local\bin"
    $binTargets = @(
        (Join-Path $toolBinDir "erboard.cmd"),
        (Join-Path $toolBinDir "erboard.exe"),
        (Join-Path $toolBinDir "erboard")
    )
    $removedShim = $false
    foreach ($bt in $binTargets) {
        if (Test-Path -LiteralPath $bt) {
            Remove-Item -LiteralPath $bt -Force -ErrorAction SilentlyContinue
            $removedShim = $true
            $uninstalledAny = $true
        }
    }
    if ($removedShim) {
        Write-OkMessage "Removed executable shim(s) from $toolBinDir."
    }

    # 3. User PATH cleanup (only if this installer added it and dir is now empty)
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($userPath) {
        $normToolBin = (Resolve-Path -LiteralPath $toolBinDir -ErrorAction SilentlyContinue)
        $normToolBinPath = if ($normToolBin) { $normToolBin.Path.TrimEnd('\') } else { $toolBinDir.TrimEnd('\') }

        $entries = $userPath -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
        $isInUserPath = $false
        foreach ($entry in $entries) {
            if ($entry.Trim().TrimEnd('\') -ieq $normToolBinPath) {
                $isInUserPath = $true
                break
            }
        }

        if ($isInUserPath) {
            $remainingExecutables = $null
            if (Test-Path -LiteralPath $toolBinDir) {
                $remainingExecutables = Get-ChildItem -LiteralPath $toolBinDir -Force -ErrorAction SilentlyContinue
            }
            if ($null -eq $remainingExecutables -or $remainingExecutables.Count -eq 0) {
                $filtered = $entries | Where-Object { $_.Trim().TrimEnd('\') -ine $normToolBinPath }
                $newUserPath = ($filtered -join ';')
                [Environment]::SetEnvironmentVariable('Path', $newUserPath, 'User')
                if (Test-Path -LiteralPath $toolBinDir) {
                    Remove-Item -LiteralPath $toolBinDir -Force -ErrorAction SilentlyContinue
                }
                Write-OkMessage "Removed empty $toolBinDir from User PATH."
            } else {
                Write-InfoMessage "Keeping $toolBinDir in User PATH because other tools or executables remain."
            }
        }
    }

    # 4. User data (~/.erboard) cleanup
    if (Test-Path -LiteralPath $erbHome) {
        $item = Get-Item -LiteralPath $erbHome -Force
        $fullPath = [System.IO.Path]::GetFullPath($item.FullName).TrimEnd('\')
        $expectedPath = [System.IO.Path]::GetFullPath($erbHome).TrimEnd('\')

        # Rigorous path identity verification
        if ($fullPath -ine $expectedPath) {
            Write-ErrorMessage "Safety check failed: resolved path $fullPath does not match expected $expectedPath. Refusing to delete."
            Exit-Script 1
            return
        }

        # Junction / reparse point check
        $isReparsePoint = [bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
        if ($isReparsePoint) {
            Write-ErrorMessage "Safety check failed: $expectedPath is a junction or reparse point. Refusing to delete."
            Exit-Script 1
            return
        }

        Write-Host ""
        if ($Purge) {
            Write-InfoMessage "Purging all ERBoard configuration, credentials, and reports ($expectedPath)..."
            Remove-Item -LiteralPath $expectedPath -Recurse -Force
            Write-OkMessage "Purged $expectedPath."
            $uninstalledAny = $true
        } elseif ($KeepData) {
            Write-InfoMessage "Keeping configuration and reports intact at $expectedPath."
        } else {
            $isInteractive = $false
            try {
                $isInteractive = [Environment]::UserInteractive -and (-not [Console]::IsInputRedirected)
            } catch {
                $isInteractive = $false
            }

            if (-not $isInteractive) {
                Write-InfoMessage "Non-interactive session. Keeping configuration and reports at $expectedPath (use -Purge to delete)."
            } else {
                Write-InfoMessage "Found user data directory at $expectedPath."

                # 4.1 Credentials and agent configuration
                $envFile = Join-Path $expectedPath ".env"
                $agentConfigFile = Join-Path $expectedPath "agent_config.json"
                if ((Test-Path -LiteralPath $envFile) -or (Test-Path -LiteralPath $agentConfigFile)) {
                    if (Request-UserConfirmation "Remove global credentials and agent config ($envFile, $agentConfigFile)?") {
                        if (Test-Path -LiteralPath $envFile) { Remove-Item -LiteralPath $envFile -Force }
                        if (Test-Path -LiteralPath $agentConfigFile) { Remove-Item -LiteralPath $agentConfigFile -Force }
                        Write-OkMessage "Removed credentials and agent config."
                    } else {
                        Write-InfoMessage "Preserved global credentials and configuration."
                    }
                }

                # 4.2 Generated review reports
                $reportsDir = Join-Path $expectedPath "reports"
                if (Test-Path -LiteralPath $reportsDir) {
                    if (Request-UserConfirmation "Remove all generated review reports ($reportsDir)?") {
                        Remove-Item -LiteralPath $reportsDir -Recurse -Force
                        Write-OkMessage "Removed $reportsDir."
                    } else {
                        Write-InfoMessage "Preserved generated review reports."
                    }
                }

                # 4.3 Remove remaining data or clean empty directory
                $remainingItems = Get-ChildItem -LiteralPath $expectedPath -Force -ErrorAction SilentlyContinue
                if ($null -ne $remainingItems -and $remainingItems.Count -gt 0) {
                    if (Request-UserConfirmation "Remove all remaining data in $expectedPath?") {
                        Remove-Item -LiteralPath $expectedPath -Recurse -Force
                        Write-OkMessage "Purged $expectedPath."
                    } else {
                        Write-InfoMessage "Preserved remaining ERBoard data in $expectedPath."
                    }
                }

                if (Test-Path -LiteralPath $expectedPath) {
                    $rem = Get-ChildItem -LiteralPath $expectedPath -Force -ErrorAction SilentlyContinue
                    if ($null -eq $rem -or $rem.Count -eq 0) {
                        Remove-Item -LiteralPath $expectedPath -Force -ErrorAction SilentlyContinue
                        Write-OkMessage "Removed empty directory $expectedPath."
                    }
                }
            }
        }
    }

    # 5. Idempotent notice if nothing found to uninstall
    if ((-not $uninstalledAny) -and ($null -eq (Get-Command erboard -ErrorAction SilentlyContinue))) {
        Write-OkMessage "No active global ERBoard binary found (already uninstalled)."
    }

    Write-Host ""
    Write-Host "$($script:ColorBold)$($script:ColorGreen)[OK] ERBoard (Engineering Review Board) uninstallation complete.$($script:ColorReset)"
    Write-Host ""
    Exit-Script 0
} catch {
    Write-ErrorMessage "Uninstallation failed: $($_.Exception.Message)"
    Exit-Script 1
} finally {
    $ErrorActionPreference = $origErrorAction
}
