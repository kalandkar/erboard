<#
.SYNOPSIS
  install.ps1 - One-line installer for ERBoard (Engineering Review Board) on Windows

.DESCRIPTION
  Installs ERBoard globally as a standalone CLI tool (erboard) on Windows PowerShell 5.1 and PowerShell 7+.

.PARAMETER Editable
  Install in editable mode from a local cloned repository (uv tool install --editable).

.PARAMETER InstallUv
  Automatically install astral-sh/uv if missing, without interactive prompting (or set ERB_INSTALL_UV=1).

.PARAMETER NoSetup
  Skip the interactive 'erboard setup' credentials prompt (or set ERB_NO_SETUP=1).

.PARAMETER NoCompletion
  Skip shell autocompletion configuration (or set ERB_NO_COMPLETION=1).

.PARAMETER Help
  Show usage instructions and exit.

.EXAMPLE
  powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1 | iex"

.EXAMPLE
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1))) -NoSetup

.EXAMPLE
  .\install.ps1 -Editable -NoSetup
#>

[CmdletBinding()]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Installer CLI prints formatted interactive console output directly to host')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingInvokeExpression', '', Justification = 'One-line installer executes standard scriptblock without persistent state')]
param(
    [switch]$Editable,
    [switch]$InstallUv,
    [switch]$NoSetup,
    [switch]$NoCompletion,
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

function Test-TruthyEnvVar {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $false
    }
    return ($Value.Trim() -match '^(1|true|yes|on)$')
}

function Get-PersistentExecutionPolicy {
    # Inspect persistent scopes only (skip transient Process scope set by -ExecutionPolicy ByPass)
    $scopes = @('MachinePolicy', 'UserPolicy', 'CurrentUser', 'LocalMachine')
    foreach ($scope in $scopes) {
        try {
            $policy = [string](Get-ExecutionPolicy -Scope $scope)
            if (-not [string]::IsNullOrWhiteSpace($policy) -and $policy -ne 'Undefined') {
                return $policy
            }
        } catch {
            continue
        }
    }
    # Default on Windows client when all persistent scopes are Undefined
    return 'Restricted'
}

# Configuration & optional env overrides (allows customizing one-line installs without scriptblock syntax)
$script:RepoOwner = "kalandkar"
$script:PackageName = "erboard"
$script:InstallSourceOverride = if (-not [string]::IsNullOrWhiteSpace($env:ERB_INSTALL_SOURCE)) {
    $env:ERB_INSTALL_SOURCE.Trim()
} elseif (-not [string]::IsNullOrWhiteSpace($env:ERBOARD_INSTALL_SOURCE)) {
    $env:ERBOARD_INSTALL_SOURCE.Trim()
} else {
    $null
}

$effectiveInstallUv = [bool]$InstallUv -or (Test-TruthyEnvVar $env:ERB_INSTALL_UV)
$effectiveNoSetup = [bool]$NoSetup -or (Test-TruthyEnvVar $env:ERB_NO_SETUP)
$effectiveNoCompletion = [bool]$NoCompletion -or (Test-TruthyEnvVar $env:ERB_NO_COMPLETION)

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

function Show-InstallHelp {
    Write-Host "Usage: .\install.ps1 [OPTIONS]"
    Write-Host ""
    Write-Host "Install ERBoard (Engineering Review Board) globally as a standalone CLI tool on Windows."
    Write-Host ""
    Write-Host "One-liner:"
    Write-Host "  powershell -ExecutionPolicy ByPass -c `"irm https://raw.githubusercontent.com/$script:RepoOwner/erboard/main/install.ps1 | iex`""
    Write-Host ""
    Write-Host "Options:"
    Write-Host "  -Editable         Install in editable mode (uv tool install --editable; local clone only)"
    Write-Host "  -InstallUv        Automatically install astral-sh/uv if missing (or ERB_INSTALL_UV=1)"
    Write-Host "  -NoSetup          Skip interactive 'erboard setup' credential prompt (or ERB_NO_SETUP=1)"
    Write-Host "  -NoCompletion     Skip shell autocomplete configuration (or ERB_NO_COMPLETION=1)"
    Write-Host "  -Help             Show this help message and exit"
}

