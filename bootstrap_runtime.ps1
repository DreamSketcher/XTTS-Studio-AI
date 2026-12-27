# Windows x64 first-run bootstrap. All downloads require explicit consent.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonDir = Join-Path $root 'python'
$runtime = Join-Path $pythonDir 'runtime'
$exe = Join-Path $runtime 'python.exe'
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.11.18%2B20261026-x86_64-pc-windows-msvc-install_only.tar.gz'
$expected = '75CB501DC11C7B55C6B447C58E4910BCE5B1F609F1017328B4F3A858DFAF5428'
$expectedSize = 48749854
$lock = $null
$job = $null
$form = $null
$bootstrapLog = Join-Path (Join-Path $root 'logs') 'bootstrap_runtime_error.log'
function Write-BootstrapError($message) {
    try {
        [IO.Directory]::CreateDirectory((Split-Path -Parent $bootstrapLog)) | Out-Null
        [IO.File]::AppendAllText($bootstrapLog, "[$([DateTime]::Now.ToString('s'))] $message`r`n`r`n", [Text.Encoding]::UTF8)
        return $true
    } catch { return $false }
}
function Show-BootstrapError($message, $detail) {
    $saved = Write-BootstrapError ($message + "`r`n" + $detail)
    $where = if ($saved) { "Подробный журнал: $bootstrapLog" } else { 'Не удалось записать журнал в папку logs. Проверьте права доступа и свободное место.' }
    $display = if ($message.Length -gt 3000) { $message.Substring(0, 3000) + '…' } else { $message }
    [System.Windows.Forms.MessageBox]::Show("$display`n`n$where`n`nМожно повторить установку; незавершённая загрузка сохраняется.", 'XTTS Studio — ошибка установки Python', 'OK', 'Error') | Out-Null
}

# The worker never takes the lock: it is held by the parent window for the
# lifetime of the job. Start-Job is stopped by PowerShell when its owner exits.
$worker = {
    param($pythonDir, $runtime, $url, $expected, $expectedSize, $control)
    $ErrorActionPreference = 'Stop'
    $archive = Join-Path $pythonDir '.runtime-python-3.11.18.tar.gz.part'
    $stage = $null
    $moved = $false
    $step = 'подготовка'
    function status($phase, $message, $current, $total, $detail = '') {
        [PSCustomObject]@{ Phase=$phase; Message=$message; Current=$current; Total=$total; Detail=$detail }
    }
    function Invoke-Checked($path, $arguments, $description) {
        $oldPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $output = @(& $path @arguments 2>&1)
            $exitCode = $LASTEXITCODE
        } finally { $ErrorActionPreference = $oldPreference }
        if ($exitCode -ne 0) {
            $lines = ($output | ForEach-Object { $_.ToString() }) -join "`n"
            if ($lines.Length -gt 4000) { $lines = $lines.Substring($lines.Length - 4000) }
            throw "$description (код $exitCode). $lines"
        }
    }
    function Get-ArchiveSha256($path) {
        $stream = [IO.File]::OpenRead($path)
        $hasher = [Security.Cryptography.SHA256]::Create()
        try {
            return ([BitConverter]::ToString($hasher.ComputeHash($stream))).Replace('-', '')
        } finally {
            $hasher.Dispose()
            $stream.Dispose()
        }
    }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $offset = if (Test-Path -LiteralPath $archive -PathType Leaf) { (Get-Item -LiteralPath $archive).Length } else { 0 }
        if ($offset -gt $expectedSize) { Remove-Item -LiteralPath $archive -Force; $offset = 0 }
        if ($offset -lt $expectedSize) {
            $step = 'скачивание Python'
            status 'download' 'Подключение к GitHub: Python 3.11.18' $offset $expectedSize
            $request = [Net.HttpWebRequest]::Create($url)
            $request.UserAgent = 'XTTS-Studio-Installer'
            $request.Timeout = 30000
            $request.ReadWriteTimeout = 30000
            $request.AutomaticDecompression = [Net.DecompressionMethods]::None
            if ($offset -gt 0) { $request.AddRange([long]$offset) }
            $response = $null; $inputStream = $null; $outputStream = $null
            try {
                $response = $request.GetResponse()
                if ($response.StatusCode -eq [Net.HttpStatusCode]::PartialContent) {
                    $range = $response.Headers['Content-Range']
                    if ($range -notmatch '^bytes (\d+)-(\d+)/(\d+)$' -or
                        [long]$Matches[1] -ne $offset -or [long]$Matches[3] -ne $expectedSize -or
                        [long]$Matches[2] -ne ($expectedSize - 1)) {
                        throw 'Сервер вернул неверный диапазон файла.'
                    }
                } elseif ($response.StatusCode -eq [Net.HttpStatusCode]::OK) {
                    # A server ignoring Range must start from zero, never append.
                    $offset = 0
                } else { throw "Неожиданный ответ сервера: $($response.StatusCode)" }
                $inputStream = $response.GetResponseStream()
                $mode = if ($offset -gt 0) { [IO.FileMode]::Append } else { [IO.FileMode]::Create }
                $outputStream = [IO.File]::Open($archive, $mode, [IO.FileAccess]::Write, [IO.FileShare]::Read)
                $buffer = New-Object byte[] (256 * 1024)
                $clock = [Diagnostics.Stopwatch]::StartNew()
                while ($true) {
                    if (Test-Path -LiteralPath $control) {
                        status 'paused' 'Загрузка приостановлена. Файл сохранён для продолжения.' $offset $expectedSize
                        return
                    }
                    $count = $inputStream.Read($buffer, 0, $buffer.Length)
                    if ($count -le 0) { break }
                    if ($offset + $count -gt $expectedSize) { throw 'Размер загрузки превышает ожидаемый.' }
                    $outputStream.Write($buffer, 0, $count)
                    $offset += $count
                    if ($clock.ElapsedMilliseconds -ge 200) {
                        status 'download' 'Загрузка Python 3.11.18' $offset $expectedSize
                        $clock.Restart()
                    }
                }
            } finally {
                if ($outputStream) { $outputStream.Dispose() }
                if ($inputStream) { $inputStream.Dispose() }
                if ($response) { $response.Close() }
            }
            if ($offset -ne $expectedSize) { throw 'Загрузка прервалась. Нажмите «Продолжить», чтобы докачать файл.' }
        }
        if (Test-Path -LiteralPath $control) {
            status 'paused' 'Загрузка приостановлена. Файл сохранён для продолжения.' $offset $expectedSize
            return
        }
        $step = 'проверка SHA-256'
        status 'verify' 'Проверка SHA-256 загруженного Python...' $expectedSize $expectedSize
        if ((Get-ArchiveSha256 $archive) -ne $expected) {
            Remove-Item -LiteralPath $archive -Force
            throw 'SHA-256 архива не совпал. Повреждённый файл удалён; попробуйте снова.'
        }
        if (Test-Path -LiteralPath $runtime) { throw 'Runtime appeared during setup; refusing to overwrite it.' }
        $stage = Join-Path $pythonDir ('.runtime-stage-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
        $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
        if (-not (Test-Path -LiteralPath $tar -PathType Leaf)) { throw 'Windows tar.exe не найден.' }
        $step = 'распаковка Python'
        status 'extract' 'Распаковка Python. Не закрывайте окно...' 0 0
        Invoke-Checked $tar @('-xzf', $archive, '-C', $stage) 'Ошибка распаковки Python'
        $candidate = Join-Path $stage 'python'
        $candidateExe = Join-Path $candidate 'python.exe'
        if (-not (Test-Path -LiteralPath $candidateExe -PathType Leaf)) { throw 'Неожиданное содержимое архива Python.' }
        $step = 'проверка Python, pip и Tk'
        status 'verify' 'Проверка Python, pip и Tk...' 0 0
        Invoke-Checked $candidateExe @('-I', '-c', "import sys, struct, tkinter, pip; assert sys.version_info[:2] == (3, 11) and struct.calcsize('P') == 8; r=tkinter.Tk(); r.withdraw(); r.update(); r.destroy()") 'Python, pip или Tcl/Tk не прошли проверку'
        if (Test-Path -LiteralPath $runtime) { throw 'Runtime appeared during setup; refusing to overwrite it.' }
        $step = 'установка и финальная проверка'
        status 'install' 'Установка Python и финальная проверка...' 0 0
        Move-Item -LiteralPath $candidate -Destination $runtime
        $moved = $true
        $exe = Join-Path $runtime 'python.exe'
        Invoke-Checked $exe @('-I', '-c', "import sys, tkinter, pip; assert sys.version_info[:2] == (3, 11); r=tkinter.Tk(); r.withdraw(); r.update(); r.destroy()") 'Python не прошёл финальную проверку'
        $moved = $false
        Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
        status 'done' 'Python установлен и проверен.' $expectedSize $expectedSize
    } catch {
        $failure = $_
        if ($moved -and $stage -and (Test-Path -LiteralPath $runtime)) {
            try { Move-Item -LiteralPath $runtime -Destination (Join-Path $stage 'python') } catch {
                status 'error' "Этап: $step. Ошибка отката runtime: $($_.Exception.Message). Не удаляйте файлы; проверьте каталог python/runtime." 0 0 ($failure.ToString() + "`n" + $failure.ScriptStackTrace + "`nОткат: " + $_.ToString())
                return
            }
        }
        status 'error' "Этап: $step. $($failure.Exception.Message)" 0 0 ($failure.ToString() + "`n" + $failure.ScriptStackTrace)
    } finally {
        if ($stage -and (Test-Path -LiteralPath $stage)) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

try {
    $architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if (-not [Environment]::Is64BitOperatingSystem -or $architecture -ne 'AMD64') { throw 'Поддерживается только Windows x64, не ARM64.' }
    New-Item -ItemType Directory -Path $pythonDir -Force | Out-Null
    $lockPath = Join-Path $pythonDir '.runtime-bootstrap.lock'
    try {
        $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch {
        # PowerShell wraps .NET IO exceptions in MethodInvocationException.
        $cause = $_.Exception
        while ($cause.InnerException) { $cause = $cause.InnerException }
        if ($cause -is [System.IO.IOException] -and (($cause.HResult -band 0xFFFF) -in @(32, 33))) {
            [System.Windows.Forms.MessageBox]::Show('Установка Python уже запущена в другом окне. Найдите это окно на панели задач и дождитесь завершения. Не удаляйте файл блокировки.', 'XTTS Studio — установка уже выполняется', 'OK', 'Information') | Out-Null
            exit 10 # already explained to the user
        }
        throw
    }
    if (Test-Path -LiteralPath $exe -PathType Leaf) { exit 0 }
    if (Test-Path -LiteralPath $runtime) { throw "Каталог runtime уже существует, но python.exe отсутствует: $runtime. Он не будет перезаписан." }
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "Встроенный Python отсутствует. Скачать Python 3.11.18 для Windows x64 (~49 МБ) из закреплённого релиза python-build-standalone на GitHub?`n`nАрхив проверяется по SHA-256. Далее приложение отдельно запросит согласие на установку пакетов и модели XTTS.",
        'XTTS Studio — первая установка', 'YesNo', 'Question')
    if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) { exit 10 }
    $control = Join-Path $pythonDir '.runtime-bootstrap-pause'
    Remove-Item -LiteralPath $control -Force -ErrorAction SilentlyContinue
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'XTTS Studio — установка Python'
    $form.ClientSize = New-Object System.Drawing.Size(570, 210)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'; $form.MaximizeBox = $false
    $label = New-Object System.Windows.Forms.Label
    $label.Location = New-Object System.Drawing.Point(20, 18); $label.Size = New-Object System.Drawing.Size(530, 45)
    $label.Text = 'Подготовка...'
    $form.Controls.Add($label)
    $detail = New-Object System.Windows.Forms.Label
    $detail.Location = New-Object System.Drawing.Point(20, 67); $detail.Size = New-Object System.Drawing.Size(530, 24)
    $form.Controls.Add($detail)
    $bar = New-Object System.Windows.Forms.ProgressBar
    $bar.Location = New-Object System.Drawing.Point(20, 98); $bar.Size = New-Object System.Drawing.Size(530, 24)
    $bar.Maximum = 1000; $form.Controls.Add($bar)
    $toggle = New-Object System.Windows.Forms.Button
    $toggle.Location = New-Object System.Drawing.Point(300, 150); $toggle.Size = New-Object System.Drawing.Size(115, 32)
    $toggle.Text = 'Пауза'; $form.Controls.Add($toggle)
    $close = New-Object System.Windows.Forms.Button
    $close.Location = New-Object System.Drawing.Point(430, 150); $close.Size = New-Object System.Drawing.Size(120, 32)
    $close.Text = 'Закрыть'; $form.Controls.Add($close)
    $state = @{ Phase='starting'; Job=$null; Closing=$false; Success=$false; Error=$null; ErrorShown=$false; LastJobError=$null }
    $start = {
        Remove-Item -LiteralPath $control -Force -ErrorAction SilentlyContinue
        if ($state.Job) { Remove-Job -Job $state.Job -Force -ErrorAction SilentlyContinue }
        $state.Phase = 'starting'; $state.Error = $null; $state.ErrorShown = $false; $state.LastJobError = $null
        $toggle.Text = 'Пауза'; $toggle.Enabled = $false
        $label.Text = 'Подготовка загрузки Python...'
        $state.Job = Start-Job -ScriptBlock $worker -ArgumentList $pythonDir,$runtime,$url,$expected,$expectedSize,$control
    }
    $toggle.Add_Click({
        try {
            if ($state.Phase -eq 'download') {
                [IO.File]::WriteAllText($control, 'pause')
                $toggle.Enabled = $false; $label.Text = 'Приостанавливаем загрузку...'
            } elseif ($state.Phase -in @('paused', 'error')) { & $start }
        } catch {
            $state.Error = "Не удалось приостановить или продолжить установку: $($_.Exception.Message)"
            $state.ErrorShown = $true
            Show-BootstrapError $state.Error ($_.ToString() + "`n" + $_.ScriptStackTrace)
        }
    })
    $close.Add_Click({ $form.Close() })
    $form.Add_FormClosing({
        param($sender, $eventArgs)
        if ($state.Job -and $state.Job.State -in @('Running', 'NotStarted')) {
            $eventArgs.Cancel = $true
            if ($state.Phase -eq 'download') {
                try {
                    [IO.File]::WriteAllText($control, 'pause')
                    $state.Closing = $true
                    $toggle.Enabled = $false; $label.Text = 'Останавливаем загрузку и сохраняем прогресс...'
                } catch {
                    $state.Error = "Не удалось остановить загрузку: $($_.Exception.Message)"
                    $state.ErrorShown = $true
                    Show-BootstrapError $state.Error ($_.ToString() + "`n" + $_.ScriptStackTrace)
                }
            } else { $label.Text = 'Дождитесь завершения текущего этапа.' }
        }
    })
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 250
    $timer.Add_Tick({
        try {
        if (-not $state.Job) { return }
        $receiveErrors = @()
        $items = @(Receive-Job -Job $state.Job -ErrorAction SilentlyContinue -ErrorVariable receiveErrors)
        if ($receiveErrors.Count) {
            $state.LastJobError = ($receiveErrors | ForEach-Object { $_.ToString() }) -join "`n"
        }
        foreach ($item in $items) {
            if (-not $item.Phase) { continue }
            $state.Phase = $item.Phase; $label.Text = [string]$item.Message
            if ($item.Total -gt 0) {
                $bar.Style = 'Continuous'; $bar.Value = [Math]::Min(1000, [int](1000 * $item.Current / $item.Total))
                $detail.Text = '{0:N1} / {1:N1} МиБ ({2:N1}%)' -f ($item.Current / 1MB), ($item.Total / 1MB), (100 * $item.Current / $item.Total)
            } else { $bar.Style = 'Marquee'; $detail.Text = '' }
            $toggle.Enabled = $item.Phase -eq 'download' -and -not (Test-Path -LiteralPath $control)
            if ($item.Phase -eq 'error' -and -not $state.ErrorShown) {
                $state.Error = [string]$item.Message
                $state.ErrorShown = $true
                Show-BootstrapError $state.Error ([string]$item.Detail)
            }
        }
        if ($state.Job.State -in @('Completed', 'Failed', 'Stopped')) {
            if ($state.Phase -eq 'done') { $state.Success = $true; $form.Close(); return }
            if ($state.Closing) { $form.Close(); return }
            if ($state.Phase -ne 'paused' -and $state.Phase -ne 'error') {
                $state.Phase = 'error'; $label.Text = 'Процесс установки прерван. Можно повторить.'
                $reason = $state.Job.JobStateInfo.Reason
                if (-not $reason -and $state.Job.ChildJobs.Count) { $reason = $state.Job.ChildJobs[0].JobStateInfo.Reason }
                if (-not $reason) { $reason = $state.LastJobError }
                if (-not $reason) { $reason = 'Процесс не передал дополнительные сведения.' }
                $state.Error = "Установщик Python неожиданно остановился. Состояние: $($state.Job.State). Причина: $reason"
                $state.ErrorShown = $true
                Show-BootstrapError $state.Error ''
            }
            $bar.Style = 'Continuous'; $toggle.Text = 'Продолжить'; $toggle.Enabled = $true
        }
        } catch {
            if (-not $state.ErrorShown) {
                $state.Error = "Ошибка отображения состояния установки: $($_.Exception.Message)"
                $state.ErrorShown = $true
                Show-BootstrapError $state.Error ($_.ToString() + "`n" + $_.ScriptStackTrace)
            }
        }
    })
    $form.Add_Shown({
        try { & $start; $timer.Start() } catch {
            $state.Error = "Не удалось запустить процесс установки Python: $($_.Exception.Message)"
            $state.ErrorShown = $true
            Show-BootstrapError $state.Error ($_.ToString() + "`n" + $_.ScriptStackTrace)
            $form.Close()
        }
    })
    [void]$form.ShowDialog()
    $timer.Stop()
    if ($state.Success) { exit 0 }
    if ($state.ErrorShown) { exit 11 }
    exit 10 # user closed/paused or declined
} catch {
    Show-BootstrapError "Не удалось подготовить Python: $($_.Exception.Message)" ($_.ToString() + "`n" + $_.ScriptStackTrace)
    exit 11
} finally {
    if ($state -and $state.Job) { Remove-Job -Job $state.Job -Force -ErrorAction SilentlyContinue }
    if ($form) { $form.Dispose() }
    if ($lock) { $lock.Dispose() }
}