function Test-PythonCandidate {
    param(
        [string]$CmdName,
        [string[]]$CmdArgs
    )
    try {
        $c = Get-Command $CmdName -ErrorAction SilentlyContinue
        if ($null -eq $c) { return $false }
        $fullArgs = @()
        if ($CmdArgs) { $fullArgs += $CmdArgs }
        $fullArgs += @("-c", "import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)")
        & $CmdName $fullArgs 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

try {
    if ($Help) {
        Show-InstallHelp
        Exit-Script 0
        return
    }

    if ($RemainingArgs -and $RemainingArgs.Count -gt 0) {
        Write-ErrorMessage "Unknown option(s): $($RemainingArgs -join ' ')"
        Show-InstallHelp
        Exit-Script 2
        return
    }

    # 1. Banner & OS check
    Write-Host ""
    Write-Host "$($script:ColorBold)$($script:ColorCyan)============================================================$($script:ColorReset)"
    Write-Host "$($script:ColorBold)$($script:ColorCyan)  ERBoard (Engineering Review Board) Windows Global Installer$($script:ColorReset)"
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
        Write-InfoMessage "Please use install.sh for Linux and macOS:"
        Write-Host "  curl -fsSL https://raw.githubusercontent.com/$script:RepoOwner/erboard/main/install.sh | bash"
        Write-Host ""
        Exit-Script 0
        return
    }

    # Enable TLS 1.2 for PS 5.1
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    } catch {
        Write-Verbose "Could not configure SecurityProtocol: $($_.Exception.Message)"
    }

    # 2. Detect local-source mode
    $isLocalSource = $false
    $localSourceDir = $null
    $scriptDirCandidate = $null

    if (-not [string]::IsNullOrEmpty($PSCommandPath)) {
        $scriptDirCandidate = Split-Path -Parent $PSCommandPath
    } elseif ($null -ne $MyInvocation -and $null -ne $MyInvocation.MyCommand) {
        $cmdPathProp = $MyInvocation.MyCommand.PSObject.Properties['Path']
        if ($null -ne $cmdPathProp -and (-not [string]::IsNullOrEmpty($cmdPathProp.Value))) {
            $scriptDirCandidate = Split-Path -Parent $cmdPathProp.Value
        }
    }

    if (-not [string]::IsNullOrEmpty($scriptDirCandidate)) {
        $pyprojectCandidate = Join-Path $scriptDirCandidate "pyproject.toml"
        if (Test-Path -LiteralPath $pyprojectCandidate) {
            $pyprojectContent = Get-Content -LiteralPath $pyprojectCandidate -Raw -ErrorAction SilentlyContinue
            if ($null -ne $pyprojectContent -and $pyprojectContent -match 'name\s*=\s*"erboard"') {
                $isLocalSource = $true
                $localSourceDir = (Resolve-Path -LiteralPath $scriptDirCandidate).Path
                Write-Verbose "Detected local repository clone at: $localSourceDir"
            }
        }
    }

    if ($Editable -and (-not $isLocalSource)) {
        Write-ErrorMessage "The -Editable switch can only be used when installing from a cloned local repository."
        Exit-Script 1
        return
    }

    # Resolve remote install source (defaults to PyPI package; supports ERB_INSTALL_SOURCE / ERBOARD_INSTALL_SOURCE)
    $useTestPyPI = $false
    $remoteSource = $script:PackageName
    if (-not [string]::IsNullOrWhiteSpace($script:InstallSourceOverride)) {
        if ($script:InstallSourceOverride -match '^(testpypi|https://test\.pypi\.org/simple/?)$') {
            $useTestPyPI = $true
            $remoteSource = $script:PackageName
        } elseif ($script:InstallSourceOverride -match '^https?://.*\.git$') {
            $remoteSource = "git+" + $script:InstallSourceOverride
        } else {
            $remoteSource = $script:InstallSourceOverride
        }
    }

    # Verify Git only when installing from a git+ source
    if ((-not $isLocalSource) -and ($remoteSource -like "git+*")) {
        $gitCmd = Get-Command git -ErrorAction SilentlyContinue
        if ($null -eq $gitCmd) {
            Write-ErrorMessage "Git is not installed or not available on PATH."
            Write-InfoMessage "Git is required to install ERBoard from $remoteSource."
            Write-InfoMessage "Install Git for Windows: https://git-scm.com/download/win"
            Write-InfoMessage "Or via winget: winget install --id Git.Git -e --source winget"
            Exit-Script 1
            return
        }
        & git --version 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-ErrorMessage "Git command verification failed."
            Exit-Script 1
            return
        }
    }

    # 3. Pick installer in order: uv -> pipx -> py -3.13 / python >= 3.13
    $installer = $null
    $pythonExe = $null
    $pythonArgs = @()

    if ($null -ne (Get-Command uv -ErrorAction SilentlyContinue)) {
        $installer = "uv"
    } elseif ($null -ne (Get-Command pipx -ErrorAction SilentlyContinue)) {
        $installer = "pipx"
    } elseif (Test-PythonCandidate "py" @("-3.13")) {
        $installer = "venv"
        $pythonExe = "py"
        $pythonArgs = @("-3.13")
    } elseif (Test-PythonCandidate "python" @()) {
        $installer = "venv"
        $pythonExe = "python"
        $pythonArgs = @()
    } elseif (Test-PythonCandidate "python3" @()) {
        $installer = "venv"
        $pythonExe = "python3"
        $pythonArgs = @()
    }

    if ($null -eq $installer) {
        $shouldInstallUv = $false
        if ($effectiveInstallUv) {
            $shouldInstallUv = $true
        } else {
            $isInteractive = $false
            try {
                $isInteractive = [Environment]::UserInteractive -and (-not [Console]::IsInputRedirected)
            } catch {
                $isInteractive = $false
            }
            if ($isInteractive) {
                Write-WarnMessage "No suitable installer found. ERBoard requires uv, pipx, or Python >= 3.13."
                Write-Host ""
                Write-InfoMessage "Recommended: Install uv (fast Python package and tool manager)"
                $reply = Read-Host "Would you like to install uv now? [Y/n]"
                if ([string]::IsNullOrWhiteSpace($reply) -or ($reply -match '^[yY]([eE][sS])?$')) {
                    $shouldInstallUv = $true
                }
            }
        }

        if ($shouldInstallUv) {
            Write-InfoMessage "Installing uv via astral.sh..."
            try {
                $uvScript = Invoke-RestMethod -Uri "https://astral.sh/uv/install.ps1"
                & ([scriptblock]::Create($uvScript))
            } catch {
                Write-ErrorMessage "Failed to download or run uv installer: $($_.Exception.Message)"
                Exit-Script 1
                return
            }

            # Refresh PATH from registry
            $regUserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
            $regMachinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
            $env:Path = "$regUserPath;$regMachinePath"

            $uProf = if ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath('UserProfile') }
            $candidateUvPaths = @(
                (Join-Path $uProf ".local\bin"),
                (Join-Path $uProf ".cargo\bin")
            )
            foreach ($cp in $candidateUvPaths) {
                if ((Test-Path -LiteralPath $cp) -and ($env:Path -notlike "*$cp*")) {
                    $env:Path = "$cp;$env:Path"
                }
            }

            if ($null -ne (Get-Command uv -ErrorAction SilentlyContinue)) {
                Write-OkMessage "uv installed successfully!"
                $installer = "uv"
            } else {
                Write-ErrorMessage "uv installation completed, but 'uv' was not found on PATH."
                Exit-Script 1
                return
            }
        } else {
            Write-ErrorMessage "No suitable installer found. ERBoard requires uv, pipx, or Python >= 3.13."
            Write-Host ""
            Write-InfoMessage "Recommended: Install uv (fast Python package and tool manager):"
            Write-Host "  powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
            Write-Host ""
            Exit-Script 1
            return
        }
    }

    # 4. Install ERBoard
    $userProfile = if ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath('UserProfile') }
    $localAppData = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $userProfile "AppData\Local" }

    if ($installer -eq "uv") {
        Write-InfoMessage "Installing globally via uv tool..."
        $uvArgs = @("tool", "install", "--python", "3.13", "--compile-bytecode", "--force")
        if ($isLocalSource) {
            if ($Editable) {
                $uvArgs += "--editable"
            }
            $uvArgs += $localSourceDir
        } elseif ($useTestPyPI) {
            $uvArgs += @(
                "--default-index", "https://test.pypi.org/simple/",
                "--index", "https://pypi.org/simple/",
                "--index-strategy", "unsafe-best-match",
                $remoteSource
            )
        } else {
            $uvArgs += $remoteSource
        }
        Write-Verbose "Executing: uv $($uvArgs -join ' ')"
        & uv $uvArgs
        if ($LASTEXITCODE -ne 0) {
            Write-ErrorMessage "uv tool install failed with exit code $LASTEXITCODE."
            Exit-Script 1
            return
        }
        Write-OkMessage "Installed via uv tool."
    } elseif ($installer -eq "pipx") {
        Write-InfoMessage "Installing globally via pipx..."
        $pipxArgs = @("install", "--force")
        if ($isLocalSource) {
            if ($Editable) {
                $pipxArgs += @("--editable", $localSourceDir)
            } else {
                $pipxArgs += $localSourceDir
            }
        } elseif ($useTestPyPI) {
            $pipxArgs += @(
                "--index-url", "https://test.pypi.org/simple/",
                "--pip-args=--extra-index-url https://pypi.org/simple/",
                $remoteSource
            )
        } else {
            $pipxArgs += $remoteSource
        }
        Write-Verbose "Executing: pipx $($pipxArgs -join ' ')"
        & pipx $pipxArgs
        if ($LASTEXITCODE -ne 0) {
            Write-ErrorMessage "pipx install failed with exit code $LASTEXITCODE."
            Exit-Script 1
            return
        }
        Write-OkMessage "Installed via pipx."
    } elseif ($installer -eq "venv") {
        $erbAppData = Join-Path $localAppData "erboard"
        $venvDir = Join-Path $erbAppData "venv"
        Write-InfoMessage "Installing into dedicated standalone environment ($venvDir)..."
        New-Item -ItemType Directory -Path $erbAppData -Force | Out-Null

        $venvArgs = @()
        if ($pythonArgs) { $venvArgs += $pythonArgs }
        $venvArgs += @("-m", "venv", $venvDir)
        Write-Verbose "Executing: $pythonExe $($venvArgs -join ' ')"
        & $pythonExe $venvArgs
        if ($LASTEXITCODE -ne 0) {
            Write-ErrorMessage "Virtualenv creation failed at $venvDir with exit code $LASTEXITCODE."
            Exit-Script 1
            return
        }

        $venvPip = Join-Path $venvDir "Scripts\pip.exe"
        & $venvPip install --upgrade pip --quiet
        if ($LASTEXITCODE -ne 0) {
            Write-Verbose "pip upgrade returned code $LASTEXITCODE, proceeding..."
        }

        $pipInstallArgs = @("install")
        if ($isLocalSource) {
            if ($Editable) {
                $pipInstallArgs += @("-e", $localSourceDir)
            } else {
                $pipInstallArgs += $localSourceDir
            }
        } elseif ($useTestPyPI) {
            $pipInstallArgs += @(
                "--index-url", "https://test.pypi.org/simple/",
                "--extra-index-url", "https://pypi.org/simple/",
                $remoteSource
            )
        } else {
            $pipInstallArgs += $remoteSource
        }
        $pipInstallArgs += "--quiet"
        Write-Verbose "Executing: $venvPip $($pipInstallArgs -join ' ')"
        & $venvPip $pipInstallArgs
        if ($LASTEXITCODE -ne 0) {
            Write-ErrorMessage "Standalone pip installation failed with exit code $LASTEXITCODE."
            Exit-Script 1
            return
        }

        # Create CMD shim at %USERPROFILE%\.local\bin\erboard.cmd (no symlinks)
        $binDir = Join-Path $userProfile ".local\bin"
        New-Item -ItemType Directory -Path $binDir -Force | Out-Null
        $shimPath = Join-Path $binDir "erboard.cmd"
        $venvExe = Join-Path $venvDir "Scripts\erboard.exe"
        $shimContent = "@echo off`r`n`"$venvExe`" %*`r`n"
        [System.IO.File]::WriteAllText($shimPath, $shimContent, [System.Text.Encoding]::ASCII)
        Write-OkMessage "Installed standalone environment into $venvDir with shim at $shimPath."
    }

    # 5. User PATH configuration
    $toolBinDir = $null
    if ($installer -eq "uv") {
        try {
            $uvBinOutput = & uv tool dir --bin 2>$null
            $uvBinText = (($uvBinOutput | ForEach-Object { "$_" }) -join "`n").Trim()
            if ($LASTEXITCODE -eq 0 -and (-not [string]::IsNullOrWhiteSpace($uvBinText))) {
                $toolBinDir = ($uvBinText -split "`r?`n")[0].Trim()
            }
        } catch {
            Write-Verbose "uv tool dir --bin failed: $($_.Exception.Message)"
        }
    }

    if ([string]::IsNullOrWhiteSpace($toolBinDir)) {
        $toolBinDir = Join-Path $userProfile ".local\bin"
    }

    if (-not (Test-Path -LiteralPath $toolBinDir)) {
        New-Item -ItemType Directory -Path $toolBinDir -Force | Out-Null
    }

    $normToolBin = (Resolve-Path -LiteralPath $toolBinDir).Path.TrimEnd('\')

    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($null -eq $userPath) { $userPath = "" }
    $userPathEntries = $userPath -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }

    $alreadyInUserPath = $false
    foreach ($entry in $userPathEntries) {
        if ($entry.Trim().TrimEnd('\') -ieq $normToolBin) {
            $alreadyInUserPath = $true
            break
        }
    }

    if (-not $alreadyInUserPath) {
        $newUserPath = if ([string]::IsNullOrEmpty($userPath)) {
            $normToolBin
        } else {
            $userPath.TrimEnd(';') + ';' + $normToolBin
        }
        [Environment]::SetEnvironmentVariable('Path', $newUserPath, 'User')
        Write-WarnMessage "$toolBinDir is not currently in your User PATH."
        Write-InfoMessage "Added $toolBinDir to your User PATH in the registry."
        Write-InfoMessage "Please open a new PowerShell terminal for PATH changes to take effect globally."
    }

    # Update current session $env:Path idempotently
    $sessionEntries = $env:Path -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    $alreadyInSession = $false
    foreach ($entry in $sessionEntries) {
        if ($entry.Trim().TrimEnd('\') -ieq $normToolBin) {
            $alreadyInSession = $true
            break
        }
    }
    if (-not $alreadyInSession) {
        $env:Path = "$normToolBin;$env:Path"
    }

    # 6. Verification
    $erboardCmd = Get-Command erboard -ErrorAction SilentlyContinue
    if ($null -eq $erboardCmd) {
        $fallbackExe = Join-Path $normToolBin "erboard.exe"
        $fallbackCmd = Join-Path $normToolBin "erboard.cmd"
        $resolvedDiag = if (Test-Path $fallbackExe) { $fallbackExe } elseif (Test-Path $fallbackCmd) { $fallbackCmd } else { "(not found in $normToolBin)" }
        Write-WarnMessage "Resolved executable diagnostic: $resolvedDiag"
        Write-ErrorMessage "Could not locate 'erboard' on PATH."
        Exit-Script 1
        return
    }

    $resolvedExe = $erboardCmd.Source
    try {
        $versionOutput = & erboard version 2>&1
        $versionText = (($versionOutput | ForEach-Object { "$_" }) -join "`n").Trim()
        if ($LASTEXITCODE -eq 0) {
            Write-OkMessage "$versionText successfully installed and verified!"
        } else {
            Write-WarnMessage "Resolved executable at: $resolvedExe"
            Write-ErrorMessage "Verification command 'erboard version' failed with exit code $LASTEXITCODE."
            if (-not [string]::IsNullOrWhiteSpace($versionText)) { Write-Host $versionText }
            Exit-Script 1
            return
        }
    } catch {
        Write-WarnMessage "Resolved executable at: $resolvedExe"
        Write-ErrorMessage "Exception executing 'erboard version': $($_.Exception.Message)"
        Exit-Script 1
        return
    }

    # 7. Ensure %USERPROFILE%\.erboard and vertex_locations.json
    $erbHome = if ($env:ERB_HOME) { Join-Path $env:ERB_HOME ".erboard" } else { Join-Path $userProfile ".erboard" }
    $completionsDir = Join-Path $erbHome "completions"
    New-Item -ItemType Directory -Path $erbHome -Force | Out-Null
    New-Item -ItemType Directory -Path $completionsDir -Force | Out-Null

    $targetVertexJson = Join-Path $erbHome "vertex_locations.json"
    if (-not (Test-Path -LiteralPath $targetVertexJson)) {
        if ($isLocalSource -and (Test-Path -LiteralPath (Join-Path $localSourceDir "src\erboard\llm\vertex_locations.json"))) {
            Copy-Item -LiteralPath (Join-Path $localSourceDir "src\erboard\llm\vertex_locations.json") -Destination $targetVertexJson -Force -ErrorAction SilentlyContinue
        } else {
            # Run vertex locations initialization via tool interpreter or erboard
            $toolPython = $null
            if ($installer -eq "venv" -and (Test-Path (Join-Path $localAppData "erboard\venv\Scripts\python.exe"))) {
                $toolPython = Join-Path $localAppData "erboard\venv\Scripts\python.exe"
            } elseif (Test-Path (Join-Path $localAppData "uv\tools\erboard\Scripts\python.exe")) {
                $toolPython = Join-Path $localAppData "uv\tools\erboard\Scripts\python.exe"
            } elseif (Test-Path (Join-Path $localAppData "pipx\venvs\erboard\Scripts\python.exe")) {
                $toolPython = Join-Path $localAppData "pipx\venvs\erboard\Scripts\python.exe"
            }

            if ($null -ne $toolPython) {
                & $toolPython -c "from erboard.llm.settings import ensure_vertex_locations_file; ensure_vertex_locations_file()" 2>$null | Out-Null
            } else {
                & erboard --help 2>$null | Out-Null
            }
        }
    }

    # 8. Refresh Project Reports UI Assets if reports exist
    $reportsDir = Join-Path $erbHome "reports"
    if ((Test-Path -LiteralPath $reportsDir) -and (Get-ChildItem -LiteralPath $reportsDir -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        try {
            & erboard dashboard --all --refresh-ui --no-serve 2>$null | Out-Null
        } catch {
            Write-Verbose "Dashboard refresh notice: $($_.Exception.Message)"
        }
    }

    # 9. Interactive setup prompt if .erboard\.env is missing
    $envFile = Join-Path $erbHome ".env"
    if (-not (Test-Path -LiteralPath $envFile)) {
        if (-not $effectiveNoSetup) {
            $isInteractive = $false
            try {
                $isInteractive = [Environment]::UserInteractive -and (-not [Console]::IsInputRedirected)
            } catch {
                $isInteractive = $false
            }
            if ($isInteractive) {
                Write-Host ""
                Write-InfoMessage "No .erboard\.env configuration file found."
                Write-InfoMessage "ERBoard needs an LLM provider (Google Gemini, Vertex AI, OpenRouter, or Ollama) to run reviews."
                Write-Host ""
                $reply = Read-Host "Would you like to run 'erboard setup' now to configure credentials? [Y/n]"
                if ([string]::IsNullOrWhiteSpace($reply) -or ($reply -match '^[yY]([eE][sS])?$')) {
                    & erboard setup
                } else {
                    Write-InfoMessage "You can configure credentials anytime by running: erboard setup"
                }
            } else {
                Write-InfoMessage "Run 'erboard setup' anytime to configure credentials."
            }
        }
    } else {
        Write-OkMessage "Found existing global configuration at $envFile."
    }

    # 10. Pre-fetch model catalogs (errors ignored)
    try {
        & erboard models --refresh 2>$null | Out-Null
    } catch {
        Write-Verbose "Model refresh notice: $($_.Exception.Message)"
    }

    # 11. PowerShell & Git Bash autocompletion setup
    if (-not $effectiveNoCompletion) {
        $persistentPolicy = Get-PersistentExecutionPolicy
        $allowsLocalScripts = $persistentPolicy -in @('RemoteSigned', 'Unrestricted', 'Bypass')

        if ($allowsLocalScripts) {
            $prevPwshProfileEnv = $env:ERB_PWSH_PROFILE
            $pwshProfileInstalled = $false
            try {
                $hostProfile = $null
                if (Get-Variable -Name 'PROFILE' -ErrorAction SilentlyContinue) {
                    if ($null -ne $PROFILE -and $null -ne $PROFILE.PSObject.Properties['CurrentUserCurrentHost']) {
                        $hostProfile = [string]$PROFILE.CurrentUserCurrentHost
                    } elseif ($PROFILE -is [string]) {
                        $hostProfile = $PROFILE
                    }
                }
                if (-not [string]::IsNullOrWhiteSpace($hostProfile)) {
                    $env:ERB_PWSH_PROFILE = $hostProfile
                }
                & erboard completion install powershell 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    $pwshProfileInstalled = $true
                }
            } catch {
                Write-Verbose "PowerShell completion notice: $($_.Exception.Message)"
            } finally {
                if ($null -eq $prevPwshProfileEnv) {
                    Remove-Item Env:ERB_PWSH_PROFILE -ErrorAction SilentlyContinue
                } else {
                    $env:ERB_PWSH_PROFILE = $prevPwshProfileEnv
                }
            }

            if ($pwshProfileInstalled) {
                Write-OkMessage "Installed interactive PowerShell Tab/Space autocomplete (restart PowerShell or run '. `$PROFILE' to activate)."
            }
        } else {
            Write-WarnMessage "Skipped PowerShell autocomplete: Windows execution policy is currently '$persistentPolicy'."
            Write-InfoMessage "ERBoard itself works without changing this. To enable <Tab>/<Space> autocomplete in PowerShell:"
            Write-Host "  Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned"
            Write-Host "  erboard completion install powershell"
            Write-InfoMessage "Or load completions for the current session only (no policy change):"
            Write-Host "  erboard completion show powershell | Out-String | Invoke-Expression"
        }

        $bashrc = Join-Path $userProfile ".bashrc"
        if (Test-Path -LiteralPath $bashrc) {
            try {
                & erboard completion install bash 2>$null | Out-Null
                Write-OkMessage "Installed Git Bash completion hook in $bashrc."
            } catch {
                Write-Verbose "Git Bash completion notice: $($_.Exception.Message)"
            }
        }
    }

    # 12. Final message mirroring install.sh
    Write-Host ""
    Write-Host "$($script:ColorBold)$($script:ColorGreen)[OK] ERBoard is ready to use!$($script:ColorReset)"
    Write-Host "Run reviews from any project directory:"
    Write-Host "  erboard review <path-to-repo>"
    Write-Host "  erboard review ."
    Write-Host ""
    Exit-Script 0
} catch {
    Write-ErrorMessage "Installation failed: $($_.Exception.Message)"
    Exit-Script 1
} finally {
    $ErrorActionPreference = $origErrorAction
}